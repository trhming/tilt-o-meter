"""Chỉ ghi các mức tín hiệu đã chuẩn hóa khi người dùng chủ động gắn nhãn."""

import json
import math
from collections import Counter
from dataclasses import dataclass, field

import config
from settings import SENSORS, Settings

FEATURES = ("lean", "brow", "squint", "press", "open", "jaw", "rush", "shake", "jerk", "slam")


class Feedback:
    def __init__(self):
        self.last_saved = -float("inf")

    def ready(self, reading, now):
        if reading is None or reading.phase != "ready" or not reading.history:
            return False
        start, end = reading.history[0][0], reading.history[-1][0]
        return (0 <= now - end <= 0.5 and start > self.last_saved
                and end - start >= config.WINDOW_SECONDS - config.MAX_FRAME_GAP)

    def save(self, reading, label, now, prefs=None):
        if label not in ("tilt", "normal") or not self.ready(reading, now):
            return False
        start = reading.history[0][0]
        rows = [[round((stamp - start) * 1000), *(round(float(levels.get(k, 0)), 3) for k in FEATURES)]
                for stamp, levels in reading.history]
        record = {"version": 2, "context": context(prefs or Settings()), "label": label, "blendshapes": reading.details,
                  "columns": ["ms", *FEATURES], "samples": rows}
        line = json.dumps(record, separators=(",", ":"), allow_nan=False)
        path = config.FEEDBACK_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(line + "\n")
        self.last_saved = reading.history[-1][0]
        return True


def context(prefs):
    return dict(profile=prefs.profile, adaptive=prefs.adaptive, performance=prefs.performance,
                sensitivity={key: getattr(prefs, key) for key in SENSORS})


@dataclass
class Report:
    counts: Counter = field(default_factory=Counter)
    hits: Counter = field(default_factory=Counter)
    near: Counter = field(default_factory=Counter)
    changes: dict = field(default_factory=dict)
    skipped: int = 0

    def include(self, row, expected):
        if (not isinstance(row, dict) or row.get("version") != 2 or row.get("context") != expected
                or row.get("columns") != ["ms", *FEATURES] or row.get("label") not in ("normal", "tilt")):
            return False
        samples = row.get("samples")
        if not isinstance(samples, list) or not 2 <= len(samples) <= 2 * config.WINDOW_SECONDS * config.FPS + 1:
            return False
        last = -1
        for point in samples:
            if (not isinstance(point, list) or len(point) != len(FEATURES) + 1
                    or not all(type(v) in (int, float) and 0 <= v <= 10000 and math.isfinite(v) for v in point)
                    or not last < point[0] <= last + 1000 * config.MAX_FRAME_GAP + 1):
                return False
            last = point[0]
        if samples[0][0] != 0 or not 3700 <= last <= 4000:
            return False
        label = row["label"]
        self.counts[label] += 1
        # Mỗi cửa sổ chỉ có một phiếu cho từng hành vi, bất kể FPS.
        for key in SENSORS:
            index = 1 + FEATURES.index(key)
            peak = max(point[index] for point in samples)
            self.hits[label, key] += peak >= 1
            self.near[label, key] += peak >= .92
        return True

    def suggest(self, prefs):
        normal, tilt = self.counts["normal"], self.counts["tilt"]
        if min(normal, tilt) < 3:
            return
        for key in SENSORS:
            current = getattr(prefs, key)
            calm = self.hits["normal", key] / normal
            angry = self.hits["tilt", key] / tilt
            # Không tăng với tín hiệu nhị phân hay nheo mắt đã lọc dưới ngưỡng.
            if calm >= .5 and angry <= calm + .1 and current > 50:
                self.changes[key] = max(50, current - 10)
            elif (key not in ("squint", "shake") and current < 150 and calm <= .1 and angry < .5
                  and self.near["tilt", key] / tilt >= 2 / 3
                  and self.near["normal", key] / normal <= .2):
                self.changes[key] = min(150, current + 10)


def analyze(prefs):
    report = Report()
    expected = context(prefs)
    try:
        with config.FEEDBACK_FILE.open("rb") as stream:
            for line in stream:
                try:
                    if report.include(json.loads(line), expected):
                        continue
                except ValueError:
                    pass
                report.skipped += 1
    except FileNotFoundError:
        pass
    report.suggest(prefs)
    return report
