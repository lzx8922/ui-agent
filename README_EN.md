# ui-agent

[![tests](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/lzx8922/ui-agent/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/lzx8922/ui-agent)](https://github.com/lzx8922/ui-agent/releases)

> **Language / 语言**：[中文](README.md) · **English**

**Let AI agents read and operate the Windows desktop as text — no screenshots, no pixel guessing.**

`ui-agent` is built on Windows **UI Automation (UIA)**: it dumps any desktop app's control tree as compact text,
locates controls by name / role / automation id / path, and acts on them through the controls' own UIA patterns
(Invoke, Value, Toggle, Expand, Select) — with mouse/keyboard fallback only when a control has no pattern.
It works as an **Agent Skill** (installable into Claude Code, Codex CLI, opencode, Cursor, WorkBuddy, etc.) and a
standalone **CLI / MCP server**.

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

$ python scripts/run.py act -w "Notepad" --name "Maximize" --action click
click -> Button 'Maximize' : invoked
```

## Why not screenshots

| | Screenshot + vision model | ui-agent (UIA text tree) |
|---|---|---|
| Coordinates | Estimated by the model, often off by tens of pixels | Exact rectangles from the system |
| Text | Depends on OCR; small / stylized text fails | Original control text, character-perfect |
| State | Can only "look at colors" | Hard properties like `[checked]` `[disabled]` `[focus]` |
| Actions | Simulated mouse, affected by occlusion / DPI / scrolling | Calls the control's own Invoke / Value / Toggle pattern first; works on background windows too |
| Cost | One image per step | A few hundred tokens per call, plain text |

Best for **desktop apps with no API and no CLI** (Win32, WinUI, UWP, WPF, WinForms, Electron shells, some Qt apps):
fill forms, click buttons, wait for dialogs, read results, batch operations. For in-page web DOM, use CDP / Playwright instead.

## Features

- **Read**: `windows` lists top-level windows; `tree` outputs an indexed control tree; `find` searches by text / role / automation id; `diff` compares snapshots; `watch` watches for UIA events with periodic rechecks.
- **Act**: `act` supports `click` / `focus` / `toggle` / `expand` / `collapse` / `setvalue` / `info`, **pattern-first** — only falls back to coordinate clicks when a control has no pattern.
- **Input**: `type` injects Unicode (CJK, symbols, newlines) via `SendInput`, without touching the clipboard; `key` supports `^s`, `%{F4}`, `{ENTER}`, `+{TAB}`, etc.
- **Multi-monitor isolation + auto-switch (v1.2)**:
  - Per-Monitor v2 DPI awareness, so coordinates stay physical pixels on mixed-DPI setups.
  - Target windows are kept on the automation monitor; user-opened windows are never dragged across monitors — if the target lives on the other monitor, the guard follows that monitor for the call.
  - Before any physical mouse/keyboard input, waits for the user to be idle, then restores cursor and foreground window; `--uia-only` forbids all physical injection.
  - **Auto-switch**: when the user takes over the preferred monitor (fullscreen video, media-player window, foreground user window), automation moves to the other monitor and returns automatically once it is free. If both monitors are busy, commands yield with exit code 3. In auto-switch mode **user windows are never moved** — if the target is on the other monitor, the guard follows that monitor instead.
- **Glass overlay (v1.5)** shows startup, activity, takeover and completion. Press Esc twice to pause while visible.
- **MCP server**: stdio JSON-RPC, 11 `ui_*` tools by default; re-resolves config and monitor state before every `tools/call`.
- **Agent Skill**: root `SKILL.md` is the model-facing manual and command reference; `scripts/install.ps1` links it into hosts with a directory junction in one command.
- **Small dependency footprint**: Python stdlib + `comtypes`; no network, no telemetry, no background service.

## Requirements

- **Windows 10 1703+ / Windows 11** (Per-Monitor v2 DPI awareness; older Windows 10 falls back)
- **Python 3.9+**
- `comtypes>=1.4` (generates the UIA type-library cache on first run)
- Install / bootstrap scripts: Windows PowerShell 5.1 or PowerShell 7

## Quick start

```powershell
git clone https://github.com/lzx8922/ui-agent.git
cd ui-agent
python -m pip install -r requirements.txt

# Environment check: if windows can be listed, it works
python scripts\run.py windows
python scripts\run.py --version
```

The first call has a 1–3 s `comtypes` type-library generation cost; later calls use the cache.

Bootstrap script (finds Python, installs `comtypes`, runs a smoke test; `-SelfTest` pops a demo window for end-to-end testing):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1 -SelfTest
```

## Common commands

### Wait for a tree change (v1.9.0)

After obtaining a baseline with `--since start`, use `tree --hwnd H --compact --since CURSOR --wait-change 2` or pass `wait_change=2` to MCP ui_tree with the same view and cursor. The default is immediate. The wait budget is at most 15 seconds. Notifications trigger fresh reads with timed fallback. SAME means the final view matched the baseline. Verify the intended outcome separately. [Benchmark](references/watch-benchmark.md)

### Incremental UIA trees (v1.8.0)

For repeated reads use `tree --hwnd H --compact --since start` or `ui_tree` with an explicit hwnd and since="start". Pass back the cursor from the previous response. FULL replaces the tree, DELTA replaces indexed lines and removes -# entries, SAME reuses the previous tree. Restart with start when context is lost. The cache stores digests for up to 32 snapshots, expires entries after 15 minutes and prunes on write. Every call still reads the current UIA tree. JSON, Markdown and file output are separate modes.

The optional CLI flag `--tokens` uses a prepared local tiktoken o200k_base vocabulary. See [measurements and reproduction steps](references/token-benchmark.md). In a four-read form test, response text plus tool arguments fell from 364 to 249 tokens. A single read costs more with a cursor. These numbers exclude conversation and protocol overhead.

### Control fingerprints (v1.7.0)

Run `act --hwnd H --name Submit --exact --remember --dry-run` on the demo form. Replace H with its current handle. Copy the returned token into `act --hwnd H --fingerprint TOKEN --dry-run`. Check the preview and the underlying record before executing in strict UIA or background mode. MCP uses the same `ui_act` tool with `remember`, `dry_run` and `fingerprint`.

The selector binds the window, process, view, role, class, name, automation ID and identified ancestors. Name-only controls require corroborating neighbors and a group. Confidence labels describe rules, not probabilities. A changed tree path sets `relocated=true`. Duplicate identities, incomplete trees and insufficient evidence stop the operation. Fingerprints do not confer permission or identify business records. Never retry by the old index.

### Restricted OpenCode 2 agent and human handoff (v1.6.0)

Run `python scripts/setup_opencode.py` in the skill directory, reload OpenCode and select **ui-agent**. The installer merges plain JSON and stops on conflicting names. To remove it, delete only the added `agents.ui-agent` and `mcp.servers.uia` entries.

- The dedicated agent allows only six tools for windows, tree, find, wait, act and handoff. The restricted service requires a secondary display and unique visible targets. It blocks focus and simulated input. Other agents retain their own tool permissions.
- Recognized verification prompts pause operations. You can also run `python scripts/run.py handoff`. Handle the prompt yourself, check the result and run `python scripts/run.py resume`. No actions are replayed. Visible UIA labels can yield missed detections or false positives. Never bypass verification.
- `wait` and `watch` subscribe to UIA structure and property changes, periodically recheck and fall back to polling. They use no screenshots or OCR.
- `audit.jsonl` beside the config (normally in `~/.uiagent`) stores UTC time, entry point, command, action, known input channel and status. It rotates at about 512 KiB with one backup. Host logs and model context are separate.

### Secondary monitor background mode (v1.5.1)

Enable with `python scripts/run.py screen --background on`. Use UIA patterns on an existing secondary window. `act --action setvalue` requires ValuePattern. Launch, restore, focus, moving windows and global input are blocked. Recent input (two seconds) blocks mutations. A missing secondary display never redirects work to the primary.

An app can still open dialogs or change focus. A foreground change across an action pauses automation. For independent input use a separate VM or session. `screen --background off` lifts the policy but keeps secondary display and strict UIA settings. `screen --preview-overlay` shows a five-second task card with sample Excel and screen 2 labels. Live activity bars respect Windows animation preferences. A temporary wait, a skipped action and a manual pause have distinct labels. Set `UIAGENT_HOST` to override host detection.


### Glass overlay and takeover in v1.5

With screen isolation on, run `python scripts/run.py windows` to preview startup, activity and completion. The signature is drawn directly on the surface. The click-through window follows monitor DPI, theme and transparency preferences. Windows may use a gradient fallback if blur is unavailable. Set `UIAGENT_HOST` to override the inferred host label. The app label uses the executable name, without the window title or typed text.

- Press Esc twice within one second while the overlay is visible to request a pause. Esc still reaches the foreground app. Sampling can miss short taps. Run `python scripts/run.py pause` from another terminal at any time.
- Check `paused` in `python scripts/run.py screen --json`. Inspect the current state before manually running `python scripts/run.py resume`. Processes sharing a configuration directory share the pause marker. Closing the overlay does not clear it. Already dispatched UIA actions and input batches cannot be recalled. Resume does not replay actions.
- A session mutex serializes mutating commands. Contention returns CLI code 3 or an MCP error. Avoid blind retries. The completion badge fades after about three seconds and indicates a returned call. Use `--expect` to verify the application outcome.


```powershell
# Standard loop: find window -> read tree -> locate -> act -> verify
python scripts\run.py windows
python scripts\run.py tree -w "Notepad" -d 4 --compact
python scripts\run.py find "Save" -w "Notepad" --role Button
python scripts\run.py act -w "Notepad" --name "Maximize" --action click
python scripts\run.py tree -w "Notepad" -d 4 --compact

# Set value / toggle / expand menu
python scripts\run.py act -w "Login" --name "Username" --action setvalue --text "alice"
python scripts\run.py act -w "Login" --name "Remember me" --action toggle
python scripts\run.py act -w "Main" --name "File" --action expand

# Type text and hotkeys (in isolation mode waits for idle, changes foreground, restores focus afterwards)
python scripts\run.py type "hello"
python scripts\run.py key "^s"
python scripts\run.py key "%{F4}"

# Launch and wait / activate / diff snapshots / watch changes
python scripts\run.py launch notepad.exe -w "Notepad"
python scripts\run.py activate -w "Title"
python scripts\run.py diff a.json b.json
python scripts\run.py watch -w "Title" --interval 0.5

# Dual-monitor isolation and auto-switch
python scripts\run.py screen
python scripts\run.py screen --set auto
python scripts\run.py screen --auto-switch on
python scripts\run.py windows --on-screen
```

For full arguments, output formats and edge cases see [`references/commands.md`](references/commands.md);
for real-world pitfalls see [`references/pitfalls.md`](references/pitfalls.md).

**Exit codes**: `0` success; `1` runtime error; `2` missing dependency / argument error; `3` guard yielded (not executed, retry later); `130` interrupted.

### Verify actions in v1.4

Run `python scripts/tests/demo_form.py` with the default input. In a second terminal, preview the action, submit once and wait for the old label to disappear.

```powershell
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --dry-run
python scripts\run.py act -w "^UIAgent Demo$" --name Submit --role Button --exact --unique --uia-only --expect "Hello, hello" --expect-timeout 5
python scripts\run.py wait -w "^UIAgent Demo$" --name "(waiting)" --disappear --timeout 5
```

Preview and wait only read UIA. `--unique` requires one window and one control and refuses truncated trees. `--expect` waits for a newly visible, exact control name in the original window. A timeout leaves the outcome unconfirmed. Check the current state before retrying. Existing commands retain their selection order.

## Install as an Agent Skill

The directory containing `SKILL.md` is the skill root. Link this repo into each host's skills directory with the script (junction, **one source, all hosts in sync**):

```powershell
# Link into every installed host by default: workbuddy / opencode / claude / codex / cursor / trae / antigravity / antigravity-cli / codebuddy / copilot / agents (uninstalled ones are skipped)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1

# Only selected hosts
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets claude,codex,opencode

# Copy instead of junction when a host does not accept junctions
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets cursor -Copy

# Remove the link (deletes only the link, not the source)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install.ps1 -Targets codex -Remove
```

| Host | Default skill directory |
|---|---|
| WorkBuddy | `%USERPROFILE%\.workbuddy\skills\ui-agent` |
| opencode | `%USERPROFILE%\.config\opencode\skills\ui-agent` |
| Claude Code | `%USERPROFILE%\.claude\skills\ui-agent` |
| Codex CLI | `%USERPROFILE%\.codex\skills\ui-agent` |
| Cursor | `%USERPROFILE%\.cursor\skills\ui-agent` |
| TRAE CN | `%USERPROFILE%\.trae-cn\skills\ui-agent` |
| Google Antigravity | `%USERPROFILE%\.gemini\config\skills\ui-agent` (App/IDE/CLI shared); CLI also reads `%USERPROFILE%\.gemini\antigravity-cli\skills\ui-agent` |
| CodeBuddy | `%USERPROFILE%\.codebuddy\skills\ui-agent` |
| GitHub Copilot | `%USERPROFILE%\.copilot\skills\ui-agent` |
| agents | `%USERPROFILE%\.agents\skills\ui-agent` |

Start a **new session** after installing (hosts generally scan skills at startup). You can also copy the whole repo into the corresponding directory and name it `ui-agent`.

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

Tools: `ui_windows` `ui_tree` `ui_find` `ui_wait` `ui_act` `ui_type` `ui_keys` `ui_launch` `ui_snapshot` `ui_diff` `ui_handoff`.
Host-specific config locations, opencode's array-style `command`, TOML syntax and verification: [`references/mcp-setup.md`](references/mcp-setup.md).

## Configuration

Config file: `%USERPROFILE%\.uiagent\config.json` (override the path with env var `UIAGENT_CONFIG`).
See [`config.example.json`](config.example.json); with no file the defaults below apply:

| Key | Default | Meaning |
|---|---|---|
| `screen` | `null` | Monitor isolation: `null` off; `"auto"` prefer non-primary; `"primary"` / `"secondary"` / `"1"` / `"2"` specify a preferred monitor |
| `auto_switch` | `true` | Automatically use the other monitor when the user occupies the preferred one, and switch back once free |
| `occupy_idle_ms` | `5000` | Real user input within this window counts as "actively using that monitor" |
| `auto_move` | `true` | In fixed-screen mode, move target windows onto the preferred monitor; in auto-switch mode only automation-owned windows are moved, never user windows |
| `yield_ms` | `350` | Yield while the user had real input within this window |
| `yield_wait_ms` | `1200` | Max yield wait before exiting with code 3 |
| `restore_focus` | `true` | Restore the previous foreground window after physical input |
| `restore_cursor` | `true` | Restore cursor position after mouse clicks |
| `uia_only` | `false` | Strict mode: no mouse/keyboard injection at all, UIA patterns only |
| `overlay` | `true` | Show the glass indicator |
| `overlay_ttl` | `120` | Seconds of no state update before the indicator auto-hides |

Runtime state lives next to it in `runtime.json`: `owned_windows` / `owned_pids` (windows touched and processes launched by automation, TTL 12 h) and `last_self_input` (timestamp of our own injected input, to distinguish real user input). Safe to delete — it rebuilds automatically.

CLI supports one-off overrides: `--screen auto|primary|1|2|off`, `--no-switch`, `--occupy-ms N`, `--uia-only`, `--no-yield`, `--yield-ms N`, `--wait-ms N`, `--no-move`, `--keep-cursor`, `--no-restore-focus`.

### Dual-monitor isolation & auto-switch at a glance

```powershell
python scripts\run.py screen                      # monitors, preferred/effective screen, occupancy reasons
python scripts\run.py screen --set auto           # prefer non-primary + auto-switch
python scripts\run.py screen --set primary        # prefer primary + auto-switch
python scripts\run.py screen --off                # disable isolation
python scripts\run.py screen --auto-switch off    # pin to preferred screen, no auto-switch
python scripts\run.py screen --set-occupy-ms 5000 # tune the "actively using" threshold
python scripts\run.py screen --overlay off        # disable the on-screen indicator (--overlay on to re-enable)
python scripts\run.py screen --set-overlay-ttl 180 # indicator auto-hide timeout (seconds)
python scripts\run.py screen --overlay-stop       # hide indicator immediately and stop the daemon
```

**Auto-switch decision** (recomputed before every call): the preferred monitor is considered occupied if any of the following holds → use the other monitor:
1. A non-automation fullscreen window (covering ≥ 97% of the monitor: fullscreen video / game / F11);
2. A video-player window (PotPlayer / VLC / MPV / MPC / Bilibili / iQiyi / Tencent Video / Youku / Douyin);
3. The current foreground window is a user window on the preferred monitor.

Once occupancy clears, the next call switches back to the preferred monitor. If the other monitor also has recent real input (cursor / foreground there) or is fullscreen, both monitors are "busy" → this call does nothing, exit code 3. Merely moving the cursor across does not count as occupancy, so it will not jump back and forth.

**User windows are never moved**: in auto-switch mode windows you opened yourself (e.g. a browser) are never dragged onto the automation monitor — when the target is on the other monitor, the call "follows the target window" and temporarily applies the guard to that monitor (noted on stderr). Only windows launched by `launch` / fixed-screen mode (`--no-switch`) are moved.

## Tests

```powershell
# Auto-switch / occupancy logic tests: synthetic data, no real dual-monitor needed, CI-safe
python scripts\tests\test_autoswitch.py
python scripts\tests\test_overlay.py
python scripts\tests\test_glass_control.py
python scripts\tests\test_background.py
python scripts\tests\test_input.py
python scripts\tests\test_operations.py

# End-to-end test: pops a native Win32 demo window and closes it automatically
python scripts\tests\selftest.py
```

## Known limitations

- **Windows has one mouse pointer, one keyboard and one foreground focus per login session.** This tool minimizes interference through pattern-first UIA, the screen fence, and restoring focus/cursor afterwards, but there is no second independent input channel.
- **UIPI privilege isolation**: elevated programs (Task Manager, UAC prompts, etc.) require running this tool as administrator to read them.
- **Chromium/Electron exposes only the shell by default**: in-page controls need `--force-renderer-accessibility` or CDP/Playwright.
- **Custom-drawn UIs (DirectX games, etc.) have no UIA tree**: use the app’s API, CLI or known shortcuts. There is no screenshot fallback.
- **Auto-switch is heuristic**: based on fullscreen windows, common media-player process names, foreground window and input activity; niche players may not be detected — control manually with `--no-switch` / `--auto-switch off`.
- Works only in a **Windows 10/11 desktop session**; no headless service sessions, Linux or macOS.

## Privacy

- This tool **does not access the network, upload anything, or collect telemetry**.
- `runtime.json` only records window handles, PIDs, truncated titles (first 80 chars) and timestamps locally, to distinguish automation windows from user windows; delete it any time.
- Typed text is injected only into the focused control via local `SendInput`, never through the clipboard. Incomplete sends report event counts. Check the field before retrying.

## Repository layout

```
ui-agent/
├─ SKILL.md                  Agent Skill entry (model-facing manual)
├─ README.md / README_EN.md  Project docs (中文 / English)
├─ LICENSE                   MIT
├─ NOTICE.md                 Copyright, anti-plagiarism, inspiration and citation notice
├─ CITATION.cff              Academic citation metadata (GitHub "Cite this repository")
├─ CHANGELOG.md / CONTRIBUTING.md
├─ config.example.json       Config template
├─ requirements.txt
├─ .github/
│  ├─ dependabot.yml               Dependabot checks pip / actions weekly and opens PRs
│  ├─ scripts/bump_version.py      Version sync script (3 places)
│  └─ workflows/
│     ├─ ci.yml                    Runs tests on every push / PR
│     └─ release.yml               Bot tags, creates a Release, uploads a zip
├─ scripts/
│  ├─ run.py                  Unified entry point (CLI + mcp subcommand)
│  ├─ mcp_server.py          stdio MCP server
│  ├─ force_foreground.py    Force foreground (bypass foreground lock)
│  ├─ bootstrap.ps1          Environment bootstrap
│  ├─ install.ps1            Multi-host install
│  ├─ tests/                 Self-tests
│  └─ uiagent/                Core code (uia.py / actions.py / screen.py / overlay.py / render.py / cli.py)
└─ references/               commands.md / mcp-setup.md / pitfalls.md
```

## Related projects

"Reading the UI as an accessibility tree for agents" is not new — these projects explore the same space and we thank them:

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

- **Inspiration**: the idea started from Apple's macOS / iOS **accessibility tree for blind users** — a screen reader (VoiceOver) does not "look" at the screen; it reads the UI as a structured tree of roles, names and states so blind users can operate a computer precisely. AI agents should read the UI the same way, so we turned Windows UI Automation into compact text plus stable targeting by name / role / automation id instead of guessing pixels from screenshots.
- **Thanks**: to the Windows UI Automation and Python open-source community (pywinauto, Python-UIAutomation-for-Windows, Windows-MCP and others) for exploring desktop automation. The `scripts/` here are an independent implementation that only depends on the Python standard library and `comtypes`.

## Citation & Copyright

- **Copyright**: © 2026 lzx8922. Released under the [MIT License](LICENSE); you may use, modify and redistribute it (including commercially) **provided you keep the original copyright notice and license text** (see [`LICENSE`](LICENSE) and [`NOTICE.md`](NOTICE.md)).
- **No plagiarism**: do not strip, hide or rewrite attribution / copyright notices and present this project — its code, docs or core design (UIA text-tree targeting, dual-monitor isolation & auto-switch, physical-input yielding and restoration) — in whole or in disguised form as your own original work for papers, competitions, project applications or software-copyright registration. Cite this repository when you reference it.
- **Academic citation**: use GitHub's "Cite this repository" (see [`CITATION.cff`](CITATION.cff)), or:

  > lzx8922. (2026). *ui-agent: Windows UI Automation as text for AI agents* (Version 1.9.0) [Computer software]. https://github.com/lzx8922/ui-agent

- **Software copyright**: the author reserves the right to apply for computer-software copyright registration for this project and its future versions, and to assert rights against plagiarism and unattributed use. Report unattributed use or plagiarism via GitHub Issues or [@lzx8922](https://github.com/lzx8922).

## Contributing

Issues and PRs are welcome. Please run `scripts\tests\test_autoswitch.py` before submitting; see [`CONTRIBUTING.md`](CONTRIBUTING.md) for details.

## License

MIT — see [`LICENSE`](LICENSE). Copyright, anti-plagiarism and inspiration: [`NOTICE.md`](NOTICE.md); academic citation format: [`CITATION.cff`](CITATION.cff).
