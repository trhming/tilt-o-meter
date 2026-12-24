import json
import sys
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
from camera import CameraManager, color_frame, signature
from probe_cameras import Monochrome, linux_devices, video_sources
from main import run

IR = Device("V4L2", "/dev/video4", "Integrated IR Camera", "usb-ir")
RGB = Device("V4L2", "/dev/video0", "Camera", "usb-color")
SECOND = Device("V4L2", "/dev/video6", "USB Webcam", "usb-secondary")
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
        if self.fault == "covered":
            frame, fmt = np.zeros((*img.shape, 3), np.uint8), "MJPG"
        elif self.device == IR or self.fault == "mono":
            frame, fmt = img.astype(np.uint16) * 257, "Y16"
        elif self.fault == "gray":
            frame, fmt = np.stack([img, img, img], axis=-1), "MJPG"
        else:
            offset = 70 if self.device == RGB else 10
            frame, fmt = np.stack([img, img, img + offset], axis=-1), "MJPG"
        return self.count / (5 if self.fault == "slow" else 20), frame, fmt, (96, 64)

    def close(self):
        self.closed = True


class SelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "cache.json"
        self.devices = [IR, RGB]
        self.backend = SimpleNamespace(discover=lambda limit: self.devices, HINT="")
        self.faults, self.opened = {}, []

    def open(self, device):
        self.opened.append(device)
        return FakeStream(device, self.faults.get(device))

    def manager(self, **kwargs):
        obj = CameraManager(self.backend, stream_factory=self.open, cache=self.cache, **kwargs)
        self.addCleanup(obj.close)
        return obj

    def test_named_ir_never_opened_even_with_cache(self):
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, RGB)
        self.assertEqual(manager.devices, [RGB])
        img = manager.read()
        self.assertEqual(img.shape, (64, 96, 3))
        self.assertEqual(img.dtype, np.uint8)
        self.assertEqual(int(img[0, 0, 0]) - int(img[0, 0, 2]), 70)
        manager.close()
        self.assertNotIn("usb-color", self.cache.read_text())
        self.assertTrue(self.manager().connect())
        self.assertEqual(self.opened, [RGB, RGB])

    def test_old_ir_cache_cannot_select_unnamed_source(self):
        self.devices = [RGB, SECOND]
        self.cache.write_text(json.dumps(dict(mode="ir", inventory=signature(self.devices),
                                              device=signature(SECOND), face_check=False)))
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(self.opened[0], RGB)
        self.assertEqual(json.loads(self.cache.read_text())["mode"], "rgb")

    def test_fallback_on_fault_and_cache_recovery(self):
        self.devices = [IR, RGB, SECOND]
        for reason in ("dark", "blocked", "frozen"):
            with self.subTest(reason):
                self.faults.clear()
                self.manager(rescan=True).connect()
                self.faults[RGB] = reason
                manager = self.manager()
                self.assertTrue(manager.connect())
                self.assertEqual(manager.choice.device, SECOND)
                self.assertNotIn(IR, self.opened)

    def test_mono_and_gray_bgr_not_reopened_while_waiting(self):
        self.devices = [IR, RGB, SECOND]
        self.faults = {RGB: "mono", SECOND: "gray"}
        manager = self.manager()
        self.assertFalse(manager.connect())
        self.assertFalse(manager.connect())
        self.assertEqual(manager.devices, [])
        self.assertEqual(self.opened, [RGB, SECOND])
        self.devices = []
        self.assertFalse(manager.connect())
        self.faults.clear()
        self.devices = [RGB]
        self.assertTrue(manager.connect())

    def test_slow_camera_loses_to_smooth_rgb(self):
        self.devices = [IR, SECOND, RGB]
        self.faults[SECOND] = "slow"
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, RGB)

    def test_black_frame_is_retryable_after_uncovering_webcam(self):
        self.faults[RGB] = "covered"
        manager = self.manager()
        self.assertFalse(manager.connect())
        self.faults.clear()
        self.assertTrue(manager.connect())
        self.assertEqual(self.opened, [RGB, RGB])

    def test_cache_corrupt_and_inventory_changed(self):
        self.cache.write_text("invalid")
        self.assertTrue(self.manager().connect())
        self.devices.insert(0, SECOND)
        manager = self.manager()
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, SECOND)
        self.assertEqual(json.loads(self.cache.read_text())["index"], 6)

    def test_face_priority(self):
        self.devices.insert(0, SECOND)
        manager = self.manager(face_check=lambda img: int(img[0, 0, 0]) - int(img[0, 0, 2]) > 40)
        self.assertTrue(manager.connect())
        self.assertEqual(manager.choice.device, RGB)

    def test_manual_selection_does_not_replace_cache(self):
        self.assertFalse(self.manager(index=4).connect())
        self.assertFalse(self.manager(index=IR).connect())
        self.assertFalse(self.manager(index=2).connect())
        self.assertTrue(self.manager(index=0).connect())
        self.assertEqual(self.opened, [RGB])
        self.assertFalse(self.cache.exists())

    def test_dark_runtime_fallback_starts_new_session(self):
        manager = self.manager()
        self.assertTrue(manager.connect())
        manager.stream.fault = "dark"
        with self.assertRaises(OSError):
            for _ in range(50):
                manager.read()
        self.assertFalse(manager.connect(failed=RGB))
        self.devices.append(SECOND)
        self.assertTrue(manager.connect(failed=RGB))
        self.assertEqual(manager.choice.device, SECOND)
        self.assertEqual(manager.generation, 2)
        self.assertNotIn(IR, self.opened)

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

    def test_reject_mono_before_processing(self):
        for fmt in ("Y10", "Y12", "Y16", "GREY", "N/A"):
            with self.assertRaises(Monochrome):
                color_frame(GRADIENT, fmt)

    def test_truncated_linux_name_and_metadata(self):
        root = self.cache.parent
        import probe_cameras
        original_read = probe_cameras._read
        props = {}
        for i, kind in enumerate(("FHD", "FHD", "IR", "IR")):
            node = root / f"video{i}"
            (node / "device").mkdir(parents=True)
            (node / "name").write_text(f"USB2.0 FHD UVC WebCam: USB2.0 {kind[0]}")
            (node / "device/interface").write_text(f"USB2.0 {kind} UVC WebCam")
            (node / "dev").write_text(f"81:{i}")
            caps = ":" if i % 2 else ":capture:"
            props[f"c81:{i}"] = f"E:ID_V4L_CAPABILITIES={caps}"

        # Dấu hai chấm của udev không hợp lệ trong tên tệp trên Windows.
        def read(path):
            return props[path.name] if path.name in props else original_read(path)
        with patch.object(probe_cameras, "_read", read):
            self.assertEqual(list(linux_devices(root, root, root)),
                             [(str(root / "video0"), "USB2.0 FHD UVC WebCam")])

    def test_limit_does_not_discard_ir_names(self):
        devices = [SimpleNamespace(index=i, name=name, path="") for i, name in
                   enumerate(("IR Camera", "Webcam", "Infrared", "NIR", "Extra"))]
        lib = SimpleNamespace(enumerate_cameras=lambda api: devices)
        with patch.dict(sys.modules, {"cv2_enumerate_cameras": lib}):
            for api in ("MSMF", "DSHOW", "AVFOUNDATION"):
                self.assertEqual(video_sources(api, 4), [(1, "Webcam", "")])


class Capture:
    def grab(self):
        time.sleep(0.01)
        return True

    def retrieve(self):
        return True, np.tile(GRADIENT[:, :, None], (10, 10, 3))

    def release(self):
        pass


def simulated_capture(device):
    if device == IR:
        raise Monochrome("GREY")
    if device == RGB:
        time.sleep(30)
    return Capture(), "MJPG"


class ProcessTests(unittest.TestCase):
    def test_monochrome_error_from_worker(self):
        stream = Stream(IR, simulated_capture)
        try:
            with self.assertRaisesRegex(Monochrome, "GREY"):
                stream.read(config.OPEN_TIMEOUT)
        finally:
            stream.close()

    def test_economy_changes_transfer_size_after_probe(self):
        stream = Stream(SECOND, simulated_capture)
        self.addCleanup(stream.close)
        self.assertEqual(stream.read(config.OPEN_TIMEOUT)[1].shape[1], 640)
        for hidden, expected in ((True, 480), (False, 640)):
            stream.set_economy(hidden)
            for _ in range(4):
                _, frame, _, size = stream.read()
                if frame.shape[1] == expected:
                    break
            self.assertEqual(size, (960, 640))
            self.assertEqual(frame.shape[1], expected)

    def test_real_worker_frame_and_timeout(self):
        for device in (SECOND, RGB):
            stream = Stream(device, simulated_capture)
            try:
                if device == RGB:
                    with self.assertRaises(OSError):
                        stream.read(timeout=0.5)
                else:
                    _, frame, fmt, size = stream.read(config.OPEN_TIMEOUT)
                    self.assertEqual(size, (960, 640))
                    self.assertEqual(frame.shape[1], 640)
                    self.assertEqual(fmt, "MJPG")
            finally:
                stream.close()


if __name__ == "__main__":
    unittest.main()
