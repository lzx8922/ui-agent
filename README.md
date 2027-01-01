# ui-agent

[![tests](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lzx8922/ui-agent)](https://github.com/lzx8922/ui-agent/releases)

> **Language / 语言**：**中文** · [English](README_EN.md)

**让 AI 智能体直接「读懂」Windows 界面，而不是靠截图猜坐标。**

`ui-agent` 基于 Windows 自带的 **UI Automation（UIA）** 无障碍接口：把任意桌面程序的控件树读成紧凑文本，
再按控件名、角色、自动化 ID 或路径执行操作。它同时是一个 **Agent Skill**（可装入 Claude Code、Codex CLI、
opencode、Cursor、WorkBuddy 等宿主）和一个独立的 **命令行工具 / MCP 服务器**。

```
$ python scripts/run.py tree -w "记事本" -d 4 --compact
window='记事本' hwnd=0x00010680 pid=2348 nodes=152 walk=982ms
#0 Pane '记事本'
  #1 TitleBar '记事本'
    #3 Button '最小化'
    #4 Button '最大化'
  #7 Document '文本编辑器'
  #9 MenuBar ''
    #10 MenuItem '文件'

$ python scripts/run.py act -w "记事本" --name "最大化" --action click
click -> Button '最大化' : invoked
```

## 为什么不用截图

| | 截图 + 视觉模型 | ui-agent（UIA 文本树） |
|---|---|---|
| 坐标 | 模型估算，常有几十像素偏差 | 系统给出的精确矩形 |
| 文字 | 依赖 OCR，小字/艺术字会错 | 控件原始文本，一字不差 |
| 状态 | 只能“看颜色” | `[checked]` `[disabled]` `[focus]` 等硬属性 |
| 操作 | 模拟鼠标，受遮挡/DPI/滚动影响 | 优先调用控件自身的 Invoke / Value / Toggle pattern，后台窗口也能生效 |
| 成本 | 每步一张图 | 一次调用几百 token，纯文本 |

适用场景：**没有 API、没有 CLI 的桌面软件**（Win32、WinUI、UWP、WPF、WinForms、Electron 外壳、
部分 Qt 程序等）；填表、点按钮、等弹窗、读结果、批量操作。网页内部 DOM 操作请直接用 CDP / Playwright。

## 功能特性

- **读界面**：`windows` 列顶层窗口；`tree` 输出带索引的控件树；`find` 按文字/角色/automation id 搜索；`diff` 比较前后快照；`watch` 监听事件并定时复查界面变化。
- **操作控件**：`act` 支持 `click` / `focus` / `toggle` / `expand` / `collapse` / `setvalue` / `info`，**pattern 优先**，只有控件不支持 pattern 时才退回坐标点击。
- **键鼠输入**：`type` 使用 Unicode `SendInput` 注入中文/符号/换行，不写剪贴板；`key` 支持 `^s`、`%{F4}`、`{ENTER}`、`+{TAB}` 等写法。
- **多屏隔离与自动切换（v1.2）**：
  - Per-Monitor v2 DPI 感知，混合缩放多屏下坐标仍是物理像素；
  - 目标窗口限制在「自动化屏」内；用户自己的窗口不会被跨屏搬移（目标在另一块屏时本次跟随它所在的屏）；
  - 物理键鼠前先等用户空闲，操作后还原光标和原前台窗口；`--uia-only` 严格模式零键鼠注入；
  - **自动切换**：偏好屏被用户占用（全屏视频、视频播放器窗口、前台用户窗口）时自动改用另一块屏，解除后自动切回；两块都忙则让路（退出码 3）。自动切换模式下**不搬用户窗口**——目标在另一块屏就跟随过去。
- **玻璃悬浮窗（v1.5）** 支持启动提示、用户接管、完成淡出与双击 Esc 暂停。
- **MCP 服务器**：stdio JSON-RPC，默认暴露 11 个 `ui_*` 工具；每次 `tools/call` 前重新解析配置与屏幕状态。
- **Agent Skill**：根目录 `SKILL.md` 是给智能体看的操作手册与命令参考，`scripts/install.ps1` 一条命令用目录联接装到各宿主。
- **轻量依赖**：Python 标准库 + `comtypes`，无网络、无后台服务、无遥测。

## 环境要求

- **Windows 10 1703+ / Windows 11**（使用 Per-Monitor v2 DPI 感知；Windows 10 更早版本会降级）
- **Python 3.9+**
- `comtypes>=1.4`（首次运行会自动生成 UIA 类型库缓存）
- 安装/引导脚本：Windows PowerShell 5.1 或 PowerShell 7

## 快速开始

```powershell
git clone https://github.com/lzx8922/ui-agent.git
cd ui-agent
python -m pip install -r requirements.txt

# 环境自检：能列出窗口就是可用
python scripts\run.py windows
python scripts\run.py --version
```

首次调用会有 1~3 秒的 comtypes 类型库生成开销，之后走缓存。

一键引导脚本（自动找 Python、补装 comtypes、跑冒烟测试；加 `-SelfTest` 会弹出一个演示窗口做端到端自测）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 -SelfTest
```

## 常用命令

### 等待控件树变化（v1.9.0）

[六轮实测与原始记录](references/watch-benchmark.md)

已有基线、需要等异步结果时，用 `tree --hwnd H --compact --since CURSOR --wait-change 2` 或 MCP `ui_tree(hwnd=H, compact=true, since=CURSOR, wait_change=2)`。保持视图参数一致，不要高频重发请求。首次用 `since=start` 且不带等待。默认立即读，等待上限 15 秒。通知只触发重新读取，超时仍相同返回 SAME。FULL 需要重建基线，不能把任意变化当作任务成功。已知目标条件时优先用 wait 或 expect。

### 增量读取（v1.8.0）

- 预计连续读取同一窗口时，首次使用 `tree --hwnd H --compact --since start` 或 MCP `ui_tree(hwnd=H, compact=true, since="start")`。OpenCode 专用代理只用 `uia_ui_tree`。后续带回最近一次响应首行第二项游标，保持窗口和视图参数一致。单次查询可直接使用普通 tree。
- `FULL` 丢弃旧树并载入当前全文，`DELTA` 按 #序号替换或新增整行并删除 `-#序号`，`SAME` 沿用已有树。上下文丢失时用 start 重新读取。缺少游标、树被截断或缓存不可用时不能据此断言控件消失。每个任务独立维护游标，不用旧序号直接执行修改，动作前仍须核对身份。

缓存目录为配置旁的 `tree-cache-v1`，仅保留范围和节点摘要，不保存明文控件树。有效期 15 分钟，写入时清理过期项并保留最近 32 份。每次重新遍历 UIA。使用 `--tokens` 可选测量文本输出，需要本地 tiktoken 和预先缓存的 o200k_base 词表。详见 [实测数据与复现方法](references/token-benchmark.md)。

### 控件指纹与重定位（v1.7.0）

同一窗口中按钮顺序变化后，可以使用预演返回的指纹查找原控件。以下以本地演示表单为例，用当前句柄替换 H，把第一步返回的完整 ua1- 字符串替换 TOKEN。

```powershell
python scripts/run.py act --hwnd H --name Submit --exact --remember --dry-run
python scripts/run.py act --hwnd H --fingerprint TOKEN --dry-run
python scripts/run.py --uia-only act --hwnd H --fingerprint TOKEN --action click
```

- 先核对预演及用户授权，再执行最后一步。MCP 使用现有 `ui_act`，首次传 `hwnd`、`action`、选择条件、`remember=true` 和 `dry_run=true`。以后传同一 hwnd、action 和 fingerprint，去掉旧选择条件。实际操作须启用后台或严格 UIA 模式。
- 指纹核对 HWND、PID、视图、角色、类名、名称、自动化标识和有名称或标识的上级分组。名称和标识齐全时标记 `confidence=high`。仅有一项时还需分组，缺少目标标识时还需相邻控件佐证，标记 `context`。这是规则分级，不是统计概率。`relocated=true` 表示树路径变化，像素移动不一定改变路径。
- 指纹不保存控件值或截屏，不写入本地指纹库。摘要不是凭证，不能证明业务记录身份。动态列表、窗口重开、切换业务记录或身份不确定时应重新核对。拒绝截断、重复、禁用、屏外或条件不足的目标。禁止回退旧序号、猜坐标或自动重试。

### OpenCode 2 专用代理与人工接管（v1.6.0）

在技能根目录运行 `python scripts/setup_opencode.py`，重载 OpenCode 后选择 **ui-agent**。仅支持普通 JSON。安装器保留已有配置，若 `uia` 或 `ui-agent` 同名配置不同则停止。移除时只删除新增的 `agents.ui-agent` 和 `mcp.servers.uia`。

- 专用代理默认拒绝其他工具，只允许列窗口、读树、查找、等待、执行控件动作和人工接管。受限服务固定副屏、禁用模拟键鼠和抢焦点，要求唯一可见目标。普通代理的其他工具仍由各自权限控制。
- 遇可识别的验证提示时暂停。也可主动运行 `python scripts/run.py handoff`。本人处理后运行 `python scripts/run.py resume`，不会自动重放。检测依赖可见的 UIA 标签，有漏报和误报的可能。请勿用来绕过站点验证。
- `wait` 和 `watch` 订阅目标控件树的结构和属性变化，并定期复查。事件不可用时使用轮询。没有截图或 OCR 路径。
- 日志保存在配置同目录的 `audit.jsonl`，默认位于 `~/.uiagent`。只记录 UTC 时间、入口、命令、动作、已知执行方式和状态，约 512 KiB 时轮换，保留一份旧文件。宿主自身的日志和模型上下文另计。

### 副屏后台模式（v1.5.1）

用 `python scripts/run.py screen --background on` 开启。仅允许在已经打开且位于副屏的窗口上使用 UIA。键入、快捷键、抢焦点、启动、还原和搬窗都会被拒绝。文本输入应使用 `act --action setvalue`。若控件不支持 ValuePattern，停止并说明限制，不要转用系统键鼠或强制前台脚本。

- 最近 2 秒有键鼠输入时，只读查询仍可用，修改操作会让路。副屏缺失时禁止回退主屏。不要用 `--screen off`、更换配置文件或自动重试来绕过保护。
- Windows 同一登录桌面共享前台焦点。应用自身仍可能弹窗或切换焦点。检测到操作前后前台窗口变化会触发暂停，请先检查结果。需要独立输入设备状态时使用独立虚拟机或会话。
- `screen --background off` 解除后台约束，保留副屏、严格 UIA 等设置。不要擅自替用户关闭保护。
- `screen --preview-overlay` 显示约 5 秒任务卡，Excel 和屏幕 2 是示例。运行时声波跟随 Windows 动画设置。「让路中」表示等待空闲，「已让路」表示本次未执行，禁止自动重试。「已暂停」需用户确认后手动恢复。宿主显示名优先使用 `UIAGENT_HOST`，OpenCode 可在启动进程环境中设置 `UIAGENT_HOST=OpenCode`。共享目录本身不代表调用者。

### 玻璃悬浮窗和接管（v1.5）

开启屏幕隔离后，运行 `python scripts/run.py windows` 即可查看启动、任务和结束状态。头像直接绘制在玻璃表面。窗口不抢焦点，按显示器 DPI、系统主题和透明效果设置调整。系统不提供模糊时使用渐变底色。可用环境变量 `UIAGENT_HOST` 指定显示名，否则根据运行环境或技能路径推断。仅显示应用进程名，不使用窗口标题或输入内容作为标签。

- 悬浮窗可见时，一秒内按两次 Esc 请求暂停。不会吞掉按键，前台应用仍会收到 Esc。检测基于按下状态采样，短促按键可能漏检。随时可在另一终端运行 `python scripts/run.py pause`。
- `python scripts/run.py screen --json` 可检查 `paused`。核对当前界面后由用户执行 `python scripts/run.py resume`。暂停标记按配置目录共享，关闭窗口不会解除。不能撤销已派发的 UIA 动作或输入批次，恢复不会自动重放。
- 同一 Windows 会话中的修改操作使用互斥锁。忙时 CLI 返回 3，MCP 返回错误。不要盲目重试。调用完成提示约 3 秒后淡出，仅表示工具已返回。用 `--expect` 验证业务结果。


```powershell
# 标准循环：找窗口 -> 读树 -> 定位 -> 动作 -> 验证
python scripts\run.py windows
python scripts\run.py tree -w "记事本" -d 4 --compact
python scripts\run.py find "保存" -w "记事本" --role Button
python scripts\run.py act -w "记事本" --name "最大化" --action click
python scripts\run.py tree -w "记事本" -d 4 --compact

# 写输入框 / 勾选 / 展开菜单
python scripts\run.py act -w "登录" --name "用户名" --action setvalue --text "alice"
python scripts\run.py act -w "登录" --name "记住密码" --action toggle
python scripts\run.py act -w "主窗口" --name "文件" --action expand

# 输入文字与快捷键（隔离模式下会等用户空闲、切前台、事后还原焦点）
python scripts\run.py type "一段中文"
python scripts\run.py key "^s"
python scripts\run.py key "%{F4}"

# 启动并等待窗口 / 切前台 / 比较快照 / 盯变化
python scripts\run.py launch notepad.exe -w "记事本"
python scripts\run.py activate -w "标题"
python scripts\run.py diff a.json b.json
python scripts\run.py watch -w "标题" --interval 0.5

# 双屏隔离与自动切换
python scripts\run.py screen
python scripts\run.py screen --set auto
python scripts\run.py screen --auto-switch on
python scripts\run.py windows --on-screen
```

完整参数、输出格式、边界情况见 [`references/commands.md`](references/commands.md)；
实战坑位见 [`references/pitfalls.md`](references/pitfalls.md)。

**退出码**：`0` 成功；`1` 运行时错误；`2` 缺依赖 / 参数错误；`3` 围栏让路（未执行，可稍后重试）；`130` 中断。

### v1.4 操作验证

运行 `python scripts/tests/demo_form.py`，保留默认输入，在另一个终端依次预演、提交并等待旧提示消失。

```powershell
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --dry-run
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --uia-only --expect "Hello, hello" --expect-timeout 5
python scripts\run.py wait -w "^UIAgent Demo$" --name "(waiting)" --disappear --timeout 5
```

预演和等待只读取 UIA。`--unique` 要求唯一窗口和唯一控件，树被截断时拒绝执行。`--expect` 等待同一窗口中新出现的可见控件全名。超时表示结果未确认，请先读取状态再决定是否重试。旧命令保留原有匹配顺序。

## 作为 Agent Skill 安装

`SKILL.md` 所在目录即 skill 根目录。用脚本把本仓库链接到各宿主的 skills 目录（junction，**改一份所有宿主同步**）：

```powershell
# 默认链接到所有已安装的宿主：workbuddy / opencode / claude / codex / cursor / trae / antigravity / antigravity-cli / codebuddy / copilot / agents（未安装的自动跳过）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1

# 只装指定宿主
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets claude,codex,opencode

# 宿主不认 junction 时改成复制
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets cursor -Copy

# 摘掉链接（只删链接，不删源文件）
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets codex -Remove
```

| 宿主 | 默认技能目录 |
|---|---|
| WorkBuddy | `%USERPROFILE%\.workbuddy\skills\ui-agent` |
| opencode | `%USERPROFILE%\.config\opencode\skills\ui-agent` |
| Claude Code | `%USERPROFILE%\.claude\skills\ui-agent` |
| Codex CLI | `%USERPROFILE%\.codex\skills\ui-agent` |
| Cursor | `%USERPROFILE%\.cursor\skills\ui-agent` |
| TRAE CN | `%USERPROFILE%\.trae-cn\skills\ui-agent` |
| Google Antigravity | `%USERPROFILE%\.gemini\config\skills\ui-agent`（App/IDE/CLI 共享），CLI 另读 `%USERPROFILE%\.gemini\antigravity-cli\skills\ui-agent` |
| CodeBuddy | `%USERPROFILE%\.codebuddy\skills\ui-agent` |
| GitHub Copilot | `%USERPROFILE%\.copilot\skills\ui-agent` |
| agents | `%USERPROFILE%\.agents\skills\ui-agent` |

装完**新开一个会话**（宿主一般在启动时扫描 skills）。也可以手工把整个仓库复制到对应目录并命名为 `ui-agent`。

## 作为 MCP 服务器挂载

```json
{
  "mcpServers": {
    "uiagent": {
      "command": "python",
      "args": ["-X", "utf8", "C:/Users/you/ui-agent/scripts/run.py", "mcp"]
    }
  }
}
```

工具：`ui_windows` `ui_tree` `ui_find` `ui_wait` `ui_act` `ui_type` `ui_keys` `ui_launch` `ui_snapshot` `ui_diff` `ui_handoff`。
各宿主的配置位置、opencode 的数组式 `command`、TOML 写法与验证方法见 [`references/mcp-setup.md`](references/mcp-setup.md)。

## 配置

配置文件：`%USERPROFILE%\.uiagent\config.json`（可用环境变量 `UIAGENT_CONFIG` 改路径）。
示例见 [`config.example.json`](config.example.json)；不建文件则使用默认值：

| 键 | 默认值 | 说明 |
|---|---|---|
| `screen` | `null` | 屏幕隔离开关：`null` 关闭；`"auto"` = 偏好非主屏；`"primary"` / `"secondary"` / `"1"` / `"2"` 指定偏好屏 |
| `auto_switch` | `true` | 自动切换：偏好屏被用户占用时临时改用另一块屏，解除后自动切回 |
| `occupy_idle_ms` | `5000` | 真实用户输入在该毫秒内算「正在使用某块屏」 |
| `auto_move` | `true` | 固定屏模式下目标窗口不在偏好屏时自动搬过去；自动切换模式只搬自动化自己的窗口，不搬用户窗口 |
| `yield_ms` | `350` | 距最近真实用户输入小于该值就让路 |
| `yield_wait_ms` | `1200` | 让路最多等待时间，超时返回退出码 3 |
| `restore_focus` | `true` | 物理键鼠操作后还原原前台窗口 |
| `restore_cursor` | `true` | 坐标点击后还原光标位置 |
| `uia_only` | `false` | 严格模式：禁用一切键鼠注入，只走 UIA pattern |
| `overlay` | `true` | 在生效屏显示玻璃悬浮窗 |
| `overlay_ttl` | `120` | 悬浮窗状态多久（秒）没更新就自动隐藏 |

运行时状态存同目录 `runtime.json`：`owned_windows` / `owned_pids`（自动化操作过的窗口与拉起的进程，TTL 12 小时）、
`last_self_input`（自己注入键鼠的时间戳，用于区分真实用户输入）。可随时删除，会自动重建。

CLI 支持临时覆盖：`--screen auto|primary|1|2|off`、`--no-switch`、`--occupy-ms N`、`--uia-only`、`--no-yield`、
`--yield-ms N`、`--wait-ms N`、`--no-move`、`--keep-cursor`、`--no-restore-focus`。

### 双屏隔离与自动切换速览

```powershell
python scripts\run.py screen                      # 看显示器、偏好屏、当前生效屏、占用原因
python scripts\run.py screen --set auto           # 偏好非主屏 + 自动切换
python scripts\run.py screen --set primary        # 偏好主屏 + 自动切换
python scripts\run.py screen --off                # 关闭隔离
python scripts\run.py screen --auto-switch off    # 固定用偏好屏，不自动切换
python scripts\run.py screen --set-occupy-ms 5000 # 调「正在使用」判定阈值
python scripts\run.py screen --overlay off        # 关闭悬浮窗（--overlay on 重开）
python scripts\run.py screen --set-overlay-ttl 180 # 悬浮窗隐藏超时（秒）
python scripts\run.py screen --overlay-stop       # 立即隐藏并让守护进程退出
```

**自动切换判定**（每次调用前实时计算）：偏好屏出现以下任一情况即视为被用户占用 → 改用另一块屏：
1. 有非自动化的全屏窗口（覆盖显示器面积 ≥ 97%：全屏视频 / 游戏 / F11）；
2. 有视频播放器窗口（PotPlayer / VLC / MPV / MPC / Bilibili / 爱奇艺 / 腾讯视频 / 优酷 / 抖音）；
3. 当前前台窗口是偏好屏上的用户窗口。

占用解除后下次调用自动切回偏好屏；若另一块屏同时也有近期真实输入（光标/前台在那边）或全屏，则判定
「两块屏都忙」→ 本次不执行，退出码 3。仅光标扫过不算占用，不会来回跳屏。

**不搬用户窗口**：自动切换模式下用户自己打开的窗口（浏览器等）永远不会被搬到自动化屏——目标窗口在另一块屏时，
本次调用改为「跟随目标窗口」，把围栏临时套到那块屏（stderr 提示）。只有 `launch` 拉起的窗口 / 固定屏模式（`--no-switch`）才会搬。

## 测试

```powershell
# 自动切换 / 占用判定逻辑自测：合成数据，不需要真实双屏，CI 可跑
python scripts\tests\test_autoswitch.py
python scripts\tests\test_overlay.py
python scripts\tests\test_glass_control.py
python scripts\tests\test_background.py
python scripts\tests\test_input.py
python scripts\tests\test_operations.py

# 端到端自测：会弹出一个原生 Win32 演示窗口并自动关闭
python scripts\tests\selftest.py
```

## 已知限制

- **Windows 每个登录会话只有一个鼠标指针、一套键盘、一个前台焦点**。本工具通过 UIA pattern 优先、
  屏幕围栏、操作后还原焦点/光标来把干扰降到最低，但不存在第二套独立键鼠。
- **UIPI 权限隔离**：管理员权限的程序（任务管理器、UAC 弹窗等）需要以管理员身份运行本工具才能读取。
- **Chromium/Electron 默认只暴露外壳**：网页内部控件需以 `--force-renderer-accessibility` 启动或使用 CDP/Playwright。
- **自绘界面（DirectX 游戏等）没有 UIA 树**：请使用应用 API、命令行或已知快捷键。工具不会自动截图。
- **自动切换是启发式**：基于全屏窗口、常见播放器进程名、前台窗口与输入活动；小众播放器可能识别不到，
  可用 `--no-switch` / `--auto-switch off` 手动控制。
- 仅在 **Windows 10/11 桌面会话** 下工作，不支持无桌面的服务会话或 Linux/macOS。

## 隐私

- 本工具**不联网、不上传任何数据、无遥测**。
- `runtime.json` 仅在本机记录窗口句柄、进程号、标题摘要（前 80 字符）与时间戳，用于避免把自动化窗口当成用户窗口；可随时删除。
- 输入的文本只通过本机 `SendInput` 注入当前焦点控件，不经过剪贴板。发送不完整会报告事件数，请先核对输入框再重试。

## 目录结构

```
ui-agent/
├─ SKILL.md                  Agent Skill 入口（给模型看的操作手册）
├─ README.md / README_EN.md  项目说明（中文 / English）
├─ LICENSE                   MIT
├─ NOTICE.md                版权、禁止抄袭、灵感来源与引用声明
├─ CITATION.cff             学术引用信息（GitHub「Cite this repository」）
├─ CHANGELOG.md / CONTRIBUTING.md
├─ config.example.json       配置模板
├─ requirements.txt
├─ .github/
│  ├─ dependabot.yml               Dependabot 每周检查 pip / actions 依赖并提 PR
│  ├─ scripts/bump_version.py      版本号同步脚本（3 处）
│  └─ workflows/
│     ├─ ci.yml                    每次 push / PR 跑测试
│     └─ release.yml               机器人自动打 tag、建 Release、上传 zip
├─ scripts/
│  ├─ run.py                 统一入口（CLI + mcp 子命令）
│  ├─ mcp_server.py          stdio MCP 服务器
│  ├─ force_foreground.py    强制前台（绕前台锁定）
│  ├─ bootstrap.ps1          环境引导
│  ├─ install.ps1            多宿主安装
│  ├─ tests/                 自测
│  └─ uiagent/               核心代码（uia.py / actions.py / screen.py / overlay.py / render.py / cli.py）
└─ references/               commands.md / mcp-setup.md / pitfalls.md
```

## 同类项目与差异

「把界面读成无障碍树给智能体用」并非本项目首创，下面这些项目同样在探索，感谢它们：

| 项目 | 形态 | 与本项目的区别 |
|---|---|---|
| [CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | MCP 服务器，UIA + 可选截图 | 本项目是 CLI + MCP + Agent Skill 三合一；多了双屏隔离/自动切换与物理键鼠礼让还原 |
| [microsoft/UFO](https://github.com/microsoft/UFO) | 微软 Windows GUI Agent 研究框架 | 本项目更轻量：Python 标准库 + comtypes，无模型、无遥测 |
| [shanselman/FlaUI-MCP](https://github.com/shanselman/FlaUI-MCP) · [sbroenne/mcp-windows](https://github.com/sbroenne/mcp-windows) | C# / UIA 的 MCP 服务器 | 本项目为 Python，单一入口同时是 CLI 与 Skill |
| [AmrDab/clawdcursor](https://github.com/AmrDab/clawdcursor) | 跨平台（无障碍 + OCR）MCP | 本项目专注 Windows UIA，不依赖 OCR / 视觉 |
| [pywinauto](https://github.com/pywinauto/pywinauto) · [Python-UIAutomation-for-Windows](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) | UIA 底层 Python 库 | 本项目不依赖这些封装，直接用 comtypes 调 UIA，带 pattern 优先与屏幕围栏 |
| [bytedance/UI-TARS-desktop](https://github.com/bytedance/UI-TARS-desktop) | 截图 + 视觉模型路线 | 不同路线：不靠看图，不消耗视觉 token |

本项目的代码为自行编写，**没有复制上述项目的源代码**；运行时依赖只有 Python 标准库与 `comtypes`（MIT）。

## 灵感来源与致谢

- **灵感来源**：最初的想法来自苹果 macOS / iOS 上面向视障用户的**无障碍设备树**——读屏软件（VoiceOver）并不“看”屏幕，
  而是把界面读成一棵带角色、名称、状态的结构化树，让盲人用户也能精确操作电脑。我们想：AI 智能体读界面也应该走同一条路，
  于是把 Windows 的 UI Automation 无障碍树做成紧凑文本 + 按名称/角色/自动化 ID 稳定定位，而不是让模型对着截图猜坐标。
- **致谢**：感谢 Windows UI Automation 与 Python 开源社区（pywinauto、Python-UIAutomation-for-Windows、
  Windows-MCP 等）在桌面自动化上的探索；本项目 `scripts/` 为独立实现，运行只依赖 Python 标准库与 `comtypes`。

## 引用与版权声明

- **版权**：Copyright © 2026 lzx8922。本项目以 [MIT License](LICENSE) 开源，你可以自由使用、修改、分发（包括商业用途），
  但**必须保留原始版权声明与许可证文本**（见 [`LICENSE`](LICENSE) 与 [`NOTICE.md`](NOTICE.md)）。
- **禁止抄袭**：不得删除、隐藏或改写署名/版权信息后，把本项目的代码、文档或核心设计（UIA 文本树定位、
  双屏隔离与自动切换、物理键鼠礼让与还原等）整体或改头换面后声称为自己的原创作品，用于论文发表、竞赛、
  项目申报、软件著作权登记或其他成果；引用本项目请注明来源与仓库链接。
- **学术引用**：写论文 / 报告引用本项目时，可直接使用 GitHub 的「Cite this repository」（见 [`CITATION.cff`](CITATION.cff)），或按以下格式：

  > lzx8922. (2026). *ui-agent: Windows UI Automation as text for AI agents* (Version 1.9.0) [Computer software]. https://github.com/lzx8922/ui-agent

- **软件著作权**：作者保留就本项目及其后续版本申请计算机软件著作权登记，并就抄袭、未署名使用等行为主张权利的权利。
  发现未署名使用或抄袭，请通过 GitHub Issues 或 [@lzx8922](https://github.com/lzx8922) 联系。

## 参与贡献

欢迎提 issue / PR。提交前请先跑 `scripts\tests\test_autoswitch.py`；细节见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## 许可证

MIT，见 [`LICENSE`](LICENSE)。版权、禁止抄袭与灵感来源见 [`NOTICE.md`](NOTICE.md)，学术引用格式见 [`CITATION.cff`](CITATION.cff)。

