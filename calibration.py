"""Đếm thời gian có khuôn mặt hợp lệ, lấy trung vị để giảm ảnh hưởng ngoại lệ."""

from dataclasses import dataclass

import numpy as np

import config


@dataclass(frozen=True)
class Baseline:
    size: float
    brow: float
    ears: tuple
    noise: float
    turn: float
    look_down: float
    lean_gain: float
    brow_drop: float
    ear_drop: float
    turn_gain: float
    expression: tuple
    gains: tuple


class Calibration:
    def __init__(self):
        self.samples = []
        self.expressions = []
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
        self.samples.append((face.size, face.brow, *face.ears, motion, face.turn, face.look_down))
        if face.expression:
            self.expressions.append(face.expression)
        self.elapsed += dt
        if self.progress >= 1 and len(self.samples) >= 15:
            data = np.asarray(self.samples)
            median = np.median(data, axis=0)
            size, brow, left, right, noise, turn, look_down = median
            mad = np.median(np.abs(data - median), axis=0)
            # Khi tín hiệu nhiễu, nâng ngưỡng tối đa 50% so với mặc định.
            defaults = np.array([config.LEAN_GAIN, config.BROW_DROP, config.EAR_DROP, config.TURN_GAIN])
            deviation = np.array([mad[0] / size, mad[1] / brow,
                                  max(mad[2] / left, mad[3] / right), mad[5]])
            limits = np.clip(4 * deviation, defaults, 1.5 * defaults)
            expression = gains = ()
            if len(self.expressions) >= len(self.samples) / 2:
                values = np.asarray(self.expressions)
                neutral = np.median(values, axis=0)
                variation = np.median(np.abs(values - neutral), axis=0)
                minimum = np.asarray(config.EXPRESSION_GAINS)
                gains = tuple(np.clip(4 * variation, minimum, 1.5 * minimum))
                expression = tuple(neutral)
            self.baseline = Baseline(size, brow, (left, right), noise + 6 * mad[4], turn, look_down,
                                     *limits, expression, gains)
            self.samples.clear()
            self.expressions.clear()
