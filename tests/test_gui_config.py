"""gomoku_bot.gui_config 单元测试：默认值、校验、容错读取与原子写入。"""

from __future__ import annotations

import copy
import json
import logging
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gomoku_bot import gui_config
from gomoku_bot.gui_config import (
    DELAY_DISTRIBUTIONS,
    DEFAULT_CONFIG,
    DEFAULT_CONFIG_PATH,
    ROOT,
    SINGLE_DIFFICULTIES,
    SINGLE_SIDES,
    load_config,
    save_config,
    validate_config,
)

EXPECTED_DEFAULT = {
    "mode": "浏览器·公开匹配（游客）",
    "name": "MyBot",
    "opponent_name": "Dummy",
    "time_ms": 1500,
    "threads": 2,
    "strength": 100,
    "delay_min": 0.8,
    "delay_max": 2.5,
    "delay_seed": 42,
    "max_moves": 100,
    "cf_wait": 45,
    "invite": "",
    "single_difficulty": "extreme",
    "single_side": "black",
    "games": 1,
    "auto_rematch": True,
    "stop_on_loss": False,
    "profile": "browser_single",
    "hint_only": False,
    "delay_dist": "uniform",
    "long_think_prob": 0.0,
    "long_think_extra": 0.0,
    "delay_schedule": "",
    "always_on_top": False,
    "sound_on": False,
}
KNOWN_KEYS = list(EXPECTED_DEFAULT)
CHINESE_RE = re.compile(r"[\u4e00-\u9fff]")


def _write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# 默认值与返回结构
# --------------------------------------------------------------------------- #
def test_default_config_exact_values_and_key_order():
    assert DEFAULT_CONFIG == EXPECTED_DEFAULT
    assert list(DEFAULT_CONFIG) == KNOWN_KEYS
    assert isinstance(DEFAULT_CONFIG["time_ms"], int)
    assert isinstance(DEFAULT_CONFIG["threads"], int)
    assert isinstance(DEFAULT_CONFIG["strength"], int)
    assert isinstance(DEFAULT_CONFIG["max_moves"], int)
    assert isinstance(DEFAULT_CONFIG["delay_min"], float)
    assert isinstance(DEFAULT_CONFIG["delay_max"], float)
    assert isinstance(DEFAULT_CONFIG["delay_seed"], int)
    assert isinstance(DEFAULT_CONFIG["cf_wait"], int)
    assert isinstance(DEFAULT_CONFIG["single_difficulty"], str)
    assert isinstance(DEFAULT_CONFIG["single_side"], str)
    assert isinstance(DEFAULT_CONFIG["games"], int) and not isinstance(DEFAULT_CONFIG["games"], bool)
    assert isinstance(DEFAULT_CONFIG["auto_rematch"], bool)
    assert isinstance(DEFAULT_CONFIG["stop_on_loss"], bool)
    assert isinstance(DEFAULT_CONFIG["profile"], str)
    assert isinstance(DEFAULT_CONFIG["hint_only"], bool)
    assert isinstance(DEFAULT_CONFIG["delay_dist"], str)
    assert isinstance(DEFAULT_CONFIG["long_think_prob"], float)
    assert isinstance(DEFAULT_CONFIG["long_think_extra"], float)
    assert isinstance(DEFAULT_CONFIG["delay_schedule"], str)
    assert isinstance(DEFAULT_CONFIG["always_on_top"], bool)
    assert isinstance(DEFAULT_CONFIG["sound_on"], bool)
    assert len(DEFAULT_CONFIG) == 25


def test_root_and_default_path_point_to_project_root():
    assert ROOT == Path(__file__).resolve().parents[1]
    assert DEFAULT_CONFIG_PATH == ROOT / "gui_config.json"


def test_validate_empty_fills_all_known_keys_with_defaults():
    result = validate_config({})
    assert result == EXPECTED_DEFAULT
    assert list(result) == KNOWN_KEYS
    assert len(result) == 25
    assert result is not DEFAULT_CONFIG
    assert isinstance(result["cf_wait"], float)
    assert result["cf_wait"] == 45.0
    assert result["delay_seed"] == 42
    assert result["single_difficulty"] == "extreme"
    assert result["single_side"] == "black"
    assert result["games"] == 1
    assert result["auto_rematch"] is True
    assert result["stop_on_loss"] is False
    assert result["profile"] == "browser_single"
    assert result["hint_only"] is False
    assert result["delay_dist"] == "uniform"
    assert result["long_think_prob"] == 0.0 and type(result["long_think_prob"]) is float
    assert result["long_think_extra"] == 0.0 and type(result["long_think_extra"]) is float
    assert result["delay_schedule"] == ""
    assert result["always_on_top"] is False
    assert result["sound_on"] is False


def test_validate_returns_independent_dict_and_does_not_mutate_input():
    raw = {
        "name": "  Alice  ",
        "time_ms": "300",
        "unknown": {"nested": [1, 2, 3]},
    }
    snapshot = copy.deepcopy(raw)
    result = validate_config(raw)
    assert raw == snapshot  # 输入不被修改
    result["name"] = "Changed"
    result["delay_seed"] = None
    assert DEFAULT_CONFIG["name"] == "MyBot"
    assert DEFAULT_CONFIG["delay_seed"] == 42
    assert validate_config({}) == EXPECTED_DEFAULT


def test_validate_ignores_unknown_keys():
    raw = {
        **DEFAULT_CONFIG,
        "unknown_key": "ignored",
        "another": {"deep": True},
        "cookie": "should-not-be-persisted",
    }
    result = validate_config(raw)
    assert set(result) == set(KNOWN_KEYS)
    assert "unknown_key" not in result
    assert "another" not in result
    assert result == EXPECTED_DEFAULT


# --------------------------------------------------------------------------- #
# 类型转换与边界
# --------------------------------------------------------------------------- #
def test_validate_converts_numeric_strings_and_floats():
    raw = {
        "mode": " 无浏览器·自测（私人房） ",
        "name": "  夜煞  ",
        "opponent_name": "  Dummy2  ",
        "time_ms": "300",
        "threads": "4",
        "strength": "88",
        "delay_min": "0.5",
        "delay_max": "2",
        "delay_seed": " 7 ",
        "max_moves": "12",
        "cf_wait": "30.5",
        "invite": "  https://gomoku.com/room/abc  ",
    }
    result = validate_config(raw)
    assert result["mode"] == "无浏览器·自测（私人房）"
    assert result["name"] == "夜煞"
    assert result["opponent_name"] == "Dummy2"
    assert result["time_ms"] == 300 and type(result["time_ms"]) is int
    assert result["threads"] == 4 and type(result["threads"]) is int
    assert result["strength"] == 88 and type(result["strength"]) is int
    assert result["delay_min"] == 0.5 and type(result["delay_min"]) is float
    assert result["delay_max"] == 2.0 and type(result["delay_max"]) is float
    assert result["delay_seed"] == 7 and type(result["delay_seed"]) is int
    assert result["max_moves"] == 12 and type(result["max_moves"]) is int
    assert result["cf_wait"] == 30.5 and type(result["cf_wait"]) is float
    assert result["invite"] == "https://gomoku.com/room/abc"


def test_validate_accepts_integral_floats_and_exponent_strings():
    result = validate_config(
        {
            "time_ms": 1500.0,
            "threads": "2.0",
            "strength": 1e2,
            "delay_min": 1,
            "delay_max": 2,
            "delay_seed": 42.0,
            "max_moves": "1e2",
            "cf_wait": 45,
        }
    )
    assert result["time_ms"] == 1500 and type(result["time_ms"]) is int
    assert result["threads"] == 2 and type(result["threads"]) is int
    assert result["strength"] == 100 and type(result["strength"]) is int
    assert result["delay_min"] == 1.0 and type(result["delay_min"]) is float
    assert result["delay_max"] == 2.0 and type(result["delay_max"]) is float
    assert result["delay_seed"] == 42 and type(result["delay_seed"]) is int
    assert result["max_moves"] == 100 and type(result["max_moves"]) is int
    assert result["cf_wait"] == 45.0 and type(result["cf_wait"]) is float


def test_validate_boundary_values_are_accepted():
    result = validate_config(
        {
            "time_ms": 50,
            "threads": 1,
            "strength": 0,
            "delay_min": 0,
            "delay_max": 0,
            "delay_seed": 0,
            "max_moves": 1,
            "cf_wait": 0,
        }
    )
    assert result["time_ms"] == 50
    assert result["threads"] == 1
    assert result["strength"] == 0
    assert result["delay_min"] == 0.0
    assert result["delay_max"] == 0.0
    assert result["delay_seed"] == 0
    assert result["max_moves"] == 1
    assert result["cf_wait"] == 0.0

    result = validate_config(
        {
            "strength": 100,
            "delay_min": 2.5,
            "delay_max": 2.5,
            "delay_seed": -7,
            "cf_wait": 0.25,
        }
    )
    assert result["strength"] == 100
    assert result["delay_min"] == result["delay_max"] == 2.5
    assert result["delay_seed"] == -7
    assert result["cf_wait"] == 0.25


# --------------------------------------------------------------------------- #
# 单人模式：难度与先后手
# --------------------------------------------------------------------------- #
def test_single_mode_defaults_and_allowed_constants():
    assert DEFAULT_CONFIG["single_difficulty"] == "extreme"
    assert DEFAULT_CONFIG["single_side"] == "black"
    assert tuple(SINGLE_DIFFICULTIES) == ("easy", "medium", "hard", "extreme")
    assert tuple(SINGLE_SIDES) == ("black", "white")
    defaults = validate_config({})
    assert defaults["single_difficulty"] == "extreme"
    assert defaults["single_side"] == "black"


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard", "extreme"])
def test_single_difficulty_accepts_all_allowed_values(difficulty):
    assert validate_config({"single_difficulty": difficulty})["single_difficulty"] == difficulty


@pytest.mark.parametrize("side", ["black", "white"])
def test_single_side_accepts_all_allowed_values(side):
    assert validate_config({"single_side": side})["single_side"] == side


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("easy", "easy"),
        ("  medium  ", "medium"),
        ("HARD", "hard"),
        ("\tExTrEmE\n", "extreme"),
    ],
)
def test_single_difficulty_normalizes_whitespace_and_case(raw, expected):
    result = validate_config({"single_difficulty": raw})
    assert result["single_difficulty"] == expected
    assert type(result["single_difficulty"]) is str


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("black", "black"),
        ("  white  ", "white"),
        ("BLACK", "black"),
        ("\tWhItE\n", "white"),
    ],
)
def test_single_side_normalizes_whitespace_and_case(raw, expected):
    result = validate_config({"single_side": raw})
    assert result["single_side"] == expected
    assert type(result["single_side"]) is str


def test_single_fields_do_not_affect_other_fields():
    result = validate_config(
        {
            "name": "SingleTester",
            "time_ms": "250",
            "threads": "3",
            "single_difficulty": " MEDIUM ",
            "single_side": " WHITE ",
        }
    )
    assert result["name"] == "SingleTester"
    assert result["time_ms"] == 250
    assert result["threads"] == 3
    assert result["single_difficulty"] == "medium"
    assert result["single_side"] == "white"
    assert result["delay_min"] == 0.8
    assert result["delay_max"] == 2.5


# --------------------------------------------------------------------------- #
# delay_seed 特殊规则
# --------------------------------------------------------------------------- #
def test_delay_seed_none_and_numeric_strings():
    assert validate_config({"delay_seed": None})["delay_seed"] is None
    assert validate_config({"delay_seed": "42"})["delay_seed"] == 42
    assert validate_config({"delay_seed": " -7 "})["delay_seed"] == -7
    assert validate_config({"delay_seed": 0})["delay_seed"] == 0
    assert validate_config({"delay_seed": "0"})["delay_seed"] == 0
    assert validate_config({"delay_seed": 42.0})["delay_seed"] == 42
    # GUI 输入框留空时等价于不固定随机种子。
    assert validate_config({"delay_seed": ""})["delay_seed"] is None
    assert validate_config({"delay_seed": "   "})["delay_seed"] is None
    # 未提供该键时保持默认种子 42。
    assert validate_config({})["delay_seed"] == 42


@pytest.mark.parametrize(
    "bad_seed",
    ["abc", "12.5", "None", "null", True, False, [], {}, 3.5, float("nan"), float("inf")],
    ids=[
        "letters",
        "fraction-string",
        "none-text",
        "null-text",
        "true",
        "false",
        "list",
        "dict",
        "fraction-float",
        "nan",
        "inf",
    ],
)
def test_delay_seed_invalid_values_raise(bad_seed):
    with pytest.raises(ValueError) as excinfo:
        validate_config({"delay_seed": bad_seed})
    assert CHINESE_RE.search(str(excinfo.value))
    assert "delay_seed" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# 非法值：逐项必须抛 ValueError（中文消息）
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "patch",
    [
        {"time_ms": 10},
        {"time_ms": 49},
        {"time_ms": "10"},
        {"time_ms": 1500.5},
        {"time_ms": "abc"},
        {"time_ms": ""},
        {"time_ms": None},
        {"time_ms": True},
        {"time_ms": float("nan")},
        {"time_ms": float("inf")},
        {"threads": 0},
        {"threads": -1},
        {"threads": "0"},
        {"threads": 1.5},
        {"threads": "many"},
        {"threads": None},
        {"threads": False},
        {"strength": 101},
        {"strength": -1},
        {"strength": "101"},
        {"strength": 99.5},
        {"strength": None},
        {"strength": True},
        {"max_moves": 0},
        {"max_moves": -5},
        {"max_moves": "0"},
        {"max_moves": 2.2},
        {"max_moves": None},
        {"max_moves": True},
        {"cf_wait": -1},
        {"cf_wait": "-0.1"},
        {"cf_wait": -0.01},
        {"cf_wait": "abc"},
        {"cf_wait": ""},
        {"cf_wait": None},
        {"cf_wait": True},
        {"cf_wait": float("nan")},
        {"cf_wait": "inf"},
        {"delay_min": -0.1},
        {"delay_min": "-1"},
        {"delay_min": "abc"},
        {"delay_min": None},
        {"delay_min": True},
        {"delay_max": -0.1},
        {"delay_max": "-1"},
        {"delay_max": "abc"},
        {"delay_max": None},
        {"delay_max": True},
        {"delay_min": 3.0, "delay_max": 2.0},
        {"delay_min": "2.5", "delay_max": "2.4"},
        {"delay_min": 0.9, "delay_max": 0.8},
        {"name": ""},
        {"name": "   "},
        {"name": "\t\n"},
        {"name": None},
        {"name": 123},
        {"name": ["Bot"]},
        {"mode": ""},
        {"mode": "   "},
        {"mode": None},
        {"mode": 123},
        {"opponent_name": None},
        {"opponent_name": 123},
        {"invite": None},
        {"invite": 123},
        {"invite": ["https://gomoku.com"]},
        {"single_difficulty": ""},
        {"single_difficulty": "   "},
        {"single_difficulty": "expert"},
        {"single_difficulty": "nightmare"},
        {"single_difficulty": "very-hard"},
        {"single_difficulty": "Easy!"},
        {"single_difficulty": "简单"},
        {"single_difficulty": None},
        {"single_difficulty": 1},
        {"single_difficulty": True},
        {"single_difficulty": ["easy"]},
        {"single_side": ""},
        {"single_side": "   "},
        {"single_side": "red"},
        {"single_side": "blue"},
        {"single_side": "blackstone"},
        {"single_side": "black!"},
        {"single_side": "黑"},
        {"single_side": None},
        {"single_side": 0},
        {"single_side": True},
        {"single_side": ["black"]},
        {"games": 0},
        {"games": -1},
        {"games": "0"},
        {"games": 1.5},
        {"games": "abc"},
        {"games": ""},
        {"games": None},
        {"games": True},
        {"games": False},
        {"games": float("nan")},
        {"games": float("inf")},
        {"auto_rematch": 2},
        {"auto_rematch": -1},
        {"auto_rematch": 0.5},
        {"auto_rematch": 1.0},
        {"auto_rematch": "maybe"},
        {"auto_rematch": ""},
        {"auto_rematch": "   "},
        {"auto_rematch": "2"},
        {"auto_rematch": None},
        {"auto_rematch": ["true"]},
        {"stop_on_loss": 2},
        {"stop_on_loss": -1},
        {"stop_on_loss": 0.0},
        {"stop_on_loss": "maybe"},
        {"stop_on_loss": ""},
        {"stop_on_loss": None},
        {"stop_on_loss": {"true": 1}},
        {"profile": ""},
        {"profile": "   "},
        {"profile": "\t\n"},
        {"profile": None},
        {"profile": 123},
        {"profile": True},
        {"profile": ["acc"]},
        {"profile": "a b"},
        {"profile": "acc 1"},
        {"profile": "a/b"},
        {"profile": "a\\b"},
        {"profile": ".."},
        {"profile": "../evil"},
        {"profile": "a..b"},
        {"profile": "账号"},
        {"profile": "acc.1"},
        {"profile": "acc@1"},
        {"profile": "a" * 41},
        {"profile": "CON"},
        {"profile": "nul"},
        {"profile": "com1"},
        {"profile": "a\n1"},
        {"profile": "acc/../browser_single"},
        {"hint_only": 2},
        {"hint_only": "maybe"},
        {"hint_only": None},
        {"always_on_top": 2},
        {"always_on_top": "on-ish"},
        {"always_on_top": []},
        {"sound_on": 2},
        {"sound_on": "loud"},
        {"sound_on": {}},
        {"delay_dist": ""},
        {"delay_dist": "   "},
        {"delay_dist": "gaussian"},
        {"delay_dist": "Uniform!"},
        {"delay_dist": "均匀"},
        {"delay_dist": None},
        {"delay_dist": 0},
        {"delay_dist": True},
        {"delay_dist": ["uniform"]},
        {"long_think_prob": -0.01},
        {"long_think_prob": -1},
        {"long_think_prob": 1.01},
        {"long_think_prob": 2},
        {"long_think_prob": "1.5"},
        {"long_think_prob": "abc"},
        {"long_think_prob": ""},
        {"long_think_prob": None},
        {"long_think_prob": True},
        {"long_think_prob": float("nan")},
        {"long_think_prob": float("inf")},
        {"long_think_prob": ["0.5"]},
        {"long_think_extra": -0.1},
        {"long_think_extra": -5},
        {"long_think_extra": "-0.01"},
        {"long_think_extra": "abc"},
        {"long_think_extra": ""},
        {"long_think_extra": None},
        {"long_think_extra": True},
        {"long_think_extra": float("nan")},
        {"long_think_extra": float("inf")},
        {"long_think_extra": {"s": 1}},
        {"delay_schedule": 123},
        {"delay_schedule": None},
        {"delay_schedule": True},
        {"delay_schedule": ["1", "2"]},
        {"delay_schedule": "abc"},
        {"delay_schedule": "1,abc"},
        {"delay_schedule": "1,,2"},
        {"delay_schedule": ",1"},
        {"delay_schedule": "1,"},
        {"delay_schedule": "1, 2,"},
        {"delay_schedule": "-1"},
        {"delay_schedule": "1,-2"},
        {"delay_schedule": "1;-2"},
        {"delay_schedule": "1 2"},
        {"delay_schedule": "nan"},
        {"delay_schedule": "inf"},
        {"delay_schedule": "1, nan"},
        {"delay_schedule": "1, inf"},
    ],
)
def test_invalid_values_raise_value_error_with_chinese_message(patch):
    with pytest.raises(ValueError) as excinfo:
        validate_config(patch)
    message = str(excinfo.value)
    assert CHINESE_RE.search(message), f"错误消息应包含中文：{message!r}"
    # 每条错误消息都应指出涉及的字段名，便于 GUI 展示定位。
    for key in patch:
        assert key in message, f"错误消息应包含字段名 {key}：{message!r}"


def test_delay_min_greater_than_delay_max_error_explains_constraint():
    with pytest.raises(ValueError) as excinfo:
        validate_config({"delay_min": 3.0, "delay_max": 2.0})
    message = str(excinfo.value)
    assert "延迟" in message
    assert "delay_min" in message and "delay_max" in message
    assert "0 <= delay_min <= delay_max" in message


@pytest.mark.parametrize("bad_cfg", [None, [], ["name"], "not-a-dict", 42, True])
def test_validate_non_mapping_raises_chinese_value_error(bad_cfg):
    with pytest.raises(ValueError) as excinfo:
        validate_config(bad_cfg)
    assert "配置必须是字典" in str(excinfo.value)


# --------------------------------------------------------------------------- #
# 保存 / 读取 roundtrip
# --------------------------------------------------------------------------- #
def test_save_and_load_roundtrip_utf8_json(tmp_path):
    path = tmp_path / "gui_config.json"
    cfg = {
        "mode": "无浏览器·自测（私人房）",
        "name": "夜煞测试员",
        "opponent_name": "对手甲",
        "time_ms": "321",
        "threads": "3",
        "strength": "77",
        "delay_min": "0.25",
        "delay_max": "1.75",
        "delay_seed": None,
        "max_moves": "55",
        "cf_wait": "12.5",
        "invite": "https://gomoku.com/room/abc?x=1",
        "single_difficulty": "  HARD  ",
        "single_side": " WHITE ",
        "unknown_key": "应被忽略",
    }
    returned = save_config(cfg, path)
    assert isinstance(returned, Path)
    assert returned == path
    assert path.exists()
    assert list(tmp_path.iterdir()) == [path]  # 无残留临时文件

    text = path.read_text(encoding="utf-8")
    assert "夜煞测试员" in text
    assert "\\u591c" not in text  # ensure_ascii=False
    assert '\n  "mode": "无浏览器·自测（私人房）"' in text  # indent=2
    assert "unknown_key" not in text

    on_disk = json.loads(text)
    assert list(on_disk) == KNOWN_KEYS
    assert on_disk["delay_seed"] is None
    assert on_disk["cf_wait"] == 12.5
    assert on_disk["single_difficulty"] == "hard"
    assert on_disk["single_side"] == "white"

    loaded = load_config(path)
    assert loaded == on_disk
    assert list(loaded) == KNOWN_KEYS
    assert loaded["name"] == "夜煞测试员"
    assert loaded["opponent_name"] == "对手甲"
    assert loaded["mode"] == "无浏览器·自测（私人房）"
    assert loaded["time_ms"] == 321 and type(loaded["time_ms"]) is int
    assert loaded["threads"] == 3 and type(loaded["threads"]) is int
    assert loaded["strength"] == 77 and type(loaded["strength"]) is int
    assert loaded["delay_min"] == 0.25 and type(loaded["delay_min"]) is float
    assert loaded["delay_max"] == 1.75 and type(loaded["delay_max"]) is float
    assert loaded["delay_seed"] is None
    assert loaded["max_moves"] == 55 and type(loaded["max_moves"]) is int
    assert loaded["cf_wait"] == 12.5 and type(loaded["cf_wait"]) is float
    assert loaded["invite"] == "https://gomoku.com/room/abc?x=1"
    assert loaded["single_difficulty"] == "hard"
    assert loaded["single_side"] == "white"
    assert "unknown_key" not in loaded

    # 再次保存整数 seed、新的单人设置并覆盖原文件，验证覆盖写与 roundtrip。
    loaded["delay_seed"] = "12345"
    loaded["single_difficulty"] = " EASY "
    loaded["single_side"] = " BLACK "
    save_config(loaded, path)
    again = load_config(path)
    assert again["delay_seed"] == 12345
    assert type(again["delay_seed"]) is int
    assert again["single_difficulty"] == "easy"
    assert again["single_side"] == "black"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard", "extreme"])
@pytest.mark.parametrize("side", ["black", "white"])
def test_single_fields_roundtrip_all_allowed_values(tmp_path, difficulty, side):
    path = tmp_path / f"single_{difficulty}_{side}.json"
    saved = save_config(
        {"name": "SingleRT", "single_difficulty": difficulty, "single_side": side},
        path,
    )
    assert saved == path
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["single_difficulty"] == difficulty
    assert on_disk["single_side"] == side
    loaded = load_config(path)
    assert loaded["single_difficulty"] == difficulty
    assert loaded["single_side"] == side
    assert loaded["name"] == "SingleRT"


def test_save_defaults_when_given_empty_partial_config(tmp_path):
    path = tmp_path / "defaults.json"
    returned = save_config({}, path)
    assert returned == path
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == EXPECTED_DEFAULT
    assert list(on_disk) == KNOWN_KEYS
    assert load_config(path) == EXPECTED_DEFAULT


def test_save_creates_missing_parent_directories(tmp_path):
    path = tmp_path / "nested" / "deeper" / "gui_config.json"
    assert not path.parent.exists()
    returned = save_config({"name": "Nested"}, path)
    assert returned == path
    assert path.is_file()
    assert load_config(path)["name"] == "Nested"


def test_save_rejects_invalid_config_without_touching_existing_file(tmp_path):
    path = tmp_path / "gui_config.json"
    save_config({"name": "Old", "time_ms": 300}, path)
    before = path.read_bytes()

    for bad in (
        {"name": "Bad", "time_ms": 10},
        {"delay_min": 3.0, "delay_max": 2.0},
        {"strength": 101},
        {"threads": 0},
        {"max_moves": 0},
        {"cf_wait": -1},
        {"name": "   "},
        {"single_difficulty": "expert"},
        {"single_difficulty": ""},
        {"single_side": "red"},
        {"single_side": None},
        {"games": 0},
        {"games": "many"},
        {"auto_rematch": "maybe"},
        {"stop_on_loss": 2},
        {"profile": "../evil"},
        {"profile": ""},
        {"hint_only": "maybe"},
        {"always_on_top": 2},
        {"sound_on": "loud"},
        {"delay_dist": "gaussian"},
        {"long_think_prob": 1.5},
        {"long_think_prob": "abc"},
        {"long_think_extra": -1},
        {"delay_schedule": "1,,2"},
        {"delay_schedule": "1,-2"},
        {"delay_schedule": "abc"},
    ):
        with pytest.raises(ValueError):
            save_config(bad, path)
        assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]

    # 校验先于创建目录：非法配置不会留下新目录。
    new_path = tmp_path / "should_not_exist" / "cfg.json"
    with pytest.raises(ValueError):
        save_config({"time_ms": 10}, new_path)
    assert not new_path.parent.exists()


def test_save_failure_during_replace_preserves_old_file_and_cleans_temp(tmp_path, monkeypatch):
    path = tmp_path / "gui_config.json"
    save_config({"name": "Before", "threads": 2}, path)
    before = path.read_bytes()

    def boom(src, dst):
        raise OSError("模拟 os.replace 失败")

    monkeypatch.setattr(gui_config.os, "replace", boom)
    with pytest.raises(OSError, match="模拟 os.replace 失败"):
        save_config({"name": "After", "threads": 4}, path)

    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]  # 临时文件已清理


def test_save_failure_on_new_file_leaves_no_target_or_temp(tmp_path, monkeypatch):
    path = tmp_path / "gui_config.json"

    def boom(src, dst):
        raise OSError("模拟替换失败")

    monkeypatch.setattr(gui_config.os, "replace", boom)
    with pytest.raises(OSError):
        save_config(DEFAULT_CONFIG, path)
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []


def test_default_path_is_used_when_path_omitted(tmp_path, monkeypatch):
    default_path = tmp_path / "gui_config.json"
    monkeypatch.setattr(gui_config, "DEFAULT_CONFIG_PATH", default_path)

    assert load_config() == EXPECTED_DEFAULT  # 默认路径不存在 → 默认副本
    assert not default_path.exists()

    returned = save_config({"name": "DefaultPath", "threads": 3})
    assert returned == default_path
    assert default_path.exists()
    loaded = load_config()
    assert loaded["name"] == "DefaultPath"
    assert loaded["threads"] == 3
    assert loaded == validate_config({"name": "DefaultPath", "threads": 3})


# --------------------------------------------------------------------------- #
# load_config 容错：缺失 / 损坏 / 非 dict
# --------------------------------------------------------------------------- #
def test_load_missing_file_returns_independent_default_copy(tmp_path):
    path = tmp_path / "does_not_exist.json"
    cfg = load_config(path)
    assert cfg == EXPECTED_DEFAULT
    assert cfg == DEFAULT_CONFIG
    assert cfg is not DEFAULT_CONFIG
    assert list(cfg) == KNOWN_KEYS
    assert not path.exists()

    cfg["name"] = "Mutated"
    cfg["time_ms"] = 1
    assert load_config(path) == DEFAULT_CONFIG  # 再次读取仍是干净默认值
    assert DEFAULT_CONFIG["name"] == "MyBot"


@pytest.mark.parametrize(
    "content",
    [
        "{not valid json",
        "{",
        "",
        "   \n\t",
        '{"name": "unterminated}',
        '{"name": "Alice",}',
        "[1, 2, 3]",
        "[]",
        '"just a string"',
        "null",
        "42",
        "true",
        "false",
    ],
    ids=[
        "broken",
        "open-brace",
        "empty",
        "whitespace",
        "unterminated-string",
        "trailing-comma",
        "list",
        "empty-list",
        "string",
        "null",
        "number",
        "true",
        "false",
    ],
)
def test_load_corrupt_or_non_dict_json_falls_back_to_defaults(tmp_path, caplog, content):
    path = tmp_path / "gui_config.json"
    path.write_text(content, encoding="utf-8")
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg == EXPECTED_DEFAULT
    assert cfg == DEFAULT_CONFIG
    assert cfg is not DEFAULT_CONFIG
    assert "使用默认配置" in caplog.text


def test_load_invalid_utf8_bytes_falls_back_to_defaults(tmp_path, caplog):
    path = tmp_path / "gui_config.json"
    path.write_bytes(b"\xff\xfe\x80\x00not-utf8")
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg == EXPECTED_DEFAULT
    assert cfg is not DEFAULT_CONFIG
    assert "读取配置文件" in caplog.text


def test_load_directory_path_falls_back_to_defaults(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(tmp_path)
    assert cfg == EXPECTED_DEFAULT
    assert "读取配置文件" in caplog.text


def test_load_accepts_utf8_bom(tmp_path):
    path = tmp_path / "gui_config.json"
    path.write_bytes(
        b"\xef\xbb\xbf" + json.dumps({"name": "带BOM", "threads": 5}, ensure_ascii=False).encode("utf-8")
    )
    cfg = load_config(path)
    assert cfg["name"] == "带BOM"
    assert cfg["threads"] == 5


# --------------------------------------------------------------------------- #
# load_config 合并与逐字段容错
# --------------------------------------------------------------------------- #
def test_load_partial_config_merges_defaults_and_ignores_unknown(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"name": "Alice", "time_ms": "300", "delay_seed": "7", "unknown": 123},
    )
    cfg = load_config(path)
    assert cfg["name"] == "Alice"
    assert cfg["time_ms"] == 300 and type(cfg["time_ms"]) is int
    assert cfg["delay_seed"] == 7
    assert cfg["mode"] == DEFAULT_CONFIG["mode"]
    assert cfg["opponent_name"] == "Dummy"
    assert cfg["threads"] == 2
    assert cfg["strength"] == 100
    assert cfg["delay_min"] == 0.8
    assert cfg["delay_max"] == 2.5
    assert cfg["max_moves"] == 100
    assert cfg["cf_wait"] == 45.0
    assert cfg["invite"] == ""
    assert cfg["single_difficulty"] == "extreme"
    assert cfg["single_side"] == "black"
    assert cfg["games"] == 1
    assert cfg["auto_rematch"] is True
    assert cfg["stop_on_loss"] is False
    assert cfg["profile"] == "browser_single"
    assert cfg["hint_only"] is False
    assert cfg["delay_dist"] == "uniform"
    assert cfg["long_think_prob"] == 0.0
    assert cfg["long_think_extra"] == 0.0
    assert cfg["delay_schedule"] == ""
    assert cfg["always_on_top"] is False
    assert cfg["sound_on"] is False
    assert "unknown" not in cfg
    assert list(cfg) == KNOWN_KEYS


def test_load_unknown_keys_only_returns_defaults(tmp_path):
    path = _write_json(tmp_path / "gui_config.json", {"foo": 1, "bar": "x"})
    cfg = load_config(path)
    assert cfg == EXPECTED_DEFAULT
    assert "foo" not in cfg and "bar" not in cfg


def test_load_per_field_fallback_preserves_other_valid_fields(tmp_path, caplog):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "mode": "浏览器·加入私人房",
            "name": "Alice",
            "opponent_name": "Bob",
            "time_ms": 10,  # 非法 → 默认 1500
            "threads": 4,  # 合法 → 保留
            "strength": 101,  # 非法 → 默认 100
            "delay_min": 0.5,  # 合法 → 保留
            "delay_max": 2.0,  # 合法 → 保留
            "delay_seed": "not-an-int",  # 非法 → 默认 42
            "max_moves": 0,  # 非法 → 默认 100
            "cf_wait": -1,  # 非法 → 默认 45
            "invite": "https://gomoku.com/room/keep",
            "single_difficulty": "impossible",  # 非法 → 默认 extreme
            "single_side": " WHITE ",  # 合法 → 规范化保留 white
            "unknown": "ignored",
        },
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg["mode"] == "浏览器·加入私人房"
    assert cfg["name"] == "Alice"
    assert cfg["opponent_name"] == "Bob"
    assert cfg["time_ms"] == 1500
    assert cfg["threads"] == 4
    assert cfg["strength"] == 100
    assert cfg["delay_min"] == 0.5
    assert cfg["delay_max"] == 2.0
    assert cfg["delay_seed"] == 42
    assert cfg["max_moves"] == 100
    assert cfg["cf_wait"] == 45.0
    assert cfg["invite"] == "https://gomoku.com/room/keep"
    assert cfg["single_difficulty"] == "extreme"
    assert cfg["single_side"] == "white"
    assert "unknown" not in cfg
    for field in (
        "time_ms",
        "strength",
        "delay_seed",
        "max_moves",
        "cf_wait",
        "single_difficulty",
    ):
        assert field in caplog.text


def test_load_old_12_key_config_gets_single_mode_defaults(tmp_path):
    """升级前只有 12 个键的配置文件仍能读取，新字段补默认值。"""
    added_later = {
        "single_difficulty",
        "single_side",
        "games",
        "auto_rematch",
        "stop_on_loss",
        "profile",
        "hint_only",
        "delay_dist",
        "long_think_prob",
        "long_think_extra",
        "delay_schedule",
        "always_on_top",
        "sound_on",
    }
    old_cfg = {key: value for key, value in EXPECTED_DEFAULT.items() if key not in added_later}
    assert len(old_cfg) == 12
    old_cfg["name"] = "LegacyBot"
    old_cfg["threads"] = 4
    path = _write_json(tmp_path / "gui_config.json", old_cfg)
    cfg = load_config(path)
    assert cfg["name"] == "LegacyBot"
    assert cfg["threads"] == 4
    assert cfg["single_difficulty"] == "extreme"
    assert cfg["single_side"] == "black"
    assert cfg["games"] == 1
    assert cfg["auto_rematch"] is True
    assert cfg["stop_on_loss"] is False
    assert cfg["profile"] == "browser_single"
    assert cfg["hint_only"] is False
    assert cfg["delay_dist"] == "uniform"
    assert cfg["long_think_prob"] == 0.0
    assert cfg["long_think_extra"] == 0.0
    assert cfg["delay_schedule"] == ""
    assert cfg["always_on_top"] is False
    assert cfg["sound_on"] is False
    assert list(cfg) == KNOWN_KEYS
    assert len(cfg) == 25


def test_load_single_fields_valid_values_are_normalized_and_preserved(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "SingleLoad",
            "threads": 3,
            "single_difficulty": "  MeDiUm ",
            "single_side": "\tWHITE\n",
        },
    )
    cfg = load_config(path)
    assert cfg["name"] == "SingleLoad"
    assert cfg["threads"] == 3
    assert cfg["single_difficulty"] == "medium"
    assert cfg["single_side"] == "white"
    assert list(cfg) == KNOWN_KEYS


@pytest.mark.parametrize(
    "bad_difficulty",
    ["", "   ", "expert", "nightmare", "EASY!", "简单", None, 1, True, ["easy"], {"x": 1}],
    ids=[
        "empty",
        "blank",
        "expert",
        "nightmare",
        "punctuation",
        "chinese",
        "null",
        "int",
        "bool",
        "list",
        "dict",
    ],
)
def test_load_invalid_single_difficulty_falls_back_default_preserving_others(
    tmp_path, caplog, bad_difficulty
):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "KeepMe",
            "time_ms": 420,
            "threads": 5,
            "single_difficulty": bad_difficulty,
            "single_side": "white",
            "invite": "https://gomoku.com/room/keep",
        },
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg["single_difficulty"] == "extreme"
    assert cfg["single_side"] == "white"  # 另一个新字段合法，必须保留
    assert cfg["name"] == "KeepMe"
    assert cfg["time_ms"] == 420
    assert cfg["threads"] == 5
    assert cfg["invite"] == "https://gomoku.com/room/keep"
    assert "single_difficulty" in caplog.text


@pytest.mark.parametrize(
    "bad_side",
    ["", "   ", "red", "blue", "blackstone", "黑", None, 0, True, ["black"], {"x": 1}],
    ids=[
        "empty",
        "blank",
        "red",
        "blue",
        "suffix",
        "chinese",
        "null",
        "int",
        "bool",
        "list",
        "dict",
    ],
)
def test_load_invalid_single_side_falls_back_default_preserving_others(
    tmp_path, caplog, bad_side
):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "KeepMe",
            "time_ms": 420,
            "threads": 5,
            "single_difficulty": "hard",
            "single_side": bad_side,
            "invite": "https://gomoku.com/room/keep",
        },
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg["single_difficulty"] == "hard"  # 另一个新字段合法，必须保留
    assert cfg["single_side"] == "black"
    assert cfg["name"] == "KeepMe"
    assert cfg["time_ms"] == 420
    assert cfg["threads"] == 5
    assert cfg["invite"] == "https://gomoku.com/room/keep"
    assert "single_side" in caplog.text


def test_load_both_single_fields_invalid_fall_back_together_without_losing_old_fields(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "StillHere",
            "time_ms": "600",
            "threads": "6",
            "delay_seed": None,
            "single_difficulty": "ultra",
            "single_side": "green",
        },
    )
    cfg = load_config(path)
    assert cfg["single_difficulty"] == "extreme"
    assert cfg["single_side"] == "black"
    assert cfg["name"] == "StillHere"
    assert cfg["time_ms"] == 600
    assert cfg["threads"] == 6
    assert cfg["delay_seed"] is None
    assert list(cfg) == KNOWN_KEYS


def test_load_seed_none_and_invalid_types_fallback(tmp_path):
    path = _write_json(tmp_path / "gui_config.json", {"delay_seed": None, "threads": 3})
    cfg = load_config(path)
    assert cfg["delay_seed"] is None
    assert cfg["threads"] == 3

    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_seed": True, "time_ms": "300", "name": "  ", "threads": "2"},
    )
    cfg = load_config(path)
    assert cfg["delay_seed"] == 42  # bool 非法 → 默认
    assert cfg["time_ms"] == 300  # 合法字段保留
    assert cfg["name"] == "MyBot"  # 空白昵称 → 默认
    assert cfg["threads"] == 2


def test_load_delay_range_conflict_falls_back_pair_only(tmp_path, caplog):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 3.0, "delay_max": 2.0, "threads": 5, "name": "Bob"},
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.8
    assert cfg["delay_max"] == 2.5
    assert cfg["threads"] == 5
    assert cfg["name"] == "Bob"
    assert "延迟范围无效" in caplog.text


def test_load_delay_min_only_conflicting_with_default_max_resets_pair(tmp_path):
    path = _write_json(tmp_path / "gui_config.json", {"delay_min": 3.0, "threads": 6})
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.8
    assert cfg["delay_max"] == 2.5
    assert cfg["threads"] == 6


def test_load_valid_non_default_delay_range_is_preserved(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 5.0, "delay_max": 10.0, "threads": 6},
    )
    cfg = load_config(path)
    assert cfg["delay_min"] == 5.0
    assert cfg["delay_max"] == 10.0
    assert cfg["threads"] == 6


def test_load_invalid_delay_endpoint_falls_back_individually(tmp_path):
    # delay_min 非法 → 回退默认 0.8；delay_max=10.0 合法且 0.8 <= 10.0 → 保留。
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": -1, "delay_max": 10.0, "threads": 7},
    )
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.8
    assert cfg["delay_max"] == 10.0
    assert cfg["threads"] == 7

    # delay_max 非法 → 回退默认 2.5；delay_min=3.0 合法但与 2.5 冲突 → 成对回退。
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 3.0, "delay_max": -1, "threads": 8},
    )
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.8
    assert cfg["delay_max"] == 2.5
    assert cfg["threads"] == 8


def test_load_valid_zero_delay_and_zero_cf_wait(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 0, "delay_max": 0, "cf_wait": 0, "time_ms": 50},
    )
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.0
    assert cfg["delay_max"] == 0.0
    assert cfg["cf_wait"] == 0.0
    assert cfg["time_ms"] == 50


# --------------------------------------------------------------------------- #
# P0：连续对局 / 账号配置（games、auto_rematch、stop_on_loss、profile）
# --------------------------------------------------------------------------- #
def test_p0_defaults_and_key_append_positions():
    assert DEFAULT_CONFIG["games"] == 1 and type(DEFAULT_CONFIG["games"]) is int
    assert DEFAULT_CONFIG["auto_rematch"] is True
    assert DEFAULT_CONFIG["stop_on_loss"] is False
    assert DEFAULT_CONFIG["profile"] == "browser_single"
    # 原 14 键顺序保持不变，P0 的 4 个键与 P1 的 7 个键按固定顺序追加在后面。
    assert KNOWN_KEYS[:14] == [
        "mode",
        "name",
        "opponent_name",
        "time_ms",
        "threads",
        "strength",
        "delay_min",
        "delay_max",
        "delay_seed",
        "max_moves",
        "cf_wait",
        "invite",
        "single_difficulty",
        "single_side",
    ]
    assert KNOWN_KEYS[14:18] == ["games", "auto_rematch", "stop_on_loss", "profile"]
    assert KNOWN_KEYS[18:] == [
        "hint_only",
        "delay_dist",
        "long_think_prob",
        "long_think_extra",
        "delay_schedule",
        "always_on_top",
        "sound_on",
    ]
    assert len(KNOWN_KEYS) == 25


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (1, 1),
        (9, 9),
        ("2", 2),
        (" 3 ", 3),
        ("1500.0", 1500),
        ("1e1", 10),
        (2.0, 2),
        (100, 100),
    ],
)
def test_games_accepts_positive_integers_and_numeric_strings(raw, expected):
    result = validate_config({"games": raw})
    assert result["games"] == expected
    assert type(result["games"]) is int


@pytest.mark.parametrize(
    ("field", "raw", "expected"),
    [
        ("auto_rematch", True, True),
        ("auto_rematch", False, False),
        ("auto_rematch", 1, True),
        ("auto_rematch", 0, False),
        ("auto_rematch", "true", True),
        ("auto_rematch", "false", False),
        ("auto_rematch", " TRUE ", True),
        ("auto_rematch", "False", False),
        ("auto_rematch", "1", True),
        ("auto_rematch", "0", False),
        ("auto_rematch", "yes", True),
        ("auto_rematch", "no", False),
        ("auto_rematch", "on", True),
        ("auto_rematch", "off", False),
        ("auto_rematch", "y", True),
        ("auto_rematch", "n", False),
        ("auto_rematch", "是", True),
        ("auto_rematch", "否", False),
        ("auto_rematch", "开", True),
        ("auto_rematch", "关", False),
        ("stop_on_loss", True, True),
        ("stop_on_loss", False, False),
        ("stop_on_loss", 1, True),
        ("stop_on_loss", 0, False),
        ("stop_on_loss", "true", True),
        ("stop_on_loss", "false", False),
        ("stop_on_loss", " True ", True),
        ("stop_on_loss", "FALSE", False),
        ("stop_on_loss", "1", True),
        ("stop_on_loss", "0", False),
        ("stop_on_loss", "yes", True),
        ("stop_on_loss", "off", False),
        ("stop_on_loss", "是", True),
        ("stop_on_loss", "关闭", False),
    ],
)
def test_bool_fields_accept_bool_int_and_text_spellings(field, raw, expected):
    result = validate_config({field: raw})
    assert result[field] is expected
    assert type(result[field]) is bool
    # 另一个布尔字段保持默认，不受影响。
    other = "stop_on_loss" if field == "auto_rematch" else "auto_rematch"
    assert result[other] is DEFAULT_CONFIG[other]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("browser_single", "browser_single"),
        ("acc2", "acc2"),
        ("acc-2", "acc-2"),
        ("Acc_2", "Acc_2"),
        ("  acc_3  ", "acc_3"),
        ("\tA-1_b\n", "A-1_b"),
        ("a", "a"),
        ("a" * 40, "a" * 40),
        ("0", "0"),
        ("---", "---"),
    ],
)
def test_profile_accepts_valid_names_and_strips_whitespace(raw, expected):
    result = validate_config({"profile": raw})
    assert result["profile"] == expected
    assert type(result["profile"]) is str


def test_p0_fields_are_normalized_and_do_not_touch_each_other():
    result = validate_config(
        {
            "name": "KeepMe",
            "threads": "4",
            "games": "5",
            "auto_rematch": "false",
            "stop_on_loss": 1,
            "profile": "  acc_2  ",
        }
    )
    assert result["name"] == "KeepMe"
    assert result["threads"] == 4
    assert result["games"] == 5 and type(result["games"]) is int
    assert result["auto_rematch"] is False
    assert result["stop_on_loss"] is True
    assert result["profile"] == "acc_2"
    # 其余旧字段仍为默认值。
    assert result["time_ms"] == 1500
    assert result["single_difficulty"] == "extreme"
    assert result["single_side"] == "black"


def test_p0_fields_roundtrip_through_save_and_load(tmp_path):
    path = tmp_path / "gui_config.json"
    cfg = {
        "name": "SeriesBot",
        "games": "7",
        "auto_rematch": "false",
        "stop_on_loss": "true",
        "profile": " acc-7 ",
    }
    save_config(cfg, path)
    text = path.read_text(encoding="utf-8")
    on_disk = json.loads(text)
    assert list(on_disk) == KNOWN_KEYS
    assert on_disk["games"] == 7 and type(on_disk["games"]) is int
    assert on_disk["auto_rematch"] is False
    assert on_disk["stop_on_loss"] is True
    assert on_disk["profile"] == "acc-7"
    # JSON 里是真正的布尔/数字字面量，不是字符串。
    assert '"auto_rematch": false' in text
    assert '"stop_on_loss": true' in text
    assert '"games": 7' in text

    loaded = load_config(path)
    assert loaded == on_disk
    assert loaded["games"] == 7
    assert loaded["auto_rematch"] is False
    assert loaded["stop_on_loss"] is True
    assert loaded["profile"] == "acc-7"


def test_load_old_14_key_config_gets_p0_defaults(tmp_path):
    """升级前只有 14 个键的配置文件仍能读取，P0 新键补默认值。"""
    added_later = {
        "games",
        "auto_rematch",
        "stop_on_loss",
        "profile",
        "hint_only",
        "delay_dist",
        "long_think_prob",
        "long_think_extra",
        "delay_schedule",
        "always_on_top",
        "sound_on",
    }
    old_cfg = {key: value for key, value in EXPECTED_DEFAULT.items() if key not in added_later}
    assert len(old_cfg) == 14
    old_cfg["name"] = "Old14"
    old_cfg["single_difficulty"] = "hard"
    old_cfg["single_side"] = "white"
    path = _write_json(tmp_path / "gui_config.json", old_cfg)
    cfg = load_config(path)
    assert cfg["name"] == "Old14"
    assert cfg["single_difficulty"] == "hard"
    assert cfg["single_side"] == "white"
    assert cfg["games"] == 1
    assert cfg["auto_rematch"] is True
    assert cfg["stop_on_loss"] is False
    assert cfg["profile"] == "browser_single"
    assert cfg["hint_only"] is False
    assert cfg["delay_dist"] == "uniform"
    assert cfg["long_think_prob"] == 0.0
    assert cfg["long_think_extra"] == 0.0
    assert cfg["delay_schedule"] == ""
    assert cfg["always_on_top"] is False
    assert cfg["sound_on"] is False
    assert list(cfg) == KNOWN_KEYS
    assert len(cfg) == 25


@pytest.mark.parametrize(
    ("bad_field", "bad_value"),
    [
        ("games", 0),
        ("games", -3),
        ("games", "two"),
        ("games", True),
        ("auto_rematch", "maybe"),
        ("auto_rematch", 2),
        ("auto_rematch", None),
        ("stop_on_loss", "unknown"),
        ("stop_on_loss", 1.5),
        ("stop_on_loss", []),
        ("profile", "../evil"),
        ("profile", ""),
        ("profile", "   "),
        ("profile", "a/b"),
        ("profile", "a" * 41),
        ("profile", None),
        ("profile", 123),
    ],
)
def test_load_invalid_p0_field_falls_back_default_preserving_others(
    tmp_path, caplog, bad_field, bad_value
):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "KeepMe",
            "time_ms": 420,
            "threads": 5,
            "games": 6,
            "auto_rematch": False,
            "stop_on_loss": True,
            "profile": "acc_keep",
            bad_field: bad_value,
        },
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg[bad_field] == DEFAULT_CONFIG[bad_field]
    # 其他合法字段（包括其他 P0 字段）必须保留。
    assert cfg["name"] == "KeepMe"
    assert cfg["time_ms"] == 420
    assert cfg["threads"] == 5
    for field in ("games", "auto_rematch", "stop_on_loss", "profile"):
        if field == bad_field:
            continue
        assert cfg[field] == {"games": 6, "auto_rematch": False, "stop_on_loss": True, "profile": "acc_keep"}[field]
    assert bad_field in caplog.text
    assert list(cfg) == KNOWN_KEYS


def test_load_p0_fields_valid_values_are_normalized_and_preserved(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "P0Load",
            "games": " 4 ",
            "auto_rematch": " FALSE ",
            "stop_on_loss": "On",
            "profile": "\tAcc-9\n",
        },
    )
    cfg = load_config(path)
    assert cfg["games"] == 4 and type(cfg["games"]) is int
    assert cfg["auto_rematch"] is False
    assert cfg["stop_on_loss"] is True
    assert cfg["profile"] == "Acc-9"
    assert list(cfg) == KNOWN_KEYS


# --------------------------------------------------------------------------- #
# P1：仅提示 / 延迟策略 / 窗口体验
# （hint_only、delay_dist、long_think_prob、long_think_extra、delay_schedule、
#   always_on_top、sound_on）
# --------------------------------------------------------------------------- #
def test_p1_defaults_and_distributions_constant():
    assert DEFAULT_CONFIG["hint_only"] is False
    assert DEFAULT_CONFIG["delay_dist"] == "uniform"
    assert DEFAULT_CONFIG["long_think_prob"] == 0.0 and type(DEFAULT_CONFIG["long_think_prob"]) is float
    assert DEFAULT_CONFIG["long_think_extra"] == 0.0 and type(DEFAULT_CONFIG["long_think_extra"]) is float
    assert DEFAULT_CONFIG["delay_schedule"] == ""
    assert DEFAULT_CONFIG["always_on_top"] is False
    assert DEFAULT_CONFIG["sound_on"] is False
    assert tuple(DELAY_DISTRIBUTIONS) == ("uniform", "fixed", "normal", "lognormal")
    defaults = validate_config({})
    assert defaults["hint_only"] is False
    assert defaults["delay_dist"] == "uniform"
    assert defaults["long_think_prob"] == 0.0 and type(defaults["long_think_prob"]) is float
    assert defaults["long_think_extra"] == 0.0 and type(defaults["long_think_extra"]) is float
    assert defaults["delay_schedule"] == ""
    assert defaults["always_on_top"] is False
    assert defaults["sound_on"] is False


@pytest.mark.parametrize("field", ["hint_only", "always_on_top", "sound_on"])
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (True, True),
        (False, False),
        (1, True),
        (0, False),
        ("true", True),
        ("false", False),
        (" TRUE ", True),
        ("False", False),
        ("1", True),
        ("0", False),
        ("yes", True),
        ("no", False),
        ("On", True),
        ("off", False),
        ("是", True),
        ("否", False),
        ("开", True),
        ("关", False),
    ],
)
def test_p1_bool_fields_accept_bool_int_and_text_spellings(field, raw, expected):
    result = validate_config({field: raw})
    assert result[field] is expected
    assert type(result[field]) is bool
    # 其余 P1 布尔字段保持默认，不受影响。
    for other in ("hint_only", "always_on_top", "sound_on"):
        if other != field:
            assert result[other] is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("uniform", "uniform"),
        ("fixed", "fixed"),
        ("normal", "normal"),
        ("lognormal", "lognormal"),
        ("  NORMAL  ", "normal"),
        ("\tLoGnOrMaL\n", "lognormal"),
        (" Fixed ", "fixed"),
    ],
)
def test_delay_dist_accepts_all_distributions_and_normalizes(raw, expected):
    result = validate_config({"delay_dist": raw})
    assert result["delay_dist"] == expected
    assert type(result["delay_dist"]) is str


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0.0),
        (1, 1.0),
        (0.5, 0.5),
        (0.0, 0.0),
        (1.0, 1.0),
        ("0", 0.0),
        ("1", 1.0),
        ("0.25", 0.25),
        (" 0.75 ", 0.75),
        ("1e-1", 0.1),
        ("5e-1", 0.5),
    ],
)
def test_long_think_prob_accepts_numbers_in_unit_interval(raw, expected):
    result = validate_config({"long_think_prob": raw})
    assert result["long_think_prob"] == expected
    assert type(result["long_think_prob"]) is float


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (0, 0.0),
        (3, 3.0),
        (2.5, 2.5),
        ("0", 0.0),
        ("1.5", 1.5),
        (" 0.25 ", 0.25),
        ("1e1", 10.0),
        (0.0, 0.0),
    ],
)
def test_long_think_extra_accepts_non_negative_numbers(raw, expected):
    result = validate_config({"long_think_extra": raw})
    assert result["long_think_extra"] == expected
    assert type(result["long_think_extra"]) is float


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("   ", ""),
        ("\t\n", ""),
        ("0", "0"),
        ("2", "2"),
        ("2,1.5, 1", "2,1.5, 1"),
        (" 2, 1.5 , 1 ", "2, 1.5 , 1"),
        ("0,0,0.5", "0,0,0.5"),
        ("1e-1, 2", "1e-1, 2"),
        ("2，1.5", "2，1.5"),
        ("0.0, 3.25, 10", "0.0, 3.25, 10"),
    ],
)
def test_delay_schedule_accepts_blank_or_comma_separated_non_negative_numbers(raw, expected):
    result = validate_config({"delay_schedule": raw})
    assert result["delay_schedule"] == expected
    assert type(result["delay_schedule"]) is str


def test_p1_fields_are_normalized_and_do_not_touch_each_other():
    result = validate_config(
        {
            "name": "P1Mix",
            "threads": "4",
            "hint_only": "yes",
            "delay_dist": "  Normal ",
            "long_think_prob": "0.5",
            "long_think_extra": "1",
            "delay_schedule": " 2, 1.5 ",
            "always_on_top": "1",
            "sound_on": 1,
        }
    )
    assert result["name"] == "P1Mix"
    assert result["threads"] == 4
    assert result["hint_only"] is True
    assert result["delay_dist"] == "normal"
    assert result["long_think_prob"] == 0.5 and type(result["long_think_prob"]) is float
    assert result["long_think_extra"] == 1.0 and type(result["long_think_extra"]) is float
    assert result["delay_schedule"] == "2, 1.5"
    assert result["always_on_top"] is True
    assert result["sound_on"] is True
    # 旧字段与 P0 字段仍为默认值。
    assert result["time_ms"] == 1500
    assert result["games"] == 1
    assert result["auto_rematch"] is True
    assert result["profile"] == "browser_single"
    # 非法 schedule 不得影响已解析出的其他字段（validate 原子失败）。
    with pytest.raises(ValueError) as excinfo:
        validate_config({"hint_only": True, "delay_schedule": "1,,2", "name": "X"})
    message = str(excinfo.value)
    assert CHINESE_RE.search(message) and "delay_schedule" in message
    assert DEFAULT_CONFIG["hint_only"] is False


def test_p1_fields_roundtrip_through_save_and_load(tmp_path):
    path = tmp_path / "gui_config.json"
    cfg = {
        "name": "P1Save",
        "hint_only": "yes",
        "delay_dist": " LOGNORMAL ",
        "long_think_prob": "0.35",
        "long_think_extra": "2.5",
        "delay_schedule": " 2, 1.5, 1 ",
        "always_on_top": 1,
        "sound_on": "true",
    }
    save_config(cfg, path)
    text = path.read_text(encoding="utf-8")
    on_disk = json.loads(text)
    assert list(on_disk) == KNOWN_KEYS
    assert on_disk["hint_only"] is True
    assert on_disk["delay_dist"] == "lognormal"
    assert on_disk["long_think_prob"] == 0.35 and type(on_disk["long_think_prob"]) is float
    assert on_disk["long_think_extra"] == 2.5 and type(on_disk["long_think_extra"]) is float
    assert on_disk["delay_schedule"] == "2, 1.5, 1"
    assert on_disk["always_on_top"] is True
    assert on_disk["sound_on"] is True
    # JSON 里是真正的布尔/数字字面量。
    assert '"hint_only": true' in text
    assert '"always_on_top": true' in text
    assert '"sound_on": true' in text
    assert '"long_think_prob": 0.35' in text
    assert '"long_think_extra": 2.5' in text
    assert '"delay_dist": "lognormal"' in text

    loaded = load_config(path)
    assert loaded == on_disk
    assert loaded["delay_schedule"] == "2, 1.5, 1"
    assert list(loaded) == KNOWN_KEYS


def test_load_old_18_key_config_gets_p1_defaults(tmp_path):
    """升级前只有 18 个键（P0）的配置文件仍能读取，P1 新键补默认值。"""
    p1_keys = {
        "hint_only",
        "delay_dist",
        "long_think_prob",
        "long_think_extra",
        "delay_schedule",
        "always_on_top",
        "sound_on",
    }
    old_cfg = {key: value for key, value in EXPECTED_DEFAULT.items() if key not in p1_keys}
    assert len(old_cfg) == 18
    old_cfg["name"] = "Old18"
    old_cfg["games"] = 3
    old_cfg["auto_rematch"] = False
    old_cfg["stop_on_loss"] = True
    old_cfg["profile"] = "acc18"
    old_cfg["delay_min"] = 0.2
    old_cfg["delay_max"] = 0.6
    path = _write_json(tmp_path / "gui_config.json", old_cfg)
    cfg = load_config(path)
    assert cfg["name"] == "Old18"
    assert cfg["games"] == 3 and cfg["auto_rematch"] is False and cfg["stop_on_loss"] is True
    assert cfg["profile"] == "acc18"
    assert cfg["delay_min"] == 0.2 and cfg["delay_max"] == 0.6
    assert cfg["hint_only"] is False
    assert cfg["delay_dist"] == "uniform"
    assert cfg["long_think_prob"] == 0.0 and type(cfg["long_think_prob"]) is float
    assert cfg["long_think_extra"] == 0.0 and type(cfg["long_think_extra"]) is float
    assert cfg["delay_schedule"] == ""
    assert cfg["always_on_top"] is False
    assert cfg["sound_on"] is False
    assert list(cfg) == KNOWN_KEYS
    assert len(cfg) == 25


_P1_VALID_NON_DEFAULT = {
    "hint_only": True,
    "delay_dist": "normal",
    "long_think_prob": 0.4,
    "long_think_extra": 3.5,
    "delay_schedule": "2, 1.5, 1",
    "always_on_top": True,
    "sound_on": True,
}


@pytest.mark.parametrize(
    ("bad_field", "bad_value"),
    [
        ("hint_only", "maybe"),
        ("hint_only", 2),
        ("hint_only", None),
        ("delay_dist", "gaussian"),
        ("delay_dist", ""),
        ("delay_dist", 2),
        ("long_think_prob", 1.5),
        ("long_think_prob", -0.1),
        ("long_think_prob", "abc"),
        ("long_think_prob", True),
        ("long_think_prob", float("nan")),
        ("long_think_extra", -1),
        ("long_think_extra", "abc"),
        ("long_think_extra", None),
        ("long_think_extra", float("inf")),
        ("delay_schedule", "1,,2"),
        ("delay_schedule", "1,-2"),
        ("delay_schedule", "abc"),
        ("delay_schedule", "1,"),
        ("delay_schedule", 123),
        ("delay_schedule", None),
        ("always_on_top", 2),
        ("always_on_top", "maybe"),
        ("sound_on", 2),
        ("sound_on", "loud"),
    ],
)
def test_load_invalid_p1_field_falls_back_default_preserving_others(
    tmp_path, caplog, bad_field, bad_value
):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "KeepP1",
            "time_ms": 420,
            "threads": 5,
            "games": 4,
            **_P1_VALID_NON_DEFAULT,
            bad_field: bad_value,
        },
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg[bad_field] == DEFAULT_CONFIG[bad_field]
    assert type(cfg[bad_field]) is type(DEFAULT_CONFIG[bad_field])
    # 其他合法字段（包括其他 P1 字段与 P0 字段）必须保留。
    assert cfg["name"] == "KeepP1"
    assert cfg["time_ms"] == 420
    assert cfg["threads"] == 5
    assert cfg["games"] == 4
    for field, value in _P1_VALID_NON_DEFAULT.items():
        if field == bad_field:
            continue
        assert cfg[field] == value, f"{field} 应保留合法值 {value!r}，实际 {cfg[field]!r}"
    assert bad_field in caplog.text
    assert list(cfg) == KNOWN_KEYS


def test_load_p1_fields_valid_values_are_normalized_and_preserved(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {
            "name": "P1Load",
            "hint_only": " YES ",
            "delay_dist": "  FiXeD ",
            "long_think_prob": " 0.25 ",
            "long_think_extra": " 1.5 ",
            "delay_schedule": " 2, 1.5, 1 ",
            "always_on_top": "on",
            "sound_on": "1",
        },
    )
    cfg = load_config(path)
    assert cfg["hint_only"] is True
    assert cfg["delay_dist"] == "fixed"
    assert cfg["long_think_prob"] == 0.25 and type(cfg["long_think_prob"]) is float
    assert cfg["long_think_extra"] == 1.5 and type(cfg["long_think_extra"]) is float
    assert cfg["delay_schedule"] == "2, 1.5, 1"
    assert cfg["always_on_top"] is True
    assert cfg["sound_on"] is True
    assert cfg["delay_min"] == 0.8 and cfg["delay_max"] == 2.5  # 未给 delay_min/max 仍用默认，不因 schedule 报联合冲突
    assert list(cfg) == KNOWN_KEYS


def test_load_p1_valid_schedule_with_non_default_delay_range_is_preserved(tmp_path):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 0.3, "delay_max": 0.9, "delay_schedule": "1.5, 0.5", "delay_dist": "normal"},
    )
    cfg = load_config(path)
    assert cfg["delay_min"] == 0.3 and cfg["delay_max"] == 0.9
    assert cfg["delay_schedule"] == "1.5, 0.5"
    assert cfg["delay_dist"] == "normal"


def test_load_p1_invalid_schedule_resets_only_schedule_not_delay_range(tmp_path, caplog):
    path = _write_json(
        tmp_path / "gui_config.json",
        {"delay_min": 0.3, "delay_max": 0.9, "delay_schedule": "1,-2", "name": "KeepRange"},
    )
    caplog.set_level(logging.WARNING, logger="gomoku_bot.gui_config")
    cfg = load_config(path)
    assert cfg["delay_schedule"] == ""
    assert cfg["delay_min"] == 0.3 and cfg["delay_max"] == 0.9
    assert cfg["name"] == "KeepRange"
    assert "delay_schedule" in caplog.text
