"""Tests for gomoku_bot.gamerecords: save/load/list, SGF and CSV export."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

import pytest

import gomoku_bot.gamerecords as gamerecords
from gomoku_bot.gamerecords import (
    GAMES_DIR,
    RECORDS_DIR,
    ROOT,
    SCHEMA,
    export_csv,
    export_sgf,
    games_to_csv,
    list_games,
    load_game,
    save_game,
    to_sgf,
)
from gomoku_bot.session import GameRecord


MOVES = [[7, 7, 1], [7, 8, 2], [8, 8, 1], [6, 6, 2]]
CSV_HEADER = [
    "index",
    "time",
    "mode",
    "my_name",
    "opponent",
    "my_color",
    "result",
    "status",
    "moves",
    "moves_clicked",
    "duration_s",
    "difficulty",
    "winner",
    "loser",
    "error",
]
SUMMARY_KEYS = {
    "path",
    "saved_at",
    "index",
    "time",
    "mode",
    "my_color",
    "result",
    "moves",
    "duration_s",
    "difficulty",
    "opponent",
}


def make_record(**overrides):
    """Build a complete GameRecord.to_dict()-shaped dict."""
    rec = GameRecord(
        index=1,
        time="2026-01-02T03:04:05",
        mode="browser-single",
        my_name="小明",
        opponent="AI",
        my_color="black",
        result="win",
        status="ended",
        reason="five in a row",
        winner="小明",
        loser="AI",
        moves=4,
        moves_clicked=2,
        duration_s=12.5,
        difficulty="easy",
        error=None,
    ).to_dict()
    rec.update(overrides)
    return rec


def make_game(record=None, **overrides):
    """Build a saved-document-shaped wrapper (without touching disk)."""
    game = {
        "schema": SCHEMA,
        "saved_at": "2026-02-03T04:05:06",
        "record": make_record() if record is None else record,
        "moves": [list(move) for move in MOVES],
        "final_state": None,
    }
    game.update(overrides)
    return game


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------
def test_module_constants():
    assert ROOT == Path(gamerecords.__file__).resolve().parent.parent
    assert GAMES_DIR == ROOT / "games"
    assert RECORDS_DIR == GAMES_DIR / "records"
    assert SCHEMA == "gomoku-bot/game-record@1"


# ---------------------------------------------------------------------------
# save_game / load_game / list_games
# ---------------------------------------------------------------------------
def test_save_load_roundtrip_format_and_final_state_cleaning(tmp_path):
    rec = make_record(my_name="小明", error="引擎错误：超时")
    rec_before = json.loads(json.dumps(rec))
    final_state = {
        "status": "ended",
        "in_game": False,
        "ended": True,
        "gameActive": False,
        "moveNumber": 4,
        "my_color": "black",
        "difficulty": "easy",
        "yourColor": 1,
        "turn": 2,
        "ts": 1767323045.0,
        "board": [[0] * 15 for _ in range(15)],
        "ui": {"result_text": "你赢了", "room_url": "http://example.invalid/secret"},
        "url": "http://example.invalid/secret",
        "room_id": "secret-room",
        "result": {
            "outcome": "win",
            "winner": "小明",
            "loser": "AI",
            "type": "win",
            "reason": "five",
            "text": "你赢了",
            "junk": "should be dropped",
            "nested": {"x": 1},
        },
    }
    final_before = json.loads(json.dumps(final_state))
    dest = tmp_path / "nested" / "records"

    saved = save_game(
        rec,
        (tuple(move) for move in MOVES),
        final_state=final_state,
        directory=dest,
        saved_at="2026-01-02T03:04:05",
    )

    assert isinstance(saved, Path)
    assert saved == dest / "20260102-030405_browser-single_g1.json"
    assert saved.is_file()

    raw = saved.read_text(encoding="utf-8")
    assert raw.splitlines()[0] == "{"
    assert raw.splitlines()[1] == '  "schema": "gomoku-bot/game-record@1",'
    assert '    "index": 1,' in raw.splitlines()
    assert "小明" in raw and "引擎错误：超时" in raw
    assert "\\u5c0f\\u660e" not in raw  # ensure_ascii=False

    payload = json.loads(raw)
    assert list(payload) == ["schema", "saved_at", "record", "moves", "final_state"]
    assert payload["schema"] == SCHEMA
    assert payload["saved_at"] == "2026-01-02T03:04:05"
    assert payload["record"] == rec
    assert payload["moves"] == MOVES
    assert all(type(move) is list for move in payload["moves"])
    assert payload["final_state"] == {
        "status": "ended",
        "in_game": False,
        "ended": True,
        "gameActive": False,
        "moveNumber": 4,
        "my_color": "black",
        "yourColor": 1,
        "difficulty": "easy",
        "result": {
            "outcome": "win",
            "winner": "小明",
            "loser": "AI",
            "type": "win",
            "reason": "five",
            "text": "你赢了",
        },
    }
    for dropped in ("board", "ui", "url", "room_id", "ts", "turn"):
        assert dropped not in payload["final_state"]
    for dropped in ("junk", "nested"):
        assert dropped not in payload["final_state"]["result"]

    # Inputs are not mutated.
    assert rec == rec_before
    assert final_state == final_before

    loaded = load_game(saved)
    assert loaded == payload
    assert loaded["moves"] == MOVES


def test_save_game_accepts_string_directory_and_saved_at_datetime_and_z(tmp_path):
    rec = make_record(index=3)
    p1 = save_game(
        rec,
        MOVES,
        directory=str(tmp_path / "one"),
        saved_at=datetime(2026, 5, 6, 7, 8, 9),
    )
    assert isinstance(p1, Path)
    assert p1.name == "20260506-070809_browser-single_g3.json"
    assert load_game(p1)["saved_at"] == "2026-05-06T07:08:09"

    p2 = save_game(
        rec,
        MOVES,
        directory=tmp_path / "two",
        saved_at="2026-05-06T07:08:09Z",
    )
    assert p2.name == "20260506-070809_browser-single_g3.json"
    assert load_game(p2)["saved_at"] == "2026-05-06T07:08:09Z"


def test_save_game_default_saved_at_is_now_and_mode_is_sanitised(tmp_path):
    before = datetime.now()
    p = save_game(
        make_record(index=9, mode="我的 模式/1"),
        [],
        directory=tmp_path / "now",
    )
    after = datetime.now()
    assert p.parent == tmp_path / "now"
    assert p.name == f"{p.name[:15]}_我的-模式-1_g9.json"
    assert re.fullmatch(r"\d{8}-\d{6}_我的-模式-1_g9\.json", p.name)
    saved_at = load_game(p)["saved_at"]
    dt = datetime.fromisoformat(saved_at)
    assert dt.strftime("%Y%m%d-%H%M%S") == p.name[:15]
    assert before.replace(microsecond=0) <= dt <= after

    p_blank = save_game(make_record(index=10, mode="  "), [], directory=tmp_path / "now")
    assert p_blank.name.endswith("_unknown_g10.json")

    p_evil = save_game(
        make_record(index=11, mode="..\\evil:mode?*"),
        [],
        directory=tmp_path / "now",
        saved_at="2026-01-01T00:00:00",
    )
    assert p_evil.parent == tmp_path / "now"
    assert "\\" not in p_evil.name and "/" not in p_evil.name and ":" not in p_evil.name


def test_directory_none_reads_records_dir_dynamically(tmp_path, monkeypatch):
    default_dir = tmp_path / "default-records"
    monkeypatch.setattr(gamerecords, "RECORDS_DIR", default_dir)
    assert gamerecords.RECORDS_DIR == default_dir

    saved = save_game(
        make_record(index=5),
        MOVES,
        saved_at="2026-01-02T03:04:05",
    )
    assert saved.parent == default_dir
    assert saved.name == "20260102-030405_browser-single_g5.json"
    assert list_games()[0]["path"] == str(saved)
    assert list_games()[0]["index"] == 5


def test_filename_collision_adds_progressive_suffixes_and_list_newest_collision_first(tmp_path):
    rec = make_record(index=1)
    stamp = "2026-01-02T03:04:05"
    p1 = save_game(rec, MOVES, directory=tmp_path, saved_at=stamp)
    p2 = save_game(rec, MOVES, directory=tmp_path, saved_at=stamp)
    p3 = save_game(rec, MOVES, directory=tmp_path, saved_at=datetime(2026, 1, 2, 3, 4, 5))

    assert p1.name == "20260102-030405_browser-single_g1.json"
    assert p2.name == "20260102-030405_browser-single_g1-2.json"
    assert p3.name == "20260102-030405_browser-single_g1-3.json"
    assert len({p1, p2, p3}) == 3
    assert p1.read_text("utf-8") == p2.read_text("utf-8") == p3.read_text("utf-8")

    names = [Path(item["path"]).name for item in list_games(tmp_path)]
    assert names == [p3.name, p2.name, p1.name]


@pytest.mark.parametrize(
    "record,needle",
    [
        (None, "record"),
        ([], "record"),
        ("x", "record"),
        ({}, "record"),
        ({"mode": "x"}, "index"),
        ({"index": 1}, "mode"),
        (make_record(index=-1), "index"),
        (make_record(index=True), "index"),
        (make_record(index="1"), "index"),
        (make_record(index=1.0), "index"),
        (make_record(mode=1), "mode"),
        (make_record(mode=None), "mode"),
    ],
)
def test_save_game_rejects_bad_record(tmp_path, record, needle):
    with pytest.raises(ValueError, match=needle):
        save_game(record, [], directory=tmp_path)


@pytest.mark.parametrize(
    "moves",
    [
        None,
        "abc",
        b"abc",
        {"row": 7, "col": 7, "stone": 1},
        123,
        ["abc"],
        [None],
        [(7, 7)],
        [(7, 7, 1, 2)],
        [(7, 7, 0)],
        [(7, 7, 3)],
        [(7, 7, "1")],
        [(True, 7, 1)],
        [(7, True, 1)],
        [(7, 7, True)],
        [(7.0, 7, 1)],
        [(-1, 7, 1)],
        [(7, -1, 1)],
        [(15, 7, 1)],
        [(7, 15, 1)],
    ],
)
def test_save_game_rejects_bad_moves(tmp_path, moves):
    with pytest.raises(ValueError, match="moves"):
        save_game(make_record(), moves, directory=tmp_path)


@pytest.mark.parametrize(
    "saved_at",
    [123, "", "   ", "not-a-date", "2026-13-01T00:00:00", [], object()],
)
def test_save_game_rejects_bad_saved_at(tmp_path, saved_at):
    with pytest.raises(ValueError, match="saved_at"):
        save_game(make_record(), [], directory=tmp_path, saved_at=saved_at)


@pytest.mark.parametrize("bad_extra", [{1, 2}, float("nan"), float("inf")])
def test_save_game_rejects_non_json_values(tmp_path, bad_extra):
    rec = make_record(extra=bad_extra)
    with pytest.raises(ValueError, match="JSON"):
        save_game(rec, [], directory=tmp_path)


def test_save_game_rejects_bad_directory(tmp_path):
    occupied = tmp_path / "occupied"
    occupied.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="文件夹"):
        save_game(make_record(), [], directory=occupied)
    with pytest.raises(ValueError):
        save_game(make_record(), [], directory="")
    with pytest.raises(ValueError):
        save_game(make_record(), [], directory=123)
    with pytest.raises(ValueError):
        save_game(make_record(), [], directory=b"tmp")


@pytest.mark.parametrize(
    "final_state",
    [
        None,
        "not-a-dict",
        123,
        ["not", "a", "dict"],
        {},
        {"board": [[0] * 15 for _ in range(15)], "url": "http://example.invalid", "ui": {"x": 1}},
    ],
)
def test_save_game_cleans_irrelevant_or_non_dict_final_state(tmp_path, final_state):
    p = save_game(make_record(), [], directory=tmp_path, final_state=final_state)
    assert load_game(p)["final_state"] is None


def test_save_game_cleans_direct_result_and_end_info(tmp_path):
    direct = {
        "outcome": "draw",
        "winner": None,
        "loser": None,
        "text": "平局",
        "type": "draw",
        "reason": "board full",
        "junk": [1, 2, 3],
    }
    p1 = save_game(make_record(result="draw"), [], directory=tmp_path, final_state=direct)
    cleaned_direct = load_game(p1)["final_state"]
    assert cleaned_direct == {
        "result": {
            "outcome": "draw",
            "winner": None,
            "loser": None,
            "type": "draw",
            "reason": "board full",
            "text": "平局",
        }
    }

    browser_state = {
        "status": "ended",
        "in_game": False,
        "end_info": {"winner": "Alice", "loser": "Bob", "type": "win", "board": [[1]], "url": "x"},
        "ui": {"result_text": "Alice wins"},
    }
    p2 = save_game(make_record(), [], directory=tmp_path, final_state=browser_state)
    assert load_game(p2)["final_state"] == {
        "status": "ended",
        "in_game": False,
        "end_info": {"winner": "Alice", "loser": "Bob", "type": "win"},
    }

    p3 = save_game(
        make_record(),
        [],
        directory=tmp_path,
        final_state={"status": "stopped", "result": "unknown", "junk": {"a": 1}},
    )
    assert load_game(p3)["final_state"] == {"status": "stopped", "result": "unknown"}


def test_load_game_missing_corrupt_and_non_document_errors(tmp_path):
    missing = tmp_path / "missing.json"
    with pytest.raises(ValueError, match="不存在"):
        load_game(missing)

    with pytest.raises(ValueError, match="无法读取"):
        load_game(tmp_path)

    for idx, raw in enumerate(["{not json", "", "[]", '"text"', "123", "null"]):
        bad = tmp_path / f"bad-{idx}.json"
        bad.write_text(raw, encoding="utf-8")
        with pytest.raises(ValueError, match="损坏"):
            load_game(bad)

    with pytest.raises(ValueError, match="对局文件路径"):
        load_game("")
    with pytest.raises(ValueError, match="对局文件路径"):
        load_game(123)


def _mutate_schema(d):
    d["schema"] = "other/format@1"


def _mutate_drop_saved_at(d):
    del d["saved_at"]


def _mutate_bad_saved_at(d):
    d["saved_at"] = "not-a-date"


def _mutate_saved_at_int(d):
    d["saved_at"] = 123


def _mutate_drop_record(d):
    del d["record"]


def _mutate_record_list(d):
    d["record"] = []


def _mutate_drop_index(d):
    del d["record"]["index"]


def _mutate_negative_index(d):
    d["record"]["index"] = -1


def _mutate_drop_mode(d):
    del d["record"]["mode"]


def _mutate_mode_none(d):
    d["record"]["mode"] = None


def _mutate_drop_moves(d):
    del d["moves"]


def _mutate_moves_str(d):
    d["moves"] = "bad"


def _mutate_moves_out_of_range(d):
    d["moves"].append([15, 0, 1])


def _mutate_moves_bad_stone(d):
    d["moves"].append([0, 0, 3])


def _mutate_final_state_str(d):
    d["final_state"] = "bad"


@pytest.mark.parametrize(
    "mutate,needle",
    [
        (_mutate_schema, "schema"),
        (_mutate_drop_saved_at, "saved_at"),
        (_mutate_bad_saved_at, "saved_at"),
        (_mutate_saved_at_int, "saved_at"),
        (_mutate_drop_record, "record"),
        (_mutate_record_list, "record"),
        (_mutate_drop_index, "index"),
        (_mutate_negative_index, "index"),
        (_mutate_drop_mode, "mode"),
        (_mutate_mode_none, "mode"),
        (_mutate_drop_moves, "moves"),
        (_mutate_moves_str, "moves"),
        (_mutate_moves_out_of_range, "坐标越界"),
        (_mutate_moves_bad_stone, "stone"),
        (_mutate_final_state_str, "final_state"),
    ],
)
def test_load_game_rejects_invalid_document_structure(tmp_path, mutate, needle):
    original = save_game(
        make_record(),
        MOVES,
        directory=tmp_path / "source",
        saved_at="2026-01-02T03:04:05",
        final_state={"status": "ended", "result": {"outcome": "win"}},
    )
    data = json.loads(original.read_text(encoding="utf-8"))
    mutate(data)
    target = tmp_path / f"mutated-{needle}.json"
    write_json(target, data)
    with pytest.raises(ValueError, match=needle):
        load_game(target)


def test_load_game_rejects_non_standard_json_constants_and_accepts_bom(tmp_path):
    rec = make_record()
    nan_file = tmp_path / "nan.json"
    nan_file.write_text(
        f'{{"schema":"{SCHEMA}","saved_at":"2026-01-02T03:04:05",'
        f'"record":{json.dumps(rec, ensure_ascii=False)},"moves":[],"final_state":NaN}}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="损坏"):
        load_game(nan_file)

    good = save_game(rec, [], directory=tmp_path / "bom-src", saved_at="2026-01-02T03:04:05")
    with_bom = tmp_path / "with-bom.json"
    with_bom.write_bytes(b"\xef\xbb\xbf" + good.read_bytes())
    assert load_game(with_bom) == load_game(good)


def test_list_games_missing_or_empty_directory(tmp_path):
    assert list_games(tmp_path / "does-not-exist") == []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert list_games(empty) == []

    not_dir = tmp_path / "file.txt"
    not_dir.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="文件夹"):
        list_games(not_dir)
    with pytest.raises(ValueError):
        list_games("")
    with pytest.raises(ValueError):
        list_games(123)


def test_list_games_newest_first_summary_fields_and_skips_bad_files(tmp_path):
    folder = tmp_path / "records"

    rec_old = make_record(
        index=1,
        time="2026-01-01T09:59:00",
        result="loss",
        my_color="black",
        opponent="甲",
        difficulty=None,
        duration_s=10.0,
        moves=999,  # deliberate mismatch: summary must count actual stored moves
    )
    p_old = save_game(
        rec_old,
        [[7, 7, 1], [7, 8, 2]],
        directory=folder,
        saved_at="2026-01-01T10:00:00",
    )

    rec_mid = make_record(
        index=7,
        time="2026-01-01T23:58:00",
        result="draw",
        my_color=None,
        opponent="乙",
        difficulty="normal",
        duration_s=20.5,
        moves=0,
    )
    p_mid = save_game(rec_mid, [], directory=folder, saved_at="2026-01-01T23:59:59")

    rec_new = make_record(
        index=2,
        time="2026-01-02T09:29:00",
        result="win",
        my_color="white",
        opponent="丙",
        difficulty="hard",
        duration_s=33.25,
        moves=123,
    )
    p_new = save_game(rec_new, MOVES, directory=folder, saved_at="2026-01-02T09:30:00")

    # Bad files of several kinds: all must be skipped.
    (folder / "zzz-bad-json.json").write_text("{not json", encoding="utf-8")
    (folder / "zzz-empty.json").write_text("", encoding="utf-8")
    (folder / "zzz-array.json").write_text("[]", encoding="utf-8")
    (folder / "zzz-binary.json").write_bytes(b"\xff\xfe\x00")
    (folder / "ignore.txt").write_text("not a game", encoding="utf-8")
    (folder / "folder.json").mkdir()

    good_data = load_game(p_new)

    def dump_mutated(name, mutate):
        data = json.loads(json.dumps(good_data, ensure_ascii=False))
        mutate(data)
        write_json(folder / name, data)

    dump_mutated("zzz-wrong-schema.json", lambda d: d.update({"schema": "something-else"}))
    dump_mutated("zzz-broken-moves.json", lambda d: d["moves"].append([9, 9, 3]))
    dump_mutated("zzz-broken-record.json", lambda d: d.update({"record": "oops"}))
    dump_mutated("zzz-broken-state.json", lambda d: d.update({"final_state": "oops"}))
    dump_mutated("zzz-broken-date.json", lambda d: d.update({"saved_at": "yesterday"}))

    summaries = list_games(folder)
    assert [Path(item["path"]).name for item in summaries] == [p_new.name, p_mid.name, p_old.name]
    assert all(set(item) == SUMMARY_KEYS for item in summaries)
    assert all(isinstance(item["moves"], int) for item in summaries)

    assert summaries[0] == {
        "path": str(p_new),
        "saved_at": "2026-01-02T09:30:00",
        "index": 2,
        "time": "2026-01-02T09:29:00",
        "mode": "browser-single",
        "my_color": "white",
        "result": "win",
        "moves": 4,
        "duration_s": 33.25,
        "difficulty": "hard",
        "opponent": "丙",
    }
    assert summaries[1]["index"] == 7
    assert summaries[1]["my_color"] is None
    assert summaries[1]["result"] == "draw"
    assert summaries[1]["moves"] == 0
    assert summaries[2]["index"] == 1
    assert summaries[2]["difficulty"] is None
    assert summaries[2]["moves"] == 2  # actual stored moves, not rec_old["moves"]=999


# ---------------------------------------------------------------------------
# SGF
# ---------------------------------------------------------------------------
def test_to_sgf_exact_black_win_with_coordinates_and_newline():
    game = make_game(make_record(my_name="Alice", opponent="Bob", my_color="black", result="win"))
    sgf = to_sgf(game)
    assert sgf == (
        "(;GM[4]FF[4]CA[UTF-8]AP[gomoku-bot:0.3.0]SZ[15]DT[2026-02-03]"
        "PB[Alice]PW[Bob]RE[B+]RU[Freestyle]"
        ";B[hh];W[ih];B[ii];W[gg])\n"
    )
    assert sgf.endswith(")\n") and sgf.count("\n") == 1


def test_to_sgf_white_win_maps_names_and_result():
    game = make_game(
        make_record(my_name="白子", opponent="黑子", my_color="white", result="win")
    )
    sgf = to_sgf(game)
    assert "PB[黑子]" in sgf
    assert "PW[白子]" in sgf
    assert "RE[W+]" in sgf
    assert "PB[白子]" not in sgf and "PW[黑子]" not in sgf
    assert "DT[2026-02-03]" in sgf
    assert "SZ[15]" in sgf
    assert "GM[4]" in sgf and "FF[4]" in sgf and "CA[UTF-8]" in sgf
    assert "AP[gomoku-bot:0.3.0]" in sgf and "RU[Freestyle]" in sgf


@pytest.mark.parametrize(
    "result,my_color,expected_re",
    [
        ("win", "black", "RE[B+]"),
        ("win", "white", "RE[W+]"),
        ("loss", "black", "RE[W+]"),
        ("loss", "white", "RE[B+]"),
        ("lose", "white", "RE[B+]"),
        ("W", "black", "RE[B+]"),
        ("draw", "black", "RE[0]"),
        ("draw", "white", "RE[0]"),
        ("draw", None, "RE[0]"),
        ("tie", "black", "RE[0]"),
        ("unknown", "black", None),
        ("unknown", "white", None),
        ("unknown", None, None),
        ("?", "black", None),
        ("win", None, None),
        ("loss", None, None),
        (None, "black", None),
        ("weird", "white", None),
    ],
)
def test_to_sgf_result_and_colour_matrix(result, my_color, expected_re):
    game = make_game(make_record(result=result, my_color=my_color))
    sgf = to_sgf(game)
    if expected_re is None:
        assert "RE[" not in sgf
    else:
        assert expected_re in sgf
        assert sgf.count("RE[") == 1
    assert sgf.endswith(")\n")


@pytest.mark.parametrize(
    "color,my_name,opponent,pb,pw",
    [
        ("black", "Alice", "Bob", "PB[Alice]", "PW[Bob]"),
        ("white", "Alice", "Bob", "PB[Bob]", "PW[Alice]"),
        ("BLACK", "Alice", "", "PB[Alice]", "PW[White]"),
        ("W", "Alice", "Bob", "PB[Bob]", "PW[Alice]"),
        (1, "Alice", "Bob", "PB[Alice]", "PW[Bob]"),
        (2, "Alice", "Bob", "PB[Bob]", "PW[Alice]"),
        ("black", "", "", "PB[Black]", "PW[White]"),
        ("white", "", "", "PB[Black]", "PW[White]"),
        ("black", "   ", "AI", "PB[Black]", "PW[AI]"),
        ("white", "Alice", "", "PB[Black]", "PW[Alice]"),
        ("white", "Alice", None, "PB[Black]", "PW[Alice]"),
        (None, "Alice", "Bob", "PB[Black]", "PW[White]"),
        ("unknown", "Alice", "Bob", "PB[Black]", "PW[White]"),
    ],
)
def test_to_sgf_player_name_fallbacks(color, my_name, opponent, pb, pw):
    game = make_game(make_record(my_color=color, my_name=my_name, opponent=opponent))
    sgf = to_sgf(game)
    assert pb in sgf
    assert pw in sgf


def test_to_sgf_escapes_names():
    game = make_game(
        make_record(my_color="black", my_name="A]B\\C\nD", opponent="O]", result="draw")
    )
    sgf = to_sgf(game)
    assert r"PB[A\]B\\C D]" in sgf
    assert r"PW[O\]]" in sgf
    assert sgf.count("\n") == 1
    assert sgf.endswith(")\n")


def test_to_sgf_date_precedence_and_fallback():
    # saved_at takes precedence over record.time.
    game = make_game(
        make_record(time="2025-12-31T23:59:59"),
        saved_at="2026-02-03T04:05:06",
    )
    sgf = to_sgf(game)
    assert "DT[2026-02-03]" in sgf
    assert "DT[2025-12-31]" not in sgf

    # No saved_at -> record.time.
    only_record = {"record": make_record(time="2025-12-31T23:59:59"), "moves": []}
    sgf2 = to_sgf(only_record)
    assert "DT[2025-12-31]" in sgf2

    # Neither date -> DT omitted, still valid SGF.
    no_date = {"record": make_record(time=""), "moves": []}
    assert "DT[" not in to_sgf(no_date)


def test_to_sgf_rejects_bad_dates():
    game = make_game()
    game["saved_at"] = "not-a-date"
    with pytest.raises(ValueError, match="saved_at"):
        to_sgf(game)

    game2 = make_game()
    game2["saved_at"] = None
    game2["record"]["time"] = "bad-time"
    with pytest.raises(ValueError, match="record.time"):
        to_sgf(game2)


def test_to_sgf_all_edges_and_empty_moves_and_flat_dict():
    moves = [[0, 0, 1], [0, 14, 2], [14, 0, 1], [14, 14, 2], [2, 3, 1]]
    game = make_game(moves=moves)
    sgf = to_sgf(game)
    assert ";B[aa];W[oa];B[ao];W[oo];B[dc])\n" in sgf

    empty = make_game(moves=[])
    sgf_empty = to_sgf(empty)
    assert sgf_empty == (
        "(;GM[4]FF[4]CA[UTF-8]AP[gomoku-bot:0.3.0]SZ[15]DT[2026-02-03]"
        "PB[小明]PW[AI]RE[B+]RU[Freestyle])\n"
    )
    assert ";B[" not in sgf_empty and ";W[" not in sgf_empty

    # A flat mapping is accepted when its "moves" is the replayable list.
    flat = make_record(my_color="white", result="draw")
    flat["moves"] = [list(move) for move in MOVES]
    sgf_flat = to_sgf(flat)
    assert "PB[AI]" in sgf_flat and "PW[小明]" in sgf_flat and "RE[0]" in sgf_flat
    assert sgf_flat.endswith(";B[hh];W[ih];B[ii];W[gg])\n")


@pytest.mark.parametrize(
    "bad_game,needle",
    [
        (None, "game"),
        ([], "game"),
        ("not a game", "game"),
        ({"record": None, "moves": []}, "record"),
        ({"record": "x", "moves": []}, "record"),
        ({"record": {}, "moves": []}, "record"),
        (make_record(), "moves"),
        ({"record": make_record(), "moves": "bad"}, "moves"),
        ({"record": make_record(), "moves": [[7, 7, 0]]}, "stone"),
        ({"record": make_record(), "moves": [[15, 0, 1]]}, "坐标越界"),
        ({"record": make_record(), "moves": [[-1, 0, 1]]}, "坐标越界"),
        ({"record": make_record(), "moves": [[7, 7]]}, "moves"),
    ],
)
def test_to_sgf_rejects_invalid_input(bad_game, needle):
    with pytest.raises(ValueError, match=needle):
        to_sgf(bad_game)


def test_export_sgf_creates_parents_returns_path_and_overwrites(tmp_path):
    game1 = make_game(make_record(result="win", my_color="black"))
    out = tmp_path / "deep" / "exports" / "game.sgf"
    result = export_sgf(game1, out)
    assert isinstance(result, Path)
    assert result == out and out.is_file()
    assert out.read_bytes() == to_sgf(game1).encode("utf-8")
    assert out.read_bytes().endswith(b")\n")
    assert not out.read_bytes().endswith(b")\r\n")

    gave2 = make_game(make_record(result="loss", my_color="white"))
    assert export_sgf(gave2, str(out)) == out
    assert out.read_text("utf-8") == to_sgf(gave2)
    assert "RE[B+]" in out.read_text("utf-8")


def test_export_sgf_rejects_bad_output_path(tmp_path):
    game = make_game()
    with pytest.raises(ValueError, match="out_path"):
        export_sgf(game, "")
    with pytest.raises(ValueError, match="out_path"):
        export_sgf(game, 123)
    with pytest.raises(ValueError, match="文件夹"):
        export_sgf(game, tmp_path)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(gamerecords, "to_sgf", lambda g: (_ for _ in ()).throw(ValueError("bad game")))
        out = tmp_path / "never" / "game.sgf"
        with pytest.raises(ValueError, match="bad game"):
            export_sgf(game, out)
        assert not out.exists()


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
def test_games_to_csv_header_full_row_quoting_and_wrapper_precedence(tmp_path):
    rec = make_record(
        index=7,
        time="2026-03-04T05:06:07",
        mode="browser-online",
        my_name="小明",
        opponent='对手,"甲"',
        my_color="white",
        result="loss",
        status="ended",
        reason="five",
        winner='对手,"甲"',
        loser="小明",
        moves=222,
        moves_clicked=111,
        duration_s=98.75,
        difficulty="hard",
        error="连接断开\n重试",
    )
    stored = save_game(rec, MOVES, directory=tmp_path, saved_at="2026-03-04T05:06:08")

    text = games_to_csv([load_game(stored)])
    assert isinstance(text, str)
    assert "\r\n" not in text
    assert '"' in text  # quoting from commas/newlines
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == CSV_HEADER
    assert rows[1] == [
        "7",
        "2026-03-04T05:06:07",
        "browser-online",
        "小明",
        '对手,"甲"',
        "white",
        "loss",
        "ended",
        "222",  # record.moves, not len(MOVES)=4
        "111",
        "98.75",
        "hard",
        '对手,"甲"',
        "小明",
        "连接断开\n重试",
    ]


def test_games_to_csv_accepts_flat_and_wrapper_and_generators(tmp_path):
    wrapped_rec = make_record(index=1, mode="browser-single", result="win")
    wrapped = load_game(
        save_game(
            wrapped_rec,
            MOVES,
            directory=tmp_path,
            saved_at="2026-01-02T03:04:05",
        )
    )
    flat = make_record(
        index=8,
        time="2026-04-05T06:07:08",
        mode="headless",
        my_name="Bob",
        opponent="Alice",
        my_color=None,
        result="unknown",
        status="stopped",
        reason=None,
        winner=None,
        loser=None,
        moves=0,
        moves_clicked=0,
        duration_s=0.0,
        difficulty=None,
        error=None,
    )

    text = games_to_csv(game for game in (wrapped, flat))
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == CSV_HEADER
    assert len(rows) == 3
    assert rows[1][0] == "1" and rows[1][5] == "black" and rows[1][8] == "4"
    assert rows[2] == [
        "8",
        "2026-04-05T06:07:08",
        "headless",
        "Bob",
        "Alice",
        "",
        "unknown",
        "stopped",
        "0",
        "0",
        "0.0",
        "",
        "",
        "",
        "",
    ]


def test_games_to_csv_empty_and_missing_fields():
    header_line = ",".join(CSV_HEADER) + "\n"
    assert games_to_csv([]) == header_line
    assert games_to_csv(iter(())) == header_line
    assert games_to_csv(()) == header_line

    partial = {"index": 3, "mode": "custom", "result": "draw"}
    text = games_to_csv([partial])
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == CSV_HEADER
    assert rows[1] == ["3", "", "custom", "", "", "", "draw", "", "", "", "", "", "", "", ""]


@pytest.mark.parametrize(
    "bad_games",
    [
        None,
        "abc",
        b"abc",
        123,
        {"record": make_record()},
        {"index": 1, "mode": "x"},
        [None],
        [123],
        ["x"],
        [{"record": "bad"}],
        [{"record": None}],
        [{"record": []}],
    ],
)
def test_games_to_csv_rejects_invalid_input(bad_games):
    with pytest.raises(ValueError, match="games|record"):
        games_to_csv(bad_games)


def test_export_csv_creates_parents_returns_path_utf8_and_overwrites(tmp_path):
    rec = make_record(my_name="小明")
    stored = load_game(
        save_game(rec, MOVES, directory=tmp_path / "src", saved_at="2026-01-02T03:04:05")
    )
    out = tmp_path / "deep" / "exports" / "games.csv"
    result = export_csv([stored], out)
    assert isinstance(result, Path)
    assert result == out and out.is_file()
    raw = out.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8") == games_to_csv([stored])
    assert "小明".encode("utf-8") in raw
    assert raw.endswith(b"\n") and b"\r\n" not in raw
    assert list(csv.reader(io.StringIO(out.read_text("utf-8"))))[1][3] == "小明"

    # Overwrite with an empty export (header only).
    assert export_csv([], str(out)) == out
    assert out.read_text("utf-8") == ",".join(CSV_HEADER) + "\n"


def test_export_csv_invalid_games_does_not_create_output(tmp_path):
    out = tmp_path / "never" / "games.csv"
    with pytest.raises(ValueError):
        export_csv(None, out)
    assert not out.exists()
    assert not out.parent.exists()

    good_out = tmp_path / "good.csv"
    with pytest.raises(ValueError, match="out_path"):
        export_csv([], "")
    with pytest.raises(ValueError, match="文件夹"):
        export_csv([], tmp_path)
    with pytest.raises(ValueError, match="out_path"):
        export_csv([], 123)
    assert not good_out.exists()
