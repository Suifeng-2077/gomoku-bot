"""Real Rapfi integration tests for gomoku_bot.engine.RapfiEngine.

Run from the project root:

    python -m pytest tests/test_engine.py -v

Most tests share one persistent Rapfi process (module-scoped fixture, 500 ms
per move).  A few tests start their own engine (default 1500 ms timing,
YXBOARD/YXNBEST protocol).  The fake-engine tests at the bottom exercise
ERROR / timeout / MESSAGE filtering paths without needing Rapfi.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku_bot.board import BLACK, BOARD_SIZE, EMPTY, WHITE  # noqa: E402
from gomoku_bot.engine import (  # noqa: E402
    DEFAULT_ENGINE_DIR,
    EngineError,
    EngineProtocolError,
    EngineTimeout,
    RapfiEngine,
    find_default_exe,
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def alg(name: str) -> tuple[int, int]:
    """Algebraic square (column letter A-O, row 1-15) -> (row, col), zero-based.

    H8 -> (7, 7) center; N15 -> (14, 13) bottom-right corner.
    """
    col = ord(name[0].upper()) - ord("A")
    row = int(name[1:]) - 1
    return row, col


def occupied_cells(moves):
    return {(r, c) for r, c, _ in moves}


def assert_legal_move(result, moves):
    assert isinstance(result, tuple) and len(result) == 2, result
    row, col = result
    assert isinstance(row, int) and isinstance(col, int)
    assert 0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE, f"out of board: {result}"
    assert (row, col) not in occupied_cells(moves), f"occupied cell returned: {result}"


H8 = alg("H8")
N15 = alg("N15")
I9 = alg("I9")
assert H8 == (7, 7) and N15 == (14, 13) and I9 == (8, 8)

OPENING_BLACK_TO_MOVE = [(*H8, BLACK), (*N15, WHITE)]              # 2 stones, black's turn
OPENING_WHITE_TO_MOVE = OPENING_BLACK_TO_MOVE + [(*I9, BLACK)]     # 3 stones, white's turn


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture(scope="module")
def engine():
    eng = RapfiEngine(time_ms=500, threads=2, rule=0, strength=100)
    eng.start()
    try:
        yield eng
    finally:
        eng.close()


# --------------------------------------------------------------------------- #
# Real Rapfi tests
# --------------------------------------------------------------------------- #
def test_default_exe_is_pbrain_rapfi_under_engines_rapfi():
    exe = find_default_exe()
    assert exe == (DEFAULT_ENGINE_DIR / "pbrain-rapfi.exe").resolve()
    assert exe.is_file()
    assert exe.stat().st_size > 1_000_000
    # Config + weights needed by Rapfi sit next to the executable.
    for name in ("config.toml", "model210901.bin", "mix9svqfreestyle_bsmix.bin.lz4"):
        assert (exe.parent / name).is_file(), name


def test_startup_handshake_and_state(engine):
    assert engine.is_running
    assert engine.startup_time_s is not None and 0 < engine.startup_time_s < 15.0
    sent = [line for direction, line in engine.transcript if direction == ">>"]
    for expected in ("START 15", "INFO RULE 0", "INFO TIMEOUT_TURN 500", "INFO THREAD_NUM 2", "INFO STRENGTH 100"):
        assert expected in sent, f"missing handshake line {expected!r}"


def test_empty_board_black_returns_center_and_raw_diagnostics(engine):
    moves = []
    result = engine.best_move(moves, "black")
    assert result == (7, 7), f"Rapfi should open at the center, got {result}"
    assert_legal_move(result, moves)
    # The wrapper exposes what the engine actually printed: MESSAGE diagnostics
    # followed by the bare move line, which is the last line of the exchange.
    assert engine.last_move_line == "7,7"
    assert any(line.startswith("MESSAGE ") for line in engine.last_raw_lines)
    assert engine.last_raw_lines[-1].strip() == "7,7"
    assert engine.last_elapsed_s is not None and engine.last_elapsed_s < 3.0


def test_black_after_opening_returns_legal_empty_point(engine):
    moves = list(OPENING_BLACK_TO_MOVE)  # H8, N15 -> black to move
    result = engine.best_move(moves, "black")
    assert_legal_move(result, moves)
    assert engine.last_move_line == f"{result[1]},{result[0]}"
    assert engine.last_elapsed_s is not None and engine.last_elapsed_s < 5.0


def test_white_after_opening_returns_legal_empty_point(engine):
    moves = list(OPENING_WHITE_TO_MOVE)  # H8, N15, I9 -> white to move
    result = engine.best_move(moves, "white")
    assert_legal_move(result, moves)
    assert engine.last_move_line == f"{result[1]},{result[0]}"
    assert engine.last_elapsed_s is not None and engine.last_elapsed_s < 5.0


def test_both_colors_accept_string_and_integer_aliases(engine):
    moves_black = list(OPENING_BLACK_TO_MOVE)
    for alias in ("black", 1):
        result = engine.best_move(moves_black, alias, time_ms=150)
        assert_legal_move(result, moves_black)
    moves_white = list(OPENING_WHITE_TO_MOVE)
    for alias in ("white", 2):
        result = engine.best_move(moves_white, alias, time_ms=150)
        assert_legal_move(result, moves_white)


def test_tactical_black_four_completes_five_row7(engine):
    # Black (engine) owns row 7, cols 3..6 -> must play (7,2) or (7,7).
    # Wire coordinates are x=col,y=row, so a transposed mapping would fail here.
    moves = [
        (7, 3, BLACK), (0, 0, WHITE),
        (7, 4, BLACK), (1, 1, WHITE),
        (7, 5, BLACK), (2, 2, WHITE),
        (7, 6, BLACK), (3, 3, WHITE),
    ]
    result = engine.best_move(moves, "black", time_ms=500)
    assert result in {(7, 2), (7, 7)}, f"expected black to complete five on row 7, got {result}"
    assert_legal_move(result, moves)


def test_tactical_white_four_completes_five_col8(engine):
    # White (engine) owns (row, col) = (8,8), (9,8), (10,8), (11,8): a vertical
    # four in col 8 -> must play (7,8) or (12,8) (wire "8,7" or "8,12").
    # Black also has a four (row 0, cols 0..3); white must win immediately.
    moves = [
        (0, 0, BLACK), (8, 8, WHITE),
        (0, 1, BLACK), (9, 8, WHITE),
        (0, 2, BLACK), (10, 8, WHITE),
        (0, 3, BLACK), (11, 8, WHITE),
        (14, 14, BLACK),
    ]
    result = engine.best_move(moves, "white", time_ms=500)
    assert result in {(7, 8), (12, 8)}, f"expected white to complete five on col 8, got {result}"
    assert_legal_move(result, moves)


def test_white_blocks_black_four_at_row0_col4(engine):
    # Black has row 0, cols 0..3. White has no immediate win and must block at
    # (row=0, col=4); the wire answer is "4,0".  This pins down the x/y order.
    moves = [
        (0, 0, BLACK), (7, 7, WHITE),
        (0, 1, BLACK), (8, 8, WHITE),
        (0, 2, BLACK), (9, 9, WHITE),
        (0, 3, BLACK),
    ]
    result = engine.best_move(moves, "white", time_ms=500)
    assert result == (0, 4), f"expected the forced block at (0,4), got {result}"


def test_per_call_time_ms_override_updates_info_timeout(engine):
    # Default fixture timeout is 500 ms; ask for 900 ms on a quiet position.
    moves = [(*H8, BLACK)]
    result = engine.best_move(moves, "white", time_ms=900)
    assert_legal_move(result, moves)
    sent = [line for direction, line in engine.transcript if direction == ">>"]
    assert "INFO TIMEOUT_TURN 900" in sent
    assert engine.last_elapsed_s is not None
    assert 0.5 <= engine.last_elapsed_s <= 0.9 + 3.0, engine.last_elapsed_s

    # The next call without an override must restore the constructor default
    # (500 ms for this fixture) by re-sending INFO TIMEOUT_TURN before BOARD.
    result = engine.best_move(moves, "white")
    assert_legal_move(result, moves)
    sent = [line for direction, line in engine.transcript if direction == ">>"]
    last_900 = max(i for i, line in enumerate(sent) if line == "INFO TIMEOUT_TURN 900")
    last_500 = max(i for i, line in enumerate(sent) if line == "INFO TIMEOUT_TURN 500")
    assert last_500 > last_900, "default timeout must be restored after a per-call override"
    assert engine.last_elapsed_s is not None and 0.2 <= engine.last_elapsed_s <= 0.5 + 3.0, engine.last_elapsed_s


def test_default_constructor_uses_1500ms_two_threads_and_closes_cleanly():
    moves = [(*H8, BLACK)]
    with RapfiEngine() as eng:  # all defaults: time_ms=1500, threads=2, rule=0, strength=100
        assert eng.time_ms == 1500 and eng.threads == 2 and eng.rule == 0 and eng.strength == 100
        assert eng.exe_path == (DEFAULT_ENGINE_DIR / "pbrain-rapfi.exe").resolve()
        assert eng.is_running
        assert eng.startup_time_s is not None and eng.startup_time_s < 15.0
        result = eng.best_move(moves, "white")
        assert_legal_move(result, moves)
        sent = [line for direction, line in eng.transcript if direction == ">>"]
        for expected in ("START 15", "INFO RULE 0", "INFO TIMEOUT_TURN 1500", "INFO THREAD_NUM 2", "INFO STRENGTH 100"):
            assert expected in sent
        elapsed = eng.last_elapsed_s
        assert elapsed is not None
        assert 1.0 <= elapsed <= 1.5 + 5.0, f"default 1500ms search took {elapsed:.3f}s"
    assert not eng.is_running
    eng.close()  # idempotent
    eng.close()


def test_about_reports_rapfi_version(engine):
    info = engine.about()
    assert 'name="Rapfi"' in info and "version=" in info


def test_yxboard_plus_yxnbest_protocol_variant():
    with RapfiEngine(time_ms=400, threads=2, protocol="yxboard") as eng:
        assert eng.best_move([], "black") == (7, 7)
        moves = [
            (7, 3, BLACK), (0, 0, WHITE),
            (7, 4, BLACK), (1, 1, WHITE),
            (7, 5, BLACK), (2, 2, WHITE),
            (7, 6, BLACK), (3, 3, WHITE),
        ]
        result = eng.best_move(moves, "black", time_ms=500)
        assert result in {(7, 2), (7, 7)}
        moves = [
            (0, 0, BLACK), (7, 7, WHITE),
            (0, 1, BLACK), (8, 8, WHITE),
            (0, 2, BLACK), (9, 9, WHITE),
            (0, 3, BLACK),
        ]
        assert eng.best_move(moves, "white", time_ms=500) == (0, 4)
        sent = [line for direction, line in eng.transcript if direction == ">>"]
        assert "YXBOARD" in sent and "YXNBEST 1" in sent
        assert "BOARD" not in sent
    assert not eng.is_running  # context manager closed the process


def test_invalid_inputs_raise_value_error_without_breaking_engine(engine):
    with pytest.raises(ValueError):
        engine.best_move([], "white")  # white cannot move first
    with pytest.raises(ValueError):
        engine.best_move([(7, 7, BLACK)], "black")  # black already moved
    with pytest.raises(ValueError):
        engine.best_move([(7, 7, BLACK), (7, 8, BLACK)], "white")  # not alternating
    with pytest.raises(ValueError):
        engine.best_move([(15, 0, BLACK)], "black")  # outside board
    with pytest.raises(ValueError):
        engine.best_move([(7, 7, BLACK), (7, 7, WHITE)], "black")  # duplicate cell
    with pytest.raises(ValueError):
        engine.best_move([(7, 7, BLACK), (7, 8, WHITE)], "black", time_ms=0)
    for bad_color in ("green", 3, None, True):
        with pytest.raises(ValueError):
            engine.best_move([], bad_color)
    # The engine was never disturbed by rejected inputs.
    assert engine.is_running
    assert engine.best_move([], "black") == (7, 7)


# --------------------------------------------------------------------------- #
# Fake-engine tests: ERROR lines, timeout, coordinate-looking diagnostics
# --------------------------------------------------------------------------- #
FAKE_ENGINE_SOURCE = r'''
import sys

args = [a for a in sys.argv[1:] if a != "--force-utf8"]
mode = args[0] if args else "normal"


def out(text):
    sys.stdout.write(text + "\n")
    sys.stdout.flush()


out('MESSAGE Load config from "config.toml"')
out("MESSAGE Evaluator set to mix9svq.")


def respond_move():
    if mode == "error":
        out("MESSAGE Depth 3-4 | Eval 12 | Time 0ms | H7 G8")
        out("ERROR simulated search failure")
        return
    if mode == "occupied":
        out("7,7")
        return
    if mode == "outofboard":
        out("15,3")
        return
    out("MESSAGE Depth 2-3 | Eval -428 | Time 0ms | H5 G6")
    out("MESSAGE Bestline G7 G6 G9")
    out("MESSAGE 7,7 looks like a coordinate but sits inside a message")
    out("DEBUG 1,2 should be ignored")
    out("INFO string with 3,4 should be ignored")
    out("7,6")


while True:
    line = sys.stdin.readline()
    if not line:
        break
    cmd = line.strip().upper()
    if cmd.startswith("START"):
        out("OK")
    elif cmd == "RESTART":
        out("OK")
    elif cmd == "ABOUT":
        out('name="FakeRapfi", version="0.0", author="test", country="test"')
    elif cmd.startswith("INFO"):
        if mode == "infoerror":
            out("ERROR bad option value")
    elif cmd == "END":
        break
    elif cmd == "YXSTOP":
        if mode == "timeout":
            out("7,7")
    elif cmd == "BOARD":
        while True:
            entry = sys.stdin.readline()
            if not entry or entry.strip().upper() == "DONE":
                break
        if mode == "timeout":
            continue  # stay "thinking" until YXSTOP arrives
        respond_move()
    elif cmd == "YXBOARD":
        while True:
            entry = sys.stdin.readline()
            if not entry or entry.strip().upper() == "DONE":
                break
    elif cmd.startswith("YXNBEST"):
        if mode != "timeout":
            respond_move()
'''


def _make_fake_engine(tmp_path: Path, mode: str) -> RapfiEngine:
    script = tmp_path / "fake_rapfi.py"
    script.write_text(FAKE_ENGINE_SOURCE, encoding="utf-8")
    if os.name == "nt":
        wrapper = tmp_path / "fake_rapfi.cmd"
        wrapper.write_text(
            f'@echo off\r\n"{sys.executable}" -u "{script}" %*\r\n', encoding="mbcs"
        )
    else:
        wrapper = tmp_path / "fake_rapfi.sh"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -u "{script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return RapfiEngine(
        exe_path=str(wrapper),
        workdir=str(tmp_path),
        time_ms=100,
        threads=2,
        strength=100,
        extra_args=[mode],
        grace_s=0.4,
        startup_timeout_s=5.0,
    )


def test_fake_engine_takes_only_bare_coordinate_line(tmp_path):
    with _make_fake_engine(tmp_path, "normal") as eng:
        # MESSAGE/DEBUG/INFO lines embed coordinates (even "7,7") but must be
        # ignored; the only real answer line is the final "7,6" -> (row 6, col 7).
        assert eng.best_move([], "black") == (6, 7)
        assert eng.last_move_line == "7,6"
        assert any("7,7 looks like a coordinate" in line for line in eng.last_raw_lines)


def test_fake_engine_error_line_raises_engine_error(tmp_path):
    with _make_fake_engine(tmp_path, "error") as eng:
        with pytest.raises(EngineError, match="simulated search failure"):
            eng.best_move([], "black")
        # ERROR is not a move and must not be returned as a coordinate.


def test_fake_engine_timeout_raises_and_stops_search(tmp_path):
    with _make_fake_engine(tmp_path, "timeout") as eng:
        started = time.perf_counter()
        with pytest.raises(EngineTimeout):
            eng.best_move([], "black", time_ms=100)
        elapsed = time.perf_counter() - started
        assert 0.3 <= elapsed < 3.0, f"timeout took {elapsed:.3f}s (budget was 0.5s)"
        sent = [line for direction, line in eng.transcript if direction == ">>"]
        assert "YXSTOP" in sent


def test_fake_engine_rejects_occupied_and_out_of_board_moves(tmp_path):
    with _make_fake_engine(tmp_path, "occupied") as eng:
        moves = [(7, 7, BLACK)]
        with pytest.raises(EngineProtocolError, match="occupied"):
            eng.best_move(moves, "white")
    with _make_fake_engine(tmp_path, "outofboard") as eng:
        with pytest.raises(EngineProtocolError, match="out-of-board"):
            eng.best_move([], "black")


def test_fake_engine_startup_error_is_reported(tmp_path):
    eng = _make_fake_engine(tmp_path, "infoerror")
    try:
        with pytest.raises(EngineError, match="bad option value"):
            eng.start()
    finally:
        eng.close()
    assert not eng.is_running
