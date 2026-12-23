import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import backends
import config
from backends import Device
from backends.stream import Stream
from camera import CameraManager, to_byte
from main import run

IR = Device("V4L2", "/dev/video4", "Integrated IR Camera", "usb-ir")
RGB = Device("V4L2", "/dev/video0", "Camera", "usb-color")
GRADIENT = np.tile(np.arange(96, dtype=np.uint8), (64, 1)) + 50


class FakeStream:
    def __init__(self, device, fault=None):
        self.device = device
        self.fault = fault
        self.count = 0
        self.closed = False

    def read(self, timeout=None):
        assert not self.closed
        self.count += 1
        if self.fault == "blocked":
            raise OSError("camera locked")
        img = GRADIENT + (0 if self.fault == "frozen" else self.count % 5)
        if self.fault == "dark":
            img = np.zeros_like(img)
        if self.device == IR:
            frame, fmt = img.astype(np.uint16) * 257, "Y16"
        else:
            frame, fmt = np.stack([img, img, img + 70], axis=-1), "MJPG"
        return self.count / (5 if self.fault == "slow" else 20), frame, fmt, (96, 64)

    def close(self):
        self.closed = True


class SelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache.json"
        self.devices = [IR, RGB]
        self.backend = SimpleNamespace(discover=lambda limit: self.devices, DARK_HINT="", HINT="")
        self.faults, self.opened = {}, []

    def open(self, device):
        self.opened.append(device)
        return FakeStream(device, self.faults.get(device))

    def manager(self, **kwargs):
        obj = CameraManager(self.backend, stream_factory=self.open, cache=self.cache, **kwargs)
        self.addCleanup(obj.close)
        return obj

    def test_ir_preferred_and_cache_rechecked(self):
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, IR)
        img = manager.read()
        self.assertEqual(img.shape, (64, 96, 3))
        self.assertEqual(img.dtype, np.uint8)
        np.testing.assert_array_equal(img[:, :, 0], img[:, :, 2])
        manager.close()
        self.assertNotIn("usb-ir", self.cache.read_text())
        self.opened.clear()
        self.assertTrue(self.manager().connect())
        self.assertEqual(self.opened, [IR])

    def test_fallback_on_fault_and_cache_recovery(self):
        for reason in ("dark", "blocked", "frozen"):
            with self.subTest(reason):
                self.faults.clear()
                self.manager(rescan=True).connect()
                self.faults[IR] = reason
                manager = self.manager()
                self.assertTrue(manager.connect())
                self.assertEqual(manager.choice.mode, "rgb")
                frame = manager.read()
                self.assertEqual(int(frame[0, 0, 0]) - int(frame[0, 0, 2]), 70)

    def test_recover_preferred_ir_on_next_launch(self):
        self.faults[IR] = "blocked"
        self.assertTrue(self.manager().connect())
        self.faults.clear()
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, IR)

    def test_slow_ir_loses_to_smooth_rgb(self):
        self.faults[IR] = "slow"
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, RGB)

    def test_cache_corrupt_and_inventory_changed(self):
        self.cache.write_text("invalid")
        self.devices = [RGB]
        self.assertTrue(self.manager().connect())
        self.devices.append(IR)
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, IR)
        self.assertEqual(json.loads(self.cache.read_text())["index"], 4)

    def test_face_priority(self):
        manager = self.manager(face_check=lambda img: img[0, 0, 0] != img[0, 0, 2])
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, RGB)

    def test_manual_selection_does_not_replace_cache(self):
        self.assertTrue(self.manager(index=4, mode="ir").connect())
        self.assertFalse(self.manager(index=4, mode="rgb").connect())
        self.assertFalse(self.manager(index=2).connect())
        self.assertFalse(self.cache.exists())

    def test_dark_runtime_fallback_starts_new_session(self):
        manager = self.manager()
        self.assertTrue(manager.connect())
        manager.stream.fault = "dark"
        with self.assertRaises(OSError):
            for _ in range(50):
                manager.read()
        self.assertTrue(manager.connect(failed=IR))
        self.assertEqual(manager.choice.device, RGB)
        self.assertEqual(manager.generation, 2)

    def test_disconnect_and_reconnect_loop(self):
        self.devices = []
        manager = self.manager()
        def plug_in(_):
            self.devices.append(RGB)
        with patch("main.time.sleep", side_effect=plug_in), patch("main.cv2.imshow"), \
                patch("main.cv2.waitKey", return_value=27), patch("main.cv2.destroyAllWindows"):
            self.assertEqual(run(manager, debug=True), 0)
        self.assertIsNone(manager.stream)
        self.assertEqual(self.opened, [RGB])

    def test_backend_selection(self):
        for system, name in (("Windows", "windows"), ("Linux", "linux"), ("Darwin", "macos")):
            with patch("platform.system", return_value=system):
                self.assertEqual(backends.current().__name__, "backends.camera_" + name)

    def test_raw_formats(self):
        for fmt, maximum in (("Y10", 1023), ("Y12", 4095), ("Y16", 65535)):
            frame = np.array([[0, maximum]], dtype=np.uint16)
            np.testing.assert_array_equal(to_byte(frame, fmt), [[0, 255]])


class Capture:
    def grab(self):
        time.sleep(0.01)
        return True

    def retrieve(self):
        return True, np.tile(GRADIENT, (10, 10))

    def release(self):
        pass


def simulated_capture(device):
    if device == RGB:
        time.sleep(30)
    return Capture(), "GREY"


class ProcessTests(unittest.TestCase):
    def test_real_worker_frame_and_timeout(self):
        for device in (IR, RGB):
            stream = Stream(device, simulated_capture)
            try:
                if device == RGB:
                    with self.assertRaises(OSError):
                        stream.read(timeout=0.5)
                else:
                    _, frame, fmt, size = stream.read(config.OPEN_TIMEOUT)
                    self.assertEqual(size, (960, 640))
                    self.assertEqual(frame.shape[1], 640)
                    self.assertEqual(fmt, "GREY")
            finally:
                stream.close()


if __name__ == "__main__":
    unittest.main()
