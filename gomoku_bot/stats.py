"""Win/loss statistics for gomoku-bot games.

Pure standard-library module shared by the CLI and the GUI.  It provides:

* :func:`normalize_result` -- turn any adapter's final state into one of the
  four canonical results (``win`` / ``loss`` / ``draw`` / ``unknown``).
* :class:`StatsStore` -- append-only JSONL history file under
  ``games/history.jsonl`` with tolerant loading and an aggregate summary.
* :func:`summarize` -- pure helper that aggregates an iterable of game dicts
  (also used by :class:`gomoku_bot.session.SeriesRunner` when no store is
  attached).

The three final-state shapes understood by :func:`normalize_result` are:

a) browser single-player::

       final_state["result"] = {"outcome": "win" | "lose" | "draw",
                                 "winner": "me" | "ai", "loser": ...,
                                 "text": ...}

b) browser-free protocol (:mod:`gomoku_bot.headless`)::

       final_state["result"] = {"outcome": "win" | "lose" | "draw" | "gone" | "unknown",
                                 "winner": "<nickname>", "loser": "<nickname>",
                                 "type": ..., "reason": ...}

c) browser online battle (:mod:`gomoku_bot.site`)::

       final_state["end_info"]  (may be None) or final_state["result"]
       = {"winner": "<nickname>", "loser": "<nickname>", "type": "win" | "draw" | ...}

No network, GUI, engine or third-party dependency is imported here.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

__all__ = [
    "ROOT",
    "DEFAULT_STATS_PATH",
    "RESULT_WIN",
    "RESULT_LOSS",
    "RESULT_DRAW",
    "RESULT_UNKNOWN",
    "normalize_result",
    "normalize_color",
    "extract_result",
    "summarize",
    "StatsStore",
    "now_iso",
]

# Project root: <root>/gomoku_bot/stats.py -> parents[1]
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATS_PATH = ROOT / "games" / "history.jsonl"

RESULT_WIN = "win"
RESULT_LOSS = "loss"
RESULT_DRAW = "draw"
RESULT_UNKNOWN = "unknown"

_RESULT_LETTERS = {
    RESULT_WIN: "W",
    RESULT_LOSS: "L",
    RESULT_DRAW: "D",
    RESULT_UNKNOWN: "?",
}

_RESULT_ALIASES = {
    "win": RESULT_WIN,
    "w": RESULT_WIN,
    "won": RESULT_WIN,
    "loss": RESULT_LOSS,
    "lose": RESULT_LOSS,
    "lost": RESULT_LOSS,
    "l": RESULT_LOSS,
    "draw": RESULT_DRAW,
    "d": RESULT_DRAW,
    "tie": RESULT_DRAW,
    "unknown": RESULT_UNKNOWN,
    "?": RESULT_UNKNOWN,
}

_MARKERS_ME = "me"
_MARKERS_AI = "ai"


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def now_iso() -> str:
    """Local wall-clock time as an ISO-8601 string (seconds precision)."""
    return datetime.now().isoformat(timespec="seconds")


def _coerce_result(value: Any) -> str:
    """Map a stored result spelling (``win``/``lose``/``W``/...) to a RESULT_*."""
    if isinstance(value, str):
        return _RESULT_ALIASES.get(value.strip().casefold(), RESULT_UNKNOWN)
    return RESULT_UNKNOWN


def _clean_text(value: Any) -> str:
    """Lower-cased, trimmed text used for protocol tokens (outcome/type)."""
    return value.strip().casefold() if isinstance(value, str) else ""


def _clean_name(value: Any) -> Optional[str]:
    """Return a trimmed display name, or None when the value is not usable."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)):
        text = str(value).strip()
        return text or None
    return None


def normalize_color(value: Any) -> Optional[str]:
    """Return ``"black"`` / ``"white"`` for a recognised colour spelling.

    Accepts ``black``/``white``, ``b``/``w`` and the stone numbers ``1``/``2``
    (as int or str), case-insensitively.  Anything else returns ``None``.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return {1: "black", 2: "white"}.get(value)
    if isinstance(value, str):
        c = value.strip().casefold()
        if c in ("black", "b", "1"):
            return "black"
        if c in ("white", "w", "2"):
            return "white"
    return None


# ---------------------------------------------------------------------------
# result normalisation
# ---------------------------------------------------------------------------
def _normalize_result_dict(res: Dict[str, Any], my_name: Optional[str]) -> str:
    """Normalise one result-shaped dict (``end_info`` or ``result``)."""
    outcome = _clean_text(res.get("outcome"))
    rtype = _clean_text(res.get("type"))
    winner = _clean_name(res.get("winner"))
    loser = _clean_name(res.get("loser"))

    # Draw is unambiguous in every protocol (outcome or type).
    if outcome == RESULT_DRAW or rtype == RESULT_DRAW:
        return RESULT_DRAW
    # "gone" means the room/game vanished: the outcome is unknowable.
    if outcome == "gone" or rtype == "gone":
        return RESULT_UNKNOWN

    w = winner.casefold() if winner else ""
    l = loser.casefold() if loser else ""
    me = my_name.strip().casefold() if isinstance(my_name, str) and my_name.strip() else ""

    # (a) browser single-player: winner/loser are the markers "me" / "ai"
    if w in (_MARKERS_ME, _MARKERS_AI) or l in (_MARKERS_ME, _MARKERS_AI):
        if outcome == RESULT_WIN:
            return RESULT_WIN
        if outcome in ("lose", "loss"):
            return RESULT_LOSS
        if w == _MARKERS_ME:
            return RESULT_WIN
        if w == _MARKERS_AI:
            return RESULT_LOSS
        if l == _MARKERS_ME:
            return RESULT_LOSS
        if l == _MARKERS_AI:
            return RESULT_WIN
        return RESULT_UNKNOWN

    # (b)/(c) nicknames: compare against my_name (case-insensitive, trimmed).
    if me:
        if w and w == me:
            return RESULT_WIN
        if l and l == me:
            return RESULT_LOSS

    # Protocol outcome is relative to the bot itself in the browser-free
    # protocol; it also serves as the fallback when names cannot decide.
    if outcome == RESULT_WIN:
        return RESULT_WIN
    if outcome in ("lose", "loss"):
        return RESULT_LOSS
    return RESULT_UNKNOWN


def normalize_result(
    final_state: Any,
    mode: Optional[str] = None,
    my_name: Optional[str] = None,
) -> str:
    """Normalise an adapter final state to ``win`` / ``loss`` / ``draw`` / ``unknown``.

    Parameters
    ----------
    final_state:
        The adapter's final state dict.  ``None``, empty or non-dict values
        yield ``"unknown"``.  Both ``"end_info"`` and ``"result"`` are
        inspected (in that order); a direct result-shaped dict is accepted
        as well.
    mode:
        Optional mode label kept for callers/documentation; the shape is
        auto-detected, so passing it is not required.
    my_name:
        The bot's nickname.  Compared case-insensitively after trimming
        whitespace against ``winner`` / ``loser`` nicknames.  The special
        single-player markers ``"me"`` / ``"ai"`` do not need ``my_name``.
    """
    del mode  # accepted for API compatibility; detection is shape-based
    if not isinstance(final_state, dict) or not final_state:
        return RESULT_UNKNOWN

    # A bare string result ("win"/"lose"/"draw") is tolerated as a shortcut.
    for key in ("end_info", "result"):
        raw = final_state.get(key)
        if isinstance(raw, str):
            direct = _coerce_result(raw)
            if direct != RESULT_UNKNOWN:
                return direct

    candidates: List[Dict[str, Any]] = []
    for key in ("end_info", "result"):
        val = final_state.get(key)
        if isinstance(val, dict) and val:
            candidates.append(val)
    if not candidates and any(k in final_state for k in ("outcome", "winner", "loser", "type")):
        # The final state itself is result-shaped.
        candidates.append(final_state)

    for cand in candidates:
        result = _normalize_result_dict(cand, my_name)
        if result != RESULT_UNKNOWN:
            return result
    return RESULT_UNKNOWN


def extract_result(final_state: Any) -> Optional[Dict[str, Any]]:
    """Return the result-shaped dict (``end_info`` or ``result``) of a final state.

    Prefers a dict that actually carries ``winner`` / ``loser``; falls back to
    the first non-empty dict among ``end_info`` and ``result``; finally accepts
    a directly result-shaped final state.  Returns ``None`` when nothing fits.
    """
    if not isinstance(final_state, dict) or not final_state:
        return None
    candidates: List[Dict[str, Any]] = []
    for key in ("end_info", "result"):
        val = final_state.get(key)
        if isinstance(val, dict) and val:
            candidates.append(val)
    for cand in candidates:
        if cand.get("winner") is not None or cand.get("loser") is not None:
            return cand
    if candidates:
        return candidates[0]
    if any(k in final_state for k in ("outcome", "winner", "loser", "type")):
        return final_state
    return None


# ---------------------------------------------------------------------------
# aggregation
# ---------------------------------------------------------------------------
def summarize(games: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate a chronological iterable of game dicts into summary stats.

    Returned keys (chronological order is old -> new):

    ``total``, ``wins``, ``losses``, ``draws``, ``unknown``,
    ``win_rate`` (0..1, ``wins / (wins + losses + draws)``, 0.0 when no
    decisive-or-draw game exists), ``streak`` (positive = current win streak,
    negative = current loss streak, 0 after a draw/unknown),
    ``best_streak`` (longest win streak), ``black`` / ``white``
    (``{"games": int, "wins": int, "losses": int}``), ``avg_moves``,
    ``avg_duration_s`` (means over games that carry a numeric value, else
    0.0), ``recent`` (letters ``W``/``L``/``D``/``?`` for the last at most 10
    games, old -> new).
    """
    items: List[Dict[str, Any]] = [g for g in (games or []) if isinstance(g, dict)]

    wins = losses = draws = unknown = 0
    streak = 0
    best_streak = 0
    results: List[str] = []
    black = {"games": 0, "wins": 0, "losses": 0}
    white = {"games": 0, "wins": 0, "losses": 0}
    move_values: List[float] = []
    duration_values: List[float] = []

    for game in items:
        r = _coerce_result(game.get("result"))
        results.append(r)

        if r == RESULT_WIN:
            wins += 1
            streak = streak + 1 if streak > 0 else 1
            if streak > best_streak:
                best_streak = streak
        elif r == RESULT_LOSS:
            losses += 1
            streak = streak - 1 if streak < 0 else -1
        else:
            if r == RESULT_DRAW:
                draws += 1
            else:
                unknown += 1
            streak = 0

        color = normalize_color(game.get("my_color"))
        bucket = black if color == "black" else white if color == "white" else None
        if bucket is not None:
            bucket["games"] += 1
            if r == RESULT_WIN:
                bucket["wins"] += 1
            elif r == RESULT_LOSS:
                bucket["losses"] += 1

        raw_moves = game.get("moves")
        if isinstance(raw_moves, (list, tuple)):
            move_values.append(float(len(raw_moves)))
        elif isinstance(raw_moves, (int, float)) and not isinstance(raw_moves, bool):
            move_values.append(float(raw_moves))

        raw_duration = game.get("duration_s")
        if raw_duration is None:
            raw_duration = game.get("elapsed_s")
        if isinstance(raw_duration, (int, float)) and not isinstance(raw_duration, bool):
            duration_values.append(float(raw_duration))

    total = len(items)
    decided_or_drawn = wins + losses + draws
    win_rate = (wins / decided_or_drawn) if decided_or_drawn else 0.0
    avg_moves = (sum(move_values) / len(move_values)) if move_values else 0.0
    avg_duration = (sum(duration_values) / len(duration_values)) if duration_values else 0.0
    recent = [_RESULT_LETTERS[r] for r in results[-10:]]

    return {
        "total": total,
        "wins": wins,
        "losses": losses,
        "draws": draws,
        "unknown": unknown,
        "win_rate": win_rate,
        "streak": streak,
        "best_streak": best_streak,
        "black": black,
        "white": white,
        "avg_moves": avg_moves,
        "avg_duration_s": avg_duration,
        "recent": recent,
    }


# ---------------------------------------------------------------------------
# persistent store
# ---------------------------------------------------------------------------
class StatsStore:
    """Append-only JSONL store of finished games.

    Parameters
    ----------
    path:
        History file path.  Defaults to :data:`DEFAULT_STATS_PATH`
        (``<project>/games/history.jsonl``).  Parent directories are created
        on the first write; ``str`` and :class:`~pathlib.Path` are accepted.
    """

    def __init__(self, path: Optional[Any] = None) -> None:
        self.path: Path = Path(path) if path is not None else DEFAULT_STATS_PATH

    # -- writing -----------------------------------------------------------
    def record(self, game: Dict[str, Any]) -> Dict[str, Any]:
        """Append one game dict as a JSON line and return the stored entry.

        A copy of ``game`` is stored; ``time`` is filled with :func:`now_iso`
        when missing or empty.  The UTF-8 JSONL file and its parent directory
        are created as needed.  The written entry is returned.
        """
        if not isinstance(game, dict):
            raise TypeError("game must be a dict")
        entry: Dict[str, Any] = dict(game)
        if not entry.get("time"):
            entry["time"] = now_iso()
        line = json.dumps(entry, ensure_ascii=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
        return entry

    # -- reading -----------------------------------------------------------
    def load(self) -> List[Dict[str, Any]]:
        """Read all valid game dicts in file order.

        Missing file -> ``[]``.  Corrupted / non-UTF-8 / blank / non-dict
        lines are skipped so one bad line never hides the rest of history.
        """
        try:
            data = self.path.read_bytes()
        except FileNotFoundError:
            return []
        if data.startswith(b"\xef\xbb\xbf"):
            data = data[3:]
        games: List[Dict[str, Any]] = []
        for raw_line in data.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            try:
                text = line.decode("utf-8")
                obj = json.loads(text)
            except (UnicodeDecodeError, ValueError):
                continue
            if isinstance(obj, dict):
                games.append(obj)
        return games

    def summary(self) -> Dict[str, Any]:
        """Aggregate all games currently on disk (see :func:`summarize`)."""
        return summarize(self.load())

    # -- maintenance -------------------------------------------------------
    def reset(self) -> None:
        """Delete the history file (missing file is fine)."""
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
