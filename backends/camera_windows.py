from backends import indexed_devices

INFO = "Windows / MSMF + DirectShow"
HAS_DISPLAY = True
HINT = "Kiểm tra Camera Privacy và ứng dụng khác. ESS có thể giới hạn camera IR Windows Hello."
DARK_HINT = ""


def discover(limit=None):
    return indexed_devices("MSMF", limit) + indexed_devices("DSHOW", limit)
