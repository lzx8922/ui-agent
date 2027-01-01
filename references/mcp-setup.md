# 把 ui-agent 挂成 MCP 服务器

CLI 和 MCP 是**同一套能力的两种入口**，不挂 MCP 也能完整使用。挂载只在两种情况下值得：
模型要反复调十几次以上、或者宿主不方便执行 shell。

服务端启动方式（所有宿主都一样）：

```bash
python -X utf8 "<SKILL_DIR>/scripts/run.py" mcp
```

它是 stdio MCP：**只吃 stdin、只写 stdout**，任何日志都会污染协议。
协议版本 `2024-11-05`，暴露 11 个工具：

| 工具 | 参数 | 作用 |
|---|---|---|
| `ui_handoff` | 无 | 暂停并交给用户处理验证或授权 |
| `ui_windows` | `all?` | 列顶层窗口 |
| `ui_tree` | `window/pid/hwnd?`, `since?`（指定 hwnd 后传 start 或上次游标）, `wait_change?`（已有游标时等待 0–15 秒）, `depth?`, `max_nodes?`, `rect?`, `compact?`, `json?`, `raw?` | 读控件树 |
| `ui_find` | `text?`, `auto_id?`, `role?`, `exact?`, `window?` | 搜控件 |
| `ui_act` | `action`, `window/pid/hwnd?`, `index/path/name/auto_id/role`, `text?`, `exact?`, `unique?`, `dry_run?`, `expect?`, `expect_timeout?` | 操作或预演。expect 等待同窗口新出现的可见控件全名 |
| `ui_wait` | `window/pid/hwnd?`, `name/auto_id/role?`, `exact?`, `visible?`, `disappear?`, `wait_timeout?` | 只读等待，默认 10 秒 |
| `ui_type` | `text`, `window/pid/hwnd?` | 输入文字 |
| `ui_keys` | `keys`, `window/pid/hwnd?` | 发按键 |
| `ui_launch` | `target`, `window?`, `wait?` | 启动并等窗口 |
| `ui_snapshot` | `window?`, `save` | 存快照 |
| `ui_diff` | `before`, `after` | 比快照 |

调用时 **不传 window 系列参数就用前台窗口**，和 CLI 一致。

> 返回值是**纯文本**（不是 JSON）。这是故意的：文本直接进上下文，不用再序列化一遍，
> 也省掉模型解析 JSON 的 token。出错时返回 `ERROR: <类型>: <消息>` 且 `isError=true`，
> 模型能自己看懂并纠正。

**路径说明**：下面配置里的 `<SKILL_DIR>` 换成你机器上 skill 的实际目录（例如
`C:/Users/you/ui-agent`，或安装后的 `C:/Users/you/.claude/skills/ui-agent`），
JSON 里统一用正斜杠 `/`，避免反斜杠转义写错。`python` 不在 PATH 时换成解释器的绝对路径
（可用 `scripts/bootstrap.ps1` 问出你机器上可用的 Python 路径）。

---

## WorkBuddy

编辑 `%USERPROFILE%\.workbuddy\mcp.json`（**注意是 `mcp.json`，不是 `.mcp.json`**）：

```json
{
  "mcpServers": {
    "uiagent": {
      "command": "python",
      "args": [
        "-X", "utf8",
        "<SKILL_DIR>/scripts/run.py",
        "mcp"
      ]
    }
  }
}
```

文件不存在就新建；已存在就**合并**进 `mcpServers`，别覆盖别的服务器。
改完之后去连接器管理页的「自定义连接器」入口，找到新出现的 `uiagent` 点「信任」，再新开一个会话。

---

## Claude Code

命令行加（推荐，最省事）：

```bash
claude mcp add uiagent -- python -X utf8 "<SKILL_DIR>/scripts/run.py" mcp
```

或写进项目根目录的 `.mcp.json` / 用户级配置：

```json
{
  "mcpServers": {
    "uiagent": {
      "command": "python",
      "args": ["-X", "utf8", "<SKILL_DIR>/scripts/run.py", "mcp"]
    }
  }
}
```

---

## Codex CLI

编辑 `~/.codex/config.toml`：

```toml
[mcp_servers.uiagent]
command = "python"
args = ["-X", "utf8", "<SKILL_DIR>/scripts/run.py", "mcp"]
```

Windows 路径在 TOML 里建议用正斜杠 `/`（反斜杠是转义字符）。

---

## opencode

编辑 `~/.config/opencode/opencode.json`（不同版本可能是 `mcp.<name>` 或 `mcp.servers.<name>`，
**跟随你机器上已有配置的层级**，不要混用）：

```json
{
  "mcp": {
    "servers": {
      "uiagent": {
        "type": "local",
        "command": [
          "python",
          "-X", "utf8",
          "<SKILL_DIR>/scripts/run.py",
          "mcp"
        ],
        "enabled": true
      }
    }
  }
}
```

注意 opencode 的 `command` 是**一个数组**（可执行文件 + 参数），不是 `command`/`args` 两个字段。

---

## Cursor / 其他支持 MCP 的宿主

认这三件事就够了：

1. **transport** = `stdio`
2. **command** = `python`（或解释器绝对路径）
3. **args** = `["-X", "utf8", "<SKILL_DIR>/scripts/run.py", "mcp"]`

具体配置文件位置以宿主文档为准。不支持 MCP、但能跑 shell 的宿主：直接用 CLI，功能完全一样。

---

## 验证是否挂上了

**方法一：手测协议**（不依赖宿主，最快确认服务端本身没问题）：

```bash
printf '%s\n%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
  | python -X utf8 "<SKILL_DIR>/scripts/run.py" mcp
```

应该看到两行 JSON：第一行含 `"serverInfo":{"name":"uiagent","version":"1.3.0"}`，
第二行 `"tools"` 数组里有 11 个 `ui_*`。

**方法二：在宿主里看工具列表**。挂上之后 `ui_windows` 这类工具名应该出现在工具面板里。
没出现就依次查：JSON 语法 → 路径是否存在 → `python` 是否在宿主 PATH 里 → 是否点了「信任」/ 重启了宿主。

**方法三：让模型直接调一次**：

```
调用 ui_windows，把结果原样贴出来
```

能返回窗口列表 = 部署完成。

---

## 常见挂载失败原因

| 现象 | 原因 | 处理 |
|---|---|---|
| 宿主里完全看不到 `ui_*` 工具 | JSON 语法错 / 放错层级（多套了一层 `servers`） | 用 `python -m json.tool` 校验；对照宿主已有条目同层 |
| 看到工具但一调就断连 | `python` 不在宿主 PATH | 换成解释器绝对路径 |
| 一调就断连且无报错 | 服务端往 stdout 打了日志/警告 | 确认用的是 `run.py mcp`；comtypes 首次生成的提示走 stderr，正常 |
| 调 `ui_tree` 报 `缺少依赖 comtypes` | 依赖缺失 | 跑 `scripts/bootstrap.ps1` |
| 只有第一次能调，之后全超时 | 目标程序忙/卡死，或 COM 未释放 | 重试；确认目标窗口还活着 |

---

## 屏幕隔离、自动切换与 MCP

`run.py screen --set auto`（或 `--set primary` / `--set 2`）写入 `%USERPROFILE%\.uiagent\config.json`。
MCP 服务器（`run.py mcp`）在**每次 `tools/call` 前**都会重新读配置并解析当前生效屏（v1.2 起）：

- 目标窗口不在当前生效屏会被自动搬运（除非 `auto_move=false`），并登记为自动化窗口；
- 不传窗口参数且前台窗口在用户屏 → 返回 `ERROR: ...`（不会误碰用户窗口）；
- 物理键鼠仍走让路 / 还原；
- 自动切换判定「两块屏都忙」时本次调用返回 `ERROR: 自动切换：...`，稍后重试即可；
- `auto_switch` / `occupy_idle_ms` / `screen` 改动后，**下一次工具调用即生效**；只有升级代码本身才需要重启 MCP 进程。


### OpenCode 2 专用代理与人工接管（v1.6.0）

在技能根目录运行 `python scripts/setup_opencode.py`，重载 OpenCode 后选择 **ui-agent**。仅支持普通 JSON。安装器保留已有配置，若 `uia` 或 `ui-agent` 同名配置不同则停止。移除时只删除新增的 `agents.ui-agent` 和 `mcp.servers.uia`。

- 专用代理默认拒绝其他工具，只允许列窗口、读树、查找、等待、执行控件动作和人工接管。受限服务固定副屏、禁用模拟键鼠和抢焦点，要求唯一可见目标。普通代理的其他工具仍由各自权限控制。
- 遇可识别的验证提示时暂停。也可主动运行 `python scripts/run.py handoff`。本人处理后运行 `python scripts/run.py resume`，不会自动重放。检测依赖可见的 UIA 标签，有漏报和误报的可能。请勿用来绕过站点验证。
- `wait` 和 `watch` 订阅目标控件树的结构和属性变化，并定期复查。事件不可用时使用轮询。没有截图或 OCR 路径。
- 日志保存在配置同目录的 `audit.jsonl`，默认位于 `~/.uiagent`。只记录 UTC 时间、入口、命令、动作、已知执行方式和状态，约 512 KiB 时轮换，保留一份旧文件。宿主自身的日志和模型上下文另计。

设置环境变量 `UIAGENT_SAFE=1` 启动 MCP 可启用相同的服务端限制。只开放 `ui_windows`、`ui_tree`、`ui_find`、`ui_wait`、`ui_act`、`ui_handoff`。请另行限制宿主的其他工具，服务端无法阻止宿主另开终端。
