# gomoku-bot

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-5FA04E?logo=nodedotjs&logoColor=white)
![Windows 10/11](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows11&logoColor=white)
![License GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
[![Release v0.3.0](https://img.shields.io/badge/Release-v0.3.0-2EA44F?logo=github)](https://github.com/Suifeng-2077/gomoku-bot/releases/tag/v0.3.0)
[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](https://github.com/Suifeng-2077/gomoku-bot/actions/workflows/ci.yml)

[English](README.en.md) | 简体中文

> **gomoku-bot v0.3.0**：Rapfi 引擎 + 浏览器自动点击 / 无浏览器协议直连，带 Tkinter 桌面 GUI；新增仅提示、延迟分布/长考/序列、对局复盘与 SGF/CSV 导出、引擎自动恢复与界面打磨。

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
- [仅提示模式（Hint-only）](#hint-only)
- [延迟策略：分布、长考与序列](#delay-policy)
- [对局记录、复盘与 SGF/CSV 导出](#records)
- [连续对局与自动再来一局](#series)
- [战绩统计](#stats)
- [账号配置与单实例](#profiles)
- [单人模式（vs 网站 AI）](#single-player)
- [在线模式：私人房与公开匹配](#online)
- [命令行（CLI）](#cli)
- [配置与参数](#configuration)
- [项目结构](#structure)
- [工作原理](#how-it-works)
- [可靠性：引擎自动重启与异常截图](#reliability)
- [测试](#testing)
- [常见问题](#faq)
- [已知限制与公平对弈](#limitations)
- [许可与致谢](#license)

<a id="overview"></a>
## 🎯 项目简介

`gomoku-bot` 把开源五子棋引擎 **Rapfi** 接到 gomoku.com：可以陪你在网站的单人页和 AI 下棋，也可以在**知情同意的私人房**里开房、加入或自测；还提供不启动 Chrome 的 Node.js 协议客户端。

**v0.3.0（P1）新增：**

- **仅提示（Hint-only）**：机器人只计算建议落点，在棋盘上画绿色圆环、状态栏与日志给出坐标，**不会自动点击**；玩家自己在 Chrome 窗口落子。CLI 提供等价的 `--hint-only`。
- **延迟策略**：新增 `uniform` / `fixed` / `normal` / `lognormal` 分布、长考概率与加时、按手数延迟序列；仍可用随机种子复现。
- **对局记录与复盘导出**：每局保存可复盘 JSON 到 `games/records/`；GUI 提供「复盘上一局」窗口与「导出 SGF」；CLI 支持 `--records-dir`、`--export-sgf`、`--export-csv`、`--no-records`。
- **可靠性**：Rapfi 子进程意外退出、管道断开或超时后自动清理并重启，对同一局面**只重试一次**；`restart_count` / `last_restart_reason` / `pid` 可观测。GUI 异常时尽力保存 `logs/error_gui_<时间戳>.png`。
- **GUI 打磨**：左侧改为「基本 / 连续对局 / 延迟与提示」三页 Notebook；棋盘坐标 A–O 与 1–15、棋子手数编号、窗口置顶、提示音、Windows DPI 感知与 Tk 缩放；落子日志带坐标（如 `落子：H9（第 3 手）`）。

**v0.2.0（P0）能力继续保留：** 连续对局 / 自动再来一局、战绩统计、账号配置管理与单实例锁、Windows 一键安装 `install.bat` 与 GitHub Release 自动打包。完整版本记录见 [CHANGELOG.md](CHANGELOG.md)。

- **15×15 标准棋盘**，本项目执黑或执白均可。
- **9 种运行模式**：浏览器 / 无浏览器两条链路，覆盖单人人机、私人房、公开匹配和自测。
- **可调棋力与节奏**：思考时间、线程数、强度、延迟策略均可配置。
- **桌面 GUI**：实时棋盘、滚动日志、运行状态、战绩面板、复盘窗口、配置自动保存/恢复、账号配置下拉与登录窗口。

<a id="screenshot"></a>
## 📸 界面截图

![GUI 截图：v0.3.0 桌面界面，含坐标棋盘、战绩面板与日志](docs/screenshot.png)

*桌面 GUI：实时棋盘、战绩面板与运行日志；v0.3.0 新增控件与功能见下文说明。*

<a id="features"></a>
## ✨ 功能亮点

- 💡 **仅提示（Hint-only）**：不自动落子，只在棋盘上画绿色建议圆环并输出坐标；适合自己下棋、把机器人当分析助手。
- 🎲 **延迟策略**：`uniform` / `fixed` / `normal` / `lognormal` 分布，长考概率与额外加时，按我方手数取值的延迟序列，随机种子复现。
- 🗂️ **对局记录**：每局保存 `games/records/<YYYYmmdd-HHMMSS>_<mode>_g<index>.json`，包含结果、可复盘着法与精简最终状态。
- ⏮️ **复盘与导出**：GUI「复盘上一局」逐手回看（◀ 上一步 / 下一步 ▶）；「导出 SGF」保存 `.sgf`；CLI 支持 SGF 与 CSV 导出。
- 🛡️ **引擎自愈**：Rapfi 崩溃、管道断开或超时后自动重启并重试当前局面一次；`restart_count`、`last_restart_reason`、`pid` 可观测。
- 🎯 **单人人机对战**：自动打开 gomoku.com 单人页，选择难度和先后手，读取 DOM 棋盘、调用 Rapfi、自动点击交叉点，与网站 AI 对弈。
- 🔁 **连续对局**：`--games N` 或 GUI「连续局数」自动连下多局；支持自动再来一局、输一局就停；公开匹配不自动续局。
- 📊 **战绩统计**：默认写入 `games/history.jsonl`，GUI 战绩面板与 CLI 汇总共用同一份本地历史；可重置或关闭持久化。
- 👤 **账号配置管理**：GUI「账号配置」下拉管理 `profiles/<name>`，默认 `browser_single`；「清除登录」删除所选配置的 Cookie/缓存；重复打开 GUI 会被单实例锁拦住。
- 📦 **一键安装与发布**：`install.bat` 检查 Python/Node、安装依赖与 Rapfi、生成配置并创建桌面快捷方式；GitHub Release 工作流按标签自动打包上传。
- 🌐 **在线私人房**：浏览器或无浏览器模式都可开房、加入；私人房支持自动 rematch（对方需同意）。
- 🧪 **私人房自测**：脚本对手陪跑完整流程并自动接受 rematch，不接触陌生人。
- ⚙️ **浏览器 / 无浏览器双链路**：浏览器模式用正常 Chrome + CDP 自动点击；无浏览器模式由 Node.js 22 直接连 Socket.IO。
- 🖥️ **Tkinter 桌面 GUI**：三页设置 Notebook、坐标棋盘与手数编号、置顶、提示音、DPI 感知、战绩面板、复盘窗口。
- 🔐 **登录账号**：在所选账号配置的 Chrome profile 里登录一次，下次自动记住；账号 Cookie 只保存在本机，不随仓库分发。

<a id="requirements"></a>
## 🧩 环境要求

| 组件 | 要求 | 说明 |
|---|---|---|
| 操作系统 | **Windows 10/11** | 主要支持平台；`install.bat`、桌面快捷方式、DPI 感知、提示音、浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写 |
| Python | **3.11+**（实测 3.13） | GUI、控制器、Rapfi 封装、延迟策略、对局记录、测试 |
| Node.js | **22+** | 无浏览器协议客户端使用内置 `WebSocket`，零第三方 npm 依赖 |
| Google Chrome | 稳定版 | 浏览器模式会弹出真实 Chrome 窗口，并通过 `--remote-debugging-port` + CDP 驱动 |
| Python 依赖 | `requirements.txt` | `playwright`、`py7zr`、`pytest` |

<a id="installation"></a>
## 📦 安装、一键安装与发布

### 方式一：一键安装（Windows）

1. 打开 [GitHub Releases](https://github.com/Suifeng-2077/gomoku-bot/releases)，下载 `v0.3.0` 的 `gomoku-bot-v0.3.0.zip`。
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

可选：复制示例配置。`gui_config.example.json` 现在包含 **25 个配置键**，预置为“浏览器·单人人机对战 / extreme（大师）/ 执黑 / 线程 4”；连续对局默认 `games=1`、`auto_rematch=true`、`stop_on_loss=false`、`profile="browser_single"`；P1 新键默认 `hint_only=false`、`delay_dist="uniform"`、`long_think_prob=0.0`、`long_think_extra=0.0`、`delay_schedule=""`、`always_on_top=false`、`sound_on=false`。

```powershell
Copy-Item gui_config.example.json gui_config.json
```

### 发布与本地打包（维护者）

- 版本号来源：`gomoku_bot/__init__.py` 的 `__version__`（当前 `0.3.0`）；变更记录见 [CHANGELOG.md](CHANGELOG.md)。
- 打标签推送即可触发 [`.github/workflows/release.yml`](.github/workflows/release.yml)：

```powershell
git tag v0.3.0
git push origin v0.3.0
```

- 工作流在 `v*` 标签推送或手动 `workflow_dispatch`（输入已存在的标签名）时运行：校验标签格式与 HEAD 指向、使用 `git archive` 从 Git 已跟踪文件生成 `dist/gomoku-bot-<标签>.zip`（例如 `v0.3.0` → `dist/gomoku-bot-v0.3.0.zip`），再用 `softprops/action-gh-release@v2` 创建 GitHub Release，上传源码 zip 与 `install.bat`，并自动生成 release notes。
- 本地预览源码包（不会提交 `dist/`）：

```powershell
python scripts/make_release.py
# 也可指定版本号，例如：
python scripts/make_release.py --version 0.3.0-test
```

`make_release.py` 默认读取包版本 `0.3.0`，生成 `dist/gomoku-bot-0.3.0.zip`；归档来自 `git archive HEAD`，**只包含已提交的 Git 跟踪文件**，不会带入 `engines/`、`profiles/`、`logs/`、`games/`、`dist/`、`gui_config.json`。发布前请先提交新文件并打标签，否则它们不会进入归档。

<a id="quick-start"></a>
## 🚀 快速开始

```powershell
# 启动桌面 GUI
python -m gomoku_bot.gui
```

Windows 下也可以双击 `start_gui.bat`、`启动五子棋机器人.bat` 或安装后桌面上的「五子棋机器人」快捷方式。

首次使用建议：

1. 若已复制示例配置或使用 `install.bat`，GUI 会直接选中 **浏览器·单人人机对战**（未复制时内置默认模式是 **浏览器·公开匹配（游客）**，请注意公开匹配风险）。
2. 在「基本」页选好难度与先后手；想连下多局到「连续对局」页设置「连续局数」并保持「自动再来一局」；需要输棋即停时勾选「输一局就停」。
3. 想自己下棋、让机器人只给建议：到「延迟与提示」页勾选 **仅提示（不落子）**，开始后按绿色圆环在 Chrome 窗口自行落子。
4. 如果想用账号对弈，先在「连续对局」页选好「账号配置」，再点顶部 **登录账号** 完成一次登录，然后回来开始；未登录也能以游客身份和网站 AI 下棋。

<a id="gui"></a>
## 🖥️ 图形界面与 9 种模式

GUI 顶部有模式下拉框、**▶ 开始 / ■ 停止 / 清空日志 / 登录账号** 与运行状态。左侧设置区从 v0.3.0 起使用 **Notebook 三页**：

| 页签 | 控件 |
|---|---|
| **基本** | 昵称、脚本对手名、思考时间 ms、线程数、强度 0–100、延迟最小/最大 s、随机种子、最多手数、CF 等待 s、人机难度、先后手、邀请链接与「复制」 |
| **连续对局** | 连续局数、自动再来一局、输一局就停、账号配置下拉、清除登录 |
| **延迟与提示** | 仅提示（不落子）、延迟分布、长考概率 0-1、长考加时 s、延迟序列 s、窗口置顶、提示音 |

**P1 新增控件与配置键 / Tk 变量：**

| 页签 | 界面文字 | Tk 变量 | 配置键 | 默认 |
|---|---|---|---|---|
| 延迟与提示 | 仅提示（不落子） | `v_hint_only` | `hint_only` | `false` |
| 延迟与提示 | 延迟分布 | `v_delay_dist` | `delay_dist` | `uniform`（可选 `uniform` / `fixed` / `normal` / `lognormal`） |
| 延迟与提示 | 长考概率 0-1 | `v_long_think_prob` | `long_think_prob` | `0.0` |
| 延迟与提示 | 长考加时 s | `v_long_think_extra` | `long_think_extra` | `0.0` |
| 延迟与提示 | 延迟序列 s | `v_delay_schedule` | `delay_schedule` | `""` |
| 延迟与提示 | 窗口置顶 | `v_always_on_top` | `always_on_top` | `false` |
| 延迟与提示 | 提示音 | `v_sound_on` | `sound_on` | `false` |

右侧区域包括：

- **实时棋盘**：15×15 Canvas，列坐标 **A–O** 绘在上下两侧，行坐标 **1–15** 绘在左右两侧；棋子上以小号数字标出第几手（1-based），最后一手红点保留；仅提示时在建议点画绿色圆环。
- **战绩面板**：显示汇总文本，并带 **「重置战绩」「导出 SGF」「复盘上一局」** 三个按钮。
- **日志**：滚动显示运行日志、建议落子、落子坐标与手数、每局 `GAME` 记录和结果。

点击开始时配置会校验并保存到本机 `gui_config.json`，下次启动自动恢复。运行状态会显示 `运行中 · 第 n/m 局`，系列结束后显示汇总与 `第 played/max 局`。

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

**GUI 打磨细节：**

- **坐标**：`coord_name(row, col)` 把 `col 0..14` 映射为 `A..O`，`row 0..14` 映射为 `1..15`，**`row=0` 在最上方显示为第 1 行**（例如天元 `(7, 7)` → `H8`）。坐标同时绘在棋盘四边。
- **手数编号**：按 `moves` 真实顺序在棋子上绘制 1-based 手数（黑子白字、白子黑字），最后一手红点保留。
- **落子日志**：自动点击时记录 `落子：H9（第 3 手）` 形式（坐标由 `coord_name` 生成）。
- **窗口置顶**：勾选「窗口置顶」立即对主窗口应用 `-topmost`，启动时按配置生效。
- **提示音**：勾选「提示音」后，在出现建议落点或每局结束时播放系统提示音（Windows `winsound.MessageBeep`；不可用或失败时静默）。
- **DPI 感知**：`main()` 在 Windows 上启用进程级 DPI 感知（优先 `shcore.SetProcessDpiAwareness(2)`，回退 `user32.SetProcessDPIAware()`），并按实际屏幕 DPI 设置 Tk 缩放；失败静默忽略。

<a id="hint-only"></a>
## 💡 仅提示模式（Hint-only）

在「延迟与提示」页勾选 **仅提示（不落子）**（`hint_only=true`，Tk 变量 `v_hint_only`）。此时控制器以 `dry_run` 方式运行：

1. 机器人照常读取棋盘并调用 Rapfi 计算最佳落点，但**不会自动点击、不会替你落子**。
2. 计算完成后在主棋盘对应交叉点绘制 **绿色圆环**：`outline="#00a651"`、线宽 3、Canvas tag 为 `hint_ring`。
3. 状态栏显示 `仅提示：建议 H8（请在 Chrome 窗口落子）`，日志记录 `建议落子：H8`；若开启提示音则同时播放提示音。
4. 请玩家自己在弹出的 Chrome 窗口落子。棋盘局面变化后旧提示清除，轮到己方时重新计算并给出新建议；**如果一直无人落子，机器人会保持当前建议并一直等待**。
5. 该模式适用于有 Chrome 窗口的浏览器模式（浏览器单人、浏览器在线页等）。无浏览器模式没有可见棋盘，不适合用 GUI 仅提示。

CLI 等价选项为 `--hint-only`：只计算并发出提示、绝不点击，等价于 `--dry-run`（`dry_run = dry_run or hint_only`）。提示事件同样写入事件日志。

> [!NOTE]
> 仅提示不会提升棋力，也不改变引擎搜索；它只是把“落子”交还给玩家。关闭该选项后恢复自动点击。

<a id="delay-policy"></a>
## ⏱️ 延迟策略：分布、长考与序列

延迟表示**每一手从首次检测到“轮到我”到实际落子的目标总秒数**，包含 Rapfi 思考时间：引擎提前算完则补睡到目标时刻，超过目标则立即落子；对手思考时间不计入。延迟策略由 `gomoku_bot/delay_policy.py` 实现，GUI 与 CLI 共用。

**CLI 参数（新增/相关）：**

| 参数 | 默认 | 说明 |
|---|---|---|
| `--delay-dist` | `None`（沿用 `--delay-mode`，其默认 `uniform`） | 每手延迟分布：`uniform` / `fixed` / `normal` / `lognormal` |
| `--delay-min` / `--delay-max` | `0` / 未设置 | 延迟范围（秒）；`--delay-max` 未设置时上界等于下界。要获得随机区间请同时设置二者 |
| `--delay-mode` | `uniform` | 旧接口：`uniform` 或 `fixed`；`--delay-dist` 给出时优先 |
| `--long-think-prob` | `0.0` | 每手触发长考加时的概率，范围 0–1 |
| `--long-think-extra` | `0.0` | 触发长考时在该手基础延迟上额外增加的秒数（≥ 0） |
| `--delay-schedule` | `""` | 逗号分隔的每手延迟秒数，如 `"2,1.5,1"`；非空时覆盖分布 |
| `--delay-seed` | 未设置 | 随机种子；同一种子与相同 `move_index` 序列产生相同延迟序列 |

**四种分布（`DelayPolicy.sample(move_index)`）：**

- **`uniform`**：在 `[min_s, max_s]` 内均匀随机；`max_s=None` 时上界等于 `min_s`。这是原有随机延迟行为。
- **`fixed`**：固定取 `min_s`。
- **`normal`**：正态分布，均值 `(min_s + max_s) / 2`，标准差 `(max_s - min_s) / 6`（约 ±3σ 覆盖区间），采样结果**截断到 `[min_s, max_s]`**。
- **`lognormal`**：对数正态分布，由区间上下界在对数空间推 `mu = (ln lo + ln hi) / 2`、`sigma = (ln hi - ln lo) / 6`；当 `min_s <= 0` 时下界改用极小正数（`max(max_s * 1e-3, 1e-9)`），结果同样**截断到 `[min_s, max_s]`**。
- 若上界不大于下界（退化区间），统一返回 `min_s`。

**长考（Long think）：**

- 每手先按分布或延迟序列得到基础值 `base`；再以 `long_think_prob` 的概率追加 `long_think_extra` 秒。
- `long_think_prob=0` 永不追加，`=1` 每手都追加；`long_think_extra=0` 时不产生效果。
- 追加的加时**允许超过 `delay_max`**（例如范围 0.3–0.8 秒 + 长考加时 0.5 秒，触发时最多 1.3 秒）。
- 即使使用非空 `--delay-schedule` 覆盖分布，长考概率判定仍会执行，命中时同样在序列基础值上加 `long_think_extra`。

**延迟序列（Schedule）：**

- `--delay-schedule "2,1.5,1"` 接受逗号分隔的有限非负数（ASCII 逗号与全角逗号均可）；空白表示不用序列。非法、负数、空项、`nan`/`inf` 会报错。
- `move_index` 是**我方第几手（0-based）**：等于当前棋盘上我方已落子数（第一手为 0）。`schedule[min(max(move_index, 0), len(schedule)-1)]`：越界自动夹取，最后一项对之后所有手重复。
- 序列非空时**完全覆盖分布**，且基础值**不夹取到 `[delay_min, delay_max]`**；之后仍可能叠加长考加时。

**其他规则：**

- 同一局面只在首次轮到我方时采样一次目标；引擎思考时间计入目标等待，算完若未到点则补睡剩余时间，超过则立即点击。
- `DelayPolicy` 使用私有 `random.Random(seed)`；同一种子、相同调用序列可复现；`--delay-seed` 只影响延迟序列，不改变引擎搜索。
- 延迟分布与长考只改变落子节奏，**不改变棋力、搜索深度或棋步选择**。
- GUI 默认：`delay_min=0.8`、`delay_max=2.5`、`delay_dist="uniform"`、`long_think_prob=0.0`、`long_think_extra=0.0`、`delay_schedule=""`、`delay_seed=42`，即默认启用 0.8–2.5 秒均匀随机延迟。GUI 的「延迟分布」「长考概率 0-1」「长考加时 s」「延迟序列 s」直接对应上述配置键。
- CLI 默认不启用延迟（`--delay-min 0`、`--delay-max` 未设置、无分布/序列/长考）；给出 `--delay-max`、`--delay-dist`、非空序列或正的 long-think 参数时才启用新策略，否则沿用旧延迟路径。非法延迟参数会报错（CLI 退出码 2）。
- 延迟只是节奏控制，不是真人操作模拟，也不能保证规避平台检测。

<a id="records"></a>
## 🗂️ 对局记录、复盘与 SGF/CSV 导出

`gomoku_bot/gamerecords.py` 负责保存、读取与导出（纯标准库，无网络/引擎依赖）。

### 每局 JSON 记录

- **默认目录**：`games/records/`（`games/` 已被 `.gitignore` 排除）。
- **文件名**：`<YYYYmmdd-HHMMSS>_<mode>_g<index>.json`，例如 `20261228-001530_browser-single_g1.json`；同一秒同名冲突自动追加 `-2`、`-3`…
- **内容**（schema `gomoku-bot/game-record@1`）：

```json
{
  "schema": "gomoku-bot/game-record@1",
  "saved_at": "2026-12-28T00:15:30",
  "record": { "index": 1, "mode": "browser-single", "result": "win", "...": "其余 GameRecord 字段" },
  "moves": [[7, 7, 1], [7, 8, 2]],
  "final_state": { "status": "ended", "result": { "outcome": "win", "winner": "me" } }
}
```

`moves` 为 `[[row, col, stone], ...]`（0-based，`stone` 1 黑 / 2 白）；`final_state` 只保留白名单标量字段与结果摘要（不保存大棋盘、DOM、URL 等）。

- **GUI**：每局结束都会尝试保存记录（失败只写警告，不影响对局与战绩）；保存成功后「复盘上一局」「导出 SGF」优先使用最近一局。
- **CLI**：默认每局保存并打印 `RECORD=<路径>`；若同时给出 `--export-sgf DIR`，再导出同名 `.sgf` 并打印 `SGF=<路径>`。
- `--no-records` 跳过 JSON/SGF 保存；**`--no-stats` 在当前实现中同样跳过 JSON/SGF 保存**（除关闭战绩持久化外，也不会写对局记录）；`--export-csv` 仍可在系列结束时导出本次记录。
- `--records-dir DIR` 可改保存目录；CLI `--export-sgf DIR` 把每局 SGF 写入指定目录（文件名与 JSON 记录同 stem，扩展名 `.sgf`）。

### 模块 API

| 函数/常量 | 作用 |
|---|---|
| `SCHEMA` / `RECORDS_DIR` | `gomoku-bot/game-record@1` / 默认 `games/records` |
| `save_game(record, moves, *, final_state=None, directory=None, saved_at=None)` | 写入一局可复盘 JSON，返回 `Path` |
| `list_games(directory=None)` | 列出合法记录摘要，最新在前；跳过损坏或 schema 不符的文件 |
| `load_game(path)` | 读取并校验一份记录；缺失/损坏抛带中文信息的 `ValueError` |
| `to_sgf(game)` / `export_sgf(game, out_path)` | 生成 SGF 文本 / 写入 UTF-8 `.sgf`（自动建父目录） |
| `games_to_csv(games)` / `export_csv(games, out_path)` | 生成 CSV 文本 / 写入 UTF-8 CSV；兼容存盘文档（含 `record`）与扁平记录 |

### SGF 导出

- 格式：SGF FF[4]，根节点包含 `GM[4]`（五子棋/连珠）、`FF[4]`、`CA[UTF-8]`、`AP[gomoku-bot:0.3.0]`、`SZ[15]`、`RU[Freestyle]`；`DT[YYYY-MM-DD]` 由 `saved_at`（回退 `record.time`）生成。
- 对局者：`PB` / `PW` 按 `my_color` 映射 `my_name` / `opponent`，未知名字回退 `Black` / `White`。
- 结果：`RE` 中胜→我方颜色 `+`（我方执黑胜 `B+`，执白胜 `W+`），负→对方颜色 `+`，和棋 `0`；`unknown` 或无法判定时省略 `RE`。
- 着法：按顺序写成 `;B[xy]` / `;W[xy]`，`x = 'a' + col`、`y = 'a' + row`（`row=0` 在顶部）；空着法列表也是合法 SGF。
- 导出对象通常是 `save_game` / `load_game` 返回的文档（含可复盘 `moves` 列表）；纯 `GameRecord` 的 `moves` 只是整数计数，不能直接生成 SGF。

### CSV 导出

固定表头（每局一行，`None`/缺失值写为空单元格，行尾 `\n`，UTF-8）：

```text
index,time,mode,my_name,opponent,my_color,result,status,moves,moves_clicked,duration_s,difficulty,winner,loser,error
```

CLI `--export-csv PATH` 在系列结束后导出本次系列的所有局，打印 `CSV=<路径>`。CLI 输出顺序为：每局 `GAME=` 及可选 `RECORD=` / `SGF=`，系列结束 `SUMMARY=`、`GAMES=`、`RESULT=`，最后可选 `CSV=`；单局记录/SGF/CSV 导出失败会打印 `RECORD_ERROR=` / `SGF_ERROR=` / `CSV_ERROR=` 并继续对局或结束。

### GUI 复盘与导出

- **复盘上一局**：读取最近一局记录（优先本轮刚保存的 `_last_record_path`，否则 `gamerecords.list_games()` 最新一条），打开 `Toplevel` 窗口：420×420 Canvas、按钮 **「◀ 上一步」「下一步 ▶」「关闭」**、标签 **`第 k / n 手`**。默认显示终局 `第 n / n 手`；每步重绘棋盘、坐标、手数编号与最后一手红点。无记录时弹出提示。
- **导出 SGF**：使用最近一局记录，弹出保存文件对话框（默认扩展名 `.sgf`，建议文件名 `gomoku_<mode>_g<index>.sgf`），调用 `export_sgf` 保存；成功写日志并提示，无记录或读取失败时提示。复盘与导出都只读取 `games/records/`，删除记录文件后对应历史不可复盘。

<a id="series"></a>
## 🔁 连续对局与自动再来一局

**CLI 参数：**

| 参数 | 默认 | 作用 |
|---|---|---|
| `--games N` | `1` | 本轮系列赛最多进行 N 局（正整数） |
| `--auto-rematch` / `--no-auto-rematch` | 开启 | 仅在 `--games > 1` 时决定是否自动请求/接受下一局 |
| `--stop-on-loss` | 关闭 | 记录到一局失败（`loss`）后立即停止系列 |
| `--stats-path PATH` | `games/history.jsonl` | 指定本轮战绩 JSONL 路径 |
| `--no-stats` | 关闭 | 不读取也不写入持久战绩历史（`SUMMARY` 仍按本轮记录计算）；同时跳过 JSON/SGF 对局记录保存 |

GUI 对应配置键为 `games`（默认 1）、`auto_rematch`（默认 `true`）、`stop_on_loss`（默认 `false`），位于「连续对局」页。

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

> [!NOTE]
> `--max-moves` 是单局手数上限；达到上限时该局以 `max_moves` 结束，不会触发自动续局，但仍属于“正常收尾”（CLI 退出码 0）。想让连续对局跑满，请让对局自然结束并确保 `games` 足够大。

<a id="stats"></a>
## 📊 战绩统计

- **默认历史文件**：`games/history.jsonl`（UTF-8 JSON Lines，追加写入；`games/` 已被 `.gitignore` 排除）。CLI 与 GUI 默认共用同一份历史；对局 JSON 记录另存于 `games/records/`。
- CLI `--stats-path PATH` 可改历史路径；`--no-stats` 关闭持久化并同时跳过对局记录保存，只在本轮进程内汇总。
- GUI 战绩面板启动时从默认历史加载，每局结束刷新；点击 **重置战绩** 会确认后删除 `games/history.jsonl`（不可恢复，不会删除 `games/records/` 下的复盘记录）。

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
RECORD=games/records/20261228-001530_browser-single_g1.json
SGF=games/sgf/20261228-001530_browser-single_g1.sgf
GAME={"index":2,"time":"...","mode":"...","result":"loss",...}
RECORD=games/records/20261228-001600_browser-single_g2.json
SUMMARY={"total":...,"wins":...,"losses":...,"draws":...,"unknown":...,"win_rate":...,"streak":...,"best_streak":...,"black":{...},"white":{...},"avg_moves":...,"avg_duration_s":...,"recent":[...]}
GAMES=[{...第一局记录...},{...第二局记录...}]
RESULT={...最后一局的旧版结果 JSON，含 final_state...}
CSV=games/games.csv
```

- `GAME=` 每局一行；`RECORD=` 每局 JSON 记录路径（默认启用，`--no-records` 或 `--no-stats` 时不写）；`SGF=` 仅在 `--export-sgf DIR` 时输出。
- `SUMMARY=` 是整个持久历史（或 `--no-stats` 时本轮记录）的汇总；`GAMES=` 是本轮系列的全部记录；`RESULT=` 保留最后一局的旧版输出格式；`CSV=` 仅在 `--export-csv PATH` 时输出。
- 退出码：所有已打局状态为 `ended` 或 `max_moves`，且没有失败的 rematch 时为 0；出现 `error` / `timeout` / `stopped` 或 rematch 失败时为 1；非法延迟参数为 2。

<a id="profiles"></a>
## 👤 账号配置与单实例

**账号配置**就是 `profiles/<name>` 这个 Chrome 用户数据目录，登录 Cookie、缓存、Local Storage 都存在里面。换一个配置名就是一套互相隔离的登录数据，可保存多个 gomoku.com 账号。

- 默认配置名：`browser_single`。GUI 的「账号配置」下拉框位于「连续对局」页，列出 `profiles/` 下已存在的合法子目录，并始终包含默认项。
- 配置名只允许英文字母、数字、下划线和连字符，长度 1–40；不允许路径分隔符、`..`、空白或 Windows 保留设备名。
- **作用范围**：GUI 的账号配置只作用于顶部 **登录账号** 与 **单人模式**。GUI 的其他浏览器在线模式仍使用各自固定目录（如 `profiles/browser_public`、`profiles/browser_host`、`profiles/browser_join_<昵称>`、`profiles/browser_selfplay_<昵称>`）。无浏览器模式不启动 Chrome，与账号配置无关。
- **登录流程**：到「连续对局」页选好「账号配置」→ 点顶部 **登录账号** → 在弹出的 Chrome 右上角登录 gomoku.com → 登录成功后关闭该 Chrome 窗口 → 回 GUI 点开始。登录数据保存在所选 `profiles/<name>`（已加入 `.gitignore`，不会提交）；下次自动记住。单人模式日志会打印当前登录账号或未登录提示。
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

1. 在 GUI 中先确保处于空闲状态，到「连续对局」页选择「账号配置」（默认 `browser_single`），点击顶部 **登录账号**。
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

<a id="cli"></a>
## ⌨️ 命令行（CLI）

所有命令在仓库根目录执行，需先安装依赖与 Rapfi。下列命令与 `gomoku_bot/cli.py` 的参数定义一致：

```powershell
# 单人人机：extreme、执黑先手、线程 4、思考 1500ms、随机等待 0.8-2.5s
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# 单人登录等待（在打开的 Chrome 里登录，最多等 60 秒）
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# P1：正态延迟 0.3-0.8s + 50% 概率长考加时 0.5s + 导出 SGF/CSV（记录默认保存到 games/records）
python -m gomoku_bot.cli single --difficulty easy --side black --time-ms 400 --delay-dist normal --delay-min 0.3 --delay-max 0.8 --long-think-prob 0.5 --long-think-extra 0.5 --delay-seed 42 --export-sgf games/sgf --export-csv games/games.csv

# P1：仅提示（不落子），等价于 --dry-run；建议事件写入事件日志
python -m gomoku_bot.cli single --difficulty easy --hint-only

# P1：按我方手数使用延迟序列（第 0 手 0.4s、第 1 手 0.6s、之后 0.8s）
python -m gomoku_bot.cli single --difficulty easy --side black --delay-min 0.3 --delay-max 0.8 --delay-schedule "0.4,0.6,0.8"

# 单人连续 2 局：easy、执黑、每局思考 400ms、随机延迟 0.2-0.5s
python -m gomoku_bot.cli single --difficulty easy --side black --games 2 --time-ms 400 --delay-min 0.2 --delay-max 0.5

# 单人最多 5 局，输一局就停
python -m gomoku_bot.cli single --difficulty extreme --side black --games 5 --stop-on-loss

# 无浏览器私人房自测：连续 2 局；自定义记录目录 / 不保存记录
python -m gomoku_bot.cli selfplay --games 2 --time-ms 300 --max-moves 80
python -m gomoku_bot.cli selfplay --time-ms 300 --max-moves 80 --records-dir logs/my_records
python -m gomoku_bot.cli selfplay --time-ms 300 --max-moves 80 --no-records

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

GUI 配置来自 `gui_config.json`（本机生成，**不在仓库中**）；内置默认值定义在 `gomoku_bot/gui_config.py`，共 **25 个配置键**。`gui_config.example.json` 是可选预设：它把模式设为单人人机、线程设为 4。CLI 不读取 `gui_config.json`，使用下方 CLI 默认值。

| 配置键 | CLI 选项 | 默认值 | 说明 |
|---|---|---|---|
| `mode` | —（仅 GUI） | `浏览器·公开匹配（游客）` | GUI 模式；示例配置预设为 `浏览器·单人人机对战` |
| `name` | `--name` | GUI `MyBot`；CLI `GomokuBot` | 本机昵称 |
| `opponent_name` | `--opponent-name` | GUI `Dummy`；CLI `ScriptedOpponent` | 自测脚本对手昵称（仅自测模式） |
| `time_ms` | `--time-ms` | `1500` | Rapfi 每手思考预算（毫秒）；GUI 校验要求 ≥ 50 |
| `threads` | `--threads` | `2` | Rapfi 线程数，≥ 1；示例配置预设 4 |
| `strength` | `--strength` | `100` | Rapfi `INFO STRENGTH`，0–100 |
| `delay_min` | `--delay-min` | GUI `0.8`；CLI `0` | 每手总等待下限（秒） |
| `delay_max` | `--delay-max` | GUI `2.5`；CLI 未设置（无随机区间） | 每手总等待上限（秒）；必须 ≥ `delay_min` |
| — | `--delay-mode` | GUI 不使用；CLI `uniform` | 旧延迟模式：`uniform` / `fixed`；被 `delay_dist` 取代但保留兼容 |
| `delay_seed` | `--delay-seed` | GUI `42`；CLI `None` | 随机种子；GUI 留空表示 `None` |
| `max_moves` | `--max-moves` | `100` | 每局最多实际点击手数，≥ 1 |
| `cf_wait` | `--cf-wait` | `45` | 浏览器遇 Cloudflare 验证时等待人工勾选的秒数 |
| `invite` | `--invite` | `""` | 加入私人房所需邀请链接；GUI 选加入模式时必填 |
| `single_difficulty` | `--difficulty` | `extreme` | 单人模式网站 AI 难度：`easy` / `medium` / `hard` / `extreme` |
| `single_side` | `--side` | `black` | 单人模式己方颜色：`black` / `white` |
| `games` | `--games` | `1` | 连续对局总局数，整数 ≥ 1 |
| `auto_rematch` | `--auto-rematch` / `--no-auto-rematch` | `true` | 一局正常结束后是否自动请求/接受下一局；仅 `games > 1` 时生效 |
| `stop_on_loss` | `--stop-on-loss` | `false` | 记录到失败后停止连续对局 |
| `profile` | —（GUI 账号配置） | `browser_single` | 登录账号与单人模式使用的 Chrome 配置名；非空，只允许字母数字 `_` `-`，长度 1–40 |
| `hint_only` | `--hint-only` | `false` | 仅提示（不落子）：机器人只计算并高亮建议落点，不自动点击 |
| `delay_dist` | `--delay-dist` | `uniform` | 每手延迟分布：`uniform` / `fixed` / `normal` / `lognormal` |
| `long_think_prob` | `--long-think-prob` | `0.0` | 长考概率，范围 0–1 |
| `long_think_extra` | `--long-think-extra` | `0.0` | 长考触发时额外增加的秒数，≥ 0，可超过 `delay_max` |
| `delay_schedule` | `--delay-schedule` | `""` | 逗号分隔的按手延迟序列（秒）；非空时覆盖分布 |
| `always_on_top` | —（仅 GUI） | `false` | 窗口置顶 |
| `sound_on` | —（仅 GUI） | `false` | 建议落点与每局结束时播放系统提示音（Windows） |

**其他 CLI 选项：**

| 选项 | 默认 | 说明 |
|---|---|---|
| `--delay-dist` | `None`（沿用 `--delay-mode`） | 每手延迟分布 `uniform` / `fixed` / `normal` / `lognormal` |
| `--long-think-prob` | `0.0` | 长考概率，范围 0–1 |
| `--long-think-extra` | `0.0` | 长考加时（秒），≥ 0 |
| `--delay-schedule` | `""` | 逗号分隔的每手延迟秒数；覆盖分布 |
| `--hint-only` | 关闭 | 只计算并发出提示、绝不点击（等价 `--dry-run`） |
| `--no-records` | 关闭 | 不保存每局可复盘 JSON（也不导出 SGF） |
| `--records-dir DIR` | `games/records` | 指定对局 JSON 记录目录 |
| `--export-sgf DIR` | 未设置 | 每局保存记录后额外导出同名 `.sgf` 到该目录 |
| `--export-csv PATH` | 未设置 | 系列结束后把本次全部对局导出为 CSV |
| `--games N` | `1` | 本轮最多进行 N 局（正整数） |
| `--auto-rematch` / `--no-auto-rematch` | 开启 | `--games > 1` 时自动续局 / 关闭自动续局 |
| `--stop-on-loss` | 关闭 | 输一局后停止系列 |
| `--stats-path PATH` | `games/history.jsonl` | 指定战绩 JSONL 文件路径 |
| `--no-stats` | 关闭 | 不读写持久战绩历史，并跳过对局 JSON/SGF 记录保存 |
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
| `--click-delay` | `0.0` | 未启用延迟策略时的固定点击前等待（秒） |
| `--dry-run` | 关闭 | 只打印引擎建议、不实际落子；需要手动停止 |
| `--log-dir` | `logs/` | CLI 日志目录 |
| `--verbose` | 关闭 | 输出 DEBUG 日志 |

GUI 配置保存前会校验；读取到缺失/损坏配置时回退默认值，单个字段非法时只回退该字段（延迟上下限联合非法时成对回退），未知键忽略。`games` 接受整数值并要求 ≥ 1；`hint_only` / `always_on_top` / `sound_on` / `auto_rematch` / `stop_on_loss` 接受布尔值以及 `0/1`、`true/false`、`yes/no`、`on/off`、`是/否` 等写法；`delay_dist` 必须是 `uniform` / `fixed` / `normal` / `lognormal`；`long_think_prob` 范围 0–1；`long_think_extra` ≥ 0；`delay_schedule` 必须是空白或逗号分隔的有限非负数；`profile` 非法时回退 `browser_single`。非法配置错误信息为中文。

<a id="structure"></a>
## 🗂️ 项目结构

```text
gomoku-bot/
├─ gomoku_bot/
│  ├─ __init__.py          包版本号（__version__ = "0.3.0"）
│  ├─ board.py             棋盘常量与工具（15×15，row/col，0/1/2）
│  ├─ engine.py            Rapfi 持久子进程封装（Gomocup/Piskvork 协议、自动重启重试）
│  ├─ controller.py        单局状态机：轮次/颜色、问引擎、延迟策略、仅提示事件、确认落子
│  ├─ delay_policy.py      每手延迟策略（uniform/fixed/normal/lognormal、长考、序列）
│  ├─ gamerecords.py       对局 JSON 保存/读取、复盘数据、SGF 与 CSV 导出
│  ├─ session.py           GameRecord / SeriesRunner：连续对局记录与续局规则
│  ├─ stats.py             normalize_result / StatsStore / 汇总（games/history.jsonl）
│  ├─ profiles.py          账号配置目录管理、占用检测、GUI 单实例锁
│  ├─ site.py              在线页 Playwright 适配器（window.socket + DOM 点击 + rematch）
│  ├─ single_site.py       单人页适配器（DOM 棋盘 + MutationObserver + restart）
│  ├─ headless_client.mjs  Node 22 无依赖 gomoku.com 协议客户端
│  ├─ headless.py          Python 封装（subprocess JSON 行）
│  ├─ headless_site.py     HeadlessClient -> 控制器 site 接口适配
│  ├─ gui.py               Tkinter GUI（三页 Notebook、仅提示高亮、战绩、复盘窗口、导出 SGF）
│  ├─ gui_config.py        25 项配置默认值、校验、gui_config.json 原子读写
│  └─ cli.py               命令行入口（延迟策略、仅提示、记录/导出、GAME/SUMMARY/GAMES/RESULT）
├─ scripts/
│  ├─ setup_engine.py      下载并安装 Rapfi 官方 release
│  ├─ create_shortcut.ps1  创建桌面快捷方式「五子棋机器人」
│  ├─ make_release.py      将 Git 已跟踪文件打包为 dist/gomoku-bot-<version>.zip
│  ├─ engine_smoke.py      Rapfi 冒烟
│  └─ headless_smoke.py    协议双客户端私人房测试
├─ tests/
│  ├─ test_controller.py   控制器、延迟策略集成与仅提示事件测试
│  ├─ test_engine.py       Rapfi 封装、故障自动重启重试测试（需要引擎，25 项）
│  ├─ test_gui_config.py   GUI 25 项配置校验/持久化测试
│  ├─ test_headless.py     协议桥离线测试 + 私人房网络测试
│  ├─ test_stats.py        结果归一化、StatsStore、汇总统计测试
│  ├─ test_session.py      GameRecord、SeriesRunner、续局规则测试
│  ├─ test_profiles.py     账号配置管理与单实例锁测试
│  ├─ test_cli_session.py  CLI 连续对局、参数、记录/SGF/CSV 输出测试
│  ├─ test_release_assets.py 安装脚本、快捷方式、Release 工作流与 CHANGELOG 测试
│  ├─ test_delay_policy.py 延迟分布、长考、序列解析与复现测试
│  ├─ test_gamerecords.py  对局 JSON 保存/读取、SGF 与 CSV 导出测试
│  ├─ probe_site.py        在线页探测脚本
│  ├─ probe_single.py      单人页探测脚本
│  └─ manual/
│     ├─ gui_smoke.py          GUI 基础验收（真实 Tk/Chrome）
│     ├─ gui_single_smoke.py   GUI 单人模式验收（真实 Tk/Chrome）
│     ├─ p0_acceptance.py      P0 手动验收（连续对局/战绩面板/账号配置/单实例）
│     ├─ p1_acceptance.py      P1 手动验收（仅提示/延迟策略/复盘导出/GUI 打磨）
│     ├─ rematch_acceptance.py 在线「再来一局」实网验收（对手先发起/GUI 连续对局）
│     └─ README.md             手动验收说明
├─ docs/
│  └─ screenshot.png       GUI 截图
├─ games/                  运行时生成（已 gitignore）
│  ├─ history.jsonl        战绩历史（StatsStore）
│  └─ records/             可复盘对局 JSON（<时间>_<模式>_g<局号>.json）
├─ .github/workflows/
│  ├─ ci.yml               CI：无引擎、无网络 10 个测试文件
│  └─ release.yml          Release：标签触发打包并发布 GitHub Release
├─ install.bat             Windows 一键安装（依赖、Rapfi、配置、快捷方式）
├─ CHANGELOG.md            Keep a Changelog 风格变更记录（v0.3.0 / v0.2.0 / v0.1.0）
├─ gui_config.example.json 可选 GUI 配置预设（25 键）
├─ requirements.txt        Python 依赖
├─ start_gui.bat           Windows GUI 启动器
├─ 启动五子棋机器人.bat     Windows GUI 启动器
├─ LICENSE                 GPL-3.0
├─ README.md               简体中文文档
└─ README.en.md            English documentation
```

> [!NOTE]
> 仓库**不包含** `engines/`、`profiles/`、`logs/`、`games/`、`dist/` 和 `gui_config.json`。这些是本机运行状态、登录 Cookie、下载的第三方二进制、本地战绩/复盘记录、构建产物和本地配置，已被 `.gitignore` 排除；请勿把它们提交到版本库。

<a id="how-it-works"></a>
## 🧠 工作原理

```mermaid
flowchart LR
    subgraph ENTRY["入口"]
        GUI["Tkinter GUI<br/>gomoku_bot/gui.py"]
        CLI["命令行<br/>gomoku_bot/cli.py"]
    end
    CFG["gui_config.py<br/>25 项配置 / 校验 / 原子读写"]
    PROF["profiles.py<br/>账号配置 / 占用检测 / 单实例锁"]
    SESS["SeriesRunner / StatsStore<br/>连续对局规则 / games/history.jsonl"]
    DELAY["DelayPolicy<br/>分布 · 长考 · 序列"]
    REC["gamerecords.py<br/>复盘 JSON · SGF · CSV"]
    CTRL["BotController<br/>单局状态机 · 延迟 · 仅提示 · 确认落子"]
    ENG["RapfiEngine<br/>持久子进程 / BOARD 协议 / 自动重启"]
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

### 仅提示、延迟策略与对局记录

- **仅提示**：GUI 将 `hint_only` 传给 `BotController(dry_run=...)`，并通过 `on_event` 接收 `hint` 事件；控制器在 `dry_run` 下只计算并发出 `{"event":"hint","row":r,"col":c,...}`，不调用 `site.click_cell`。同一局面只发一次提示，直到棋盘变化后重新计算。
- **延迟策略**：`DelayPolicy` 拥有独立 RNG；`BotController` 在首次轮到我方时以“我方已有棋子数”为 `move_index` 采样目标并沿用原补睡逻辑。未提供 `delay_policy` 时仍走旧的 `delay_min/max/mode/seed` 路径。
- **对局记录**：`SeriesRunner.record_game` 生成 `GameRecord`；CLI/GUI 再把 `GameRecord.to_dict()` 与真实 `moves` 交给 `gamerecords.save_game`。`list_games` 只返回通过 schema 校验的文件并最新在前，`load_game` 校验结构后供复盘/SGF 使用。
- **连续对局与战绩**：`SeriesRunner.should_continue(rec)` 检查停止请求、局数上限、`stop_on_loss` 与结束状态（`error` / `timeout` / `stopped` / `max_moves` 不续局）；CLI/GUI 再结合 `auto_rematch` 决定是否调用 rematch/restart。`StatsStore` 追加写 UTF-8 JSONL，读取时跳过损坏行；`summary()` 按时间顺序聚合。
- **账号配置**：`profiles.py` 校验配置名并把 Chrome user-data-dir 限制在 `profiles/<name>` 下；`profile_busy()` 检查 `SingletonLock` / `lockfile` 与 Windows Chrome/Edge 命令行；`acquire_gui_lock()` 用独占本地 TCP 端口实现 GUI 单实例。

### Rapfi：BOARD 协议

- `RapfiEngine` 启动**一个持久子进程**，发送 `START 15` 并等待 `OK`，再发送 `INFO RULE 0`、`INFO TIMEOUT_TURN <ms>`、`INFO THREAD_NUM <n>`、`INFO STRENGTH <0-100>`。
- 每手把完整棋局按真实落子顺序写入 `BOARD x,y,side ... DONE`：`x=col`、`y=row`，`side` 相对引擎（`1`=自己，`2`=对手）。Rapfi 把第一条记录当作黑棋，所以顺序和黑白交替必须正确。
- `BOARD ... DONE` 会立即搜索并返回一行裸坐标 `x,y`；`MESSAGE` / `DEBUG` / `INFO` / `ERROR` 是诊断行，只有整行匹配 `int,int` 才当作落点，避免把日志里的坐标误判为着法。
- v0.3.0 的故障自动重启与重试见下一节[可靠性](#reliability)。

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

<a id="reliability"></a>
## 🛡️ 可靠性：引擎自动重启与异常截图

**Rapfi 子进程自动恢复：**

- `RapfiEngine.best_move()` 在以下可恢复故障时自动清理旧进程、调用 `start()` 重启，并对**同一局面重试一次**：
  - 调用前发现子进程已退出（且引擎曾经启动过）；
  - 写入/读取时出现 `EngineIOError`、`BrokenPipeError`、`ConnectionError`、`EOFError`、`OSError` 等管道/进程故障；
  - 搜索超时 `EngineTimeout`（卡死进程被中止后）。
- **只重试一次**：第一次失败后自动重启并重试；若重试仍失败，异常直接抛给调用方（带原失败与重启次数的 note），不会无限重启。若调用前进程已死，自动重启本身已消耗本次重试预算，不会再次重启。
- **协议错误不重试**：Rapfi 返回越界点、已占点、`UNKNOWN` 或引擎 `ERROR` 行且进程仍存活时，抛出 `EngineProtocolError` / `EngineError`，不触发重启；只有进程确实已死才按故障处理。
- **可观测属性**：`restart_count`（自动重启次数，默认 0，每次自动重启 +1）、`last_restart_reason`（最近原因字符串）、`pid`（当前存活子进程 PID，无子进程时为 `None`）；每次自动重启在 `logging.getLogger("gomoku_bot.engine")` 上记录 WARNING 日志。`EngineIOError` 是新增的传输故障异常类型。
- **线程安全与关闭语义**：`best_move` 持有 `RLock`，内部重启可重入不会死锁；显式 `close()` 后引擎保持关闭，`best_move()` 抛出 `EngineError` 且不会自动重启，必须显式 `start()`。进程正常存活时行为与性能不变。

**GUI 异常截图：**

- 当 worker 捕获到异常时，若当前浏览器适配器有 `page` 对象，GUI 会尽力调用 `page.screenshot(path=logs/error_gui_<YYYYmmdd_HHMMSS>.png)`；保存成功写日志，失败（无 page、无浏览器、截图异常等）只记录警告，绝不覆盖原始错误提示。该截图是尽力而为的诊断辅助，无浏览器模式不会产生。

<a id="testing"></a>
## 🧪 测试

### 离线子集（无引擎、无网络，与 CI 相同）

```powershell
$env:GOMOKU_HEADLESS_NETWORK = "0"
$env:GOMOKU_HEADLESS_PUBLIC = "0"
python -m pytest tests/test_controller.py tests/test_gui_config.py tests/test_headless.py tests/test_stats.py tests/test_session.py tests/test_profiles.py tests/test_cli_session.py tests/test_release_assets.py tests/test_delay_policy.py tests/test_gamerecords.py -q
```

- 不需要 Rapfi，也不会连接 gomoku.com；需要本机有 Node 22。
- 本地实测：**1059 passed, 3 skipped**（无引擎、无网络口径）。跳过的是默认不运行的联网私人房用例与公开队列 opt-in 探测。

### Rapfi 引擎测试（需要引擎）

```powershell
python -m pytest tests/test_engine.py -q
```

- 需先运行 `python scripts/setup_engine.py`；本地实测 **25 passed**，覆盖正常落子、强制杀死子进程后自动重启重试、连续失败只重试一次、`restart_count`/`pid` 与关闭语义等。

### 全量本地测试（需要 Rapfi 引擎和网络）

```powershell
python -m pytest -q
```

全量本地测试需要先运行 `python scripts/setup_engine.py` 安装 Rapfi，并允许 `tests/test_headless.py` 的联网私人房用例访问 gomoku.com；公开队列探测仍需显式设置 `GOMOKU_HEADLESS_PUBLIC=1` 才会运行。全量通过数取决于本机引擎、网络与站点状态，本文档不固定记录不确定的全量数字。

### CI 工作流

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) 在 `push`、`pull_request` 和手动触发时运行：

- `ubuntu-latest`，Python `3.12` / `3.13` 矩阵，Node.js 22。
- `pip install -r requirements.txt`，**不下载引擎、不安装浏览器**。
- 语法检查：`node --check gomoku_bot/headless_client.mjs`、`python -m py_compile gomoku_bot/*.py scripts/setup_engine.py`。
- 设置 `GOMOKU_HEADLESS_NETWORK=0`、`GOMOKU_HEADLESS_PUBLIC=0`，运行上面 10 个测试文件的离线子集：`test_controller.py`、`test_gui_config.py`、`test_headless.py`、`test_stats.py`、`test_session.py`、`test_profiles.py`、`test_cli_session.py`、`test_release_assets.py`、`test_delay_policy.py`、`test_gamerecords.py`。

### 手动 GUI 验收（真实 Tk + Chrome，仅本地）

```powershell
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh
python tests/manual/p0_acceptance.py --fresh
```

- 前两个脚本验证基础 GUI 与单人模式流程；`p0_acceptance.py` 验证 P0 连续对局、战绩面板、账号配置控件与单实例锁；它们均不属于默认 pytest，也不会在 CI 运行，详见 `tests/manual/README.md` 与各脚本头部说明。
- `p1_acceptance.py` 是 v0.3.0 的 P1 手动验收脚本：运行 `python tests/manual/p1_acceptance.py --fresh` 可验证仅提示、延迟策略、复盘窗口、导出 SGF 等（独占真实 Tk + Chrome，不属于默认 pytest，也不会在 CI 运行；详见脚本头部说明）。
- `rematch_acceptance.py` 是在线「再来一局」实网验收脚本：`python tests/manual/rematch_acceptance.py --only c --fresh` 验证「对手先发起 → 浏览器点接受再来一局」，`--only d --fresh` 验证 GUI「浏览器·自测（私人房）」连续 2 局自动续局（需要真实网络与 Chrome，不属于默认 pytest）。
- 另有 `scripts/engine_smoke.py`（Rapfi 冒烟）和 `scripts/headless_smoke.py`（协议双客户端私人房冒烟）。

<a id="faq"></a>
## ❓ 常见问题

**Q：勾选了「仅提示（不落子）」，为什么机器人不动？**
这是设计行为。机器人只计算建议并在棋盘上画绿色圆环、状态栏/日志给出坐标，不会自动点击；请自己在弹出的 Chrome 窗口落子。你不落子，它会一直保持建议并等待。关闭该选项后才恢复自动落子。

**Q：延迟分布/长考/延迟序列没有效果？**
检查：① CLI 需要设置延迟范围（如 `--delay-min 0.3 --delay-max 0.8`）或正的长考/非空序列；默认 CLI 不启用延迟。② `--delay-schedule` 非空时覆盖分布，但长考仍会按概率追加加时。③ `--long-think-prob` 为 0 或 `--long-think-extra` 为 0 时没有可见加时。④ GUI 默认已有 0.8–2.5 秒 uniform 延迟；分布/长考/序列在「延迟与提示」页设置。

**Q：对局记录、复盘和导出在哪里？**
默认在 `games/records/`；GUI 点「复盘上一局」逐手回看，点「导出 SGF」保存 `.sgf`；CLI 默认每局写 `RECORD=`，可加 `--export-sgf DIR` 与 `--export-csv PATH`。`--no-records` 或 `--no-stats` 会跳过 JSON/SGF 保存；`games/` 已被 `.gitignore` 排除。

**Q：Rapfi 崩溃了会怎样？**
下一次 `best_move()` 会自动清理旧进程、重启并重试同一局面一次，`restart_count` 加一并有 WARNING 日志；第二次仍失败则抛出异常。显式 `close()` 后不会自动重启，必须显式 `start()`。越界/占点等协议错误在进程存活时不触发重启。

**Q：启动 GUI 后提示找不到 Rapfi？**
先运行 `python scripts/setup_engine.py`，或使用 `install.bat` 一键安装；确认 `engines/rapfi/pbrain-rapfi.exe` 存在。离线测试不需要引擎。

**Q：点了「自动再来一局」和连续局数 >1，为什么只下了一局？**
检查：① 模式是否支持自动续局（公开匹配不续局）；② 上一局是否以 `ended` 自然结束（`max_moves` / `error` / `timeout` / `stopped` 不续局）；③ 是否勾选了「输一局就停」且上局失败；④ 私人房对手是否同意 rematch（拒绝/超时会结束系列）。日志会给出对应原因。

**Q：战绩文件在哪里？怎么清空？**
默认 `games/history.jsonl`，已被 `.gitignore` 排除。GUI 点「重置战绩」确认后会删除它；也可在退出程序后手动删除。CLI 可用 `--stats-path` 写到别处，或用 `--no-stats` 完全关闭持久化（同时不写对局 JSON/SGF 记录）。复盘记录另在 `games/records/`，重置战绩不会删除它们。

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
不能保证。延迟策略只控制每手总等待时间；公开在线对局使用自动化本身违反平台条款，请只在单人页或知情同意的私人房使用。

<a id="limitations"></a>
## ⚠️ 已知限制与公平对弈

- **仅提示不会自动落子**：GUI 仅提示模式需要玩家自己在 Chrome 窗口落子；无人落子时机器人会一直等待并保持当前建议。它不会提高棋力，只把操作交还给玩家。
- **延迟策略只改节奏**：分布、长考与序列不改变引擎棋力、搜索或棋步选择；`delay_schedule` 非空时覆盖分布且不夹取到 min/max；长考加时可能超过 `delay_max`。延迟不是真人模拟，也不保证规避检测。
- **复盘依赖本地记录**：GUI 复盘与 SGF 导出读取 `games/records/` 最近一局（或本轮最近记录）；删除/损坏记录后对应历史不可复盘。`--no-records` 或 `--no-stats` 时 CLI 不写记录。
- **引擎自动重试仅一次**：第二次失败直接抛出异常；`close()` 后需显式 `start()`；进程存活时的越界/占点等协议错误不重试。GUI 异常截图仅为尽力而为，无浏览器或截图失败时不生成。
- **Windows 优先**：`install.bat`、桌面快捷方式、DPI 感知、提示音（`winsound`）、浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写；其他平台需要自行适配 Chrome/引擎，提示音不可用时静默。
- **一键安装仅 Windows**：`install.bat` 依赖 `cmd` 与 PowerShell；需要系统中已安装 Python、Node.js，并确保它们在 `PATH` 中。首次安装需要网络下载依赖和 Rapfi。
- **公开匹配不自动续局**：`public` / `browser-public` 每局都要手动重新开始/重新排队匹配对手。
- **浏览器在线 rematch 依赖对手与页面**：`browser-host` / `browser-join` 等点击“再来一局/接受再来一局”需要对方同意；对方拒绝、超时、页面按钮变化或 Cloudflare 拦截都会导致续局失败并结束系列。
- **多开同一 Chrome 配置会冲突**：GUI 单实例锁只防 GUI 重复打开，不阻止 CLI 并发，也不能让两个 Chrome 共用同一个 user-data-dir。CLI 并发请为各实例指定不同 `--profile`；`single` 固定使用 `profiles/browser_single`，请避免同时运行多个单人 CLI。
- **Cloudflare / 站点变更**：Turnstile 可能要求人工勾选；DOM、class、Socket.IO 事件或页面协议随时可能改版，适配器依赖当前观察到的行为，不保证长期稳定。
- **单人页广告闸门**：“再来一局/重新开始/悔棋”按钮带激励广告闸门；适配器重开走“重新点难度开始按钮”的路径。
- **站点 AI 与引擎强度不同**：单人页 `extreme` 是网站 AI 难度；本项目 Rapfi 的棋力由 `time_ms`、`threads`、`strength` 控制。
- **公开匹配会打真人**：请遵守 gomoku.com 服务条款；平台禁止在公开在线对局中使用 AI、机器人或自动脚本，使用公开匹配可能被限制或封禁，风险由使用者自行承担。
- **私人房须知情同意**：只与知情同意的朋友或自己的测试客户端对弈；不要用脚本骚扰陌生人。
- **本地状态不入库**：`engines/`（第三方二进制）、`profiles/`（登录 Cookie/浏览器状态）、`logs/`（运行日志）、`games/`（战绩历史与 `games/records/` 复盘记录）、`dist/`（本地打包产物）和 `gui_config.json` 已被 `.gitignore` 排除，仓库不包含它们；请勿提交。Release 归档同样只含 Git 已跟踪文件，不打包这些本地内容。

<a id="license"></a>
## 📄 许可与致谢

- **本项目代码**：**GNU General Public License v3.0**，见 [LICENSE](LICENSE)。
- **[Rapfi](https://github.com/dotb1ue/rapfi)**：GPL-3.0 五子棋引擎，由 `scripts/setup_engine.py` 从官方 release 下载，**不随本仓库分发**。
- **[anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)**：MIT 许可；`gomoku_bot/headless_client.mjs` 的协议实现参考/改写自该项目，文件头保留 MIT 版权与来源声明。
- **[gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)**：仅作 gomoku.com 前端行为参考，未复制其代码。
- gomoku.com 及相关名称、服务归其各自权利人所有；本项目与 gomoku.com、Rapfi 官方无隶属关系，也未获其背书。
