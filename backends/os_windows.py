def chime():
    import winsound
    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)


def mute_mic():
    import comtypes
    from pycaw.pycaw import AudioUtilities

    comtypes.CoInitialize()
    try:
        mic = AudioUtilities.GetMicrophone()
        endpoint = AudioUtilities.CreateDevice(mic).EndpointVolume
        if endpoint.GetMute():
            comtypes.CoUninitialize()
            return None
        endpoint.SetMute(1, None)
    except Exception:
        comtypes.CoUninitialize()
        raise

    def restore():
        endpoint.SetMute(0, None)
        comtypes.CoUninitialize()
    return restore


def block_enter(method="auto", *, strict=False):
    if method == "hook":
        return _EnterHook(strict)
    if strict:
        raise RuntimeError("Strict cần chọn Windows · Bộ lọc Enter.")
    if method != "auto":
        raise ValueError("Windows chỉ hỗ trợ auto hoặc hook.")
    # Chỉ đăng ký VK_RETURN không kèm phím bổ trợ, không cài hook bàn phím.
    import ctypes
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 0x54A1, 0x4000, 0x0D):
        raise RuntimeError("Windows không cho đăng ký Enter.")

    def restore():
        if not user32.UnregisterHotKey(None, 0x54A1):
            raise RuntimeError("Windows không gỡ được phím tắt.")
    return restore


def pump():
    import ctypes
    from ctypes import wintypes
    msg = wintypes.MSG()
    while ctypes.windll.user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):
        pass


def enter_options():
    from importlib.util import find_spec
    from backends.enter import EnterOption
    return [
        EnterOption("auto", "Windows · RegisterHotKey", required_mode="standard",
                    mode_hint="Strict cần chọn Windows · Bộ lọc Enter."),
        EnterOption("hook", "Windows · Bộ lọc Enter",
                    "" if find_spec("pynput") else "Cần cài pynput.",
                    "WH_KEYBOARD_LL chỉ trong thời gian chặn. Tránh dùng với game cấm hook."),
    ]


class _ReturnFilter:
    """Chỉ giữ trạng thái hai phím Return. Không chuyển phím cho callback nhập liệu."""
    def __init__(self, is_modified, suppress):
        self.modified = is_modified
        self.suppress = suppress
        self.blocked = set()

    def __call__(self, msg, data):
        if data.vkCode != 0x0D:
            return False
        key = data.flags & 1  # LLKHF_EXTENDED phân biệt Enter trên bàn phím số
        if msg in (0x100, 0x104):
            if key not in self.blocked and not self.modified():
                self.blocked.add(key)
            if key in self.blocked:
                self.suppress()
        elif msg in (0x101, 0x105) and key in self.blocked:
            self.blocked.remove(key)
            self.suppress()
        return False


class _EnterHook:
    def __init__(self, strict):
        import ctypes
        from pynput.keyboard import Listener

        def modified():
            return not strict and any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000
                       for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C))

        only_enter = _ReturnFilter(modified, lambda: self.listener.suppress_event())
        self.listener = Listener(win32_event_filter=only_enter, suppress=False)
        self.listener.start()
        try:
            self.listener.wait()
            self.check()
        except BaseException:
            self.listener.stop()
            raise

    def check(self):
        if not self.listener.is_alive():
            raise RuntimeError("Bộ lọc Enter trên Windows đã dừng.")

    def __call__(self):
        self.listener.stop()
        self.listener.join(timeout=1)
        if self.listener.is_alive():
            raise RuntimeError("Chưa dừng được bộ lọc Enter.")
