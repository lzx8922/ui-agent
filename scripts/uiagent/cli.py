# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""命令行入口。一次调用做完一件事，方便脚本和智能体循环调用。"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import control, safety, delta
from . import actions as A
from . import operations as ops
from . import screen as S
from . import overlay as O
from .render import diff as diff_snap, to_json, to_markdown, to_text
from .uia import UIA, match_window, top_windows

# 屏幕隔离运行期选项（由 _configure_guard 写入）
_OPTS: dict = {"mon": None, "auto_move": True, "uia_only": False,
               "auto_switch": False, "yield_ms": 350, "yield_wait_ms": 1200,
               "restore_focus": True, "restore_cursor": True}


_GLOBAL_FLAGS = {
    "--uia-only": ("uia_only", True),
    "--no-yield": ("no_yield", True),
    "--no-move": ("no_move", True),
    "--no-switch": ("no_switch", True),
    "--no-restore-focus": ("restore_focus", False),
    "--keep-cursor": ("restore_cursor", False),
    "--no-overlay": ("no_overlay", True),
}
_GLOBAL_VALUE_FLAGS = {
    "--screen": "screen",
    "--yield-ms": "yield_ms",
    "--wait-ms": "yield_wait_ms",
    "--occupy-ms": "occupy_idle_ms",
}


def _extract_global_flags(argv: list[str]) -> tuple[dict, list[str]]:
    """允许 --screen 2 / --uia-only 等全局开关出现在子命令前或后。"""
    opts: dict = {}
    out: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            out.extend(argv[i:])
            break
        if a in _GLOBAL_FLAGS:
            k, v = _GLOBAL_FLAGS[a]
            opts[k] = v
            i += 1
            continue
        hit = None
        for f, k in _GLOBAL_VALUE_FLAGS.items():
            if a == f:
                if i + 1 >= len(argv):
                    raise ValueError(f"{f} 需要参数")
                opts[k] = argv[i + 1]
                i += 2
                hit = True
                break
            if a.startswith(f + "="):
                opts[k] = a.split("=", 1)[1]
                i += 1
                hit = True
                break
        if hit:
            continue
        out.append(a)
        i += 1
    return opts, out


def _configure_guard(opts: dict) -> None:
    """每次 CLI 调用都重新解析一次自动化屏：自动切换模式下按「此刻用户在哪块屏」实时决定。"""
    cfg = S.load_config()
    spec = opts.get("screen", cfg.get("screen"))
    if cfg.get("background"):
        if spec != "secondary":
            raise S.GuardBlocked("后台模式下不允许命令行覆盖副屏")
        pinned = S.background_monitor()
    try:
        yield_ms = int(opts.get("yield_ms", cfg.get("yield_ms", 350)))
        yield_wait = int(opts.get("yield_wait_ms", cfg.get("yield_wait_ms", 1200)))
        occupy_ms = int(opts.get("occupy_idle_ms", cfg.get("occupy_idle_ms", 5000)))
    except (TypeError, ValueError):
        raise S.GuardBlocked("--yield-ms / --wait-ms / --occupy-ms 必须是整数毫秒")
    if opts.get("no_yield"):
        yield_ms = 0
    uia_only = bool(opts.get("uia_only", cfg.get("uia_only", False)))
    auto_switch = bool(cfg.get("auto_switch", True)) and not opts.get("no_switch", False)
    res = None
    if S.is_off(spec):
        mon = None
    else:
        res = S.resolve_effective_screen(spec, auto_switch=auto_switch, occupy_idle_ms=occupy_ms)
        if cfg.get("background") and res.effective != pinned:
            raise S.GuardBlocked("副屏发生变化，本次操作已停止")
        if res.blocked:
            raise S.GuardBlocked(
                f"自动切换：{res.reason}。本次未执行，请稍后重试"
                "（或临时加 --no-switch 强行固定用偏好屏）")
        mon = res.effective
    auto_move = bool(cfg.get("auto_move", True)) and not opts.get("no_move", False)
    restore_focus = bool(cfg.get("restore_focus", True)) and opts.get("restore_focus", True)
    restore_cursor = bool(cfg.get("restore_cursor", True)) and opts.get("restore_cursor", True)
    A.configure_guard(mon, background=cfg.get("background", False), uia_only=uia_only, yield_ms=yield_ms, yield_wait_ms=yield_wait,
                      restore_focus=restore_focus, restore_cursor=restore_cursor)
    _OPTS.update(mon=mon, auto_move=auto_move, uia_only=uia_only, res=res, cfg=cfg,
                 auto_switch=auto_switch, yield_ms=yield_ms, yield_wait_ms=yield_wait,
                 restore_focus=restore_focus, restore_cursor=restore_cursor,
                 no_overlay=bool(opts.get("no_overlay", False)))
    if not opts.get("observe_only"):
        _publish_overlay(mon, res)


def _publish_overlay(mon, res=None) -> None:
    """把「本次自动化生效屏」发布给悬浮窗 daemon；未启用隔离/禁用时隐藏。"""
    cfg = _OPTS.get("cfg") or S.load_config()
    on = bool(cfg.get("overlay", True)) and not _OPTS.get("no_overlay", False)
    try:
        ttl = float(cfg.get("overlay_ttl", 120))
    except (TypeError, ValueError):
        ttl = 120.0
    if _OPTS.get("no_overlay"):
        return
    if mon is not None and on:
        reason = (res.reason if res is not None else "")
        O.publish(mon, enabled=True, reason=reason, ttl=ttl)
    else:
        O.publish(None, enabled=False, ttl=ttl)


def _reconfigure_guard_monitor(mon) -> None:
    """只换本次围栏的显示器（跟随目标窗口时用），其余礼让参数保持不变。"""
    _OPTS["mon"] = mon
    A.configure_guard(mon, uia_only=bool(_OPTS.get("uia_only", False)),
                      yield_ms=int(_OPTS.get("yield_ms", 350)),
                      yield_wait_ms=int(_OPTS.get("yield_wait_ms", 1200)),
                      restore_focus=bool(_OPTS.get("restore_focus", True)),
                      restore_cursor=bool(_OPTS.get("restore_cursor", True)))
    _publish_overlay(mon, _OPTS.get("res"))


def _ensure_window_on_screen(win: dict) -> dict:
    """屏幕隔离开启时：把最小化窗口还原，并确保窗口落在「本次自动化屏」上。

    自动切换模式下（auto_switch 且未加 --no-switch）：用户自己的窗口（未登记 owned）
    **绝不跨屏搬移**——目标窗口在另一块屏上时，本次改为「跟随目标窗口」，把围栏套到
    它所在的屏，避免把用户正在看的窗口拖走（例如用户在副屏上开着的浏览器）。
    只有自动化自己的窗口（owned）/ 固定屏模式（auto_switch 关闭）才按老规矩搬过去。
    """
    mon = _OPTS.get("mon")
    if A.background():
        return S.check_background_window(win, mon)
    if mon is None or not win:
        return win
    hwnd = win["hwnd"]
    if win.get("minimized"):
        control.check()
        S.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        time.sleep(0.2)
        win = match_window(None, None, hwnd) or win
    owned = S.is_owned(hwnd, win.get("pid"))
    if not S.hwnd_on_monitor(hwnd, mon):
        follow = bool(_OPTS.get("auto_switch")) and not owned
        if follow:
            m2 = S.monitor_for_hwnd(hwnd)
            if m2 is not None and m2.index != mon.index:
                _reconfigure_guard_monitor(m2)
                print(f"[ui-agent] 跟随目标窗口 0x{int(hwnd):08X} → 本次自动化屏改为 "
                      f"[{m2.index}] {m2.device}（不搬移用户窗口）", file=sys.stderr)
                return win
    moved = S.ensure_window_on_monitor(hwnd, mon, auto_move=bool(_OPTS.get("auto_move", True)))
    # 注意：自动切换模式下不要把用户窗口登记成 owned——否则下次生效屏一变，
    # 它就会被当成「自动化自己的窗口」搬走（就是窗口在两块屏之间乱跳的根因）。
    if moved or owned or not _OPTS.get("auto_switch"):
        S.mark_owned(win)
    if moved:
        time.sleep(0.15)
        win = match_window(None, None, hwnd) or win
    return win


# --------------------------------------------------------------------------- #
def _open(ns) -> tuple[UIA, dict, list]:
    uia = UIA(timeout_ms=getattr(ns, "timeout", 2000))
    mon = _OPTS.get("mon")
    has_sel = any(getattr(ns, k, None) for k in ("window", "pid", "hwnd"))
    if getattr(ns, "foreground", False) or not has_sel:
        if has_sel:
            win = match_window(ns.window, ns.pid, ns.hwnd)
            if win is None:
                raise SystemExit(f"没找到窗口: {ns.window or ns.pid or ns.hwnd}")
        else:
            fg = _fg()
            if mon is not None:
                # 围栏开启：没指定窗口时只接受「本来就在自动化屏上」的前台窗口，
                # 绝不因为用户正在主屏用某个窗口就把它当成操作对象。
                if not fg or not S.hwnd_on_monitor(fg, mon):
                    raise SystemExit(
                        f"屏幕隔离已开启（自动化屏 [{mon.index}] {mon.device}）："
                        "当前前台窗口不在自动化屏上，不会动你正在用的窗口。"
                        "请用 -w/--pid/--hwnd 指定自动化屏上的目标窗口。")
                win = match_window(None, None, fg) or {
                    "hwnd": fg, "title": "(前台窗口)", "pid": 0, "class": "", "rect": []}
            else:
                win = next(
                    (w for w in top_windows() if w["hwnd"] == fg),
                    {"hwnd": fg, "title": "(前台窗口)", "pid": 0, "class": "", "rect": []},
                )
    else:
        win = match_window(ns.window, ns.pid, ns.hwnd)
        if win is None:
            raise SystemExit(f"没找到窗口: {ns.window or ns.pid or ns.hwnd}")
    if mon is not None:
        win = _ensure_window_on_screen(win)
        mon = _OPTS.get("mon")  # 跟随目标窗口时可能已换屏
        if not S.hwnd_on_monitor(win["hwnd"], mon):
            raise SystemExit(
                f"屏幕隔离：目标窗口 0x{win['hwnd']:08X} 不在自动化屏 [{mon.index}] {mon.device} 上，已放弃")
    # 最小化的窗口在 UIA 里几乎是空树，先还原它（除非显式 --no-restore）
    if win.get("minimized") and not getattr(ns, "no_restore", False):
        A.activate_hwnd(win["hwnd"])
        time.sleep(0.25)
        win = match_window(None, None, win["hwnd"]) or win
    O.target(win)
    el = uia.element_from_hwnd(win["hwnd"])
    def _walk():
        return uia.walk(
            el,
            max_depth=getattr(ns, "depth", 12),
            max_nodes=getattr(ns, "max", 1200),
            raw=getattr(ns, "raw", False),
            visible_only=getattr(ns, "visible_only", False),
        )

    nodes = _walk()
    # Chromium 系（Edge/Chrome/Electron）的无障碍树是惰性异步构建的，
    # 第一次常常只拿到窗口壳；稍等一下再读一次通常就有了。
    if len(nodes) <= 3 and not getattr(ns, "no_retry", False):
        time.sleep(0.4)
        nodes = _walk()
    return uia, win, nodes


def _fg() -> int:
    import ctypes
    return int(ctypes.windll.user32.GetForegroundWindow())


def _meta(win: dict, nodes: list, uia: UIA) -> dict:
    return {
        "window": win.get("title", ""),
        "hwnd": win.get("hwnd", 0),
        "pid": win.get("pid", 0),
        "nodes": len(nodes),
        "walk_ms": round(getattr(uia, "last_walk_ms", 0.0), 1),
    }


# --------------------------------------------------------------------------- #
def cmd_windows(ns) -> None:
    wins = top_windows(visible_only=not ns.all)
    mons = S.get_monitors()
    for w in wins:
        r = w.get("rect") or [0, 0, 0, 0]
        m = S.monitor_for_rect(r, mons) if r[2] > r[0] and r[3] > r[1] else None
        w["screen"] = m.index if m else None
    if getattr(ns, "on_screen", False) and _OPTS.get("mon") is not None:
        mon = _OPTS["mon"]
        wins = [w for w in wins if w.get("screen") == mon.index]
    if ns.json:
        print(json.dumps(wins, ensure_ascii=False, indent=1))
        return
    for w in wins:
        flag = " [min]" if w["minimized"] else ""
        scr = f" @D{w['screen']}" if w.get("screen") else ""
        print(f"0x{w['hwnd']:08X} pid={w['pid']:<6} {w['class'][:22]:<22} {w['title'][:70]}{flag}{scr}")


def _tree_header(meta, nodes):
    return (f"window='{meta['window']}' hwnd=0x{meta['hwnd']:08X} "
                f"pid={meta['pid']} nodes={meta['nodes']} walk={meta['walk_ms']}ms")


def cmd_tree(ns) -> None:
    delta.validate(vars(ns))
    if ns.tokens and (ns.json or ns.markdown):
        raise ValueError("Token 统计仅支持文本树")
    if ns.since is not None:
        uia = UIA(timeout_ms=getattr(ns, "timeout", 2000))

        def read():
            win = ops.resolve(vars(ns), unique=True)
            if not win:
                raise ops.OperationError("未找到目标窗口")
            nodes = ops.observe(win, vars(ns), _OPTS.get("mon"), uia)
            safety.check_challenge(nodes)
            O.target(win)
            head = _tree_header(_meta(win, nodes, uia), nodes)
            return (win, *delta.render(win, nodes, vars(ns), head, compact=ns.compact))

        full, output = delta.watch(vars(ns), read)
        if ns.tokens:
            print(delta.stats(full, output), file=sys.stderr)
        print(output)
        return
    uia, win, nodes = _open(ns)
    meta = _meta(win, nodes, uia)
    if ns.save:
        p = Path(ns.save)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(to_json(nodes, meta), encoding="utf-8")
    if ns.json:
        print(to_json(nodes, meta))
    elif ns.markdown:
        print(to_markdown(nodes))
    else:
        head = _tree_header(meta, nodes)
        full, output = delta.render(win, nodes, vars(ns), head, compact=ns.compact)
        if ns.tokens:
            print(delta.stats(full, output), file=sys.stderr)
        print(output)
    if ns.save and not ns.json:
        print(f"\n已保存快照: {ns.save}", file=sys.stderr)


def cmd_find(ns) -> None:
    uia, win, nodes = _open(ns)
    hits = uia.find_all(nodes, name=ns.text, auto_id=ns.auto_id,
                        role=ns.role, contains=not ns.exact)
    meta = _meta(win, nodes, uia)
    if ns.json:
        print(json.dumps({"meta": meta, "matches": [n.to_dict() for n in hits]},
                         ensure_ascii=False, indent=1))
        return
    print(f"在 '{meta['window']}' 里找到 {len(hits)} 个匹配：")
    for n in hits[: ns.limit]:
        print("  " + to_text([n], show_rect=ns.rect).strip())
    if len(hits) > ns.limit:
        print(f"  ... 还有 {len(hits) - ns.limit} 个")


def cmd_act(ns) -> None:
    vars(ns).update(ops.fingerprint.options(vars(ns)))
    if ns.dry_run or ns.unique:
        win, nodes = ops.inspect_target(vars(ns), _OPTS.get("mon"))
    else:
        _, win, nodes = _open(ns)
    if ns.unique and not ns.dry_run:
        O.target(win)
    print(ops.act(vars(ns), win, nodes, _OPTS.get("mon")))
    if ns.then_tree and not ns.dry_run:
        after = ops.observe(win, vars(ns), _OPTS.get("mon"), UIA())
        print()
        print(to_text(after, show_rect=ns.rect, drop_empty=ns.compact))


def cmd_wait(ns) -> None:
    print(ops.wait(vars(ns), _OPTS.get("mon")))


def cmd_type(ns) -> None:
    target = ops.keyboard_target(vars(ns), _OPTS.get("mon"), _ensure_window_on_screen)
    print(A.type_text(ns.text, target_hwnd=target))


def cmd_key(ns) -> None:
    target = ops.keyboard_target(vars(ns), _OPTS.get("mon"), _ensure_window_on_screen)
    print(A.send_keys(ns.spec, target_hwnd=target))


def cmd_activate(ns) -> None:
    win = match_window(ns.window, ns.pid, ns.hwnd)
    if not win:
        raise SystemExit("没找到窗口")
    if _OPTS.get("mon") is not None:
        win = _ensure_window_on_screen(win)
    print("activated" if A.activate_hwnd(win["hwnd"]) else "failed",
          f"0x{win['hwnd']:08X} {win['title']}")


def cmd_launch(ns) -> None:
    pid = A.launch(ns.target, wait=ns.wait)
    print(f"launched pid={pid}")
    if pid:
        S.mark_owned(pid=pid)  # 自动启动的进程不算「用户窗口」
    if ns.window:
        for _ in range(int(ns.wait * 10) or 1):
            w = match_window(ns.window)
            if w:
                if _OPTS.get("mon") is not None:
                    w = _ensure_window_on_screen(w)
                print(f"window=0x{w['hwnd']:08X} '{w['title']}'")
                return
            time.sleep(0.3)
    elif _OPTS.get("mon") is not None and pid:
        # 没给 -w 也尽量把新进程的窗口收进自动化屏（best effort）
        for _ in range(12):
            w = next((x for x in top_windows(visible_only=False)
                      if x["pid"] == pid and x["title"]), None)
            if w:
                try:
                    w = _ensure_window_on_screen(w)
                    print(f"window=0x{w['hwnd']:08X} '{w['title']}' → 自动化屏")
                except S.GuardBlocked as e:
                    print(f"[ui-agent] {e}", file=sys.stderr)
                return
            time.sleep(0.25)


def cmd_diff(ns) -> None:
    a = json.loads(Path(ns.before).read_text(encoding="utf-8"))
    b = json.loads(Path(ns.after).read_text(encoding="utf-8"))
    print(diff_snap(a, b))


def cmd_watch(ns) -> None:
    """Wake on UIA changes and periodically resync, pinned to the same process."""
    args, mon = vars(ns), _OPTS.get("mon")
    interval = ops.seconds(ns.interval)
    if interval <= 0:
        raise ops.OperationError("interval 必须大于 0")
    win, nodes = ops.inspect_target(args, mon)
    prev = json.loads(to_json(nodes))
    print(f"watch hwnd={win['hwnd']} UIA + {interval:g}s, Ctrl+C 退出", flush=True)
    uia = UIA()
    try:
        with ops.Changes() as events:
            events.bind(win["hwnd"])
            while True:
                control.check()
                events.sleep(interval)
                control.check()
                current = ops.resolve({"hwnd": win["hwnd"]}, unique=True)
                if not current or current["pid"] != win["pid"]:
                    raise ops.OperationError("原窗口已关闭或进程已变化")
                nodes = ops.observe(current, args, mon, uia)
                cur = json.loads(to_json(nodes))
                delta = diff_snap(prev, cur)
                if ns.all or delta != "界面无变化":
                    print(f"\n[{time.strftime('%H:%M:%S')}] {delta}", flush=True)
                prev = cur
    except KeyboardInterrupt:
        print("\nstopped")


# --------------------------------------------------------------------------- #
def _occ_brief(occ) -> str:
    if occ is None:
        return "未评估"
    bits = []
    if occ.fullscreen:
        bits.append(f"全屏窗口×{len(occ.fullscreen)}")
    if occ.media:
        bits.append(f"播放器窗口×{len(occ.media)}")
    if occ.foreground_user:
        bits.append("前台用户窗口")
    if occ.active:
        bits.append("近期用户输入")
    if occ.cursor_on:
        bits.append("光标在此屏")
    state = "占用" if occ.occupied else "空闲"
    idle = occ.input_idle_ms
    idle_s = "无记录" if idle >= 10 ** 6 else f"{idle}ms"
    return f"{state}（{'、'.join(bits) if bits else '无用户活动'}；真实输入空闲 {idle_s}）"


def cmd_screen(ns) -> None:
    """列出显示器 / 查看与修改屏幕隔离与自动切换配置 / 立即把窗口挪到自动化屏。"""
    ms = S.get_monitors()
    cfg = S.load_config()
    if ns.preview_overlay:
        if any((ns.set_spec, ns.off, ns.move_window, ns.background_choice, ns.overlay_stop)):
            raise S.GuardBlocked("预览不能与更改屏幕设置同时执行")
        O.begin("preview")
        O.publish(S.resolve_screen("auto", ms), ttl=5)
        print("任务悬浮窗预览 5 秒（Excel 和屏幕 2 为示例数据）")
        return
    changed = False
    if getattr(ns, "overlay_stop", False):
        O.stop()
        print("已隐藏悬浮窗（守护进程将退出）")
    if getattr(ns, "overlay_choice", None):
        cfg["overlay"] = ns.overlay_choice == "on"
        changed = True
        if not cfg["overlay"]:
            O.stop()
    if getattr(ns, "set_overlay_ttl", None) is not None:
        cfg["overlay_ttl"] = max(1, int(ns.set_overlay_ttl))
        changed = True
    if getattr(ns, "off", False):
        cfg["screen"] = None
        changed = True
    if getattr(ns, "set_spec", None) is not None:
        spec = str(ns.set_spec)
        if not S.is_off(spec):
            S.resolve_screen(spec, ms)  # 校验
        cfg["screen"] = None if S.is_off(spec) else spec
        changed = True
    if getattr(ns, "set_yield_ms", None) is not None:
        cfg["yield_ms"] = max(0, int(ns.set_yield_ms))
        changed = True
    if getattr(ns, "set_yield_wait_ms", None) is not None:
        cfg["yield_wait_ms"] = max(0, int(ns.set_yield_wait_ms))
        changed = True
    if getattr(ns, "auto_move_choice", None):
        cfg["auto_move"] = ns.auto_move_choice == "on"
        changed = True
    if getattr(ns, "strict_choice", None):
        cfg["uia_only"] = ns.strict_choice == "on"
        changed = True
    if getattr(ns, "auto_switch_choice", None):
        cfg["auto_switch"] = ns.auto_switch_choice == "on"
        changed = True
    if getattr(ns, "set_occupy_ms", None) is not None:
        cfg["occupy_idle_ms"] = max(0, int(ns.set_occupy_ms))
        changed = True
    if ns.background_choice:
        cfg["background"] = ns.background_choice == "on"
        changed = True
    if cfg.get("background"):
        if (ns.move_window or ns.off or ns.set_spec not in (None, "secondary")
                or ns.auto_move_choice == "on" or ns.auto_switch_choice == "on"
                or ns.strict_choice == "off"):
            raise S.GuardBlocked("后台模式下禁止搬窗、换屏或启用键鼠")
        S.pin_background(cfg)
    if changed:
        p = S.save_config(cfg)
        if not ns.json:
            print(f"已保存配置: {p}")

    spec = cfg.get("screen")
    off = S.is_off(spec)
    auto_sw = bool(cfg.get("auto_switch", True))
    occupy_ms = int(cfg.get("occupy_idle_ms", 5000) or 0)
    res = None if off else S.resolve_effective_screen(spec, ms, auto_switch=auto_sw,
                                                      occupy_idle_ms=occupy_ms)
    if cfg.get("background") and res and res.effective and res.effective.primary:
        res.effective = None
        res.blocked = True
        res.reason = "未连接副屏，已阻止回退主屏"
    eff = res.effective if res else None

    if ns.json:
        rt = S.load_runtime()
        overlay_state = O.state()
        print(json.dumps({
            "monitors": [m.to_dict() for m in ms],
            "config": cfg,
            "paused": control.paused(),
            "effective_screen": eff.to_dict() if eff else None,
            "resolution": res.to_dict() if res else None,
            "config_path": str(S.config_path()),
            "runtime_path": str(S.runtime_path()),
            "runtime": {
                "last_self_input": rt.get("last_self_input", 0),
                "owned_windows": len(rt.get("owned_windows") or {}),
                "owned_pids": len(rt.get("owned_pids") or {}),
            },
            "guard": A.guard_state(),
            "overlay": {k: overlay_state.get(k) for k in
                        ("enabled", "label", "device", "daemon_pid", "reason", "ttl",
                         "host", "app", "phase", "action", "scale")},
        }, ensure_ascii=False, indent=1))
        return

    print(f"显示器（共 {len(ms)} 块，物理像素坐标）：")
    for m in ms:
        role = "主屏" if m.primary else "副屏"
        print(f"  [{m.index}] {m.device}  {m.width}x{m.height}  {role}  DPI {m.dpi} ({m.dpi / 96:.0%})  "
              f"区域 ({m.rect[0]},{m.rect[1]})-({m.rect[2]},{m.rect[3]})  "
              f"工作区 ({m.work[0]},{m.work[1]})-({m.work[2]},{m.work[3]})")

    print(f"\n当前配置: {S.config_path()}")
    if off or res is None:
        print("  screen = 未启用屏幕隔离（所有屏都可操作，等同旧版）")
        print("  开启：run.py screen --set auto     # auto = 偏好非主屏 + 自动切换（推荐）")
        print("        也可 --set 2 / --set primary / --set secondary / --set off")
        print("  自动切换：run.py screen --auto-switch on|off（默认 on，仅 screen 启用时有效）")
        print(f"  悬浮窗：run.py screen --overlay on|off（默认 on；开启隔离后在该屏显示提示）")
    else:
        pref = res.prefer
        print(f"  偏好屏: {spec} → [{pref.index}] {pref.device} {pref.width}x{pref.height}"
              f"（区域 {pref.rect[0]},{pref.rect[1]} ~ {pref.rect[2]},{pref.rect[3]}，DPI {pref.dpi}）")
        print(f"  自动切换: {'on' if auto_sw else 'off'}（偏好屏被用户占用时自动改用另一块屏；"
              f"用户回到自己那边后自动切回；真实输入阈值 occupy_idle_ms={occupy_ms}）")
        if cfg.get("background"):
            print("  副屏后台模式已开启。禁用模拟键鼠、抢焦点与移窗。")
        if res.blocked:
            print(f"  当前生效: 无，{res.reason}")
        elif res.switched and eff is not None:
            print(f"  当前生效: [{eff.index}] {eff.device} {eff.width}x{eff.height}  ← 已自动切换（避开偏好屏）")
        elif eff is not None:
            print(f"  当前生效: [{eff.index}] {eff.device} {eff.width}x{eff.height}（=偏好屏）")
        print(f"  解析: {res.reason}")
        if res.pref_occ is not None:
            print(f"  偏好屏 [{pref.index}] 状态: {_occ_brief(res.pref_occ)}")
            for w in (res.pref_occ.fullscreen + res.pref_occ.media)[:3]:
                print(f"      - 0x{w['hwnd']:08X} '{w.get('title', '')[:56]}'")
        if res.other_occ is not None and res.other is not None:
            print(f"  另一屏 [{res.other.index}] 状态: {_occ_brief(res.other_occ)}")
        print(f"  auto_move={cfg['auto_move']}  yield_ms={cfg['yield_ms']}  yield_wait_ms={cfg['yield_wait_ms']}  "
              f"restore_focus={cfg['restore_focus']}  restore_cursor={cfg['restore_cursor']}  uia_only={cfg['uia_only']}")
        ov = O.state()
        print(f"  悬浮窗: overlay={cfg.get('overlay', True)}  ttl={cfg.get('overlay_ttl', 120)}s  "
              f"守护进程={'运行中' if O.daemon_alive() else '未运行'}  "
              f"当前显示={ov.get('label') or '无'}（--overlay off 关闭 / --overlay-stop 立即隐藏）")
        print("  隔离状态: 已启用（窗口摆到当前生效屏；坐标点击/键盘输入仅限该屏；"
              "物理键鼠前等用户空闲，事后还原光标和焦点）")

    if getattr(ns, "move_window", None):
        win = match_window(ns.move_window)
        if not win:
            raise SystemExit(f"没找到窗口: {ns.move_window}")
        if res is not None:
            target = eff if eff is not None else res.prefer
        else:
            target = S.resolve_screen("auto", ms)
        moved = S.ensure_window_on_monitor(win["hwnd"], target, auto_move=True)
        S.mark_owned(win)
        r = S.get_window_rect(win["hwnd"])
        print(f"\n窗口 0x{win['hwnd']:08X} '{win.get('title', '')[:48]}' "
              f"{'已移动' if moved else '本来就在'} → 自动化屏 [{target.index}] {target.device}  "
              f"区域 {list(r) if r else None}")
        if off:
            print("  注意: 当前未启用 screen 配置，此命令只搬移一次；要长期生效请先 --set auto")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="uiagent",
        description="把 Windows 界面读成文本树，并按索引/名字操作控件（不用截图）。",
        epilog="全局开关（可放在子命令前或后）：--screen 2|auto|primary|off  --no-switch  --uia-only  "
               "--no-yield  --yield-ms N  --wait-ms N  --occupy-ms N  --no-move  --keep-cursor  "
               "--no-restore-focus  --no-overlay。屏幕隔离/自动切换/悬浮窗设置见 `screen` 子命令。",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    def win_opts(sp):
        sp.add_argument("-w", "--window", help="窗口标题（子串或正则）")
        sp.add_argument("--pid", type=int, help="按进程号选窗口")
        sp.add_argument("--hwnd", type=lambda s: int(s, 0), help="按窗口句柄选，支持 0x 前缀")
        sp.add_argument("--foreground", action="store_true", help="用当前前台窗口")

    def tree_opts(sp):
        win_opts(sp)
        sp.add_argument("--no-restore", action="store_true", help="窗口最小化时不自动还原")
        sp.add_argument("-d", "--depth", type=int, default=12, help="最大深度，默认 12")
        sp.add_argument("-m", "--max", type=int, default=1200, help="最多节点数，默认 1200")
        sp.add_argument("--raw", action="store_true", help="用原始视图（节点多但更全）")
        sp.add_argument("--visible-only", action="store_true", help="只留可见元素")
        sp.add_argument("--rect", action="store_true", help="显示坐标矩形")
        sp.add_argument("--compact", action="store_true", help="去掉无名无值的空壳节点")
        sp.add_argument("--markdown", action="store_true", help="输出缩进列表")
        sp.add_argument("--json", action="store_true", help="输出 JSON")
        sp.add_argument("--save", help="把快照存成 JSON 文件")
        sp.add_argument("--timeout", type=int, default=2000, help="单次 COM 超时 ms")

    sub.add_parser("handoff", help="暂停并交给用户手动处理验证或授权")
    sub.add_parser("pause", help="暂停当前用户所有共用配置的 UI-Agent 任务")
    sub.add_parser("resume", help="确认状态后允许后续操作，不回放旧任务")
    sp = sub.add_parser("windows", help="列出所有顶层窗口")
    sp.add_argument("--all", action="store_true", help="包含不可见窗口")
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--on-screen", action="store_true", help="只显示自动化屏上的窗口")
    sp.set_defaults(func=cmd_windows)

    sp = sub.add_parser("tree", help="打印某个窗口的控件树")
    tree_opts(sp)
    sp.add_argument("--wait-change", type=float, default=0, help="带游标等待变化，最多 15 秒")
    sp.add_argument("--since", help="start 或上次控件树游标，仅支持明确的 hwnd")
    sp.add_argument("--tokens", action="store_true", help="离线统计文本树 Token，输出至 stderr")
    sp.set_defaults(func=cmd_tree)

    sp = sub.add_parser("find", help="在窗口里按名字/角色搜索元素")
    tree_opts(sp)
    sp.add_argument("text", nargs="?", default=None, help="名字里包含的文字")
    sp.add_argument("--auto-id", dest="auto_id")
    sp.add_argument("--role", help="控件类型，如 Button / Edit / MenuItem")
    sp.add_argument("--exact", action="store_true", help="精确匹配名字")
    sp.add_argument("--limit", type=int, default=30)
    sp.set_defaults(func=cmd_find)

    sp = sub.add_parser("act", help="对元素执行动作")
    tree_opts(sp)
    sp.add_argument("--index", type=int, help="tree 输出里的 #编号")
    sp.add_argument("--path", help="子节点路径，如 3/0/2")
    sp.add_argument("--name", help="按名字找（包含即匹配）")
    sp.add_argument("--auto-id", dest="auto_id")
    sp.add_argument("--role")
    sp.add_argument("--exact", action="store_true")
    sp.add_argument("-a", "--action", default="click",
                    choices=["click", "focus", "toggle", "expand", "collapse",
                             "setvalue", "info"])
    sp.add_argument("--text", help="setvalue 时要写入的内容")
    sp.add_argument("--delay", type=float, default=0.25, help="动作后等待秒数")
    sp.add_argument("--remember", action="store_true", help="配合 --hwnd 和 --dry-run 生成控件指纹")
    sp.add_argument("--fingerprint", help="在同一窗口的最新控件树内重新定位")
    sp.add_argument("--then-tree", action="store_true", help="动作后重新打印整棵树")
    sp.add_argument("--unique", action="store_true", help="仅对唯一窗口和唯一控件执行")
    sp.add_argument("--dry-run", action="store_true", help="只读预演，不移窗或执行动作")
    sp.add_argument("--expect", help="动作后等待同窗口新出现的可见控件全名")
    sp.add_argument("--expect-timeout", type=float, default=10, help="验证等待秒数")
    sp.set_defaults(func=cmd_act)

    sp = sub.add_parser("wait", help="只读等待窗口或 UIA 控件")
    win_opts(sp)
    sp.add_argument("--name")
    sp.add_argument("--role")
    sp.add_argument("--auto-id")
    sp.add_argument("--exact", action="store_true")
    sp.add_argument("--visible", action="store_true")
    sp.add_argument("--disappear", action="store_true")
    sp.add_argument("--timeout", type=float, dest="wait_timeout", default=10, help="等待秒数")
    sp.add_argument("--raw", action="store_true")
    sp.add_argument("-d", "--depth", type=int, default=12)
    sp.add_argument("-m", "--max", type=int, default=1200)
    sp.set_defaults(func=cmd_wait)

    sp = sub.add_parser("type", help="向当前焦点输入一段文字")
    win_opts(sp)
    sp.add_argument("text")
    sp.set_defaults(func=cmd_type)

    sp = sub.add_parser("key", help="发送按键，如 '^s'(Ctrl+S)、'{ENTER}'、'%%{F4}'(Alt+F4)")
    win_opts(sp)
    sp.add_argument("spec")
    sp.set_defaults(func=cmd_key)

    sp = sub.add_parser("activate", help="把窗口切到前台")
    win_opts(sp)
    sp.set_defaults(func=cmd_activate)

    sp = sub.add_parser("launch", help="启动程序，可选等窗口出现")
    sp.add_argument("target")
    sp.add_argument("-w", "--window", help="等待出现这个标题的窗口")
    sp.add_argument("--wait", type=float, default=1.5)
    sp.set_defaults(func=cmd_launch)

    sp = sub.add_parser("diff", help="比较两个快照 JSON，只打印变化")
    sp.add_argument("before")
    sp.add_argument("after")
    sp.set_defaults(func=cmd_diff)

    sp = sub.add_parser("watch", help="订阅 UIA 事件，定时复查，界面变化时打印增量")
    tree_opts(sp)
    sp.add_argument("--interval", type=float, default=1.0)
    sp.add_argument("--all", action="store_true", help="连没变化的轮次也打印")
    sp.set_defaults(func=cmd_watch)

    sp = sub.add_parser("screen", help="查看显示器 / 设置自动化专用屏（屏幕隔离）")
    sp.add_argument("--preview-overlay", action="store_true", help="仅预览悬浮窗 5 秒，不操作任何控件")
    sp.add_argument("--background", dest="background_choice", choices=["on", "off"],
                    help="副屏后台模式，禁止抢焦点、移窗与模拟输入")
    sp.add_argument("--set", dest="set_spec", metavar="SPEC",
                    help="默认自动化屏：auto（非主屏）/ primary / secondary / 1 / 2 / off")
    sp.add_argument("--off", action="store_true", help="关闭屏幕隔离")
    sp.add_argument("--set-yield-ms", dest="set_yield_ms", type=int,
                    help="用户最近 N ms 内有输入就让路（默认 350；0=不让路）")
    sp.add_argument("--set-wait-ms", dest="set_yield_wait_ms", type=int,
                    help="让路最多等多少毫秒，超时退出码 3（默认 1200）")
    sp.add_argument("--auto-move", dest="auto_move_choice", choices=["on", "off"],
                    help="目标窗口不在自动化屏时是否自动搬过去（默认 on）")
    sp.add_argument("--auto-switch", dest="auto_switch_choice", choices=["on", "off"],
                    help="自动切换（默认 on）：偏好屏被用户占用时自动改用另一块屏，空闲后自动切回")
    sp.add_argument("--set-occupy-ms", dest="set_occupy_ms", type=int,
                    help="真实用户输入在这个毫秒内算「正在使用该屏」（默认 5000）")
    sp.add_argument("--strict", dest="strict_choice", choices=["on", "off"],
                    help="严格模式：禁用一切鼠标/键盘注入，只走 UIA pattern")
    sp.add_argument("--overlay", dest="overlay_choice", choices=["on", "off"],
                    help="悬浮窗提示（默认 on）：在自动化生效屏显示「ui-agent 正在此屏操作」")
    sp.add_argument("--set-overlay-ttl", dest="set_overlay_ttl", type=int,
                    help="悬浮窗状态多久没更新就隐藏（秒，默认 120）")
    sp.add_argument("--overlay-stop", action="store_true",
                    help="立即隐藏悬浮窗并让守护进程退出")
    sp.add_argument("--move-window", metavar="TITLE", help="立即把匹配标题的窗口搬到自动化屏")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_screen)

    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    S.set_dpi_awareness()  # 必须在任何 UIA / 坐标 API 之前
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw in (["--version"], ["-V"]):
        from . import __version__
        print(f"ui-agent {__version__}")
        return 0
    try:
        gopts, rest = _extract_global_flags(raw)
    except ValueError as e:
        print(f"[ui-agent] {e}", file=sys.stderr)
        return 2
    ns = build_parser().parse_args(rest)
    safety.begin()
    if ns.cmd in ("pause", "resume", "handoff"):
        if ns.cmd == "handoff":
            print(safety.handoff())
        elif ns.cmd == "pause":
            control.pause()
            print("UI-Agent 已暂停。已发送的动作无法撤回。")
        else:
            control.resume()
            print("已允许后续操作。不会重放之前的任务。")
        safety.record("cli", ns.cmd, "handoff" if ns.cmd == "handoff" else "ok")
        return 0
    t0 = time.perf_counter()
    preview = ns.cmd == "wait" or getattr(ns, "dry_run", False)
    mutable = (ns.cmd in ("act", "key", "type", "activate", "launch") and not preview
               or bool(getattr(ns, "move_window", None)))
    O.begin(ns.cmd)
    completed = False
    status = "error"
    busy = False
    try:
        with control.exclusive(mutable):
            if ns.cmd != "screen":
                if not preview and ns.cmd not in ("windows", "diff"):
                    control.check()
                gopts["observe_only"] = preview
                _configure_guard(gopts)
            ns.func(ns)
            completed = True
            status = "preview" if getattr(ns, "dry_run", False) else "ok"
            if ns.cmd in ("key", "type"):
                safety.dispatched("typed")
    except control.Paused as e:
        status = "handoff" if "[HANDOFF_REQUIRED]" in str(e) else "blocked"
        print(f"[ui-agent] {e}", file=sys.stderr)
        return 3
    except (A.InputIncomplete, ops.OperationError, ValueError, TimeoutError) as e:
        print(f"[ui-agent] {e}", file=sys.stderr)
        return 1
    except S.GuardBlocked as e:
        busy = isinstance(e, ops.UserBusy)
        status = "blocked"
        # 3 = 本次让路/被围栏拦截，未执行；调用方可以稍后重试
        print(f"[ui-agent] 已让路（未执行）: {e}", file=sys.stderr)
        return 3
    finally:
        safety.record("cli", ns.cmd, status, getattr(ns, "action", None))
        if not getattr(ns, "preview_overlay", False):
            O.finish(completed, "busy" if busy else status)
    if getattr(ns, "verbose", False):
        print(f"\n耗时 {(time.perf_counter() - t0) * 1000:.0f}ms", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
