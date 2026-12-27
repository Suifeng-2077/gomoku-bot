# gomoku-bot

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-5FA04E?logo=nodedotjs&logoColor=white)
![Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows11&logoColor=white)
![License GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
[![CI](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml)

[简体中文](README.md) | English

> **An automated Gomoku bot for gomoku.com**: the Rapfi engine plus browser-driven clicks or a browser-free protocol client, wrapped in a Tkinter desktop GUI.

> [!WARNING]
> This project is for learning, research, single-player games against the site AI, and private-room testing with informed consent only. The gomoku.com Terms of Service prohibit AI, bots, and automated scripts in public online games. Using public matchmaking may get your account restricted or banned, and you assume that risk.

<a id="toc"></a>
## Table of Contents

- [Overview](#overview)
- [Screenshot](#screenshot)
- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [GUI Modes](#gui)
- [Single-Player Mode](#single-player)
- [Online Modes: Private Rooms and Public Matchmaking](#online)
- [Random Delay](#random-delay)
- [Command-Line Interface (CLI)](#cli)
- [Configuration and Parameters](#configuration)
- [Project Structure](#structure)
- [How It Works](#how-it-works)
- [Testing](#testing)
- [FAQ](#faq)
- [Limitations, Fair Play, and Terms of Service](#limitations)
- [License and Credits](#license)

<a id="overview"></a>
## Overview

`gomoku-bot` connects the open-source **Rapfi** engine to gomoku.com. It can play the site AI on the single-player page, host/join/self-test **private rooms with informed participants**, and run a Node.js protocol client without launching Chrome.

- **Standard 15×15 board**, playing either Black or White.
- **9 operating modes** across the browser and browser-free paths: single-player, private rooms, public matchmaking, and scripted self-tests.
- **Tunable playing strength**: thinking time, thread count, and engine strength.
- **Reproducible random delay**: the total time from “my turn started” to the click can be uniformly random or fixed, with an optional seed.
- **Desktop GUI**: live board, scrolling log, status line, automatic config save/restore, invite-link clipboard copy, and a one-click login window.

<a id="screenshot"></a>
## Screenshot

![GUI screenshot: browser single-player mode with a live board and log](docs/screenshot.png)

*Desktop GUI after a completed game in “浏览器·单人人机对战” (browser single-player vs the site AI), showing the live board, settings, and run log.*

<a id="features"></a>
## Features

- 🎯 **Single-player vs the site AI**: opens the gomoku.com single-player page, selects difficulty and side, reads the DOM board, asks Rapfi for a move, and clicks the intersection automatically.
- 🌐 **Online private rooms**: host from the browser or the browser-free protocol; the GUI copies the invite URL to the clipboard automatically. Join a friend's room from an invite URL.
- 🧪 **Private-room self-test**: a scripted weak opponent (the first empty point nearest the center) exercises the full flow without strangers.
- ⚙️ **Browser / browser-free paths**: the browser lane uses normal visible Chrome over CDP and DOM clicks; the browser-free lane uses Node.js 22 with native WebSocket and Socket.IO.
- ⏱️ **Random delay**: configurable range, fixed mode, and seed; engine thinking time counts toward the per-move wait budget.
- 🖥️ **Tkinter desktop GUI**: 9 modes in a dropdown, a live 15×15 canvas, log pane, start/stop controls, and saved configuration.
- 🔐 **Account login**: sign in once in the bot's dedicated Chrome profile and it is remembered next time. Cookies stay local and are never shipped in the repository.

<a id="requirements"></a>
## Requirements

| Component | Requirement | Notes |
|---|---|---|
| Operating system | **Windows 10/11** | Primary platform; browser discovery, Chrome profiles, and CDP launch logic are written for Windows |
| Python | **3.11+** (tested on 3.13) | GUI, controller, Rapfi wrapper, tests |
| Node.js | **22+** | The browser-free client uses the built-in `WebSocket`; no third-party npm packages |
| Google Chrome | Current stable | Browser modes open a real Chrome window driven via `--remote-debugging-port` and CDP |
| Python packages | `requirements.txt` | `playwright`, `py7zr`, `pytest` |

<a id="installation"></a>
## Installation

Run these commands from PowerShell at the repository root:

```powershell
git clone https://github.com/Suifeng-2077/gomoku-bot.git
cd gomoku-bot
python -m pip install -r requirements.txt
python scripts/setup_engine.py
```

`setup_engine.py`:

1. Downloads `Rapfi-engine.7z` from the official Rapfi release `250615` (36,786,619 bytes, about 35 MiB).
2. Verifies its SHA-256 and extracts it under `engines/rapfi/`.
3. Picks the first available Windows build in AVXVNNI → AVX2 → SSE order and copies it to `engines/rapfi/pbrain-rapfi.exe`.

Rapfi is licensed under GPL-3.0 and its binaries are **not bundled** in this repository. The first installation needs network access to the GitHub release. If the engine is already installed the download is skipped; pass `--force` to reinstall.

Optional: copy the example configuration, which presets “browser single-player / extreme / Black / 4 threads”:

```powershell
Copy-Item gui_config.example.json gui_config.json
```

<a id="quick-start"></a>
## Quick Start

```powershell
# Launch the desktop GUI
python -m gomoku_bot.gui
```

On Windows you can also double-click `start_gui.bat` or `启动五子棋机器人.bat`.

For a first run:

1. If you copied the example config, the GUI preselects **浏览器·单人人机对战** (browser single-player). Without it, the built-in default mode is **浏览器·公开匹配（游客）** (browser public matchmaking as a guest) — note the fair-play and ToS risk.
2. Choose difficulty and side, then click **▶ 开始** (Start).
3. To play with an account, click **登录账号** (Log in) at the top first, complete login once, then return and start. Without login, single-player still works as a guest.

<a id="gui"></a>
## GUI Modes

The GUI provides a mode dropdown, settings form, live board, log pane, Start / Stop / Clear log buttons, and a **登录账号** (Log in) button. When you click Start, the configuration is validated and saved to the local `gui_config.json`, then restored on the next launch.

| # | GUI label | CLI subcommand | Behavior |
|---|---|---|---|
| 1 | `浏览器·单人人机对战` | `single` | Normal Chrome opens the single-player page; choose difficulty/side and play the site AI |
| 2 | `浏览器·公开匹配（游客）` | `browser-public` | Browser joins public matchmaking as a guest; plays real people via DOM clicks |
| 3 | `浏览器·私人房开房` | `browser-host` | Browser creates a private room, generates and auto-copies an invite URL, and waits |
| 4 | `浏览器·加入私人房` | `browser-join` | Joins a private room from an invite URL and plays via browser clicks |
| 5 | `浏览器·自测（私人房）` | `browser-selfplay` | Browser hosts a private room; a scripted browser-free client joins as the opponent |
| 6 | `无浏览器·公开匹配（游客）` | `public` | Node protocol client joins the public queue without Chrome |
| 7 | `无浏览器·自测（私人房）` | `selfplay` | Two protocol clients enter one private room; the second is a scripted opponent |
| 8 | `无浏览器·私人房开房` | `host` | Node protocol client creates a private room and prints the invite URL |
| 9 | `无浏览器·加入私人房` | `join` | Node protocol client joins a private room from an invite URL |

> **What does “browser-free” mean?** It means Chrome is not launched: Node.js connects directly to gomoku.com over Socket.IO/WebSocket. It is not Playwright's headless Chromium. Browser modes always open a visible, normal Chrome window.

<a id="single-player"></a>
## Single-Player Mode (vs the Website AI)

| Setting | Config key / CLI option | Values | Default | Notes |
|---|---|---|---|---|
| Difficulty | `single_difficulty` / `--difficulty` | `easy`, `medium`, `hard`, `extreme` | `extreme` | The website AI's difficulty — **not** this project's Rapfi strength |
| Side | `single_side` / `--side` | `black`, `white` | `black` | Play Black (first) or White (second) |

This project's Rapfi strength is controlled separately by `--time-ms`, `--threads`, and `--strength`. The single-player options only select the site opponent's difficulty and your color.

**Playing with a logged-in account:**

1. While the GUI is idle, click **登录账号** at the top.
2. Sign in to gomoku.com from the top-right corner of the Chrome window that opens.
3. After login succeeds, close that Chrome window and click **▶ 开始** in the GUI.
4. The account lives in the local relative path `profiles/browser_single` (ignored by `.gitignore` and never committed). Later runs log in automatically. The single-player log prints `当前登录账号：...` (current account) or warns that it will play as a guest.

The CLI equivalent is `--login-wait 60` on a `single` command: it opens Chrome and waits up to 60 seconds for manual login before starting. The GUI **登录账号** button only opens the login window; it does not start the game automatically after login.

<a id="online"></a>
## Online Modes: Private Rooms and Public Matchmaking

**Private rooms (recommended for testing):**

- Host: choose “浏览器·私人房开房” or “无浏览器·私人房开房” in the GUI, or use `browser-host` / `host` from the CLI. The invite URL is printed to the terminal, and the GUI also copies it to the clipboard.
- Join: the other player chooses “加入私人房” and pastes the invite URL, or uses `browser-join` / `join --invite "..."`.
- Self-test: `browser-selfplay` / `selfplay` pairs the bot with a deliberately weak scripted opponent inside a private room. It always takes the first empty point nearest the center; it validates the flow, not playing strength.
- Only invite informed friends or your own test clients. An invite URL contains the room token; do not post it publicly or commit it.

**Public matchmaking (pairs with real people):**

- `browser-public`: guest public queue in Chrome with DOM clicks. `public`: guest public queue over the Node protocol, faster and lighter.
- Public queues may match a real player immediately. **Check the platform terms and local rules first; this project does not recommend or encourage automation in public online games.** If you proceed, any account restriction, ban, or other consequence is your own responsibility.

<a id="random-delay"></a>
## Random Delay

The delay is the **total number of seconds from first detecting “my turn” to the actual click**:

1. On first detecting your turn, a target total duration is sampled uniformly from `[delay_min, delay_max]` and the timer starts. With `--delay-mode fixed`, the target is `delay_min`.
2. Rapfi's thinking time counts toward this budget. If the engine finishes early, the controller sleeps for the remaining time; if thinking already exceeded the target, it clicks immediately.
3. The opponent's thinking time is not counted. The same position is not sampled or clicked twice.
4. `--delay-seed` fixes only the delay sequence for reproducible pacing; it does not change the engine's search.

Mind the defaults: **the GUI enables a 0.8–2.5 s delay by default**. The CLI defaults to `--delay-min 0` and no `--delay-max`, so **random delay is off unless `--delay-max` is provided** (with `delay_min <= delay_max`). Delay is pacing only — it is not human input simulation and does not guarantee avoiding platform detection.

<a id="cli"></a>
## Command-Line Interface (CLI)

Run all commands from the repository root after installing dependencies and Rapfi. These examples match the arguments defined in `gomoku_bot/cli.py`:

```powershell
# Single-player: extreme, Black (first), 4 threads, 1500 ms thinking, 0.8-2.5 s total delay
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# Single-player with a manual-login wait (sign in in the opened Chrome, up to 60 s)
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# Quick easy-mode single-player test
python -m gomoku_bot.cli single --difficulty easy --side black --time-ms 500 --delay-min 0.2 --delay-max 0.5 --max-moves 80

# Private rooms: browser host / browser join / browser-free host / browser-free join
python -m gomoku_bot.cli browser-host --name MyBot --time-ms 1500
python -m gomoku_bot.cli browser-join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot
python -m gomoku_bot.cli host --name MyBot --time-ms 1500
python -m gomoku_bot.cli join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot

# Private-room self-test: browser-free / browser host + scripted opponent
python -m gomoku_bot.cli selfplay --time-ms 300
python -m gomoku_bot.cli browser-selfplay --name MyBot --time-ms 1500

# Public guest matchmaking (pairs with real people; read the platform terms and risk first)
python -m gomoku_bot.cli browser-public --name MyBot --time-ms 1500 --delay-min 0.8 --delay-max 2.5
python -m gomoku_bot.cli public --name MyBot --time-ms 1500 --threads 2 --delay-min 0.8 --delay-max 2.5
```

<a id="configuration"></a>
## Configuration and Parameters

GUI settings come from `gui_config.json` (created locally and **not in the repository**). Built-in defaults live in `gomoku_bot/gui_config.py`. `gui_config.example.json` is an optional preset: it switches to single-player and sets 4 threads. The CLI does not read `gui_config.json`; it uses the CLI defaults below.

| Config key | CLI option | Default | Meaning |
|---|---|---|---|
| `mode` | — (GUI only) | `浏览器·公开匹配（游客）` | GUI mode; the example config presets `浏览器·单人人机对战` |
| `name` | `--name` | GUI `MyBot`; CLI `GomokuBot` | Our nickname |
| `opponent_name` | `--opponent-name` | GUI `Dummy`; CLI `ScriptedOpponent` | Scripted opponent's nickname (self-test modes only) |
| `time_ms` | `--time-ms` | `1500` | Rapfi thinking budget per move in ms; GUI validation requires ≥ 50 |
| `threads` | `--threads` | `2` | Rapfi threads, ≥ 1; example config presets 4 |
| `strength` | `--strength` | `100` | Rapfi `INFO STRENGTH`, 0–100 |
| `delay_min` | `--delay-min` | GUI `0.8`; CLI `0` | Minimum total delay per move in seconds |
| `delay_max` | `--delay-max` | GUI `2.5`; CLI unset (delay disabled) | Maximum total delay in seconds; must be ≥ `delay_min` |
| — | `--delay-mode` | GUI always `uniform`; CLI `uniform` | `uniform` samples each move; `fixed` uses `delay_min` |
| `delay_seed` | `--delay-seed` | GUI `42`; CLI `None` | RNG seed; blank in the GUI means `None` |
| `max_moves` | `--max-moves` | `100` | Maximum number of actual clicks, ≥ 1 |
| `cf_wait` | `--cf-wait` | `45` | Seconds to wait for a manual Cloudflare checkbox click in the browser |
| `invite` | `--invite` | `""` | Invite URL for joining a private room; required in GUI join modes |
| `single_difficulty` | `--difficulty` | `extreme` | Website AI difficulty in single-player: `easy` / `medium` / `hard` / `extreme` |
| `single_side` | `--side` | `black` | Our color in single-player: `black` / `white` |

**Other CLI options:**

| Option | Default | Meaning |
|---|---|---|
| `--engine` | Auto-detect `engines/rapfi/pbrain-rapfi.exe` | Explicit Rapfi executable path |
| `--profile` | Auto-created under `profiles/` | Chrome user-data-dir for browser modes; single-player always uses `profiles/browser_single` |
| `--browser-mode` | `auto` | `auto` / `cdp` / `playwright` |
| `--cdp-url` | unset | Attach to an existing Chrome, e.g. `http://127.0.0.1:9222` |
| `--debug-port` | unset (automatic) | Chrome remote-debugging port |
| `--slow-mo` | `0` | Playwright action slowdown in milliseconds |
| `--login-wait` | `0` | `single` only: seconds to wait for manual login before starting |
| `--poll-interval` | CLI `0.05`; GUI `0.08` | Page/protocol polling interval in seconds |
| `--confirm-timeout` | `5.0` | Seconds to wait for move confirmation |
| `--start-timeout` | `300.0` | Seconds to wait for the game to start |
| `--click-delay` | `0.0` | Fixed pre-click sleep when randomized delay is not enabled |
| `--dry-run` | off | Print engine suggestions without moving; stop manually |
| `--log-dir` | `logs/` | CLI log directory |
| `--verbose` | off | Emit DEBUG logs |

The GUI validates configuration before saving. A missing or corrupt file falls back to defaults; an invalid individual field falls back alone (invalid delay bounds fall back as a pair), and unknown keys are ignored. Validation errors are in Chinese.

<a id="structure"></a>
## Project Structure

```text
gomoku-bot/
├─ gomoku_bot/
│  ├─ board.py             Board constants/helpers (15×15, row/col, 0/1/2)
│  ├─ engine.py            Persistent Rapfi subprocess wrapper (Gomocup/Piskvork protocol)
│  ├─ controller.py        State machine: wait for start, color/turn, engine, delay, confirm move
│  ├─ site.py              Online-page Playwright adapter (window.socket events + DOM clicks)
│  ├─ single_site.py       Single-player adapter (DOM board + MutationObserver + turn classes)
│  ├─ headless_client.mjs  Dependency-free Node 22 gomoku.com protocol client
│  ├─ headless.py          Python wrapper (JSON-lines subprocess bridge)
│  ├─ headless_site.py     HeadlessClient -> controller site interface adapter
│  ├─ gui.py               Tkinter GUI (9 modes, live board, log, account login)
│  ├─ gui_config.py        Defaults, validation, atomic gui_config.json I/O
│  └─ cli.py               Command-line entry point
├─ scripts/
│  ├─ setup_engine.py      Download and install the official Rapfi release
│  ├─ engine_smoke.py      Rapfi smoke test
│  └─ headless_smoke.py    Two-client private-room protocol smoke test
├─ tests/
│  ├─ test_controller.py   Controller and delay tests
│  ├─ test_engine.py       Rapfi wrapper tests
│  ├─ test_gui_config.py   GUI config validation/persistence tests
│  ├─ test_headless.py     Offline bridge tests + live private-room network tests
│  ├─ probe_site.py        Online-page probe script
│  ├─ probe_single.py      Single-player-page probe script
│  └─ manual/
│     ├─ gui_smoke.py         GUI baseline acceptance (real Tk/Chrome)
│     ├─ gui_single_smoke.py  GUI single-player acceptance (real Tk/Chrome)
│     └─ README.md             Manual QA notes
├─ docs/
│  └─ screenshot.png       GUI screenshot
├─ .github/workflows/ci.yml  CI: engine-free, network-free baseline tests
├─ gui_config.example.json   Optional GUI config preset
├─ requirements.txt          Python dependencies
├─ start_gui.bat             Windows GUI launcher
├─ 启动五子棋机器人.bat        Windows GUI launcher
├─ LICENSE                   GPL-3.0
├─ README.md                 Simplified Chinese documentation
└─ README.en.md              English documentation
```

> [!NOTE]
> The repository **does not contain** `engines/`, `profiles/`, `logs/`, or `gui_config.json`. These are local runtime state, login cookies, downloaded third-party binaries, and local configuration. They are excluded by `.gitignore`; never commit them.

<a id="how-it-works"></a>
## How It Works

```mermaid
flowchart LR
    subgraph ENTRY["Entry points"]
        GUI["Tkinter GUI<br/>gomoku_bot/gui.py"]
        CLI["CLI<br/>gomoku_bot/cli.py"]
    end
    CFG["gui_config.py<br/>validation / atomic I/O"]
    CTRL["BotController<br/>turn · delay · click confirmation"]
    ENG["RapfiEngine<br/>persistent process / BOARD protocol"]
    subgraph ADAPTERS["Site adapters"]
        SINGLE["SinglePlayerSite<br/>Chrome CDP + DOM"]
        ONLINE["GomokuSite<br/>window.socket + DOM"]
        HEADLESS["HeadlessClient / HeadlessSite<br/>Node 22 Socket.IO"]
    end
    PAGE1["gomoku.com single-player page"]
    PAGE2["gomoku.com online page / Socket.IO"]

    GUI --> CFG
    GUI --> CTRL
    CLI --> CTRL
    CTRL --> ENG
    CTRL --> SINGLE
    CTRL --> ONLINE
    CTRL --> HEADLESS
    SINGLE --> PAGE1
    ONLINE --> PAGE2
    HEADLESS --> PAGE2
```

### Rapfi: the BOARD protocol

- `RapfiEngine` starts **one persistent child process**, sends `START 15` and waits for `OK`, then sends `INFO RULE 0`, `INFO TIMEOUT_TURN <ms>`, `INFO THREAD_NUM <n>`, and `INFO STRENGTH <0-100>`.
- For every move it sends the whole position in real play order as `BOARD x,y,side ... DONE`: `x=col`, `y=row`, and `side` is relative to the engine (`1`=self, `2`=opponent). Rapfi treats the first record as Black, so play order and Black/White alternation must be correct.
- `BOARD ... DONE` starts the search immediately and returns one bare `x,y` line. `MESSAGE` / `DEBUG` / `INFO` / `ERROR` are diagnostics; only a whole line matching `int,int` counts as a move, so coordinates inside log text are never mistaken for the answer.

### Browser online page: CDP + `window.socket`

- `https://www.gomoku.com/zh-cn/online-battle/` exposes `window.socket`. The board selector is `#online-player-board .board-intersection[data-row][data-col]`; stones are `.stone.black-stone` / `.stone.white-stone`.
- The adapter injects a polling hook with Playwright `add_init_script` (because `window.socket` does not exist yet when the init script runs), listens to the Socket.IO event stream, and cross-checks the DOM. Moves use `element.click()` so the page's own `makeMove` runs.
- **Cloudflare note**: in this project's testing, Playwright's `launch_persistent_context` tended to hit Turnstile. The adapter therefore starts a **normal visible Chrome** with `--remote-debugging-port` and attaches with `connect_over_cdp`. Most starts clear automatically in about 4–6 seconds; if a checkbox appears, click it manually in the opened Chrome window. `--cf-wait` / `cf_wait` sets how long to wait for that manual step.

### Single-player page: DOM + `MutationObserver`

- The single-player page is a plain DOM game with no `window.socket`. The board is `#single-player-board .board-intersection[data-row][data-col]`; stones are `.stone.black-stone` / `.stone.white-stone` (ignore `.preview-stone`).
- Starting a game: click `.side-choice-btn[data-side="black"|"white"]` for the side, then `.difficulty-start-btn[data-diff="easy"|"medium"|"hard"|"extreme"]` to start. The board class `.player-black` / `.player-white` reports our color.
- Turn: `#single-player-turn` has class `player-turn` or `ai-turn` (with a text fallback). End: `.game-end-overlay` loses `hidden`; the result text is in `#single-result-message`.
- Move order: before the game starts, a `MutationObserver` (`childList + subtree`) is attached to the board. It records added stones, ignores preview stones, and is cross-checked against the DOM board so Rapfi receives `moves` in true play order.

### Browser-free protocol: Node 22 Socket.IO

- `gomoku_bot/headless_client.mjs` uses only Node 22's built-in `WebSocket` and has zero third-party npm dependencies. It connects to `wss://gomoku.com/socket.io/?EIO=4&transport=websocket` and handles the Engine.IO v4 handshake and Socket.IO events.
- It supports creating/joining private rooms, public queueing, cancelling the queue, moves, resign, rematch, leave, and more. Python's `HeadlessClient` drives the Node child process through a JSON-lines protocol on stdin/stdout.
- The protocol state machine was adapted from the MIT-licensed [anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku); the original copyright and source notice are kept in the header of `headless_client.mjs`.

<a id="testing"></a>
## Testing

### Full local suite (needs Rapfi; some tests use the live network)

```powershell
python -m pytest -q
```

- Run `python scripts/setup_engine.py` first; engine tests depend on `engines/rapfi/pbrain-rapfi.exe`.
- By default `tests/test_headless.py` creates real gomoku.com private rooms for two-client protocol tests. The public-queue probe is opt-in (`GOMOKU_HEADLESS_PUBLIC=1`).
- Local verification on this project with the engine installed and network available: **237 passed, 1 skipped**. The skipped test is the opt-in public-queue probe that is off by default.

### Engine-free, network-free subset (same as CI)

```powershell
$env:GOMOKU_HEADLESS_NETWORK = "0"
$env:GOMOKU_HEADLESS_PUBLIC = "0"
python -m pytest tests/test_controller.py tests/test_gui_config.py tests/test_headless.py -q
```

- No Rapfi and no gomoku.com connection are needed. `test_headless.py` runs only the Node bridge and local protocol logic and still needs Node 22 on the machine.
- Local result with these settings: **216 passed, 3 skipped** (two live private-room tests and one opt-in public-queue test are skipped).

### CI workflow

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on `push`, `pull_request`, and manual dispatch:

- `ubuntu-latest`, Python `3.12` / `3.13` matrix, Node.js 22.
- `pip install -r requirements.txt`; **no engine download and no browser install**.
- Syntax checks: `node --check gomoku_bot/headless_client.mjs` and `python -m py_compile gomoku_bot/*.py scripts/setup_engine.py`.
- Sets `GOMOKU_HEADLESS_NETWORK=0` and `GOMOKU_HEADLESS_PUBLIC=0`, then runs only the engine-free/network-free pytest subset above.

### Manual GUI acceptance (real Tk + Chrome, local only)

```powershell
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh
```

These scripts launch real Tk windows and Chrome (single-player/private-room flows). They are not part of the default pytest run and do not run in CI; see `tests/manual/README.md`. There are also `scripts/engine_smoke.py` (Rapfi smoke test) and `scripts/headless_smoke.py` (two-client private-room protocol smoke test).

<a id="faq"></a>
## FAQ

**The GUI says Rapfi is missing. What now?**
Run `python scripts/setup_engine.py` and confirm `engines/rapfi/pbrain-rapfi.exe` exists. Offline tests do not need the engine.

**I logged in with “登录账号”, why does the log still say not logged in?**
The login window must use the bot's dedicated profile and actually complete sign-in on gomoku.com. Then **close that Chrome window** before clicking Start in the GUI. Do not open another Chrome on the same profile at the same time. CLI `--login-wait` waits for login inside the Chrome window it opened.

**Can browser-free modes use a logged-in account?**
No. The login button and `profiles/browser_single` belong to browser single-player only. Node protocol clients connect as guests (`isAuthenticated: false`).

**Chrome is stuck on Cloudflare.**
Click the verification checkbox manually in the Chrome window that opened. `cf_wait` defaults to waiting 45 seconds. If the site changes its challenge, the selectors or the manual step may need updating.

**Why does `extreme` still lose to the website AI?**
`extreme` selects the website AI's difficulty, not this project's engine strength. Increase `--time-ms` and `--threads`, and keep `--strength 100`. The site's extreme AI itself uses Rapfi WASM; the model first load takes about 1–3 seconds and each AI move about 1–6 seconds.

**Does random delay prevent detection?**
There is no such guarantee. Delay only paces each move. Using automation in public online games violates the platform terms; use single-player or private rooms with informed consent.

<a id="limitations"></a>
## Limitations, Fair Play, and Terms of Service

- **Windows first**: browser paths, Chrome profiles, and CDP launch logic are written for Windows; other platforms need their own Chrome/engine adaptation.
- **Cloudflare and site changes**: Turnstile may require a manual checkbox. DOM structure, class names, Socket.IO events, and page protocols can change at any time; the adapters depend on currently observed behavior and are not guaranteed to remain stable.
- **Single-player ad gates**: the “play again / restart / undo” buttons on the single-player page are behind rewarded-ad gates. The adapter restarts by clicking the difficulty start button again.
- **Site AI difficulty is not engine strength**: `extreme` in single-player is the website AI's level. This project's Rapfi strength is controlled by `time_ms`, `threads`, and `strength`.
- **Public matchmaking plays real people**: obey the gomoku.com Terms of Service. The platform prohibits AI, bots, and automated scripts in public online games. Public matchmaking may lead to restrictions or a ban; you assume the risk.
- **Private rooms need informed consent**: play only with informed friends or your own test clients. Do not use the bot to harass strangers.
- **Random delay is not stealth**: it changes move pacing only. It does not change the automated nature of the client and does not promise to evade detection.
- **Local state is not tracked**: `engines/` (third-party binaries), `profiles/` (login cookies/browser state), `logs/` (run logs), and `gui_config.json` are excluded by `.gitignore` and are not in the repository. Do not commit them.

<a id="license"></a>
## License and Credits

- **This project's code**: **GNU General Public License v3.0**, see [LICENSE](LICENSE).
- **[Rapfi](https://github.com/dotb1ue/rapfi)**: GPL-3.0 Gomoku engine. `scripts/setup_engine.py` downloads it from the official release; it is **not distributed with this repository**.
- **[anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)**: MIT license. The protocol implementation in `gomoku_bot/headless_client.mjs` was adapted from this project, and the MIT copyright/source notice is preserved in the file header.
- **[gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)**: used only as a reference for gomoku.com front-end behavior; no code was copied.
- gomoku.com and its names and services belong to their respective owners. This project is not affiliated with or endorsed by gomoku.com or the Rapfi project.
