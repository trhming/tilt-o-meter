"""Tệp thay đổi được phải nằm ngoài bộ cài và thư mục tạm của PyInstaller."""

import os
import platform
import sys
from pathlib import Path


def data_root():
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[1]
    system = platform.system()
    if system == "Windows":
        root = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local")
    elif system == "Darwin":
        root = Path.home() / "Library/Application Support"
    else:
        root = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    return root / "Tilt-O-Meter"
