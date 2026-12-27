# gomoku-bot

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-5FA04E?logo=nodedotjs&logoColor=white)
![Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows11&logoColor=white)
![License GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
[![CI](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml)

[English](README.en.md) | 简体中文

> **gomoku.com 五子棋自动机器人**：Rapfi 引擎 + 浏览器自动点击 / 无浏览器协议直连，带 Tkinter 桌面 GUI。

> [!WARNING]
> 本项目仅供学习、研究、单人人机或知情同意的私人房测试使用。gomoku.com 服务条款禁止在公开在线对局中使用 AI、机器人或自动脚本；使用公开匹配可能被限制或封禁，风险由使用者自行承担。

<a id="toc"></a>
## 📖 目录

- [项目简介](#overview)
- [界面截图](#screenshot)
- [功能亮点](#features)
- [环境要求](#requirements)
- [安装](#installation)
- [快速开始](#quick-start)
- [图形界面与 9 种模式](#gui)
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

- **15×15 标准棋盘**，本项目执黑或执白均可。
- **9 种运行模式**：浏览器 / 无浏览器两条链路，覆盖单人人机、私人房、公开匹配和自测。
- **可调棋力**：每手思考时间、线程数、强度都可配置。
- **可复现的随机延迟**：每手从“轮到我”到落子的总等待时间可设为均匀随机或固定值，支持随机种子。
- **桌面 GUI**：实时棋盘、滚动日志、运行状态、配置自动保存/恢复、邀请链接自动复制、一键打开登录窗口。

<a id="screenshot"></a>
## 📸 界面截图

![GUI 截图：浏览器·单人人机对战，实时棋盘与日志](docs/screenshot.png)

*桌面 GUI：在“浏览器·单人人机对战”模式下完成一局后的实时棋盘、设置与运行日志。*

<a id="features"></a>
## ✨ 功能亮点

- 🎯 **单人人机对战**：自动打开 gomoku.com 单人页，选择难度和先后手，读取 DOM 棋盘、调用 Rapfi、自动点击交叉点，与网站 AI 对弈。
- 🌐 **在线私人房**：浏览器或无浏览器模式都可开房；GUI 会自动把邀请链接复制到剪贴板，也可以凭邀请链接加入朋友的对局。
- 🧪 **私人房自测**：一个脚本对手（总下在靠近中心的第一个空位）陪跑完整流程，不接触陌生人。
- ⚙️ **浏览器 / 无浏览器双链路**：浏览器模式用正常 Chrome + CDP 自动点击；无浏览器模式由 Node.js 22 直接连 Socket.IO。
- ⏱️ **随机延迟**：可调范围、固定值、随机种子，思考时间计入每手总等待预算。
- 🖥️ **Tkinter 桌面 GUI**：9 种模式下拉选择、实时 15×15 棋盘、日志、开始/停止、配置保存与恢复。
- 🔐 **登录账号**：在机器人专用 Chrome profile 里登录一次，下次自动记住；账号 Cookie 只保存在本机，不随仓库分发。

<a id="requirements"></a>
## 🧩 环境要求

| 组件 | 要求 | 说明 |
|---|---|---|
| 操作系统 | **Windows 10/11** | 主要支持平台；浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写 |
| Python | **3.11+**（实测 3.13） | GUI、控制器、Rapfi 封装、测试 |
| Node.js | **22+** | 无浏览器协议客户端使用内置 `WebSocket`，零第三方 npm 依赖 |
| Google Chrome | 稳定版 | 浏览器模式会弹出真实 Chrome 窗口，并通过 `--remote-debugging-port` + CDP 驱动 |
| Python 依赖 | `requirements.txt` | `playwright`、`py7zr`、`pytest` |

<a id="installation"></a>
## 📦 安装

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

Rapfi 使用 GPL-3.0，仓库**不直接打包其二进制**；首次安装需要网络访问 GitHub release。已安装时会跳过下载，可用 `--force` 重新安装。

可选：复制示例配置，预置为“浏览器·单人人机对战 / 大师难度 / 执黑 / 线程 4”。

```powershell
Copy-Item gui_config.example.json gui_config.json
```

<a id="quick-start"></a>
## 🚀 快速开始

```powershell
# 启动桌面 GUI
python -m gomoku_bot.gui
```

Windows 下也可以双击 `start_gui.bat` 或 `启动五子棋机器人.bat`。

首次使用建议：

1. 若已复制示例配置，GUI 会直接选中 **浏览器·单人人机对战**（未复制时内置默认模式是 **浏览器·公开匹配（游客）**，请注意公开匹配风险）。
2. 选好难度与先后手，点击 **▶ 开始**。
3. 如果想用账号对弈，先点顶部 **登录账号** 完成一次登录，再回来开始；未登录也能以游客身份和网站 AI 下棋。

<a id="gui"></a>
## 🖥️ 图形界面与 9 种模式

GUI 提供模式下拉框、设置表单、实时棋盘、日志、开始/停止/清空日志，以及顶部 **登录账号** 按钮。点击开始时配置会校验并保存到本机 `gui_config.json`，下次启动自动恢复。

| # | GUI 模式 | CLI 对应子命令 | 行为 |
|---|---|---|---|
| 1 | 浏览器·单人人机对战 | `single` | 正常 Chrome 打开单人页，选难度/先后手，与网站 AI 对弈 |
| 2 | 浏览器·公开匹配（游客） | `browser-public` | 浏览器以游客身份进入公开队列，匹配真人并用 DOM 点击落子 |
| 3 | 浏览器·私人房开房 | `browser-host` | 浏览器创建私人房，生成并自动复制邀请链接，等待对手加入 |
| 4 | 浏览器·加入私人房 | `browser-join` | 用邀请链接加入私人房，浏览器自动点击落子 |
| 5 | 浏览器·自测（私人房） | `browser-selfplay` | 浏览器开私人房，脚本对手（无浏览器客户端）加入陪练 |
| 6 | 无浏览器·公开匹配（游客） | `public` | Node 协议直连公开队列，不启动 Chrome |
| 7 | 无浏览器·自测（私人房） | `selfplay` | 两个协议客户端进入同一私人房，脚本对手陪练 |
| 8 | 无浏览器·私人房开房 | `host` | Node 协议创建私人房并输出邀请链接 |
| 9 | 无浏览器·加入私人房 | `join` | Node 协议凭邀请链接加入私人房 |

> **“无浏览器”是什么？** 指不启动 Chrome，由 Node.js 直接连 gomoku.com 的 Socket.IO/WebSocket；不是 Playwright 的 headless Chromium。浏览器模式则始终弹出可见的正常 Chrome 窗口。

<a id="single-player"></a>
## 🎯 单人模式（vs 网站 AI）

| 设置 | GUI 配置键 / CLI 选项 | 可选值 | 默认 | 说明 |
|---|---|---|---|---|
| 难度 | `single_difficulty` / `--difficulty` | `easy`、`medium`、`hard`、`extreme` | `extreme` | 对应网站 AI 难度；**不是**本项目 Rapfi 的强度 |
| 先后手 | `single_side` / `--side` | `black`、`white` | `black` | 执黑先手或执白后手 |

本项目 Rapfi 的棋力由 `--time-ms`、`--threads`、`--strength` 单独控制；单人模式只负责在网站上选择对手难度和己方颜色。

**用登录账号打人机：**

1. 在 GUI 中先确保处于空闲状态，点击顶部 **登录账号**。
2. 在弹出的 Chrome 窗口右上角登录 gomoku.com。
3. 登录成功后关闭该 Chrome 窗口，回到 GUI 点击 **▶ 开始**。
4. 账号保存在本机相对路径 `profiles/browser_single`（已加入 `.gitignore`，不会提交）；下次会自动登录。单人模式日志会打印 `当前登录账号：...`，未登录时会提示将以游客身份对战。

CLI 等价做法是在单人命令中加 `--login-wait 60`：打开 Chrome 后最多等 60 秒让你手动登录，再开始对局。GUI 的 **登录账号** 按钮只打开登录窗口，不会在登录后自动开局。

<a id="online"></a>
## 🌐 在线模式：私人房与公开匹配

**私人房（推荐用于测试）：**

- 开房：GUI 选“浏览器·私人房开房”或“无浏览器·私人房开房”，或 CLI 用 `browser-host` / `host`。邀请链接会打印到终端，GUI 还会自动复制到剪贴板。
- 加入：另一方用“加入私人房”并粘贴邀请链接，或 CLI 用 `browser-join` / `join --invite "..."`。
- 自测：`browser-selfplay` / `selfplay` 在私人房内让脚本对手陪练；脚本对手很弱，只找靠近中心的第一个空位，用于验证流程而非测试棋力。
- 私人房请只邀请知情同意的朋友或你自己的测试客户端；邀请链接含房间 token，不要公开张贴或提交到仓库。

**公开匹配（会匹配真人）：**

- `browser-public`：浏览器游客公开队列 + DOM 点击；`public`：Node 协议游客公开队列，更快、更省资源。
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
# 单人人机：大师难度、执黑先手、线程 4、思考 1500ms、随机等待 0.8-2.5s
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# 单人登录等待（在打开的 Chrome 里登录，最多等 60 秒）
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# 简单难度快速自测
python -m gomoku_bot.cli single --difficulty easy --side black --time-ms 500 --delay-min 0.2 --delay-max 0.5 --max-moves 80

# 私人房：浏览器开房 / 浏览器加入 / 无浏览器开房 / 无浏览器加入
python -m gomoku_bot.cli browser-host --name MyBot --time-ms 1500
python -m gomoku_bot.cli browser-join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot
python -m gomoku_bot.cli host --name MyBot --time-ms 1500
python -m gomoku_bot.cli join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot

# 私人房自测：无浏览器 / 浏览器开房 + 脚本对手
python -m gomoku_bot.cli selfplay --time-ms 300
python -m gomoku_bot.cli browser-selfplay --name MyBot --time-ms 1500

# 公开游客匹配（会匹配真人；请先阅读平台条款与风险）
python -m gomoku_bot.cli browser-public --name MyBot --time-ms 1500 --delay-min 0.8 --delay-max 2.5
python -m gomoku_bot.cli public --name MyBot --time-ms 1500 --threads 2 --delay-min 0.8 --delay-max 2.5
```

<a id="configuration"></a>
## ⚙️ 配置与参数

GUI 配置来自 `gui_config.json`（本机生成，**不在仓库中**）；内置默认值定义在 `gomoku_bot/gui_config.py`。`gui_config.example.json` 是可选预设：它把模式设为单人人机、线程设为 4。CLI 不读取 `gui_config.json`，使用下方 CLI 默认值。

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
| `max_moves` | `--max-moves` | `100` | 最多实际点击手数，≥ 1 |
| `cf_wait` | `--cf-wait` | `45` | 浏览器遇 Cloudflare 验证时等待人工勾选的秒数 |
| `invite` | `--invite` | `""` | 加入私人房所需邀请链接；GUI 选加入模式时必填 |
| `single_difficulty` | `--difficulty` | `extreme` | 单人模式网站 AI 难度：`easy` / `medium` / `hard` / `extreme` |
| `single_side` | `--side` | `black` | 单人模式己方颜色：`black` / `white` |

**其他 CLI 选项：**

| 选项 | 默认 | 说明 |
|---|---|---|
| `--engine` | 自动查找 `engines/rapfi/pbrain-rapfi.exe` | 指定 Rapfi 可执行文件 |
| `--profile` | 自动在 `profiles/` 下创建 | 浏览器模式的 Chrome user-data-dir；单人模式固定 `profiles/browser_single` |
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

GUI 配置保存前会校验；读取到缺失/损坏配置时回退默认值，单个字段非法时只回退该字段（延迟上下限联合非法时成对回退），未知键忽略。非法配置错误信息为中文。

<a id="structure"></a>
## 🗂️ 项目结构

```text
gomoku-bot/
├─ gomoku_bot/
│  ├─ board.py             棋盘常量与工具（15×15，row/col，0/1/2）
│  ├─ engine.py            Rapfi 持久子进程封装（Gomocup/Piskvork 协议）
│  ├─ controller.py        状态机：等开局、判轮次/颜色、问引擎、随机延迟、确认落子
│  ├─ site.py              在线页 Playwright 适配器（window.socket 事件 + DOM 点击）
│  ├─ single_site.py       单人页适配器（DOM 棋盘 + MutationObserver + 回合 class）
│  ├─ headless_client.mjs  Node 22 无依赖 gomoku.com 协议客户端
│  ├─ headless.py          Python 封装（subprocess JSON 行）
│  ├─ headless_site.py     HeadlessClient -> 控制器 site 接口适配
│  ├─ gui.py               Tkinter GUI（9 种模式、实时棋盘、日志、登录账号）
│  ├─ gui_config.py        配置默认值、校验、gui_config.json 原子读写
│  └─ cli.py               命令行入口
├─ scripts/
│  ├─ setup_engine.py      下载并安装 Rapfi 官方 release
│  ├─ engine_smoke.py      Rapfi 冒烟
│  └─ headless_smoke.py    协议双客户端私人房测试
├─ tests/
│  ├─ test_controller.py   控制器与延迟测试
│  ├─ test_engine.py       Rapfi 封装测试
│  ├─ test_gui_config.py   GUI 配置校验/持久化测试
│  ├─ test_headless.py     协议桥离线测试 + 私人房网络测试
│  ├─ probe_site.py        在线页探测脚本
│  ├─ probe_single.py      单人页探测脚本
│  └─ manual/
│     ├─ gui_smoke.py          GUI 基础验收（真实 Tk/Chrome）
│     ├─ gui_single_smoke.py   GUI 单人模式验收（真实 Tk/Chrome）
│     └─ README.md             手动验收说明
├─ docs/
│  └─ screenshot.png       GUI 截图
├─ .github/workflows/ci.yml  CI：无引擎、无网络基础测试
├─ gui_config.example.json   可选 GUI 配置预设
├─ requirements.txt          Python 依赖
├─ start_gui.bat             Windows GUI 启动器
├─ 启动五子棋机器人.bat        Windows GUI 启动器
├─ LICENSE                   GPL-3.0
├─ README.md                 简体中文文档
└─ README.en.md              English documentation
```

> [!NOTE]
> 仓库**不包含** `engines/`、`profiles/`、`logs/` 和 `gui_config.json`。这些是本机运行状态、登录 Cookie、下载的第三方二进制和本地配置，已被 `.gitignore` 排除；请勿把它们提交到版本库。

<a id="how-it-works"></a>
## 🧠 工作原理

```mermaid
flowchart LR
    subgraph ENTRY["入口"]
        GUI["Tkinter GUI<br/>gomoku_bot/gui.py"]
        CLI["命令行<br/>gomoku_bot/cli.py"]
    end
    CFG["gui_config.py<br/>校验 / 原子读写"]
    CTRL["BotController<br/>轮次 · 延迟 · 确认落子"]
    ENG["RapfiEngine<br/>持久子进程 / BOARD 协议"]
    subgraph ADAPTERS["对局适配层"]
        SINGLE["SinglePlayerSite<br/>Chrome CDP + DOM"]
        ONLINE["GomokuSite<br/>window.socket + DOM"]
        HEADLESS["HeadlessClient / HeadlessSite<br/>Node 22 Socket.IO"]
    end
    PAGE1["gomoku.com 单人页"]
    PAGE2["gomoku.com 在线页 / Socket.IO"]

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

### Rapfi：BOARD 协议

- `RapfiEngine` 启动**一个持久子进程**，发送 `START 15` 并等待 `OK`，再发送 `INFO RULE 0`、`INFO TIMEOUT_TURN <ms>`、`INFO THREAD_NUM <n>`、`INFO STRENGTH <0-100>`。
- 每手把完整棋局按真实落子顺序写入 `BOARD x,y,side ... DONE`：`x=col`、`y=row`，`side` 相对引擎（`1`=自己，`2`=对手）。Rapfi 把第一条记录当作黑棋，所以顺序和黑白交替必须正确。
- `BOARD ... DONE` 会立即搜索并返回一行裸坐标 `x,y`；`MESSAGE` / `DEBUG` / `INFO` / `ERROR` 是诊断行，只有整行匹配 `int,int` 才当作落点，避免把日志里的坐标误判为着法。

### 浏览器在线页：CDP + `window.socket`

- 页面 `https://www.gomoku.com/zh-cn/online-battle/` 暴露 `window.socket`；棋盘选择器为 `#online-player-board .board-intersection[data-row][data-col]`，棋子为 `.stone.black-stone` / `.stone.white-stone`。
- 适配器通过 Playwright `add_init_script` 注入轮询钩子（因为初始化脚本运行时 `window.socket` 尚未创建），挂接 Socket.IO 事件流并在 DOM 上兜底核对；落子用 `element.click()` 走页面自己的 `makeMove`。
- **Cloudflare 说明**：项目实测直接使用 Playwright `launch_persistent_context` 容易遇到 Turnstile 拦截，因此默认启动**正常可见 Chrome**（`--remote-debugging-port`），再用 `connect_over_cdp` 接管。多数启动约 4–6 秒自动通过；若停在验证勾选框，请在打开的 Chrome 窗口里手动点一下。`--cf-wait` / `cf_wait` 控制等待人工处理的秒数。

### 单人页：DOM + `MutationObserver`

- 单人页是普通 DOM 游戏，没有 `window.socket`。棋盘为 `#single-player-board .board-intersection[data-row][data-col]`，棋子为 `.stone.black-stone` / `.stone.white-stone`（排除 `.preview-stone`）。
- 开局：点击 `.side-choice-btn[data-side="black"|"white"]` 选先后手，再点击 `.difficulty-start-btn[data-diff="easy"|"medium"|"hard"|"extreme"]` 开始；棋盘 class `.player-black` / `.player-white` 表示己方颜色。
- 轮次：`#single-player-turn` 的 class 为 `player-turn` / `ai-turn`（附文案兜底）；结束：`.game-end-overlay` 移除 `hidden`，结果文本在 `#single-result-message`。
- 落子顺序：在开局前对棋盘挂载 `MutationObserver`（`childList + subtree`），记录新增棋子并排除预览子，再与 DOM 棋盘交叉核对，保证传给 Rapfi 的 `moves` 是真实顺序。

### 无浏览器协议：Node 22 Socket.IO

- `gomoku_bot/headless_client.mjs` 只使用 Node 22 内置 `WebSocket`，零第三方 npm 依赖；连接 `wss://gomoku.com/socket.io/?EIO=4&transport=websocket`，处理 Engine.IO v4 握手与 Socket.IO 事件。
- 支持创建/加入私人房、公开队列、取消排队、落子、悔棋/认输（resign）、再来一局（rematch）、离开等；Python 端 `HeadlessClient` 通过 stdin/stdout 的 JSON 行协议驱动 Node 子进程。
- 协议状态机参考并改写了 MIT 许可的 [anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)，版权与来源声明保留在 `headless_client.mjs` 文件头。

<a id="testing"></a>
## 🧪 测试

### 全量本地测试（需要 Rapfi 引擎，部分用例联网）

```powershell
python -m pytest -q
```

- 需先运行 `python scripts/setup_engine.py`，引擎相关测试依赖 `engines/rapfi/pbrain-rapfi.exe`。
- `tests/test_headless.py` 默认会创建真实 gomoku.com 私人房做双客户端协议测试；公开队列探测是 opt-in（`GOMOKU_HEADLESS_PUBLIC=1` 才运行）。
- 本项目在已安装引擎、网络可用的本地环境实测：**237 passed, 1 skipped**；跳过的是默认不运行的公开队列 opt-in 探测。

### 无引擎、无网络子集（与 CI 相同）

```powershell
$env:GOMOKU_HEADLESS_NETWORK = "0"
$env:GOMOKU_HEADLESS_PUBLIC = "0"
python -m pytest tests/test_controller.py tests/test_gui_config.py tests/test_headless.py -q
```

- 不需要 Rapfi，也不会连接 gomoku.com；`test_headless.py` 只跑 Node 桥与本地协议逻辑，需要本机有 Node 22。
- 本地按此口径实测：**216 passed, 3 skipped**（两个联网私人房用例 + 一个公开队列 opt-in 用例被跳过）。

### CI 工作流

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 `push`、`pull_request` 和手动触发时运行：

- `ubuntu-latest`，Python `3.12` / `3.13` 矩阵，Node.js 22。
- `pip install -r requirements.txt`，**不下载引擎、不安装浏览器**。
- 语法检查：`node --check gomoku_bot/headless_client.mjs`、`python -m py_compile gomoku_bot/*.py scripts/setup_engine.py`。
- 设置 `GOMOKU_HEADLESS_NETWORK=0`、`GOMOKU_HEADLESS_PUBLIC=0`，只运行上面的无引擎无网络 pytest 子集。

### 手动 GUI 验收（真实 Tk + Chrome，仅本地）

```powershell
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh
```

这两个脚本会启动真实 Tk 窗口和 Chrome（单人页/私人房流程），不属于默认 pytest，也不会在 CI 运行；详见 `tests/manual/README.md`。另有 `scripts/engine_smoke.py`（Rapfi 冒烟）和 `scripts/headless_smoke.py`（协议双客户端私人房冒烟）。

<a id="faq"></a>
## ❓ 常见问题

**Q：启动 GUI 后提示找不到 Rapfi？**
先运行 `python scripts/setup_engine.py`，确认 `engines/rapfi/pbrain-rapfi.exe` 存在；离线测试不需要引擎。

**Q：点“登录账号”登录后，为什么日志还说未登录？**
登录窗口必须使用机器人专用 profile 并成功登录 gomoku.com，之后**关闭该 Chrome 窗口**再回到 GUI 点开始。不要同时用同一 profile 再开另一个 Chrome。CLI 的 `--login-wait` 是在已打开的 Chrome 里等待登录完成。

**Q：无浏览器模式能用登录账号吗？**
不能。账号登录按钮与 `profiles/browser_single` 只用于浏览器单人模式；Node 协议客户端以游客身份连接（`isAuthenticated: false`）。

**Q：浏览器卡在 Cloudflare 验证？**
在自动打开的 Chrome 窗口里手动点一下验证勾选框；`cf_wait` 默认等待 45 秒。如果站点改版或验证方式变化，需要更新选择器或人工处理。

**Q：为什么选了 `extreme` 还是下不过网站 AI？**
`extreme` 是网站 AI 的难度，不是本项目引擎强度；请调大 `--time-ms`、`--threads`，并确认 `--strength 100`。网站大师难度本身也使用 Rapfi WASM，首次加载模型约 1–3 秒，之后每手约 1–6 秒。

**Q：随机延迟能避免被检测吗？**
不能保证。延迟只控制每手总等待时间；公开在线对局使用自动化本身违反平台条款，请只在单人页或知情同意的私人房使用。

<a id="limitations"></a>
## ⚠️ 已知限制与公平对弈

- **Windows 优先**：浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写；其他平台需要自行适配 Chrome/引擎。
- **Cloudflare / 站点变更**：Turnstile 可能要求人工勾选；DOM、class、Socket.IO 事件或页面协议随时可能改版，适配器依赖当前观察到的行为，不保证长期稳定。
- **单人页广告闸门**：“再来一局/重新开始/悔棋”按钮带激励广告闸门；适配器重开走“重新点难度开始按钮”的路径。
- **站点 AI 与引擎强度不同**：单人页 `extreme` 是网站 AI 难度；本项目 Rapfi 的棋力由 `time_ms`、`threads`、`strength` 控制。
- **公开匹配会打真人**：请遵守 gomoku.com 服务条款；平台禁止在公开在线对局中使用 AI、机器人或自动脚本，使用公开匹配可能被限制或封禁，风险由使用者自行承担。
- **私人房须知情同意**：只与知情同意的朋友或自己的测试客户端对弈；不要用脚本骚扰陌生人。
- **随机延迟不是隐身**：它只调整落子节奏，不改变自动化本质，也不承诺规避检测。
- **本地状态不入库**：`engines/`（第三方二进制）、`profiles/`（登录 Cookie/浏览器状态）、`logs/`（运行日志）和 `gui_config.json` 已被 `.gitignore` 排除，仓库不包含它们；请勿提交。

<a id="license"></a>
## 📄 许可与致谢

- **本项目代码**：**GNU General Public License v3.0**，见 [LICENSE](LICENSE)。
- **[Rapfi](https://github.com/dotb1ue/rapfi)**：GPL-3.0 五子棋引擎，由 `scripts/setup_engine.py` 从官方 release 下载，**不随本仓库分发**。
- **[anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)**：MIT 许可；`gomoku_bot/headless_client.mjs` 的协议实现参考/改写自该项目，文件头保留 MIT 版权与来源声明。
- **[gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)**：仅作 gomoku.com 前端行为参考，未复制其代码。
- gomoku.com 及相关名称、服务归其各自权利人所有；本项目与 gomoku.com、Rapfi 官方无隶属关系，也未获其背书。
