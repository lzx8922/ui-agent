# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [1.2.0] - 2026-12-17

### Added
- **自动切换（auto_switch）**：偏好屏被用户占用时自动改用另一块屏，占用解除后自动切回。
  - 占用信号：非自动化全屏窗口（覆盖率 ≥ 97%）、常见视频播放器窗口、偏好屏上的前台用户窗口。
  - 若另一块屏同时有近期真实用户输入/全屏，判定「两块屏都忙」，退出码 3 让路。
  - 仅光标扫过不算占用，避免来回跳屏。
- `runtime.json`：登记自动化窗口/进程（`owned_windows` / `owned_pids`，TTL 12h）与自身注入时间戳（`last_self_input`），
  区分用户窗口/用户输入与自动化自己的活动。
- 新配置：`auto_switch`（默认 `true`）、`occupy_idle_ms`（默认 `5000`）。
- 新开关：全局 `--no-switch`、`--occupy-ms N`；`screen --auto-switch on|off`、`screen --set-occupy-ms N`。
- CLI `--version` / `-V`。
- MCP 服务器每次 `tools/call` 前重新读取配置并解析自动切换。
- `scripts/tests/test_autoswitch.py`：基于合成显示器/窗口数据的逻辑自测（单屏 CI 可跑）。

### Changed
- `screen` 子命令输出增加偏好屏 / 当前生效屏 / 占用原因与信号明细；`screen --json` 增加 `resolution` / `runtime`。
- 自动切换判定为「两块屏都忙」时 CLI 退出码统一为 3（让路，未执行）。
- 安装脚本 `install.ps1` 默认目标扩展为 `workbuddy,opencode,claude,codex,cursor`（未安装的宿主自动跳过）。
- 文档通用化：移除机器特定路径与配置，补充跨宿主安装与 MCP 指南。
- 文档：移除「自动更新与发版（GitHub 机器人）」章节；新增「灵感来源与致谢」「引用与版权声明」，补充 `NOTICE.md`、`CITATION.cff`。

### Fixed
- **窗口在双屏之间乱跳**：自动切换模式下曾把用户窗口误登记为 owned，下次生效屏变化时会被搬到偏好屏。
  现在自动切换模式不再把用户窗口登记 owned、不跨屏搬移用户窗口；目标窗口在另一块屏时改为「跟随目标窗口」，
  把围栏临时套到它所在的屏（CLI 与 MCP 同步修复，自测 23 项）。

## [1.1.0] - 2026-12-17

### Added
- 屏幕隔离：Per-Monitor v2 DPI 感知、显示器枚举、跨屏搬窗、屏内坐标围栏。
- 物理键鼠礼让：操作前等待用户空闲（`yield_ms` / `yield_wait_ms`），操作后还原光标与前台窗口。
- `--uia-only` 严格模式；`--no-move`；`windows --on-screen`；`screen` 子命令与 `--screen` 全局开关。
- `type` 改为 Unicode `SendInput` 注入，不再覆盖用户剪贴板。

### Fixed
- 混合 DPI 多屏下 UIA 矩形与坐标点击不一致。
- 64 位下 `GlobalAlloc/GlobalLock` 未声明 restype 导致的剪贴板崩溃（已弃用剪贴板路径）。

## [1.0.0] - 2026-11-15

### Added
- 基于 UI Automation 的控件树读取（`uia.py` / `render.py`）。
- pattern 优先的动作执行与坐标兜底点击（`actions.py`）。
- CLI（`run.py` / `cli.py`）：`windows` `tree` `find` `act` `type` `key` `activate` `launch` `diff` `watch`。
- stdio MCP 服务器（9 个 `ui_*` 工具）。
- 快照、差分、watch 增量轮询。
- 端到端自测（Win32 演示窗口）。
