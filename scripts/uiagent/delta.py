# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Opt-in, content-addressed text-tree deltas. Never reuse cached UIA elements."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

from . import screen, control
from .events import Changes
from .render import to_text

TTL = 900
LIMIT = 32
KEY = re.compile(r"[0-9a-f]{20}")


def digest(data):
    return hashlib.sha256(data).hexdigest()[:20]


def validate(args):
    since = args.get("since")
    delay = args.get("wait_change", 0)
    if type(delay) not in (int, float) or not 0 <= delay <= 15:
        raise ValueError("wait_change 必须为 0 到 15 秒")
    if delay and since in (None, "start"):
        raise ValueError("等待变化需要上次读取的游标")
    if since is None:
        return
    if not isinstance(since, str) or (since != "start" and not KEY.fullmatch(since)):
        raise ValueError("since 必须为 start 或上一次返回的游标")
    if not args.get("hwnd") or args.get("foreground"):
        raise ValueError("增量读取必须指定 hwnd")
    if any(args.get(k) for k in ("save", "markdown", "json")):
        raise ValueError("增量只支持文本树，不能同时导出其他格式")


def watch(args, read):
    """Return the first verified change, or the final fresh read at timeout."""
    validate(args)
    delay = args.get("wait_change", 0)
    if not delay:
        return read()[1:]
    end = time.monotonic() + delay
    with Changes() as events:
        owner = None
        while True:
            control.check()
            started = time.monotonic()
            win, full, output = read()
            control.check()
            if not win.get("pid") or win["hwnd"] != args["hwnd"]:
                raise ValueError("无法确认等待窗口")
            if owner is None:
                owner = win["pid"]
            if owner != win["pid"]:
                raise ValueError("等待期间窗口进程已改变")
            if not output.startswith("SAME "):
                return full, output
            left = end - time.monotonic()
            if left <= 0:
                return full, output
            if events.worker is None:
                events.bind(win["hwnd"])
            events.sleep(min(left, 1.0), fallback=0.35)
            # Bound re-reads on noisy providers without delaying the deadline.
            remaining = min(end, started + 0.1) - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)


def _load(folder, cursor, scope):
    if cursor == "start":
        return None
    path = folder / (cursor + ".json")
    try:
        stat = path.stat()
        if stat.st_size > 256000 or not -1 <= time.time() - stat.st_mtime < TTL:
            return None
        data = path.read_bytes()
        if digest(data) != cursor:
            return None
        saved_scope, _, rows = json.loads(data)
        if scope != saved_scope or not isinstance(rows, dict):
            return None
        return rows
    except (ValueError, OSError, RecursionError):
        return None


def _save(folder, key, data):
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
        except OSError:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, folder / (key + ".json"))
    finally:
        tmp.unlink(missing_ok=True)
    now = time.time()
    files = []
    for p in folder.glob("*.json"):
        if not KEY.fullmatch(p.stem):
            continue
        try:
            files.append((p.stem == key, p.stat().st_mtime, p))
        except OSError:
            continue
    for i, (_, stamp, path) in enumerate(sorted(files, reverse=True)):
        if i >= LIMIT or now - stamp >= TTL:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def render(win, nodes, args, header, *, compact=False):
    validate(args)
    rect = bool(args.get("rect"))
    full = header + "\n" + to_text(nodes, show_rect=rect, drop_empty=compact)
    since = args.get("since")
    if since is None:
        return full, full
    if (not nodes or len(nodes) >= 2000 or any(n.truncated for n in nodes)
            or not win.get("pid") or win.get("hwnd") != args["hwnd"]):
        return full, "INCOMPLETE no-cursor\n" + full
    scope = digest(json.dumps([1, win["hwnd"], win["pid"], win.get("title"), win.get("class"),
                               compact, rect, bool(args.get("raw")), bool(args.get("visible_only")),
                               args.get("depth", 12), args.get("max_nodes", args.get("max", 1200))]
                              ).encode())
    lines = {}
    hashes = {}
    for n in nodes:
        line = to_text([n], show_rect=rect, drop_empty=compact)
        if line:
            idx = str(n.idx)
            lines[idx] = line
            hashes[idx] = digest(json.dumps([scope, n.path, line]).encode())
    folder = screen.config_path().parent / "tree-cache-v1"
    previous = _load(folder, since, scope)
    payload = json.dumps([scope, len(nodes), hashes], separators=(",", ":")).encode()
    key = digest(payload)
    try:
        _save(folder, key, payload)
    except OSError:
        return full, "NO_CACHE no-cursor\n" + full
    reset = f"FULL {key}\n{full}"
    if previous is None:
        return full, reset
    changed = [line for idx, line in lines.items() if hashes[idx] != previous.get(idx)]
    removed = ["-#" + idx for idx in previous if idx not in lines]
    if key == since:
        return full, f"SAME {key}"
    delta = "\n".join([f"DELTA {key} nodes={len(nodes)}", *removed, *changed])
    return full, delta if len(delta) < len(reset) else reset


def stats(full, output):
    """Optional offline measurement. Do not send or log either input."""
    try:
        import tiktoken
        # tiktoken otherwise downloads missing ranks on first use.
        root = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get(
            "DATA_GYM_CACHE_DIR", str(Path(tempfile.gettempdir()) / "data-gym-cache")))
        url = b"https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken"
        path = Path(root) / hashlib.sha1(url).hexdigest()
        if not root or hashlib.sha256(path.read_bytes()).hexdigest() != (
                "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d"):
            raise ValueError("missing ranks")
        enc = tiktoken.get_encoding("o200k_base")
        a, b = (len(enc.encode_ordinary(t)) for t in (full, output))
    except Exception as exc:
        raise ValueError("Token 统计需预先安装 tiktoken 并准备 o200k_base 词表") from exc
    return f"o200k_base full={a} output={b} saved={a-b} ({(a-b)*100/max(1,a):.1f}%)"
