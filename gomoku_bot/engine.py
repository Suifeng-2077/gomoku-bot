"""Rapfi engine wrapper (Gomocup / Piskvork wire protocol + Yixin extensions).

Public API
----------
``RapfiEngine(exe_path=None, workdir=None, time_ms=1500, threads=2, rule=0,
strength=100, extra_args=None)``

* ``start()`` spawns one persistent Rapfi child process and sends
  ``START 15`` / ``INFO RULE`` / ``INFO TIMEOUT_TURN`` / ``INFO THREAD_NUM`` /
  ``INFO STRENGTH``.
* ``best_move(moves, our_color, time_ms=None) -> (row, col)`` sends the whole
  position and returns Rapfi's chosen point.
* ``close()`` sends ``END`` and makes sure the process is gone; the class is a
  context manager (``with RapfiEngine(...) as engine:``).

Coordinate / colour conventions
-------------------------------
Project board: ``row`` 0..14 top->bottom, ``col`` 0..14 left->right,
stone 1 = black, 2 = white (see :mod:`gomoku_bot.board`).

Rapfi wire coordinates are zero-based ``x=col, y=row`` (the bundled
``config.toml`` uses ``coord_conversion_mode = "none"``).  ``BOARD`` /
``YXBOARD`` lines are ``x,y,who`` where ``who`` is relative to the engine:
``1`` = the engine's own stone, ``2`` = the opponent's stone.  Stones must be
sent in play order starting with Black; Rapfi treats the first non-wall entry
as Black and derives its own colour from the ``who`` field.

Wire facts verified against Rapfi 250615 (see ``logs/engine_protocol_notes.md``)
------------------------------------------------------------------------------
* ``START 15`` replies ``OK``.  ``INFO ...`` settings are silent unless the
  value is invalid, in which case Rapfi emits ``MESSAGE``/``ERROR`` lines.
* ``BOARD ... DONE`` makes Rapfi search immediately and answer with one bare
  ``x,y`` line.  Everything before it is diagnostics (``MESSAGE ...`` with
  depth/eval/PV/bestline/timing, occasionally ``DEBUG``/``INFO``).
* ``YXBOARD ... DONE`` only loads the position and never answers; a following
  ``YXNBEST 1`` starts the search and yields the same bare ``x,y`` line.
* ``ERROR ...`` lines report failures and must never be read as a move.
  Diagnostic lines may contain coordinates (``MESSAGE ... | H5 G6`` or even
  ``7,7`` inside a message), so only a whole line matching ``int,int`` counts.

Reliability
-----------
``best_move`` treats a dead child process, a broken pipe / EOF while writing
or reading, and ``EngineTimeout`` as recoverable: it cleans up the failed
process, starts a fresh one and retries the same position **once**.  Every
automatic restart increments ``restart_count`` and logs a WARNING on
``logging.getLogger("gomoku_bot.engine")``.  Protocol errors such as an
out-of-board or occupied answer do not trigger a retry while the process is
alive.  After an explicit ``close()`` the engine stays closed (no automatic
restart) until ``start()`` is called explicitly.
"""

from __future__ import annotations

import collections
import logging
import operator
import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Deque, Iterable, List, Optional, Sequence, Tuple

from .board import BLACK, BOARD_SIZE, EMPTY, WHITE, Move

__all__ = [
    "RapfiEngine",
    "EngineError",
    "EngineStartupError",
    "EngineIOError",
    "EngineTimeout",
    "EngineProtocolError",
    "find_default_exe",
    "DEFAULT_ENGINE_DIR",
]

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENGINE_DIR = PROJECT_ROOT / "engines" / "rapfi"

# The 250615 archive ships per-instruction-set Windows binaries instead of a
# single pbrain-rapfi.exe.  engines/rapfi/pbrain-rapfi.exe is a copy of the
# AVXVNNI build chosen for this machine; these are the fallbacks if it is
# removed.  AVX-512 builds are probed before being trusted (they raise
# STATUS_ILLEGAL_INSTRUCTION on CPUs without AVX-512, e.g. Raptor Lake).
_WINDOWS_BUILD_CANDIDATES = (
    "pbrain-rapfi-windows-avx512vnni.exe",
    "pbrain-rapfi-windows-avx512.exe",
    "pbrain-rapfi-windows-avxvnni.exe",
    "pbrain-rapfi-windows-avx2.exe",
    "pbrain-rapfi-windows-sse.exe",
)

_MOVE_RE = re.compile(r"^\s*(-?\d+)\s*,\s*(-?\d+)\s*$")
_DIAGNOSTIC_PREFIXES = ("MESSAGE", "DEBUG", "INFO")

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
_logger = logging.getLogger("gomoku_bot.engine")


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #
class EngineError(RuntimeError):
    """Base class for Rapfi wrapper failures."""


class EngineStartupError(EngineError):
    """Rapfi could not be launched or failed during the startup handshake."""


class EngineIOError(EngineError):
    """Transport failure: child exited, EOF on stdout, broken pipe or write error."""


class EngineTimeout(EngineError, TimeoutError):
    """Rapfi did not answer within the allotted time."""


class EngineProtocolError(EngineError):
    """Rapfi answered with something that is not a legal move."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _probe_executable(exe: Path, workdir: Path, timeout_s: float = 15.0) -> bool:
    """Return True if ``exe --cpu-info`` exits cleanly (instruction set OK)."""
    try:
        completed = subprocess.run(
            [str(exe), "--cpu-info"],
            cwd=str(workdir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout_s,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def find_default_exe(engine_dir: Optional[os.PathLike | str] = None) -> Path:
    """Locate the Rapfi executable under ``engines/rapfi``.

    Preference order: ``pbrain-rapfi.exe`` (the selected default), then the
    per-architecture Windows builds, probing each with ``--cpu-info`` so an
    AVX-512 build is skipped on CPUs that cannot execute it.
    """
    directory = Path(engine_dir) if engine_dir is not None else DEFAULT_ENGINE_DIR
    plain = directory / "pbrain-rapfi.exe"
    if plain.is_file():
        return plain.resolve()
    existing = [directory / name for name in _WINDOWS_BUILD_CANDIDATES if (directory / name).is_file()]
    if not existing:
        raise FileNotFoundError(
            f"Rapfi executable not found under {directory}. Expected pbrain-rapfi.exe "
            f"(or one of {', '.join(_WINDOWS_BUILD_CANDIDATES)})."
        )
    for candidate in existing:
        if _probe_executable(candidate, directory):
            return candidate.resolve()
    # None passed the probe: return the most conservative build and let the
    # caller surface a readable startup error.
    return existing[-1].resolve()


def _normalize_color(our_color) -> int:
    """Accept 'black'/'white'/1/2 (plus 'b'/'w'/'1'/'2') -> 1 or 2."""
    if isinstance(our_color, bool):
        raise ValueError(f"invalid color: {our_color!r}")
    if isinstance(our_color, int):
        if our_color == BLACK:
            return BLACK
        if our_color == WHITE:
            return WHITE
        raise ValueError(f"invalid color: {our_color!r} (expected 'black'/'white'/1/2)")
    if isinstance(our_color, str):
        value = our_color.strip().lower()
        if value in ("black", "b", "1"):
            return BLACK
        if value in ("white", "w", "2"):
            return WHITE
    raise ValueError(f"invalid color: {our_color!r} (expected 'black'/'white'/1/2)")


def _positive_int(value, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    try:
        ivalue = operator.index(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be a positive integer, got {value!r}") from exc
    if ivalue <= 0:
        raise ValueError(f"{name} must be a positive integer, got {value!r}")
    return int(ivalue)


def _validate_moves(moves: Iterable[Move]) -> List[Move]:
    """Validate play order and board bounds; return a plain list of triples.

    ``moves`` must be in play order starting with Black (1) and alternating
    1,2,1,2,...; every cell must be in range and unique.
    """
    result: List[Move] = []
    seen = set()
    for i, move in enumerate(moves):
        try:
            row, col, stone = move
        except (TypeError, ValueError) as exc:
            raise ValueError(f"move #{i} must be (row, col, stone), got {move!r}") from exc
        values = []
        for value in (row, col, stone):
            if isinstance(value, bool):
                raise ValueError(f"move #{i} has non-integer component in {move!r}")
            try:
                values.append(int(operator.index(value)))
            except TypeError as exc:
                raise ValueError(f"move #{i} has non-integer component in {move!r}") from exc
        row, col, stone = values
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            raise ValueError(f"move #{i} {(row, col, stone)} is outside the {BOARD_SIZE}x{BOARD_SIZE} board")
        expected = BLACK if i % 2 == 0 else WHITE
        if stone != expected:
            raise ValueError(
                f"move #{i} {(row, col, stone)}: expected stone {expected} "
                f"(moves must alternate starting with Black=1)"
            )
        if (row, col) in seen:
            raise ValueError(f"move #{i}: duplicate cell {(row, col)}")
        seen.add((row, col))
        result.append((row, col, stone))
    return result


# --------------------------------------------------------------------------- #
# Engine wrapper
# --------------------------------------------------------------------------- #
class RapfiEngine:
    """Persistent Rapfi child process speaking the Gomocup/Yixin protocol."""

    def __init__(
        self,
        exe_path: Optional[os.PathLike | str] = None,
        workdir: Optional[os.PathLike | str] = None,
        time_ms: int = 1500,
        threads: int = 2,
        rule: int = 0,
        strength: int = 100,
        extra_args: Optional[Sequence[str]] = None,
        *,
        protocol: str = "board",
        grace_s: float = 5.0,
        startup_timeout_s: float = 20.0,
    ) -> None:
        if exe_path is None:
            exe = find_default_exe()
        else:
            exe = Path(exe_path)
            if not exe.is_file():
                raise FileNotFoundError(f"Rapfi executable not found: {exe}")
            exe = exe.resolve()
        self.exe_path: Path = exe
        self.workdir: Path = Path(workdir).resolve() if workdir is not None else exe.parent

        self.time_ms: int = _positive_int(time_ms, "time_ms")
        self.threads: int = _positive_int(threads, "threads")
        if isinstance(rule, bool) or not isinstance(rule, int):
            raise ValueError(f"rule must be an integer rule id, got {rule!r}")
        if rule not in (0, 1, 2, 4, 5, 6):
            raise ValueError(f"unsupported Rapfi rule id: {rule!r} (0=freestyle, 1=standard, 2/4=renju, 5/6=swap)")
        self.rule: int = rule
        if strength is None:
            self.strength: Optional[int] = None
        else:
            if isinstance(strength, bool) or not isinstance(strength, int) or not (0 <= strength <= 100):
                raise ValueError(f"strength must be an integer in [0, 100], got {strength!r}")
            self.strength = strength
        self.extra_args: List[str] = [str(a) for a in (extra_args or [])]

        proto = str(protocol).strip().lower()
        if proto in ("board", "gomocup", "piskvork"):
            self.protocol = "board"
        elif proto in ("yxboard", "yxnbest", "yixin"):
            self.protocol = "yxboard"
        else:
            raise ValueError(f"unknown protocol {protocol!r} (expected 'board' or 'yxboard')")

        self.grace_s: float = float(grace_s)
        self.startup_timeout_s: float = float(startup_timeout_s)

        self._proc: Optional[subprocess.Popen] = None
        self._queue: Optional[queue.Queue] = None
        self._reader: Optional[threading.Thread] = None
        self._lock = threading.RLock()
        self._current_time_ms: Optional[int] = None
        self._closed = False
        self._ever_started = False

        # Observability for callers / smoke tests / logs.
        self.startup_time_s: Optional[float] = None
        self.last_elapsed_s: Optional[float] = None
        self.last_raw_lines: List[str] = []
        self.last_move_line: Optional[str] = None
        self.about_line: Optional[str] = None
        self.restart_count: int = 0
        self.last_restart_reason: Optional[str] = None
        self.transcript: Deque[Tuple[str, str]] = collections.deque(maxlen=4000)

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    @property
    def is_running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    @property
    def pid(self) -> Optional[int]:
        """OS pid of the live Rapfi child, or None when no child is running."""
        proc = self._proc
        if proc is not None and proc.poll() is None:
            return proc.pid
        return None

    def __enter__(self) -> "RapfiEngine":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    def __del__(self) -> None:  # pragma: no cover - best effort cleanup
        try:
            self.close()
        except Exception:
            pass

    def start(self) -> "RapfiEngine":
        """Launch Rapfi (if needed) and complete the startup handshake."""
        with self._lock:
            if self.is_running:
                self._closed = False
                return self
            if self._proc is not None:
                self._terminate_process()
            if not self.exe_path.is_file():
                raise FileNotFoundError(f"Rapfi executable not found: {self.exe_path}")

            self.last_raw_lines = []
            self.last_move_line = None
            self._queue = queue.Queue()
            cmd = [str(self.exe_path), "--force-utf8", *self.extra_args]
            t0 = time.perf_counter()
            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.workdir),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=_CREATE_NO_WINDOW,
                )
            except OSError as exc:
                raise EngineStartupError(f"failed to launch Rapfi ({self.exe_path}): {exc}") from exc
            self._proc = proc
            self._reader = threading.Thread(
                target=self._reader_loop, args=(proc, self._queue), name="rapfi-reader", daemon=True
            )
            self._reader.start()

            try:
                self._send_line("START 15")
                self._wait_for_ok("START 15", self.startup_timeout_s)

                self._send_line(f"INFO RULE {self.rule}")
                self._send_line(f"INFO TIMEOUT_TURN {self.time_ms}")
                self._send_line(f"INFO THREAD_NUM {self.threads}")
                if self.strength is not None:
                    self._send_line(f"INFO STRENGTH {self.strength}")

                # RESTART is an acknowledged no-op on the empty board; it acts
                # as a barrier so any ERROR/MESSAGE produced by the INFO lines
                # above is observed here instead of corrupting the first search.
                self._send_line("RESTART")
                self._wait_for_ok("RESTART", self.startup_timeout_s)
            except Exception as exc:
                raw_tail = list(self.last_raw_lines[-12:])
                self._terminate_process()
                if isinstance(exc, EngineError):
                    raise
                raise EngineStartupError(f"Rapfi startup failed: {exc}; raw tail={raw_tail}") from exc

            self._current_time_ms = self.time_ms
            self._ever_started = True
            self._closed = False
            self.startup_time_s = time.perf_counter() - t0
            return self

    def close(self) -> None:
        """Send END and stop the child process (idempotent).

        Marks the engine as explicitly closed: later ``best_move``/``about``
        calls raise instead of silently respawning Rapfi until ``start()`` is
        called again by the caller.
        """
        with self._lock:
            self._closed = True
            proc = self._proc
            if proc is None:
                return
            try:
                if proc.poll() is None:
                    try:
                        self._send_line("END")
                    except Exception:
                        pass
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        try:
                            proc.wait(timeout=2.0)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            try:
                                proc.wait(timeout=2.0)
                            except Exception:
                                pass
            finally:
                self._proc = None
                self._queue = None
                self._reader = None
                self._current_time_ms = None
                for stream in (proc.stdin, proc.stdout):
                    try:
                        if stream is not None:
                            stream.close()
                    except Exception:
                        pass

    def _terminate_process(self) -> None:
        proc = self._proc
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        finally:
            self._proc = None
            self._queue = None
            self._reader = None
            self._current_time_ms = None
            for stream in (proc.stdin, proc.stdout):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass

    # ------------------------------------------------------------------ #
    # Low-level I/O
    # ------------------------------------------------------------------ #
    @staticmethod
    def _reader_loop(proc: subprocess.Popen, q: "queue.Queue[Optional[str]]") -> None:
        try:
            stream = proc.stdout
            if stream is not None:
                for raw in iter(stream.readline, b""):
                    q.put(raw.decode("utf-8", "replace").rstrip("\r\n"))
        except Exception:
            pass
        finally:
            q.put(None)  # EOF sentinel

    def _write_raw(self, payload: bytes) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise EngineIOError("Rapfi engine is not running")
        if proc.poll() is not None:
            raise EngineIOError(f"Rapfi engine has exited (exit code {proc.poll()})")
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise EngineIOError(f"failed to write to Rapfi engine: {exc}") from exc

    def _send_line(self, line: str) -> None:
        self.transcript.append((">>", line))
        self._write_raw((line + "\n").encode("utf-8"))

    def _send_lines(self, lines: Sequence[str]) -> None:
        for line in lines:
            self.transcript.append((">>", line))
        self._write_raw("".join(line + "\n" for line in lines).encode("utf-8"))

    def _read_line(self, deadline: float, what: str) -> str:
        q = self._queue
        if q is None:
            raise EngineIOError("Rapfi engine is not running")
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise EngineTimeout(f"timed out waiting for {what} from Rapfi")
            try:
                item = q.get(timeout=min(remaining, 0.2))
            except queue.Empty:
                proc = self._proc
                if proc is not None and proc.poll() is not None and q.empty():
                    raise EngineIOError(
                        f"Rapfi engine exited (exit code {proc.poll()}) while waiting for {what}; "
                        f"raw tail={self.last_raw_lines[-8:]}"
                    ) from None
                continue
            if item is None:
                code = None
                proc = self._proc
                if proc is not None:
                    try:
                        code = proc.wait(timeout=0.5)
                    except Exception:
                        code = proc.poll()
                raise EngineIOError(
                    f"Rapfi engine closed stdout while waiting for {what} (exit code {code}); "
                    f"raw tail={self.last_raw_lines[-8:]}"
                )
            self.last_raw_lines.append(item)
            self.transcript.append(("<<", item))
            return item

    def _wait_for_ok(self, label: str, timeout_s: float) -> None:
        deadline = time.monotonic() + timeout_s
        while True:
            line = self._read_line(deadline, label)
            stripped = line.strip()
            if not stripped:
                continue
            upper = stripped.upper()
            if upper == "OK":
                return
            if upper.startswith("ERROR"):
                raise EngineError(f"Rapfi reported an error during {label}: {stripped}")
            if upper.startswith("UNKNOWN"):
                raise EngineProtocolError(f"Rapfi did not understand {label}: {stripped}")
            # MESSAGE / DEBUG / INFO and other diagnostics: keep waiting for OK.

    def _wait_for_move(self, deadline: float) -> str:
        while True:
            line = self._read_line(deadline, "move")
            stripped = line.strip()
            if not stripped:
                continue
            if _MOVE_RE.match(stripped):
                return stripped
            upper = stripped.upper()
            if upper.startswith("ERROR"):
                raise EngineError(
                    f"Rapfi reported an error while searching: {stripped}; raw tail={self.last_raw_lines[-8:]}"
                )
            if upper.startswith("UNKNOWN"):
                raise EngineProtocolError(
                    f"Rapfi rejected a command while searching: {stripped}; raw tail={self.last_raw_lines[-8:]}"
                )
            # MESSAGE / DEBUG / INFO / other diagnostics are not moves.

    def _abort_search(self, drain_s: float = 1.5) -> None:
        """Best-effort YXSTOP + drain after a timeout so the engine stays in sync."""
        proc = self._proc
        if proc is None or proc.poll() is not None:
            return
        try:
            self._send_line("YXSTOP")
        except EngineError:
            self._terminate_process()
            return
        deadline = time.monotonic() + drain_s
        try:
            while True:
                line = self._read_line(deadline, "YXSTOP drain")
                stripped = line.strip()
                if _MOVE_RE.match(stripped):
                    return
                if stripped.upper().startswith("ERROR"):
                    return
        except EngineError:
            # Still unresponsive: kill it; the next start() spawns a fresh one.
            self._terminate_process()

    # ------------------------------------------------------------------ #
    # Public commands
    # ------------------------------------------------------------------ #
    def about(self, timeout_s: float = 3.0) -> str:
        """Return Rapfi's identification line (``name="Rapfi", version=...``)."""
        with self._lock:
            if self._closed:
                raise EngineError("RapfiEngine is closed; call start() explicitly to launch Rapfi again")
            if not self.is_running:
                if self._ever_started:
                    self._auto_restart("process not running before about")
                else:
                    self.start()
            self._send_line("ABOUT")
            deadline = time.monotonic() + timeout_s
            while True:
                line = self._read_line(deadline, "ABOUT")
                stripped = line.strip()
                if not stripped:
                    continue
                upper = stripped.upper()
                if upper.startswith("ERROR"):
                    raise EngineError(f"Rapfi reported an error for ABOUT: {stripped}")
                if upper.startswith(_DIAGNOSTIC_PREFIXES) or upper == "OK":
                    continue
                self.about_line = stripped
                return stripped

    # ------------------------------------------------------------------ #
    # Failure detection / automatic restart
    # ------------------------------------------------------------------ #
    def _process_dead(self, grace_s: float = 0.0) -> bool:
        """True when there is no live child; optionally wait briefly for an exit."""
        proc = self._proc
        if proc is None:
            return True
        if proc.poll() is not None:
            return True
        if grace_s > 0:
            try:
                proc.wait(timeout=grace_s)
            except subprocess.TimeoutExpired:
                return False
            except Exception:
                return True
            return True
        return False

    def _is_recoverable(self, exc: BaseException) -> bool:
        """Whether *exc* is a transport/liveness failure worth one restart+retry.

        * ``EngineTimeout``: the child stopped answering (possibly hung) -> yes.
        * ``EngineIOError`` / ``BrokenPipeError`` / ``OSError`` / EOF: dead child
          or broken pipe -> yes.
        * ``EngineProtocolError`` (out-of-board / occupied / UNKNOWN) and plain
          ``EngineError`` (an engine-reported ``ERROR`` line): no while the child
          is alive; only yes when the process has died in the meantime.
        """
        if isinstance(exc, (EngineTimeout, EngineIOError, BrokenPipeError, ConnectionError, EOFError, OSError)):
            return True
        if isinstance(exc, EngineError):
            # Give a just-crashed child a short moment to be reaped so a
            # protocol error racing the exit still counts as "process died".
            return self._process_dead(grace_s=0.1)
        return False

    def _auto_restart(self, reason: str) -> None:
        """Clean up the failed child, count + log the restart, and start a fresh one.

        The caller must hold ``self._lock``; ``start()`` re-enters the RLock on
        the same thread, so there is no deadlock.
        """
        self._terminate_process()
        self.restart_count += 1
        self.last_restart_reason = reason
        _logger.warning("Rapfi engine auto-restart #%d: %s", self.restart_count, reason)
        self.start()

    def _best_move_once(self, parsed: Sequence[Move], color: int, ms: int) -> Tuple[int, int]:
        """Run one BOARD/YXBOARD exchange on the current child (lock held)."""
        self.last_raw_lines = []
        self.last_move_line = None
        self.last_elapsed_s = None

        if ms != self._current_time_ms:
            self._send_line(f"INFO TIMEOUT_TURN {ms}")
            self._current_time_ms = ms

        lines: List[str] = ["BOARD" if self.protocol == "board" else "YXBOARD"]
        for row, col, stone in parsed:
            who = 1 if stone == color else 2  # 1 = engine's own stone, 2 = opponent
            lines.append(f"{col},{row},{who}")  # wire order: x=col, y=row
        lines.append("DONE")
        if self.protocol != "board":
            lines.append("YXNBEST 1")  # YXBOARD is silent; this triggers the search

        t_call = time.perf_counter()
        self._send_lines(lines)
        budget_s = ms / 1000.0 + self.grace_s
        deadline = time.monotonic() + budget_s
        try:
            move_line = self._wait_for_move(deadline)
        except EngineTimeout as exc:
            elapsed = time.perf_counter() - t_call
            self._abort_search()
            raise EngineTimeout(
                f"Rapfi did not return a move within {budget_s:.2f}s "
                f"(time_ms={ms}, elapsed={elapsed:.2f}s); raw tail={self.last_raw_lines[-8:]}"
            ) from exc
        self.last_elapsed_s = time.perf_counter() - t_call

        match = _MOVE_RE.match(move_line)
        assert match is not None
        x, y = int(match.group(1)), int(match.group(2))
        row, col = y, x  # wire x=col, y=row -> project row, col
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            raise EngineProtocolError(
                f"Rapfi returned an out-of-board move {move_line!r} -> (row={row}, col={col}); "
                f"raw tail={self.last_raw_lines[-8:]}"
            )
        if any(r == row and c == col for r, c, _ in parsed):
            raise EngineProtocolError(
                f"Rapfi returned an occupied point {move_line!r} -> (row={row}, col={col}); "
                f"raw tail={self.last_raw_lines[-8:]}"
            )
        self.last_move_line = move_line
        return row, col

    def best_move(self, moves: Iterable[Move], our_color, time_ms: Optional[int] = None) -> Tuple[int, int]:
        """Ask Rapfi for the best move for ``our_color`` in ``moves``.

        Parameters
        ----------
        moves:
            Play order ``[(row, col, stone), ...]``; stone 1 = black, 2 = white;
            must alternate starting with black and contain no duplicates.
        our_color:
            ``'black'`` / ``'white'`` / ``1`` / ``2``.  It must be our turn:
            black moves on even move counts, white on odd move counts.
        time_ms:
            Optional per-call override of ``INFO TIMEOUT_TURN`` (milliseconds).

        Returns
        -------
        (row, col) in project coordinates, guaranteed in range and empty.

        Reliability
        -----------
        If the child process is found dead before the call, it is restarted
        automatically (counted in ``restart_count``) and the position is sent to
        the fresh process.  If the exchange fails because the process died, the
        pipe broke / EOF occurred, or the search timed out, the failed process
        is cleaned up, a new one is started (``restart_count += 1`` plus a
        WARNING log) and the same position is retried **once**.  A second
        failure propagates to the caller.  Protocol errors (out-of-board /
        occupied / engine ``ERROR`` line) do not trigger a retry while the
        process is alive.  After ``close()`` the call raises ``EngineError``
        without restarting anything.
        """
        color = _normalize_color(our_color)
        ms = self.time_ms if time_ms is None else _positive_int(time_ms, "time_ms")
        parsed = _validate_moves(moves)

        if color == BLACK and len(parsed) % 2 != 0:
            raise ValueError(
                f"not Black's turn: {len(parsed)} moves played (Black moves when the count is even)"
            )
        if color == WHITE and len(parsed) % 2 != 1:
            raise ValueError(
                f"not White's turn: {len(parsed)} moves played (White moves when the count is odd)"
            )
        if len(parsed) >= BOARD_SIZE * BOARD_SIZE:
            raise ValueError("board is full; no legal move left")

        with self._lock:
            if self._closed:
                raise EngineError("RapfiEngine is closed; call start() explicitly to launch Rapfi again")
            restarted_this_call = False
            if not self.is_running:
                if self._ever_started:
                    # The child died between calls (or was killed externally):
                    # clean up and relaunch before attempting the move.  This
                    # uses the single automatic-restart budget for this call.
                    self._auto_restart("process not running before best_move")
                    restarted_this_call = True
                else:
                    self.start()  # first-ever lazy launch, not a restart
            try:
                return self._best_move_once(parsed, color, ms)
            except Exception as exc:
                if restarted_this_call or not self._is_recoverable(exc):
                    raise
                first_exc = exc

            # Recoverable failure: one automatic restart + one retry, never more.
            self._auto_restart(f"{type(first_exc).__name__}: {first_exc}")
            try:
                return self._best_move_once(parsed, color, ms)
            except Exception as retry_exc:
                try:
                    retry_exc.add_note(
                        f"RapfiEngine: retry after automatic restart #{self.restart_count} "
                        f"also failed (first failure: {type(first_exc).__name__}: {first_exc})"
                    )
                except Exception:
                    pass
                raise

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        state = "running" if self.is_running else "stopped"
        return (
            f"RapfiEngine(exe_path={str(self.exe_path)!r}, protocol={self.protocol!r}, "
            f"{state}, restarts={self.restart_count})"
        )
