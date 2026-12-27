"""Offline tests for the CLI continuous-play integration and online rematch.

No engine, browser, Node bridge or network is used: BotController and the
adapter factories are replaced by small deterministic fakes, while the real
StatsStore / SeriesRunner persistence code runs against ``tmp_path``.
"""

from __future__ import annotations

import json
import logging
import csv
import re
import threading
import time
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

import pytest

from gomoku_bot import cli as cli_mod
from gomoku_bot import gamerecords
from gomoku_bot.controller import RunResult
from gomoku_bot.delay_policy import DelayPolicy
from gomoku_bot.site import REMATCH_CLICK_JS, GomokuSite
from gomoku_bot.stats import StatsStore


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
class FakeEngine:
    def __init__(self) -> None:
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def close(self) -> None:
        self.closed = True


class FakeSite:
    """Duck-typed browser snapshot site + headless client for CLI loop tests."""

    def __init__(self, headless: bool = False) -> None:
        self.headless = headless
        self.current_spec: Optional[Dict[str, Any]] = None
        self.rematch_calls = 0
        self.rematch_timeouts: List[Optional[float]] = []
        self.restart_calls: List[Any] = []
        self.start_game_calls: List[Any] = []
        self.start_result = True
        self.restart_result = True
        self.rematch_result: Any = True
        self.last_error: Optional[str] = None
        self.closed = False

    # Adapter-injected state ------------------------------------------------
    def finish(self, spec: Dict[str, Any]) -> None:
        self.current_spec = spec

    def _in_game_raw(self) -> Dict[str, Any]:
        if self.headless:
            return {
                "status": "in_game", "gameActive": True, "ended": False,
                "yourColor": "black", "moveNumber": 0, "moves": [], "result": None,
            }
        return {
            "in_game": True, "status": "playing", "my_color": "black",
            "my_turn": False, "moves": [], "ended": False, "end_info": None,
        }

    def _raw(self) -> Dict[str, Any]:
        spec = self.current_spec
        if spec is None:
            return self._in_game_raw()
        if "final_state" in spec:
            return spec["final_state"]
        final_result = spec.get("final_result")
        if final_result is None:
            return self._in_game_raw()
        moves = spec.get("moves", [])
        if self.headless:
            return {
                "status": "ended", "gameActive": False, "ended": True,
                "yourColor": spec.get("my_color", "black"),
                "moveNumber": len(moves), "moves": moves, "result": final_result,
            }
        return {
            "in_game": False, "status": "ended", "my_color": spec.get("my_color", "black"),
            "my_turn": False, "moves": moves, "ended": True, "end_info": final_result,
        }

    def state(self) -> Dict[str, Any]:
        assert self.headless
        return self._raw()

    def snapshot(self) -> Dict[str, Any]:
        return self._raw()

    # Headless / browser actions --------------------------------------------
    def create_room(self) -> Dict[str, Any]:
        return {"inviteUrl": "https://example.test/online-battle/?room=R&token=T"}

    def join_room(self, invite_url: str = "", nickname: str = "") -> Dict[str, Any]:
        return {"yourColor": "black"}

    def join_public(self, nickname: str = "") -> Dict[str, Any]:
        return {"status": "in_game", "roomId": "R", "yourColor": "black"}

    def create_private_room(self, name: str) -> Dict[str, Any]:
        return {"invite_url": "https://example.test/online-battle/?room=R&token=T"}

    def join_private_room(self, invite: str, name: str) -> bool:
        return True

    def join_as_guest(self, name: str) -> bool:
        return True

    def login_state(self) -> Dict[str, Any]:
        return {"logged_in": False}

    def start_game(self, difficulty: str = "extreme", side: str = "black") -> bool:
        self.start_game_calls.append((difficulty, side))
        if not self.start_result:
            self.last_error = "simulated start failure"
            return False
        self.current_spec = None
        return True

    def restart(self, difficulty: Optional[str] = None, side: Optional[str] = None) -> bool:
        self.restart_calls.append((difficulty, side))
        if not self.restart_result:
            self.last_error = "simulated restart failure"
            return False
        self.current_spec = None
        return True

    def rematch(self, *args: Any, **kwargs: Any) -> Any:
        self.rematch_calls += 1
        timeout = kwargs.get("timeout", args[0] if args else None)
        self.rematch_timeouts.append(timeout)
        if not self.rematch_result:
            self.last_error = "simulated rematch rejection"
            if self.headless:
                return {"ok": False, "reason": "declined", "message": "opponent declined"}
            return False
        self.current_spec = None
        if self.headless:
            return {"ok": True, "status": "started"}
        return True

    def close(self) -> None:
        self.closed = True


class FakeController:
    """Stands in for BotController; one instance is created per game."""

    specs: List[Dict[str, Any]] = []
    instances: List["FakeController"] = []

    @classmethod
    def reset(cls, specs: List[Dict[str, Any]]) -> None:
        cls.specs = list(specs)
        cls.instances = []

    def __init__(self, engine: Any, site: Any, **kwargs: Any) -> None:
        self.number = len(self.instances) + 1
        self.engine = engine
        self.site = site
        self.kwargs = kwargs
        self.instances.append(self)

    def run(self) -> RunResult:
        spec = self.specs[self.number - 1]
        target = getattr(self.site, "client", None) or self.site
        finish = getattr(target, "finish", None)
        if callable(finish):
            finish(spec)
        moves = [tuple(m) for m in spec.get("moves", [(7, 7, 1), (7, 8, 2)])]
        return RunResult(
            status=spec.get("status", "ended"),
            reason=spec.get("reason", ""),
            my_color=spec.get("my_color", "black"),
            moves=moves,
            moves_clicked=spec.get("moves_clicked", max(1, len(moves) // 2)),
            elapsed_s=spec.get("elapsed_s", 1.5),
            error=spec.get("error"),
        )


def _win(final_result_for: str = "Tester") -> Dict[str, Any]:
    if final_result_for == "me":
        return {"outcome": "win", "winner": "me", "loser": "ai", "type": "win"}
    return {"outcome": "win", "winner": "Tester", "loser": "Rival", "type": "win"}


def _loss() -> Dict[str, Any]:
    return {"outcome": "lose", "winner": "Rival", "loser": "Tester", "type": "win"}


def _invoke_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    subcommand: str,
    mode: str,
    specs: List[Dict[str, Any]],
    extra: List[str],
    site: Optional[FakeSite] = None,
    name: str = "Tester",
) -> SimpleNamespace:
    """Run cli._run(mode) with fake engine/site/controller and temp outputs."""
    FakeController.reset(specs)
    if site is None:
        site = FakeSite(headless=not mode.startswith("browser-"))
    engine = FakeEngine()
    monkeypatch.setattr(cli_mod, "_make_engine", lambda args: engine)
    if mode.startswith("browser-"):
        if mode == "browser-single":
            monkeypatch.setattr(cli_mod, "_make_single_site", lambda args, profile=None: site)
        else:
            monkeypatch.setattr(cli_mod, "_make_browser_site", lambda args, tag: site)
    else:
        monkeypatch.setattr(cli_mod, "_make_client", lambda n, log_dir, tag: site)
    monkeypatch.setattr(cli_mod, "BotController", FakeController)

    argv = [subcommand, "--name", name, "--log-dir", str(tmp_path / "logs")]
    if "--no-stats" not in extra and "--stats-path" not in extra:
        argv += ["--stats-path", str(tmp_path / "stats.jsonl")]
    if (
        "--no-records" not in extra
        and "--no-stats" not in extra
        and "--records-dir" not in extra
    ):
        argv += ["--records-dir", str(tmp_path / "records")]
    argv += list(extra)
    args = cli_mod.build_parser().parse_args(argv)
    rc = cli_mod._run(args, mode)
    return SimpleNamespace(rc=rc, site=site, engine=engine, args=args)


def _payloads(stdout: str, prefix: str) -> List[str]:
    return [line[len(prefix):] for line in stdout.splitlines() if line.startswith(prefix)]


def _json_lines(stdout: str, prefix: str) -> List[Any]:
    return [json.loads(value) for value in _payloads(stdout, prefix)]


def _marker_sequence(stdout: str) -> List[str]:
    markers = (
        "GAME=", "SUMMARY=", "GAMES=", "RESULT=", "REMATCH_ERROR=", "REMATCH_SKIPPED=",
        "RECORD=", "SGF=", "CSV=", "RECORD_ERROR=", "SGF_ERROR=", "CSV_ERROR=",
    )
    seq = []
    for line in stdout.splitlines():
        for marker in markers:
            if line.startswith(marker):
                seq.append(marker[:-1])
                break
    return seq


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------
def test_build_parser_accepts_session_flags() -> None:
    parser = cli_mod.build_parser()
    args = parser.parse_args(["selfplay", "--games", "2", "--stop-on-loss", "--no-auto-rematch"])
    assert args.games == 2
    assert args.stop_on_loss is True
    assert args.auto_rematch is False
    assert args.stats_path is None
    assert args.no_stats is False

    defaults = parser.parse_args(["host"])
    assert defaults.games == 1
    assert defaults.auto_rematch is True
    assert defaults.stop_on_loss is False
    assert defaults.stats_path is None
    assert defaults.no_stats is False

    explicit = parser.parse_args([
        "selfplay", "--games", "3", "--auto-rematch", "--stats-path", "custom.jsonl", "--no-stats",
    ])
    assert explicit.games == 3
    assert explicit.auto_rematch is True
    assert explicit.stats_path == "custom.jsonl"
    assert explicit.no_stats is True


@pytest.mark.parametrize("bad", ["0", "-1", "abc"])
def test_build_parser_rejects_non_positive_games(bad: str) -> None:
    with pytest.raises(SystemExit):
        cli_mod.build_parser().parse_args(["host", "--games", bad])


# ---------------------------------------------------------------------------
# _run / _play_series: multi-game loop, outputs, stats, exit codes
# ---------------------------------------------------------------------------
def test_run_host_two_games_prints_outputs_and_writes_stats(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [
        {
            "status": "ended", "reason": "five in a row", "final_result": _win(),
            "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1), (8, 9, 2), (9, 9, 1)],
            "moves_clicked": 3, "elapsed_s": 1.25,
        },
        {
            "status": "ended", "reason": "five in a row", "final_result": _loss(),
            "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1), (8, 9, 2), (9, 9, 1), (9, 10, 2)],
            "moves_clicked": 3, "elapsed_s": 2.5,
        },
    ]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs, extra=["--games", "2"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert result.engine.started and result.engine.closed
    assert result.site.rematch_calls == 1
    assert result.site.closed
    assert len(FakeController.instances) == 2
    first, second = FakeController.instances
    assert first is not second
    assert first.engine is second.engine is result.engine
    assert Path(first.kwargs["log_path"]).parent == tmp_path / "logs"
    assert re.fullmatch(r"events_host_\d{8}_\d{6}_g1\.jsonl", Path(first.kwargs["log_path"]).name)
    assert re.fullmatch(r"events_host_\d{8}_\d{6}_g2\.jsonl", Path(second.kwargs["log_path"]).name)
    assert first.kwargs["log_path"] != second.kwargs["log_path"]

    assert _marker_sequence(stdout) == ["GAME", "RECORD", "GAME", "RECORD", "SUMMARY", "GAMES", "RESULT"]
    assert "delay_policy" not in first.kwargs and "delay_policy" not in second.kwargs
    games = _json_lines(stdout, "GAME=")
    assert [g["index"] for g in games] == [1, 2]
    assert [g["result"] for g in games] == ["win", "loss"]
    assert [g["status"] for g in games] == ["ended", "ended"]
    assert [g["mode"] for g in games] == ["host", "host"]
    assert [g["my_name"] for g in games] == ["Tester", "Tester"]
    assert games[0]["winner"] == "Tester" and games[0]["loser"] == "Rival"
    assert games[1]["winner"] == "Rival" and games[1]["loser"] == "Tester"
    assert games[0]["moves"] == 5 and games[0]["moves_clicked"] == 3
    assert games[0]["duration_s"] == 1.25

    summary = _json_lines(stdout, "SUMMARY=")[0]
    assert summary["total"] == 2
    assert summary["wins"] == 1 and summary["losses"] == 1
    assert summary["recent"] == ["W", "L"]
    assert summary["streak"] == -1
    assert summary["black"]["games"] == 2

    all_games = _json_lines(stdout, "GAMES=")[0]
    assert all_games == games
    assert len(all_games) == 2

    final = _json_lines(stdout, "RESULT=")[0]
    assert final["status"] == "ended"
    assert len(final["moves"]) == 6
    assert final["final_state"]["ended"] is True
    assert final["final_state"]["gameActive"] is False
    assert final["final_state"]["result"]["winner"] == "Rival"
    assert final["final_state"]["yourColor"] == "black"

    stored = StatsStore(tmp_path / "stats.jsonl").load()
    assert len(stored) == 2
    assert [row["result"] for row in stored] == ["win", "loss"]

    record_paths = [Path(value) for value in _payloads(stdout, "RECORD=")]
    assert len(record_paths) == 2
    assert all(path.exists() for path in record_paths)
    assert {path.parent for path in record_paths} == {tmp_path / "records"}
    saved_games = [gamerecords.load_game(path) for path in record_paths]
    assert [doc["record"]["index"] for doc in saved_games] == [1, 2]
    assert [len(doc["moves"]) for doc in saved_games] == [5, 6]


def test_stop_on_loss_continues_after_win_then_stops_after_loss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [
        {"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)], "elapsed_s": 1.0},
        {"status": "ended", "final_result": _loss(), "moves": [(7, 7, 1), (8, 8, 2)], "elapsed_s": 2.0},
    ]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=["--games", "3", "--stop-on-loss"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert len(FakeController.instances) == 2
    assert result.site.rematch_calls == 1
    assert "REMATCH_ERROR=" not in stdout
    games = _json_lines(stdout, "GAME=")
    assert [g["result"] for g in games] == ["win", "loss"]
    summary = _json_lines(stdout, "SUMMARY=")[0]
    assert summary["total"] == 2 and summary["wins"] == 1 and summary["losses"] == 1
    assert len(StatsStore(tmp_path / "stats.jsonl").load()) == 2


@pytest.mark.parametrize(
    ("status", "expected_rc"),
    [("max_moves", 0), ("error", 1), ("timeout", 1), ("stopped", 1)],
)
def test_abnormal_status_never_auto_rematches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    status: str,
    expected_rc: int,
) -> None:
    specs = [{
        "status": status, "reason": f"simulated {status}", "final_result": None,
        "moves": [(7, 7, 1), (7, 8, 2)], "moves_clicked": 1, "elapsed_s": 0.4,
        "error": "engine exploded" if status == "error" else None,
    }]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs, extra=["--games", "3"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == expected_rc
    assert len(FakeController.instances) == 1
    assert result.site.rematch_calls == 0
    assert "REMATCH_ERROR=" not in stdout and "REMATCH_SKIPPED=" not in stdout
    assert _marker_sequence(stdout) == ["GAME", "RECORD", "SUMMARY", "GAMES", "RESULT"]
    game = _json_lines(stdout, "GAME=")[0]
    assert game["status"] == status
    assert game["result"] == "unknown"
    final = _json_lines(stdout, "RESULT=")[0]
    assert final["status"] == status
    assert final["final_state"]["gameActive"] is True  # the game itself is still live


def test_no_auto_rematch_stops_after_first_completed_game(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=["--games", "3", "--no-auto-rematch"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert len(FakeController.instances) == 1
    assert result.site.rematch_calls == 0
    assert len(_json_lines(stdout, "GAME=")) == 1
    assert _json_lines(stdout, "SUMMARY=")[0]["total"] == 1


def test_no_stats_skips_history_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    stats_path = tmp_path / "must-not-exist" / "history.jsonl"
    records_dir = tmp_path / "must-not-exist-records"
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=[
            "--games", "1", "--no-stats", "--stats-path", str(stats_path),
            "--records-dir", str(records_dir), "--export-sgf", str(tmp_path / "no-sgf"),
        ],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert not stats_path.exists()
    assert not stats_path.parent.exists()
    assert not records_dir.exists()
    assert "RECORD=" not in stdout and "SGF=" not in stdout
    summary = _json_lines(stdout, "SUMMARY=")[0]
    assert summary["total"] == 1 and summary["wins"] == 1
    assert len(_json_lines(stdout, "GAMES=")[0]) == 1


# ---------------------------------------------------------------------------
# P1: delay policy, hint-only, saved records and SGF/CSV export
# ---------------------------------------------------------------------------
def test_build_parser_accepts_p1_options() -> None:
    parser = cli_mod.build_parser()
    args = parser.parse_args([
        "host",
        "--delay-dist", "normal",
        "--long-think-prob", "0.25",
        "--long-think-extra", "1.5",
        "--delay-schedule", "1, 0.5, 2",
        "--hint-only",
        "--no-records",
        "--records-dir", "recs",
        "--export-sgf", "sgf-out",
        "--export-csv", "series.csv",
    ])
    assert args.delay_dist == "normal"
    assert args.long_think_prob == 0.25
    assert args.long_think_extra == 1.5
    assert args.delay_schedule == "1, 0.5, 2"
    assert args.hint_only is True
    assert args.no_records is True
    assert args.records_dir == "recs"
    assert args.export_sgf == "sgf-out"
    assert args.export_csv == "series.csv"
    assert args.no_stats is False

    defaults = parser.parse_args(["host"])
    assert defaults.delay_dist is None
    assert defaults.long_think_prob == 0.0
    assert defaults.long_think_extra == 0.0
    assert defaults.delay_schedule == ""
    assert defaults.hint_only is False
    assert defaults.no_records is False
    assert defaults.records_dir is None
    assert defaults.export_sgf is None
    assert defaults.export_csv is None

    for dist in ("uniform", "fixed", "normal", "lognormal"):
        assert parser.parse_args(["host", "--delay-dist", dist]).delay_dist == dist


@pytest.mark.parametrize(
    "argv",
    [
        ["host", "--delay-dist", "beta"],
        ["host", "--delay-schedule", "1,-2"],
        ["host", "--delay-schedule", "1,,2"],
        ["host", "--delay-schedule", "abc"],
        ["host", "--long-think-prob", "-0.01"],
        ["host", "--long-think-prob", "1.01"],
        ["host", "--long-think-prob", "nan"],
        ["host", "--long-think-extra", "-0.1"],
        ["host", "--long-think-extra", "inf"],
    ],
)
def test_build_parser_rejects_invalid_p1_delay_options(argv: List[str]) -> None:
    with pytest.raises(SystemExit) as info:
        cli_mod.build_parser().parse_args(argv)
    assert info.value.code == 2


def test_invalid_delay_range_exits_2_before_creating_controller(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=["--games", "2", "--delay-dist", "normal", "--delay-min", "2", "--delay-max", "0.5"],
    )
    captured = capsys.readouterr()
    assert result.rc == 2
    assert FakeController.instances == []
    assert "DELAY_ERROR=" in captured.err
    assert result.engine.closed and result.site.closed
    assert "RECORD=" not in captured.out and "CSV=" not in captured.out


def test_delay_policy_receives_normal_long_think_and_schedule(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1), (7, 8, 2)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=[
            "--games", "1", "--delay-dist", "normal",
            "--delay-min", "0.5", "--delay-max", "2.5", "--delay-seed", "42",
            "--long-think-prob", "0.3", "--long-think-extra", "1.5",
            "--delay-schedule", "0.2, 0.4, 0.6",
        ],
    )
    assert result.rc == 0
    assert len(FakeController.instances) == 1
    policy = FakeController.instances[0].kwargs["delay_policy"]
    assert isinstance(policy, DelayPolicy)
    assert policy.mode == "normal"
    assert policy.min_s == 0.5 and policy.max_s == 2.5
    assert policy.seed == 42
    assert policy.long_think_prob == 0.3
    assert policy.long_think_extra == 1.5
    assert policy.schedule == [0.2, 0.4, 0.6]
    assert policy.sample(1) == 0.4


@pytest.mark.parametrize(
    ("extra", "attribute", "expected"),
    [
        (["--delay-max", "1.2"], "max_s", 1.2),
        (["--delay-dist", "fixed", "--delay-min", "0.5"], "mode", "fixed"),
        (["--delay-schedule", "1, 2"], "schedule", [1.0, 2.0]),
        (["--long-think-prob", "0.5"], "long_think_prob", 0.5),
        (["--long-think-extra", "2"], "long_think_extra", 2.0),
    ],
)
def test_each_delay_option_activates_delay_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    extra: List[str],
    attribute: str,
    expected: Any,
) -> None:
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=["--games", "1"] + list(extra),
    )
    capsys.readouterr()
    assert result.rc == 0
    policy = FakeController.instances[0].kwargs["delay_policy"]
    assert isinstance(policy, DelayPolicy)
    assert getattr(policy, attribute) == expected


@pytest.mark.parametrize("flags", [["--hint-only"], ["--dry-run"], ["--hint-only", "--dry-run"]])
def test_hint_only_or_dry_run_sets_controller_dry_run(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    flags: List[str],
) -> None:
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=["--games", "1"] + list(flags),
    )
    capsys.readouterr()
    assert result.rc == 0
    assert FakeController.instances[0].kwargs["dry_run"] is True
    assert result.args.dry_run is ("--dry-run" in flags)
    assert result.args.hint_only is ("--hint-only" in flags)


def test_two_games_save_records_export_sgf_and_csv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records_dir = tmp_path / "custom_records"
    sgf_dir = tmp_path / "sgf_out"
    csv_path = tmp_path / "exports" / "series.csv"
    specs = [
        {
            "status": "ended", "final_result": _win(),
            "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1), (8, 9, 2), (9, 9, 1)],
            "moves_clicked": 3, "elapsed_s": 1.25,
        },
        {
            "status": "ended", "final_result": _loss(),
            "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1), (8, 9, 2), (9, 9, 1), (9, 10, 2)],
            "moves_clicked": 3, "elapsed_s": 2.5,
        },
    ]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=[
            "--games", "2",
            "--records-dir", str(records_dir),
            "--export-sgf", str(sgf_dir),
            "--export-csv", str(csv_path),
        ],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert _marker_sequence(stdout) == [
        "GAME", "RECORD", "SGF", "GAME", "RECORD", "SGF", "SUMMARY", "GAMES", "RESULT", "CSV",
    ]
    record_paths = [Path(value) for value in _payloads(stdout, "RECORD=")]
    sgf_paths = [Path(value) for value in _payloads(stdout, "SGF=")]
    assert len(record_paths) == 2 and len(sgf_paths) == 2
    assert all(path.exists() and path.parent == records_dir for path in record_paths)
    assert all(path.exists() and path.parent == sgf_dir for path in sgf_paths)
    assert [path.stem for path in sgf_paths] == [path.stem for path in record_paths]
    for path in sgf_paths:
        text = path.read_text(encoding="utf-8")
        assert ";B[" in text and ";W[" in text
        assert "GM[4]" in text and "SZ[15]" in text
    for path, expected_count in zip(record_paths, (5, 6)):
        doc = gamerecords.load_game(path)
        assert len(doc["moves"]) == expected_count

    csv_payloads = _payloads(stdout, "CSV=")
    assert csv_payloads == [str(csv_path)]
    assert csv_path.exists()
    rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 3
    assert rows[0][0] == "index" and len(rows[0]) == 15
    assert [row[0] for row in rows[1:]] == ["1", "2"]
    assert [row[6] for row in rows[1:]] == ["win", "loss"]


def test_no_records_suppresses_record_and_sgf_but_csv_still_exports(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    records_dir = tmp_path / "records_suppressed"
    sgf_dir = tmp_path / "sgf_suppressed"
    csv_path = tmp_path / "series_no_records.csv"
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1), (7, 8, 2)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="host", mode="host", specs=specs,
        extra=[
            "--games", "1", "--no-records",
            "--records-dir", str(records_dir),
            "--export-sgf", str(sgf_dir),
            "--export-csv", str(csv_path),
        ],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert not records_dir.exists()
    assert not sgf_dir.exists()
    assert "RECORD=" not in stdout and "SGF=" not in stdout
    assert _marker_sequence(stdout) == ["GAME", "SUMMARY", "GAMES", "RESULT", "CSV"]
    assert len(StatsStore(tmp_path / "stats.jsonl").load()) == 1
    rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 2 and rows[1][6] == "win"


# ---------------------------------------------------------------------------
# Auto-rematch dispatch by mode
# ---------------------------------------------------------------------------
def test_browser_single_uses_restart_not_online_rematch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [
        {"status": "ended", "final_result": _win("me"), "moves": [(7, 7, 1), (7, 8, 2)]},
        {"status": "ended", "final_result": _win("me"), "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1)]},
    ]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="single", mode="browser-single", specs=specs,
        extra=["--games", "2", "--difficulty", "hard", "--side", "white"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert result.site.start_game_calls == [("hard", "white")]
    assert result.site.restart_calls == [("hard", "white")]
    assert result.site.rematch_calls == 0
    assert len(FakeController.instances) == 2
    assert [g["result"] for g in _json_lines(stdout, "GAME=")] == ["win", "win"]
    assert [g["difficulty"] for g in _json_lines(stdout, "GAME=")] == ["hard", "hard"]
    final = _json_lines(stdout, "RESULT=")[0]
    assert final["final_state"]["result"]["outcome"] == "win"
    assert final["final_state"]["result"]["winner"] == "me"


def test_browser_online_host_calls_site_rematch_with_timeout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    specs = [
        {"status": "ended", "final_result": _win(), "moves": [(7, 7, 1), (7, 8, 2)]},
        {"status": "ended", "final_result": _loss(), "moves": [(7, 7, 1), (7, 8, 2), (8, 8, 1)]},
    ]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="browser-host", mode="browser-host", specs=specs,
        extra=["--games", "2"],
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert result.site.rematch_calls == 1
    assert result.site.rematch_timeouts == [30.0]
    assert result.site.restart_calls == []
    assert len(FakeController.instances) == 2
    assert [g["result"] for g in _json_lines(stdout, "GAME=")] == ["win", "loss"]
    final = _json_lines(stdout, "RESULT=")[0]
    assert final["final_state"]["status"] == "ended"
    assert final["final_state"]["result"]["loser"] == "Tester"


@pytest.mark.parametrize(
    ("subcommand", "mode", "headless"),
    [("public", "public", True), ("browser-public", "browser-public", False)],
)
def test_public_modes_do_not_auto_rematch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    subcommand: str,
    mode: str,
    headless: bool,
) -> None:
    site = FakeSite(headless=headless)
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand=subcommand, mode=mode, specs=specs,
        extra=["--games", "3"], site=site,
    )
    stdout = capsys.readouterr().out

    assert result.rc == 0
    assert result.site.rematch_calls == 0
    assert len(FakeController.instances) == 1
    skipped = _payloads(stdout, "REMATCH_SKIPPED=")
    assert len(skipped) == 1 and "does not auto-rematch" in skipped[0]
    assert "REMATCH_ERROR=" not in stdout
    assert _json_lines(stdout, "SUMMARY=")[0]["total"] == 1


def test_browser_online_rematch_failure_is_reported_and_nonzero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site = FakeSite(headless=False)
    site.rematch_result = False
    specs = [{"status": "ended", "final_result": _win(), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="browser-host", mode="browser-host", specs=specs,
        extra=["--games", "2"], site=site,
    )
    stdout = capsys.readouterr().out

    assert result.rc == 1
    assert len(FakeController.instances) == 1
    assert site.rematch_calls == 1
    errors = _payloads(stdout, "REMATCH_ERROR=")
    assert len(errors) == 1
    assert "simulated rematch rejection" in errors[0]
    assert _marker_sequence(stdout) == ["GAME", "RECORD", "REMATCH_ERROR", "SUMMARY", "GAMES", "RESULT"]
    assert _json_lines(stdout, "SUMMARY=")[0]["total"] == 1


def test_browser_single_restart_failure_is_reported_and_nonzero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    site = FakeSite(headless=False)
    site.restart_result = False
    specs = [{"status": "ended", "final_result": _win("me"), "moves": [(7, 7, 1)]}]
    result = _invoke_cli(
        monkeypatch, tmp_path, subcommand="single", mode="browser-single", specs=specs,
        extra=["--games", "2"], site=site,
    )
    stdout = capsys.readouterr().out

    assert result.rc == 1
    assert len(FakeController.instances) == 1
    assert site.restart_calls == [("extreme", "black")]
    assert site.rematch_calls == 0
    errors = _payloads(stdout, "REMATCH_ERROR=")
    assert len(errors) == 1 and "simulated restart failure" in errors[0]


def test_headless_rematch_waits_for_in_game_and_game_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli_mod, "_REMATCH_POLL_S", 0.001)

    class PollingClient:
        def __init__(self) -> None:
            self.states = deque([
                {"status": "ended", "gameActive": False, "ended": True, "rematchRequestedBy": "Rival"},
                {"status": "in_game", "gameActive": False, "ended": False},
                {"status": "in_game", "gameActive": True, "ended": True},  # stale guard, not ready
                {"status": "in_game", "gameActive": True, "ended": False, "gameId": 2},
            ])
            self.rematch_calls = 0
            self.state_calls = 0

        def rematch(self) -> Dict[str, Any]:
            self.rematch_calls += 1
            return {"ok": True, "status": "requested"}

        def state(self) -> Dict[str, Any]:
            self.state_calls += 1
            if len(self.states) > 1:
                return self.states.popleft()
            return self.states[0]

    client = PollingClient()
    started, reason, attempted = cli_mod._request_headless_rematch(client)
    assert (started, reason, attempted) == (True, None, True)
    assert client.rematch_calls == 1
    assert client.state_calls == 4


def test_headless_rematch_rejection_is_not_polled() -> None:
    class RejectClient:
        def __init__(self) -> None:
            self.state_calls = 0

        def rematch(self) -> Dict[str, Any]:
            return {"ok": False, "reason": "declined", "message": "opponent declined"}

        def state(self) -> Dict[str, Any]:
            self.state_calls += 1
            return {"status": "ended", "ended": True, "gameActive": False}

    client = RejectClient()
    started, reason, attempted = cli_mod._request_headless_rematch(client)
    assert (started, attempted) == (False, True)
    assert reason is not None and "declined" in reason and "opponent declined" in reason
    assert client.state_calls == 1  # one liveness check for the already-restarted race


def test_headless_rematch_race_where_opponent_already_restarted_is_success() -> None:
    class AlreadyRestartingClient:
        def __init__(self) -> None:
            self.state_calls = 0

        def rematch(self) -> Dict[str, Any]:
            # Node returns this when the opponent's request already restarted the game.
            return {"ok": False, "reason": "not_ended", "message": "当前对局尚未结束，不能请求再来一局。"}

        def state(self) -> Dict[str, Any]:
            self.state_calls += 1
            return {"status": "in_game", "gameActive": True, "ended": False, "gameId": 2}

    client = AlreadyRestartingClient()
    started, reason, attempted = cli_mod._request_headless_rematch(client)
    assert (started, reason, attempted) == (True, None, True)
    assert client.state_calls == 1


# ---------------------------------------------------------------------------
# Scripted opponent rematch acceptance
# ---------------------------------------------------------------------------
class FakeScriptedClient:
    def __init__(self, requester: str = "Tester") -> None:
        self.nickname = "ScriptedOpponent"
        self.socketId = "guest-socket"
        self.requester = requester
        self.phase = "ended"
        self.rematch_calls = 0
        self.moves: List[Any] = []
        self.state_calls = 0
        self.empty_board = [[0] * 15 for _ in range(15)]

    def state(self) -> Dict[str, Any]:
        self.state_calls += 1
        if self.phase == "ended":
            return {
                "ended": True, "gameId": 1, "gameActive": False, "yourTurn": False,
                "board": self.empty_board, "rematchRequestedBy": self.requester,
            }
        if self.phase == "in_game":
            return {
                "ended": False, "gameId": 2, "gameActive": True, "yourTurn": True,
                "board": [row[:] for row in self.empty_board], "rematchRequestedBy": None,
            }
        return {
            "ended": False, "gameId": 2, "gameActive": False, "yourTurn": False,
            "board": self.empty_board, "rematchRequestedBy": None,
        }

    def rematch(self) -> Dict[str, Any]:
        self.rematch_calls += 1
        self.phase = "in_game"
        return {"ok": True, "status": "started"}

    def move(self, row: int, col: int) -> Dict[str, Any]:
        self.moves.append((row, col))
        self.phase = "done"
        return {"ok": True}


def _wait_for(predicate: Any, timeout: float = 1.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.002)
    return bool(predicate())


def test_scripted_opponent_accepts_rematch_and_keeps_playing() -> None:
    client = FakeScriptedClient(requester="Tester")
    stop = threading.Event()
    thread = threading.Thread(
        target=cli_mod._scripted_opponent_loop,
        args=(client, stop, 0.001, "ScriptedOpponent"),
        daemon=True,
    )
    thread.start()
    try:
        assert _wait_for(lambda: bool(client.moves)), "scripted opponent did not play after rematch"
    finally:
        stop.set()
        thread.join(timeout=1.0)
    assert client.rematch_calls == 1
    assert client.moves == [(7, 7)]
    assert not thread.is_alive()


def test_scripted_opponent_does_not_accept_its_own_rematch_request() -> None:
    client = FakeScriptedClient(requester="ScriptedOpponent")
    stop = threading.Event()
    thread = threading.Thread(
        target=cli_mod._scripted_opponent_loop,
        args=(client, stop, 0.001, "ScriptedOpponent"),
        daemon=True,
    )
    thread.start()
    try:
        assert _wait_for(lambda: client.state_calls >= 3)
    finally:
        stop.set()
        thread.join(timeout=1.0)
    assert client.rematch_calls == 0
    assert client.moves == []
    assert not thread.is_alive()


# ---------------------------------------------------------------------------
# GomokuSite.rematch (offline simulated page)
# ---------------------------------------------------------------------------
class FakeRematchPage:
    def __init__(self, responses: List[Dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls = 0
        self.scripts: List[str] = []

    def evaluate(self, script: str) -> Dict[str, Any]:
        self.scripts.append(script)
        result = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return result


class RematchTestSite(GomokuSite):
    """Bypass Playwright startup; provide only what rematch() touches."""

    def __init__(self, page: Optional[FakeRematchPage], snapshots: List[Dict[str, Any]]) -> None:
        self._page = page
        self.snapshots = list(snapshots)
        self.snapshot_calls = 0
        self.last_error: Optional[str] = "stale error"
        self.poll_interval = 0.002
        self._last_click: Optional[Dict[str, Any]] = {"row": 7, "col": 7}
        self.log = logging.getLogger("test.gomoku_site.rematch")
        self._rematch_clock = time.monotonic

    def snapshot(self) -> Dict[str, Any]:
        self.snapshot_calls += 1
        index = min(self.snapshot_calls - 1, len(self.snapshots) - 1)
        return self.snapshots[index]


def test_site_rematch_waits_for_enabled_button_then_new_game() -> None:
    page = FakeRematchPage([
        {"ok": False, "reason": "disabled", "text": "再来一局"},
        {"ok": True, "text": "接受再来一局(30)"},
    ])
    site = RematchTestSite(page, [
        {"in_game": False, "status": "ended", "seq": 10},
        {"in_game": True, "status": "playing", "my_color": "white", "seq": 12},
    ])
    assert site.rematch(timeout=1.0) is True
    assert page.calls == 2
    assert page.scripts == [REMATCH_CLICK_JS, REMATCH_CLICK_JS]
    assert site.snapshot_calls == 2
    assert site.last_error is None
    assert site._last_click is None  # new game can click the same cell again


def test_site_rematch_times_out_while_button_stays_disabled() -> None:
    page = FakeRematchPage([{"ok": False, "reason": "disabled", "text": "再来一局"}])
    site = RematchTestSite(page, [{"in_game": False, "status": "ended"}])
    assert site.rematch(timeout=0.02) is False
    assert page.calls >= 2
    assert site.snapshot_calls == 0
    assert site.last_error is not None
    assert "timed out" in site.last_error
    assert "disabled" in site.last_error
    assert site._last_click is not None


def test_site_rematch_times_out_when_click_does_not_restart_game() -> None:
    page = FakeRematchPage([{"ok": True, "text": "再来一局"}])
    site = RematchTestSite(page, [{"in_game": False, "status": "ended", "seq": 11}])
    assert site.rematch(timeout=0.02) is False
    assert page.calls == 1  # only one click request
    assert site.snapshot_calls >= 2
    assert site.last_error is not None
    assert "timed out" in site.last_error
    assert "waiting for game restart" in site.last_error
    assert site._last_click is not None


def test_site_rematch_without_page_fails_immediately() -> None:
    site = RematchTestSite(None, [])
    assert site.rematch(timeout=0.01) is False
    assert site.last_error == "rematch: no page"
