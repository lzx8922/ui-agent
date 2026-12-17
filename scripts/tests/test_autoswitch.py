# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""自动切换（auto_switch）逻辑自测：纯函数 + 合成显示器/窗口数据，不碰真实桌面。

单屏、无桌面会话的 CI（例如 GitHub Actions windows-latest）也能跑：
    python scripts/tests/test_autoswitch.py
"""
from __future__ import annotations

import contextlib
import os
import sys
import tempfile
import time
from pathlib import Path

# Windows 控制台 / CI（cp1252、cp936）直接打印中文会 UnicodeEncodeError → 统一改成 UTF-8
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 配置文件与 runtime.json 都写到临时目录，避免碰用户真实配置
_TMP = Path(tempfile.mkdtemp(prefix="uiagent_test_"))
os.environ["UIAGENT_CONFIG"] = str(_TMP / "config.json")

from uiagent import screen as S  # noqa: E402

S.set_dpi_awareness()
OK = 0
FAIL = 0

# 合成双屏（仅测试用的虚构数据，与运行机器的真实显示器无关；
# 生产代码不读取这里的任何尺寸，真实屏幕由 EnumDisplayMonitors 动态枚举）：
# 主屏 1920x1080@125%（下方），副屏 2560x1440@150%（上方，左上角为负坐标）
MS = [
    S.Monitor(index=1, number=1, device=r"\\.\DISPLAY1", rect=(0, 0, 1920, 1080),
              work=(0, 0, 1920, 1020), primary=True, dpi=120, hmon=1),
    S.Monitor(index=2, number=2, device=r"\\.\DISPLAY2", rect=(-200, -1440, 2360, 0),
              work=(-200, -1440, 2360, -80), primary=False, dpi=144, hmon=2),
]


def check(name: str, cond: bool, detail: str = "") -> None:
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  [PASS] {name}")
    else:
        FAIL += 1
        print(f"  [FAIL] {name} {detail}")


@contextlib.contextmanager
def no_prune():
    """合成 hwnd/pid 不是真实系统对象；登记表检查时关掉 IsWindow/进程存活清理。"""
    orig = S._prune_owned
    S._prune_owned = lambda rt, now=None: None
    try:
        yield
    finally:
        S._prune_owned = orig


def main() -> int:
    pref = S.resolve_screen("auto", MS)
    other = S.pick_other_monitor(pref, MS)
    check("auto 偏好非主屏", not pref.primary and pref.index == 2)
    check("另一屏 = 主屏", other is not None and other.primary and other.index == 1)

    pr, orr = pref.rect, other.rect
    center_pref = ((pr[0] + pr[2]) // 2, (pr[1] + pr[3]) // 2)
    center_other = ((orr[0] + orr[2]) // 2, (orr[1] + orr[3]) // 2)

    # 偏好屏上一个普通用户窗口（非全屏，占 60% 面积）
    w_win = pref.width * 3 // 5
    h_win = pref.height * 3 // 5
    w_normal = {"hwnd": 0xA001, "title": "电影 - 浏览器", "class": "Chrome_WidgetWin_1",
                "pid": 9001,
                "rect": (pr[0] + 100, pr[1] + 100, pr[0] + 100 + w_win, pr[1] + 100 + h_win)}
    w_fs = {"hwnd": 0xA002, "title": "全屏视频", "class": "Chrome_WidgetWin_1", "pid": 9002,
            "rect": tuple(pr)}
    w_fs_other = {"hwnd": 0xB002, "title": "全屏播放器", "class": "PotPlayer", "pid": 9003,
                  "rect": tuple(orr)}
    FG_OTHER = 0xB001  # 用户前台窗口在另一屏（不在 wins 里）
    EMPTY_RT = {"last_self_input": 0.0, "owned_windows": {}, "owned_pids": {}}

    def run(wins, fg, cursor, idle, auto_switch=True, rt=None):
        return S.resolve_effective_screen("auto", MS, auto_switch=auto_switch,
                                          occupy_idle_ms=5000, wins=wins,
                                          rt=rt or EMPTY_RT, fg=fg, cursor=cursor, idle=idle)

    # 1) 偏好屏空闲 → 用偏好屏
    r = run([w_normal], FG_OTHER, center_other, 60000)
    check("1 空闲时用偏好屏", (not r.switched) and r.effective and r.effective.index == pref.index, r.reason)

    # 2) 用户正在偏好屏上操作（前台窗口 + 光标 + 近期输入）→ 自动切到另一屏
    r = run([w_normal], 0xA001, center_pref, 1000)
    check("2 用户在用偏好屏 → 切到另一屏",
          r.switched and r.effective and r.effective.index == other.index, r.reason)
    check("2 识别 reasons", set(r.pref_occ.reasons) >= {"foreground", "active"},
          str(r.pref_occ.reasons))

    # 3) 用户只是把窗口/焦点留在偏好屏（长时间无输入）→ 仍视为占用
    r = run([w_normal], 0xA001, center_other, 60000)
    check("3 前台窗口在偏好屏 → 切到另一屏",
          r.switched and r.effective and r.effective.index == other.index, r.reason)

    # 3b) 光标只是扫过偏好屏（前台仍在另一屏）→ 不算占用，不来回跳屏
    r = run([], FG_OTHER, center_pref, 1000)
    check("3b 光标扫过不算占用（不跳屏）",
          (not r.switched) and r.effective and r.effective.index == pref.index, r.reason)

    # 4) 偏好屏全屏（看电影）→ 切到另一屏
    r = run([w_fs], FG_OTHER, center_other, 60000)
    check("4 偏好屏全屏 → 切到另一屏",
          r.switched and r.effective and r.effective.index == other.index
          and "fullscreen" in r.pref_occ.reasons, r.reason)

    # 5) 偏好屏全屏 + 用户在另一屏打字（近期输入 + 光标）→ 两块都忙 → blocked
    r = run([w_fs], FG_OTHER, center_other, 1000)
    check("5 两块屏都忙 → blocked", r.blocked and r.effective is None, r.reason)
    r2 = run([w_fs, w_fs_other], FG_OTHER, center_other, 60000)
    check("5b 另一屏全屏也算忙 → blocked", r2.blocked and r2.effective is None, r2.reason)

    # 6) 窗口已登记为自动化窗口（owned）→ 不算用户占用
    owned = {"last_self_input": 0.0,
             "owned_windows": {str(0xA001): {"pid": 9001, "title": "x", "ts": time.time()}},
             "owned_pids": {}}
    with no_prune():
        r = run([w_normal], 0xA001, center_other, 60000, rt=owned)
    check("6 自动化自己的窗口不算占用",
          (not r.switched) and r.effective and r.effective.index == pref.index, r.reason)

    # 7) 视频播放器普通窗口（非全屏，长时间无输入）→ 视为占用
    orig_proc = S._proc_name
    try:
        S._proc_name = lambda pid: "potplayer.exe" if pid == 9001 else ""
        r = run([w_normal], FG_OTHER, center_other, 60000)
        check("7 视频播放器窗口 → 切到另一屏",
              r.switched and "media" in r.pref_occ.reasons, r.reason)
    finally:
        S._proc_name = orig_proc

    # 8) auto_switch 关闭 → 永远固定偏好屏
    r = run([w_fs], 0xA002, center_pref, 100)
    check("8a 开启时 blocked/切换", r.blocked or r.switched, r.reason)
    r = run([w_fs], 0xA002, center_pref, 100, auto_switch=False)
    check("8b auto_switch=off 固定偏好屏",
          (not r.switched) and (not r.blocked) and r.effective and r.effective.index == pref.index, r.reason)

    # 9) 全屏面积判定：全屏=1.0，最大化（工作区）=0.944/0.955 不算全屏
    check("9 全屏覆盖率=1", abs(S.monitor_coverage(pref, pr) - 1.0) < 1e-6)
    maxi = (pr[0], pr[1], pr[2], pr[3] - 72)
    check("9b 最大化窗口不算全屏", S.monitor_coverage(pref, maxi) < 0.97,
          str(S.monitor_coverage(pref, maxi)))

    # 10) runtime：mark_owned / mark_self_input 持久化到临时目录
    me = os.getpid()
    with no_prune():
        S.mark_owned(hwnd=0xA001, pid=me, title="demo")
    S.mark_self_input(now := time.time())
    rt = S.load_runtime()
    check("10 owned 持久化", str(0xA001) in rt["owned_windows"] and str(me) in rt["owned_pids"],
          str(rt))
    check("10b last_self_input 持久化", abs(rt["last_self_input"] - now) < 0.01)
    check("10c runtime 在临时目录", str(S.runtime_path()).startswith(str(_TMP)),
          str(S.runtime_path()))

    # 11) is_owned：登记过的窗口/进程算自动化自己的，未登记的不算
    rt_owned = {"last_self_input": 0.0,
                "owned_windows": {str(0xA001): {"pid": 9001, "title": "x", "ts": time.time()}},
                "owned_pids": {"9001": {"ts": time.time()}}}
    with no_prune():
        check("11a owned 窗口", S.is_owned(0xA001, rt=rt_owned))
        check("11b owned 进程", S.is_owned(0, 9001, rt=rt_owned))
        check("11c 未登记窗口不算 owned", not S.is_owned(0xC001, 7777, rt=EMPTY_RT))
    check("11d 空参数", not S.is_owned(0, 0, rt=rt_owned))

    print(f"\n结果: {OK} 通过, {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
