# tests/manual — 手动 GUI 验收脚本

本目录存放**手动运行**的图形界面验收脚本。它们是独立的命令行程序（argparse），
**不是 pytest 用例**：默认的 `pytest` 收集不会执行它们，CI 也不运行它们。
需要时请在本机真实桌面环境下显式运行。

| 脚本 | 验收对象 | 结果文件 |
| --- | --- | --- |
| `gui_smoke.py` | 主 GUI：棋盘绘制、参数校验、无浏览器自测/开房、浏览器私人房自测 | `logs/gui_qa_results.json` |
| `gui_single_smoke.py` | 主 GUI 的「浏览器·单人人机对战」模式 | `logs/gui_single_qa_results.json` |

## 运行前须知

- **需要真实桌面**：脚本会实例化真实的 Tk 窗口并驱动真实控件（`btn_start.invoke()`、
  `StringVars` 等），窗口会弹出并抢占焦点；无显示/无桌面的环境跑不了。
- **会打开真实浏览器窗口**：涉及浏览器的用例通过 Playwright 启动系统 Chrome
  （持久化 profile 位于项目根的 `profiles/`），会访问 gomoku.com，耗时较长（单例超时
  默认从数十秒到 300 秒不等）。`gui_single_smoke.py` 的用例走 gomoku.com 单人页，
  不碰在线匹配；`gui_smoke.py` 的 `browser` 用例只走私人房自测。
- **耗时且依赖环境**：无浏览器自测/开房用例还需要本地 Node（headless 客户端）与
  Rapfi 引擎（先运行 `python scripts/setup_engine.py` 准备 `engines/rapfi`）；
  Chrome 用例可能遇到 Cloudflare 验证（`browser` 用例可在 `cf_wait` 秒内人工点一次）。
- **不要并发运行**：多个 GUI/浏览器验收同时跑会争用 Tk 窗口、Chrome profile
  （`profiles/browser_selfplay_QA_ClickBot`、`profiles/browser_single`）和 `logs/` 下的
  结果/事件日志；请串行执行，并避开其他正在运行的浏览器 QA。
- 所有输出都写到项目根的 `logs/` 下（截图、事件日志副本、结果 JSON）。
  `gui_single_smoke.py` 会把 GUI 的配置读写重定向到 `logs/gui_single_qa_config.json`，
  不改写项目根的 `gui_config.json`。
- 路径锚定：两个脚本都从自身位置向上查找包含 `gomoku_bot/` 的祖先目录作为项目根
  `ROOT`（正常即 `tests/manual/gui_smoke.py -> parents[2]`），因此 `ROOT/logs`、
  `ROOT/gomoku_bot`、`ROOT/profiles`、`ROOT/gui_config.json` 与当前工作目录无关；
  建议仍在项目根执行下面命令。

## 运行命令

在项目根目录（包含 `gomoku_bot/` 的目录）执行：

```powershell
# 查看参数与全部用例名
python tests/manual/gui_smoke.py --help
python tests/manual/gui_single_smoke.py --help

# 全量手动验收（会弹出真实 Tk 窗口 / Chrome 窗口，耗时较长）
python tests/manual/gui_smoke.py --fresh
python tests/manual/gui_single_smoke.py --fresh

# 只跑离线子集（仅真实 Tk 窗口，不启动 Chrome、不访问网络）
python tests/manual/gui_smoke.py --only canvas,config --fresh
```

`--fresh` 会丢弃上次的结果文件（`gui_single_smoke.py` 还会清掉旧的 QA 配置快照），
从干净状态开始记录。

### `gui_smoke.py` 的 `--only` 用例

`--only` 接受逗号分隔的用例名，缺省为全部：

| 用例 | 内容 | 是否启动 Chrome |
| --- | --- | --- |
| `canvas` | 棋盘 Canvas 网格/星位/棋子/最后一手标记的绘制与重绘 | 否（纯 Tk，离线） |
| `config` | `_read_config()` 对合法/非法参数的校验（不弹窗） | 否（纯 Tk，离线） |
| `host_stop` | 无浏览器自测 host 启动后点「停止」，按钮与状态恢复 | 否（需本地 headless/引擎） |
| `invite` | 无浏览器开房模式自动填入邀请链接并复制到剪贴板 | 否（需本地 headless） |
| `selfplay` | 无浏览器自测完整对局至结束 | 否（需本地 headless/引擎） |
| `log_text` | 日志框包含开始分隔线、逐手事件与 RESULT 行（复用 selfplay 日志） | 否 |
| `browser` | 「浏览器·自测（私人房）」真实 Chrome + CDP 完整流程 | **是** |

示例：

```powershell
python tests/manual/gui_smoke.py --only canvas,config --fresh
python tests/manual/gui_smoke.py --only browser --fresh
python tests/manual/gui_smoke.py --only selfplay,invite,log_text
```

可调超时：`--selfplay-timeout`（默认 180s）、`--browser-timeout`（默认 240s）、
`--stop-limit`（默认 15s）、`--invite-timeout`（默认 25s）。

### `gui_single_smoke.py` 的 `--only` 用例

`--only` 接受逗号分隔的用例名，缺省为前五个：

| 用例 | 内容 | 是否启动 Chrome |
| --- | --- | --- |
| `easy_black` | easy + 执黑，与网站 AI 完整一局，检查胜负显示与棋子绘制 | **是** |
| `extreme_white` | extreme + 执白，`max_moves=3`：AI 先手、机器人自动落子、轮次/颜色正确 | **是** |
| `config_roundtrip` | `single_difficulty`/`single_side` 保存后下次启动可恢复（内部会以 `--only restore_check` 重新拉起自身） | 否（需真实 Tk） |
| `extreme_stop` | extreme + 执白长局，首次点击后按停止，按钮/日志恢复 | **是** |
| `log_text` | 日志框包含开始、single started、点击、RESULT、停止等文本（复用对局日志） | 否（依赖前面的对局日志） |
| `restore_check` | 内部辅助用例，供 `config_roundtrip` 子进程调用；也可手动 `--only restore_check --config-path <json>` | 否 |

示例：

```powershell
python tests/manual/gui_single_smoke.py --only config_roundtrip --fresh
python tests/manual/gui_single_smoke.py --only easy_black --fresh
python tests/manual/gui_single_smoke.py --only extreme_white --fresh
```

可调超时：`--easy-timeout`（默认 300s）、`--extreme-timeout`（默认 180s）、
`--first-click-timeout`（默认 120s）、`--stop-limit`（默认 15s）、`--timeout-scale`
（整体倍率，调试用）；`--config-path` 仅用于 `restore_check`，默认
`logs/gui_single_qa_config.json`。

## 结果与退出码

- 运行过程打印每个用例的 `PASS`/`FAIL`/`BLOCKED` 与摘要，末尾打印结果文件路径和
  `FAIL=[...] BLOCKED=[...] exit=N`。
- 退出码：`0` 全部通过；`1` 有 `FAIL`；`2` 有 `BLOCKED`（如环境阻塞：Cloudflare 未通过、
  浏览器不可用等，详见结果 JSON 的 `suggestion`）。
- 证据保存在 `logs/`：`gui_qa_results.json` / `gui_single_qa_results.json`（机器可读，
  含每次运行元数据、逐用例检查项、截图与事件日志路径），以及对应的
  `gui_qa_*.png`、`gui_qa_*_events.jsonl`、`gui_single_qa_*` 文件。
- 这些脚本只做验收、不改应用源码；结果文件与截图属于本地产物，不纳入版本库。
