"""Chạy trên chính nền tảng đích sau khi cài requirements-build.txt."""

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
NAME = "Tilt-O-Meter"


def asset(repo, name):
    """Kiểm tra tệp tải về bằng digest do GitHub Releases công bố."""
    with urlopen(f"https://api.github.com/repos/AppImage/{repo}/releases/tags/continuous",
                 timeout=30) as response:
        files = json.load(response)["assets"]
    item = next(item for item in files if item["name"] == name)
    path = ROOT / "build" / name
    with urlopen(item["browser_download_url"], timeout=90) as response:
        content = response.read()
    if "sha256:" + hashlib.sha256(content).hexdigest() != item["digest"]:
        raise RuntimeError(f"Không xác minh được {name}")
    path.write_bytes(content)
    path.chmod(0o755)
    return path


def appimage():
    arch = platform.machine()
    tool = os.getenv("APPIMAGETOOL") or asset("appimagetool", f"appimagetool-{arch}.AppImage")
    runtime = os.getenv("APPIMAGETOOL_RUNTIME_FILE") or asset("type2-runtime", f"runtime-{arch}")
    folder = DIST / NAME
    (folder / "AppRun").unlink(missing_ok=True)
    (folder / "AppRun").symlink_to(NAME)
    (folder / "tilt.desktop").write_text(
        "[Desktop Entry]\nType=Application\nName=Tilt-O-Meter\nExec=Tilt-O-Meter\n"
        "Icon=tilt\nCategories=Utility;\nTerminal=false\n", encoding="utf-8")
    from PyQt6.QtGui import QImage
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 64 64">'
        '<rect width="64" height="64" rx="15" fill="#191d23"/>'
        '<path d="M6 32h12l7-19 12 38 8-19h13" fill="none" stroke="#65e5bf" '
        'stroke-width="5" stroke-linejoin="round" stroke-linecap="round"/></svg>')
    if not QImage.fromData(svg.encode(), b"SVG").save(str(folder / "tilt.png")):
        raise RuntimeError("Không tạo được biểu tượng AppImage.")
    subprocess.run([tool, "--appimage-extract-and-run", "--runtime-file", runtime,
                    folder, DIST / f"{NAME}-{arch}.AppImage"], check=True, env={**os.environ, "ARCH": arch})


if __name__ == "__main__":
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                    "distribution/tilt.spec"], cwd=ROOT, check=True)
    if platform.system() == "Linux":
        appimage()
    elif platform.system() == "Darwin":
        subprocess.run(["ditto", "-c", "-k", "--keepParent", DIST / f"{NAME}.app",
                        DIST / f"{NAME}-macOS.zip"], check=True)
