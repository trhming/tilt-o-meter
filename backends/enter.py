"""Đánh giá điều kiện có sẵn mà không chặn phím hoặc mở bàn phím."""

from dataclasses import dataclass


@dataclass(frozen=True)
class EnterOption:
    key: str
    name: str
    issue: str = ""
    note: str = ""

    @property
    def description(self):
        return f"{self.name} · {self.issue or 'Chưa thử chặn'}"


def options(backend, selected="auto"):
    methods = backend.enter_options()
    if selected not in {m.key for m in methods}:
        methods.append(EnterOption(selected, "Chặn Enter", "Không tìm thấy phương thức hoặc thiết bị đã chọn."))
    return methods


def test_enter(backend, selected):
    """Thử ngắn theo yêu cầu rõ ràng của người dùng, không dùng camera hay mic."""
    import time
    if selected.issue:
        print(selected.issue)
        return 1
    print(f"{selected.name} · {selected.note}", flush=True)
    print("Sắp chặn Enter 3 giây. Thả các phím. Ctrl+C để hủy.", flush=True)
    try:
        time.sleep(1)
        release = backend.block_enter(selected.key)
        try:
            print("Đã đăng ký bộ lọc. Hãy thử Enter trong ô văn bản trống.", flush=True)
            end = time.monotonic() + 3
            while time.monotonic() < end:
                if hasattr(backend, "pump"):
                    backend.pump()
                if hasattr(release, "check"):
                    release.check()
                time.sleep(0.01)
        finally:
            release()
        print("Đã gỡ bộ lọc. Hãy xác nhận Enter hoạt động lại.")
        return 0
    except Exception as exc:
        print(f"Lỗi khi thử Enter: {exc}")
        return 1
