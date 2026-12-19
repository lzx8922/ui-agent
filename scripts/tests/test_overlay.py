# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""悬浮窗（overlay）状态逻辑自测：合成显示器数据 + 临时配置，不弹真实窗口、不碰用户配置。

CI（GitHub Actions windows-latest，单屏无桌面）也能跑：
    python scripts/tests/test_overlay.py
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="uiagent_ov_test_"))
os.environ["UIAGENT_CONFIG"] = str(_TMP / "config.json")
# 让 publish 跳过真实 daemon 拉起（守护进程自己才干活），只测状态文件逻辑
os.environ["UIAGENT_OVERLAY_DAEMON"] = "1"

from uiagent import overlay as O  # noqa: E402
from uiagent import screen as S  # noqa: E402

OK = 0
FAIL = 0


def check(name: str, cond: bool) -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name}")


# 合成副屏
M2 = S.Monitor(index=2, number=2, device=r"\\.\DISPLAY2",
               rect=(-302, -1600, 2258, 0), work=(-302, -1600, 2258, -72),
               primary=False, dpi=144, hmon=2)

print("悬浮窗 overlay 自测：")

# 1. 初始状态为空
check("1 初始状态为空", O.state() == {})

# 2. publish 生效屏 → 写入正确字段
st = O.publish(M2, enabled=True, reason="自动切换：偏好屏被占用", ttl=60)
check("2a publish enabled", st["enabled"] is True)
check("2b 屏号/设备正确", st["label"] == "屏2" and st["device"] == r"\\.\DISPLAY2")
check("2c work 区写入", st["work"] == list(M2.work))
check("2d reason 写入", "偏好屏被占用" in st["reason"])
check("2e ttl 写入", st["ttl"] == 60.0)
check("2f quit 为 False", st["quit"] is False)

# 3. 状态文件可读回
r = O.state()
check("3 状态文件可读回", r.get("label") == "屏2" and r.get("enabled") is True)

# 4. publish(None, enabled=False) 隐藏
O.publish(None, enabled=False, ttl=60)
r = O.state()
check("4a 隐藏后 enabled False", r.get("enabled") is False)
check("4b 隐藏后屏号为空", r.get("label") == "")

# 5. reason 截断到 120 字符
long_reason = "x" * 300
st = O.publish(M2, enabled=True, reason=long_reason)
check("5 reason 截断 120", len(st["reason"]) == 120)

# 6. daemon_alive 在无 daemon 时为 False（不拉起，因为 UIAGENT_OVERLAY_DAEMON=1）
check("6 daemon_alive 未拉起时为 False", O.daemon_alive() is False)

# 7. stop 设置隐藏 + 退出标志
O.stop()
r = O.state()
check("7a stop 后 enabled False", r.get("enabled") is False)
check("7b stop 后 quit True", r.get("quit") is True)

# 8. publish 会清掉 quit 标志（重新启用）
st = O.publish(M2, enabled=True)
check("8 publish 清除 quit", st["quit"] is False)

print(f"\n结果: {OK} 通过, {FAIL} 失败")
raise SystemExit(1 if FAIL else 0)
