"""Bot state machine: observe gomoku.com, ask Rapfi, click a cell.

The controller is deliberately adapter-agnostic:
  * site.snapshot() -> dict with in_game, my_color, my_turn, board, moves, status
  * site.click_cell(row, col) -> bool
  * engine.best_move(moves, our_color, time_ms=...) -> (row, col)
"""

from __future__ import annotations

import json
import logging
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .board import BLACK, EMPTY, WHITE, Move, board_from_moves

log = logging.getLogger("gomoku_bot.controller")


@dataclass
class RunResult:
    status: str
    reason: str = ""
    my_color: Optional[str] = None
    moves: List[Move] = field(default_factory=list)
    moves_clicked: int = 0
    elapsed_s: float = 0.0
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "my_color": self.my_color,
            "moves": [list(m) for m in self.moves],
            "moves_clicked": self.moves_clicked,
            "elapsed_s": round(self.elapsed_s, 2),
            "error": self.error,
        }


def _norm_moves(raw: Sequence[Any]) -> List[Move]:
    out: List[Move] = []
    for item in raw or []:
        if isinstance(item, dict):
            out.append((int(item["row"]), int(item["col"]), int(item.get("stone", item.get("stoneType", 0)))))
        else:
            r, c, s = item
            out.append((int(r), int(c), int(s)))
    return out


def _color_name(color: Any) -> Optional[str]:
    if color is None:
        return None
    if isinstance(color, str):
        c = color.strip().lower()
        if c in ("black", "b", "1"):
            return "black"
        if c in ("white", "w", "2"):
            return "white"
        return None
    return {BLACK: "black", WHITE: "white"}.get(int(color))


def _color_int(color: Any) -> Optional[int]:
    name = _color_name(color)
    return {"black": BLACK, "white": WHITE}.get(name) if name else None


def turn_from_moves(moves: Sequence[Move], my_color: Any) -> bool:
    """Whose turn is it, from the authoritative move list?"""
    my = _color_int(my_color)
    if my is None:
        return False
    next_stone = BLACK if len(moves) % 2 == 0 else WHITE
    return next_stone == my


def infer_my_color(moves: Sequence[Move], my_turn: Optional[bool] = None) -> Optional[int]:
    """Fallback when the site adapter could not report playerColor.

    If it is our turn and counts are equal we are Black; if counts differ by one
    (Black has one more) we are White. If it is not our turn we cannot know from
    counts alone.
    """
    if my_turn is False:
        return None
    b = sum(1 for _, _, s in moves if s == BLACK)
    w = sum(1 for _, _, s in moves if s == WHITE)
    if b == w:
        return BLACK
    if b == w + 1:
        return WHITE
    return None


class BotController:
    def __init__(
        self,
        engine: Any,
        site: Any,
        *,
        time_ms: int = 1500,
        poll_interval: float = 0.12,
        confirm_timeout: float = 5.0,
        start_timeout: float = 300.0,
        max_moves: int = 100,
        dry_run: bool = False,
        click_delay: float = 0.0,
        delay_min: float = 0.0,
        delay_max: Optional[float] = None,
        delay_mode: str = "uniform",
        delay_seed: Optional[int] = None,
        delay_policy: Any = None,
        log_path: Optional[str] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_snapshot: Optional[Callable[[Dict[str, Any]], None]] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.engine = engine
        self.site = site
        self.time_ms = int(time_ms)
        self.poll_interval = float(poll_interval)
        self.confirm_timeout = float(confirm_timeout)
        self.start_timeout = float(start_timeout)
        self.max_moves = int(max_moves)
        self.dry_run = bool(dry_run)
        self.click_delay = float(click_delay)
        self.delay_min = float(delay_min)
        self.delay_max = None if delay_max is None else float(delay_max)
        self.delay_mode = str(delay_mode or "uniform").lower()
        if self.delay_mode not in ("uniform", "fixed"):
            raise ValueError("delay_mode must be 'uniform' or 'fixed'")
        if self.delay_min < 0 or (self.delay_max is not None and self.delay_max < self.delay_min):
            raise ValueError("require 0 <= delay_min <= delay_max")
        # Optional DelayPolicy (gomoku_bot.delay_policy): when provided it
        # replaces the delay_min/delay_max/delay_mode/delay_seed sampling.
        if delay_policy is not None and not callable(getattr(delay_policy, "sample", None)):
            raise ValueError("delay_policy 必须提供可调用的 sample(move_index) 方法")
        self.delay_policy = delay_policy
        self._rng = random.Random(delay_seed) if delay_seed is not None else random.Random()
        self._delay_key: Optional[Tuple[int, int, int]] = None
        self._delay_target: Optional[float] = None
        self._turn_started_at: Optional[float] = None
        self.sleep = sleep
        self.clock = clock
        self.on_event = on_event
        self.on_snapshot = on_snapshot
        self.should_stop = should_stop
        self._log_fh = None
        if log_path:
            self._log_fh = open(log_path, "a", encoding="utf-8")

    # ------------------------------------------------------------------ utils
    def _emit(self, event: str, **fields: Any) -> None:
        rec = {"t": round(self.clock(), 3), "event": event, **fields}
        if self._log_fh:
            self._log_fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._log_fh.flush()
        if self.on_event:
            try:
                self.on_event(rec)
            except Exception:  # listener must not break the game loop
                log.exception("on_event failed")
        log.info("%s %s", event, fields if fields else "")

    def _close_log(self) -> None:
        if self._log_fh:
            try:
                self._log_fh.close()
            except Exception:
                pass
            self._log_fh = None

    def _notify_snapshot(self, snap: Dict[str, Any]) -> None:
        if not self.on_snapshot:
            return
        try:
            self.on_snapshot(snap)
        except Exception:
            log.debug("on_snapshot failed", exc_info=True)

    def _stop_requested(self) -> bool:
        try:
            return bool(self.should_stop and self.should_stop())
        except Exception:
            return False

    # ------------------------------------------------------------------- main
    def run(self) -> RunResult:
        t0 = self.clock()
        result = RunResult(status="error")
        seen_game = False
        moves_clicked = 0
        pending: Optional[Tuple[int, int, int, float]] = None  # row, col, move_count_before, clicked_at
        last_hint_sig: Optional[Tuple[int, int, int]] = None
        my_color_name: Optional[str] = None
        last_moves: List[Move] = []

        try:
            # 1. wait for game start
            while True:
                snap = self.site.snapshot()
                self._notify_snapshot(snap)
                if self._stop_requested():
                    result = RunResult(status="stopped", reason="stop requested", elapsed_s=self.clock() - t0)
                    self._emit("stopped")
                    return result
                moves = _norm_moves(snap.get("moves"))
                if snap.get("in_game") and (moves or snap.get("board")):
                    seen_game = True
                    last_moves = moves
                    my_color_name = _color_name(snap.get("my_color"))
                    break
                if self.clock() - t0 > self.start_timeout:
                    result = RunResult(status="timeout", reason="waiting for game start")
                    return result
                self.sleep(self.poll_interval)

            self._emit("game_seen", my_color=my_color_name, moves=len(last_moves))

            # 2. main loop
            while True:
                snap = self.site.snapshot()
                self._notify_snapshot(snap)
                if self._stop_requested():
                    result = RunResult(
                        status="stopped", reason="stop requested", my_color=my_color_name,
                        moves=last_moves, moves_clicked=moves_clicked, elapsed_s=self.clock() - t0,
                    )
                    self._emit("stopped")
                    return result
                in_game = bool(snap.get("in_game"))
                moves = _norm_moves(snap.get("moves"))
                board = snap.get("board")
                last_moves = moves

                if not in_game:
                    result = RunResult(
                        status="ended",
                        reason="game is no longer active",
                        my_color=my_color_name,
                        moves=moves,
                        moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0,
                    )
                    self._emit("game_end", moves=len(moves))
                    return result

                if moves_clicked >= self.max_moves:
                    result = RunResult(
                        status="max_moves",
                        reason=f"clicked {moves_clicked} moves",
                        my_color=my_color_name,
                        moves=moves,
                        moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0,
                    )
                    return result

                # resolve pending click confirmation
                if pending is not None:
                    pr, pc, before_count, clicked_at = pending
                    if len(moves) > before_count:
                        pending = None
                        self._emit("move_confirmed", row=pr, col=pc, moves=len(moves))
                    elif self.clock() - clicked_at > self.confirm_timeout:
                        # No confirmation within the timeout (e.g. click dropped).
                        # Clear pending; if it is still our turn and the cell is
                        # empty the loop below will ask the engine again.
                        pending = None
                        self._emit("click_timeout", row=pr, col=pc, moves=len(moves))
                    else:
                        self.sleep(self.poll_interval)
                        continue

                # determine color (fall back to count-based inference)
                snap_color = _color_name(snap.get("my_color"))
                if snap_color:
                    my_color_name = snap_color
                my_turn = snap.get("my_turn")
                if my_turn is None:
                    if my_color_name is None:
                        my_color_name = _color_name(infer_my_color(moves, None))
                    my_turn = turn_from_moves(moves, my_color_name) if my_color_name else False
                if my_color_name is None and my_turn:
                    inferred = infer_my_color(moves, True)
                    my_color_name = _color_name(inferred)

                if not my_turn:
                    self.sleep(self.poll_interval)
                    continue

                if my_color_name is None:
                    self._emit("unknown_color")
                    self.sleep(self.poll_interval)
                    continue

                # sanity: moves should alternate and be consistent with board
                try:
                    if moves:
                        board_from_moves(moves)
                except ValueError as exc:
                    self._emit("invalid_moves", error=str(exc))
                    self.sleep(self.poll_interval)
                    continue

                # avoid recomputing/clicking the same position twice
                sig = (len(moves), moves[-1][0] if moves else -1, moves[-1][1] if moves else -1)
                if self._delay_key != sig:
                    # Sample the per-move target wait once for this position. The
                    # engine's thinking time counts toward it, so the click lands
                    # at about turn_started + target (or as soon as engine is ready).
                    self._delay_key = sig
                    self._turn_started_at = self.clock()
                    if self.delay_policy is not None:
                        # our_index = number of our own stones already on the
                        # board, i.e. 0-based index of the move we are about to
                        # make in this game.
                        our_stone = BLACK if my_color_name == "black" else WHITE
                        our_index = sum(1 for _, _, stone in moves if stone == our_stone)
                        self._delay_target = float(self.delay_policy.sample(our_index))
                    elif self.delay_max is not None:
                        if self.delay_mode == "fixed":
                            self._delay_target = self.delay_min
                        else:
                            self._delay_target = self._rng.uniform(self.delay_min, self.delay_max)
                    else:
                        self._delay_target = None
                if self.dry_run:
                    if last_hint_sig == sig:
                        self.sleep(self.poll_interval)
                        continue
                # ask engine
                try:
                    move = self.engine.best_move(moves, my_color_name, time_ms=self.time_ms)
                    r, c = int(move[0]), int(move[1])
                except Exception as exc:
                    self._emit("engine_error", error=str(exc))
                    result = RunResult(
                        status="error",
                        reason="engine error",
                        my_color=my_color_name,
                        moves=moves,
                        moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0,
                        error=str(exc),
                    )
                    return result

                if not (0 <= r < 15 and 0 <= c < 15):
                    result = RunResult(
                        status="error", reason=f"engine returned out-of-board move {(r, c)}",
                        my_color=my_color_name, moves=moves, moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0, error="invalid move",
                    )
                    return result
                occupied = any(mr == r and mc == c for mr, mc, _ in moves)
                if not occupied and isinstance(board, list) and len(board) == 15:
                    try:
                        occupied = int(board[r][c]) != EMPTY
                    except Exception:
                        pass
                if occupied:
                    self._emit("engine_illegal", row=r, col=c, moves=len(moves))
                    result = RunResult(
                        status="error", reason=f"engine returned occupied cell {(r, c)}",
                        my_color=my_color_name, moves=moves, moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0, error="illegal move",
                    )
                    return result

                if self.dry_run:
                    last_hint_sig = sig
                    self._emit("hint", row=r, col=c, moves=len(moves), color=my_color_name)
                    self.sleep(self.poll_interval)
                    continue

                if (
                    (self.delay_max is not None or self.delay_policy is not None)
                    and self._delay_target is not None
                    and self._turn_started_at is not None
                ):
                    remaining = self._delay_target - (self.clock() - self._turn_started_at)
                    if remaining > 0:
                        self.sleep(remaining)
                elif self.click_delay > 0:
                    self.sleep(self.click_delay)
                self._emit("click", row=r, col=c, moves=len(moves), color=my_color_name)
                try:
                    ok = self.site.click_cell(r, c)
                except Exception as exc:
                    self._emit("click_error", row=r, col=c, error=str(exc))
                    ok = False
                if not ok:
                    self._emit("click_not_dispatched", row=r, col=c, moves=len(moves))
                    result = RunResult(
                        status="error", reason="site refused to dispatch click",
                        my_color=my_color_name, moves=moves, moves_clicked=moves_clicked,
                        elapsed_s=self.clock() - t0, error="click failed",
                    )
                    return result
                moves_clicked += 1
                pending = (r, c, len(moves), self.clock())
                self.sleep(self.poll_interval)
        except Exception as exc:  # keep a typed result instead of a raw traceback
            log.exception("controller crashed")
            self._emit("controller_error", error=str(exc))
            result = RunResult(
                status="error",
                reason="controller exception",
                my_color=my_color_name,
                moves=last_moves,
                moves_clicked=moves_clicked,
                elapsed_s=self.clock() - t0,
                error=str(exc),
            )
            return result
        finally:
            self._close_log()
