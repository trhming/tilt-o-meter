import os
from pathlib import Path

from backends import Device
from probe_cameras import linux_devices

SESSION = os.getenv("XDG_SESSION_TYPE") or (
    "wayland" if os.getenv("WAYLAND_DISPLAY") else "x11" if os.getenv("DISPLAY") else "headless"
)
HAS_DISPLAY = bool(os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY"))
INFO = f"Linux / {SESSION} / V4L2"
HINT = "Kiểm tra /dev/video*, quyền truy cập và ứng dụng đang giữ camera."
DARK_HINT = "Với IR, kiểm tra linux-enable-ir-emitter. Ứng dụng không tự bật đèn."


def prepare_gui():
    # Một số wheel OpenCV đặt đường dẫn plugin Qt 5 riêng, xung đột với PyQt6.
    for key in ("QT_QPA_PLATFORM_PLUGIN_PATH", "QT_QPA_FONTDIR"):
        if "/cv2/qt/" in os.environ.get(key, ""):
            os.environ.pop(key)


def discover(limit=None):
    # Ưu tiên ID USB, sau đó mới dùng cổng vật lý làm gợi ý nhận dạng.
    links = {}
    for folder in ("by-id", "by-path"):
        for link in sorted((Path("/dev/v4l") / folder).glob("*")):
            links.setdefault(str(link.resolve()), str(link))
    return [Device("V4L2", path, name, links.get(path, "")) for path, name in linux_devices()]
