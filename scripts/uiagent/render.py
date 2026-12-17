# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""把 UIA 节点树渲染成模型友好的文本 / JSON。

文本格式是这套东西的价值所在：一棵窗口树压缩成几十行纯文本，
token 成本大约只有同等信息量截图的 1/20，而且坐标、控件类型是精确的。
"""
from __future__ import annotations

import json
from typing import Iterable

from .uia import INTERACTIVE, Node


def to_text(
    nodes: Iterable[Node],
    show_rect: bool = False,
    drop_empty: bool = False,
    max_lines: int = 2000,
) -> str:
    lines: list[str] = []
    for n in nodes:
        if drop_empty and not n.name and not n.value and n.role not in INTERACTIVE:
            continue
        pad = "  " * n.depth
        s = f"{pad}#{n.idx} {n.role}"
        if n.name:
            s += f" '{n.name}'"
        if n.value:
            s += f" value='{n.value}'"
        if n.auto_id and n.auto_id != n.name:
            s += f" id={n.auto_id}"
        if n.states:
            s += " [" + ",".join(n.states) + "]"
        if show_rect and n.rect:
            s += f" @{n.rect[0]},{n.rect[1]},{n.rect[2]},{n.rect[3]}"
        if n.truncated:
            s += " ..."
        lines.append(s)
        if len(lines) >= max_lines:
            lines.append(f"... 已达 {max_lines} 行上限")
            break
    return "\n".join(lines)


def to_json(nodes: list[Node], meta: dict | None = None) -> str:
    payload = {"meta": meta or {}, "nodes": [n.to_dict() for n in nodes]}
    return json.dumps(payload, ensure_ascii=False, indent=1)


def to_markdown(nodes: Iterable[Node]) -> str:
    """缩进列表形式，粘到文档/聊天里更好看。"""
    out = []
    for n in nodes:
        pad = "  " * n.depth
        nm = f"**{n.name}**" if n.name else "_(无名)_"
        val = f" = `{n.value}`" if n.value else ""
        out.append(f"{pad}- `{n.role}` {nm}{val}")
    return "\n".join(out)


def diff(before: dict, after: dict) -> str:
    """比较两次快照：只输出变化，适合「操作后看界面有没有反应」。"""
    def key(n: dict) -> str:
        return "/".join(str(x) for x in n.get("path", [])) + "|" + n.get("role", "")

    b = {key(n): n for n in before.get("nodes", [])}
    a = {key(n): n for n in after.get("nodes", [])}
    out: list[str] = []

    added = [a[k] for k in a if k not in b]
    removed = [b[k] for k in b if k not in a]
    changed = []
    for k in a:
        if k in b:
            x, y = b[k], a[k]
            fields = [f for f in ("name", "value", "states") if x.get(f) != y.get(f)]
            if fields:
                changed.append((x, y, fields))

    if not (added or removed or changed):
        return "界面无变化"
    out.append(f"变化：+{len(added)} -{len(removed)} ~{len(changed)}")
    for n in removed[:30]:
        out.append(f"- 消失 #{n['id']} {n['role']} '{n.get('name','')}'")
    for n in added[:30]:
        pad = "  " * 0
        out.append(f"+ 新增 #{n['id']} {n['role']} '{n.get('name','')}'"
                   + (f" value='{n['value']}'" if n.get("value") else ""))
    for x, y, fs in changed[:40]:
        bits = []
        for f in fs:
            bits.append(f"{f}: {x.get(f)!r} -> {y.get(f)!r}")
        out.append(f"~ 改变 #{y['id']} {y['role']} '{y.get('name','')}' | " + "; ".join(bits))
    return "\n".join(out)
