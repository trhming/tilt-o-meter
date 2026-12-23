"""Điểm vào duy nhất cho các backend camera của ứng dụng."""

import platform
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Union

import cv2

from probe_cameras import check_color_format, fourcc, ir_name, video_sources


@dataclass(frozen=True)
class Device:
    backend: str
    source: Union[int, str]
    name: str = ""
    uid: str = ""

    @property
    def infrared(self):
        return ir_name(self.name) or ir_name(self.uid)

    @property
    def index(self):
        if isinstance(self.source, int):
            return self.source
        return int(Path(self.source).name.removeprefix("video"))

    def __str__(self):
        return f"{self.backend} {self.source} {self.name}".strip()


def _platform_module(prefix):
    module = {"Linux": "linux", "Windows": "windows", "Darwin": "macos"}.get(platform.system())
    if not module:
        raise RuntimeError(f"Hệ điều hành chưa hỗ trợ: {platform.system()}")
    return import_module(f"backends.{prefix}_{module}")


def current():
    return _platform_module("camera")


def system_tools():
    return _platform_module("os")


def indexed_devices(backend, limit):
    return [Device(backend, *info) for info in video_sources(backend, limit)]


def open_camera(device, rgb_size=None):
    if device.infrared:
        raise ValueError("Chỉ sử dụng webcam RGB.")
    cap = cv2.VideoCapture(device.source, getattr(cv2, "CAP_" + device.backend))
    try:
        if not cap.isOpened():
            raise OSError("không mở được camera")
        fmt = fourcc(cap.get(cv2.CAP_PROP_FOURCC))
        check_color_format(fmt)
        if rgb_size:
            # Chỉ yêu cầu HD sau khi luồng mặc định đã được xác nhận là RGB.
            if device.backend in ("V4L2", "DSHOW"):
                cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, rgb_size[0])
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, rgb_size[1])
            fmt = fourcc(cap.get(cv2.CAP_PROP_FOURCC))
            check_color_format(fmt)
        return cap, fmt
    except Exception:
        cap.release()
        raise
