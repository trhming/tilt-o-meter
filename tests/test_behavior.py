import math
import unittest
from unittest.mock import Mock, patch

import numpy as np

import config
from behavior import Monitor
from detector import Background, geometry
from tilt_engine import TiltEngine


def mesh(scale=1, dy=0, brow=1, left=1, right=1):
    p = np.full((478, 2), 0.5)
    p[234], p[454] = (0.32, 0.5), (0.68, 0.5)
    p[10], p[152] = (0.5, 0.26), (0.5, 0.74)
    p[107], p[336] = (0.5 - 0.04*brow, 0.39), (0.5 + 0.04*brow, 0.39)
    for c, eye, ids in ((0.42, left, [33,160,158,133,153,144]),
                        (0.58, right, [362,385,387,263,373,380])):
        p[ids, 0] = c + np.array([-.04,-.02,.02,.04,.02,-.02])
        p[ids, 1] = 0.44 + eye * np.array([0,-.015,-.015,0,.015,.015])
    return 0.5 + (p - 0.5) * scale + (0, dy)


class BehaviorTests(unittest.TestCase):
    def setUp(self):
        self.tracker = Mock()
        self.monitor = Monitor(self.tracker, False)
        self.frame = np.full((180, 240, 3), 100, dtype=np.uint8)
        self.t = 0

    def feed(self, points, n=1):
        self.tracker.landmarks.return_value = points
        for _ in range(n):
            result = self.monitor.process(self.frame, self.t)
            self.t += 1/15
        return result

    def calibrate(self):
        result = self.feed(mesh(), 94)
        self.assertEqual(result.phase, "ready")
        self.assertEqual(result.score, 0)

    def test_valid_seconds_only_and_long_loss(self):
        self.feed(mesh(), 45)
        paused = self.feed(None, 24)
        self.assertEqual(paused.phase, "missing")
        self.assertLess(paused.progress, 0.51)
        result = self.feed(mesh(), 25)
        self.assertEqual(result.phase, "calibrating")
        self.feed(mesh(), 30)
        self.assertGreater(self.feed(mesh(scale=1.25), 10).score, 0)
        self.feed(None, 55)
        result = self.feed(mesh())
        self.assertEqual(result.phase, "calibrating")
        self.assertEqual(result.score, 0)

    def test_scale_invariant_distances_and_lean_hold(self):
        f = geometry(mesh(), self.frame.shape)
        bigger = geometry(mesh(scale=1.3), self.frame.shape)
        self.assertAlmostEqual(f.ear, bigger.ear)
        self.assertAlmostEqual(f.brow, bigger.brow)
        self.calibrate()
        self.assertEqual(self.feed(mesh(scale=1.3), 4).score, 0)
        result = self.feed(mesh(scale=1.3), 8)
        self.assertEqual(result.recent, ("lean",))

    def test_blink_glare_and_combined_tension(self):
        self.calibrate()
        for params in ({"brow":0.7}, {"left":0.6, "right":0.6},
                       {"brow":0.7,"left":0.3}, {"brow":0.7, "left":0.15,"right":0.15}):
            self.assertEqual(self.feed(mesh(**params), 10).score, 0)
        tense = mesh(brow=0.7, left=0.65, right=0.65)
        self.assertEqual(self.feed(tense, 3).score, 0)
        self.feed(mesh())
        self.assertIn("tension", self.feed(tense, 10).recent)

    def test_vertical_jerk_and_missing_frames(self):
        self.calibrate()
        self.feed(None)
        self.assertEqual(self.feed(mesh(dy=0.13)).score, 0)
        self.assertIn("jerk", self.feed(mesh()).recent)

    def test_flash_vs_coherent_motion(self):
        rgb = np.random.default_rng(5).integers(30, 170, self.frame.shape, dtype=np.uint8)
        flow = Background()
        flow.measure(rgb, mesh())
        self.assertEqual(flow.measure(rgb + 60, mesh()), (0.0, 0.0))
        self.assertEqual(flow.measure(rgb, mesh()), (0.0, 0.0))
        local = rgb.copy()
        local[:, :50] = np.roll(local[:, :50], 5, 0)
        self.assertLess(flow.measure(local, mesh())[0], config.SHAKE_GAIN)
        self.frame = rgb
        self.calibrate()
        self.frame = np.roll(rgb, 5, 0)
        result = self.feed(mesh(dy=5/180))
        self.assertEqual(result.recent, ("slam",))

    def test_score_fps_decay_and_threshold(self):
        totals = []
        for fps in (15, 20):
            engine = TiltEngine()
            alerts = []
            for i in range(10*fps):
                levels = dict(lean=1.2, brow=1.4, squint=1.1)
                _, alert = engine.step(i/fps, 1/fps, levels)
                if alert:
                    alerts.append(i)
            self.assertEqual(len(alerts), 1)
            totals.append(engine.score)
            engine.step(19, 9, {})
            self.assertAlmostEqual(engine.score, totals[-1] / math.e)
            self.assertFalse(engine.step(19.1, 0.1, {"jerk":1,"slam":1})[1])
        self.assertLess(abs(totals[0]-totals[1]), 1)

    @patch("actions.warn")
    def test_full_pipeline_and_reset(self, warn):
        self.calibrate()
        result = self.feed(mesh(scale=1.25, brow=0.7, left=0.65, right=0.65), 160)
        self.assertGreaterEqual(result.score, config.ALERT_THRESHOLD)
        warn.assert_called_once()
        self.assertFalse(warn.call_args.args[1])
        self.monitor.reset()
        self.assertEqual(self.feed(mesh()).phase, "calibrating")

    @patch("actions.warn")
    def test_moderate_combined_gesture_reaches_alert(self, warn):
        self.calibrate()
        self.assertEqual(self.feed(mesh(scale=1.12, brow=0.93, left=0.86, right=0.86), 15).score, 0)
        gesture = mesh(scale=1.17, brow=0.89, left=0.79, right=0.79)
        self.feed(gesture, 5 * 15)
        warn.assert_not_called()
        result = self.feed(gesture, 2 * 15)
        self.assertTrue(result.alert)
        warn.assert_called_once()
        self.assertGreaterEqual(warn.call_args.args[0], 60)
        self.assertLess(warn.call_args.args[0], 61)

    def test_single_posture_cannot_trigger_alert(self):
        for levels in ({"lean":1}, {"squint":1, "brow":1}):
            engine = TiltEngine()
            for i in range(1000):
                _, alert = engine.step(i / 15, 1 / 15, levels)
                self.assertFalse(alert)
            self.assertLess(engine.score, config.ALERT_THRESHOLD)

    def test_blink_and_threshold_jitter_cannot_repeat_tension_bonus(self):
        for fps in (15, 20):
            for period in (2, 3, 4):
                for dip, length in ((0, 0.15), (0.9, 1.0)):
                    with self.subTest(fps=fps, period=period, dip=dip):
                        engine = TiltEngine()
                        events = []
                        for i in range(30 * fps):
                            gap = i > 0 and i % (period * fps) < round(length * fps)
                            emitted, alert = engine.step(i/fps, 1/fps,
                                {"brow": 1.05, "squint": dip if gap else 1.05})
                            self.assertFalse(alert)
                            events.extend(emitted)
                        self.assertEqual(events, ["tension"])
                        self.assertLess(engine.score, config.ALERT_THRESHOLD)

    def test_new_tension_after_genuine_rest(self):
        engine = TiltEngine()
        events = []
        for i in range(100):
            level = 0.1 if 40 <= i < 60 else 1.2
            emitted, _ = engine.step(i / 20, 1 / 20, {"brow": level, "squint": level})
            events.extend(emitted)
        self.assertEqual(events, ["tension", "tension"])

    def test_brief_tracking_loss_does_not_rearm_tension(self):
        self.calibrate()
        tense = mesh(brow=0.75, left=0.78, right=0.78)
        self.feed(tense, 35)
        first = self.monitor.engine.last_event["tension"]
        self.feed(None, 2)
        self.feed(tense, 18)
        self.assertEqual(first, self.monitor.engine.last_event["tension"])

    def test_impulse_cooldown_and_score_cap(self):
        engine = TiltEngine()
        peak = 0
        for i in range(120):
            events, _ = engine.step(i/10, .1, {"slam":1,"jerk":1} if i % 2 == 0 else {})
            peak = max(peak, engine.score)
            self.assertLessEqual(engine.score, 100)
            if i == 2:
                self.assertFalse(events)
        self.assertEqual(peak, 100)


if __name__ == "__main__":
    unittest.main()
