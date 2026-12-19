# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""在「本次自动化生效屏」上显示一个半透明悬浮窗，提示 ui-agent 正在该屏操作。

设计（为什么这样）：
  - CLI 每次调用是短命进程，进程一退出窗口就没了；MCP 虽常驻但也可能被宿主重启。
    所以悬浮窗由**独立常驻的 daemon 进程**绘制，CLI/MCP 只写一份状态文件 ~/.uiagent/overlay.json。
  - daemon 每 500ms 读状态：有更新就把窗口移到指定屏、刷新文字；状态超过 ttl 没更新就隐藏，
    超过很久（30 分钟）没更新就自行退出（下次 publish 会重新拉起）。
  - 窗口 WS_EX_TOPMOST + LAYERED 半透明 + NOACTIVATE + TRANSPARENT（点击穿透）+ TOOLWINDOW
    （不进任务栏），不抢焦点、不吃鼠标、不出现在 Alt-Tab。
  - 纯 ctypes + GDI，无新增依赖。所有外部调用都包 try/except，绝不因悬浮窗影响主功能。

对外 API：
    publish(mon, enabled=True, reason="")   # CLI/MCP 每次配置围栏后调用
    stop()                                   # 立即隐藏并让 daemon 退出
    state() / state_path()                   # 供 screen --json / 自测查看
    daemon_main()                            # `python overlay.py --daemon` 入口
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    from . import screen as S
except ImportError:  # 作为独立脚本运行时（python overlay.py --daemon）
    # overlay.py 在 scripts/uiagent/，需把 scripts/ 放进 sys.path 才能 import uiagent 包
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import uiagent.screen as S  # type: ignore

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
# GetLastError 必须经 ctypes 的 use_last_error 通道读取，直接调 kernel32.GetLastError() 不可靠
kernel32_le = ctypes.WinDLL("kernel32", use_last_error=True)

# --- Win32 常量 ---
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x000E
WM_TIMER = 0x0113
WM_DESTROY = 0x0002
DT_LEFT = 0x00000000
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
DT_NOCLIP = 0x00000100
IMAGE_BITMAP = 0
LR_LOADFROMFILE = 0x00000010
SRCCOPY = 0x00CC0020
DEFAULT_CHARSET = 1
CLEARTYPE_QUALITY = 5
FW_NORMAL = 400
FW_BOLD = 700
TRANSPARENT_BK = 1
ERROR_ALREADY_EXISTS = 183

WIN_W, WIN_H = 392, 62     # 左侧头像区 + 文字区
AVATAR_SIZE = 40           # 头像边长（正方形，背景与窗口同色，直接 BitBlt）
AVATAR_PAD = 12            # 头像距窗口左边缘
TEXT_X = AVATAR_PAD + AVATAR_SIZE + 10  # 文字起始 x
DEFAULT_TTL = 120.0        # 状态多久没更新就隐藏（秒）
DAEMON_IDLE_EXIT = 1800.0  # 多久没更新 daemon 自行退出（秒）
TIMER_MS = 500
CLASS_NAME = "UiAgentOverlayClass"
MUTEX_NAME = "uiagent-overlay-singleton"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _rgb(r: int, g: int, b: int) -> int:
    return (b << 16) | (g << 8) | r


C_BG = _rgb(0x1E, 0x24, 0x30)      # 深蓝灰
C_ACCENT = _rgb(0x00, 0xD0, 0xFF)  # 青色竖条
C_TITLE = _rgb(0xF2, 0xF5, 0xFA)   # 近白
C_SUB = _rgb(0xA8, 0xB2, 0xC1)     # 浅灰


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", ctypes.c_void_p),   # wintypes 无 HCURSOR
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


class PAINTSTRUCT(ctypes.Structure):  # wintypes 无 PAINTSTRUCT
    _fields_ = [
        ("hdc", wt.HDC),
        ("fErase", wt.BOOL),
        ("rcPaint", wt.RECT),
        ("fRestore", wt.BOOL),
        ("fIncUpdate", wt.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


# --- ctypes 声明（句柄必须声明 restype，否则 64 位被截断）---
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_uint, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_uint
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.BeginPaint.argtypes = [wt.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = wt.HDC
user32.EndPaint.argtypes = [wt.HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.EndPaint.restype = wt.BOOL
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowPos.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.InvalidateRect.argtypes = [wt.HWND, ctypes.c_void_p, wt.BOOL]
user32.SetLayeredWindowAttributes.argtypes = [wt.HWND, wt.COLORREF, wt.BYTE, wt.DWORD]
user32.SetLayeredWindowAttributes.restype = wt.BOOL
user32.SetWindowRgn.argtypes = [wt.HWND, wt.HRGN, wt.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.FillRect.argtypes = [wt.HDC, ctypes.POINTER(wt.RECT), wt.HBRUSH]
user32.FillRect.restype = ctypes.c_int
user32.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT]
user32.DrawTextW.restype = ctypes.c_int
user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
                              ctypes.c_int, ctypes.c_int, wt.UINT]
user32.LoadImageW.restype = wt.HBITMAP
gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.BitBlt.restype = wt.BOOL
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.DeleteDC.argtypes = [wt.HDC]
gdi32.DeleteDC.restype = wt.BOOL

kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
kernel32.GetLastError.restype = wt.DWORD
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE
kernel32_le.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32_le.CreateMutexW.restype = wt.HANDLE

gdi32.CreateSolidBrush.argtypes = [wt.COLORREF]
gdi32.CreateSolidBrush.restype = wt.HBRUSH
gdi32.SetTextColor.argtypes = [wt.HDC, wt.COLORREF]
gdi32.SetTextColor.restype = wt.COLORREF
gdi32.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]
gdi32.SetBkMode.restype = ctypes.c_int
gdi32.CreateFontW.argtypes = [ctypes.c_int] * 8 + [wt.DWORD] * 4 + [ctypes.c_int, wt.LPCWSTR]
gdi32.CreateFontW.restype = wt.HFONT
gdi32.SelectObject.argtypes = [wt.HDC, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteObject.restype = wt.BOOL
gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
gdi32.CreateRoundRectRgn.restype = wt.HRGN


# --------------------------------------------------------------------------- #
# 状态文件
# --------------------------------------------------------------------------- #
def state_path() -> Path:
    return S.config_path().parent / "overlay.json"


def state() -> dict:
    try:
        d = json.loads(state_path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_state(st: dict) -> None:
    p = state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def daemon_alive() -> bool:
    """daemon 是否还活着（含窗口存在性检查，避免 pid 复用误判）。"""
    st = state()
    pid = int(st.get("daemon_pid") or 0)
    if not pid or not S._pid_alive(pid):
        return False
    try:
        return bool(user32.FindWindowW(CLASS_NAME, None))
    except Exception:
        return False


def publish(mon=None, *, enabled: bool = True, reason: str = "", ttl: float = DEFAULT_TTL) -> dict:
    """CLI/MCP 每次配置围栏后调用：把当前生效屏写进状态文件，必要时拉起 daemon。

    enabled=False（隔离关闭 / --no-overlay）时只隐藏悬浮窗，不拉起 daemon。
    """
    st = state()
    on = bool(enabled) and mon is not None
    new = {
        "enabled": on,
        "ts": time.time(),
        "ttl": float(ttl),
        "quit": False,
        "monitor_index": int(mon.index) if mon else None,
        "device": str(mon.device) if mon else "",
        "label": f"屏{mon.index}" if mon else "",
        "work": list(mon.work) if mon else None,
        "rect": list(mon.rect) if mon else None,
        "reason": str(reason or "")[:120],
        "daemon_pid": int(st.get("daemon_pid") or 0),
    }
    try:
        _write_state(new)
    except Exception:
        return new
    if on and not os.environ.get("UIAGENT_OVERLAY_DAEMON"):
        _ensure_daemon()
    return new


def stop() -> None:
    """隐藏悬浮窗并让 daemon 优雅退出。"""
    st = state()
    st["enabled"] = False
    st["quit"] = True
    st["ts"] = time.time()
    try:
        _write_state(st)
    except Exception:
        pass


def _ensure_daemon() -> None:
    if daemon_alive():
        return
    env = os.environ.copy()
    env["UIAGENT_OVERLAY_DAEMON"] = "1"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    flags |= getattr(subprocess, "DETACHED_PROCESS", 0)
    try:
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--daemon"],
            env=env, creationflags=flags,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        st = state()
        st["daemon_pid"] = proc.pid
        _write_state(st)
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# daemon：独立进程绘制悬浮窗
# --------------------------------------------------------------------------- #
_hwnd = 0
_shown = False
_work = None
_title = "ui-agent · 正在此屏操作"
_sub = ""
_mutex = None
_wndproc_ref = None  # 防止回调对象被 GC


_AVATAR_BMP = None  # 缓存 HBITMAP（daemon 进程内只加载一次）
_AVATAR_TRIED = False


def _avatar_bitmap():
    """加载头像 BMP（找不到/损坏则返回 None，悬浮窗降级为纯文字）。"""
    global _AVATAR_BMP, _AVATAR_TRIED
    if _AVATAR_TRIED:
        return _AVATAR_BMP
    _AVATAR_TRIED = True
    try:
        p = Path(__file__).resolve().parent / "assets" / "avatar.bmp"
        if not p.exists():
            return None
        h = user32.LoadImageW(0, str(p), IMAGE_BITMAP, 0, 0, LR_LOADFROMFILE)
        if h:
            _AVATAR_BMP = h
        return _AVATAR_BMP
    except Exception:
        return None


def _font(height: int, bold: bool):
    return gdi32.CreateFontW(
        -height, 0, 0, 0, FW_BOLD if bold else FW_NORMAL,
        0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0,
        "Microsoft YaHei UI",
    )


def _draw(hdc: int) -> None:
    """把悬浮窗内容画到任意 HDC（WM_PAINT 与自测共用）。"""
    gdi32.SetBkMode(hdc, TRANSPARENT_BK)
    full = wt.RECT(0, 0, WIN_W, WIN_H)
    brush = gdi32.CreateSolidBrush(C_BG)
    user32.FillRect(hdc, ctypes.byref(full), brush)
    gdi32.DeleteObject(brush)

    # 左侧头像（GitHub 头像去色后融入窗配色）；失败则降级为青色竖条
    bmp = _avatar_bitmap()
    if bmp:
        try:
            memdc = gdi32.CreateCompatibleDC(hdc)
            old = gdi32.SelectObject(memdc, bmp)
            y = (WIN_H - AVATAR_SIZE) // 2
            gdi32.BitBlt(hdc, AVATAR_PAD, y, AVATAR_SIZE, AVATAR_SIZE,
                         memdc, 0, 0, SRCCOPY)
            gdi32.SelectObject(memdc, old)
            gdi32.DeleteDC(memdc)
        except Exception:
            bmp = None
    if not bmp:
        bar = wt.RECT(0, 0, 6, WIN_H)
        brush2 = gdi32.CreateSolidBrush(C_ACCENT)
        user32.FillRect(hdc, ctypes.byref(bar), brush2)
        gdi32.DeleteObject(brush2)

    f1 = _font(17, True)
    old1 = gdi32.SelectObject(hdc, f1)
    gdi32.SetTextColor(hdc, C_TITLE)
    r1 = wt.RECT(TEXT_X, 6, WIN_W - 14, 30)
    user32.DrawTextW(hdc, _title, -1, ctypes.byref(r1),
                     DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOCLIP)
    gdi32.SelectObject(hdc, old1)
    gdi32.DeleteObject(f1)

    f2 = _font(12, False)
    old2 = gdi32.SelectObject(hdc, f2)
    gdi32.SetTextColor(hdc, C_SUB)
    r2 = wt.RECT(TEXT_X, 30, WIN_W - 14, 56)
    user32.DrawTextW(hdc, _sub, -1, ctypes.byref(r2),
                     DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOCLIP)
    gdi32.SelectObject(hdc, old2)
    gdi32.DeleteObject(f2)


def _paint(hwnd: int) -> None:
    ps = PAINTSTRUCT()
    hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
    if not hdc:
        return
    try:
        _draw(hdc)
    finally:
        user32.EndPaint(hwnd, ctypes.byref(ps))


def _wndproc(hwnd, msg, wparam, lparam):
    global _hwnd
    try:
        if msg == WM_PAINT:
            _paint(hwnd)
            return 0
        if msg == WM_ERASEBKGND:
            return 1
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
    except Exception:
        return 0


def _tick() -> None:
    global _hwnd, _shown, _work, _title, _sub
    st = state()
    if st.get("quit"):
        user32.PostQuitMessage(0)
        return
    now = time.time()
    ts = float(st.get("ts") or 0)
    idle = now - ts
    ttl = float(st.get("ttl") or DEFAULT_TTL)
    on = bool(st.get("enabled")) and 0 <= idle <= ttl
    if not on:
        if _shown:
            user32.ShowWindow(_hwnd, SW_HIDE)
            _shown = False
        if idle > DAEMON_IDLE_EXIT:
            user32.PostQuitMessage(0)
        return

    label = str(st.get("label") or "")
    device = str(st.get("device") or "")
    reason = str(st.get("reason") or "")
    sub = f"{label} · {device}".strip()
    if reason and reason != "偏好屏空闲":
        sub += f" · {reason[:34]}"
    _title = "ui-agent · 正在此屏操作"
    _sub = sub

    work = st.get("work")
    if work and list(work) != (_work or []):
        _work = list(work)
        x = int(_work[2]) - WIN_W - 20
        y = int(_work[1]) + 20
        user32.SetWindowPos(_hwnd, 0, x, y, WIN_W, WIN_H, SWP_NOZORDER | SWP_NOACTIVATE)
    if not _shown:
        user32.ShowWindow(_hwnd, SW_SHOWNOACTIVATE)
        _shown = True
    user32.InvalidateRect(_hwnd, None, True)


def daemon_main() -> int:
    """独立进程入口：注册窗口类、建分层窗口、定时读状态。"""
    global _hwnd, _mutex, _wndproc_ref
    try:
        S.set_dpi_awareness()
    except Exception:
        pass

    ctypes.set_last_error(0)
    _mutex = kernel32_le.CreateMutexW(None, True, MUTEX_NAME)
    if _mutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        return 0  # 已有 daemon 在跑

    hinst = kernel32.GetModuleHandleW(None)
    _wndproc_ref = WNDPROC(_wndproc)
    wc = WNDCLASSW()
    wc.style = 0
    wc.lpfnWndProc = _wndproc_ref
    wc.hInstance = hinst
    wc.lpszClassName = CLASS_NAME
    user32.RegisterClassW(ctypes.byref(wc))

    ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_LAYERED
    hwnd = user32.CreateWindowExW(ex, CLASS_NAME, "ui-agent overlay", WS_POPUP,
                                  0, 0, WIN_W, WIN_H, 0, 0, hinst, None)
    if not hwnd:
        return 1
    _hwnd = int(hwnd)
    user32.SetLayeredWindowAttributes(_hwnd, 0, 215, LWA_ALPHA)
    rgn = gdi32.CreateRoundRectRgn(0, 0, WIN_W, WIN_H, 14, 14)
    if rgn:
        user32.SetWindowRgn(_hwnd, rgn, True)

    _tick()  # 立即按当前状态显示/隐藏
    user32.SetTimer(_hwnd, 1, TIMER_MS, None)

    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    return 0


if __name__ == "__main__":
    if "--daemon" in sys.argv:
        raise SystemExit(daemon_main())
    print("use: python overlay.py --daemon   (or import publish()/stop())")
