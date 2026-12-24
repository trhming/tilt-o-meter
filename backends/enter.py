"""Đánh giá điều kiện có sẵn mà không chặn phím hoặc mở bàn phím."""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class EnterOption:
    key: str
    name: str
    issue: str = ""
    note: str = ""
    required_mode: str = ""
    mode_hint: str = ""
    strict_shortcut: str = "Ctrl + Enter"

    def for_mode(self, mode):
        if self.required_mode and self.required_mode != mode:
            return replace(self, issue=self.mode_hint)
        return self

    @property
    def description(self):
        return f"{self.name} · {self.issue or 'Chưa thử chặn'}"


def options(backend, selected="auto", mode="standard"):
    methods = backend.enter_options()
    if selected not in {m.key for m in methods}:
        methods.append(EnterOption(selected, "Chặn Enter", "Không tìm thấy phương thức hoặc thiết bị đã chọn."))
    return [m.for_mode(mode) for m in methods] if mode else methods


def activate(backend, method, mode):
    if mode == "strict":
        return backend.block_enter(method, strict=True)
    return backend.block_enter() if method == "auto" else backend.block_enter(method)


def test_enter(backend, selected, mode="standard"):
    """Thử ngắn theo yêu cầu rõ ràng của người dùng, không dùng camera hay mic."""
    import time
    if selected.issue:
        print(selected.issue)
        return 1
    print(f"{selected.name} · {mode.title()} · {selected.note}", flush=True)
    print("Sắp chặn Enter 3 giây. Thả các phím. Ctrl+C để hủy.", flush=True)
    try:
        time.sleep(1)
        release = activate(backend, selected.key, mode)
        try:
            shortcut = selected.strict_shortcut if mode == "strict" else "Enter"
            print(f"Đã đăng ký bộ lọc. Hãy thử {shortcut} trong ô văn bản trống.", flush=True)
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
