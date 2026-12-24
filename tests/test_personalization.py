"""Hiệu chuẩn, hồ sơ và gợi ý từ các đoạn dữ liệu tổng hợp."""

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import config
from backends.paths import data_root
from behavior import Reading
from calibration import Calibration
from detector import Face
from feedback import Feedback, analyze
from settings import Settings


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.cal = Calibration()
        self.face = Face(.4, .2, (.3, .3), True, .45, 0, (.1, .1, .1, .1), False, .05)
        for _ in range(100):
            self.cal.add(self.face, 0, .066)
        self.initial = self.cal.baseline
        self.shifted = replace(self.face, size=.43, brow=.21, ears=(.33, .33))

    def test_bounded_and_only_after_sustained_stability(self):
        for _ in range(50):
            self.cal.adapt(self.shifted, {}, 0, .05)
        self.assertEqual(self.initial, self.cal.baseline)
        for _ in range(3000):
            self.cal.adapt(self.shifted, {}, 0, .05)
        self.assertAlmostEqual(self.cal.baseline.size, .42)
        self.assertAlmostEqual(self.cal.baseline.brow, .206)
        self.assertAlmostEqual(self.cal.baseline.ears[0], .321)
        self.assertEqual(self.cal.original, self.initial)

    def test_never_learn_blinks_smiles_tilt_or_discontinuity(self):
        for face, levels, score, dt in (
            (replace(self.shifted, eyes_ok=False), {}, 0, .1),
            (replace(self.shifted, smile=True), {}, 0, .1),
            (replace(self.shifted, look_down=.8), {}, 0, .1),
            (self.shifted, {"squint": 1.1}, 0, .1),
            (self.shifted, {}, 20, .1), (self.shifted, {}, 0, .4)):
            self.cal.stable = 10
            self.cal.adapt(face, levels, score, dt)
            self.assertEqual(self.cal.stable, 0)
            self.assertEqual(self.initial, self.cal.baseline)


class ProfileTests(unittest.TestCase):
    def setUp(self):
        local = tempfile.TemporaryDirectory()
        self.addCleanup(local.cleanup)
        root = Path(local.name)
        overrides = patch.multiple(config, FEEDBACK_FILE=root/"labels", SETTINGS_FILE=root/"prefs")
        overrides.start()
        self.addCleanup(overrides.stop)

    def test_profiles_persist_independently_without_changing_interventions(self):
        orig = Settings(squint=83, enter_mode="strict", remember_actions=True, mute_mic=True)
        work = replace(orig.switch("Working"), squint=62)
        self.assertTrue(work.adaptive)
        stream = work.switch("Streaming")
        self.assertTrue(stream.performance)
        stream.save()
        saved = Settings.load()
        self.assertEqual(saved.switch("Working").squint, 62)
        self.assertEqual(saved.switch("Gaming").squint, 83)
        self.assertEqual(saved.enter_mode, "strict")
        self.assertTrue(saved.mute_mic)
        self.assertFalse(saved.block_enter)
        with self.assertRaises(ValueError):
            Settings(profiles={"Working": {"mute_mic": True}})

    def add_label(self, prefs, tag, **levels):
        history = tuple((i / 20, levels) for i in range(81))
        self.assertTrue(Feedback().save(Reading("ready", history=history), tag, 4, prefs))

    def test_report_uses_matching_windows_and_never_changes_settings(self):
        prefs = Settings()
        prefs.save()
        for _ in range(3):
            self.add_label(prefs, "normal", squint=1.3)
            self.add_label(prefs, "tilt", lean=.97)
        self.add_label(prefs.switch("Working"), "tilt", squint=2.0)
        self.add_label(replace(prefs, brow=105), "normal", lean=1.2)
        with config.FEEDBACK_FILE.open("a") as stream:
            stream.write('invalid\n{"version":1}\n')
        report = analyze(prefs)
        self.assertEqual(report.counts, {"normal": 3, "tilt": 3})
        self.assertEqual(report.skipped, 4)
        self.assertEqual(report.changes, {"squint": 90, "lean": 110})
        self.assertEqual(Settings.load(), prefs)

    def test_insufficient_and_invalid_data(self):
        self.assertEqual(analyze(Settings()).counts, {})
        self.add_label(Settings(), "normal", squint=1.5)
        row = json.loads(config.FEEDBACK_FILE.read_text())
        row["samples"][2][1] = float("nan")
        with config.FEEDBACK_FILE.open("a") as stream:
            stream.write(json.dumps(row))
        report = analyze(Settings())
        self.assertFalse(report.changes)
        self.assertEqual(report.skipped, 1)

    @patch.object(sys, "frozen", True, create=True)
    def test_frozen_data_is_outside_bundle(self):
        root = config.SETTINGS_FILE.parent
        for system, field in (("Linux", "XDG_DATA_HOME"), ("Windows", "LOCALAPPDATA")):
            with patch("platform.system", return_value=system), patch.dict("os.environ", {field: str(root)}):
                self.assertEqual(data_root(), root / "Tilt-O-Meter")
        with patch("platform.system", return_value="Darwin"), patch.object(Path, "home", return_value=root):
            self.assertEqual(data_root(), root / "Library/Application Support/Tilt-O-Meter")
