"""gomoku_bot.profiles 单元测试：账号配置目录管理、占用检测与 GUI 单实例锁。

全部用临时目录 / 临时端口，不触碰真实 profiles 目录，不启动 Chrome。
"""

from __future__ import annotations

import inspect
import os
import re
import socket
from pathlib import Path

import pytest

from gomoku_bot import profiles
from gomoku_bot.profiles import (
    DEFAULT_PROFILE,
    GUI_LOCK_PORT,
    MAX_PROFILE_NAME_LEN,
    _cmdline_uses_profile,
    acquire_gui_lock,
    clear_profile,
    is_valid_profile_name,
    list_profiles,
    profile_busy,
    profile_path,
    release_gui_lock,
    validate_profile_name,
)

CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")


def _make_profiles_root(tmp_path: Path) -> Path:
    (tmp_path / "profiles").mkdir(parents=True, exist_ok=True)
    return tmp_path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


# --------------------------------------------------------------------------- #
# 常量与名字校验
# --------------------------------------------------------------------------- #
def test_constants():
    assert DEFAULT_PROFILE == "browser_single"
    assert MAX_PROFILE_NAME_LEN == 40
    assert GUI_LOCK_PORT == 47653
    assert profiles.ROOT == Path(__file__).resolve().parents[1]
    assert profiles.ROOT.name == "gomoku-bot"
    default = inspect.signature(acquire_gui_lock).parameters["port"].default
    assert default == GUI_LOCK_PORT
    assert inspect.signature(profile_busy).parameters["root"].default is None
    assert inspect.signature(list_profiles).parameters["root"].default is None
    assert inspect.signature(clear_profile).parameters["root"].default is None
    assert inspect.signature(profile_path).parameters["root"].default is None


@pytest.mark.parametrize(
    "name",
    [
        "browser_single",
        "a",
        "A",
        "0",
        "acc2",
        "acc-2",
        "Acc_2",
        "a-b_c9",
        "a" * 40,
        "9" * 40,
        "___",
        "---",
        "a__--b",
    ],
)
def test_is_valid_profile_name_accepts(name):
    assert is_valid_profile_name(name) is True
    assert validate_profile_name(name) == name


@pytest.mark.parametrize(
    "name",
    [
        "",
        " ",
        " a",
        "a ",
        "a b",
        "a\tb",
        "a\n",
        "\na",
        "acc\n1",
        "a/b",
        "a\\b",
        "/",
        "\\",
        ".",
        "..",
        "../x",
        "..\\x",
        "a..b",
        "a/b/c",
        "账号",
        "acc一号",
        "ａｃｃ",  # 全角字母
        "acc.1",
        "acc@1",
        "acc+1",
        "acc:1",
        "acc*1",
        "a" * 41,
        "a_b-c" + "d" * 36,
        "CON",
        "con",
        "Prn",
        "AUX",
        "NUL",
        "nul",
        "COM1",
        "com9",
        "LPT1",
        "lpt9",
    ],
)
def test_is_valid_profile_name_rejects(name):
    assert is_valid_profile_name(name) is False


@pytest.mark.parametrize("bad", [None, 1, 0, True, False, 3.14, ["acc"], {"acc": 1}, Path("acc")])
def test_is_valid_profile_name_rejects_non_strings(bad):
    assert is_valid_profile_name(bad) is False


@pytest.mark.parametrize(
    "bad",
    ["", "..", "../evil", "a/b", "a\\b", "a b", "账号", "a" * 41, "CON", None, 123, True, ["acc"]],
)
def test_validate_profile_name_raises_chinese_value_error(bad):
    with pytest.raises(ValueError) as excinfo:
        validate_profile_name(bad)
    message = str(excinfo.value)
    assert CHINESE_RE.search(message), message
    assert "账号配置名" in message


# --------------------------------------------------------------------------- #
# list_profiles
# --------------------------------------------------------------------------- #
def test_list_profiles_missing_root_returns_default_only_and_creates_nothing(tmp_path):
    result = list_profiles(tmp_path)
    assert result == [DEFAULT_PROFILE]
    assert not (tmp_path / "profiles").exists()
    # 显式传 str 也可以。
    assert list_profiles(str(tmp_path)) == [DEFAULT_PROFILE]


def test_list_profiles_missing_profiles_dir_inside_existing_root(tmp_path):
    (tmp_path / "other").mkdir()
    assert list_profiles(tmp_path) == [DEFAULT_PROFILE]
    assert not (tmp_path / "profiles").exists()


def test_list_profiles_returns_sorted_valid_subdirectories_and_always_default(tmp_path):
    root = _make_profiles_root(tmp_path)
    base = root / "profiles"
    for name in ["zeta", "alpha", "browser_extra", "_under", "dash-name", "123"]:
        (base / name).mkdir()
    # 非法目录名 / 文件 / 隐藏目录都不应出现在结果里。
    for name in ["bad name", "中文目录", ".hidden", "a.b", "CON", "has@sign"]:
        (base / name).mkdir()
    (base / "file.txt").write_text("not a dir", encoding="utf-8")
    (base / "browser_single_file").write_text("x", encoding="utf-8")
    # profiles 之外的兄弟目录不受影响，也不会被列出。
    (root / "outside_profile").mkdir()

    result = list_profiles(root)
    assert result == ["123", "_under", "alpha", "browser_extra", "browser_single", "dash-name", "zeta"]
    assert result == sorted(result)
    assert DEFAULT_PROFILE in result
    assert len(result) == len(set(result))
    # 查询本身不创建任何东西。
    assert not (base / DEFAULT_PROFILE).exists()


def test_list_profiles_includes_real_default_dir_once(tmp_path):
    root = _make_profiles_root(tmp_path)
    (root / "profiles" / DEFAULT_PROFILE).mkdir()
    (root / "profiles" / "acc2").mkdir()
    result = list_profiles(root)
    assert result == sorted(result)
    assert result.count(DEFAULT_PROFILE) == 1
    assert set(result) == {DEFAULT_PROFILE, "acc2"}


def test_list_profiles_when_profiles_path_is_a_file(tmp_path):
    (tmp_path / "profiles").write_text("i am a file", encoding="utf-8")
    assert list_profiles(tmp_path) == [DEFAULT_PROFILE]


# --------------------------------------------------------------------------- #
# profile_path
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("name", ["browser_single", "acc2", "Acc-2_x", "a" * 40])
def test_profile_path_returns_profiles_subdirectory_without_creating(tmp_path, name):
    path = profile_path(name, tmp_path)
    assert isinstance(path, Path)
    assert path == tmp_path / "profiles" / name
    assert path.parent == tmp_path / "profiles"
    assert path.name == name
    assert not path.exists()
    assert not (tmp_path / "profiles").exists()
    # str 形式的 root 等价。
    assert profile_path(name, str(tmp_path)) == path


@pytest.mark.parametrize(
    "bad",
    [
        "",
        ".",
        "..",
        "../browser_single",
        "..\\browser_single",
        "profiles/browser_single",
        "a/b",
        "a\\b",
        "browser single",
        "账号",
        "a" * 41,
        "CON",
        "nul",
        "acc\x00",
        None,
        123,
        True,
    ],
)
def test_profile_path_rejects_invalid_names(tmp_path, bad):
    with pytest.raises(ValueError) as excinfo:
        profile_path(bad, tmp_path)
    assert CHINESE_RE.search(str(excinfo.value))
    assert not (tmp_path / "profiles").exists()


def test_profile_path_stays_inside_profiles_dir_even_with_tricky_names(tmp_path):
    root = _make_profiles_root(tmp_path)
    (root / "secret.txt").write_text("keep", encoding="utf-8")
    for bad in ["../secret.txt", "../../secret.txt", "..", ".", "../profiles", "profiles/acc1"]:
        with pytest.raises(ValueError):
            profile_path(bad, root)
    # "profiles" 本身只是一个普通合法名字（目录名是 profiles/profiles），不会跳出 profiles 目录。
    nested = profile_path("profiles", root)
    assert nested == root / "profiles" / "profiles"
    # 合法的路径永远直接挂在 profiles 下。
    p = profile_path("acc1", root)
    assert p.parent == (root / "profiles").resolve() or p.parent == root / "profiles"
    assert ".." not in p.parts


# --------------------------------------------------------------------------- #
# clear_profile
# --------------------------------------------------------------------------- #
def test_clear_profile_deletes_only_the_selected_directory(tmp_path):
    root = _make_profiles_root(tmp_path)
    acc1 = root / "profiles" / "acc1"
    (acc1 / "Default" / "Cache").mkdir(parents=True)
    (acc1 / "Default" / "Cookies").write_text("cookie-data", encoding="utf-8")
    (acc1 / "Default" / "Cache" / "data_0").write_bytes(b"\x00\x01\x02")
    (acc1 / "lockfile").write_text("", encoding="utf-8")
    acc2 = root / "profiles" / "acc2"
    acc2.mkdir()
    (acc2 / "keep.txt").write_text("sibling stays", encoding="utf-8")
    outside = root / "outside_profile"
    outside.mkdir()
    (outside / "keep.txt").write_text("outside stays", encoding="utf-8")
    profiles_file = root / "profiles" / "notes.txt"
    profiles_file.write_text("stay", encoding="utf-8")

    assert clear_profile("acc1", root) is True
    assert not acc1.exists()
    assert acc2.is_dir() and (acc2 / "keep.txt").read_text(encoding="utf-8") == "sibling stays"
    assert outside.is_dir() and (outside / "keep.txt").is_file()
    assert profiles_file.read_text(encoding="utf-8") == "stay"
    assert set(p.name for p in (root / "profiles").iterdir()) == {"acc2", "notes.txt"}

    # 再删一次：目录已不存在 → False，不抛异常。
    assert clear_profile("acc1", root) is False
    # 删除另一个存在的配置 → True。
    assert clear_profile("acc2", root) is True
    assert not acc2.exists()
    assert outside.is_dir()


def test_clear_profile_nonexistent_root_or_name_returns_false(tmp_path):
    assert clear_profile("browser_single", tmp_path) is False
    assert not (tmp_path / "profiles").exists()
    _make_profiles_root(tmp_path)
    assert clear_profile("browser_single", tmp_path) is False
    assert clear_profile("never_created", tmp_path) is False


@pytest.mark.parametrize(
    "bad",
    ["", "..", ".", "../outside_profile", "a/b", "a\\b", "browser single", "账号", "a" * 41, "CON", None],
)
def test_clear_profile_rejects_invalid_names_and_deletes_nothing(tmp_path, bad):
    root = _make_profiles_root(tmp_path)
    victim = root / "outside_profile"
    victim.mkdir()
    (victim / "keep.txt").write_text("keep", encoding="utf-8")
    (root / "profiles" / "acc1").mkdir()
    with pytest.raises(ValueError):
        clear_profile(bad, root)
    assert victim.is_dir() and (victim / "keep.txt").is_file()
    assert (root / "profiles" / "acc1").is_dir()


def test_clear_profile_refuses_non_directory_target_without_deleting_it(tmp_path):
    root = _make_profiles_root(tmp_path)
    target = root / "profiles" / "accfile"
    target.write_text("i am a file, not a profile dir", encoding="utf-8")
    with pytest.raises(RuntimeError) as excinfo:
        clear_profile("accfile", root)
    message = str(excinfo.value)
    assert CHINESE_RE.search(message)
    assert "accfile" in message
    assert target.is_file() and target.read_text(encoding="utf-8") == "i am a file, not a profile dir"


def test_clear_profile_handles_readonly_files_inside_profile(tmp_path):
    root = _make_profiles_root(tmp_path)
    acc = root / "profiles" / "acc_ro"
    (acc / "Default").mkdir(parents=True)
    readonly = acc / "Default" / "Preferences"
    readonly.write_text("{}", encoding="utf-8")
    os.chmod(readonly, 0o444)
    try:
        assert clear_profile("acc_ro", root) is True
        assert not acc.exists()
    finally:
        try:
            if acc.exists():
                os.chmod(readonly, 0o700)
        except OSError:
            pass


def test_clear_profile_reports_removal_failure_as_chinese_runtime_error(tmp_path, monkeypatch):
    root = _make_profiles_root(tmp_path)
    acc = root / "profiles" / "acc_busy"
    acc.mkdir()
    (acc / "Cookies").write_text("locked", encoding="utf-8")

    def always_fail(path, **kwargs):
        raise PermissionError("模拟文件被 Chrome 占用")

    monkeypatch.setattr(profiles, "_rmtree_with_chmod", always_fail)
    sleeps: list[float] = []
    monkeypatch.setattr(profiles.time, "sleep", lambda s: sleeps.append(s))
    with pytest.raises(RuntimeError) as excinfo:
        clear_profile("acc_busy", root)
    message = str(excinfo.value)
    assert CHINESE_RE.search(message)
    assert "acc_busy" in message
    assert "Chrome" in message
    assert "模拟文件被 Chrome 占用" in message
    # 重试过（3 次尝试之间睡 2 次），目录与文件保持原样。
    assert len(sleeps) == 2
    assert acc.is_dir() and (acc / "Cookies").read_text(encoding="utf-8") == "locked"


# --------------------------------------------------------------------------- #
# profile_busy
# --------------------------------------------------------------------------- #
def test_profile_busy_false_when_profile_or_directory_missing(tmp_path):
    assert profile_busy("acc1", tmp_path) is False
    _make_profiles_root(tmp_path)
    assert profile_busy("acc1", tmp_path) is False
    assert profile_busy("", tmp_path) is False
    assert profile_busy("../evil", tmp_path) is False
    assert profile_busy(None, tmp_path) is False  # type: ignore[arg-type]


def test_profile_busy_false_for_plain_directory_without_locks(tmp_path):
    root = _make_profiles_root(tmp_path)
    acc = root / "profiles" / "acc_idle"
    (acc / "Default").mkdir(parents=True)
    (acc / "Default" / "Preferences").write_text("{}", encoding="utf-8")
    assert profile_busy("acc_idle", root) is False


def test_profile_busy_true_when_singleton_lock_marker_exists(tmp_path):
    root = _make_profiles_root(tmp_path)
    acc = root / "profiles" / "acc_locked"
    acc.mkdir(parents=True)
    (acc / "SingletonLock").write_text("", encoding="utf-8")
    assert profile_busy("acc_locked", root) is True
    # 其他配置不受影响。
    (root / "profiles" / "acc_other").mkdir()
    assert profile_busy("acc_other", root) is False


def test_profile_busy_stale_unlocked_lockfile_is_not_busy(tmp_path):
    """残留但未被占用的 lockfile（异常退出）不应把配置误判为占用。"""
    root = _make_profiles_root(tmp_path)
    acc = root / "profiles" / "acc_stale"
    acc.mkdir(parents=True)
    (acc / "lockfile").write_text("", encoding="utf-8")
    # 临时目录路径不可能出现在真实 Chrome 命令行里。
    assert profile_busy("acc_stale", root) is False
    # 检查过程只读，不修改/删除残留文件。
    assert (acc / "lockfile").exists()


def test_profile_busy_never_creates_profile_directory(tmp_path):
    root = _make_profiles_root(tmp_path)
    assert profile_busy("ghost", root) is False
    assert not (root / "profiles" / "ghost").exists()


@pytest.mark.parametrize(
    ("cmdline", "target", "expected"),
    [
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\acc1 --remote-debugging-port=9222",
            "E:\\proj\\profiles\\acc1",
            True,
        ),
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\acc1",
            "e:/proj/profiles/acc1/",
            True,
        ),
        (
            '"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --user-data-dir="e:\\proj\\profiles\\acc1" --new-window',
            "E:\\proj\\profiles\\acc1",
            True,
        ),
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\acc1 --flag",
            "E:\\proj\\profiles\\ACC1",
            True,
        ),
        (
            "chrome.exe --user-data-dir=e:\\proj\\profiles\\acc1\r\nchrome.exe --type=renderer\r\n",
            "E:\\proj\\profiles\\acc1",
            True,
        ),
        # 前缀相同的另一个配置不能误判。
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\browser_single2",
            "E:\\proj\\profiles\\browser_single",
            False,
        ),
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\acc12",
            "E:\\proj\\profiles\\acc1",
            False,
        ),
        (
            "chrome.exe --user-data-dir=E:\\proj\\profiles\\acc1_backup",
            "E:\\proj\\profiles\\acc1",
            False,
        ),
        (
            "chrome.exe --user-data-dir=E:\\other\\profiles\\acc1",
            "E:\\proj\\profiles\\acc1",
            False,
        ),
        ("chrome.exe --user-data-dir=", "E:\\proj\\profiles\\acc1", False),
        ("chrome.exe --remote-debugging-port=9222", "E:\\proj\\profiles\\acc1", False),
        ("msedge.exe --user-data-dir=E:\\proj\\profiles\\acc1", "E:\\proj\\profiles\\acc1", True),
        ("", "E:\\proj\\profiles\\acc1", False),
    ],
)
def test_cmdline_uses_profile_matching(cmdline, target, expected):
    assert _cmdline_uses_profile(cmdline, target) is expected


def test_cmdline_uses_profile_ignores_non_string_blob():
    assert _cmdline_uses_profile(None, "E:\\proj\\profiles\\acc1") is False  # type: ignore[arg-type]
    assert _cmdline_uses_profile("", "E:\\proj\\profiles\\acc1") is False
    assert _cmdline_uses_profile("chrome.exe --user-data-dir=x", "") is False


# --------------------------------------------------------------------------- #
# GUI 单实例锁
# --------------------------------------------------------------------------- #
def test_gui_lock_is_mutually_exclusive_and_releasable():
    port = _free_port()
    first = acquire_gui_lock(port)
    assert first is not None
    assert isinstance(first, socket.socket)
    try:
        # 第二个实例（同进程再次绑定同一端口）必须失败。
        second = acquire_gui_lock(port)
        assert second is None
        assert acquire_gui_lock(port) is None
    finally:
        release_gui_lock(first)
    # 释放后可以重新获取，且再次互斥。
    third = acquire_gui_lock(port)
    assert third is not None
    try:
        assert acquire_gui_lock(port) is None
    finally:
        release_gui_lock(third)
    # 释放后端口完全空闲。
    fourth = acquire_gui_lock(port)
    assert fourth is not None
    release_gui_lock(fourth)


def test_gui_lock_different_ports_do_not_conflict():
    port1, port2 = _free_port(), _free_port()
    while port2 == port1:
        port2 = _free_port()
    s1 = acquire_gui_lock(port1)
    s2 = acquire_gui_lock(port2)
    try:
        assert s1 is not None and s2 is not None
    finally:
        release_gui_lock(s1)
        release_gui_lock(s2)


def test_gui_lock_held_by_external_socket_returns_none():
    """端口已被别的进程/对象占用时，acquire_gui_lock 返回 None 而不是抛异常。"""
    port = _free_port()
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    blocker.bind(("127.0.0.1", port))
    blocker.listen(1)
    try:
        assert acquire_gui_lock(port) is None
    finally:
        blocker.close()
    ok = acquire_gui_lock(port)
    assert ok is not None
    release_gui_lock(ok)


def test_release_gui_lock_accepts_none_and_is_idempotent():
    release_gui_lock(None)
    port = _free_port()
    sock = acquire_gui_lock(port)
    assert sock is not None
    release_gui_lock(sock)
    release_gui_lock(sock)  # 重复释放不抛异常
    # 再次获取仍正常，说明重复 close 没留下坏状态。
    again = acquire_gui_lock(port)
    assert again is not None
    release_gui_lock(again)


@pytest.mark.parametrize("bad_port", [-1, 70000, 1.5, "abc", None])
def test_acquire_gui_lock_invalid_port_returns_none(bad_port):
    assert acquire_gui_lock(bad_port) is None  # type: ignore[arg-type]
