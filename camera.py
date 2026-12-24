"""Kiểm tra chất lượng, chọn nguồn, theo dõi và trả ảnh RGB cho pipeline."""

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import config
from backends import Device
from backends.stream import Stream, fit_frame
from probe_cameras import Monochrome, check_color_format, frame_metrics

log = logging.getLogger("camera")


def color_frame(frame, fmt):
    check_color_format(fmt)
    if frame.ndim == 2 or frame.shape[2] == 1:
        raise Monochrome("khung hình chỉ có một kênh")
    if frame.shape[2] not in (3, 4):
        raise ValueError(f"định dạng ảnh chưa hỗ trợ: {frame.shape}")
    if frame.dtype == np.uint16:
        return cv2.convertScaleAbs(frame, alpha=255 / 65535)
    if frame.dtype != np.uint8:
        raise ValueError(f"kiểu ảnh chưa hỗ trợ: {frame.dtype}")
    return frame


@dataclass
class Choice:
    device: Device
    fmt: str
    size: tuple
    fps: float
    score: int
    face: bool

    @property
    def rank(self):
        return self.face, self.fps >= config.MIN_FPS, self.score


def usable(level, contrast):
    return config.MIN_BRIGHTNESS <= level <= config.MAX_BRIGHTNESS and contrast >= config.MIN_CONTRAST


def assess(stream, device, face_check=None):
    stream.read(config.OPEN_TIMEOUT)
    for _ in range(config.WARMUP - 1):
        stream.read()
    samples, levels, chromas, contrasts = [], [], [], []
    for i in range(config.SAMPLES):
        stamp, raw, fmt, size = stream.read()
        if i == 0:
            first = stamp
        frame = color_frame(fit_frame(raw), fmt)
        level, chroma, _ = frame_metrics(frame)
        levels.append(level)
        chromas.append(chroma)
        contrasts.append(cv2.cvtColor(frame[::4, ::4], cv2.COLOR_BGR2GRAY).std())
        if i in (0, config.SAMPLES // 2, config.SAMPLES - 1):
            samples.append(frame)

    fps = (config.SAMPLES - 1) / max(stamp - first, 1e-6)
    level, contrast = np.median(levels), np.median(contrasts)
    if not usable(level, contrast):
        raise ValueError(f"ảnh tối, cháy sáng hoặc ít tương phản (sáng={level:.1f}, σ={contrast:.1f})")
    if max(chromas) == 0:
        raise Monochrome("các kênh màu giống hệt nhau")
    if all(np.array_equal(samples[0], image) for image in samples[1:]):
        raise ValueError("khung hình đứng")
    face = False
    if face_check:
        face = sum(bool(face_check(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))) for image in samples) >= 2
    w = config.WEIGHTS
    score = w["light"] + w["fps"] * (fps >= config.FPS * 0.95) + w["face"] * face
    result = Choice(device, fmt, size, fps, int(score), face)
    log.info("%s | RGB %sx%s %s | %.1f FPS | sáng %.1f | điểm %d%s",
             device, *size, fmt, fps, level, score,
             " | thấy mặt" if face else "")
    return result


def signature(devices):
    # Không lưu tên người dùng, đường dẫn USB hoặc ảnh vào cache.
    return hashlib.sha256(repr(devices).encode()).hexdigest()


class CameraManager:
    def __init__(self, backend, index=None, rescan=False, limit=None,
                 face_check=None, cache=config.CACHE, stream_factory=Stream, rgb_size=None):
        self.backend, self.index, self.limit = backend, index, limit
        self.cache = Path(cache) if index is None else None
        self.rgb_size = rgb_size
        self.use_cache = not rescan
        self.face_check = face_check
        self.open_stream = stream_factory
        self.excluded = set()
        self.stream = self.choice = None
        self.devices = []
        self.generation = 0

    def _cached(self, devices):
        if not self.use_cache or not self.cache:
            return None
        try:
            data = json.loads(self.cache.read_text(encoding="utf-8"))
            if (data["mode"] == "rgb" and data["inventory"] == signature(devices)
                    and data["face_check"] == bool(self.face_check)):
                for device in devices:
                    if signature(device) == data["device"]:
                        return device, data
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _save(self, devices):
        if not self.cache:
            return
        tmp = self.cache.with_suffix(f".{os.getpid()}.tmp")
        c = self.choice
        data = dict(inventory=signature(devices), device=signature(c.device),
                    backend=c.device.backend, index=c.device.index, mode="rgb",
                    fourcc=c.fmt, resolution=c.size, fps=round(c.fps, 1),
                    face_check=bool(self.face_check), face=c.face)
        try:
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            tmp.replace(self.cache)
        except OSError as exc:
            log.warning("Không lưu được cache: %s", exc)

    def close(self):
        if self.stream:
            self.stream.close()
        self.stream = self.choice = None

    def _try(self, device, size=None):
        self.close()
        if device in self.excluded:
            return None
        try:
            self.stream = self.open_stream(device, rgb_size=size) if size else self.open_stream(device)
            self.choice = assess(self.stream, device, self.face_check)
            return self.choice
        except (OSError, ValueError, cv2.error) as exc:
            self.close()
            log.warning("Bỏ qua %s: %s", device, exc)
            if isinstance(exc, Monochrome):
                self.excluded.add(device)
                self.devices = [d for d in self.devices if d != device]
            return None

    def connect(self, failed=None):
        self.close()
        inventory = self.backend.discover(self.limit)
        self.excluded.intersection_update(inventory)
        self.devices = devices = [d for d in inventory if not d.infrared and d not in self.excluded]
        if isinstance(self.index, Device):
            devices = [d for d in devices if d == self.index]
        elif self.index is not None:
            devices = [d for d in devices if d.index == self.index]
        cached = self._cached(devices) if not failed else None
        self.use_cache = False
        candidates = []
        if cached:
            device, data = cached
            cached_hd = self.rgb_size and data.get("resolution") == list(self.rgb_size)
            choice = self._try(device, self.rgb_size if cached_hd else None)
            if (choice and choice.face == data.get("face")
                    and choice.fmt == data.get("fourcc") and list(choice.size) == data.get("resolution")
                    and choice.fps >= config.MIN_FPS):
                log.info("Đã kiểm tra lại camera trong cache.")
                if self._activate(devices, cached_hd):
                    return True
            if cached_hd:
                cached = None  # Nếu chế độ HD lỗi, vẫn thử camera ở cấu hình gốc.
            elif self.choice:
                candidates.append(self.choice)

        # Mở tuần tự vì MSMF và DSHOW có thể cùng trỏ tới một camera vật lý.
        for device in devices:
            if device == failed or (cached and device == cached[0]):
                continue
            choice = self._try(device)
            if choice:
                candidates.append(choice)
        for candidate in sorted(candidates, key=lambda c: c.rank, reverse=True):
            if self.choice is candidate or self._try(candidate.device):
                if self._activate(devices):
                    return True
        self.close()
        return False

    def _open_rgb_preview(self):
        base = self.choice
        for size in sorted(config.RGB_SIZES.values(), reverse=True):
            if size > self.rgb_size:
                continue
            trial = self._try(base.device, size)
            if not trial:
                continue
            # Kích thước được xác nhận bằng frame, không dựa vào kết quả cap.set().
            if (trial.fps >= config.MIN_FPS and (trial.face or not base.face)
                    and trial.size[0] >= size[0] and trial.size[1] >= size[1]):
                return True
            log.info("RGB %sx%s không đạt yêu cầu, thử mức thấp hơn.", *size)
        log.warning("Không dùng được HD ổn định. Quay lại cấu hình gốc của webcam.")
        return self._try(base.device) is not None

    def _activate(self, devices, cached_hd=False):
        if self.rgb_size and not cached_hd and not self._open_rgb_preview():
            return False
        self.generation += 1
        self._previous = self._bad_since = None
        self._save(devices)
        log.info("Đã chọn %s | RGB | phiên %d", self.choice.device, self.generation)
        return True

    def read(self):
        stamp, raw, fmt, size = self.stream.read()
        if fmt != self.choice.fmt or size != self.choice.size:
            raise OSError("định dạng camera thay đổi")
        frame = color_frame(raw, fmt)
        sample = cv2.cvtColor(frame[::4, ::4], cv2.COLOR_BGR2GRAY)
        bad = not usable(sample.mean(), sample.std()) or np.array_equal(self._previous, sample)
        self._previous = sample.copy()
        if bad:
            if self._bad_since is None:
                self._bad_since = stamp
            if stamp - self._bad_since >= config.BAD_SECONDS:
                raise OSError("ảnh tối, thiếu tương phản hoặc đứng liên tục")
        else:
            self._bad_since = None
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
