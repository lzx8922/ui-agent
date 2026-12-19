#!/usr/bin/env python
# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""ui-agent skill 统一入口。

不需要安装包、不需要 cd，任意工作目录都能调用：

    python <SKILL>/scripts/run.py windows
    python <SKILL>/scripts/run.py tree -w "记事本" -d 4 --compact
    python <SKILL>/scripts/run.py mcp          # 以 stdio MCP 服务器方式启动
"""
from __future__ import annotations

import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _die(msg: str, code: int = 2) -> int:
    print(msg, file=sys.stderr)
    return code


def main() -> int:
    if sys.version_info < (3, 9):
        return _die(f"[ui-agent] 需要 Python 3.9+，当前 {sys.version.split()[0]}")

    sys.path.insert(0, HERE)

    try:
        from uiagent import screen as _screen
        _screen.set_dpi_awareness()  # 必须在任何 UIA / 坐标读取之前
    except Exception:
        pass

    try:
        import comtypes  # noqa: F401
    except ImportError:
        return _die(
            "[ui-agent] 缺少依赖 comtypes，UIA 无法工作。修复：\n"
            f'  "{sys.executable}" -m pip install comtypes\n'
            "或跑 scripts/bootstrap.ps1 自动处理。"
        )

    argv = sys.argv[1:]

    if argv and argv[0] in ("mcp", "--mcp", "serve"):
        sys.argv = [os.path.join(HERE, "mcp_server.py")] + argv[1:]
        runpy.run_path(os.path.join(HERE, "mcp_server.py"), run_name="__main__")
        return 0

    if not argv or argv[0] in ("-h", "--help", "help"):
        pass  # 交给 argparse 打帮助

    from uiagent.cli import main as cli_main

    try:
        return cli_main(argv)
    except SystemExit as e:
        code = e.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    except KeyboardInterrupt:
        print("\n[ui-agent] interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
