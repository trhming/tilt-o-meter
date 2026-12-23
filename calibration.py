"""Đếm thời gian có khuôn mặt hợp lệ, lấy trung vị để giảm ảnh hưởng ngoại lệ."""

from dataclasses import dataclass

import numpy as np

import config


@dataclass(frozen=True)
class Baseline:
    size: float
    brow: float
    ear: float
    noise: float


class Calibration:
    def __init__(self):
        self.samples = []
        self.elapsed = 0.0
        self.baseline = None

    @property
    def progress(self):
        return min(1.0, self.elapsed / config.CALIBRATION_SECONDS)

    def add(self, face, motion, dt):
        if self.baseline is not None:
            return
        if not face.eyes_ok:
            return
        self.samples.append((face.size, face.brow, face.ear, motion))
        self.elapsed += dt
        if self.progress >= 1 and len(self.samples) >= 15:
            data = np.asarray(self.samples)
            size, brow, ear, noise = np.median(data, axis=0)
            mad = np.median(np.abs(data[:, 3] - noise))
            self.baseline = Baseline(size, brow, ear, noise + 6 * mad)
            self.samples.clear()
