"""Tests for the browser-free gomoku.com protocol client.

Offline tests (default) only exercise the Node JSON-lines bridge and URL helpers.
Network tests talk to the real gomoku.com Socket.IO service: they create private
rooms with two throw-away guest clients, play, rematch/resign and leave.

Skip the network tests with::

    set GOMOKU_HEADLESS_NETWORK=0     (PowerShell: $env:GOMOKU_HEADLESS_NETWORK="0")
    pytest tests/test_headless.py -k "not network"
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gomoku_bot.headless import (  # noqa: E402
    DEFAULT_SCRIPT,
    HeadlessClient,
    HeadlessError,
)

NETWORK_ENABLED = os.environ.get("GOMOKU_HEADLESS_NETWORK", "1").strip().lower() not in ("0", "false", "no", "off")
network = pytest.mark.skipif(not NETWORK_ENABLED, reason="GOMOKU_HEADLESS_NETWORK=0 disables live gomoku.com tests")
PUBLIC_ENABLED = os.environ.get("GOMOKU_HEADLESS_PUBLIC", "0").strip().lower() in ("1", "true", "yes", "on")
public_opt_in = pytest.mark.skipif(
    not PUBLIC_ENABLED,
    reason="opt-in only: public matchmaking may pair with a real waiting player; set GOMOKU_HEADLESS_PUBLIC=1 to run",
)

INVITE_PREFIX = "https://gomoku.com/zh-cn/online-battle/?room="
AUTH_INFO = {
    "isAuthenticated": False,
    "realUsername": None,
    "hasAvatar": False,
    "avatarUrl": None,
    "isProfilePublic": False,
    "clientDeviceType": "Desktop",
}


def assert_state_contract(state: dict) -> None:
    """State contract promised by the Python wrapper."""
    assert isinstance(state, dict)
    if state.get("status") == "in_game":
        assert state.get("gameActive") is True, f"status=in_game but gameActive={state.get('gameActive')!r}"
    moves = state.get("moves")
    assert isinstance(moves, list), f"moves must be a list, got {type(moves)!r}"
    for mv in moves:
        assert {"row", "col", "stone"} <= set(mv.keys()), mv
        assert isinstance(mv["row"], int) and isinstance(mv["col"], int) and isinstance(mv["stone"], int), mv
        assert 0 <= mv["row"] <= 14 and 0 <= mv["col"] <= 14, mv
        assert mv["stone"] in (1, 2), mv
    if state.get("status") == "in_game":
        assert state.get("gameStarted") is True and state.get("ended") is False


# --------------------------------------------------------------------- offline


@pytest.fixture
def client(tmp_path):
    c = HeadlessClient("TestOffline", log_path=tmp_path / "headless_node_offline.log", trace=False)
    try:
        yield c
    finally:
        c.close()


def test_node_script_syntax():
    proc = subprocess.run(["node", "--check", str(DEFAULT_SCRIPT)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_bridge_ready_and_ping(client):
    assert client.is_alive
    info = client.ping()
    assert info["pong"] is True
    assert info["protocol"] == 1
    assert info["node"].startswith("v22")
    assert info["nickname"] == "TestOffline"
    assert info["connected"] is False


def test_initial_state_has_no_room(client):
    state = client.state()
    assert_state_contract(state)
    assert state["ok"] is True
    assert state["hasRoom"] is False
    assert state["status"] == "idle"
    assert state["yourColor"] is None and state["playerColor"] is None
    assert state["currentPlayer"] is None and state["yourTurn"] is False
    assert state["boardSize"] == 15
    assert len(state["rows"]) == 15 and all(row == "." * 15 for row in state["rows"])
    assert state["emptyCount"] == 225 and state["stones"] == []


def test_move_without_room_returns_no_room(client):
    res = client.move(7, 7)
    assert res["ok"] is False
    assert res["reason"] == "no_room"
    assert res["state"]["hasRoom"] is False


def test_invite_url_build_and_parse(client):
    built = client.build_invite("ABC123", "deadbeef")
    assert built == "https://gomoku.com/zh-cn/online-battle/?room=ABC123&token=deadbeef"
    assert client.parse_invite(built) == {"roomId": "ABC123", "token": "deadbeef"}
    assert client.parse_invite("?room=R1&token=T1") == {"roomId": "R1", "token": "T1"}
    assert client.parse_invite("room=R2&token=T2") == {"roomId": "R2", "token": "T2"}
    assert client.parse_invite("BARE123") == {"roomId": "BARE123", "token": ""}
    assert client.parse_invite("") == {"roomId": "", "token": ""}
    # non-zh locale path from the website is accepted too
    other = "https://gomoku.com/online-battle/?room=XYZ&token=tok"
    assert client.parse_invite(other) == {"roomId": "XYZ", "token": "tok"}


def test_public_join_payload_matches_online_js(client):
    """join_public must send exactly the payload online.js joinGame() sends for isPrivate:false."""
    payload = client.payload_preview("public", nickname="Alice")
    assert payload == {
        "playerName": "Alice",
        "isPrivate": False,
        "roomId": None,
        "accessToken": None,
        "authInfo": AUTH_INFO,
        "spectateEnabled": False,
        "gameMode": "gomoku",
        "assistedMode": None,
    }
    # The default nickname is used when none is given.
    assert client.payload_preview("public")["playerName"] == "TestOffline"


def test_private_join_payload_matches_reference(client):
    created = client.payload_preview("private", nickname="Alice")
    assert created["isPrivate"] is True and created["roomId"] is None and created["accessToken"] is None
    joined = client.payload_preview("private", nickname="Bob", room_id="R1", token="T1")
    assert joined == {
        "playerName": "Bob",
        "isPrivate": True,
        "roomId": "R1",
        "accessToken": "T1",
        "authInfo": AUTH_INFO,
        "spectateEnabled": False,
        "gameMode": "gomoku",
        "assistedMode": None,
    }


def test_cancel_queue_without_room_is_local(client):
    res = client.cancel_queue()
    assert res["ok"] is False and res["reason"] == "no_room"
    assert res["state"]["hasRoom"] is False


def test_join_without_token_or_room_fails_locally(client):
    with pytest.raises(HeadlessError) as exc:
        client.join_room(room_id="ABC123")
    assert exc.value.code == "MISSING_TOKEN"
    with pytest.raises(HeadlessError) as exc:
        client.join_room()
    assert exc.value.code == "MISSING_ROOM_ID"
    with pytest.raises(HeadlessError) as exc:
        client.join_room(invite_url="https://gomoku.com/zh-cn/online-battle/?room=ABC123")
    assert exc.value.code == "MISSING_TOKEN"


def test_unknown_method_reports_error(client):
    with pytest.raises(HeadlessError) as exc:
        client._request("does_not_exist", {}, timeout=5)
    assert exc.value.code == "UNKNOWN_METHOD"
    # the bridge is still usable afterwards
    assert client.ping()["pong"] is True


def test_close_is_idempotent(tmp_path):
    c = HeadlessClient("TestClose", log_path=tmp_path / "headless_close.log", trace=False)
    assert c.is_alive
    c.close()
    c.close()
    assert not c.is_alive
    with pytest.raises(HeadlessError) as exc:
        c.state()
    assert exc.value.code == "CLOSED"


# --------------------------------------------------------------------- network


def _create_with_retry(client: HeadlessClient, timeout: float = 25.0, attempts: int = 4) -> dict:
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return client.create_room(timeout=timeout)
        except HeadlessError as exc:
            last = exc
            if exc.code in ("RATE_LIMITED", "TEMP_BLOCKED") and attempt < attempts:
                time.sleep(2.5 * attempt)
                continue
            raise
    assert last is not None
    raise last


@network
def test_network_smoke_two_clients_private_room(tmp_path):
    """Run scripts/headless_smoke.py end-to-end and check its structured summary."""
    out_json = tmp_path / "headless_smoke_summary.json"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "headless_smoke.py"), "--json-out", str(out_json)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    assert proc.returncode == 0, f"smoke failed\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
    summary = json.loads(out_json.read_text(encoding="utf-8"))
    assert summary["ok"] is True and summary["errors"] == []

    room = summary["room"]
    assert room["inviteUrl"] == f"{INVITE_PREFIX}{room['roomId']}&token={room['token']}"
    assert room["statusAfterCreate"] == "waiting"

    # both sides received game-start with complementary colors and consistent turn
    colors = summary["colors"]
    assert set(colors.values()) == {"black", "white"}
    gs = summary["game_start"]
    for name in ("SmokeA", "SmokeB"):
        assert gs[name]["event"] == "game-start"
        assert gs[name]["yourColor"] == colors[name]
        assert gs[name]["yourTurn"] == (colors[name] == "black")
        assert gs[name]["currentPlayer"] == "black"
        assert gs[name]["moveNumber"] == 0
        assert gs[name]["hasResumeToken"] is True
    assert gs["SmokeA"]["opponentName"] == "SmokeB" and gs["SmokeB"]["opponentName"] == "SmokeA"

    # 9 alternating moves, every one mirrored on the other client
    moves = summary["moves"]
    assert len(moves) == 9
    black_label = "SmokeA" if colors["SmokeA"] == "black" else "SmokeB"
    white_label = "SmokeB" if black_label == "SmokeA" else "SmokeA"
    for i, mv in enumerate(moves):
        expected_stone = 1 if i % 2 == 0 else 2
        expected_color = "black" if i % 2 == 0 else "white"
        assert mv["n"] == i + 1 and mv["stone"] == expected_stone and mv["color"] == expected_color
        assert mv["by"] == (black_label if i % 2 == 0 else white_label)
        assert mv["mover_sees_stone"] == mv["opponent_sees_stone"] == mv["stone"]
        assert mv["opponent_moveNumber"] == i + 1
        if i < len(moves) - 1:
            assert mv["opponent_yourTurn"] is True
            assert mv["opponent_currentPlayer"] == ("white" if i % 2 == 0 else "black")
    # the final position has Black's five in a row
    final_rows = summary["game_end"]["final_rows"]
    assert final_rows[7][7:12] == "XXXXX"
    assert final_rows[0][:4] == "OOOO"

    ge = summary["game_end"]
    assert ge["winner"] == black_label and ge["loser"] == white_label and ge["type"] == "win"
    assert ge["moveNumber"] == 9 and ge["both_boards_equal"] is True
    assert ge["SmokeA"]["outcome"] == ("win" if colors["SmokeA"] == "black" else "lose")
    assert ge["SmokeB"]["outcome"] == ("win" if colors["SmokeB"] == "black" else "lose")
    assert ge["SmokeA"]["ended"] is True and ge["SmokeB"]["ended"] is True

    rm = summary["rematch"]
    assert rm["restarted"] is True
    assert rm["first_response"] == {"ok": True, "status": "requested"}
    assert rm["second_response"] == {"ok": True, "status": "started"}
    assert rm["rematch_requested_event"]["by"] == black_label
    assert rm["new_game_ids"]["SmokeA"] > rm["old_game_ids"]["SmokeA"]
    assert rm["new_game_ids"]["SmokeB"] > rm["old_game_ids"]["SmokeB"]
    assert rm["new_game_moveNumber"] == 0 and rm["new_game_emptyCount"] == 225
    assert set(rm["colors_after"].values()) == {"black", "white"}

    first = summary["new_game_first_move"]
    assert first["ok"] is True and first["color"] == "black" and (first["row"], first["col"]) == (7, 7)
    assert first["opponent_sees_stone"] == 1 and first["opponent_moveNumber"] == 1 and first["opponent_yourTurn"] is True

    assert summary["leave"]["SmokeA"] == {"ok": True, "hasRoom": False, "status": "idle"}
    assert summary["leave"]["SmokeB"] == {"ok": True, "hasRoom": False, "status": "idle"}

    # event stream evidence
    for name in ("SmokeA", "SmokeB"):
        names = summary["event_names"][name]
        for required in ("room-joined", "game-start", "move-made", "turn-change", "game-end", "rematch-requested" if name == white_label else "rematch-pending", "game-restart"):
            assert required in names, f"{name} missing event {required}: {names}"


@network
def test_network_python_api_direct_two_clients(tmp_path):
    """Drive the Python API directly: join, two moves, server refresh, resign, rematch decline."""
    a = HeadlessClient("PyApiA", log_path=tmp_path / "headless_pyapi_a.log", trace=True)
    b = None
    try:
        room = _create_with_retry(a)
        assert room["inviteUrl"].startswith(INVITE_PREFIX)
        b = HeadlessClient("PyApiB", log_path=tmp_path / "headless_pyapi_b.log", trace=True)
        sb = b.join_room(invite_url=room["inviteUrl"], nickname="PyApiB", timeout=30)
        sa = a.wait_until(lambda s: s["status"] == "in_game", timeout=15, description="creator in game")
        assert_state_contract(sa)
        assert_state_contract(sb)
        assert sa["gameActive"] is True and sb["gameActive"] is True
        assert {sa["yourColor"], sb["yourColor"]} == {"black", "white"}
        black, white = (a, b) if sa["yourColor"] == "black" else (b, a)
        black_name = "PyApiA" if black is a else "PyApiB"
        white_name = "PyApiB" if black is a else "PyApiA"

        # Not your turn -> rejected locally without sending.
        early = white.move(5, 5)
        assert early["ok"] is False and early["reason"] == "not_your_turn"

        black.wait_for_turn(timeout=10)
        r1 = black.move(7, 7)
        assert r1["ok"] is True and r1["stone"] == 1 and r1["state"]["board"][7][7] == 1
        assert r1["state"]["moveNumber"] == 1 and r1["state"]["currentPlayer"] == "white"
        assert_state_contract(r1["state"])
        assert [(m["row"], m["col"], m["stone"]) for m in r1["state"]["moves"]] == [(7, 7, 1)]
        assert r1["state"]["moves"][0]["byMe"] is True and r1["state"]["moves"][0]["color"] == "black"
        # Occupied cell -> rejected locally.
        again = black.move(7, 7)
        assert again["ok"] is False and again["reason"] == "not_your_turn"  # black no longer has the turn

        w1 = white.wait_until(
            lambda s: s["board"][7][7] == 1 and s["moveNumber"] == 1 and s["yourTurn"] is True,
            timeout=10,
            description="white sees black move 1 and gets the turn",
        )
        assert w1["currentPlayer"] == "white" and w1["lastMove"] == {"row": 7, "col": 7}
        assert_state_contract(w1)
        assert [(m["row"], m["col"], m["stone"]) for m in w1["moves"]] == [(7, 7, 1)]
        assert w1["moves"][0]["byMe"] is False
        occupied = white.move(7, 7)
        assert occupied["ok"] is False and occupied["reason"] == "occupied"

        w2 = white.move(7, 8)
        assert w2["ok"] is True and w2["stone"] == 2 and w2["state"]["board"][7][8] == 2
        assert_state_contract(w2["state"])
        assert [(m["row"], m["col"], m["stone"]) for m in w2["state"]["moves"]] == [(7, 7, 1), (7, 8, 2)]
        assert [m["byMe"] for m in w2["state"]["moves"]] == [False, True]
        b2 = black.wait_until(
            lambda s: s["board"][7][8] == 2 and s["moveNumber"] == 2 and s["yourTurn"] is True,
            timeout=10,
            description="black sees white move 2 and gets the turn",
        )
        assert b2["currentPlayer"] == "black" and b2["board"] == w2["state"]["board"]
        assert_state_contract(b2)
        assert [(m["row"], m["col"], m["stone"]) for m in b2["moves"]] == [(7, 7, 1), (7, 8, 2)]
        assert [m["byMe"] for m in b2["moves"]] == [True, False]

        # Authoritative server sync (request-game-state -> game-state-sync code OK).
        refreshed = black.state(refresh=True, timeout=12)
        assert_state_contract(refreshed)
        assert refreshed["refresh"]["ok"] is True, refreshed.get("refresh")
        assert refreshed["refresh"]["data"]["code"] == "OK"
        assert refreshed["refresh"]["data"]["moveNumber"] == 2
        assert refreshed["refresh"]["data"]["currentPlayer"] == "black"
        assert refreshed["board"][7][8] == 2 and refreshed["moveNumber"] == 2

        # Resign -> both sides see game-end; white wins.
        resigned = black.resign(timeout=10)
        assert resigned["ok"] is True, resigned
        assert_state_contract(resigned["state"])
        assert resigned["state"]["ended"] is True and resigned["state"]["status"] == "ended"
        assert resigned["state"]["result"]["outcome"] == "lose"
        white_end = white.wait_for_game_end(timeout=10)
        assert_state_contract(white_end)
        assert white_end["result"]["outcome"] == "win"
        assert white_end["result"]["winner"] == white_name and white_end["result"]["loser"] == black_name
        assert white_end["result"]["reason"] == "resign" or white_end["result"]["type"] in ("win", "resign"), white_end["result"]

        # Rematch offer then decline.
        offer = white.rematch(timeout=12)
        assert offer["ok"] is True and offer["status"] == "requested", offer
        req_ev = black.wait_for_event("rematch-requested", timeout=8)
        assert req_ev["data"]["by"] == white_name
        declined = black.rematch(decline=True, timeout=8)
        assert declined["ok"] is True and declined["declined"] is True
        dec_ev = white.wait_for_event("rematch-declined", timeout=8)
        assert dec_ev["event"] == "rematch-declined"
        # still ended, no restart
        assert black.state()["ended"] is True and white.state()["ended"] is True

        # Leave and verify state resets.
        assert black.leave()["state"]["hasRoom"] is False
        assert white.leave()["state"]["hasRoom"] is False
    finally:
        if b is not None:
            b.close()
        a.close()


@public_opt_in
def test_network_public_queue_probe_opt_in(tmp_path):
    """Opt-in live check: enter public matchmaking, send no move, cancel. Writes logs/headless_public*."""
    out_json = tmp_path / "headless_public_summary.json"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "headless_smoke.py"), "--public-probe", "--json-out", str(out_json)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    assert proc.returncode == 0, f"public probe failed\n--- stdout ---\n{proc.stdout}\n--- stderr ---\n{proc.stderr}"
    summary = json.loads(out_json.read_text(encoding="utf-8"))
    assert summary["ok"] is True and summary["errors"] == []
    assert summary["payload"]["isPrivate"] is False
    assert summary["payload"]["roomId"] is None and summary["payload"]["accessToken"] is None
    assert summary["payload"]["spectateEnabled"] is False and summary["payload"]["gameMode"] == "gomoku"
    assert summary["payload"]["assistedMode"] is None

    joined = summary["join"]
    assert joined["ok"] is True
    assert joined["stage"] in ("room-joined", "waiting-for-player", "game-start")
    assert joined["isPublic"] is True
    if joined["stage"] == "game-start":
        assert joined["matched"] is True and joined["queued"] is False
        assert joined["status"] == "in_game" and joined["gameActive"] is True
    else:
        assert joined["queued"] is True and joined["status"] == "waiting" and joined["gameActive"] is False

    # Never played a move; cancelled and left.
    assert summary["moves_sent"] == 0
    assert summary["state_before_cancel"]["moveNumber"] == 0
    assert summary["state_before_cancel"]["moves"] == []
    assert summary["cancel"]["ok"] is True
    assert summary["cancel"]["state_hasRoom"] is False and summary["cancel"]["status"] == "idle"
    assert summary["state_after_cancel"]["hasRoom"] is False
    assert summary["state_after_cancel"]["status"] == "idle"
    assert "connection" in summary["event_names"]


# ------------------------------------------------- deterministic public-queue tests (local mock server)

MOCK_WS_SERVER_JS = r'''
import http from 'node:http'
import { createHash } from 'node:crypto'
import { writeFileSync } from 'node:fs'

const args = {}
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1]
const scenario = args.scenario || 'queued'
const recordFile = args.record
const received = []
const record = (kind, data) => {
  received.push({ kind, data })
  if (recordFile) writeFileSync(recordFile, JSON.stringify(received, null, 2))
}
const GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
const server = http.createServer()
server.on('upgrade', (req, socket) => {
  const key = req.headers['sec-websocket-key']
  const accept = createHash('sha1').update(key + GUID).digest('base64')
  socket.write('HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ' + accept + '\r\n\r\n')
  let buf = Buffer.alloc(0)
  const sendFrame = (opcode, payload) => {
    const len = payload.length
    let header
    if (len < 126) { header = Buffer.from([0x80 | opcode, len]) }
    else if (len < 65536) { header = Buffer.alloc(4); header[0] = 0x80 | opcode; header[1] = 126; header.writeUInt16BE(len, 2) }
    else { header = Buffer.alloc(10); header[0] = 0x80 | opcode; header[1] = 127; header.writeBigUInt64BE(BigInt(len), 2) }
    socket.write(Buffer.concat([header, payload]))
  }
  const sendText = (text) => sendFrame(1, Buffer.from(text, 'utf8'))
  const sendJson = (arr) => sendText('42' + JSON.stringify(arr))
  const socketId = 'MOCKSOCKETID000000001'
  const handleText = (text) => {
    record('recv', text)
    if (text === '2') { sendText('3'); return }
    if (text.startsWith('40')) { sendText('40' + JSON.stringify({ sid: socketId })); return }
    if (!text.startsWith('42')) return
    let parsed
    try { parsed = JSON.parse(text.slice(2)) } catch { return }
    const event = parsed[0]
    const payload = parsed[1]
    if (event === 'join-game') {
      if (scenario === 'queued') {
        sendJson(['room-joined', { roomId: 'MOCKROOM', isPrivate: false, creator: payload.playerName, players: 1 }])
        setTimeout(() => { try { sendJson(['waiting-for-player']) } catch {} }, 40)
      } else {
        sendJson(['spectate-consent-required', { creatorName: 'MockOpponent', roomId: 'MOCKGAME' }])
        sendJson(['series-score', { total: 0, draws: 0, unattributed: 0, players: [{ name: 'MockOpponent', color: 'black', wins: 0 }, { name: payload.playerName, color: 'white', wins: 0 }] }])
        sendJson(['game-start', { roomId: 'MOCKGAME', players: [{ id: 'OPPONENTID000000000001', name: 'MockOpponent', color: 'black' }, { id: socketId, name: payload.playerName, color: 'white' }], currentPlayer: 'black', creatorDeviceType: 'Desktop', waitForCreator: false, resumeToken: 'MOCKRESUME', gameMode: 'gomoku' }])
      }
      return
    }
    if (event === 'leave-room') { record('leave-room', payload); return }
    if (event === 'make-move') { record('make-move', payload); return }
    if (event === 'spectate-consent-response') { record('spectate-consent-response', payload); return }
  }
  socket.on('data', (chunk) => {
    buf = Buffer.concat([buf, chunk])
    while (buf.length >= 2) {
      const opcode = buf[0] & 0x0f
      const masked = (buf[1] & 0x80) !== 0
      let len = buf[1] & 0x7f
      let offset = 2
      if (len === 126) { if (buf.length < 4) return; len = buf.readUInt16BE(2); offset = 4 }
      else if (len === 127) { if (buf.length < 10) return; len = Number(buf.readBigUInt64BE(2)); offset = 10 }
      let maskKey = null
      if (masked) { if (buf.length < offset + 4) return; maskKey = buf.subarray(offset, offset + 4); offset += 4 }
      if (buf.length < offset + len) return
      const payload = Buffer.from(buf.subarray(offset, offset + len))
      buf = buf.subarray(offset + len)
      if (maskKey) for (let i = 0; i < payload.length; i++) payload[i] ^= maskKey[i % 4]
      if (opcode === 1) handleText(payload.toString('utf8'))
      else if (opcode === 8) { try { socket.end() } catch {}; return }
      else if (opcode === 9) sendFrame(10, payload)
    }
  })
  socket.on('error', () => {})
  sendText('0' + JSON.stringify({ sid: 'MOCKSID', upgrades: [], pingInterval: 35000, pingTimeout: 45000, maxPayload: 1000000 }))
})
server.listen(0, '127.0.0.1', () => {
  const port = server.address().port
  record('listening', { port, scenario })
  console.log('PORT=' + port)
})
setTimeout(() => process.exit(0), 30000)
'''


def _start_mock_gomoku(tmp_path, scenario: str):
    """Start a tiny local Engine.IO/Socket.IO-over-WebSocket mock (zero real traffic)."""
    script = tmp_path / "mock_ws_server.mjs"
    script.write_text(MOCK_WS_SERVER_JS, encoding="utf-8")
    record = tmp_path / f"mock_record_{scenario}.json"
    proc = subprocess.Popen(
        ["node", str(script), "--scenario", scenario, "--record", str(record)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
    )
    line = proc.stdout.readline().strip()
    assert line.startswith("PORT="), f"mock server did not start: {line!r} stderr={proc.stderr.read()}"
    port = int(line.split("=", 1)[1])
    return proc, port, record


def _mock_ws_url(port: int) -> str:
    return f"ws://127.0.0.1:{port}/socket.io/?EIO=4&transport=websocket"


def _mock_frames(record_path: Path) -> list:
    return json.loads(record_path.read_text(encoding="utf-8"))


def test_public_queue_mock_room_joined_then_cancel(tmp_path):
    """Queued path: room-joined + waiting-for-player -> queued=True, cancel sends leave-room."""
    proc, port, record_path = _start_mock_gomoku(tmp_path, "queued")
    c = HeadlessClient("MockQueue", ws_url=_mock_ws_url(port), log_path=tmp_path / "headless_mock_queued.log", trace=True)
    try:
        res = c.join_public("MockQueue", timeout=8)
        assert res["ok"] is True and res["stage"] == "room-joined"
        assert res["matched"] is False and res["queued"] is True and res["roomId"] == "MOCKROOM"
        st = res["state"]
        assert_state_contract(st)
        assert st["status"] == "waiting" and st["isPublic"] is True and st["queued"] is True
        assert st["gameActive"] is False and st["gameStarted"] is False and st["yourColor"] is None
        assert st["moves"] == [] and st["moveNumber"] == 0

        # the waiting-for-player event follows room-joined
        ev = c.wait_for_event("waiting-for-player", timeout=5)
        assert ev["event"] == "waiting-for-player"
        assert c.state()["queued"] is True

        rec = _mock_frames(record_path)
        join_frames = [r for r in rec if r["kind"] == "recv" and '"join-game"' in r["data"]]
        assert len(join_frames) == 1
        sent_payload = json.loads(join_frames[0]["data"][2:])[1]
        assert sent_payload == {
            "playerName": "MockQueue", "isPrivate": False, "roomId": None, "accessToken": None,
            "authInfo": AUTH_INFO, "spectateEnabled": False, "gameMode": "gomoku", "assistedMode": None,
        }

        cancel = c.cancel_queue(timeout=5)
        assert cancel["ok"] is True and cancel["roomId"] == "MOCKROOM" and cancel["wasMatched"] is False
        assert cancel["state"]["hasRoom"] is False and cancel["state"]["status"] == "idle"
        time.sleep(0.25)
        rec = _mock_frames(record_path)
        leaves = [r for r in rec if r["kind"] == "leave-room"]
        assert leaves and leaves[-1]["data"] == {"roomId": "MOCKROOM"}
        assert not any(r["kind"] == "make-move" for r in rec)
        assert c.state()["hasRoom"] is False
        # cancelling a private/absent room is rejected locally
        again = c.cancel_queue(timeout=5)
        assert again["ok"] is False and again["reason"] == "no_room"
    finally:
        c.close()
        proc.terminate()
        proc.wait(timeout=5)


def test_public_instant_match_mock_then_cancel_without_moving(tmp_path):
    """Instant-pair path: spectate-consent-required + game-start -> in_game, then cancel sends leave-room, zero moves."""
    proc, port, record_path = _start_mock_gomoku(tmp_path, "matched")
    c = HeadlessClient("MockMatched", ws_url=_mock_ws_url(port), log_path=tmp_path / "headless_mock_matched.log", trace=True)
    try:
        res = c.join_public("MockMatched", timeout=8)
        assert res["ok"] is True and res["stage"] == "game-start"
        assert res["matched"] is True and res["queued"] is False and res["roomId"] == "MOCKGAME"
        st = res["state"]
        assert_state_contract(st)
        assert st["status"] == "in_game" and st["gameActive"] is True and st["isPublic"] is True
        assert st["yourColor"] == "white" and st["playerColor"] == "white" and st["opponentName"] == "MockOpponent"
        assert st["currentPlayer"] == "black" and st["yourTurn"] is False
        assert st["moves"] == [] and st["moveNumber"] == 0 and st["ended"] is False
        assert c.wait_for_event("game-start", timeout=5)["data"]["roomId"] == "MOCKGAME"

        time.sleep(0.25)
        rec = _mock_frames(record_path)
        consents = [r for r in rec if r["kind"] == "spectate-consent-response"]
        assert consents and consents[-1]["data"] == {"roomId": "MOCKGAME", "agreed": False}
        assert not any(r["kind"] == "make-move" for r in rec)

        # Calling move() here would be an active game move; the probe never calls it.
        cancel = c.cancel_queue(timeout=5)
        assert cancel["ok"] is True and cancel["roomId"] == "MOCKGAME" and cancel["wasMatched"] is True
        assert cancel["state"]["hasRoom"] is False and cancel["state"]["status"] == "idle"
        time.sleep(0.25)
        rec = _mock_frames(record_path)
        leaves = [r for r in rec if r["kind"] == "leave-room"]
        assert leaves and leaves[-1]["data"] == {"roomId": "MOCKGAME"}
        assert not any(r["kind"] == "make-move" for r in rec)
        after = c.state()
        assert after["hasRoom"] is False and after["status"] == "idle" and after["moves"] == []
    finally:
        c.close()
        proc.terminate()
        proc.wait(timeout=5)
