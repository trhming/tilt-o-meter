#!/usr/bin/env python3
"""Quét webcam RGB cục bộ. Chỉ lưu ảnh khi có --save. Xem --help để biết tùy chọn."""

import argparse
import multiprocessing as mp
import os
import platform
import re
import sys
import time
from pathlib import Path

# Windows có thể dùng code page cũ khi chuyển hướng log sang tệp.
if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

try:
    import cv2
    import numpy as np
except ImportError as exc:
    raise SystemExit(f"{exc}\nCài bằng: python -m pip install opencv-python numpy")

BACKENDS = {
    "Windows": ("MSMF", "DSHOW"),
    "Linux": ("V4L2",),
    "Darwin": ("AVFOUNDATION",),
}
MONO = {"GREY", "Y8", "Y800", "Y10", "Y12", "Y16", "L8", "L16"}


class Monochrome(ValueError):
    """Nguồn đơn sắc không dùng được cho chế độ RGB."""


def _read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def linux_devices(dev=Path("/dev"), sysfs=Path("/sys/class/video4linux"), udev=Path("/run/udev/data")):
    paths = [p for p in dev.glob("video*") if p.name[5:].isdigit()]
    for path in sorted(paths, key=lambda p: int(p.name[5:])):
        node = sysfs / path.name
        name = _read(node / "name")
        # V4L2 có thể cắt ngắn tên ngay trước chữ IR trên webcam USB kép.
        interface = _read(node / "device/interface")
        if ir_name(name) or ir_name(interface):
            continue
        number = _read(node / "dev")
        if re.fullmatch(r"\d+:\d+", number):
            props = _read(udev / f"c{number}")
            caps = re.search(r"^E:ID_V4L_CAPABILITIES=(.*)$", props, re.M)
            if caps and ":capture:" not in caps[1]:
                continue
        yield str(path), interface or name


def video_sources(backend, limit):
    """Giữ tên thiết bị để lọc trước khi mở, kể cả khi có --limit."""
    api = getattr(cv2, "CAP_" + backend)
    sources = None
    try:
        from cv2_enumerate_cameras import enumerate_cameras
        sources = [(d.index, d.name or "", d.path or "") for d in enumerate_cameras(api)]
    except ImportError:
        pass
    except (AttributeError, OSError, RuntimeError, cv2.error) as exc:
        print(f"  Không lấy được ID thiết bị ({exc}).")
    if sources is None:
        try:
            enum = getattr(cv2.videoio_registry, "enumerateDevices", None)
            if enum:
                sources = [(d.cam_idx, d.cam_name or "", "") for d in enum(api)]
        except (ImportError, AttributeError, OSError, RuntimeError, cv2.error) as exc:
            print(f"  Không lấy được danh sách thiết bị ({exc}).")
    if sources is None:
        print("  Thiếu thông tin thiết bị. Cài cv2-enumerate-cameras để lọc IR trước khi mở.")
        return []
    return [(i, name, uid) for i, name, uid in sources
            if (limit is None or i < limit) and not ir_name(name) and not ir_name(uid)]


def devices(backend, limit):
    if backend == "V4L2":
        return list(linux_devices())
    return [(index, name) for index, name, _ in video_sources(backend, limit)]


def fourcc(value):
    if not np.isfinite(value) or value in (0, -1):
        return "N/A"
    number = int(value) & 0xFFFFFFFF
    code = number.to_bytes(4, "little").rstrip(b" \0")
    if code and all(32 <= byte <= 126 for byte in code):
        return code.decode("ascii")
    return f"0x{number:08X}"


def ir_name(name):
    return bool(re.search(r"(?<![a-z])(?:nir|ir|infra[-_ ]?red|ircam(?:era)?|depth|monochrome)(?![a-z])",
                          name or "", re.I))


def check_color_format(fmt):
    if fmt in MONO:
        raise Monochrome(f"định dạng đơn sắc {fmt}")


def frame_metrics(frame):
    channels = 1 if frame.ndim == 2 else frame.shape[2]
    if channels not in (1, 3, 4) or frame.dtype not in (np.uint8, np.uint16):
        raise ValueError(f"Định dạng chưa hỗ trợ: {frame.shape}, {frame.dtype}")
    if channels == 1:
        raise Monochrome("khung hình chỉ có một kênh")
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # Độ chênh giữa kênh sáng nhất và tối nhất, quy về thang 0..255.
    sample = frame[::8, ::8, :3]
    chroma = np.ptp(sample, axis=2).mean() * 255.0 / np.iinfo(frame.dtype).max
    return cv2.mean(gray)[0], chroma, channels


def measure(cap):
    # Bỏ qua lúc camera khởi động và tự chỉnh phơi sáng.
    for _ in range(5):
        cap.read()
    levels, colors = [], []
    first = last = time.perf_counter()
    for _ in range(36):
        ok, image = cap.read()
        if not ok or image is None or not image.size:
            continue
        last = time.perf_counter()
        if not levels:
            first = last
        frame = image
        level, color, channels = frame_metrics(frame)
        levels.append(level)
        colors.append(color)
        if len(levels) >= 24 or last - first >= 3:
            break
    if not levels:
        raise RuntimeError("Không đọc được khung hình.")
    fps = (len(levels) - 1) / (last - first) if last > first else None
    if max(colors) == 0:
        raise Monochrome("các kênh màu giống hệt nhau")
    return frame, channels, np.mean(levels), np.median(colors), fps, len(levels)


def snapshot(frame, label, args):
    if args.save:
        try:
            path = args.save / f"{label}_{time.time_ns()}.png"
            ok, data = cv2.imencode(".png", frame)
            if not ok:
                raise OSError("PNG encoding failed")
            with path.open("xb") as file:
                file.write(data)
            print(f"  PNG: {path}", flush=True)
        except (OSError, cv2.error) as exc:
            print(f"  Không lưu được ảnh: {exc}")
    if args.show:
        try:
            if frame.dtype == np.uint16:
                frame = cv2.normalize(frame, None, 0, 255, cv2.NORM_MINMAX, cv2.CV_8U)
            cv2.imshow(label, frame)
            cv2.waitKey(3000)
            cv2.destroyAllWindows()
        except cv2.error as exc:
            print(f"  Không mở được cửa sổ: {exc}")


def probe(backend, source, args):
    cv2.setNumThreads(1)
    try:
        cap = cv2.VideoCapture(source, getattr(cv2, "CAP_" + backend))
        try:
            if not cap.isOpened():
                raise RuntimeError("Không mở được thiết bị.")
            fmt = fourcc(cap.get(cv2.CAP_PROP_FOURCC))
            check_color_format(fmt)
            frame, channels, level, chroma, fps, count = measure(cap)
        finally:
            cap.release()
    except (cv2.error, OSError, RuntimeError, ValueError) as exc:
        print(f"  SKIP: {exc}")
        raise SystemExit(1)

    height, width = frame.shape[:2]
    maximum = np.iinfo(frame.dtype).max
    dark = level < 0.07 * maximum
    speed = f"{fps:.1f}" if fps else "N/A"
    print(f"  RGB | {width}x{height} | FOURCC={fmt} | "
          f"{frame.itemsize * 8}-bit/kênh x {channels} ({frame.dtype})")
    print(f"  brightness={level:.2f}/{maximum} | chroma={chroma:.2f}/255 | "
          f"FPS~{speed} ({count} frames)", flush=True)
    if dark:
        print("  Mức sáng thấp. Kiểm tra ánh sáng, nắp che và dải giá trị của cảm biến.")
    snapshot(frame, f"{backend}_{Path(str(source)).name}", args)


def run_probe(backend, source, args):
    # Tách tiến trình vì một số driver có thể treo ngay trong open() hoặc read().
    process = mp.get_context("spawn").Process(target=probe, args=(backend, source, args))
    process.start()
    try:
        process.join(args.timeout + (3 if args.show else 0))
        if process.is_alive():
            print("  SKIP: Quá thời gian chờ.")
            return False
        if process.exitcode not in (0, 1):
            print(f"  SKIP: Tiến trình dừng với mã {process.exitcode}.")
        return process.exitcode == 0
    finally:
        if process.is_alive():
            process.kill()
            process.join()
        process.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="Xem mỗi ảnh 3 giây, nhấn phím để bỏ qua.")
    parser.add_argument("--save", type=Path, metavar="DIR", help="Lưu một PNG cho mỗi luồng đọc được.")
    parser.add_argument("--limit", type=int, metavar="N", help="Windows/macOS: chỉ xét index 0..N-1.")
    parser.add_argument("--timeout", type=int, default=15, help="Số giây chờ mỗi thiết bị (mặc định 15).")
    args = parser.parse_args()
    if args.timeout < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--timeout và --limit phải là số nguyên dương.")
    system = platform.system()
    if system not in BACKENDS:
        parser.error(f"Chưa hỗ trợ {system}.")
    print(f"OS={system} {platform.release()} ({platform.version()}) | OpenCV={cv2.__version__}")
    if system == "Linux":
        session = os.getenv("XDG_SESSION_TYPE")
        if not session:
            session = "x11" if os.getenv("DISPLAY") else "headless"
            if os.getenv("WAYLAND_DISPLAY"):
                session = "wayland"
        print(f"Session={session} | Quét /dev/video*")
        if args.show and not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
            print("Không có màn hình, bỏ qua --show.")
            args.show = False
    elif system == "Windows":
        print("MSMF trước, sau đó DirectShow. Hai backend có thể thấy cùng một camera.")
    else:
        print("Nếu thiếu quyền: System Settings > Privacy & Security > Camera, cho phép Terminal/IDE rồi chạy lại.")
    if args.save:
        try:
            args.save.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            parser.error(str(exc))

    total = success = 0
    for backend in BACKENDS[system]:
        print(f"\nBackend=CAP_{backend}")
        for source, name in devices(backend, args.limit):
            print(f"[{backend} {source}] {name}", flush=True)
            total += 1
            success += run_probe(backend, source, args)
    print(f"\nĐọc được {success}/{total} luồng webcam đã thử.")
    if not success:
        print("Kiểm tra kết nối, quyền camera và ứng dụng khác đang sử dụng thiết bị.")
    return 0 if success else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
