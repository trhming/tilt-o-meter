"""Bộ tích lũy theo thời gian thực. Điểm này chỉ phản ánh tín hiệu hành vi."""

import math

import config

LABELS = {"lean": "Nhoài người", "tension": "Nhíu mày và nheo mắt",
          "slam": "Rung camera", "jerk": "Giật đầu"}


class TiltEngine:
    def __init__(self):
        self.score = 0.0
        self.since = {}
        self.active = set()
        self.last_event = {}
        self.last_alert = -math.inf
        self.armed = True

    def step(self, now, dt, levels):
        decay = math.exp(-dt / config.DECAY_SECONDS)
        self.score *= decay
        events = []
        flags = {
            "lean": levels.get("lean", 0) >= 1,
            "tension": min(levels.get("brow", 0), levels.get("squint", 0)) >= 1,
            "slam": levels.get("slam", 0) >= 1,
            "jerk": levels.get("jerk", 0) >= 1,
        }
        for key, (points, rate, hold, cooldown) in config.SIGNALS.items():
            if not flags[key]:
                self.since.pop(key, None)
                self.active.discard(key)
                continue
            if now - self.since.setdefault(key, now) < hold:
                continue
            if key in self.active:
                self.score += rate * config.DECAY_SECONDS * (1 - decay)
            elif now - self.last_event.get(key, -math.inf) >= cooldown:
                self.active.add(key)
                self.last_event[key] = now
                self.score += points
                events.append(key)
        self.score = min(100.0, self.score)
        if self.score <= config.ALERT_RESET:
            self.armed = True
        alert = (self.armed and self.score >= config.ALERT_THRESHOLD
                 and now - self.last_alert >= config.ALERT_COOLDOWN and bool(self.active))
        if alert:
            self.armed = False
            self.last_alert = now
        return events, alert
