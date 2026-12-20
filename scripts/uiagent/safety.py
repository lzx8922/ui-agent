# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Content-free local audit records and cooperative human handoff."""
from __future__ import annotations

import json
import re
from contextvars import ContextVar
from datetime import datetime, timezone

from . import control, screen

SAFE_TOOLS = frozenset({"ui_windows", "ui_tree", "ui_find", "ui_wait", "ui_act", "ui_handoff"})
_COMMANDS = frozenset("windows tree find act wait watch launch activate key keys type screen "
                      "pause resume snapshot diff handoff".split())
_ACTIONS = frozenset("click setvalue toggle expand collapse focus info".split())
_CHANNELS = {"invoked": "Invoke", "selected": "SelectionItem", "toggled": "Toggle",
             "expanded": "ExpandCollapse", "collapsed": "ExpandCollapse",
             "value_set": "Value", "mouse_clicked": "mouse", "typed": "keyboard",
             "keys_sent": "keyboard", "focused": "focus", "focus_attempted": "focus"}
_channel = ContextVar("channel", default=None)
_CHALLENGE = re.compile(
    r"^(?:reCAPTCHA|hCaptcha|验证码|两步验证|two.step verification|verify it[’']s you)$|"
    r"人机(?:身份)?验证|请(?:完成|通过)(?:以下)?安全验证|我不是机器人|验证您?是人类|"
    r"请输入(?:短信|手机|动态|一次性)?验证码|请在手机上确认(?:登录|身份)|"
    r"\b(?:i['’]m not a robot|i am not a robot|verify (?:that )?you(?: are|['’]re) (?:a )?human|"
    r"confirm you(?: are|['’]re) (?:a )?human|enter (?:the |your |a )?"
    r"(?:(?:one.time|two.factor|security|verification|authentication) code|otp)|"
    r"approve (?:the |this )?sign.in request)\b", re.I)
NOTICE = "[HANDOFF_REQUIRED] 已暂停。请用户手动处理验证或授权，检查结果后自行运行 run.py resume。禁止自动重试。"


def handoff():
    control.pause(handoff=True)
    return NOTICE


def check_challenge(nodes):
    for n in nodes:
        if n.role not in ("Text", "CheckBox", "Button", "Pane", "Window", "Group",
                          "Document", "Hyperlink", "Edit", "Custom"):
            continue
        if "offscreen" in n.states:
            continue
        # Only short accessible labels. Never inspect typed values or password contents.
        label = (n.name or "").strip()
        if len(label) <= 160 and _CHALLENGE.search(label):
            raise control.Paused(handoff())


def begin():
    _channel.set(None)


def dispatched(result):
    if isinstance(result, str):
        _channel.set(_CHANNELS.get(result))


def record(source, command, status, action=None):
    """Allowlisted metadata only. A logging failure must never replay an action."""
    try:
        if source not in ("cli", "mcp") or status not in ("ok", "blocked", "error", "handoff", "preview"):
            return
        cmd = command.removeprefix("ui_")
        row = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "source": source, "command": cmd if cmd in _COMMANDS else "unknown",
               "status": status}
        if cmd == "act" and action in _ACTIONS:
            row["action"] = action
        if _channel.get():
            row["channel"] = _channel.get()
        path = screen.config_path().parent / "audit.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size >= 512 * 1024:
            path.replace(path.with_suffix(".jsonl.1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, separators=(",", ":")) + "\n")
    except (OSError, TypeError, ValueError, AttributeError):
        pass
    finally:
        begin()
