# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Synthetic relocations. No Windows input or external targets."""
import sys
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uiagent import actions, cli, operations as ops, screen, fingerprint as fp
from uiagent.uia import Node
with patch.object(screen, "load_config", return_value={"screen": "off"}):
    import mcp_server as mcp

WIN = dict(hwnd=42, pid=8)
BASE = dict(hwnd=42, name="Save", dry_run=True, remember=True, exact=True)
ACTION = dict(hwnd=42, action="click", delay=0)


def button(i=1, name="Save", aid="saveDraft", role="Button", parent=(), **kw):
    return Node(i, len(parent)+1, parent+(i,), role, 50000, name, aid, "demo",
                "sensitive input", None, **kw)


class Relocation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, UIAGENT_CONFIG=str(Path(tmp.name)/"config.json"))
        env.start()
        self.addCleanup(env.stop)
        self.nodes = [button(0, "Close", "close"), button()]
        self.token = self.capture(self.nodes)
        self.args = dict(ACTION, fingerprint=self.token)

    def capture(self, nodes, **opts):
        return ops.act(dict(BASE, **opts), WIN, nodes, None).split("fingerprint=")[1]

    def test_stateless(self):
        self.assertEqual(self.token, self.capture(self.nodes))
        self.assertRegex(self.token, r"^ua1(-[a-f0-9]{32}){3}$")
        self.assertNotIn("sensitive", self.token)

    def test_moves_without_old_index(self):
        moved = button(8)
        with patch.object(actions, "background", return_value=False), \
                patch.object(actions, "guard_state", return_value={"uia_only": True}), \
                patch.object(ops, "_dispatch", return_value="invoked") as send:
            result = ops.act(self.args, WIN, [button(1, "Discard", "discard"), moved], None)
            self.assertIn("relocated=true", result)
            send.assert_called_once()
            self.assertIs(send.call_args.args[1], moved)

    def test_duplicate_at_old_path(self):
        with self.assertRaisesRegex(fp.Uncertain, "AMBIGUOUS"):
            ops.act(self.args, WIN, self.nodes+[button(6)], None)

    def test_index_cannot_hide_duplicates(self):
        with self.assertRaisesRegex(fp.Uncertain, "AMBIGUOUS"):
            self.capture([button(), button(2)], index=1)

    def test_window_scope(self):
        for win in (dict(WIN, pid=9), dict(WIN, hwnd=7), dict(WIN, pid=0)):
            with self.assertRaises(fp.Uncertain):
                ops.act(self.args, win, self.nodes, None)

    def test_replacement(self):
        for n in (button(name="Delete"), button(aid="other"), button(role="CheckBox"),
                  button(states=["password"]), button(states=["offscreen"]),
                  button(states=["disabled"]), button(truncated=True)):
            with self.assertRaises(fp.Uncertain):
                ops.act(self.args, WIN, [n], None)

    def test_weak_and_clipped(self):
        for n in (button(aid=""), button(aid="cut\u2026")):
            with self.assertRaises(fp.Uncertain):
                self.capture([n])

    def test_group_identity(self):
        group = button(0, "Draft", "group", "Pane")
        target = button(parent=(0,))
        token = self.capture([group, target])
        with self.assertRaisesRegex(fp.Uncertain, "NO_MATCH"):
            ops.act(dict(ACTION, fingerprint=token), WIN,
                    [button(0, "Public", "group", "Pane"), target], None)

    def test_no_id_needs_neighbor(self):
        nodes = [button(0, "Draft", "group", "Pane"),
                 button(0, "File", "file", "Text", (0,)), button(aid="", parent=(0,))]
        token = self.capture(nodes)
        args = dict(ACTION, fingerprint=token, dry_run=True)
        self.assertIn("confidence=context", ops.act(args, WIN, nodes, None))
        with self.assertRaisesRegex(fp.Uncertain, "LOW_CONFIDENCE"):
            ops.act(args, WIN, [nodes[0], nodes[-1]], None)

    def test_no_downgrade(self):
        with patch.object(actions, "guard_state", return_value={"uia_only": False}), \
                patch.object(ops, "_dispatch") as send:
            with self.assertRaises(screen.GuardBlocked):
                ops.act(self.args, WIN, self.nodes, None)
            send.assert_not_called()

    def test_bad_options(self):
        for opts in (dict(BASE, dry_run=False), dict(BASE, hwnd=None),
                     dict(self.args, fingerprint=""), dict(self.args, fingerprint="ua2-bad"),
                     dict(self.args, index=0), dict(self.args, action="focus"),
                     dict(self.args, remember=True), dict(self.args, path="1")):
            with self.assertRaises(fp.Uncertain):
                fp.options(opts)

    def test_raw_view_mismatch(self):
        with self.assertRaisesRegex(fp.Uncertain, "NO_MATCH"):
            ops.act(dict(self.args, raw=True), WIN, self.nodes, None)

    def test_mcp(self):
        with patch.object(ops, "inspect_target", return_value=(WIN, self.nodes)), \
                patch.object(mcp, "_target") as legacy:
            output = mcp.t_act(dict(BASE, action="click"))
            self.assertIn(self.token, output)
            self.assertIn("confidence=high", mcp.t_act(dict(self.args, dry_run=True)))
            legacy.assert_not_called()
        with patch.object(mcp, "SAFE", True):
            schema = next(t for t in mcp.advertised_tools() if t["name"] == "ui_act")
            self.assertIn("fingerprint", schema["inputSchema"]["properties"])

    def test_invalid_mcp_null(self):
        with patch.object(mcp, "_target") as legacy, self.assertRaises(fp.Uncertain):
            mcp.t_act(dict(ACTION, fingerprint=None, name="Save"))
        legacy.assert_not_called()

    def test_background_gate_preserved(self):
        with patch.object(actions, "background", return_value=True), \
                patch.object(actions, "guard_state", return_value={"uia_only": True}), \
                patch.object(ops, "_background_gate", side_effect=ops.UserBusy("busy")), \
                patch.object(ops, "_dispatch") as send:
            with self.assertRaises(ops.UserBusy):
                ops.act(self.args, WIN, [button(4)], None)
            send.assert_not_called()

    def test_cli(self):
        ns = cli.build_parser().parse_args(["act", "--hwnd", "42", "--fingerprint",
                                            self.token, "--dry-run"])
        with patch.object(ops, "inspect_target", return_value=(WIN, self.nodes)), \
                patch.object(cli, "_open") as legacy, patch("builtins.print") as output:
            cli.cmd_act(ns)
            self.assertIn("relocated=false", output.call_args.args[0])
            legacy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
