"""Mô phỏng phương thức chặn phím. Không mở thiết bị nhập liệu."""

import os
import shutil
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from actions import Interventions
from backends import enter, os_linux, os_macos, os_windows
from behavior import Reading
from settings import Settings

KEYBOARD = "/dev/input/by-id/usb-test-event-kbd"


class EnterTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("lua"), "Cần Lua để mô phỏng Hyprland")
    @patch.object(os_linux, "_run", return_value="ok")
    def test_hyprland_strict_keeps_super_return_and_restores_submaps(self, cmd):
        os_linux._hyprland(strict=True)()
        create, release = [call.args[2] for call in cmd.call_args_list]
        stub = """
            local map, listener, expiry, private = "", nil, nil, nil
            local calls, keys = 0, {}
            hl = {
                timer=function(cb, opts) expiry=cb return {} end,
                get_current_submap=function() return map end,
                dispatch=function(action) action() end,
                dsp={submap=function(target)
                    return function() map = target == "reset" and "" or target end
                end},
                define_submap=function(id, setup) private=id setup() end,
                on=function(event, cb)
                    assert(event=="input.keyboard.key")
                    listener=cb
                    return {remove=function() listener=nil end}
                end,
                bind=function(key, cb, options)
                    assert(options.ignore_mods)
                    keys[key]=cb
                    return {unbind=function() keys[key]=nil end}
                end
            }
            local function press(code, super)
                if listener then listener(code, 0, 1) end
                if map == private then keys["code:"..code]()
                elseif super and code==36 then calls=calls+1 end
                if listener then listener(code, 0, 0) end
            end
        """
        check = """
            press(36,true)
            assert(calls==0 and map=="")
            map="resize"
            press(104,true)
            press(36,false)
            press(38,true)
            assert(map=="resize")
            map=""
            listener(36,0,1)
            assert(map==private)
        """
        verify = """
            assert(map=="" and not listener and not next(keys))
            press(36,true)
            assert(calls==1)
        """
        for stop in (release, "expiry()"):
            subprocess.run(["lua", "-"], input=stub+create+check+stop+verify, text=True, check=True)

    def test_strict_worker_passes_mode_for_automatic_action(self):
        backend = Mock(spec=["block_enter"])
        controls = Interventions(enter=True, backend=backend, settings=Settings(enter_mode="strict"))
        self.addCleanup(controls.close)
        controls.update(Reading("ready", score=90))
        deadline = time.monotonic() + 2
        while not controls.active and time.monotonic() < deadline:
            time.sleep(.01)
        controls.close()
        backend.block_enter.assert_called_once_with("auto", strict=True)
        backend.block_enter.return_value.assert_called_once()

    def test_windows_strict_needs_explicit_hook(self):
        with self.assertRaisesRegex(RuntimeError, "Strict"):
            os_windows.block_enter(strict=True)
        listener = Mock()
        keyboard = SimpleNamespace(Listener=Mock(return_value=listener))
        with patch.dict(sys.modules, {"pynput.keyboard": keyboard}):
            release = os_windows.block_enter("hook", strict=True)
            handler = keyboard.Listener.call_args.kwargs["win32_event_filter"]
            for msg in (0x100, 0x101):
                handler(msg, SimpleNamespace(vkCode=13, flags=0))
            self.assertEqual(listener.suppress_event.call_count, 2)
            listener.is_alive.return_value = False
            release()

    def test_macos_strict_blocks_modified_return_only(self):
        q = Mock(kCGEventKeyDown=10, kCGEventKeyUp=11, kCGEventFlagMaskCommand=1,
                 kCGEventFlagMaskControl=2, kCGEventFlagMaskAlternate=4, kCGEventFlagMaskShift=8)
        q.CGEventGetIntegerValueField.side_effect = lambda event, field: event
        q.CGEventGetFlags.return_value = 1
        with patch.dict(sys.modules, {"Quartz": q}):
            release = os_macos.block_enter(strict=True)
            handler = q.CGEventTapCreate.call_args.args[4]
            for kind in (10, 11):
                self.assertIsNone(handler(None, kind, 36, None))
                self.assertIsNone(handler(None, kind, 76, None))
                self.assertEqual(handler(None, kind, 55, None), 55)
            release()

    def test_windows_filter_passes_modifiers_and_pairs_keyup(self):
        modified, suppress = Mock(return_value=False), Mock()
        handler = os_windows._ReturnFilter(modified, suppress)
        self.assertFalse(handler(0x100, SimpleNamespace(vkCode=65)))
        main = SimpleNamespace(vkCode=13, flags=0)
        keypad = SimpleNamespace(vkCode=13, flags=1)
        handler(0x100, main)
        handler(0x100, keypad)
        modified.return_value = True
        handler(0x101, main)
        handler(0x101, keypad)
        handler(0x100, main)
        handler(0x101, main)
        self.assertEqual(suppress.call_count, 4)
        self.assertFalse(handler.blocked)

    def test_windows_hook_is_explicit_and_released(self):
        listener = Mock()
        keyboard = SimpleNamespace(Listener=Mock(return_value=listener))
        with patch.dict(sys.modules, {"pynput.keyboard": keyboard}):
            release = os_windows.block_enter("hook")
            self.assertFalse(keyboard.Listener.call_args.kwargs["suppress"])
            listener.start.assert_called_once()
            listener.is_alive.return_value = False
            with self.assertRaises(RuntimeError):
                release.check()
            release()
            listener.stop.assert_called_once()

    @patch("backends.camera_linux.SESSION", "wayland")
    @patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": ""})
    @patch.object(os_linux, "_keyboards", return_value=[KEYBOARD])
    @patch.object(os_linux.shutil, "which", return_value="/mock/tool")
    @patch.object(os_linux.os, "access", return_value=True)
    @patch.object(os_linux.subprocess, "Popen")
    def test_wayland_explicit_device_only(self, runner, access, which, keyboards):
        methods = enter.options(os_linux, mode="strict")
        self.assertTrue(methods[0].issue)
        self.assertEqual(methods[1].key, KEYBOARD)
        self.assertFalse(methods[1].issue)
        with self.assertRaises(RuntimeError):
            os_linux.block_enter()
        with self.assertRaises(RuntimeError):
            os_linux.block_enter("/dev/input/event13")
        runner.assert_not_called()
        proc = runner.return_value
        proc.poll.return_value = None
        proc.wait.side_effect = [subprocess.TimeoutExpired("mock", .2), 0]
        with self.assertRaisesRegex(RuntimeError, "Strict"):
            os_linux.block_enter(KEYBOARD)
        release = os_linux.block_enter(KEYBOARD, strict=True)
        args = runner.call_args.args[0]
        self.assertEqual(args[args.index("--input"):], [
            "--input", KEYBOARD, "grab=auto", "--block", "key:enter", "key:kpenter", "--output"])
        self.assertEqual(runner.call_args.kwargs["stdout"], subprocess.DEVNULL)
        release.check()
        release()
        proc.terminate.assert_called_once()

    @patch.object(os_linux, "_evsieve_issue", return_value="")
    @patch.object(os_linux.subprocess, "Popen")
    def test_interrupt_during_evsieve_startup(self, runner, _):
        proc = runner.return_value
        proc.poll.return_value = None
        proc.wait.side_effect = [KeyboardInterrupt, 0]
        with self.assertRaises(KeyboardInterrupt):
            os_linux._Evsieve(KEYBOARD)
        proc.terminate.assert_called_once()

    @patch.object(os_linux, "_keyboards", return_value=[KEYBOARD])
    @patch.object(os_linux.shutil, "which", return_value="/mock/tool")
    @patch.object(os_linux.os, "access", return_value=False)
    @patch.object(os_linux.subprocess, "Popen")
    def test_no_input_access(self, runner, *_):
        with self.assertRaisesRegex(RuntimeError, "Thiếu quyền"):
            os_linux._Evsieve(KEYBOARD)
        runner.assert_not_called()

    def test_macos_preflight_is_read_only(self):
        q = Mock()
        q.CGPreflightListenEventAccess.return_value = False
        q.CGPreflightPostEventAccess.return_value = True
        with patch.dict(sys.modules, {"Quartz": q}):
            self.assertIn("Input Monitoring", os_macos.enter_options()[0].issue)
        q.CGEventTapCreate.assert_not_called()

    def test_macos_filter_pairs_release_and_detects_disabled_tap(self):
        q = Mock(kCGEventKeyDown=10, kCGEventKeyUp=11, kCGEventFlagMaskCommand=1,
                 kCGEventFlagMaskControl=2, kCGEventFlagMaskAlternate=4, kCGEventFlagMaskShift=8)
        q.CGEventGetIntegerValueField.side_effect = lambda event, field: event
        q.CGEventGetFlags.return_value = 0
        with patch.dict(sys.modules, {"Quartz": q}):
            release = os_macos.block_enter()
            handler = q.CGEventTapCreate.call_args.args[4]
            self.assertEqual(handler(None, 10, 55, None), 55)
            self.assertIsNone(handler(None, 10, 36, None))
            q.CGEventGetFlags.return_value = 1
            self.assertIsNone(handler(None, 11, 36, None))
            self.assertEqual(handler(None, 10, 76, None), 76)
            q.CGEventGetFlags.return_value = 0
            self.assertEqual(handler(None, 11, 76, None), 76)
            q.CGEventTapIsEnabled.return_value = False
            with self.assertRaises(RuntimeError):
                release.check()
            release()
            q.CFMachPortInvalidate.assert_called_once()

    def test_worker_reports_early_filter_exit(self):
        backend = Mock(spec=["block_enter"])
        release = backend.block_enter.return_value
        release.check.side_effect = RuntimeError("stopped")
        controls = Interventions(enter=True, backend=backend, enter_method="hook")
        self.addCleanup(controls.close)
        controls.update(Reading("ready", score=85))
        end = time.monotonic() + 2
        while not release.called and time.monotonic() < end:
            time.sleep(.01)
        controls.close()
        backend.block_enter.assert_called_once_with("hook")
        release.assert_called_once()
        self.assertIn("stopped", controls.errors["enter"])
        self.assertFalse(controls.active)

    @patch("time.sleep")
    def test_short_test_releases_on_interrupt(self, sleep):
        backend = Mock()
        backend.pump.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            enter.test_enter(backend, enter.EnterOption("auto", "mock"))
        backend.block_enter.return_value.assert_called_once()
        backend.mute_mic.assert_not_called()


if __name__ == "__main__":
    unittest.main()
