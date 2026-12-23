#!/usr/bin/env python3
"""Khởi động Tilt-O-Meter, tự chuẩn bị thư viện nếu máy chưa có."""

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV = ROOT / ".venv"
SYSTEM = platform.system()
TARGETS = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}


def ready(python, gui, tracking):
    imports = "import cv2, numpy"
    if SYSTEM != "Linux":
        imports += ", cv2_enumerate_cameras"
    if SYSTEM == "Windows":
        imports += ", pycaw; import importlib.util, sys; sys.exit(1) if not importlib.util.find_spec('pynput') else None"
    elif SYSTEM == "Darwin":
        imports += ", Quartz"
    elif os.getenv("XDG_SESSION_TYPE") == "x11":
        imports += ", Xlib"
    if gui:
        imports += "; from PyQt6 import QtWidgets, QtSvg"
    if tracking:
        imports += "; import sys, importlib.util; sys.exit(importlib.util.find_spec('mediapipe') is None)"
    return subprocess.run([str(python), "-c", imports], stderr=subprocess.DEVNULL).returncode == 0


def environment(gui, tracking):
    python = ENV / ("Scripts/python.exe" if SYSTEM == "Windows" else "bin/python")
    if not ENV.exists() and ready(sys.executable, gui, tracking):
        return sys.executable
    if ENV.exists() and not (ENV / "pyvenv.cfg").is_file():
        raise RuntimeError(f"{ENV} đã tồn tại nhưng không phải môi trường Python.")
    if not python.is_file():
        print("Đang tạo môi trường Python trong .venv ...", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(ENV)], check=True)
    if not ready(python, gui, tracking):
        requirements = ROOT / f"requirements-{TARGETS[SYSTEM]}.txt"
        print(f"Đang cài thư viện từ {requirements.name} ...", flush=True)
        command = [str(python), "-m", "pip", "install", "--disable-pip-version-check",
                   "-r", str(requirements)]
        if gui:
            command.extend(["-r", str(ROOT / "requirements-gui.txt")])
        subprocess.run(command, check=True)
        if not ready(python, gui, tracking):
            raise RuntimeError("Không nạp được thư viện. Kiểm tra các gói đã cài trong .venv.")
    return str(python)


def main():
    if sys.version_info < (3, 9) or SYSTEM not in TARGETS:
        raise RuntimeError("Cần Python 3.9+ trên Linux, macOS hoặc Windows.")
    args = sys.argv[1:]
    display = SYSTEM != "Linux" or os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")
    if display and not {"--once", "--headless", "--debug", "--gui", "--check-enter", "--test-enter"}.intersection(args):
        args.append("--gui")
    tracking = not {"--camera-only", "--check-enter", "--test-enter"}.intersection(args) and (
        "--once" not in args or "--face-model" in args)
    python = environment("--gui" in args, tracking)
    command = [python, str(ROOT / "main.py"), *args]
    if SYSTEM == "Windows":
        return subprocess.call(command)
    os.execv(python, command)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Không thể khởi động: {exc}\nKiểm tra Python, venv và kết nối mạng khi cài lần đầu.")
