"""Continuous-play session bookkeeping for gomoku-bot.

Pure standard-library module (no network / GUI / engine imports) used by the
CLI and GUI to run several games in a row:

* :class:`GameRecord` -- one finished (or aborted) game, JSON friendly via
  :meth:`GameRecord.to_dict`.
* :class:`SeriesRunner` -- records games from ``BotController`` results,
  feeds the optional :class:`~gomoku_bot.stats.StatsStore`, and decides
  whether another game should be started (:meth:`SeriesRunner.should_continue`).

Typical loop::

    runner = SeriesRunner(max_games=5, stop_on_loss=True, store=StatsStore(),
                          mode="browser-single", name="MyBot", difficulty="easy")
    while True:
        result = controller.run()
        final_state = site.snapshot()          # headless: client.state()
        rec = runner.record_game(result.to_dict(), final_state)
        if not runner.should_continue(rec):
            break
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .stats import (
    RESULT_LOSS,
    RESULT_UNKNOWN,
    StatsStore,
    extract_result,
    normalize_color,
    normalize_result,
    now_iso,
    summarize,
)

__all__ = ["GameRecord", "SeriesRunner"]

# Run statuses after which another game must NOT be started automatically:
# the game was not played to a natural end / something went wrong.
STOP_STATUSES = frozenset({"error", "timeout", "stopped", "max_moves"})


def _optional_text(value: Any) -> Optional[str]:
    """Trimmed non-empty string, else None."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    return text or None


def _count(value: Any) -> int:
    """Best-effort non-negative int for counters coming from loose dicts."""
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


@dataclass
class GameRecord:
    """One recorded game of a series.

    Field order matches the JSON key order of :meth:`to_dict`.
    """

    index: int = 0
    time: str = ""
    mode: str = ""
    my_name: str = ""
    opponent: str = ""
    my_color: Optional[str] = None
    result: str = RESULT_UNKNOWN
    status: str = ""
    reason: Optional[str] = None
    winner: Optional[str] = None
    loser: Optional[str] = None
    moves: int = 0
    moves_clicked: int = 0
    duration_s: float = 0.0
    difficulty: Optional[str] = None
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Return a plain JSON-serialisable dict (keys in declaration order)."""
        return {
            "index": self.index,
            "time": self.time,
            "mode": self.mode,
            "my_name": self.my_name,
            "opponent": self.opponent,
            "my_color": self.my_color,
            "result": self.result,
            "status": self.status,
            "reason": self.reason,
            "winner": self.winner,
            "loser": self.loser,
            "moves": self.moves,
            "moves_clicked": self.moves_clicked,
            "duration_s": self.duration_s,
            "difficulty": self.difficulty,
            "error": self.error,
        }


class SeriesRunner:
    """Bookkeeping + continuation policy for a series of games.

    Parameters
    ----------
    max_games:
        Upper bound of games this runner will record before stopping.
    stop_on_loss:
        Stop the series after a recorded loss when True.
    store:
        Optional :class:`~gomoku_bot.stats.StatsStore`; every record is also
        appended there.  Its full history is what :meth:`summary` returns.
    mode, name, opponent, difficulty:
        Metadata copied into every :class:`GameRecord`.
    on_record:
        Optional callback invoked with the freshly created :class:`GameRecord`
        after it has been appended (and written to ``store`` if present).
    should_stop:
        Optional zero-argument predicate polled first by
        :meth:`should_continue` (e.g. a GUI stop button / ``threading.Event``).
    """

    def __init__(
        self,
        max_games: int = 1,
        stop_on_loss: bool = False,
        store: Optional[StatsStore] = None,
        mode: str = "",
        name: str = "",
        opponent: str = "",
        difficulty: Optional[str] = None,
        on_record: Optional[Callable[[GameRecord], Any]] = None,
        should_stop: Optional[Callable[[], Any]] = None,
    ) -> None:
        self.max_games: int = _count(max_games)
        self.stop_on_loss: bool = bool(stop_on_loss)
        self.store: Optional[StatsStore] = store
        self.mode: str = str(mode or "")
        self.name: str = str(name or "")
        self.opponent: str = str(opponent or "")
        self.difficulty: Optional[str] = str(difficulty) if difficulty is not None else None
        self.on_record = on_record
        self.should_stop = should_stop
        self.records: List[GameRecord] = []

    # ------------------------------------------------------------------ state
    @property
    def games_played(self) -> int:
        """Number of games recorded by this runner (1-based count)."""
        return len(self.records)

    # ---------------------------------------------------------------- record
    def record_game(
        self,
        result: Dict[str, Any],
        final_state: Optional[Dict[str, Any]],
        *,
        my_color: Optional[str] = None,
    ) -> GameRecord:
        """Build, store and return the :class:`GameRecord` for one game.

        ``result`` is ``BotController.RunResult.to_dict()`` (a ``RunResult``
        instance with ``to_dict`` is accepted too) and supplies ``status``,
        ``reason``, ``my_color``, ``moves``, ``moves_clicked``, ``elapsed_s``
        and ``error``.  ``final_state`` is the adapter's end state
        (``snapshot()`` / ``state()``) and supplies the normalised outcome and
        ``winner`` / ``loser``.  ``my_color`` overrides ``result["my_color"]``
        when given.
        """
        if result is None:
            payload: Dict[str, Any] = {}
        elif isinstance(result, dict):
            payload = result
        else:
            to_dict = getattr(result, "to_dict", None)
            if callable(to_dict):
                payload = to_dict()
            else:
                raise TypeError("result must be a dict (RunResult.to_dict())")

        state: Optional[Dict[str, Any]] = final_state if isinstance(final_state, dict) else None

        raw_color = my_color if my_color is not None else payload.get("my_color")
        color = normalize_color(raw_color)

        my_name = self.name or None
        normalized = normalize_result(state, mode=self.mode or None, my_name=my_name)

        info = extract_result(state) or {}
        winner = _optional_text(info.get("winner"))
        loser = _optional_text(info.get("loser"))

        raw_moves = payload.get("moves")
        if isinstance(raw_moves, (list, tuple)):
            moves_count = len(raw_moves)
        elif isinstance(raw_moves, (int, float)) and not isinstance(raw_moves, bool):
            moves_count = max(0, int(raw_moves))
        else:
            moves_count = 0

        moves_clicked = _count(payload.get("moves_clicked"))

        raw_duration = payload.get("elapsed_s")
        if raw_duration is None:
            raw_duration = payload.get("duration_s")
        try:
            duration = float(raw_duration) if raw_duration is not None else 0.0
        except (TypeError, ValueError):
            duration = 0.0

        difficulty = self.difficulty
        if difficulty is None and state is not None and state.get("difficulty") is not None:
            difficulty = str(state.get("difficulty"))

        rec = GameRecord(
            index=len(self.records) + 1,
            time=now_iso(),
            mode=self.mode,
            my_name=self.name,
            opponent=self.opponent,
            my_color=color,
            result=normalized,
            status=str(payload.get("status") or ""),
            reason=_optional_text(payload.get("reason")),
            winner=winner,
            loser=loser,
            moves=moves_count,
            moves_clicked=moves_clicked,
            duration_s=duration,
            difficulty=difficulty,
            error=_optional_text(payload.get("error")),
        )

        self.records.append(rec)
        if self.store is not None:
            self.store.record(rec.to_dict())
        if self.on_record is not None:
            self.on_record(rec)
        return rec

    # ------------------------------------------------------------- policy
    def should_continue(self, rec: Optional[GameRecord]) -> bool:
        """Decide whether the series should start another game.

        Returns ``False`` (stop) when:

        * ``should_stop()`` is truthy;
        * ``games_played >= max_games``;
        * ``rec.result == "loss"`` and ``stop_on_loss`` is enabled;
        * ``rec.status`` is one of ``error`` / ``timeout`` / ``stopped`` /
          ``max_moves`` (an unfinished or abnormal game never auto-continues).

        Otherwise returns ``True``.
        """
        if self.should_stop is not None and self.should_stop():
            return False
        if self.games_played >= self.max_games:
            return False
        if rec is not None:
            if self.stop_on_loss and rec.result == RESULT_LOSS:
                return False
            if rec.status in STOP_STATUSES:
                return False
        return True

    # ------------------------------------------------------------- summary
    def summary(self) -> Dict[str, Any]:
        """Aggregate stats: store history if a store is attached, else local records."""
        if self.store is not None:
            return self.store.summary()
        return summarize(rec.to_dict() for rec in self.records)
