"""Kiểm thử GUI với Qt offscreen và camera mô phỏng, không mở webcam."""

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

import config
from settings import Settings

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

        local = tempfile.TemporaryDirectory()
        self.addCleanup(local.cleanup)
        for name in ("SETTINGS_FILE", "HISTORY_FILE", "FEEDBACK_FILE"):
            override = patch("config." + name, Path(local.name) / name)
            override.start()
            self.addCleanup(override.stop)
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

    def test_profile_switch_preserves_edits_and_only_activates_when_saved(self):
        w = self.window
        w.settings_button.click()
        d = w.settings_dialog
        d.fields["squint"].setValue(81)
        d.profile.setCurrentText("Working")
        self.assertEqual(d.fields["squint"].value(), 70)
        d.fields["squint"].setValue(61)
        d.profile.setCurrentText("Streaming")
        self.assertTrue(d.fields["performance"].isChecked())
        self.assertEqual(w.prefs.profile, "Gaming")
        d.profile.setCurrentText("Gaming")
        self.assertEqual(d.fields["squint"].value(), 81)
        d.profile.setCurrentText("Working")
        d.save.click()
        saved = Settings.load()
        self.assertEqual(saved.squint, 61)
        self.assertEqual(saved.switch("Gaming").squint, 81)
        self.assertTrue(w.session.settings.adaptive)
        self.assertIn("Working", w.profile_name.text())

    def test_tray_unavailable_keeps_taskbar_and_hidden_tracking(self):
        w = self.window
        with patch("gui.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            w.apply_settings(Settings(tray=True, performance=True))
            w.showMinimized()
            QTest.qWait(90)
            self.assertTrue(w.isVisible())
            self.assertTrue(w.session.background.is_set())
            w.restore_window()
            self.wait_for(lambda: not w.session.background.is_set())
        self.assertTrue(w.session.settings.performance)

    def test_tray_menu_pause_restore_and_unlock(self):
        w = self.window
        with patch("gui.QSystemTrayIcon.isSystemTrayAvailable", return_value=True), \
                patch.object(w.tray_icon, "setVisible"), patch.object(w.tray_icon, "isVisible", return_value=True):
            w.apply_settings(Settings(tray=True))
            w.showMinimized()
            self.wait_for(lambda: w.isHidden())
            self.assertTrue(w.running)
            w.tray_camera.trigger()
            self.assertFalse(w.running)
            w.tilt.mic.setChecked(True)
            w.tray_menu.actions()[2].trigger()
            self.assertFalse(w.controls_os.mic)
            w.tray_menu.actions()[0].trigger()
            self.assertTrue(w.isVisible())

    def test_feedback_suggestions_are_opt_in_and_cancelable(self):
        from feedback import Report
        w = self.window
        w.settings_button.click()
        dialog = w.settings_dialog
        report = Report(changes={"lean": 110, "squint": 90})
        report.counts.update(normal=5, tilt=5)
        with patch("settings_dialog.analyze", return_value=report):
            dialog.analysis.click()
        feedback = dialog.report_dialog
        feedback.choices["squint"].click()
        feedback.apply.click()
        self.assertEqual(dialog.fields["squint"].value(), 90)
        self.assertEqual(dialog.fields["lean"].value(), 100)
        dialog.reject()
        self.assertEqual(w.prefs, Settings())
        self.assertFalse(config.SETTINGS_FILE.exists())

    def test_settings_validate_apply_restore_and_cancel(self):
        w = self.window
        w.settings_button.click()
        dialog = w.settings_dialog
        dialog.preset(75)
        dialog.fields["brow"].setValue(105)
        dialog.fields["alert"].setValue(72)
        dialog.save.click()
        self.assertTrue(dialog.isVisible())
        self.assertIn("tăng dần", dialog.notice.text())
        self.assertFalse(config.SETTINGS_FILE.exists())
        dialog.fields["alert"].setValue(55)
        dialog.fields["mic_at"].setValue(65)
        with patch.object(Settings, "save", side_effect=PermissionError("denied")):
            dialog.save.click()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(w.prefs, Settings())
        w.flip.click()
        dialog.save.click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(Settings.load(), w.prefs)
        self.assertTrue(w.prefs.mirror)
        self.assertEqual(w.prefs.squint, 75)
        self.assertEqual(w.session.settings.brow, 105)
        self.assertEqual(w.controls_os.schedule.settings.mic_at, 65)
        self.assertIn("65", w.tilt.mic.text())
        w.settings_button.click()
        w.settings_dialog.defaults.click()
        w.settings_dialog.reject()
        self.assertEqual(Settings.load().squint, 75)
        w.settings_button.click()
        w.settings_dialog.defaults.click()
        w.settings_dialog.save.click()
        self.assertEqual(Settings.load(), Settings())
        self.assertFalse(w.preview.mirror)

    def test_persistence_requires_explicit_action_consent(self):
        w = self.window
        w.tilt.mic.click()
        w.tilt.enter_picker.setCurrentIndex(1)
        w.tilt.enter.click()
        w.tilt.sound.click()
        self.assertFalse(Settings.load().sound)
        self.assertFalse(Settings.load().mute_mic or Settings.load().block_enter)
        w.settings_button.click()
        w.settings_dialog.fields["remember_actions"].setChecked(True)
        w.settings_dialog.save.click()
        saved = Settings.load()
        self.assertTrue(saved.mute_mic and saved.block_enter)
        self.assertEqual(saved.enter_method, "hook")
        w.tilt.unlock.click()
        self.assertFalse(Settings.load().mute_mic or Settings.load().block_enter)

    def test_dashboard_history_and_live_metrics(self):
        from behavior import Reading
        from dashboard import save_session, SessionStats
        previous = SessionStats()
        previous.record(Reading("ready", score=52), 0)
        previous.record(Reading("ready", score=19), .2)
        save_session(previous)
        w = self.window
        w.dashboard_button.click()
        d = w.dashboard_dialog
        self.assertEqual(d.values[1].text(), "—")
        w.stats.record(Reading("ready", score=0), 0)
        w.stats.record(Reading("ready", score=70, new_alert=True, gains={"slam": 35}), .2)
        w.stats.intervention("mic")
        d.range.setCurrentIndex(2)
        self.assertEqual(d.chart.span, 900)
        self.assertEqual([field.text() for field in d.values][1:], ["35.0", "70.0", "1", "1", "0"])
        self.assertEqual(d.ranks[0][2].text(), "100.0%")
        self.assertFalse(d.grab().isNull())
        d.session.setCurrentIndex(1)
        self.assertEqual(d.values[2].text(), "52.0")
        self.assertIsNone(d.chart.threshold)
        d.close()
        self.assertFalse(d.timer.isActive())
        w.close()
        from dashboard import load_history
        self.assertEqual(len(load_history()), 1)

    def test_save_session_once_only_when_enabled(self):
        from behavior import Reading
        from dashboard import load_history
        w = self.window
        w.apply_settings(Settings(save_history=True))
        w.stats.record(Reading("ready", score=25), 0)
        w.stats.record(Reading("ready", score=31), .2)
        w.close()
        w.close()
        self.assertEqual([r["peak"] for r in load_history()], [31])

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
        self.assertEqual(Settings.load().resolution, "1080p")
        self.assertTrue(Settings.load().mirror)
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

    def test_strict_setting_survives_restart_and_trial_detects_modified_enter(self):
        w = self.window
        fake = Mock(spec=["mute_mic", "block_enter"])
        w.controls_os.backend = fake
        w.settings_button.click()
        dlg = w.settings_dialog
        self.assertEqual(dlg.enter_mode.currentData(), "standard")
        dlg.enter_mode.setCurrentIndex(dlg.enter_mode.findData("strict"))
        dlg.save.click()
        self.assertEqual(Settings.load().enter_mode, "strict")
        self.assertFalse(w.tilt.enter.isChecked())
        self.assertIn("Strict", w.tilt.test_enter.text())
        w.tilt.test_enter.click()
        self.wait_for(lambda: "enter" in w.controls_os.active)
        fake.block_enter.assert_called_once_with("auto", strict=True)
        QTest.keyClick(w, Qt.Key.Key_Return, Qt.KeyboardModifier.MetaModifier)
        self.wait_for(lambda: "vẫn nhận" in w.tilt.test_info.text())
        w.settings_button.click()
        dlg = w.settings_dialog
        dlg.defaults.click()
        dlg.save.click()
        self.assertIn("Mở khóa ngay", dlg.notice.text())
        self.assertEqual(Settings.load().enter_mode, "strict")
        w.tilt.unlock.click()
        self.wait_for(w.tilt.test_enter.isEnabled)
        fake.block_enter.return_value.assert_called_once()
        dlg.save.click()
        self.assertEqual(Settings.load().enter_mode, "standard")
        self.assertIn("Chưa thử", w.tilt.enter_picker.currentText())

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
