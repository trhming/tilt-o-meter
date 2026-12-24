import platform
from pathlib import Path

root = Path(SPECPATH).parent
system = platform.system()
suffix = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}[system]
hidden = ["backends.camera_" + suffix, "backends.os_" + suffix]
if system == "Windows":
    hidden += ["pynput.keyboard._win32", "pynput.mouse._win32", "pynput._util.win32"]

# Face Landmarker never records audio. Exclude the optional PortAudio bridge
# so loading MediaPipe cannot initialize JACK/ALSA in a frozen process.
a = Analysis([str(root / "distribution" / "launcher.py")], pathex=[str(root)],
             datas=[(str(root / "LICENSE"), ".")],
             hiddenimports=hidden, hookspath=[SPECPATH],
             excludes=["tkinter", "pytest", "IPython", "PyQt5", "PySide6", "sounddevice"])
pyz = PYZ(a.pure)
name = "Tilt-O-Meter"
single = system == "Windows"
exe = EXE(pyz, a.scripts, a.binaries if single else [], a.datas if single else [],
          exclude_binaries=not single, name=name, console=system == "Linux", upx=False)
if not single:
    coll = COLLECT(exe, a.binaries, a.datas, name=name, upx=False)
    if system == "Darwin":
        app = BUNDLE(coll, name=name + ".app", bundle_identifier="io.github.trhming.tiltometer",
                     info_plist={"NSCameraUsageDescription": "Theo dõi thay đổi tư thế trên máy.",
                                 "NSMicrophoneUsageDescription": "Tạm tắt mic khi bạn cho phép."})
