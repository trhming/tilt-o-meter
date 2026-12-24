"""Tín hiệu theo thời gian, phản hồi riêng tư và tích hợp Face Landmarker."""

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import numpy as np

import config
from behavior import Landmarker, Monitor
from feedback import Feedback, FEATURES
from test_behavior import mesh
from tilt_engine import TiltEngine
from settings import Settings


def shapes(**overrides):
    scores = {"browDown": 0.18, "eyeSquint": 0.15, "mouthPress": 0.12,
              "mouthSmile": 0.04, "eyeBlink": 0.05}
    jaw = overrides.pop("jawOpen", 0.02)
    scores.update(overrides)
    return {"jawOpen": jaw, **{name + side: score for name, score in scores.items()
                              for side in ("Left", "Right")}}


class DetailTests(unittest.TestCase):
    def setUp(self):
        self.tracker = Mock()
        self.monitor = Monitor(self.tracker, False)
        self.now = 0
        self.frame = np.zeros((180, 240, 3), dtype=np.uint8)
        self.feed(94)

    def feed(self, count, turn=0, scale=1, missing=False, left=1.0, right=1.0, **values):
        points = mesh(scale=scale, left=left, right=right)
        points[1, 0] += turn
        self.tracker.landmarks.return_value = None if missing else points
        self.tracker.blendshapes = shapes(**values)
        for _ in range(count):
            result = self.monitor.process(self.frame, self.now)
            self.now += 1 / 15
        return result

    def test_lower_eye_sensitivity_suppresses_borderline_tension(self):
        expression = dict(browDown=0.65, eyeSquint=0.45, left=0.75, right=0.75)
        self.assertIn("tension", self.feed(15, **expression).recent)
        self.monitor = Monitor(self.tracker, False, Settings(squint=65))
        self.feed(94)
        result = self.feed(15, **expression)
        self.assertGreater(result.levels["brow"], 1)
        self.assertLess(result.levels["squint"], 1)
        self.assertEqual(result.score, 0)

    def test_neutral_uses_individual_expression_baseline(self):
        result = self.feed(6, browDown=0.32, eyeSquint=0.30)
        self.assertTrue(result.details)
        self.assertLess(result.levels["brow"], 1)
        self.assertEqual(result.score, 0)
        result = self.feed(12, browDown=0.6, eyeSquint=0.5, left=0.76, right=0.76)
        self.assertIn("tension", result.recent)

    def test_squint_requires_both_eyes_and_two_sources(self):
        for params in (dict(eyeSquint=0.95), dict(left=0.62, right=0.62),
                       dict(left=0.70, right=1.0, eyeSquint=0.95),
                       dict(left=1.0, right=0.70, eyeSquint=0.95)):
            with self.subTest(**params):
                result = self.feed(18, browDown=0.7, **params)
                self.assertEqual(result.levels["squint"], 0)
                self.assertEqual(result.score, 0)

    def test_short_spike_is_filtered_before_hud_and_scoring(self):
        result = self.feed(3, left=0.68, right=0.68, eyeSquint=0.9, browDown=0.8)
        self.assertEqual(result.levels["squint"], 0)
        self.assertEqual(self.feed(1).score, 0)

    def test_calibration_respects_unequal_eyes_and_neutral_gaze(self):
        self.monitor.reset()
        self.feed(94, left=0.84, eyeLookDown=0.58)
        result = self.feed(12, left=0.63, right=0.75, eyeLookDown=0.60,
                           eyeSquint=0.53, browDown=0.7)
        self.assertIn("tension", result.recent)

    def test_blink_smile_and_mouth_alone(self):
        for extra in (dict(eyeBlink=0.95), dict(mouthSmile=0.87), dict(eyeLookDown=0.8)):
            result = self.feed(14, left=0.69, right=0.69, browDown=0.8, eyeSquint=0.8, **extra)
            self.assertEqual(result.levels["squint"], 0)
            self.assertEqual(result.score, 0)
        self.assertEqual(self.feed(10, jawOpen=0.9).score, 0)
        self.assertEqual(self.feed(20, mouthPress=0.9).score, 0)

    def test_press_in_context(self):
        result = self.feed(12, left=0.75, right=0.75, browDown=0.5, eyeSquint=0.5, mouthPress=0.7)
        self.assertIn("tension", result.recent)
        self.assertIn("press", result.recent)
        self.assertGreater(result.score, 26)

    def test_fast_jaw_after_rush_and_context_expiry(self):
        self.feed(3, scale=1.22)
        result = self.feed(3, scale=1.22, jawOpen=0.7)
        self.assertIn("jaw", result.recent)
        self.feed(74)
        self.assertNotIn("jaw", self.feed(5, jawOpen=0.8).recent)

    def test_slow_opening_and_lost_tracking(self):
        self.feed(4, scale=1.24)
        for i in range(30):
            result = self.feed(1, jawOpen=0.02 * i)
            self.assertNotIn("jaw", result.recent)
        self.feed(2, scale=1.24)
        self.feed(1, missing=True)
        self.feed(1)
        result = self.feed(4, jawOpen=0.7)
        self.assertNotIn("jaw", result.recent)
        self.assertLessEqual(len(result.history), 5)

    def test_shake_requires_alternating_turns(self):
        self.assertEqual(self.feed(10, turn=-0.05).score, 0)
        self.assertEqual(self.feed(6, turn=0.05).score, 0)
        self.assertIn("shake", self.feed(3, turn=-0.05).recent)

    def test_slow_turns_do_not_count_as_shake(self):
        self.feed(3, turn=-0.05)
        self.feed(45)
        self.feed(5, turn=0.05)
        self.assertEqual(self.feed(5, turn=-0.05).score, 0)

    def test_bad_nose_points_do_not_count_as_shake(self):
        for n in range(12):
            self.assertEqual(self.feed(1, turn=(-1)**n * 0.05).score, 0)

    def test_noisy_calibration_increases_thresholds_within_bounds(self):
        self.monitor.reset()
        for n in range(92):
            self.feed(1, scale=1 + (-1)**n * 0.08, mouthPress=0.3 + (-1)**n * 0.2)
        baseline = self.monitor.calibration.baseline
        self.assertAlmostEqual(baseline.lean_gain, 1.5 * config.LEAN_GAIN)
        self.assertAlmostEqual(baseline.gains[2], 1.5 * config.EXPRESSION_GAINS[2])

    def test_strong_tension_can_warn_and_ordinary_tension_stays_lower(self):
        for fps in (15, 20):
            engine = TiltEngine()
            for n in range(fps * 30):
                engine.step(n / fps, 1 / fps, dict(brow=2, squint=2))
            self.assertGreater(engine.score, config.ALERT_THRESHOLD)
            self.assertLess(engine.score, config.INTERVENTIONS[0][0])

    def test_feedback_window_does_not_store_images_or_duplicates(self):
        ready = self.feed(80)
        feedback = Feedback()
        self.assertFalse(feedback.ready(ready, self.now + 2))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "samples" / "test.jsonl"
            with patch.object(config, "FEEDBACK_FILE", path):
                self.assertTrue(feedback.save(ready, "normal", self.now))
                self.assertFalse(feedback.save(ready, "tilt", self.now))
                self.assertFalse(feedback.save(self.feed(12), "tilt", self.now))
                self.assertTrue(feedback.save(self.feed(65), "tilt", self.now))
                rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([r["label"] for r in rows], ["normal", "tilt"])
            for row in rows:
                self.assertEqual(set(row), {"label", "columns", "samples", "version", "blendshapes", "context"})
                self.assertEqual(row["columns"], ["ms", *FEATURES])
                self.assertTrue(3700 <= row["samples"][-1][0] <= 4000)
                self.assertEqual(row["samples"][0][0], 0)

    @patch("behavior.backends.system_tools")
    def test_landmarker_requests_details_and_falls_back(self, tools):
        mp = tools.return_value.load_mediapipe.return_value
        vision = mp.tasks.vision
        create = vision.FaceLandmarker.create_from_options
        create.side_effect = [ValueError("missing blendshapes"), MagicMock()]
        with ExitStack() as stack:
            model_file = Mock()
            model_file.read_bytes.return_value = b"test model"
            tracker = Landmarker(stack, model_file)
            self.assertEqual([c.kwargs["output_face_blendshapes"] for c in
                              vision.FaceLandmarkerOptions.call_args_list], [True, False])
            category = SimpleNamespace(category_name="jawOpen", score=0.73)
            point = SimpleNamespace(x=0.3, y=0.5)
            tracker.model.detect_for_video.side_effect = [
                SimpleNamespace(face_landmarks=[[point]], face_blendshapes=[[category]]),
                SimpleNamespace(face_landmarks=[], face_blendshapes=[])]
            tracker.landmarks(self.frame)
            self.assertEqual(tracker.blendshapes["jawOpen"], 0.73)
            self.assertIsNone(tracker.landmarks(self.frame))
            self.assertFalse(tracker.blendshapes)
