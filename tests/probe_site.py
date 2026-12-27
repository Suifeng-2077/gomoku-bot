"""Read-only probe of https://www.gomoku.com/zh-cn/online-battle/.

This script NEVER clicks "加入游戏" / "Join Game", never selects the private-room
toggle and never emits any socket event.  It only opens the page and records what
a guest can see:

  * URL / title / HTTP status / Cloudflare challenge markers
  * board DOM (intersection count, stone classes)
  * whether ``window.socket`` is exposed and connected
  * the real selectors / labels of the guest-name form, buttons and toggles
  * console lines, page errors and passive socket events (if any)
  * a full-page screenshot  ->  logs/site_probe.png (or --screenshot)

Two launch lanes are supported (see --mode):

  cdp         (default, headed) launch a NORMAL system Chrome with
              --remote-debugging-port and attach with Playwright connect_over_cdp.
              In our environment this is the only lane that passes Cloudflare
              Turnstile; Playwright's launch_persistent_context gets a 403
              "请稍候… / 正在进行安全验证" checkbox page.
  playwright  Playwright launch_persistent_context (kept for comparison; blocked
              by Cloudflare Turnstile in our tests).
  auto        cdp when headed, playwright when --headless.

Usage (from the project root):

    python tests/probe_site.py                       # normal Chrome + CDP
    python tests/probe_site.py --mode playwright     # launch_persistent_context
    python tests/probe_site.py --headless            # headless persistent context
    python tests/probe_site.py --debug-port 9222     # attach to an already-running
                                                     # Chrome started with that port
    python tests/probe_site.py --observe 8

Outputs: logs/site_probe.json (structured report), logs/site_probe.png.
"""

from __future__ import annotations

import argparse
import json
import socket as _socket
import subprocess
import sys
import time
import traceback
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://www.gomoku.com/zh-cn/online-battle/"
DEFAULT_CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
DEFAULT_PROFILE = PROJECT_ROOT / "profiles" / "probe"
LOG_DIR = PROJECT_ROOT / "logs"

try:  # make Chinese output readable on a cp936/GBK console
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# Passive socket listeners installed by the probe.  They only record; nothing
# is emitted.  Events are kept in window.__probe.
PROBE_JS = r"""
(() => {
  if (window.__probe && window.__probe.installed) return;
  const P = {
    installed: true, attached: false, attachedAt: null, attachError: null,
    socketId: null, connected: false, transport: null, protocol: null,
    events: [], seen: {}, livenessPings: 0
  };
  window.__probe = P;
  const EVENTS = ['connect', 'disconnect', 'connect_error', 'game-start', 'move-made',
    'turn-change', 'game-end', 'game-state-sync', 'game-reset', 'game-restart',
    'room-joined', 'room-info', 'waiting-for-player', 'room-error', 'move-rejected',
    'player-disconnected', 'player-reconnected', 'rooms-update', 'liveness-ping'];
  let sock = null;
  function attach(s) {
    if (!s || s.__probeHooked) return;
    try {
      EVENTS.forEach((ev) => s.on(ev, (payload) => {
        if (ev === 'liveness-ping') { P.livenessPings++; return; }
        // rooms-update carries the whole public lobby every few seconds: count only.
        if (ev === 'rooms-update') return;
        if (P.events.length < 200) {
          let safe = null;
          try { safe = JSON.parse(JSON.stringify(payload === undefined ? null : payload)); } catch (e) { safe = String(payload); }
          P.events.push({ type: ev, time: Date.now(), data: safe });
        }
      }));
      if (typeof s.onAny === 'function') {
        s.onAny((ev) => { P.seen[ev] = (P.seen[ev] || 0) + 1; });
      }
      s.__probeHooked = true;
      P.attached = true; P.attachedAt = Date.now();
    } catch (e) { P.attachError = String(e); }
  }
  P.timer = setInterval(() => {
    const s = window.socket;
    if (!s) return;
    if (s !== sock || !s.__probeHooked) { sock = s; attach(s); }
    try {
      P.socketId = s.id || null; P.connected = !!s.connected;
      P.transport = (s.io && s.io.engine && s.io.engine.transport && s.io.engine.transport.name) || null;
      P.protocol = (window.io && window.io.protocol) || null;
    } catch (e) {}
  }, 100);
})();
"""

DOM_JS = r"""
() => {
  const vis = (el) => {
    if (!el) return false;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    // display:contents wrappers (desktop grid layout) have no own box.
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
  const box = (el) => { const r = el.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; };
  const txt = (el) => (el ? (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200) : null);
  const board = document.querySelector('#online-player-board');
  const cells = board ? board.querySelectorAll('.board-intersection') : [];
  const stones = board ? board.querySelectorAll('.board-intersection .stone') : [];
  const black = board ? board.querySelectorAll('.board-intersection .stone.black-stone') : [];
  const white = board ? board.querySelectorAll('.board-intersection .stone.white-stone') : [];
  const provisional = board ? board.querySelectorAll('.board-intersection .stone.provisional-stone') : [];
  const preview = board ? board.querySelectorAll('.board-intersection .stone.preview-stone') : [];
  const inputs = Array.from(document.querySelectorAll('input, select, textarea')).map((el) => ({
    tag: el.tagName.toLowerCase(), id: el.id || null, name: el.getAttribute('name'), type: el.getAttribute('type'),
    placeholder: el.getAttribute('placeholder'), value: (el.type === 'checkbox' || el.type === 'radio') ? undefined : (el.value || ''),
    checked: (el.type === 'checkbox' || el.type === 'radio') ? el.checked : undefined,
    maxlength: el.getAttribute('maxlength'), visible: vis(el), disabled: !!el.disabled, box: vis(el) ? box(el) : null,
    aria: el.getAttribute('aria-label'), title: el.getAttribute('title'), cls: el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className
  }));
  const buttons = Array.from(document.querySelectorAll('button, [role="button"], a.btn')).map((el) => ({
    tag: el.tagName.toLowerCase(), id: el.id || null, text: txt(el), visible: vis(el), disabled: !!el.disabled,
    cls: typeof el.className === 'string' ? el.className : '', title: el.getAttribute('title'),
    box: vis(el) ? box(el) : null
  }));
  const ids = ['player-setup', 'waiting-message', 'battle-dashboard', 'online-game-container', 'private-room-url',
    'join-private-room', 'room-info-display', 'room-url', 'join-game', 'player-name', 'private-room-checkbox',
    'player-stone', 'opponent-stone', 'online-player-turn', 'online-result-message', 'online-play-again',
    'online-back-home', 'online-hide-overlay', 'online-show-overlay', 'room-creator', 'joining-room-id',
    'online-moves', 'online-time', 'player-name-display', 'opponent-name', 'room-id', 'chat-input'];
  const elements = {};
  ids.forEach((id) => {
    const el = document.getElementById(id);
    elements[id] = el ? {
      tag: el.tagName.toLowerCase(), visible: vis(el), cls: typeof el.className === 'string' ? el.className : '',
      text: txt(el), value: ('value' in el && el.type !== 'checkbox') ? (el.value || '') : undefined,
      checked: el.type === 'checkbox' ? el.checked : undefined, disabled: !!el.disabled,
      placeholder: el.getAttribute('placeholder'), maxlength: el.getAttribute('maxlength'), box: vis(el) ? box(el) : null
    } : null;
  });
  const overlays = {};
  ['.game-start-overlay', '.game-end-overlay', '.wait-creator-overlay', '#wait-for-creator-overlay', '.player-form',
   '.room-options-row', '.private-room-toggle', '.spectate-toggle', '.toggle-label', '.toggle-text',
   '.room-error-container', '.room-error-message'].forEach((sel) => {
    const el = document.querySelector(sel);
    overlays[sel] = el ? { visible: vis(el), cls: typeof el.className === 'string' ? el.className : '', text: txt(el) } : null;
  });
  const cf = {
    title: document.title,
    hasJustAMoment: /just a moment|请稍候|請稍候|正在验证|正在进行安全验证|Attention Required/i.test(document.title + ' ' + (document.body ? document.body.innerText.slice(0, 500) : '')),
    cfChallenge: !!document.querySelector('#challenge-running, #cf-challenge-running, .cf-turnstile, #cf-please-wait, #challenge-form, iframe[src*="challenges.cloudflare.com"]'),
    cfScripts: Array.from(document.scripts).map(s => s.src).filter(s => /challenge|cdn-cgi\/challenge|turnstile/i.test(s)),
    bodyClass: document.body ? document.body.className : null
  };
  return {
    href: location.href, origin: location.origin, path: location.pathname, title: document.title, readyState: document.readyState,
    viewport: { w: innerWidth, h: innerHeight, dpr: devicePixelRatio },
    bodyText: (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').slice(0, 6000),
    board: {
      exists: !!board, cls: board ? board.className : null,
      intersections: cells.length, stones: stones.length, black: black.length, white: white.length,
      provisional: provisional.length, preview: preview.length,
      sampleCell: cells.length ? cells[0].outerHTML.slice(0, 300) : null,
      parentId: board && board.parentElement ? board.parentElement.id || board.parentElement.className : null
    },
    inputs, buttons, elements, overlays, cf,
    scripts: Array.from(document.scripts).map(s => s.src || '(inline)').slice(0, 80),
    socket: (() => {
      const s = window.socket;
      if (!s) return { exists: false };
      let transport = null, protocol = null;
      try { transport = s.io && s.io.engine && s.io.engine.transport && s.io.engine.transport.name; } catch (e) {}
      try { protocol = (window.io && window.io.protocol) || null; } catch (e) {}
      return { exists: true, connected: !!s.connected, id: s.id || null, transport, protocol,
        keys: Object.keys(s).slice(0, 30), hasOn: typeof s.on === 'function', hasEmit: typeof s.emit === 'function' };
    })(),
    probe: window.__probe ? { installed: !!window.__probe.installed, attached: !!window.__probe.attached,
      socketId: window.__probe.socketId, connected: window.__probe.connected, events: window.__probe.events.length,
      seen: window.__probe.seen, livenessPings: window.__probe.livenessPings } : null,
    userAgent: navigator.userAgent, webdriver: navigator.webdriver
  };
}
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def find_free_port() -> int:
    with _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def debug_version(port: int, timeout: float = 2.0):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception:
        return None


def step(report: dict, msg: str) -> None:
    report["steps"].append({"t": now_iso(), "msg": msg})
    print(f"[probe] {msg}", flush=True)


def inspect_page(page, ctx, report: dict, args, *, started: float) -> None:
    """Common passive inspection once the target page is open."""
    console = report["console"]
    page.on("console", lambda m: console.append({"type": m.type, "text": m.text[:2000], "t": now_iso()}) if len(console) < 800 else None)
    page.on("pageerror", lambda e: report["page_errors"].append(str(e)[:2000]))
    page.on("requestfailed", lambda r: report["request_failed"].append({"url": r.url[:300], "failure": (r.failure or "")[:300]}))
    page.on("response", lambda r: report["main_responses"].append({"url": r.url[:300], "status": r.status, "type": r.request.resource_type}) if r.request.resource_type == "document" else None)
    page.on("response", lambda r: report["http_errors"].append({"url": r.url[:300], "status": r.status, "type": r.request.resource_type}) if r.status >= 400 else None)

    step(report, f"goto {args.url}")
    t0 = time.time()
    try:
        resp = page.goto(args.url, wait_until="domcontentloaded", timeout=int(args.timeout * 1000))
        report["nav_status"] = resp.status if resp else None
        report["goto_seconds"] = round(time.time() - t0, 2)
    except Exception as exc:
        report["nav_error"] = repr(exc)
        step(report, f"goto raised: {exc!r}")
    try:
        page.wait_for_load_state("load", timeout=15000)
    except Exception as exc:
        report["load_state_error"] = repr(exc)

    step(report, "waiting for .board-intersection + window.socket (up to 30 s)")
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            ready = page.evaluate("() => ({cells: document.querySelectorAll('#online-player-board .board-intersection').length, sock: !!window.socket, title: document.title, rs: document.readyState})")
        except Exception as exc:
            ready = {"error": repr(exc)}
            break
        report["ready_probe"] = ready
        if ready.get("cells", 0) > 0 and ready.get("sock"):
            break
        time.sleep(0.5)
    report["ready_after_seconds"] = round(time.time() - t0, 2)

    step(report, f"passive observation for {args.observe}s")
    obs_end = time.time() + args.observe
    while time.time() < obs_end:
        try:
            page.wait_for_timeout(500)
        except Exception:
            break

    try:
        report["dom"] = page.evaluate(DOM_JS)
        report["probe"] = page.evaluate("() => window.__probe ? JSON.parse(JSON.stringify({installed: window.__probe.installed, attached: window.__probe.attached, attachedAt: window.__probe.attachedAt, attachError: window.__probe.attachError, socketId: window.__probe.socketId, connected: window.__probe.connected, transport: window.__probe.transport, protocol: window.__probe.protocol, events: window.__probe.events, seen: window.__probe.seen, livenessPings: window.__probe.livenessPings})) : null")
        report["url_final"] = page.url
        report["title_final"] = page.title()
        report["cookies_count"] = len(ctx.cookies())
        report["local_storage_keys"] = page.evaluate("() => Object.keys(localStorage)")
        report["session_storage_keys"] = page.evaluate("() => Object.keys(sessionStorage)")
    except Exception as exc:
        report["inspect_error"] = repr(exc)
        step(report, f"inspect failed: {exc!r}")
    step(report, f"screenshot -> {args.screenshot}")
    try:
        page.screenshot(path=args.screenshot, full_page=True)
        report["screenshot_ok"] = Path(args.screenshot).exists()
    except Exception as exc:
        report["screenshot_error"] = repr(exc)
    try:
        alt = str(Path(args.screenshot).with_name(Path(args.screenshot).stem + "_viewport.png"))
        page.screenshot(path=alt, full_page=False)
        report["screenshot_viewport"] = alt
    except Exception as exc:
        report["screenshot_viewport_error"] = repr(exc)


def run_playwright(args, report: dict, pw) -> None:
    ctx = None
    launch_kwargs = dict(
        user_data_dir=args.profile,
        executable_path=args.chrome,
        headless=bool(args.headless),
        slow_mo=args.slow_mo,
        viewport={"width": 1366, "height": 900},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        args=["--disable-blink-features=AutomationControlled"],
    )
    if args.headless:
        launch_kwargs["args"] = ["--headless=new", "--disable-blink-features=AutomationControlled"]
    step(report, f"launch_persistent_context (headless={args.headless})")
    ctx = pw.chromium.launch_persistent_context(**launch_kwargs)
    ctx.set_default_timeout(args.timeout * 1000)
    ctx.add_init_script(PROBE_JS)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    try:
        inspect_page(page, ctx, report, args, started=time.time())
    finally:
        try:
            ctx.close()
        except Exception as exc:
            report["close_error"] = repr(exc)


def run_cdp(args, report: dict, pw) -> None:
    port = args.debug_port or find_free_port()
    report["debug_port"] = port
    ver = debug_version(port)
    proc = None
    if ver is not None:
        step(report, f"attaching to existing Chrome on port {port}")
        report["attached_existing"] = True
    else:
        report["attached_existing"] = False
        Path(args.profile).mkdir(parents=True, exist_ok=True)
        cmd = [
            args.chrome, f"--remote-debugging-port={port}", f"--user-data-dir={args.profile}",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
            "--window-size=1366,900", "--window-position=40,40", "--lang=zh-CN",
        ]
        if args.headless:
            cmd.append("--headless=new")
        cmd.append("about:blank")
        report["chrome_cmd"] = cmd
        step(report, f"launching normal Chrome with --remote-debugging-port={port}")
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        report["chrome_pid"] = proc.pid
        for _ in range(80):
            ver = debug_version(port)
            if ver is not None:
                break
            time.sleep(0.25)
        if ver is None:
            raise RuntimeError(f"Chrome debug port {port} did not come up")
    report["browser_version"] = ver
    browser = None
    try:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        ctx = browser.contexts[0]
        ctx.set_default_timeout(args.timeout * 1000)
        try:
            ctx.add_init_script(PROBE_JS)
        except Exception as exc:
            step(report, f"context.add_init_script warning: {exc!r}")
        pages = list(ctx.pages)
        report["pages_before"] = [p.url for p in pages]
        page = None
        for p in pages:
            if p.url in ("about:blank", ""):
                page = p
                break
        if page is None:
            page = pages[0] if pages else ctx.new_page()
            if page.url not in ("about:blank", ""):
                try:
                    page = ctx.new_page()
                except Exception:
                    pass
        report["target_page_initial_url"] = page.url
        try:
            inspect_page(page, ctx, report, args, started=time.time())
        except Exception as exc:
            report["inspect_fatal"] = f"{type(exc).__name__}: {exc}"
            report["traceback"] = traceback.format_exc()[-4000:]
            step(report, f"inspect fatal: {exc!r}")
            try:
                report["url_final"] = page.url
                page.screenshot(path=args.screenshot, full_page=False)
                report["screenshot_ok"] = Path(args.screenshot).exists()
            except Exception:
                pass
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception as exc:
                report["close_error"] = repr(exc)
        if proc is not None:
            time.sleep(0.8)
            if proc.poll() is None:
                try:
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15)
                except Exception as exc:
                    report["taskkill_error"] = repr(exc)


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only gomoku.com guest-page probe")
    ap.add_argument("--url", default=DEFAULT_URL)
    ap.add_argument("--mode", choices=["auto", "cdp", "playwright"], default="auto",
                    help="cdp = normal Chrome + connect_over_cdp (passes Cloudflare here); playwright = launch_persistent_context")
    ap.add_argument("--headless", action="store_true", help="run headless (default: headed Chrome)")
    ap.add_argument("--chrome", default=DEFAULT_CHROME)
    ap.add_argument("--profile", default=str(DEFAULT_PROFILE))
    ap.add_argument("--debug-port", type=int, default=0, help="CDP port (attach if already open, else launch on it)")
    ap.add_argument("--screenshot", default=str(LOG_DIR / "site_probe.png"))
    ap.add_argument("--json", default=str(LOG_DIR / "site_probe.json"))
    ap.add_argument("--observe", type=float, default=5.0, help="seconds to listen passively after load")
    ap.add_argument("--timeout", type=float, default=45.0, help="navigation timeout seconds")
    ap.add_argument("--slow-mo", type=int, default=0)
    args = ap.parse_args()

    mode = args.mode
    if mode == "auto":
        mode = "playwright" if args.headless else "cdp"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    Path(args.profile).mkdir(parents=True, exist_ok=True)
    Path(args.screenshot).parent.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    report: dict = {
        "started_at": now_iso(), "url_requested": args.url, "mode": mode, "headless": bool(args.headless),
        "chrome": args.chrome, "profile": args.profile, "screenshot": args.screenshot,
        "console": [], "page_errors": [], "request_failed": [], "http_errors": [], "main_responses": [],
        "dom": None, "probe": None, "steps": [], "error": None,
    }
    pw = None
    try:
        pw = sync_playwright().start()
        if mode == "cdp":
            run_cdp(args, report, pw)
        else:
            run_playwright(args, report, pw)
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()[-4000:]
        step(report, f"FATAL: {exc!r}")
    finally:
        try:
            if pw is not None:
                pw.stop()
        except Exception:
            pass
        report["finished_at"] = now_iso()
        try:
            Path(args.json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            print(f"[probe] failed to write report: {exc!r}", flush=True)
        print(f"[probe] report -> {args.json}", flush=True)

    dom = report.get("dom") or {}
    b = dom.get("board") or {}
    print("=========== PROBE SUMMARY ===========")
    print("mode        :", report.get("mode"), "headless", report.get("headless"), "debug_port", report.get("debug_port"))
    print("final url   :", report.get("url_final"))
    print("title       :", report.get("title_final"))
    print("nav status  :", report.get("nav_status"), "goto_seconds", report.get("goto_seconds"), "ready_after", report.get("ready_after_seconds"))
    print("board       :", {k: b.get(k) for k in ("exists", "intersections", "stones", "black", "white", "provisional", "preview", "cls")})
    print("socket      :", dom.get("socket"))
    pr = report.get("probe") or {}
    print("probe       :", {k: pr.get(k) for k in ("installed", "attached", "socketId", "connected", "transport", "protocol", "livenessPings")}, "events", len(pr.get("events") or []), "seen", pr.get("seen"))
    print("cf          :", (dom.get("cf") or {}))
    print("errors      :", report.get("error"), report.get("inspect_error"), report.get("inspect_fatal"), "page_errors", len(report.get("page_errors") or []), "request_failed", len(report.get("request_failed") or []), "http_errors", len(report.get("http_errors") or []))
    print("screenshot  :", report.get("screenshot"), report.get("screenshot_ok"))
    ok = bool(b.get("exists")) and bool((dom.get("socket") or {}).get("exists"))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
