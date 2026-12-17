# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""端到端自测：起一个原生 Win32 演示窗口，然后用本工具读它、点它、验证结果。

跑法（在 ui-agent 目录里）：
    python tests/selftest.py

屏幕上会闪一个 'UIAgent Demo' 小窗口，测完自动关掉。
验证链路：读树 -> 定位控件 -> SetValue -> Toggle -> Invoke -> 读回结果。
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from uiagent import actions as A            # noqa: E402
from uiagent.render import to_text           # noqa: E402
from uiagent.uia import UIA, match_window    # noqa: E402

TITLE = "UIAgent Demo"
ok = 0
fail = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global ok, fail
    if cond:
        ok += 1
        print(f"  [PASS] {name}")
    else:
        fail += 1
        print(f"  [FAIL] {name} {detail}")


def main() -> int:
    demo = ROOT / "tests" / "demo_form.py"
    proc = subprocess.Popen([sys.executable, str(demo)])

    win = None
    for _ in range(40):
        win = match_window(TITLE)
        if win:
            break
        time.sleep(0.25)
    if not win:
        proc.kill()
        print("演示窗口没起来")
        return 2

    print(f"演示窗口: 0x{win['hwnd']:08X} pid={win['pid']}")
    uia = UIA()
    try:
        el = uia.element_from_hwnd(win["hwnd"])
        nodes = uia.walk(el, max_depth=10, max_nodes=400)
        print(f"读到 {len(nodes)} 个节点，耗时 {uia.last_walk_ms:.0f}ms")
        print(to_text(nodes))
        print()

        edits = [n for n in nodes if n.role == "Edit"]
        btns = [n for n in nodes if n.role == "Button" and "Submit" in n.name]
        chks = [n for n in nodes if n.role == "CheckBox"]

        check("按角色找到 Edit", bool(edits))
        check("按名字找到 Submit 按钮", bool(btns))
        check("按角色找到 CheckBox", bool(chks))

        if edits and btns and chks:
            e, b, c = edits[0], btns[0], chks[0]
            check("Edit 里能读到初始文本（Name/Value）",
                  "hello" in (e.value + e.name).lower(), f"value={e.value!r} name={e.name!r}")

            # 1) 写入中文（UIA ValuePattern）
            A.set_value(e.el, "机器人视觉 2026")
            time.sleep(0.2)
            nodes1 = uia.walk(el, max_depth=10, max_nodes=400)
            e1 = [n for n in nodes1 if n.role == "Edit"][0]
            check("SetValue 写入中文成功", "机器人视觉" in (e1.value or ""),
                  f"实际={e1.value!r}")

            # 2) 勾选复选框（TogglePattern）
            A.toggle(c.el)
            time.sleep(0.2)
            nodes1 = uia.walk(el, max_depth=10, max_nodes=400)
            c1 = [n for n in nodes1 if n.role == "CheckBox"][0]
            check("Toggle 把复选框勾上了", "checked" in c1.states, f"states={c1.states}")

            # 3) 点按钮（InvokePattern，不模拟鼠标）
            nodes1 = uia.walk(el, max_depth=10, max_nodes=400)
            b1 = [n for n in nodes1 if n.role == "Button" and "Submit" in n.name][0]
            how = A.invoke(b1.el)
            time.sleep(0.4)
            check("按钮走的是 InvokePattern 而不是鼠标", how == "invoked", f"实际={how}")

            # 4) 读回标签文字
            nodes2 = uia.walk(el, max_depth=10, max_nodes=400)
            txt = " ".join(n.name for n in nodes2 if n.role == "Text")
            print(f"  标签现在是: {txt!r}")
            check("回调把结果写回了标签",
                  "机器人视觉 2026" in txt and txt.strip().startswith("Hello"),
                  f"实际={txt!r}")
            check("复选框分支也生效（结尾有 !）", txt.strip().endswith("!"), f"实际={txt!r}")
    finally:
        ctypes.windll.user32.PostMessageW(win["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()

    print(f"\n{ok} 项通过，{fail} 项失败")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
