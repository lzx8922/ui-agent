# Contributing

感谢愿意改进 `ui-agent`！提 issue 或 PR 前请先看下面几条。

## 开发环境

- Windows 10 1703+ / Windows 11
- Python 3.9+
- `python -m pip install -r requirements.txt`

```powershell
python scripts\tests\test_autoswitch.py   # 逻辑自测，单屏/CI 可跑
python scripts\tests\selftest.py          # 端到端自测（会弹出演示窗口）
```

## 报告 Bug

请附：

- Windows 版本、是否有混合 DPI / 多屏
- Python 版本、`comtypes` 版本
- 完整命令、期望行为、实际行为
- `python scripts\run.py --version` 输出
- 相关 stderr（退出码 3 表示围栏让路，不是崩溃，也请贴出 stderr 原因）

## 提交 PR

- 保持依赖最小：仅 Python 标准库 + `comtypes`，不要引入网络请求或遥测。
- 新功能配自测；涉及占用判定/自动切换的逻辑请补齐 `scripts/tests/test_autoswitch.py` 的合成场景。
- 修改后在 Windows 上实际跑一次 `scripts\tests\selftest.py`，并确认 `test_autoswitch.py` 全过。
- 代码/文档里不要写入个人路径、用户名、真实内网地址；示例用 `<SKILL_DIR>` 或 `C:/Users/you/...`。
- 输出保持 UTF-8 纯文本；PowerShell 脚本使用纯 ASCII（兼容 Windows PowerShell 5.1 无 BOM 的编码行为）。
- 遵循现有代码风格（`from __future__ import annotations`、显式声明 ctypes `argtypes/restype`、无新增第三方依赖）。
- 文档同步：行为/参数变更时更新 `SKILL.md`、`references/commands.md`、`references/pitfalls.md` 与 `README.md` / `README_EN.md`。

## 提交信息

用简短祈使句说明做了什么，例如：`feat(screen): auto-switch away from occupied preferred monitor`。
