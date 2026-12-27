#!/usr/bin/env python
"""Real Rapfi smoke test for gomoku_bot.engine.RapfiEngine.

Usage (from the project root):

    python scripts/engine_smoke.py
    python scripts/engine_smoke.py > logs/engine_smoke.log 2>&1   (or use Tee-Object)

Prints: resolved exe, engine identification, startup time, each scenario's
thinking time, returned (row, col) + algebraic square, and the raw key lines
Rapfi printed (full raw transcript is written to logs/engine_smoke_raw.log).
Exit code 0 only if every scenario returns a legal move matching expectations.
"""

from __future__ import annotations

import platform
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gomoku_bot.board import BLACK, BOARD_SIZE, WHITE  # noqa: E402
from gomoku_bot.engine import (  # noqa: E402
    DEFAULT_ENGINE_DIR,
    EngineError,
    RapfiEngine,
    find_default_exe,
)

RAW_LOG = ROOT / "logs" / "engine_smoke_raw.log"
KEY_MESSAGE_TAGS = ("OptiTime", "Speed", "Bestline", "load weight", "Evaluator set", "Load config")


def alg(row: int, col: int) -> str:
    """(row, col) zero-based -> algebraic square like H8 (col letter + 1-based row)."""
    return f"{chr(ord('A') + col)}{row + 1}"


def key_lines(raw_lines):
    """Pick the informative raw engine lines out of one search exchange."""
    picked = []
    for line in raw_lines:
        text = line.strip()
        if not text:
            continue
        if text.startswith("MESSAGE"):
            if any(tag in text for tag in KEY_MESSAGE_TAGS):
                picked.append(text)
        else:
            picked.append(text)
    return picked


def run_case(eng: RapfiEngine, name: str, moves, color, time_ms=None, expect=None, raw_log=None):
    occupied = {(r, c) for r, c, _ in moves}
    t0 = time.perf_counter()
    result = eng.best_move(moves, color, time_ms=time_ms)
    wall = time.perf_counter() - t0
    row, col = result
    legal = 0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE and (row, col) not in occupied
    matched = expect is None or result in expect
    ok = legal and matched

    color_label = "black" if color in (BLACK, "black", 1) else "white"
    effective_ms = eng.time_ms if time_ms is None else time_ms
    raw = list(eng.last_raw_lines)
    message_count = sum(1 for line in raw if line.startswith("MESSAGE"))
    keys = key_lines(raw)

    print(f"\n[{name}]")
    print(f"  side={color_label}  stones={len(moves)}  requested_time_ms={effective_ms}")
    print(f"  returned: (row={row}, col={col}) = {alg(row, col)}   wire={eng.last_move_line!r}")
    if expect is not None:
        print(f"  expected: {sorted(expect)}   matched={matched}")
    print(f"  legal_empty_point={legal}   OK={ok}")
    print(f"  wall_time={wall:.3f}s   engine_exchange={eng.last_elapsed_s:.3f}s   raw_lines={len(raw)} (MESSAGE={message_count})")
    print("  raw key output:")
    for line in keys[-8:]:
        print(f"    | {line}")
    if not keys:
        print("    | (no key lines captured)")

    if raw_log is not None:
        raw_log.append(f"\n===== {name} | side={color_label} | stones={len(moves)} | time_ms={effective_ms} | result={result} =====\n")
        raw_log.extend(line + "\n" for line in raw)
    return ok, wall, result


def main() -> int:
    print("=" * 78)
    print("Rapfi engine smoke test (gomoku_bot.engine.RapfiEngine)")
    print("=" * 78)
    print(f"python={sys.version.split()[0]}  platform={platform.platform()}")
    exe = find_default_exe()
    print(f"engine_dir={DEFAULT_ENGINE_DIR}")
    print(f"exe={exe}  ({exe.stat().st_size:,} bytes)")
    for name in ("config.toml", "model210901.bin", "mix9svqfreestyle_bsmix.bin.lz4", "mix9svqstandard_bs15.bin.lz4"):
        path = exe.parent / name
        if path.is_file():
            print(f"  asset {name}: present ({path.stat().st_size:,} bytes)")
        else:
            print(f"  asset {name}: MISSING")

    raw_log = []
    results = []
    t_start = time.perf_counter()
    with RapfiEngine(time_ms=1500, threads=2, rule=0, strength=100) as eng:
        print(f"\nstartup_time_s={eng.startup_time_s:.3f}  running={eng.is_running}")
        about = eng.about()
        print(f"about: {about}")
        print(f"handshake sent: START 15 | INFO RULE 0 | INFO TIMEOUT_TURN 1500 | INFO THREAD_NUM 2 | INFO STRENGTH 100")

        H8 = (7, 7)
        N15 = (14, 13)
        I9 = (8, 8)

        results.append(run_case(eng, "1 empty board, black, default 1500ms", [], "black",
                                expect={(7, 7)}, raw_log=raw_log))

        results.append(run_case(eng, "2 opening H8/N15/I9, white to move, default 1500ms",
                                [(*H8, BLACK), (*N15, WHITE), (*I9, BLACK)], "white",
                                raw_log=raw_log))

        results.append(run_case(eng, "3 opening H8/N15, black to move, time_ms=1000",
                                [(*H8, BLACK), (*N15, WHITE)], 1, time_ms=1000,
                                raw_log=raw_log))

        results.append(run_case(eng, "4 tactical: black four on row 7 (cols 3-6), black to move",
                                [(7, 3, BLACK), (0, 0, WHITE), (7, 4, BLACK), (1, 1, WHITE),
                                 (7, 5, BLACK), (2, 2, WHITE), (7, 6, BLACK), (3, 3, WHITE)],
                                "black", time_ms=500, expect={(7, 2), (7, 7)}, raw_log=raw_log))

        results.append(run_case(eng, "5 tactical: white four on col 8 (rows 8-11), white to move",
                                [(0, 0, BLACK), (8, 8, WHITE), (0, 1, BLACK), (9, 8, WHITE),
                                 (0, 2, BLACK), (10, 8, WHITE), (0, 3, BLACK), (11, 8, WHITE),
                                 (14, 14, BLACK)],
                                "white", time_ms=500, expect={(7, 8), (12, 8)}, raw_log=raw_log))

        results.append(run_case(eng, "6 tactical: white forced block of black four at row 0 cols 0-3",
                                [(0, 0, BLACK), (7, 7, WHITE), (0, 1, BLACK), (8, 8, WHITE),
                                 (0, 2, BLACK), (9, 9, WHITE), (0, 3, BLACK)],
                                "white", time_ms=500, expect={(0, 4)}, raw_log=raw_log))

    print("\n" + "-" * 78)
    print("YXBOARD ... DONE + YXNBEST 1 protocol variant")
    print("-" * 78)
    with RapfiEngine(time_ms=500, threads=2, protocol="yxboard") as eng_yx:
        print(f"startup_time_s={eng_yx.startup_time_s:.3f}")
        results.append(run_case(eng_yx, "7 [YXBOARD+YXNBEST 1] empty board, black",
                                [], "black", time_ms=500, expect={(7, 7)}, raw_log=raw_log))
        results.append(run_case(eng_yx, "8 [YXBOARD+YXNBEST 1] white forced block at (0,4)",
                                [(0, 0, BLACK), (7, 7, WHITE), (0, 1, BLACK), (8, 8, WHITE),
                                 (0, 2, BLACK), (9, 9, WHITE), (0, 3, BLACK)],
                                "white", time_ms=500, expect={(0, 4)}, raw_log=raw_log))

    total = time.perf_counter() - t_start
    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    for i, (ok, wall, result) in enumerate(results, 1):
        print(f"  case {i}: {'PASS' if ok else 'FAIL'}  wall={wall:.3f}s  result={result} ({alg(*result)})")
    all_ok = all(ok for ok, _, _ in results)
    print(f"total_smoke_time={total:.3f}s  cases={len(results)}  all_ok={all_ok}")

    RAW_LOG.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"Rapfi smoke raw transcript\npython={sys.version.split()[0]} platform={platform.platform()}\n"
        f"exe={exe}\n"
    )
    RAW_LOG.write_text(header + "".join(raw_log), encoding="utf-8")
    print(f"full raw transcript -> {RAW_LOG}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except EngineError as exc:
        print(f"ENGINE ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
