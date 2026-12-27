# gomoku-bot

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-5FA04E?logo=nodedotjs&logoColor=white)
![Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows11&logoColor=white)
![License GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
[![Release v0.3.0](https://img.shields.io/badge/Release-v0.3.0-2EA44F?logo=github)](https://github.com/Suifeng-2077/gomoku-bot/releases/tag/v0.3.0)
[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml)

[简体中文](README.md) | English

> **gomoku-bot v0.3.0**: the Rapfi engine plus browser-driven clicks or a browser-free protocol client, with a Tkinter desktop GUI. New: hint-only mode, delay distributions/long-think/schedules, replayable game records with SGF/CSV export, engine auto-recovery, and GUI polish.

> [!WARNING]
> This project is for learning, research, single-player games against the site AI, and private-room testing with informed consent only. The gomoku.com Terms of Service prohibit AI, bots, and automated scripts in public online games. Using public matchmaking may get your account restricted or banned, and you assume that risk.

<a id="toc"></a>
## Table of Contents

- [Overview](#overview)
- [Screenshot](#screenshot)
- [Features](#features)
- [Requirements](#requirements)
- [Installation, One-Click Setup, and Releases](#installation)
- [Quick Start](#quick-start)
- [GUI Modes](#gui)
- [Hint-Only Mode](#hint-only)
- [Delay Policies: Distributions, Long Think, and Schedules](#delay-policy)
- [Game Records, Replay, and SGF/CSV Export](#records)
- [Continuous Play and Auto-Rematch](#series)
- [Game Statistics](#stats)
- [Account Profiles and Single Instance](#profiles)
- [Single-Player Mode](#single-player)
- [Online Modes: Private Rooms and Public Matchmaking](#online)
- [Command-Line Interface (CLI)](#cli)
- [Configuration and Parameters](#configuration)
- [Project Structure](#structure)
- [How It Works](#how-it-works)
- [Reliability: Engine Auto-Restart and Error Screenshots](#reliability)
- [Testing](#testing)
- [FAQ](#faq)
- [Limitations, Fair Play, and Terms of Service](#limitations)
- [License and Credits](#license)

<a id="overview"></a>
## Overview

`gomoku-bot` connects the open-source **Rapfi** engine to gomoku.com. It can play the site AI on the single-player page, host/join/self-test **private rooms with informed participants**, and run a Node.js protocol client without launching Chrome.

**New in v0.3.0 (P1):**

- **Hint-only mode**: the bot computes a suggested move, draws a green ring on the board, and reports its coordinate in the status bar and log, but **never clicks automatically**. You play the move yourself in the Chrome window. The CLI equivalent is `--hint-only`.
- **Delay policies**: `uniform` / `fixed` / `normal` / `lognormal` distributions, a long-think probability and bonus, and a per-move delay schedule; still reproducible with a random seed.
- **Game records, replay, and export**: each game is saved as a replayable JSON document under `games/records/`. The GUI has a “复盘上一局” (replay last game) window and “导出 SGF” (export SGF) button; the CLI adds `--records-dir`, `--export-sgf`, `--export-csv`, and `--no-records`.
- **Reliability**: if the Rapfi child exits unexpectedly, the pipe breaks, or the search times out, the engine cleans up, restarts, and retries the same position **exactly once**. `restart_count`, `last_restart_reason`, and `pid` are observable. On a GUI worker exception the app attempts to save `logs/error_gui_<timestamp>.png`.
- **GUI polish**: the left settings area is now a three-tab Notebook (“基本” / “连续对局” / “延迟与提示”); board coordinates A–O and 1–15, move numbers on stones, always-on-top, optional sound, Windows DPI awareness and Tk scaling; click logs include coordinates such as `落子：H9（第 3 手）`.

**v0.2.0 (P0) features remain:** continuous play / auto-rematch, game statistics, account-profile management and the single-instance lock, the Windows one-click `install.bat`, and automated GitHub Release packaging. See [CHANGELOG.md](CHANGELOG.md) for the full history.

- **Standard 15×15 board**, playing either Black or White.
- **9 operating modes** across the browser and browser-free paths: single-player, private rooms, public matchmaking, and scripted self-tests.
- **Tunable strength and pacing**: thinking time, threads, strength, and delay policies.
- **Desktop GUI**: live board, scrolling log, status line, stats panel, replay window, automatic config save/restore, account-profile dropdown, and login window.

<a id="screenshot"></a>
## Screenshot

![GUI screenshot: v0.3.0 desktop interface with coordinate board, stats panel, and log](docs/screenshot.png)

*Desktop GUI: live board, stats panel, and run log. The controls and features added in v0.3.0 are described below.*

<a id="features"></a>
## Features

- 💡 **Hint-only mode**: never moves for you; draws a green suggested-move ring and reports the coordinate, so you can play yourself with engine analysis.
- 🎲 **Delay policies**: `uniform` / `fixed` / `normal` / `lognormal`, long-think probability and extra time, per-move schedules indexed by our move number, and seed-based reproducibility.
- 🗂️ **Game records**: each game is saved as `games/records/<YYYYmmdd-HHMMSS>_<mode>_g<index>.json` with the result, replayable moves, and a compact final-state summary.
- ⏮️ **Replay and export**: the GUI “复盘上一局” window steps through moves (◀ Previous / Next ▶); “导出 SGF” saves a `.sgf` file; the CLI supports SGF and CSV export.
- 🛡️ **Engine self-healing**: on a crash, broken pipe, or timeout, Rapfi is restarted and the same position is retried once; `restart_count`, `last_restart_reason`, and `pid` expose state.
- 🎯 **Single-player vs the site AI**: opens the gomoku.com single-player page, selects difficulty and side, reads the DOM board, asks Rapfi for a move, and clicks the intersection automatically.
- 🔁 **Continuous play**: `--games N` or the GUI series-length field runs multiple games; supports auto-rematch and stop-after-a-loss. Public matchmaking never auto-continues.
- 📊 **Game statistics**: history defaults to `games/history.jsonl`; the GUI stats panel and CLI summaries share the same local history. Reset it or disable persistence.
- 👤 **Account-profile management**: the GUI account-profile dropdown manages `profiles/<name>`, default `browser_single`. “清除登录” deletes the selected profile's cookies/cache. A second GUI launch is blocked by the single-instance lock.
- 📦 **One-click install and release automation**: `install.bat` checks Python/Node, installs dependencies and Rapfi, creates a config, and adds a desktop shortcut. A GitHub Release workflow packages and uploads assets from version tags.
- 🌐 **Online private rooms**: host or join from the browser or browser-free protocol; private rooms support auto-rematch when the opponent agrees.
- 🧪 **Private-room self-test**: a scripted weak opponent exercises the full flow and accepts rematches automatically, without strangers.
- ⚙️ **Browser / browser-free paths**: the browser lane uses normal visible Chrome over CDP and DOM clicks; the browser-free lane uses Node.js 22 with native WebSocket and Socket.IO.
- 🖥️ **Tkinter desktop GUI**: three-tab settings Notebook, coordinate board with move numbers, always-on-top, optional sound, DPI awareness, stats panel, and replay window.
- 🔐 **Account login**: sign in once in the selected account profile's Chrome profile and it is remembered next time. Cookies stay local and are never shipped in the repository.

<a id="requirements"></a>
## Requirements

| Component | Requirement | Notes |
|---|---|---|
| Operating system | **Windows 10/11** | Primary platform; `install.bat`, desktop shortcut, DPI awareness, sound, browser discovery, Chrome profiles, and CDP launch logic target Windows |
| Python | **3.11+** (tested on 3.13) | GUI, controller, Rapfi wrapper, delay policies, game records, tests |
| Node.js | **22+** | The browser-free client uses the built-in `WebSocket`; no third-party npm packages |
| Google Chrome | Current stable | Browser modes open a real Chrome window driven via `--remote-debugging-port` and CDP |
| Python packages | `requirements.txt` | `playwright`, `py7zr`, `pytest` |

<a id="installation"></a>
## Installation, One-Click Setup, and Releases

### Option 1: One-click install (Windows)

1. Open [GitHub Releases](https://github.com/Suifeng-2077/gomoku-bot/releases) and download `gomoku-bot-v0.3.0.zip` from `v0.3.0`.
2. Extract it to any directory (spaces in the path are fine).
3. Double-click `install.bat` in the extracted root.

`install.bat` performs these steps:

1. Checks that `python` and `node` are on `PATH`; if either is missing it prints a Chinese message and exits non-zero.
2. Runs `python -m pip install -r requirements.txt`.
3. Runs `python scripts\setup_engine.py` to download and install Rapfi (skipped if already installed).
4. If `gui_config.json` **does not exist**, copies it from `gui_config.example.json`; an existing configuration is preserved.
5. Calls `scripts\create_shortcut.ps1` to create a desktop shortcut named **“五子棋机器人”** targeting `启动五子棋机器人.bat`, using Chrome as the icon when available (falling back to Python).
6. Prints “安装完成，双击桌面 五子棋机器人 启动” and pauses.

After installation, double-click the desktop shortcut to launch the GUI. `install.bat` is Windows-only. The first installation needs network access for pip packages and the Rapfi release; Rapfi binaries are still not distributed in this repository.

### Option 2: Install from source (developers)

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

Rapfi is licensed under GPL-3.0 and its binaries are **not bundled** in this repository. The first installation needs network access to the GitHub release. If the engine is already installed the download is skipped; pass `--force` to reinstall. You can also double-click `install.bat` in a source checkout to install dependencies, the engine, a default config, and the desktop shortcut.

Optional: copy the example configuration. `gui_config.example.json` now contains **25 config keys** and presets “browser single-player / extreme / Black / 4 threads”. Series defaults are `games=1`, `auto_rematch=true`, `stop_on_loss=false`, `profile="browser_single"`. New P1 defaults are `hint_only=false`, `delay_dist="uniform"`, `long_think_prob=0.0`, `long_think_extra=0.0`, `delay_schedule=""`, `always_on_top=false`, and `sound_on=false`.

```powershell
Copy-Item gui_config.example.json gui_config.json
```

### Releases and local packaging (maintainers)

- The version comes from `__version__` in `gomoku_bot/__init__.py` (currently `0.3.0`); changes are tracked in [CHANGELOG.md](CHANGELOG.md).
- Push a version tag to trigger [`.github/workflows/release.yml`](.github/workflows/release.yml):

```powershell
git tag v0.3.0
git push origin v0.3.0
```

- The workflow runs on `v*` tag pushes or manual `workflow_dispatch` (supplying an existing tag name). It validates the tag format and that HEAD matches the tag, builds `dist/gomoku-bot-<tag>.zip` from Git-tracked files with `git archive` (for example, tag `v0.3.0` produces `dist/gomoku-bot-v0.3.0.zip`), then uses `softprops/action-gh-release@v2` to create a GitHub Release, upload the source zip and `install.bat`, and generate release notes.
- Preview a local source archive (never commit `dist/`):

```powershell
python scripts/make_release.py
# Or specify a version:
python scripts/make_release.py --version 0.3.0-test
```

By default `make_release.py` reads package version `0.3.0` and writes `dist/gomoku-bot-0.3.0.zip`. The archive comes from `git archive HEAD` and contains **only committed, Git-tracked files**; it never includes `engines/`, `profiles/`, `logs/`, `games/`, `dist/`, or `gui_config.json`. Commit new files and create the tag before releasing, or they will not be in the archive.

<a id="quick-start"></a>
## Quick Start

```powershell
# Launch the desktop GUI
python -m gomoku_bot.gui
```

On Windows you can also double-click `start_gui.bat`, `启动五子棋机器人.bat`, or the “五子棋机器人” desktop shortcut created by the installer.

For a first run:

1. If you copied the example config or used `install.bat`, the GUI preselects **浏览器·单人人机对战** (browser single-player). Without it, the built-in default mode is **浏览器·公开匹配（游客）** (browser public matchmaking as a guest) — note the fair-play and ToS risk.
2. Choose difficulty and side on the “基本” tab. For multiple games, open “连续对局” and set the series length above 1 with “自动再来一局” checked; check “输一局就停” to stop after a loss.
3. To play yourself with suggestions only, open “延迟与提示”, check **仅提示（不落子）**, start, and play your moves in Chrome following the green ring.
4. To play with an account, choose an “账号配置” profile on the “连续对局” tab first, then click **登录账号** at the top, complete login once, and return to start. Without login, single-player still works as a guest.

<a id="gui"></a>
## GUI Modes

The top bar has a mode dropdown, **▶ Start / ■ Stop / Clear log / 登录账号 (Log in)** buttons, and status. Since v0.3.0 the left settings area is a **three-tab Notebook**:

| Tab | Controls |
|---|---|
| **基本** (Basic) | Nickname, scripted-opponent name, thinking time (ms), threads, strength 0–100, delay min/max (s), random seed, max moves, Cloudflare wait (s), single-player difficulty, side, invite URL and Copy |
| **连续对局** (Series) | Series length, auto-rematch, stop on loss, account-profile dropdown, Clear login |
| **延迟与提示** (Delay & hints) | Hint-only (do not move), delay distribution, long-think probability 0–1, long-think extra (s), delay schedule (s), always-on-top, sound |

**New P1 controls, config keys, and Tk variables:**

| Tab | Label | Tk variable | Config key | Default |
|---|---|---|---|---|
| 延迟与提示 | 仅提示（不落子） | `v_hint_only` | `hint_only` | `false` |
| 延迟与提示 | 延迟分布 | `v_delay_dist` | `delay_dist` | `uniform` (`uniform` / `fixed` / `normal` / `lognormal`) |
| 延迟与提示 | 长考概率 0-1 | `v_long_think_prob` | `long_think_prob` | `0.0` |
| 延迟与提示 | 长考加时 s | `v_long_think_extra` | `long_think_extra` | `0.0` |
| 延迟与提示 | 延迟序列 s | `v_delay_schedule` | `delay_schedule` | `""` |
| 延迟与提示 | 窗口置顶 | `v_always_on_top` | `always_on_top` | `false` |
| 延迟与提示 | 提示音 | `v_sound_on` | `sound_on` | `false` |

The right side contains:

- **Live board**: 15×15 Canvas with column coordinates **A–O** drawn on the top/bottom and row coordinates **1–15** on the left/right. Stones carry small 1-based move numbers; the last-move red dot remains. In hint-only mode a green ring marks the suggested point.
- **Stats panel**: summary text plus **“重置战绩” (Reset stats), “导出 SGF” (Export SGF), and “复盘上一局” (Replay last game)** buttons.
- **Log**: run logs, suggested moves, clicked coordinates and move numbers, per-game `GAME` records, and results.

Clicking Start validates and saves the configuration to local `gui_config.json`, restored on the next launch. The status shows `运行中 · 第 n/m 局` (running, game n of m); when the series ends it shows the summary and `第 played/max 局`.

| # | GUI label | CLI subcommand | Behavior | Auto-continuation |
|---|---|---|---|---|
| 1 | `浏览器·单人人机对战` | `single` | Normal Chrome opens the single-player page; choose difficulty/side and play the site AI | ✅ Restarts via the start buttons, keeping the chosen difficulty and our `side` |
| 2 | `浏览器·公开匹配（游客）` | `browser-public` | Browser joins public matchmaking as a guest; plays real people via DOM clicks | ❌ Requeue manually |
| 3 | `浏览器·私人房开房` | `browser-host` | Browser creates a private room, generates and auto-copies an invite URL, and waits | ✅ Clicks “Play Again / Accept rematch”; opponent must agree |
| 4 | `浏览器·加入私人房` | `browser-join` | Joins a private room from an invite URL and plays via browser clicks | ✅ Same; opponent must agree |
| 5 | `浏览器·自测（私人房）` | `browser-selfplay` | Browser hosts a private room; a scripted browser-free client joins as the opponent | ✅ Page button; scripted opponent accepts automatically |
| 6 | `无浏览器·公开匹配（游客）` | `public` | Node protocol client joins the public queue without Chrome | ❌ Requeue manually |
| 7 | `无浏览器·自测（私人房）` | `selfplay` | Two protocol clients enter one private room; the second is a scripted opponent | ✅ Protocol rematch; scripted opponent accepts automatically |
| 8 | `无浏览器·私人房开房` | `host` | Node protocol client creates a private room and prints the invite URL | ✅ Protocol rematch; opponent must accept |
| 9 | `无浏览器·加入私人房` | `join` | Node protocol client joins a private room from an invite URL | ✅ Protocol rematch; opponent must accept |

> **What does “browser-free” mean?** It means Chrome is not launched: Node.js connects directly to gomoku.com over Socket.IO/WebSocket. It is not Playwright's headless Chromium. Browser modes always open a visible, normal Chrome window.

**GUI polish details:**

- **Coordinates**: `coord_name(row, col)` maps `col 0..14` to `A..O` and `row 0..14` to `1..15`; **`row=0` is displayed at the top as row 1** (for example, center `(7, 7)` → `H8`). Coordinates are drawn on all four sides of the board.
- **Move numbers**: 1-based move numbers are drawn on stones in true `moves` order (white text on black stones, black text on white stones); the last-move red dot remains.
- **Click logs**: automatic clicks log lines such as `落子：H9（第 3 手）` (coordinates from `coord_name`).
- **Always on top**: checking “窗口置顶” immediately applies `-topmost` to the main window; the setting is applied at startup.
- **Sound**: with “提示音” enabled, the app plays a system beep on hints and after each game (Windows `winsound.MessageBeep`; silently ignored if unavailable or failing).
- **DPI awareness**: `main()` enables per-process DPI awareness on Windows (prefers `shcore.SetProcessDpiAwareness(2)`, falls back to `user32.SetProcessDPIAware()`) and sets Tk scaling from the actual screen DPI; failures are silently ignored.

<a id="hint-only"></a>
## Hint-Only Mode

Check **仅提示（不落子）** on the “延迟与提示” tab (`hint_only=true`, Tk variable `v_hint_only`). The controller then runs in `dry_run` mode:

1. The bot still reads the board and asks Rapfi for the best move, but it **never clicks or places a stone for you**.
2. The suggested intersection is marked on the main board with a **green ring**: `outline="#00a651"`, width 3, Canvas tag `hint_ring`.
3. The status bar shows `仅提示：建议 H8（请在 Chrome 窗口落子）` (hint-only: suggested H8, play it in the Chrome window), and the log records `建议落子：H8` (suggested move: H8). If sound is enabled, a beep plays too.
4. Play the move yourself in the opened Chrome window. When the board position changes, the old hint is cleared; on the next turn the bot computes and shows a new suggestion. **If nobody moves, the bot keeps the current hint and waits indefinitely.**
5. This mode is intended for browser modes with a visible Chrome window (browser single-player, browser online pages, etc.). Browser-free modes have no visible board and are not a good fit for GUI hints.

The CLI equivalent is `--hint-only`: compute and emit hints only, never click — identical to `--dry-run` (`dry_run = dry_run or hint_only`). Hint events are also written to the per-game event log.

> [!NOTE]
> Hint-only does not increase playing strength or change the engine search; it simply hands the actual move back to the player. Uncheck it to restore automatic clicks.

<a id="delay-policy"></a>
## Delay Policies: Distributions, Long Think, and Schedules

Delay is the **target total number of seconds from first detecting “my turn” to the actual move**, including Rapfi's thinking time: if the engine finishes early the controller sleeps until the target, and if thinking already exceeded the target it moves immediately. The opponent's thinking time is not counted. The policy lives in `gomoku_bot/delay_policy.py` and is shared by the GUI and CLI.

**CLI options (new and related):**

| Option | Default | Meaning |
|---|---|---|
| `--delay-dist` | `None` (falls back to `--delay-mode`, whose default is `uniform`) | Per-move delay distribution: `uniform` / `fixed` / `normal` / `lognormal` |
| `--delay-min` / `--delay-max` | `0` / unset | Delay range in seconds; when `--delay-max` is unset the upper bound equals the lower bound. Set both for a random range |
| `--delay-mode` | `uniform` | Legacy interface: `uniform` or `fixed`; `--delay-dist` takes precedence when given |
| `--long-think-prob` | `0.0` | Probability per move of adding the long-think bonus, 0–1 |
| `--long-think-extra` | `0.0` | Extra seconds added on a long-think move (≥ 0) |
| `--delay-schedule` | `""` | Comma-separated per-move delays in seconds, e.g. `"2,1.5,1"`; non-empty overrides the distribution |
| `--delay-seed` | unset | Random seed; the same seed and same `move_index` sequence reproduce the same delays |

**The four distributions (`DelayPolicy.sample(move_index)`):**

- **`uniform`**: uniform random in `[min_s, max_s]`; when `max_s=None` the upper bound equals `min_s`. This is the original randomized-delay behavior.
- **`fixed`**: always `min_s`.
- **`normal`**: Gaussian with mean `(min_s + max_s) / 2` and standard deviation `(max_s - min_s) / 6` (about ±3σ covers the range), **clipped to `[min_s, max_s]`**.
- **`lognormal`**: log-normal whose log-space mean/std are derived from the range bounds: `mu = (ln lo + ln hi) / 2`, `sigma = (ln hi - ln lo) / 6`. When `min_s <= 0`, the lower bound uses a tiny positive floor (`max(max_s * 1e-3, 1e-9)`); the sample is likewise **clipped to `[min_s, max_s]`**.
- If the upper bound is not greater than the lower bound (degenerate range), the result is `min_s`.

**Long think:**

- Each move first gets a base value from the distribution or schedule, then with probability `long_think_prob` adds `long_think_extra` seconds.
- `long_think_prob=0` never adds; `=1` adds on every move; `long_think_extra=0` has no effect.
- The bonus **is allowed to exceed `delay_max`** (for example, range 0.3–0.8 s plus 0.5 s long-think extra reaches at most 1.3 s when triggered).
- Even when a non-empty `--delay-schedule` overrides the distribution, the long-think roll still runs and adds `long_think_extra` to the scheduled base value on a hit.

**Delay schedule:**

- `--delay-schedule "2,1.5,1"` accepts comma-separated finite non-negative numbers (ASCII comma and full-width comma are both accepted); blank means no schedule. Invalid text, negatives, empty items, `nan`/`inf` are rejected.
- `move_index` is **our own move number (0-based)**: the number of our stones already on the board (0 for our first move). The value is `schedule[min(max(move_index, 0), len(schedule)-1)]`: indices are clamped, and the last entry repeats for all later moves.
- A non-empty schedule **overrides the distribution**, and its base value is **not clamped to `[delay_min, delay_max]`**; long-think extra may still be added afterward.

**Other rules:**

- A position is sampled once on first detecting our turn; engine thinking time counts toward the target. If the engine finishes before the target, the controller sleeps the remainder; if it is already late, it moves immediately.
- `DelayPolicy` owns a private `random.Random(seed)`; the same seed and call sequence reproduce the same delays. `--delay-seed` affects only the delay sequence, not engine search.
- Distributions and long-think change pacing only; they **do not change playing strength, search depth, or move choice**.
- GUI defaults: `delay_min=0.8`, `delay_max=2.5`, `delay_dist="uniform"`, `long_think_prob=0.0`, `long_think_extra=0.0`, `delay_schedule=""`, `delay_seed=42` — a 0.8–2.5 s uniform delay is enabled by default. The GUI controls “延迟分布”, “长考概率 0-1”, “长考加时 s”, and “延迟序列 s” map directly to these keys.
- The CLI enables no delay by default (`--delay-min 0`, no `--delay-max`, no distribution/schedule/long-think). The new policy is built when `--delay-max`, `--delay-dist`, a non-empty schedule, or a positive long-think parameter is given; otherwise the legacy delay path is unchanged. Invalid delay options report an error (CLI exit code 2).
- Delay is pacing only — it is not human input simulation and does not guarantee avoiding platform detection.

<a id="records"></a>
## Game Records, Replay, and SGF/CSV Export

`gomoku_bot/gamerecords.py` persists, reloads, and exports games (pure standard library; no network or engine dependency).

### Per-game JSON records

- **Default directory**: `games/records/` (`games/` is excluded by `.gitignore`).
- **Filename**: `<YYYYmmdd-HHMMSS>_<mode>_g<index>.json`, for example `20261228-001530_browser-single_g1.json`. Same-second name collisions get `-2`, `-3`, … appended.
- **Contents** (schema `gomoku-bot/game-record@1`):

```json
{
  "schema": "gomoku-bot/game-record@1",
  "saved_at": "2026-12-28T00:15:30",
  "record": { "index": 1, "mode": "browser-single", "result": "win", "...": "other GameRecord fields" },
  "moves": [[7, 7, 1], [7, 8, 2]],
  "final_state": { "status": "ended", "result": { "outcome": "win", "winner": "me" } }
}
```

`moves` is `[[row, col, stone], ...]` (0-based, `stone` 1 Black / 2 White). `final_state` keeps only whitelisted scalar fields and a result summary (no large board grids, DOM, URLs, etc.).

- **GUI**: after every game it attempts to save a record (a failure only logs a warning and never affects the game or stats). “复盘上一局” and “导出 SGF” prefer the most recent record.
- **CLI**: by default each game is saved and `RECORD=<path>` is printed; with `--export-sgf DIR`, the same stem is also exported as `.sgf` and `SGF=<path>` is printed.
- `--no-records` skips JSON/SGF saving. **In the current implementation `--no-stats` also skips JSON/SGF saving** (besides disabling persistent stats history). `--export-csv` can still export this run's records at the end of the series.
- `--records-dir DIR` changes the JSON directory; CLI `--export-sgf DIR` writes each SGF into that directory (same stem as the JSON record, extension `.sgf`).

### Module API

| Function/constant | Purpose |
|---|---|
| `SCHEMA` / `RECORDS_DIR` | `gomoku-bot/game-record@1` / default `games/records` |
| `save_game(record, moves, *, final_state=None, directory=None, saved_at=None)` | Write one replayable JSON document; return `Path` |
| `list_games(directory=None)` | List valid record summaries, newest first; skip corrupt or wrong-schema files |
| `load_game(path)` | Read and validate a record; missing/corrupt files raise `ValueError` with a Chinese message |
| `to_sgf(game)` / `export_sgf(game, out_path)` | Render SGF text / write a UTF-8 `.sgf` file (creating parent directories) |
| `games_to_csv(games)` / `export_csv(games, out_path)` | Render CSV text / write UTF-8 CSV; accepts saved documents (with `record`) or flat records |

### SGF export

- Format: SGF FF[4]; the root carries `GM[4]` (Gomoku/Renju), `FF[4]`, `CA[UTF-8]`, `AP[gomoku-bot:0.3.0]`, `SZ[15]`, `RU[Freestyle]`, and `DT[YYYY-MM-DD]` from `saved_at` (falling back to `record.time`).
- Players: `PB` / `PW` map `my_name` / `opponent` according to `my_color`; unknown names fall back to `Black` / `White`.
- Result: `RE` uses our color plus `+` for a win (`B+` when we are Black, `W+` when White), the opponent's color plus `+` for a loss, `0` for a draw; `unknown` or undecidable results omit `RE`.
- Moves are written in order as `;B[xy]` / `;W[xy]` with `x = 'a' + col` and `y = 'a' + row` (`row=0` at the top). An empty move list is valid.
- Normally export the document returned by `save_game` / `load_game` (it carries the replayable `moves` list). A plain `GameRecord` only has an integer move count and cannot produce SGF directly.

### CSV export

Fixed header (one row per game, `None`/missing values become empty cells, lines end with `\n`, UTF-8):

```text
index,time,mode,my_name,opponent,my_color,result,status,moves,moves_clicked,duration_s,difficulty,winner,loser,error
```

CLI `--export-csv PATH` exports all games from this series after the series ends and prints `CSV=<path>`. Output order is: per-game `GAME=` plus optional `RECORD=` / `SGF=`, then `SUMMARY=`, `GAMES=`, `RESULT=`, and finally optional `CSV=`. Record/SGF/CSV export failures print `RECORD_ERROR=` / `SGF_ERROR=` / `CSV_ERROR=` and let the game or series continue.

### GUI replay and export

- **复盘上一局 (Replay last game)**: loads the latest record (prefers `_last_record_path` from this run, otherwise the newest `gamerecords.list_games()` entry) and opens a `Toplevel` with a 420×420 Canvas, buttons **“◀ 上一步” (Previous), “下一步 ▶” (Next), “关闭” (Close)**, and a label **`第 k / n 手`**. It starts at the final position `第 n / n 手`; each step redraws the board, coordinates, move numbers, and last-move red dot. With no record, an informational message is shown.
- **导出 SGF (Export SGF)**: uses the latest record, opens a save dialog (default extension `.sgf`, suggested filename `gomoku_<mode>_g<index>.sgf`), and saves via `export_sgf`; success is logged and shown, missing/corrupt records show an error. Replay and export read only `games/records/`; deleting a record makes that game unavailable for replay/export.

<a id="series"></a>
## Continuous Play and Auto-Rematch

**CLI options:**

| Option | Default | Meaning |
|---|---|---|
| `--games N` | `1` | Maximum number of games in this series (positive integer) |
| `--auto-rematch` / `--no-auto-rematch` | enabled | Whether to ask for/accept the next game when `--games > 1` |
| `--stop-on-loss` | off | Stop the series immediately after a recorded loss |
| `--stats-path PATH` | `games/history.jsonl` | JSONL history file for this run |
| `--no-stats` | off | Do not read or write persistent stats history (`SUMMARY` still aggregates this run); also skips JSON/SGF game-record saving |

The equivalent GUI config keys are `games` (default 1), `auto_rematch` (default `true`), and `stop_on_loss` (default `false`), on the “连续对局” tab.

**Auto-continuation rules.** Another game starts only when all of these hold:

1. `games > 1` and `auto_rematch` is enabled;
2. the series has not reached its game limit and no stop was requested;
3. the previous game's `status == "ended"` (finished naturally); `error`, `timeout`, `stopped`, and `max_moves` never auto-continue;
4. `stop_on_loss` is off, or the previous result is not `loss`.

**How each mode continues:**

- **Browser single-player**: calls the single-player restart logic and clicks the selected difficulty and `side` again. You keep the same color in the next game; colors are not swapped.
- **Browser-free private rooms** (`selfplay` / `host` / `join`): protocol `rematch`; the opponent must accept, and the scripted opponent in `selfplay` accepts automatically.
- **Browser online private rooms** (`browser-selfplay` / `browser-host` / `browser-join`): clicks `#online-play-again` on the end overlay (“Play Again / Accept rematch(n)”) and waits for the new game to start. The opponent must agree; the scripted opponent in `browser-selfplay` accepts automatically.
- **Public matchmaking** (`public` / `browser-public`): **never auto-continues**. Every game needs a fresh queue/manual start; the CLI prints `REMATCH_SKIPPED=...` and ends the series normally.

If a private-room rematch is declined, fails, or times out, the series ends; the CLI prints `REMATCH_ERROR=...` and exits with code 1, while the GUI logs the reason. Not continuing because of `--no-auto-rematch` or public mode is a normal stop, not an error.

> [!NOTE]
> `--max-moves` is a per-game move cap. Reaching it ends the game with `max_moves`, which does not trigger auto-continuation, although it still counts as a normal finish (CLI exit code 0). Let games finish naturally to play the full series.

<a id="stats"></a>
## Game Statistics

- **Default history file**: `games/history.jsonl` (UTF-8 JSON Lines, append-only; `games/` is excluded by `.gitignore`). The CLI and GUI share this history by default; replayable JSON records live separately under `games/records/`.
- CLI `--stats-path PATH` overrides the history path; `--no-stats` disables persistence, skips game-record saving, and aggregates only the current run in memory.
- The GUI stats panel loads the default history at startup and refreshes after every game. **重置战绩 (Reset stats)** asks for confirmation and deletes `games/history.jsonl` (irreversible; replay records under `games/records/` are not deleted).

**Per-game record fields (`GameRecord` / JSONL):**

| Field | Meaning |
|---|---|
| `index` | 1-based game number within this series |
| `time` | Local time as an ISO string |
| `mode` | Mode identifier (e.g. `browser-single`, `selfplay`, `browser-host`) |
| `my_name` / `opponent` | Our nickname / opponent name (scripted opponent or configured value) |
| `my_color` | `black` / `white` / `null` |
| `result` | Normalized result: `win` / `loss` / `draw` / `unknown` |
| `status` / `reason` | Controller finish status and reason (e.g. `ended`, `max_moves`, `error`) |
| `winner` / `loser` | Winner/loser extracted from the adapter's final state, when available |
| `moves` / `moves_clicked` | Total moves in the game / actual clicks made by the bot |
| `duration_s` | Game duration in seconds |
| `difficulty` | Single-player difficulty (`null` in other modes) |
| `error` | Error message, when present |

**Summary fields (`StatsStore.summary()` / `SUMMARY` / GUI stats panel):**

| Field | Meaning |
|---|---|
| `total` | Total games in history |
| `wins` / `losses` / `draws` / `unknown` | Wins / losses / draws / undecidable |
| `win_rate` | `wins / (wins + losses + draws)`, range 0–1; `0.0` when there is no valid game (`unknown` is excluded from the denominator) |
| `streak` | Current streak: positive = consecutive wins, negative = consecutive losses, reset to 0 by a draw or `unknown` |
| `best_streak` | Longest historical win streak |
| `black` / `white` | Each `{"games", "wins", "losses"}`, grouped by our stone color |
| `avg_moves` | Average move count over games with a numeric move count |
| `avg_duration_s` | Average duration in seconds over games with a numeric duration |
| `recent` | Up to the last 10 results as letters, oldest → newest: `W` / `L` / `D` / `?` |

**Example GUI stats text:**

```text
共 12 局 | 胜 8 负 3 和 1 | 胜率 66.7% | 当前连胜 3 | 最佳 5 | 执黑 6-2 | 执白 2-1 | 平均 32.5 手 / 41.2s
```

- Black/White records show “wins-losses”. When `unknown > 0`, `未知 n` is appended after wins/losses/draws.
- A negative `streak` displays `当前连败 n`; zero displays `当前连胜 0`.
- The GUI reset button deletes only the default `games/history.jsonl`; manage custom `--stats-path` files yourself.

**CLI standard output (per game and at the end of the series):**

```text
GAME={"index":1,"time":"...","mode":"...","result":"win",...}
RECORD=games/records/20261228-001530_browser-single_g1.json
SGF=games/sgf/20261228-001530_browser-single_g1.sgf
GAME={"index":2,"time":"...","mode":"...","result":"loss",...}
RECORD=games/records/20261228-001600_browser-single_g2.json
SUMMARY={"total":...,"wins":...,"losses":...,"draws":...,"unknown":...,"win_rate":...,"streak":...,"best_streak":...,"black":{...},"white":{...},"avg_moves":...,"avg_duration_s":...,"recent":[...]}
GAMES=[{...game 1...},{...game 2...}]
RESULT={...legacy final-game result JSON, including final_state...}
CSV=games/games.csv
```

- `GAME=` is printed once per game. `RECORD=` is the per-game JSON path (enabled by default; omitted with `--no-records` or `--no-stats`). `SGF=` appears only with `--export-sgf DIR`.
- `SUMMARY=` aggregates the entire persistent history (or just this run with `--no-stats`); `GAMES=` lists all records from this series; `RESULT=` keeps the historical final-game payload; `CSV=` appears only with `--export-csv PATH`.
- Exit code: 0 when every played game finished as `ended` or `max_moves` and no rematch failed; 1 on `error` / `timeout` / `stopped` or a failed rematch; 2 for invalid delay options.

<a id="profiles"></a>
## Account Profiles and Single Instance

An **account profile** is the Chrome user-data directory `profiles/<name>`. Login cookies, cache, and Local Storage live there. Using a different profile name gives isolated login data, so multiple gomoku.com accounts can be kept locally.

- Default profile name: `browser_single`. The GUI “账号配置” dropdown on the “连续对局” tab lists valid subdirectories under `profiles/` and always includes the default.
- Names allow only ASCII letters, digits, underscore, and hyphen, length 1–40; path separators, `..`, whitespace, and Windows reserved device names are rejected.
- **Scope**: in the GUI, the selected account profile applies only to the top-bar **登录账号 (Log in)** button and **single-player mode**. Other browser online modes keep their own fixed directories (`profiles/browser_public`, `profiles/browser_host`, `profiles/browser_join_<name>`, `profiles/browser_selfplay_<name>`, etc.). Browser-free modes do not launch Chrome and do not use account profiles.
- **Login flow**: select an account profile on the “连续对局” tab → click **登录账号** → sign in to gomoku.com in the top-right of the opened Chrome → close that Chrome window → click Start in the GUI. Login data is stored in the selected `profiles/<name>` (ignored by `.gitignore`, never committed) and remembered next time. Single-player logs print the current account or a not-logged-in notice.
- **Clear login**: select an account profile and click **清除登录**. After confirmation, the entire `profiles/<name>` directory is deleted (cookies and cache are removed), so you must log in again. It refuses while the bot is running or the profile is busy by Chrome and shows a Chinese message; a missing directory needs no clearing. The deletion is irreversible, so choose the profile carefully.

**Single-instance lock:**

- At startup the GUI exclusively binds a local TCP port on `127.0.0.1:47653` as a lock. Launching a second GUI shows “已经有一个窗口在运行了…” and exits; normal exit releases the lock.
- The lock only prevents duplicate **GUI** instances. It does not block concurrent CLI runs and does not let two Chrome instances share one profile. Concurrent browser instances need different Chrome user-data directories; use a different `--profile` per CLI instance (and avoid running multiple CLI `single` processes, which use the fixed `profiles/browser_single`).
- When a Chrome profile is busy or the browser fails, the GUI translates common Playwright/Chrome errors into a Chinese action hint (for example, “Chrome 配置目录正被占用或已关闭：请先关闭其他机器人窗口/登录窗口，或换一个账号配置”).

<a id="single-player"></a>
## Single-Player Mode (vs the Website AI)

| Setting | Config key / CLI option | Values | Default | Notes |
|---|---|---|---|---|
| Difficulty | `single_difficulty` / `--difficulty` | `easy`, `medium`, `hard`, `extreme` | `extreme` | The website AI's difficulty — **not** this project's Rapfi strength |
| Side | `single_side` / `--side` | `black`, `white` | `black` | Play Black (first) or White (second) |

This project's Rapfi strength is controlled separately by `--time-ms`, `--threads`, and `--strength`. The single-player options only select the site opponent's difficulty and your color. In a series, each game restarts with the same chosen difficulty and `side`.

**Playing with a logged-in account:**

1. While the GUI is idle, choose an “账号配置” profile on the “连续对局” tab (default `browser_single`) and click **登录账号** at the top.
2. Sign in to gomoku.com from the top-right corner of the Chrome window that opens.
3. After login succeeds, close that Chrome window and click **▶ 开始** in the GUI.
4. The account lives in the selected `profiles/<name>` (ignored by `.gitignore`, never committed). Later runs log in automatically. Logs print `当前登录账号：...` (current account) or warn that the bot will play as a guest.

The CLI equivalent is `--login-wait 60` on a `single` command: it opens Chrome and waits up to 60 seconds for manual login before starting. CLI `single` always uses `profiles/browser_single`. The GUI **登录账号** button only opens the login window for the selected profile; it does not start the game automatically after login.

<a id="online"></a>
## Online Modes: Private Rooms and Public Matchmaking

**Private rooms (recommended for testing):**

- Host: choose “浏览器·私人房开房” or “无浏览器·私人房开房” in the GUI, or use `browser-host` / `host` from the CLI. The invite URL is printed to the terminal, and the GUI also copies it to the clipboard.
- Join: the other player chooses “加入私人房” and pastes the invite URL, or uses `browser-join` / `join --invite "..."`.
- Self-test: `browser-selfplay` / `selfplay` pairs the bot with a deliberately weak scripted opponent inside a private room. It always takes the first empty point nearest the center; it validates the flow, not playing strength, and automatically accepts rematches.
- Continuous play: private rooms (`selfplay` / `host` / `join` / `browser-selfplay` / `browser-host` / `browser-join`) support auto-rematch. Real opponents must agree; a decline or timeout ends the series. See [Continuous Play](#series).
- Only invite informed friends or your own test clients. An invite URL contains the room token; do not post it publicly or commit it.

**Public matchmaking (pairs with real people):**

- `browser-public`: guest public queue in Chrome with DOM clicks. `public`: guest public queue over the Node protocol, faster and lighter.
- **Public matchmaking never auto-continues**: each game needs a manual restart/requeue because the next game matches opponents again.
- Public queues may match a real player immediately. **Check the platform terms and local rules first; this project does not recommend or encourage automation in public online games.** If you proceed, any account restriction, ban, or other consequence is your own responsibility.

<a id="cli"></a>
## Command-Line Interface (CLI)

Run all commands from the repository root after installing dependencies and Rapfi. These examples match the arguments defined in `gomoku_bot/cli.py`:

```powershell
# Single-player: extreme, Black, 4 threads, 1500 ms thinking, 0.8-2.5 s total delay
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# Single-player with a manual-login wait (sign in in the opened Chrome, up to 60 s)
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# P1: normal delay 0.3-0.8 s + 50% chance of +0.5 s long-think + SGF/CSV export (records default to games/records)
python -m gomoku_bot.cli single --difficulty easy --side black --time-ms 400 --delay-dist normal --delay-min 0.3 --delay-max 0.8 --long-think-prob 0.5 --long-think-extra 0.5 --delay-seed 42 --export-sgf games/sgf --export-csv games/games.csv

# P1: hint-only (never moves), equivalent to --dry-run; hint events go to the event log
python -m gomoku_bot.cli single --difficulty easy --hint-only

# P1: delay schedule by our move number (move 0: 0.4 s, move 1: 0.6 s, then 0.8 s)
python -m gomoku_bot.cli single --difficulty easy --side black --delay-min 0.3 --delay-max 0.8 --delay-schedule "0.4,0.6,0.8"

# Single-player series: 2 easy games as Black, 400 ms thinking, 0.2-0.5 s random delay
python -m gomoku_bot.cli single --difficulty easy --side black --games 2 --time-ms 400 --delay-min 0.2 --delay-max 0.5

# Up to 5 extreme games, stop after the first loss
python -m gomoku_bot.cli single --difficulty extreme --side black --games 5 --stop-on-loss

# Browser-free private-room self-test: 2 games; custom records dir / no records
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80
python -m gomoku_bot.cli selfplay --time-ms 300 --max-moves 80 --records-dir logs/my_records
python -m gomoku_bot.cli selfplay --time-ms 300 --max-moves 80 --no-records

# Private rooms: browser host / browser join / browser-free host / browser-free join
python -m gomoku_bot.cli browser-host --name MyBot --time-ms 1500
python -m gomoku_bot.cli browser-join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot
python -m gomoku_bot.cli host --name MyBot --time-ms 1500
python -m gomoku_bot.cli join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot

# Browser private-room self-test: scripted opponent accepts rematch automatically
python -m gomoku_bot.cli browser-selfplay --name MyBot --time-ms 1500 --games 2

# Public guest matchmaking (pairs with real people; no auto-rematch; read the platform terms and risk first)
python -m gomoku_bot.cli browser-public --name MyBot --time-ms 1500 --delay-min 0.8 --delay-max 2.5
python -m gomoku_bot.cli public --name MyBot --time-ms 1500 --threads 2 --delay-min 0.8 --delay-max 2.5
```

<a id="configuration"></a>
## Configuration and Parameters

GUI settings come from `gui_config.json` (created locally and **not in the repository**). Built-in defaults live in `gomoku_bot/gui_config.py` and contain **25 config keys**. `gui_config.example.json` is an optional preset: it switches to single-player and sets 4 threads. The CLI does not read `gui_config.json`; it uses the CLI defaults below.

| Config key | CLI option | Default | Meaning |
|---|---|---|---|
| `mode` | — (GUI only) | `浏览器·公开匹配（游客）` | GUI mode; the example config presets `浏览器·单人人机对战` |
| `name` | `--name` | GUI `MyBot`; CLI `GomokuBot` | Our nickname |
| `opponent_name` | `--opponent-name` | GUI `Dummy`; CLI `ScriptedOpponent` | Scripted opponent's nickname (self-test modes only) |
| `time_ms` | `--time-ms` | `1500` | Rapfi thinking budget per move in ms; GUI validation requires ≥ 50 |
| `threads` | `--threads` | `2` | Rapfi threads, ≥ 1; example config presets 4 |
| `strength` | `--strength` | `100` | Rapfi `INFO STRENGTH`, 0–100 |
| `delay_min` | `--delay-min` | GUI `0.8`; CLI `0` | Minimum total delay per move in seconds |
| `delay_max` | `--delay-max` | GUI `2.5`; CLI unset (no random range) | Maximum total delay in seconds; must be ≥ `delay_min` |
| — | `--delay-mode` | GUI unused; CLI `uniform` | Legacy delay mode: `uniform` / `fixed`; kept for compatibility, superseded by `delay_dist` |
| `delay_seed` | `--delay-seed` | GUI `42`; CLI `None` | RNG seed; blank in the GUI means `None` |
| `max_moves` | `--max-moves` | `100` | Per-game maximum actual clicks, ≥ 1 |
| `cf_wait` | `--cf-wait` | `45` | Seconds to wait for a manual Cloudflare checkbox click in the browser |
| `invite` | `--invite` | `""` | Invite URL for joining a private room; required in GUI join modes |
| `single_difficulty` | `--difficulty` | `extreme` | Website AI difficulty in single-player: `easy` / `medium` / `hard` / `extreme` |
| `single_side` | `--side` | `black` | Our color in single-player: `black` / `white` |
| `games` | `--games` | `1` | Total games in the series, integer ≥ 1 |
| `auto_rematch` | `--auto-rematch` / `--no-auto-rematch` | `true` | Whether to request/accept another game after a normal finish; effective only when `games > 1` |
| `stop_on_loss` | `--stop-on-loss` | `false` | Stop the series after a recorded loss |
| `profile` | — (GUI account profile) | `browser_single` | Chrome profile name used by Log in and single-player; non-empty, letters/digits/`_`/`-`, length 1–40 |
| `hint_only` | `--hint-only` | `false` | Hint-only (do not move): compute and highlight a suggestion without clicking |
| `delay_dist` | `--delay-dist` | `uniform` | Per-move delay distribution: `uniform` / `fixed` / `normal` / `lognormal` |
| `long_think_prob` | `--long-think-prob` | `0.0` | Long-think probability, 0–1 |
| `long_think_extra` | `--long-think-extra` | `0.0` | Extra seconds when long-think triggers, ≥ 0, may exceed `delay_max` |
| `delay_schedule` | `--delay-schedule` | `""` | Comma-separated per-move delay schedule in seconds; non-empty overrides the distribution |
| `always_on_top` | — (GUI only) | `false` | Keep the main window always on top |
| `sound_on` | — (GUI only) | `false` | Play a system beep on hints and at game end (Windows) |

**Other CLI options:**

| Option | Default | Meaning |
|---|---|---|
| `--delay-dist` | `None` (falls back to `--delay-mode`) | Per-move distribution `uniform` / `fixed` / `normal` / `lognormal` |
| `--long-think-prob` | `0.0` | Long-think probability, 0–1 |
| `--long-think-extra` | `0.0` | Long-think bonus in seconds, ≥ 0 |
| `--delay-schedule` | `""` | Comma-separated per-move delays in seconds; overrides the distribution |
| `--hint-only` | off | Compute and emit hints only; never click (same as `--dry-run`) |
| `--no-records` | off | Do not save replayable per-game JSON (also skips SGF export) |
| `--records-dir DIR` | `games/records` | Directory for replayable game JSON |
| `--export-sgf DIR` | unset | After saving each game, also export a same-stem `.sgf` into DIR |
| `--export-csv PATH` | unset | Export all games from this series as CSV at the end |
| `--games N` | `1` | Maximum number of games in this series (positive integer) |
| `--auto-rematch` / `--no-auto-rematch` | enabled | Auto-continue / disable auto-continue when `--games > 1` |
| `--stop-on-loss` | off | Stop the series after a loss |
| `--stats-path PATH` | `games/history.jsonl` | JSONL history file path |
| `--no-stats` | off | Do not read/write persistent stats history; also skips JSON/SGF game-record saving |
| `--engine` | Auto-detect `engines/rapfi/pbrain-rapfi.exe` | Explicit Rapfi executable path |
| `--profile` | Auto-created under `profiles/` | Chrome user-data-dir for browser modes; CLI `single` uses the fixed `profiles/browser_single` |
| `--browser-mode` | `auto` | `auto` / `cdp` / `playwright` |
| `--cdp-url` | unset | Attach to an existing Chrome, e.g. `http://127.0.0.1:9222` |
| `--debug-port` | unset (automatic) | Chrome remote-debugging port |
| `--slow-mo` | `0` | Playwright action slowdown in milliseconds |
| `--login-wait` | `0` | `single` only: seconds to wait for manual login before starting |
| `--poll-interval` | CLI `0.05`; GUI `0.08` | Page/protocol polling interval in seconds |
| `--confirm-timeout` | `5.0` | Seconds to wait for move confirmation |
| `--start-timeout` | `300.0` | Seconds to wait for the game to start |
| `--click-delay` | `0.0` | Fixed pre-click sleep when no delay policy is active |
| `--dry-run` | off | Print engine suggestions without moving; stop manually |
| `--log-dir` | `logs/` | CLI log directory |
| `--verbose` | off | Emit DEBUG logs |

The GUI validates configuration before saving. A missing or corrupt file falls back to defaults; an invalid individual field falls back alone (invalid delay bounds fall back as a pair), and unknown keys are ignored. `games` accepts integer values ≥ 1; `hint_only` / `always_on_top` / `sound_on` / `auto_rematch` / `stop_on_loss` accept booleans plus `0/1`, `true/false`, `yes/no`, `on/off`, `是/否`, and similar spellings; `delay_dist` must be `uniform` / `fixed` / `normal` / `lognormal`; `long_think_prob` is in 0–1; `long_think_extra` ≥ 0; `delay_schedule` must be blank or comma-separated finite non-negative numbers; an invalid `profile` falls back to `browser_single`. Validation errors are in Chinese.

<a id="structure"></a>
## Project Structure

```text
gomoku-bot/
├─ gomoku_bot/
│  ├─ __init__.py          Package version (__version__ = "0.3.0")
│  ├─ board.py             Board constants/helpers (15×15, row/col, 0/1/2)
│  ├─ engine.py            Persistent Rapfi wrapper (Gomocup/Piskvork protocol, auto-restart retry)
│  ├─ controller.py        Single-game state machine: turn/color, engine, delay policy, hint events, confirm move
│  ├─ delay_policy.py      Per-move delay policy (uniform/fixed/normal/lognormal, long think, schedule)
│  ├─ gamerecords.py       Game JSON save/load, replay data, SGF and CSV export
│  ├─ session.py           GameRecord / SeriesRunner: records and continuation policy
│  ├─ stats.py             normalize_result / StatsStore / summaries (games/history.jsonl)
│  ├─ profiles.py          Account-profile directories, busy detection, GUI single-instance lock
│  ├─ site.py              Online-page Playwright adapter (window.socket + DOM clicks + rematch)
│  ├─ single_site.py       Single-player adapter (DOM board + MutationObserver + restart)
│  ├─ headless_client.mjs  Dependency-free Node 22 gomoku.com protocol client
│  ├─ headless.py          Python wrapper (JSON-lines subprocess bridge)
│  ├─ headless_site.py     HeadlessClient -> controller site interface adapter
│  ├─ gui.py               Tkinter GUI (3-tab Notebook, hint highlight, stats, replay window, SGF export)
│  ├─ gui_config.py        25 config defaults, validation, atomic gui_config.json I/O
│  └─ cli.py               CLI (delay policy, hint-only, records/export, GAME/SUMMARY/GAMES/RESULT)
├─ scripts/
│  ├─ setup_engine.py      Download and install the official Rapfi release
│  ├─ create_shortcut.ps1  Create the “五子棋机器人” desktop shortcut
│  ├─ make_release.py      Zip Git-tracked files into dist/gomoku-bot-<version>.zip
│  ├─ engine_smoke.py      Rapfi smoke test
│  └─ headless_smoke.py    Two-client private-room protocol smoke test
├─ tests/
│  ├─ test_controller.py   Controller, delay-policy integration, and hint-event tests
│  ├─ test_engine.py       Rapfi wrapper and auto-restart/retry tests (needs engine, 25 tests)
│  ├─ test_gui_config.py   GUI 25-key config validation/persistence tests
│  ├─ test_headless.py     Offline bridge tests + live private-room network tests
│  ├─ test_stats.py        Result normalization, StatsStore, and summary tests
│  ├─ test_session.py      GameRecord, SeriesRunner, and continuation-policy tests
│  ├─ test_profiles.py     Account-profile management and GUI lock tests
│  ├─ test_cli_session.py  CLI series, arguments, record/SGF/CSV output tests
│  ├─ test_release_assets.py Installer, shortcut, release workflow, and CHANGELOG tests
│  ├─ test_delay_policy.py Delay distributions, long think, schedule parsing, reproducibility tests
│  ├─ test_gamerecords.py  Game JSON save/load, SGF and CSV export tests
│  ├─ probe_site.py        Online-page probe script
│  ├─ probe_single.py      Single-player-page probe script
│  └─ manual/
│     ├─ gui_smoke.py         GUI baseline acceptance (real Tk/Chrome)
│     ├─ gui_single_smoke.py  GUI single-player acceptance (real Tk/Chrome)
│     ├─ p0_acceptance.py     P0 manual acceptance (series/stats panel/profiles/GUI lock)
│     ├─ p1_acceptance.py     P1 manual acceptance (hint-only/delay policies/replay export/GUI polish)
│     ├─ rematch_acceptance.py Live online rematch acceptance (opponent-first / GUI series)
│     └─ README.md             Manual QA notes
├─ docs/
│  └─ screenshot.png       GUI screenshot
├─ games/                  Generated at runtime (gitignored)
│  ├─ history.jsonl        Stats history (StatsStore)
│  └─ records/             Replayable game JSON (<time>_<mode>_g<index>.json)
├─ .github/workflows/
│  ├─ ci.yml               CI: 10 engine-free, network-free test files
│  └─ release.yml          Release: tag-triggered packaging and GitHub Release
├─ install.bat             Windows one-click install (deps, Rapfi, config, shortcut)
├─ CHANGELOG.md            Keep a Changelog history (v0.3.0 / v0.2.0 / v0.1.0)
├─ gui_config.example.json Optional GUI preset (25 keys)
├─ requirements.txt        Python dependencies
├─ start_gui.bat           Windows GUI launcher
├─ 启动五子棋机器人.bat      Windows GUI launcher
├─ LICENSE                 GPL-3.0
├─ README.md               Simplified Chinese documentation
└─ README.en.md            English documentation
```

> [!NOTE]
> The repository **does not contain** `engines/`, `profiles/`, `logs/`, `games/`, `dist/`, or `gui_config.json`. These are local runtime state, login cookies, downloaded third-party binaries, local stats/replay records, build artifacts, and local configuration. They are excluded by `.gitignore`; never commit them.

<a id="how-it-works"></a>
## How It Works

```mermaid
flowchart LR
    subgraph ENTRY["Entry points"]
        GUI["Tkinter GUI<br/>gomoku_bot/gui.py"]
        CLI["CLI<br/>gomoku_bot/cli.py"]
    end
    CFG["gui_config.py<br/>25 config keys / validation / atomic I/O"]
    PROF["profiles.py<br/>account profiles / busy detection / GUI lock"]
    SESS["SeriesRunner / StatsStore<br/>continuation policy / games/history.jsonl"]
    DELAY["DelayPolicy<br/>distributions · long think · schedule"]
    REC["gamerecords.py<br/>replay JSON · SGF · CSV"]
    CTRL["BotController<br/>single-game state · delay · hint-only · click confirmation"]
    ENG["RapfiEngine<br/>persistent process / BOARD protocol / auto-restart"]
    subgraph ADAPTERS["Site adapters"]
        SINGLE["SinglePlayerSite<br/>Chrome CDP + DOM"]
        ONLINE["GomokuSite<br/>window.socket + DOM + rematch"]
        HEADLESS["HeadlessClient / HeadlessSite<br/>Node 22 Socket.IO"]
    end
    PAGE1["gomoku.com single-player page"]
    PAGE2["gomoku.com online page / Socket.IO"]

    GUI --> CFG
    GUI --> PROF
    GUI --> SESS
    GUI --> DELAY
    GUI --> REC
    CLI --> SESS
    CLI --> DELAY
    CLI --> REC
    SESS --> CTRL
    DELAY --> CTRL
    CTRL --> ENG
    CTRL --> SINGLE
    CTRL --> ONLINE
    CTRL --> HEADLESS
    SINGLE --> PAGE1
    ONLINE --> PAGE2
    HEADLESS --> PAGE2
```

### Hint-only, delay policies, and game records

- **Hint-only**: the GUI passes `hint_only` as `BotController(dry_run=...)` and receives `hint` events through `on_event`. In `dry_run` the controller only computes and emits `{"event":"hint","row":r,"col":c,...}` without calling `site.click_cell`. One hint is emitted per position; the board is recalculated after the position changes.
- **Delay policies**: `DelayPolicy` owns a private RNG. On first detecting our turn, `BotController` samples the target with `move_index` equal to our own stones already on the board and reuses the existing sleep-until-target logic. Without `delay_policy`, the legacy `delay_min/max/mode/seed` path is unchanged.
- **Game records**: `SeriesRunner.record_game` creates a `GameRecord`; the CLI/GUI pass `GameRecord.to_dict()` and the real `moves` to `gamerecords.save_game`. `list_games` returns only schema-valid files, newest first; `load_game` validates structure for replay/SGF.
- **Series and stats**: `SeriesRunner.should_continue(rec)` checks stop requests, the game limit, `stop_on_loss`, and finish status (`error` / `timeout` / `stopped` / `max_moves` stop the series). The CLI/GUI combine this with `auto_rematch` to call rematch/restart. `StatsStore` appends UTF-8 JSONL and skips corrupt lines when loading; `summary()` aggregates chronologically.
- **Account profiles**: `profiles.py` validates names and confines Chrome user-data directories to `profiles/<name>`. `profile_busy()` checks `SingletonLock` / `lockfile` and Windows Chrome/Edge command lines. `acquire_gui_lock()` uses an exclusive local TCP port for the GUI single-instance lock.

### Rapfi: the BOARD protocol

- `RapfiEngine` starts **one persistent child process**, sends `START 15` and waits for `OK`, then sends `INFO RULE 0`, `INFO TIMEOUT_TURN <ms>`, `INFO THREAD_NUM <n>`, and `INFO STRENGTH <0-100>`.
- For every move it sends the whole position in real play order as `BOARD x,y,side ... DONE`: `x=col`, `y=row`, and `side` is relative to the engine (`1`=self, `2`=opponent). Rapfi treats the first record as Black, so play order and Black/White alternation must be correct.
- `BOARD ... DONE` starts the search immediately and returns one bare `x,y` line. `MESSAGE` / `DEBUG` / `INFO` / `ERROR` are diagnostics; only a whole line matching `int,int` counts as a move, so coordinates inside log text are never mistaken for the answer.
- v0.3.0 auto-restart and retry are covered in [Reliability](#reliability).

### Browser online page: CDP + `window.socket`

- `https://www.gomoku.com/zh-cn/online-battle/` exposes `window.socket`. The board selector is `#online-player-board .board-intersection[data-row][data-col]`; stones are `.stone.black-stone` / `.stone.white-stone`.
- The adapter injects a polling hook with Playwright `add_init_script` (because `window.socket` does not exist yet when the init script runs), listens to the Socket.IO event stream, and cross-checks the DOM. Moves use `element.click()` so the page's own `makeMove` runs.
- `GomokuSite.rematch()` clicks `#online-play-again` after the end overlay appears (waiting until enabled), then waits for `game-restart`/the new `in_game` state. A decline or timeout fails. CLI and GUI private-room series use this method.
- **Cloudflare note**: in this project's testing, Playwright's `launch_persistent_context` tended to hit Turnstile. The adapter therefore starts a **normal visible Chrome** with `--remote-debugging-port` and attaches with `connect_over_cdp`. Most starts clear automatically in about 4–6 seconds; if a checkbox appears, click it manually in the opened Chrome window. `--cf-wait` / `cf_wait` sets how long to wait for that manual step.

### Single-player page: DOM + `MutationObserver`

- The single-player page is a plain DOM game with no `window.socket`. The board is `#single-player-board .board-intersection[data-row][data-col]`; stones are `.stone.black-stone` / `.stone.white-stone` (ignore `.preview-stone`).
- Starting a game: click `.side-choice-btn[data-side="black"|"white"]` for the side, then `.difficulty-start-btn[data-diff="easy"|"medium"|"hard"|"extreme"]` to start. The board class `.player-black` / `.player-white` reports our color.
- Turn: `#single-player-turn` has class `player-turn` or `ai-turn` (with a text fallback). End: `.game-end-overlay` loses `hidden`; the result text is in `#single-result-message`.
- Move order: before the game starts, a `MutationObserver` (`childList + subtree`) is attached to the board. It records added stones, ignores preview stones, and is cross-checked against the DOM board so Rapfi receives `moves` in true play order.
- Continuous play: `SinglePlayerSite.restart(difficulty, side)` clicks the difficulty start button again, preserving the chosen difficulty and our color.

### Browser-free protocol: Node 22 Socket.IO

- `gomoku_bot/headless_client.mjs` uses only Node 22's built-in `WebSocket` and has zero third-party npm dependencies. It connects to `wss://gomoku.com/socket.io/?EIO=4&transport=websocket` and handles the Engine.IO v4 handshake and Socket.IO events.
- It supports creating/joining private rooms, public queueing, cancelling the queue, moves, resign, rematch, leave, and more. Python's `HeadlessClient` drives the Node child process through a JSON-lines protocol on stdin/stdout.
- Rematch requires both sides to agree: after `rematch-requested`, the other side sends `rematch` to accept. The scripted opponent accepts automatically; the client then polls `state()` until `status=="in_game"` and `gameActive`.
- The protocol state machine was adapted from the MIT-licensed [anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku); the original copyright and source notice are kept in the header of `headless_client.mjs`.

<a id="reliability"></a>
## Reliability: Engine Auto-Restart and Error Screenshots

**Rapfi child auto-recovery:**

- `RapfiEngine.best_move()` treats these recoverable failures as reasons to clean up the old child, call `start()` again, and **retry the same position once**:
  - the child already exited before the call (and the engine had been started before);
  - `EngineIOError`, `BrokenPipeError`, `ConnectionError`, `EOFError`, `OSError`, or similar pipe/process failures while writing or reading;
  - search timeout `EngineTimeout` (the hung process is aborted).
- **Only one retry**: after the first failure the engine restarts and retries; if the retry fails too, the exception propagates to the caller (with a note containing the original failure and restart count), so it never restarts in a loop. If the process was already dead before the call, that pre-call restart consumes the retry budget and no second restart follows.
- **Protocol errors are not retried**: an out-of-board or occupied point, `UNKNOWN`, or an engine `ERROR` line while the process is alive raises `EngineProtocolError` / `EngineError` without restarting. Only a process that actually died is treated as a transport failure.
- **Observability**: `restart_count` (automatic restarts, default 0, +1 per automatic restart), `last_restart_reason` (most recent reason string), and `pid` (live child PID, or `None` when no child is running). Every automatic restart logs a WARNING on `logging.getLogger("gomoku_bot.engine")`. `EngineIOError` is the new transport-failure exception type.
- **Thread safety and close semantics**: `best_move` holds an `RLock`; internal restart re-enters safely without deadlock. After an explicit `close()` the engine stays closed: `best_move()` raises `EngineError` and never auto-restarts; call `start()` explicitly. With a healthy live process, behavior and performance are unchanged.

**GUI error screenshots:**

- When the worker catches an exception, if the current browser adapter exposes a `page` object, the GUI makes a best-effort `page.screenshot(path=logs/error_gui_<YYYYmmdd_HHMMSS>.png)` call. Success is logged; failures (no page, no browser, screenshot error) only log a warning and never hide the original error. This is a diagnostic aid only; browser-free modes produce no screenshot.

<a id="testing"></a>
## Testing

### Offline subset (no engine, no network; same as CI)

```powershell
$env:GOMOKU_HEADLESS_NETWORK = "0"
$env:GOMOKU_HEADLESS_PUBLIC = "0"
python -m pytest tests/test_controller.py tests/test_gui_config.py tests/test_headless.py tests/test_stats.py tests/test_session.py tests/test_profiles.py tests/test_cli_session.py tests/test_release_assets.py tests/test_delay_policy.py tests/test_gamerecords.py -q
```

- No Rapfi and no gomoku.com connection are needed; Node 22 must be installed locally.
- Local result: **1059 passed, 3 skipped** (engine-free, network-free settings). The skipped tests are the default-off live private-room tests and the opt-in public-queue probe.

### Rapfi engine tests (need the engine)

```powershell
python -m pytest tests/test_engine.py -q
```

- Requires Rapfi installed via `python scripts/setup_engine.py`; local result **25 passed**, covering normal moves, auto-restart/retry after killing the child, a single retry on repeated failure, `restart_count`/`pid`, and close semantics.

### Full local suite (needs Rapfi and network)

```powershell
python -m pytest -q
```

The full local suite requires Rapfi installed via `python scripts/setup_engine.py` and allows the live private-room tests in `tests/test_headless.py` to contact gomoku.com. The public-queue probe still requires `GOMOKU_HEADLESS_PUBLIC=1`. Full-suite pass counts depend on the local engine, network, and site state, so this document records only the offline and engine results above.

### CI workflow

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs on `push`, `pull_request`, and manual dispatch:

- `ubuntu-latest`, Python `3.12` / `3.13` matrix, Node.js 22.
- `pip install -r requirements.txt`; **no engine download and no browser install**.
- Syntax checks: `node --check gomoku_bot/headless_client.mjs` and `python -m py_compile gomoku_bot/*.py scripts/setup_engine.py`.
- Sets `GOMOKU_HEADLESS_NETWORK=0` and `GOMOKU_HEADLESS_PUBLIC=0`, then runs the offline subset of 10 files: `test_controller.py`, `test_gui_config.py`, `test_headless.py`, `test_stats.py`, `test_session.py`, `test_profiles.py`, `test_cli_session.py`, `test_release_assets.py`, `test_delay_policy.py`, and `test_gamerecords.py`.

### Manual GUI acceptance (real Tk + Chrome, local only)

```powershell
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh
python tests/manual/p0_acceptance.py --fresh
```

- The first two verify baseline GUI and single-player flows; `p0_acceptance.py` verifies P0 series, stats panel, account-profile controls, and the single-instance lock. They are not part of the default pytest run and do not run in CI; see `tests/manual/README.md` and each script header.
- `p1_acceptance.py` is the v0.3.0 P1 manual acceptance script: run `python tests/manual/p1_acceptance.py --fresh` to verify hint-only, delay policies, the replay window, SGF export, and related P1 behavior (it exclusively drives real Tk + Chrome, is not part of the default pytest run, and does not run in CI; see the script header).
- `rematch_acceptance.py` is the live online "Play Again" acceptance script: `python tests/manual/rematch_acceptance.py --only c --fresh` verifies "opponent asks first → browser clicks Accept rematch", and `--only d --fresh` verifies the GUI "Browser · self-test (private room)" two-game auto-rematch series (needs real network and Chrome; not part of the default pytest run).
- There are also `scripts/engine_smoke.py` (Rapfi smoke test) and `scripts/headless_smoke.py` (two-client private-room protocol smoke test).

<a id="faq"></a>
## FAQ

**I checked “仅提示（不落子）” and the bot does nothing. Why?**
That is intentional. It computes a suggestion, draws a green ring, and reports the coordinate in the status bar/log without clicking. Play the move yourself in the opened Chrome window; if you do not move, it keeps the suggestion and waits. Uncheck it to restore automatic moves.

**Delay distribution / long think / schedule has no effect.**
Check: (1) the CLI needs a delay range (e.g. `--delay-min 0.3 --delay-max 0.8`) or a positive long-think value / non-empty schedule; by default CLI delay is off. (2) A non-empty `--delay-schedule` overrides the distribution, but long think still adds its bonus on a hit. (3) No visible bonus occurs when `--long-think-prob` is 0 or `--long-think-extra` is 0. (4) The GUI already has a default 0.8–2.5 s uniform delay; configure distribution/long-think/schedule on the “延迟与提示” tab.

**Where are records, replay, and export?**
Default `games/records/`. The GUI “复盘上一局” steps through the latest record and “导出 SGF” saves a `.sgf` file. The CLI writes `RECORD=` per game by default and supports `--export-sgf DIR` and `--export-csv PATH`. `--no-records` or `--no-stats` skips JSON/SGF saving; `games/` is excluded by `.gitignore`.

**What happens if Rapfi crashes?**
The next `best_move()` cleans up, restarts, and retries the same position once; `restart_count` increments with a WARNING log. A second failure raises. After an explicit `close()` there is no automatic restart until `start()` is called. Out-of-board/occupied protocol errors with a live process do not trigger a restart.

**The GUI says Rapfi is missing. What now?**
Run `python scripts/setup_engine.py`, or use `install.bat`. Confirm `engines/rapfi/pbrain-rapfi.exe` exists. Offline tests do not need the engine.

**Auto-rematch is on and the series length is > 1, why did it stop after one game?**
Check: (1) whether the mode supports auto-continuation (public matchmaking does not); (2) whether the game finished naturally with `ended` (`max_moves`, `error`, `timeout`, and `stopped` do not continue); (3) whether “输一局就停” was checked and the game was lost; (4) whether a private-room opponent agreed to rematch (a decline or timeout ends the series). The log reports the reason.

**Where is the stats file and how do I clear it?**
Default `games/history.jsonl`, ignored by `.gitignore`. The GUI “重置战绩” button deletes it after confirmation, or you can remove it manually while the app is closed. CLI users can choose another path with `--stats-path` or disable persistence with `--no-stats` (which also skips JSON/SGF records). Replay records live separately under `games/records/` and are not deleted by a stats reset.

**Why do I see “已经有一个窗口在运行了” or “Chrome 配置目录正被占用”?**
The GUI has a single-instance lock; a second launch reports that a window is already running. Close the old window first. If a Chrome profile is held by another bot/login window, close that window or select a different “账号配置” profile. For concurrent CLI runs, give each instance a different `--profile`.

**What does “清除登录” delete?**
It deletes the entire `profiles/<name>` directory for the selected account profile (cookies, cache, and related data), so you must log in again. It refuses while running or busy and asks for confirmation first. It affects only the selected profile, not the fixed directories used by online modes.

**Can account profiles be used for online modes?**
No. In the GUI, the account profile applies only to “登录账号” and single-player mode. Other browser online modes keep their own fixed profile directories; browser-free modes do not launch Chrome.

**Can browser-free modes use a logged-in account?**
No. The login button and `profiles/` belong to browser single-player only. Node protocol clients connect as guests (`isAuthenticated: false`).

**Chrome is stuck on Cloudflare.**
Click the verification checkbox manually in the Chrome window that opened. `cf_wait` defaults to waiting 45 seconds. If the site changes its challenge, the selectors or the manual step may need updating.

**Why does `extreme` still lose to the website AI?**
`extreme` selects the website AI's difficulty, not this project's engine strength. Increase `--time-ms` and `--threads`, and keep `--strength 100`. The site's extreme AI itself uses Rapfi WASM; the model first load takes about 1–3 seconds and each AI move about 1–6 seconds.

**Does random delay prevent detection?**
There is no such guarantee. Delay policies only pace each move. Using automation in public online games violates the platform terms; use single-player or private rooms with informed consent.

<a id="limitations"></a>
## Limitations, Fair Play, and Terms of Service

- **Hint-only never moves for you**: in the GUI hint-only mode the player must make every move in the Chrome window; if nobody moves, the bot keeps waiting with the current suggestion. It does not increase playing strength; it hands control of the move back to the player.
- **Delay policies change pacing only**: distributions, long think, and schedules do not change engine strength, search, or move choice. A non-empty `delay_schedule` overrides the distribution and is not clamped to min/max; long-think extra may exceed `delay_max`. Delay is not human simulation and does not guarantee evading detection.
- **Replay depends on local records**: GUI replay and SGF export read the latest record in `games/records/` (or the latest from this run); deleting or corrupting records removes that replay/export history. CLI writes no records with `--no-records` or `--no-stats`.
- **Engine auto-retry is once only**: a second failure propagates; after `close()` call `start()` explicitly; out-of-board/occupied protocol errors with a live process are not retried. GUI error screenshots are best-effort and may not exist in browser-free modes or when capture fails.
- **Windows first**: `install.bat`, desktop shortcut, DPI awareness, sound (`winsound`), browser paths, Chrome profiles, and CDP launch logic target Windows; other platforms need their own Chrome/engine adaptation, and sound is silently skipped when unavailable.
- **One-click install is Windows-only**: `install.bat` relies on `cmd` and PowerShell. Python and Node.js must already be installed and on `PATH`. The first installation needs network access for dependencies and Rapfi.
- **Public matchmaking never auto-continues**: `public` / `browser-public` require a manual restart/requeue for every game.
- **Browser online rematch depends on the opponent and page**: `browser-host` / `browser-join` and similar modes click “Play Again / Accept rematch”, which requires the opponent's consent. A decline, timeout, changed page button, or Cloudflare challenge makes rematch fail and ends the series.
- **Multiple instances on one Chrome profile conflict**: the GUI single-instance lock only prevents duplicate GUI windows. It does not block concurrent CLI runs and cannot let two Chrome instances share one user-data-dir. Use a different `--profile` for each concurrent CLI browser instance; `single` uses the fixed `profiles/browser_single`, so avoid running several CLI single-player processes at once.
- **Cloudflare and site changes**: Turnstile may require a manual checkbox. DOM structure, class names, Socket.IO events, and page protocols can change at any time; the adapters depend on currently observed behavior and are not guaranteed to remain stable.
- **Single-player ad gates**: the “play again / restart / undo” buttons on the single-player page are behind rewarded-ad gates. The adapter restarts by clicking the difficulty start button again.
- **Site AI difficulty is not engine strength**: `extreme` in single-player is the website AI's level. This project's Rapfi strength is controlled by `time_ms`, `threads`, and `strength`.
- **Public matchmaking plays real people**: obey the gomoku.com Terms of Service. The platform prohibits AI, bots, and automated scripts in public online games. Public matchmaking may lead to restrictions or a ban; you assume the risk.
- **Private rooms need informed consent**: play only with informed friends or your own test clients. Do not use the bot to harass strangers.
- **Local state is not tracked**: `engines/` (third-party binaries), `profiles/` (login cookies/browser state), `logs/` (run logs), `games/` (stats history and `games/records/` replay records), `dist/` (local build artifacts), and `gui_config.json` are excluded by `.gitignore` and are not in the repository. Do not commit them. Release archives likewise contain only Git-tracked files and omit these local contents.

<a id="license"></a>
## License and Credits

- **This project's code**: **GNU General Public License v3.0**, see [LICENSE](LICENSE).
- **[Rapfi](https://github.com/dotb1ue/rapfi)**: GPL-3.0 Gomoku engine. `scripts/setup_engine.py` downloads it from the official release; it is **not distributed with this repository**.
- **[anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)**: MIT license. The protocol implementation in `gomoku_bot/headless_client.mjs` was adapted from this project, and the MIT copyright/source notice is preserved in the file header.
- **[gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)**: used only as a reference for gomoku.com front-end behavior; no code was copied.
- gomoku.com and its names and services belong to their respective owners. This project is not affiliated with or endorsed by gomoku.com or the Rapfi project.
