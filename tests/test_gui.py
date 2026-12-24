"""Kiểm thử GUI với Qt offscreen và camera mô phỏng, không mở webcam."""

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"

try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "Cần requirements-gui.txt")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")

    def setUp(self):
        from gui import Window
        from backends.enter import EnterOption
        from test_camera import IR, RGB, SECOND, FakeStream

        self.devices = []
        self.opened = []

        def stream(device, cancel, rgb_size=None):
            import cv2
            item = FakeStream(device)
            read = item.read
            def next_frame(*args):
                time.sleep(0.01)
                stamp, frame, fmt, size = read(*args)
                if rgb_size:
                    frame = cv2.resize(frame, rgb_size, interpolation=cv2.INTER_NEAREST)
                    size = rgb_size
                return stamp, frame, fmt, size
            item.read = next_frame
            self.opened.append(item)
            return item

        self.ir, self.rgb, self.second = IR, RGB, SECOND
        self.backend = SimpleNamespace(discover=lambda limit: self.devices.copy(), INFO="Linux / V4L2",
                                       HINT="Cắm camera.")
        self.args = SimpleNamespace(camera_index=None, rescan=True, limit=None)
        methods = [EnterOption("auto", "Mock"), EnterOption("hook", "Mock 2")]
        for mock in (patch("gui.Stream", stream), patch("camera.CameraManager._save"),
                     patch("gui.options", return_value=methods)):
            mock.start()
            self.addCleanup(mock.stop)
        self.window = Window(self.backend, self.args)
        self.window.show()
        self.addCleanup(self.window.close)
        self.wait_for(lambda: self.window.state == "waiting")

    def wait_for(self, condition):
        until = time.monotonic() + 4
        while not condition() and time.monotonic() < until:
            QTest.qWait(15)
        self.assertTrue(condition(), self.window.state)

    def live(self, mode):
        w = self.window
        self.wait_for(lambda: w.state == "live" and w.details[0].text().startswith(mode)
                      and not w.preview.image.isNull())

    def test_rescan_rgb_only_stop_resume(self):
        w = self.window
        self.devices.extend([self.rgb, self.ir])
        w.scan.click()
        self.live("RGB")
        self.assertEqual(w.devices, [self.rgb])
        self.assertEqual(w.combo.count(), 2)
        self.assertTrue(all(stream.device == self.rgb for stream in self.opened))
        self.assertTrue(w.values[0].text().endswith(" FPS"))
        self.assertEqual(w.preview.image.width(), 1280)
        self.assertTrue(w.resolution.isEnabled())
        w.resolution.setCurrentIndex(1)
        w.resolution.activated.emit(1)
        self.live("RGB")
        self.assertEqual(w.preview.image.width(), 1920)
        self.assertEqual(w.values[2].text(), "1920 × 1080")
        self.assertTrue(w.preview.image.pixelColor(0, 0).red() > w.preview.image.pixelColor(0, 0).blue())
        w.flip.click()
        self.assertTrue(w.preview.mirror)
        w.toggle.click()
        self.wait_for(lambda: w.session is None)
        self.assertTrue(w.preview.image.isNull())
        self.assertTrue(all(item.closed for item in self.opened))
        w.toggle.click()
        self.live("RGB")

    def test_tilt_panel_reset_and_sound(self):
        from test_behavior import mesh
        from unittest.mock import Mock

        w = self.window
        w.check = Mock()
        w.check.landmarks.return_value = mesh(scale=1.2)
        self.devices.append(self.rgb)
        w.scan.click()
        self.live("RGB")
        self.wait_for(lambda: w.tilt.meter.value > 0)
        self.assertIn("Hiệu chuẩn", w.tilt.score.text())
        w.tilt.sound.click()
        self.assertFalse(w.session.sound)
        w.tilt.reset.click()
        self.wait_for(lambda: not w.session.recalibrate.is_set())
        self.assertLess(w.tilt.meter.value, 0.2)

    def test_intervention_switches_and_emergency_button(self):
        from unittest.mock import Mock
        from behavior import Reading
        w = self.window
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        self.assertFalse(w.tilt.mic.isChecked() or w.tilt.enter.isChecked())
        w.tilt.enter_picker.setCurrentIndex(1)
        w.tilt.mic.click()
        w.tilt.enter.click()
        self.assertFalse(w.tilt.enter_picker.isEnabled())
        w.controls_os.update(Reading("ready", score=85))
        self.wait_for(lambda: "Enter" in w.tilt.countdown.text())
        self.assertIn("Đang chặn", w.tilt.enter_picker.currentText())
        self.assertIn("Mic", w.tilt.countdown.text())
        w.tilt.unlock.click()
        self.wait_for(lambda: not w.tilt.countdown.text())
        self.assertFalse(w.tilt.mic.isChecked() or w.tilt.enter.isChecked())
        fake.mute_mic.return_value.assert_called_once()
        fake.block_enter.assert_called_once_with("hook")
        fake.block_enter.return_value.assert_called_once()
        self.assertTrue(w.tilt.enter_picker.isEnabled())
        self.assertIn("Chưa thử chặn", w.tilt.enter_picker.currentText())

    def test_feedback_requires_recent_tracking_and_does_not_trigger_actions(self):
        import json
        import tempfile
        from pathlib import Path
        from behavior import Reading
        w = self.window
        self.assertFalse(w.label_tilt.isEnabled() or w.label_normal.isEnabled())
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        now = time.monotonic()
        history = tuple((now - i / 20, {"lean": 1.2}) for i in range(80, -1, -1))
        w.reading = Reading("ready", score=42, history=history, details=True)
        w.refresh_feedback()
        self.assertTrue(w.label_tilt.isEnabled() and w.label_normal.isEnabled())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "feedback.jsonl"
            with patch("config.FEEDBACK_FILE", path):
                w.label_tilt.click()
                w.label_normal.click()
                self.assertEqual(json.loads(path.read_text())["label"], "tilt")
        self.assertIn("Đã lưu", w.feedback_info.text())
        self.assertFalse(w.label_tilt.isEnabled() or w.label_normal.isEnabled())
        self.assertEqual(w.reading.score, 42)
        self.assertFalse(fake.mock_calls)

    def test_enter_trial_and_unlock_without_camera(self):
        w = self.window
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        w.tilt.enter_picker.setCurrentIndex(1)
        w.tilt.test_enter.click()
        self.wait_for(lambda: "Nhấn Enter" in w.tilt.test_info.text())
        self.assertTrue(w.tilt.unlock.isEnabled())
        self.assertFalse(w.tilt.test_mic.isEnabled() or w.tilt.test_enter.isEnabled())
        self.assertFalse(w.tilt.enter_picker.isEnabled())
        self.assertFalse(w.tilt.enter.isChecked())
        QTest.keyClick(w, Qt.Key.Key_Return)
        self.wait_for(lambda: "vẫn nhận" in w.tilt.test_info.text())
        w.tilt.unlock.click()
        self.wait_for(w.tilt.test_mic.isEnabled)
        self.assertTrue(w.tilt.enter_picker.isEnabled())
        fake.block_enter.assert_called_once_with("hook")
        fake.block_enter.return_value.assert_called_once()
        fake.mute_mic.assert_not_called()

    @patch("config.TRIAL_SECONDS", 0.25)
    def test_mic_trial_restores_without_changing_settings(self):
        w = self.window
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        w.toggle.click()
        self.wait_for(lambda: w.session is None)
        w.tilt.enter.click()
        w.tilt.test_mic.click()
        self.wait_for(lambda: "Mic" in w.tilt.countdown.text())
        self.wait_for(lambda: "khôi phục mic" in w.tilt.test_info.text())
        fake.mute_mic.return_value.assert_called_once()
        fake.block_enter.assert_not_called()
        self.assertFalse(w.tilt.mic.isChecked())
        self.assertTrue(w.tilt.enter.isChecked())
        fake.mute_mic.return_value = None
        w.tilt.test_mic.click()
        self.wait_for(lambda: "tắt sẵn" in w.tilt.test_info.text())
        self.assertTrue(w.tilt.test_mic.isEnabled())

    def test_trial_failure_and_unavailable_method(self):
        from backends.enter import EnterOption
        w = self.window
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        fake.block_enter.side_effect = PermissionError("denied")
        w.tilt.test_enter.click()
        self.wait_for(lambda: "denied" in w.tilt.problem.text() and w.tilt.test_enter.isEnabled())
        w.enter_options[1] = EnterOption("hook", "Mock 2", "Thiếu quyền")
        w.tilt.enter_picker.setCurrentIndex(1)
        self.assertFalse(w.tilt.test_enter.isEnabled())
        w.tilt.test_enter.click()
        fake.block_enter.assert_called_once()
        self.assertTrue(w.tilt.test_mic.isEnabled())

    def test_select_device_and_cancel_during_scan(self):
        w = self.window
        self.devices.extend([self.ir, self.second, self.rgb])
        w.scan.click()
        self.live("RGB")
        w.combo.setCurrentIndex(2)
        w.combo.activated.emit(2)
        self.live("RGB")
        self.assertEqual(w.index, self.rgb)
        self.assertEqual(w.details[0].text(), "RGB  ·  #0")
        w.scan.click()
        w.toggle.click()
        self.wait_for(lambda: w.session is None)
        self.assertEqual(w.state, "paused")
        self.assertTrue(all(item.closed for item in self.opened))
