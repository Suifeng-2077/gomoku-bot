"""发布资产离线单元测试：安装脚本、快捷方式、Release 工作流与 CHANGELOG。

这些用例只读取仓库文件（以及把 ``scripts/make_release.py`` 当作普通模块加载），
不访问网络、不运行安装、不修改桌面快捷方式，也不改动 Git 仓库。
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

RELEASE_ASSETS = (
    "install.bat",
    "scripts/create_shortcut.ps1",
    "scripts/make_release.py",
    ".github/workflows/release.yml",
    "CHANGELOG.md",
)


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8-sig").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def make_release() -> ModuleType:
    script_path = ROOT / "scripts" / "make_release.py"
    spec = importlib.util.spec_from_file_location("_gomoku_make_release_under_test", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("relative_path", RELEASE_ASSETS)
def test_release_asset_exists_and_is_not_empty(relative_path: str) -> None:
    path = ROOT / relative_path
    assert path.is_file(), f"缺少发布资产：{relative_path}"
    assert path.stat().st_size > 0


def test_install_bat_is_utf8_without_bom_and_changes_code_page_first() -> None:
    raw = (ROOT / "install.bat").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf"), "install.bat 不应带 BOM，否则 cmd 可能无法识别首行"
    text = raw.decode("utf-8")
    lines = text.splitlines()
    assert lines[0].strip().lower() == "@echo off"
    assert lines[1].strip() == "chcp 65001 >nul"
    assert 'cd /d "%~dp0"' in text


def test_install_bat_checks_python_and_node_with_chinese_errors() -> None:
    text = _read("install.bat")
    lower = text.lower()
    assert "where python" in lower
    assert "where node" in lower
    assert "if errorlevel 1 goto :missing_python" in lower
    assert "if errorlevel 1 goto :missing_node" in lower
    assert ":missing_python" in lower and ":missing_node" in lower
    assert "未检测到 Python" in text
    assert "未检测到 Node.js" in text
    assert "exit /b 1" in lower
    assert lower.count("pause") >= 3


def test_install_bat_runs_dependency_and_engine_setup_checks_errors() -> None:
    text = _read("install.bat")
    lower = text.lower()
    assert "python -m pip install -r requirements.txt" in lower
    assert r"python scripts\setup_engine.py" in lower
    assert lower.count("if errorlevel 1 goto :fail") >= 4
    assert ":fail" in lower


def test_install_bat_creates_default_config_only_when_missing() -> None:
    text = _read("install.bat")
    lower = text.lower()
    assert 'if not exist "gui_config.json"' in lower
    assert 'copy /y "gui_config.example.json" "gui_config.json"' in lower
    assert "保留现有配置" in text


def test_install_bat_creates_shortcut_and_prints_completion() -> None:
    text = _read("install.bat")
    lower = text.lower()
    assert (
        'powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\\create_shortcut.ps1"'
        in text
    )
    assert "安装完成，双击桌面 五子棋机器人 启动" in text
    assert lower.rstrip().endswith("exit /b 1") or ":fail" in lower


def test_create_shortcut_ps1_resolves_root_and_targets_launcher() -> None:
    raw = (ROOT / "scripts" / "create_shortcut.ps1").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "Windows PowerShell 5.1 需要 UTF-8 BOM 才能正确读取中文"
    text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    assert "$PSScriptRoot" in text
    assert "Split-Path -Parent $PSScriptRoot" in text
    assert "WScript.Shell" in text
    assert "五子棋机器人.lnk" in text
    assert "启动五子棋机器人.bat" in text
    assert "$shortcut.TargetPath = $targetBat" in text
    assert "$shortcut.WorkingDirectory = $projectRoot" in text
    assert "$shortcut.Description =" in text
    assert "$shortcut.Save()" in text
    assert "Remove-Item -LiteralPath $shortcutPath -Force" in text
    assert "Google\\Chrome\\Application\\chrome.exe" in text
    assert "Get-Command python" in text
    assert ".IconLocation" in text


def test_make_release_default_version_matches_package(make_release: ModuleType) -> None:
    from gomoku_bot import __version__ as package_version

    assert make_release.read_version() == package_version


def test_make_release_reads_literal_version_without_import(make_release: ModuleType, tmp_path: Path) -> None:
    init_file = tmp_path / "__init__.py"
    init_file.write_text(
        '"""fixture"""\n\n__version__: str = "9.8.7-test"\n',
        encoding="utf-8",
    )
    assert make_release.read_version(init_file) == "9.8.7-test"


def test_make_release_rejects_non_literal_version(make_release: ModuleType, tmp_path: Path) -> None:
    init_file = tmp_path / "__init__.py"
    init_file.write_text("VERSION = '0.2.0'\n__version__ = VERSION\n", encoding="utf-8")
    with pytest.raises(make_release.ReleaseError):
        make_release.read_version(init_file)


@pytest.mark.parametrize("version", ["0.2.0", "0.2.0-test", "v0.2.0", "0.2.0+local.1"])
def test_make_release_accepts_safe_versions(make_release: ModuleType, version: str) -> None:
    assert make_release.validate_version(version) == version


@pytest.mark.parametrize(
    "version",
    ["", "   ", "../0.2.0", "0.2/0.3", r"0.2\0.3", "v0.2.0 test", "v0.2.0..1", "版本"],
)
def test_make_release_rejects_unsafe_versions(make_release: ModuleType, version: str) -> None:
    with pytest.raises(make_release.ReleaseError):
        make_release.validate_version(version)


def test_make_release_archive_command_uses_git_archive_head(make_release: ModuleType, tmp_path: Path) -> None:
    output = tmp_path / "gomoku-bot-0.2.0-test.zip"
    command = make_release.build_archive_command("0.2.0-test", output)
    assert command == [
        "git",
        "archive",
        "--format=zip",
        "--prefix=gomoku-bot-0.2.0-test/",
        "-o",
        str(output),
        "HEAD",
    ]


def test_make_release_main_rejects_bad_version(make_release: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    assert make_release.main(["--version", "../evil"]) == 1
    captured = capsys.readouterr()
    assert "[release]" in captured.err
    assert "版本号" in captured.err


def test_changelog_follows_keep_a_changelog_with_both_releases() -> None:
    text = _read("CHANGELOG.md")
    assert text.startswith("# Changelog")
    assert "Keep a Changelog" in text
    assert re.search(r"^## \[Unreleased\]\s*$", text, re.MULTILINE)
    assert re.search(r"^## \[v0\.2\.0\] - \d{4}-\d{2}-\d{2}\s*$", text, re.MULTILINE)
    assert re.search(r"^## \[v0\.1\.0\] - \d{4}-\d{2}-\d{2}\s*$", text, re.MULTILINE)
    assert text.index("## [v0.2.0]") < text.index("## [v0.1.0]")
    for phrase in ("自动再来一局", "连续对局", "战绩统计", "一键安装", "Release", "账号配置管理"):
        assert phrase in text


def test_release_workflow_has_tags_manual_trigger_and_write_permission() -> None:
    text = _read(".github/workflows/release.yml")
    assert re.search(r"(?m)^\s*tags:\s*\n\s*-\s*[\"']?v\*[\"']?\s*$", text)
    assert re.search(r"(?m)^  workflow_dispatch:\s*$", text)
    assert re.search(r"(?m)^permissions:\s*\n  contents:\s*write\s*$", text)
    assert "runs-on: ubuntu-latest" in text
    assert "actions/checkout@v4" in text
    assert "fetch-depth: 0" in text
    assert "actions/setup-python@v5" in text
    assert 'python-version: "3.12"' in text


def test_release_workflow_archives_tracked_files_and_uploads_assets() -> None:
    text = _read(".github/workflows/release.yml")
    assert "git archive --format=zip" in text
    assert "--prefix=" in text
    assert "gomoku-bot-" in text
    assert "HEAD" in text
    assert "GITHUB_REF_NAME" in text
    assert "mkdir -p dist" in text
    assert "softprops/action-gh-release@v2" in text
    assert re.search(r"(?m)^\s+dist/\*\.zip\s*$", text)
    assert re.search(r"(?m)^\s+install\.bat\s*$", text)
    assert "generate_release_notes: true" in text
    assert "fail_on_unmatched_files: true" in text


def test_release_workflow_is_valid_yaml() -> None:
    yaml = pytest.importorskip("yaml")
    data = yaml.safe_load(_read(".github/workflows/release.yml"))
    assert isinstance(data, dict)
    triggers = data.get("on")
    if triggers is None:
        triggers = data.get(True)  # PyYAML 按 YAML 1.1 会把未加引号的 on 解析为布尔值
    assert isinstance(triggers, dict)
    assert "push" in triggers and "workflow_dispatch" in triggers
    assert triggers["push"]["tags"] == ["v*"]
    assert data["permissions"]["contents"] == "write"
    job = data["jobs"]["release"]
    assert job["runs-on"] == "ubuntu-latest"
    assert any(
        isinstance(step, dict) and step.get("uses") == "softprops/action-gh-release@v2"
        for step in job["steps"]
    )
