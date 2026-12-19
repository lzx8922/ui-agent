# NOTICE / 版权与引用声明

**ui-agent** — Windows UI Automation as text for AI agents
Copyright © 2026 **lzx8922** (https://github.com/lzx8922)

## 许可证

本项目以 **MIT License** 开源，全文见 [`LICENSE`](LICENSE)。
你可以自由使用、修改、分发（包括商业用途），但**必须保留原始版权声明与许可证文本**。

## 禁止抄袭 / Anti-plagiarism

- 不得删除、隐藏或改写本项目的署名、版权与许可证信息后，把本项目的代码、文档或核心设计
  整体或改头换面后声称为自己的原创作品，用于论文发表、竞赛、项目申报、软件著作权登记或其他成果。
- 本项目的核心设计包括但不限于：把 Windows UI Automation 控件树读成紧凑文本并按名称/角色/自动化 ID 稳定定位、
  UIA pattern 优先的零打扰操作、双屏隔离与自动切换（偏好屏被占用时跟随目标窗口）、物理键鼠礼让与光标/焦点还原。
- 在文章、报告、视频、衍生项目或其他作品中引用本项目时，请注明项目名称、作者（lzx8922）与仓库链接
  https://github.com/lzx8922/ui-agent 。
- 作者保留就本项目及其后续版本申请计算机软件著作权登记，以及就抄袭、未署名使用等行为主张权利的权利。
- 发现未署名使用或抄袭，请通过 GitHub Issues 或 [@lzx8922](https://github.com/lzx8922) 联系。

## 学术引用 / Citation

仓库根目录的 [`CITATION.cff`](CITATION.cff) 可直接用于 GitHub 的「Cite this repository」功能，或手工按下列格式引用：

> lzx8922. (2026). *ui-agent: Windows UI Automation as text for AI agents* (Version 1.3.0) [Computer software]. https://github.com/lzx8922/ui-agent

## 灵感来源 / Inspiration

最初的想法来自苹果 macOS / iOS 上面向视障用户的**无障碍设备树**：读屏软件（VoiceOver）并不“看”屏幕，
而是把界面读成一棵带角色、名称、状态的结构化树，让盲人用户也能精确地操作电脑。
AI 智能体读界面也应当走同一条路——把 Windows 的 UI Automation 无障碍树读成文本并稳定定位控件，而不是对着截图猜坐标。

## 致谢 / Acknowledgements

感谢 Windows UI Automation 以及 Python 开源社区在桌面自动化方向的探索
（pywinauto、Python-UIAutomation-for-Windows、Windows-MCP 等）。本项目代码为独立实现，
运行只依赖 Python 标准库与 `comtypes`。
