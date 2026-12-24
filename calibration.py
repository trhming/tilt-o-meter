"""Đếm thời gian có khuôn mặt hợp lệ, lấy trung vị để giảm ảnh hưởng ngoại lệ."""

from dataclasses import dataclass, replace
from math import exp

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
        self.baseline = self.original = None
        self.stable = 0.0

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
            self.original = self.baseline
            self.samples.clear()
            self.expressions.clear()

    def adapt(self, face, levels, score, dt):
        """Chỉ cập nhật khi tín hiệu yếu liên tục, luôn giới hạn theo lần đo đầu."""
        base, start = self.baseline, self.original
        if (not 0 < dt <= config.MAX_FRAME_GAP or score >= 10 or not face.eyes_ok or face.smile
                or face.look_down >= config.EYE_LOOK_DOWN or max(levels.values(), default=0) >= .6
                or abs(face.turn - base.turn) >= base.turn_gain * .5
                or abs(face.size / start.size - 1) > .10
                or abs(face.brow / start.brow - 1) > .07
                or any(abs(x / y - 1) > .12 for x, y in zip(face.ears, start.ears))
                or bool(face.expression) != bool(base.expression)):
            self.stable = 0
            return
        self.stable += dt
        if self.stable < 3:
            return
        alpha = 1 - exp(-dt / 45)

        def move(old, sample, initial, limit):
            delta = old + alpha * (sample - old) - initial
            return initial + max(-limit, min(limit, delta))

        eyes = tuple(move(x, y, z, .07 * z) for x, y, z in zip(base.ears, face.ears, start.ears))
        expression = tuple(move(x, y, z, .04) for x, y, z in
                           zip(base.expression, face.expression, start.expression))
        self.baseline = replace(base, size=move(base.size, face.size, start.size, .05 * start.size),
                                brow=move(base.brow, face.brow, start.brow, .03 * start.brow),
                                ears=eyes, expression=expression)
