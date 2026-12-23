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
from probe_cameras import MONO, frame_metrics, ir_name

log = logging.getLogger("camera")


def to_byte(frame, fmt):
    if frame.dtype == np.uint8:
        return frame
    if frame.dtype != np.uint16:
        raise ValueError(f"kiểu ảnh chưa hỗ trợ: {frame.dtype}")
    bits = {"Y10": 10, "Y12": 12}.get(fmt, 16)
    return cv2.convertScaleAbs(frame, alpha=255 / (2**bits - 1))


def gray(frame):
    if frame.ndim == 2 or frame.shape[2] == 1:
        return frame.reshape(frame.shape[:2])
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


class Preprocessor:
    def __init__(self):
        self.clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

    def rgb(self, frame, mode):
        if mode == "ir":
            return cv2.cvtColor(self.clahe.apply(gray(frame)), cv2.COLOR_GRAY2RGB)
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


@dataclass
class Choice:
    device: Device
    mode: str
    fmt: str
    size: tuple
    fps: float
    score: int
    face: bool

    @property
    def rank(self):
        # Ưu tiên mặt và luồng đáp ứng mục tiêu thời gian thực trước điểm IR.
        return self.face, self.fps >= config.MIN_FPS, self.score


class LowQuality(ValueError):
    """Tín hiệu thiếu sáng hoặc độ tương phản quá thấp."""


def usable(level, contrast):
    return config.MIN_BRIGHTNESS <= level <= config.MAX_BRIGHTNESS and contrast >= config.MIN_CONTRAST


def assess(stream, device, processor, face_check=None, mode="auto"):
    stream.read(config.OPEN_TIMEOUT)
    for _ in range(config.WARMUP - 1):
        stream.read()
    samples, levels, chromas, contrasts = [], [], [], []
    for i in range(config.SAMPLES):
        stamp, raw, fmt, size = stream.read()
        if i == 0:
            first = stamp
        frame = to_byte(fit_frame(raw), fmt)
        level, chroma, channels = frame_metrics(frame)
        levels.append(level)
        chromas.append(chroma)
        contrasts.append(gray(frame)[::4, ::4].std())
        if i in (0, config.SAMPLES // 2, config.SAMPLES - 1):
            samples.append(frame)

    fps = (config.SAMPLES - 1) / max(stamp - first, 1e-6)
    level, color, contrast = (float(np.median(values)) for values in (levels, chromas, contrasts))
    if not usable(level, contrast):
        raise LowQuality(f"ảnh tối, cháy sáng hoặc ít tương phản (sáng={level:.1f}, σ={contrast:.1f})")
    if all(np.array_equal(samples[0], image) for image in samples[1:]):
        raise ValueError("khung hình đứng")
    named = ir_name(device.name)
    mono = fmt in MONO or channels == 1
    # Ảnh BGR ít màu có thể chỉ là webcam đang ở trong phòng tối.
    infrared = mono or (named and color < 6)
    if mode == "ir" and color <= 1.5:
        infrared = True
    kind = "ir" if infrared else "rgb"
    if mode != "auto" and mode != kind:
        raise ValueError(f"không khớp chế độ {mode.upper()}")

    face = False
    if face_check:
        face = sum(bool(face_check(processor.rgb(image, kind))) for image in samples) >= 2
    w = config.WEIGHTS
    score = w["light"] + w["fps"] * (fps >= config.FPS * 0.95) + w["face"] * face
    if infrared:
        score += w["ir_name"] * named + w["mono"] * mono + w["grayscale"] * (color <= 1.5)
    result = Choice(device, kind, fmt, size, fps, int(score), face)
    log.info("%s | %s? %sx%s %s | %.1f FPS | sáng %.1f | điểm %d%s",
             device, kind.upper(), *size, fmt, fps, level, score,
             " | thấy mặt" if face else "")
    return result


def signature(devices):
    # Không lưu tên người dùng, đường dẫn USB hoặc ảnh vào cache.
    return hashlib.sha256(repr(devices).encode()).hexdigest()


class CameraManager:
    def __init__(self, backend, mode="auto", index=None, rescan=False, limit=None,
                 face_check=None, cache=config.CACHE, stream_factory=Stream, rgb_size=None):
        self.backend, self.mode, self.index, self.limit = backend, mode, index, limit
        self.cache = Path(cache) if mode == "auto" and index is None else None
        self.rgb_size = rgb_size
        self.use_cache = not rescan
        self.face_check = face_check
        self.open_stream = stream_factory
        self.processor = Preprocessor()
        self.stream = self.choice = None
        self.devices = []
        self.generation = 0

    def _cached(self, devices):
        if not self.use_cache or not self.cache:
            return None
        try:
            data = json.loads(self.cache.read_text(encoding="utf-8"))
            if data["inventory"] == signature(devices) and data["face_check"] == bool(self.face_check):
                for device in devices:
                    if signature(device) == data["device"]:
                        # Khi IR bị khóa tạm thời, thử lại vào lần khởi động sau.
                        if data.get("mode") == "rgb" and any(ir_name(d.name) for d in devices):
                            return None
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
                    backend=c.device.backend, index=c.device.index, mode=c.mode,
                    fourcc=c.fmt, resolution=c.size, fps=round(c.fps, 1),
                    face_check=bool(self.face_check), face=c.face)
        try:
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
        try:
            self.stream = self.open_stream(device, rgb_size=size) if size else self.open_stream(device)
            self.choice = assess(self.stream, device, self.processor, self.face_check, self.mode)
            return self.choice
        except (OSError, ValueError, cv2.error) as exc:
            self.close()
            log.warning("Bỏ qua %s: %s", device, exc)
            if isinstance(exc, LowQuality) and self.backend.DARK_HINT:
                log.info(self.backend.DARK_HINT)
            return None

    def connect(self, failed=None):
        self.close()
        self.devices = devices = self.backend.discover(self.limit)
        if isinstance(self.index, Device):
            devices = [d for d in devices if d == self.index]
        elif self.index is not None:
            devices = [d for d in devices if d.index == self.index]
        cached = self._cached(devices) if not failed else None
        self.use_cache = False
        candidates = []
        if cached:
            device, data = cached
            cached_hd = (data.get("mode") == "rgb" and self.rgb_size
                         and data.get("resolution") == list(self.rgb_size))
            choice = self._try(device, self.rgb_size if cached_hd else None)
            if (choice and choice.mode == data.get("mode") and choice.face == data.get("face")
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
        # Không đổi độ phân giải trong khi đang so sánh IR và RGB.
        base = self.choice
        for size in sorted(config.RGB_SIZES.values(), reverse=True):
            if size > self.rgb_size:
                continue
            trial = self._try(base.device, size)
            if not trial or trial.mode != "rgb":
                continue
            # Kích thước được xác nhận bằng frame, không dựa vào kết quả cap.set().
            if (trial.fps >= config.MIN_FPS and (trial.face or not base.face)
                    and trial.size[0] >= size[0] and trial.size[1] >= size[1]):
                return True
            log.info("RGB %sx%s không đạt yêu cầu, thử mức thấp hơn.", *size)
        log.warning("Không dùng được HD ổn định. Quay lại cấu hình gốc của webcam.")
        return self._try(base.device) is not None

    def _activate(self, devices, cached_hd=False):
        if self.rgb_size and not cached_hd and self.choice.mode == "rgb" and not self._open_rgb_preview():
            return False
        self.generation += 1
        self._previous = self._bad_since = None
        self._save(devices)
        log.info("Đã chọn %s | %s | phiên %d", self.choice.device,
                 self.choice.mode.upper(), self.generation)
        return True

    def read(self):
        stamp, raw, fmt, size = self.stream.read()
        if fmt != self.choice.fmt or size != self.choice.size:
            raise OSError("định dạng camera thay đổi")
        frame = to_byte(raw, fmt)
        sample = gray(frame[::4, ::4])
        bad = not usable(sample.mean(), sample.std()) or np.array_equal(self._previous, sample)
        self._previous = sample.copy()
        if bad:
            if self._bad_since is None:
                self._bad_since = stamp
            if stamp - self._bad_since >= config.BAD_SECONDS:
                raise OSError("ảnh tối, thiếu tương phản hoặc đứng liên tục")
        else:
            self._bad_since = None
        return self.processor.rgb(frame, self.choice.mode)
