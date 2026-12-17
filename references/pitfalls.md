# 实战坑位

按"踩到就卡死"的严重程度排序。每条都给症状 + 判断方法 + 解法。

---

## 1. 坐标点击会点到别的窗口上（最高频翻车点）

`click_mouse` 的实现是：`SetForegroundWindow` → `SetCursorPos` → `mouse_event`。
它是**真实鼠标**，落在**屏幕最顶层那个窗口**上，不认"我想点哪个控件"。

**症状**：命令返回 `mouse_clicked`（看起来成功），但界面没反应，或者点到了别的程序里。

**判断**：动作返回 `mouse_clicked` 而不是 `invoked`，说明该控件没有 `InvokePattern`，
已经退到坐标点击了。

**解法按优先级：**

1. **换一个支持 Invoke 的控件点。** 很多界面上"按钮"有两层：外层容器（没有 pattern）
   和内层 `Button`（有 Invoke）。`find --role Button` 精确定位内层。
2. **键盘代替鼠标。** 焦点在输入框时 `{TAB}` 几次再 `{ENTER}`，比坐标点击稳得多。
3. **先强制前台，再点。** Windows 的前台锁定策略会让 `SetForegroundWindow` 静默失败
   （返回 0，窗口没真的到前面），这是**坐标点击最常见的失败原因**：

   ```bash
   python "<SKILL_DIR>/scripts/force_foreground.py" -w "目标窗口"
   # 成功打印 ok，失败打印 failed 并说明原因
   ```

   它用 `AttachThreadInput` 把当前线程挂到目标窗口的输入队列上，绕过前台锁定。
   `run.py activate` 只用 `SetForegroundWindow`，被拦住时会返回 `failed`。
4. **确认目标窗口没被遮挡**（见下条）。

---

## 2. 遮挡：窗口在前面 ≠ 控件可点

`SetCursorPos` 点的是屏幕坐标。如果目标窗口被另一个窗口压住一半，或上面浮着一个
`.ant-modal-wrap` / 遮罩层，鼠标就点在遮罩上。

**判断**：`tree --rect` 拿到目标矩形，再 `windows` 看有没有窗口的矩形与它重叠且更靠前。

**解法**：

- 把遮挡的窗口最小化或移开（`activate` 另一个窗口把它压下去）。
- 关掉遮罩：很多网页/Electron 弹层的遮罩层是独立顶层窗口，用 `windows` 找到它再关。
- 优先用 pattern 动作（不受遮挡影响）——这是本工具相对"截图点击"的核心优势。

---

## 3. 模态对话框是**独立顶层窗口**，不在主窗口的树里

点"删除"之后弹出"确认删除？"，它的"确定"按钮**不在主窗口的子树里**，
`tree -w "主窗口"` 永远找不到它。

**解法**：

```bash
python "$UI/scripts/run.py" windows          # 看是不是多了一个新标题的窗口
python "$UI/scripts/run.py" tree -w "确认删除" -d 3 --compact
```

**同进程的对话框**用 `--pid` 一次看全：

```bash
python "$UI/scripts/run.py" windows --json | grep <pid>
```

如果目标程序和自动化脚本在同一进程（自调用），窗口标题可能是空的——用 `--hwnd`。

---

## 4. 坐标系：rect 是 `left, top, right, bottom`，物理像素

- `Node.rect` / `--rect` 的四个数是 **`(left, top, right, bottom)`**，不是宽高。
  宽 = `right-left`，高 = `bottom-top`，中心 = `((left+right)/2, (top+bottom)/2)`。
- 屏幕绝对坐标，**原点是主显示器左上角**。
- 主显示器左边的副屏，`left` 是**负数**。多屏环境下不要假设 `>= 0`。
- 数值是**物理像素**。如果进程不是 DPI-aware，Windows 会把坐标虚拟化（缩放 150% 时
  差 1.5 倍），点过去就偏。`python.exe` 默认不声明 DPI 感知——真遇到偏移，
  用 `force_foreground.py`（内部先 `SetProcessDpiAwareness(2)`）。

---

## 5. Chromium 系只给半棵树（Chrome / Edge / Electron / WebView2）

这类程序的无障碍树是**按需惰性构建**的，UIA 客户端来了才现建，默认只开 basic 模式。

三种典型表现：

| 表现 | 说明 |
|---|---|
| 只读到窗口壳（1~3 个节点） | 惰性树还没建好。工具会自动等 400ms 重读一次 |
| 读到窗口壳 + 菜单，网页内容是空的 | basic 模式，网页内部不暴露 |
| 时好时坏（今天 352 个节点，明天 12 个） | 建树进度和首次访问时机有关，不稳定 |

**两条解法：**

```bash
# ① 完整无障碍模式（已开的实例不吃参数，必须新开一个）
msedge.exe --force-renderer-accessibility
chrome.exe  --force-renderer-accessibility

# ② 地址栏进 chrome://accessibility，勾上 Native accessibility
```

**WebView2 宿主（很多国产客户端内嵌网页）**同样适用：给宿主进程加
`--force-renderer-accessibility` 不一定有效，最稳的是走宿主自己的快捷键/API。

**判断该不该换方案**：如果要操作的是"网页里的 DOM"，直接上 CDP / Playwright，
别跟 UIA 较劲。UIA 的战场是"没有 API 的原生程序"。

---

## 6. `--index` 只活一次遍历

界面任何变化（列表刷新、提示弹出、页面切换）都会重新编号。
`#12` 上一秒是"保存"，下一秒可能是"取消"——照着旧索引点，就是随机点按钮。

**规则**：

- 一次 `tree` → 一个动作，这是安全的。
- 多个动作 → 每次动作前重新 `find` / 重新 `tree`。
- 要跨调用稳定：用 `--auto-id`（最稳）> `--path` > `--name`。
- `--path` 也会漂（插入了兄弟节点就错位），只是比 index 稳。

---

## 7. 最小化的窗口是空树

UIA 对最小化窗口几乎不暴露子节点。工具默认自动还原（`A.activate_hwnd` 调
`ShowWindow(SW_RESTORE)`），副作用是**窗口会弹到前台抢焦点**。

不想被打断 → `--no-restore`，但那样基本读不到内容。这是个二选一，没有两全。

---

## 8. 管理员权限的程序读不到（UIPI）

任务管理器、UAC 弹窗、部分安装器、服务控制面板：跑在更高完整性级别（IL）的进程里。
低 IL 的 UIA 客户端连不上——`element_from_hwnd` 返回空树，或直接超时。

这是 Windows 的 UIPI 隔离，**不是 bug，也没有用户态绕过**。
解法只有一个：用管理员权限跑本工具（管理员 cmd / PowerShell 里执行）。

---

## 9. `type` 依赖焦点与输入法；v1.1 起用 Unicode 注入，不碰剪贴板

v1.1 的 `type_text` 改为 **`SendInput` + `KEYEVENTF_UNICODE`** 逐码元注入（`_send_unicode`），
中文、符号、换行都直接打进当前焦点控件，**不写剪贴板**（旧版走剪贴板 + Ctrl+V 会冲掉用户复制的东西；
仅在 SendInput 被系统拦截时兜底回退到剪贴板粘贴）。

仍然要注意：

- 它打给**当前焦点窗口**。隔离模式会先核对目标窗口在自动化屏上、等用户空闲、
  用 `AttachThreadInput` 强切前台，输完把前台窗口还回去；用户正在自动化屏上操作的瞬间仍可能串键。
- 纯 ASCII 短串走 `keybd_event` 逐键（`_send_keys_raw`），**会被中文输入法截走**
  （输入法在中文态时键码可能进入组字窗口，实际出来的字不对）。要输入长文/中文优先 `setvalue`。
- 极少数老控件忽略 `WM_CHAR`/Unicode 注入（自绘、DirectInput 游戏），只能改用 `key` 的虚拟键或粘贴。

---

## 10. 自绘界面没有 UIA 树

DirectX 全屏游戏、部分国产软件的自绘皮肤、老版本 Qt（无 QAccessible 桥）、
Java Swing（未开 Java Access Bridge）：整棵树只有一个大 `Pane`。

**解法**：这类只能截图 + 视觉，或者用程序自己的快捷键/配置文件/命令行参数。
别浪费时间在 UIA 上。

WPS 是中间态：能读到窗口和主框架，内层控件偏少（Qt 的 UIA 桥只做了一半）。
够用就够用，不够就退回 `key` 发快捷键。

---

## 11. 虚拟列表 / 懒加载

长列表（几百条）通常只渲染可视区那十几项。**没滚到的项在树里根本不存在**，
不是"读不到名字"而是"没有这个节点"。

**解法**：先滚到大致位置（`key {PGDN}` 或滚动条 `setvalue`），再 `tree`。
不要试图一次读完 500 条——`-m 1200` 的上限就是防这个的。

---

## 12. 性能与超时

- 单次 COM 调用默认 2 秒超时（`--timeout` 可调）。目标程序卡死时报错而不是挂住。
- 遍历大窗口慢是正常的：Notepad 152 节点 / 约 1 秒，WPS 类 Qt 应用更慢。
- `-d 4 --compact` 通常能砍掉 80% 的节点和 70% 的时间。
- `--raw`（RawView）节点数大约翻倍，**只在 ContentView 缺东西时用**。
- `watch` 每轮都是完整遍历，`--interval 0.1` + 大窗口会吃满一个核。

**批量任务别调 CLI。** 每次 CLI 调用要重启 Python（约 0.6 秒，首次 COM 初始化 1~3 秒）。
几十步的操作写成一个 Python 脚本 import `uiagent`，一次连接跑完，快 5~10 倍。

---

## 13. 动作"成功"不等于"生效"

pattern 调用返回 `invoked` 只代表**系统接受了这次调用**，不代表程序真的做了事
（按钮可能是 disabled 的、可能被前置校验拦住、可能异步处理失败）。

**每次动作后必须验证**，两种方式：

```bash
# 方式一：动作里带 --then-tree
run.py act -w "登录" --name "登录" --action click --then-tree -d 4 --compact

# 方式二：快照 + diff（省 token，适合循环里用）
run.py tree -w "登录" --save a.json
run.py act  -w "登录" --name "登录" --action click
run.py tree -w "登录" --save b.json
run.py diff a.json b.json
```

`diff` 输出"界面无变化"时，别急着重试——先看这个控件是不是 `[disabled]`，
或者动作是不是落在了 `mouse_clicked` 上。

**名字是「包含即匹配」，点按钮要加 `--exact`**：`--name "Comment"` 会匹配到
"Close with comment" 这类名字更长的按钮（真实踩坑：在 GitHub PR 页想点「Comment」发评论，
结果点中「Close with comment」把 PR 关了）。操作前先 `find --exact` 确认唯一命中；
`[disabled]` 的按钮 `click` 会退化成坐标点击（`mouse_clicked`）——先刷新页面等状态就绪再点。

---

## 14. 前台锁定：为什么 `activate` 会返回 failed

Windows 只允许"当前拥有前台窗口的进程"把前台交给别人。你的脚本不是，
`SetForegroundWindow` 就被静默拒绝（返回 0），窗口不会真的到前面。

实测有效的绕过（`scripts/force_foreground.py` 已封装）：

```python
user32.ShowWindow(hwnd, 9)                    # SW_RESTORE
fg = user32.GetForegroundWindow()
tid_fg = user32.GetWindowThreadProcessId(fg, None)
tid_me = kernel32.GetCurrentThreadId()
user32.AttachThreadInput(tid_me, tid_fg, True)   # 挂到前台的输入队列
user32.BringWindowToTop(hwnd)
user32.SetForegroundWindow(hwnd)
user32.AttachThreadInput(tid_me, tid_fg, False)  # 一定要解挂
```

`AttachThreadInput` 之后本线程"继承"了前台的输入状态，前台锁定检查就过了。
**不解挂会造成输入队列粘连**，后续键盘行为异常。

---

## 15. 排查顺序（卡住时照这个走）

```
① run.py windows                      目标窗口在不在？标题对不对？
② tree -d 4 --compact                 树有没有内容？（≤3 节点 → 第 5 条）
③ find "关键词" --role Button          目标控件在不在？在哪个索引？
④ act --action info                   它能干什么？有没有 Invoke？
⑤ 动作返回 invoked？                    是 → ⑥  否 → 第 1 条（坐标点击风险）
⑥ diff 验证                            变了 → 成功；没变 → 控件 disabled / 被校验拦 / 异步失败
```

八成的失败发生在 ②（半棵树）和 ⑤（退到坐标点击）这两步。

---

## 16. 双屏隔离（`--screen` / `screen` 子命令）

**先认清 Windows 的边界**：一个登录会话只有**一个**鼠标指针、**一套**键盘、**一个**前台焦点。
不存在「第二套光标」。所以「让自动化只在一块屏上」≠「两边同时用键鼠完全互不干扰」——
本 skill 能做到的是：窗口围栏在自动化屏 + 不动鼠标的 UIA pattern + 物理键鼠前礼让并还原。

- **混合 DPI 坐标错位**：多屏缩放不同（例如 125% + 150%）时，进程若不声明
  Per-Monitor v2（`SetProcessDpiAwarenessContext(-4)`），高缩放屏会被系统虚拟化成
  逻辑坐标（缩放 150% 时坐标差 1.5 倍），和 UIA 的物理矩形对不上，点过去就偏。
  本工具在入口（`run.py` / `cli.main` / `mcp_server.py`）已声明；自己写 ctypes 调 UIA 也要先声明。
- **副屏在主屏上方/左方时坐标是负的**（例如主屏 `(0,0)-(1920,1080)`，正上方的副屏可能从 `(-320,-1440)` 这样的负坐标开始）。
  负坐标传给 `SetWindowPos`/`SetCursorPos` 合法；不要自己 `max(0, x)` 把它夹回主屏。
- **窗口最大化时搬屏**：先 `SW_RESTORE` → `SetWindowPos` → `SW_MAXIMIZE`；
  只 `SetWindowPos` 不动最大化窗口，会弹回原屏。
- **不要不带窗口参数就操作**：隔离开启时不传 `-w/--pid/--hwnd` 只允许“前台本来就在自动化屏”的窗口，
  否则退出码 3（不会误碰你主屏上正在用的窗口）。用 `windows --on-screen` 找目标。
- **退出码 3 不是崩溃**：含义是「让路/围栏拒绝，本次没执行」。原因在 stderr：
  用户正在操作（`yield_ms`/`yield_wait_ms`）、`--no-move` 且窗口在用户屏、`--uia-only` 遇到
  不支持 pattern 的控件。稍后重试或改用 UIA pattern；连续 3 次就别再重试。
- **`--uia-only` 真的零打扰**：只调用 Invoke/Value/Toggle/Selection/Expand，不移动光标不抢焦点，
  用户在另一屏随便敲都不会受影响；代价是自绘控件/只有坐标的区域直接报错（退出码 3）。
- **v1.2 自动切换**：偏好屏被用户占用（全屏窗口 / 视频播放器窗口 / 前台用户窗口）时，
  下次调用自动改用另一块屏；占用解除后自动切回。用户突然在某块屏全屏看电影，不用改配置。
- **退出码 3「两块屏都忙」**：偏好屏被占用，同时另一块屏也刚有真实键鼠输入（`occupy_idle_ms` 内）
  或全屏——脚本会直接让路。等 1~2 秒重试；别用 `--no-switch` 硬抢用户正在用的屏。
- **`--no-switch` 不是救命稻草**：它只是固定用偏好屏，硬件冲突还是存在；只在明确知道用户不在时用。
- **自己注入的键鼠不会被当成用户活动**：`actions.py` 每次注入后把时间戳写进 `~/.uiagent/runtime.json`
  的 `last_self_input`，`real_user_idle_ms()` 据此排除；`type`/`key`/坐标点击前后都会更新。
- **窗口在两块屏之间乱跳的根因（已修）**：自动切换模式下曾把「用户自己打开的窗口」误登记成 owned，
  下次生效屏一变就被当成自动化窗口搬到另一块屏。现在自动切换模式**不再把用户窗口登记 owned、也不跨屏搬它**：
  目标窗口在另一块屏时改为「跟随目标窗口」（stderr 打印 `跟随目标窗口 … → 本次自动化屏改为 [n]`），
  围栏临时套到那块屏。`owned` 只用于 `launch` 拉起的进程/自动化窗口与固定屏模式；
  `screen --move-window` 是唯一会主动搬用户窗口的命令（显式调用才搬）。
- **判定阈值**：全屏 = 窗口覆盖显示器面积 ≥ 97%（最大化窗口覆盖工作区约 94~96%，不算全屏）；
  「正在使用」= 真实输入在 `occupy_idle_ms`（默认 5000ms）内且光标或前台在该屏。
- **单屏环境**：自动切换自动退化为「固定偏好屏」，无副作用。
