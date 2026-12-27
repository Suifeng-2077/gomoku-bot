"""Tests for gomoku_bot.stats: result normalisation, JSONL store, summary."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from gomoku_bot import stats
from gomoku_bot.stats import (
    DEFAULT_STATS_PATH,
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_UNKNOWN,
    RESULT_WIN,
    ROOT,
    StatsStore,
    extract_result,
    normalize_color,
    normalize_result,
    summarize,
)

SUMMARY_KEYS = {
    "total",
    "wins",
    "losses",
    "draws",
    "unknown",
    "win_rate",
    "streak",
    "best_streak",
    "black",
    "white",
    "avg_moves",
    "avg_duration_s",
    "recent",
}


# ---------------------------------------------------------------------------
# constants / defaults
# ---------------------------------------------------------------------------
def test_constants_and_default_path():
    assert (RESULT_WIN, RESULT_LOSS, RESULT_DRAW, RESULT_UNKNOWN) == ("win", "loss", "draw", "unknown")
    assert ROOT == Path(stats.__file__).resolve().parent.parent
    assert (ROOT / "gomoku_bot").is_dir()
    assert DEFAULT_STATS_PATH == ROOT / "games" / "history.jsonl"
    assert stats.DEFAULT_STATS_PATH == DEFAULT_STATS_PATH
    assert StatsStore().path == DEFAULT_STATS_PATH
    assert StatsStore(str(ROOT / "games" / "x.jsonl")).path == ROOT / "games" / "x.jsonl"


# ---------------------------------------------------------------------------
# normalize_result -- (a) browser single-player
# ---------------------------------------------------------------------------
def test_normalize_single_player_outcome():
    assert normalize_result({"result": {"outcome": "win", "winner": "me", "loser": "ai", "text": "win"}}) == RESULT_WIN
    assert normalize_result({"result": {"outcome": "lose", "winner": "ai", "loser": "me", "text": "lose"}}) == RESULT_LOSS
    assert normalize_result({"result": {"outcome": "draw", "winner": None, "loser": None, "text": "draw"}}) == RESULT_DRAW


def test_normalize_single_player_winner_markers_when_outcome_missing_or_unknown():
    assert normalize_result({"result": {"winner": "me", "loser": "ai"}}) == RESULT_WIN
    assert normalize_result({"result": {"winner": "ai", "loser": "me"}}) == RESULT_LOSS
    assert normalize_result({"result": {"outcome": "unknown", "winner": "me", "loser": "ai"}}) == RESULT_WIN
    assert normalize_result({"result": {"outcome": "unknown", "winner": "ai", "loser": "me"}}) == RESULT_LOSS
    # markers are case-insensitive / trimmed
    assert normalize_result({"result": {"winner": " ME ", "loser": "AI"}}) == RESULT_WIN
    assert normalize_result({"result": {"winner": "AI", "loser": " ME "}}) == RESULT_LOSS


def test_normalize_single_player_undetermined_is_unknown():
    assert normalize_result({"result": {"outcome": "unknown", "winner": None, "loser": None, "text": None}}) == RESULT_UNKNOWN
    assert normalize_result({"result": {"outcome": "weird", "winner": "someone", "loser": "else"}}) == RESULT_UNKNOWN
    assert normalize_result({"result": {"text": "..."}}) == RESULT_UNKNOWN


# ---------------------------------------------------------------------------
# normalize_result -- (b) browser-free protocol
# ---------------------------------------------------------------------------
def test_normalize_headless_outcomes():
    state = {"status": "ended", "result": {"outcome": "win", "winner": "Alice", "loser": "Bob", "type": "win"}}
    assert normalize_result(state, mode="headless", my_name="Alice") == RESULT_WIN
    state = {"result": {"outcome": "lose", "winner": "Bob", "loser": "Alice", "type": "win"}}
    assert normalize_result(state, my_name="Alice") == RESULT_LOSS
    state = {"result": {"outcome": "draw", "winner": None, "loser": None, "type": "draw"}}
    assert normalize_result(state, my_name="Alice") == RESULT_DRAW
    # outcome alone is enough when no my_name is supplied
    assert normalize_result({"result": {"outcome": "win"}}) == RESULT_WIN
    assert normalize_result({"result": {"outcome": "lose"}}) == RESULT_LOSS
    assert normalize_result({"result": {"outcome": "draw"}}) == RESULT_DRAW


def test_normalize_headless_gone_is_unknown():
    gone = {"result": {"outcome": "gone", "winner": None, "loser": None, "type": "gone", "reason": "room closed"}}
    assert normalize_result(gone, my_name="Alice") == RESULT_UNKNOWN
    assert normalize_result({"result": {"type": "gone", "winner": "Alice"}}, my_name="Alice") == RESULT_UNKNOWN
    assert normalize_result({"result": {"outcome": "unknown", "winner": None, "loser": None}}, my_name="Alice") == RESULT_UNKNOWN


def test_normalize_headless_compares_nickname_case_insensitively_and_trimmed():
    win_by_name = {"result": {"outcome": "unknown", "winner": "Alice", "loser": "Bob", "type": "win"}}
    loss_by_name = {"result": {"outcome": "unknown", "winner": "Bob", "loser": "Alice", "type": "resign"}}
    assert normalize_result(win_by_name, my_name=" alice ") == RESULT_WIN
    assert normalize_result(loss_by_name, my_name="ALICE") == RESULT_LOSS
    # my_name missing / unrelated + no deciding outcome -> unknown
    assert normalize_result(win_by_name) == RESULT_UNKNOWN
    assert normalize_result(win_by_name, my_name="Carol") == RESULT_UNKNOWN
    assert normalize_result({"result": {"winner": "Alice", "loser": "Bob"}}, my_name="alice") == RESULT_WIN
    assert normalize_result({"result": {"winner": "Alice", "loser": "Bob"}}, my_name="bob") == RESULT_LOSS


# ---------------------------------------------------------------------------
# normalize_result -- (c) browser online
# ---------------------------------------------------------------------------
def test_normalize_browser_online_end_info():
    win = {"status": "ended", "end_info": {"winner": "MyBot", "loser": "Guest", "type": "win"}}
    assert normalize_result(win, mode="browser-online", my_name=" mybot ") == RESULT_WIN
    loss = {"status": "ended", "end_info": {"winner": "Guest", "loser": "MyBot", "type": "resign"}}
    assert normalize_result(loss, mode="browser-online", my_name="MYBOT") == RESULT_LOSS
    draw = {"status": "ended", "end_info": {"winner": None, "loser": None, "type": "draw"}}
    assert normalize_result(draw, my_name="MyBot") == RESULT_DRAW
    assert normalize_result(draw) == RESULT_DRAW  # draw needs no name
    other = {"end_info": {"winner": "X", "loser": "Y", "type": "win"}}
    assert normalize_result(other, my_name="MyBot") == RESULT_UNKNOWN
    assert normalize_result({"end_info": {"winner": "MyBot", "loser": "Guest", "type": "win"}}) == RESULT_UNKNOWN


def test_normalize_browser_online_falls_back_to_result_when_end_info_missing():
    state = {"status": "ended", "end_info": None, "result": {"winner": "Guest", "loser": "MyBot", "type": "win"}}
    assert normalize_result(state, my_name="MyBot") == RESULT_LOSS
    state = {"end_info": None, "result": None}
    assert normalize_result(state, my_name="MyBot") == RESULT_UNKNOWN
    # end_info takes priority when both are present
    both = {
        "end_info": {"winner": "MyBot", "loser": "Guest", "type": "win"},
        "result": {"outcome": "lose", "winner": "ai", "loser": "me"},
    }
    assert normalize_result(both, my_name="MyBot") == RESULT_WIN


def test_normalize_invalid_final_states():
    for bad in (None, {}, [], "win", 42, {"status": "ended"}, {"ended": True, "foo": "bar"}):
        assert normalize_result(bad, my_name="Alice") == RESULT_UNKNOWN
    assert normalize_result({"result": "draw"}) == RESULT_DRAW
    assert normalize_result({"outcome": "win", "winner": "me"}) == RESULT_WIN


def test_extract_result_prefers_dict_with_winner_or_loser():
    end = {"winner": "A", "loser": "B", "type": "win"}
    res = {"outcome": "win", "winner": "me", "loser": "ai"}
    assert extract_result({"end_info": end, "result": res}) is end
    assert extract_result({"end_info": None, "result": res}) is res
    assert extract_result({"result": res}) is res
    assert extract_result(None) is None
    assert extract_result({}) is None
    assert extract_result({"status": "ended"}) is None
    direct = {"winner": "A", "loser": "B"}
    assert extract_result(direct) is direct


def test_normalize_color():
    assert normalize_color("black") == "black"
    assert normalize_color(" BLACK ") == "black"
    assert normalize_color("b") == "black"
    assert normalize_color("1") == "black"
    assert normalize_color(1) == "black"
    assert normalize_color("white") == "white"
    assert normalize_color("W") == "white"
    assert normalize_color("2") == "white"
    assert normalize_color(2) == "white"
    for bad in (None, "", "red", 3, True, False, [], {}):
        assert normalize_color(bad) is None


# ---------------------------------------------------------------------------
# StatsStore: record / load / reset
# ---------------------------------------------------------------------------
def test_stats_store_missing_file_is_empty(tmp_path):
    store = StatsStore(tmp_path / "no" / "such" / "history.jsonl")
    assert store.load() == []
    assert store.summary()["total"] == 0


def test_record_fills_time_creates_dirs_and_appends(tmp_path):
    path = tmp_path / "deep" / "nested" / "history.jsonl"
    store = StatsStore(path)
    original = {"result": "win", "moves": 20}
    returned = store.record(original)

    # caller's dict is not mutated; returned entry carries an ISO local time
    assert original == {"result": "win", "moves": 20}
    assert returned["result"] == "win" and returned["moves"] == 20
    assert isinstance(returned["time"], str) and returned["time"]
    datetime.fromisoformat(returned["time"])
    assert path.is_file()

    second = store.record({"result": "loss", "time": "2026-01-02T03:04:05"})
    assert second["time"] == "2026-01-02T03:04:05"

    # a fresh instance sees the appended history in order
    games = StatsStore(path).load()
    assert games == [returned, second]

    # appending again does not overwrite previous lines
    StatsStore(path).record({"result": "draw"})
    assert len(store.load()) == 3
    assert [g["result"] for g in store.load()] == ["win", "loss", "draw"]


def test_record_rejects_non_dict(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    with pytest.raises(TypeError):
        store.record(["not", "a", "dict"])  # type: ignore[arg-type]


def test_load_skips_corrupted_and_non_dict_lines(tmp_path):
    path = tmp_path / "history.jsonl"
    good1 = json.dumps({"index": 1, "result": "win"}, ensure_ascii=False)
    good2 = json.dumps({"index": 2, "result": "loss", "my_name": "\u5c0f\u9ed1"}, ensure_ascii=False)
    raw = "\n".join(
        [
            good1,
            "{broken json",
            "",
            "   ",
            "[1, 2, 3]",
            "42",
            '"just a string"',
            "null",
            good2,
        ]
    ).encode("utf-8") + b"\n"
    raw += b"\xff\xfe not utf-8 at all\n"
    path.write_bytes(raw)

    store = StatsStore(path)
    games = store.load()
    assert [g["index"] for g in games] == [1, 2]
    assert games[1]["my_name"] == "\u5c0f\u9ed1"
    summary = store.summary()
    assert summary["total"] == 2
    assert summary["wins"] == 1 and summary["losses"] == 1


def test_load_tolerates_utf8_bom(tmp_path):
    path = tmp_path / "history.jsonl"
    line = json.dumps({"result": "win"}, ensure_ascii=False) + "\n"
    path.write_bytes(b"\xef\xbb\xbf" + line.encode("utf-8"))
    assert StatsStore(path).load() == [{"result": "win"}]


def test_record_writes_real_utf8_jsonl(tmp_path):
    path = tmp_path / "history.jsonl"
    store = StatsStore(path)
    returned = store.record({"my_name": "\u5c0f\u9ed1", "result": "win"})
    data = path.read_bytes()
    assert "\u5c0f\u9ed1".encode("utf-8") in data  # ensure_ascii=False
    lines = [ln for ln in data.decode("utf-8").splitlines() if ln.strip()]
    assert len(lines) == 1
    assert json.loads(lines[0]) == returned


def test_reset_removes_history_and_is_idempotent(tmp_path):
    path = tmp_path / "history.jsonl"
    store = StatsStore(path)
    store.record({"result": "win"})
    store.record({"result": "loss"})
    assert len(store.load()) == 2
    store.reset()
    assert not path.exists()
    assert store.load() == []
    assert store.summary() == summarize([])
    store.reset()  # second reset is a no-op
    threshold = tmp_path / "threshold.jsonl"
    threshold.write_text("keep me", encoding="utf-8")
    StatsStore(threshold).reset()
    assert not threshold.exists()


# ---------------------------------------------------------------------------
# summarize / summary
# ---------------------------------------------------------------------------
def test_empty_summary_shape_and_defaults():
    s = summarize([])
    assert set(s) == SUMMARY_KEYS
    assert s == {
        "total": 0,
        "wins": 0,
        "losses": 0,
        "draws": 0,
        "unknown": 0,
        "win_rate": 0.0,
        "streak": 0,
        "best_streak": 0,
        "black": {"games": 0, "wins": 0, "losses": 0},
        "white": {"games": 0, "wins": 0, "losses": 0},
        "avg_moves": 0.0,
        "avg_duration_s": 0.0,
        "recent": [],
    }
    assert isinstance(s["win_rate"], float)
    assert isinstance(s["avg_moves"], float)
    assert isinstance(s["avg_duration_s"], float)
    # StatsStore.summary() on an empty/missing file gives the same shape
    assert StatsStore(Path("does-not-exist-anywhere") / "x.jsonl").summary()["total"] == 0


def test_summary_streaks_win_rate_recent_colors_and_averages(tmp_path):
    path = tmp_path / "history.jsonl"
    store = StatsStore(path)
    results = ["win", "win", "loss", "win", "win", "win", "draw", "win", "loss", "loss"]
    for i, r in enumerate(results):
        store.record(
            {
                "result": r,
                "my_color": "black" if i % 2 == 0 else "white",
                "moves": 10 + i,
                "duration_s": float(i),
            }
        )
    s = store.summary()
    assert set(s) == SUMMARY_KEYS
    assert s["total"] == 10
    assert (s["wins"], s["losses"], s["draws"], s["unknown"]) == (6, 3, 1, 0)
    assert s["win_rate"] == pytest.approx(6 / 10)
    assert s["streak"] == -2
    assert s["best_streak"] == 3
    # black = indices 0,2,4,6,8 -> W,L,W,D,L ; white = 1,3,5,7,9 -> W,W,W,W,L
    assert s["black"] == {"games": 5, "wins": 2, "losses": 2}
    assert s["white"] == {"games": 5, "wins": 4, "losses": 1}
    assert s["avg_moves"] == pytest.approx((10 + 11 + 12 + 13 + 14 + 15 + 16 + 17 + 18 + 19) / 10)
    assert s["avg_duration_s"] == pytest.approx((0 + 1 + 2 + 3 + 4 + 5 + 6 + 7 + 8 + 9) / 10)
    assert s["recent"] == list("WWLWWWDWLL")


def test_summary_draw_and_unknown_reset_streak_and_recent_caps_at_ten():
    seq = ["win", "win", "draw", "win", "win", "unknown", "win", "loss", "win", "win", "win", "draw"]
    s = summarize([{"result": r} for r in seq])
    assert s["total"] == 12
    assert (s["wins"], s["losses"], s["draws"], s["unknown"]) == (8, 1, 2, 1)
    assert s["win_rate"] == pytest.approx(8 / 11)  # unknown excluded from denominator
    assert s["streak"] == 0  # ended on a draw
    assert s["best_streak"] == 3
    assert s["recent"] == list("DWW?WLWWWD")
    assert len(s["recent"]) == 10

    # draw resets a win streak
    s2 = summarize([{"result": "win"}, {"result": "win"}, {"result": "draw"}])
    assert s2["streak"] == 0 and s2["best_streak"] == 2
    # unknown resets too
    s3 = summarize([{"result": "win"}, {"result": "unknown"}, {"result": "win"}])
    assert s3["streak"] == 1 and s3["best_streak"] == 1
    assert s3["recent"] == ["W", "?", "W"]
    assert s3["win_rate"] == pytest.approx(1.0)
    # a loss streak is negative and only wins count for best_streak
    s4 = summarize([{"result": "loss"}, {"result": "loss"}, {"result": "loss"}])
    assert s4["streak"] == -3 and s4["best_streak"] == 0 and s4["win_rate"] == 0.0


def test_summary_recent_keeps_last_ten_old_to_new():
    seq = ["win", "loss"] * 6  # 12 games
    s = summarize([{"result": r} for r in seq])
    assert s["total"] == 12
    assert s["recent"] == list("WLWLWLWLWL")


def test_summary_counts_draws_and_unknowns_in_color_games():
    games = [
        {"result": "win", "my_color": "black"},
        {"result": "loss", "my_color": "BLACK"},
        {"result": "draw", "my_color": "black"},
        {"result": "unknown", "my_color": "black"},
        {"result": "win", "my_color": "white"},
        {"result": "loss", "my_color": "w"},
        {"result": "win", "my_color": None},
        {"result": "win"},
    ]
    s = summarize(games)
    assert s["total"] == 8
    assert (s["wins"], s["losses"], s["draws"], s["unknown"]) == (4, 2, 1, 1)
    assert s["win_rate"] == pytest.approx(4 / 7)
    assert s["black"] == {"games": 4, "wins": 1, "losses": 1}
    assert s["white"] == {"games": 2, "wins": 1, "losses": 1}
    assert s["streak"] == 2
    assert s["best_streak"] == 2
    assert s["avg_moves"] == 0.0 and s["avg_duration_s"] == 0.0
    assert s["recent"] == ["W", "L", "D", "?", "W", "L", "W", "W"]


def test_summarize_helpers_and_tolerant_numeric_fields():
    # non-dict entries are ignored, generators are accepted
    gen = (g for g in [{"result": "win"}, "junk", None, 42, {"result": "loss"}])
    s = summarize(gen)
    assert s["total"] == 2 and s["wins"] == 1 and s["losses"] == 1
    assert summarize(None)["total"] == 0  # type: ignore[arg-type]

    # moves list -> len; numeric moves averaged; bool/str ignored
    games = [
        {"result": "win", "moves": 10, "duration_s": 2.0},
        {"result": "loss", "moves": [1, 2, 3, 4], "duration_s": 4.0},
        {"result": "draw", "moves": "bad", "duration_s": None},
        {"result": "win", "moves": True, "elapsed_s": 6.0},
    ]
    s = summarize(games)
    assert s["avg_moves"] == pytest.approx((10 + 4) / 2)
    assert s["avg_duration_s"] == pytest.approx((2.0 + 4.0 + 6.0) / 3)


def test_summary_result_aliases_and_missing_result_count_as_unknown():
    games = [
        {"result": "win"},
        {"result": "W"},
        {"result": "lose"},
        {"result": "L"},
        {"result": "draw"},
        {"result": "?"},
        {"result": "garbage"},
        {},
        {"result": None},
        {"result": 123},
    ]
    s = summarize(games)
    assert s["total"] == 10
    assert (s["wins"], s["losses"], s["draws"], s["unknown"]) == (2, 2, 1, 5)
    assert s["win_rate"] == pytest.approx(2 / 5)
    assert s["streak"] == 0
    assert s["best_streak"] == 2  # the first two entries are both wins
    assert s["recent"] == ["W", "W", "L", "L", "D", "?", "?", "?", "?", "?"]


def test_summary_recomputes_after_new_records(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    assert store.summary()["total"] == 0
    store.record({"result": "win"})
    assert store.summary()["wins"] == 1
    store.record({"result": "loss"})
    store.record({"result": "loss"})
    s = store.summary()
    assert s["total"] == 3 and s["streak"] == -2 and s["best_streak"] == 1
    assert s["recent"] == ["W", "L", "L"]
