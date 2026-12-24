"""Hình học khuôn mặt và rung nền. Không suy luận cảm xúc từ biểu cảm."""

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np

import config
from settings import Settings

LEFT = (33, 160, 158, 133, 153, 144)
RIGHT = (362, 385, 387, 263, 373, 380)
KEYS = (*LEFT, *RIGHT, 107, 336, 1, 234, 454, 10, 152, 13, 14, 61, 291)
FLOW_WIDTH = 240


@dataclass(frozen=True)
class Face:
    size: float
    brow: float
    ears: tuple
    eyes_ok: bool
    center_y: float
    turn: float
    expression: tuple
    smile: bool
    look_down: float

    @property
    def ear(self):
        return sum(self.ears) / 2


def geometry(points, shape, shapes=None):
    """Tính EAR theo pixel để không méo tỷ lệ trên khung 16:9."""
    h, w = shape[:2]
    if points is None or len(points) < 468 or not np.isfinite(points).all():
        return None
    p = points * (w, h)

    def distance(i, j):
        return float(np.linalg.norm(p[i] - p[j]))

    width = distance(234, 454)
    if width < max(36, 0.08 * w) or width > w:
        return None

    def ear(a, b, c, d, e, f):
        return (distance(b, f) + distance(c, e)) / max(2 * distance(a, d), 1)

    left, right = ear(*LEFT), ear(*RIGHT)
    eyes_ok = 0.08 < min(left, right) and max(left, right) < 0.65 and abs(left-right) < 0.10
    center_y = float(np.median(p[[1, 33, 263, 234, 454], 1])) / w
    brow = distance(107, 336) / width
    if not 0.03 < brow < 0.6:
        return None
    # Chiếu vị trí mũi lên trục nối hai má để giảm ảnh hưởng nghiêng đầu.
    turn = float(np.dot(p[1] - (p[234] + p[454]) / 2, p[454] - p[234])) / width**2
    expression = ()
    blink = smile = False
    look_down = 0.0
    if isinstance(shapes, dict) and shapes:
        def pair(name):
            return shapes.get(name + "Left", 0.0), shapes.get(name + "Right", 0.0)
        blink = max(pair("eyeBlink")) >= config.EYE_BLINK
        look_down = min(pair("eyeLookDown"))
        smile = min(pair("mouthSmile")) > 0.60
        expression = (min(pair("browDown")), min(pair("eyeSquint")),
                      min(pair("mouthPress")), shapes.get("jawOpen", 0.0))
    return Face(width / w, brow, (left, right), eyes_ok and not blink, center_y,
                turn, expression, smile, look_down)


class Background:
    """Luồng quang học thưa ở nền. Chỉ nhận dịch chuyển có đồng thuận ở nhiều vùng."""

    def __init__(self):
        self.previous = None

    def measure(self, rgb, points):
        h, w = rgb.shape[:2]
        small = cv2.resize(rgb, (FLOW_WIDTH, round(h * FLOW_WIDTH / w)), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        h, w = gray.shape
        mask = np.full_like(gray, 255)
        x0, y0 = np.floor(points.min(axis=0) * (w, h)).astype(int)
        x1, y1 = np.ceil(points.max(axis=0) * (w, h)).astype(int)
        pad = int((x1 - x0) * 0.12)
        cv2.rectangle(mask, (x0-pad, y0-pad), (x1+pad, y1+pad), 0, -1)
        mean, std = cv2.meanStdDev(gray)
        light = float(mean[0, 0])
        scale = 42 / max(10, float(std[0, 0]))
        normalized = cv2.addWeighted(gray, scale, gray, 0, 128 - light * scale)
        prev, self.previous = self.previous, (normalized, mask, light)
        if prev is None or abs(light - prev[2]) >= config.FLASH_CHANGE:
            return 0.0, 0.0
        start = cv2.goodFeaturesToTrack(prev[0], 80, 0.015, 8, mask=mask & prev[1])
        if start is None or len(start) < 10:
            return 0.0, 0.0
        end, valid, error = cv2.calcOpticalFlowPyrLK(
            prev[0], normalized, start, None, winSize=(15, 15), maxLevel=2)
        ok = (valid.ravel() == 1) & (error.ravel() < 22)
        if ok.sum() < max(8, len(start) * 0.5):
            return 0.0, 0.0
        delta = (end - start)[ok, 0]
        shift = np.median(delta, axis=0)
        good = np.linalg.norm(delta - shift, axis=1) < 1.3
        span = np.ptp(start[ok, 0][good], axis=0) if good.any() else (0, 0)
        if good.mean() < 0.7 or span[0] < 0.4*w or span[1] < 0.25*h:
            return 0.0, 0.0
        return float(np.linalg.norm(shift)) / w, float(shift[1]) / w


def squint_level(face, baseline, narrow):
    looking_down = face.look_down >= max(config.EYE_LOOK_DOWN, baseline.look_down + config.EYE_LOOK_DOWN_GAIN)
    if not face.eyes_ok or face.smile or looking_down:
        return 0.0
    # So sánh từng mắt với chính nó. Một bên nhắm hoặc phản sáng không đủ.
    ratios = [ear / neutral for ear, neutral in zip(face.ears, baseline.ears)]
    if min(ratios) <= 0.38:
        return 0.0
    geometry_level = max(0, 1 - max(ratios)) / baseline.ear_drop
    if not baseline.expression:
        return geometry_level
    # EAR và eyeSquint phải cùng thay đổi, mỗi nguồn đạt ít nhất nửa ngưỡng.
    return min((geometry_level + narrow) / 2, 2 * min(geometry_level, narrow))


def signals(face, baseline, motion, vertical, previous, dt, settings=Settings()):
    # Trừ chuyển động do máy ảnh. Không đếm một cú rung hai lần.
    shake = motion / max(config.SHAKE_GAIN, baseline.noise * 2) * settings.slam / 100
    head = 0.0
    if previous and 0 < dt <= config.MAX_FRAME_GAP and shake < 1:
        dy = abs(face.center_y - previous.center_y - vertical) / baseline.size
        head = dy / (config.HEAD_GAIN * max(0.75, dt * 15))
    brow = max(0, 1 - face.brow / baseline.brow) / baseline.brow_drop
    narrow = press = jaw = 0.0
    if face.expression and baseline.expression:
        down, narrow, press, jaw = (max(0, value - base) / gain for value, base, gain in
                                    zip(face.expression, baseline.expression, baseline.gains))
        brow = max(brow, down)
    if face.smile:
        press = jaw = 0.0
    return {
        "lean": max(0, face.size / baseline.size - 1) / baseline.lean_gain * settings.lean / 100,
        "brow": brow * settings.brow / 100,
        "squint": squint_level(face, baseline, narrow) * settings.squint / 100,
        "press": press * settings.press / 100, "open": jaw * settings.open / 100,
        "slam": shake,
        "jerk": head * settings.jerk / 100,
    }


class Gestures:
    """Theo dõi đổi hướng đầu, nhoài nhanh và há miệng đột ngột."""

    def __init__(self):
        self.turns = deque(maxlen=3)
        self.pending_side = 0
        self.recent = deque(maxlen=48)
        self.squint_since = None

    def confirm_squint(self, now, level):
        if level < 1:
            self.squint_since = None
            return level
        if self.squint_since is None:
            self.squint_since = now
        return level if now - self.squint_since >= config.SQUINT_CONFIRM else 0.0

    def update(self, now, face, baseline, levels, settings=Settings()):
        while self.turns and now - self.turns[0][0] > config.TURN_SECONDS:
            self.turns.popleft()
        offset = face.turn - baseline.turn
        shake = False
        side = 0 if abs(offset) * settings.shake / 100 < baseline.turn_gain else (1 if offset > 0 else -1)
        # Xác nhận mỗi hướng qua hai khung hình để loại một điểm mũi bị lệch.
        if side and side == self.pending_side:
            if not self.turns or side != self.turns[-1][1]:
                self.turns.append((now, side))
                if len(self.turns) == 3:
                    shake = True
                    self.turns.clear()
            else:
                self.turns[-1] = (now, side)
        self.pending_side = side
        while self.recent and now - self.recent[0][0] > max(config.RUSH_SECONDS, config.JAW_SECONDS):
            self.recent.popleft()
        size = face.size / baseline.size
        jaw = levels.get("open", 0)
        rush = any((size - old_size) * settings.lean / 100 >= baseline.lean_gain for t, old_size, _ in self.recent
                   if now - t <= config.RUSH_SECONDS)
        opening = any(jaw - old_jaw >= 0.8 for t, _, old_jaw in self.recent
                      if now - t <= config.JAW_SECONDS)
        self.recent.append((now, size, jaw))
        return {"shake": float(shake), "rush": float(rush and levels["lean"] >= 1),
                "jaw": jaw if opening else 0.0}
