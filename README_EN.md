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
# Link this repo into every installed host (workbuddy / opencode / claude / codex / cursor / trae)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1

# or only selected hosts / copy instead of junction
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets claude,codex
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets cursor -Copy
```

Default skill directories: `%USERPROFILE%\.workbuddy\skills\ui-agent`, `%USERPROFILE%\.config\opencode\skills\ui-agent`,
`%USERPROFILE%\.claude\skills\ui-agent`, `%USERPROFILE%\.codex\skills\ui-agent`, `%USERPROFILE%\.cursor\skills\ui-agent`, `%USERPROFILE%\.trae-cn\skills\ui-agent`.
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

## Limitations

- Windows has **one cursor, one keyboard, one foreground focus per session**. This tool minimizes interference
  (UIA patterns first, screen fence, restore focus/cursor) but cannot provide a second independent input channel.
- Elevated (admin) windows are blocked by UIPI; run the tool elevated to read them.
- Chromium/Electron apps expose only the shell by default; start them with `--force-renderer-accessibility` or use CDP/Playwright for web content.
- Custom-drawn UIs (DirectX games, some skinned apps) have no UIA tree.
- Auto-switch is heuristic (fullscreen rect, known media-player process names, foreground window, input activity); use `--no-switch` / `--auto-switch off` if needed.

## Privacy

No network access, no telemetry. `runtime.json` stays local and only stores window handles, PIDs, truncated titles, and timestamps.

## Related projects

Reading the UI as an accessibility tree for agents is not new — these projects explore the same space and we thank them:

| Project | Form | Difference |
|---|---|---|
| [CursorTouch/Windows-MCP](https://github.com/CursorTouch/Windows-MCP) | MCP server, UIA + optional screenshots | This project is CLI + MCP + Agent Skill in one; adds dual-monitor isolation / auto-switch and physical-input yielding & restoration |
| [microsoft/UFO](https://github.com/microsoft/UFO) | Microsoft's Windows GUI agent research framework | This project is lighter: Python stdlib + comtypes, no model, no telemetry |
| [shanselman/FlaUI-MCP](https://github.com/shanselman/FlaUI-MCP) · [sbroenne/mcp-windows](https://github.com/sbroenne/mcp-windows) | C# / UIA MCP servers | This project is Python; one entry point is CLI and Skill at once |
| [AmrDab/clawdcursor](https://github.com/AmrDab/clawdcursor) | Cross-platform (accessibility + OCR) MCP | This project focuses on Windows UIA, no OCR / vision dependency |
| [pywinauto](https://github.com/pywinauto/pywinauto) · [Python-UIAutomation-for-Windows](https://github.com/yinkaisheng/Python-UIAutomation-for-Windows) | Python UIA libraries | This project does not wrap them; it calls UIA directly via comtypes with pattern-first actions and a screen fence |
| [bytedance/UI-TARS-desktop](https://github.com/bytedance/UI-TARS-desktop) | Screenshot + vision-model route | Different route: no screenshots, no vision tokens |

The code here was written from scratch and **does not copy source code from the projects above**; runtime dependencies are only the Python standard library and `comtypes` (MIT).

## Inspiration & Acknowledgements

- **Inspiration**: the idea started from Apple's macOS / iOS **accessibility tree for blind users** — a screen reader
  (VoiceOver) does not "look" at the screen; it reads the UI as a structured tree of roles, names and states so that
  blind users can operate a computer precisely. AI agents should read the UI the same way, so we turned Windows
  UI Automation into compact text plus stable targeting by name / role / automation id instead of guessing pixels from screenshots.
- **Thanks**: to the Windows UI Automation and Python open-source community (pywinauto,
  Python-UIAutomation-for-Windows, Windows-MCP and others) for exploring desktop automation. The `scripts/` here are an
  independent implementation that only depends on the Python standard library and `comtypes`.

## Citation & Copyright

- **Copyright**: © 2026 lzx8922. Released under the [MIT License](LICENSE); you may use, modify and redistribute it
  (including commercially) **provided you keep the original copyright notice and license text** (see `LICENSE` and [`NOTICE.md`](NOTICE.md)).
- **No plagiarism**: do not strip or rewrite attribution / copyright notices and present this project — its code,
  docs or core design (UIA text-tree targeting, dual-monitor isolation & auto-switch, physical-input yielding and
  restoration) — as your own original work for papers, competitions, project applications or software-copyright registration.
  Link back to this repository when you reference it.
- **Cite**: use GitHub's "Cite this repository" (`CITATION.cff`) or:

  > lzx8922. (2026). *ui-agent: Windows UI Automation as text for AI agents* (Version 1.2.0) [Computer software]. https://github.com/lzx8922/ui-agent

## Contributing & License

PRs and issues are welcome — see [`CONTRIBUTING.md`](CONTRIBUTING.md). Licensed under the MIT License — see [`LICENSE`](LICENSE). Copyright, anti-plagiarism and citation info: [`NOTICE.md`](NOTICE.md), [`CITATION.cff`](CITATION.cff).
