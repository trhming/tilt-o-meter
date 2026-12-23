from backends import indexed_devices

INFO = "Windows / MSMF + DirectShow"
HAS_DISPLAY = True
HINT = "Kiểm tra Camera Privacy và ứng dụng khác."


def discover(limit=None):
    return indexed_devices("MSMF", limit) + indexed_devices("DSHOW", limit)
