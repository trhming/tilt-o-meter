import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from backends import open_camera
from behavior import Monitor
from camera import CameraManager
from test_camera import FakeStream, IR, RGB
from test_behavior import mesh

HD = (1280, 720)
FULL = (1920, 1080)


class ResolutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "camera.json"
        self.devices = [RGB]
        self.requests = []
        self.error = self.slow = self.ignored = None

    def stream(self, device, rgb_size=None):
        self.requests.append((device, rgb_size))
        if rgb_size and rgb_size == self.error:
            raise OSError("unavailable")
        stream = FakeStream(device, "slow" if rgb_size and rgb_size == self.slow else None)
        if rgb_size and rgb_size != self.ignored:
            original = stream.read
            def read(*args):
                timestamp, frame, fmt, size = original(*args)
                return timestamp, cv2.resize(frame, rgb_size), fmt, rgb_size
            stream.read = read
        return stream

    def manager(self, size=FULL):
        backend = SimpleNamespace(discover=lambda limit: self.devices)
        manager = CameraManager(backend, rgb_size=size, cache=self.cache, stream_factory=self.stream)
        self.addCleanup(manager.close)
        self.assertTrue(manager.connect())
        return manager

    def test_ir_never_negotiates_rgb_resolution(self):
        self.devices = [IR, RGB]
        self.assertEqual(self.manager().choice.device, RGB)
        self.assertEqual(self.requests, [(RGB, None), (RGB, FULL)])

    def test_fps_fallback(self):
        self.slow = FULL
        manager = self.manager()
        self.assertEqual(manager.choice.size, HD)
        self.assertEqual(manager.read().shape, (720, 1280, 3))

    def test_driver_rejects_or_ignores_hd(self):
        self.error, self.ignored = FULL, HD
        manager = self.manager()
        self.assertEqual(manager.choice.size, (96, 64))
        self.assertEqual(manager.read().shape, (64, 96, 3))

    def test_cached_hd_and_recovery(self):
        self.manager().close()
        self.requests.clear()
        self.manager().close()
        self.assertEqual(self.requests, [(RGB, FULL)])
        self.error = FULL
        self.assertEqual(self.manager().choice.size, HD)

    def test_hud_points_keep_preview_coordinates(self):
        tracker = Mock()
        tracker.landmarks.return_value = mesh()
        result = Monitor(tracker).process(np.zeros((1080, 1920, 3), np.uint8))
        self.assertEqual(tracker.landmarks.call_args.args[0].shape, (360, 640, 3))
        self.assertIn((960, 540), result.points)

    @patch("backends.cv2.VideoCapture")
    def test_driver_request(self, capture):
        cap = capture.return_value
        cap.get.return_value = cv2.VideoWriter_fourcc(*"YUYV")
        open_camera(RGB, HD)
        cap.set.assert_any_call(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set.assert_any_call(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.reset_mock()
        cap.get.return_value = cv2.VideoWriter_fourcc(*"GREY")
        with self.assertRaises(ValueError):
            open_camera(RGB, HD)
        cap.set.assert_not_called()
        cap.release.assert_called_once()
        capture.reset_mock()
        with self.assertRaises(ValueError):
            open_camera(IR, HD)
        capture.assert_not_called()
