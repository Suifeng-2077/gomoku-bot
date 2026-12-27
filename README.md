# gomoku-bot

**gomoku.com 五子棋自动机器人**：Rapfi 引擎 + 浏览器自动点击 / 无浏览器协议直连，带 Tkinter 桌面 GUI。

支持 gomoku.com 的 **单人人机对战（vs 网站 AI）**、**私人房**、**公开游客匹配**，可配置思考时间、线程数、强度、每手随机等待时间，并在 GUI 里实时显示棋盘和日志。

![GUI 截图](docs/screenshot.png)

> 本项目仅供学习、研究、单人人机或知情同意的私人房测试使用。gomoku.com 服务条款禁止在公开在线对局中使用 AI、机器人或自动脚本；使用公开匹配可能被限制或封禁，风险由使用者自行承担。

## 功能

- **单人人机对战**：自动打开 gomoku.com 单人游戏页，选择难度（简单/中等/困难/大师）和先后手（执黑/执白），读 DOM 棋盘、Rapfi 计算、自动点击交叉点，和网站 AI 对弈。
- **在线游客匹配**：无浏览器协议模式（Node 22 直连 Socket.IO/WebSocket）或浏览器自动点击模式（正常 Chrome + CDP）。
- **私人房**：一键开房生成邀请链接，或通过邀请链接加入；可和朋友或另一个客户端对弈。
- **随机延迟**：`--delay-min/--delay-max` 设置每手从“轮到我”到点击的总等待秒数范围，每手均匀随机，支持固定随机种子复现。
- **桌面 GUI**：9 种模式下拉选择、实时 15×15 棋盘、日志、开始/停止、登录账号、配置自动保存/恢复、邀请链接自动复制。
- **可调棋力**：Rapfi 思考时间、线程数、强度（0–100）。
- **已登录账号**：GUI 里点【登录账号】在机器人专用 Chrome profile 中登录一次，之后自动记住账号。

## 环境要求

- Windows 10/11（主要支持平台；Linux/macOS 可手动运行协议/引擎部分）
- Python 3.11+（实测 Python 3.13）
- Node.js 22+（协议客户端使用内置 `WebSocket`）
- Google Chrome（浏览器模式；通过 `--remote-debugging-port` + CDP 驱动）
- 依赖：`pip install -r requirements.txt`（`playwright`、`py7zr`、`pytest`）

## 安装

```powershell
git clone https://github.com/Suifeng-2077/gomoku-bot.git
cd gomoku-bot
python -m pip install -r requirements.txt
python scripts/setup_engine.py
```

`setup_engine.py` 会从 Rapfi 官方 release `250615` 下载 `Rapfi-engine.7z`（约 35 MB，校验 SHA-256），解压到 `engines/rapfi/`，并按 CPU 选择 Windows 构建（AVXVNNI → AVX2 → SSE）复制为 `pbrain-rapfi.exe`。Rapfi 为 GPL-3.0，仓库不直接打包其二进制。

首次使用 GUI 可复制示例配置（可选，预设为“单人·大师·执黑·线程 4”）：

```powershell
copy gui_config.example.json gui_config.json
```

## 使用

### 图形界面（推荐）

```powershell
python -m gomoku_bot.gui
```

Windows 下也可以双击 `启动五子棋机器人.bat`（或 `start_gui.bat`）。

GUI 模式：

| 模式 | 说明 |
|---|---|
| 浏览器·单人人机对战 | 打开单人页，选难度/先后手，自动和网站 AI 下棋 |
| 浏览器·公开匹配（游客） | 浏览器填游客名、点“加入游戏”，公开匹配真人并自动点击 |
| 浏览器·私人房开房 / 加入私人房 / 自测 | 浏览器开房/进房/对脚本对手自测 |
| 无浏览器·公开匹配（游客） | Node 协议直连公开队列（更快更稳） |
| 无浏览器·自测 / 私人房开房 / 加入私人房 | 无浏览器协议模式 |

**用登录账号打人机：** 点顶部【登录账号】→ 在弹出的 Chrome 右上角登录 gomoku.com → 登录成功后关闭该 Chrome 窗口 → 回 GUI 点【开始】。账号保存在本机 `profiles/browser_single`（已加入 `.gitignore`，不会提交到仓库），下次自动登录。单人模式日志会打印 `当前登录账号：...` 或未登录提示。

**随机延迟说明：** 每手首次检测到轮到自己时，在 `[delay_min, delay_max]` 内采样目标总时长并开始计时；Rapfi 思考时间算在内，算完若未到点则补睡，超过则立刻点击。对手思考时间不计入。

### 命令行

```powershell
# 单人人机：大师难度、执黑先手、线程 4、思考 1500ms、随机等待 0.8-2.5s
python -m gomoku_bot.cli single --name SingleBot --difficulty extreme --side black --time-ms 1500 --threads 4 --delay-min 0.8 --delay-max 2.5 --delay-seed 42 --cf-wait 45

# 单人登录等待（在打开的 Chrome 里登录，最多等 60 秒）
python -m gomoku_bot.cli single --difficulty extreme --side black --login-wait 60

# 简单难度快速自测
python -m gomoku_bot.cli single --difficulty easy --side black --time-ms 500 --delay-min 0.2 --delay-max 0.5 --max-moves 80

# 私人房：开房 / 加入 / 无浏览器自测
python -m gomoku_bot.cli browser-host --name MyBot --time-ms 1500
python -m gomoku_bot.cli browser-join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot
python -m gomoku_bot.cli selfplay --time-ms 300

# 公开游客匹配（注意平台条款；会匹配真人）
python -m gomoku_bot.cli browser-public --name MyBot --time-ms 1500 --delay-min 0.8 --delay-max 2.5
python -m gomoku_bot.cli public --name MyBot --time-ms 1500 --threads 2 --delay-min 0.8 --delay-max 2.5
```

### 常用参数

| 参数 | 默认 | 作用 |
|---|---|---|
| `--time-ms` | 1500 | Rapfi 每手思考预算（毫秒） |
| `--threads` | 2（GUI 预设 4） | Rapfi 线程数；i7-13620H 上建议 4，收益递减 |
| `--strength` | 100 | Rapfi `INFO STRENGTH` 0–100 |
| `--delay-min` / `--delay-max` | 0 / 未启用 | 每手总等待范围（秒），两值都设才启用随机延迟 |
| `--delay-mode` | uniform | `uniform` 每手随机；`fixed` 固定 `delay-min` |
| `--delay-seed` | 随机 | 固定种子便于复现延迟序列 |
| `--max-moves` | 100 | 最多点击手数后停止 |
| `--cf-wait` | 45 | 浏览器遇 Cloudflare 勾选框时等待人工点击的秒数 |
| `--login-wait` | 0 | 单人模式开局前等待人工登录的秒数 |
| `--difficulty` | extreme | 单人难度：easy/medium/hard/extreme |
| `--side` | black | 单人先后手：black/white |

## 项目结构

```text
gomoku_bot/
  board.py            棋盘常量与工具（15×15，row/col，0/1/2）
  engine.py           Rapfi 持久子进程封装（Gomocup/Piskvork 协议）
  controller.py       状态机：等开局、判轮次/颜色、问引擎、随机延迟、确认落子
  site.py             在线页 Playwright 适配器（window.socket 事件 + DOM 点击）
  single_site.py      单人页适配器（DOM 棋盘 + MutationObserver 落子顺序 + 回合 class）
  headless_client.mjs Node 22 无依赖 gomoku.com 协议客户端
  headless.py         Python 封装（subprocess JSON 行）
  headless_site.py    HeadlessClient -> 控制器 site 接口适配
  gui.py              Tkinter GUI（9 种模式、实时棋盘、日志、登录账号）
  gui_config.py       配置默认值、校验、gui_config.json 原子读写
  cli.py              命令行入口
scripts/
  setup_engine.py     下载并安装 Rapfi 官方 release
  engine_smoke.py     Rapfi 冒烟
  headless_smoke.py   协议双客户端私人房测试
  gui_smoke.py        GUI 基础验收
  gui_single_smoke.py GUI 单人模式验收
tests/                pytest 单元/集成测试
docs/screenshot.png   GUI 截图
```

## 工作原理（简述）

- **Rapfi**：`START 15` → `INFO RULE 0` → `INFO TIMEOUT_TURN` / `THREAD_NUM` / `STRENGTH`；棋局用 `BOARD x,y,side ... DONE` 发送（`x=col, y=row`，`side` 相对引擎：1 自己、2 对手），解析裸坐标行。Rapfi 将第一条记录视为黑棋，所以 `moves` 必须按真实落子顺序、黑先交替。
- **浏览器在线页**：`gomoku.com/zh-cn/online-battle/` 暴露 `window.socket`；页面棋盘为 `#online-player-board .board-intersection[data-row][data-col]`。适配器用 `add_init_script` 挂事件，`element.click()` 走页面 `makeMove`。
- **单人页**：`#single-player-board .board-intersection[data-row][data-col]`，回合由 `#single-player-turn` 的 class（`player-turn`/`ai-turn`）判定，结束看 `.game-end-overlay`；`MutationObserver` 记录 `.stone.black-stone/.white-stone`（排除 `.preview-stone`）的落子顺序。
- **浏览器启动**：`launch_persistent_context` 会被 Cloudflare Turnstile 拦截；适配器默认启动正常 Chrome（`--remote-debugging-port`）再用 Playwright `connect_over_cdp`。多数启动 4–6 秒自动过验证，偶发停在勾选框时在 Chrome 窗口里人工点一下即可。
- **无浏览器协议**：Node 22 直连 `wss://gomoku.com/socket.io/?EIO=4&transport=websocket`，处理 Engine.IO v4 握手、`join-game`、`make-move`、`game-state-sync`、`rematch` 等事件。

## 测试

```powershell
python -m pytest -q
```

- 需要先运行 `scripts/setup_engine.py`（引擎相关测试依赖 `engines/rapfi`）。
- 不联网/无引擎时可先跑：`python -m pytest tests/test_controller.py tests/test_gui_config.py -q`。
- 部分 `tests/test_headless.py` 用例访问 gomoku.com 私人房；公开队列探测为 opt-in（`GOMOKU_HEADLESS_PUBLIC=1`）。
- GUI 验收脚本会启动真实 Chrome/Tk 窗口，只在本地运行，不属于默认 pytest：`python scripts/gui_smoke.py --fresh`、`python scripts/gui_single_smoke.py --fresh`。

## 已知限制与注意事项

- Windows 优先；浏览器路径、Chrome profile、CDP 启动逻辑按 Windows 编写。
- 单人页的“再来一局/重新开始/悔棋”按钮带激励广告闸门；适配器重开走“重新点难度开始按钮”。
- 大师难度网站自身使用 Rapfi WASM：首次加载模型约 1–3 秒，AI 每手约 1–6 秒。
- 单人模式 `--difficulty extreme` 是网站 AI 的难度，不是本项目引擎强度；本项目引擎强度由 `--strength` 控制。
- 公开匹配会打真人；请遵守平台条款。私人房请确保对方知情同意。
- 仓库不包含 `profiles/`、`logs/`、`engines/` 和 `gui_config.json`：这些是本机运行状态/登录 Cookie/第三方二进制，已被 `.gitignore` 排除，请勿提交。

## 许可与致谢

- 本项目代码：**GNU General Public License v3.0**，见 [LICENSE](LICENSE)。
- [Rapfi](https://github.com/dotb1ue/rapfi)：GPL-3.0，五子棋引擎；由 `scripts/setup_engine.py` 从官方 release 下载，不随仓库分发。
- [anxi78/dsh-gomoku](https://github.com/anxi78/dsh-gomoku)：MIT，`headless_client.mjs` 的协议实现参考/改写来源，文件头保留版权与来源声明。
- [gomoku-calculator](https://github.com/dotb1ue/gomoku-calculator)：仅作 gomoku.com 前端行为参考，未复制其代码。
- gomoku.com 为其各自权利人所有；本项目与 gomoku.com、Rapfi 官方无隶属关系。
