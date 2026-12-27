# Changelog

本项目的所有重要变更都记录在此文件。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### Added

- `tests/manual/rematch_acceptance.py`：在线「再来一局」实网验收脚本（对手先发起 → 浏览器接受；GUI「浏览器·自测（私人房）」连续 2 局）。

### Fixed

- 浏览器在线「再来一局」等待时间由 30 秒提高到 65 秒（`gomoku_bot/cli.py` 的 `_BROWSER_REMATCH_TIMEOUT_S` 与 `gomoku_bot/gui.py` 的 `rematch(timeout=...)`），与页面 60 秒邀请倒计时匹配；此前真人对手超过 30 秒才接受时机器人会提前放弃。离线 1059 项与实网 `browser-selfplay --games 2` 均已复验通过。

## [v0.3.0] - 2026-12-28

### Added

- **仅提示（Hint-only）模式**：GUI 勾选「仅提示（不落子）」后机器人只计算并高亮推荐落点（绿色圆环、状态栏坐标、日志），由玩家在 Chrome 窗口自行落子；CLI 新增 `--hint-only`（等价 `--dry-run`）。
- **延迟策略增强**：新增 `gomoku_bot/delay_policy.py`，支持 `uniform` / `fixed` / `normal` / `lognormal` 分布、长考概率与加时（`--long-think-prob` / `--long-think-extra`）、按手数序列（`--delay-schedule "2,1.5,1"`），仍支持随机种子复现；GUI 新增「延迟分布」「长考概率」「长考加时」「延迟序列」控件。
- **对局记录与复盘导出**：新增 `gomoku_bot/gamerecords.py`；每局保存到 `games/records/*.json`（含棋谱与结果），支持 SGF 导出与 CSV 汇总；GUI 新增「复盘上一局」窗口（◀ 上一步 / 下一步 ▶ 逐手回放）与「导出 SGF」按钮；CLI 新增 `--no-records`、`--records-dir`、`--export-sgf DIR`、`--export-csv PATH`。
- **GUI 打磨**：棋盘四周坐标（列 A–O、行 1–15）、棋子手数编号、窗口置顶、提示音（可选）、Windows DPI 感知与 Tk 缩放、落子日志带坐标（如 `落子：H9（第 3 手）`）。
- **可靠性**：Rapfi 子进程意外退出/管道断开/超时时自动清理并重启，对同一局面重试一次（`restart_count` 可观测，`close()` 后不自动重启）；GUI 异常时尝试保存截图到 `logs/error_gui_*.png`。
- 新增配置键（共 25 个）：`hint_only`、`delay_dist`、`long_think_prob`、`long_think_extra`、`delay_schedule`、`always_on_top`、`sound_on`；GUI 左侧改为「基本 / 连续对局 / 延迟与提示」三页 Notebook。
- 测试：新增 `tests/test_delay_policy.py`、`tests/test_gamerecords.py` 等；离线子集 1059 passed, 3 skipped。

### Changed

- `gomoku_bot/engine.py`：新增 `EngineIOError`、`restart_count`、`last_restart_reason`、`pid` 属性；`best_move` 对可恢复故障自动重启重试一次；`close()` 后再次调用需显式 `start()`。
- `gomoku_bot/controller.py`：`BotController` 新增 `delay_policy` 参数（提供时优先于旧的 `delay_min/max/mode/seed`）。
- `tests/manual/gui_smoke.py`、`gui_single_smoke.py`、`p0_acceptance.py` 的配置键数量断言改为跟随 `DEFAULT_CONFIG`；CI 离线测试扩展到 10 个文件。

## [v0.2.0] - 2026-12-27

### Added

- **自动再来一局 / 连续对局**：对局结束后自动继续下一局，支持局数上限与连败停止条件。
- **战绩统计**：记录每局结果、执子颜色、步数与耗时，汇总胜率、当前连胜、最佳连胜、黑白棋战绩与最近对局。
- **一键安装**：新增 `install.bat`，检查 Python 与 Node.js、安装依赖和 Rapfi 引擎、生成默认配置并创建桌面快捷方式。
- **Release 打包**：新增 `scripts/make_release.py` 与 GitHub Actions 发布工作流，按 Git 标签从已跟踪文件生成源码归档并上传到 GitHub Release。
- **账号配置管理**：支持在本地维护登录账号相关配置，减少手工编辑配置文件的需要。

### Changed

- 完善 Windows 首次安装体验：缺少 `gui_config.json` 时自动从 `gui_config.example.json` 复制，不覆盖已有本地配置。
- 发布归档只包含 Git 已跟踪的源码与文档，不打包 Rapfi 引擎、浏览器配置、运行日志或本地账号配置。

## [v0.1.0] - 2026-12-27

### Added

- 首个开源版本：接入 Rapfi 五子棋引擎与 gomoku.com 浏览器自动化。
- 支持浏览器单人人机对战、在线对局适配、无浏览器私人房测试客户端与命令行入口。
- 提供 Tkinter 图形界面、配置校验与本地持久化。
- 添加中英文 README、Rapfi 自动安装脚本、GitHub Actions CI 与手动 GUI 验收脚本。

[Unreleased]: https://github.com/Suifeng-2077/gomoku-bot/compare/v0.2.0...HEAD
[v0.2.0]: https://github.com/Suifeng-2077/gomoku-bot/compare/v0.1.0...v0.2.0
[v0.1.0]: https://github.com/Suifeng-2077/gomoku-bot/releases/tag/v0.1.0
