"""Hình học khuôn mặt và rung nền. Không suy luận cảm xúc từ biểu cảm."""

from dataclasses import dataclass

import cv2
import numpy as np

import config

LEFT = (33, 160, 158, 133, 153, 144)
RIGHT = (362, 385, 387, 263, 373, 380)
KEYS = (*LEFT, *RIGHT, 107, 336, 1, 234, 454, 10, 152)
FLOW_WIDTH = 240


@dataclass(frozen=True)
class Face:
    size: float
    brow: float
    ear: float
    eyes_ok: bool
    center_y: float


def geometry(points, shape):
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
    return Face(width / w, brow, (left + right) / 2, eyes_ok, center_y)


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


def signals(face, baseline, motion, vertical, previous, dt):
    # Giảm tín hiệu khi nhắm hẳn mắt hoặc hai mắt lệch do phản xạ kính.
    eyes = face.eyes_ok and face.ear > 0.38 * baseline.ear
    # Trừ chuyển động do máy ảnh. Không đếm một cú rung hai lần.
    shake = motion / max(config.SHAKE_GAIN, baseline.noise * 2)
    head = 0.0
    if previous and 0 < dt <= config.MAX_FRAME_GAP and shake < 1:
        dy = abs(face.center_y - previous.center_y - vertical) / baseline.size
        head = dy / (config.HEAD_GAIN * max(0.75, dt * 15))
    return {
        "lean": max(0, face.size / baseline.size - 1) / config.LEAN_GAIN,
        "brow": max(0, 1 - face.brow / baseline.brow) / config.BROW_DROP,
        "squint": max(0, 1 - face.ear / baseline.ear) / config.EAR_DROP if eyes else 0.0,
        "slam": shake,
        "jerk": head,
    }
