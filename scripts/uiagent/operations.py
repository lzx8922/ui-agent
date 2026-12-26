# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Shared CLI and MCP operations. Observation never moves or activates a window."""
from __future__ import annotations

import math
import time

from . import actions as A
from . import control, safety, fingerprint
from .events import Changes
from . import screen as S
from .uia import INTERACTIVE, UIA, match_window


class UserBusy(S.GuardBlocked):
    """The operator is using the desktop. Nothing was sent."""


class OperationError(RuntimeError):
    pass


def seconds(value):
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise OperationError("等待秒数必须为非负有限数")
    return n


def resolve(args, *, unique=False):
    hwnd, pid, title = (args.get(k) for k in ("hwnd", "pid", "window"))
    if any(x is not None and int(x) <= 0 for x in (hwnd, pid)):
        raise OperationError("hwnd / pid 必须为正数")
    if title is not None and not title.strip():
        raise OperationError("窗口标题不能为空")
    if not (hwnd or pid or title):
        hwnd = A.user32.GetForegroundWindow()
        if not hwnd:
            raise OperationError("没有前台窗口")
    return match_window(title, pid, hwnd, unique=unique)


def observe(win, args, mon, uia):
    if A.background():
        S.check_background_window(win, mon)
    if mon is not None and not S.hwnd_on_monitor(win["hwnd"], mon):
        raise S.GuardBlocked("目标不在自动化屏，只读操作不会移动窗口")
    if win.get("minimized"):
        raise OperationError("窗口已最小化，无法可靠读取控件")
    return uia.walk(uia.element_from_hwnd(win["hwnd"]),
                    max_depth=args.get("depth", 12),
                    max_nodes=args.get("max_nodes", args.get("max", 1200)),
                    raw=args.get("raw", False), visible_only=args.get("visible_only", False))


def matches(nodes, args):
    name, aid, role = (args.get(k) for k in ("name", "auto_id", "role"))
    index, path = args.get("index"), args.get("path")
    if not (name or aid or role or path or index is not None):
        raise OperationError("请指定 name、auto_id、role、path 或 index")
    if path:
        path = tuple(int(x) for x in path.split("/") if x)
        if not path:
            raise OperationError("无效路径")
    def match(value, query):
        if not query:
            return True
        if args.get("exact"):
            return value.casefold() == query.casefold()
        return query.casefold() in value.casefold()

    hits = [n for n in nodes if (index is None or n.idx == index)
            and (path is None or n.path == path)
            and (not role or n.role.casefold() == role.casefold())
            and match(n.name, name) and match(n.auto_id, aid)
            and (not (args.get("visible") or args.get("visible_only")) or "offscreen" not in n.states)]
    return sorted(hits, key=lambda n: (n.role not in INTERACTIVE, n.idx))


def summary(hits):
    return ", ".join(f"#{n.idx} {n.role} {n.name!r} id={n.auto_id!r}" for n in hits[:8])


def wait(args, mon, *, bound=None):
    """Pin the first window by HWND and PID. A missing window is not a missing child."""
    with Changes() as events:
        return _wait(args, mon, bound, events)


def _wait(args, mon, bound, events):
    timeout = seconds(args.get("wait_timeout", 10))
    end = time.monotonic() + timeout
    gone = args.get("disappear", False)
    has_control = any(args.get(k) for k in ("name", "role", "auto_id"))
    if not has_control and not any(args.get(k) for k in ("window", "hwnd", "pid")):
        raise OperationError("请指定窗口或控件")
    uia = UIA() if has_control else None
    while True:
        control.check()
        win = resolve({"hwnd": bound["hwnd"]} if bound else args, unique=True)
        if bound and win and win["pid"] != bound["pid"]:
            raise OperationError("目标窗口进程发生变化")
        if has_control:
            if win:
                bound = win
                nodes = observe(win, args, mon, uia)
                safety.check_challenge(nodes)
                hits = matches(nodes, args)
                if hits and not gone:
                    return f"found hwnd={win['hwnd']} {summary(hits)}"
                if gone and nodes and not hits and not any(n.truncated for n in nodes):
                    return f"absent hwnd={win['hwnd']}"
            elif bound:
                raise OperationError("原窗口已关闭，无法验证控件")
        else:
            if win and mon is not None and not S.hwnd_on_monitor(win["hwnd"], mon):
                raise S.GuardBlocked("目标窗口不在自动化屏")
            present = bool(win and (not args.get("visible") or
                           (not win["minimized"] and A.user32.IsWindowVisible(win["hwnd"]))))
            if present != gone:
                return f"found hwnd={win['hwnd']}" if present else "absent"
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError(f"等待 {timeout:g}s 未观察到目标条件")
        if bound and has_control:
            events.bind(bound["hwnd"])
        events.sleep(min(left, 0.75), fallback=0.2)


def _background_gate(win, mon):
    """Revalidate the HWND, owner and monitor immediately before dispatch."""
    current = match_window(hwnd=win["hwnd"])
    if not current or not win.get("pid") or current["pid"] != win["pid"]:
        raise S.GuardBlocked("原窗口已失效，未执行")
    S.check_background_window(current, mon)
    fg = int(A.user32.GetForegroundWindow() or 0)
    if not fg or fg == win["hwnd"]:
        raise S.GuardBlocked("无法确认独立前台窗口，已让路")
    if S.user_idle_ms(require_known=True) < 2000:
        raise UserBusy("检测到用户正在操作，副屏只读，未执行控件动作")
    return fg


def act(args, win, nodes, mon):
    args = fingerprint.options(args)
    action = args.get("action", "click")
    delay = seconds(args.get("delay", 0.25))
    expect = args.get("expect")
    if action == "setvalue" and args.get("text") is None:
        raise OperationError("setvalue 需要 text")
    if not nodes:
        raise OperationError("[UIA_UNAVAILABLE] 未获取控件，停止操作。请用户检查目标的无障碍支持。")
    if action != "info" and not args.get("dry_run"):
        safety.check_challenge(nodes)
    details = ""
    if args.get("fingerprint"):
        node, evidence = fingerprint.Snapshot(win, nodes, args).resolve(args["fingerprint"])
        hits = [node]
        details = " " + evidence
    else:
        hits = matches(nodes, args)
    if not hits:
        raise OperationError("未找到匹配控件，请重新读取 UIA 树")
    if args.get("unique"):
        if len(hits) != 1:
            raise OperationError(f"匹配到 {len(hits)} 个控件，未执行。{summary(hits)}")
        if any(n.truncated for n in nodes):
            raise OperationError("控件树不完整，无法确认唯一性。请提高 depth 或 max_nodes")
    node = hits[0]
    if args.get("remember"):
        details = " " + fingerprint.Snapshot(win, nodes, args).capture(node)
    if args.get("fingerprint") and not args.get("dry_run") and not A.guard_state()["uia_only"]:
        raise S.GuardBlocked("指纹执行需要 uia-only 或副屏后台模式")
    if args.get("dry_run"):
        return f"preview hwnd={win['hwnd']} action={action} matches={len(hits)} {summary(hits)} states={node.states}{details}"
    if "password" in node.states and action != "info":
        raise control.Paused(safety.handoff())
    if "disabled" in node.states and action != "info":
        raise OperationError("控件已禁用")
    if expect is not None:
        if not expect.strip():
            raise OperationError("expect 不能为空")
        check = {"name": expect, "exact": True, "visible": True,
                 "wait_timeout": seconds(args.get("expect_timeout", 10)),
                 "raw": args.get("raw", False), "depth": args.get("depth", 12),
                 "max_nodes": args.get("max_nodes", args.get("max", 1200))}
        if any(n.truncated for n in nodes):
            raise OperationError("控件树不完整，无法确定预期控件是否已经存在，未执行")
        if matches(nodes, check):
            raise OperationError("预期控件已可见，无法证明状态变化，未执行")
    guarded = A.background() and action != "info"
    if guarded and action == "focus":
        raise S.GuardBlocked("后台模式禁止聚焦")
    if guarded:
        previous = _background_gate(win, mon)
    try:
        control.check()
        result = _dispatch(action, node, args)
        safety.dispatched(result)
        message = f"{action} -> {node.role} '{node.name}' : {result}{details}"
        if expect is not None:
            try:
                return message + " verified " + wait(check, mon, bound=win)
            except control.Paused:
                raise
            except Exception as exc:
                raise OperationError(f"{message}。动作已发出，结果未确认，请勿自动重试。{exc}") from exc
        time.sleep(delay)
        return message
    finally:
        if guarded and int(A.user32.GetForegroundWindow() or 0) != previous:
            control.pause()
            raise OperationError("操作期间前台窗口发生变化，已暂停。请检查结果，不要重复提交。")


def _dispatch(action, node, args):
    el = node.el
    if action == "click":
        result = A.invoke(el)
    elif action == "focus":
        result = A.focus(el)
    elif action == "toggle":
        result = A.toggle(el)
    elif action in ("expand", "collapse"):
        result = A.expand(el, collapse=(action == "collapse"))
    elif action == "setvalue":
        result = A.set_value(el, args["text"])
    elif action == "info":
        result = {"actions": A.actions_of(el), "rect": node.rect, "states": node.states}
    else:
        raise OperationError(f"未知动作 {action}")
    return result


def inspect_target(args, mon):
    win = resolve(args, unique=True)
    if not win:
        raise OperationError("未找到目标窗口")
    return win, observe(win, args, mon, UIA(timeout_ms=args.get("timeout", 2000)))


def keyboard_target(args, mon, ensure):
    if A.guard_state()["uia_only"]:
        raise S.GuardBlocked("uia-only 禁止键盘输入")
    explicit = any(args.get(k) is not None for k in ("window", "pid", "hwnd"))
    win = resolve(args, unique=True)
    if not win:
        raise OperationError("未找到目标窗口")
    nodes = observe(win, {}, mon, UIA())
    if not nodes:
        raise OperationError("[UIA_UNAVAILABLE] 无法检查输入目标，已停止")
    safety.check_challenge(nodes)
    if any("password" in n.states and "offscreen" not in n.states for n in nodes):
        raise control.Paused(safety.handoff())
    if not explicit:
        return win["hwnd"]
    from . import overlay
    overlay.target(win)
    if mon is not None:
        win = ensure(win)
    else:
        A.activate_hwnd(win["hwnd"])
    return win["hwnd"]
