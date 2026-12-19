# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""No physical input. Simulated two-monitor layouts and isolated host signals."""
import os
import sys
import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uiagent import actions as A, cli, control, operations as ops, overlay as O, screen as S
with patch.object(S, "load_config", return_value=dict(S.DEFAULT_CONFIG)):
    import mcp_server as mcp


PRIMARY = S.Monitor(2, 2, "DISPLAY2", (0, 0, 2560, 1600), (0, 0, 2560, 1540), True, 144)
SECONDARY = S.Monitor(1, 1, "DISPLAY1", (302, 1600, 2222, 2680), (302, 1600, 2222, 2620), False, 120)
WIN = dict(hwnd=456, pid=123, minimized=False)
NODE = SimpleNamespace(el=object(), role="Edit", idx=1, states=[], name="Address", auto_id="a")
ARGS = dict(action="setvalue", role="Edit", text="test", delay=0)


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enter(patch.dict(os.environ, UIAGENT_CONFIG=str(Path(tmp.name)/"config.json")))
        cfg = dict(S.DEFAULT_CONFIG)
        S.pin_background(cfg)
        cfg["overlay"] = False
        S.save_config(cfg)
        self.enter(patch.dict(A._guard))
        self.enter(patch.dict(cli._OPTS))
        self.mon = self.enter(patch.object(S, "get_monitors", return_value=[PRIMARY, SECONDARY]))
        self.api = self.enter(patch.object(A, "user32"))
        self.api.GetForegroundWindow.return_value = 987
        self.windows = self.enter(patch.object(S, "user32"))
        self.windows.IsIconic.return_value = False
        self.windows.IsWindowVisible.return_value = True
        self.rect = self.enter(patch.object(S, "get_window_rect", return_value=(340, 1740, 950, 2200)))
        self.enter(patch.object(ops, "match_window", return_value=WIN))
        self.idle = self.enter(patch.object(S, "user_idle_ms", return_value=5000))
        A.configure_guard(SECONDARY, background=True)

    def enter(self, ctx):
        result = ctx.start()
        self.addCleanup(ctx.stop)
        return result

    def tearDown(self):
        for api in (self.windows, self.api):
            for method in ("SetCursorPos", "SetForegroundWindow", "keybd_event",
                           "mouse_event", "SendInput", "SetWindowPos", "ShowWindow"):
                getattr(api, method).assert_not_called()

    def test_secondary_only(self):
        self.assertEqual(S.background_monitor(), SECONDARY)
        self.assertEqual(S.check_background_window(WIN, SECONDARY), WIN)
        self.mon.return_value = [PRIMARY]
        with self.assertRaises(S.GuardBlocked):
            cli._configure_guard({})
        with self.assertRaises(S.GuardBlocked):
            mcp._refresh_guard(True)

    def test_command_override_rejected(self):
        with self.assertRaises(S.GuardBlocked):
            cli._configure_guard(dict(screen="off"))
        with self.assertRaises(S.GuardBlocked):
            cli._configure_guard(dict(screen="primary"))
        self.assertEqual(cli.main(["screen", "--move-window", "demo"]), 3)

    def test_minimized_or_moved(self):
        cli._configure_guard({"observe_only": True})
        mcp._refresh_guard(True)
        for fn in (cli._ensure_window_on_screen, mcp._ensure_win):
            with self.assertRaises(S.GuardBlocked):
                fn(dict(WIN, minimized=True))
            self.rect.return_value = (100, 100, 600, 600)
            with self.assertRaises(S.GuardBlocked):
                fn(WIN)

    def test_no_activation_or_input(self):
        for fn, arg in ((A.launch, "blocked-demo"), (A.activate_hwnd, 456),
                        (A._force_foreground, 456), (A.focus, None), (A.type_text, "abc"),
                        (A.send_keys, "{TAB}"), (A.click_mouse, None)):
            with self.assertRaises(S.GuardBlocked):
                fn(arg)

    def test_mcp_no_keys_or_launch(self):
        mcp._refresh_guard(True)
        for fn, args in ((mcp.t_type, {"text": "abc"}), (mcp.t_keys, {"keys": "^s"}),
                         (mcp.t_launch, {"target": "blocked-demo"})):
            with self.assertRaises(S.GuardBlocked):
                fn(args)

    def test_while_typing(self):
        self.idle.return_value = 40
        with patch.object(A, "set_value") as setter:
            with self.assertRaises(S.GuardBlocked):
                ops.act(ARGS, WIN, [NODE], SECONDARY)
            setter.assert_not_called()

    def test_foreground_refused(self):
        self.api.GetForegroundWindow.return_value = WIN["hwnd"]
        with self.assertRaises(S.GuardBlocked):
            ops.act(ARGS, WIN, [NODE], SECONDARY)

    def test_pattern_only(self):
        with patch.object(A, "set_value", return_value="value_set") as setter:
            self.assertIn("value_set", ops.act(ARGS, WIN, [NODE], SECONDARY))
            setter.assert_called_once_with(NODE.el, "test")

    def test_focus_change_pauses(self):
        self.api.GetForegroundWindow.side_effect = [987, 456]
        with patch.object(A, "set_value", return_value="value_set"):
            with self.assertRaises(ops.OperationError):
                ops.act(ARGS, WIN, [NODE], SECONDARY)
        self.assertTrue(control.paused())


class HostTests(unittest.TestCase):
    def test_opencode_shared_source(self):
        with patch.dict(os.environ, {"OPENCODE": "1"}, clear=True), \
                patch.object(sys, "argv", [r"C:\demo\.workbuddy\skills\ui-agent\scripts\run.py"]):
            self.assertEqual(O._host(), "OpenCode")

    def test_opencode_junction(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(sys, "argv", [r"C:\demo\.config\opencode\skills\ui-agent\scripts\run.py"]):
            self.assertEqual(O._host(), "OpenCode")

    def test_parent_over_shared_root(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(sys, "argv", [r"C:\demo\.workbuddy\skills\ui-agent\scripts\run.py"]), \
                patch.object(O, "_caller_host", side_effect=["OpenCode", None]):
            self.assertEqual(O._host(), "OpenCode")
            self.assertEqual(O._host(), "UI-Agent")

    def test_explicit_label(self):
        with patch.dict(os.environ, {"OPENCODE": "1", "UIAGENT_HOST": "Custom"}, clear=True):
            self.assertEqual(O._host(), "Custom")


if __name__ == "__main__":
    unittest.main()
