"""Chỉ ghi các mức tín hiệu đã chuẩn hóa khi người dùng chủ động gắn nhãn."""

import json

import config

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

    def save(self, reading, label, now):
        if label not in ("tilt", "normal") or not self.ready(reading, now):
            return False
        start = reading.history[0][0]
        rows = [[round((stamp - start) * 1000), *(round(float(levels.get(k, 0)), 3) for k in FEATURES)]
                for stamp, levels in reading.history]
        record = {"version": 1, "label": label, "blendshapes": reading.details,
                  "columns": ["ms", *FEATURES], "samples": rows}
        line = json.dumps(record, separators=(",", ":"), allow_nan=False)
        path = config.FEEDBACK_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as output:
            output.write(line + "\n")
        self.last_saved = reading.history[-1][0]
        return True
