"""Cấu hình, tính điểm và lịch sử với dữ liệu mô phỏng trong thư mục tạm."""

import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import config
import main
from actions import Schedule
from behavior import Reading
from dashboard import HISTORY_LIMIT, SessionStats, feedback_counts, load_history, save_session
from settings import Settings
from tilt_engine import TiltEngine


class LocalTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        paths = patch.multiple(config, SETTINGS_FILE=root / "settings.json",
                               HISTORY_FILE=root / "sessions.json", FEEDBACK_FILE=root / "feedback.jsonl")
        paths.start()
        self.addCleanup(paths.stop)

    def test_round_trip_and_atomic_failure(self):
        self.assertEqual(Settings.load(), Settings())
        prefs = Settings(squint=75, sound=False, resolution="1080p", mirror=True)
        prefs.save()
        self.assertEqual(Settings.load(), prefs)
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            Settings().save()
        self.assertEqual(Settings.load(), prefs)
        self.assertEqual(list(config.SETTINGS_FILE.parent.iterdir()), [config.SETTINGS_FILE])

    def test_bad_input_cannot_arm_actions(self):
        for raw in ("{", "[]", '{"enter_mode":"unknown"}', '{"remember_actions":1,"mute_mic":true}', '{"resolution":[]}',
                    '{"high_at":79}', '{"lean":151}', '{"both_seconds":14}', '{"both_seconds":31}'):
            config.SETTINGS_FILE.write_text(raw, encoding="utf-8")
            with self.assertLogs(level="WARNING"):
                self.assertEqual(Settings.load(), Settings())

    def test_headless_keeps_detection_preferences_only(self):
        prefs = Settings(remember_actions=True, mute_mic=True, block_enter=True,
                         enter_method="hook", alert=30, sound=False)
        prefs.save()
        with patch("sys.argv", ["main.py", "--headless"]), patch("main.CameraManager"), \
                patch("main.ensure_model"), patch("main.Landmarker"), patch("main.run") as run, \
                patch("backends.current", return_value=SimpleNamespace(INFO="mock")):
            main.main()
        self.assertEqual(run.call_args.args[3:], (False, False, False, "auto", prefs))

    def test_gui_restores_actions_only_by_opt_in_and_respects_flags(self):
        try:
            import gui
        except ImportError:
            self.skipTest("Cần PyQt6")
        from backends.enter import EnterOption
        backend = SimpleNamespace(INFO="mock", HAS_DISPLAY=True)
        with patch("backends.current", return_value=backend), patch("main.Landmarker"), \
                patch("main.options", return_value=[EnterOption("auto", "Mock")]), \
                patch("backends.system_tools"), patch.object(gui, "run_gui") as run, \
                patch.object(gui, "create_app"), patch("model_dialog.prepare_model"):
            for remember, extra, expected in ((False, [], False), (True, [], True),
                                              (True, ["--camera-only"], False),
                                              (True, ["--no-mute-mic", "--no-block-enter"], False)):
                prefs = Settings(remember_actions=remember, mute_mic=True, block_enter=True)
                prefs.save()
                with patch("sys.argv", ["main.py", "--gui", "--rgb-resolution", "1080p", *extra]):
                    main.main()
                args = run.call_args.args[2]
                self.assertEqual((args.mute_mic, args.block_enter), (expected, expected))
                self.assertEqual(args.rgb_resolution, "1080p")
                self.assertEqual(Settings.load(), prefs)

    def test_thresholds_decay_and_schedule(self):
        prefs = Settings(alert=25, mic_at=40, enter_at=50, high_at=60, decay=5,
                         mic_seconds=4, both_seconds=7, high_seconds=10)
        engine = TiltEngine(prefs)
        self.assertTrue(engine.step(0, 0, {"slam": 1})[1])
        self.assertEqual(engine.gains, {"slam": 35})
        engine.step(5, 5, {})
        self.assertAlmostEqual(engine.score, 35 / math.e)
        self.assertEqual(engine.gains, {})
        schedule = Schedule(prefs)
        schedule.update(40, 0, True, True)
        self.assertEqual(schedule.until, {"mic": 4})
        schedule.update(55, 1, True, True)
        self.assertEqual(schedule.until, {"mic": 8, "enter": 8})
        schedule.update(65, 2, True, True)
        self.assertEqual(schedule.until, {"mic": 12, "enter": 12})

    def test_stats_ignore_gaps_and_persistent_alert(self):
        stats = SessionStats()
        stats.record(Reading("ready", score=10), 0)
        stats.record(Reading("ready", score=70, gains={"lean": 14}, alert=True, new_alert=True), .2)
        stats.record(Reading("ready", score=30, alert=True), .3)
        stats.record(Reading("missing"), .4)
        stats.record(Reading("ready", score=1), .5)
        stats.record(Reading("ready", score=1), 20)
        row = stats.snapshot()
        self.assertAlmostEqual(row["seconds"], .3)
        self.assertAlmostEqual(row["average"], 13 / .3)
        self.assertEqual(row["counts"], {"alerts": 1})
        self.assertEqual(row["gains"], {"lean": 14})
        self.assertEqual(row["series"], [(0, 70), (20, 1)])
        stats.record(Reading("ready", score=22), 920)
        self.assertEqual(stats.snapshot()["series"], [(920, 22)])
        self.assertEqual(stats.snapshot()["peak"], 70)

    def test_short_or_malformed_history_and_retention(self):
        stats = SessionStats()
        save_session(stats)
        self.assertFalse(config.HISTORY_FILE.exists())
        config.HISTORY_FILE.write_text('[null,{}]', encoding="utf-8")
        self.assertEqual(load_history(), [])
        stats.record(Reading("ready"), 0)
        for i in range(1, HISTORY_LIMIT + 3):
            stats.record(Reading("ready", score=i), i / 10)
            save_session(stats)
        rows = load_history()
        self.assertEqual(len(rows), HISTORY_LIMIT)
        self.assertEqual(rows[-1]["peak"], 3)
        self.assertEqual(rows[0]["peak"], HISTORY_LIMIT + 2)
        self.assertEqual(set(rows[0]), {"started", "series", "counts", "average", "gains", "peak", "seconds"})

    def test_feedback_counts_ignore_bad_lines(self):
        self.assertFalse(feedback_counts())
        rows = [json.dumps({"label": v}) for v in ("tilt", "normal", "normal", "other")]
        config.FEEDBACK_FILE.write_text("\n".join(["{", "null", *rows]), encoding="utf-8")
        self.assertEqual(feedback_counts(), {"tilt": 1, "normal": 2})
