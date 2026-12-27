# Changelog

本项目的所有重要变更都记录在此文件。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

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
