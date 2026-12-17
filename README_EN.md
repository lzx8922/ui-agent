# ui-agent

[![tests](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lzx8922/ui-agent)](https://github.com/lzx8922/ui-agent/releases)

**Let AI agents read and operate the Windows desktop as text — no screenshots, no pixel guessing.**

`ui-agent` is built on Windows **UI Automation (UIA)**: it dumps any desktop app's control tree as compact text,
locates controls by name / role / automation id / path, and acts on them through the controls' own UIA patterns
(Invoke, Value, Toggle, Expand, Select) — with mouse/keyboard fallback only when a control has no pattern.

It works as **three things at once**:

- an **Agent Skill** (`SKILL.md` + `scripts/`) installable into Claude Code, Codex CLI, opencode, Cursor, WorkBuddy;
- a standalone **CLI** (`python scripts/run.py ...`);
- an stdio **MCP server** exposing 9 `ui_*` tools.

```
$ python scripts/run.py tree -w "Notepad" -d 4 --compact
window='Notepad' hwnd=0x00010680 pid=2348 nodes=152 walk=982ms
#0 Pane 'Notepad'
  #1 TitleBar 'Notepad'
    #3 Button 'Minimize'
    #4 Button 'Maximize'
  #7 Document 'Text editor'
  #9 MenuBar ''
    #10 MenuItem 'File'
```

## Features

- **Read**: `windows`, `tree`, `find`, `diff`, `watch`.
- **Act**: `act` (`click` / `focus` / `toggle` / `expand` / `collapse` / `setvalue` / `info`), pattern-first.
- **Input**: `type` injects Unicode text via `SendInput` (CJK, symbols, newlines; clipboard untouched);
  `key` supports `^s`, `%{F4}`, `{ENTER}`, `+{TAB}`, etc.
- **Multi-monitor isolation + auto-switch (v1.2)**:
  - Per-Monitor v2 DPI awareness, so coordinates stay physical pixels on mixed-DPI setups.
  - Target windows are kept on the effective automation monitor; user-opened windows are never dragged across
    monitors — if the target lives on the other monitor, the guard follows that monitor for this call.
  - Before any physical mouse/keyboard input, waits for the user to be idle, then restores cursor and foreground window;
    `--uia-only` forbids all physical injection.
  - **Auto-switch**: when the user takes over the preferred monitor (fullscreen video, media-player window,
    foreground user window), automation moves to the other monitor and returns automatically once it is free.
    If both monitors are busy, commands yield with exit code 3. Auto-switch **never moves user windows**:
    if the target window is on the other monitor, the guard follows that monitor for the call instead.
- **MCP server**: stdio JSON-RPC, 9 `ui_*` tools; re-resolves config and monitor state before every `tools/call`.
- **Small dependency footprint**: Python stdlib + `comtypes`; no network, no telemetry, no background service.

## Requirements

- Windows 10 (1703+) / Windows 11, desktop session
- Python 3.9+
- `comtypes>=1.4`
- Windows PowerShell 5.1+ (only for `scripts/*.ps1`)

## Quick start

```powershell
git clone https://github.com/lzx8922/ui-agent.git
cd ui-agent
python -m pip install -r requirements.txt

python scripts\run.py windows
python scripts\run.py --version

# Read -> locate -> act -> verify
python scripts\run.py tree -w "Notepad" -d 4 --compact
python scripts\run.py act -w "Notepad" --name "Maximize" --action click
```

Or run the bootstrap script (finds Python, installs `comtypes`, smoke-tests; `-SelfTest` runs the end-to-end demo):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 -SelfTest
```

## Install as an Agent Skill

```powershell
# Link this repo into every installed host (workbuddy / opencode / claude / codex / cursor)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1

# or only selected hosts / copy instead of junction
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets claude,codex
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets cursor -Copy
```

Default skill directories: `%USERPROFILE%\.workbuddy\skills\ui-agent`, `%USERPROFILE%\.config\opencode\skills\ui-agent`,
`%USERPROFILE%\.claude\skills\ui-agent`, `%USERPROFILE%\.codex\skills\ui-agent`, `%USERPROFILE%\.cursor\skills\ui-agent`.
Start a new session after installing.

## As an MCP server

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

Tools: `ui_windows`, `ui_tree`, `ui_find`, `ui_act`, `ui_type`, `ui_keys`, `ui_launch`, `ui_snapshot`, `ui_diff`.
See [`references/mcp-setup.md`](references/mcp-setup.md) for host-specific config snippets and verification.

## Configuration

Config file: `%USERPROFILE%\.uiagent\config.json` (override with env var `UIAGENT_CONFIG`). See [`config.example.json`](config.example.json).

| Key | Default | Meaning |
|---|---|---|
| `screen` | `null` | Isolation: `null` off; `"auto"` prefer non-primary; `"primary"` / `"secondary"` / `"1"` / `"2"` |
| `auto_switch` | `true` | Automatically move to the other monitor when the user occupies the preferred one, and back when free |
| `occupy_idle_ms` | `5000` | Real user input within this window counts as "actively using that monitor" |
| `auto_move` | `true` | In fixed-screen mode, move target windows onto the preferred monitor; auto-switch mode only moves automation-owned windows, never user windows |
| `yield_ms` | `350` | Yield while the user had real input within this window |
| `yield_wait_ms` | `1200` | Max yield wait before exiting with code 3 |
| `restore_focus` | `true` | Restore previous foreground window after physical input |
| `restore_cursor` | `true` | Restore cursor position after mouse clicks |
| `uia_only` | `false` | Strict mode: no mouse/keyboard injection at all, UIA patterns only |

Runtime state lives next to it in `runtime.json` (`owned_windows`, `owned_pids`, `last_self_input`) and can be deleted at any time.

```powershell
python scripts\run.py screen                      # monitors, preferred/effective screen, occupancy reasons
python scripts\run.py screen --set auto           # prefer non-primary + auto-switch
python scripts\run.py screen --set primary        # prefer primary + auto-switch
python scripts\run.py screen --auto-switch off    # pin to preferred screen
python scripts\run.py screen --off                # disable isolation
```

## Tests

```powershell
python scripts\tests\test_autoswitch.py   # pure-logic tests on synthetic monitors, runs on single-monitor CI
python scripts\tests\selftest.py          # end-to-end test with a native demo window (needs a desktop session)
```

## GitHub automation (bots)

Included workflows (all use the built-in `GITHUB_TOKEN`, no third-party app or PAT required):

- `ci.yml` — runs compile check, auto-switch tests and CLI smoke test on every push / PR.
- `dependabot.yml` — weekly PRs for `requirements.txt` and GitHub Actions updates.
- `dependabot-auto-merge.yml` — optional: queue patch-level Dependabot PRs for auto-merge.
- `release.yml` — on push to `main` (or manual `Run workflow` with `patch` / `minor` / `major`):
  bumps the version in `__init__.py` / `mcp_server.py` / `SKILL.md` as `github-actions[bot]`,
  runs tests, builds `ui-agent-<version>.zip`, creates tag `v<version>` and a GitHub Release with generated notes.

Enable `Settings → Actions → General → Workflow permissions → Read and write permissions` once after creating the repo.

## Limitations

- Windows has **one cursor, one keyboard, one foreground focus per session**. This tool minimizes interference
  (UIA patterns first, screen fence, restore focus/cursor) but cannot provide a second independent input channel.
- Elevated (admin) windows are blocked by UIPI; run the tool elevated to read them.
- Chromium/Electron apps expose only the shell by default; start them with `--force-renderer-accessibility` or use CDP/Playwright for web content.
- Custom-drawn UIs (DirectX games, some skinned apps) have no UIA tree.
- Auto-switch is heuristic (fullscreen rect, known media-player process names, foreground window, input activity); use `--no-switch` / `--auto-switch off` if needed.

## Privacy

No network access, no telemetry. `runtime.json` stays local and only stores window handles, PIDs, truncated titles, and timestamps.

## Contributing & License

PRs and issues are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md). Licensed under the MIT License — see [`LICENSE`](LICENSE).
