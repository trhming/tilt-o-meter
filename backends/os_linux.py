import os
import shutil
import subprocess
from pathlib import Path


def load_mediapipe():
    # PortAudio có thể bị kẹt khi dò ALSA trong môi trường không có thiết bị âm thanh.
    isolated = not Path("/dev/snd").exists() and "ALSA_CONFIG_PATH" not in os.environ
    if isolated:
        os.environ["ALSA_CONFIG_PATH"] = os.devnull
    try:
        import mediapipe
        return mediapipe
    finally:
        if isolated:
            os.environ.pop("ALSA_CONFIG_PATH", None)


def chime():
    tone = Path("/usr/share/sounds/freedesktop/stereo/complete.oga")
    for tool in ("paplay", "pw-play"):
        if shutil.which(tool) and tone.exists():
            subprocess.run([tool, str(tone)], check=True, timeout=5, stderr=subprocess.DEVNULL)
            return
    print("\a", end="", flush=True)


def _run(*args):
    return subprocess.run(args, capture_output=True, text=True, timeout=2, check=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout.strip()


def mute_mic():
    """Ghi nhớ chính xác nguồn đã thao tác, tránh bật mic khác khi đổi mặc định."""
    import re
    if shutil.which("pactl"):
        try:
            source = _run("pactl", "get-default-source")
            status = _run("pactl", "get-source-mute", source)
        except subprocess.SubprocessError:
            if not shutil.which("wpctl"):
                raise
        else:
            if status == "Mute: yes":
                return None
            if status != "Mute: no" or not source or source.endswith(".monitor"):
                raise RuntimeError("Không xác định được trạng thái mic mặc định.")
            _run("pactl", "set-source-mute", source, "1")
            return lambda: _run("pactl", "set-source-mute", source, "0")

    if not shutil.which("wpctl"):
        raise RuntimeError("Cần pactl hoặc wpctl.")
    def identify(target):
        info = _run("wpctl", "inspect", target)
        node = re.search(r"^id (\d+),", info)
        serial = re.search(r'object\.serial\s*=\s*"(\d+)"', info)
        if not node or not serial:
            raise RuntimeError("Không xác định được ID nguồn PipeWire.")
        return node[1], serial[1]

    node, serial = identify("@DEFAULT_AUDIO_SOURCE@")
    volume = _run("wpctl", "get-volume", node)
    if "[MUTED]" in volume:
        return None
    if not volume.startswith("Volume:"):
        raise RuntimeError("Không đọc được trạng thái mic.")
    _run("wpctl", "set-mute", node, "1")

    def restore():
        if identify(node) != (node, serial):
            raise RuntimeError("Nguồn mic đã thay đổi.")
        _run("wpctl", "set-mute", node, "0")

    return restore


# Trên Hyprland, thêm bind trùng không ngăn lệnh có sẵn (ví dụ mở terminal).
# Chỉ chuyển submap cho lần nhấn Enter. Trả lại submap cũ ngay trong bind.
_STRICT_ENTER = """
    local map = name .. "_enter"
    local previous, listener
    local function resume()
        if previous and hl.get_current_submap() == map then
            hl.dispatch(hl.dsp.submap(previous == "" and "reset" or previous))
        end
        previous = nil
    end
    disconnect = function()
        if listener then listener:remove() end
        resume()
    end
    hl.define_submap(map, function()
        local opts = {ignore_mods = true, dont_inhibit = true}
        for _, code in ipairs({36, 104}) do
            table.insert(handles, assert(hl.bind("code:" .. code, resume, opts)))
        end
    end)
    assert(#handles == 2)
    local switch = hl.dsp.submap(map)
    listener = assert(hl.on("input.keyboard.key", function(code, _, state)
        -- Nếu compositor bỏ qua bind, dọn trước sự kiện tiếp theo.
        if previous then resume() end
        if state ~= 1 or (code ~= 36 and code ~= 104) then return end
        previous = hl.get_current_submap()
        hl.dispatch(switch)
    end))
"""

_STANDARD_ENTER = """
    for _, key in ipairs({"Return", "KP_Enter"}) do
        table.insert(handles, assert(hl.bind(key, function() end)))
    end
"""


def _hyprland(strict=False):
    # Dùng handle riêng để không xóa phím tắt có sẵn. Timer của compositor dự phòng
    # trường hợp ứng dụng bị kill và không chạy được hàm khôi phục.
    import uuid
    name = "_tilt_" + uuid.uuid4().hex
    def evaluate(code):
        result = _run("hyprctl", "eval", code)
        if result != "ok":
            raise RuntimeError(f"Hyprland không áp dụng được bộ chặn Enter. {result[:160]}")

    evaluate(f"""
        local name = "{name}"
        local handles = {{}}
        local disconnect
        local function clear()
            if disconnect then
                disconnect()
                disconnect = nil
            end
            for _, binding in ipairs(handles) do binding:unbind() end
            handles = {{}}
            {name} = nil
        end
        local timer = hl.timer(clear, {{ timeout = 95000, type = "oneshot" }})
        {name} = function() clear() return timer end
        local ok, err = pcall(function()
            {_STRICT_ENTER if strict else _STANDARD_ENTER}
        end)
        if not ok then clear() error(err) end
    """)
    return lambda: evaluate(f"if {name} then {name}() end")


def block_enter(method="auto", *, strict=False):
    from backends.camera_linux import SESSION
    if method != "auto":
        if SESSION != "wayland":
            raise RuntimeError("Chỉ chọn bàn phím evsieve trên Wayland.")
        if not strict:
            raise RuntimeError("evsieve chỉ hỗ trợ Strict.")
        return _Evsieve(method)
    if SESSION == "wayland":
        if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
            return _hyprland(strict)
        raise RuntimeError("Wayland cần Hyprland hỗ trợ Lua hoặc chọn một bàn phím evsieve.")
    if SESSION != "x11":
        raise RuntimeError("Không có phiên X11 hoặc Hyprland.")
    from Xlib import X, XK, display, error
    connection = display.Display()
    try:
        root = connection.screen().root
        for key in ("Return", "KP_Enter"):
            code = connection.keysym_to_keycode(XK.string_to_keysym(key))
            if not code:
                raise RuntimeError(f"Thiếu phím {key}")
            masks = (X.AnyModifier,) if strict else (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)
            for mods in masks:
                failure = error.CatchError(error.BadAccess)
                root.grab_key(code, mods, False, X.GrabModeAsync, X.GrabModeAsync, onerror=failure)
                connection.sync()
                if failure.get_error():
                    raise RuntimeError("Enter đã được ứng dụng khác đăng ký.")
    except Exception:
        connection.close()
        raise
    return connection.close


def _keyboards():
    # Chỉ liệt kê liên kết bàn phím ổn định của udev, không mở các event node.
    devices = {}
    for folder in ("by-id", "by-path"):
        for link in sorted((Path("/dev/input") / folder).glob("*-event-kbd")):
            if link.is_char_device():
                devices.setdefault(link.resolve(), str(link))
    return list(devices.values())


def _evsieve_issue(path):
    if not shutil.which("evsieve") or not shutil.which("timeout"):
        return "Cần evsieve và GNU timeout."
    if path not in _keyboards():
        return "Hãy chọn bàn phím từ /dev/input/by-id hoặc by-path."
    if not os.access(path, os.R_OK) or not os.access("/dev/uinput", os.W_OK):
        return "Thiếu quyền đọc bàn phím hoặc ghi /dev/uinput."
    return ""


def enter_options():
    from importlib.util import find_spec
    from backends.camera_linux import SESSION
    from backends.enter import EnterOption

    if SESSION == "x11":
        issue = "" if find_spec("Xlib") and os.getenv("DISPLAY") else "Thiếu Xlib hoặc DISPLAY."
        return [EnterOption("auto", "X11", issue)]
    if SESSION != "wayland":
        return [EnterOption("auto", "Linux", "Không có phiên đồ họa.")]
    if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
        native = EnterOption("auto", "Hyprland", note="Cần hyprctl eval, hl.bind và hl.timer.",
                             strict_shortcut="Super + Enter")
    else:
        native = EnterOption("auto", "Wayland", "Chọn bàn phím evsieve hoặc dùng Hyprland.")
    keyboards = _keyboards()
    if not keyboards and native.issue:
        native = EnterOption("auto", "Wayland", "Không tìm thấy bàn phím event-kbd cho evsieve.")
    return [native] + [
        EnterOption(path, f"evsieve · {Path(path).name}", _evsieve_issue(path),
                    "Bàn phím này tạm đi qua uinput. Chặn cả tổ hợp có Enter. "
                    "Thả các phím để bắt đầu. Không sử dụng với game cấm thiết bị ảo.",
                    required_mode="strict", mode_hint="evsieve chỉ hỗ trợ Strict.")
        for path in keyboards
    ]


class _Evsieve:
    """Chỉ lọc thiết bị người dùng chọn. Không đưa dữ liệu gõ vào Python."""
    def __init__(self, path):
        issue = _evsieve_issue(path)
        if issue:
            raise RuntimeError(issue)
        # GNU timeout tự kết thúc bộ lọc kể cả khi tiến trình Python bị buộc dừng.
        self.proc = subprocess.Popen([
            "timeout", "--kill-after=2s", "95s", "evsieve",
            "--input", path, "grab=auto", "--block", "key:enter", "key:kpenter", "--output",
        ], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        try:
            self.proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            return
        except BaseException:
            self()
            raise
        raise RuntimeError("evsieve không mở được bàn phím hoặc uinput.")

    def check(self):
        if self.proc.poll() is not None:
            raise RuntimeError("evsieve đã dừng hoặc mất bàn phím.")

    def __call__(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=3)
