"""Ghép Face Landmarker, hiệu chuẩn, phát hiện hành vi và cảnh báo."""

import logging
import time
from collections import deque
from dataclasses import dataclass, field

import cv2
import numpy as np

import actions
import backends
import config
from backends.stream import fit_frame
from calibration import Calibration
from detector import Background, Gestures, KEYS, geometry, signals
from tilt_engine import LABELS, TiltEngine
from settings import Settings

log = logging.getLogger("tilt")


class Landmarker:
    def __init__(self, stack, path):
        tools = backends.system_tools()
        if hasattr(tools, "load_mediapipe"):
            mp = tools.load_mediapipe()
        else:
            import mediapipe as mp
        self.mp = mp
        vision = mp.tasks.vision
        base = mp.tasks.BaseOptions(model_asset_buffer=path.read_bytes())

        def create(details):
            options = vision.FaceLandmarkerOptions(
                base_options=base, running_mode=vision.RunningMode.VIDEO, num_faces=1,
                output_face_blendshapes=details)
            return vision.FaceLandmarker.create_from_options(options)

        try:
            model = create(config.USE_BLENDSHAPES)
        except (RuntimeError, ValueError) as exc:
            if not config.USE_BLENDSHAPES:
                raise
            log.warning("Không bật được blendshapes (%s). Thử lại với landmark.", exc)
            model = create(False)
        self.model = stack.enter_context(model)
        self.blendshapes = {}
        self.timestamp = -1

    def landmarks(self, rgb):
        self.timestamp = max(self.timestamp + 1, time.monotonic_ns() // 1_000_000)
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        result = self.model.detect_for_video(image, self.timestamp)
        self.blendshapes = {}
        if result.face_landmarks:
            if result.face_blendshapes:
                self.blendshapes = {c.category_name: c.score for c in result.face_blendshapes[0]}
            return np.array([(p.x, p.y) for p in result.face_landmarks[0]], dtype=np.float32)
        return None

    def __call__(self, rgb):
        return self.landmarks(rgb) is not None


@dataclass
class Reading:
    phase: str
    progress: float = 0.0
    score: float = 0.0
    levels: dict = field(default_factory=dict)
    recent: tuple = ()
    alert: bool = False
    points: tuple = ()
    history: tuple = ()
    details: bool = False
    new_alert: bool = False
    gains: dict = field(default_factory=dict)


class Monitor:
    def __init__(self, tracker, sound=True, settings=None):
        self.settings = settings or Settings()
        self.tracker = tracker
        self.sound = sound
        self.reset()

    def reset(self):
        self.calibration = Calibration()
        self.engine = TiltEngine(self.settings)
        self.motion = Background()
        self.gestures = Gestures()
        self.history = deque(maxlen=1 + int(config.WINDOW_SECONDS * config.FPS * 2))
        self.previous = self.last_time = self.last_face = None
        self.recent = {}
        self.alert_until = 0.0

    def process(self, rgb, now=None):
        if self.tracker is None:
            return Reading("off")
        now = time.monotonic() if now is None else now
        # Giữ tọa độ HUD theo ảnh gốc, giới hạn riêng ảnh đầu vào nhận diện.
        analysis = fit_frame(rgb, config.ECO_SIZE if self.settings.performance else config.MAX_SIZE)
        points = self.tracker.landmarks(analysis)
        face = geometry(points, analysis.shape, getattr(self.tracker, "blendshapes", None))
        if self.last_face is not None and now - self.last_face >= config.FACE_LOST_SECONDS:
            self.reset()
            log.info("Mất dấu khuôn mặt quá lâu. Đặt lại hiệu chuẩn.")
        dt = max(0, now - self.last_time) if self.last_time is not None else 0
        self.last_time = now
        if dt > config.MAX_FRAME_GAP or face is None:
            self.calibration.stable = 0
            self.previous = None
            self.motion.previous = None
            self.gestures = Gestures()
            self.history.clear()
            self.recent.clear()
            self.engine.clear_context()
            self.engine.step(now, dt, {})
            dt = 0
        cal = self.calibration
        if face is None:
            return Reading("missing", cal.progress, self.engine.score)
        self.last_face = now
        motion, dy = self.motion.measure(analysis, points)
        previous, self.previous = self.previous, face
        keypoints = tuple(map(tuple, (points[list(KEYS)] * rgb.shape[1::-1]).astype(int)))
        if cal.baseline is None:
            cal.add(face, motion, dt if previous and previous.eyes_ok else 0)
            if cal.baseline is None:
                return Reading("calibrating" if face.eyes_ok else "eyes", cal.progress, points=keypoints)
            log.info("Hiệu chuẩn xong. Đang theo dõi hành vi.")
            return Reading("ready", 1, points=keypoints)

        levels = signals(face, cal.baseline, motion, dy, previous, dt, self.settings)
        if self.settings.adaptive:
            cal.adapt(face, levels, self.engine.score, dt)
        levels["squint"] = self.gestures.confirm_squint(now, levels["squint"])
        levels.update(self.gestures.update(now, face, cal.baseline, levels, self.settings))
        events, alert = self.engine.step(now, dt, levels)
        # Lưu các mức thực trước khi kéo dài xung hiển thị. Không giữ ảnh hay tọa độ.
        self.history.append((now, levels.copy()))
        while self.history and self.history[0][0] < now - config.WINDOW_SECONDS:
            self.history.popleft()
        for event in events:
            self.recent[event] = now
            log.info("%s · Tilt %.0f/100", LABELS[event], self.engine.score)
        if alert:
            self.alert_until = now + 4
            actions.warn(self.engine.score, self.sound)
        # Giữ xung ngắn trên HUD để người dùng kịp thấy, không cộng điểm lần nữa.
        for key in ("jerk", "slam", "shake", "jaw"):
            if now - self.recent.get(key, -10) < 0.6:
                levels[key] = max(1, levels[key])
        recent = tuple(key for key in self.recent if now - self.recent[key] < 3)
        return Reading("ready", 1, self.engine.score, levels, recent, now < self.alert_until,
                       keypoints, tuple(self.history), bool(face.expression and cal.baseline.expression),
                       new_alert=alert, gains=self.engine.gains)


def draw_hud(frame, result, alert_threshold=config.ALERT_THRESHOLD):
    for point in result.points:
        cv2.circle(frame, point, 2, (65, 235, 170), -1)
    status = {"off": "Camera only", "missing": "Face not found", "eyes": "Look at camera",
              "calibrating": f"Calibrating {result.progress:.0%}",
              "ready": f"Tilt {result.score:.0f}/100"}
    color = (80, 100, 255) if result.score >= alert_threshold else (90, 225, 165)
    width = min(280, frame.shape[1] - 24)
    value = result.score / 100 if result.phase == "ready" else result.progress
    cv2.rectangle(frame, (12, 60), (12+width, 67), (45, 45, 45), -1)
    cv2.rectangle(frame, (12, 60), (12+round(width*value), 67), color, -1)
    text = "Take a break!" if result.alert else status[result.phase]
    cv2.putText(frame, text, (12, 51), cv2.FONT_HERSHEY_SIMPLEX, 0.56, color, 2)
    cv2.putText(frame, " / ".join(result.recent), (12, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)
