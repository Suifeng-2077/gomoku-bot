"""Tests for gomoku_bot.session: GameRecord and SeriesRunner."""

from __future__ import annotations

import json
from datetime import datetime

import pytest

from gomoku_bot.session import GameRecord, SeriesRunner
from gomoku_bot.stats import (
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_UNKNOWN,
    RESULT_WIN,
    StatsStore,
)

RECORD_KEYS = [
    "index",
    "time",
    "mode",
    "my_name",
    "opponent",
    "my_color",
    "result",
    "status",
    "reason",
    "winner",
    "loser",
    "moves",
    "moves_clicked",
    "duration_s",
    "difficulty",
    "error",
]

WIN_STATE = {"status": "ended", "result": {"outcome": "win", "winner": "me", "loser": "ai", "text": "win"}}
LOSS_STATE = {"status": "ended", "result": {"outcome": "lose", "winner": "ai", "loser": "me", "text": "lose"}}
DRAW_STATE = {"status": "ended", "result": {"outcome": "draw", "winner": None, "loser": None, "text": "draw"}}


def run_result(**overrides):
    """Mimic BotController.RunResult.to_dict()."""
    data = {
        "status": "ended",
        "reason": "game is no longer active",
        "my_color": "black",
        "moves": [[7, 7, 1], [7, 8, 2], [8, 8, 1], [6, 6, 2]],
        "moves_clicked": 2,
        "elapsed_s": 12.5,
        "error": None,
    }
    data.update(overrides)
    return data


def record_outcome(runner, outcome="win", **overrides):
    state = {"win": WIN_STATE, "loss": LOSS_STATE, "draw": DRAW_STATE}.get(outcome)
    return runner.record_game(run_result(**overrides), state)


# ---------------------------------------------------------------------------
# GameRecord
# ---------------------------------------------------------------------------
def test_game_record_to_dict_all_fields_in_order():
    rec = GameRecord(
        index=3,
        time="2026-01-02T03:04:05",
        mode="browser-single",
        my_name="Alice",
        opponent="AI",
        my_color="white",
        result="win",
        status="ended",
        reason="done",
        winner="me",
        loser="ai",
        moves=24,
        moves_clicked=12,
        duration_s=33.5,
        difficulty="easy",
        error=None,
    )
    d = rec.to_dict()
    assert list(d) == RECORD_KEYS
    assert d == {
        "index": 3,
        "time": "2026-01-02T03:04:05",
        "mode": "browser-single",
        "my_name": "Alice",
        "opponent": "AI",
        "my_color": "white",
        "result": "win",
        "status": "ended",
        "reason": "done",
        "winner": "me",
        "loser": "ai",
        "moves": 24,
        "moves_clicked": 12,
        "duration_s": 33.5,
        "difficulty": "easy",
        "error": None,
    }
    assert json.loads(json.dumps(d)) == d
    assert rec.to_dict() is not d  # fresh dict every call
    assert rec.to_dict() == d


# ---------------------------------------------------------------------------
# SeriesRunner.record_game
# ---------------------------------------------------------------------------
def test_record_game_basic_fields_and_store_write(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    runner = SeriesRunner(
        max_games=3,
        mode="browser-single",
        name="Alice",
        opponent="AI",
        difficulty="easy",
        store=store,
    )
    before = datetime.now()
    rec = runner.record_game(run_result(), WIN_STATE)

    assert isinstance(rec, GameRecord)
    assert rec.index == 1
    assert isinstance(rec.time, str) and datetime.fromisoformat(rec.time)
    assert abs((datetime.fromisoformat(rec.time) - before).total_seconds()) < 10
    assert rec.mode == "browser-single"
    assert rec.my_name == "Alice"
    assert rec.opponent == "AI"
    assert rec.my_color == "black"
    assert rec.result == RESULT_WIN
    assert rec.status == "ended"
    assert rec.reason == "game is no longer active"
    assert rec.winner == "me"
    assert rec.loser == "ai"
    assert rec.moves == 4
    assert rec.moves_clicked == 2
    assert rec.duration_s == 12.5
    assert rec.difficulty == "easy"
    assert rec.error is None

    assert runner.games_played == 1
    assert runner.records == [rec]
    stored = store.load()
    assert len(stored) == 1
    assert stored[0] == rec.to_dict()
    assert stored[0]["time"] == rec.time


def test_record_game_my_color_fallback_override_and_none():
    runner = SeriesRunner()
    rec = runner.record_game(run_result(my_color="white"), LOSS_STATE)
    assert rec.my_color == "white"
    assert rec.result == RESULT_LOSS
    assert rec.winner == "ai" and rec.loser == "me"

    rec2 = runner.record_game(run_result(my_color="white"), None, my_color="BLACK")
    assert rec2.my_color == "black"

    rec3 = runner.record_game(run_result(my_color="black"), None, my_color="w")
    assert rec3.my_color == "white"

    rec4 = runner.record_game(run_result(my_color=None), None)
    assert rec4.my_color is None

    rec5 = runner.record_game(run_result(my_color="purple"), None)
    assert rec5.my_color is None


def test_record_game_normalizes_each_final_state_shape():
    # headless protocol (nicknames, case-insensitive)
    runner = SeriesRunner(mode="host", name="Alice", opponent="Bob")
    headless_win = {"status": "ended", "result": {"outcome": "win", "winner": "Alice", "loser": "Bob", "type": "win"}}
    rec = runner.record_game(run_result(), headless_win)
    assert rec.result == RESULT_WIN and rec.winner == "Alice" and rec.loser == "Bob"

    headless_loss = {"status": "ended", "result": {"outcome": "lose", "winner": "Bob", "loser": "alice", "type": "resign"}}
    rec = runner.record_game(run_result(), headless_loss)
    assert rec.result == RESULT_LOSS and rec.winner == "Bob" and rec.loser == "alice"

    headless_draw = {"status": "ended", "result": {"outcome": "draw", "winner": None, "loser": None, "type": "draw"}}
    rec = runner.record_game(run_result(), headless_draw)
    assert rec.result == RESULT_DRAW and rec.winner is None and rec.loser is None

    headless_gone = {"status": "ended", "result": {"outcome": "gone", "winner": None, "loser": None, "type": "gone"}}
    rec = runner.record_game(run_result(), headless_gone)
    assert rec.result == RESULT_UNKNOWN

    # browser online (end_info nicknames)
    runner2 = SeriesRunner(mode="browser-online", name=" Alice ")
    online_win = {"status": "ended", "end_info": {"winner": "ALICE", "loser": "Bob", "type": "win"}, "result": None}
    rec = runner2.record_game(run_result(), online_win)
    assert rec.result == RESULT_WIN and rec.winner == "ALICE" and rec.loser == "Bob"

    online_loss = {"status": "ended", "end_info": {"winner": "Bob", "loser": "alice", "type": "resign"}}
    rec = runner2.record_game(run_result(), online_loss)
    assert rec.result == RESULT_LOSS and rec.winner == "Bob" and rec.loser == "alice"

    online_draw = {"status": "ended", "end_info": {"winner": None, "loser": None, "type": "draw"}}
    rec = runner2.record_game(run_result(), online_draw)
    assert rec.result == RESULT_DRAW

    # browser single-player (me/ai markers) without a store
    runner3 = SeriesRunner(mode="browser-single")
    rec = runner3.record_game(run_result(), WIN_STATE)
    assert rec.result == RESULT_WIN and rec.winner == "me" and rec.loser == "ai"
    rec = runner3.record_game(run_result(), LOSS_STATE)
    assert rec.result == RESULT_LOSS and rec.winner == "ai" and rec.loser == "me"
    rec = runner3.record_game(run_result(), DRAW_STATE)
    assert rec.result == RESULT_DRAW


def test_record_game_end_info_takes_priority_over_result():
    runner = SeriesRunner(name="Alice")
    state = {
        "status": "ended",
        "end_info": {"winner": "Alice", "loser": "Bob", "type": "win"},
        "result": {"outcome": "lose", "winner": "ai", "loser": "me"},
    }
    rec = runner.record_game(run_result(), state)
    assert rec.result == RESULT_WIN
    assert rec.winner == "Alice" and rec.loser == "Bob"


def test_record_game_handles_missing_or_bad_final_state():
    runner = SeriesRunner(name="Alice")
    for bad in (None, {}, [], "x", 42, {"status": "ended", "ended": True}):
        rec = runner.record_game(run_result(), bad)
        assert rec.result == RESULT_UNKNOWN
        assert rec.winner is None and rec.loser is None


def test_record_game_indices_increment_and_time_is_iso():
    runner = SeriesRunner(max_games=5, name="Alice")
    recs = [record_outcome(runner, "win") for _ in range(3)]
    assert [r.index for r in recs] == [1, 2, 3]
    assert runner.games_played == 3
    for r in recs:
        assert datetime.fromisoformat(r.time)


def test_record_game_loads_metrics_from_result_dict():
    runner = SeriesRunner()
    rec = runner.record_game(
        run_result(
            status="max_moves",
            reason="clicked 100 moves",
            moves=[[i, i % 15, 1] for i in range(100)],
            moves_clicked=100,
            elapsed_s=0.1 + 0.2,
        ),
        None,
    )
    assert rec.status == "max_moves"
    assert rec.reason == "clicked 100 moves"
    assert rec.moves == 100
    assert rec.moves_clicked == 100
    assert rec.duration_s == pytest.approx(0.30000000000000004)
    assert rec.result == RESULT_UNKNOWN


def test_record_game_reason_and_error_empty_become_none():
    runner = SeriesRunner()
    rec = runner.record_game(run_result(reason="", error=""), WIN_STATE)
    assert rec.reason is None and rec.error is None
    rec = runner.record_game(run_result(error="engine crashed", reason="  "), None)
    assert rec.error == "engine crashed" and rec.reason is None


def test_record_game_difficulty_constructor_and_final_state_fallback():
    runner = SeriesRunner()
    rec = runner.record_game(run_result(), {"difficulty": "extreme", **WIN_STATE})
    assert rec.difficulty == "extreme"

    runner2 = SeriesRunner(difficulty="hard")
    rec2 = runner2.record_game(run_result(), {"difficulty": "extreme", **WIN_STATE})
    assert rec2.difficulty == "hard"


def test_record_game_accepts_runresult_like_object():
    class FakeRunResult:
        def to_dict(self):
            return run_result(status="timeout", reason="waiting for game start", moves=[], moves_clicked=0, elapsed_s=0.0)

    runner = SeriesRunner()
    rec = runner.record_game(FakeRunResult(), None)
    assert rec.status == "timeout" and rec.reason == "waiting for game start"
    assert rec.moves == 0 and rec.moves_clicked == 0 and rec.duration_s == 0.0

    with pytest.raises(TypeError):
        runner.record_game(123, None)  # type: ignore[arg-type]


def test_record_game_tolerates_missing_result_keys():
    runner = SeriesRunner()
    rec = runner.record_game({}, None)
    assert rec.status == ""
    assert rec.reason is None
    assert rec.moves == 0 and rec.moves_clicked == 0 and rec.duration_s == 0.0
    assert rec.my_color is None and rec.error is None and rec.result == RESULT_UNKNOWN


# ---------------------------------------------------------------------------
# callbacks
# ---------------------------------------------------------------------------
def test_on_record_callback_receives_same_object_after_store_write(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    seen = []

    def on_record(rec):
        seen.append((rec, rec.index, rec.result, len(store.load())))

    runner = SeriesRunner(max_games=3, name="Alice", store=store, on_record=on_record)
    r1 = record_outcome(runner, "win")
    r2 = record_outcome(runner, "loss")

    assert [item[1] for item in seen] == [1, 2]
    assert [item[2] for item in seen] == [RESULT_WIN, RESULT_LOSS]
    assert seen[0][0] is r1 and seen[1][0] is r2
    # the store is written before the callback runs
    assert seen[0][3] == 1 and seen[1][3] == 2
    assert [r["result"] for r in store.load()] == ["win", "loss"]


def test_on_record_optional_none_is_fine():
    runner = SeriesRunner(on_record=None)
    rec = runner.record_game(run_result(), WIN_STATE)
    assert rec.index == 1


# ---------------------------------------------------------------------------
# summary()
# ---------------------------------------------------------------------------
def test_summary_with_store_includes_preexisting_history(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    store.record({"result": "win", "my_color": "black", "moves": 10, "duration_s": 5.0})

    runner = SeriesRunner(max_games=10, store=store, name="Alice")
    assert runner.games_played == 0  # local count only
    runner.record_game(run_result(), WIN_STATE)
    runner.record_game(run_result(my_color="white"), LOSS_STATE)

    assert runner.games_played == 2
    assert len(store.load()) == 3
    s = runner.summary()
    assert s == store.summary()
    assert s["total"] == 3
    assert (s["wins"], s["losses"]) == (2, 1)
    assert s["streak"] == -1
    assert s["best_streak"] == 2
    assert s["recent"] == ["W", "W", "L"]
    assert s["avg_moves"] == pytest.approx((10 + 4 + 4) / 3)
    assert s["avg_duration_s"] == pytest.approx((5.0 + 12.5 + 12.5) / 3)
    assert s["black"] == {"games": 2, "wins": 2, "losses": 0}
    assert s["white"] == {"games": 1, "wins": 0, "losses": 1}


def test_summary_without_store_recomputed_from_local_records():
    runner = SeriesRunner(max_games=5, name="Alice")
    runner.record_game(run_result(moves=[[1, 1, 1]]), WIN_STATE)
    runner.record_game(run_result(my_color="white", moves=[[1, 1, 1], [2, 2, 2]], elapsed_s=8.0), WIN_STATE)
    runner.record_game(
        run_result(moves=[[1, 1, 1], [2, 2, 2], [3, 3, 3]], elapsed_s=10.0),
        LOSS_STATE,
    )
    s = runner.summary()
    assert s["total"] == 3
    assert (s["wins"], s["losses"], s["draws"], s["unknown"]) == (2, 1, 0, 0)
    assert s["win_rate"] == pytest.approx(2 / 3)
    assert s["streak"] == -1
    assert s["best_streak"] == 2
    assert s["recent"] == ["W", "W", "L"]
    assert s["avg_moves"] == pytest.approx(2.0)
    assert s["avg_duration_s"] == pytest.approx((12.5 + 8.0 + 10.0) / 3)
    assert s["black"] == {"games": 2, "wins": 1, "losses": 1}
    assert s["white"] == {"games": 1, "wins": 1, "losses": 0}

    empty = SeriesRunner().summary()
    assert empty["total"] == 0 and empty["recent"] == [] and empty["win_rate"] == 0.0


# ---------------------------------------------------------------------------
# should_continue policy
# ---------------------------------------------------------------------------
def test_default_max_games_is_one():
    runner = SeriesRunner()
    assert runner.max_games == 1
    rec = record_outcome(runner, "win")
    assert rec.result == RESULT_WIN
    assert runner.should_continue(rec) is False


def test_max_games_limit():
    runner = SeriesRunner(max_games=3)
    r1 = record_outcome(runner, "win")
    assert runner.should_continue(r1) is True
    r2 = record_outcome(runner, "draw")
    assert runner.should_continue(r2) is True
    r3 = record_outcome(runner, "win")
    assert runner.games_played == 3
    assert runner.should_continue(r3) is False


def test_stop_on_loss_enabled_stops_only_on_loss():
    runner = SeriesRunner(max_games=10, stop_on_loss=True)
    win = record_outcome(runner, "win")
    assert runner.should_continue(win) is True
    draw = record_outcome(runner, "draw")
    assert runner.should_continue(draw) is True
    loss = record_outcome(runner, "loss")
    assert loss.result == RESULT_LOSS
    assert runner.should_continue(loss) is False


def test_stop_on_loss_disabled_continues_after_loss():
    runner = SeriesRunner(max_games=10, stop_on_loss=False)
    loss = record_outcome(runner, "loss")
    assert runner.should_continue(loss) is True


@pytest.mark.parametrize("status", ["error", "timeout", "stopped", "max_moves"])
def test_abnormal_status_never_continues(status):
    runner = SeriesRunner(max_games=10, stop_on_loss=False)
    # even with a "win" result, unfinished/abnormal statuses stop the series
    rec = record_outcome(runner, "win", status=status)
    assert rec.status == status
    assert runner.should_continue(rec) is False


def test_normal_ended_statuses_continue_while_under_limit():
    runner = SeriesRunner(max_games=10, name="Alice")
    rec_win = record_outcome(runner, "win", status="ended")
    rec_draw = record_outcome(runner, "draw", status="ended")
    rec_unknown = record_outcome(runner, "unknown", status="ended")
    assert rec_unknown.result == RESULT_UNKNOWN
    assert runner.should_continue(rec_win) is True
    assert runner.should_continue(rec_draw) is True
    assert runner.should_continue(rec_unknown) is True


def test_should_stop_callback_is_checked_first():
    calls = []
    flag = {"stop": False}

    def should_stop():
        calls.append(1)
        return flag["stop"]

    runner = SeriesRunner(max_games=10, should_stop=should_stop)
    rec = record_outcome(runner, "win")
    assert runner.should_continue(rec) is True
    assert len(calls) == 1
    flag["stop"] = True
    assert runner.should_continue(rec) is False
    assert len(calls) == 2

    # should_stop wins even when loss / limit would otherwise allow or deny
    runner2 = SeriesRunner(max_games=10, stop_on_loss=False, should_stop=lambda: True)
    loss = record_outcome(runner2, "loss")
    assert runner2.should_continue(loss) is False

    # and even before any record exists
    runner3 = SeriesRunner(max_games=5, should_stop=lambda: True)
    assert runner3.should_continue(None) is False


def test_should_continue_uses_local_count_not_store_history(tmp_path):
    store = StatsStore(tmp_path / "history.jsonl")
    for _ in range(3):
        store.record({"result": "win"})
    runner = SeriesRunner(max_games=1, store=store, name="Alice")
    assert runner.games_played == 0
    rec = record_outcome(runner, "win")
    assert runner.games_played == 1
    assert runner.should_continue(rec) is False
    assert runner.summary()["total"] == 4


def test_should_continue_after_draw_or_win_with_custom_limit():
    runner = SeriesRunner(max_games=2, stop_on_loss=True)
    first = record_outcome(runner, "draw")
    assert runner.should_continue(first) is True
    second = record_outcome(runner, "win")
    assert runner.should_continue(second) is False
