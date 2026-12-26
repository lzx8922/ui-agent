# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""Opt-in Windows UIA output benchmark. Creates only its own no-activate test window."""
import ctypes as c
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[1]))
from uiagent import screen as S, operations as ops, delta
from uiagent.uia import UIA, top_windows

S.set_dpi_awareness()


def form(n):
    import demo_form as demo
    u = demo.user32
    fields = []

    @demo.WNDPROC
    def proc(hwnd, msg, wp, lp):
        if msg == demo.WM_CREATE:
            for i in range(n):
                h = demo._create(hwnd, "STATIC", f"Item {i+1:03} ready",
                                 demo.WS_CHILD | demo.WS_VISIBLE,
                                 8+145*(i//20), 8+24*(i%20), 142, 22, 100+i)
                fields.append(h)
            return 0
        if msg == 0x8001:
            for i, h in enumerate(fields):
                if i == 0 or lp:
                    u.SetWindowTextW(h, f"Item {i+1:03} step {wp}")
            return 0
        if msg == demo.WM_CLOSE:
            u.DestroyWindow(hwnd)
            return 0
        if msg == demo.WM_DESTROY:
            u.PostQuitMessage(0)
            return 0
        return u.DefWindowProcW(hwnd, msg, wp, lp)

    hinst = demo.kernel32.GetModuleHandleW(None)
    cls = "UIAgentBenchmark"
    wc = demo.WNDCLASSEXW(c.sizeof(demo.WNDCLASSEXW), 0, proc, 0, 0, hinst,
                          None, None, c.c_void_p(6), None, cls, None)
    assert u.RegisterClassExW(c.byref(wc))
    m = next((m for m in S.get_monitors() if not m.primary), S.get_monitors()[0])
    x, y = m.work[:2]
    hwnd = u.CreateWindowExW(0x08000080, cls, "UI-Agent Benchmark", demo.WS_OVERLAPPEDWINDOW,
                              x+25, y+25, 40+145*((n+19)//20), 65+24*min(n, 20),
                              None, None, hinst, None)
    assert hwnd
    u.ShowWindow(hwnd, 4)
    msg = demo.wt.MSG()
    while u.GetMessageW(c.byref(msg), None, 0, 0) > 0:
        u.TranslateMessage(c.byref(msg))
        u.DispatchMessageW(c.byref(msg))


def measure(n, enc):
    import mcp_server as mcp
    from uiagent import actions
    actions.configure_guard(None, uia_only=True)
    proc = subprocess.Popen([sys.executable, str(HERE), str(n)], creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(100):
            win = next((w for w in top_windows() if w["pid"] == proc.pid
                        and w["class"] == "UIAgentBenchmark"), None)
            if win:
                break
            time.sleep(.05)
        assert win
        hwnd = win["hwnd"]
        uia = UIA()
        cursor = "start"
        totals = [0, 0, 0]
        print(f"fields={n} step mode nodes full output extra_args")
        for step in range(12):
            if step in (1, 3, 4, 6, 8, 9, 11):
                assert ops.resolve({"hwnd": hwnd}, unique=True)["pid"] == proc.pid
                c.windll.user32.SendMessageW(hwnd, 0x8001, step, int(step == 9))
            if step == 10:
                cursor = "0"*20  # simulate eviction / missing baseline
            args = {"hwnd": hwnd, "compact": True, "since": cursor}
            nodes = ops.observe(win, args, None, uia)
            assert len(nodes) >= n and not any(x.truncated for x in nodes)
            full, out = delta.render(win, nodes, args, mcp._header(win, nodes), compact=True)
            mode, cursor = out.split()[:2]
            if step in (0, 10):
                assert mode == "FULL"
            elif step in (2, 5, 7):
                assert mode == "SAME"
            else:
                assert f"step {step}" in out
            def size(s):
                return len(enc.encode_ordinary(s))
            def cost(a):
                return size(json.dumps(a, separators=(",", ":")))
            row = [size(full), size(out), cost(args)-cost(dict(hwnd=hwnd, compact=True))]
            print(n, step, mode, len(nodes), *row, flush=True)
            totals = [a+b for a, b in zip(totals, row)]
        a, b, extra = totals
        print("TOTAL", n, a, b, extra, round(100*(1-b/a), 2),
              round(100*(1-(b+extra)/a), 2), flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


if __name__ == "__main__":
    if len(sys.argv) == 2:
        form(int(sys.argv[1]))
    else:
        import tiktoken
        enc = tiktoken.get_encoding("o200k_base")
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["UIAGENT_CONFIG"] = str(Path(tmp)/"config.json")
            for count in (4, 40, 120):
                measure(count, enc)
