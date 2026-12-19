# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""对界面元素执行动作：点击、输入、勾选、激活窗口。

优先级永远是「走 UIA pattern 而不是模拟鼠标」：
pattern 不受窗口遮挡、DPI、多屏影响，也不需要先把窗口摆到最前面。
只有在控件不支持任何 pattern 时，才退回坐标点击。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import time

from .uia import UIA
from . import control
from . import screen as S

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

GuardBlocked = S.GuardBlocked

user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.AttachThreadInput.restype = wt.BOOL
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.BringWindowToTop.restype = wt.BOOL
user32.IsWindow.argtypes = [wt.HWND]
user32.IsWindow.restype = wt.BOOL
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD

# --------------------------------------------------------------------------- #
# 屏幕隔离围栏（详见 screen.py）
# --------------------------------------------------------------------------- #
_last_self_input = 0.0


def _note_self_input() -> None:
    """记录自身注入时刻（内存 + ~/.uiagent/runtime.json），供跨进程区分「用户输入」。"""
    global _last_self_input
    _last_self_input = time.monotonic()
    try:
        S.mark_self_input()
    except Exception:
        pass

_guard = {
    "on": False,
    "mon": None,
    "uia_only": False,
    "background": False,
    "yield_ms": 350,
    "yield_wait_ms": 1200,
    "restore_focus": True,
    "restore_cursor": True,
}


def configure_guard(mon=None, *, background=False, uia_only: bool = False, yield_ms: int = 350,
                    yield_wait_ms: int = 1200, restore_focus: bool = True,
                    restore_cursor: bool = True) -> None:
    """CLI 启动时调用。mon=None 即关闭围栏（原版行为）。"""
    _guard.update(
        on=mon is not None, mon=mon, uia_only=bool(uia_only or background), background=background,
        yield_ms=int(yield_ms or 0), yield_wait_ms=int(yield_wait_ms or 0),
        restore_focus=bool(restore_focus), restore_cursor=bool(restore_cursor),
    )


def background():
    return _guard["background"]


def guard_state() -> dict:
    g = dict(_guard)
    m = g.get("mon")
    g["mon"] = m.to_dict() if m is not None else None
    return g


def _assert_hwnd_on_screen(hwnd: int) -> None:
    mon = _guard["mon"]
    if not _guard["on"] or mon is None or not hwnd:
        return
    if not S.hwnd_on_monitor(int(hwnd), mon):
        raise S.GuardBlocked(
            f"窗口 0x{int(hwnd):08X} 不在自动化屏 [{mon.index}] {mon.device} 上，"
            "已拒绝操作（屏幕隔离生效）")


def _assert_point_on_screen(x: float, y: float) -> None:
    mon = _guard["mon"]
    if not _guard["on"] or mon is None:
        return
    if not mon.contains_point(x, y):
        raise S.GuardBlocked(
            f"坐标 ({int(x)},{int(y)}) 不在自动化屏 [{mon.index}] {mon.device} "
            f"区域 {mon.rect} 内，已拒绝鼠标动作")


def _wait_user_idle() -> int:
    """用户刚动过键鼠就让路：等空闲 ≥ yield_ms；等太久抛 GuardBlocked（退出码 3）。"""
    if not _guard["on"]:
        return 0
    th = int(_guard["yield_ms"] or 0)
    if th <= 0:
        return 0
    max_wait = int(_guard["yield_wait_ms"] or 0)
    from . import overlay
    yielding = False
    t0 = time.monotonic()
    while True:
        # real_user_idle_ms 会排除 ui-agent 自己注入的输入（跨进程用 runtime.json 记录）
        control.check()
        idle = S.real_user_idle_ms()
        if idle >= th:
            if yielding:
                overlay.yielding(False)
            return int((time.monotonic() - t0) * 1000)
        if not yielding:
            overlay.yielding(True)
            yielding = True
        waited = (time.monotonic() - t0) * 1000.0
        if waited >= max_wait:
            raise S.GuardBlocked(
                f"用户正在操作（{idle}ms 前有输入），已让路等待 {int(waited)}ms 仍忙，"
                "本次未执行，请稍后重试")
        time.sleep(0.04)


def _force_foreground(hwnd: int, settle: float = 0.06) -> bool:
    """AttachThreadInput 绕过前台锁定（与 force_foreground.py 同法），返回是否到位。"""
    if background():
        raise S.GuardBlocked("副屏后台模式禁止启动、激活或还原窗口")
    control.check()
    h = int(hwnd)
    if user32.IsIconic(h):
        user32.ShowWindow(h, 9)
    else:
        user32.ShowWindow(h, 5)
    time.sleep(0.04)
    fg = user32.GetForegroundWindow()
    if fg and int(fg) == h:
        return True
    pid = wt.DWORD()
    tid_fg = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid)) if fg else 0
    tid_me = kernel32.GetCurrentThreadId()
    attached = False
    if tid_fg and tid_fg != tid_me:
        attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
    user32.BringWindowToTop(h)
    ok = bool(user32.SetForegroundWindow(h))
    time.sleep(settle)
    if attached:
        user32.AttachThreadInput(tid_me, tid_fg, False)
    time.sleep(0.04)

    def _root(w):
        try:
            return int(user32.GetAncestor(w, 2) or w)
        except Exception:
            return int(w)

    now = int(user32.GetForegroundWindow() or 0)
    return bool(ok or now) and (_root(now) == _root(h) or now == h)


def _restore_after_input(prev_fg: int | None) -> None:
    if not _guard["on"] or not prev_fg or control.paused():
        return
    if _guard["restore_focus"]:
        try:
            if user32.IsWindow(prev_fg):
                cur = int(user32.GetForegroundWindow() or 0)
                if cur != int(prev_fg):
                    user32.SetForegroundWindow(prev_fg)
                    time.sleep(0.02)
        except Exception:
            pass


def _prepare_keyboard(target_hwnd: int | None = None) -> int | None:
    """键盘注入前的统一关卡：uia_only 拒绝 → 等用户空闲 → 把目标窗口提到前台并核对。

    返回调用前的原前台窗口句柄（用于事后还原）；围栏未开启时返回 None。
    """
    control.check()
    if _guard["uia_only"]:
        raise S.GuardBlocked(
            "uia-only 严格模式：目标控件不支持 ValuePattern/Invoke 等非侵入模式，"
            "已放弃键盘/焦点注入（未触碰用户屏）")
    if not _guard["on"]:
        if target_hwnd and int(user32.GetForegroundWindow() or 0) != int(target_hwnd):
            raise GuardBlocked("目标窗口不是前台窗口，已放弃输入")
        return None
    mon = _guard["mon"]
    if target_hwnd:
        _assert_hwnd_on_screen(target_hwnd)
    _wait_user_idle()
    prev = int(user32.GetForegroundWindow() or 0)

    def _root(w):
        try:
            return int(user32.GetAncestor(w, 2) or w)
        except Exception:
            return int(w)

    if target_hwnd:
        th = int(target_hwnd)
        if _root(prev) != _root(th):
            _force_foreground(th)
        now = int(user32.GetForegroundWindow() or 0)
        if _root(now) != _root(th) and now != th:
            raise S.GuardBlocked(
                f"无法把自动化屏上的窗口 0x{th:08X} 切到前台（当前前台 0x{now:08X}）。"
                "为避免按键落到你的窗口，本次键盘动作已放弃")
    else:
        now = int(user32.GetForegroundWindow() or 0)
        if not now or not S.hwnd_on_monitor(now, mon):
            raise S.GuardBlocked(
                "当前前台窗口不在自动化屏上——键盘输入会打到你的窗口，已放弃。"
                "请用 -w/--hwnd/--pid 指定自动化屏上的目标窗口")
    return prev

# pattern id -> (接口名, 方法名)
PAT_FALLBACK = [
    (10000, "IUIAutomationInvokePattern", "Invoke"),
    (10015, "IUIAutomationTogglePattern", "Toggle"),
    (10010, "IUIAutomationSelectionItemPattern", "Select"),
    (10005, "IUIAutomationExpandCollapsePattern", "Expand"),
]


class ActionResult(dict):
    def __str__(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in self.items())


def _pattern(el, pid: int):
    import comtypes.gen.UIAutomationClient as UIA
    try:
        p = el.GetCurrentPattern(pid)
        return p
    except Exception:
        return None


def actions_of(el) -> list[str]:
    """探测元素支持哪些动作（会多花几次 COM 往返，只在需要时调）。"""
    import comtypes.gen.UIAutomationClient as UIA
    names = []
    table = {
        UIA.UIA_InvokePatternId: "click",
        UIA.UIA_ValuePatternId: "setvalue",
        UIA.UIA_TogglePatternId: "toggle",
        UIA.UIA_SelectionItemPatternId: "select",
        UIA.UIA_ExpandCollapsePatternId: "expand",
        UIA.UIA_ScrollItemPatternId: "scroll",
    }
    for pid, nm in table.items():
        if _pattern(el, pid) is not None:
            names.append(nm)
    return names


def invoke(el) -> str:
    """点一下：Invoke -> Toggle -> Select -> 坐标点击。"""
    control.check()
    if _guard["on"]:
        _assert_hwnd_on_screen(_top_hwnd_of(el))
    import comtypes.gen.UIAutomationClient as UIA
    try:
        p = _pattern(el, UIA.UIA_InvokePatternId)
        if p is not None:
            control.check()
            p.QueryInterface(UIA.IUIAutomationInvokePattern).Invoke()
            return "invoked"
    except control.Paused:
        raise
    except Exception as exc:
        if background():
            raise InputIncomplete("后台动作未确认，已停止，不尝试其他模式") from exc
    try:
        p = _pattern(el, UIA.UIA_TogglePatternId)
        if p is not None:
            control.check()
            p.QueryInterface(UIA.IUIAutomationTogglePattern).Toggle()
            return "toggled"
    except control.Paused:
        raise
    except Exception as exc:
        if background():
            raise InputIncomplete("后台动作未确认，已停止，不尝试其他模式") from exc
    try:
        p = _pattern(el, UIA.UIA_SelectionItemPatternId)
        if p is not None:
            control.check()
            p.QueryInterface(UIA.IUIAutomationSelectionItemPattern).Select()
            return "selected"
    except control.Paused:
        raise
    except Exception as exc:
        if background():
            raise InputIncomplete("选择结果未确认，禁止鼠标重试") from exc
    click_mouse(el)
    return "mouse_clicked"


def set_value(el, text: str) -> str:
    control.check()
    if _guard["on"]:
        _assert_hwnd_on_screen(_top_hwnd_of(el))
    import comtypes.gen.UIAutomationClient as UIA
    try:
        p = _pattern(el, UIA.UIA_ValuePatternId)
        if p is not None:
            control.check()
            p.QueryInterface(UIA.IUIAutomationValuePattern).SetValue(text)
            return "value_set"
    except control.Paused:
        raise
    except Exception as exc:
        if background():
            raise InputIncomplete("后台写入结果未确认，未切换焦点或重复发送") from exc
    if _guard["uia_only"]:
        raise S.GuardBlocked("控件无法用 ValuePattern 写入，未切换焦点或模拟输入")
    # 退化路线：聚焦 -> 全选 -> 键盘输入（Unicode SendInput）
    hwnd = _top_hwnd_of(el)
    if _guard["on"]:
        prev = _prepare_keyboard(hwnd)
        try:
            focus(el)
            _send_keys_raw("^a")
            _type_text_raw(text)
        finally:
            _restore_after_input(prev)
        return "typed"
    focus(el)
    _send_keys_raw("^a")
    _type_text_raw(text)
    return "typed"


def toggle(el) -> str:
    control.check()
    if _guard["on"]:
        _assert_hwnd_on_screen(_top_hwnd_of(el))
    import comtypes.gen.UIAutomationClient as UIA
    p = _pattern(el, UIA.UIA_TogglePatternId)
    if p is None:
        raise RuntimeError("该元素不支持 Toggle")
    p.QueryInterface(UIA.IUIAutomationTogglePattern).Toggle()
    return "toggled"


def expand(el, collapse: bool = False) -> str:
    control.check()
    if _guard["on"]:
        _assert_hwnd_on_screen(_top_hwnd_of(el))
    import comtypes.gen.UIAutomationClient as UIA
    p = _pattern(el, UIA.UIA_ExpandCollapsePatternId)
    if p is None:
        raise RuntimeError("该元素不支持 ExpandCollapse")
    ip = p.QueryInterface(UIA.IUIAutomationExpandCollapsePattern)
    if collapse:
        ip.Collapse()
        return "collapsed"
    ip.Expand()
    return "expanded"


def focus(el) -> str:
    control.check()
    if _guard["uia_only"]:
        raise S.GuardBlocked("uia-only 严格模式：禁止 focus（会改变键盘焦点，可能打断用户）")
    if _guard["on"]:
        _assert_hwnd_on_screen(_top_hwnd_of(el))
    try:
        el.SetFocus()
        return "focused"
    except Exception:
        rect = None
        try:
            r = el.CurrentBoundingRectangle
            rect = (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        if rect:
            activate_hwnd(_top_hwnd_of(el))
            time.sleep(0.05)
        return "focus_attempted"


def _top_hwnd_of(el) -> int:
    try:
        hwnd = int(el.CurrentNativeWindowHandle)
    except Exception:
        hwnd = 0
    if hwnd:
        w = user32.GetAncestor(hwnd, 2)  # GA_ROOT
        return int(w or hwnd)
    return 0


def activate_hwnd(hwnd: int) -> bool:
    if background():
        raise S.GuardBlocked("副屏后台模式禁止启动、激活或还原窗口")
    control.check()
    if not hwnd:
        return False
    if _guard["on"]:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # 先还原才能量到真实位置
            time.sleep(0.05)
        _assert_hwnd_on_screen(hwnd)
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    ok = user32.SetForegroundWindow(hwnd)
    return bool(ok)


def click_mouse(el, settle: float = 0.02) -> bool:
    """坐标点击：先把窗口提到前台，再点矩形中心。

    屏幕隔离开启时：目标必须在自动化屏 → 等用户空闲 → 记下光标/前台 →
    点击 → 还原光标和焦点；uia_only 时直接拒绝（不移动一像素）。
    """
    control.check()
    hwnd = _top_hwnd_of(el)
    if _guard["uia_only"]:
        raise S.GuardBlocked(
            "uia-only 严格模式：该控件不支持 UIA pattern（需要坐标点击），"
            "未移动鼠标、未打扰你的屏幕")
    r = el.CurrentBoundingRectangle
    x = int((r.left + r.right) / 2)
    y = int((r.top + r.bottom) / 2)
    if _guard["on"]:
        _assert_hwnd_on_screen(hwnd)
        _assert_point_on_screen(x, y)
        _wait_user_idle()
    prev_fg = int(user32.GetForegroundWindow() or 0) if _guard["on"] else 0
    prev_cur = S.get_cursor_pos() if (_guard["on"] and _guard["restore_cursor"]) else None

    if hwnd:
        if _guard["on"]:
            if not _force_foreground(hwnd):
                now = int(user32.GetForegroundWindow() or 0)
                if now != int(hwnd):
                    raise S.GuardBlocked(
                        f"无法把自动化屏上的窗口 0x{int(hwnd):08X} 提到前台，已放弃点击（避免点到你的窗口）")
        else:
            activate_hwnd(hwnd)
        time.sleep(0.08)
    control.check()
    user32.SetCursorPos(x, y)
    time.sleep(settle)
    control.check()
    _note_self_input()
    user32.mouse_event(0x0002, 0, 0, 0, 0)  # LEFTDOWN
    time.sleep(0.01)
    user32.mouse_event(0x0004, 0, 0, 0, 0)  # LEFTUP
    _note_self_input()
    if prev_cur is not None and not control.paused():
        time.sleep(0.02)
        S.set_cursor_pos(*prev_cur)
    if _guard["on"]:
        _restore_after_input(prev_fg)
    return True


# --------------------------------------------------------------------------- #
# 键盘输入
# --------------------------------------------------------------------------- #
VK = {
    "ENTER": 0x0D, "RETURN": 0x0D, "TAB": 0x09, "ESC": 0x1B, "SPACE": 0x20,
    "BACKSPACE": 0x08, "DELETE": 0x2E, "INSERT": 0x2D,
    "UP": 0x26, "DOWN": 0x28, "LEFT": 0x25, "RIGHT": 0x27,
    "HOME": 0x24, "END": 0x23, "PGUP": 0x21, "PGDN": 0x22,
    "WIN": 0x5B, "CTRL": 0x11, "ALT": 0x12, "SHIFT": 0x10,
}
VK.update({f"F{i}": 0x6F + i for i in range(1, 13)})


def _tap(vk: int, mods: list[int] | None = None, hold: float = 0.01):
    control.check()
    mods = mods or []
    for m in mods:
        user32.keybd_event(m, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    _note_self_input()
    time.sleep(hold)
    user32.keybd_event(vk, 0, 2, 0)
    for m in reversed(mods):
        user32.keybd_event(m, 0, 2, 0)
    _note_self_input()


def _send_keys_raw(spec: str) -> str:
    """支持 '^s'（Ctrl+S）、'{ENTER}'、'+{TAB}'、'%{F4}' 这类写法。"""
    ctrl, shift, alt = 0x11, 0x10, 0x12
    i = 0
    n = len(spec)
    while i < n:
        ch = spec[i]
        mods: list[int] = []
        while ch in "^+%":
            mods.append({"+": shift, "^": ctrl, "%": alt}[ch])
            i += 1
            if i >= n:
                break
            ch = spec[i]
        if i >= n:
            break
        if ch == "{":
            j = spec.find("}", i)
            if j == -1:
                raise ValueError(f"花括号未闭合: {spec}")
            token = spec[i + 1: j].strip().upper()
            vk = VK.get(token)
            if vk is None and len(token) == 1:
                vk = ord(token)
            if vk is None:
                raise ValueError(f"不认识的按键: {token}")
            _tap(vk, mods)
            i = j + 1
            continue
        vk_scan = user32.VkKeyScanW(ord(ch))
        if vk_scan == -1:
            # 非 ASCII 字符走 Unicode 注入（不碰剪贴板）
            _send_unicode(ch)
        else:
            vk = vk_scan & 0xFF
            need_shift = bool(vk_scan & 0x100)
            _tap(vk, mods + ([shift] if need_shift else []))
        i += 1
        time.sleep(0.005)
    return "keys_sent"


# --- 键盘注入：Unicode SendInput（替代剪贴板粘贴，避免覆盖用户的剪贴板） --- #
class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    # SendInput needs the native union size even for keyboard events.
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class InputIncomplete(RuntimeError):
    """Some events may already have reached the application."""


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


_INPUT_KEYBOARD = 1
_KEYEVENT_UNICODE = 0x0004
_KEYEVENT_KEYUP = 0x0002


def _send_unicode(text: str) -> None:
    """逐 UTF-16 码元发 KEYEVENTF_UNICODE 按下/抬起；中文、符号、换行都可直接打进焦点控件。"""
    global _last_self_input
    if not text:
        return
    units = text.encode("utf-16-le")
    n = len(units) // 2
    arr = (_INPUT * (n * 2))()
    k = 0
    for i in range(n):
        scan = units[2 * i] | (units[2 * i + 1] << 8)
        for flags in (_KEYEVENT_UNICODE, _KEYEVENT_UNICODE | _KEYEVENT_KEYUP):
            arr[k].type = _INPUT_KEYBOARD
            arr[k].u.ki = _KEYBDINPUT(0, scan, flags, 0, None)
            k += 1
    user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wt.UINT
    _note_self_input()
    control.check()
    sent = user32.SendInput(len(arr), arr, ctypes.sizeof(_INPUT))
    _note_self_input()
    if sent != len(arr):
        raise InputIncomplete(
            f"SendInput sent {sent}/{len(arr)} events. Check the field before retrying.")


def _type_text_raw(text: str) -> str:
    if not text:
        return "noop"
    _send_unicode(text)
    return "typed"


def send_keys(spec: str, target_hwnd: int | None = None) -> str:
    """带隔离礼让的按键发送：围栏开启时先等用户空闲、核对前台、事后还原焦点。"""
    prev = _prepare_keyboard(target_hwnd)
    try:
        return _send_keys_raw(spec)
    finally:
        _restore_after_input(prev)


def type_text(text: str, target_hwnd: int | None = None) -> str:
    """带隔离礼让的文字输入：Unicode 注入，不写剪贴板；围栏开启时事后还原焦点。"""
    if not text:
        return "noop"
    prev = _prepare_keyboard(target_hwnd)
    try:
        return _type_text_raw(text)
    finally:
        _restore_after_input(prev)


# --------------------------------------------------------------------------- #
# 启动程序
# --------------------------------------------------------------------------- #
def launch(target: str, wait: float = 0.8) -> int:
    """启动程序或打开路径，返回新进程 pid（拿不到就 0）。"""
    if background():
        raise S.GuardBlocked("副屏后台模式禁止启动、激活或还原窗口")
    control.check()
    import shlex
    try:
        p = subprocess.Popen(shlex.split(target, posix=False), shell=False)
        pid = p.pid
    except (FileNotFoundError, OSError):
        import os
        os.startfile(target)  # type: ignore[attr-defined]
        pid = 0
    time.sleep(wait)
    return pid
