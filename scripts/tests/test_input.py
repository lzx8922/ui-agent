# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""No real keyboard, clipboard or window access."""
import ctypes
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from uiagent import actions as A


class InputTests(unittest.TestCase):
    def test_native_size(self):
        self.assertEqual(ctypes.sizeof(A._INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

    def test_literal(self):
        with patch.object(A, "_send_keys_raw") as keys, patch.object(A, "_send_unicode") as send:
            for text in ("^s", "{ENTER}", "A+B", "%{F4}", "中文💡"):
                A._type_text_raw(text)
                send.assert_called_once_with(text)
                send.reset_mock()
            keys.assert_not_called()
            self.assertEqual(A._type_text_raw(""), "noop")
            send.assert_not_called()

    @patch.object(A, "_note_self_input")
    @patch.object(A, "user32")
    def test_utf16(self, api, note):
        api.SendInput.return_value = 6
        A._send_unicode("汉💡")
        n, events, size = api.SendInput.call_args.args
        self.assertEqual((n, size), (6, ctypes.sizeof(A._INPUT)))
        self.assertEqual([(e.type, e.u.ki.wScan, e.u.ki.dwFlags) for e in events],
                         [(1, code, flag) for code in (0x6c49, 0xd83d, 0xdca1) for flag in (4, 6)])

    @patch.object(A, "_note_self_input")
    @patch.object(A, "user32")
    def test_incomplete_stops(self, api, note):
        for sent in (0, 1):
            api.SendInput.return_value = sent
            with self.assertRaisesRegex(A.InputIncomplete, f"{sent}/2"):
                A._type_text_raw("a")
            api.SendInput.assert_called_once()
            api.OpenClipboard.assert_not_called()
            api.keybd_event.assert_not_called()
            api.reset_mock()


if __name__ == "__main__":
    unittest.main()
