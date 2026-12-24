import subprocess


def chime():
    subprocess.run(["afplay", "/System/Library/Sounds/Glass.aiff"], check=True, timeout=5)


def _script(code):
    return subprocess.run(["osascript", "-e", code], timeout=2, check=True,
                          text=True, capture_output=True).stdout.strip()


def _input_id():
    import ctypes as ct
    audio = ct.CDLL("/System/Library/Frameworks/CoreAudio.framework/CoreAudio")
    # kAudioHardwarePropertyDefaultInputDevice, global scope, main element
    address = (ct.c_uint32 * 3)(int.from_bytes(b"dIn ", "big"), int.from_bytes(b"glob", "big"), 0)
    size, device = ct.c_uint32(4), ct.c_uint32()
    if audio.AudioObjectGetPropertyData(1, address, 0, None, ct.byref(size), ct.byref(device)) or not device.value:
        raise RuntimeError("Không xác định được micro mặc định.")
    return device.value


def mute_mic():
    device = _input_id()
    old = int(_script("input volume of (get volume settings)"))
    if old == 0:
        return None
    if not 0 < old <= 100:
        raise RuntimeError("Không đọc được mức âm mic.")
    _script("set volume input volume 0")

    def restore():
        if _input_id() != device:
            raise RuntimeError("Micro mặc định đã đổi. Kiểm tra lại âm lượng đầu vào.")
        _script(f"if input volume of (get volume settings) is 0 then set volume input volume {old}")
    return restore


def enter_options():
    from backends.enter import EnterOption
    try:
        import Quartz as q
    except ImportError:
        return [EnterOption("auto", "macOS", "Thiếu PyObjC Quartz.")]
    missing = [name for fn, name in (("CGPreflightListenEventAccess", "Input Monitoring"),
                                     ("CGPreflightPostEventAccess", "Accessibility"))
               if hasattr(q, fn) and not getattr(q, fn)()]
    issue = "Kiểm tra quyền " + ", ".join(missing) if missing else ""
    return [EnterOption("auto", "macOS · CGEventTap", issue)]


def block_enter(method="auto", *, strict=False):
    if method != "auto":
        raise ValueError("macOS chỉ hỗ trợ CGEventTap.")
    import Quartz as q
    modifiers = q.kCGEventFlagMaskCommand | q.kCGEventFlagMaskControl | q.kCGEventFlagMaskAlternate | q.kCGEventFlagMaskShift
    blocked = set()

    def only_enter(proxy, kind, event, ref):
        if kind not in (q.kCGEventKeyDown, q.kCGEventKeyUp):
            return event
        key = q.CGEventGetIntegerValueField(event, q.kCGKeyboardEventKeycode)
        if key not in (36, 76):
            return event
        if kind == q.kCGEventKeyDown and (strict or not q.CGEventGetFlags(event) & modifiers):
            blocked.add(key)
        if key not in blocked:
            return event
        if kind == q.kCGEventKeyUp:
            blocked.remove(key)
        return None

    mask = (1 << q.kCGEventKeyDown) | (1 << q.kCGEventKeyUp)
    tap = q.CGEventTapCreate(q.kCGSessionEventTap, q.kCGHeadInsertEventTap,
                             q.kCGEventTapOptionDefault, mask, only_enter, None)
    if tap is None:
        raise RuntimeError("Cấp quyền Accessibility và Input Monitoring cho ứng dụng.")
    loop = q.CFRunLoopGetCurrent()
    source = q.CFMachPortCreateRunLoopSource(None, tap, 0)
    q.CFRunLoopAddSource(loop, source, q.kCFRunLoopDefaultMode)
    q.CGEventTapEnable(tap, True)

    def restore():
        q.CGEventTapEnable(tap, False)
        q.CFRunLoopRemoveSource(loop, source, q.kCFRunLoopDefaultMode)
        q.CFMachPortInvalidate(tap)
    def check():
        if not q.CGEventTapIsEnabled(tap):
            raise RuntimeError("macOS đã vô hiệu hóa bộ lọc Enter. Kiểm tra quyền Accessibility.")
    restore.check = check
    return restore


def pump():
    import Quartz as q
    q.CFRunLoopRunInMode(q.kCFRunLoopDefaultMode, 0.01, False)
