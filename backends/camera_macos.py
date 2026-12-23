from backends import indexed_devices

INFO = "macOS / AVFoundation"
HAS_DISPLAY = True
HINT = "Cấp quyền Camera cho Terminal/IDE trong System Settings > Privacy & Security rồi chạy lại."
DARK_HINT = ""


def discover(limit=None):
    return indexed_devices("AVFOUNDATION", limit)
