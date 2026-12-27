"""Persist, reload and export finished gomoku-bot games.

This module is pure standard library (no network, GUI or engine imports).  It
complements :class:`gomoku_bot.session.GameRecord` and
:class:`gomoku_bot.stats.StatsStore`:

* one replayable JSON document per game under ``games/records/``;
* a tolerant directory listing for history views;
* SGF FF[4] export (``GM[4]`` is the SGF game type for Gomoku/Renju);
* CSV export for spreadsheets.

The JSON document written by :func:`save_game` has the shape::

    {
      "schema": "gomoku-bot/game-record@1",
      "saved_at": "2026-01-02T03:04:05",
      "record": { ...GameRecord.to_dict()... },
      "moves": [[row, col, stone], ...],
      "final_state": { ...small whitelisted summary... } | null
    }

Coordinates are zero-based on the 15x15 board and ``stone`` is ``1`` (black)
or ``2`` (white), matching ``BotController.RunResult.moves``.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

__all__ = [
    "ROOT",
    "GAMES_DIR",
    "RECORDS_DIR",
    "SCHEMA",
    "save_game",
    "list_games",
    "load_game",
    "to_sgf",
    "export_sgf",
    "games_to_csv",
    "export_csv",
]

# Project root: <root>/gomoku_bot/gamerecords.py -> parents[1]
ROOT = Path(__file__).resolve().parent.parent
GAMES_DIR = ROOT / "games"
RECORDS_DIR = GAMES_DIR / "records"
SCHEMA = "gomoku-bot/game-record@1"

_BOARD_SIZE = 15
_SGF_APP = "gomoku-bot:0.3.0"
_SGF_RULES = "Freestyle"

_CSV_FIELDS: Tuple[str, ...] = (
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
)

# A compact final-state summary: scalar state flags plus the result-shaped
# sub-dict.  Board arrays, DOM/UI blobs, URLs, timestamps, etc. are dropped.
_FINAL_SCALAR_KEYS: Tuple[str, ...] = (
    "status",
    "in_game",
    "ended",
    "gameActive",
    "moveNumber",
    "my_color",
    "yourColor",
    "difficulty",
)
_RESULT_KEYS: Tuple[str, ...] = ("outcome", "winner", "loser", "type", "reason", "text")

_RESULT_ALIASES = {
    "win": "win",
    "w": "win",
    "won": "win",
    "loss": "loss",
    "lose": "loss",
    "lost": "loss",
    "l": "loss",
    "draw": "draw",
    "d": "draw",
    "tie": "draw",
    "unknown": "unknown",
    "?": "unknown",
}

_DROP = object()
_UNSAFE_FILENAME_CHARS = re.compile(r"[^\w.-]+", re.UNICODE)
_REPEATED_DASHES = re.compile(r"-{2,}")
_COLLISION_RE = re.compile(r"-(\d+)\.json$")


# ---------------------------------------------------------------------------
# validation / small helpers
# ---------------------------------------------------------------------------
def _coerce_path(value: Any, label: str) -> Path:
    """Return a non-empty Path from a str/PathLike, or raise a Chinese ValueError."""
    if value is None or isinstance(value, (bytes, bytearray)):
        raise ValueError(f"{label} 必须是有效的路径字符串或 Path")
    if isinstance(value, str):
        if not value.strip():
            raise ValueError(f"{label} 不能为空")
        return Path(value)
    if isinstance(value, Path):
        return value
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise ValueError(f"{label} 必须是有效的路径字符串或 Path: {value!r}") from exc
    if isinstance(raw, (bytes, bytearray)) or not str(raw).strip():
        raise ValueError(f"{label} 必须是有效的路径字符串或 Path")
    return Path(raw)


def _parse_iso_datetime(value: Any, label: str = "时间") -> datetime:
    """Parse an ISO-8601 date/datetime string; ``Z`` is accepted as UTC."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} 必须是有效的 ISO 日期时间字符串")
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        return datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"{label} 不是有效的 ISO 日期时间: {value!r}") from exc


def _resolve_saved_at(saved_at: Any) -> Tuple[str, datetime]:
    """Return ``(stored_iso_text, parsed_datetime)`` for a save call."""
    if saved_at is None:
        now = datetime.now()
        return now.isoformat(timespec="seconds"), now
    if isinstance(saved_at, datetime):
        return saved_at.isoformat(timespec="seconds"), saved_at
    if not isinstance(saved_at, str):
        raise ValueError("saved_at 必须是 ISO 日期时间字符串、datetime 或 None")
    text = saved_at.strip()
    dt = _parse_iso_datetime(text, "saved_at")
    return text, dt


def _sort_timestamp(value: Any) -> float:
    """Best-effort comparable timestamp; naive datetimes are treated as UTC."""
    try:
        dt = _parse_iso_datetime(value, "saved_at")
    except ValueError:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _sanitize_mode(mode: Any) -> str:
    """Validate ``record['mode']`` and turn it into one safe filename component."""
    if not isinstance(mode, str):
        raise ValueError("record.mode 必须是字符串")
    text = mode.strip()
    if not text:
        return "unknown"
    # Keep letters (including CJK), digits, underscore, dot and dash; replace
    # path separators, whitespace, colons and other reserved characters.
    cleaned = _UNSAFE_FILENAME_CHARS.sub("-", text)
    cleaned = _REPEATED_DASHES.sub("-", cleaned).strip(".-")
    if not cleaned:
        return "unknown"
    return cleaned[:64].rstrip(".-") or "unknown"


def _validate_record_header(record: Any) -> Tuple[int, str]:
    """Validate the fields needed to identify/save a record; return index and mode."""
    if not isinstance(record, dict):
        raise ValueError("record 必须是 GameRecord.to_dict() 返回的字典")
    if not record:
        raise ValueError("record 不能为空字典")
    if "index" not in record:
        raise ValueError("record 缺少 index 字段")
    index = record.get("index")
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        raise ValueError("record.index 必须是非负整数")
    if "mode" not in record:
        raise ValueError("record 缺少 mode 字段")
    mode = record.get("mode")
    if not isinstance(mode, str):
        raise ValueError("record.mode 必须是字符串")
    return index, mode


def _normalise_moves(raw: Any) -> List[List[int]]:
    """Validate ``[[row, col, stone], ...]`` and return a fresh list of lists."""
    if raw is None or isinstance(raw, (str, bytes, bytearray, dict)):
        raise ValueError("moves 必须是 [[row, col, stone], ...] 形式的着法序列")
    try:
        items = list(raw)
    except TypeError as exc:
        raise ValueError("moves 必须是 [[row, col, stone], ...] 形式的着法序列") from exc

    moves: List[List[int]] = []
    for pos, item in enumerate(items, start=1):
        if isinstance(item, (str, bytes, bytearray, dict)):
            raise ValueError(f"moves 第 {pos} 手必须是 [row, col, stone] 三元组")
        try:
            values = list(item)
        except TypeError as exc:
            raise ValueError(f"moves 第 {pos} 手必须是 [row, col, stone] 三元组") from exc
        if len(values) != 3:
            raise ValueError(f"moves 第 {pos} 手必须恰好有 3 个元素（实际 {len(values)} 个）")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
            raise ValueError(f"moves 第 {pos} 手的 row/col/stone 必须都是整数")
        row, col, stone = values
        if not (0 <= row < _BOARD_SIZE and 0 <= col < _BOARD_SIZE):
            raise ValueError(
                f"moves 第 {pos} 手坐标越界: ({row}, {col})，应在 0..{_BOARD_SIZE - 1} 之间"
            )
        if stone not in (1, 2):
            raise ValueError(f"moves 第 {pos} 手 stone 必须是 1（黑）或 2（白），实际为 {stone}")
        moves.append([row, col, stone])
    return moves


def _clean_scalar(value: Any) -> Any:
    """Return a JSON-safe scalar, or ``_DROP`` for nested/unsupported values."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else _DROP
    return _DROP


def _clean_final_state(final_state: Any) -> Optional[Dict[str, Any]]:
    """Whitelist the compact, useful parts of an adapter final state.

    Non-dict input, empty input and dicts containing only dropped fields become
    ``None``.  Board grids, UI snapshots, URLs, raw moves and arbitrary junk
    are deliberately not persisted.
    """
    if not isinstance(final_state, dict) or not final_state:
        return None

    cleaned: Dict[str, Any] = {}
    for key in _FINAL_SCALAR_KEYS:
        if key in final_state:
            value = _clean_scalar(final_state[key])
            if value is not _DROP:
                cleaned[key] = value

    for key in ("result", "end_info"):
        raw = final_state.get(key)
        if isinstance(raw, dict) and raw:
            sub: Dict[str, Any] = {}
            for result_key in _RESULT_KEYS:
                if result_key in raw:
                    value = _clean_scalar(raw[result_key])
                    if value is not _DROP:
                        sub[result_key] = value
            if sub:
                cleaned[key] = sub
        elif key == "result" and isinstance(raw, str) and raw.strip():
            cleaned["result"] = raw.strip()

    if "result" not in cleaned and "end_info" not in cleaned:
        direct: Dict[str, Any] = {}
        for result_key in _RESULT_KEYS:
            if result_key in final_state:
                value = _clean_scalar(final_state[result_key])
                if value is not _DROP:
                    direct[result_key] = value
        if direct:
            cleaned["result"] = direct

    return cleaned or None


# ---------------------------------------------------------------------------
# JSON persistence
# ---------------------------------------------------------------------------
def save_game(
    record: Dict[str, Any],
    moves: Iterable[Any],
    *,
    final_state: Optional[Dict[str, Any]] = None,
    directory: Optional[Any] = None,
    saved_at: Optional[Any] = None,
) -> Path:
    """Write one replayable game document and return its :class:`Path`.

    Parameters
    ----------
    record:
        ``GameRecord.to_dict()`` shaped mapping.  ``index`` (non-negative int)
        and ``mode`` (str) are required; the mapping is stored as-is otherwise.
    moves:
        ``[[row, col, stone], ...]`` with zero-based rows/cols in ``0..14`` and
        ``stone`` in ``{1, 2}``.  Any iterable of 3-item iterables is accepted
        and normalised to lists of ints.
    final_state:
        Optional adapter final state; only a compact whitelisted summary is
        kept (see :func:`_clean_final_state`), or ``None``.
    directory:
        Destination directory; ``None`` means :data:`RECORDS_DIR`.  It is
        created automatically.
    saved_at:
        ISO-8601 string or :class:`datetime.datetime`; defaults to local now.

    The filename is ``<YYYYmmdd-HHMMSS>_<mode>_g<index>.json``.  If it already
    exists, ``-2``, ``-3``, ... is appended before ``.json``.  The file is
    written as UTF-8 JSON with ``ensure_ascii=False`` and ``indent=2``.
    Invalid arguments raise ``ValueError`` (Chinese message); filesystem
    failures raise ``OSError``.
    """
    index, mode = _validate_record_header(record)
    mode_slug = _sanitize_mode(mode)
    normalised_moves = _normalise_moves(moves)
    saved_text, saved_dt = _resolve_saved_at(saved_at)

    payload: Dict[str, Any] = {
        "schema": SCHEMA,
        "saved_at": saved_text,
        "record": dict(record),
        "moves": normalised_moves,
        "final_state": _clean_final_state(final_state),
    }
    try:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"对局记录包含无法 JSON 序列化的数据: {exc}") from exc

    target_dir = RECORDS_DIR if directory is None else _coerce_path(directory, "directory")
    try:
        if target_dir.exists() and not target_dir.is_dir():
            raise ValueError(f"保存目录不是文件夹: {target_dir}")
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise OSError(f"无法创建对局记录目录 {target_dir}: {exc}") from exc

    stamp = saved_dt.strftime("%Y%m%d-%H%M%S")
    base = f"{stamp}_{mode_slug}_g{index}"
    counter = 1
    while True:
        name = f"{base}.json" if counter == 1 else f"{base}-{counter}.json"
        target = target_dir / name
        try:
            fh = open(target, "x", encoding="utf-8", newline="\n")
        except FileExistsError:
            counter += 1
            continue
        except OSError as exc:
            raise OSError(f"无法写入对局记录 {target}: {exc}") from exc
        try:
            with fh:
                fh.write(text)
        except OSError as exc:
            try:
                target.unlink()
            except OSError:
                pass
            raise OSError(f"写入对局记录失败 {target}: {exc}") from exc
        return target


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"JSON 包含非标准数值常量 {token}")


def _validate_loaded_payload(data: Any, label: str) -> Dict[str, Any]:
    """Validate a decoded game document; return it unchanged when valid."""
    if not isinstance(data, dict):
        raise ValueError(f"对局记录损坏（{label}）：顶层必须是 JSON 对象")
    if data.get("schema") != SCHEMA:
        raise ValueError(
            f"对局记录损坏（{label}）：schema 不匹配，期望 {SCHEMA!r}，实际 {data.get('schema')!r}"
        )
    saved_at = data.get("saved_at")
    if not isinstance(saved_at, str) or not saved_at.strip():
        raise ValueError(f"对局记录损坏（{label}）：缺少有效的 saved_at")
    try:
        _parse_iso_datetime(saved_at, "saved_at")
    except ValueError as exc:
        raise ValueError(f"对局记录损坏（{label}）：{exc}") from exc

    record = data.get("record")
    try:
        _validate_record_header(record)
    except ValueError as exc:
        raise ValueError(f"对局记录损坏（{label}）：{exc}") from exc

    if "moves" not in data:
        raise ValueError(f"对局记录损坏（{label}）：缺少 moves 字段")
    try:
        _normalise_moves(data.get("moves"))
    except ValueError as exc:
        raise ValueError(f"对局记录损坏（{label}）：{exc}") from exc

    final_state = data.get("final_state")
    if final_state is not None and not isinstance(final_state, dict):
        raise ValueError(f"对局记录损坏（{label}）：final_state 必须是对象或 null")
    return data


def load_game(path: Any) -> Dict[str, Any]:
    """Read and validate one saved game document.

    Missing, unreadable, malformed, wrong-schema or structurally invalid files
    raise ``ValueError`` with a readable Chinese message.
    """
    file_path = _coerce_path(path, "对局文件路径")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as exc:
        raise ValueError(f"对局记录不存在: {file_path}") from exc
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"无法读取对局记录 {file_path}: {exc}") from exc
    try:
        data = json.loads(text, parse_constant=_reject_json_constant)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"对局记录 JSON 损坏: {file_path}: {exc}") from exc
    return _validate_loaded_payload(data, str(file_path))


def _summary_sort_key(item: Dict[str, Any]) -> Tuple[float, int, int, str]:
    """Newest first by saved time, then game index, then collision suffix."""
    name = Path(item["path"]).name
    match = _COLLISION_RE.search(name)
    rank = int(match.group(1)) if match else 1
    index = item.get("index")
    index_key = index if isinstance(index, int) and not isinstance(index, bool) else -1
    return (_sort_timestamp(item.get("saved_at")), index_key, rank, name)


def list_games(directory: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Return summaries of valid saved games, newest first.

    ``directory=None`` means :data:`RECORDS_DIR`; a missing directory yields
    ``[]``.  Corrupt JSON files, wrong-schema files and invalid documents are
    skipped so one bad file never hides the rest.  Each summary contains:
    ``path, saved_at, index, time, mode, my_color, result, moves,
    duration_s, difficulty, opponent``; ``moves`` is the number of replayable
    moves stored in the document.
    """
    folder = RECORDS_DIR if directory is None else _coerce_path(directory, "directory")
    try:
        if not folder.exists():
            return []
        if not folder.is_dir():
            raise ValueError(f"对局记录目录不是文件夹: {folder}")
        candidates = list(folder.glob("*.json"))
    except ValueError:
        raise
    except OSError as exc:
        raise OSError(f"无法读取对局记录目录 {folder}: {exc}") from exc

    summaries: List[Dict[str, Any]] = []
    for candidate in candidates:
        try:
            if not candidate.is_file():
                continue
            payload = load_game(candidate)
        except (ValueError, OSError):
            continue
        record = payload["record"]
        summaries.append(
            {
                "path": str(candidate),
                "saved_at": payload["saved_at"],
                "index": record.get("index"),
                "time": record.get("time", ""),
                "mode": record.get("mode", ""),
                "my_color": record.get("my_color"),
                "result": record.get("result", "unknown"),
                "moves": len(payload["moves"]),
                "duration_s": record.get("duration_s", 0.0),
                "difficulty": record.get("difficulty"),
                "opponent": record.get("opponent", ""),
            }
        )
    summaries.sort(key=_summary_sort_key, reverse=True)
    return summaries


# ---------------------------------------------------------------------------
# SGF export
# ---------------------------------------------------------------------------
def _normalise_color(value: Any) -> Optional[str]:
    """Return ``'black'``/``'white'`` for recognised colour spellings."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return {1: "black", 2: "white"}.get(value)
    if isinstance(value, str):
        token = value.strip().casefold()
        if token in ("black", "b", "1"):
            return "black"
        if token in ("white", "w", "2"):
            return "white"
    return None


def _normalise_result(value: Any) -> str:
    if isinstance(value, str):
        return _RESULT_ALIASES.get(value.strip().casefold(), "unknown")
    return "unknown"


def _sgf_text(value: Any, fallback: str) -> str:
    """Escape an SGF text property value (backslash, closing bracket, newlines)."""
    if not isinstance(value, str) or not value.strip():
        return fallback
    text = value.strip().replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.replace("\\", "\\\\").replace("]", "\\]")


def _split_game(game: Any) -> Tuple[Dict[str, Any], List[List[int]], Optional[str]]:
    """Extract ``(record, moves, saved_at)`` from a saved or flat game dict."""
    if not isinstance(game, dict):
        raise ValueError("game 必须是对局字典")
    if "record" in game:
        record = game.get("record")
        if not isinstance(record, dict) or not record:
            raise ValueError("game['record'] 必须是非空字典")
        moves_raw = game.get("moves", [])
    else:
        record = game
        moves_raw = game.get("moves")

    moves = _normalise_moves(moves_raw)
    raw_saved_at = game.get("saved_at")
    if raw_saved_at is None or isinstance(raw_saved_at, str):
        saved_at = raw_saved_at
    elif isinstance(raw_saved_at, datetime):
        saved_at = raw_saved_at.isoformat(timespec="seconds")
    else:
        raise ValueError("saved_at 必须是 ISO 日期时间字符串")
    return record, moves, saved_at


def _sgf_date(saved_at: Optional[str], record: Dict[str, Any]) -> Optional[str]:
    """Choose ``saved_at`` first, then ``record.time``; return ``YYYY-MM-DD``."""
    if saved_at is not None:
        dt = _parse_iso_datetime(saved_at, "saved_at")
        return dt.date().isoformat()
    raw_time = record.get("time")
    if isinstance(raw_time, datetime):
        return raw_time.date().isoformat()
    if isinstance(raw_time, str) and raw_time.strip():
        dt = _parse_iso_datetime(raw_time, "record.time")
        return dt.date().isoformat()
    return None


def _sgf_result_value(result: Any, color: Optional[str]) -> Optional[str]:
    """Map a relative game result to SGF ``RE``; ``None`` means omit the tag."""
    normalised = _normalise_result(result)
    if normalised == "draw":
        return "0"
    if normalised == "win":
        if color == "black":
            return "B+"
        if color == "white":
            return "W+"
        return None
    if normalised == "loss":
        if color == "black":
            return "W+"
        if color == "white":
            return "B+"
        return None
    return None


def to_sgf(game: Dict[str, Any]) -> str:
    """Render a saved game as an SGF FF[4] document ending with a newline.

    ``GM[4]`` is used: in SGF FF[4] game type 4 is Gomoku/Renju.  The root
    node carries ``FF[4]CA[UTF-8]AP[gomoku-bot:0.3.0]SZ[15]RU[Freestyle]``,
    ``DT`` from ``saved_at`` (falling back to ``record.time``), ``PB``/``PW``
    mapped from ``record.my_name``/``record.opponent`` by ``my_color``, and
    ``RE`` when the relative result is decidable.  Unknown player names fall
    back to ``Black``/``White``; if ``my_color`` itself is unknown the neutral
    ``PB[Black]PW[White]`` pair is used and a win/loss ``RE`` is omitted.

    Moves become ``;B[xy]``/``;W[xy]`` in order with ``x = 'a' + col`` and
    ``y = 'a' + row``; an empty move list is valid.

    ``game`` is normally the dict returned by :func:`save_game` /
    :func:`load_game`.  A flat dict carrying record fields plus a list of
    ``[row, col, stone]`` moves is accepted too.  A plain
    ``GameRecord.to_dict()`` cannot be exported because its ``moves`` is only
    an integer count; pass the replayable saved document instead.
    """
    record, moves, saved_at = _split_game(game)
    color = _normalise_color(record.get("my_color"))
    my_name = record.get("my_name")
    opponent = record.get("opponent")

    if color == "black":
        black_name = _sgf_text(my_name, "Black")
        white_name = _sgf_text(opponent, "White")
    elif color == "white":
        black_name = _sgf_text(opponent, "Black")
        white_name = _sgf_text(my_name, "White")
    else:
        black_name, white_name = "Black", "White"

    date_text = _sgf_date(saved_at, record)
    re_value = _sgf_result_value(record.get("result"), color)

    parts: List[str] = [
        "(;GM[4]",
        "FF[4]",
        "CA[UTF-8]",
        f"AP[{_SGF_APP}]",
        f"SZ[{_BOARD_SIZE}]",
    ]
    if date_text is not None:
        parts.append(f"DT[{date_text}]")
    parts.append(f"PB[{black_name}]")
    parts.append(f"PW[{white_name}]")
    if re_value is not None:
        parts.append(f"RE[{re_value}]")
    parts.append(f"RU[{_SGF_RULES}]")
    for row, col, stone in moves:
        prefix = "B" if stone == 1 else "W"
        x = chr(ord("a") + col)
        y = chr(ord("a") + row)
        parts.append(f";{prefix}[{x}{y}]")
    parts.append(")\n")
    return "".join(parts)


def _write_text(out_path: Any, text: str, label: str) -> Path:
    """Create parent directories and write UTF-8 text; return the Path."""
    target = _coerce_path(out_path, "out_path")
    try:
        if target.exists() and target.is_dir():
            raise ValueError(f"{label} 输出路径是文件夹，不能覆盖写入: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
    except ValueError:
        raise
    except OSError as exc:
        raise OSError(f"无法创建输出目录 {target.parent}: {exc}") from exc
    try:
        with open(target, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
    except OSError as exc:
        raise OSError(f"无法写入 {label} 文件 {target}: {exc}") from exc
    return target


def export_sgf(game: Dict[str, Any], out_path: Any) -> Path:
    """Write :func:`to_sgf` output as UTF-8 (creating parent dirs); return Path."""
    text = to_sgf(game)
    return _write_text(out_path, text, "SGF")


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------
def _csv_record(game: Any, position: int) -> Dict[str, Any]:
    if not isinstance(game, dict):
        raise ValueError(f"games 第 {position} 项必须是对局字典")
    if "record" in game:
        record = game.get("record")
        if not isinstance(record, dict):
            raise ValueError(f"games 第 {position} 项的 record 必须是字典")
        return record
    return game


def games_to_csv(games: Iterable[Any]) -> str:
    """Return a CSV string with the fixed game-record header and one row per game.

    ``games`` may contain saved documents (wrappers with a ``"record"`` key)
    or flat ``GameRecord.to_dict()`` mappings, in any mix.  Header::

        index,time,mode,my_name,opponent,my_color,result,status,moves,
        moves_clicked,duration_s,difficulty,winner,loser,error

    Values are emitted in that order using the :mod:`csv` module; ``None``
    becomes an empty cell, and missing fields also become empty cells.  Lines
    end with ``\\n``.  An empty input yields only the header line.
    """
    if games is None or isinstance(games, (str, bytes, bytearray, dict)):
        raise ValueError("games 必须是包含对局字典的可迭代对象")
    try:
        iterator = iter(games)
    except TypeError as exc:
        raise ValueError("games 必须是包含对局字典的可迭代对象") from exc

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(_CSV_FIELDS)
    for position, game in enumerate(iterator, start=1):
        record = _csv_record(game, position)
        row = []
        for field in _CSV_FIELDS:
            value = record.get(field)
            row.append("" if value is None else value)
        writer.writerow(row)
    return buffer.getvalue()


def export_csv(games: Iterable[Any], out_path: Any) -> Path:
    """Write :func:`games_to_csv` output as UTF-8 (creating parent dirs); return Path."""
    text = games_to_csv(games)
    return _write_text(out_path, text, "CSV")
