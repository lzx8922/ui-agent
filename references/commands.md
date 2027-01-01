# Copyright (c) 2026 lzx8922
# SPDX-License-Identifier: MIT
# ui-agent 命令全量参考

入口统一为：

```bash
UI="C:/Users/86158/.workbuddy/skills/ui-agent"
python "$UI/scripts/run.py" <子命令> [参数]
```

所有输出都是 UTF-8 纯文本，适合直接喂模型。退出码：`0` 成功，`1` 运行时错误，
`2` 缺依赖 / 参数错误，`3` 屏幕隔离让路（未执行，可稍后重试），`130` 用户中断。
脚本里可以直接 `|| fallback`。

### 全局开关（可放在子命令前或后）

| 开关 | 含义 |
|---|---|
| `--screen SPEC` | 本次覆盖偏好/自动化屏：`auto`(非主屏) / `primary` / `secondary` / `1` / `2` / `off` |
| `--no-switch` | 本次关闭自动切换：即使偏好屏被用户占用也固定用它（可能和用户抢屏，慎用） |
| `--occupy-ms N` | 覆盖 `occupy_idle_ms`：真实用户输入在这个毫秒内算「正在使用该屏」（默认 5000） |
| `--uia-only` | 严格模式：禁用一切鼠标/键盘注入，只走 UIA pattern，做不到就退出码 3 |
| `--no-yield` | 不让路（不等用户空闲），适合已知用户不在时 |
| `--yield-ms N` | 用户最近 N 毫秒内有输入就让路（默认 350） |
| `--wait-ms N` | 让路最多等多少毫秒（默认 1200） |
| `--no-move` | 固定屏模式下目标窗口不在偏好屏时不自动搬，直接拒绝（退出码 3） |
| `--keep-cursor` | 坐标点击后不还原光标 |
| `--no-restore-focus` | 键盘/点击后不还原原来的前台窗口 |

是否启用隔离由 `~/.uiagent/config.json` 的 `screen` 决定（`run.py screen --set auto` 开启，`--off` 关闭）；
`auto_switch` 决定是否随用户占用自动换屏（默认 on）。未配置 `screen` 时上述开关不生效（旧版行为）。

---

## 通用窗口选择参数

`tree` / `find` / `act` / `type` / `key` / `activate` / `watch` 都接受：

| 参数 | 说明 |
|---|---|
| `-w, --window TEXT` | 按标题子串或正则匹配，不区分大小写 |
| `--pid N` | 按进程号选窗口（标题动态变化时最可靠） |
| `--hwnd 0xNNN` | 按窗口句柄选，支持 `0x` 前缀 |
| `--foreground` | 强制用当前前台窗口 |

**一个都不传 = 用前台窗口。**

匹配到多个同标题窗口时取第一个可见的。要精确定位时先
`run.py windows --json` 拿到 pid/hwnd，再用 `--pid` / `--hwnd`。

---

## `windows` — 列顶层窗口

```bash
run.py windows             # 只列可见的
run.py windows --all       # 连隐藏/工具窗口一起列
run.py windows --json      # 结构化（含 screen 字段）
run.py windows --on-screen # 只列自动化屏上的窗口（配合屏幕隔离）
```

输出：

```
0x00010680 pid=2348   Chrome_WidgetWin_1     WorkBuddy @D1
0x004E2810 pid=34532  CabinetWClass          Honor Share @D1
0x00190344 pid=31940  Qt5QWindowIcon         02 SCH_K230_DK-board V1.0.pdf - WPS Office [min] @D2
```

字段：句柄 / 进程号 / 窗口类名 / 标题 / `[min]` 最小化标记 / `@Dn` 所在屏号（1 起）。
`--json` 额外带 `rect`（左上右下坐标，物理像素）与 `screen`。

---

## `tree` — 打印控件树

```bash
run.py tree -w "记事本"                      # 全深度（默认 12 层，最多 1200 节点）
run.py tree -w "记事本" -d 4 --compact        # 推荐：4 层 + 去空壳
run.py tree --pid 2348 -d 6 --rect           # 带坐标
run.py tree -w "Edge" --json                 # 结构化
run.py tree -w "Edge" --save s1.json         # 存快照（供 diff）
run.py tree -w "Edge" --raw                  # RawView，更全但节点翻倍
run.py tree -w "Edge" --visible-only         # 只留可见元素
run.py tree -w "Edge" --markdown             # 缩进列表（Markdown 友好）
run.py tree -w "Edge" --no-restore           # 最小化时不自动还原
run.py tree -w "Edge" --timeout 5000         # 单次 COM 超时 ms（默认 2000）
```

| 参数 | 默认 | 作用 |
|---|---|---|
| `-d, --depth` | 12 | 最大层数。**4~6 是性价比甜点区** |
| `-m, --max` | 1200 | 节点上限，防爆炸 |
| `--compact` | 关 | 去掉无名字无取值的空壳节点。**常开** |
| `--raw` | 关 | RawView 而不是 ContentView |
| `--visible-only` | 关 | 过滤不可见元素 |
| `--rect` | 关 | 每行附 `@left,top,right,bottom`（屏幕绝对坐标，物理像素） |
| `--json` | 关 | JSON 输出（含 `role/name/auto_id/path/idx/states`） |
| `--save PATH` | — | 写快照文件 |
| `--markdown` | 关 | 缩进列表输出 |
| `--no-restore` | 关 | 最小化窗口不自动还原 |
| `--timeout` | 2000 | COM 调用超时 |

输出首行是元信息：

```
window='记事本' hwnd=0x00010680 pid=2348 nodes=152 walk=982ms
```

`walk` 是遍历耗时，可以据此判断目标程序响应是否正常（>5s 通常说明程序在忙）。

节点格式：

```
#12 Button '保存' [focus] id=SaveButton
#13 CheckBox '记住密码' [checked]
#14 Edit '' [disabled]
```

- `#N` —— 本次遍历的索引，可直接给 `act --index`
- `Role 'Name'` —— 控件类型与名称
- `[...]` —— 状态，只有 6 种：`focus` `disabled` `offscreen` `password` `checked` `selected`
- `id=...` —— AutomationId（最稳的定位键）

---

## `find` — 搜控件

```bash
run.py find "保存" -w "记事本"
run.py find --role Edit -w "记事本"
run.py find "搜索" -w "Edge" --exact
run.py find --auto-id view_1017 -w "Edge"
run.py find "登录" -w "客户端" --limit 5
run.py find "保存" -w "记事本" --json
```

| 参数 | 说明 |
|---|---|
| `TEXT`（位置参数） | 名称包含的字符串，不区分大小写 |
| `--role` | 控件类型，如 `Button` `Edit` `MenuItem` `TabItem` `ListItem` |
| `--auto-id` | AutomationId，子串匹配 |
| `--exact` | 名称精确匹配而非包含 |
| `--limit` | 最多显示多少个（默认 30） |

也接受 `tree` 的全部深度/视图参数。命中为 0 时不会报错退出，方便做"有就点、没有就跳过"。

---

## `act` — 对控件执行动作

```bash
# 按名字（最常用）
run.py act -w "记事本" --name "保存" --action click

# 按索引（同一次遍历内有效）
run.py act -w "记事本" --index 12

# 按路径（子节点索引链，跨调用稳定）
run.py act -w "记事本" --path 0/3/1

# 按 AutomationId（最稳）
run.py act -w "浏览器" --auto-id view_1017 --action setvalue --text "yolo 论文"

# 写文本
run.py act -w "设置" --role Edit --action setvalue --text "lzx@example.com"

# 勾选 / 展开
run.py act -w "设置" --name "显示密码" --action toggle
run.py act -w "记事本" --name "文件" --action expand

# 先问它能干什么
run.py act -w "记事本" --index 3 --action info
```

| 参数 | 说明 |
|---|---|
| `--index N` | 树里的 `#N` |
| `--path A/B/C` | 子节点索引链（不含根） |
| `--name TEXT` | 名称包含匹配 |
| `--auto-id TEXT` | AutomationId 子串匹配 |
| `--role ROLE` | 限定控件类型，与 `--name` 组合更准 |
| `--exact` | 名称精确匹配 |
| `-a, --action` | `click`(默认) `focus` `toggle` `expand` `collapse` `setvalue` `info` |
| `--text TEXT` | `setvalue` 要写入的内容 |
| `--delay SEC` | 动作后等待，默认 0.25 |
| `--then-tree` | 动作后立即重打印整棵树（省一次调用） |

**定位优先级**：`--path` > `--index` > `--name/--auto-id/--role` 组合。
给了 `--name` 又给 `--index` 时，`--index` 优先（`--path` 最优先）。

动作实现走 UIA pattern：

| action | 走什么 | 等价于 |
|---|---|---|
| `click` | `InvokePattern`（无则 `SelectionItem`，再退坐标点击） | 程序自己按了那个键 |
| `setvalue` | `ValuePattern.SetValue` | 直接改写控件值，不需要焦点 |
| `toggle` | `TogglePattern` | 点了一下复选框 |
| `expand`/`collapse` | `ExpandCollapsePattern` | 展开/收起菜单、树节点 |
| `focus` | `SetFocus` | Tab 到它 |
| `info` | 只读 | 返回 `actions` / `rect` / `states` |

返回一行：

```
click -> Button '保存' : invoked
```

冒号后面的实际返回值，含义对照：

| 返回值 | 含义 |
|---|---|
| `invoked` | 走了 `InvokePattern`，程序级操作，最可靠 |
| `toggled` | 走了 `TogglePattern` |
| `selected` | 走了 `SelectionItemPattern` |
| `mouse_clicked` | 没有 Invoke，退回**坐标点击**（真实鼠标）。可能被遮挡影响，务必验证结果 |
| `value_set` | `ValuePattern.SetValue` 成功 |
| `typed` | 该控件不支持 SetValue，退回"聚焦 + 粘贴" |
| `expanded` / `collapsed` / `focused` / `keys_sent` / `pasted` | 对应动作成功 |
| `focus_attempted` | `SetFocus` 返回失败但已尝试（部分 Qt/Electron 控件如此） |

看到 `mouse_clicked` 就要格外小心：它依赖窗口位置、DPI 和遮挡，动作后必须 `diff` 验证。

---

## `type` — 向焦点输入文字

```bash
run.py type "一段中文也没问题"
run.py type "hello" -w "记事本"     # 先激活窗口再打
```

Unicode SendInput 按原文输入，^s 也只写入两个字符。快捷键请用 key。文字以双连字符开头时用 type -- "--screen" 这样的写法。
大段文本（几千字）也很快。

局限：只能往**当前有焦点**的地方打。先 `act --action focus` 或 `--name "输入框" --role Edit`
把焦点放对，再 `type`。

---

## `key` — 发按键

```bash
run.py key "^s"            # Ctrl+S
run.py key "%{F4}"         # Alt+F4
run.py key "{TAB}{ENTER}"
run.py key "+{F10}"        # Shift+F10（右键菜单）
run.py key "{ESC}"
```

语法是 AutoHotkey 风格：`^`=Ctrl `+`=Shift `%`=Alt `#`=Win，
`{ENTER} {TAB} {ESC} {F1}...{F12} {UP} {DOWN} {LEFT} {RIGHT} {DEL} {BACKSPACE}`。

在 bash 里 `%` 不需要转义，在 cmd 里要写成 `%%`。

---

## `activate` — 切到前台

```bash
run.py activate -w "记事本"
# => activated 0x00010680 记事本
```

用于"必须前台才能收到的快捷键"场景。注意 Windows 有前台锁定策略，
如果目标是被其他程序抢了焦点，可能返回 `failed`——这时可以 `launch` 一次
或让用户手动点一下。

---

## `launch` — 启动程序并等窗口

```bash
run.py launch notepad
run.py launch "C:/Program Files/xxx/app.exe" -w "主窗口" --wait 5
```

| 参数 | 说明 |
|---|---|
| `target`（位置参数） | 可执行名或完整路径（会走 ShellExecute，能吃路径带空格） |
| `-w, --window` | 等这个标题的窗口出现 |
| `--wait SEC` | 最多等多久，默认 1.5 |

先打印 `launched pid=N`，等到窗口再打印 `window=0x... '标题'`。

---

## `diff` — 比较两个快照

```bash
run.py tree -w "QQ" --save a.json
# ...做点什么...
run.py tree -w "QQ" --save b.json
run.py diff a.json b.json
```

输出只包含变化：

```
变化：+1 -0 ~2
+ 新增 #45 Text '发送成功'
~ 改变 #12 Edit '消息输入框' | value: '' -> 'hello'
- 消失 #33 Button '发送'
```

**这是判断"操作有没有生效"的标准手段**，比重新读全树省 token。

---

## `watch` — 盯界面变化

```bash
run.py watch -w "安装程序" --interval 0.5
run.py watch -w "登录" --interval 0.3 --all
```

每 `--interval` 秒重读一次，有变化就打印增量 + 时间戳。`--all` 会连"无变化"也打印。

用途：等登录完成、等进度条走完、等弹窗出现、等列表加载。
Ctrl+C 或超时杀掉即可。这在自动化里等价于 `wait for condition`，但不需要预设条件表达式。

限制：每轮都是一次完整遍历，深层大窗口（几十层）在 0.1s 间隔下会吃 CPU。
用 `-d 4 --compact` 降开销。

---

## `screen` — 双屏隔离 + 自动切换：显示器列表、专用自动化屏与占用状态

```bash
run.py screen                        # 列显示器 + 偏好屏 / 当前生效屏 / 占用原因 + 隔离配置
run.py screen --set auto             # 持久化：偏好非主屏（两块屏时=副屏）+ 自动切换（推荐）
run.py screen --set 2                # 指定偏好屏号（1 或 2，以 screen 输出为准）
run.py screen --set primary          # 偏好主屏
run.py screen --off                  # 关闭隔离（回到旧版全屏可操作）
run.py screen --auto-switch off      # 关闭自动切换：固定用偏好屏，不随用户占用换屏
run.py screen --set-occupy-ms 5000   # 真实用户输入多少毫秒内算「正在使用该屏」（默认 5000）
run.py screen --set-yield-ms 500     # 用户最近 500ms 有输入就让路（0=不让路）
run.py screen --set-wait-ms 2000     # 让路最多等 2 秒
run.py screen --auto-move off        # 固定屏模式下禁止自动搬窗口（窗口在用户屏时直接拒绝）
run.py screen --strict on            # 持久化 uia-only 严格模式
run.py screen --overlay off          # 关闭悬浮窗提示（--overlay on 重开；默认开）
run.py screen --set-overlay-ttl 180  # 悬浮窗状态多久没更新就隐藏（秒，默认 120）
run.py screen --overlay-stop         # 立即隐藏悬浮窗并让守护进程退出
run.py screen --move-window "记事本"  # 立即把匹配标题的窗口搬到当前生效屏（并登记为自动化窗口）
run.py screen --json                 # JSON：monitors / config / effective_screen / resolution / guard / overlay / runtime
```

### 等待控件树变化（v1.9.0）

已有基线、需要等异步结果时，用 `tree --hwnd H --compact --since CURSOR --wait-change 2` 或 MCP `ui_tree(hwnd=H, compact=true, since=CURSOR, wait_change=2)`。保持视图参数一致，不要高频重发请求。首次用 `since=start` 且不带等待。默认立即读，等待上限 15 秒。通知只触发重新读取，超时仍相同返回 SAME。FULL 需要重建基线，不能把任意变化当作任务成功。已知目标条件时优先用 wait 或 expect。

### 增量读取（v1.8.0）

- 预计连续读取同一窗口时，首次使用 `tree --hwnd H --compact --since start` 或 MCP `ui_tree(hwnd=H, compact=true, since="start")`。OpenCode 专用代理只用 `uia_ui_tree`。后续带回最近一次响应首行第二项游标，保持窗口和视图参数一致。单次查询可直接使用普通 tree。
- `FULL` 丢弃旧树并载入当前全文，`DELTA` 按 #序号替换或新增整行并删除 `-#序号`，`SAME` 沿用已有树。上下文丢失时用 start 重新读取。缺少游标、树被截断或缓存不可用时不能据此断言控件消失。每个任务独立维护游标，不用旧序号直接执行修改，动作前仍须核对身份。

缓存目录为配置旁的 `tree-cache-v1`，仅保留范围和节点摘要，不保存明文控件树。有效期 15 分钟，写入时清理过期项并保留最近 32 份。每次重新遍历 UIA。使用 `--tokens` 可选测量文本输出，需要本地 tiktoken 和预先缓存的 o200k_base 词表。详见 [实测数据与复现方法](token-benchmark.md)。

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

`watch` 绑定原窗口与进程，不跟随前台、不移动窗口。`--interval` 是定期复查间隔，收到事件时可提前刷新。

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

`--no-overlay` 单次关闭提示。`screen --overlay-stop` 使守护进程退出，不等同于暂停。

输出要点：

- `区域 (l,t)-(r,b)` 是物理像素；副屏在主屏上方时 `t` 为负（本机 DISPLAY2 是 `-302,-1600 ~ 2258,0`）。
- `偏好屏` 是配置 `screen` 解析出的理想自动化屏；`当前生效` 是自动切换后的实际自动化屏。
- `解析:` 行说明本次为什么切/不切（如 `偏好屏 [2] 被用户占用(fullscreen) → 自动改用 [1]`）。
- `偏好屏 [n] 状态` / `另一屏 [n] 状态` 显示占用信号：全屏窗口、播放器窗口、前台用户窗口、近期输入、光标位置。
- 配置文件：`C://Users//86158//.uiagent//config.json`（环境变量 `UIAGENT_CONFIG` 可改）；
  运行时状态 `runtime.json`（同目录）：自动化窗口/进程登记 `owned_windows`/`owned_pids`、自身注入时间 `last_self_input`。
- 搬运窗口用 `SetWindowPos(SWP_NOZORDER|SWP_NOACTIVATE)`；最大化窗口先还原→搬→再最大化。
- 屏号以实际枚举顺序为准；重插显示器/改排列后跑一次 `run.py screen` 确认。

### 自动切换规则（`auto_switch=true`，每次调用实时计算）

1. 偏好屏出现以下任一情况 → 视为**被用户占用**，自动改用另一块屏：
   - 有非自动化的**全屏窗口**（覆盖显示器面积 ≥ 97%：全屏视频 / 游戏 / F11）；
   - 有**视频播放器窗口**（PotPlayer / VLC / MPV / MPC / Bilibili / 爱奇艺 / 腾讯视频 / 优酷 / 抖音，非最小化即算）；
   - 当前**前台窗口**是偏好屏上的用户窗口。
2. 另一块屏若也**正在被用户使用**（最近 `occupy_idle_ms` 内有真实键鼠输入且光标/前台窗口在那边，或那边全屏）
   → 「两块屏都忙」→ **不执行，退出码 3**，等用户停手 5 秒左右再重试。
3. 偏好屏不再被占用（全屏退出 / 窗口关闭 / 焦点回到另一屏）→ 下次调用**自动切回偏好屏**，无需手动改配置。
4. 仅光标扫过偏好屏（前台还在另一块屏、没点新窗口）不算占用，不会来回跳屏。
5. 自动化自己启动的进程（`launch`）/自动化窗口登记为 owned，不算用户窗口；用户自己开的窗口不算 owned、也不会被跨屏搬走。自动化自己注入的键鼠记时间戳，不算用户活动。
6. `auto_switch=false` 或加 `--no-switch`：固定用偏好屏（旧版行为）。
7. MCP 服务器每次 `tools/call` 前都重新解析（长驻进程也能自动切换）；CLI 每次进程启动时解析。
8. **不搬用户窗口**：自动切换模式下 `auto_move` 只作用于自动化自己的窗口（owned）；用户窗口在另一块屏时本次「跟随目标窗口」，把围栏临时套到目标窗口所在屏（stderr 有提示），不会在两块屏间跳来跳去。只有固定屏模式（`--no-switch` / `auto_switch=false`）或 `screen --move-window` 才会搬用户窗口。

**隔离模式下命令行为变化**：

| 场景 | 行为 |
|---|---|
| `tree/find/act -w/-pid/--hwnd` 窗口不在当前生效屏 | 自动切换模式：**不搬窗口**，本次跟随目标窗口所在屏（stderr 提示）；固定屏模式：自动搬到偏好屏（`--no-move` 则退出码 3） |
| 不传窗口参数、前台窗口在用户正在用的屏 | 直接拒绝（退出码 3），不会把你正在用的窗口当目标 |
| `act --action click/setvalue/toggle` 能走 UIA pattern | 不动鼠标不切前台，另一块屏完全不受影响 |
| 必须坐标点击 / `type` / `key` | 等用户空闲（`yield_ms`）→ 切前台 → 操作 → 还原光标和原前台窗口（最长等 `yield_wait_ms`，超时退出码 3）|
| `--uia-only` 严格模式遇到不支持 pattern 的控件 | 拒绝（退出码 3），绝不注入键鼠 |
| 自动切换判定两块屏都在被使用 | 退出码 3，本次未执行；1~2 秒后重试 |
| `launch` 不带 `-w` | 尽力按新进程 pid 找到窗口并搬过去，并登记该 pid；拿不到 pid 时窗口可能留在主屏，建议配 `-w` |

**边界**：Windows 每个会话只有一个鼠标指针和一个前台焦点，本功能是「专用屏围栏 + 自动换屏 + 礼让 + 还原」，
不是第二套独立键鼠。用户在自动化屏上亲手操作时会触发自动切换把自动化挪去另一块屏；
若两块屏都在被使用则直接让路（退出码 3）。按键注入走 Unicode SendInput（`_send_unicode`），不覆盖剪贴板。

---

## `mcp` — 以 MCP 服务器运行

```bash
run.py mcp
```

stdin/stdout 上跑换行分隔 JSON-RPC（协议 `2024-11-05`），不打印任何日志到 stdout。
挂载方式见 [mcp-setup.md](mcp-setup.md)。

---

## 组合技：批量任务直接调包，别反复起进程

每次 CLI 调用要重启 Python + 重建 COM 连接（首次 1~3s，之后约 0.6s）。要做几十步操作时，
**写一个 Python 脚本 import 包，一次连接跑完**：

```python
import sys
sys.path.insert(0, r"C:/Users/86158/.workbuddy/skills/ui-agent/scripts")

from uiagent.uia import UIA, match_window
from uiagent import actions as A
from uiagent.render import to_text

uia = UIA()
win = match_window("记事本")                      # 失败返回 None
nodes = uia.walk(uia.element_from_hwnd(win["hwnd"]), max_depth=6, max_nodes=1200)
print(to_text(nodes, drop_empty=True))            # 就是 CLI 那套输出

btn = next(n for n in nodes if n.name == "保存" and n.role == "Button")
print(A.invoke(btn.el))                           # -> invoked

edit = next(n for n in nodes if n.role == "Edit")
print(A.set_value(edit.el, "中文也行"))            # -> value_set
```

常用接口：

| 调用 | 作用 |
|---|---|
| `UIA(timeout_ms=2000)` | 建连接 |
| `match_window(title=None, pid=None, hwnd=None)` | 找窗口，返回 dict（`hwnd/title/pid/rect/minimized`） |
| `top_windows(visible_only=True)` | 列窗口 |
| `uia.element_from_hwnd(hwnd)` | 句柄 → 元素 |
| `uia.walk(el, max_depth, max_nodes, raw, visible_only)` | 遍历出 `Node` 列表 |
| `uia.find_all(nodes, name, auto_id, role, contains)` | 搜节点 |
| `A.invoke / set_value / toggle / expand / focus / click_mouse(el)` | 动作，返回状态字符串 |
| `A.type_text(s)` / `A.send_keys(spec)` / `A.activate_hwnd(hwnd)` / `A.launch(target, wait)` | 键鼠与启动 |
| `A.actions_of(el)` | 该元素支持哪些动作 |
| `to_text(nodes, show_rect, drop_empty)` / `to_json(nodes)` / `diff(a, b)` | 渲染 |

CLI 适合探索和单步调试；**批量生产任务一律写脚本调包**，快 5~10 倍。


## 安全操作与条件等待

### v1.4 操作验证

运行 `python scripts/tests/demo_form.py`，保留默认输入，在另一个终端依次预演、提交并等待旧提示消失。

```powershell
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --dry-run
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --uia-only --expect "Hello, hello" --expect-timeout 5
python scripts\run.py wait -w "^UIAgent Demo$" --name "(waiting)" --disappear --timeout 5
```

预演和等待只读取 UIA。`--unique` 要求唯一窗口和唯一控件，树被截断时拒绝执行。`--expect` 等待同一窗口中新出现的可见控件全名。超时表示结果未确认，请先读取状态再决定是否重试。旧命令保留原有匹配顺序。

- `wait` 可用 `--window`、`--pid`、`--hwnd` 等待窗口，或加 `--name`、`--auto-id`、`--role` 等待控件。`--visible` 排除离屏控件，`--disappear` 等待不再匹配。控件消失需要完整非空树，窗口关闭不能证明控件状态。
- `wait --timeout` 和 `act --expect-timeout` 以秒为单位，默认 10。控件等待订阅 UIA 事件，每 750 ms 内复查一次，订阅不可用时每 200 ms 复查，单次 UIA 调用可能超过等待预算。`act --timeout` 仍为 COM 毫秒数。
- `--unique` 和 `--dry-run` 在原位读取窗口，不自动跨屏移动或还原。`--exact` 同时约束名称与自动化 ID。预演不保证控件支持请求的动作。
- 新增 `ui_wait` 使用 `wait_timeout`。`ui_act` 对应 `dry_run`, `unique`, `exact`, `expect`, `expect_timeout`。若预期提示在操作前已可见，工具会拒绝执行。
