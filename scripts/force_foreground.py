#!/usr/bin/env python
# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""强制把窗口提到前台（绕开 Windows 前台锁定），可选顺手点一下坐标。

    python force_foreground.py -w "记事本"
    python force_foreground.py -w "记事本" --click 640,480
    python force_foreground.py --hwnd 0x00123456

为什么需要它：run.py activate 只用 SetForegroundWindow，Windows 只允许"当前拥有
前台窗口的进程"把前台交出去，其他进程调用会被静默拒绝（返回 0）——于是窗口没真的
到前面，后续的坐标点击就落到了别的窗口上。这里用 AttachThreadInput 把本线程挂到
当前前台的输入队列上，绕过这个检查。

退出码：0 = 已在前台；1 = 尝试过但没成功；2 = 找不到窗口 / 参数错误。
"""
from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from uiagent import screen
if screen.load_config().get("background"):
    raise SystemExit("副屏后台模式禁止强制切换焦点")

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]

SW_RESTORE = 9
SW_SHOW = 5


def dpi_aware() -> str:
    """声明 DPI 感知，否则缩放 ≠100% 时坐标会被系统虚拟化，点过去就偏。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
        return "shcore/per-monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "user32/system"
    except Exception:
        return "none"


def force(hwnd: int, settle: float = 0.08) -> tuple[bool, int]:
    h = int(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, SW_RESTORE)
    else:
        user32.ShowWindow(h, SW_SHOW)
    time.sleep(0.05)

    fg = user32.GetForegroundWindow()
    if fg and int(fg) == h:
        return True, int(fg)

    pid = wintypes.DWORD()
    tid_fg = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid)) if fg else 0
    tid_me = kernel32.GetCurrentThreadId()

    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))

    user32.BringWindowToTop(h)
    ok = bool(user32.SetForegroundWindow(h))
    time.sleep(settle)

    if attached:
        # 必须解挂，否则本线程的输入队列会一直粘在对方身上
        user32.AttachThreadInput(tid_me, tid_fg, False)

    now = user32.GetForegroundWindow()
    return ok and int(now or 0) == h, int(now or 0)


def click_at(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.03)
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.02)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="force_foreground",
        description="强制窗口到前台（绕前台锁定），可选点击一个屏幕坐标。")
    ap.add_argument("-w", "--window", help="窗口标题子串")
    ap.add_argument("--pid", type=int, help="按进程号选窗口")
    ap.add_argument("--hwnd", type=lambda s: int(s, 0), help="窗口句柄，支持 0x")
    ap.add_argument("--click", metavar="X,Y", help="到前台后点这个屏幕坐标")
    ap.add_argument("--settle", type=float, default=0.08, help="到前台后等待秒数")
    ap.add_argument("--quiet", action="store_true")
    ns = ap.parse_args()

    if not (ns.window or ns.pid or ns.hwnd):
        ap.error("需要 -w / --pid / --hwnd 之一")

    from uiagent.uia import match_window

    win = match_window(ns.window, ns.pid, ns.hwnd)
    if not win:
        print(f"failed: 没找到窗口 ({ns.window or ns.pid or hex(ns.hwnd or 0)})", file=sys.stderr)
        return 2

    dpi = dpi_aware()
    ok, now = force(win["hwnd"], ns.settle)

    if not ns.quiet:
        tag = "ok" if ok else "failed"
        print(f"{tag} hwnd=0x{win['hwnd']:08X} title='{win.get('title','')[:60]}' dpi={dpi}")
        if not ok:
            print(f"  SetForegroundWindow 被拒，当前前台是 0x{now:08X}。"
                  "可能是目标进程卡死、或窗口属于更高完整性级别（UIPI）。",
                  file=sys.stderr)

    if ns.click and ok:
        try:
            x, y = (int(v) for v in ns.click.replace("，", ",").split(","))
        except ValueError:
            print("failed: --click 需要 X,Y 两个整数", file=sys.stderr)
            return 2
        time.sleep(0.05)
        click_at(x, y)
        if not ns.quiet:
            print(f"  clicked at {x},{y}")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
