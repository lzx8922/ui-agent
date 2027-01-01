# Changelog

本项目遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [1.9.0] - 2027-01-01

### Added
- CLI tree --wait-change 与 MCP ui_tree.wait_change 在已有游标时按需等待变化，默认立即返回，等待预算最多 15 秒。订阅 UIA 事件、定时复查、检查暂停与进程身份，退出时释放订阅。
- 六轮 Win32 对照实测，较 v1.8.0 每次返回后等待 200 ms 再查，工具调用从 28 次降至 6 次，控件树遍历从 28 次降至 18 次，等待参数和返回文本的 Token 合计减少 71.93%。见 references/watch-benchmark.md。结果不代表整场会话节省比例。

## [1.8.0] - 2026-12-26

### Added
- CLI tree --since 与 MCP ui_tree.since 支持跨进程增量读取，完整返回、按序号更新与删除、无变化三种响应。原有完整输出仍是默认行为。
- 按窗口和视图隔离的本地摘要缓存。缓存失效自动重新建立，截断时不产生游标。保持原有受限工具范围。
- 可选 --tokens 本地统计、19 项新增测试和可复现的 Windows UIA 分词基准。四次演示表单查询计入工具参数后从 364 降至 249 Token，首次查询增加开销。详见 references/token-benchmark.md。

## [1.7.0] - 2026-12-26

### Added
- CLI act 与 MCP ui_act 支持只读生成控件指纹，在同一窗口内跨节点重排重新定位。不增加 MCP 工具或权限。
- 输出规则置信等级、路径变化与邻居佐证。目标重复、特征冲突、不可用或树不完整时停止，不使用坐标或旧路径猜测。
- 指纹执行要求后台或严格 UIA 模式，保留输入让路、人工接管和操作结果验证。指纹不能区分语义属性完全相同但已被替换的业务记录。
- 新增 16 项自动化测试。

## [1.6.1] - 2026-12-20

### Changed
- 任务卡预览直接显示双行蓝色玻璃悬浮窗，示例数据为 Excel 和屏幕 2。运行中声波跟随 Windows 动画偏好，完成后静止。
- 分开提示等待空闲、本次已让路、操作受限、人工验证和普通暂停。已结束的任务不再先闪现连接动画。
- 人工验证暂停标记可供悬浮窗跨进程识别，不保存验证内容。恢复后不会重放动作。

### Fixed
- 修复直接以编辑框为窗口根节点时，写入成功但控件树回读为空的问题。

## [1.6.0] - 2026-12-19

### Added
- OpenCode 2 专用 ui-agent 代理与安装脚本。受限 MCP 模式只开放 6 个工具，固定副屏，拒绝模拟键鼠、聚焦、启动程序和文件快照。普通代理的权限不变。
- handoff / ui_handoff 暂停任务，请用户手动完成验证。检查可见的中英文 UIA 验证提示，不处理验证码，不自动恢复或重放。提示识别可能漏报或误报。
- 本地 audit.jsonl 记录命令、动作、状态及已知执行方式。限制文件大小，不记录输入内容、标题和控件原文。
- wait / watch 订阅 UIA 结构和属性变化并复查控件树，无法订阅时使用定时查询。watch 绑定原窗口与进程。

### Changed
- 完整 MCP 现提供 11 个工具。后台操作缺少可用控件时停止，避免截图或键鼠降级。旧 MCP 进程需要重启以加载新版。

## [1.5.1] - 2026-12-19

### Fixed
- 修复共享技能目录时 OpenCode 被误报为 WorkBuddy 的问题。支持调用进程、入口路径与环境标识。无法确认时显示 UI-Agent。
- 蓝色玻璃悬浮窗采用青蓝渐变、圆角高光、无底头像与白色文本。`screen --preview-overlay` 可独立预览。
- `screen --background on` 固定非主屏，屏蔽全局输入、激活、还原、移窗与启动，副屏缺失时拒绝回退。最近两秒有键鼠输入时仅允许读取。若检测到操作前后前台窗口发生变化则暂停。
- 此选项默认关闭。第三方应用自身仍可能改变焦点，需要彻底独立的会话请使用虚拟机。新增 13 项宿主识别和双屏保护测试。

## [1.5.0] - 2026-12-19

### Added
- 原生 Win32 玻璃悬浮窗。无底头像随 DPI 缩放，浅色和深色主题下分别着色。支持启动、任务、接管和调用结束提示。系统模糊不可用时保留渐变底色。
- 悬浮窗可见时一秒内双按 Esc 请求暂停，也可以用 `pause`。通过 `screen --json` 检查暂停状态。人工检查后用 `resume` 恢复，已派发动作无法撤回。
- CLI 与 MCP 对修改操作共享 Windows 会话互斥锁。安装脚本支持 CodeBuddy、Copilot、通用 .agents 和 Antigravity CLI。
- 新增 11 项绘制、计时器、暂停及跨进程回归测试。继续使用 UIA，不采集屏幕，不新增 Python 依赖。

### Fixed
- 修复守护进程没有处理 WM_TIMER 导致显示内容不刷新、到期未隐藏的问题。安装器默认保留指向其他目录的现有链接。

### Upgrade
- 升级后重启旧 MCP 服务。旧悬浮窗仍在运行时先退出旧守护进程。双按 Esc 不拦截前台按键，悬浮窗关闭时请用 `python scripts/run.py pause`。

## [1.4.0] - 2026-12-19

### Added
- CLI 与 MCP 共用控件定位和动作执行逻辑。act 支持 --dry-run 只读预演、--unique 唯一匹配和 --expect 结果验证。
- wait / ui_wait 等待窗口或控件出现、可见或消失。验证绑定原窗口句柄与进程，结果未确认时不自动重放动作。
- ui_type 和 ui_keys 支持指定窗口标题、PID 或 HWND。新增 12 项自动化测试和双语演示。

### Changed
- 严格 UIA 模式在关闭屏幕隔离时仍禁止键鼠注入。名称和自动化 ID 支持精确匹配，拒绝对禁用控件执行动作。
- 继续通过 Windows UI Automation 读取结构化控件，不采集屏幕，不依赖 OCR 或视觉模型。

## [1.3.2] - 2026-12-19

### Fixed
- 补全 Windows INPUT 联合体，修正 32/64 位 Unicode 输入事件大小。
- type 始终按原文写入，包括 ^s、加号、花括号与中文。快捷键仍使用 key。
- 移除剪贴板回退。发送失败或部分成功时报告事件计数，不再粘贴旧内容或重复整段输入。
- 新增结构大小、字面文本、UTF-16 代理对和部分发送回归测试。

## [1.3.1] - 2026-12-19

### Added
- **悬浮窗头像**：悬浮窗左侧显示 GitHub 头像（`lzx8922`），去色后染成与窗口一致的青色，
  融入悬浮窗配色；资源为 `assets/avatar.bmp`，加载失败自动降级为原青色竖条，不影响主功能。
- **Release Notes 自动提取**：发版时优先从 `CHANGELOG.md` 提取对应版本段落作为 GitHub Release 正文
  （含 Added/Changed/Fixed 明细与 Full Changelog 对比链接）；无 CHANGELOG 记录时回退到 GitHub 自动生成。
  新增 `.github/scripts/release_notes.py`。

### Changed
- CI / 发版流程的测试步骤纳入 `test_overlay.py`。

## [1.3.0] - 2026-12-19

### Added
- **悬浮窗提示（overlay）**：每次操作前在「本次自动化生效屏」右上角显示半透明小窗
  `ui-agent · 正在此屏操作 / 屏n · DISPLAYn · 原因`，一眼看清自动化在哪块屏；自动切换换屏时跟随。
  - 独立常驻 daemon（`scripts/uiagent/overlay.py`），CLI/MCP 只写 `~/.uiagent/overlay.json`；窗口点击穿透、
    不抢焦点、不进任务栏、自动切换 DPI 感知。状态超过 TTL 未更新自动隐藏，daemon 长时间空闲自行退出。
  - 新配置：`overlay`（默认 `true`）、`overlay_ttl`（默认 `120` 秒）。
  - 新开关：全局 `--no-overlay`；`screen --overlay on|off`、`screen --set-overlay-ttl N`、`screen --overlay-stop`。
  - `screen` / `screen --json` 显示悬浮窗守护进程状态。
- `scripts/uiagent/overlay.py` 加入源码与 Agent Skill 安装（各宿主 junction 同步）。

### Changed
- 支持 **Google Antigravity**（App / IDE / CLI）：安装脚本新增 `antigravity` 目标，
  junction 挂到 `~/.gemini/config/skills/` 与 `~/.gemini/antigravity-cli/skills/`。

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
