# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""双屏隔离：把自动化限定在一块屏幕上，尽量不打扰用户正在用的另一块屏幕。

Windows 的客观限制（必须先说明，写代码也绕不过）：
  - 整个登录会话只有**一个**鼠标指针、**一套**键盘输入、**一个**前台窗口焦点。
  - 没有「第二套光标/焦点」可用，所以真正意义上的「两边同时用鼠标键盘互不影响」
    在 Win32 层面不存在。

因此这里的隔离做了四层，按打扰从低到高：
  1. DPI 感知（Per-Monitor v2）：混合 DPI 双屏（如 125% + 150%）下坐标才是真实像素，
     否则 UIA 矩形和 SetCursorPos 对不上，点过去会偏——这本身也是原版在双屏上的隐患。
  2. 屏幕围栏：指定自动化屏（默认非主屏）。窗口先被摆到该屏并限制在屏内，
     所有坐标点击前检查 (x, y) 必须落在该屏；用户屏上的窗口一律不碰。
  3. UIA pattern 优先（Invoke / Value / Toggle / Select / Expand）：由控件自己处理，
     不移动鼠标、不抢焦点，用户在另一屏做什么都互不干扰。
  4. 必须物理键鼠时的礼让：
       - GetLastInputInfo 检测用户最近有没有在操作，有就等一会（yield）；
       - 操作前记下鼠标位置和前台窗口，操作后还原光标和前台窗口；
       - 严格模式 uia_only=True 时干脆禁用一切鼠标/键盘注入。

注意：GetLastInputInfo 也会把本脚本注入的输入算进去，所以要用
「距上次自身注入的时间」区分用户输入和自身输入。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
try:
    shcore = ctypes.windll.shcore
except Exception:  # pragma: no cover
    shcore = None

user32.GetForegroundWindow.restype = wt.HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL
user32.IsIconic.argtypes = [wt.HWND]
user32.IsIconic.restype = wt.BOOL
user32.IsZoomed.argtypes = [wt.HWND]
user32.IsZoomed.restype = wt.BOOL
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.SetWindowPos.restype = wt.BOOL
user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.c_void_p]
user32.GetMonitorInfoW.restype = wt.BOOL


class GuardBlocked(RuntimeError):
    """安全围栏拦截：不满足隔离条件，本次动作没有执行。"""


_DPI_SET = False


def set_dpi_awareness() -> str:
    """声明 Per-Monitor v2 DPI 感知（幂等）。必须在任何 UIA/窗口坐标读取之前调用。"""
    global _DPI_SET
    if _DPI_SET:
        return "already"
    # Win10 1703+：PER_MONITOR_AWARE_V2 = -4
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wt.BOOL
        if fn(ctypes.c_void_p(-4 & 0xFFFFFFFFFFFFFFFF)):
            _DPI_SET = True
            return "per-monitor-v2"
    except Exception:
        pass
    try:
        if shcore is not None:
            hr = shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            if hr == 0:
                _DPI_SET = True
                return "per-monitor"
    except Exception:
        pass
    try:
        if user32.SetProcessDPIAware():
            _DPI_SET = True
            return "system"
    except Exception:
        pass
    return "none"


@dataclass(frozen=True)
class Monitor:
    index: int                 # 枚举顺序，1 起（run.py 里的屏号 1/2 就是这个）
    number: int                # \\.\DISPLAYn 的 n
    device: str
    rect: tuple[int, int, int, int]   # 物理像素：left, top, right, bottom
    work: tuple[int, int, int, int]
    primary: bool
    dpi: int = 96
    hmon: int = field(default=0, compare=False, repr=False)

    @property
    def width(self) -> int:
        return self.rect[2] - self.rect[0]

    @property
    def height(self) -> int:
        return self.rect[3] - self.rect[1]

    @property
    def work_width(self) -> int:
        return self.work[2] - self.work[0]

    @property
    def work_height(self) -> int:
        return self.work[3] - self.work[1]

    def contains_point(self, x: float, y: float) -> bool:
        l, t, r, b = self.rect
        return l <= x < r and t <= y < b

    def contains_rect(self, rect, tol: int = 0) -> bool:
        l, t, r, b = rect
        ml, mt, mr, mb = self.rect
        return l >= ml - tol and t >= mt - tol and r <= mr + tol and b <= mb + tol

    def overlap_ratio(self, rect) -> float:
        l, t, r, b = rect
        ix = max(0, min(r, self.rect[2]) - max(l, self.rect[0]))
        iy = max(0, min(b, self.rect[3]) - max(t, self.rect[1]))
        area = max(0, r - l) * max(0, b - t)
        return (ix * iy / area) if area else 0.0

    def to_dict(self) -> dict:
        return {"index": self.index, "number": self.number, "device": self.device,
                "primary": self.primary, "rect": list(self.rect), "work": list(self.work),
                "width": self.width, "height": self.height, "dpi": self.dpi,
                "scale": round(self.dpi / 96.0, 2)}


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", wt.WCHAR * 32),
    ]


def get_monitors() -> list[Monitor]:
    """枚举显示器（物理像素坐标，要求已 set_dpi_awareness）。"""
    set_dpi_awareness()
    out: list[Monitor] = []
    proc_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC,
                                   ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(hmon, hdc, lprc, lparam):
        mi = _MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(mi)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return True
        dpi = 96
        if shcore is not None:
            try:
                dx = wt.UINT()
                dy = wt.UINT()
                if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                    dpi = int(dx.value)
            except Exception:
                pass
        dev = mi.szDevice
        m = re.search(r"DISPLAY(\d+)$", dev, re.I)
        idx = len(out) + 1
        out.append(Monitor(
            index=idx,
            number=int(m.group(1)) if m else idx,
            device=dev,
            rect=(mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right, mi.rcMonitor.bottom),
            work=(mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom),
            primary=bool(mi.dwFlags & 1),
            dpi=dpi,
            hmon=int(hmon) if hmon else 0,
        ))
        return True

    user32.EnumDisplayMonitors(None, None, proc_type(cb), 0)
    out.sort(key=lambda x: x.index)
    return out


def resolve_screen(spec=None, monitors: list[Monitor] | None = None) -> Monitor:
    """把 'auto' / 'primary' / 'secondary' / '2' / 'DISPLAY2' 解析成 Monitor。"""
    ms = monitors if monitors is not None else get_monitors()
    if not ms:
        raise GuardBlocked("没有检测到任何显示器")
    s = "auto" if spec is None else str(spec).strip().lower()
    if s in ("", "auto", "any"):
        return next((m for m in ms if not m.primary), ms[0])
    if s in ("primary", "main", "主屏", "主"):
        return next((m for m in ms if m.primary), ms[0])
    if s in ("secondary", "second", "other", "副屏", "副"):
        return next((m for m in ms if not m.primary), ms[0])
    if s.startswith("display"):
        s = s[len("display"):]
    if s.startswith("\\\\.\\display"):
        s = s[len("\\\\.\\display"):]
    if s.isdigit():
        n = int(s)
        for m in ms:
            if m.number == n:
                return m
        if 1 <= n <= len(ms):
            return ms[n - 1]
        raise GuardBlocked(f"没有编号为 {n} 的显示器（共 {len(ms)} 块："
                           f"{', '.join(str(m.index) for m in ms)}）")
    raise GuardBlocked(f"无法识别的屏幕参数: {spec!r}（可用 auto / primary / secondary / 1 / 2）")


def is_off(spec) -> bool:
    return spec is None or str(spec).strip().lower() in ("", "off", "none", "0", "false", "no")


# --------------------------------------------------------------------------- #
# 配置持久化： ~/.uiagent/config.json
# --------------------------------------------------------------------------- #
DEFAULT_CONFIG = {
    "background": False,       # 强制副屏后台 UIA，拒绝所有全局输入和前台切换
    "screen": None,            # None=不启用隔离；"auto"=非主屏；"1"/"2"/"primary"/"secondary"
    "auto_switch": True,       # 自动切换：用户占用了偏好屏（全屏/媒体/前台/近期输入）就临时换到另一块屏
    "occupy_idle_ms": 5000,    # 真实用户输入在这个毫秒内认为「正在使用某块屏」
    "auto_move": True,         # 目标窗口不在自动化屏上时自动把它搬过去
    "yield_ms": 350,           # 用户最近 N ms 内有输入就让路
    "yield_wait_ms": 1200,     # 最多等多久（还忙就退出码 3，稍后重试）
    "restore_focus": True,     # 物理键鼠后把焦点还给原来的窗口
    "restore_cursor": True,    # 物理鼠标点击后把光标挪回原位
    "uia_only": False,         # True=禁用一切鼠标/键盘注入，只做 UIA pattern
    "overlay": True,           # 在自动化生效屏显示「ui-agent 正在此屏操作」悬浮窗（v1.3）
    "overlay_ttl": 120,        # 悬浮窗状态多久没更新就隐藏（秒）
}


def config_path() -> Path:
    p = os.environ.get("UIAGENT_CONFIG")
    return Path(p) if p else (Path.home() / ".uiagent" / "config.json")


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    p = config_path()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError("expected an object")
        cfg.update({k: d[k] for k in DEFAULT_CONFIG if k in d})
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as exc:
        raise GuardBlocked("配置不可读，已停止以避免意外启用键鼠输入") from exc
    if cfg["background"]:
        pin_background(cfg)
    return cfg


def pin_background(cfg):
    cfg.update(background=True, screen="secondary", auto_switch=False,
               auto_move=False, uia_only=True, restore_focus=False, restore_cursor=False)


def background_monitor(monitors=None):
    ms = get_monitors() if monitors is None else monitors
    mon = next((m for m in ms if not m.primary), None)
    if mon is None or not any(m.primary for m in ms):
        raise GuardBlocked("后台模式需要独立副屏，禁止回退到主屏")
    return mon


def check_background_window(win, mon):
    live = background_monitor()
    hwnd = win.get("hwnd")
    if not mon or mon.primary or live.device != mon.device or live.rect != mon.rect:
        raise GuardBlocked("显示器布局已变化，重新检查副屏")
    if not hwnd or win.get("minimized") or user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
        raise GuardBlocked("后台模式不还原或激活窗口，请先在副屏打开目标")
    if not hwnd_on_monitor(hwnd, live, min_ratio=0.98):
        raise GuardBlocked("目标不在副屏，禁止移动窗口或跟随到主屏")
    return win


def save_config(cfg: dict) -> Path:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: cfg.get(k, DEFAULT_CONFIG[k]) for k in DEFAULT_CONFIG}
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return p


# --------------------------------------------------------------------------- #
# 窗口 / 坐标工具
# --------------------------------------------------------------------------- #
def get_cursor_pos() -> tuple[int, int]:
    pt = wt.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return (0, 0)
    return (int(pt.x), int(pt.y))


def set_cursor_pos(x: int, y: int) -> None:
    user32.SetCursorPos(int(x), int(y))


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if not hwnd:
        return None
    rc = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))


def monitor_for_point(x: float, y: float, monitors: list[Monitor] | None = None) -> Monitor | None:
    for m in (monitors if monitors is not None else get_monitors()):
        if m.contains_point(x, y):
            return m
    return None


def monitor_for_rect(rect, monitors: list[Monitor] | None = None) -> Monitor | None:
    best, best_r = None, 0.0
    for m in (monitors if monitors is not None else get_monitors()):
        r = m.overlap_ratio(rect)
        if r > best_r:
            best, best_r = m, r
    return best


def monitor_for_hwnd(hwnd: int, monitors: list[Monitor] | None = None) -> Monitor | None:
    r = get_window_rect(hwnd)
    if not r:
        return None
    return monitor_for_rect(r, monitors)


def hwnd_on_monitor(hwnd: int, mon: Monitor, min_ratio: float = 0.85) -> bool:
    """窗口中心在该屏内且至少 min_ratio 面积落在这块屏上（容忍最大化窗口的边框溢出）。"""
    r = get_window_rect(hwnd)
    if not r:
        return False
    cx = (r[0] + r[2]) / 2.0
    cy = (r[1] + r[3]) / 2.0
    return mon.contains_point(cx, cy) and mon.overlap_ratio(r) >= min_ratio


def move_window_to_monitor(hwnd: int, mon: Monitor) -> bool:
    """把窗口搬到 mon 的工作区中央并限制在工作区大小内（不激活窗口）。"""
    r = get_window_rect(hwnd)
    if not r:
        return False
    from .control import check
    check()
    user32.ShowWindow(hwnd, 5)  # SW_SHOW，不抢焦点?（已可见时无效）
    was_zoomed = bool(user32.IsZoomed(hwnd))
    if was_zoomed:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.05)
        r = get_window_rect(hwnd) or r
    w = min(r[2] - r[0], mon.work_width)
    h = min(r[3] - r[1], mon.work_height)
    w = max(200, w)
    h = max(100, h)
    x = mon.work[0] + max(0, (mon.work_width - w) // 2)
    y = mon.work[1] + max(0, (mon.work_height - h) // 2)
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    ok = user32.SetWindowPos(hwnd, 0, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)
    if was_zoomed:
        user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE，在目标屏上最大化
    return bool(ok)


def ensure_window_on_monitor(hwnd: int, mon: Monitor, auto_move: bool = True) -> bool:
    """窗口不在 mon 上时：auto_move=True 就搬过去，否则抛 GuardBlocked。返回是否搬过。"""
    if hwnd_on_monitor(hwnd, mon):
        return False
    if not auto_move:
        raise GuardBlocked(
            f"窗口 0x{int(hwnd):08X} 不在自动化屏 [{mon.index}] {mon.device} 上，"
            "自动搬移已关闭（--no-move / auto_move=false），已拒绝操作")
    move_window_to_monitor(hwnd, mon)
    time.sleep(0.08)
    if not hwnd_on_monitor(hwnd, mon):
        raise GuardBlocked(
            f"尝试把窗口 0x{int(hwnd):08X} 搬到自动化屏 [{mon.index}] {mon.device} 失败")
    return True


# --------------------------------------------------------------------------- #
# 用户活动检测
# --------------------------------------------------------------------------- #
class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def user_idle_ms(*, require_known=False) -> int:
    """距上一次会话输入（键盘/鼠标，含注入）过去的毫秒数。"""
    li = _LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        if require_known:
            raise GuardBlocked("无法判断用户输入状态，已暂停本次操作")
        return 10 ** 6
    now = kernel32.GetTickCount() & 0xFFFFFFFF
    return int((now - (li.dwTime & 0xFFFFFFFF)) & 0xFFFFFFFF)


# --------------------------------------------------------------------------- #
# 自动切换（auto_switch）：用户在用哪块屏，自动化就自动避开哪块屏
# --------------------------------------------------------------------------- #
# 判断「用户占用了某块屏」的信号（由强到弱）：
#   1. 该屏上有非自动化的全屏窗口（全屏视频 / 游戏 / F11）——存在即占用；
#   2. 该屏上有常见视频播放器的普通窗口（PotPlayer / VLC / Bilibili / 爱奇艺…）；
#   3. 当前前台窗口就是该屏上的用户窗口（用户注意力在这里）；
#   4. 最近 occupy_idle_ms 内有真实用户输入，且光标/前台窗口在这块屏上。
# 其中 1~3 是「占用」信号——只要成立，自动化就让开这块屏（哪怕用户没在动键鼠）。
# 第 4 条单独记为 active（用户此刻正在敲/点这块屏），用来判断另一块屏是否也在被使用：
#   - 偏好屏被占用 → 另一块屏 active/全屏 时认为两块都忙（blocked，CLI 退出码 3）；
#     否则自动改用另一块屏；
#   - 偏好屏只有 active（例如鼠标扫过、没点任何窗口）不算占用，不触发来回跳屏。
# 以上都不成立 = 这块屏空闲，自动化回到偏好屏。
#
# 区分「用户输入」和「ui-agent 自己注入的输入」：actions.py 每次注入后把时间戳写进
# ~/.uiagent/runtime.json 的 last_self_input；GetLastInputInfo 的最后输入时刻若是它
# （或更早），说明是脚本自己敲的，不算用户活动。
# 区分「自动化窗口」和「用户窗口」：ui-agent 操作过的窗口/启动的进程记在
# runtime.json 的 owned_windows / owned_pids 里，占用判断时不算用户窗口。
# --------------------------------------------------------------------------- #
OWNED_TTL_S = 12 * 3600

_SHELL_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "ForegroundStaging", "MultitaskingViewFrame", "TaskListThumbnailWnd",
    "SysShadow", "ime", "MSCTFIME UI", "EdgeUiInputTopWndClass",
    "WinUIDesktopWin32WindowClass", "Windows.UI.Core.CoreWindow",
    "ApplicationManager_DesktopShellWindow",
}

# 视频播放器进程名（小写）：窗口在偏好屏上开着就视为用户在那边看东西。
# 故意不列纯音乐播放器（网易云/QQ 音乐常驻桌面，容易误判）。
_MEDIA_PROCS = {
    "potplayer.exe", "potplayer64.exe", "potplayermini.exe", "potplayermini64.exe",
    "vlc.exe", "mpv.exe", "mpc-hc.exe", "mpc-hc64.exe", "mpc-be.exe", "mpc-be64.exe",
    "bilibili.exe", "qyclient.exe", "qyplayer.exe", "qqlive.exe", "qqliveplayer.exe",
    "youkuclient.exe", "youkudesktop.exe", "douyin.exe",
}

_SKIP_EXSTYLE = 0x00000080 | 0x08000000  # WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
GWL_EXSTYLE = -20
DWMWA_CLOAKED = 14

# ctypes 声明（64 位下 HANDLE 不声明 restype 会被截成 32 位）
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
kernel32.GetExitCodeProcess.restype = wt.BOOL
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL
try:
    _dwmapi = ctypes.windll.dwmapi
    _dwmapi.DwmGetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
except Exception:  # pragma: no cover
    _dwmapi = None


def runtime_path() -> Path:
    return config_path().parent / "runtime.json"


def _empty_runtime() -> dict:
    return {"last_self_input": 0.0, "owned_windows": {}, "owned_pids": {}}


def load_runtime() -> dict:
    rt = _empty_runtime()
    try:
        d = json.loads(runtime_path().read_text(encoding="utf-8"))
        if isinstance(d, dict):
            rt["last_self_input"] = float(d.get("last_self_input") or 0.0)
            if isinstance(d.get("owned_windows"), dict):
                rt["owned_windows"] = d["owned_windows"]
            if isinstance(d.get("owned_pids"), dict):
                rt["owned_pids"] = d["owned_pids"]
    except Exception:
        pass
    return rt


def save_runtime(rt: dict) -> None:
    try:
        p = runtime_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rt, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    h = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wt.DWORD()
        ok = kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)


def _proc_name(pid: int) -> str:
    if not pid or pid <= 0:
        return ""
    h = kernel32.OpenProcess(0x1000, False, int(pid))
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    except Exception:
        pass
    finally:
        kernel32.CloseHandle(h)
    return ""


def _prune_owned(rt: dict, now: float | None = None) -> None:
    """内存里剔除已关闭的窗口和已退出的进程（不落盘）。"""
    now = time.time() if now is None else now
    wins = rt.get("owned_windows") or {}
    for k in list(wins):
        info = wins[k] if isinstance(wins[k], dict) else {}
        ts = float(info.get("ts", 0) or 0)
        try:
            hwnd = int(k, 0) if isinstance(k, str) else int(k)
        except Exception:
            hwnd = 0
        if not hwnd or now - ts > OWNED_TTL_S or not user32.IsWindow(hwnd):
            wins.pop(k, None)
    rt["owned_windows"] = wins
    pids = rt.get("owned_pids") or {}
    for k in list(pids):
        info = pids[k] if isinstance(pids[k], dict) else {}
        ts = float(info.get("ts", 0) or 0)
        try:
            pid = int(k)
        except Exception:
            pid = 0
        if not pid or now - ts > OWNED_TTL_S or not _pid_alive(pid):
            pids.pop(k, None)
    rt["owned_pids"] = pids


def mark_owned(win=None, hwnd: int | None = None, pid: int | None = None,
               title: str = "") -> None:
    """登记「这是自动化在用的窗口/进程」，占用检测时不算用户窗口。"""
    if isinstance(win, dict):
        hwnd = win.get("hwnd") or hwnd
        pid = win.get("pid") or pid
        title = win.get("title") or title
    try:
        hwnd = int(hwnd or 0)
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return
    if not hwnd and not pid:
        return
    now = time.time()
    rt = load_runtime()
    if hwnd:
        rt["owned_windows"][str(hwnd)] = {"pid": pid, "title": str(title)[:80], "ts": now}
    if pid:
        rt["owned_pids"][str(pid)] = {"ts": now}
    _prune_owned(rt, now)
    save_runtime(rt)


def is_owned(hwnd: int = 0, pid: int = 0, rt: dict | None = None) -> bool:
    """该窗口/进程是否登记为「自动化自己的」（owned）——即不是用户手工打开的窗口。"""
    try:
        hwnd = int(hwnd or 0)
        pid = int(pid or 0)
    except (TypeError, ValueError):
        return False
    rt = rt if rt is not None else load_runtime()
    _prune_owned(rt)
    if hwnd and str(hwnd) in (rt.get("owned_windows") or {}):
        return True
    if pid and str(pid) in (rt.get("owned_pids") or {}):
        return True
    return False


def mark_self_input(ts: float | None = None) -> None:
    """记录「刚刚的键鼠输入是 ui-agent 自己注入的」（跨进程，供判断真实用户活动）。"""
    rt = load_runtime()
    rt["last_self_input"] = float(ts if ts is not None else time.time())
    save_runtime(rt)


def real_user_idle_ms() -> int:
    """距最近一次【真实用户】键鼠输入的毫秒数；最后输入若是脚本自己注入的，返回大数。"""
    idle = user_idle_ms()
    self_ts = float(load_runtime().get("last_self_input") or 0.0)
    if self_ts > 0:
        last_input_wall = time.time() - idle / 1000.0
        if last_input_wall <= self_ts + 0.06:
            return 10 ** 7
    return idle


def _is_cloaked(hwnd: int) -> bool:
    if _dwmapi is None:
        return False
    try:
        v = wt.DWORD()
        hr = _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
        return hr == 0 and v.value != 0
    except Exception:
        return False


def _root_hwnd(hwnd: int) -> int:
    try:
        w = user32.GetAncestor(hwnd, 2)  # GA_ROOT
        return int(w or hwnd)
    except Exception:
        return int(hwnd or 0)


def monitor_coverage(mon: Monitor, rect) -> float:
    """窗口矩形覆盖了显示器多大比例（交集 / 显示器面积）。≈1 才是全屏。"""
    l, t, r, b = rect
    ml, mt, mr, mb = mon.rect
    ix = max(0, min(r, mr) - max(l, ml))
    iy = max(0, min(b, mb) - max(t, mt))
    area = (mr - ml) * (mb - mt)
    return (ix * iy / area) if area else 0.0


def enum_user_windows() -> list[dict]:
    """枚举候选的顶层用户窗口（可见、非最小化、非桌面/任务栏/小组件/工具窗、足够大）。"""
    out: list[dict] = []
    proc_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        h = int(hwnd)
        if not user32.IsWindowVisible(h) or user32.IsIconic(h):
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(h, cls, 128)
        if cls.value in _SHELL_CLASSES:
            return True
        ex = user32.GetWindowLongW(h, GWL_EXSTYLE) & 0xFFFFFFFF
        if ex & _SKIP_EXSTYLE:
            return True
        r = get_window_rect(h)
        if not r or r[2] - r[0] < 160 or r[3] - r[1] < 90:
            return True
        if _is_cloaked(h):
            return True
        n = user32.GetWindowTextLengthW(h)
        title = ""
        if n and n > 0:
            buf = ctypes.create_unicode_buffer(n + 2)
            user32.GetWindowTextW(h, buf, n + 2)
            title = buf.value
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        out.append({"hwnd": h, "title": title, "class": cls.value,
                    "pid": int(pid.value), "rect": r})
        return True

    user32.EnumWindows(proc_type(cb), 0)
    return out


@dataclass
class Occupancy:
    monitor_index: int
    user_windows: list = field(default_factory=list)   # 非自动化的用户窗口
    fullscreen: list = field(default_factory=list)     # 其中的全屏窗口
    media: list = field(default_factory=list)          # 其中的视频播放器窗口
    foreground_user: bool = False                      # 前台窗口就是本屏的用户窗口
    cursor_on: bool = False
    input_idle_ms: int = 10 ** 7                       # 距真实用户输入的毫秒数
    active: bool = False        # 用户「正在用」：近期真实输入 + 光标/前台在本屏
    occupied: bool = False      # 用户「占了」：全屏/播放器/前台用户窗口/正在用
    reasons: list = field(default_factory=list)

    def to_dict(self) -> dict:
        def _w(ws):
            return [{"hwnd": f"0x{w['hwnd']:08X}", "title": w.get("title", ""),
                     "class": w.get("class", ""), "pid": w.get("pid", 0),
                     "rect": list(w["rect"])} for w in ws]
        return {
            "monitor": self.monitor_index,
            "occupied": self.occupied, "active": self.active,
            "reasons": list(self.reasons),
            "foreground_user": self.foreground_user,
            "cursor_on": self.cursor_on,
            "real_user_idle_ms": self.input_idle_ms,
            "user_windows": _w(self.user_windows),
            "fullscreen": _w(self.fullscreen),
            "media": _w(self.media),
        }


def monitor_occupancy(mon: Monitor, *, monitors: list[Monitor] | None = None,
                      wins: list[dict] | None = None, rt: dict | None = None,
                      fg: int | None = None, cursor: tuple[int, int] | None = None,
                      idle: int | None = None,
                      occupy_idle_ms: int = 5000) -> Occupancy:
    """评估一块屏被用户占用的程度。"""
    ms = monitors if monitors is not None else get_monitors()
    wins = wins if wins is not None else enum_user_windows()
    rt = rt if rt is not None else load_runtime()
    _prune_owned(rt)
    owned_w = rt.get("owned_windows") or {}
    owned_p = rt.get("owned_pids") or {}
    if fg is None:
        fg = int(user32.GetForegroundWindow() or 0)
    if cursor is None:
        cursor = get_cursor_pos()
    if idle is None:
        idle = real_user_idle_ms()

    fg_root = _root_hwnd(fg) if fg else 0
    user_wins: list[dict] = []
    fullscreen: list[dict] = []
    media: list[dict] = []
    fg_user = False
    for w in wins:
        if str(w["hwnd"]) in owned_w or str(w["pid"]) in owned_p:
            continue
        m = monitor_for_rect(w["rect"], ms)
        if m is None or m.index != mon.index:
            continue
        ww = dict(w)
        fs = monitor_coverage(mon, w["rect"]) >= 0.97
        ww["fullscreen"] = fs
        ww["media"] = False
        user_wins.append(ww)
        if fs:
            fullscreen.append(ww)
        elif _proc_name(w["pid"]) in _MEDIA_PROCS:
            ww["media"] = True
            media.append(ww)
        if w["hwnd"] == fg_root:
            fg_user = True

    cursor_on = mon.contains_point(*cursor)
    recent = 0 <= idle <= int(occupy_idle_ms)
    active = recent and (cursor_on or fg_user)

    reasons: list[str] = []
    if fullscreen:
        reasons.append("fullscreen")
    if media:
        reasons.append("media")
    if fg_user:
        reasons.append("foreground")
    if active:
        reasons.append("active")
    # active 只是「此刻在操作」的瞬时信号（鼠标扫过就会触发），不单独算占用，
    # 否则用户光标划过偏好屏会让自动化在两块屏之间来回跳。
    occupied = bool(fullscreen or media or fg_user)
    return Occupancy(monitor_index=mon.index, user_windows=user_wins,
                     fullscreen=fullscreen, media=media, foreground_user=fg_user,
                     cursor_on=cursor_on, input_idle_ms=int(idle),
                     active=active, occupied=occupied, reasons=reasons)


@dataclass
class ScreenResolution:
    prefer: Monitor
    effective: Monitor | None      # None = blocked（两块屏都被用户占着，暂不执行）
    switched: bool
    blocked: bool
    reason: str
    auto_switch: bool
    pref_occ: Occupancy | None = None
    other_occ: Occupancy | None = None
    other: Monitor | None = None

    def to_dict(self) -> dict:
        return {
            "auto_switch": self.auto_switch,
            "switched": self.switched,
            "blocked": self.blocked,
            "reason": self.reason,
            "prefer": self.prefer.to_dict(),
            "effective": self.effective.to_dict() if self.effective else None,
            "other": self.other.to_dict() if self.other else None,
            "prefer_occupancy": self.pref_occ.to_dict() if self.pref_occ else None,
            "other_occupancy": self.other_occ.to_dict() if self.other_occ else None,
        }


def pick_other_monitor(pref: Monitor, monitors: list[Monitor]) -> Monitor | None:
    others = [m for m in monitors if m.index != pref.index]
    if not others:
        return None
    return next((m for m in others if m.primary), others[0])


def resolve_effective_screen(spec=None, monitors: list[Monitor] | None = None, *,
                             auto_switch: bool = True,
                             occupy_idle_ms: int = 5000,
                             wins: list[dict] | None = None, rt: dict | None = None,
                             fg: int | None = None, cursor: tuple[int, int] | None = None,
                             idle: int | None = None) -> ScreenResolution:
    """偏好屏 + 实时占用检测 → 本次实际使用的自动化屏。

    spec 只决定「偏好屏」（auto=非主屏）；auto_switch 打开时，偏好屏一旦被用户占用，
    就临时改用另一块屏（用户空闲后下次调用自动切回）。
    末尾几个可注入参数（wins/rt/fg/cursor/idle）只用于自测，正常调用不用传。
    """
    ms = monitors if monitors is not None else get_monitors()
    pref = resolve_screen(spec, ms)
    other = pick_other_monitor(pref, ms)
    if not auto_switch:
        return ScreenResolution(pref, pref, False, False, "auto_switch 关闭，固定用偏好屏",
                                False, None, None, other)
    if other is None:
        return ScreenResolution(pref, pref, False, False, "只有一块屏，无需切换",
                                True, None, None, None)
    wins = wins if wins is not None else enum_user_windows()
    rt = rt if rt is not None else load_runtime()
    if fg is None:
        fg = int(user32.GetForegroundWindow() or 0)
    if cursor is None:
        cursor = get_cursor_pos()
    if idle is None:
        idle = real_user_idle_ms()
    p = monitor_occupancy(pref, monitors=ms, wins=wins, rt=rt, fg=fg, cursor=cursor,
                          idle=idle, occupy_idle_ms=occupy_idle_ms)
    if not p.occupied:
        return ScreenResolution(pref, pref, False, False, "偏好屏空闲", True, p, None, other)
    o = monitor_occupancy(other, monitors=ms, wins=wins, rt=rt, fg=fg, cursor=cursor,
                          idle=idle, occupy_idle_ms=occupy_idle_ms)
    p_why = "+".join(p.reasons)
    if o.fullscreen or o.active:
        return ScreenResolution(
            pref, None, False, True,
            f"偏好屏被用户占用({p_why})，另一块屏 [{other.index}] 也正在被用户使用"
            f"({'+'.join(o.reasons)})，两块屏都忙，暂不执行", True, p, o, other)
    return ScreenResolution(
        pref, other, True, False,
        f"偏好屏 [{pref.index}] 被用户占用({p_why}) → 自动改用 [{other.index}] {other.device}",
        True, p, o, other)
