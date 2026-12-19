# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Headless overlay, takeover and cross-process control checks."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from uiagent import actions, cli, control, glass, overlay, screen
with patch.object(screen, "load_config", return_value={"screen": "off"}):
    import mcp_server


class GlassControlTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, UIAGENT_CONFIG=str(Path(folder.name)/"config.json"),
                         UIAGENT_HOST="Demo", UIAGENT_OVERLAY_DAEMON="1")
        env.start()
        self.addCleanup(env.stop)
        overlay.begin("tree")
        self.mon = screen.Monitor(2, 2, "Demo", (-1200, 0, 0, 800),
                                  (-1200, 0, 0, 760), False, 144)

    def command(self, *args):
        return subprocess.run([sys.executable, str(ROOT/"run.py"), *args],
                              capture_output=True, text=True, timeout=20)

    def test_two_distinct_presses(self):
        esc = control.DoubleEscape()
        self.assertFalse(esc.feed(True, 0))
        self.assertFalse(esc.feed(True, .5))
        self.assertFalse(esc.feed(False, .6))
        self.assertTrue(esc.feed(True, 1))
        self.assertFalse(esc.feed(True, 1.1))

    def test_slow_presses_ignored(self):
        esc = control.DoubleEscape()
        self.assertFalse(esc.feed(True, 1))
        esc.feed(False, 1.4)
        self.assertFalse(esc.feed(True, 2.1))

    def test_persistent_pause(self):
        self.assertEqual(self.command("pause").returncode, 0)
        self.assertTrue(control.paused())
        # Invalid target even if the check were to regress.
        r = self.command("--screen", "off", "type", "--hwnd", "-1", "never send")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(self.command("resume").returncode, 0)
        self.assertFalse(control.paused())

    def test_pause_mcp(self):
        control.pause()
        with patch.object(mcp_server, "ok") as ok, patch.object(actions, "type_text") as send:
            mcp_server.handle(dict(id=1, method="tools/call",
                                   params=dict(name="ui_type", arguments=dict(text="abc"))))
            send.assert_not_called()
            self.assertTrue(ok.call_args.args[1]["isError"])

    def test_pause_at_input_boundary(self):
        control.pause()
        with patch.object(actions, "user32") as api:
            with self.assertRaises(control.Paused):
                actions._tap(0x41)
            api.keybd_event.assert_not_called()
            with self.assertRaises(control.Paused):
                actions.invoke(None)

    def test_mutual_exclusion(self):
        with control.exclusive():
            r = self.command("--screen", "off", "key", "--hwnd", "-1", "^s")
            self.assertEqual(r.returncode, 3, r.stderr)
            self.assertIn("Agent", r.stderr)
        with control.exclusive():
            pass

    def test_overlay_state(self):
        st = overlay.publish(self.mon)
        self.assertEqual(st["scale"], 1.5)
        self.assertEqual(overlay.describe(st, .2, False)[0], "start")
        self.assertEqual(overlay.describe(st, 1, False)[2], "Demo  ·  屏2")
        overlay.yielding(True)
        self.assertEqual(overlay.describe(overlay.state(), 1, False)[0], "paused")
        overlay.yielding(False)
        self.assertEqual(overlay.describe(overlay.state(), 1, False)[0], "active")
        overlay.finish(True)
        self.assertEqual(overlay.describe(overlay.state(), 1, False)[0], "done")
        self.assertEqual(overlay.describe(overlay.state(), 1, True)[0], "paused")

    def test_no_title_or_text_in_badge(self):
        overlay.publish(self.mon)
        overlay.target({"pid": os.getpid(), "title": "private message"})
        self.assertNotIn("private message", str(overlay.state()))
        self.assertTrue(overlay.state()["app"])

    def test_stale_result(self):
        st = overlay.publish(self.mon)
        overlay._write_state(dict(st, token="another-task"))
        overlay.finish(False)
        self.assertEqual(overlay.state()["phase"], "active")

    def test_timer_dispatch(self):
        with patch.object(overlay, "_tick") as tick:
            overlay._wndproc(1, overlay.WM_TIMER, 1, 0)
            tick.assert_called_once()

    def test_native_surface(self):
        # A private memory DC, no desktop capture and no visible windows.
        g = overlay.gdi32
        g.CreateBitmap.restype = ctypes.c_void_p
        dc = g.CreateCompatibleDC(None)
        bitmap = g.CreateBitmap(550, 250, 1, 32, None)
        old = g.SelectObject(dc, bitmap)
        try:
            for dark in (True, False):
                for mode in ("start", "active", "paused"):
                    glass.surface(dc, 550, 250, 1.5, mode, dark)
        finally:
            g.SelectObject(dc, old)
            g.DeleteObject(bitmap)
            g.DeleteDC(dc)


if __name__ == "__main__":
    unittest.main()
