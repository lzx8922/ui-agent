# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""在「本次自动化生效屏」上显示一个半透明悬浮窗，提示 ui-agent 正在该屏操作。

设计（为什么这样）：
  - CLI 每次调用是短命进程，进程一退出窗口就没了；MCP 虽常驻但也可能被宿主重启。
    所以悬浮窗由**独立常驻的 daemon 进程**绘制，CLI/MCP 只写一份状态文件 ~/.uiagent/overlay.json。
  - daemon 按需读状态：有更新就把窗口移到指定屏、刷新文字；状态超过 ttl 没更新就隐藏，
    超过很久（30 分钟）没更新就自行退出（下次 publish 会重新拉起）。
  - 窗口 WS_EX_TOPMOST + LAYERED 半透明 + NOACTIVATE + TRANSPARENT（点击穿透）+ TOOLWINDOW
    （不进任务栏），不抢焦点、不吃鼠标、不出现在 Alt-Tab。
  - 纯 ctypes + GDI/GDI+，无新增依赖。所有外部调用都包 try/except，绝不因悬浮窗影响主功能。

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

from uiagent import glass, control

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
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
DEFAULT_CHARSET = 1
CLEARTYPE_QUALITY = 5
FW_NORMAL = 400
FW_BOLD = 700
TRANSPARENT_BK = 1
ERROR_ALREADY_EXISTS = 183

WIN_W, WIN_H = 366, 74
DEFAULT_TTL = 120.0        # 状态多久没更新就隐藏（秒）
DAEMON_IDLE_EXIT = 1800.0  # 多久没更新 daemon 自行退出（秒）
TIMER_MS = 25
CLASS_NAME = "UiAgentOverlayClass"
MUTEX_NAME = "uiagent-overlay-singleton"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def _rgb(r: int, g: int, b: int) -> int:
    return (b << 16) | (g << 8) | r


C_BG = _rgb(0x1E, 0x24, 0x30)      # 深蓝灰
C_TITLE = _rgb(0xF2, 0xF5, 0xFA)   # 近白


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


_action = ""
_app = ""
_stamp = None


def begin(action):
    global _action, _app, _stamp
    _action, _app, _stamp = action.removeprefix("ui_"), "", None


_HOSTS = {
    "opencode": "OpenCode", "opencode-desktop": "OpenCode", "opencode-cli": "OpenCode",
    "codex": "Codex", "workbuddy": "WorkBuddy", "trae": "TRAE", "trae cn": "TRAE",
    "cursor": "Cursor", "claude": "Claude", "codebuddy": "CodeBuddy",
    "antigravity": "Antigravity", "copilot": "Copilot",
}


def _caller_host():
    """Follow executable basenames only. No command lines, titles or token data."""
    class Entry(ctypes.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD),
                    ("name", wt.WCHAR * 260)]
    api = ctypes.WinDLL("kernel32")
    api.CreateToolhelp32Snapshot.restype = wt.HANDLE
    snap = api.CreateToolhelp32Snapshot(2, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return None
    handle = wt.HANDLE(snap)
    try:
        parents = {}
        item = Entry()
        item.size = ctypes.sizeof(item)
        ok = api.Process32FirstW(handle, ctypes.byref(item))
        while ok:
            parents[item.pid] = (item.parent, item.name)
            ok = api.Process32NextW(handle, ctypes.byref(item))
        pid = os.getppid()
        for _ in range(10):
            if not pid or pid not in parents:
                break
            pid, name = parents[pid]
            host = _HOSTS.get(Path(name).stem.casefold())
            if host:
                return host
    finally:
        api.CloseHandle(handle)
    return None


def _host():
    name = os.environ.get("UIAGENT_HOST", "").strip()
    if name:
        return name[:24]
    if any(os.environ.get(k) for k in ("OPENCODE", "OPENCODE_CLIENT", "OPENCODE_SESSION_ID")):
        return "OpenCode"
    # Use the caller's entry path, never the resolved shared WorkBuddy source.
    parts = [x.lower().lstrip(".") for x in Path(sys.argv[0]).parts]
    if "opencode" in parts:
        return "OpenCode"
    try:
        host = _caller_host()
        if host:
            return host
    except (AttributeError, OSError):
        pass
    if os.environ.get("CODEX_THREAD_ID"):
        return "Codex"
    for folder in parts:
        if folder != "workbuddy" and folder in _HOSTS:
            return _HOSTS[folder]
    return "UI-Agent"


def _progress(**fields):
    if _stamp is None:
        return
    try:
        current = state()
        if current.get("token") == _stamp and current.get("enabled"):
            current.update(fields)
            _write_state(current)
    except OSError:
        pass


def target(win):
    """Only display the process basename, never window titles or typed data."""
    global _app
    if not _stamp or not win or not win.get("pid"):
        return
    try:
        api = ctypes.WinDLL("kernel32")
        api.OpenProcess.restype = wt.HANDLE
        handle = api.OpenProcess(0x1000, False, int(win["pid"]))
        if not handle:
            return
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if api.QueryFullProcessImageNameW(wt.HANDLE(handle), 0, buf, ctypes.byref(size)):
                _app = Path(buf.value).stem[:28]
                _progress(app=_app)
        finally:
            api.CloseHandle(wt.HANDLE(handle))
    except (OSError, ValueError, AttributeError):
        pass


def yielding(active):
    _progress(phase="yield" if active else "active")


def finish(ok, outcome=None):
    global _stamp
    phase = outcome if outcome in ("busy", "blocked", "handoff") else ("done" if ok else "failed")
    _progress(phase=phase, ts=time.time())
    _stamp = None


def publish(mon=None, *, enabled: bool = True, reason: str = "", ttl: float = DEFAULT_TTL) -> dict:
    """CLI/MCP 每次配置围栏后调用：把当前生效屏写进状态文件，必要时拉起 daemon。

    enabled=False（隔离关闭 / --no-overlay）时只隐藏悬浮窗，不拉起 daemon。
    """
    st = state()
    global _stamp
    on = bool(enabled) and mon is not None
    _stamp = f"{os.getpid()}-{time.time_ns()}" if on else None
    new = {
        "enabled": on,
        "token": _stamp,
        "host": _host(),
        "app": _app,
        "action": _action,
        "phase": "active",
        "scale": getattr(mon, "dpi", 96) / 96.0,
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
_title = "ui-agent · 正在此屏操作"
_sub = ""
_mutex = None
_wndproc_ref = None  # 防止回调对象被 GC


def _font(height: int, bold: bool):
    return gdi32.CreateFontW(
        -height, 0, 0, 0, FW_BOLD if bold else FW_NORMAL,
        0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0,
        "Microsoft YaHei UI",
    )


_mode = "active"
_animate = False
_scale = 1.0
_dark = True
_esc = control.DoubleEscape()
_layout = None
_started = 0.0
_next_refresh = 0.0
_theme_at = 0.0
_transparent = True
_last_alpha = -1


def _draw(hdc: int) -> None:
    """Paint to an arbitrary DC. Only the signature, never a boxed bitmap."""
    try:
        glass.surface(hdc, WIN_W, WIN_H, _scale, _mode, _dark,
                      time.monotonic() if _animate else None)
    except Exception:
        brush = gdi32.CreateSolidBrush(_rgb(35, 90, 218))
        user32.FillRect(hdc, ctypes.byref(wt.RECT(0, 0, WIN_W, WIN_H)), brush)
        gdi32.DeleteObject(brush)
    gdi32.SetBkMode(hdc, TRANSPARENT_BK)

    def label(text, box, size, bold, center=False):
        font = _font(round(size*_scale), bold)
        old = gdi32.SelectObject(hdc, font)
        try:
            colors = (_rgb(255, 255, 255), _rgb(244, 253, 255))
            gdi32.SetTextColor(hdc, colors[0 if bold else 1])
            bounds = wt.RECT(*(round(v*_scale) for v in box))
            flags = DT_VCENTER | DT_SINGLELINE | 0x8000 | 0x800  # ellipsis, no accelerators
            user32.DrawTextW(hdc, text, -1, ctypes.byref(bounds), flags | int(center))
        finally:
            gdi32.SelectObject(hdc, old)
            gdi32.DeleteObject(font)

    if _mode == "start":
        label("UI-Agent", (4, 79, 228, 111), 21, True, True)
        label("正在连接 Windows UI 自动化", (3, 112, 229, 134), 12, False, True)
    elif _mode == "paused":
        label(_title, (52, 0, 108, 52), 15, True)
        label(_sub, (113, 0, 189, 52), 13, False)
    else:
        label(_title, (68, 15, 312, 41), 16, True)
        label(_sub, (68, 37, 312, 61), 13, False)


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
        if msg == WM_TIMER:
            _tick()
            return 0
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


def describe(st, age, stopped):
    phase = st.get("phase", "active")
    action = st.get("action", "")
    if stopped:
        if phase == "handoff":
            return "handoff", "已暂停 · 请手动验证", "处理后由你恢复"
        return "paused", "已暂停", "用户接管"
    if phase == "yield":
        return "paused", "让路中", "等待空闲"
    if action == "preview" and phase == "active":
        return "active", "正在读取控件", (st.get("host") or "UI-Agent") + "   /   Excel  ·  屏幕 2"
    if age < 0.55 and phase == "active":
        return "start", "UI-Agent", ""
    text = {"preview": "悬浮窗预览", "windows": "读取窗口列表", "tree": "正在读取控件", "find": "查找控件",
            "act": "操作控件", "type": "输入文字", "key": "发送按键", "keys": "发送按键",
            "watch": "监听界面变化", "launch": "启动程序", "activate": "切换窗口",
            "snapshot": "读取界面快照", "diff": "比较快照"}.get(action, "桌面操作")
    host = st.get("host") or "UI-Agent"
    app = st.get("app") or ""
    if app.casefold() in ("excel", "winword", "powerpnt"):
        app = {"excel": "Excel", "winword": "Word", "powerpnt": "PowerPoint"}[app.casefold()]
    sub = host + ("   /   " + app if app else "")
    if st.get("label"):
        sub += "  ·  " + (f"屏幕 {st['monitor_index']}" if app and st.get("monitor_index") else st["label"])
    if phase == "busy":
        return "busy", "已让路 · 本次未执行", sub
    if phase == "blocked":
        return "blocked", "操作受限 · 请检查", sub
    if phase == "handoff":
        return "done", "已恢复 · 未重放操作", sub
    if phase == "done":
        return "done", text + " · 调用完成", sub
    if phase == "failed":
        return "failed", text + " · 请检查结果", sub
    return "active", text, sub


def _tick() -> None:
    global _animate, _shown, _title, _sub, _mode, _scale, _layout, _started, _esc
    global _dark, _transparent, _theme_at, _next_refresh, _last_alpha, WIN_W, WIN_H
    clock = time.monotonic()
    if _shown and _esc.feed(bool(user32.GetAsyncKeyState(0x1b) & 0x8000), clock):
        control.pause()
        _next_refresh = 0
    if clock < _next_refresh:
        return
    st = state()
    if st.get("quit"):
        user32.PostQuitMessage(0)
        return
    now = time.time()
    idle = now - float(st.get("ts") or 0)
    ttl = float(st.get("ttl") or DEFAULT_TTL)
    stopped = control.paused()
    if stopped and control.needs_handoff():
        st["phase"] = "handoff"
    if st.get("phase") in ("done", "failed", "busy", "blocked", "handoff") and not stopped:
        ttl = min(ttl, 3.0)
    if not st.get("enabled") or not (0 <= idle <= ttl) or not st.get("work"):
        if _shown:
            user32.ShowWindow(_hwnd, SW_HIDE)
            _shown = False
            _esc = control.DoubleEscape()
        if idle > DAEMON_IDLE_EXIT:
            user32.PostQuitMessage(0)
        _next_refresh = clock + 0.25
        return
    if not _shown:
        _started = clock
    age = clock - _started
    _mode, _title, _sub = describe(st, age, stopped)
    if clock >= _theme_at or not _shown:
        _dark, _transparent = glass.theme()
        motion = wt.BOOL()
        # SPI_GETCLIENTAREAANIMATION. Respect Windows reduced motion.
        _animate = bool(user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(motion), 0) and motion.value)
        _theme_at = clock + 2
    work = st["work"]
    _scale = max(1.0, min(4.0, float(st.get("scale") or 1)))
    width, height, radius = {"start": (232, 164, 31), "paused": (214, 52, 26)}.get(
        _mode, (366, 74, 23))
    WIN_W, WIN_H = round(width*_scale), round(height*_scale)
    layout = (work, _mode, _title, _sub, _scale, _dark, _transparent)
    if layout != _layout or not _shown:
        gap = round(16*_scale)
        user32.SetWindowPos(_hwnd, 0, work[2]-WIN_W-gap, work[1]+gap,
                            WIN_W, WIN_H, SWP_NOZORDER | SWP_NOACTIVATE)
        d = round(2*radius*_scale)
        rgn = gdi32.CreateRoundRectRgn(0, 0, WIN_W+1, WIN_H+1, d, d)
        if rgn and not user32.SetWindowRgn(_hwnd, rgn, True):
            gdi32.DeleteObject(rgn)
        if not _layout or layout[-2:] != _layout[-2:]:
            glass.backdrop(_hwnd, _dark, _transparent)
        user32.InvalidateRect(_hwnd, None, False)
        _layout = layout
    elif _animate and _mode == "active":
        user32.InvalidateRect(_hwnd, None, False)
    fade = max(0, min(1, age/0.18, (ttl-idle)/0.24))
    alpha = round(232*fade) if _transparent else 255
    if alpha != _last_alpha:
        user32.SetLayeredWindowAttributes(_hwnd, 0, alpha, LWA_ALPHA)
        _last_alpha = alpha
    if not _shown:
        user32.ShowWindow(_hwnd, SW_SHOWNOACTIVATE)
        _shown = True
    _next_refresh = clock + (0.025 if age < 0.22 or ttl-idle < 0.35 else 0.11)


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
