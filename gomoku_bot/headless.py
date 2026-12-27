"""Python wrapper around the Node.js browser-free gomoku.com client.

The heavy lifting lives in ``gomoku_bot/headless_client.mjs`` (Node 22+, global
WebSocket, zero third-party dependencies).  This module spawns one Node process
per player and talks to it over a JSON-lines protocol on stdin/stdout:

    Python -> Node : {"id": 3, "method": "move", "params": {"row": 7, "col": 7}}
    Node -> Python : {"type": "response", "id": 3, "ok": true, "result": {...}}
                     {"type": "event", "event": "move-made", "data": {...}, "state": {...}}

Quick start
-----------
    from gomoku_bot.headless import HeadlessClient

    alice = HeadlessClient("Alice", log_path="logs/headless_alice.log")
    room = alice.create_room()                 # {roomId, token, inviteUrl, state}
    bob = HeadlessClient("Bob")
    state = bob.join_room(invite_url=room["inviteUrl"])   # waits for game-start
    alice.wait_until(lambda s: s["status"] == "in_game")
    black, white = (alice, bob) if alice.state()["yourColor"] == "black" else (bob, alice)
    black.wait_for_turn(); black.move(7, 7)
    white.wait_until(lambda s: s["board"][7][7] == 1 and s["moveNumber"] == 1)
    ...
    alice.close(); bob.close()

Public matchmaking (queue / instant pairing; never moves by itself):

    queue = client.join_public("Alice")   # {ok, stage, matched, queued, roomId, state}
    client.cancel_queue()                 # leave-room + disconnect (alias: leave)

Board coordinates match ``gomoku_bot.board``: row 0..14 top→bottom, col 0..14
left→right, stone 0 empty / 1 black / 2 white.  State dicts expose ``board``
(15x15 ints), ``rows`` (X/O/. strings), ``yourColor``/``playerColor``,
``currentPlayer``, ``yourTurn``, ``moveNumber``, ``lastMove``, ``moves`` (each
entry has ``row``/``col``/``stone`` plus ``color``/``byMe``/``playerId``/``ts``),
``result`` and ``inviteUrl``.  Whenever ``status == "in_game"``, ``gameActive``
is guaranteed to be ``True``.

Errors
------
Transport / protocol failures raise :class:`HeadlessError` (with ``.code`` and
``.data``); timeouts raise :class:`HeadlessTimeout` (a subclass).  Game-level
refusals from :meth:`move` (not your turn, occupied cell, server rejection) are
returned as ``{"ok": False, "reason": ..., "message": ..., "state": ...}``.
"""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import threading
import time
import weakref
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCRIPT = Path(__file__).resolve().with_name("headless_client.mjs")

__all__ = ["HeadlessClient", "HeadlessError", "HeadlessTimeout", "DEFAULT_SCRIPT", "ROOT"]


class HeadlessError(RuntimeError):
    """Protocol / transport / room-level error reported by the Node bridge."""

    def __init__(self, message: str, code: Optional[str] = None, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        base = super().__str__()
        return f"[{self.code}] {base}" if self.code else base


class HeadlessTimeout(HeadlessError, TimeoutError):
    """Raised when waiting for a bridge response or game event times out."""


_live_clients: "weakref.WeakSet[HeadlessClient]" = weakref.WeakSet()


def _close_live_clients() -> None:
    for client in list(_live_clients):
        try:
            client.close(timeout=1.0)
        except Exception:
            pass


atexit.register(_close_live_clients)


class HeadlessClient:
    """One browser-free gomoku.com player (one Node child process).

    Parameters
    ----------
    nickname:
        Player name sent with ``join-game`` (1..20 chars, default ``HeadlessBot``).
    node:
        Node executable (default ``node`` on PATH, or ``$GOMOKU_NODE``).
    script:
        Path to ``headless_client.mjs`` (default: sibling of this module).
    log_path:
        Optional file for the Node side's timestamped log (truncated on start).
    trace:
        Include raw Engine.IO/Socket.IO frames in the Node log (default True).
    ws_url:
        Override the Socket.IO WebSocket endpoint (default: wss://gomoku.com/...).
        Only meant for local mock-server tests.
    connect_timeout:
        Seconds to wait for the Node bridge's ``ready`` line.
    auto_start:
        Spawn the Node process immediately (default True).
    """

    def __init__(
        self,
        nickname: str = "HeadlessBot",
        *,
        node: Optional[str] = None,
        script: Optional[os.PathLike | str] = None,
        log_path: Optional[os.PathLike | str] = None,
        trace: bool = True,
        ws_url: Optional[str] = None,
        connect_timeout: float = 20.0,
        auto_start: bool = True,
        cwd: Optional[os.PathLike | str] = None,
        env: Optional[Dict[str, str]] = None,
    ) -> None:
        self.nickname = nickname or "HeadlessBot"
        self.node = node or os.environ.get("GOMOKU_NODE") or "node"
        self.script = Path(script) if script is not None else DEFAULT_SCRIPT
        self.log_path = Path(log_path) if log_path is not None else None
        self.trace = trace
        self.ws_url = ws_url
        self.connect_timeout = connect_timeout
        self.cwd = Path(cwd) if cwd is not None else ROOT
        self._extra_env = env

        self._proc: Optional[subprocess.Popen] = None
        self._cond = threading.Condition()
        self._responses: Dict[Any, dict] = {}
        self._events: List[dict] = []
        self._ready: Optional[dict] = None
        self._eof = False
        self._reader: Optional[threading.Thread] = None
        self._stderr_reader: Optional[threading.Thread] = None
        self._stderr_lines: Deque[str] = deque(maxlen=4000)
        self._next_id = 0
        self._req_lock = threading.Lock()
        self._closed = False
        self._last_state: Optional[dict] = None

        self.room_id: Optional[str] = None
        self.token: Optional[str] = None
        self.invite_url: Optional[str] = None

        if auto_start:
            self.start()

    # ------------------------------------------------------------- lifecycle

    @property
    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> Optional[int]:
        return self._proc.pid if self._proc is not None else None

    def start(self) -> "HeadlessClient":
        if self.is_alive:
            return self
        if not self.script.exists():
            raise HeadlessError(f"headless_client.mjs not found: {self.script}", "NO_SCRIPT")
        cmd: List[str] = [self.node, str(self.script), "--nickname", self.nickname]
        if self.log_path is not None:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            cmd += ["--log-file", str(self.log_path)]
        if self.trace:
            cmd.append("--trace")
        if self.ws_url:
            cmd += ["--ws-url", self.ws_url]
        env = os.environ.copy()
        if self._extra_env:
            env.update(self._extra_env)
        self._eof = False
        self._ready = None
        self._closed = False
        self._stderr_lines.clear()
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(self.cwd),
            env=env,
        )
        self._reader = threading.Thread(
            target=self._read_stdout, args=(self._proc.stdout,), name="headless-stdout", daemon=True
        )
        self._stderr_reader = threading.Thread(
            target=self._read_stderr, args=(self._proc.stderr,), name="headless-stderr", daemon=True
        )
        self._reader.start()
        self._stderr_reader.start()
        self._wait_ready(self.connect_timeout)
        _live_clients.add(self)
        return self

    def _wait_ready(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._ready is None:
                if self._eof or (self._proc is not None and self._proc.poll() is not None):
                    raise HeadlessError(
                        f"node bridge exited before ready (exit={self._proc.poll() if self._proc else None}):\n{self._tail_stderr()}",
                        "BRIDGE_EXITED",
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise HeadlessTimeout(
                        f"node bridge did not become ready within {timeout:.1f}s:\n{self._tail_stderr()}",
                        "TIMEOUT",
                    )
                self._cond.wait(min(remaining, 0.5))

    def _read_stdout(self, stream) -> None:
        try:
            for line in stream:
                text = line.strip()
                if not text:
                    continue
                try:
                    msg = json.loads(text)
                except Exception:
                    self._stderr_lines.append(f"[stdout-nonjson] {text}")
                    continue
                if not isinstance(msg, dict):
                    continue
                typ = msg.get("type")
                with self._cond:
                    if typ == "response":
                        self._responses[msg.get("id")] = msg
                    elif typ == "event":
                        state = msg.get("state")
                        if isinstance(state, dict):
                            self._normalize_state(state)
                        self._events.append(msg)
                        if isinstance(state, dict):
                            self._last_state = state
                    elif typ == "ready":
                        self._ready = msg
                    self._cond.notify_all()
        except Exception as exc:  # stream closed under us
            self._stderr_lines.append(f"[stdout-reader] {exc}")
        finally:
            with self._cond:
                self._eof = True
                self._cond.notify_all()

    def _read_stderr(self, stream) -> None:
        try:
            for line in stream:
                text = line.rstrip("\r\n")
                if text:
                    self._stderr_lines.append(text)
        except Exception:
            pass

    def _tail_stderr(self, n: int = 15) -> str:
        lines = list(self._stderr_lines)[-n:]
        return "\n".join(lines) if lines else "(no stderr output)"

    @staticmethod
    def _normalize_state(state: dict) -> dict:
        """Enforce the state contract promised to callers.

        * ``status == "in_game"``  =>  ``gameActive`` is True.
        * every item of ``moves`` carries integer ``row`` / ``col`` / ``stone``.
        """
        if not isinstance(state, dict):
            return state
        if state.get("status") == "in_game":
            state["gameActive"] = True
        moves = state.get("moves")
        if isinstance(moves, list):
            normalized = []
            for mv in moves:
                if isinstance(mv, dict) and all(k in mv for k in ("row", "col", "stone")):
                    item = dict(mv)
                    item["row"] = int(mv["row"])
                    item["col"] = int(mv["col"])
                    item["stone"] = int(mv["stone"])
                    normalized.append(item)
            state["moves"] = normalized
        return state

    # ------------------------------------------------------------- transport

    def _request(self, method: str, params: Optional[dict] = None, timeout: float = 30.0) -> Any:
        if self._closed:
            raise HeadlessError("client is closed", "CLOSED")
        proc = self._proc
        if proc is None or proc.poll() is not None:
            raise HeadlessError(
                f"node bridge is not running (exit={proc.poll() if proc is not None else None}):\n{self._tail_stderr()}",
                "NOT_RUNNING",
            )
        with self._req_lock:
            self._next_id += 1
            rid = self._next_id
            payload = {"id": rid, "method": method, "params": params or {}}
            try:
                assert proc.stdin is not None
                proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
                proc.stdin.flush()
            except Exception as exc:
                raise HeadlessError(
                    f"failed to write to node bridge: {exc}\n{self._tail_stderr()}", "WRITE_FAILED"
                ) from exc
            deadline = time.monotonic() + timeout
            with self._cond:
                while rid not in self._responses:
                    if self._eof or proc.poll() is not None:
                        # One last check: the response may have arrived just before EOF.
                        if rid in self._responses:
                            break
                        raise HeadlessError(
                            f"node bridge exited while waiting for {method} (exit={proc.poll()}):\n{self._tail_stderr()}",
                            "BRIDGE_EXITED",
                        )
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise HeadlessTimeout(
                            f"timeout waiting for {method} response after {timeout:.1f}s", "TIMEOUT"
                        )
                    self._cond.wait(min(remaining, 0.5))
                resp = self._responses.pop(rid)
        if not resp.get("ok"):
            err = resp.get("error") or {}
            raise HeadlessError(err.get("message") or f"{method} failed", err.get("code"), err.get("data"))
        result = resp.get("result")
        if isinstance(result, dict):
            state = result.get("state")
            if isinstance(state, dict):
                self._normalize_state(state)
                self._last_state = state
            elif "hasRoom" in result and "status" in result:
                self._normalize_state(result)
                self._last_state = result
        return result

    # ---------------------------------------------------------------- events

    @property
    def events(self) -> List[dict]:
        """Copy of all event records received so far (oldest first)."""
        with self._cond:
            return list(self._events)

    def event_names(self) -> List[str]:
        with self._cond:
            return [str(ev.get("event")) for ev in self._events]

    def events_named(self, event_type: str, since: int = 0) -> List[dict]:
        with self._cond:
            return [ev for ev in self._events[since:] if ev.get("event") == event_type]

    def wait_for_event(
        self,
        event_type: str,
        timeout: float = 20.0,
        since: int = 0,
        predicate: Optional[Callable[[dict], bool]] = None,
    ) -> dict:
        """Block until a Socket.IO event named ``event_type`` has been recorded.

        ``since`` is an index into :attr:`events` (0 = search from the start, so
        events that already arrived before this call are still found).
        """
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for ev in self._events[since:]:
                    if ev.get("event") == event_type and (predicate is None or predicate(ev)):
                        return ev
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise HeadlessTimeout(
                        f"timeout waiting for event {event_type!r} after {timeout:.1f}s; seen: {self.event_names()}",
                        "TIMEOUT",
                    )
                if self._eof:
                    raise HeadlessError(
                        f"node bridge exited while waiting for event {event_type!r}:\n{self._tail_stderr()}",
                        "BRIDGE_EXITED",
                    )
                self._cond.wait(min(remaining, 0.5))

    # --------------------------------------------------------------- polling

    def state(self, refresh: bool = False, timeout: float = 12.0) -> dict:
        """Return the current state snapshot.

        With ``refresh=True`` the Node client first asks the server for an
        authoritative ``game-state-sync`` (up to ~5 s) and adds the server reply
        under ``state["refresh"]`` (``{"ok": True, "data": {...}}`` on success).
        """
        params: Dict[str, Any] = {"refresh": bool(refresh)}
        return self._request("state", params, timeout=timeout)

    def wait_until(
        self,
        predicate: Callable[[dict], bool],
        timeout: float = 20.0,
        interval: float = 0.05,
        description: str = "condition",
    ) -> dict:
        """Poll :meth:`state` until ``predicate(state)`` is true; return that state."""
        deadline = time.monotonic() + timeout
        last: Optional[dict] = None
        while True:
            last = self.state()
            if predicate(last):
                return last
            if time.monotonic() >= deadline:
                raise HeadlessTimeout(
                    "timeout waiting for {desc} after {t:.1f}s; last state: status={status} yourColor={color} "
                    "currentPlayer={turn} yourTurn={yt} moveNumber={mn} ended={ended} result={result}".format(
                        desc=description,
                        t=timeout,
                        status=last.get("status"),
                        color=last.get("yourColor"),
                        turn=last.get("currentPlayer"),
                        yt=last.get("yourTurn"),
                        mn=last.get("moveNumber"),
                        ended=last.get("ended"),
                        result=last.get("result"),
                    ),
                    "TIMEOUT",
                )
            time.sleep(interval)

    def wait_for_turn(self, timeout: float = 20.0) -> dict:
        """Wait until it is this client's turn; return the state."""
        return self.wait_until(lambda s: bool(s.get("yourTurn")), timeout, description="your turn")

    def wait_for_game_end(self, timeout: float = 20.0) -> dict:
        """Wait until the current game has ended; return the state."""
        return self.wait_until(lambda s: bool(s.get("ended")), timeout, description="game end")

    # -------------------------------------------------------------- commands

    def ping(self, timeout: float = 5.0) -> dict:
        return self._request("ping", {}, timeout=timeout)

    def parse_invite(self, raw: str, timeout: float = 5.0) -> dict:
        """Parse an invite URL / query string / bare room code via the Node helper."""
        return self._request("parse_invite", {"raw": raw}, timeout=timeout)

    def build_invite(self, room_id: str, token: str, timeout: float = 5.0) -> str:
        """Build the canonical private-room invite URL."""
        res = self._request("build_invite", {"roomId": room_id, "token": token}, timeout=timeout)
        return res["inviteUrl"]

    def payload_preview(
        self, kind: str = "public", nickname: Optional[str] = None,
        room_id: Optional[str] = None, token: Optional[str] = None, timeout: float = 5.0,
    ) -> dict:
        """Return the exact ``join-game`` payload the Node client would send (no network)."""
        params: Dict[str, Any] = {"kind": kind}
        if nickname is not None:
            params["nickname"] = nickname
        if room_id is not None:
            params["roomId"] = room_id
        if token is not None:
            params["token"] = token
        return self._request("payload_preview", params, timeout=timeout)["payload"]

    def create_room(self, nickname: Optional[str] = None, timeout: float = 25.0) -> dict:
        """Create a private room; returns ``{ok, roomId, token, inviteUrl, nickname, state}``."""
        params: Dict[str, Any] = {"timeout_ms": int(max(1.0, timeout - 2.0) * 1000)}
        if nickname is not None:
            params["nickname"] = nickname
        res = self._request("create_room", params, timeout=timeout)
        self.room_id = res.get("roomId")
        self.token = res.get("token")
        self.invite_url = res.get("inviteUrl")
        if res.get("nickname"):
            self.nickname = res["nickname"]
        return res

    def join_public(self, nickname: Optional[str] = None, timeout: float = 15.0) -> dict:
        """Enter public matchmaking (``isPrivate: false``); never plays a move by itself.

        Returns ``{ok, stage, matched, queued, roomId, state}`` where ``stage`` is
        the first server reply: ``"room-joined"``, ``"waiting-for-player"`` (queued,
        ``queued == True``) or ``"game-start"`` (server paired us immediately,
        ``matched == True``, ``state["status"] == "in_game"``).  The server may pair
        us with a real player at once; call :meth:`cancel_queue` to back out
        without moving.
        """
        params: Dict[str, Any] = {"timeout_ms": int(max(1.0, timeout - 2.0) * 1000)}
        if nickname is not None:
            params["nickname"] = nickname
        res = self._request("join_public", params, timeout=timeout)
        if nickname is not None:
            self.nickname = nickname
        self.room_id = res.get("roomId")
        self.token = None
        self.invite_url = None
        return res

    def cancel_queue(self, timeout: float = 6.0) -> dict:
        """Cancel public matchmaking: send ``leave-room`` (if a roomId is known) and disconnect.

        Returns ``{ok, roomId, wasMatched, state}``.  ``wasMatched`` is True when the
        server had already paired us before we cancelled (we still send no move).
        """
        res = self._request("cancel_queue", {}, timeout=timeout)
        self.room_id = None
        self.token = None
        self.invite_url = None
        if isinstance(res, dict) and isinstance(res.get("state"), dict):
            self._last_state = res["state"]
        return res

    def join_room(
        self,
        invite_url: Optional[str] = None,
        room_id: Optional[str] = None,
        token: Optional[str] = None,
        nickname: Optional[str] = None,
        timeout: float = 30.0,
    ) -> dict:
        """Join a private room via invite URL or ``room_id`` + ``token``.

        Blocks until the server emits ``game-start`` and returns the state dict
        (``status == "in_game"``, ``yourColor`` set, ...).
        """
        params: Dict[str, Any] = {"timeout_ms": int(max(1.0, timeout - 2.0) * 1000)}
        if invite_url is not None:
            params["inviteUrl"] = invite_url
        if room_id is not None:
            params["roomId"] = room_id
        if token is not None:
            params["token"] = token
        if nickname is not None:
            params["nickname"] = nickname
        res = self._request("join_room", params, timeout=timeout)
        if nickname is not None:
            self.nickname = nickname
        self.room_id = res.get("roomId")
        self.invite_url = res.get("inviteUrl")
        if token is not None:
            self.token = token
        return res

    def move(self, row: int, col: int, timeout: float = 15.0) -> dict:
        """Play ``(row, col)``.  Returns ``{ok, row, col, stone, state}`` or ``{ok: False, reason, message, state}``."""
        res = self._request("move", {"row": int(row), "col": int(col)}, timeout=timeout)
        if isinstance(res, dict) and isinstance(res.get("state"), dict):
            self._last_state = res["state"]
        return res

    def resign(self, timeout: float = 10.0) -> dict:
        """Resign the current game; waits for ``game-end``."""
        return self._request("resign", {}, timeout=timeout)

    def rematch(self, decline: bool = False, timeout: float = 15.0) -> dict:
        """Request/accept a rematch (or decline it).  Returns ``{ok, status|declined, state}``."""
        res = self._request("rematch", {"decline": bool(decline)}, timeout=timeout)
        if isinstance(res, dict) and isinstance(res.get("state"), dict):
            self._last_state = res["state"]
        return res

    def leave(self, timeout: float = 6.0) -> dict:
        """Send ``leave-room`` and close the socket; the Node process stays alive."""
        res = self._request("leave", {}, timeout=timeout)
        self.room_id = None
        self.token = None
        self.invite_url = None
        if isinstance(res, dict) and isinstance(res.get("state"), dict):
            self._last_state = res["state"]
        return res

    def close(self, timeout: float = 5.0) -> None:
        """Leave the room if needed, shut the Node bridge down, reap the process. Idempotent."""
        if self._closed:
            return
        proc = self._proc
        try:
            if proc is not None and proc.poll() is None:
                try:
                    if self._last_state and self._last_state.get("hasRoom"):
                        self._request("leave", {}, timeout=min(3.0, timeout))
                except Exception:
                    pass
                try:
                    self._request("shutdown", {}, timeout=min(3.0, timeout))
                except Exception:
                    pass
                try:
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    try:
                        proc.terminate()
                        proc.wait(timeout=2.0)
                    except Exception:
                        try:
                            proc.kill()
                        except Exception:
                            pass
        finally:
            self._closed = True
            for stream in (proc.stdin, proc.stdout, proc.stderr) if proc is not None else ():
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass

    # ------------------------------------------------------------ context mgr

    def __enter__(self) -> "HeadlessClient":
        if not self.is_alive:
            self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        try:
            proc = getattr(self, "_proc", None)
            if proc is not None and proc.poll() is None:
                proc.terminate()
        except Exception:
            pass
