# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""No desktop input, real user configuration, or external services."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mcp_server as mcp
import setup_opencode
from uiagent import control, events, operations as ops, safety, screen


def label(text, role="Text", states=()):
    return SimpleNamespace(name=text, role=role, states=states)


class SafeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.install(patch.dict(os.environ, UIAGENT_CONFIG=str(self.root / "config.json")))
        self.install(patch.object(mcp, "SAFE", True))
        self.install(patch.object(mcp.O, "begin"))
        self.install(patch.object(mcp.O, "finish"))
        self.send = self.install(patch.object(mcp, "send"))
        safety.begin()

    def install(self, change):
        self.addCleanup(change.stop)
        return change.start()

    def call(self, name, **args):
        mcp.handle({"id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
        return self.send.call_args.args[0]

    def test_advertised(self):
        mcp.handle({"id": 1, "method": "tools/list"})
        tools = {t["name"]: t for t in self.send.call_args.args[0]["result"]["tools"]}
        self.assertEqual(set(tools), safety.SAFE_TOOLS)
        self.assertNotIn("focus", tools["ui_act"]["inputSchema"]["properties"]["action"]["enum"])
        self.assertEqual(len(mcp.TOOLS), 11)

    def test_direct_calls_rejected(self):
        with patch.object(mcp, "_refresh_guard") as guard:
            for tool in ("ui_keys", "ui_type", "ui_launch", "ui_snapshot", "ui_diff", "unknown"):
                self.assertIn("error", self.call(tool))
            self.assertTrue(self.call("ui_act", hwnd=42, action="focus")["result"]["isError"])
            self.assertTrue(self.call("ui_act", action="click")["result"]["isError"])
            guard.assert_not_called()

    def test_missing_screen(self):
        with patch.object(screen, "load_config", return_value={"screen": "off"}), \
                patch.object(screen, "get_monitors", return_value=[]), patch.object(mcp, "top_windows") as top:
            self.assertTrue(self.call("ui_windows")["result"]["isError"])
            top.assert_not_called()

    def test_pin_unique_visible(self):
        with patch.object(mcp, "_refresh_guard"), patch.dict(mcp.HANDLERS, ui_act=MagicMock(return_value="ok")):
            result = self.call("ui_act", hwnd=1, action="click", unique=False, visible=False, dry_run=True)
            self.assertFalse(result["result"]["isError"])
            args = mcp.HANDLERS["ui_act"].call_args.args[0]
            self.assertTrue(args["unique"] and args["visible"])

    def test_handoff_without_display(self):
        with patch.object(mcp, "_refresh_guard") as guard:
            self.assertIn("HANDOFF_REQUIRED", str(self.call("ui_handoff")))
            self.assertTrue(control.paused())
            self.assertTrue(self.call("ui_act", hwnd=42, action="click")["result"]["isError"])
            self.assertIn("error", self.call("ui_resume"))
            guard.assert_not_called()
            control.resume()
            control.check()

    def test_challenges_stop_before_dispatch(self):
        for text in ("Verify you are human", "请输入短信验证码", "I'm not a robot", "请完成人机验证", "reCAPTCHA"):
            with patch.object(ops, "_dispatch") as dispatch:
                with self.assertRaisesRegex(control.Paused, "HANDOFF_REQUIRED"):
                    ops.act({"name": text}, {}, [label(text)], None)
                self.assertTrue(control.paused())
                dispatch.assert_not_called()
                control.resume()

    def test_ignore_hidden_and_values(self):
        n = label("Notes", "Edit")
        n.value = "I'm not a robot"
        safety.check_challenge([n, label("验证码", states=["offscreen"]), label("Login"), label("CAPTCHA docs")])
        self.assertFalse(control.paused())

    def test_password_target(self):
        field = label("Password", "Edit", ("password",))
        field.idx = 1
        with patch.object(ops, "_dispatch") as dispatch, patch.object(ops, "matches", return_value=[field]):
            with self.assertRaisesRegex(control.Paused, "HANDOFF_REQUIRED"):
                ops.act({"action": "setvalue", "text": "test"}, {}, [field], None)
            dispatch.assert_not_called()

    def test_empty_shell(self):
        with patch.object(ops, "inspect_target", return_value=({}, [label("Page", "Window")])):
            with self.assertRaisesRegex(ops.OperationError, "UIA_UNAVAILABLE"):
                mcp.t_tree({"hwnd": 42})
            with self.assertRaisesRegex(ops.OperationError, "UIA_UNAVAILABLE"):
                mcp.t_act({"hwnd": 42, "action": "click", "unique": True})

    def test_empty_tree(self):
        with self.assertRaisesRegex(ops.OperationError, "UIA_UNAVAILABLE"):
            ops.act({"name": "OK"}, {}, [], None)

    def test_audit_privacy(self):
        safety.dispatched("value_set")
        safety.record("cli", "act", "ok", "setvalue")
        self.call("secret-title", text="secret-123", action="secret-action")
        data = (self.root / "audit.jsonl").read_text("utf8")
        self.assertNotIn("secret", data)
        a, b = map(json.loads, data.splitlines())
        self.assertEqual(a["channel"], "Value")
        self.assertEqual(b["status"], "blocked")
        self.assertNotIn("channel", b)

    def test_log_rotation_and_error(self):
        path = self.root / "audit.jsonl"
        path.write_bytes(b"x" * 524288)
        safety.record("cli", "tree", "ok")
        self.assertEqual(path.with_suffix(".jsonl.1").stat().st_size, 524288)
        with patch.object(Path, "open", side_effect=PermissionError):
            safety.record("cli", "tree", "ok")

    def test_event_handlers(self):
        with events.Changes() as ev:
            ev.active.set()
            for handler in (events._Structure(), events._Properties()):
                handler.signal = ev.dirty
                callback = getattr(handler, "HandleStructureChangedEvent", None) or handler.HandlePropertyChangedEvent
                callback(None, None, 0, None)
                self.assertTrue(ev.dirty.is_set())
                ev.sleep(1)
                self.assertFalse(ev.dirty.is_set())

    def test_event_fallback_and_cleanup(self):
        with events.Changes() as ev, patch.object(events.time, "sleep") as sleep:
            ev.sleep(0.75, fallback=0.2)
            sleep.assert_called_once_with(0.2)
            with patch.object(events, "UIA") as uia:
                api = uia.return_value.api
                api.AddPropertyChangedEventHandlerNativeArray.side_effect = RuntimeError
                with self.assertRaises(RuntimeError):
                    ev._subscribe(42)
                api.RemoveStructureChangedEventHandler.assert_called_once()
                self.assertFalse(ev.active.is_set())
        self.assertTrue(ev.stop.is_set())

    def test_opencode_merge(self):
        p = self.root / "opencode.json"
        before = {"mcp": {"servers": {"other": {}}}, "permissions": [{"action": "shell"}]}
        p.write_text(json.dumps(before), "utf8")
        self.assertTrue(setup_opencode.install(p))
        self.assertFalse(setup_opencode.install(p))
        config = json.loads(p.read_bytes())
        self.assertEqual(before["permissions"], config["permissions"])
        self.assertIn("other", config["mcp"]["servers"])
        self.assertFalse(config["mcp"]["servers"]["uia"]["codemode"])
        rules = config["agents"]["ui-agent"]["permissions"]
        self.assertEqual(rules[0], {"action": "*", "resource": "*", "effect": "deny"})
        self.assertEqual({r["action"] for r in rules[1:]}, {"uia_" + t for t in safety.SAFE_TOOLS})

    def test_config_conflict(self):
        p = self.root / "opencode.json"
        original = b'{"agents":{"ui-agent":{"system":"custom"}}}'
        p.write_bytes(original)
        with self.assertRaises(ValueError):
            setup_opencode.install(p)
        self.assertEqual(p.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
