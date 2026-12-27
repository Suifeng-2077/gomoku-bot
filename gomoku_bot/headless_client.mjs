#!/usr/bin/env node
/**
 * headless_client.mjs — gomoku.com private-room client without a browser.
 *
 * Node 22+ only (global WebSocket), zero third-party dependencies, no DSH runtime.
 *
 * Protocol logic (Engine.IO v4 over WebSocket + Socket.IO event names, payloads,
 * reconnect/resume handling and state machine) is adapted from the single-file
 * plugin anxi78/dsh-gomoku (index.js), which is distributed under the MIT License:
 *
 *   MIT License
 *
 *   Copyright (c) 2026 anxi78
 *
 *   Permission is hereby granted, free of charge, to any person obtaining a copy
 *   of this software and associated documentation files (the "Software"), to deal
 *   in the Software without restriction, including without limitation the rights
 *   to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 *   copies of the Software, and to permit persons to whom the Software is
 *   furnished to do so, subject to the following conditions:
 *
 *   The above copyright notice and this permission notice shall be included in all
 *   copies or substantial portions of the Software.
 *
 *   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 *   IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 *   FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 *   AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 *   LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 *   OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 *   SOFTWARE.
 *
 * Source: https://github.com/anxi78/dsh-gomoku
 *
 * What this file adds on top of the reference logic:
 *   - a standalone `GomokuHeadlessClient` class (no Cordis/DSH context, no tools);
 *   - a JSON-lines bridge on stdin/stdout (`serve`, the default subcommand) so a
 *     Python test driver can own one Node process per player;
 *   - structured move results, move history, event stream and optional raw-frame
 *     tracing to a log file (`--log-file`, `--trace`).
 *
 * Usage:
 *   node gomoku_bot/headless_client.mjs --nickname Alice --log-file logs/headless_a.log --trace
 *   then write one JSON object per line on stdin:
 *     {"id":1,"method":"create_room","params":{"nickname":"Alice"}}
 *     {"id":2,"method":"state","params":{}}
 *     {"id":3,"method":"move","params":{"row":7,"col":7}}
 *     {"id":4,"method":"rematch","params":{}}
 *     {"id":5,"method":"leave","params":{}}
 *     {"id":6,"method":"shutdown","params":{}}
 *   stdout carries only JSON lines:
 *     {"type":"ready",...}
 *     {"type":"event","event":"game-start","data":{...},"state":{...},"seq":1,"ts":...}
 *     {"type":"response","id":1,"ok":true,"result":{...}}
 *   Methods: ping, parse_invite, build_invite, payload_preview, create_room,
 *            join_room, join_public, cancel_queue, state, move, resign,
 *            rematch, leave, shutdown.
 *
 * Programmatic:
 *   import { GomokuHeadlessClient } from './gomoku_bot/headless_client.mjs'
 *   const c = new GomokuHeadlessClient({ nickname: 'Alice' })
 *   const room = await c.createRoom()            // { roomId, token, inviteUrl, state }
 *   await c.joinRoom({ inviteUrl, nickname: 'Bob' })
 *   const q = await c.joinPublic('Alice')        // public queue / instant match
 *   await c.cancelQueue()                        // leave-room + disconnect, never moves
 *   await c.move(7, 7); await c.rematch(); await c.leave()
 */

import { randomUUID } from 'node:crypto'
import { appendFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import readline from 'node:readline'
import { pathToFileURL } from 'node:url'

export const BOARD_SIZE = 15
export const EMPTY = 0
export const BLACK = 1
export const WHITE = 2
export const SITE_ORIGIN = 'https://gomoku.com'
export const WS_URL = 'wss://gomoku.com/socket.io/?EIO=4&transport=websocket'
export const DEFAULT_NICKNAME = 'HeadlessBot'
export const PROTOCOL_VERSION = 1

const AUTH_INFO = Object.freeze({
  isAuthenticated: false,
  realUsername: null,
  hasAvatar: false,
  avatarUrl: null,
  isProfilePublic: false,
  clientDeviceType: 'Desktop',
})

/** `join-game` payload for private rooms (create when roomId/accessToken are null). */
export function buildPrivateJoinPayload(nickname, roomId = null, accessToken = null) {
  return {
    playerName: nickname,
    isPrivate: true,
    roomId: roomId ?? null,
    accessToken: accessToken ?? null,
    authInfo: AUTH_INFO,
    spectateEnabled: false,
    gameMode: 'gomoku',
    assistedMode: null,
  }
}

/** `join-game` payload for public matchmaking (online.js joinGame() with isPrivate=false). */
export function buildPublicJoinPayload(nickname) {
  return {
    playerName: nickname,
    isPrivate: false,
    roomId: null,
    accessToken: null,
    authInfo: AUTH_INFO,
    spectateEnabled: false,
    gameMode: 'gomoku',
    assistedMode: null,
  }
}

// --------------------------------------------------------------------- helpers

function makeError(message, code = 'ERROR', data = undefined) {
  const error = new Error(message)
  error.code = code
  if (data !== undefined) error.data = data
  return error
}

function errorText(error) {
  return error instanceof Error ? error.message : String(error)
}

function safeJson(value) {
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

export function normalizeNickname(input) {
  let nickname = typeof input === 'string' ? input.trim() : ''
  if (nickname === '') nickname = DEFAULT_NICKNAME
  if (nickname.length > 20) throw makeError('nickname 必须是 1 到 20 个字符', 'INVALID_NICKNAME')
  return nickname
}

export function emptyBoard() {
  return Array.from({ length: BOARD_SIZE }, () => Array(BOARD_SIZE).fill(EMPTY))
}

export function normalizeBoard(input) {
  const board = emptyBoard()
  if (!Array.isArray(input)) return board
  for (let r = 0; r < BOARD_SIZE; r++) {
    const row = Array.isArray(input[r]) ? input[r] : []
    for (let c = 0; c < BOARD_SIZE; c++) {
      const value = Number(row[c])
      board[r][c] = value === BLACK || value === WHITE ? value : EMPTY
    }
  }
  return board
}

export function countStones(board) {
  let n = 0
  for (const row of board) for (const cell of row) if (cell !== EMPTY) n++
  return n
}

export function validCell(row, col) {
  return Number.isInteger(row) && Number.isInteger(col)
    && row >= 0 && row < BOARD_SIZE && col >= 0 && col < BOARD_SIZE
}

function validMove(move) {
  return move !== null && typeof move === 'object' && validCell(move.row, move.col)
}

function colorZh(color) {
  if (color === 'black') return '黑'
  if (color === 'white') return '白'
  return color || '未知'
}

export function boardRows(board) {
  return board.map(row => row.map(cell => (cell === BLACK ? 'X' : cell === WHITE ? 'O' : '.')).join(''))
}

export function stonesList(board) {
  const stones = []
  for (let r = 0; r < BOARD_SIZE; r++) {
    for (let c = 0; c < BOARD_SIZE; c++) {
      const cell = board[r][c]
      if (cell === EMPTY) continue
      stones.push({ row: r, col: c, color: cell === BLACK ? 'black' : 'white', stone: cell })
    }
  }
  return stones
}

export function inviteUrl(roomId, token, origin = SITE_ORIGIN) {
  return `${origin}/zh-cn/online-battle/?room=${encodeURIComponent(roomId)}&token=${encodeURIComponent(token)}`
}

/** Extract room and token from a full invite URL, a query string, or a bare room code. */
export function parseInvite(raw) {
  const text = typeof raw === 'string' ? raw.trim() : ''
  if (text === '') return { roomId: '', token: '' }
  try {
    const url = new URL(text)
    const roomId = url.searchParams.get('room') || ''
    const token = url.searchParams.get('token') || ''
    if (roomId || token) return { roomId, token }
  } catch { /* not an absolute URL; fall through */ }
  const queryAt = text.indexOf('?')
  const query = (queryAt >= 0 ? text.slice(queryAt + 1) : text).split('#')[0]
  if (query.includes('=')) {
    const params = new URLSearchParams(query)
    return { roomId: params.get('room') || '', token: params.get('token') || '' }
  }
  if (/^[A-Za-z0-9_-]+$/.test(text)) return { roomId: text, token: '' }
  return { roomId: '', token: '' }
}

function resultText(outcome, data) {
  const reason = data && typeof data.reason === 'string' && data.reason ? `（${data.reason}）` : ''
  if (outcome === 'win') return `你赢了${reason}`
  if (outcome === 'lose') return `你输了${reason}`
  if (outcome === 'draw') return '平局'
  if (outcome === 'gone') return '对局已结束或房间已回收'
  return `对局结束${reason}`
}

function classifyRoomError(message) {
  const m = String(message ?? '')
  if (m === 'rate_limit_exceeded') return 'RATE_LIMITED'
  if (m === 'duplicate_name') return 'DUPLICATE_NAME'
  if (m === 'temporarily_blocked') return 'TEMP_BLOCKED'
  if (m === 'too_many_battles') return 'TOO_MANY_BATTLES'
  if (/invalid access token/i.test(m)) return 'INVALID_TOKEN'
  if (/room not found|not private|no longer exists/i.test(m)) return 'ROOM_NOT_FOUND'
  if (/full/i.test(m)) return 'ROOM_FULL'
  return 'ROOM_ERROR'
}

/** Timestamped logger: stderr always, optional log file, optional raw-frame tracing. */
export function createLogger({ logFile = null, trace = false } = {}) {
  if (logFile) {
    try {
      writeFileSync(logFile, '')
    } catch { /* best effort */ }
  }
  function write(level, args) {
    const line = `[${new Date().toISOString()}] [${level}] ${args.map(a => (typeof a === 'string' ? a : safeJson(a))).join(' ')}`
    try { process.stderr.write(`${line}\n`) } catch { /* ignore */ }
    if (logFile) {
      try { appendFileSync(logFile, `${line}\n`) } catch { /* ignore */ }
    }
  }
  return {
    logFile,
    info: (...a) => write('INFO', a),
    warn: (...a) => write('WARN', a),
    error: (...a) => write('ERROR', a),
    trace: (...a) => { if (trace) write('TRACE', a) },
    raw: (...a) => { if (trace) write('RAW', a) },
  }
}

// --------------------------------------------------------------------- client

export class GomokuHeadlessClient {
  constructor(options = {}) {
    this.nickname = normalizeNickname(options.nickname ?? DEFAULT_NICKNAME)
    this.wsUrl = options.wsUrl ?? WS_URL
    this.origin = options.origin ?? SITE_ORIGIN
    this.logger = options.logger ?? createLogger()
    this.connectTimeoutMs = options.connectTimeoutMs ?? 15000
    this.autoReconnect = options.autoReconnect !== false
    this.heartbeatMs = options.heartbeatMs ?? 15000
    this.guestId = `g_${randomUUID()}`
    this.wsImpl = options.WebSocket ?? (typeof globalThis.WebSocket === 'function' ? globalThis.WebSocket : undefined)

    this.ws = null
    this.connected = false
    this.socketId = null
    this.connectPromise = null
    this.connectResolve = null
    this.connectReject = null
    this.connectTimer = null
    this.manualClose = false
    this.disposed = false
    this.reconnectTimer = null
    this.reconnectAttempts = 0
    this.needsRejoin = false
    this.heartbeatTimer = null
    this.room = null
    this.pending = Object.create(null)
    this.listeners = new Set()
    this.gameSeq = 0
    this.eventSeq = 0
    this.lastRoomError = null
    this.lastCloseInfo = null
    this.startedAt = Date.now()
    this._rxChain = Promise.resolve()
  }

  // ------------------------------------------------------------- event stream

  /** Subscribe to every event record: {type:'event', event, data, state, seq, ts}. */
  on(listener) {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  _emit(event, data) {
    const record = {
      type: 'event',
      event,
      data: data === undefined ? null : data,
      state: this.stateValue(),
      seq: ++this.eventSeq,
      ts: Date.now(),
    }
    for (const listener of this.listeners) {
      try { listener(record) } catch (error) { this.logger.warn('listener failed', errorText(error)) }
    }
    return record
  }

  // ---------------------------------------------------------------- transport

  _rejectConnect(error) {
    if (this.connectTimer) {
      clearTimeout(this.connectTimer)
      this.connectTimer = null
    }
    const reject = this.connectReject
    this.connectResolve = null
    this.connectReject = null
    if (reject) reject(error)
  }

  _rawSend(packet) {
    try {
      if (this.ws && this.ws.readyState === 1) {
        this.ws.send(packet)
        return true
      }
    } catch { /* ignore */ }
    return false
  }

  _send(event, payload) {
    const packet = `42${JSON.stringify([event, payload])}`
    if (!this._rawSend(packet)) throw makeError('与 gomoku.com 的连接未就绪', 'NOT_CONNECTED')
    this.logger.raw('SEND', packet)
  }

  async connect() {
    if (this.connected && this.ws) return
    if (this.connectPromise) return this.connectPromise
    if (this.disposed) throw makeError('client 已关闭', 'DISPOSED')
    const WS = this.wsImpl
    if (typeof WS !== 'function') throw makeError('当前环境没有可用的 WebSocket 实现（需要 Node 22+）', 'NO_WEBSOCKET')
    this.manualClose = false
    this.connectPromise = new Promise((resolve, reject) => {
      this.connectResolve = resolve
      this.connectReject = reject
      let ws
      try {
        ws = new WS(this.wsUrl)
      } catch (error) {
        this.connectResolve = null
        this.connectReject = null
        reject(makeError(`连接 gomoku.com 失败: ${errorText(error)}`, 'CONNECT_FAILED'))
        return
      }
      this.ws = ws
      this.connected = false
      this.logger.info('connecting', { url: this.wsUrl })
      ws.addEventListener('open', () => { this.logger.trace('websocket open') })
      ws.addEventListener('message', (event) => {
        this._rxChain = this._rxChain
          .then(() => this._handleMessage(event.data))
          .catch(error => this.logger.warn('message handling failed', errorText(error)))
      })
      ws.addEventListener('error', (event) => {
        const detail = event?.message || event?.error?.message || 'websocket error'
        this.logger.warn('websocket error', detail)
        if (!this.connected) this._rejectConnect(makeError(`连接 gomoku.com 失败: ${detail}`, 'CONNECT_FAILED'))
      })
      ws.addEventListener('close', (event) => { this._handleSocketClosed(ws, event) })
      this.connectTimer = setTimeout(() => {
        this._rejectConnect(makeError('连接 gomoku.com 超时', 'CONNECT_TIMEOUT'))
        try { ws.close() } catch { /* ignore */ }
      }, this.connectTimeoutMs)
    }).finally(() => {
      this.connectPromise = null
    })
    return this.connectPromise
  }

  async _handleMessage(data) {
    let raw
    if (typeof data === 'string') raw = data
    else if (data instanceof ArrayBuffer) raw = Buffer.from(data).toString('utf8')
    else if (ArrayBuffer.isView(data)) raw = Buffer.from(data.buffer, data.byteOffset, data.byteLength).toString('utf8')
    else if (data && typeof data.text === 'function') raw = await data.text()
    else raw = String(data)
    if (raw === '') return
    this.logger.raw('RECV', raw)

    if (raw === '2') {
      this._rawSend('3')
      this.logger.raw('SEND', '3')
      return
    }
    if (raw[0] === '0') {
      // Engine.IO open packet -> open the default Socket.IO namespace as a guest.
      const packet = `40${JSON.stringify({ guestId: this.guestId, token: '', v: 2 })}`
      this._rawSend(packet)
      this.logger.raw('SEND', packet)
      return
    }
    if (raw.startsWith('40')) {
      let payload = {}
      try { payload = JSON.parse(raw.slice(2)) } catch { /* ignore */ }
      if (payload && typeof payload.sid === 'string') this.socketId = payload.sid
      this.connected = true
      this.reconnectAttempts = 0
      if (this.connectTimer) {
        clearTimeout(this.connectTimer)
        this.connectTimer = null
      }
      const resolve = this.connectResolve
      this.connectResolve = null
      this.connectReject = null
      if (resolve) resolve()
      this.logger.info('socket.io connected', { socketId: this.socketId })
      this._emit('connection', { state: 'connected', socketId: this.socketId })
      this._onSocketConnected()
      return
    }
    if (raw.startsWith('42')) {
      const match = /^42(\d*)(.*)$/s.exec(raw)
      if (!match) return
      const ackId = match[1]
      let payload
      try { payload = JSON.parse(match[2]) } catch { return }
      if (!Array.isArray(payload) || payload.length === 0) return
      const [event, ...args] = payload
      if (event === 'liveness-ping' && ackId !== '') {
        const ack = `43${ackId}[1]`
        this._rawSend(ack)
        this.logger.raw('SEND', ack)
      }
      this._handleEvent(String(event), args)
      return
    }
    if (raw.startsWith('41')) {
      this._handleSocketClosed(this.ws, { code: 1000, reason: 'server disconnect' })
      return
    }
    if (raw.startsWith('44')) {
      let message = 'Socket.IO 连接被拒绝'
      try {
        const parsed = JSON.parse(raw.slice(2))
        if (parsed && typeof parsed.message === 'string') message = parsed.message
      } catch { /* ignore */ }
      this._rejectConnect(makeError(message, 'SOCKET_REJECTED'))
    }
  }

  _onSocketConnected() {
    if (!this.needsRejoin || !this.room || this.room.left) return
    this.needsRejoin = false
    const r = this.room
    try {
      if (r.resumeToken) {
        this._send('join-game', {
          playerName: this.nickname,
          roomId: r.roomId,
          resumeToken: r.resumeToken,
          gameMode: 'gomoku',
        })
        this.logger.info('rejoin sent (resumeToken)', { roomId: r.roomId })
      } else if (r.roomId && r.accessToken) {
        this._send('join-game', this._joinGamePayload(r.roomId, r.accessToken))
        this.logger.info('rejoin sent (invite token)', { roomId: r.roomId })
      }
    } catch (error) {
      this.logger.warn('rejoin failed', errorText(error))
      this.needsRejoin = true
      this._scheduleReconnect()
    }
  }

  _handleSocketClosed(ws, event) {
    if (ws !== this.ws) return
    const previousSocketId = this.socketId
    this.ws = null
    this.connected = false
    this.socketId = null
    this._stopHeartbeat()
    if (this.connectTimer) {
      clearTimeout(this.connectTimer)
      this.connectTimer = null
    }
    const info = { code: event?.code ?? null, reason: event?.reason ?? '', previousSocketId }
    this.lastCloseInfo = info
    this.logger.info('socket closed', info)
    const error = makeError(`与 gomoku.com 的连接已断开 (code=${info.code}${info.reason ? `, reason=${info.reason}` : ''})`, 'DISCONNECTED')
    this._rejectConnect(error)
    this._rejectAllPending(error)
    if (this.disposed || this.manualClose) return
    const r = this.room
    if (!r || r.left) return
    r.reconnecting = true
    this.needsRejoin = true
    this._emit('connection', { state: 'disconnected', ...info })
    if (this.autoReconnect) this._scheduleReconnect()
  }

  _scheduleReconnect() {
    if (this.reconnectTimer || this.disposed || this.manualClose) return
    const delay = Math.min(10000, 1000 * (2 ** Math.min(this.reconnectAttempts, 4)))
    this.reconnectAttempts++
    this.logger.info('reconnect scheduled', { delayMs: delay, attempt: this.reconnectAttempts })
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      if (this.disposed || this.manualClose || !this.needsRejoin) return
      this._emit('connection', { state: 'reconnecting', attempt: this.reconnectAttempts })
      this.connect().catch((error) => {
        this.logger.warn('reconnect failed', errorText(error))
        this._scheduleReconnect()
      })
    }, delay)
  }

  _joinGamePayload(roomId, accessToken) {
    return buildPrivateJoinPayload(this.nickname, roomId, accessToken)
  }

  /** Public matchmaking payload (mirrors online.js joinGame() with isPrivate=false). */
  _publicGamePayload() {
    return buildPublicJoinPayload(this.nickname)
  }

  // ------------------------------------------------------------ pending waits

  _expect(name, timeoutMs, timeoutMessage) {
    if (this.pending[name]) throw makeError('已有操作正在进行，请稍候', 'BUSY')
    let entry
    const promise = new Promise((resolve, reject) => {
      entry = { resolve, reject, timer: null }
      this.pending[name] = entry
      entry.timer = setTimeout(() => {
        if (this.pending[name] === entry) {
          this.pending[name] = null
          reject(makeError(timeoutMessage, 'TIMEOUT'))
        }
      }, timeoutMs)
    })
    return promise
  }

  _settlePending(name, value, error) {
    const entry = this.pending[name]
    if (!entry) return false
    this.pending[name] = null
    clearTimeout(entry.timer)
    if (error) entry.reject(error)
    else entry.resolve(value)
    return true
  }

  _clearPending(name) {
    const entry = this.pending[name]
    if (!entry) return
    this.pending[name] = null
    clearTimeout(entry.timer)
  }

  _rejectAllPending(error) {
    for (const key of Object.keys(this.pending)) this._settlePending(key, undefined, error)
  }

  // --------------------------------------------------------------- room state

  _newRoomState(overrides = {}) {
    return {
      roomId: null,
      accessToken: null,
      inviteUrl: null,
      isCreator: false,
      isPublic: false,
      myColor: null,
      opponentName: null,
      opponentId: null,
      board: emptyBoard(),
      currentPlayer: 'black',
      moveNumber: 0,
      lastMove: null,
      moves: [],
      gameActive: false,
      gameStarted: false,
      ended: false,
      result: null,
      status: 'idle',
      resumeToken: null,
      left: false,
      opponentDisconnected: false,
      rematchRequestedBy: null,
      gameId: 0,
      reconnecting: false,
      ...overrides,
    }
  }

  /** Full local state snapshot (also used as the `state` field of event records). */
  stateValue() {
    const r = this.room
    const base = {
      ok: true,
      hasRoom: Boolean(r),
      connected: Boolean(this.connected),
      socketId: this.socketId ?? null,
      nickname: this.nickname,
      boardSize: BOARD_SIZE,
      lastRoomError: this.lastRoomError ?? null,
    }
    if (!r) {
      const board = emptyBoard()
      return {
        ...base,
        roomId: null,
        status: 'idle',
        isCreator: false,
        isPublic: false,
        queued: false,
        yourColor: null,
        playerColor: null,
        myColor: null,
        opponentName: null,
        opponentId: null,
        currentPlayer: null,
        turn: null,
        yourTurn: false,
        myTurn: false,
        moveNumber: 0,
        lastMove: null,
        moves: [],
        gameActive: false,
        gameStarted: false,
        ended: false,
        result: null,
        inviteUrl: null,
        rows: boardRows(board),
        board,
        stones: [],
        emptyCount: BOARD_SIZE * BOARD_SIZE,
        rematchRequestedBy: null,
        opponentDisconnected: false,
        gameId: 0,
        reconnecting: false,
        hasResumeToken: false,
      }
    }
    const stones = stonesList(r.board)
    const inGame = r.status === 'in_game'
    const gameActive = inGame ? true : Boolean(r.gameActive)
    const yourTurn = Boolean(gameActive && !r.ended && r.myColor && r.currentPlayer === r.myColor)
    const moves = r.moves.map(m => ({
      row: Number(m.row),
      col: Number(m.col),
      stone: Number(m.stone),
      color: m.color ?? null,
      playerId: m.playerId ?? null,
      byMe: Boolean(m.byMe),
      ts: m.ts ?? null,
    }))
    const result = r.result
      ? {
          outcome: r.result.outcome ?? null,
          winner: r.result.winner ?? null,
          loser: r.result.loser ?? null,
          type: r.result.type ?? null,
          reason: r.result.reason ?? null,
          text: r.result.text ?? null,
        }
      : null
    return {
      ...base,
      roomId: r.roomId ?? null,
      status: r.status ?? 'idle',
      isCreator: Boolean(r.isCreator),
      isPublic: Boolean(r.isPublic),
      queued: Boolean(r.isPublic && r.status === 'waiting' && !r.gameStarted),
      yourColor: r.myColor ?? null,
      playerColor: r.myColor ?? null,
      myColor: r.myColor ?? null,
      opponentName: r.opponentName ?? null,
      opponentId: r.opponentId ?? null,
      currentPlayer: r.currentPlayer ?? null,
      turn: r.currentPlayer ?? null,
      yourTurn,
      myTurn: yourTurn,
      moveNumber: Number.isFinite(r.moveNumber) ? r.moveNumber : 0,
      lastMove: r.lastMove ? { row: r.lastMove.row, col: r.lastMove.col } : null,
      moves,
      gameActive,
      gameStarted: Boolean(r.gameStarted),
      ended: Boolean(r.ended),
      result,
      inviteUrl: r.inviteUrl ?? null,
      rows: boardRows(r.board),
      board: r.board.map(row => row.slice()),
      stones,
      emptyCount: BOARD_SIZE * BOARD_SIZE - stones.length,
      rematchRequestedBy: r.rematchRequestedBy ?? null,
      opponentDisconnected: Boolean(r.opponentDisconnected),
      gameId: r.gameId,
      reconnecting: Boolean(r.reconnecting),
      hasResumeToken: Boolean(r.resumeToken),
    }
  }

  _buildResult(data) {
    const d = data && typeof data === 'object' ? data : {}
    let outcome = 'unknown'
    if (d.type === 'draw') outcome = 'draw'
    else if (d.winner === this.nickname) outcome = 'win'
    else if (d.loser === this.nickname) outcome = 'lose'
    else if (d.type === 'gone') outcome = 'gone'
    return {
      outcome,
      winner: typeof d.winner === 'string' ? d.winner : null,
      loser: typeof d.loser === 'string' ? d.loser : null,
      type: typeof d.type === 'string' ? d.type : null,
      reason: typeof d.reason === 'string' ? d.reason : null,
      text: resultText(outcome, d),
    }
  }

  // -------------------------------------------------------------- game events

  _handleEvent(event, args) {
    const data = args.length > 0 ? args[0] : undefined
    try {
      switch (event) {
        case 'room-joined': this._onRoomJoined(data); break
        case 'waiting-for-player': this._onWaitingForPlayer(); break
        case 'game-start': this._onGameStart(data); break
        case 'move-made': this._onMoveMade(data); break
        case 'turn-change': this._onTurnChange(data); break
        case 'game-end': this._onGameEnd(data); break
        case 'game-restart': this._onGameRestart(data); break
        case 'game-reset': this._onGameReset(); break
        case 'move-rejected': this._onMoveRejected(data); break
        case 'game-state-sync': this._onGameStateSync(data); break
        case 'room-error': this._onRoomError(data); break
        case 'name-validation-error': this._onNameValidationError(data); break
        case 'rematch-requested': this._onRematchRequested(data); break
        case 'rematch-pending': this._settlePending('rematch', { ok: true, status: 'requested', data }); break
        case 'rematch-declined':
          if (this.room) this.room.rematchRequestedBy = null
          this._settlePending('rematch', { ok: false, declined: true, data })
          break
        case 'rematch-expired': this._settlePending('rematch', { ok: false, expired: true, data }); break
        case 'rematch-error': this._settlePending('rematch', { ok: false, error: data }); break
        case 'player-disconnected': this._onPlayerDisconnected(data); break
        case 'player-reconnected': if (this.room) this.room.opponentDisconnected = false; break
        case 'resume-failed': this._onResumeFailed(data); break
        case 'spectate-consent-required': this._onSpectateConsent(data); break
        default:
          // chat-message, player-idle, rating-update, room-info, ... are still
          // forwarded to listeners via _emit below, just not interpreted.
          break
      }
    } catch (error) {
      this.logger.error('event handler failed', event, errorText(error))
    }
    this._emit(event, data)
  }

  _onRoomJoined(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    if (typeof d.roomId === 'string') r.roomId = d.roomId
    if (typeof d.isPrivate === 'boolean') r.isPublic = !d.isPrivate
    if (typeof d.accessToken === 'string' && d.accessToken) {
      r.accessToken = d.accessToken
      if (r.roomId) r.inviteUrl = inviteUrl(r.roomId, d.accessToken, this.origin)
    }
    if (!r.ended && !r.gameStarted) r.status = 'waiting'
    this._settlePending('create', { ok: true, data: d })
    this._settlePending('public', { ok: true, stage: 'room-joined', data: d })
  }

  _onWaitingForPlayer() {
    const r = this.room
    if (!r) return
    if (!r.gameStarted) r.status = 'waiting'
    this._settlePending('public', { ok: true, stage: 'waiting-for-player', data: null })
  }

  _onGameStart(data) {
    const d = data && typeof data === 'object' ? data : {}
    if (!this.room) this.room = this._newRoomState()
    const r = this.room
    if (typeof d.roomId === 'string') r.roomId = d.roomId
    if (typeof d.resumeToken === 'string' && d.resumeToken) r.resumeToken = d.resumeToken
    const players = Array.isArray(d.players) ? d.players : []
    const me = players.find(p => p && p.id === this.socketId) || players.find(p => p && p.name === this.nickname) || null
    const opp = players.find(p => p && p !== me) || null
    if (me) {
      if (me.color === 'black' || me.color === 'white') r.myColor = me.color
      if (typeof me.name === 'string' && me.name) r.playerName = me.name
    }
    if (opp) {
      r.opponentName = typeof opp.name === 'string' ? opp.name : null
      r.opponentId = typeof opp.id === 'string' ? opp.id : null
    }
    const isResume = d.resume === true
    if (!isResume) {
      r.board = Array.isArray(d.board) ? normalizeBoard(d.board) : emptyBoard()
      r.moveNumber = countStones(r.board)
      r.lastMove = null
      r.moves = []
      r.gameId = ++this.gameSeq
      r.ended = false
      r.result = null
      r.rematchRequestedBy = null
    } else {
      r.board = normalizeBoard(d.board)
      r.moveNumber = typeof d.moveCount === 'number' ? d.moveCount : countStones(r.board)
      r.lastMove = validMove(d.lastMove) ? { row: d.lastMove.row, col: d.lastMove.col } : null
      if (!r.gameId) r.gameId = ++this.gameSeq
    }
    r.currentPlayer = d.currentPlayer === 'white' ? 'white' : 'black'
    r.gameActive = true
    r.gameStarted = true
    r.ended = false
    r.status = 'in_game'
    r.reconnecting = false
    r.opponentDisconnected = false
    r.left = false
    this._startHeartbeat()
    this._settlePending('join', { ok: true, data: d })
    this._settlePending('public', { ok: true, stage: 'game-start', data: d })
    this._settlePending('rematch', { ok: true, status: 'started', data: d })
  }

  _onMoveMade(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    if (validCell(d.row, d.col)) {
      const stone = d.stoneType === BLACK || d.stoneType === WHITE ? d.stoneType : null
      const wasEmpty = r.board[d.row][d.col] === EMPTY
      if (stone !== null) r.board[d.row][d.col] = stone
      r.lastMove = { row: d.row, col: d.col }
      if (wasEmpty) {
        r.moveNumber = Math.max(r.moveNumber + 1, countStones(r.board))
        r.moves.push({
          row: d.row,
          col: d.col,
          stone: stone ?? EMPTY,
          color: stone === BLACK ? 'black' : stone === WHITE ? 'white' : null,
          playerId: typeof d.playerId === 'string' ? d.playerId : null,
          byMe: d.playerId === this.socketId,
          ts: Date.now(),
        })
      } else {
        r.moveNumber = Math.max(r.moveNumber, countStones(r.board))
      }
    }
    if (d.stoneType === BLACK) r.currentPlayer = 'white'
    else if (d.stoneType === WHITE) r.currentPlayer = 'black'
    else r.currentPlayer = r.currentPlayer === 'black' ? 'white' : 'black'
    if (d.playerId === this.socketId) {
      r.opponentDisconnected = false
      this._settlePending('move', { ok: true, data: d })
    }
  }

  _onTurnChange(data) {
    const r = this.room
    if (!r) return
    const next = typeof data === 'string' ? data : (data && typeof data.currentPlayer === 'string' ? data.currentPlayer : null)
    if (next !== 'black' && next !== 'white') return
    r.currentPlayer = next
  }

  _onGameEnd(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    r.gameActive = false
    r.ended = true
    r.status = 'ended'
    r.result = this._buildResult(d)
    this._stopHeartbeat()
    this._settlePending('move', { ok: false, ended: true, data: d })
    this._settlePending('resign', { ok: true, data: d })
  }

  _onGameRestart(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    const players = Array.isArray(d.players) ? d.players : []
    const me = players.find(p => p && p.id === this.socketId) || players.find(p => p && p.name === this.nickname) || null
    const opp = players.find(p => p && p !== me) || null
    if (me && (me.color === 'black' || me.color === 'white')) r.myColor = me.color
    if (opp) {
      r.opponentName = typeof opp.name === 'string' ? opp.name : null
      r.opponentId = typeof opp.id === 'string' ? opp.id : null
    }
    r.board = normalizeBoard(d.boardState ?? d.board)
    r.currentPlayer = d.currentPlayer === 'white' ? 'white' : 'black'
    r.moveNumber = countStones(r.board)
    r.lastMove = null
    r.moves = []
    r.gameActive = true
    r.gameStarted = true
    r.ended = false
    r.result = null
    r.status = 'in_game'
    r.rematchRequestedBy = null
    r.opponentDisconnected = false
    r.gameId = ++this.gameSeq
    if (typeof d.resumeToken === 'string' && d.resumeToken) r.resumeToken = d.resumeToken
    this._startHeartbeat()
    this._settlePending('rematch', { ok: true, status: 'started', data: d })
  }

  _onGameReset() {
    const r = this.room
    if (!r) return
    r.board = emptyBoard()
    r.currentPlayer = 'black'
    r.moveNumber = 0
    r.lastMove = null
    r.moves = []
    r.gameActive = false
    r.gameStarted = false
    r.myColor = null
    r.opponentName = null
    r.opponentId = null
    r.status = 'waiting'
    r.ended = false
    r.result = null
    this._stopHeartbeat()
  }

  _onMoveRejected(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    if (Array.isArray(d.board)) r.board = normalizeBoard(d.board)
    if (d.currentPlayer === 'black' || d.currentPlayer === 'white') r.currentPlayer = d.currentPlayer
    if (typeof d.moveNumber === 'number') r.moveNumber = d.moveNumber
    if (validMove(d.lastMove)) r.lastMove = { row: d.lastMove.row, col: d.lastMove.col }
    if (typeof d.gameActive === 'boolean') r.gameActive = d.gameActive
    this._settlePending('move', {
      ok: false,
      rejected: { code: typeof d.code === 'string' ? d.code : 'UNKNOWN' },
      data: d,
    })
  }

  _onGameStateSync(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    if (d.code !== 'OK') {
      this._settlePending('state', { ok: false, code: typeof d.code === 'string' ? d.code : 'UNKNOWN', data: d })
      return
    }
    if (Array.isArray(d.board)) {
      r.board = normalizeBoard(d.board)
      r.moveNumber = typeof d.moveNumber === 'number' ? d.moveNumber : countStones(r.board)
      if (d.currentPlayer === 'black' || d.currentPlayer === 'white') r.currentPlayer = d.currentPlayer
      if (validMove(d.lastMove)) r.lastMove = { row: d.lastMove.row, col: d.lastMove.col }
      if (typeof d.gameActive === 'boolean') r.gameActive = d.gameActive
    }
    this._settlePending('state', { ok: true, data: d })
  }

  _onRoomError(data) {
    const message = typeof data === 'string'
      ? data
      : (data && typeof data.message === 'string' ? data.message : '未知房间错误')
    const code = classifyRoomError(message)
    const error = makeError(`房间错误: ${message}`, code, { roomError: message })
    this.lastRoomError = message
    this._settlePending('create', undefined, error)
    this._settlePending('join', undefined, error)
    this._settlePending('public', undefined, error)
    this._settlePending('rematch', undefined, error)
  }

  _onNameValidationError(data) {
    const message = data && typeof data.message === 'string' ? data.message : '昵称未通过服务器校验'
    const error = makeError(`昵称错误: ${message}`, 'NAME_VALIDATION', { roomError: message })
    this._settlePending('create', undefined, error)
    this._settlePending('join', undefined, error)
    this._settlePending('public', undefined, error)
  }

  _onRematchRequested(data) {
    const d = data && typeof data === 'object' ? data : {}
    const r = this.room
    if (!r) return
    r.rematchRequestedBy = typeof d.by === 'string' ? d.by : null
  }

  _onPlayerDisconnected(data) {
    const r = this.room
    if (!r) return
    const d = data && typeof data === 'object' ? data : {}
    if (typeof d.playerName === 'string' && d.playerName === this.nickname) return
    if (typeof d.playerId === 'string' && d.playerId === this.socketId) return
    r.opponentDisconnected = true
  }

  _onResumeFailed(data) {
    const r = this.room
    if (r) {
      r.ended = true
      r.gameActive = false
      r.status = 'ended'
      r.result = {
        outcome: 'gone',
        winner: null,
        loser: null,
        type: 'gone',
        reason: data && typeof data.reason === 'string' ? data.reason : null,
        text: resultText('gone', data),
      }
    }
    this._stopHeartbeat()
    this._settlePending('join', undefined, makeError('回座失败（房间可能已回收）', 'RESUME_FAILED', data))
  }

  _onSpectateConsent(data) {
    const d = data && typeof data === 'object' ? data : {}
    const roomId = typeof d.roomId === 'string' ? d.roomId : this.room?.roomId
    if (this.room && !this.room.roomId && typeof roomId === 'string' && roomId) this.room.roomId = roomId
    if (roomId && this.connected) {
      try { this._send('spectate-consent-response', { roomId, agreed: false }) } catch { /* ignore */ }
    }
  }

  // ---------------------------------------------------------------- heartbeat

  _startHeartbeat() {
    this._stopHeartbeat()
    this.heartbeatTimer = setInterval(() => {
      const r = this.room
      if (!r || !r.gameActive || r.ended || !this.connected) {
        this._stopHeartbeat()
        return
      }
      try {
        this._send('game-ping', { roomId: r.roomId, timestamp: new Date().toISOString() })
      } catch { /* reconnect handles it */ }
    }, this.heartbeatMs)
  }

  _stopHeartbeat() {
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  // ---------------------------------------------------------------- lifecycle

  async _leaveRoomInternal() {
    const r = this.room
    if (r && r.roomId && this.connected) {
      try { this._send('leave-room', { roomId: r.roomId }) } catch { /* ignore */ }
    }
    this._rejectAllPending(makeError('已离开房间', 'LEFT_ROOM'))
    this._stopHeartbeat()
    this.manualClose = true
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    this.needsRejoin = false
    if (this.ws) {
      try { this.ws.close() } catch { /* ignore */ }
    }
    this.ws = null
    this.connected = false
    this.socketId = null
    this.room = null
    this.reconnectAttempts = 0
  }

  dispose() {
    this.disposed = true
    this.manualClose = true
    this._stopHeartbeat()
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    this._rejectAllPending(makeError('client 已关闭', 'DISPOSED'))
    if (this.ws) {
      try { this.ws.close() } catch { /* ignore */ }
    }
    this.ws = null
    this.connected = false
    this.socketId = null
    this.room = null
  }

  // ----------------------------------------------------------------- commands

  async createRoom(nickname, opts = {}) {
    if (this.disposed) throw makeError('client 已关闭', 'DISPOSED')
    if (nickname !== undefined && nickname !== null) this.nickname = normalizeNickname(nickname)
    const busy = ['create', 'join', 'move', 'resign', 'rematch'].find(k => this.pending[k])
    if (busy) throw makeError(`已有操作正在进行 (${busy})，请稍候`, 'BUSY')
    await this._leaveRoomInternal()
    this.room = this._newRoomState({ status: 'connecting', isCreator: true })
    try {
      await this.connect()
      const wait = this._expect('create', opts.timeoutMs ?? 15000, '创建房间超时：gomoku.com 未返回房间信息')
      try {
        this._send('join-game', this._joinGamePayload(null, null))
      } catch (error) {
        this._clearPending('create')
        throw error
      }
      const res = await wait
      const r = this.room
      if (!r || !r.roomId) throw makeError('创建房间失败：未收到房间号', 'NO_ROOM_ID')
      if (typeof res?.data?.accessToken === 'string' && !r.accessToken) r.accessToken = res.data.accessToken
      if (!r.accessToken) throw makeError('创建房间失败：服务器未返回邀请 token', 'NO_TOKEN')
      r.inviteUrl = inviteUrl(r.roomId, r.accessToken, this.origin)
      if (!r.gameStarted) r.status = 'waiting'
      this.logger.info('room created', { roomId: r.roomId, inviteUrl: r.inviteUrl })
      return {
        ok: true,
        roomId: r.roomId,
        token: r.accessToken,
        inviteUrl: r.inviteUrl,
        nickname: this.nickname,
        state: this.stateValue(),
      }
    } catch (error) {
      this._clearPending('create')
      if (this.room && !this.room.gameStarted) await this._leaveRoomInternal()
      throw error
    }
  }

  async joinRoom(opts = {}) {
    if (this.disposed) throw makeError('client 已关闭', 'DISPOSED')
    let roomId = typeof opts.roomId === 'string' ? opts.roomId.trim() : ''
    let token = typeof opts.token === 'string' ? opts.token.trim() : ''
    if (typeof opts.inviteUrl === 'string' && opts.inviteUrl.trim() !== '') {
      const parsed = parseInvite(opts.inviteUrl)
      if (parsed.roomId) roomId = parsed.roomId
      if (parsed.token) token = parsed.token
    }
    if (opts.nickname !== undefined && opts.nickname !== null) this.nickname = normalizeNickname(opts.nickname)
    if (!roomId) throw makeError('缺少房间号：请提供完整邀请链接，或同时提供 roomId 和 token', 'MISSING_ROOM_ID')
    if (!token) throw makeError('缺少邀请 token：gomoku.com 私人房间必须使用带 token 的邀请链接', 'MISSING_TOKEN')
    const busy = ['create', 'join', 'move', 'resign', 'rematch'].find(k => this.pending[k])
    if (busy) throw makeError(`已有操作正在进行 (${busy})，请稍候`, 'BUSY')
    await this._leaveRoomInternal()
    this.room = this._newRoomState({
      roomId,
      accessToken: token,
      inviteUrl: inviteUrl(roomId, token, this.origin),
      isCreator: false,
      status: 'connecting',
    })
    try {
      await this.connect()
      const wait = this._expect('join', opts.timeoutMs ?? 20000, '加入房间超时：未收到开局事件（可能房间已满或邀请已失效）')
      try {
        this._send('join-game', this._joinGamePayload(roomId, token))
      } catch (error) {
        this._clearPending('join')
        throw error
      }
      await wait
      this.logger.info('joined room', { roomId: this.room?.roomId, color: this.room?.myColor })
      return this.stateValue()
    } catch (error) {
      this._clearPending('join')
      if (this.room && !this.room.gameStarted) await this._leaveRoomInternal()
      throw error
    }
  }

  /**
   * Enter public matchmaking (isPrivate:false).  Never plays a move by itself.
   *
   * Resolves as soon as the server answers with any of:
   *   - `room-joined`        -> queued in a public room, `queued: true`, status "waiting"
   *   - `waiting-for-player` -> queued, `queued: true`, status "waiting"
   *   - `game-start`         -> instantly paired with an opponent, status "in_game"
   *
   * Call `cancelQueue()` (or `leave()`) to leave the queue / room.  If the server
   * paired us immediately, cancelling sends `leave-room` without making any move.
   */
  async joinPublic(nickname, opts = {}) {
    if (this.disposed) throw makeError('client 已关闭', 'DISPOSED')
    if (nickname !== undefined && nickname !== null) this.nickname = normalizeNickname(nickname)
    const busy = ['create', 'join', 'public', 'move', 'resign', 'rematch'].find(k => this.pending[k])
    if (busy) throw makeError(`已有操作正在进行 (${busy})，请稍候`, 'BUSY')
    await this._leaveRoomInternal()
    this.room = this._newRoomState({ status: 'connecting', isCreator: false, isPublic: true })
    try {
      await this.connect()
      const wait = this._expect('public', opts.timeoutMs ?? 15000, '加入公开匹配超时：服务器未返回 room-joined / game-start / waiting-for-player')
      try {
        this._send('join-game', this._publicGamePayload())
      } catch (error) {
        this._clearPending('public')
        throw error
      }
      const res = await wait
      const r = this.room
      if (r && !r.gameStarted) r.status = 'waiting'
      const stage = res?.stage ?? null
      const matched = Boolean(r?.gameStarted)
      const queued = Boolean(r && r.isPublic && !r.gameStarted)
      this.logger.info('public matchmaking response', { stage, matched, queued, roomId: r?.roomId ?? null, color: r?.myColor ?? null })
      return {
        ok: true,
        stage,
        matched,
        queued,
        roomId: r?.roomId ?? null,
        state: this.stateValue(),
      }
    } catch (error) {
      this._clearPending('public')
      if (this.room && !this.room.gameStarted) await this._leaveRoomInternal()
      throw error
    }
  }

  /** Leave a public queue / public room: sends leave-room (if a roomId is known) and disconnects. */
  async cancelQueue() {
    const r = this.room
    if (!r) return { ok: false, reason: 'no_room', message: '当前没有房间或队列。', state: this.stateValue() }
    if (!r.isPublic) return { ok: false, reason: 'not_public', message: '当前不是公开匹配房间；私人房请用 leave()。', state: this.stateValue() }
    const roomId = r.roomId ?? null
    const wasMatched = Boolean(r.gameStarted)
    await this._leaveRoomInternal()
    this.logger.info('public queue cancelled', { roomId, wasMatched })
    return { ok: true, roomId, wasMatched, state: this.stateValue() }
  }

  async getState(refresh = false, opts = {}) {
    const r = this.room
    if (!r) return this.stateValue()
    if (refresh && this.connected && r.roomId) {
      if (this.pending.state) return this.stateValue()
      try {
        const wait = this._expect('state', opts.timeoutMs ?? 5000, '刷新状态超时')
        try {
          this._send('request-game-state', {
            roomId: r.roomId,
            moveNumber: r.moveNumber,
            currentPlayer: r.currentPlayer,
          })
        } catch (error) {
          this._clearPending('state')
          throw error
        }
        const res = await wait
        const value = this.stateValue()
        value.refresh = res
        return value
      } catch (error) {
        this._clearPending('state')
        const value = this.stateValue()
        value.refresh = { ok: false, message: errorText(error), code: error?.code ?? null }
        return value
      }
    }
    return this.stateValue()
  }

  async move(row, col, opts = {}) {
    const r = this.room
    const fail = (reason, message, extra = {}) => ({
      ok: false,
      reason,
      message,
      row,
      col,
      ...extra,
      state: this.stateValue(),
    })
    if (!r) return fail('no_room', '当前没有房间。请先创建或加入房间。')
    if (!this.connected) return fail('not_connected', '与 gomoku.com 的连接已断开，正在重连，请稍后再试。')
    if (!r.gameActive || r.ended) return fail('no_game', '当前没有进行中的对局。')
    if (!r.myColor) return fail('no_color', '尚未确定你的颜色。')
    if (r.currentPlayer !== r.myColor) {
      return fail('not_your_turn', `还没轮到你落子（当前回合：${r.currentPlayer}，你执${r.myColor}）。`)
    }
    if (!validCell(row, col)) return fail('invalid_cell', '坐标无效：row 和 col 必须是 0..14 的整数。')
    if (r.board[row][col] !== EMPTY) return fail('occupied', `坐标 (${row}, ${col}) 已经有棋子，请换一个空位。`)
    if (this.pending.move) return fail('pending_move', '上一手还在等待服务器确认，请稍候。')
    let wait
    try {
      wait = this._expect('move', opts.timeoutMs ?? 10000, '落子确认超时：服务器未在 10 秒内回应')
    } catch (error) {
      return fail('busy', errorText(error))
    }
    try {
      this._send('make-move', { roomId: r.roomId, row, col })
    } catch (error) {
      this._clearPending('move')
      return fail('send_failed', errorText(error))
    }
    let res
    try {
      res = await wait
    } catch (error) {
      this._clearPending('move')
      return fail('timeout', `落子 (${row}, ${col}) 未收到服务器确认：${errorText(error)}`)
    }
    if (res && res.ok) {
      return { ok: true, row, col, stone: r.board[row][col], state: this.stateValue() }
    }
    if (res && res.rejected) {
      return fail('rejected', `服务器拒绝落子 (${row}, ${col})：${res.rejected.code}`, { rejected: res.rejected })
    }
    return fail('ended', `落子 (${row}, ${col}) 未成功：对局已结束。`, { ended: true })
  }

  async resign(opts = {}) {
    const r = this.room
    const fail = (reason, message) => ({ ok: false, reason, message, state: this.stateValue() })
    if (!r) return fail('no_room', '当前没有房间。')
    if (!r.gameActive || r.ended) return fail('no_game', '当前没有进行中的对局，无法认输。')
    if (!this.connected) return fail('not_connected', '与 gomoku.com 的连接已断开。')
    if (this.pending.resign) return fail('busy', '认输请求正在处理中。')
    let wait
    try {
      wait = this._expect('resign', opts.timeoutMs ?? 6000, '认输后未收到对局结束确认')
    } catch (error) {
      return fail('busy', errorText(error))
    }
    try {
      this._send('resign', { roomId: r.roomId })
    } catch (error) {
      this._clearPending('resign')
      return fail('send_failed', errorText(error))
    }
    try {
      await wait
    } catch (error) {
      this._clearPending('resign')
      return fail('timeout', `已发送认输，但未收到服务器确认：${errorText(error)}`)
    }
    return { ok: true, state: this.stateValue() }
  }

  async rematch(opts = {}) {
    const r = this.room
    const fail = (reason, message, extra = {}) => ({ ok: false, reason, message, ...extra, state: this.stateValue() })
    if (!r) return fail('no_room', '当前没有房间。')
    if (!this.connected) return fail('not_connected', '与 gomoku.com 的连接已断开。')
    if (opts.decline === true) {
      try {
        this._send('rematch-decline', { roomId: r.roomId })
      } catch (error) {
        return fail('send_failed', errorText(error))
      }
      r.rematchRequestedBy = null
      return { ok: true, declined: true, state: this.stateValue() }
    }
    if (!r.ended) return fail('not_ended', '当前对局尚未结束，不能请求再来一局。')
    if (this.pending.rematch) return fail('busy', '再来一局请求正在处理中。')
    let wait
    try {
      wait = this._expect('rematch', opts.timeoutMs ?? 10000, '再来一局请求超时')
    } catch (error) {
      return fail('busy', errorText(error))
    }
    try {
      this._send('rematch', { roomId: r.roomId })
    } catch (error) {
      this._clearPending('rematch')
      return fail('send_failed', errorText(error))
    }
    let res
    try {
      res = await wait
    } catch (error) {
      this._clearPending('rematch')
      return fail('timeout', `再来一局请求未成功：${errorText(error)}`)
    }
    if (res && res.ok && res.status === 'started') {
      return { ok: true, status: 'started', state: this.stateValue() }
    }
    if (res && res.ok && res.status === 'requested') {
      return { ok: true, status: 'requested', state: this.stateValue() }
    }
    if (res && res.declined) return fail('declined', '对手拒绝了再来一局。', { declined: true })
    if (res && res.expired) return fail('expired', '再来一局请求已过期。', { expired: true })
    if (res && res.error) return fail('rematch_error', '再来一局请求出错。', { error: res.error })
    return fail('unknown', '对手拒绝或再来一局请求已失效。')
  }

  /** Alias of leave(): leave the current room and disconnect. */
  async leave() {
    const id = this.room?.roomId ?? null
    await this._leaveRoomInternal()
    this.logger.info('left room', { roomId: id })
    return { ok: true, roomId: id, state: this.stateValue() }
  }
}

// --------------------------------------------------------------- JSON bridge

function readArgv(argv) {
  const opts = { nickname: DEFAULT_NICKNAME, logFile: null, trace: false, wsUrl: WS_URL, command: 'serve' }
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    if (arg === '--help' || arg === '-h') opts.help = true
    else if (arg === '--version' || arg === '-v') opts.version = true
    else if (arg === '--trace') opts.trace = true
    else if (arg === '--nickname' || arg === '-n') opts.nickname = argv[++i] ?? DEFAULT_NICKNAME
    else if (arg === '--log-file' || arg === '--log') opts.logFile = argv[++i] ?? null
    else if (arg === '--ws-url') opts.wsUrl = argv[++i] ?? WS_URL
    else if (arg === '--timeout') opts.timeoutMs = Number(argv[++i]) || undefined
    else if (!arg.startsWith('-')) opts.command = arg
    else throw makeError(`未知参数: ${arg}`, 'BAD_ARGS')
  }
  return opts
}

const HELP_TEXT = `headless_client.mjs — gomoku.com private-room + public-queue client (Node 22+, zero deps)

Usage:
  node gomoku_bot/headless_client.mjs [serve] [--nickname NAME] [--log-file PATH] [--trace]
                                      [--ws-url URL] [--timeout MS]

Subcommands:
  serve (default)   JSON-lines bridge: read one request per line on stdin, write
                    one JSON object per line on stdout (responses + async events).

Requests (stdin):
  {"id":1,"method":"create_room","params":{"nickname":"Alice","timeout_ms":15000}}
  {"id":2,"method":"join_room","params":{"inviteUrl":"https://gomoku.com/zh-cn/online-battle/?room=...&token=..."}}
  {"id":3,"method":"join_room","params":{"roomId":"...","token":"...","nickname":"Bob"}}
  {"id":4,"method":"join_public","params":{"nickname":"Alice","timeout_ms":15000}}
  {"id":5,"method":"cancel_queue","params":{}}
  {"id":6,"method":"state","params":{"refresh":false}}
  {"id":7,"method":"move","params":{"row":7,"col":7}}
  {"id":8,"method":"resign","params":{}}
  {"id":9,"method":"rematch","params":{"decline":false}}
  {"id":10,"method":"leave","params":{}}
  {"id":11,"method":"ping","params":{}}
  {"id":12,"method":"parse_invite","params":{"raw":"..."}}
  {"id":13,"method":"build_invite","params":{"roomId":"...","token":"..."}}
  {"id":14,"method":"payload_preview","params":{"kind":"public","nickname":"Alice"}}
  {"id":15,"method":"shutdown","params":{}}

join_public resolves on the first server reply among room-joined / waiting-for-player /
game-start: queued=true means we sit in the public queue; matched=true means the
server paired us immediately.  cancel_queue (or leave) sends leave-room and disconnects.

Responses (stdout): {"type":"response","id":1,"ok":true,"result":{...}}
                    {"type":"response","id":1,"ok":false,"error":{"message":"...","code":"..."}}
Events (stdout):    {"type":"event","event":"game-start","data":{...},"state":{...},"seq":1,"ts":...}
Logs:               stderr, plus --log-file (truncated on start); --trace adds raw frames.
`

export function runBridge(options = {}) {
  const logger = createLogger({ logFile: options.logFile ?? null, trace: Boolean(options.trace) })
  const client = new GomokuHeadlessClient({
    nickname: options.nickname ?? DEFAULT_NICKNAME,
    wsUrl: options.wsUrl ?? WS_URL,
    logger,
    connectTimeoutMs: options.timeoutMs ?? 15000,
  })
  const write = (obj) => {
    try {
      process.stdout.write(`${JSON.stringify(obj)}\n`)
    } catch (error) {
      logger.error('stdout write failed', errorText(error))
    }
  }
  client.on((record) => write(record))

  const respond = (id, ok, payload) => {
    if (ok) {
      write({ type: 'response', id: id ?? null, ok: true, result: payload })
    } else {
      write({
        type: 'response',
        id: id ?? null,
        ok: false,
        error: {
          message: errorText(payload),
          code: payload?.code ?? 'ERROR',
          ...(payload?.data !== undefined ? { data: payload.data } : {}),
        },
      })
    }
  }

  const handleCommand = async (msg) => {
    const method = msg.method ?? msg.cmd
    const params = msg.params && typeof msg.params === 'object' ? msg.params : {}
    switch (method) {
      case 'ping':
        return {
          pong: true,
          protocol: PROTOCOL_VERSION,
          pid: process.pid,
          node: process.version,
          nickname: client.nickname,
          connected: client.connected,
          socketId: client.socketId,
          startedAt: client.startedAt,
        }
      case 'parse_invite':
        return parseInvite(String(params.raw ?? params.inviteUrl ?? ''))
      case 'build_invite':
        return { inviteUrl: inviteUrl(String(params.roomId ?? ''), String(params.token ?? ''), params.origin || SITE_ORIGIN) }
      case 'payload_preview': {
        const kind = String(params.kind ?? 'public')
        const name = normalizeNickname(params.nickname ?? client.nickname)
        if (kind === 'public') return { kind, payload: buildPublicJoinPayload(name) }
        return { kind, payload: buildPrivateJoinPayload(name, params.roomId ?? null, params.token ?? null) }
      }
      case 'create_room':
        return await client.createRoom(params.nickname, { timeoutMs: params.timeout_ms })
      case 'join_room':
        return await client.joinRoom({
          inviteUrl: params.inviteUrl ?? params.invite_url,
          roomId: params.roomId ?? params.room_id,
          token: params.token,
          nickname: params.nickname,
          timeoutMs: params.timeout_ms,
        })
      case 'join_public':
        return await client.joinPublic(params.nickname, { timeoutMs: params.timeout_ms })
      case 'cancel_queue':
        return await client.cancelQueue()
      case 'state':
        return await client.getState(params.refresh === true, { timeoutMs: params.timeout_ms })
      case 'move':
        return await client.move(params.row, params.col, { timeoutMs: params.timeout_ms })
      case 'resign':
        return await client.resign({ timeoutMs: params.timeout_ms })
      case 'rematch':
        return await client.rematch({ decline: params.decline === true, timeoutMs: params.timeout_ms })
      case 'leave':
        return await client.leave()
      case 'shutdown':
        setTimeout(() => {
          try { client.dispose() } catch { /* ignore */ }
          setTimeout(() => process.exit(0), 30)
        }, 0)
        return { ok: true, shuttingDown: true }
      default:
        throw makeError(`unknown method: ${String(method)}`, 'UNKNOWN_METHOD')
    }
  }

  const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity })
  rl.on('line', (line) => {
    const text = line.trim()
    if (text === '') return
    let msg
    try {
      msg = JSON.parse(text)
    } catch (error) {
      write({ type: 'response', id: null, ok: false, error: { message: `invalid JSON: ${errorText(error)}`, code: 'BAD_JSON' } })
      return
    }
    if (msg === null || typeof msg !== 'object') {
      write({ type: 'response', id: null, ok: false, error: { message: 'request must be a JSON object', code: 'BAD_REQUEST' } })
      return
    }
    Promise.resolve()
      .then(() => handleCommand(msg))
      .then((result) => respond(msg.id, true, result))
      .catch((error) => respond(msg.id, false, error))
  })
  rl.on('close', () => {
    logger.info('stdin closed; disposing client')
    try { client.dispose() } catch { /* ignore */ }
    setTimeout(() => process.exit(0), 20)
  })

  write({
    type: 'ready',
    protocol: PROTOCOL_VERSION,
    pid: process.pid,
    node: process.version,
    nickname: client.nickname,
    startedAt: client.startedAt,
  })
  logger.info('bridge ready', { nickname: client.nickname, protocol: PROTOCOL_VERSION, node: process.version, logFile: logger.logFile ?? null })
  return client
}

function main() {
  let opts
  try {
    opts = readArgv(process.argv.slice(2))
  } catch (error) {
    process.stderr.write(`${errorText(error)}\n`)
    process.exit(2)
  }
  if (opts.help) {
    process.stdout.write(HELP_TEXT)
    return
  }
  if (opts.version) {
    process.stdout.write(`${PROTOCOL_VERSION}\n`)
    return
  }
  if (opts.command !== 'serve') {
    process.stderr.write(`unknown subcommand: ${opts.command}\n\n${HELP_TEXT}`)
    process.exit(2)
  }
  try {
    runBridge(opts)
  } catch (error) {
    process.stderr.write(`fatal: ${errorText(error)}\n`)
    process.exit(2)
  }
}

const invokedDirectly = Boolean(process.argv[1]) && (() => {
  try {
    return pathToFileURL(path.resolve(process.argv[1])).href.toLowerCase() === import.meta.url.toLowerCase()
  } catch {
    return false
  }
})()

if (invokedDirectly) main()
