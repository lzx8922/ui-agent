# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
"""uiagent —— 把 Windows 界面读成文本树，给智能体当眼睛用。

不用截图、不用 OCR：走系统自带的 UI Automation（无障碍 API），
拿到的控件名、类型、状态、坐标都是精确值。
"""
from .uia import UIA, Node, match_window, top_windows  # noqa: F401
from .render import to_text, to_json, to_markdown, diff  # noqa: F401
from . import actions  # noqa: F401

__version__ = "1.2.0"
__all__ = ["UIA", "Node", "match_window", "top_windows",
           "to_text", "to_json", "to_markdown", "diff", "actions"]
