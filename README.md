# gomoku-bot

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-5FA04E?logo=nodedotjs&logoColor=white)
![Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows11&logoColor=white)
![License GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
[![Release v0.2.0](https://img.shields.io/badge/Release-v0.2.0-2EA44F?logo=github)](https://github.com/Suifeng-2077/gomoku-bot/releases/tag/v0.2.0)
[![CI](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml)

[English](README.en.md) | 简体中文

> **gomoku-bot v0.2.0**：Rapfi 引擎 + 浏览器自动点击 / 无浏览器协议直连，带 Tkinter 桌面 GUI、连续对局、战绩统计、账号配置管理与 Windows 一键安装。

> [!WARNING]
> 本项目仅供学习、研究、单人人机或知情同意的私人房测试使用。gomoku.com 服务条款禁止在公开在线对局中使用 AI、机器人或自动脚本；使用公开匹配可能被限制或封禁，风险由使用者自行承担。

<a id="toc"></a>
## 📖 目录

- [项目简介](#overview)
- [界面截图](#screenshot)
- [功能亮点](#features)
- [环境要求](#requirements)
- [安装、一键安装与发布](#installation)
- [快速开始](#quick-start)
- [图形界面与 9 种模式](#gui)
- [连续对局与自动再来一局](#series)
- [战绩统计](#stats)
- [账号配置与单实例](#profiles)
- [单人模式（vs 网站 AI）](#single-player)
- [在线模式：私人房与公开匹配](#online)
- [随机延迟](#random-delay)
- [命令行（CLI）](#cli)
- [配置与参数](#configuration)
- [项目结构](#structure)
- [工作原理](#how-it-works)
- [测试](#testing)
- [常见问题](#faq)
- [已知限制与公平对弈](#limitations)
- [许可与致谢](#license)

<a id="overview"></a>
## 🎯 项目简介

`gomoku-bot` 把开源五子棋引擎 **Rapfi** 接到 gomoku.com：可以陪你在网站的单人页和 AI 下棋，也可以在**知情同意的私人房**里开房、加入或自测；还提供不启动 Chrome 的 Node.js 协议客户端。

**v0.2.0（P0）新增：**

- **连续对局 / 自动再来一局**：按局数上限自动续局，可设置“输一局就停”；CLI 与 GUI 都支持。
- **战绩统计**：每局结果、执子颜色、步数、耗时写入本地历史，汇总胜率、连胜、黑白棋战绩与最近 10 局；GUI 有战绩面板，CLI 输出 `GAME` / `SUMMARY` / `GAMES`。
- **账号配置管理**：在 GUI 中维护多个本地 Chrome 账号配置（`profiles/<name>`），一键登录、清除登录数据；GUI 单实例锁防止重复打开。
- **一键安装与发布**：Windows 双击 `install.bat` 完成依赖、Rapfi、默认配置与桌面快捷方式；打上 `v*` 标签由 GitHub Actions 自动生成 Release 源码包并上传附件。

完整版本记录见 [CHANGELOG.md](CHANGELOG.md)。核心能力：

- **15×15 标准棋盘**，本项目执黑或执白均可。
- **9 种运行模式**：浏览器 / 无浏览器两条链路，覆盖单人人机、私人房、公开匹配和自测。
- **可调棋力**：每手思考时间、线程数、强度都可配置。
- **可复现的随机延迟**：每手从“轮到我”到落子的总等待时间可设为均匀随机或固定值，支持随机种子。
- **桌面 GUI**：实时棋盘、滚动日志、运行状态、战绩面板、配置自动保存/恢复、邀请链接自动复制、账号配置下拉与登录窗口。

<a id="screenshot"></a>
## 📸 界面截图

![GUI 截图：浏览器·单人人机对战，实时棋盘与日志](docs/screenshot.png)

*桌面 GUI（v0.2.0）：完成连续 2 局后的实时棋盘、战绩面板、连续局数/账号配置控件与运行日志。*

<a id="features"></a>
## ✨ 功能亮点

- 🎯 **单人人机对战**：自动打开 gomoku.com 单人页，选择难度和先后手，读取 DOM 棋盘、调用 Rapfi、自动点击交叉点，与网站 AI 对弈。
- 🔁 **连续对局**：`--games N` 或 GUI「连续局数」自动连下多局；支持自动再来一局、输一局就停；公开匹配不自动续局。
- 📊 **战绩统计**：默认写入 `games/history.jsonl`，GUI 战绩面板与 CLI 汇总共用同一份本地历史；可重置或完全关闭持久化。
- 👤 **账号配置管理**：GUI「账号配置」下拉管理 `profiles/<name>`，默认 `browser_single`；「清除登录」删除所选配置的 Cookie/缓存；重复打开 GUI 会被单实例锁拦住并给出中文提示。
- 📦 **一键安装与发布**：`install.bat` 检查 Python/Node、安装依赖与 Rapfi、生成配置并创建桌面快捷方式；GitHub Release 工作流按标签自动打包上传。
- 🌐 **在线私人房**：浏览器或无浏览器模式都可开房；GUI 会自动把邀请链接复制到剪贴板，也可以凭邀请链接加入朋友的对局；私人房支持自动 rematch（对方需同意）。
- 🧪 **私人房自测**：一个脚本对手（总下在靠近中心的第一个空位）陪跑完整流程，并自动接受 rematch，不接触陌生人。
- ⚙️ **浏览器 / 无浏览器双链路**：浏览器模式用正常 Chrome + CDP 自动点击；无浏览器模式由 Node.js 22 直接连 Socket.IO。
- ⏱️ **随机延迟**：可调范围、固定值、随机种子，思考时间计入每手总等待预算。
- 🖥️ **Tkinter 桌面 GUI**：9 种模式下拉选择、实时 15×15 棋盘、日志、开始/停止、配置保存与恢复。
- 🔐 **登录账号**：在所选账号配置的 Chrome profile 里登录一次，下次自动记住；账号 Cookie 只保存在本机，不随仓库分发。

<a id="requirements"></a>
## 🧩 环境要求

| 组件 | 要求 | 说明 |
|---|---|---|
| 操作系统 | **Windows 10/11** | 主要支持平台；`install.bat`、桌面快捷方式、浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写 |
| Python | **3.11+**（实测 3.13） | GUI、控制器、Rapfi 封装、连续对局/战绩、测试 |
| Node.js | **22+** | 无浏览器协议客户端使用内置 `WebSocket`，零第三方 npm 依赖 |
| Google Chrome | 稳定版 | 浏览器模式会弹出真实 Chrome 窗口，并通过 `--remote-debugging-port` + CDP 驱动 |
| Python 依赖 | `requirements.txt` | `playwright`、`py7zr`、`pytest` |

<a id="installation"></a>
## 📦 安装、一键安装与发布

### 方式一：一键安装（Windows）

1. 打开 [GitHub Releases](https://github.com/Suifeng-2077/gomoku-bot/releases)，下载 `v0.2.0` 的 `gomoku-bot-v0.2.0.zip`。
2. 解压到任意目录（路径可含空格）。
3. 双击解压目录根部的 `install.bat`。

`install.bat` 会依次：

1. 检查 `python` 与 `node` 是否在 `PATH`；缺失时给出中文提示并以非零码退出。
2. 执行 `python -m pip install -r requirements.txt` 安装 Python 依赖。
3. 执行 `python scripts\setup_engine.py` 下载并安装 Rapfi（已安装则跳过）。
4. 若 `gui_config.json` **不存在**，从 `gui_config.example.json` 复制一份；已有配置会保留，不覆盖。
5. 调用 `scripts\create_shortcut.ps1` 在当前用户桌面创建快捷方式 **「五子棋机器人」**，指向 `启动五子棋机器人.bat`，图标优先使用 Chrome（找不到时回退 Python）。
6. 打印“安装完成，双击桌面 五子棋机器人 启动”并暂停。

安装完成后双击桌面快捷方式即可启动 GUI。`install.bat` 仅支持 Windows；首次安装需要网络下载 pip 包与 Rapfi release，Rapfi 二进制仍不随仓库分发。

### 方式二：源码安装（开发者）

在 PowerShell 中从仓库根目录执行：

```powershell
git clone https://github.com/Suifeng-2077/gomoku-bot.git
cd gomoku-bot
python -m pip install -r requirements.txt
python scripts/setup_engine.py
```

`setup_engine.py` 会：

1. 从 Rapfi 官方 release `250615` 下载 `Rapfi-engine.7z`（36,786,619 字节，约 35 MiB）。
2. 校验 SHA-256，然后解压到 `engines/rapfi/`。
3. 按 AVXVNNI → AVX2 → SSE 顺序选取可用的 Windows 构建，复制为 `engines/rapfi/pbrain-rapfi.exe`。

Rapfi 使用 GPL-3.0，仓库**不直接打包其二进制**；首次安装需要网络访问 GitHub release。已安装时会跳过下载，可用 `--force` 重新安装。源码目录中也可以直接双击 `install.bat` 完成依赖、引擎、默认配置与快捷方式安装。

可选：复制示例配置。`gui_config.example.json` 现在包含 **18 个配置键**，预置为“浏览器·单人人机对战 / extreme（大师）/ 执黑 / 线程 4”，连续对局默认 `games=1`、`auto_rematch=true`、`stop_on_loss=false`、`profile="browser_single"`。

```powershell
Copy-Item gui_config.example.json gui_config.json
```

### 发布与本地打包（维护者）

- 版本号来源：`gomoku_bot/__init__.py` 的 `__version__`（当前 `0.2.0`）；变更记录见 [CHANGELOG.md](CHANGELOG.md)。
- 打标签推送即可触发 [`.github/workflows/release.yml`](.github/workflows/release.yml)：

```powershell
git tag v0.2.0
git push origin v0.2.0
```

- 工作流在 `v*` 标签推送或手动 `workflow_dispatch`（输入已存在的标签名）时运行：校验标签格式与 HEAD 指向、使用 `git archive` 从 Git 已跟踪文件生成 `dist/gomoku-bot-<标签>.zip`（例如 `v0.2.0` → `dist/gomoku-bot-v0.2.0.zip`），再用 `softprops/action-gh-release@v2` 创建 GitHub Release，上传源码 zip 与 `install.bat`，并自动生成 release notes。
- 本地预览源码包（不会提交 `dist/`）：

```powershell
python scripts/make_release.py
# 也可指定版本号，例如：
python scripts/make_release.py --version 0.2.0-test
```

`make_release.py` 默认读取包版本 `0.2.0`，生成 `dist/gomoku-bot-0.2.0.zip`；归档来自 `git archive HEAD`，**只包含已提交的 Git 跟踪文件**，不会带入 `engines/`、`profiles/`、`logs/`、`games/`、`dist/`、`gui_config.json`。发布前请先提交新文件并打标签，否则它们不会进入归档。

<a id="quick-start"></a>
## 🚀 快速开始

```powershell
# 启动桌面 GUI
python -m gomoku_bot.gui
```

Windows 下也可以双击 `start_gui.bat`、`启动五子棋机器人.bat` 或安装后桌面上的「五子棋机器人」快捷方式。

首次使用建议：

1. 若已复制示例配置或使用 `install.bat`，GUI 会直接选中 **浏览器·单人人机对战**（未复制时内置默认模式是 **浏览器·公开匹配（游客）**，请注意公开匹配风险）。
2. 选好难度与先后手，点击 **▶ 开始**。想连下多局，把「连续局数」设为大于 1，并保持「自动再来一局」勾选；需要输棋即停时勾选「输一局就停」。
3. 如果想用账号对弈，先在「账号配置」选好 profile，再点顶部 **登录账号** 完成一次登录，然后回来开始；未登录也能以游客身份和网站 AI 下棋。

<a id="gui"></a>
## 🖥️ 图形界面与 9 种模式

GUI 顶部有模式下拉框、**▶ 开始 / ■ 停止 / 清空日志 / 登录账号** 与运行状态；设置区包含昵称、脚本对手名、思考时间 ms、线程数、强度、延迟最小/最大、随机种子、最多手数、CF 等待、人机难度、先后手、邀请链接，以及 v0.2.0 新增的 **连续局数、自动再来一局、输一局就停、账号配置、清除登录**。棋盘下方有 **战绩面板与「重置战绩」按钮**。点击开始时配置会校验并保存到本机 `gui_config.json`，下次启动自动恢复。

| # | GUI 模式 | CLI 对应子命令 | 行为 | 自动续局 |
|---|---|---|---|---|
| 1 | 浏览器·单人人机对战 | `single` | 正常 Chrome 打开单人页，选难度/先后手，与网站 AI 对弈 | ✅ 重新点难度开始，保持所选难度与己方 `side` |
| 2 | 浏览器·公开匹配（游客） | `browser-public` | 浏览器以游客身份进入公开队列，匹配真人并用 DOM 点击落子 | ❌ 需重新排队 |
| 3 | 浏览器·私人房开房 | `browser-host` | 浏览器创建私人房，生成并自动复制邀请链接，等待对手加入 | ✅ 点“再来一局/接受再来一局”，对方需同意 |
| 4 | 浏览器·加入私人房 | `browser-join` | 用邀请链接加入私人房，浏览器自动点击落子 | ✅ 同上，对方需同意 |
| 5 | 浏览器·自测（私人房） | `browser-selfplay` | 浏览器开私人房，脚本对手（无浏览器客户端）加入陪练 | ✅ 点页面按钮，脚本对手自动接受 |
| 6 | 无浏览器·公开匹配（游客） | `public` | Node 协议直连公开队列，不启动 Chrome | ❌ 需重新排队 |
| 7 | 无浏览器·自测（私人房） | `selfplay` | 两个协议客户端进入同一私人房，脚本对手陪练 | ✅ 协议 rematch，脚本对手自动接受 |
| 8 | 无浏览器·私人房开房 | `host` | Node 协议创建私人房并输出邀请链接 | ✅ 协议 rematch，对方需接受 |
| 9 | 无浏览器·加入私人房 | `join` | Node 协议凭邀请链接加入私人房 | ✅ 协议 rematch，对方需接受 |

> **“无浏览器”是什么？** 指不启动 Chrome，由 Node.js 直接连 gomoku.com 的 Socket.IO/WebSocket；不是 Playwright 的 headless Chromium。浏览器模式则始终弹出可见的正常 Chrome 窗口。

连续对局时，状态栏会显示 `运行中 · 第 n/m 局`，每局结束日志会输出该局 `GAME` 记录与最新战绩；系列结束后状态栏显示汇总及 `第 played/max 局`。

<a id="series"></a>
## 🔁 连续对局与自动再来一局

**CLI 参数：**

| 参数 | 默认 | 作用 |
|---|---|---|
| `--games N` | `1` | 本轮系列赛最多进行 N 局（正整数） |
| `--auto-rematch` / `--no-auto-rematch` | 开启 | 仅在 `--games > 1` 时决定是否自动请求/接受下一局 |
| `--stop-on-loss` | 关闭 | 记录到一局失败（`loss`）后立即停止系列 |
| `--stats-path PATH` | `games/history.jsonl` | 指定本轮战绩 JSONL 路径 |
| `--no-stats` | 关闭 | 不读取也不写入持久战绩历史（`SUMMARY` 仍按本轮记录计算） |

GUI 对应配置键为 `games`（默认 1）、`auto_rematch`（默认 `true`）、`stop_on_loss`（默认 `false`），均在设置区可改。

**自动续局规则：** 只有同时满足以下条件才会进入下一局：

1. `games > 1` 且 `auto_rematch` 开启；
2. 系列未达到局数上限，且没有收到停止请求；
3. 上一局 `status == "ended"`（自然下完）；`error` / `timeout` / `stopped` / `max_moves` 都不会自动续局；
4. 未开启 `stop_on_loss`，或上一局结果不是 `loss`。

**各模式续局方式：**

- **浏览器单人**：调用单人页的重新开始逻辑，重新点击所选难度与 `side`；下一局仍由你执所选颜色，不会交换颜色。
- **无浏览器私人房**（`selfplay` / `host` / `join`）：通过协议 `rematch`；对手需接受，`selfplay` 的脚本对手会自动接受。
- **浏览器在线私人房**（`browser-selfplay` / `browser-host` / `browser-join`）：点击页面结束遮罩上的 `#online-play-again`（“再来一局 / 接受再来一局(n)”），等待新局真正开始；对方需同意，`browser-selfplay` 的脚本对手会自动接受。
- **公开匹配**（`public` / `browser-public`）：**不自动续局**。每局都需要重新排队匹配对手，请手动再次开始；CLI 会打印 `REMATCH_SKIPPED=...` 并正常结束系列。

若私人房 rematch 被拒绝、失败或超时，系列结束；CLI 会打印 `REMATCH_ERROR=...` 并以退出码 1 结束，GUI 在日志中记录原因。若 `--no-auto-rematch` 或公开模式导致不续局，属于正常停止，不视为错误。

**示例：**

```powershell
# 无浏览器私人房自测：最多 2 局（脚本对手自动接受 rematch）
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80

# 浏览器单人 easy：最多 2 局，保持执黑，随机延迟 0.2-0.5 秒
python -m gomoku_bot.cli single --difficulty easy --side black --games 2 --time-ms 400 --delay-min 0.2 --delay-max 0.5

# 浏览器单人 extreme：最多 5 局，输一局立即停止
python -m gomoku_bot.cli single --difficulty extreme --side black --games 5 --stop-on-loss
```

> [!NOTE]
> `--max-moves` 是单局手数上限；达到上限时该局以 `max_moves` 结束，不会触发自动续局，但仍属于“正常收尾”（CLI 退出码 0）。想让连续对局跑满，请让对局自然结束并确保 `games` 足够大。

<a id="stats"></a>
## 📊 战绩统计

- **默认历史文件**：`games/history.jsonl`（UTF-8 JSON Lines，追加写入；`games/` 已被 `.gitignore` 排除）。CLI 与 GUI 默认共用同一份历史。
- CLI `--stats-path PATH` 可改路径；`--no-stats` 完全关闭持久化，只在本轮进程内汇总。
- GUI 战绩面板启动时从默认历史加载，每局结束刷新；点击 **重置战绩** 会确认后删除 `games/history.jsonl`（不可恢复）。

**每局记录字段（`GameRecord` / JSONL）：**

| 字段 | 含义 |
|---|---|
| `index` | 本轮系列赛内的 1 起始局号 |
| `time` | 本地时间 ISO 字符串 |
| `mode` | 模式标识（如 `browser-single`、`selfplay`、`browser-host`） |
| `my_name` / `opponent` | 己方昵称 / 对手昵称（脚本对手名或配置值） |
| `my_color` | `black` / `white` / `null` |
| `result` | 归一化结果：`win` / `loss` / `draw` / `unknown` |
| `status` / `reason` | 控制器结束状态与原因（如 `ended`、`max_moves`、`error`） |
| `winner` / `loser` | 从适配器最终状态提取的胜者/负者（若有） |
| `moves` / `moves_clicked` | 棋局总手数 / 机器人实际点击手数 |
| `duration_s` | 单局耗时（秒） |
| `difficulty` | 单人模式难度（其他模式为 `null`） |
| `error` | 错误信息（若有） |

**汇总含义（`StatsStore.summary()` / `SUMMARY` / GUI 战绩面板）：**

| 字段 | 含义 |
|---|---|
| `total` | 历史总局数 |
| `wins` / `losses` / `draws` / `unknown` | 胜 / 负 / 和 / 无法判定 |
| `win_rate` | `wins / (wins + losses + draws)`，范围 0–1；没有有效局时为 `0.0`（`unknown` 不计入分母） |
| `streak` | 当前连胜/连败：正数为连胜，负数为连败，和棋或 `unknown` 重置为 0 |
| `best_streak` | 历史最佳连胜 |
| `black` / `white` | 各为 `{"games", "wins", "losses"}`，按己方执子颜色统计 |
| `avg_moves` | 有手数记录的局的平均手数 |
| `avg_duration_s` | 有耗时记录的局的平均耗时（秒） |
| `recent` | 最近最多 10 局的结果字母，旧 → 新：`W` / `L` / `D` / `?` |

**GUI 战绩面板文本示例：**

```text
共 12 局 | 胜 8 负 3 和 1 | 胜率 66.7% | 当前连胜 3 | 最佳 5 | 执黑 6-2 | 执白 2-1 | 平均 32.5 手 / 41.2s
```

- 执黑/执白显示的是“胜-负”；`unknown > 0` 时会在“胜/负/和”后追加 `未知 n`。
- `streak` 为负时显示 `当前连败 n`；为 0 时显示 `当前连胜 0`。
- GUI 的“重置战绩”仅删除默认 `games/history.jsonl`；自定义 `--stats-path` 文件请自行管理。

**CLI 标准输出（每局与系列结束）：**

```text
GAME={"index":1,"time":"...","mode":"...","result":"win",...}
GAME={"index":2,"time":"...","mode":"...","result":"loss",...}
SUMMARY={"total":...,"wins":...,"losses":...,"draws":...,"unknown":...,"win_rate":...,"streak":...,"best_streak":...,"black":{...},"white":{...},"avg_moves":...,"avg_duration_s":...,"recent":[...]}
GAMES=[{...第一局记录...},{...第二局记录...}]
RESULT={...最后一局的旧版结果 JSON，含 final_state...}
```

- `GAME=` 每局一行；`SUMMARY=` 是整个持久历史（或 `--no-stats` 时本轮记录）的汇总；`GAMES=` 是本轮系列的全部记录；`RESULT=` 保留最后一局的旧版输出格式以兼容旧脚本。
- 退出码：所有已打局状态为 `ended` 或 `max_moves`，且没有失败的 rematch 时为 0；出现 `error` / `timeout` / `stopped` 或 rematch 失败时为 1。

<a id="profiles"></a>
## 👤 账号配置与单实例

**账号配置**就是 `profiles/<name>` 这个 Chrome 用户数据目录，登录 Cookie、缓存、Local Storage 都存在里面。换一个配置名就是一套互相隔离的登录数据，可保存多个 gomoku.com 账号。

- 默认配置名：`browser_single`。GUI 的「账号配置」下拉框列出 `profiles/` 下已存在的合法子目录，并始终包含默认项。
- 配置名只允许英文字母、数字、下划线和连字符，长度 1–40；不允许路径分隔符、`..`、空白或 Windows 保留设备名。
- **作用范围**：GUI 的账号配置只作用于顶部 **登录账号** 与 **单人模式**。GUI 的其他浏览器在线模式仍使用各自固定目录（如 `profiles/browser_public`、`profiles/browser_host`、`profiles/browser_join_<昵称>`、`profiles/browser_selfplay_<昵称>`）。无浏览器模式不启动 Chrome，与账号配置无关。
- **登录流程**：先选好「账号配置」→ 点 **登录账号** → 在弹出的 Chrome 右上角登录 gomoku.com → 登录成功后关闭该 Chrome 窗口 → 回 GUI 点开始。登录数据保存在所选 `profiles/<name>`（已加入 `.gitignore`，不会提交）；下次自动记住。单人模式日志会打印当前登录账号或未登录提示。
- **清除登录**：在 GUI 选择某个「账号配置」后点 **清除登录**，确认后会删除整个 `profiles/<name>` 目录（Cookie、缓存全部清除），下次必须重新登录。运行中、配置正被 Chrome 占用或删除失败时会拒绝并给出中文提示；目录不存在则无需清除。操作不可恢复，请谨慎选择配置名。

**单实例锁：**

- GUI 启动时在 `127.0.0.1:47653` 独占绑定一个本地 TCP 端口作为锁；重复打开会提示“已经有一个窗口在运行了…”并退出，正常退出时释放。
- 该锁只防止 **GUI** 重复打开，不阻止 CLI 并发，也不能让两个 Chrome 共用同一个 profile。多个浏览器实例必须使用不同的 Chrome user-data-dir；CLI 并发请为各实例指定不同 `--profile`（并避开固定使用 `profiles/browser_single` 的 `single` 模式）。
- Chrome 配置被占用或浏览器异常时，GUI 会把常见 Playwright/Chrome 错误翻译成中文操作提示（例如“Chrome 配置目录正被占用或已关闭：请先关闭其他机器人窗口/登录窗口，或换一个账号配置”）。

<a id="single-player"></a>
## 🎯 单人模式（vs 网站 AI）

| 设置 | GUI 配置键 / CLI 选项 | 可选值 | 默认 | 说明 |
|---|---|---|---|---|
| 难度 | `single_difficulty` / `--difficulty` | `easy`、`medium`、`hard`、`extreme` | `extreme` | 对应网站 AI 难度；**不是**本项目 Rapfi 的强度 |
| 先后手 | `single_side` / `--side` | `black`、`white` | `black` | 执黑先手或执白后手 |

本项目 Rapfi 的棋力由 `--time-ms`、`--threads`、`--strength` 单独控制；单人模式只负责在网站上选择对手难度和己方颜色。连续对局时每局都重新开始并保持所选难度与 `side`。

**用登录账号打人机：**

1. 在 GUI 中先确保处于空闲状态，选择「账号配置」（默认 `browser_single`），点击顶部 **登录账号**。
2. 在弹出的 Chrome 窗口右上角登录 gomoku.com。
3. 登录成功后关闭该 Chrome 窗口，回到 GUI 点击 **▶ 开始**。
4. 账号保存在所选的 `profiles/<name>`（已加入 `.gitignore`，不会提交）；下次会自动登录。日志会打印 `当前登录账号：...`，未登录时会提示将以游客身份对战。

CLI 等价做法是在单人命令中加 `--login-wait 60`：打开 Chrome 后最多等 60 秒让你手动登录，再开始对局。CLI 的 `single` 固定使用 `profiles/browser_single`；GUI 的 **登录账号** 按钮只打开所选配置的登录窗口，不会在登录后自动开局。

<a id="online"></a>
## 🌐 在线模式：私人房与公开匹配

**私人房（推荐用于测试）：**

- 开房：GUI 选“浏览器·私人房开房”或“无浏览器·私人房开房”，或 CLI 用 `browser-host` / `host`。邀请链接会打印到终端，GUI 还会自动复制到剪贴板。
- 加入：另一方用“加入私人房”并粘贴邀请链接，或 CLI 用 `browser-join` / `join --invite "..."`。
- 自测：`browser-selfplay` / `selfplay` 在私人房内让脚本对手陪练；脚本对手很弱，只找靠近中心的第一个空位，用于验证流程而非测试棋力，并会自动接受 rematch。
- 连续对局：私人房（`selfplay` / `host` / `join` / `browser-selfplay` / `browser-host` / `browser-join`）支持自动再来一局；真实对手需要同意 rematch，拒绝或超时会结束系列。详见[连续对局](#series)。
- 私人房请只邀请知情同意的朋友或你自己的测试客户端；邀请链接含房间 token，不要公开张贴或提交到仓库。

**公开匹配（会匹配真人）：**

- `browser-public`：浏览器游客公开队列 + DOM 点击；`public`：Node 协议游客公开队列，更快、更省资源。
- **公开匹配不自动续局**：每局结束都需要手动重新开始/重新排队，因为续局会重新匹配对手。
- 公开队列可能立刻匹配到真实玩家。**请先确认平台条款与当地规则；本项目不建议也不鼓励在公开在线对局中使用自动化。** 若继续使用，账号被限制、封禁或其他后果由使用者自行承担。

<a id="random-delay"></a>
## ⏱️ 随机延迟

延迟表示**每一手从首次检测到“轮到我”到实际点击的总秒数**：

1. 首次检测到自己回合时，在 `[delay_min, delay_max]` 内均匀采样一个目标总时长并开始计时；`--delay-mode fixed` 时固定取 `delay_min`。
2. 计时包含 Rapfi 的思考时间。引擎算完后若还没到目标时间，就补睡剩余时间；若思考已经超过目标时间，则立刻点击。
3. 对手思考的时间不计入；同一局面不会重复采样或重复点击。
4. `--delay-seed` 只固定延迟序列，便于复现节奏，不改变引擎算法。

注意默认值差异：**GUI 内置延迟为 0.8–2.5 秒，默认启用**；CLI 默认 `--delay-min 0`、`--delay-max` 未设置，**必须同时给出 `--delay-max`（且 `delay_min <= delay_max`）才会启用随机延迟**。延迟只是节奏控制，不是真人操作模拟，也不能保证规避平台检测。

<a id="cli"></a>
## ⌨️ 命令行（CLI）

所有命令在仓库根目录执行，需先安装依赖与 Rapfi。下列命令与 `gomoku_bot/cli.py` 的参数定义一致：

```powershell
# 单人人机：extreme、执黑先手、线程 4、思考 1500ms、随机等待 0.8-2.5s
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# 单人登录等待（在打开的 Chrome 里登录，最多等 60 秒）
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# 单人连续 2 局：easy、执黑、每局思考 400ms、随机延迟 0.2-0.5s
python -m gomoku_bot.cli single --difficulty easy --side black --games 2 --time-ms 400 --delay-min 0.2 --delay-max 0.5

# 单人最多 5 局，输一局就停
python -m gomoku_bot.cli single --difficulty extreme --side black --games 5 --stop-on-loss

# 无浏览器私人房自测：连续 2 局；或仅 1 局、自定义战绩文件、不写战绩
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80
python -m gomoku_bot.cli selfplay --time-ms 300 --max-moves 80
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80 --stats-path logs/my_stats.jsonl
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80 --no-stats

# 私人房：浏览器开房 / 浏览器加入 / 无浏览器开房 / 无浏览器加入
python -m gomoku_bot.cli browser-host --name MyBot --time-ms 1500
python -m gomoku_bot.cli browser-join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot
python -m gomoku_bot.cli host --name MyBot --time-ms 1500
python -m gomoku_bot.cli join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot

# 浏览器私人房自测：脚本对手自动接受 rematch
python -m gomoku_bot.cli browser-selfplay --name MyBot --time-ms 1500 --games 2

# 公开游客匹配（会匹配真人；不自动续局，请先阅读平台条款与风险）
python -m gomoku_bot.cli browser-public --name MyBot --time-ms 1500 --delay-min 0.8 --delay-max 2.5
python -m gomoku_bot.cli public --name MyBot --time-ms 1500 --threads 2 --delay-min 0.8 --delay-max 2.5
```

<a id="configuration"></a>
## ⚙️ 配置与参数

GUI 配置来自 `gui_config.json`（本机生成，**不在仓库中**）；内置默认值定义在 `gomoku_bot/gui_config.py`，共 **18 个配置键**。`gui_config.example.json` 是可选预设：它把模式设为单人人机、线程设为 4。CLI 不读取 `gui_config.json`，使用下方 CLI 默认值。

| 配置键 | CLI 选项 | 默认值 | 说明 |
|---|---|---|---|
| `mode` | —（仅 GUI） | `浏览器·公开匹配（游客）` | GUI 模式；示例配置预设为 `浏览器·单人人机对战` |
| `name` | `--name` | GUI `MyBot`；CLI `GomokuBot` | 本机昵称 |
| `opponent_name` | `--opponent-name` | GUI `Dummy`；CLI `ScriptedOpponent` | 自测脚本对手昵称（仅自测模式） |
| `time_ms` | `--time-ms` | `1500` | Rapfi 每手思考预算（毫秒）；GUI 校验要求 ≥ 50 |
| `threads` | `--threads` | `2` | Rapfi 线程数，≥ 1；示例配置预设 4 |
| `strength` | `--strength` | `100` | Rapfi `INFO STRENGTH`，0–100 |
| `delay_min` | `--delay-min` | GUI `0.8`；CLI `0` | 每手总等待下限（秒） |
| `delay_max` | `--delay-max` | GUI `2.5`；CLI 未设置（禁用随机延迟） | 每手总等待上限（秒）；必须 ≥ `delay_min` |
| — | `--delay-mode` | GUI 固定 `uniform`；CLI `uniform` | `uniform` 均匀随机；`fixed` 固定为 `delay_min` |
| `delay_seed` | `--delay-seed` | GUI `42`；CLI `None` | 随机种子；GUI 留空表示 `None` |
| `max_moves` | `--max-moves` | `100` | 每局最多实际点击手数，≥ 1 |
| `cf_wait` | `--cf-wait` | `45` | 浏览器遇 Cloudflare 验证时等待人工勾选的秒数 |
| `invite` | `--invite` | `""` | 加入私人房所需邀请链接；GUI 选加入模式时必填 |
| `single_difficulty` | `--difficulty` | `extreme` | 单人模式网站 AI 难度：`easy` / `medium` / `hard` / `extreme` |
| `single_side` | `--side` | `black` | 单人模式己方颜色：`black` / `white` |
| `games` | `--games` | `1` | 连续对局总局数，整数 ≥ 1；仅 GUI 配置键 |
| `auto_rematch` | `--auto-rematch` / `--no-auto-rematch` | `true` | 一局正常结束后是否自动请求/接受下一局；仅 `games > 1` 时生效 |
| `stop_on_loss` | `--stop-on-loss` | `false` | 记录到失败后停止连续对局 |
| `profile` | —（GUI 账号配置） | `browser_single` | 登录账号与单人模式使用的 Chrome 配置名；非空，只允许字母数字 `_` `-`，长度 1–40 |

**其他 CLI 选项：**

| 选项 | 默认 | 说明 |
|---|---|---|
| `--games N` | `1` | 本轮最多进行 N 局（正整数） |
| `--auto-rematch` / `--no-auto-rematch` | 开启 | `--games > 1` 时自动续局 / 关闭自动续局 |
| `--stop-on-loss` | 关闭 | 输一局后停止系列 |
| `--stats-path PATH` | `games/history.jsonl` | 指定战绩 JSONL 文件路径 |
| `--no-stats` | 关闭 | 不读取也不写入持久战绩历史 |
| `--engine` | 自动查找 `engines/rapfi/pbrain-rapfi.exe` | 指定 Rapfi 可执行文件 |
| `--profile` | 自动在 `profiles/` 下创建 | 浏览器模式的 Chrome user-data-dir；CLI `single` 固定使用 `profiles/browser_single` |
| `--browser-mode` | `auto` | `auto` / `cdp` / `playwright` |
| `--cdp-url` | 未设置 | 附加到已有 Chrome，例如 `http://127.0.0.1:9222` |
| `--debug-port` | 未设置（自动） | Chrome 远程调试端口 |
| `--slow-mo` | `0` | Playwright 操作放慢毫秒数 |
| `--login-wait` | `0` | 仅 `single`：开局前等待人工登录秒数 |
| `--poll-interval` | CLI `0.05`；GUI `0.08` | 轮询页面/协议状态的间隔（秒） |
| `--confirm-timeout` | `5.0` | 等待落子确认超时（秒） |
| `--start-timeout` | `300.0` | 等待开局超时（秒） |
| `--click-delay` | `0.0` | 未启用随机延迟时的固定点击前等待（秒） |
| `--dry-run` | 关闭 | 只打印引擎建议、不实际落子；需要手动停止 |
| `--log-dir` | `logs/` | CLI 日志目录 |
| `--verbose` | 关闭 | 输出 DEBUG 日志 |

GUI 配置保存前会校验；读取到缺失/损坏配置时回退默认值，单个字段非法时只回退该字段（延迟上下限联合非法时成对回退），未知键忽略。`games` 接受整数值并要求 ≥ 1；`auto_rematch` / `stop_on_loss` 接受布尔值以及 `0/1`、`true/false`、`yes/no`、`on/off`、`是/否` 等写法；`profile` 非法时回退 `browser_single`。非法配置错误信息为中文。

<a id="structure"></a>
## 🗂️ 项目结构

```text
gomoku-bot/
├─ gomoku_bot/
│  ├─ __init__.py          包版本号（__version__ = "0.2.0"）
│  ├─ board.py             棋盘常量与工具（15×15，row/col，0/1/2）
│  ├─ engine.py            Rapfi 持久子进程封装（Gomocup/Piskvork 协议）
│  ├─ controller.py        单局状态机：等开局、判轮次/颜色、问引擎、随机延迟、确认落子
│  ├─ session.py           GameRecord / SeriesRunner：连续对局记录与续局规则
│  ├─ stats.py             normalize_result / StatsStore / 汇总（games/history.jsonl）
│  ├─ profiles.py          账号配置目录管理、占用检测、GUI 单实例锁
│  ├─ site.py              在线页 Playwright 适配器（window.socket + DOM 点击 + rematch）
│  ├─ single_site.py       单人页适配器（DOM 棋盘 + MutationObserver + restart）
│  ├─ headless_client.mjs  Node 22 无依赖 gomoku.com 协议客户端
│  ├─ headless.py          Python 封装（subprocess JSON 行）
│  ├─ headless_site.py     HeadlessClient -> 控制器 site 接口适配
│  ├─ gui.py               Tkinter GUI（9 模式、连续对局、战绩面板、账号配置、登录）
│  ├─ gui_config.py        18 项配置默认值、校验、gui_config.json 原子读写
│  └─ cli.py               命令行入口（连续对局、GAME/SUMMARY/GAMES/RESULT）
├─ scripts/
│  ├─ setup_engine.py      下载并安装 Rapfi 官方 release
│  ├─ create_shortcut.ps1  创建桌面快捷方式「五子棋机器人」
│  ├─ make_release.py      将 Git 已跟踪文件打包为 dist/gomoku-bot-<version>.zip
│  ├─ engine_smoke.py      Rapfi 冒烟
│  └─ headless_smoke.py    协议双客户端私人房测试
├─ tests/
│  ├─ test_controller.py   控制器与延迟测试
│  ├─ test_engine.py       Rapfi 封装测试（需要引擎）
│  ├─ test_gui_config.py   GUI 18 项配置校验/持久化测试
│  ├─ test_headless.py     协议桥离线测试 + 私人房网络测试
│  ├─ test_stats.py        结果归一化、StatsStore、汇总统计测试
│  ├─ test_session.py      GameRecord、SeriesRunner、续局规则测试
│  ├─ test_profiles.py     账号配置管理与单实例锁测试
│  ├─ test_cli_session.py  CLI 连续对局、参数与输出测试
│  ├─ test_release_assets.py 安装脚本、快捷方式、Release 工作流与 CHANGELOG 测试
│  ├─ probe_site.py        在线页探测脚本
│  ├─ probe_single.py      单人页探测脚本
│  └─ manual/
│     ├─ gui_smoke.py          GUI 基础验收（真实 Tk/Chrome）
│     ├─ gui_single_smoke.py   GUI 单人模式验收（真实 Tk/Chrome）
│     ├─ p0_acceptance.py      P0 手动验收（连续对局/战绩面板/账号配置/单实例）
│     └─ README.md             手动验收说明
├─ docs/
│  └─ screenshot.png       GUI 截图
├─ .github/workflows/
│  ├─ ci.yml               CI：无引擎、无网络 8 个测试文件
│  └─ release.yml          Release：标签触发打包并发布 GitHub Release
├─ install.bat             Windows 一键安装（依赖、Rapfi、配置、快捷方式）
├─ CHANGELOG.md            Keep a Changelog 风格变更记录（v0.2.0 / v0.1.0）
├─ gui_config.example.json 可选 GUI 配置预设（18 键）
├─ requirements.txt        Python 依赖
├─ start_gui.bat           Windows GUI 启动器
├─ 启动五子棋机器人.bat     Windows GUI 启动器
├─ LICENSE                 GPL-3.0
├─ README.md               简体中文文档
└─ README.en.md            English documentation
```

> [!NOTE]
> 仓库**不包含** `engines/`、`profiles/`、`logs/`、`games/`、`dist/` 和 `gui_config.json`。这些是本机运行状态、登录 Cookie、下载的第三方二进制、本地战绩、构建产物和本地配置，已被 `.gitignore` 排除；请勿把它们提交到版本库。

<a id="how-it-works"></a>
## 🧠 工作原理

```mermaid
flowchart LR
    subgraph ENTRY["入口"]
        GUI["Tkinter GUI<br/>gomoku_bot/gui.py"]
        CLI["命令行<br/>gomoku_bot/cli.py"]
    end
    CFG["gui_config.py<br/>18 项配置 / 校验 / 原子读写"]
    PROF["profiles.py<br/>账号配置 / 占用检测 / 单实例锁"]
    SESS["SeriesRunner / StatsStore<br/>连续对局规则 / games/history.jsonl"]
    CTRL["BotController<br/>单局状态机 · 延迟 · 确认落子"]
    ENG["RapfiEngine<br/>持久子进程 / BOARD 协议"]
    subgraph ADAPTERS["对局适配层"]
        SINGLE["SinglePlayerSite<br/>Chrome CDP + DOM"]
        ONLINE["GomokuSite<br/>window.socket + DOM + rematch"]
        HEADLESS["HeadlessClient / HeadlessSite<br/>Node 22 Socket.IO"]
    end
    PAGE1["gomoku.com 单人页"]
    PAGE2["gomoku.com 在线页 / Socket.IO"]

    GUI --> CFG
    GUI --> PROF
    GUI --> SESS
    CLI --> SESS
    SESS --> CTRL
    CTRL --> ENG
    CTRL --> SINGLE
    CTRL --> ONLINE
    CTRL --> HEADLESS
    SINGLE --> PAGE1
    ONLINE --> PAGE2
    HEADLESS --> PAGE2
```

### 连续对局、战绩与账号配置

- **每局独立控制器**：`SeriesRunner` 负责本轮记录与续局判断；每局新建一个 `BotController` 和一份事件日志（CLI 为 `events_<mode>_<stamp>_g<index>.jsonl`，GUI 为 `events_gui_<stamp>_g<index>.jsonl`）。一局结束后用适配器最终状态归一化胜负，生成 `GameRecord`；若启用持久化，追加写入 `StatsStore`。
- **续局策略**：`SeriesRunner.should_continue(rec)` 检查停止请求、局数上限、`stop_on_loss` 与结束状态（`error` / `timeout` / `stopped` / `max_moves` 不续局）；CLI/GUI 再结合 `auto_rematch` 决定是否调用 rematch/restart。公开匹配不自动续局。
- **战绩存储**：`StatsStore` 以追加方式写 UTF-8 JSONL；读取时跳过空白、损坏行与非对象行，因此单行损坏不会抹掉其余历史；`summary()` 按时间顺序聚合，`reset()` 删除默认历史文件。
- **账号配置**：`profiles.py` 校验配置名并把 Chrome user-data-dir 限制在 `profiles/<name>` 下；`profile_busy()` 检查 `SingletonLock` / `lockfile` 与 Windows Chrome/Edge 命令行；`acquire_gui_lock()` 用独占本地 TCP 端口实现 GUI 单实例。

### Rapfi：BOARD 协议

- `RapfiEngine` 启动**一个持久子进程**，发送 `START 15` 并等待 `OK`，再发送 `INFO RULE 0`、`INFO TIMEOUT_TURN <ms>`、`INFO THREAD_NUM <n>`、`INFO STRENGTH <0-100>`。
- 每手把完整棋局按真实落子顺序写入 `BOARD x,y,side ... DONE`：`x=col`、`y=row`，`side` 相对引擎（`1`=自己，`2`=对手）。Rapfi 把第一条记录当作黑棋，所以顺序和黑白交替必须正确。
- `BOARD ... DONE` 会立即搜索并返回一行裸坐标 `x,y`；`MESSAGE` / `DEBUG` / `INFO` / `ERROR` 是诊断行，只有整行匹配 `int,int` 才当作落点，避免把日志里的坐标误判为着法。

### 浏览器在线页：CDP + `window.socket`

- 页面 `https://www.gomoku.com/zh-cn/online-battle/` 暴露 `window.socket`；棋盘选择器为 `#online-player-board .board-intersection[data-row][data-col]`，棋子为 `.stone.black-stone` / `.stone.white-stone`。
- 适配器通过 Playwright `add_init_script` 注入轮询钩子（因为初始化脚本运行时 `window.socket` 尚未创建），挂接 Socket.IO 事件流并在 DOM 上兜底核对；落子用 `element.click()` 走页面自己的 `makeMove`。
- `GomokuSite.rematch()` 在结束遮罩出现后点击 `#online-play-again`（等待按钮可用），再等待 `game-restart`/新局 `in_game`；对方拒绝或超时则失败。CLI 与 GUI 的私人房连续对局使用此方法。
- **Cloudflare 说明**：项目实测直接使用 Playwright `launch_persistent_context` 容易遇到 Turnstile 拦截，因此默认启动**正常可见 Chrome**（`--remote-debugging-port`），再用 `connect_over_cdp` 接管。多数启动约 4–6 秒自动通过；若停在验证勾选框，请在打开的 Chrome 窗口里手动点一下。`--cf-wait` / `cf_wait` 控制等待人工处理的秒数。

### 单人页：DOM + `MutationObserver`

- 单人页是普通 DOM 游戏，没有 `window.socket`。棋盘为 `#single-player-board .board-intersection[data-row][data-col]`，棋子为 `.stone.black-stone` / `.stone.white-stone`（排除 `.preview-stone`）。
- 开局：点击 `.side-choice-btn[data-side="black"|"white"]` 选先后手，再点击 `.difficulty-start-btn[data-diff="easy"|"medium"|"hard"|"extreme"]` 开始；棋盘 class `.player-black` / `.player-white` 表示己方颜色。
- 轮次：`#single-player-turn` 的 class 为 `player-turn` / `ai-turn`（附文案兜底）；结束：`.game-end-overlay` 移除 `hidden`，结果文本在 `#single-result-message`。
- 落子顺序：在开局前对棋盘挂载 `MutationObserver`（`childList + subtree`），记录新增棋子并排除预览子，再与 DOM 棋盘交叉核对，保证传给 Rapfi 的 `moves` 是真实顺序。
- 连续对局：`SinglePlayerSite.restart(difficulty, side)` 通过重新点击难度开始按钮开新局，保持所选难度与己方颜色。

### 无浏览器协议：Node 22 Socket.IO

- `gomoku_bot/headless_client.mjs` 只使用 Node 22 内置 `WebSocket`，零第三方 npm 依赖；连接 `wss://gomoku.com/socket.io/?EIO=4&transport=websocket`，处理 Engine.IO v4 握手与 Socket.IO 事件。
- 支持创建/加入私人房、公开队列、取消排队、落子、悔棋/认输（resign）、再来一局（rematch）、离开等；Python 端 `HeadlessClient` 通过 stdin/stdout 的 JSON 行协议驱动 Node 子进程。
- rematch 需要双方同意：`rematch-requested` 后另一方发送 `rematch` 接受；脚本对手会自动接受，随后轮询 `state()` 直到 `status=="in_game"` 且 `gameActive`。
- 协议状态机参考并改写了 MIT 许可的 [anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)，版权与来源声明保留在 `headless_client.mjs` 文件头。

<a id="testing"></a>
## 🧪 测试

### 离线子集（无引擎、无网络，与 CI 相同）

```powershell
$env:GOMOKU_HEADLESS_NETWORK = "0"
$env:GOMOKU_HEADLESS_PUBLIC = "0"
python -m pytest tests/test_controller.py tests/test_gui_config.py tests/test_headless.py tests/test_stats.py tests/test_session.py tests/test_profiles.py tests/test_cli_session.py tests/test_release_assets.py -q
```

- 不需要 Rapfi，也不会连接 gomoku.com；需要本机有 Node 22。
- 本地实测：**601 passed, 3 skipped**（无引擎、无网络口径）。跳过的是默认不运行的联网私人房用例与公开队列 opt-in 探测。

### 全量本地测试（需要 Rapfi 引擎和网络）

```powershell
python -m pytest -q
```

全量本地测试需要先运行 `python scripts/setup_engine.py` 安装 Rapfi，并允许 `tests/test_headless.py` 的联网私人房用例访问 gomoku.com；公开队列探测仍需显式设置 `GOMOKU_HEADLESS_PUBLIC=1` 才会运行。全量通过数取决于本机引擎、网络与站点状态，本文档只固定记录上面的离线实测口径。

### CI 工作流

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 `push`、`pull_request` 和手动触发时运行：

- `ubuntu-latest`，Python `3.12` / `3.13` 矩阵，Node.js 22。
- `pip install -r requirements.txt`，**不下载引擎、不安装浏览器**。
- 语法检查：`node --check gomoku_bot/headless_client.mjs`、`python -m py_compile gomoku_bot/*.py scripts/setup_engine.py`。
- 设置 `GOMOKU_HEADLESS_NETWORK=0`、`GOMOKU_HEADLESS_PUBLIC=0`，运行上面 8 个测试文件的离线子集：`test_controller.py`、`test_gui_config.py`、`test_headless.py`、`test_stats.py`、`test_session.py`、`test_profiles.py`、`test_cli_session.py`、`test_release_assets.py`。

### 手动 GUI 验收（真实 Tk + Chrome，仅本地）

```powershell
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh
python tests/manual/p0_acceptance.py --fresh
```

前两个脚本会启动真实 Tk 窗口和 Chrome（单人页/私人房流程），不属于默认 pytest，也不会在 CI 运行；详见 `tests/manual/README.md`。`p0_acceptance.py` 是 v0.2.0 的 P0 手动验收脚本，会独占真实 Tk + Chrome，验证连续 2 局、战绩面板、账号配置控件与单实例锁（把 QA 配置/战绩重定向到 `logs/`，不修改真实历史与登录数据；用法见脚本头部说明）。另有 `scripts/engine_smoke.py`（Rapfi 冒烟）和 `scripts/headless_smoke.py`（协议双客户端私人房冒烟）。

<a id="faq"></a>
## ❓ 常见问题

**Q：启动 GUI 后提示找不到 Rapfi？**
先运行 `python scripts/setup_engine.py`，或使用 `install.bat` 一键安装；确认 `engines/rapfi/pbrain-rapfi.exe` 存在。离线测试不需要引擎。

**Q：点了「自动再来一局」和连续局数 >1，为什么只下了一局？**
检查：① 模式是否支持自动续局（公开匹配不续局）；② 上一局是否以 `ended` 自然结束（`max_moves` / `error` / `timeout` / `stopped` 不续局）；③ 是否勾选了「输一局就停」且上局失败；④ 私人房对手是否同意 rematch（拒绝/超时会结束系列）。日志会给出对应原因。

**Q：战绩文件在哪里？怎么清空？**
默认 `games/history.jsonl`，已被 `.gitignore` 排除。GUI 点「重置战绩」确认后会删除它；也可在退出程序后手动删除。CLI 可用 `--stats-path` 写到别处，或用 `--no-stats` 完全关闭持久化。

**Q：为什么提示“已经有一个窗口在运行了”或“Chrome 配置目录正被占用”？**
GUI 有单实例锁，重复打开会提示已有窗口；请先关闭旧窗口。Chrome profile 被其他机器人窗口或登录窗口占用时，请关闭占用它的窗口，或在「账号配置」换一个 profile。CLI 并发运行请为各实例使用不同的 `--profile`。

**Q：点「清除登录」会删除什么？**
会删除当前所选账号配置对应的整个 `profiles/<name>` 目录（Cookie、缓存等全部数据），下次需要重新登录；运行中或配置被占用时会拒绝。操作前会确认，且只影响所选配置，不会删除在线模式的固定目录。

**Q：账号配置能用于在线模式吗？**
不能。GUI 的账号配置只作用于「登录账号」和「单人模式」；其他浏览器在线模式继续使用各自的固定 profile 目录，无浏览器模式不启动 Chrome。

**Q：无浏览器模式能用登录账号吗？**
不能。账号登录按钮与 `profiles/` 只用于浏览器单人模式；Node 协议客户端以游客身份连接（`isAuthenticated: false`）。

**Q：浏览器卡在 Cloudflare 验证？**
在自动打开的 Chrome 窗口里手动点一下验证勾选框；`cf_wait` 默认等待 45 秒。如果站点改版或验证方式变化，需要更新选择器或人工处理。

**Q：为什么选了 `extreme` 还是下不过网站 AI？**
`extreme` 是网站 AI 的难度，不是本项目引擎强度；请调大 `--time-ms`、`--threads`，并确认 `--strength 100`。网站大师难度本身也使用 Rapfi WASM，首次加载模型约 1–3 秒，之后每手约 1–6 秒。

**Q：随机延迟能避免被检测吗？**
不能保证。延迟只控制每手总等待时间；公开在线对局使用自动化本身违反平台条款，请只在单人页或知情同意的私人房使用。

<a id="limitations"></a>
## ⚠️ 已知限制与公平对弈

- **Windows 优先**：`install.bat`、桌面快捷方式、浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写；其他平台需要自行适配 Chrome/引擎。
- **一键安装仅 Windows**：`install.bat` 依赖 `cmd` 与 PowerShell；需要系统中已安装 Python、Node.js，并确保它们在 `PATH` 中。首次安装需要网络下载依赖和 Rapfi。
- **公开匹配不自动续局**：`public` / `browser-public` 每局都要手动重新开始/重新排队匹配对手。
- **浏览器在线 rematch 依赖对手与页面**：`browser-host` / `browser-join` 等点击“再来一局/接受再来一局”需要对方同意；对方拒绝、超时、页面按钮变化或 Cloudflare 拦截都会导致续局失败并结束系列。
- **多开同一 Chrome 配置会冲突**：GUI 单实例锁只防 GUI 重复打开，不阻止 CLI 并发，也不能让两个 Chrome 共用同一个 user-data-dir。CLI 并发请为各实例指定不同 `--profile`；`single` 固定使用 `profiles/browser_single`，请避免同时运行多个单人 CLI。
- **Cloudflare / 站点变更**：Turnstile 可能要求人工勾选；DOM、class、Socket.IO 事件或页面协议随时可能改版，适配器依赖当前观察到的行为，不保证长期稳定。
- **单人页广告闸门**：“再来一局/重新开始/悔棋”按钮带激励广告闸门；适配器重开走“重新点难度开始按钮”的路径。
- **站点 AI 与引擎强度不同**：单人页 `extreme` 是网站 AI 难度；本项目 Rapfi 的棋力由 `time_ms`、`threads`、`strength` 控制。
- **公开匹配会打真人**：请遵守 gomoku.com 服务条款；平台禁止在公开在线对局中使用 AI、机器人或自动脚本，使用公开匹配可能被限制或封禁，风险由使用者自行承担。
- **私人房须知情同意**：只与知情同意的朋友或自己的测试客户端对弈；不要用脚本骚扰陌生人。
- **随机延迟不是隐身**：它只调整落子节奏，不改变自动化本质，也不承诺规避检测。
- **本地状态不入库**：`engines/`（第三方二进制）、`profiles/`（登录 Cookie/浏览器状态）、`logs/`（运行日志）、`games/`（战绩）、`dist/`（本地打包产物）和 `gui_config.json` 已被 `.gitignore` 排除，仓库不包含它们；请勿提交。Release 归档同样只含 Git 已跟踪文件，不打包这些本地内容。

<a id="license"></a>
## 📄 许可与致谢

- **本项目代码**：**GNU General Public License v3.0**，见 [LICENSE](LICENSE)。
- **[Rapfi](https://github.com/dotb1ue/rapfi)**：GPL-3.0 五子棋引擎，由 `scripts/setup_engine.py` 从官方 release 下载，**不随本仓库分发**。
- **[anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)**：MIT 许可；`gomoku_bot/headless_client.mjs` 的协议实现参考/改写自该项目，文件头保留 MIT 版权与来源声明。
- **[gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)**：仅作 gomoku.com 前端行为参考，未复制其代码。
- gomoku.com 及相关名称、服务归其各自权利人所有；本项目与 gomoku.com、Rapfi 官方无隶属关系，也未获其背书。
