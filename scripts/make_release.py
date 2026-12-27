#!/usr/bin/env python3
"""把 Git 已跟踪文件打成源码发布包。

用法::

    python scripts/make_release.py
    python scripts/make_release.py --version 0.2.0
    python scripts/make_release.py --version 0.2.0-test

版本号优先取 ``--version``，否则读取 ``gomoku_bot/__init__.py`` 中的
``__version__``。归档由 ``git archive ... HEAD`` 生成，因此只包含已提交的
跟踪文件，不会把 ``engines/``、``profiles/``、``logs/``、``gui_config.json``
或 ``dist/`` 等本地文件带进去。
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_PATH = ROOT / "gomoku_bot" / "__init__.py"
DIST_DIR = ROOT / "dist"

# 版本号会进入文件名与 zip 内顶层目录名，只允许安全字符。
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")

__all__ = [
    "ROOT",
    "INIT_PATH",
    "DIST_DIR",
    "ReleaseError",
    "read_version",
    "validate_version",
    "build_archive_command",
    "build_archive",
    "main",
]


class ReleaseError(RuntimeError):
    """发布包生成失败时抛出的可读错误。"""


def read_version(init_path: Path = INIT_PATH) -> str:
    """不导入包，从 ``__init__.py`` 的 ``__version__`` 字面量读取版本号。"""
    init_path = Path(init_path)
    try:
        # 兼容部分 Windows 编辑器写入的 UTF-8 BOM；BOM 字符不能直接交给 ast.parse。
        source = init_path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ReleaseError(f"无法读取版本文件 {init_path}：{exc}") from exc
    try:
        tree = ast.parse(source, filename=str(init_path))
    except SyntaxError as exc:
        raise ReleaseError(f"版本文件不是合法的 Python 源码：{exc}") from exc

    for node in tree.body:
        value_node = None
        if isinstance(node, ast.Assign):
            if any(isinstance(target, ast.Name) and target.id == "__version__" for target in node.targets):
                value_node = node.value
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "__version__":
                value_node = node.value
        if value_node is None:
            continue
        if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
            version = value_node.value.strip()
            if version:
                return version
        raise ReleaseError(f"{init_path} 中的 __version__ 必须是非空字符串字面量。")

    raise ReleaseError(f"{init_path} 中没有找到 __version__ 定义。")


def validate_version(version: str) -> str:
    """校验并返回去掉首尾空白的版本号，拒绝路径穿越与非法字符。"""
    if not isinstance(version, str):
        raise ReleaseError("版本号必须是字符串。")
    version = version.strip()
    if not version:
        raise ReleaseError("版本号不能为空。")
    if ".." in version or not _VERSION_RE.fullmatch(version):
        raise ReleaseError(
            "版本号格式非法：只允许字母、数字、点、下划线、加号和连字符，"
            "且不能包含路径分隔符或 '..'。"
        )
    return version


def build_archive_command(version: str, output_path: Path) -> list[str]:
    """返回生成 zip 的 git 命令（HEAD 中已跟踪的文件）。"""
    version = validate_version(version)
    return [
        "git",
        "archive",
        "--format=zip",
        f"--prefix=gomoku-bot-{version}/",
        "-o",
        str(Path(output_path)),
        "HEAD",
    ]


def build_archive(
    version: str,
    *,
    root: Path = ROOT,
    dist_dir: Path | None = None,
) -> Path:
    """在 ``root`` 执行 git archive，返回生成的 zip 路径。"""
    version = validate_version(version)
    root_path = Path(root).resolve()
    dist_path = Path(dist_dir).resolve() if dist_dir is not None else root_path / "dist"
    try:
        dist_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReleaseError(f"无法创建输出目录 {dist_path}：{exc}") from exc

    archive_path = dist_path / f"gomoku-bot-{version}.zip"
    try:
        archive_path.unlink(missing_ok=True)
    except OSError as exc:
        raise ReleaseError(f"无法覆盖旧归档 {archive_path}：{exc}") from exc

    command = build_archive_command(version, archive_path)
    try:
        completed = subprocess.run(command, cwd=root_path, check=False)
    except OSError as exc:
        raise ReleaseError(f"无法运行 Git：{exc}") from exc
    if completed.returncode != 0:
        try:
            archive_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ReleaseError(
            f"git archive 执行失败（退出码 {completed.returncode}）。"
            "请确认项目是 Git 仓库、HEAD 存在且工作目录可访问。"
        )
    if not archive_path.is_file() or archive_path.stat().st_size == 0:
        raise ReleaseError(f"git archive 没有生成有效的归档文件：{archive_path}")
    return archive_path


def main(argv: Sequence[str] | None = None) -> int:
    # Keep Chinese output readable when stdout is a pipe with a legacy code page.
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="把 Git 已跟踪文件打成 gomoku-bot 源码发布 zip。")
    parser.add_argument(
        "--version",
        default=None,
        metavar="VERSION",
        help="发布版本号（默认读取 gomoku_bot/__init__.py 的 __version__）",
    )
    args = parser.parse_args(argv)

    try:
        raw_version = args.version if args.version is not None else read_version()
        version = validate_version(raw_version)
        archive_path = build_archive(version)
    except ReleaseError as exc:
        print(f"[release] 错误：{exc}", file=sys.stderr)
        return 1

    size_bytes = archive_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    print(f"[release] 归档路径：{archive_path}")
    print(f"[release] 文件大小：{size_mb:.2f} MB（{size_bytes} 字节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
