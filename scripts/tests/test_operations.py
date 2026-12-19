# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Synthetic UIA snapshots and MCP/CLI boundary tests. No real input."""
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uiagent import actions as A, operations as ops, cli
from uiagent.uia import match_window
from uiagent import screen as S
with patch.object(S, "load_config", return_value={"screen": "off"}):
    import mcp_server as mcp


def node(name="Save", i=1, **kwargs):
    data = dict(name=name, idx=i, role="Button", auto_id="btnSave", states=[],
                path=(i,), el=object(), truncated=False)
    return SimpleNamespace(**dict(data, **kwargs))


WIN = {"hwnd": 42, "pid": 7, "title": "Demo", "minimized": False}
ARGS = dict(name="Save", action="click", exact=True, unique=True, delay=0)


class Operations(unittest.TestCase):
    def setUp(self):
        self.invoke = self.enter(patch.object(A, "invoke", return_value="invoked"))
        self.enter(patch.object(ops, "UIA"))
        self.enter(patch.object(S, "load_config", return_value=dict(S.DEFAULT_CONFIG)))

    def enter(self, mock):
        result = mock.start()
        self.addCleanup(mock.stop)
        return result

    def test_ambiguous(self):
        for nodes in ([node(), node(i=2)], [node(truncated=True)],
                      [node(states=["disabled"])], [], [node("Save As")]):
            with self.assertRaises(ops.OperationError):
                ops.act(ARGS, WIN, nodes, None)
        self.invoke.assert_not_called()

    def test_unique_window(self):
        with patch("uiagent.uia.top_windows", return_value=[WIN, dict(WIN, hwnd=43)]):
            with self.assertRaises(ValueError):
                match_window("Demo", unique=True)
            self.assertIsNone(match_window(hwnd=42, pid=9, unique=True))

    def test_exact_and_index(self):
        self.assertEqual(cli._extract_global_flags(["type", "--", "--screen"]),
                         ({}, ["type", "--", "--screen"]))
        self.assertFalse(ops.matches([node()], dict(auto_id="btn", exact=True)))
        self.assertFalse(ops.matches([node()], dict(name="Other", index=1)))
        self.assertEqual(len(ops.matches([node()], dict(role="Button", index=1))), 1)
        with self.assertRaises(ops.OperationError):
            ops.matches([node()], {})

    def test_preview_cli(self):
        with patch.object(ops, "resolve", return_value=WIN), patch.object(ops, "observe", return_value=[node()]), \
                patch.object(cli, "_open") as opened, patch.object(cli, "_publish_overlay") as overlay:
            self.assertEqual(cli.main(["--screen", "off", "act", "--name", "Save",
                                       "--dry-run", "--unique", "--then-tree"]), 0)
            opened.assert_not_called()
            overlay.assert_not_called()
        self.invoke.assert_not_called()

    def test_preview_mcp(self):
        with patch.object(ops, "inspect_target", return_value=(WIN, [node()])):
            self.assertIn("preview", mcp.t_act(dict(ARGS, dry_run=True)))
        self.invoke.assert_not_called()
        self.assertEqual(set(mcp.HANDLERS), {t["name"] for t in mcp.TOOLS})

    def test_wait_for_visible(self):
        with patch.object(ops, "resolve", return_value=WIN) as resolve, \
                patch.object(ops, "observe", side_effect=[[node(states=["offscreen"])], [node()]]), \
                patch.object(ops.time, "sleep"):
            self.assertIn("found", mcp.t_wait(dict(name="Save", visible=True)))
            self.assertEqual(resolve.call_args.args[0], {"hwnd": 42})

    def test_absence_needs_complete_tree(self):
        with patch.object(ops, "resolve", return_value=WIN), \
                patch.object(ops, "observe", side_effect=[[node(truncated=True)], [], [node()]]):
            args = dict(name="Busy", disappear=True, wait_timeout=0)
            for _ in range(2):
                with self.assertRaises(TimeoutError):
                    ops.wait(args, None)
            self.assertIn("absent", ops.wait(args, None))

    def test_preexisting_and_invalid_expect(self):
        for opts in (dict(expect="Done"), dict(expect="New", expect_timeout=-1),
                     dict(expect="New", expect_timeout=float("nan"))):
            with self.assertRaises(ops.OperationError):
                ops.act(dict(ARGS, **opts), WIN, [node(), node("Done")], None)
        self.invoke.assert_not_called()

    def test_verified(self):
        with self.assertRaises(ops.OperationError):
            ops.act(dict(ARGS, unique=False, expect="Done"), WIN, [node(truncated=True)], None)
        self.invoke.assert_not_called()
        with patch.object(ops, "resolve", return_value=WIN), \
                patch.object(ops, "observe", return_value=[node("Done")]):
            result = ops.act(dict(ARGS, expect="Done"), WIN, [node()], None)
            self.assertIn("verified", result)
        self.invoke.assert_called_once()

    def test_unverified_never_repeats(self):
        for win in (WIN, None, dict(WIN, pid=8)):
            with patch.object(ops, "resolve", return_value=win), \
                    patch.object(ops, "observe", return_value=[node("Done later")]):
                with self.assertRaisesRegex(ops.OperationError, "结果未确认"):
                    ops.act(dict(ARGS, expect="Done", expect_timeout=0), WIN, [node()], None)
                self.invoke.assert_called_once()
                self.invoke.reset_mock()

    def test_mcp_keyboard_target(self):
        with patch.object(ops, "resolve", return_value=WIN), patch.object(A, "activate_hwnd"), \
                patch.object(A, "type_text") as send, patch.object(A, "send_keys") as keys:
            mcp.t_type(dict(hwnd=42, text="^s"))
            mcp.t_keys(dict(pid=7, keys="^s"))
            send.assert_called_once_with("^s", target_hwnd=42)
            keys.assert_called_once_with("^s", target_hwnd=42)

    def test_focus_mismatch_and_strict(self):
        with patch.dict(A._guard, on=False, uia_only=False), patch.object(A, "user32") as api, \
                patch.object(A, "_type_text_raw") as send, patch.object(A, "_send_keys_raw") as keys:
            api.GetForegroundWindow.return_value = 5
            with self.assertRaises(S.GuardBlocked):
                A.type_text("abc", target_hwnd=42)
            A.configure_guard(None, uia_only=True)
            with self.assertRaises(S.GuardBlocked):
                A.send_keys("^s")
            send.assert_not_called()
            keys.assert_not_called()


if __name__ == "__main__":
    unittest.main()
