"""Không tác động đến thiết bị thật."""

from importlib.util import find_spec
import shutil
import subprocess
import time
import unittest
from threading import Event
from unittest.mock import Mock, call, patch

import config
from actions import Interventions, Schedule
from backends import os_linux, os_macos, os_windows
from behavior import Reading
from dashboard import SessionStats


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.os = Mock(spec=["mute_mic", "block_enter"])
        self.ctrl = Interventions(backend=self.os)
        self.addCleanup(self.ctrl.close)

    def wait(self, condition):
        end = time.monotonic() + 2
        while not condition() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(condition())

    def send(self, score):
        self.ctrl.update(Reading("ready", score=score))

    def test_stats_count_only_successful_automatic_starts(self):
        stats = self.ctrl.stats = SessionStats()
        self.ctrl.start_trial("enter")
        self.wait(lambda: "enter" in self.ctrl.active)
        self.ctrl.cancel_trial()
        self.wait(self.ctrl.can_try)
        self.ctrl.enable(True, True)
        self.os.mute_mic.return_value = None
        self.os.block_enter.side_effect = PermissionError("denied")
        self.send(85)
        self.wait(lambda: "enter" in self.ctrl.errors)
        self.assertFalse(stats.snapshot()["counts"])
        self.ctrl.reset()
        self.wait(self.ctrl.can_try)
        self.os.mute_mic.return_value = Mock()
        self.os.block_enter.side_effect = None
        self.send(80)
        self.wait(lambda: len(self.ctrl.active) == 2)
        self.send(95)
        self.wait(lambda: self.ctrl.processed is self.ctrl.targets)
        self.assertEqual(stats.snapshot()["counts"], {"mic": 1, "enter": 1})

    def test_thresholds_and_no_endless_extension(self):
        schedule = Schedule()
        for score, now, expected in [
            (69, 0, {}), (70, 1, {"mic": 16}), (79, 5, {"mic": 16}),
            (80, 6, {"mic": 36, "enter": 36}), (89, 10, {"mic": 36, "enter": 36}),
            (90, 12, {"mic": 72, "enter": 72}), (99, 73, {}),
            (75, 74, {}), (45, 75, {}), (71, 76, {"mic": 91}),
        ]:
            schedule.update(score, now, True, True)
            self.assertEqual(schedule.until, expected)

    def test_default_is_off(self):
        self.send(100)
        self.assertIsNone(self.ctrl.thread)
        self.assertFalse(self.os.mock_calls)

    @patch.object(config, "TRIAL_SECONDS", 0.18)
    def test_trial_does_not_arm_actions_or_depend_on_camera(self):
        self.ctrl.enable(True, False)
        self.assertTrue(self.ctrl.start_trial("enter"))
        self.assertFalse(self.ctrl.start_trial("mic"))
        self.wait(lambda: "enter" in self.ctrl.active)
        self.ctrl.update(Reading("calibrating"))
        self.send(99)
        self.assertEqual(self.ctrl.schedule.peak, 0)
        self.assertFalse(self.ctrl.enter)
        self.assertTrue(self.ctrl.mic)
        self.wait(self.ctrl.can_try)
        self.os.block_enter.return_value.assert_called_once()
        self.os.mute_mic.assert_not_called()
        self.send(72)
        self.wait(lambda: "mic" in self.ctrl.active)
        self.assertFalse(self.ctrl.start_trial("enter"))

    def test_trial_waits_for_inflight_action_to_restore(self):
        started, resume, restore = Event(), Event(), Mock()
        def mute():
            started.set()
            resume.wait(timeout=1)
            return restore
        self.os.mute_mic.side_effect = mute
        self.ctrl.enable(True, False)
        self.send(75)
        self.assertTrue(started.wait(1))
        self.ctrl.enable(False, False)
        self.assertFalse(self.ctrl.start_trial("mic"))
        resume.set()
        self.wait(self.ctrl.can_try)
        restore.assert_called_once()

    def test_close_during_trial(self):
        self.ctrl.start_trial("enter")
        self.wait(lambda: "enter" in self.ctrl.active)
        self.ctrl.close()
        self.os.block_enter.return_value.assert_called_once()
        self.assertFalse(self.ctrl.active)

    def test_mic_only_then_escalate_and_unlock(self):
        self.ctrl.enable(True, True)
        self.send(70)
        self.wait(lambda: set(self.ctrl.active) == {"mic"})
        self.os.block_enter.assert_not_called()
        self.send(90)
        self.wait(lambda: len(self.ctrl.active) == 2)
        self.assertIn("Enter", self.ctrl.status())
        self.ctrl.enable(False, True)
        self.wait(lambda: set(self.ctrl.active) == {"enter"})
        self.os.mute_mic.assert_called_once()
        self.os.mute_mic.return_value.assert_called_once()
        self.ctrl.enable(False, False)
        self.wait(lambda: not self.ctrl.active)
        self.os.block_enter.return_value.assert_called_once()

    def test_close_while_applying(self):
        started, resume, restore = Event(), Event(), Mock()
        def mute():
            started.set()
            resume.wait(timeout=1)
            return restore
        self.os.mute_mic.side_effect = mute
        self.ctrl.enable(True, False)
        self.send(71)
        self.assertTrue(started.wait(1))
        resume.set()
        self.ctrl.close()
        restore.assert_called_once()

    def test_failure_independent_and_no_retry_per_frame(self):
        self.os.block_enter.side_effect = PermissionError("denied")
        self.ctrl.enable(True, True)
        for _ in range(30):
            self.send(82)
        self.wait(lambda: "mic" in self.ctrl.active)
        self.assertIn("denied", self.ctrl.errors["enter"])
        self.os.block_enter.assert_called_once()
        self.ctrl.reset()
        self.wait(lambda: not self.ctrl.active)
        self.os.mute_mic.return_value.assert_called_once()

    @patch.object(config, "INTERVENTIONS", ((70, 0.18, 0.18),))
    def test_deadline_without_camera_frames(self):
        self.ctrl.enable(True, True)
        self.send(75)
        self.wait(lambda: len(self.ctrl.active) == 2)
        self.wait(lambda: not self.ctrl.active)
        self.os.mute_mic.return_value.assert_called_once()
        self.os.block_enter.return_value.assert_called_once()

    @patch.object(os_linux.shutil, "which", return_value=True)
    @patch.object(os_linux, "_run")
    def test_linux_pins_mic_and_skips_existing_mute(self, run, _):
        run.side_effect = ["usb", "Mute: yes"]
        self.assertIsNone(os_linux.mute_mic())
        self.assertEqual(run.call_count, 2)
        run.side_effect = ["usb", "Mute: no", "", ""]
        undo = os_linux.mute_mic()
        undo()
        self.assertEqual(run.call_args_list[-2:], [
            call("pactl", "set-source-mute", "usb", "1"),
            call("pactl", "set-source-mute", "usb", "0")])

    @patch.object(os_linux.shutil, "which", side_effect=lambda name: name == "wpctl")
    @patch.object(os_linux, "_run")
    def test_wpctl_changed_device(self, run, _):
        run.side_effect = ['id 42, type PipeWire\nobject.serial = "123"', "Volume: 1.0",
                           "", 'id 42, type PipeWire\nobject.serial = "789"']
        undo = os_linux.mute_mic()
        with self.assertRaises(RuntimeError):
            undo()
        self.assertNotIn(call("wpctl", "set-mute", "42", "0"), run.call_args_list)

    @patch.object(os_macos, "_input_id", return_value=5)
    @patch.object(os_macos, "_script", side_effect=["37", "", ""])
    def test_macos_volume(self, script, _):
        os_macos.mute_mic()()
        self.assertEqual(script.call_args_list[1], call("set volume input volume 0"))
        self.assertTrue(script.call_args.args[0].endswith("input volume 37"))

    @unittest.skipUnless(find_spec("Xlib"), "Cần python-xlib")
    @patch("backends.camera_linux.SESSION", "x11")
    @patch("Xlib.display.Display")
    def test_x11_only_registers_return(self, display):
        client = display.return_value
        client.keysym_to_keycode.side_effect = [36, 104]
        release = os_linux.block_enter()
        calls = client.screen.return_value.root.grab_key.call_args_list
        self.assertEqual({c.args[0] for c in calls}, {36, 104})
        release()
        client.close.assert_called_once()

    @unittest.skipUnless(find_spec("Xlib"), "Cần python-xlib")
    @patch("backends.camera_linux.SESSION", "x11")
    @patch("Xlib.display.Display")
    def test_x11_strict_requests_any_modifier(self, display):
        from Xlib import X
        client = display.return_value
        client.keysym_to_keycode.side_effect = [36, 104]
        release = os_linux.block_enter(strict=True)
        calls = client.screen.return_value.root.grab_key.call_args_list
        self.assertEqual([c.args[:2] for c in calls], [(36, X.AnyModifier), (104, X.AnyModifier)])
        release()
        client.close.assert_called_once()

    @patch("ctypes.windll", create=True)
    def test_windows_only_register_return(self, lib):
        os_windows.block_enter()()
        lib.user32.RegisterHotKey.assert_called_once_with(None, 0x54A1, 0x4000, 13)
        lib.user32.UnregisterHotKey.assert_called_once_with(None, 0x54A1)

    @unittest.skipUnless(shutil.which("lua"), "Cần Lua để thử bind giả lập")
    @patch.object(os_linux, "_run", return_value="ok")
    def test_hyprland_only_own_handles(self, cmd):
        os_linux._hyprland()()
        create, release = [c.args[2] for c in cmd.call_args_list]
        stub = """
            local keys = {}
            hl = {
              timer = function(cb, opts) assert(opts.type=='oneshot') expire=cb return {} end,
              bind = function(key, cb)
                assert(key=='Return' or key=='KP_Enter')
                keys[key]=true
                return {unbind=function() keys[key]=nil end}
              end
            }
        """
        for end in (release, 'expire()'):
            code = stub + create + '\nassert(keys.Return and keys.KP_Enter)\n' + end
            subprocess.run(["lua", "-"], input=code + "\nassert(not next(keys))", text=True, check=True)
