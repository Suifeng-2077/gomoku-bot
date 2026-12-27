"""Playwright adapter for the gomoku.com online-battle page (gomoku, 15x15).

Public API (adapter-agnostic; consumed by ``gomoku_bot.controller.BotController``):

    site = GomokuSite(headless=False, user_data_dir=..., url=..., executable_path=...)
    site.start()                 # launch browser + install hooks
    site.open()                  # navigate to the online-battle page and wait until usable
    site.join_as_guest(name)     # guest name + "加入游戏" (PUBLIC matchmaking when private toggle is off)
    site.create_private_room(name)  -> dict | None   # private toggle + join -> invite info
    site.join_private_room(invite_url, name) -> bool  # open invite URL, confirm, join
    snap = site.snapshot()       # see below
    site.click_cell(row, col)    -> bool
    site.wait_for_update(timeout=30) / wait_for_my_turn(timeout=30) / wait_for_game_start(timeout=30)
    site.close()

``snapshot()`` returns a JSON-serialisable dict with at least:

    in_game     bool              a game is active on the page (started, not ended/reset)
    my_color    'black'|'white'|None
    my_turn     bool              in_game AND connected AND server turn == my_color AND page is ready
    board       15x15 list of int 0 empty / 1 black / 2 white
    moves       list of (row, col, stone) in play order when captured live; if the hook
                attached mid-game or missed events the order is unknown -> row-major
                reconstruction from the DOM and ``inferred`` is True
    status      str               lobby|invited|waiting|playing|reconnecting|ended|challenge|room_error|loading
    last_move   dict|None         {row,col,stone,player_id,is_me,time,inferred}
  plus: inferred, color_source, turn, connected, socket_id, room_id, provisional, seq,
        anomalies, hook_attached, board_mismatch, room_url, url, title, ui, end_info.

Why two launch lanes?
---------------------
``launch_persistent_context`` (lane ``playwright``) is blocked by Cloudflare
Turnstile on this machine: the document comes back HTTP 403 with the checkbox
page "请稍候… / 正在进行安全验证" and never reaches the real site.  A *normal*
Chrome process started with ``--remote-debugging-port`` and a dedicated
``--user-data-dir`` passes the challenge automatically and then Playwright
attaches with ``connect_over_cdp``.  That is the default lane (``mode='auto'``).
If Cloudflare still shows the checkbox (e.g. after an IP change), the visible
Chrome window can be solved by a human once; the clearance lives in the
persistent profile and is reused on later launches.  You can also start Chrome
yourself with ``--remote-debugging-port=9222 --user-data-dir=...``, pass
``cdp_url='http://127.0.0.1:9222'`` (or ``debug_port=9222``) and the adapter will
attach without launching or closing your browser.

Selectors (verified on the live zh-cn page, 2026-12-27):
    #player-name                       guest name input (placeholder 您的名字, maxlength 20)
    #join-game                         "加入游戏" button (inside #player-setup)
    #private-room-checkbox             hidden checkbox inside .private-room-toggle; JS click toggles it
    #room-url                          invite URL, set when the private room is created
    #online-player-board .board-intersection[data-row="r"][data-col="c"]
    #online-player-board .board-intersection .stone.black-stone / .white-stone
    #online-player-board.player-black / .player-white   our color (set by updateStoneDisplay)
    #online-player-turn                localized "Your Turn"/"Opponent Turn"
    #online-game-container             visible only during a game (stays visible under end overlay)
    .game-start-overlay                countdown (visible ~3 s at game start; blocks clicks)
    .game-end-overlay                  result overlay (inside #online-game-container)
    #wait-for-creator-overlay          mobile-creator reconnect wait overlay
    #join-private-room / #room-creator / #joining-room-id  invite confirmation prompt

Socket hook (``window.__gb``): an init script polls for ``window.socket`` and attaches
listeners for connect/disconnect/room-joined/room-info/waiting-for-player/game-start/
creator-reconnected/game-restart/move-made/turn-change/game-state-sync/move-rejected/
game-end/game-reset/room-error/... .  Every event is recorded (ring buffer 600) and a
derived state is kept in ``window.__gb.state``.  ``add_init_script`` runs before the
page scripts, where ``window.socket`` does not exist yet, hence the polling attach.
"""

from __future__ import annotations

import json
import logging
import os
import random
import re
import socket as _socket
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, urlparse

from .board import BLACK, BOARD_SIZE, EMPTY, WHITE, new_board

log = logging.getLogger("gomoku_bot.site")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://www.gomoku.com/zh-cn/online-battle/"
DEFAULT_PROFILE = PROJECT_ROOT / "profiles" / "site"
CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

_CHALLENGE_RE = re.compile(r"just a moment|请稍候|請稍候|正在进行安全验证|正在验证|attention required", re.I)

# ---------------------------------------------------------------------------
# Browser-side hook.  Must be self-contained (runs via add_init_script).
# ---------------------------------------------------------------------------
HOOK_JS = r"""
(function () {
  'use strict';
  if (window.__gb && window.__gb.version === 1 && window.__gb.installed) return;
  var VERSION = 1;
  var EVENTS = ['connect', 'disconnect', 'connect_error', 'room-joined', 'room-info',
    'waiting-for-player', 'game-start', 'creator-reconnected', 'game-restart', 'move-made',
    'turn-change', 'game-state-sync', 'move-rejected', 'game-end', 'game-reset', 'room-error',
    'name-validation-error', 'player-disconnected', 'player-reconnected', 'rematch-pending',
    'rematch-requested'];
  var gb = {
    version: VERSION, installed: true, installedAt: Date.now(), attached: false, attachedAt: 0,
    attachError: null, socketId: null, connected: false, transport: null,
    seq: 0, events: [], seenEvents: {}, anomalies: 0,
    state: {
      lifecycle: 'idle', roomId: null, myColor: null, colorSource: null, turn: null,
      moves: [], inferred: false, lastMove: null, moveCount: 0, serverBoard: null,
      startInfo: null, endInfo: null, roomJoined: null, roomInfo: null, lastRejected: null,
      syncCode: null, roomLost: false, lastRoomError: null, lastNameError: null,
      waitingForCreator: false, lastEventAt: 0, lastEventType: null, startedAt: 0, endedAt: 0
    }
  };
  window.__gb = gb;

  function clone(v, depth, maxArr) {
    depth = depth || 0; maxArr = maxArr || 400;
    if (v === null || v === undefined) return null;
    var t = typeof v;
    if (t === 'string') return v.length > 4000 ? v.slice(0, 4000) : v;
    if (t === 'number' || t === 'boolean') return v;
    if (t !== 'object') return String(v);
    if (depth > 6) return '[depth]';
    if (Array.isArray(v)) {
      var out = []; var n = Math.min(v.length, maxArr);
      for (var i = 0; i < n; i++) out.push(clone(v[i], depth + 1, maxArr));
      if (v.length > n) out.push('...' + (v.length - n) + ' more');
      return out;
    }
    var o = {}; var keys = Object.keys(v); var m = Math.min(keys.length, 80);
    for (var k = 0; k < m; k++) {
      var key = keys[k]; var val;
      try { val = v[key]; } catch (e) { continue; }
      if (typeof val === 'function') continue;
      o[key] = clone(val, depth + 1, maxArr);
    }
    return o;
  }
  function normColor(v) {
    if (v === 1 || v === '1') return 'black';
    if (v === 2 || v === '2') return 'white';
    if (typeof v === 'string') {
      var s = v.trim().toLowerCase();
      if (s === 'black' || s === 'b') return 'black';
      if (s === 'white' || s === 'w') return 'white';
    }
    return null;
  }
  function opp(c) { return c === 'black' ? 'white' : (c === 'white' ? 'black' : null); }
  function stoneOfColor(c) { return c === 'black' ? 1 : (c === 'white' ? 2 : 0); }
  function colorOfStone(s) { return s === 1 ? 'black' : (s === 2 ? 'white' : null); }
  function isInt(n) { return typeof n === 'number' && isFinite(n) && Math.floor(n) === n; }
  function validCell(o) { return !!o && isInt(Number(o.row)) && isInt(Number(o.col)) && Number(o.row) >= 0 && Number(o.row) < 15 && Number(o.col) >= 0 && Number(o.col) < 15; }
  function validBoard(b) {
    if (!Array.isArray(b) || b.length !== 15) return false;
    for (var r = 0; r < 15; r++) { if (!Array.isArray(b[r]) || b[r].length !== 15) return false; }
    return true;
  }
  function boardMatchesMoves(board) {
    if (!validBoard(board)) return false;
    var tmp = []; for (var r = 0; r < 15; r++) { tmp.push([0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]); }
    var ms = gb.state.moves;
    for (var i = 0; i < ms.length; i++) {
      var m = ms[i]; var rr = Number(m.row), cc = Number(m.col), st = Number(m.stone);
      if (!(rr >= 0 && rr < 15 && cc >= 0 && cc < 15)) return false;
      if (st !== 1 && st !== 2) return false;
      if (tmp[rr][cc] !== 0) return false;
      tmp[rr][cc] = st;
    }
    for (var r2 = 0; r2 < 15; r2++) for (var c2 = 0; c2 < 15; c2++) {
      var v = Number(board[r2][c2]) || 0;
      if (v !== tmp[r2][c2]) return false;
    }
    return true;
  }
  function rebuildFromBoard(board) {
    var st = gb.state; var moves = [];
    if (validBoard(board)) {
      for (var r = 0; r < 15; r++) for (var c = 0; c < 15; c++) {
        var v = Number(board[r][c]) || 0;
        if (v === 1 || v === 2) moves.push({row: r, col: c, stone: v, playerId: null, isMe: null, time: 0, inferred: true});
      }
    }
    st.moves = moves; st.inferred = moves.length > 0; st.moveCount = moves.length;
    return moves.length;
  }
  function colorFromPlayers(players, sockId) {
    if (!Array.isArray(players) || !sockId) return null;
    for (var i = 0; i < players.length; i++) {
      var p = players[i]; if (!p || typeof p !== 'object') continue;
      if (p.id === sockId || p.socketId === sockId || p.playerId === sockId) {
        var c = normColor(p.color); if (c) return c;
      }
    }
    return null;
  }
  function record(type, data, s) {
    gb.seq++;
    var st = gb.state; st.lastEventAt = Date.now(); st.lastEventType = type;
    if (gb.events.length >= 600) gb.events.splice(0, gb.events.length - 599);
    gb.events.push({seq: gb.seq, type: type, t: Date.now(), data: clone(data, 0, 300)});
  }
  function resetBoardState() {
    var st = gb.state;
    st.moves = []; st.inferred = false; st.serverBoard = null; st.lastMove = null; st.moveCount = 0;
  }
  function onGameStart(data, sockId) {
    var st = gb.state; data = (data && typeof data === 'object') ? data : {};
    st.roomId = data.roomId || st.roomId || null;
    var c = normColor(data.playerColor) || normColor(data.myColor) || colorFromPlayers(data.players, sockId);
    if (c) { st.myColor = c; st.colorSource = 'game-start'; } else { st.myColor = null; st.colorSource = null; }
    var t = normColor(data.currentPlayer) || normColor(data.turn);
    st.turn = t || null;
    resetBoardState();
    st.endInfo = null; st.roomLost = false; st.lastRejected = null;
    st.startInfo = clone(data, 0, 80); st.startedAt = Date.now(); st.endedAt = 0;
    if (data.waitForCreator === true) { st.waitingForCreator = true; st.lifecycle = 'waiting'; }
    else { st.waitingForCreator = false; st.lifecycle = 'playing'; }
    if (validBoard(data.board)) {
      st.serverBoard = clone(data.board, 0, 20);
      rebuildFromBoard(data.board);
    }
    if (validCell(data.lastMove)) {
      var ss = Number(data.lastMove.stone || data.lastMove.stoneType) || 0;
      if (ss !== 1 && ss !== 2) ss = st.moves.length ? st.moves[st.moves.length - 1].stone : 0;
      st.lastMove = {row: Number(data.lastMove.row), col: Number(data.lastMove.col), stone: ss, inferred: st.inferred};
    } else if (st.moves.length) {
      var lm = st.moves[st.moves.length - 1];
      st.lastMove = {row: lm.row, col: lm.col, stone: lm.stone, inferred: st.inferred};
    }
    if (typeof data.moveCount === 'number') st.moveCount = data.moveCount;
  }
  function onGameRestart(data, sockId) {
    var st = gb.state; data = (data && typeof data === 'object') ? data : {};
    st.roomId = data.roomId || st.roomId || null;
    var c = normColor(data.playerColor) || normColor(data.myColor) || colorFromPlayers(data.players, sockId);
    if (c) { st.myColor = c; st.colorSource = 'game-restart'; } else { st.myColor = null; st.colorSource = null; }
    st.turn = normColor(data.currentPlayer) || normColor(data.turn) || null;
    resetBoardState();
    st.endInfo = null; st.roomLost = false; st.lastRejected = null; st.waitingForCreator = false;
    st.startInfo = clone(data, 0, 80); st.startedAt = Date.now(); st.endedAt = 0; st.lifecycle = 'playing';
    if (validBoard(data.board)) { st.serverBoard = clone(data.board, 0, 20); rebuildFromBoard(data.board); }
  }
  function onCreatorReconnected(data, sockId) {
    var st = gb.state; data = (data && typeof data === 'object') ? data : {};
    var old = st.startInfo || {};
    var players = Array.isArray(data.players) ? data.players : (Array.isArray(old.players) ? old.players : []);
    var c = normColor(data.playerColor) || normColor(data.myColor) || colorFromPlayers(players, sockId);
    if (c) { st.myColor = c; st.colorSource = 'creator-reconnected'; }
    var t = normColor(data.currentPlayer) || normColor(old.currentPlayer);
    if (t) st.turn = t;
    resetBoardState();
    st.waitingForCreator = false; st.lifecycle = 'playing'; st.startedAt = Date.now(); st.endedAt = 0;
    st.startInfo = clone(data && Object.keys(data).length ? data : old, 0, 80);
    if (validBoard(data.board)) { st.serverBoard = clone(data.board, 0, 20); rebuildFromBoard(data.board); }
  }
  function onMoveMade(data, sockId) {
    var st = gb.state;
    if (!data || typeof data !== 'object') { gb.anomalies++; return; }
    var row = Number(data.row), col = Number(data.col);
    var stone = Number(data.stoneType != null ? data.stoneType : data.stone);
    if (!isInt(row) || !isInt(col) || row < 0 || row > 14 || col < 0 || col > 14 || (stone !== 1 && stone !== 2)) { gb.anomalies++; return; }
    var isMe = !!(data.playerId !== undefined && data.playerId !== null && sockId && data.playerId === sockId);
    var sc = colorOfStone(stone);
    if (st.lifecycle === 'idle' || st.lifecycle === 'ended' || st.lifecycle === 'room_error' || st.lifecycle === 'waiting') {
      // A confirmed move is the strongest evidence that a game is running (e.g. hook mounted late).
      st.lifecycle = 'playing'; st.endedAt = 0;
    }
    if (st.waitingForCreator) st.waitingForCreator = false;
    var exists = false;
    for (var i = 0; i < st.moves.length; i++) { if (st.moves[i].row === row && st.moves[i].col === col) { exists = true; break; } }
    var pid = data.playerId != null ? String(data.playerId) : null;
    if (!exists) {
      var m = {row: row, col: col, stone: stone, playerId: pid, isMe: isMe, time: Date.now()};
      st.moves.push(m);
      st.moveCount = st.moves.length;
      st.lastMove = {row: row, col: col, stone: stone, playerId: pid, isMe: isMe, time: m.time};
    } else {
      gb.anomalies++;
    }
    st.turn = opp(sc);
    if (!st.myColor) { st.myColor = isMe ? sc : opp(sc); st.colorSource = 'move-made'; }
  }
  function applyAuth(data, source) {
    if (!data || typeof data !== 'object') return;
    var st = gb.state;
    if (data.code !== undefined && data.code !== null) st.syncCode = String(data.code);
    if (data.currentPlayer !== undefined) { var t = normColor(data.currentPlayer); if (t) st.turn = t; }
    if (typeof data.gameActive === 'boolean') {
      if (data.gameActive) {
        if ((st.lifecycle === 'idle' || st.lifecycle === 'ended' || st.lifecycle === 'waiting') && !st.waitingForCreator) {
          st.lifecycle = 'playing'; st.endedAt = 0;
        }
      } else if (st.lifecycle === 'playing') {
        st.lifecycle = 'ended'; st.endedAt = Date.now(); st.turn = null;
      }
    }
    if (validBoard(data.board)) {
      st.serverBoard = clone(data.board, 0, 20);
      if (!boardMatchesMoves(data.board)) rebuildFromBoard(data.board);
      if (typeof data.moveNumber === 'number') st.moveCount = data.moveNumber;
    }
    if (validCell(data.lastMove)) {
      var ss = Number(data.lastMove.stone || data.lastMove.stoneType) || 0;
      var rr = Number(data.lastMove.row), cc = Number(data.lastMove.col);
      if ((ss !== 1 && ss !== 2) && validBoard(data.board)) ss = Number(data.board[rr][cc]) || 0;
      if (ss === 1 || ss === 2) st.lastMove = {row: rr, col: cc, stone: ss, inferred: st.inferred};
    }
  }
  function handle(type, data, s) {
    var st = gb.state;
    var sockId = (s && s.id) ? s.id : gb.socketId;
    record(type, data, s);
    switch (type) {
      case 'connect':
        gb.connected = true; if (sockId) gb.socketId = sockId;
        break;
      case 'disconnect':
        gb.connected = false;
        break;
      case 'connect_error':
        gb.connected = false;
        break;
      case 'room-joined':
        if (data && typeof data === 'object') {
          st.roomJoined = clone(data, 0, 80);
          if (data.roomId) st.roomId = data.roomId;
          if (st.lifecycle !== 'playing') st.lifecycle = 'waiting';
          st.roomLost = false;
        }
        break;
      case 'room-info':
        if (data && typeof data === 'object') {
          st.roomInfo = clone(data, 0, 80);
          if (data.roomId) st.roomId = data.roomId;
        }
        break;
      case 'waiting-for-player':
        if (st.lifecycle !== 'playing') st.lifecycle = 'waiting';
        break;
      case 'game-start':
        onGameStart(data, sockId);
        break;
      case 'creator-reconnected':
        onCreatorReconnected(data, sockId);
        break;
      case 'game-restart':
        onGameRestart(data, sockId);
        break;
      case 'move-made':
        onMoveMade(data, sockId);
        break;
      case 'turn-change':
        var cc = normColor(typeof data === 'string' ? data : (data && (data.currentPlayer || data.player || data.turn || data.color)));
        if (cc) st.turn = cc;
        break;
      case 'game-state-sync':
        applyAuth(data, 'sync');
        break;
      case 'move-rejected':
        if (data && typeof data === 'object') {
          st.lastRejected = clone(data, 0, 80);
          var code = data.code || 'UNKNOWN';
          if (code === 'NOT_IN_ROOM' || code === 'ROOM_GONE') st.roomLost = true;
          applyAuth(data, 'rejected');
          if (code === 'GAME_OVER') { st.lifecycle = 'ended'; st.endedAt = Date.now(); st.turn = null; }
        }
        break;
      case 'game-end':
        st.lifecycle = 'ended'; st.endedAt = Date.now(); st.endInfo = clone(data, 0, 80);
        st.turn = null; st.waitingForCreator = false;
        break;
      case 'game-reset':
        st.lifecycle = 'waiting'; st.myColor = null; st.colorSource = null; st.turn = null;
        resetBoardState(); st.endInfo = null; st.startInfo = null; st.waitingForCreator = false; st.roomLost = false;
        break;
      case 'room-error':
        st.lastRoomError = clone(data, 0, 80);
        if (st.lifecycle !== 'playing') st.lifecycle = 'room_error';
        break;
      case 'name-validation-error':
        st.lastNameError = clone(data, 0, 80);
        break;
      default:
        break;
    }
  }
  function attach(s) {
    if (!s || s.__gbHooked) return;
    try {
      for (var i = 0; i < EVENTS.length; i++) {
        (function (ev) { s.on(ev, function (payload) { try { handle(ev, payload, s); } catch (e) { gb.attachError = String(e); } }); })(EVENTS[i]);
      }
      if (typeof s.onAny === 'function') {
        s.onAny(function (ev) { gb.seenEvents[ev] = (gb.seenEvents[ev] || 0) + 1; });
      }
      s.__gbHooked = true; gb.attached = true; gb.attachedAt = Date.now();
      gb.socketId = s.id || null; gb.connected = !!s.connected;
      try { gb.transport = (s.io && s.io.engine && s.io.engine.transport && s.io.engine.transport.name) || null; } catch (e) {}
      record('hook-attached', {socketId: gb.socketId, connected: gb.connected}, s);
    } catch (e) { gb.attachError = String(e); }
  }
  var sock = null;
  gb.timer = setInterval(function () {
    var s = window.socket;
    if (!s) return;
    if (s !== sock || !s.__gbHooked) { sock = s; attach(s); }
    try {
      if (s.id && s.id !== gb.socketId) gb.socketId = s.id;
      gb.connected = !!s.connected;
      gb.transport = (s.io && s.io.engine && s.io.engine.transport && s.io.engine.transport.name) || null;
    } catch (e) {}
  }, 100);
})();
"""

# ---------------------------------------------------------------------------
# Snapshot extraction: DOM + compact derived state (no event log, cheap enough
# to call every ~100 ms from the controller loop).
# ---------------------------------------------------------------------------
SNAP_JS = r"""
() => {
  const $ = (id) => document.getElementById(id);
  const vis = (el) => {
    if (!el) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    // The desktop (>=1024px) grid layout injects `display: contents` on some
    // wrappers (e.g. #online-game-container); such elements have no own box,
    // so fall back to checking whether any child renders.
    if (cs.display === 'contents') {
      if (el.classList.contains('hidden')) return false;
      return Array.from(el.children).some((ch) => {
        const ccs = getComputedStyle(ch);
        if (ccs.display === 'none' || ccs.visibility === 'hidden') return false;
        const cr = ch.getBoundingClientRect();
        return cr.width > 0 && cr.height > 0;
      });
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const boardEl = document.querySelector('#online-player-board');
  const board = []; for (let r = 0; r < 15; r++) board.push([0,0,0,0,0,0,0,0,0,0,0,0,0,0,0]);
  let provisional = 0, preview = 0, stoneCount = 0, intersections = 0, lastMoveDom = null;
  if (boardEl) {
    const cells = boardEl.querySelectorAll('.board-intersection');
    intersections = cells.length;
    cells.forEach((cell) => {
      const r = parseInt(cell.dataset.row, 10), c = parseInt(cell.dataset.col, 10);
      if (!(r >= 0 && r < 15 && c >= 0 && c < 15)) return;
      const stones = cell.querySelectorAll('.stone');
      for (const st of stones) {
        if (st.classList.contains('preview-stone')) { preview++; continue; }
        if (st.classList.contains('provisional-stone')) { provisional++; continue; }
        if (st.classList.contains('black-stone')) { board[r][c] = 1; stoneCount++; }
        else if (st.classList.contains('white-stone')) { board[r][c] = 2; stoneCount++; }
      }
      const marker = cell.querySelector('.latest-move-marker');
      if (marker && board[r][c] !== 0) {
        const ps = marker.closest('.provisional-stone, .preview-stone');
        if (!ps) lastMoveDom = {row: r, col: c, stone: board[r][c]};
      }
    });
  }
  let domColor = null;
  if (boardEl) {
    if (boardEl.classList.contains('player-black')) domColor = 'black';
    else if (boardEl.classList.contains('player-white')) domColor = 'white';
  }
  if (!domColor) {
    const ps = $('player-stone');
    if (ps) {
      if (ps.classList.contains('black-stone')) domColor = 'black';
      else if (ps.classList.contains('white-stone')) domColor = 'white';
    }
  }
  let yourTurnText = 'Your Turn', opponentTurnText = 'Opponent Turn';
  try {
    if (window.i18n && typeof window.i18n.t === 'function') {
      yourTurnText = window.i18n.t('Your Turn') || yourTurnText;
      opponentTurnText = window.i18n.t('Opponent Turn') || opponentTurnText;
    }
  } catch (e) {}
  const turnEl = $('online-player-turn');
  const turnText = turnEl ? (turnEl.innerText || turnEl.textContent || '').trim() : '';
  const nameEl = $('player-name'), joinEl = $('join-game'), privEl = $('private-room-checkbox');
  const gameContainer = $('online-game-container');
  const endOverlay = document.querySelector('.game-end-overlay');
  const startOverlay = document.querySelector('.game-start-overlay');
  const waitCreator = $('wait-for-creator-overlay') || document.querySelector('.wait-creator-overlay');
  const roomErrorEl = document.querySelector('.room-error-container');
  const title = document.title || '';
  const bodySnippet = (document.body ? document.body.innerText : '').slice(0, 400);
  const dom = {
    href: location.href, origin: location.origin, path: location.pathname, title: title, readyState: document.readyState,
    hasBoard: !!boardEl, intersections: intersections, stoneCount: stoneCount, provisional: provisional, preview: preview,
    boardClass: boardEl ? boardEl.className : '', domColor: domColor, lastMoveDom: lastMoveDom, board: board,
    turnText: turnText, yourTurnText: yourTurnText, opponentTurnText: opponentTurnText,
    roomUrlValue: ($('room-url') && $('room-url').value) || '',
    roomIdText: ($('room-id') && $('room-id').innerText) || '',
    resultText: ($('online-result-message') && $('online-result-message').innerText) || '',
    visible: {
      playerSetup: vis($('player-setup')), waitingMessage: vis($('waiting-message')),
      battleDashboard: vis($('battle-dashboard')), gameContainer: vis(gameContainer),
      startOverlay: vis(startOverlay), endOverlay: vis(endOverlay), waitCreatorOverlay: vis(waitCreator),
      privateRoomUrl: vis($('private-room-url')), joinPrivateRoom: vis($('join-private-room')),
      roomError: vis(roomErrorEl), playerForm: vis(document.querySelector('.player-form')),
      roomOptions: vis(document.querySelector('.room-options-row'))
    },
    nameInput: nameEl ? {value: nameEl.value || '', placeholder: nameEl.getAttribute('placeholder'), disabled: !!nameEl.disabled, visible: vis(nameEl), maxlength: nameEl.getAttribute('maxlength')} : null,
    joinBtn: joinEl ? {text: (joinEl.innerText || '').trim(), disabled: !!joinEl.disabled, visible: vis(joinEl)} : null,
    privateCheckbox: privEl ? {checked: !!privEl.checked, disabled: !!privEl.disabled, visible: vis(privEl)} : null,
    socket: window.socket ? {exists: true, connected: !!window.socket.connected, id: window.socket.id || null} : {exists: false},
    challenge: /just a moment|请稍候|請稍候|正在进行安全验证|正在验证|attention required/i.test(title + ' ' + bodySnippet)
  };
  let gb = null;
  try {
    if (window.__gb) {
      const g = window.__gb;
      gb = {
        version: g.version, installed: !!g.installed, attached: !!g.attached, attachedAt: g.attachedAt || 0,
        attachError: g.attachError || null, socketId: g.socketId || null, connected: !!g.connected,
        transport: g.transport || null, seq: g.seq || 0, anomalies: g.anomalies || 0,
        seenEvents: g.seenEvents || {}, state: JSON.parse(JSON.stringify(g.state || {}))
      };
    }
  } catch (e) { gb = {error: String(e)}; }
  return {now: Date.now(), href: dom.href, title: title, readyState: dom.readyState, dom: dom, gb: gb};
}
"""

DEBUG_JS = r"""
() => {
  if (!window.__gb) return null;
  try { return JSON.parse(JSON.stringify(window.__gb)); } catch (e) { return {error: String(e)}; }
}
"""

EVENT_AFTER_JS = r"""
(args) => {
  const g = window.__gb;
  if (!g || !Array.isArray(g.events)) return false;
  for (let i = 0; i < g.events.length; i++) {
    const e = g.events[i];
    if (e.seq > args.seq && args.types.indexOf(e.type) >= 0) return true;
  }
  return false;
}
"""

EVENT_DATA_AFTER_JS = r"""
(args) => {
  const g = window.__gb;
  if (!g || !Array.isArray(g.events)) return [];
  return g.events.filter(e => e.seq > args.seq && args.types.indexOf(e.type) >= 0).map(e => ({seq: e.seq, type: e.type, data: e.data}));
}
"""

# Clicks the page's own "Play Again / Accept rematch" button.  Kept outside the
# class so :meth:`GomokuSite.rematch` stays a thin, mockable polling wrapper.
REMATCH_CLICK_JS = r"""
() => {
  const btn = document.querySelector('#online-play-again');
  if (!btn) return {ok: false, reason: 'missing'};
  const cs = getComputedStyle(btn);
  const rect = btn.getBoundingClientRect();
  if (btn.hidden || cs.display === 'none' || cs.visibility === 'hidden'
      || parseFloat(cs.opacity) === 0 || rect.width <= 0 || rect.height <= 0) {
    return {ok: false, reason: 'hidden'};
  }
  if (btn.disabled || btn.getAttribute('aria-disabled') === 'true' || btn.classList.contains('disabled')) {
    return {ok: false, reason: 'disabled', text: (btn.innerText || btn.textContent || '').trim()};
  }
  const text = (btn.innerText || btn.textContent || '').trim();
  btn.click();
  return {ok: true, text: text};
}
"""


# ---------------------------------------------------------------------------
# Pure helpers (no browser) -- unit-testable
# ---------------------------------------------------------------------------
def _norm_color(value: Any) -> Optional[str]:
    if isinstance(value, bool) or value is None:
        return None
    if value in (1, "1"):
        return "black"
    if value in (2, "2"):
        return "white"
    if isinstance(value, str):
        s = value.strip().lower()
        if s in ("black", "b"):
            return "black"
        if s in ("white", "w"):
            return "white"
    return None


def _other(color: Optional[str]) -> Optional[str]:
    if color == "black":
        return "white"
    if color == "white":
        return "black"
    return None


def _stone_of(color: Optional[str]) -> int:
    return BLACK if color == "black" else (WHITE if color == "white" else EMPTY)


def _valid_board(board: Any) -> bool:
    return (
        isinstance(board, list) and len(board) == BOARD_SIZE
        and all(isinstance(row, list) and len(row) == BOARD_SIZE for row in board)
    )


def _moves_from_board(board: Sequence[Sequence[int]]) -> List[Tuple[int, int, int]]:
    out: List[Tuple[int, int, int]] = []
    for r in range(BOARD_SIZE):
        for c in range(BOARD_SIZE):
            v = int(board[r][c] or 0)
            if v in (BLACK, WHITE):
                out.append((r, c, v))
    return out


def _board_from_moves(moves: Iterable[Tuple[int, int, int]]) -> List[List[int]]:
    board = new_board()
    for r, c, s in moves:
        if 0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE and s in (BLACK, WHITE):
            board[r][c] = s
    return board


def _parse_invite_url(url: str) -> Dict[str, Any]:
    p = urlparse(url)
    q = parse_qs(p.query)
    room = (q.get("room") or [None])[0]
    token = (q.get("token") or [None])[0]
    origin = f"{p.scheme}://{p.netloc}" if p.scheme and p.netloc else ""
    return {
        "invite_url": url, "url": url, "room_id": room, "access_token": token,
        "origin": origin, "path": p.path, "has_room": bool(room), "has_token": bool(token),
    }


def derive_snapshot(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Combine ``window.__gb`` derived state with the live DOM into the public snapshot.

    Pure function: ``raw`` is what :data:`SNAP_JS` returns.  Kept separate so the
    colour / turn / inferred-move rules can be tested without a browser.
    """
    raw = raw or {}
    dom = raw.get("dom") or {}
    gb = raw.get("gb") or None
    gb_ok = bool(gb and gb.get("installed") and "state" in gb)
    st: Dict[str, Any] = (gb.get("state") if gb_ok else {}) or {}
    visible = dom.get("visible") or {}
    title = raw.get("title") or dom.get("title") or ""
    href = raw.get("href") or dom.get("href") or ""
    now_ms = raw.get("now") or int(time.time() * 1000)

    challenge = bool(dom.get("challenge")) or bool(_CHALLENGE_RE.search(title))
    has_board = bool(dom.get("hasBoard"))
    hook_attached = bool(gb_ok and gb.get("attached"))
    lifecycle = (st.get("lifecycle") or "idle") if gb_ok else "idle"

    # ---- lifecycle: events first, DOM cross-check / DOM-only fallback -----
    game_visible = bool(visible.get("gameContainer"))
    end_visible = bool(visible.get("endOverlay"))
    start_overlay = bool(visible.get("startOverlay"))
    wait_creator = bool(visible.get("waitCreatorOverlay"))
    waiting_msg = bool(visible.get("waitingMessage"))

    if challenge and not has_board:
        lifecycle = "challenge"
    elif not has_board:
        lifecycle = "loading" if not challenge else "challenge"
    else:
        if not hook_attached:
            # Hook missing (e.g. attached to a page that was already in a game):
            # infer everything we can from what the page shows.
            if game_visible:
                if end_visible:
                    lifecycle = "ended"
                elif wait_creator:
                    lifecycle = "waiting"
                else:
                    lifecycle = "playing"
            elif waiting_msg or visible.get("joinPrivateRoom") or visible.get("privateRoomUrl"):
                lifecycle = "waiting"
            elif visible.get("roomError"):
                lifecycle = "room_error"
            else:
                lifecycle = "idle"
        else:
            if lifecycle in ("idle", "room_error", "loading") and game_visible and not end_visible and not wait_creator:
                lifecycle = "playing"
            elif lifecycle in ("waiting", "ended") and game_visible and not end_visible and not wait_creator and not waiting_msg:
                lifecycle = "playing"
            elif lifecycle == "playing" and end_visible:
                lifecycle = "ended"
            elif lifecycle == "playing" and wait_creator:
                lifecycle = "waiting"

    in_game = lifecycle == "playing"

    socket_info = dom.get("socket") or {}
    connected = bool(gb.get("connected")) if (gb_ok and hook_attached) else bool(socket_info.get("connected"))
    socket_id = (gb.get("socketId") if gb_ok else None) or socket_info.get("id")

    # ---- moves / board -----------------------------------------------------
    raw_moves = st.get("moves") if gb_ok else []
    moves: List[Tuple[int, int, int]] = []
    seen = set()
    anomalies = int(gb.get("anomalies") or 0) if gb_ok else 0
    for m in raw_moves or []:
        if not isinstance(m, dict):
            continue
        try:
            r, c, s = int(m.get("row")), int(m.get("col")), int(m.get("stone"))
        except (TypeError, ValueError):
            anomalies += 1
            continue
        if not (0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE) or s not in (BLACK, WHITE) or (r, c) in seen:
            anomalies += 1
            continue
        seen.add((r, c))
        moves.append((r, c, s))
    inferred = bool(st.get("inferred")) and bool(moves)
    board = _board_from_moves(moves)
    dom_board = dom.get("board") if _valid_board(dom.get("board")) else new_board()
    dom_count = int(dom.get("stoneCount") or 0)
    board_mismatch = False
    if not moves and dom_count > 0:
        # Mid-game attach / missed events: DOM fallback, order unknown.
        board = [list(row) for row in dom_board]
        moves = _moves_from_board(dom_board)
        inferred = True
    elif moves and dom_count > 0 and dom_board != board:
        board_mismatch = True
        if dom_count >= len(moves):
            # DOM has more (or same count, different placement): trust what the page displays.
            board = [list(row) for row in dom_board]
            moves = _moves_from_board(dom_board)
            inferred = True
        # else DOM is behind our event log: keep event-derived board/moves
    elif moves and dom_count == 0 and len(moves) > 0 and not game_visible:
        # stale events without a visible game: board should not claim stones in lobby
        pass

    # ---- color -------------------------------------------------------------
    STRONG = ("game-start", "game-restart", "creator-reconnected")
    gb_color = _norm_color(st.get("myColor"))
    color_source = st.get("colorSource") if gb_color else None
    my_color: Optional[str] = None
    if gb_color and color_source in STRONG:
        my_color = gb_color
    dom_color = _norm_color(dom.get("domColor"))
    if my_color is None and dom_color and (game_visible or lifecycle in ("playing", "ended", "reconnecting")):
        my_color = dom_color
        color_source = "dom"
    if my_color is None and gb_color:
        my_color = gb_color
        color_source = color_source or "gb"

    # ---- turn --------------------------------------------------------------
    turn_text = (dom.get("turnText") or "").strip()
    your_text = (dom.get("yourTurnText") or "Your Turn").strip()
    opp_text = (dom.get("opponentTurnText") or "Opponent Turn").strip()
    dom_turn_hint: Optional[bool] = None
    if turn_text:
        if turn_text == your_text:
            dom_turn_hint = True
        elif turn_text == opp_text:
            dom_turn_hint = False

    turn = _norm_color(st.get("turn")) if gb_ok else None
    if in_game and turn is None:
        b = sum(1 for _, _, s in moves if s == BLACK)
        w = sum(1 for _, _, s in moves if s == WHITE)
        if b == w:
            turn = "black"
        elif b == w + 1:
            turn = "white"
    if in_game and turn is None and dom_turn_hint is not None and my_color:
        turn = my_color if dom_turn_hint else _other(my_color)

    # last-resort colour inference from stone counts + whose turn the page shows
    if in_game and my_color is None and dom_turn_hint is not None:
        b = sum(1 for _, _, s in moves if s == BLACK)
        w = sum(1 for _, _, s in moves if s == WHITE)
        side = None
        if b == w:
            side = "black"
        elif b == w + 1:
            side = "white"
        if side:
            my_color = side if dom_turn_hint else _other(side)
            color_source = "count-inference"

    provisional = int(dom.get("provisional") or 0) > 0
    my_turn = bool(
        in_game and connected and turn is not None and my_color is not None
        and turn == my_color and not provisional and not start_overlay
        and (dom_turn_hint is None or dom_turn_hint is True)
    )

    # ---- status ------------------------------------------------------------
    if lifecycle == "challenge":
        status = "challenge"
    elif lifecycle == "loading":
        status = "loading"
    elif lifecycle == "room_error":
        status = "room_error"
    elif lifecycle == "playing":
        status = "reconnecting" if ((gb_ok and hook_attached and not connected) or (not hook_attached and socket_info.get("exists") and not connected)) else "playing"
    elif lifecycle == "waiting":
        status = "reconnecting" if (gb_ok and hook_attached and not connected) else "waiting"
    elif lifecycle == "ended":
        status = "ended"
    else:
        status = "invited" if visible.get("joinPrivateRoom") else "lobby"
        if not connected and not socket_info.get("exists") and not has_board:
            status = "loading"

    # ---- last move ---------------------------------------------------------
    last_move: Optional[Dict[str, Any]] = None
    lm = st.get("lastMove") if gb_ok else None
    if isinstance(lm, dict):
        try:
            lr, lc, ls = int(lm.get("row")), int(lm.get("col")), int(lm.get("stone"))
            if 0 <= lr < BOARD_SIZE and 0 <= lc < BOARD_SIZE and ls in (BLACK, WHITE):
                last_move = {
                    "row": lr, "col": lc, "stone": ls,
                    "player_id": lm.get("playerId"), "is_me": lm.get("isMe"),
                    "time": lm.get("time"), "inferred": bool(lm.get("inferred")) or inferred,
                }
        except (TypeError, ValueError):
            last_move = None
    if last_move is None and isinstance(dom.get("lastMoveDom"), dict):
        ld = dom["lastMoveDom"]
        try:
            last_move = {"row": int(ld["row"]), "col": int(ld["col"]), "stone": int(ld["stone"]),
                         "player_id": None, "is_me": None, "time": None, "inferred": True}
        except (KeyError, TypeError, ValueError):
            last_move = None
    if last_move is None and moves:
        lr, lc, ls = moves[-1]
        last_move = {"row": lr, "col": lc, "stone": ls, "player_id": None, "is_me": None,
                     "time": None, "inferred": inferred}

    room_url = (dom.get("roomUrlValue") or "").strip() or None
    room_id = st.get("roomId") if gb_ok else None
    if not room_id and room_url:
        room_id = _parse_invite_url(room_url).get("room_id")

    ui = {
        "player_setup": bool(visible.get("playerSetup")),
        "waiting_message": waiting_msg,
        "game_container": game_visible,
        "start_overlay": start_overlay,
        "end_overlay": end_visible,
        "wait_creator": wait_creator,
        "private_room_url": bool(visible.get("privateRoomUrl")),
        "join_private_prompt": bool(visible.get("joinPrivateRoom")),
        "room_error": bool(visible.get("roomError")),
        "name_input_visible": bool((dom.get("nameInput") or {}).get("visible")),
        "name_placeholder": (dom.get("nameInput") or {}).get("placeholder"),
        "name_value": (dom.get("nameInput") or {}).get("value"),
        "join_button_visible": bool((dom.get("joinBtn") or {}).get("visible")),
        "join_button_disabled": bool((dom.get("joinBtn") or {}).get("disabled")),
        "join_button_text": (dom.get("joinBtn") or {}).get("text"),
        "private_checked": bool((dom.get("privateCheckbox") or {}).get("checked")),
        "turn_text": turn_text,
        "room_url": room_url,
        "room_id_text": dom.get("roomIdText") or "",
        "result_text": dom.get("resultText") or "",
    }

    return {
        "in_game": in_game,
        "my_color": my_color,
        "my_turn": my_turn,
        "board": board,
        "moves": moves,
        "status": status,
        "last_move": last_move,
        # extras
        "inferred": inferred,
        "color_source": color_source,
        "turn": turn if in_game else (turn if lifecycle == "reconnecting" else None),
        "connected": connected,
        "socket_id": socket_id,
        "room_id": room_id,
        "room_url": room_url,
        "provisional": provisional,
        "seq": int(gb.get("seq") or 0) if gb_ok else 0,
        "anomalies": anomalies,
        "hook_attached": hook_attached,
        "board_mismatch": board_mismatch,
        "end_info": st.get("endInfo") if gb_ok else None,
        "waiting_for_creator": bool(st.get("waitingForCreator")) if gb_ok else False,
        "room_error": st.get("lastRoomError") if gb_ok else None,
        "name_error": st.get("lastNameError") if gb_ok else None,
        "sync_code": st.get("syncCode") if gb_ok else None,
        "room_lost": bool(st.get("roomLost")) if gb_ok else False,
        "dom_turn_hint": dom_turn_hint,
        "ui": ui,
        "url": href,
        "title": title,
        "ts": now_ms / 1000.0,
    }


def _find_free_port() -> int:
    with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _debug_version(port: int, timeout: float = 1.5) -> Optional[Dict[str, Any]]:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def _default_executable() -> Optional[str]:
    for cand in CHROME_CANDIDATES:
        if Path(cand).is_file():
            return cand
    return None


# ---------------------------------------------------------------------------
# Main adapter
# ---------------------------------------------------------------------------
class GomokuSite:
    """Browser adapter for gomoku.com's online battle page.

    Parameters
    ----------
    headless : bool
        Only effective for ``mode='playwright'`` (and ``mode='cdp'`` adds
        ``--headless=new``).  Cloudflare blocks headless here; use headed.
    user_data_dir : str | None
        Persistent Chrome profile directory.  Default ``profiles/site``.
    url : str
        Online-battle URL (default zh-cn).
    executable_path : str | None
        Chrome/Edge executable.  Default: system Chrome, then Edge.
    slow_mo : int
        Playwright slow_mo milliseconds.
    mode : 'auto' | 'cdp' | 'playwright'
        ``auto`` (default) = normal Chrome + ``connect_over_cdp`` (passes
        Cloudflare here); falls back to ``launch_persistent_context`` only if
        the CDP launch itself fails.  ``playwright`` forces the old lane.
    cdp_url : str | None
        Attach to an already-running Chrome debugging endpoint, e.g.
        ``http://127.0.0.1:9222``.  Such a browser is never launched/killed by us.
    debug_port : int | None
        Port for the launched Chrome (or, if a Chrome is already listening and
        ``attach_existing`` is True, attach to it).
    attach_existing : bool
        With ``debug_port``: reuse a Chrome already listening on that port.
    chrome_args : list[str] | None
        Extra Chrome command-line flags.
    ready_timeout, nav_timeout : float
        Seconds for page readiness polling and navigation.
    """

    def __init__(
        self,
        headless: bool = False,
        user_data_dir: Optional[str] = None,
        url: str = DEFAULT_URL,
        executable_path: Optional[str] = None,
        slow_mo: int = 0,
        *,
        mode: str = "auto",
        cdp_url: Optional[str] = None,
        debug_port: Optional[int] = None,
        attach_existing: bool = True,
        chrome_args: Optional[Sequence[str]] = None,
        ready_timeout: float = 25.0,
        nav_timeout: float = 45.0,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.headless = bool(headless)
        self.user_data_dir = str(user_data_dir or DEFAULT_PROFILE)
        self.url = url or DEFAULT_URL
        self.executable_path = executable_path or _default_executable()
        self.slow_mo = int(slow_mo or 0)
        if mode not in ("auto", "cdp", "playwright"):
            raise ValueError("mode must be 'auto', 'cdp' or 'playwright'")
        self.mode = mode
        self.cdp_url = cdp_url
        self.debug_port = int(debug_port) if debug_port else None
        self.attach_existing = bool(attach_existing)
        self.chrome_args = list(chrome_args or [])
        self.ready_timeout = float(ready_timeout)
        self.nav_timeout = float(nav_timeout)
        self.poll_interval = 0.05
        self.log = logger or log

        self._pw: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._proc: Optional[subprocess.Popen] = None
        self._owns_browser = False
        self._started = False
        self._hook_script_added = False
        self._last_click: Optional[Dict[str, Any]] = None
        self.last_error: Optional[str] = None
        self.last_open_info: Dict[str, Any] = {}
        self.last_join_info: Dict[str, Any] = {}
        self.active_mode: Optional[str] = None
        self.debug_port_used: Optional[int] = None

    # ------------------------------------------------------------------ dunder
    def __enter__(self) -> "GomokuSite":
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ---------------------------------------------------------------- properties
    @property
    def page(self) -> Any:
        return self._page

    @property
    def context(self) -> Any:
        return self._context

    @property
    def browser(self) -> Any:
        return self._browser

    @property
    def started(self) -> bool:
        return self._started

    # ------------------------------------------------------------------- start
    def start(self) -> "GomokuSite":
        """Launch the browser and install the socket hook.  Idempotent."""
        if self._started:
            return self
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            lane = self.mode
            if lane == "auto":
                lane = "cdp"
            try:
                if lane == "cdp":
                    self._start_cdp()
                else:
                    self._start_persistent()
                self.active_mode = lane
            except Exception as exc:
                if self.mode == "auto" and lane == "cdp":
                    self.log.warning("CDP launch lane failed (%s); falling back to launch_persistent_context", exc)
                    self._cleanup_partial()
                    self._start_persistent()
                    self.active_mode = "playwright"
                else:
                    raise
            self._started = True
            return self
        except Exception:
            self.close()
            raise

    def _cleanup_partial(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        self._browser = None
        self._context = None
        self._page = None
        self._hook_script_added = False
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    subprocess.run(["taskkill", "/PID", str(self._proc.pid), "/T", "/F"], capture_output=True, timeout=15)
            except Exception:
                pass
            self._proc = None
        self._owns_browser = False

    def _start_cdp(self) -> None:
        if not self.executable_path or not Path(self.executable_path).is_file():
            raise RuntimeError(f"Chrome/Edge executable not found: {self.executable_path!r}")
        endpoint: Optional[str] = None
        proc: Optional[subprocess.Popen] = None
        port: Optional[int] = None
        if self.cdp_url:
            endpoint = self.cdp_url.rstrip("/")
            self._owns_browser = False
            self.log.info("Attaching to existing CDP endpoint %s", endpoint)
        else:
            port = self.debug_port
            if port and self.attach_existing and _debug_version(port):
                endpoint = f"http://127.0.0.1:{port}"
                self._owns_browser = False
                self.log.info("Reusing Chrome already listening on debug port %s", port)
            else:
                if not port:
                    port = _find_free_port()
                elif _debug_version(port):
                    raise RuntimeError(f"debug port {port} is already in use by another Chrome; pass attach_existing=True or another port")
                Path(self.user_data_dir).mkdir(parents=True, exist_ok=True)
                cmd = [
                    self.executable_path,
                    f"--remote-debugging-port={port}",
                    f"--user-data-dir={self.user_data_dir}",
                    "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
                    "--window-size=1366,900", "--window-position=40,40", "--lang=zh-CN",
                ]
                if self.headless:
                    cmd.append("--headless=new")
                cmd.extend(self.chrome_args)
                cmd.append("about:blank")
                self.log.info("Launching normal Chrome (CDP port %s, profile %s)", port, self.user_data_dir)
                proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._proc = proc
                ver = None
                for _ in range(100):
                    ver = _debug_version(port)
                    if ver is not None:
                        break
                    if proc.poll() is not None:
                        raise RuntimeError(f"Chrome exited early with code {proc.returncode}")
                    time.sleep(0.2)
                if ver is None:
                    raise RuntimeError(f"Chrome debug port {port} did not come up within 20 s")
                endpoint = f"http://127.0.0.1:{port}"
                self._owns_browser = True
                self.debug_port_used = port
        try:
            self._browser = self._pw.chromium.connect_over_cdp(endpoint, slow_mo=self.slow_mo)
        except TypeError:
            self._browser = self._pw.chromium.connect_over_cdp(endpoint)
        contexts = self._browser.contexts
        self._context = contexts[0] if contexts else self._browser.new_context()
        self._context.set_default_timeout(self.nav_timeout * 1000)
        page = None
        for p in list(self._context.pages):
            if p.url in ("about:blank", ""):
                page = p
                break
        if page is None:
            pages = list(self._context.pages)
            if pages:
                page = pages[0]
            else:
                page = self._context.new_page()
        self._page = page
        self._hook_script_added = False
        self.install_hooks()

    def _start_persistent(self) -> None:
        Path(self.user_data_dir).mkdir(parents=True, exist_ok=True)
        kwargs: Dict[str, Any] = dict(
            user_data_dir=self.user_data_dir,
            headless=self.headless,
            slow_mo=self.slow_mo,
            viewport={"width": 1366, "height": 900},
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            args=["--disable-blink-features=AutomationControlled"] + self.chrome_args,
        )
        if self.headless:
            kwargs["args"] = ["--headless=new", "--disable-blink-features=AutomationControlled"] + self.chrome_args
        if self.executable_path and Path(self.executable_path).is_file():
            kwargs["executable_path"] = self.executable_path
        self.log.info("launch_persistent_context (headless=%s, profile=%s)", self.headless, self.user_data_dir)
        self._context = self._pw.chromium.launch_persistent_context(**kwargs)
        self._context.set_default_timeout(self.nav_timeout * 1000)
        self._browser = None
        self._proc = None
        self._owns_browser = True
        pages = list(self._context.pages)
        self._page = pages[0] if pages else self._context.new_page()
        self._hook_script_added = False
        self.install_hooks()

    # ------------------------------------------------------------------- hooks
    def install_hooks(self) -> None:
        """Register :data:`HOOK_JS` for every future document and the current one.

        ``add_init_script`` runs before the page's own scripts, at which time
        ``window.socket`` does not exist yet; the script therefore polls for it
        and attaches listeners as soon as it appears.  Evaluating the same
        script now covers pages that were already loaded (attach-existing use).
        """
        if self._context is None or self._page is None:
            raise RuntimeError("start() must be called before install_hooks()")
        if not self._hook_script_added:
            try:
                self._context.add_init_script(HOOK_JS)
                self._hook_script_added = True
            except Exception as exc:
                self.log.warning("add_init_script failed: %r", exc)
                self.last_error = f"add_init_script: {exc!r}"
        try:
            self._page.evaluate(HOOK_JS)
        except Exception as exc:
            self.last_error = f"install_hooks evaluate: {exc!r}"
            raise

    # -------------------------------------------------------------------- open
    def _raw(self) -> Dict[str, Any]:
        if self._page is None:
            raise RuntimeError("Browser page is not available (call start()/open() first)")
        return self._page.evaluate(SNAP_JS)

    def open(self, url: Optional[str] = None, wait_ready: bool = True, timeout: Optional[float] = None) -> bool:
        """Navigate to the online-battle page and wait until board + socket + hook are ready.

        Returns True when the real page is usable.  If Cloudflare shows its
        checkbox, returns False and leaves the browser open so a human can
        click it; ``wait_for_ready()`` can be called again afterwards.
        """
        if not self._started:
            self.start()
        page = self._page
        assert page is not None
        target = url or self.url
        self.last_error = None
        self.last_open_info = {}
        reuse = False
        if url is None:
            cur = (page.url or "").rstrip("/")
            base = self.url.rstrip("/")
            if cur.startswith(base) and not cur.startswith("about:"):
                try:
                    raw = self._raw()
                    reuse = bool((raw.get("dom") or {}).get("hasBoard"))
                except Exception:
                    reuse = False
        if not reuse:
            t0 = time.time()
            try:
                resp = page.goto(target, wait_until="domcontentloaded", timeout=int(self.nav_timeout * 1000))
                self.last_open_info["status"] = resp.status if resp is not None else None
            except Exception as exc:
                self.last_error = f"goto failed: {exc!r}"
                self.log.warning("goto %s failed: %r", target, exc)
                return False
            self.last_open_info["goto_seconds"] = round(time.time() - t0, 2)
            try:
                page.wait_for_load_state("load", timeout=15000)
            except Exception:
                pass
            try:
                self.install_hooks()
            except Exception as exc:
                # Cloudflare's automatic reload can destroy the execution context
                # right while we evaluate.  The init script is already registered
                # and will run in the next document, so keep going and let
                # wait_for_ready() poll (it retries transient navigation errors).
                self.log.debug("install_hooks after navigation transient failure: %r", exc)
        if not wait_ready:
            return True
        ok = self.wait_for_ready(self.ready_timeout if timeout is None else timeout)
        return ok

    def wait_for_ready(self, timeout: Optional[float] = None, poll: float = 0.2) -> bool:
        """Wait until the real page (board + socket + attached hook) is present."""
        timeout = self.ready_timeout if timeout is None else float(timeout)
        t0 = time.time()
        deadline = t0 + timeout
        last_raw: Dict[str, Any] = {}
        last_exc: Optional[Exception] = None
        while True:
            try:
                last_raw = self._raw()
                last_exc = None
            except Exception as exc:
                # "Execution context was destroyed, most likely because of a
                # navigation": Cloudflare challenge is reloading the page.  Retry.
                last_exc = exc
                last_raw = {}
            dom = last_raw.get("dom") or {}
            gb = last_raw.get("gb") or {}
            if dom.get("hasBoard") and (dom.get("socket") or {}).get("exists") and not gb.get("attached"):
                # Attached to an already-loaded page? Try installing into this document once more.
                try:
                    self._page.evaluate(HOOK_JS)
                    gb = self._page.evaluate("() => window.__gb ? {attached: !!window.__gb.attached, socketId: window.__gb.socketId} : null") or gb
                except Exception as exc:
                    last_exc = exc
            if dom.get("hasBoard") and (dom.get("socket") or {}).get("exists") and gb.get("attached") and gb.get("connected"):
                self.last_open_info.update({
                    "url": last_raw.get("href"), "title": last_raw.get("title"),
                    "seconds": round(time.time() - t0, 2), "challenge": False,
                    "intersections": dom.get("intersections"), "socket_id": gb.get("socketId"),
                })
                return True
            if time.time() >= deadline:
                challenge = bool(dom.get("challenge"))
                self.last_open_info.update({
                    "url": last_raw.get("href"), "title": last_raw.get("title"),
                    "seconds": round(time.time() - t0, 2), "challenge": challenge,
                    "has_board": bool(dom.get("hasBoard")), "socket": dom.get("socket"),
                    "hook_attached": bool(gb.get("attached")),
                })
                self.last_error = (
                    "cloudflare_challenge: page is showing the Turnstile verification checkbox; "
                    "solve it once in the visible Chrome window and call wait_for_ready() again"
                    if challenge else "page did not become ready within %.1fs%s" % (timeout, f" (last error: {last_exc!r})" if last_exc else "")
                )
                return False
            time.sleep(poll)

    # --------------------------------------------------------------- snapshot
    def snapshot(self) -> Dict[str, Any]:
        """Return the combined socket + DOM snapshot (see module docstring)."""
        raw = self._raw()
        return derive_snapshot(raw)

    def debug_state(self) -> Optional[Dict[str, Any]]:
        """Full ``window.__gb`` including the event ring (for logs/probes)."""
        return self._page.evaluate(DEBUG_JS)

    def events(self, types: Optional[Sequence[str]] = None, since_seq: int = 0) -> List[Dict[str, Any]]:
        evs = (self.debug_state() or {}).get("events") or []
        out = []
        for e in evs:
            if e.get("seq", 0) <= since_seq:
                continue
            if types is not None and e.get("type") not in types:
                continue
            out.append(e)
        return out

    def _events_after(self, seq: int, types: Sequence[str]) -> bool:
        try:
            return bool(self._page.evaluate(EVENT_AFTER_JS, {"seq": int(seq), "types": list(types)}))
        except Exception:
            return False

    def _event_data_after(self, seq: int, types: Sequence[str]) -> List[Dict[str, Any]]:
        try:
            return self._page.evaluate(EVENT_DATA_AFTER_JS, {"seq": int(seq), "types": list(types)}) or []
        except Exception:
            return []

    # ------------------------------------------------------------ wait helpers
    def wait_until(self, predicate: Callable[[Dict[str, Any]], bool], timeout: float = 30.0, poll: Optional[float] = None) -> Dict[str, Any]:
        """Poll :meth:`snapshot` until ``predicate(snapshot)`` is truthy; returns the last snapshot."""
        poll = self.poll_interval if poll is None else poll
        deadline = time.monotonic() + float(timeout)
        while True:
            snap = self.snapshot()
            try:
                if predicate(snap):
                    return snap
            except Exception:
                self.log.exception("wait_until predicate raised")
            if time.monotonic() >= deadline:
                return snap
            time.sleep(poll)

    def wait_for_update(self, timeout: float = 30.0, since_seq: Optional[int] = None, poll: Optional[float] = None) -> Dict[str, Any]:
        """Wait until the page state changes (new socket event, turn, move, status...).

        With ``since_seq`` given, waits for ``__gb.seq`` to move past it; otherwise
        takes the current snapshot as baseline and waits for any signature change.
        Returns the latest snapshot even on timeout.
        """
        poll = self.poll_interval if poll is None else poll
        deadline = time.monotonic() + float(timeout)
        base = self.snapshot()
        base_sig = (base.get("seq"), base.get("status"), len(base.get("moves") or []), base.get("my_turn"), base.get("in_game"), base.get("connected"))
        base_seq = base.get("seq") if since_seq is None else int(since_seq)
        while True:
            snap = self.snapshot()
            sig = (snap.get("seq"), snap.get("status"), len(snap.get("moves") or []), snap.get("my_turn"), snap.get("in_game"), snap.get("connected"))
            if since_seq is not None:
                if int(snap.get("seq") or 0) > base_seq:
                    return snap
            elif sig != base_sig:
                return snap
            if time.monotonic() >= deadline:
                return snap
            time.sleep(poll)

    def wait_for_my_turn(self, timeout: float = 30.0, poll: Optional[float] = None) -> Dict[str, Any]:
        """Wait until snapshot.my_turn is True (in game, our colour, page ready)."""
        return self.wait_until(lambda s: bool(s.get("in_game") and s.get("my_turn")), timeout=timeout, poll=poll)

    def wait_for_game_start(self, timeout: float = 30.0, poll: Optional[float] = None) -> Dict[str, Any]:
        return self.wait_until(lambda s: bool(s.get("in_game")), timeout=timeout, poll=poll)

    def wait_for_status(self, statuses: Sequence[str], timeout: float = 30.0, poll: Optional[float] = None) -> Dict[str, Any]:
        wanted = set(statuses)
        return self.wait_until(lambda s: s.get("status") in wanted, timeout=timeout, poll=poll)

    # ---------------------------------------------------------- form helpers
    def _fill_name(self, name: str) -> bool:
        page = self._page
        if page is None:
            return False
        selectors = ["#player-name", "#player-setup input[type='text']", "input[placeholder*='名字']", "input[placeholder*='name' i]", "input[type='text']:visible"]
        loc = None
        for sel in selectors:
            try:
                cand = page.locator(sel).first
                if cand.count() > 0 and cand.is_visible() and cand.is_enabled():
                    loc = cand
                    break
            except Exception:
                continue
        if loc is None:
            self.last_error = "guest name input not found/visible/enabled"
            return False
        try:
            loc.fill(name, timeout=5000)
        except Exception as exc:
            self.log.debug("locator.fill failed (%r); trying native setter", exc)
        try:
            value = loc.input_value(timeout=2000)
        except Exception:
            value = None
        if value != name:
            try:
                loc.evaluate(
                    """(el, val) => {
                        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
                        setter.call(el, val);
                        el.dispatchEvent(new Event('input', {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true}));
                    }""",
                    name,
                )
                value = loc.input_value(timeout=2000)
            except Exception as exc:
                self.last_error = f"failed to fill guest name: {exc!r}"
                return False
        if value != name:
            self.last_error = f"guest name value mismatch after fill: {value!r}"
            return False
        return True

    def _click_join_button(self) -> bool:
        page = self._page
        if page is None:
            return False
        try:
            loc = page.locator("#join-game").first
            if loc.count() == 0:
                self.last_error = "join button #join-game not found"
                return False
            if not loc.is_visible():
                self.last_error = "join button #join-game not visible"
                return False
            if not loc.is_enabled():
                self.last_error = "join button #join-game is disabled (room full / loading)"
                return False
            try:
                loc.click(timeout=5000)
            except Exception as exc:
                self.log.debug("Playwright click failed (%r); falling back to element.click()", exc)
                loc.evaluate("el => el.click()")
            return True
        except Exception as exc:
            self.last_error = f"join button click failed: {exc!r}"
            return False

    def _set_private_checkbox(self, want: bool) -> bool:
        page = self._page
        if page is None:
            return False
        try:
            res = page.evaluate(
                """(want) => {
                    const el = document.getElementById('private-room-checkbox');
                    if (!el) return {ok: false, reason: 'missing'};
                    if (!!el.checked !== !!want) el.click();
                    return {ok: !!el.checked === !!want, checked: !!el.checked};
                }""",
                bool(want),
            )
        except Exception as exc:
            self.last_error = f"private toggle evaluate failed: {exc!r}"
            return False
        if not res or not res.get("ok"):
            # visible label click as a fallback
            try:
                page.locator(".private-room-toggle .toggle-label").first.click(timeout=3000)
                res = page.evaluate("() => { const el = document.getElementById('private-room-checkbox'); return el ? {ok: !!el.checked === %s, checked: !!el.checked} : {ok:false}; }" % ("true" if want else "false"))
            except Exception as exc:
                self.last_error = f"private toggle failed: {exc!r}; first={res}"
                return False
        if not res or not res.get("ok"):
            self.last_error = f"private toggle did not reach checked={want}: {res}"
            return False
        return True

    # ------------------------------------------------------------- guest flows
    def join_as_guest(self, name: str) -> bool:
        """Fill the guest name and click "加入游戏".

        NOTE: with the private-room toggle OFF (default) this enters the PUBLIC
        matchmaking queue.  Use :meth:`create_private_room` to avoid strangers.
        Returns True when the click was dispatched (the server response arrives
        asynchronously via socket events).
        """
        if not self._started:
            self.start()
        self.last_error = None
        snap = self.snapshot()
        if snap.get("status") not in ("lobby", "invited"):
            self.last_error = f"join_as_guest: page is not in lobby/invited (status={snap.get('status')})"
            return False
        if not self._fill_name(name):
            return False
        return self._click_join_button()

    def create_private_room(self, name: Optional[str] = None, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        """Toggle 私人房间, fill the guest name, click 加入游戏 and wait for the invite link.

        Returns ``{'room_id', 'access_token', 'invite_url', 'url', 'origin', 'path', ...}``
        or ``None`` on failure (``self.last_error`` explains).  The server receives
        ``join-game {playerName, isPrivate: true, ...}``; no public queue is touched.
        """
        if not self._started:
            self.start()
        self.last_error = None
        self.last_join_info = {}
        name = name or f"Bot{random.randint(1000, 9999)}"
        snap = self.snapshot()
        if snap.get("status") != "lobby":
            self.last_error = f"create_private_room: not in lobby (status={snap.get('status')})"
            return None
        if not self._set_private_checkbox(True):
            return None
        if not self._fill_name(name):
            return None
        snap = self.snapshot()
        if not snap.get("ui", {}).get("private_checked"):
            self.last_error = "create_private_room: private checkbox is not checked"
            return None
        before_seq = int(snap.get("seq") or 0)
        if not self._click_join_button():
            return None
        deadline = time.monotonic() + float(timeout)
        info: Optional[Dict[str, Any]] = None
        last_snap: Dict[str, Any] = snap
        while time.monotonic() < deadline:
            time.sleep(0.12)
            try:
                raw = self._raw()
            except Exception as exc:
                self.last_error = f"create_private_room: page evaluate failed: {exc!r}"
                return None
            dom = raw.get("dom") or {}
            url_val = (dom.get("roomUrlValue") or "").strip()
            if url_val:
                info = _parse_invite_url(url_val)
                break
            gb = raw.get("gb") or {}
            st = gb.get("state") or {}
            rj = st.get("roomJoined") or {}
            if isinstance(rj, dict) and rj.get("isPrivate") and rj.get("roomId") and rj.get("accessToken"):
                origin = dom.get("origin") or "https://www.gomoku.com"
                path = dom.get("path") or "/zh-cn/online-battle/"
                inv = f"{origin}{path}?room={rj['roomId']}&token={rj['accessToken']}"
                info = _parse_invite_url(inv)
                info["creator"] = rj.get("creator")
                break
            if st.get("lifecycle") == "room_error":
                self.last_error = f"create_private_room: room-error {st.get('lastRoomError')}"
                break
            if st.get("lastNameError"):
                self.last_error = f"create_private_room: name-validation-error {st.get('lastNameError')}"
                break
            try:
                last_snap = derive_snapshot(raw)
            except Exception:
                pass
        if info is None:
            if not self.last_error:
                self.last_error = f"create_private_room: no invite URL within {timeout}s (status={last_snap.get('status')})"
            return None
        # enrich with room-joined data when available
        try:
            evs = self._event_data_after(before_seq, ["room-joined"])
            for e in evs:
                d = e.get("data") or {}
                if isinstance(d, dict) and d.get("roomId") == info.get("room_id"):
                    info.setdefault("creator", d.get("creator"))
                    info["players"] = d.get("players")
                    info["is_private"] = d.get("isPrivate")
                    if not info.get("access_token") and d.get("accessToken"):
                        info["access_token"] = d.get("accessToken")
        except Exception:
            pass
        info["name"] = name
        self.last_join_info = dict(info)
        self.log.info("Private room created: room=%s invite=%s", info.get("room_id"), info.get("invite_url"))
        return info

    def join_private_room(self, invite_url: Any, name: Optional[str] = None, timeout: float = 20.0, wait_for_game_start: bool = True) -> bool:
        """Open a private invite URL (``?room=...&token=...``), confirm and join as guest.

        The invite URL must come from :meth:`create_private_room` (or the page's
        share link).  Use a separate ``user_data_dir`` from the creator's browser
        so the page treats this browser as the invited friend.  Returns True when
        the server accepted the join (room-joined / game-start observed or the
        page entered the game).  With ``wait_for_game_start=True`` waits for the
        game to start; if the join was accepted but the creator is away, returns
        True anyway and records details in ``self.last_join_info``.
        """
        if not self._started:
            self.start()
        self.last_error = None
        self.last_join_info = {}
        if isinstance(invite_url, dict):
            invite_url = invite_url.get("invite_url") or invite_url.get("url")
        if not isinstance(invite_url, str) or not invite_url.strip():
            self.last_error = "join_private_room: empty invite url"
            return False
        invite_url = invite_url.strip()
        parsed = _parse_invite_url(invite_url)
        if not parsed.get("has_room") or not parsed.get("has_token"):
            self.last_error = "join_private_room: invite URL must contain both room and token query parameters"
            return False
        name = name or f"Guest{random.randint(1000, 9999)}"
        if not self.open(invite_url):
            return False
        # wait for invite prompt (or an error / auto-rejoin)
        deadline = time.monotonic() + float(timeout)
        prompt_ready = False
        last_snap: Dict[str, Any] = {}
        while time.monotonic() < deadline:
            snap = self.snapshot()
            last_snap = snap
            ui = snap.get("ui") or {}
            if snap.get("in_game"):
                self.last_join_info = {"started": True, "joined": True, "already_in_game": True, "room_id": parsed.get("room_id")}
                return True
            if ui.get("room_error") or snap.get("status") == "room_error":
                self.last_error = f"join_private_room: room error {snap.get('room_error')}"
                return False
            if ui.get("join_private_prompt"):
                if ui.get("join_button_disabled"):
                    self.last_error = "join_private_room: room is full or disabled"
                    return False
                if ui.get("name_input_visible") and ui.get("join_button_visible"):
                    prompt_ready = True
                    break
            # Same profile as creator: page may auto-reconnect into the room/game.
            if snap.get("status") == "waiting" and snap.get("room_id") == parsed.get("room_id"):
                self.last_join_info = {"started": False, "joined": True, "auto_rejoined": True, "room_id": snap.get("room_id")}
                return True
            time.sleep(0.12)
        if not prompt_ready:
            self.last_error = f"join_private_room: invite prompt did not appear within {timeout}s (status={last_snap.get('status')}, title={last_snap.get('title')!r})"
            return False
        before_seq = int(last_snap.get("seq") or 0)
        if not self._fill_name(name):
            return False
        if not self._click_join_button():
            return False
        joined = False
        started = False
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            time.sleep(0.12)
            snap = self.snapshot()
            if snap.get("in_game"):
                started = True
                break
            if self._events_after(before_seq, ["game-start"]):
                started = True
                break
            if not joined and self._events_after(before_seq, ["room-joined"]):
                joined = True
                if not wait_for_game_start:
                    break
            if snap.get("status") == "room_error" or (snap.get("ui") or {}).get("room_error"):
                self.last_error = f"join_private_room: room error after join {snap.get('room_error')}"
                break
        accepted = started or joined
        self.last_join_info = {"started": started, "joined": joined, "room_id": parsed.get("room_id"), "name": name}
        if not accepted:
            if not self.last_error:
                self.last_error = f"join_private_room: join not confirmed within {timeout}s (status={snap.get('status')})"
            return False
        self.log.info("Joined private room %s (started=%s joined=%s)", parsed.get("room_id"), started, joined)
        return True

    # ------------------------------------------------------------- gameplay
    def rematch(self, timeout: float = 30.0) -> bool:
        """Click the ended-game "Play Again" button and wait for a new game.

        The button lives inside ``.game-end-overlay``.  It is enabled when we
        may request a new game (original label) and also when the opponent has
        already invited us (label becomes "Accept rematch"); when it is
        disabled, wait for it to become enabled.  Clicking is done in-page with
        ``element.click()`` so the page's own ``requestRematch`` handler emits
        the socket request.  Then poll :meth:`snapshot` until ``in_game`` is
        True after the server's ``game-restart`` event (the hook has already
        reset the move list and possibly swapped colours).

        ``timeout`` bounds the whole wait (button ready + restart).  Returns
        False and sets :attr:`last_error` on timeout or page failure.
        """
        self.last_error = None
        if self._page is None:
            self.last_error = "rematch: no page"
            return False
        try:
            limit = max(0.0, float(timeout))
        except (TypeError, ValueError):
            limit = 30.0
        deadline = time.monotonic() + limit
        poll = float(getattr(self, "poll_interval", 0.05) or 0.05)
        clicked = False
        last_reason = "waiting for #online-play-again"
        last_exc: Optional[Exception] = None
        while True:
            try:
                if not clicked:
                    res = self._page.evaluate(REMATCH_CLICK_JS)
                    if isinstance(res, dict) and res.get("ok"):
                        clicked = True
                        self.log.info("rematch: clicked #online-play-again (%r)", res.get("text"))
                    else:
                        reason = res.get("reason") if isinstance(res, dict) else None
                        last_reason = f"#online-play-again not ready: {reason or res!r}"
                if clicked:
                    snap = self.snapshot()
                    if snap.get("in_game"):
                        # Do not let the previous game's duplicate-click guard
                        # reject the first move of the restarted game.
                        self._last_click = None
                        self.last_error = None
                        self.log.info(
                            "rematch: new game started (status=%s my_color=%s seq=%s)",
                            snap.get("status"), snap.get("my_color"), snap.get("seq"),
                        )
                        return True
                    last_reason = (
                        "waiting for game restart after clicking #online-play-again "
                        f"(status={snap.get('status')}, in_game={snap.get('in_game')})"
                    )
            except Exception as exc:  # transient navigation / execution-context errors
                last_exc = exc
                last_reason = "page error while requesting rematch"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(poll, remaining))
        detail = f"; last page error: {last_exc!r}" if last_exc is not None else ""
        self.last_error = f"rematch: timed out after {limit:.1f}s: {last_reason}{detail}"
        self.log.warning("%s", self.last_error)
        return False

    def click_cell(self, row: int, col: int) -> bool:
        """Trigger the page's own click handler on an empty intersection.

        Refuses (returns False) when: out of range, not in an active game, not our
        turn, cell already occupied (event state or DOM), a provisional/preview
        stone is pending, or the same click was just dispatched for the same move
        count.  Otherwise dispatches ``element.click()`` in the page, which runs
        the page's own ``makeMove`` -> ``socket.emit('make-move', {roomId,row,col})``
        and returns True (the server confirmation arrives later as ``move-made``).
        """
        if self._page is None:
            self.last_error = "click_cell: no page"
            return False
        try:
            row = int(row)
            col = int(col)
        except (TypeError, ValueError):
            self.last_error = f"click_cell: non-integer coordinates {(row, col)!r}"
            return False
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            self.last_error = f"click_cell: out of range {(row, col)}"
            return False
        try:
            snap = self.snapshot()
        except Exception as exc:
            self.last_error = f"click_cell: snapshot failed: {exc!r}"
            return False
        if not snap.get("in_game"):
            self.last_error = f"click_cell: not in game (status={snap.get('status')})"
            return False
        if snap.get("status") == "reconnecting":
            self.last_error = "click_cell: socket disconnected/reconnecting"
            return False
        if snap.get("my_color") is None:
            self.last_error = "click_cell: my colour unknown"
            return False
        if not snap.get("my_turn"):
            self.last_error = f"click_cell: not my turn (turn={snap.get('turn')}, my_color={snap.get('my_color')}, provisional={snap.get('provisional')})"
            return False
        board = snap.get("board") or []
        try:
            if int(board[row][col]) != EMPTY:
                self.last_error = f"click_cell: cell {(row, col)} is occupied"
                return False
        except Exception:
            self.last_error = "click_cell: snapshot board malformed"
            return False
        if snap.get("provisional"):
            self.last_error = "click_cell: provisional stone awaiting confirmation"
            return False
        now = time.monotonic()
        lc = self._last_click
        if lc and lc["row"] == row and lc["col"] == col and lc["moves"] == len(snap.get("moves") or []) and (now - lc["t"]) < 1.0:
            self.last_error = f"click_cell: duplicate click at {(row, col)} suppressed"
            return False
        try:
            res = self._page.evaluate(
                """(args) => {
                    const board = document.querySelector('#online-player-board');
                    if (!board) return {ok: false, reason: 'no_board'};
                    const cell = board.querySelector('.board-intersection[data-row="' + args.row + '"][data-col="' + args.col + '"]');
                    if (!cell) return {ok: false, reason: 'no_cell'};
                    const cs = getComputedStyle(cell);
                    if (cs.pointerEvents === 'none' || cs.display === 'none') return {ok: false, reason: 'not_clickable'};
                    const stones = cell.querySelectorAll('.stone');
                    for (const st of stones) {
                        if (st.classList.contains('provisional-stone') || st.classList.contains('preview-stone')) return {ok: false, reason: 'pending_stone'};
                    }
                    if (stones.length > 0) return {ok: false, reason: 'occupied_dom'};
                    cell.click();
                    return {ok: true};
                }""",
                {"row": row, "col": col},
            )
        except Exception as exc:
            self.last_error = f"click_cell evaluate failed: {exc!r}"
            return False
        if not res or not res.get("ok"):
            self.last_error = f"click_cell({row},{col}) refused by page: {res}"
            return False
        self._last_click = {"row": row, "col": col, "t": time.monotonic(), "moves": len(snap.get("moves") or [])}
        return True

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        """Close the browser we launched (or just disconnect from an external one)."""
        try:
            if self._browser is not None:
                try:
                    self._browser.close()
                except Exception:
                    pass
            elif self._context is not None:
                try:
                    self._context.close()
                except Exception:
                    pass
        finally:
            if self._proc is not None:
                time.sleep(0.6)
                try:
                    if self._proc.poll() is None:
                        subprocess.run(["taskkill", "/PID", str(self._proc.pid), "/T", "/F"], capture_output=True, timeout=15)
                except Exception:
                    pass
            self._proc = None
            try:
                if self._pw is not None:
                    self._pw.stop()
            except Exception:
                pass
            self._pw = None
            self._browser = None
            self._context = None
            self._page = None
            self._started = False
            self._owns_browser = False
            self._hook_script_added = False
            self._last_click = None
