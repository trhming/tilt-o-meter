"""Bộ tích lũy theo thời gian thực. Điểm này chỉ phản ánh tín hiệu hành vi."""

import math

import config
from settings import Settings

LABELS = {"lean": "Nhoài người", "tension": "Nhíu mày và nheo mắt",
          "slam": "Rung camera", "jerk": "Giật đầu", "shake": "Lắc đầu",
          "press": "Mím môi", "jaw": "Há miệng nhanh"}


class TiltEngine:
    def __init__(self, settings=None):
        self.settings = settings or Settings()
        self.gains = {}
        self.score = 0.0
        self.since = {}
        self.active = set()
        self.last_event = {}
        self.last_alert = -math.inf
        self.armed = True
        self.context_until = -math.inf
        self.tension_armed = True
        self.relaxed_since = None

    def clear_context(self):
        self.context_until = -math.inf
        self.since.clear()
        self.active.clear()
        self.relaxed_since = None

    def _rearm_tension(self, now, tension):
        # Chỉ lượt nhíu mày mới được cộng điểm đầu. Chớp mắt chỉ tạm ngắt điểm duy trì.
        if tension >= config.TENSION_RELEASE:
            self.relaxed_since = None
        elif self.relaxed_since is None:
            self.relaxed_since = now
        elif now - self.relaxed_since >= config.TENSION_RELAX_SECONDS:
            self.tension_armed = True

    def step(self, now, dt, levels):
        decay = math.exp(-dt / self.settings.decay)
        self.score *= decay
        self.gains = {}
        events = []
        tension = min(levels.get("brow", 0), levels.get("squint", 0))
        if "squint" in levels and "brow" in levels:
            self._rearm_tension(now, tension)
        else:
            self.relaxed_since = None
        flags = {
            "lean": levels.get("lean", 0) >= 1,
            "tension": tension >= 1,
            "slam": levels.get("slam", 0) >= 1,
            "jerk": levels.get("jerk", 0) >= 1,
            "shake": levels.get("shake", 0) >= 1,
            "press": levels.get("press", 0) >= 1,
            "jaw": levels.get("jaw", 0) >= 1,
        }
        # Miệng chỉ bổ sung điểm sau tín hiệu khác trong cửa sổ gần nhất.
        if levels.get("rush", 0) >= 1:
            self.context_until = now + config.WINDOW_SECONDS
        for key, (points, rate, hold, cooldown) in config.SIGNALS.items():
            if not flags[key]:
                self.since.pop(key, None)
                self.active.discard(key)
                continue
            if now - self.since.setdefault(key, now) < hold:
                continue
            if key in ("press", "jaw") and now > self.context_until:
                self.active.discard(key)
                continue
            if key == "tension":
                rate *= min(config.TENSION_MAX_GAIN, 1 + max(0, tension - 1.1) * 0.5)
                if not self.tension_armed:
                    self.active.add(key)
            before = self.score
            if key in self.active:
                self.score += rate * self.settings.decay * (1 - decay)
            elif now - self.last_event.get(key, -math.inf) >= cooldown:
                self.active.add(key)
                self.last_event[key] = now
                if key == "tension":
                    self.tension_armed = False
                self.score += points
                events.append(key)
            if self.score > before:
                self.gains[key] = self.score - before
            if key in self.active and key in ("tension", "slam", "jerk", "shake"):
                self.context_until = now + config.WINDOW_SECONDS
        self.score = min(100.0, self.score)
        if self.score <= self.settings.reset:
            self.armed = True
        alert = (self.armed and self.score >= self.settings.alert
                 and now - self.last_alert >= self.settings.cooldown and bool(self.active))
        if alert:
            self.armed = False
            self.last_alert = now
        return events, alert
