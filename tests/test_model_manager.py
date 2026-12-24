"""Không mở mạng hay webcam. Mỗi test dùng một thư mục cache riêng."""

import hashlib
import io
import os
import sys
import tempfile
import unittest
from concurrent.futures import CancelledError
from contextlib import ExitStack
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import URLError

import config
import main
import model_manager as models

DATA = b"data" * 20000


class ModelFixture(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.path = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "models" / "face.task"
        stack.enter_context(patch.multiple(config, FACE_MODEL=self.path, FACE_MODEL_BYTES=len(DATA),
                                           FACE_MODEL_SHA256=hashlib.sha256(DATA).hexdigest()))
        self.urlopen = stack.enter_context(patch.object(models, "urlopen"))


class ModelTests(ModelFixture):
    def test_download_then_offline(self):
        self.urlopen.return_value = io.BytesIO(DATA)
        steps = []
        self.assertEqual(models.ensure_model(lambda n, total: steps.append((n, total))), self.path)
        self.assertEqual(self.path.read_bytes(), DATA)
        self.assertEqual(steps[-1], (len(DATA), len(DATA)))
        self.assertTrue(models.model_ready())
        self.assertEqual(models.ensure_model(), self.path)
        self.urlopen.assert_called_once_with(config.FACE_MODEL_URL, timeout=12)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_bad_responses_never_replace_existing_file(self):
        self.path.parent.mkdir()
        old = b"?" * len(DATA)
        self.path.write_bytes(old)
        for data in (DATA[:-1], DATA + b"!", old):
            with self.subTest(size=len(data)):
                self.urlopen.return_value = io.BytesIO(data)
                with self.assertRaises(models.ModelError):
                    models.ensure_model()
                self.assertEqual(self.path.read_bytes(), old)
                self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        self.urlopen.return_value = io.BytesIO(DATA)
        self.assertEqual(models.ensure_model().read_bytes(), DATA)

    def test_cancel_and_network_failure_clean_partial_files(self):
        self.urlopen.return_value = io.BytesIO(DATA)
        progress = []
        with self.assertRaises(CancelledError):
            models.ensure_model(lambda n, total: progress.append(n), lambda: bool(progress))
        self.assertEqual(list(self.path.parent.iterdir()), [])
        self.urlopen.side_effect = URLError("offline")
        with self.assertRaisesRegex(models.ModelError, "offline"):
            models.ensure_model()
        self.assertEqual(list(self.path.parent.iterdir()), [])

    @patch("main.run", return_value=0)
    @patch("main.Landmarker")
    def test_cli_modes(self, tracker, run):
        for args in (["--camera-only"], ["--once"], ["--headless", "--camera-only"]):
            with patch.object(sys, "argv", ["main.py", *args]):
                self.assertEqual(main.main(), 0)
        tracker.assert_not_called()
        with patch.object(sys, "argv", ["main.py", "--once", "--face-model", "custom.task"]):
            self.assertEqual(main.main(), 0)
        self.assertEqual(tracker.call_args.args[1], Path("custom.task"))
        self.urlopen.assert_not_called()
        self.urlopen.return_value = io.BytesIO(DATA)
        with patch.object(sys, "argv", ["main.py", "--headless"]):
            self.assertEqual(main.main(), 0)
        self.assertEqual(tracker.call_args.args[1], self.path)
        self.assertTrue(models.model_ready())


os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
try:
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QDialog
    import model_dialog
except ImportError:
    QApplication = None


@unittest.skipUnless(QApplication, "Cần requirements-gui.txt")
class ModelGuiTests(ModelFixture):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def failed_dialog(self):
        self.urlopen.side_effect = URLError("offline")
        dialog = model_dialog.ModelDialog()
        dialog.show()
        self.assertTrue(dialog.worker.wait(2000))
        QTest.qWait(20)
        self.assertTrue(dialog.retry.isVisible() and dialog.camera.isVisible())
        self.assertIn("offline", dialog.message.text())
        return dialog

    def test_retry_then_use_offline(self):
        dialog = self.failed_dialog()
        self.urlopen.side_effect = None
        self.urlopen.return_value = io.BytesIO(DATA)
        dialog.retry.click()
        self.assertTrue(dialog.worker.wait(2000))
        QTest.qWait(20)
        self.assertEqual(dialog.bar.value(), len(DATA))
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(model_dialog.prepare_model(""), self.path)
        self.assertEqual(self.urlopen.call_count, 2)

    def test_close_during_download(self):
        started, resume = Event(), Event()

        def wait_for_cancel(*args, **kwargs):
            started.set()
            resume.wait(2)
            return io.BytesIO(DATA)

        self.urlopen.side_effect = wait_for_cancel
        dialog = model_dialog.ModelDialog()
        dialog.show()
        self.assertTrue(started.wait(2))
        dialog.cancel.click()
        resume.set()
        self.assertTrue(dialog.worker.wait(2000))
        QTest.qWait(20)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_preview_button(self):
        dialog = self.failed_dialog()
        dialog.camera.click()
        self.assertTrue(dialog.camera_only)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(self.path.exists())

    @patch("gui.run_gui", return_value=0)
    @patch("main.Landmarker")
    @patch("main.backends.current")
    def test_gui_fallback_and_cancel(self, backend, tracker, run_gui):
        backend.return_value.HAS_DISPLAY = True
        with patch.object(sys, "argv", ["main.py", "--gui", "--mute-mic"]), \
                patch("model_dialog.prepare_model", side_effect=[None, CancelledError]):
            self.assertEqual(main.main(), 0)
            self.assertTrue(run_gui.call_args.args[2].camera_only)
            self.assertFalse(run_gui.call_args.args[2].mute_mic)
            self.assertIsNone(run_gui.call_args.args[3])
            self.assertEqual(main.main(), 0)
            run_gui.assert_called_once()
        tracker.assert_not_called()
        self.urlopen.assert_not_called()
