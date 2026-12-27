#!/usr/bin/env python3
"""Live smoke test for the browser-free gomoku.com private-room client.

Two independent Node clients (``SmokeA`` creator, ``SmokeB`` joiner) are spawned
through :class:`gomoku_bot.headless.HeadlessClient`.  They create and join the
same private room, play a full game to a five-in-a-row win, verify that every
move is mirrored on the other client, request a rematch (both must consent),
verify the restarted game accepts a move, and finally leave.

Evidence written under ``logs/`` (override with ``--log-dir``):
    headless_smoke.log            human-readable step log (this script)
    headless_node_creator.log     Node client log + raw Socket.IO frames (SmokeA)
    headless_node_joiner.log      Node client log + raw Socket.IO frames (SmokeB)
    headless_events.jsonl         every Socket.IO event each client received
    headless_summary.json         structured result (also copied to --json-out)

Exit code 0 = every assertion passed; 1 = failure (summary carries traceback
and the last stderr lines of each Node client).

Optional public-queue probe (NOT part of the default run; it touches public
matchmaking and may be paired with a real waiting player)::

    python scripts/headless_smoke.py --public-probe

That mode joins public matchmaking with ONE client, records whatever the server
answers first (room-joined / waiting-for-player / game-start), sends NO move,
then cancels with ``leave-room`` + disconnect.  Evidence goes to
``logs/headless_public*``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gomoku_bot.headless import HeadlessClient, HeadlessError  # noqa: E402

INVITE_RE = re.compile(r"^https://gomoku\.com/zh-cn/online-battle/\?room=[A-Za-z0-9_-]+&token=[A-Za-z0-9_-]+$")

# Black (the joiner in the live protocol) plays (7,7)..(7,11); White plays (0,0)..(0,3).
# Black completes five in a row on move 9, before White can.
MOVE_SEQUENCE: List[tuple[int, int]] = [
    (7, 7), (0, 0),
    (7, 8), (0, 1),
    (7, 9), (0, 2),
    (7, 10), (0, 3),
    (7, 11),
]


class SmokeLog:
    def __init__(self, path: Path):
        self.path = path
        self.lines: List[str] = []
        path.write_text("", encoding="utf-8")

    def __call__(self, message: str) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {message}"
        self.lines.append(line)
        print(line, flush=True)
        try:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass


def _create_room_with_retry(client: HeadlessClient, log: SmokeLog, attempts: int = 4, timeout: float = 25.0) -> dict:
    last_exc: Optional[BaseException] = None
    for attempt in range(1, attempts + 1):
        try:
            return client.create_room(timeout=timeout)
        except HeadlessError as exc:
            last_exc = exc
            if exc.code in ("RATE_LIMITED", "TEMP_BLOCKED") and attempt < attempts:
                delay = 2.5 * attempt
                log(f"create_room got {exc.code} ({exc}); retry {attempt + 1}/{attempts} in {delay:.1f}s")
                time.sleep(delay)
                continue
            raise
    assert last_exc is not None
    raise last_exc


def _trim_state(state: dict) -> dict:
    keys = ("status", "isPublic", "queued", "isCreator", "yourColor", "opponentName", "currentPlayer", "yourTurn", "moveNumber", "ended", "gameId", "result", "gameActive")
    return {k: state.get(k) for k in keys}


def run_smoke(log_dir: Path, json_out: Optional[Path] = None) -> dict:
    log_dir.mkdir(parents=True, exist_ok=True)
    smoke_log_path = log_dir / "headless_smoke.log"
    log = SmokeLog(smoke_log_path)
    t0 = time.monotonic()
    started_at = datetime.now(timezone.utc).isoformat()

    summary: Dict[str, Any] = {
        "ok": False,
        "started_at": started_at,
        "finished_at": None,
        "duration_s": None,
        "protocol": {
            "transport": "Engine.IO v4 over WebSocket + Socket.IO",
            "ws_url": "wss://gomoku.com/socket.io/?EIO=4&transport=websocket",
            "invite_url_pattern": "https://gomoku.com/zh-cn/online-battle/?room=<roomId>&token=<accessToken>",
        },
        "room": None,
        "colors": None,
        "game_start": None,
        "moves": [],
        "game_end": None,
        "rematch": None,
        "new_game_first_move": None,
        "leave": None,
        "steps": [],
        "errors": [],
        "diagnostics": {},
        "logs": {
            "smoke_log": str(smoke_log_path),
            "node_creator": str(log_dir / "headless_node_creator.log"),
            "node_joiner": str(log_dir / "headless_node_joiner.log"),
            "events_jsonl": str(log_dir / "headless_events.jsonl"),
            "summary_json": str(log_dir / "headless_summary.json"),
        },
    }

    def step(name: str, **data: Any) -> None:
        entry = {"step": name, "at_ms": int((time.monotonic() - t0) * 1000), **data}
        summary["steps"].append(entry)

    a: Optional[HeadlessClient] = None
    b: Optional[HeadlessClient] = None
    try:
        log("=== headless smoke: two Node clients create + join a private gomoku.com room ===")
        a = HeadlessClient("SmokeA", log_path=log_dir / "headless_node_creator.log", trace=True)
        log(f"SmokeA node bridge ready pid={a.pid} node={a.ping()['node']}")

        # ------------------------------------------------------------ create
        room = _create_room_with_retry(a, log)
        room_id, token, invite = room["roomId"], room["token"], room["inviteUrl"]
        assert room["ok"] is True, room
        assert isinstance(room_id, str) and room_id, room
        assert isinstance(token, str) and token, room
        assert invite == f"https://gomoku.com/zh-cn/online-battle/?room={room_id}&token={token}", invite
        assert INVITE_RE.match(invite), f"unexpected invite URL format: {invite!r}"
        assert room["state"]["status"] == "waiting", room["state"]["status"]
        assert room["state"]["hasRoom"] is True and room["state"]["isCreator"] is True
        summary["room"] = {
            "roomId": room_id,
            "token": token,
            "inviteUrl": invite,
            "creatorNickname": room["nickname"],
            "statusAfterCreate": room["state"]["status"],
        }
        step("create_room", roomId=room_id, inviteUrl=invite, status=room["state"]["status"])
        log(f"SmokeA created room #{room_id}; inviteUrl={invite}")

        # -------------------------------------------------------------- join
        b = HeadlessClient("SmokeB", log_path=log_dir / "headless_node_joiner.log", trace=True)
        log(f"SmokeB node bridge ready pid={b.pid} node={b.ping()['node']}")
        sb = b.join_room(invite_url=invite, nickname="SmokeB", timeout=30)
        assert sb["status"] == "in_game", sb.get("status")
        assert sb["hasRoom"] is True and sb["isCreator"] is False
        sa = a.wait_until(
            lambda s: s["status"] == "in_game" and s["yourColor"] in ("black", "white"),
            timeout=15,
            description="creator sees game-start",
        )
        ev_a = a.wait_for_event("game-start", timeout=5)
        ev_b = b.wait_for_event("game-start", timeout=5)
        assert ev_a["data"]["roomId"] == room_id and ev_b["data"]["roomId"] == room_id
        assert {sa["yourColor"], sb["yourColor"]} == {"black", "white"}, (sa["yourColor"], sb["yourColor"])
        assert sa["currentPlayer"] == "black" and sb["currentPlayer"] == "black"
        assert sa["yourTurn"] == (sa["yourColor"] == "black")
        assert sb["yourTurn"] == (sb["yourColor"] == "black")
        assert sa["opponentName"] == "SmokeB" and sb["opponentName"] == "SmokeA", (sa["opponentName"], sb["opponentName"])
        assert sa["moveNumber"] == 0 and sb["moveNumber"] == 0
        assert sa["ended"] is False and sb["ended"] is False
        assert sa["gameActive"] is True and sb["gameActive"] is True
        assert sa["inviteUrl"] == invite, sa["inviteUrl"]
        players_a = [{"name": p.get("name"), "color": p.get("color"), "id": p.get("id")} for p in ev_a["data"].get("players", [])]
        summary["colors"] = {"SmokeA": sa["yourColor"], "SmokeB": sb["yourColor"]}
        summary["game_start"] = {
            "SmokeA": {"event": "game-start", "seq": ev_a["seq"], "yourColor": sa["yourColor"], "yourTurn": sa["yourTurn"],
                       "opponentName": sa["opponentName"], "currentPlayer": sa["currentPlayer"], "moveNumber": sa["moveNumber"],
                       "gameId": sa["gameId"], "hasResumeToken": sa["hasResumeToken"]},
            "SmokeB": {"event": "game-start", "seq": ev_b["seq"], "yourColor": sb["yourColor"], "yourTurn": sb["yourTurn"],
                       "opponentName": sb["opponentName"], "currentPlayer": sb["currentPlayer"], "moveNumber": sb["moveNumber"],
                       "gameId": sb["gameId"], "hasResumeToken": sb["hasResumeToken"]},
            "players": players_a,
            "roomId": room_id,
        }
        step("game_start", a_color=sa["yourColor"], b_color=sb["yourColor"], a_turn=sa["yourTurn"], b_turn=sb["yourTurn"],
             a_opponent=sa["opponentName"], b_opponent=sb["opponentName"])
        log(f"both clients received game-start: SmokeA={sa['yourColor']} (yourTurn={sa['yourTurn']}), "
            f"SmokeB={sb['yourColor']} (yourTurn={sb['yourTurn']}), currentPlayer=black")

        by_color = {
            "black": a if sa["yourColor"] == "black" else b,
            "white": b if sa["yourColor"] == "black" else a,
        }
        label = {
            "black": "SmokeA" if sa["yourColor"] == "black" else "SmokeB",
            "white": "SmokeB" if sa["yourColor"] == "black" else "SmokeA",
        }
        step("colors_assigned", black=label["black"], white=label["white"])

        # ------------------------------------------------------------- moves
        for i, (row, col) in enumerate(MOVE_SEQUENCE):
            n = i + 1
            mover_color = "black" if i % 2 == 0 else "white"
            other_color = "white" if mover_color == "black" else "black"
            mover = by_color[mover_color]
            other = by_color[other_color]
            stone = 1 if mover_color == "black" else 2

            before = mover.wait_for_turn(timeout=10)
            assert before["moveNumber"] == n - 1, (before["moveNumber"], n - 1)
            assert before["currentPlayer"] == mover_color, (before["currentPlayer"], mover_color)
            res = mover.move(row, col, timeout=15)
            if not res.get("ok"):
                raise AssertionError(f"move {n} by {mover_color} ({row},{col}) failed: {res}")
            mstate = res["state"]
            assert mstate["board"][row][col] == stone, (row, col, stone, mstate["board"][row][col])
            assert mstate["moveNumber"] == n, (mstate["moveNumber"], n)
            assert mstate["lastMove"] == {"row": row, "col": col}, mstate["lastMove"]
            assert len(mstate["moves"]) == n, len(mstate["moves"])

            other_state = other.wait_until(
                lambda s, r=row, c=col, st=stone, expect_n=n: (
                    s["board"][r][c] == st and s["moveNumber"] == expect_n
                ),
                timeout=10,
                description=f"opponent observes move {n} at ({row},{col})",
            )
            assert other_state["board"] == mstate["board"], f"board divergence after move {n}"
            assert other_state["moveNumber"] == mstate["moveNumber"] == n
            assert other_state["lastMove"] == {"row": row, "col": col}

            if n < len(MOVE_SEQUENCE):
                assert mstate["yourTurn"] is False and mstate["currentPlayer"] == other_color, mstate["currentPlayer"]
                assert other_state["yourTurn"] is True and other_state["currentPlayer"] == other_color, other_state["currentPlayer"]
                assert other_state["ended"] is False
            entry = {
                "n": n,
                "by": label[mover_color],
                "color": mover_color,
                "row": row,
                "col": col,
                "stone": stone,
                "moveNumber": n,
                "mover_sees_stone": mstate["board"][row][col],
                "opponent_sees_stone": other_state["board"][row][col],
                "opponent_moveNumber": other_state["moveNumber"],
                "opponent_yourTurn": other_state["yourTurn"],
                "opponent_currentPlayer": other_state["currentPlayer"],
                "board_rows_after": other_state["rows"],
            }
            summary["moves"].append(entry)
            step("move", **{k: v for k, v in entry.items() if k != "board_rows_after"})
            log(f"move {n}/9: {label[mover_color]}({mover_color}) -> ({row},{col}) stone={stone} ok; "
                f"{label[other_color]} sees board[{row}][{col}]={other_state['board'][row][col]} moveNumber={other_state['moveNumber']} "
                f"yourTurn={other_state['yourTurn']} currentPlayer={other_state['currentPlayer']}")

        # ---------------------------------------------------------- game end
        end_a = a.wait_until(lambda s: s["ended"] is True, timeout=10, description="SmokeA sees game-end")
        end_b = b.wait_until(lambda s: s["ended"] is True, timeout=10, description="SmokeB sees game-end")
        ev_end_a = a.wait_for_event("game-end", timeout=5)
        ev_end_b = b.wait_for_event("game-end", timeout=5)
        assert end_a["status"] == "ended" and end_b["status"] == "ended"
        assert end_a["gameActive"] is False and end_b["gameActive"] is False
        assert end_a["board"] == end_b["board"], "final boards differ"
        assert end_a["moveNumber"] == end_b["moveNumber"] == len(MOVE_SEQUENCE) == 9
        assert end_a["result"] is not None and end_b["result"] is not None
        expected_a = "win" if sa["yourColor"] == "black" else "lose"
        expected_b = "win" if sb["yourColor"] == "black" else "lose"
        assert end_a["result"]["outcome"] == expected_a, (end_a["result"], expected_a)
        assert end_b["result"]["outcome"] == expected_b, (end_b["result"], expected_b)
        assert end_a["result"]["winner"] == label["black"] == ev_end_a["data"].get("winner"), end_a["result"]
        assert end_a["result"]["loser"] == label["white"] == ev_end_a["data"].get("loser"), end_a["result"]
        assert end_a["result"]["type"] == "win" and ev_end_b["data"].get("type") == "win"
        assert end_a["result"]["text"] == ("你赢了" if expected_a == "win" else "你输了"), end_a["result"]["text"]
        assert end_b["result"]["text"] == ("你赢了" if expected_b == "win" else "你输了"), end_b["result"]["text"]
        summary["game_end"] = {
            "SmokeA": {"outcome": end_a["result"]["outcome"], "result": end_a["result"], "ended": end_a["ended"], "gameActive": end_a["gameActive"]},
            "SmokeB": {"outcome": end_b["result"]["outcome"], "result": end_b["result"], "ended": end_b["ended"], "gameActive": end_b["gameActive"]},
            "winner": end_a["result"]["winner"],
            "loser": end_a["result"]["loser"],
            "type": end_a["result"]["type"],
            "moveNumber": end_a["moveNumber"],
            "both_boards_equal": end_a["board"] == end_b["board"],
            "final_rows": end_a["rows"],
            "game_end_payload_seen_by_a": ev_end_a["data"],
            "game_end_payload_seen_by_b": ev_end_b["data"],
        }
        step("game_end", a_outcome=end_a["result"]["outcome"], b_outcome=end_b["result"]["outcome"],
             winner=end_a["result"]["winner"], loser=end_a["result"]["loser"], type=end_a["result"]["type"], moveNumber=end_a["moveNumber"])
        log(f"game-end: winner={end_a['result']['winner']} loser={end_a['result']['loser']} type={end_a['result']['type']} "
            f"SmokeA={end_a['result']['outcome']} SmokeB={end_b['result']['outcome']} moveNumber={end_a['moveNumber']} both_boards_equal=True")

        # ----------------------------------------------------------- rematch
        old_a, old_b = end_a["gameId"], end_b["gameId"]
        requester = by_color["black"]
        responder = by_color["white"]
        r1 = requester.rematch(timeout=12)
        assert r1.get("ok") is True, r1
        assert r1.get("status") == "requested", f"expected rematch-pending ('requested'), got {r1}"
        ev_req = responder.wait_for_event("rematch-requested", timeout=8)
        assert ev_req["data"].get("by") == label["black"], ev_req["data"]
        r2 = responder.rematch(timeout=12)
        assert r2.get("ok") is True and r2.get("status") == "started", r2

        def restarted(s: dict, old_gid: int) -> bool:
            return (
                s["status"] == "in_game" and s["ended"] is False and s["gameActive"] is True
                and s["gameId"] > old_gid and s["moveNumber"] == 0 and s["emptyCount"] == 225
            )

        new_a = a.wait_until(lambda s: restarted(s, old_a), timeout=10, description="SmokeA sees restarted game")
        new_b = b.wait_until(lambda s: restarted(s, old_b), timeout=10, description="SmokeB sees restarted game")
        ev_restart_a = a.wait_for_event("game-restart", timeout=5)
        ev_restart_b = b.wait_for_event("game-restart", timeout=5)
        assert new_a["board"] == new_b["board"] and new_a["emptyCount"] == 225
        assert {new_a["yourColor"], new_b["yourColor"]} == {"black", "white"}
        assert new_a["currentPlayer"] == "black" and new_b["currentPlayer"] == "black"
        assert new_a["yourTurn"] == (new_a["yourColor"] == "black")
        assert new_b["yourTurn"] == (new_b["yourColor"] == "black")
        assert new_a["opponentName"] == "SmokeB" and new_b["opponentName"] == "SmokeA"
        colors_after = {"SmokeA": new_a["yourColor"], "SmokeB": new_b["yourColor"]}
        colors_swapped = colors_after != summary["colors"]
        summary["rematch"] = {
            "requester": label["black"],
            "first_response": {"ok": r1["ok"], "status": r1["status"]},
            "rematch_requested_event": {"by": ev_req["data"].get("by"), "data": ev_req["data"]},
            "second_response": {"ok": r2["ok"], "status": r2["status"]},
            "restarted": True,
            "old_game_ids": {"SmokeA": old_a, "SmokeB": old_b},
            "new_game_ids": {"SmokeA": new_a["gameId"], "SmokeB": new_b["gameId"]},
            "colors_before": summary["colors"],
            "colors_after": colors_after,
            "colors_swapped": colors_swapped,
            "new_game_moveNumber": new_a["moveNumber"],
            "new_game_emptyCount": new_a["emptyCount"],
            "game_restart_payload_seen_by_a_keys": sorted(ev_restart_a["data"].keys()),
            "game_restart_currentPlayer": ev_restart_a["data"].get("currentPlayer"),
            "game_restart_players": [{"name": p.get("name"), "color": p.get("color")} for p in ev_restart_a["data"].get("players", [])],
        }
        step("rematch", requester=label["black"], first_status=r1["status"], second_status=r2["status"],
             new_game_ids=summary["rematch"]["new_game_ids"], colors_before=summary["colors"], colors_after=colors_after,
             colors_swapped=colors_swapped)
        log(f"rematch: {label['black']} requested -> rematch-pending; {label['white']} accepted -> game-restart; "
            f"new gameIds A={new_a['gameId']} B={new_b['gameId']} moveNumber=0 emptyCount=225 "
            f"colors {summary['colors']} -> {colors_after} swapped={colors_swapped}")

        # ------------------------------------------- first move of new game
        new_by_color = {
            "black": a if new_a["yourColor"] == "black" else b,
            "white": b if new_a["yourColor"] == "black" else a,
        }
        new_label = {
            "black": "SmokeA" if new_a["yourColor"] == "black" else "SmokeB",
            "white": "SmokeB" if new_a["yourColor"] == "black" else "SmokeA",
        }
        new_black, new_white = new_by_color["black"], new_by_color["white"]
        new_black.wait_for_turn(timeout=10)
        res_new = new_black.move(7, 7, timeout=15)
        assert res_new.get("ok") is True, res_new
        assert res_new["state"]["board"][7][7] == 1 and res_new["state"]["moveNumber"] == 1
        expected_new_gid = new_a["gameId"] if new_black is a else new_b["gameId"]
        assert res_new["state"]["gameId"] == expected_new_gid, (res_new["state"]["gameId"], expected_new_gid)
        new_other = new_white.wait_until(
            lambda s: s["board"][7][7] == 1 and s["moveNumber"] == 1 and s["yourTurn"] is True,
            timeout=10,
            description="new game: white sees black's move and gets the turn",
        )
        summary["new_game_first_move"] = {
            "by": new_label["black"], "color": "black", "row": 7, "col": 7, "ok": True,
            "opponent": new_label["white"], "opponent_sees_stone": new_other["board"][7][7],
            "opponent_moveNumber": new_other["moveNumber"], "opponent_yourTurn": new_other["yourTurn"],
            "opponent_currentPlayer": new_other["currentPlayer"],
        }
        step("new_game_move", **summary["new_game_first_move"])
        log(f"new game: {new_label['black']}(black) -> (7,7) ok; {new_label['white']} sees board[7][7]={new_other['board'][7][7]} "
            f"moveNumber={new_other['moveNumber']} yourTurn={new_other['yourTurn']}")

        # ------------------------------------------------------------- leave
        la = a.leave(timeout=6)
        lb = b.leave(timeout=6)
        assert la.get("ok") is True and lb.get("ok") is True
        after_a, after_b = a.state(), b.state()
        assert after_a["hasRoom"] is False and after_b["hasRoom"] is False
        assert after_a["status"] == "idle" and after_b["status"] == "idle"
        summary["leave"] = {
            "SmokeA": {"ok": True, "hasRoom": after_a["hasRoom"], "status": after_a["status"]},
            "SmokeB": {"ok": True, "hasRoom": after_b["hasRoom"], "status": after_b["status"]},
        }
        step("leave", a_hasRoom=False, b_hasRoom=False)
        log("both clients left the room (hasRoom=False, status=idle)")

        summary["event_names"] = {"SmokeA": a.event_names(), "SmokeB": b.event_names()}
        summary["ok"] = True
        log(f"=== PASS: headless smoke succeeded in {time.monotonic() - t0:.2f}s ===")
    except Exception as exc:  # noqa: BLE001 - report every failure
        tb = traceback.format_exc()
        summary["errors"].append({
            "type": type(exc).__name__,
            "code": getattr(exc, "code", None),
            "message": str(exc),
            "traceback": tb,
        })
        log(f"!!! FAILED: {type(exc).__name__}: {exc}")
        for line in tb.strip().splitlines()[-6:]:
            log(f"    {line}")
        for name, client in (("SmokeA", a), ("SmokeB", b)):
            if client is not None:
                summary["diagnostics"][name] = {
                    "stderr_tail": client._tail_stderr(40),
                    "event_names": client.event_names(),
                    "last_state": _trim_state(client._last_state or {}),
                }
    finally:
        # Dump every event each client saw (trimmed state) for later inspection.
        events_path = log_dir / "headless_events.jsonl"
        try:
            with events_path.open("w", encoding="utf-8") as fh:
                for name, client in (("SmokeA", a), ("SmokeB", b)):
                    if client is None:
                        continue
                    for rec in client.events:
                        state = rec.get("state") if isinstance(rec.get("state"), dict) else {}
                        fh.write(json.dumps({
                            "client": name,
                            "seq": rec.get("seq"),
                            "ts": rec.get("ts"),
                            "event": rec.get("event"),
                            "data": rec.get("data"),
                            "state": _trim_state(state),
                        }, ensure_ascii=False) + "\n")
        except Exception as exc:  # pragma: no cover
            log(f"failed to write events dump: {exc}")

        for name, client in (("SmokeB", b), ("SmokeA", a)):
            if client is None:
                continue
            try:
                client.close(timeout=4.0)
                log(f"{name} closed")
            except Exception as exc:  # pragma: no cover
                log(f"{name} close error: {exc}")

        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        summary["duration_s"] = round(time.monotonic() - t0, 3)
        summary["ok"] = bool(summary["ok"] and not summary["errors"])
        summary["log_lines"] = log.lines
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        summary_path = log_dir / "headless_summary.json"
        summary_path.write_text(text + "\n", encoding="utf-8")
        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(text + "\n", encoding="utf-8")
    return summary


def run_public_probe(log_dir: Path, nickname: str = "QueueProbeHeadless", timeout: float = 8.0,
                     json_out: Optional[Path] = None) -> dict:
    """Join public matchmaking once, never move, cancel, and record what happened."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log = SmokeLog(log_dir / "headless_public.log")
    t0 = time.monotonic()
    summary: Dict[str, Any] = {
        "ok": False,
        "mode": "public_queue_probe",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "finished_at": None,
        "duration_s": None,
        "note": "One client enters public matchmaking (isPrivate:false), observes the first server reply, sends NO move, then cancels via leave-room + disconnect.",
        "payload": None,
        "join": None,
        "state_before_cancel": None,
        "cancel": None,
        "state_after_cancel": None,
        "moves_sent": 0,
        "events": [],
        "event_names": [],
        "errors": [],
        "diagnostics": {},
        "logs": {
            "public_log": str(log_dir / "headless_public.log"),
            "node_public": str(log_dir / "headless_node_public.log"),
            "events_jsonl": str(log_dir / "headless_public_events.jsonl"),
            "summary_json": str(log_dir / "headless_public_summary.json"),
        },
    }
    client: Optional[HeadlessClient] = None
    try:
        log("=== public queue probe: join public matchmaking, send NO move, cancel ===")
        client = HeadlessClient(nickname, log_path=log_dir / "headless_node_public.log", trace=True)
        summary["payload"] = client.payload_preview("public", nickname=nickname)
        log(f"public join-game payload: {json.dumps(summary['payload'], ensure_ascii=False)}")
        res = client.join_public(timeout=timeout)
        st = res["state"]
        summary["join"] = {
            "ok": res["ok"], "stage": res["stage"], "matched": res["matched"], "queued": res["queued"],
            "roomId": res["roomId"], "status": st["status"], "isPublic": st["isPublic"],
            "queued_flag": st["queued"], "yourColor": st["yourColor"], "opponentName": st["opponentName"],
            "gameActive": st["gameActive"], "yourTurn": st["yourTurn"], "moveNumber": st["moveNumber"],
        }
        log(f"join_public returned: stage={res['stage']} matched={res['matched']} queued={res['queued']} "
            f"roomId={res['roomId']} status={st['status']} isPublic={st['isPublic']} yourColor={st['yourColor']} "
            f"opponent={st['opponentName']} gameActive={st['gameActive']} yourTurn={st['yourTurn']}")
        if st["status"] == "in_game":
            assert st["gameActive"] is True, "status in_game must imply gameActive True"
            assert st["isPublic"] is True
        if res["queued"]:
            assert st["status"] == "waiting" and st["queued"] is True and st["gameActive"] is False, st

        # Observe a short window; never call move().
        time.sleep(2.0 if res["queued"] else 1.0)
        pre = client.state()
        summary["state_before_cancel"] = {
            "status": pre["status"], "isPublic": pre["isPublic"], "queued": pre["queued"],
            "matched": bool(pre["gameStarted"]), "roomId": pre["roomId"], "yourColor": pre["yourColor"],
            "opponentName": pre["opponentName"], "gameActive": pre["gameActive"],
            "moveNumber": pre["moveNumber"], "moves": pre["moves"],
        }
        assert pre["moves"] == [] and pre["moveNumber"] == 0, "public probe must not make any move"
        summary["moves_sent"] = len(pre["moves"])

        cancel = client.cancel_queue(timeout=6.0)
        summary["cancel"] = {
            "ok": cancel["ok"], "roomId": cancel["roomId"], "wasMatched": cancel["wasMatched"],
            "state_hasRoom": cancel["state"]["hasRoom"], "status": cancel["state"]["status"],
        }
        assert cancel["ok"] is True and cancel["state"]["hasRoom"] is False and cancel["state"]["status"] == "idle", cancel
        log(f"cancel_queue returned: ok={cancel['ok']} roomId={cancel['roomId']} wasMatched={cancel['wasMatched']} -> hasRoom=False status=idle")

        time.sleep(1.2)
        after = client.state()
        assert after["hasRoom"] is False and after["status"] == "idle" and after["moveNumber"] == 0, after
        summary["state_after_cancel"] = {"hasRoom": after["hasRoom"], "status": after["status"], "connected": after["connected"]}
        summary["events"] = [{"seq": e["seq"], "event": e["event"], "data": e["data"]} for e in client.events]
        summary["event_names"] = client.event_names()
        summary["ok"] = True
        log(f"=== PASS: public queue probe ok in {time.monotonic() - t0:.2f}s (moves_sent=0) ===")
    except Exception as exc:  # noqa: BLE001
        tb = traceback.format_exc()
        summary["errors"].append({
            "type": type(exc).__name__, "code": getattr(exc, "code", None),
            "message": str(exc), "traceback": tb,
        })
        log(f"!!! FAILED: {type(exc).__name__}: {exc}")
        for line in tb.strip().splitlines()[-6:]:
            log(f"    {line}")
        if client is not None:
            summary["diagnostics"]["stderr_tail"] = client._tail_stderr(40)
            summary["event_names"] = client.event_names()
    finally:
        if client is not None:
            try:
                with (log_dir / "headless_public_events.jsonl").open("w", encoding="utf-8") as fh:
                    for rec in client.events:
                        state = rec.get("state") if isinstance(rec.get("state"), dict) else {}
                        fh.write(json.dumps({
                            "client": nickname, "seq": rec.get("seq"), "ts": rec.get("ts"),
                            "event": rec.get("event"), "data": rec.get("data"), "state": _trim_state(state),
                        }, ensure_ascii=False) + "\n")
            except Exception as exc:  # pragma: no cover
                log(f"failed to write public events dump: {exc}")
            try:
                client.close(timeout=4.0)
                log("client closed")
            except Exception as exc:  # pragma: no cover
                log(f"client close error: {exc}")
        summary["finished_at"] = datetime.now(timezone.utc).isoformat()
        summary["duration_s"] = round(time.monotonic() - t0, 3)
        summary["ok"] = bool(summary["ok"] and not summary["errors"])
        summary["log_lines"] = log.lines
        text = json.dumps(summary, ensure_ascii=False, indent=2)
        (log_dir / "headless_public_summary.json").write_text(text + "\n", encoding="utf-8")
        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(text + "\n", encoding="utf-8")
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Live smoke test: two headless clients play a private gomoku.com room.")
    parser.add_argument("--log-dir", default=str(ROOT / "logs"), help="directory for headless* logs (default: <project>/logs)")
    parser.add_argument("--json-out", default=None, help="also write the summary JSON to this path")
    parser.add_argument("--public-probe", action="store_true",
                        help="opt-in: join public matchmaking once with ONE client, send no move, cancel; writes logs/headless_public*")
    parser.add_argument("--nickname", default="QueueProbeHeadless", help="nickname for --public-probe")
    parser.add_argument("--public-timeout", type=float, default=8.0, help="seconds to wait for the first public matchmaking reply")
    args = parser.parse_args(argv)
    if args.public_probe:
        summary = run_public_probe(
            Path(args.log_dir), nickname=args.nickname, timeout=args.public_timeout,
            json_out=Path(args.json_out) if args.json_out else None,
        )
        if not summary["ok"]:
            print("\nPublic probe FAILED. Errors:", file=sys.stderr)
            for err in summary["errors"]:
                print(f"  {err['type']} [{err.get('code')}]: {err['message']}", file=sys.stderr)
            return 1
        return 0
    summary = run_smoke(Path(args.log_dir), Path(args.json_out) if args.json_out else None)
    if not summary["ok"]:
        print("\nSmoke FAILED. Errors:", file=sys.stderr)
        for err in summary["errors"]:
            print(f"  {err['type']} [{err.get('code')}]: {err['message']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
