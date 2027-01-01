# Copyright (c) 2027 lzx8922
# SPDX-License-Identifier: MIT
"""Compare in-process SAFE tree calls on a non-activating Win32 fixture."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, os.environ.get("BENCH_SCRIPTS", str(HERE.parent)))


def run(mode, enc):
    import mcp_server as m
    from uiagent import actions, operations as ops, events
    from uiagent.uia import top_windows

    actions.configure_guard(None, uia_only=True)
    m.SAFE = True
    m._MON = None
    proc = subprocess.Popen([sys.executable, str(HERE/"benchmark_delta.py"), "40"],
                            creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        for _ in range(100):
            win = next((w for w in top_windows() if w["pid"] == proc.pid
                        and w["class"] == "UIAgentBenchmark"), None)
            if win:
                break
            time.sleep(.05)
        assert win
        h = win["hwnd"]
        args = dict(hwnd=h, compact=True, since="start")
        base = m.t_tree(args)
        assert "Item 040" in base and "nodes=41" in base
        args["since"] = base.split()[1]
        if mode == "watch":
            args["wait_change"] = 2
        print("version mode trial calls walks wakes tokens elapsed_ms detection_ms result")
        wakeups = []
        initialize = events.Changes.__init__

        def track(self):
            initialize(self)
            wait = self.dirty.wait

            def counted_wait(timeout=None):
                ready = wait(timeout)
                if ready:
                    wakeups.append(1)
                return ready

            self.dirty.wait = counted_wait

        for trial, delay in enumerate([0, 1.12, 1.46, 0, 1.25, 1.74]):
            wakeups.clear()
            changed = []

            def change():
                assert ops.resolve({"hwnd": h}, unique=True)["pid"] == proc.pid
                changed.append(time.perf_counter())
                ctypes.windll.user32.SendMessageW(h, 0x8001, trial, 0)

            calls = tokens = 0
            with patch.object(ops, "observe", wraps=ops.observe) as walks, \
                    patch.object(events.Changes, "__init__", track):
                start = time.perf_counter()
                if delay:
                    timer = threading.Timer(delay, change)
                    timer.start()
                while True:
                    out = m.t_tree(args)
                    finish = time.perf_counter()
                    calls += 1
                    tokens += sum(len(enc.encode_ordinary(s)) for s in
                                  (out, json.dumps(dict(args, hwnd=123456), separators=(",", ":"))))
                    kind, args["since"] = out.split()[:2]
                    left = 2 - (finish - start)
                    if mode == "watch" or kind != "SAME" or left <= 0:
                        break
                    time.sleep(min(.2, left))
                if delay:
                    timer.join()
                    assert f"step {trial}" in out, out[:100]
                else:
                    assert kind == "SAME"
                print(m.SERVER["version"], mode, trial, calls, walks.call_count, len(wakeups),
                      tokens, round(1000*(finish-start), 1),
                      round(1000*(finish-changed[0]), 1) if delay else "-", kind, flush=True)
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait()


if __name__ == "__main__":
    import tiktoken
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp)/"config.json"
        config.write_text('{"screen":"off","overlay":false}', encoding="utf8")
        os.environ["UIAGENT_CONFIG"] = str(config)
        run(sys.argv[1], tiktoken.get_encoding("o200k_base"))
