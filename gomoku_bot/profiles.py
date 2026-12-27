"""账号配置（Chrome user-data-dir）管理与 GUI 单实例锁。

纯标准库模块，不依赖 GUI / 网络 / 引擎。

一个「账号配置」就是 ``ROOT/profiles/<name>`` 这个 Chrome 用户数据目录：登录
Cookie、缓存、Local Storage 都存在里面。换一个名字就是换一套互相隔离的登录
数据，因此可以同时保存多个 gomoku.com 账号。

对外接口
--------
* ``ROOT`` / ``DEFAULT_PROFILE = "browser_single"`` / ``MAX_PROFILE_NAME_LEN = 40``
* ``is_valid_profile_name(name) -> bool``：名字只允许英文字母、数字、下划线、
  连字符，长度 1~40；拒绝路径分隔符、``..``、空白与 Windows 保留设备名。
* ``validate_profile_name(name) -> str``：合法返回原名，否则抛中文 ``ValueError``。
* ``list_profiles(root=None) -> list[str]``：``<root>/profiles`` 下已存在的
  合法子目录名（按名称排序）；``DEFAULT_PROFILE`` 永远在列表里（即使目录不存在）。
* ``profile_path(name, root=None) -> Path``：校验名字后返回
  ``<root>/profiles/<name>``（不创建目录）。
* ``clear_profile(name, root=None) -> bool``：删除该配置目录（登录数据/缓存）。
  目录不存在返回 ``False``；删除失败抛中文 ``RuntimeError``。
  只允许删除 ``profiles`` 目录下的直接子目录。
* ``profile_busy(name, root=None) -> bool``：检测配置是否正被 Chrome 占用。
  Windows 下检查 ``lockfile`` 是否被独占打开，并兜底枚举 ``chrome.exe`` /
  ``msedge.exe`` 的命令行是否带 ``--user-data-dir=<该目录>``；其他平台检查
  ``SingletonLock``。任何内部错误一律返回 ``False``（宁可漏报，不影响使用）。
* ``acquire_gui_lock(port=47653) -> socket | None``：在 ``127.0.0.1`` 独占
  绑定一个 TCP 端口作为 GUI 单实例锁；成功返回 socket，被占用返回 ``None``。
* ``release_gui_lock(sock)``：释放该锁（``None`` / 重复调用都安全）。
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Optional, Union

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROFILE = "browser_single"
PROFILES_DIR_NAME = "profiles"
MAX_PROFILE_NAME_LEN = 40
GUI_LOCK_PORT = 47653
GUI_LOCK_HOST = "127.0.0.1"

PathLike = Union[str, os.PathLike]

# 只允许 ASCII 字母数字、下划线、连字符；fullmatch 保证整串匹配（拒绝换行等）。
_PROFILE_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,%d}" % MAX_PROFILE_NAME_LEN)

# Windows 保留设备名不能作为目录名（CON、NUL、COM1 ...）。
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

# Chromium ProcessSingleton / Chrome 运行期间在 user-data-dir 里留下的锁文件。
_BUSY_MARKER_FILES = ("SingletonLock", "lockfile")

__all__ = [
    "ROOT",
    "DEFAULT_PROFILE",
    "PROFILES_DIR_NAME",
    "MAX_PROFILE_NAME_LEN",
    "GUI_LOCK_PORT",
    "GUI_LOCK_HOST",
    "is_valid_profile_name",
    "validate_profile_name",
    "list_profiles",
    "profile_path",
    "clear_profile",
    "profile_busy",
    "acquire_gui_lock",
    "release_gui_lock",
]


# --------------------------------------------------------------------------- #
# 名字校验
# --------------------------------------------------------------------------- #
def is_valid_profile_name(name: Any) -> bool:
    """名字是否合法：ASCII 字母/数字/下划线/连字符，1~40 个字符。"""
    if not isinstance(name, str):
        return False
    if not _PROFILE_NAME_RE.fullmatch(name):
        return False
    if name.upper() in _WINDOWS_RESERVED_NAMES:
        return False
    return True


def validate_profile_name(name: Any) -> str:
    """校验账号配置名；合法返回原名，非法抛中文 ``ValueError``。"""
    if not isinstance(name, str):
        raise ValueError("账号配置名必须是字符串")
    if not name:
        raise ValueError("账号配置名不能为空")
    if not is_valid_profile_name(name):
        raise ValueError(
            "账号配置名不合法：只能包含英文字母、数字、下划线和连字符，"
            f"长度 1 到 {MAX_PROFILE_NAME_LEN} 个字符，且不能包含路径分隔符、.. 或 Windows 保留名"
        )
    return name


def _root_base(root: Optional[PathLike]) -> Path:
    return Path(root) if root is not None else ROOT


def _profiles_dir(root: Optional[PathLike]) -> Path:
    return _root_base(root) / PROFILES_DIR_NAME


# --------------------------------------------------------------------------- #
# 列举 / 路径
# --------------------------------------------------------------------------- #
def list_profiles(root: Optional[PathLike] = None) -> list[str]:
    """列出 ``<root>/profiles`` 下已存在的合法子目录名（按名称排序）。

    ``DEFAULT_PROFILE`` 永远包含在结果里（即使目录还不存在或 profiles 根目录
    本身不存在）；读取目录失败时只返回默认项，不抛异常。
    """
    directory = _profiles_dir(root)
    names: set[str] = set()
    try:
        for entry in directory.iterdir():
            try:
                if entry.is_dir() and is_valid_profile_name(entry.name):
                    names.add(entry.name)
            except OSError:
                continue
    except OSError:
        pass
    names.add(DEFAULT_PROFILE)
    return sorted(names)


def profile_path(name: str, root: Optional[PathLike] = None) -> Path:
    """返回账号配置 ``name`` 对应的 Chrome user-data-dir 路径（不创建目录）。

    名字非法（含路径分隔符、``..``、空白、超长等）时抛中文 ``ValueError``。
    """
    valid = validate_profile_name(name)
    profiles_dir = _profiles_dir(root)
    path = profiles_dir / valid
    # 双保险：校验后的路径必须正好是 profiles 目录的直接子目录。
    if path.parent != profiles_dir or path.name != valid:
        raise ValueError("账号配置名不合法：不能包含路径分隔符或 ..")
    return path


# --------------------------------------------------------------------------- #
# 清除登录数据
# --------------------------------------------------------------------------- #
def _rmtree_with_chmod(target: Path) -> None:
    """删除整棵目录树；遇到只读文件先补写权限再删（Windows 上 Chrome 文件常见）。"""

    def _on_exc(func: Any, path: str, exc: BaseException) -> None:
        try:
            os.chmod(path, 0o700)
            func(path)
        except Exception:
            raise exc

    try:
        shutil.rmtree(target, onexc=_on_exc)  # Python 3.12+
    except TypeError:  # pragma: no cover - 兼容旧版 Python 的 onerror 签名
        shutil.rmtree(target)


def clear_profile(name: str, root: Optional[PathLike] = None) -> bool:
    """删除账号配置目录（登录 Cookie / 缓存等全部数据）。

    返回 ``True`` 表示确实删除了一个已存在的目录，``False`` 表示目录本来就不
    存在。名字非法抛 ``ValueError``；目录不是普通目录（如符号链接）或删除失败
    （文件被占用、无权限）抛中文 ``RuntimeError``。只可能删除
    ``<root>/profiles/<name>``，绝不会越界到其他路径。
    """
    path = profile_path(name, root)
    try:
        exists = path.is_symlink() or path.exists()
    except OSError as exc:
        raise RuntimeError(f"清除账号配置“{name}”失败：无法访问 {path}：{exc}") from exc
    if not exists:
        return False
    try:
        if path.is_symlink() or not path.is_dir():
            raise RuntimeError(
                f"清除账号配置“{name}”失败：{path} 不是普通的账号配置目录，已拒绝删除"
            )
    except OSError as exc:
        raise RuntimeError(f"清除账号配置“{name}”失败：无法检查 {path}：{exc}") from exc

    last_exc: Optional[BaseException] = None
    for attempt in range(3):
        try:
            _rmtree_with_chmod(path)
            return True
        except FileNotFoundError:
            return True
        except OSError as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.15)
    raise RuntimeError(
        f"清除账号配置“{name}”失败：{last_exc}。"
        "请先关闭正在使用该配置的 Chrome 窗口或其他机器人窗口后重试"
    ) from last_exc


# --------------------------------------------------------------------------- #
# 占用检测
# --------------------------------------------------------------------------- #
def _file_locked_exclusively(file_path: Path) -> bool:
    """尝试以读写方式打开文件；打不开（被其他进程独占）返回 True。"""
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(str(file_path), flags)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        os.close(fd)
    except OSError:
        pass
    return False


def _normalize_cmdline_path(text: str) -> str:
    """小写并把连续的反斜杠/正斜杠折叠成单个反斜杠，便于比较命令行里的路径。"""
    collapsed = re.sub(r"[\\/]+", r"\\", text.strip().strip('"'))
    return collapsed.rstrip("\\").lower()


def _cmdline_uses_profile(cmdline_blob: str, path: Union[str, Path]) -> bool:
    """命令行文本里是否有 ``--user-data-dir=<path>``（大小写、斜杠不敏感）。

    这是纯字符串函数，便于离线单测。路径后必须是结尾、空白、引号或分隔符，
    因此 ``browser_single`` 不会误匹配 ``browser_single2``。
    """
    if not isinstance(cmdline_blob, str) or not cmdline_blob:
        return False
    blob = _normalize_cmdline_path(cmdline_blob)
    wanted = _normalize_cmdline_path(str(path))
    if not wanted:
        return False
    pattern = re.compile(
        r"--user-data-dir\s*=\s*\"?" + re.escape(wanted) + r"(?=[\\\"'\s]|$)"
    )
    return bool(pattern.search(blob))


def _profile_in_browser_cmdline(path: Path) -> bool:
    """Windows：枚举 Chrome/Edge 进程命令行，看是否用 ``--user-data-dir`` 指向 path。"""
    if os.name != "nt":  # pragma: no cover - 仅 Windows 分支
        return False
    ps_script = (
        "$ProgressPreference='SilentlyContinue';"
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" "
        "| ForEach-Object { $_.CommandLine }"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            capture_output=True,
            timeout=4.0,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return False
    try:
        output = proc.stdout.decode("utf-8", errors="replace")
    except Exception:  # pragma: no cover - decode 已用 replace，不会到这里
        return False
    return _cmdline_uses_profile(output, path)


def profile_busy(name: str, root: Optional[PathLike] = None) -> bool:
    """账号配置是否正被 Chrome 占用（只读检查，失败一律返回 ``False``）。

    检测顺序：
    1. 配置目录不存在 → ``False``。
    2. 目录里有 ``SingletonLock`` → 占用（Chromium 的 ProcessSingleton 锁）。
    3. 目录里有 ``lockfile`` 且无法以读写方式打开（被 Chrome 独占）→ 占用；
       能打开说明是异常退出留下的残留文件，继续看第 4 步。
    4. Windows：``chrome.exe`` / ``msedge.exe`` 的命令行里带
       ``--user-data-dir=<该目录>`` → 占用。
    """
    try:
        path = profile_path(name, root)
        if not path.is_dir():
            return False
        for marker in _BUSY_MARKER_FILES:
            candidate = path / marker
            try:
                if not candidate.exists():
                    continue
            except OSError:
                continue
            if marker == "SingletonLock":
                return True
            if _file_locked_exclusively(candidate):
                return True
        if os.name == "nt":
            return _profile_in_browser_cmdline(path)
        return False
    except Exception:
        return False


# --------------------------------------------------------------------------- #
# GUI 单实例锁
# --------------------------------------------------------------------------- #
def acquire_gui_lock(port: int = GUI_LOCK_PORT) -> Optional[socket.socket]:
    """在 ``127.0.0.1:port`` 上独占绑定一个 TCP 监听 socket 作为 GUI 单实例锁。

    成功返回该 socket（调用方负责在退出时交给 :func:`release_gui_lock`）；
    端口已被另一个实例占用或任何绑定失败返回 ``None``。

    Windows 使用 ``SO_EXCLUSIVEADDRUSE``，避免第二个进程用 ``SO_REUSEADDR``
    抢占同一端口；其他平台不开启地址复用。进程崩溃/退出时操作系统会自动
    回收端口，不会留下需要手工清理的锁文件。
    """
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        return None
    sock: Optional[socket.socket] = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:  # pragma: no cover - 非 Windows 分支
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
        sock.bind((GUI_LOCK_HOST, port))
        sock.listen(1)
        return sock
    except (OSError, ValueError, OverflowError, TypeError):
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        return None


def release_gui_lock(sock: Optional[socket.socket]) -> None:
    """释放 :func:`acquire_gui_lock` 返回的锁；``None`` 或重复调用都安全。"""
    if sock is None:
        return
    try:
        sock.close()
    except OSError:
        pass
