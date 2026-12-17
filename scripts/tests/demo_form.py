# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""演示窗口：纯 ctypes 手搓的原生 Win32 窗口，专门给自测当靶子。

为什么不用 tkinter：Tk 的控件不是独立 HWND，UIA 树里几乎是空的；
标准 Win32 控件（EDIT / BUTTON / STATIC）才是 UIA 支持最完整的那一类。

单独跑：python tests/demo_form.py
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

LRESULT = ctypes.c_ssize_t
WPARAM_T = ctypes.c_size_t
LPARAM_T = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM_T, LPARAM_T)

# 64 位下必须显式声明，否则 ctypes 默认按 32 位 int 转换会溢出
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM_T, LPARAM_T]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = wt.HWND
user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM_T, LPARAM_T]
user32.SendMessageW.restype = LRESULT

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE, WS_CHILD = 0x10000000, 0x40000000
WS_TABSTOP, WS_BORDER = 0x00010000, 0x00800000
BS_AUTOCHECKBOX = 0x0003
WM_CREATE, WM_DESTROY, WM_CLOSE, WM_COMMAND = 0x0001, 0x0002, 0x0010, 0x0111
BM_GETCHECK = 0x00F0

ID_BTN, ID_CHK = 1001, 1002
h_edit = h_btn = h_chk = h_lbl = 0


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON),
    ]


def _text(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd) + 1
    buf = ctypes.create_unicode_buffer(n)
    user32.GetWindowTextW(hwnd, buf, n)
    return buf.value


def _create(parent, cls: str, text: str, style: int, x, y, w, h, cid=0):
    return user32.CreateWindowExW(
        0, cls, text, style, x, y, w, h, parent,
        ctypes.c_void_p(cid) if cid else None, kernel32.GetModuleHandleW(None), None,
    )


@WNDPROC
def wndproc(hwnd, msg, wparam, lparam):
    global h_edit, h_btn, h_chk, h_lbl
    if msg == WM_CREATE:
        h_edit = _create(hwnd, "EDIT", "hello", WS_CHILD | WS_VISIBLE | WS_BORDER | WS_TABSTOP,
                         20, 42, 400, 26)
        h_chk = _create(hwnd, "BUTTON", "Enable extra",
                        WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_AUTOCHECKBOX,
                        20, 80, 200, 24, ID_CHK)
        h_btn = _create(hwnd, "BUTTON", "Submit",
                        WS_CHILD | WS_VISIBLE | WS_TABSTOP, 20, 112, 120, 30, ID_BTN)
        h_lbl = _create(hwnd, "STATIC", "(waiting)", WS_CHILD | WS_VISIBLE, 20, 156, 400, 26)
        return 0
    if msg == WM_COMMAND and (wparam & 0xFFFF) == ID_BTN:
        name = _text(h_edit)
        extra = user32.SendMessageW(h_chk, BM_GETCHECK, 0, 0) == 1
        user32.SetWindowTextW(h_lbl, f"Hello, {name}{' !' if extra else ''}")
        return 0
    if msg == WM_CLOSE:
        user32.DestroyWindow(hwnd)
        return 0
    if msg == WM_DESTROY:
        user32.PostQuitMessage(0)
        return 0
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def main() -> None:
    hinst = kernel32.GetModuleHandleW(None)
    cls = "UIAgentDemoWnd"
    wc = WNDCLASSEXW(
        ctypes.sizeof(WNDCLASSEXW), 0, wndproc, 0, 0, hinst,
        user32.LoadIconW(None, ctypes.c_wchar_p(32512)),
        user32.LoadCursorW(None, ctypes.c_wchar_p(32512)),
        ctypes.c_void_p(6), None, cls,
        user32.LoadIconW(None, ctypes.c_wchar_p(32512)),
    )
    user32.RegisterClassExW(ctypes.byref(wc))
    hwnd = user32.CreateWindowExW(0, cls, "UIAgent Demo", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                                  400, 260, 470, 250, None, None, hinst, None)
    user32.ShowWindow(hwnd, 5)
    user32.UpdateWindow(hwnd)
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


if __name__ == "__main__":
    main()
