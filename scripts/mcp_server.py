# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""把 uiagent 包成一个 MCP 服务器（stdio，换行分隔 JSON-RPC）。

挂上之后，智能体就能直接「读界面 / 点控件」，不用截图。宿主配置示例（JSON）：

{
  "mcpServers": {
    "uiagent": {
      "command": "python",
      "args": ["-X", "utf8", "<SKILL_DIR>/scripts/run.py", "mcp"]
    }
  }
}

各宿主的配置位置与格式见 references/mcp-setup.md。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from uiagent import screen as _scr                              # noqa: E402
_scr.set_dpi_awareness()                                        # noqa: E402

from uiagent import actions as A                                  # noqa: E402
from uiagent import overlay as O                                   # noqa: E402
from uiagent.render import diff as diff_snap, to_json, to_text     # noqa: E402
from uiagent import control, safety, delta
from uiagent import operations as ops
from uiagent.uia import UIA, match_window, top_windows  # noqa: E402

SAFE = os.environ.get("UIAGENT_SAFE") == "1"
_CFG = {}
_MON = None
_RES = None


def _refresh_guard(observe_only=False) -> None:
    """每次工具调用前重新读配置并解析自动化屏（支持自动切换：用户占用偏好屏就去另一块）。"""
    global _CFG, _MON, _RES
    _CFG = _scr.load_config()
    if SAFE:
        _scr.pin_background(_CFG)
    spec = _CFG.get("screen")
    if _CFG.get("background"):
        pinned = _scr.background_monitor()
    if _scr.is_off(spec):
        _MON, _RES = None, None
        A.configure_guard(None, uia_only=bool(_CFG.get("uia_only")))
        if not observe_only:
            O.publish(None, enabled=False)
        return
    auto_sw = bool(_CFG.get("auto_switch", True))
    occupy_ms = int(_CFG.get("occupy_idle_ms", 5000) or 0)
    res = _scr.resolve_effective_screen(spec, auto_switch=auto_sw, occupy_idle_ms=occupy_ms)
    if _CFG.get("background") and res.effective != pinned:
        raise _scr.GuardBlocked("副屏发生变化，本次操作已停止")
    if res.blocked:
        _MON, _RES = None, res
        A.configure_guard(None, uia_only=bool(_CFG.get("uia_only")))
        if not observe_only:
            O.publish(None, enabled=False)
        raise _scr.GuardBlocked(
            f"自动切换：{res.reason}。本次未执行，请稍后重试（或先把 config.json 的 auto_switch 关掉）")
    _MON, _RES = res.effective, res
    _apply_guard(_MON, observe_only)


def _apply_guard(mon, observe_only=False) -> None:
    A.configure_guard(
        mon, background=bool(_CFG.get("background")), uia_only=bool(_CFG.get("uia_only", False)),
        yield_ms=int(_CFG.get("yield_ms", 350)),
        yield_wait_ms=int(_CFG.get("yield_wait_ms", 1200)),
        restore_focus=bool(_CFG.get("restore_focus", True)),
        restore_cursor=bool(_CFG.get("restore_cursor", True)),
    )
    if observe_only:
        return
    # 悬浮窗：仅当屏幕隔离开启且 config.overlay 未关闭时显示
    try:
        ttl = float(_CFG.get("overlay_ttl", 120))
    except (TypeError, ValueError):
        ttl = 120.0
    if mon is not None and bool(_CFG.get("overlay", True)):
        O.publish(mon, enabled=True, reason=(_RES.reason if _RES is not None else ""), ttl=ttl)
    else:
        O.publish(None, enabled=False, ttl=ttl)


try:
    _refresh_guard(observe_only=True)
except Exception:
    # 启动时可能正处于「两块屏都忙」→ 不阻塞服务器启动，等第一次工具调用再解析
    _MON = None

PROTOCOL = "2024-11-05"
SERVER = {"name": "uiagent", "version": "1.9.0"}

UIA_ = None


def uia() -> UIA:
    global UIA_
    if UIA_ is None:
        UIA_ = UIA()
    return UIA_


def _ensure_win(win: dict) -> dict:
    """MCP：配置了自动化屏时，先把窗口收进该屏（或按 GuardBlocked 拒绝）。

    自动切换模式下不搬移用户自己的窗口：目标窗口在另一块屏时改为跟随它所在的屏。
    """
    global _MON
    if A.background():
        return _scr.check_background_window(win, _MON)
    if _MON is None or not win:
        return win
    hwnd = win["hwnd"]
    if win.get("minimized"):
        import ctypes
        control.check()
        ctypes.windll.user32.ShowWindow(hwnd, 9)
        time.sleep(0.2)
        win = match_window(None, None, hwnd) or win
    owned = _scr.is_owned(hwnd, win.get("pid"))
    auto_sw = bool(_CFG.get("auto_switch", True))
    if not _scr.hwnd_on_monitor(hwnd, _MON):
        follow = auto_sw and not owned
        if follow:
            m2 = _scr.monitor_for_hwnd(hwnd)
            if m2 is not None and m2.index != _MON.index:
                _MON = m2
                _apply_guard(m2)
                return win
    moved = _scr.ensure_window_on_monitor(hwnd, _MON, auto_move=bool(_CFG.get("auto_move", True)))
    # 自动切换模式下不把用户窗口登记为 owned（否则下次生效屏变化会被搬走）
    if moved or owned or not auto_sw:
        _scr.mark_owned(win)
    if moved:
        time.sleep(0.15)
        win = match_window(None, None, hwnd) or win
    return win


def _check_tree(nodes):
    if not nodes or (len(nodes) == 1 and nodes[0].role in ("Window", "Pane", "Document")):
        safety.check_challenge(nodes)
        raise ops.OperationError("[UIA_UNAVAILABLE] 无可用控件，请用户手动操作，禁止截图降级")


def _target(args: dict):
    """解析窗口参数，返回 (win, nodes)。"""
    if SAFE:
        win, nodes = ops.inspect_target(args, _MON)
        _check_tree(nodes)
        safety.check_challenge(nodes)
        O.target(win)
        return win, nodes
    if args.get("window") or args.get("pid") or args.get("hwnd"):
        win = match_window(args.get("window"), args.get("pid"), args.get("hwnd"))
    else:
        import ctypes
        fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
        if _MON is not None and (not fg or not _scr.hwnd_on_monitor(fg, _MON)):
            raise RuntimeError(
                f"屏幕隔离已开启（自动化屏 [{_MON.index}] {_MON.device}）：当前前台窗口不在自动化屏，"
                "已拒绝操作；请传 window / hwnd 指定自动化屏上的窗口")
        win = match_window(None, None, fg)
    if not win:
        raise RuntimeError("没找到窗口: " + str(args.get("window")))
    control.check()
    win = _ensure_win(win)
    O.target(win)
    if win.get("minimized"):
        A.activate_hwnd(win["hwnd"])
        time.sleep(0.25)
        win = match_window(None, None, win["hwnd"]) or win
    u = uia()
    nodes = u.walk(
        u.element_from_hwnd(win["hwnd"]),
        max_depth=int(args.get("depth", 12)),
        max_nodes=int(args.get("max_nodes", 1200)),
        raw=bool(args.get("raw", False)),
    )
    return win, nodes


def _header(win: dict, nodes: list) -> str:
    return (f"window='{win.get('title','')}' hwnd=0x{win.get('hwnd',0):08X} "
            f"pid={win.get('pid',0)} nodes={len(nodes)}")


# --------------------------------------------------------------------------- #
# 工具实现
# --------------------------------------------------------------------------- #
def t_windows(a):
    ws = top_windows(visible_only=SAFE or not a.get("all", False))
    if SAFE:
        ws = [w for w in ws if not w.get("minimized") and
              _scr.hwnd_on_monitor(w["hwnd"], _MON, min_ratio=0.98)]
    return "\n".join(
        f"0x{w['hwnd']:08X} pid={w['pid']:<6} {w['class'][:22]:<22} {w['title'][:70]}"
        for w in ws
    )


def t_tree(a):
    delta.validate(a)
    def read():
        if a.get("since") is not None and not SAFE:
            win, nodes = ops.inspect_target(a, _MON)
            safety.check_challenge(nodes)
            O.target(win)
        else:
            win, nodes = _target(a)
        head = _header(win, nodes)
        if a.get("json"):
            return win, None, head + "\n" + to_json(nodes)
        return (win, *delta.render(win, nodes, a, head, compact=bool(a.get("compact", True))))

    return delta.watch(a, read)[1]


def t_find(a):
    win, nodes = _target(a)
    u = uia()
    hits = u.find_all(nodes, name=a.get("text"), auto_id=a.get("auto_id"),
                      role=a.get("role"), contains=not a.get("exact", False))
    head = f"在 '{win.get('title','')}' 里找到 {len(hits)} 个匹配"
    return head + "\n" + "\n".join(to_text([n], show_rect=True) for n in hits[:50])


def t_act(a):
    if "fingerprint" in a and a["fingerprint"] is None:
        raise ops.fingerprint.Uncertain("[INVALID_FINGERPRINT] 指纹不能为空")
    a = ops.fingerprint.options(a)
    if not a.get("action"):
        raise ops.OperationError("需要 action")
    if a.get("dry_run") or a.get("unique"):
        win, nodes = ops.inspect_target(a, _MON)
    else:
        win, nodes = _target(a)
    if SAFE:
        _check_tree(nodes)
    if a.get("unique") and not a.get("dry_run"):
        O.target(win)
    return ops.act(a, win, nodes, _MON)


def t_wait(a):
    return ops.wait(a, _MON)


def t_type(a):
    return A.type_text(a["text"], target_hwnd=ops.keyboard_target(a, _MON, _ensure_win))


def t_keys(a):
    return A.send_keys(a["keys"], target_hwnd=ops.keyboard_target(a, _MON, _ensure_win))


def t_launch(a):
    pid = A.launch(a["target"], wait=float(a.get("wait", 1.5)))
    if pid:
        _scr.mark_owned(pid=pid)
    out = f"launched pid={pid}"
    if a.get("window"):
        for _ in range(20):
            w = match_window(a["window"])
            if w:
                _scr.mark_owned(w)
                return out + f"\nwindow=0x{w['hwnd']:08X} '{w['title']}'"
            time.sleep(0.3)
    return out


def t_snapshot(a):
    win, nodes = _target(a)
    p = Path(a.get("save") or "snapshots/snap.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(to_json(nodes, {"window": win.get("title"), "hwnd": win.get("hwnd")}),
                 encoding="utf-8")
    return f"saved {p.resolve()} ({len(nodes)} nodes)"


def t_diff(a):
    x = json.loads(Path(a["before"]).read_text(encoding="utf-8"))
    y = json.loads(Path(a["after"]).read_text(encoding="utf-8"))
    return diff_snap(x, y)


WINDOW_FIELDS = {"window": {"type": "string"}, "pid": {"type": "integer"},
                 "hwnd": {"type": "integer", "minimum": 1}}
CONTROL_FIELDS = {"name": {"type": "string"}, "role": {"type": "string"},
                  "auto_id": {"type": "string"}, "exact": {"type": "boolean"},
                  "depth": {"type": "integer"}, "max_nodes": {"type": "integer"},
                  "raw": {"type": "boolean"}}

TOOLS = [
    {
        "name": "ui_handoff",
        "description": "立即暂停 UI-Agent，交给用户处理人机验证、登录确认或敏感授权。仅用户可恢复。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "ui_wait",
        "description": "只读等待窗口或控件出现或消失。wait_timeout 以秒计，默认 10。",
        "inputSchema": {"type": "object", "properties": {
            **WINDOW_FIELDS, **CONTROL_FIELDS, "visible": {"type": "boolean"},
            "disappear": {"type": "boolean"}, "wait_timeout": {"type": "number", "minimum": 0}}},
    },
    {
        "name": "ui_windows",
        "description": "列出当前桌面上所有顶层窗口（句柄、进程、类名、标题）。先调它找目标窗口。",
        "inputSchema": {"type": "object", "properties": {
            "all": {"type": "boolean", "description": "包含不可见窗口"}}},
    },
    {
        "name": "ui_tree",
        "description": "把一个窗口的控件读成缩进文本树：每行 `#序号 控件类型 '名称' value=.. [状态]`。"
                       "这是替代截图的主要手段，序号可直接给 ui_act 用。",
        "inputSchema": {"type": "object", "properties": {
            "hwnd": {"type": "integer", "minimum": 1},
            "wait_change": {"type": "number", "minimum": 0, "maximum": 15, "description": "传上次游标等待变化，超时返回最后复查结果。单位秒。"},
            "since": {"type": "string", "description": "必须指定 hwnd。首次 start，后续传上次返回的游标。FULL 替换全部，DELTA 替换节点及删除 -#，SAME 无变化。"},
            "window": {"type": "string", "description": "窗口标题子串或正则；省略则用前台窗口"},
            "pid": {"type": "integer"},
            "depth": {"type": "integer", "description": "最大深度，默认 12"},
            "max_nodes": {"type": "integer", "description": "最多节点数，默认 1200"},
            "rect": {"type": "boolean", "description": "附带坐标矩形"},
            "compact": {"type": "boolean", "description": "去掉无名无值的空壳节点，默认 true"},
            "raw": {"type": "boolean", "description": "用原始视图，节点多但更全"},
            "json": {"type": "boolean"}}},
    },
    {
        "name": "ui_find",
        "description": "在窗口里按名称/角色/自动化ID检索控件，返回带坐标的匹配项。",
        "inputSchema": {"type": "object", "properties": {
            "text": {"type": "string"}, "role": {"type": "string"},
            "auto_id": {"type": "string"}, "exact": {"type": "boolean"},
            "window": {"type": "string"}, "pid": {"type": "integer"}}},
    },
    {
        "name": "ui_act",
        "description": "对控件执行动作：click / focus / toggle / expand / collapse / setvalue / info。"
                       "优先走 UI Automation 的 pattern，不模拟鼠标。",
        "inputSchema": {"type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": [
                                "click", "focus", "toggle", "expand", "collapse",
                                "setvalue", "info"]},
                            "index": {"type": "integer", "description": "ui_tree 里的 #序号"},
                            "path": {"type": "string", "description": "如 3/0/1"},
                            **WINDOW_FIELDS, **CONTROL_FIELDS,
                            "text": {"type": "string", "description": "setvalue 的内容"},
                            "remember": {"type": "boolean", "description": "仅与 hwnd、dry_run 和选择条件一起使用，生成指纹"},
                            "fingerprint": {"type": "string", "description": "同一 hwnd 内重新定位，不可混用其他选择条件"},
                            "unique": {"type": "boolean", "description": "要求唯一窗口和唯一控件"},
                            "dry_run": {"type": "boolean", "description": "只读预演"},
                            "expect": {"type": "string", "description": "等待同窗口新出现的可见控件全名"},
                            "expect_timeout": {"type": "number", "minimum": 0},
                            "delay": {"type": "number"}},
                        "required": ["action"]},
    },
    {
        "name": "ui_type",
        "description": "向当前焦点控件输入一段文字（按原文输入，不使用剪贴板）。",
        "inputSchema": {"type": "object", "properties": {**WINDOW_FIELDS, "text": {"type": "string"}},
                        "required": ["text"]},
    },
    {
        "name": "ui_keys",
        "description": "发送按键组合，写法：'^s'=Ctrl+S，'%{F4}'=Alt+F4，'{ENTER}'、'+{TAB}'。",
        "inputSchema": {"type": "object", "properties": {**WINDOW_FIELDS, "keys": {"type": "string"}},
                        "required": ["keys"]},
    },
    {
        "name": "ui_launch",
        "description": "启动程序并可选等待窗口出现，如 target='notepad'。",
        "inputSchema": {"type": "object", "properties": {
            "target": {"type": "string"}, "window": {"type": "string"},
            "wait": {"type": "number"}}, "required": ["target"]},
    },
    {
        "name": "ui_snapshot",
        "description": "把当前界面存成 JSON 快照，配合 ui_diff 判断操作有没有生效。",
        "inputSchema": {"type": "object", "properties": {
            "window": {"type": "string"}, "save": {"type": "string"}}},
    },
    {
        "name": "ui_diff",
        "description": "比较两个快照，只输出新增/消失/变化的控件（省 token）。",
        "inputSchema": {"type": "object", "properties": {
            "before": {"type": "string"}, "after": {"type": "string"}},
            "required": ["before", "after"]},
    },
]
def advertised_tools():
    if not SAFE:
        return TOOLS
    from copy import deepcopy
    tools = [deepcopy(t) for t in TOOLS if t["name"] in safety.SAFE_TOOLS]
    for tool in tools:
        props = tool["inputSchema"]["properties"]
        if tool["name"] == "ui_act":
            tool["description"] = "副屏只允许唯一、可见的 UIA 控件。禁止聚焦和键鼠降级。"
            props["action"]["enum"].remove("focus")
            props.pop("unique")
        elif tool["name"] == "ui_windows":
            tool["description"] = "列出副屏可见窗口。后续操作必须明确指定目标窗口。"
            props.pop("all")
    return tools


HANDLERS = {
    "ui_handoff": lambda _: safety.handoff(),
    "ui_windows": t_windows, "ui_tree": t_tree, "ui_find": t_find,
    "ui_wait": t_wait, "ui_act": t_act, "ui_type": t_type, "ui_keys": t_keys,
    "ui_launch": t_launch, "ui_snapshot": t_snapshot, "ui_diff": t_diff,
}


# --------------------------------------------------------------------------- #
# JSON-RPC 循环
# --------------------------------------------------------------------------- #
def send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def ok(mid, result):
    send({"jsonrpc": "2.0", "id": mid, "result": result})


def err(mid, code, msg):
    send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": msg}})


def handle(req: dict) -> None:
    mid = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    if method == "initialize":
        ok(mid, {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
                 "serverInfo": SERVER})
        return
    if method in ("notifications/initialized", "initialized"):
        return
    if method == "ping":
        ok(mid, {})
        return
    if method == "tools/list":
        ok(mid, {"tools": advertised_tools()})
        return
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        safety.begin()
        if not isinstance(name, str) or not isinstance(args, dict):
            err(mid, -32602, "invalid tool name or arguments")
            return
        if SAFE and name not in safety.SAFE_TOOLS:
            safety.record("mcp", name, "blocked")
            err(mid, -32601, "[UIA_ONLY] 工具未开放，停止操作")
            return
        fn = HANDLERS.get(name)
        if not fn:
            err(mid, -32601, f"未知工具 {name}")
            return
        if name == "ui_handoff":
            try:
                message = fn(args)
                safety.record("mcp", name, "handoff")
                ok(mid, {"content": [{"type": "text", "text": message}], "isError": False})
            except OSError:
                safety.record("mcp", name, "error")
                err(mid, -32603, "无法写入暂停标记，请立即停止")
            return
        O.begin(name)
        completed = False
        status = "error"
        busy = False
        try:
            if SAFE and name != "ui_windows":
                if not any(args.get(k) for k in ("hwnd", "window", "pid")):
                    raise _scr.GuardBlocked("请明确指定副屏窗口")
                if name == "ui_act":
                    if args.get("action") == "focus":
                        raise _scr.GuardBlocked("禁止聚焦")
                    args = dict(args, unique=True, visible=True)
            preview = name == "ui_wait" or (name == "ui_act" and args.get("dry_run"))
            mutable = name in ("ui_act", "ui_keys", "ui_type", "ui_launch") and not preview
            with control.exclusive(mutable):
                if not preview and name not in ("ui_windows", "ui_diff"):
                    control.check()
                _refresh_guard(preview)
                text = fn(args)
                if name in ("ui_keys", "ui_type"):
                    safety.dispatched(text)
                status = "preview" if name == "ui_act" and preview else "ok"
                completed = True
            ok(mid, {"content": [{"type": "text", "text": str(text)}], "isError": False})
        except Exception as e:  # 出错也回文本，模型能自己看明白
            busy = isinstance(e, ops.UserBusy)
            if isinstance(e, _scr.GuardBlocked):
                status = "handoff" if "[HANDOFF_REQUIRED]" in str(e) else "blocked"
            ok(mid, {"content": [{"type": "text", "text": f"ERROR: {type(e).__name__}: {e}"}],
                     "isError": True})
        finally:
            safety.record("mcp", name, status, args.get("action"))
            O.finish(completed, "busy" if busy else status)
        return
    err(mid, -32601, f"未实现的方法 {method}")


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            handle(json.loads(line))
        except json.JSONDecodeError:
            continue


if __name__ == "__main__":
    main()
