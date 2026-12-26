# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Versioned, stateless UIA selectors. No screenshots or stored input values."""
from __future__ import annotations

import hashlib
import json
import re

from .uia import INTERACTIVE


class Uncertain(ValueError):
    """No safe match. Never fall back to the previous path or first candidate."""


def _digest(*parts):
    data = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()[:32]


def _key(node):
    return (node.role, node.auto_id or "", node.name or "", node.cls or "")


def _usable(node):
    return ("password" not in node.states
            and not any(v.endswith("\u2026") for v in _key(node)))


def options(args):
    """Normalize before either adapter can activate or restore a window."""
    if not args.get("remember") and args.get("fingerprint") is None:
        return args
    if args.get("visible_only") and args.get("index") is not None:
        raise Uncertain("[SELECTOR_CONFLICT] 捕获序号时不能裁剪隐藏分支")
    if not args.get("hwnd"):
        raise Uncertain("[WINDOW_REQUIRED] 指纹需要显式指定 hwnd")
    if args.get("remember"):
        if not args.get("dry_run") or args.get("fingerprint") is not None:
            raise Uncertain("[PREVIEW_REQUIRED] remember 仅用于独立的 dry_run 预演")
    else:
        if any(args.get(k) is not None for k in ("index", "path", "name", "auto_id", "role")):
            raise Uncertain("[SELECTOR_CONFLICT] 指纹不能与原选择条件混用")
        token = args["fingerprint"]
        if not isinstance(token, str) or not re.fullmatch(r"ua1(?:-[0-9a-f]{32}){3}", token):
            raise Uncertain("[INVALID_FINGERPRINT] 指纹格式或版本错误")
    if args.get("action") == "focus":
        raise Uncertain("[UIA_ONLY] 指纹不支持聚焦")
    # Do not prune hidden branches when checking for repeated identities.
    return dict(args, unique=True, visible=True, visible_only=False)


class Snapshot:
    def __init__(self, win, nodes, args):
        if not win.get("pid") or not win.get("hwnd") or win["hwnd"] != args.get("hwnd"):
            raise Uncertain("[WINDOW_CHANGED] 目标窗口身份不完整或已改变")
        if any(n.truncated for n in nodes):
            raise Uncertain("[INCOMPLETE_TREE] 控件树不完整，无法核对指纹")
        self.scope = (win["hwnd"], win["pid"], bool(args.get("raw")))
        self.nodes = nodes
        self.tree = {n.path: n for n in nodes}
        if len(self.tree) != len(nodes):
            raise Uncertain("[INCOMPLETE_TREE] 控件路径重复")

    def anchors(self, node):
        # Exclude the frequently changing top-level window title.
        parents = []
        for i in range(1, len(node.path)):
            parent = self.tree.get(node.path[:i])
            if parent is None or not _usable(parent):
                raise Uncertain("[WEAK_IDENTITY] 上级控件信息缺失或被截短")
            if parent.auto_id or parent.name:
                parents.append(_key(parent))
        return parents

    def identity(self, node):
        if node.role not in INTERACTIVE or not _usable(node):
            return None
        parents = self.anchors(node)
        if not (node.auto_id and node.name or parents and (node.auto_id or node.name)):
            return None
        return _digest(self.scope, _key(node), parents)

    def neighbors(self, node):
        adjacent = []
        if node.path:
            for offset in (-1, 1):
                other = self.tree.get(node.path[:-1] + (node.path[-1] + offset,))
                if other and _usable(other) and (other.auto_id or other.name):
                    adjacent.append((offset, _key(other)))
        return _digest(adjacent) if adjacent else "0"*32

    def resolve(self, token):
        _, identity, nearby, location = token.split("-")
        candidates = [n for n in self.nodes if self.identity(n) == identity]
        if not candidates:
            raise Uncertain("[NO_MATCH] 窗口、视图或目标特征已变，请重新检查")
        if len(candidates) > 1:
            raise Uncertain("[AMBIGUOUS] 存在重复身份，禁止依靠位置猜测")
        node = candidates[0]
        if "offscreen" in node.states or "disabled" in node.states:
            raise Uncertain("[UNAVAILABLE] 控件已隐藏或禁用")
        same = _digest(node.path) == location
        corroborated = nearby != "0"*32 and self.neighbors(node) == nearby
        # Name-only matches require the same independent neighboring evidence.
        if not node.auto_id and not corroborated:
            raise Uncertain("[LOW_CONFIDENCE] 缺少稳定标识且相邻控件无法佐证")
        grade = "high" if node.auto_id and node.name else "context"
        detail = f"confidence={grade} relocated={str(not same).lower()} neighbor={str(corroborated).lower()}"
        return node, detail

    def capture(self, node):
        identity = self.identity(node)
        if not identity:
            raise Uncertain("[WEAK_IDENTITY] 需要名称与标识，或有标识的上级分组及目标特征")
        token = f"ua1-{identity}-{self.neighbors(node)}-{_digest(node.path)}"
        found, detail = self.resolve(token)
        if found is not node:
            raise Uncertain("[AMBIGUOUS] 无法确认目标")
        return f"{detail} fingerprint={token}"
