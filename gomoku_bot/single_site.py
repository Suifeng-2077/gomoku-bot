"""Playwright adapter for the gomoku.com single-player page (human vs site AI, 15x15).

Public API (adapter-agnostic; consumed by ``gomoku_bot.controller.BotController``):

    site = SinglePlayerSite(headless=False, user_data_dir=..., url=..., executable_path=...)
    site.start()                 # launch normal Chrome (CDP) + register the board hook
    site.open()                  # navigate to /zh-cn/single-player/ and wait until usable
    site.start_game(difficulty="extreme", side="black") -> bool
    snap = site.snapshot()       # see below
    site.click_cell(row, col)    -> bool
    site.wait_for_ready(timeout) / site.wait_for_my_turn(timeout)
    site.restart() / site.close()

``snapshot()`` returns a JSON-serialisable dict with at least:

    in_game     bool              a game is active (started, end overlay not shown)
    my_color    'black'|'white'|None
    my_turn     bool              in_game AND the page says it is the human's turn
    board       15x15 list of int 0 empty / 1 black / 2 white (from the live DOM)
    moves       list of (row, col, stone) in real play order (MutationObserver, see below);
                if the hook missed something the order is rebuilt row-major from the DOM and
                ``moves_inferred`` is True
    status      str               challenge|loading|idle|playing|ended
    last_move   dict|None         {row, col, stone}
    difficulty  str|None          current value of #difficulty (easy/medium/hard/extreme)
    turn_text   str|None          raw text of #single-player-turn (localised)
  plus: result, result_text, turn_class, turn_state, board_class, board_count, selected_side,
        preview, provisional, moves_inferred, board_mismatch, turn_consistent, hook, url, title, ts.

How the single-player page works (from the downloaded /js/game.js?v=20261123b)
-------------------------------------------------------------------------------
* The page is a plain DOM game: ``#single-player-board`` is filled by ``createBoard()``
  with 225 ``.board-intersection[data-row][data-col]`` inside a ``.board-grid-container``.
  Real stones are ``.stone.black-stone`` / ``.stone.white-stone`` appended to a cell.
  The only pending/provisional stone is ``.stone.preview-stone`` (touch "tap twice"
  confirmation).  It ALSO carries ``black-stone``/``white-stone``, so every selector
  must exclude ``.preview-stone``.  There is no ``.provisional`` class on this page.
* All game state (``gameActive``, ``playerTurn``, ``moveHistory`` ...) lives in a closure
  inside ``DOMContentLoaded``; it is NOT reachable from ``window`` and there is no
  ``window.socket`` global (the page's own socket is a closure variable).  Observable
  state is the DOM only:
    - ``#single-player-turn``: class ``turn-indicator player-turn`` while it is the
      human's turn, ``turn-indicator ai-turn`` while the AI thinks, and plain
      ``turn-indicator`` + "点击开始游戏" when no game is active.  The class is
      locale-independent, so it is the primary turn signal; the text is recorded too.
    - ``.game-end-overlay``: ``hidden`` while playing; ``hidden`` removed by endGame()
      (text in ``#single-result-message``); ``overlay-hidden`` if the user collapses it.
    - ``#single-player-board.player-black`` / ``.player-white``: our colour, set at
      startGame() from the active ``.side-choice-btn``.
    - ``#difficulty`` select value: current difficulty (set by the start buttons).
* Start: click ``.side-choice-btn[data-side=...]`` (only toggles ``active``), then click
  ``.difficulty-start-btn[data-diff=...]`` whose handler sets ``#difficulty`` and calls
  ``startGame()``.  ``startGame()`` rebuilds the board (``innerHTML=''`` + new grid),
  hides the start overlay, sets ``gameActive=true`` and shows "Your Turn"; when White is
  chosen the AI moves first via ``setTimeout(computerMove, 300)``.  Extreme uses a Rapfi
  WASM worker that may need to download its model before the first AI move.
* Undo removes the last two stones; restart / play-again rebuild the whole board.
* ``#single-restart`` / ``#single-undo`` / ``#single-play-again`` go through a rewarded
  ad gate (``SPRewarded.gate``).  ``restart()`` here therefore re-clicks the start
  buttons (``startGame()`` directly) instead of clicking ``#single-restart``.

Move-order hook (``window.__sp``)
---------------------------------
``HOOK_JS`` is registered with ``context.add_init_script`` and evaluated once in the
current document.  It polls (60 ms) for ``#single-player-board`` and attaches a
``MutationObserver`` (childList + subtree) to that element before any game starts.
On every mutation batch the observer collects added ``.stone`` elements (excluding
``.preview-stone``) in mutation order and calls ``reconcile(preferred)``:

  * if ``.board-grid-container`` was replaced (new game / restart), recorded moves are
    cleared and ``resets`` is incremented;
  * recorded moves whose cell is now empty / a different colour are pruned (undo);
  * stones present in the DOM but not yet recorded are appended - first those seen in
    the mutation batch (true play order), then any leftovers row-major with
    ``orderInferred`` (only when the hook attached mid-game or missed a mutation).

``snapshot()`` re-runs ``reconcile`` before reading, so it is correct even if called
from the microtask gap.  A final Python-side cross-check rebuilds the board from the
recorded moves and compares it with the DOM board; on mismatch the row-major DOM
reconstruction is returned and ``moves_inferred`` is True.

Launch lanes (same as site.py): a normal system Chrome with ``--remote-debugging-port``
and a dedicated ``--user-data-dir``, attached with Playwright ``connect_over_cdp``.
This passes Cloudflare here; ``launch_persistent_context`` usually gets the 403
Turnstile page.  If Cloudflare still shows the checkbox, ``open()`` returns False and
leaves the visible window open; solve it once and call ``wait_for_ready()`` again.
"""

from __future__ import annotations

import json
import logging
import re
import socket as _socket
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .board import BLACK, BOARD_SIZE, EMPTY, WHITE

log = logging.getLogger("gomoku_bot.single_site")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://www.gomoku.com/zh-cn/single-player/"
DEFAULT_PROFILE = PROJECT_ROOT / "profiles" / "browser_single"
CHROME_CANDIDATES = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

DIFFICULTIES = ("easy", "medium", "hard", "extreme")
SIDES = ("black", "white")

_CHALLENGE_RE = re.compile(r"just a moment|请稍候|請稍候|正在进行安全验证|正在验证|attention required", re.I)

# Text fallbacks only; the class tokens (player-turn / ai-turn / plain turn-indicator)
# are the primary, locale-independent signal.
_IDLE_TEXTS = ("点击开始游戏", "點擊開始遊戲", "click start game", "开始游戏", "開始遊戲")
_AI_TURN_RE = re.compile(
    r"ai\s*thinking|ai\s*is\s*thinking|loading master ai|电脑思考|電腦思考|电脑正在思考|電腦正在思考|"
    r"ai\s*思考|ai思考|思考中|计算中|計算中|ai.*思考|thinking",
    re.I,
)
_PLAYER_TURN_RE = re.compile(
    r"your turn|轮到你|輪到你|轮到你了|輪到你了|你的回合|该你了|該你了|你下|请下棋|請下棋|"
    r"あなたの番|당신의\s*차례|votre tour|dein zug|tu turno|seu turno|il tuo turno|twoja kolej|sua vez|your move",
    re.I,
)

# ---------------------------------------------------------------------------
# Browser-side hook (self-contained; runs via add_init_script and page.evaluate)
# ---------------------------------------------------------------------------
HOOK_JS = r"""
(function () {
  'use strict';
  var W = window;
  if (W.__sp && W.__sp.version === 1 && W.__sp.installed) return;
  var VERSION = 1;
  var sp = {
    version: VERSION, installed: true, installedAt: Date.now(), attached: false, attachedAt: 0,
    boardRef: null, gridRef: null, observer: null, timer: null,
    moves: [], resets: 0, anomalies: 0, orderInferred: false, seq: 0, events: [],
    lastReconcile: 0, url: (W.location && W.location.href) || ''
  };
  W.__sp = sp;

  function pushEvent(type, extra) {
    sp.seq++;
    var ev = { seq: sp.seq, t: Date.now(), type: type };
    if (extra) {
      for (var k in extra) {
        if (Object.prototype.hasOwnProperty.call(extra, k)) ev[k] = extra[k];
      }
    }
    sp.events.push(ev);
    if (sp.events.length > 500) sp.events.splice(0, sp.events.length - 500);
  }
  function isStoneEl(el) {
    return !!(el && el.nodeType === 1 && el.classList && el.classList.contains('stone'));
  }
  function isPreviewEl(el) {
    return !!(el && el.classList && el.classList.contains('preview-stone'));
  }
  function cellOf(el) {
    var p = el;
    while (p && p !== document) {
      if (p.classList && p.classList.contains('board-intersection')) return p;
      p = p.parentElement;
    }
    return null;
  }
  function colorOf(stoneEl) {
    if (!stoneEl || !stoneEl.classList) return 0;
    if (stoneEl.classList.contains('black-stone')) return 1;
    if (stoneEl.classList.contains('white-stone')) return 2;
    return 0;
  }
  function cellCoord(cellEl) {
    var r = parseInt(cellEl.getAttribute('data-row'), 10);
    var c = parseInt(cellEl.getAttribute('data-col'), 10);
    if (!(r >= 0 && r < 15 && c >= 0 && c < 15)) return null;
    return { row: r, col: c };
  }
  function collectStones(node, out) {
    if (!node || node.nodeType !== 1) return;
    if (isStoneEl(node)) {
      if (isPreviewEl(node)) return;
      var cell = cellOf(node);
      if (!cell) return;
      var rc = cellCoord(cell);
      var col = colorOf(node);
      if (rc && col) out.push({ row: rc.row, col: rc.col, stone: col });
      return;
    }
    if (!node.querySelectorAll) return;
    var ss = node.querySelectorAll('.stone');
    for (var i = 0; i < ss.length; i++) {
      if (isPreviewEl(ss[i])) continue;
      var c2 = cellOf(ss[i]);
      if (!c2) continue;
      var rc2 = cellCoord(c2);
      var col2 = colorOf(ss[i]);
      if (rc2 && col2) out.push({ row: rc2.row, col: rc2.col, stone: col2 });
    }
  }
  function emptyBoard() {
    var b = [];
    for (var r = 0; r < 15; r++) b.push([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
    return b;
  }
  function scanDom() {
    var res = { ok: false, board: emptyBoard(), previews: [], count: 0, grid: null, present: false };
    var boardEl = document.getElementById('single-player-board');
    if (!boardEl) return res;
    res.present = true;
    var cells = boardEl.querySelectorAll('.board-intersection');
    res.count = cells.length;
    res.grid = boardEl.querySelector('.board-grid-container');
    for (var i = 0; i < cells.length; i++) {
      var cell = cells[i];
      var rc = cellCoord(cell);
      if (!rc) continue;
      var st = cell.querySelector('.stone:not(.preview-stone)');
      if (st) {
        var col = colorOf(st);
        if (col) res.board[rc.row][rc.col] = col;
      }
      if (cell.querySelector('.preview-stone')) res.previews.push([rc.row, rc.col]);
    }
    res.ok = cells.length === 225;
    return res;
  }
  function reconcile(preferred) {
    var boardEl = document.getElementById('single-player-board');
    if (!boardEl) {
      sp.attached = false; sp.boardRef = null; sp.gridRef = null;
      return null;
    }
    if (sp.boardRef !== boardEl) observeBoard(boardEl);
    var scan = scanDom();
    if (scan.grid !== sp.gridRef) {
      if (sp.gridRef !== null) {
        sp.resets++;
        pushEvent('board_rebuilt', { movesBefore: sp.moves.length });
      }
      sp.gridRef = scan.grid;
      sp.moves = [];
      sp.orderInferred = false;
    }
    if (!scan.ok) { sp.lastReconcile = Date.now(); return scan; }
    var i, m;
    var kept = [];
    for (i = 0; i < sp.moves.length; i++) {
      m = sp.moves[i];
      if (scan.board[m.row][m.col] === m.stone) kept.push(m);
      else pushEvent('move_pruned', { row: m.row, col: m.col, stone: m.stone });
    }
    sp.moves = kept;
    var seen = {};
    for (i = 0; i < kept.length; i++) seen[kept[i].row + ',' + kept[i].col] = true;
    var add = function (r, c, s, via) {
      if (!(r >= 0 && r < 15 && c >= 0 && c < 15)) return;
      if (seen[r + ',' + c]) return;
      if (scan.board[r][c] !== s) return;
      sp.moves.push({ row: r, col: c, stone: s, t: Date.now(), via: via });
      seen[r + ',' + c] = true;
      pushEvent('move_added', { row: r, col: c, stone: s, via: via });
    };
    preferred = preferred || [];
    for (i = 0; i < preferred.length; i++) {
      m = preferred[i];
      add(m.row, m.col, m.stone, 'mutation');
    }
    var leftovers = [];
    for (var r = 0; r < 15; r++) {
      for (var c = 0; c < 15; c++) {
        var v = scan.board[r][c];
        if (v && !seen[r + ',' + c]) leftovers.push([r, c, v]);
      }
    }
    if (leftovers.length) {
      sp.orderInferred = true;
      sp.anomalies += leftovers.length;
      for (i = 0; i < leftovers.length; i++) add(leftovers[i][0], leftovers[i][1], leftovers[i][2], 'dom_scan');
      pushEvent('order_inferred', { count: leftovers.length });
    }
    sp.lastReconcile = Date.now();
    return scan;
  }
  function onMutations(records) {
    var preferred = [];
    for (var i = 0; i < records.length; i++) {
      var added = records[i].addedNodes;
      for (var j = 0; j < added.length; j++) collectStones(added[j], preferred);
    }
    try {
      reconcile(preferred);
    } catch (e) {
      sp.anomalies++;
      pushEvent('reconcile_error', { message: String((e && e.message) || e) });
    }
  }
  function observeBoard(boardEl) {
    if (sp.observer) { try { sp.observer.disconnect(); } catch (e) {} }
    sp.observer = new MutationObserver(onMutations);
    sp.observer.observe(boardEl, { childList: true, subtree: true });
    sp.boardRef = boardEl;
    sp.gridRef = null;
    sp.moves = [];
    sp.orderInferred = false;
    sp.attached = true;
    sp.attachedAt = Date.now();
  }
  function tryAttach() {
    var boardEl = document.getElementById('single-player-board');
    if (!boardEl) return false;
    if (sp.boardRef === boardEl && sp.attached) return true;
    observeBoard(boardEl);
    pushEvent('attached', {});
    try { reconcile([]); } catch (e) { sp.anomalies++; }
    return true;
  }

  W.__spReconcile = function (preferred) { return reconcile(preferred || []); };
  W.__spScan = function () { return scanDom(); };
  W.__spDebug = function () {
    return {
      version: sp.version, installed: !!sp.installed, attached: !!sp.attached,
      attachedAt: sp.attachedAt, installedAt: sp.installedAt, grid_initialized: !!sp.gridRef,
      moves: (sp.moves || []).map(function (m) { return [m.row, m.col, m.stone]; }),
      order_inferred: !!sp.orderInferred, resets: sp.resets, anomalies: sp.anomalies,
      seq: sp.seq, events: sp.events.slice(-300), last_reconcile: sp.lastReconcile, url: sp.url
    };
  };

  sp.timer = setInterval(function () { try { tryAttach(); } catch (e) {} }, 60);
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { try { tryAttach(); } catch (e) {} });
  } else {
    tryAttach();
  }
})();
"""

SNAP_JS = r"""
() => {
  try { if (typeof window.__spReconcile === 'function') window.__spReconcile([]); } catch (e) {}
  function q(sel) { return document.querySelector(sel); }
  function visible(el) {
    if (!el) return false;
    if (el.classList && el.classList.contains('hidden')) return false;
    try {
      var cs = getComputedStyle(el);
      return cs.display !== 'none' && cs.visibility !== 'hidden';
    } catch (e) { return false; }
  }
  var boardEl = q('#single-player-board');
  var cells = boardEl ? boardEl.querySelectorAll('.board-intersection') : [];
  var board = [];
  for (var r = 0; r < 15; r++) board.push([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
  var previews = [];
  for (var i = 0; i < cells.length; i++) {
    var cell = cells[i];
    var rr = parseInt(cell.getAttribute('data-row'), 10);
    var cc = parseInt(cell.getAttribute('data-col'), 10);
    if (!(rr >= 0 && rr < 15 && cc >= 0 && cc < 15)) continue;
    var st = cell.querySelector('.stone:not(.preview-stone)');
    if (st) {
      if (st.classList.contains('black-stone')) board[rr][cc] = 1;
      else if (st.classList.contains('white-stone')) board[rr][cc] = 2;
    }
    if (cell.querySelector('.preview-stone')) previews.push([rr, cc]);
  }
  var turnEl = q('#single-player-turn');
  var timerEl = q('#single-player-timer');
  var startOverlay = q('#single-player .game-start-overlay') || q('.game-start-overlay');
  var endOverlay = q('#single-player .game-end-overlay') || q('.game-end-overlay');
  var resultEl = q('#single-result-message');
  var diffEl = q('#difficulty');
  var sideActive = q('.side-choice-btn.active');
  var marker = q('#single-player-board .latest-move-marker');
  var markerCell = null;
  if (marker) {
    var p = marker;
    while (p && p !== document) {
      if (p.classList && p.classList.contains('board-intersection')) {
        markerCell = [parseInt(p.getAttribute('data-row'), 10), parseInt(p.getAttribute('data-col'), 10)];
        break;
      }
      p = p.parentElement;
    }
  }
  var bodyText = '';
  try { bodyText = (document.body && document.body.innerText ? document.body.innerText : '').slice(0, 600); } catch (e) {}
  var sp = window.__sp || null;
  var hook = null;
  if (sp) {
    hook = {
      installed: !!sp.installed, attached: !!sp.attached, attachedAt: sp.attachedAt || 0,
      grid: !!sp.gridRef, resets: sp.resets || 0, anomalies: sp.anomalies || 0, seq: sp.seq || 0,
      orderInferred: !!sp.orderInferred,
      moves: (sp.moves || []).map(function (m) { return [m.row, m.col, m.stone]; })
    };
  }
  var activeSide = null;
  if (sideActive) activeSide = sideActive.getAttribute('data-side');
  return {
    href: String(location.href), title: String(document.title || ''), ready_state: String(document.readyState || ''),
    board_present: !!boardEl, board_count: cells.length,
    board_class: boardEl ? String(boardEl.className || '') : null,
    board: board, previews: previews, marker_cell: markerCell,
    turn_text: turnEl ? String(turnEl.textContent || '').trim() : null,
    turn_class: turnEl ? String(turnEl.className || '') : null,
    timer_text: timerEl ? String(timerEl.textContent || '').trim() : null,
    start_overlay_visible: visible(startOverlay),
    end_overlay_visible: visible(endOverlay),
    end_overlay_class: endOverlay ? String(endOverlay.className || '') : null,
    result_text: resultEl ? String(resultEl.textContent || '').trim() : null,
    result_display: resultEl ? String(resultEl.style.display || '') : null,
    difficulty: diffEl ? String(diffEl.value || '') : null,
    selected_side: activeSide,
    challenge_text: bodyText,
    hook: hook,
    ts: Date.now() / 1000.0
  };
}
"""

DEBUG_JS = "() => (typeof window.__spDebug === 'function' ? window.__spDebug() : null)"


# ---------------------------------------------------------------------------
# Pure helpers (unit-testable without a browser)
# ---------------------------------------------------------------------------
def _tokens(value: Any) -> set:
    return set(str(value or "").split())


def _valid_board(board: Any) -> bool:
    if not isinstance(board, list) or len(board) != BOARD_SIZE:
        return False
    for row in board:
        if not isinstance(row, list) or len(row) != BOARD_SIZE:
            return False
        for v in row:
            if v not in (EMPTY, BLACK, WHITE):
                return False
    return True


def _moves_to_board(moves: Sequence[Sequence[int]]) -> Optional[List[List[int]]]:
    board = [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)]
    for m in moves:
        try:
            r, c, s = int(m[0]), int(m[1]), int(m[2])
        except Exception:
            return None
        if not (0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE) or s not in (BLACK, WHITE):
            return None
        if board[r][c] != EMPTY:
            return None
        board[r][c] = s
    return board


def _clean_hook_moves(raw_moves: Any) -> List[Tuple[int, int, int]]:
    out: List[Tuple[int, int, int]] = []
    seen = set()
    if not isinstance(raw_moves, list):
        return out
    for m in raw_moves:
        try:
            r, c, s = int(m[0]), int(m[1]), int(m[2])
        except Exception:
            continue
        if not (0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE) or s not in (BLACK, WHITE):
            continue
        if (r, c) in seen:
            continue
        seen.add((r, c))
        out.append((r, c, s))
    return out


def _row_major_moves(board: Sequence[Sequence[int]]) -> List[Tuple[int, int, int]]:
    out: List[Tuple[int, int, int]] = []
    for r in range(BOARD_SIZE):
        for c in range(BOARD_SIZE):
            v = int(board[r][c])
            if v in (BLACK, WHITE):
                out.append((r, c, v))
    return out


def _parse_result(text: Optional[str]) -> Optional[str]:
    """Map the localised result banner to win/lose/draw/unknown (player perspective)."""
    if not text:
        return None
    t = text.strip().lower()
    if any(k in t for k in ("draw", "平局", "和棋", "和局", "引き分け", "무승부", "nul", "remis", "empate", "pareggio", "patt", "empate")):
        return "draw"
    if any(k in t for k in ("lose", "lost", "defeat", "你输了", "你輸了", "你败", "你敗", "失败", "失敗", "負け", "패배", "perdu", "verloren", "perdiste", "perso", "sconfitta", "przegra")):
        return "lose"
    if any(k in t for k in ("win", "won", "victory", "你赢了", "你贏了", "获胜", "獲勝", "胜利", "勝利", "你胜", "你勝", "赢了", "贏了", "勝ち", "승리", "gagné", "gewonnen", "ganaste", "vinto", "venceu", "wygra")):
        return "win"
    return "unknown"


def derive_snapshot(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Turn the raw DOM/hook reading into the adapter snapshot contract."""
    raw = raw or {}
    hook = raw.get("hook") or {}
    board = raw.get("board")
    board_ok = _valid_board(board)
    board_count = int(raw.get("board_count") or 0)
    title = str(raw.get("title") or "")
    body = str(raw.get("challenge_text") or "")
    challenge = bool(_CHALLENGE_RE.search(title + " " + body)) and board_count < BOARD_SIZE * BOARD_SIZE

    turn_text = raw.get("turn_text")
    if isinstance(turn_text, str):
        turn_text = turn_text.strip() or None
    turn_class = str(raw.get("turn_class") or "")
    turn_tokens = _tokens(turn_class)

    if "player-turn" in turn_tokens:
        turn_state = "player"
    elif "ai-turn" in turn_tokens:
        turn_state = "ai"
    elif not turn_text:
        turn_state = "unknown"
    else:
        low = turn_text.strip().lower()
        if any(low == s or low.startswith(s) for s in _IDLE_TEXTS):
            turn_state = "idle"
        elif _AI_TURN_RE.search(turn_text):
            turn_state = "ai"
        elif _PLAYER_TURN_RE.search(turn_text):
            turn_state = "player"
        else:
            turn_state = "unknown"

    board_tokens = _tokens(raw.get("board_class"))
    board_color: Optional[str] = None
    if "player-black" in board_tokens:
        board_color = "black"
    elif "player-white" in board_tokens:
        board_color = "white"
    selected_side = raw.get("selected_side")
    if selected_side not in SIDES:
        selected_side = None

    end_class = raw.get("end_overlay_class")
    end_tokens = _tokens(end_class)
    end_shown = bool(end_class) and ("hidden" not in end_tokens)  # includes overlay-hidden (collapsed)
    ended = end_shown and turn_state not in ("player", "ai")

    ready_board = board_ok and board_count == BOARD_SIZE * BOARD_SIZE
    in_game = bool(ready_board and turn_state in ("player", "ai") and not ended)

    if in_game or ended:
        my_color = board_color or selected_side
    else:
        my_color = selected_side or board_color
    my_color = my_color if my_color in SIDES else None

    # ---- moves: prefer the MutationObserver order, cross-check against the DOM board
    hook_moves = _clean_hook_moves(hook.get("moves"))
    moves_inferred = False
    board_mismatch = False
    moves: List[Tuple[int, int, int]] = hook_moves
    if board_ok:
        dom_moves = _row_major_moves(board)
        rebuilt = _moves_to_board(hook_moves) if hook_moves else [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        consistent = rebuilt is not None and rebuilt == board
        if not consistent:
            board_mismatch = bool(hook_moves) or bool(dom_moves)
            moves = dom_moves
            moves_inferred = True
        elif hook_moves and not dom_moves:
            # moves recorded but DOM empty -> reconcile should have pruned; trust DOM
            moves = []
            moves_inferred = True
            board_mismatch = True
    elif hook_moves:
        # board not readable (challenge/loading) -> still expose hook moves
        moves = hook_moves
        moves_inferred = True

    previews = raw.get("previews")
    if not isinstance(previews, list):
        previews = []
    previews = [[int(p[0]), int(p[1])] for p in previews if isinstance(p, (list, tuple)) and len(p) == 2]

    last_move = None
    if moves:
        lr, lc, ls = moves[-1]
        last_move = {"row": lr, "col": lc, "stone": ls}

    difficulty = raw.get("difficulty")
    difficulty = str(difficulty) if difficulty else None

    result_text = None
    result = None
    if ended:
        rt = raw.get("result_text")
        result_text = str(rt).strip() if rt else None
        outcome = _parse_result(result_text)
        winner = None
        loser = None
        if outcome == "win":
            winner, loser = "me", "ai"
        elif outcome == "lose":
            winner, loser = "ai", "me"
        result = {
            "outcome": outcome or "unknown",
            "winner": winner,
            "loser": loser,
            "text": result_text,
        }

    my_turn = bool(in_game and turn_state == "player" and my_color is not None)
    turn_consistent: Optional[bool] = None
    if in_game and my_color is not None:
        my_stone = BLACK if my_color == "black" else WHITE
        next_stone = BLACK if len(moves) % 2 == 0 else WHITE
        parity_says_my_turn = next_stone == my_stone
        turn_consistent = parity_says_my_turn == (turn_state == "player")

    if challenge:
        status = "challenge"
    elif not ready_board:
        status = "loading"
    elif in_game:
        status = "playing"
    elif ended:
        status = "ended"
    else:
        status = "idle"

    marker_cell = raw.get("marker_cell")
    if isinstance(marker_cell, (list, tuple)) and len(marker_cell) == 2:
        marker_cell = [int(marker_cell[0]), int(marker_cell[1])]
    else:
        marker_cell = None

    return {
        "in_game": in_game,
        "my_color": my_color,
        "my_turn": my_turn,
        "board": board if board_ok else [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)],
        "moves": moves,
        "status": status,
        "last_move": last_move,
        "difficulty": difficulty,
        "turn_text": turn_text,
        "turn_state": turn_state,
        "turn_class": turn_class,
        "turn_consistent": turn_consistent,
        "board_class": raw.get("board_class"),
        "board_color": board_color,
        "board_count": board_count,
        "selected_side": selected_side,
        "preview": previews,
        "provisional": bool(previews),
        "marker_cell": marker_cell,
        "moves_inferred": moves_inferred,
        "board_mismatch": board_mismatch,
        "ended": ended,
        "end_overlay_visible": bool(raw.get("end_overlay_visible")),
        "start_overlay_visible": bool(raw.get("start_overlay_visible")),
        "result": result,
        "result_text": result_text,
        "timer_text": raw.get("timer_text"),
        "hook_attached": bool(hook.get("attached")),
        "hook": hook,
        "url": raw.get("href"),
        "title": raw.get("title"),
        "ts": raw.get("ts"),
    }


# ---------------------------------------------------------------------------
# CDP helpers (same lane as site.py)
# ---------------------------------------------------------------------------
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
class SinglePlayerSite:
    """Browser adapter for gomoku.com's single-player (vs site AI) page."""

    def __init__(
        self,
        headless: bool = False,
        user_data_dir: Optional[str] = None,
        url: str = DEFAULT_URL,
        executable_path: Optional[str] = None,
        slow_mo: int = 0,
        mode: str = "auto",
        cdp_url: Optional[str] = None,
        debug_port: Optional[int] = None,
        ready_timeout: float = 30.0,
        *,
        attach_existing: bool = True,
        chrome_args: Optional[Sequence[str]] = None,
        nav_timeout: float = 45.0,
        start_timeout: float = 40.0,
        click_confirm_timeout: float = 0.8,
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
        self.start_timeout = float(start_timeout)
        self.click_confirm_timeout = float(click_confirm_timeout)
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
        self.last_start_info: Dict[str, Any] = {}
        self.last_click_info: Dict[str, Any] = {}
        self.active_mode: Optional[str] = None
        self.debug_port_used: Optional[int] = None

    # ------------------------------------------------------------------ dunder
    def __enter__(self) -> "SinglePlayerSite":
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
    def start(self) -> "SinglePlayerSite":
        """Launch the browser and register the board hook.  Idempotent."""
        if self._started:
            return self
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            lane = "cdp" if self.mode in ("auto", "cdp") else "playwright"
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
                    raise RuntimeError(f"debug port {port} is already in use by another Chrome; pass cdp_url or another port")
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
            page = pages[0] if pages else self._context.new_page()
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
        """Register :data:`HOOK_JS` for future documents and evaluate it now."""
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
        """Navigate to the single-player page and wait until board + hook are ready.

        Returns True when the real page is usable.  If Cloudflare shows its checkbox,
        returns False and leaves the browser open so a human can click it;
        ``wait_for_ready()`` can be called again afterwards.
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
                    reuse = bool(raw.get("board_present")) and int(raw.get("board_count") or 0) == BOARD_SIZE * BOARD_SIZE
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
                # Cloudflare's automatic reload can destroy the execution context right
                # while we evaluate; the init script is registered for the next document.
                self.log.debug("install_hooks after navigation transient failure: %r", exc)
        if not wait_ready:
            return True
        return self.wait_for_ready(self.ready_timeout if timeout is None else timeout)

    def wait_for_ready(self, timeout: Optional[float] = None, poll: float = 0.15) -> bool:
        """Wait until the real single-player page (225 intersections + hook) is present."""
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
                # "Execution context was destroyed": Cloudflare challenge reloading. Retry.
                last_exc = exc
                last_raw = {}
            hook = last_raw.get("hook") or {}
            if int(last_raw.get("board_count") or 0) == BOARD_SIZE * BOARD_SIZE and not hook.get("attached"):
                try:
                    self._page.evaluate(HOOK_JS)
                    last_raw = self._raw()
                    hook = last_raw.get("hook") or {}
                except Exception as exc:
                    last_exc = exc
            title = str(last_raw.get("title") or "")
            body = str(last_raw.get("challenge_text") or "")
            challenge = bool(_CHALLENGE_RE.search(title + " " + body)) and int(last_raw.get("board_count") or 0) < BOARD_SIZE * BOARD_SIZE
            if int(last_raw.get("board_count") or 0) == BOARD_SIZE * BOARD_SIZE and hook.get("attached") and hook.get("grid") and not challenge:
                self.last_open_info.update({
                    "url": last_raw.get("href"), "title": title,
                    "seconds": round(time.time() - t0, 2), "challenge": False,
                    "intersections": last_raw.get("board_count"),
                    "turn_text": last_raw.get("turn_text"), "turn_class": last_raw.get("turn_class"),
                    "difficulty": last_raw.get("difficulty"), "selected_side": last_raw.get("selected_side"),
                })
                self.last_error = None
                return True
            if time.time() >= deadline:
                self.last_open_info.update({
                    "url": last_raw.get("href"), "title": title,
                    "seconds": round(time.time() - t0, 2), "challenge": challenge,
                    "has_board": bool(last_raw.get("board_present")),
                    "intersections": int(last_raw.get("board_count") or 0),
                    "hook_attached": bool(hook.get("attached")), "hook_grid": bool(hook.get("grid")),
                })
                self.last_error = (
                    "cloudflare_challenge: page is showing the Turnstile verification checkbox; "
                    "solve it once in the visible Chrome window and call wait_for_ready() again"
                    if challenge else "single-player page did not become ready within %.1fs%s" % (
                        timeout, f" (last error: {last_exc!r})" if last_exc else "")
                )
                return False
            time.sleep(poll)

    # --------------------------------------------------------------- snapshot
    def snapshot(self) -> Dict[str, Any]:
        """Return the derived single-player snapshot (see module docstring)."""
        return derive_snapshot(self._raw())

    # ------------------------------------------------------------------ login
    def login_state(self) -> Dict[str, Any]:
        """Best-effort DOM check of whether the Chrome profile is logged in.

        The page shows ``.auth-buttons`` (登录/注册) for guests and hides them
        once a user is signed in.  The account name is read from common user
        menu selectors when present; it is informational only.
        """
        if self._page is None:
            return {"logged_in": False, "username": None, "error": "page not open"}
        js = r"""
        () => {
          const vis = (el) => {
            if (!el) return false;
            const s = getComputedStyle(el);
            const r = el.getBoundingClientRect();
            return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
          };
          const auth = document.querySelector('.auth-buttons');
          const loginBtn = document.querySelector('.login-btn');
          const signupBtn = document.querySelector('.signup-btn');
          const loggedOut = vis(auth) || vis(loginBtn) || vis(signupBtn);
          let name = null;
          const sels = ['.user-menu', '.user-profile', '.user-info', '.user-name',
                        '.username', '.account-name', '.user-dropdown', '.profile-name',
                        '.user-display-name'];
          for (const sel of sels) {
            const el = document.querySelector(sel);
            if (vis(el)) {
              const txt = (el.innerText || el.textContent || '').trim();
              if (txt) { name = txt.split('\n')[0].trim().slice(0, 40); break; }
            }
          }
          if (!name) {
            const cand = document.querySelector('.user-avatar, .avatar, .profile-avatar, .user-account');
            if (vis(cand)) {
              const txt = (cand.innerText || cand.textContent || '').trim();
              if (txt) name = txt.split('\n')[0].trim().slice(0, 40);
            }
          }
          return {logged_in: !loggedOut, username: name, url: location.href, title: document.title};
        }
        """
        try:
            res = self._page.evaluate(js)
            return res if isinstance(res, dict) else {"logged_in": False, "username": None}
        except Exception as exc:
            return {"logged_in": False, "username": None, "error": str(exc)}

    def wait_for_login(self, timeout: float = 60.0, poll: float = 0.5) -> Dict[str, Any]:
        """Wait up to ``timeout`` seconds for the user to sign in in this Chrome window."""
        deadline = time.time() + float(timeout)
        last: Dict[str, Any] = {"logged_in": False, "username": None}
        while True:
            last = self.login_state()
            if last.get("logged_in"):
                return {**last, "timed_out": False}
            if time.time() >= deadline:
                return {**last, "timed_out": True}
            time.sleep(max(0.05, float(poll)))

    def debug_state(self) -> Optional[Dict[str, Any]]:
        """Full ``window.__sp`` hook state including the event ring (for logs/probes)."""
        if self._page is None:
            return None
        return self._page.evaluate(DEBUG_JS)

    def wait_for(self, predicate: Any, timeout: float = 30.0, poll: float = 0.05) -> Dict[str, Any]:
        """Poll ``snapshot()`` until ``predicate(snap)`` is truthy or timeout; return last snapshot."""
        deadline = time.monotonic() + float(timeout)
        snap: Dict[str, Any] = {}
        while True:
            try:
                snap = self.snapshot()
                if predicate(snap):
                    return snap
            except Exception as exc:
                self.log.debug("wait_for snapshot failed: %r", exc)
            if time.monotonic() >= deadline:
                return snap
            time.sleep(poll)

    def wait_for_my_turn(self, timeout: float = 30.0, poll: float = 0.05) -> Dict[str, Any]:
        """Wait until it is our turn (or the game ended); return the last snapshot."""
        return self.wait_for(lambda s: bool(s.get("my_turn")) or s.get("status") in ("ended", "idle"), timeout, poll)

    # ------------------------------------------------------------- start game
    def start_game(self, difficulty: str = "extreme", side: str = "black", timeout: Optional[float] = None) -> bool:
        """Pick side + difficulty on the start screen and wait until the game is live.

        * side='black': returns True once ``in_game`` and it is our turn (empty board).
        * side='white': returns True once the AI has placed its first (black) stone and
          it is our turn.
        The board is rebuilt by ``startGame()``; the hook's ``resets`` counter must have
        advanced so a stale previous game can never be mistaken for the new one.
        """
        difficulty = str(difficulty or "").strip().lower()
        side = str(side or "").strip().lower()
        if difficulty not in DIFFICULTIES:
            raise ValueError(f"difficulty must be one of {DIFFICULTIES}, got {difficulty!r}")
        if side not in SIDES:
            raise ValueError(f"side must be one of {SIDES}, got {side!r}")
        if self._page is None:
            self.last_error = "start_game: no page (call start()/open() first)"
            return False
        timeout = self.start_timeout if timeout is None else float(timeout)
        t0 = time.time()
        self.last_error = None
        self.last_start_info = {"difficulty": difficulty, "side": side, "t0": t0}
        try:
            before = self.snapshot()
        except Exception as exc:
            self.last_error = f"start_game: snapshot failed: {exc!r}"
            return False
        if before.get("status") in ("challenge", "loading") or not before.get("hook_attached"):
            self.last_error = f"start_game: page not ready (status={before.get('status')}, hook={before.get('hook_attached')})"
            return False
        resets_before = int((before.get("hook") or {}).get("resets") or 0)
        try:
            res = self._page.evaluate(
                """(args) => {
                    const sideBtn = document.querySelector('.side-choice-btn[data-side="' + args.side + '"]');
                    if (!sideBtn) return {ok: false, reason: 'no_side_btn'};
                    sideBtn.click();
                    const active = document.querySelector('.side-choice-btn.active');
                    const activeSide = active ? active.getAttribute('data-side') : null;
                    if (activeSide !== args.side) return {ok: false, reason: 'side_not_selected', activeSide: activeSide};
                    const diffBtn = document.querySelector('.difficulty-start-btn[data-diff="' + args.diff + '"]');
                    if (!diffBtn) return {ok: false, reason: 'no_diff_btn'};
                    diffBtn.click();
                    const sel = document.getElementById('difficulty');
                    const turn = document.getElementById('single-player-turn');
                    const board = document.getElementById('single-player-board');
                    return {
                        ok: true, activeSide: activeSide,
                        difficulty: sel ? sel.value : null,
                        turn_class: turn ? turn.className : null,
                        turn_text: turn ? (turn.textContent || '').trim() : null,
                        board_class: board ? board.className : null,
                        start_overlay_hidden: !!(document.querySelector('#single-player .game-start-overlay') || document.querySelector('.game-start-overlay')) &&
                            (document.querySelector('#single-player .game-start-overlay') || document.querySelector('.game-start-overlay')).classList.contains('hidden')
                    };
                }""",
                {"diff": difficulty, "side": side},
            )
        except Exception as exc:
            self.last_error = f"start_game: click evaluate failed: {exc!r}"
            return False
        self.last_start_info["click"] = res
        if not res or not res.get("ok"):
            self.last_error = f"start_game: page refused start click: {res}"
            return False
        if res.get("difficulty") != difficulty:
            self.last_error = f"start_game: difficulty selector is {res.get('difficulty')!r}, expected {difficulty!r}"
            return False

        deadline = time.monotonic() + timeout
        snap: Dict[str, Any] = {}
        while True:
            try:
                snap = self.snapshot()
            except Exception as exc:
                self.last_error = f"start_game: snapshot failed while waiting: {exc!r}"
                time.sleep(0.05)
                if time.monotonic() >= deadline:
                    return False
                continue
            hook = snap.get("hook") or {}
            resets_now = int(hook.get("resets") or 0)
            fresh = resets_now > resets_before
            moves = snap.get("moves") or []
            if snap.get("status") == "playing" and fresh and snap.get("difficulty") == difficulty and snap.get("my_color") == side:
                if side == "black":
                    if snap.get("my_turn") and len(moves) == 0:
                        break
                else:
                    if snap.get("my_turn") and len(moves) >= 1 and moves[0][2] == BLACK:
                        break
            if time.monotonic() >= deadline:
                self.last_start_info.update({
                    "ok": False, "elapsed_s": round(time.time() - t0, 2), "resets_before": resets_before,
                    "last": {k: snap.get(k) for k in ("status", "in_game", "my_color", "my_turn", "difficulty", "turn_text", "turn_class", "moves")},
                })
                self.last_error = (
                    "start_game: game did not start within %.1fs (status=%s in_game=%s my_color=%s my_turn=%s moves=%d resets=%s->%s)"
                    % (timeout, snap.get("status"), snap.get("in_game"), snap.get("my_color"), snap.get("my_turn"),
                       len(moves), resets_before, resets_now)
                )
                return False
            time.sleep(0.05)
        self.last_start_info.update({
            "ok": True, "elapsed_s": round(time.time() - t0, 2), "resets_before": resets_before,
            "resets_after": int((snap.get("hook") or {}).get("resets") or 0),
            "moves": len(snap.get("moves") or []), "my_color": snap.get("my_color"),
            "turn_text": snap.get("turn_text"), "turn_class": snap.get("turn_class"),
        })
        # A new game must never be blocked by the duplicate-click guard of the previous one.
        self._last_click = None
        self.log.info("single-player game started: difficulty=%s side=%s in %.2fs (moves=%d turn=%r)",
                      difficulty, side, time.time() - t0, len(snap.get("moves") or []), snap.get("turn_text"))
        return True

    def restart(self, difficulty: Optional[str] = None, side: Optional[str] = None, timeout: Optional[float] = None) -> bool:
        """Start a fresh game with the same (or given) difficulty/side via the start buttons.

        ``#single-restart`` is intentionally not clicked: it goes through a rewarded-ad
        gate.  ``startGame()`` itself rebuilds the board and hides the end overlay.
        """
        try:
            snap = self.snapshot()
        except Exception as exc:
            self.last_error = f"restart: snapshot failed: {exc!r}"
            return False
        diff = difficulty or snap.get("difficulty") or "extreme"
        sd = side or snap.get("board_color") or snap.get("my_color") or "black"
        return self.start_game(diff, sd, timeout=timeout)

    # ------------------------------------------------------------- gameplay
    def click_cell(self, row: int, col: int) -> bool:
        """Click an empty intersection with the page's own click handler.

        Refuses (returns False, ``last_error`` set) when: out of range, not in an active
        game, not our turn, cell occupied in snapshot/DOM, a preview stone is pending
        (anywhere on the board), the start/end overlay is in the way, or the same click
        was just dispatched for the same move count.  On success returns True after
        ``element.click()`` was dispatched and (best effort) confirmed by a move/turn
        change within ``click_confirm_timeout``; details in ``last_click_info``.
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
        if snap.get("my_color") is None:
            self.last_error = "click_cell: my colour unknown"
            return False
        if not snap.get("my_turn"):
            self.last_error = (
                f"click_cell: not my turn (turn_state={snap.get('turn_state')}, turn_text={snap.get('turn_text')!r}, "
                f"my_color={snap.get('my_color')})"
            )
            return False
        if snap.get("provisional"):
            self.last_error = f"click_cell: preview stone pending at {snap.get('preview')}"
            return False
        board = snap.get("board") or []
        try:
            if int(board[row][col]) != EMPTY:
                self.last_error = f"click_cell: cell {(row, col)} is occupied"
                return False
        except Exception:
            self.last_error = "click_cell: snapshot board malformed"
            return False
        before_moves = len(snap.get("moves") or [])
        cur_resets = int((snap.get("hook") or {}).get("resets") or 0)
        now = time.monotonic()
        lc = self._last_click
        if (lc and lc["row"] == row and lc["col"] == col and lc["moves"] == before_moves
                and lc.get("resets") == cur_resets and (now - lc["t"]) < 1.5):
            self.last_error = f"click_cell: duplicate click at {(row, col)} suppressed"
            return False
        try:
            res = self._page.evaluate(
                """(args) => {
                    const board = document.querySelector('#single-player-board');
                    if (!board) return {ok: false, reason: 'no_board'};
                    if (!board.querySelector('.board-grid-container')) return {ok: false, reason: 'no_grid'};
                    const cell = board.querySelector('.board-intersection[data-row="' + args.row + '"][data-col="' + args.col + '"]');
                    if (!cell) return {ok: false, reason: 'no_cell'};
                    const cs = getComputedStyle(cell);
                    if (cs.pointerEvents === 'none' || cs.display === 'none' || cs.visibility === 'hidden') return {ok: false, reason: 'not_clickable'};
                    const stones = cell.querySelectorAll('.stone');
                    for (const st of stones) {
                        if (st.classList.contains('preview-stone')) return {ok: false, reason: 'preview_pending'};
                    }
                    if (stones.length > 0) return {ok: false, reason: 'occupied_dom'};
                    if (board.querySelector('.preview-stone')) return {ok: false, reason: 'preview_elsewhere'};
                    const so = document.querySelector('#single-player .game-start-overlay') || document.querySelector('.game-start-overlay');
                    if (so && !so.classList.contains('hidden') && getComputedStyle(so).display !== 'none') return {ok: false, reason: 'start_overlay_visible'};
                    const eo = document.querySelector('#single-player .game-end-overlay') || document.querySelector('.game-end-overlay');
                    if (eo && !eo.classList.contains('hidden') && getComputedStyle(eo).display !== 'none') return {ok: false, reason: 'end_overlay_visible'};
                    const turn = document.getElementById('single-player-turn');
                    const tc = turn ? (' ' + turn.className + ' ') : '';
                    if (tc.indexOf(' player-turn ') < 0) return {ok: false, reason: 'page_not_player_turn', turn_class: turn ? turn.className : null};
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
        self._last_click = {"row": row, "col": col, "t": time.monotonic(), "moves": before_moves, "resets": cur_resets}
        self.last_error = None
        t_click = time.monotonic()
        confirmed = False
        after: Dict[str, Any] = {}
        deadline = t_click + max(0.0, self.click_confirm_timeout)
        while True:
            try:
                after = self.snapshot()
            except Exception:
                after = {}
            moves_after = len(after.get("moves") or [])
            if moves_after > before_moves or after.get("turn_state") != "player" or after.get("status") == "ended":
                confirmed = True
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        self.last_click_info = {
            "row": row, "col": col, "dispatched": True, "confirmed": confirmed,
            "elapsed_s": round(time.monotonic() - t_click, 3), "moves_before": before_moves,
            "moves_after": len(after.get("moves") or []), "turn_state_after": after.get("turn_state"),
            "last_move": after.get("last_move"),
        }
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
