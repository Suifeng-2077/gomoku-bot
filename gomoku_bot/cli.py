"""Command line entry point for the gomoku bot MVP.

Examples
--------
Host a private room (share the printed invite URL with a friend / second client):
    python -m gomoku_bot.cli host --name MyBot --time-ms 1500

Join a private room:
    python -m gomoku_bot.cli join --invite "https://www.gomoku.com/zh-cn/online-battle/?room=...&token=..." --name MyBot

End-to-end self test against a scripted opponent (no strangers involved):
    python -m gomoku_bot.cli selfplay --time-ms 500 --max-moves 80

Join public matchmaking (guest queue; uses the site's public queue):
    python -m gomoku_bot.cli public --name MyBot --time-ms 1500
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .board import EMPTY
from .controller import BotController
from .headless_site import HeadlessSite

ROOT = Path(__file__).resolve().parent.parent


def _setup_logging(log_dir: Path, verbose: bool) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"bot_{time.strftime('%Y%m%d_%H%M%S')}.log"
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stderr), logging.FileHandler(path, encoding="utf-8")],
    )
    return path


def _make_engine(args: argparse.Namespace):
    from .engine import RapfiEngine

    return RapfiEngine(
        exe_path=getattr(args, "engine", None),
        time_ms=args.time_ms,
        threads=args.threads,
        rule=0,
        strength=args.strength,
    )


def _make_client(name: str, log_dir: Path, tag: str):
    from .headless import HeadlessClient

    return HeadlessClient(name, log_path=log_dir / f"headless_{tag}.log")


def _make_browser_site(args: argparse.Namespace, tag: str):
    """Start the experimental browser adapter (normal Chrome + CDP lane)."""
    from .site import GomokuSite

    profile = getattr(args, "profile", None)
    if not profile:
        if tag.startswith("browser_selfplay") or tag.startswith("browser_join"):
            profile = str(ROOT / "profiles" / f"{tag}_{time.strftime('%H%M%S')}")
        else:
            profile = str(ROOT / "profiles" / tag)
    site = GomokuSite(
        headless=False,
        user_data_dir=profile,
        mode=getattr(args, "browser_mode", "auto"),
        cdp_url=getattr(args, "cdp_url", None),
        debug_port=getattr(args, "debug_port", None),
        slow_mo=getattr(args, "slow_mo", 0),
    )
    site.start()
    ok = site.open()
    if not ok:
        cf_wait = float(getattr(args, "cf_wait", 45.0) or 0.0)
        logging.getLogger("gomoku_bot").warning(
            "browser page not ready: %s; waiting up to %.0fs for Cloudflare clearance (solve the checkbox in the Chrome window if shown)",
            site.last_error,
            cf_wait,
        )
        deadline = time.monotonic() + cf_wait
        while not ok and time.monotonic() < deadline:
            time.sleep(1.0)
            try:
                ok = site.wait_for_ready(timeout=min(5.0, max(1.0, deadline - time.monotonic())))
            except Exception:
                ok = False
    if not ok:
        raise RuntimeError(f"browser page not ready: {site.last_error}")
    return site


def _make_single_site(args: argparse.Namespace, profile: Optional[str] = None):
    """Start the single-player (human vs site AI) browser adapter."""
    from .single_site import SinglePlayerSite

    profile = profile or str(ROOT / "profiles" / "browser_single")
    site = SinglePlayerSite(
        headless=False,
        user_data_dir=profile,
        mode=getattr(args, "browser_mode", "auto"),
        cdp_url=getattr(args, "cdp_url", None),
        debug_port=getattr(args, "debug_port", None),
        slow_mo=getattr(args, "slow_mo", 0),
    )
    site.start()
    ok = site.open()
    if not ok:
        cf_wait = float(getattr(args, "cf_wait", 45.0) or 0.0)
        logging.getLogger("gomoku_bot").warning(
            "single-player page not ready: %s; waiting up to %.0fs for Cloudflare clearance",
            getattr(site, "last_error", None),
            cf_wait,
        )
        deadline = time.monotonic() + cf_wait
        while not ok and time.monotonic() < deadline:
            time.sleep(1.0)
            try:
                ok = site.wait_for_ready(timeout=min(5.0, max(1.0, deadline - time.monotonic())))
            except Exception:
                ok = False
    if not ok:
        raise RuntimeError(f"single-player page not ready: {getattr(site, 'last_error', None)}")
    return site


def _first_empty(board, prefer_center: bool = True):
    occupied = {(r, c) for r in range(15) for c in range(15) if board[r][c] != EMPTY}
    if not occupied:
        return 7, 7
    if prefer_center:
        cells = sorted(((r, c) for r in range(15) for c in range(15)), key=lambda rc: (abs(rc[0] - 7) + abs(rc[1] - 7)))
    else:
        cells = [(r, c) for r in range(15) for c in range(15)]
    for r, c in cells:
        if (r, c) not in occupied:
            return r, c
    return None


def _scripted_opponent_loop(client, stop: threading.Event, delay: float = 0.03) -> None:
    """A deliberately weak opponent: first empty cell nearest the center."""
    try:
        while not stop.is_set():
            st = client.state()
            if st.get("ended"):
                return
            if st.get("gameActive") and st.get("yourTurn"):
                board = st.get("board")
                move = _first_empty(board) if board else (7, 7)
                if move is None:
                    return
                client.move(move[0], move[1])
            time.sleep(delay)
    except Exception as exc:  # surfaced in the main log by the caller
        logging.getLogger("gomoku_bot.opponent").warning("scripted opponent stopped: %s", exc)


def _run(args: argparse.Namespace, mode: str) -> int:
    log_dir = Path(args.log_dir).resolve() if args.log_dir else ROOT / "logs"
    log_path = _setup_logging(log_dir, args.verbose)
    logging.getLogger("gomoku_bot").info("mode=%s log=%s", mode, log_path)

    engine = _make_engine(args)
    host = None
    guest = None
    browser_site = None
    stop = threading.Event()
    opponent_thread: Optional[threading.Thread] = None
    try:
        engine.start()
        if mode == "selfplay":
            host = _make_client(args.name, log_dir, "host")
            room = host.create_room()
            invite = room.get("inviteUrl")
            print(f"INVITE_URL={invite}", flush=True)
            guest = _make_client(args.opponent_name, log_dir, "opponent")
            joined = guest.join_room(invite_url=invite, nickname=args.opponent_name)
            logging.getLogger("gomoku_bot").info("scripted opponent joined: color=%s", joined.get("yourColor"))
            opponent_thread = threading.Thread(target=_scripted_opponent_loop, args=(guest, stop), daemon=True)
            opponent_thread.start()
            site_client = host
        elif mode == "browser-selfplay":
            browser_site = _make_browser_site(args, f"browser_selfplay_{args.name}")
            room = browser_site.create_private_room(args.name)
            if not room or not room.get("invite_url"):
                raise RuntimeError(f"browser could not create private room: {browser_site.last_error}")
            invite = room["invite_url"]
            print(f"INVITE_URL={invite}", flush=True)
            guest = _make_client(args.opponent_name, log_dir, "opponent")
            joined = guest.join_room(invite_url=invite, nickname=args.opponent_name)
            logging.getLogger("gomoku_bot").info("scripted opponent joined: color=%s", joined.get("yourColor"))
            opponent_thread = threading.Thread(target=_scripted_opponent_loop, args=(guest, stop), daemon=True)
            opponent_thread.start()
            site_client = browser_site
        elif mode == "browser-host":
            browser_site = _make_browser_site(args, "browser_host")
            room = browser_site.create_private_room(args.name)
            if not room or not room.get("invite_url"):
                raise RuntimeError(f"browser could not create private room: {browser_site.last_error}")
            invite = room["invite_url"]
            print(f"INVITE_URL={invite}", flush=True)
            site_client = browser_site
        elif mode == "browser-join":
            browser_site = _make_browser_site(args, f"browser_join_{args.name}")
            ok = browser_site.join_private_room(args.invite, args.name)
            if not ok:
                raise RuntimeError(f"browser could not join private room: {browser_site.last_error}")
            site_client = browser_site
        elif mode == "browser-public":
            browser_site = _make_browser_site(args, "browser_public")
            ok = browser_site.join_as_guest(args.name)
            if not ok:
                raise RuntimeError(f"browser could not enter public queue: {browser_site.last_error}")
            logging.getLogger("gomoku_bot").info("browser clicked public join as guest; waiting for match")
            site_client = browser_site
        elif mode == "browser-single":
            browser_site = _make_single_site(args, str(ROOT / "profiles" / "browser_single"))
            login_wait = float(getattr(args, "login_wait", 0.0) or 0.0)
            if login_wait > 0:
                logging.getLogger("gomoku_bot").info(
                    "waiting up to %.0fs for login in the Chrome window (sign in to gomoku.com there)", login_wait
                )
                login_info = browser_site.wait_for_login(timeout=login_wait)
                logging.getLogger("gomoku_bot").info("login state: %s", login_info)
            else:
                try:
                    login_info = browser_site.login_state()
                    logging.getLogger("gomoku_bot").info("login state: %s", login_info)
                except Exception:
                    pass
            ok = browser_site.start_game(difficulty=args.difficulty, side=args.side)
            if not ok:
                raise RuntimeError(f"could not start single-player game: {getattr(browser_site, 'last_error', None)}")
            logging.getLogger("gomoku_bot").info(
                "single-player game started: difficulty=%s side=%s", args.difficulty, args.side
            )
            site_client = browser_site
        elif mode == "host":
            host = _make_client(args.name, log_dir, "host")
            room = host.create_room()
            invite = room.get("inviteUrl")
            print(f"INVITE_URL={invite}", flush=True)
            site_client = host
        elif mode == "join":
            host = _make_client(args.name, log_dir, "guest")
            joined = host.join_room(invite_url=args.invite, nickname=args.name)
            logging.getLogger("gomoku_bot").info("joined room: color=%s", joined.get("yourColor"))
            site_client = host
        elif mode == "public":
            host = _make_client(args.name, log_dir, "public")
            join_public = getattr(host, "join_public", None)
            if not callable(join_public):
                print("public mode requires HeadlessClient.join_public(); not available in this build", file=sys.stderr)
                return 2
            st = join_public(nickname=args.name)
            logging.getLogger("gomoku_bot").info("public queue joined: %s", {k: st.get(k) for k in ("status", "roomId", "yourColor")})
            site_client = host
        else:
            raise ValueError(f"unknown mode {mode}")

        is_browser = mode.startswith("browser-")
        site_adapter = site_client if is_browser else HeadlessSite(site_client)
        controller = BotController(
            engine,
            site_adapter,
            time_ms=args.time_ms,
            poll_interval=args.poll_interval,
            confirm_timeout=args.confirm_timeout,
            start_timeout=args.start_timeout,
            max_moves=args.max_moves,
            dry_run=args.dry_run,
            click_delay=args.click_delay,
            delay_min=args.delay_min,
            delay_max=args.delay_max,
            delay_mode=args.delay_mode,
            delay_seed=args.delay_seed,
            log_path=str(log_dir / f"events_{mode}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"),
        )
        result = controller.run()
        try:
            final = site_client.snapshot() if is_browser else site_client.state()
            result.reason = result.reason or ""
            out: Dict[str, Any] = result.to_dict()
            res_obj = (final.get("end_info") or final.get("result")) if is_browser else final.get("result")
            if isinstance(res_obj, dict):
                res_obj = {k: res_obj.get(k) for k in ("outcome", "winner", "loser", "type", "reason")}
            out["final_state"] = {
                "status": final.get("status"),
                "result": res_obj,
                "moveNumber": final.get("moveNumber") if not is_browser else len(final.get("moves") or []),
                "yourColor": final.get("yourColor") if not is_browser else final.get("my_color"),
                "ended": final.get("ended") if not is_browser else (final.get("status") == "ended"),
                "gameActive": final.get("gameActive") if not is_browser else bool(final.get("in_game")),
            }
        except Exception:
            out = result.to_dict()
        print("RESULT=" + json.dumps(out, ensure_ascii=False), flush=True)
        return 0 if result.status in ("ended", "max_moves") else 1
    finally:
        stop.set()
        if opponent_thread is not None:
            opponent_thread.join(timeout=2.0)
        for client in (guest, host):
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
        if browser_site is not None:
            try:
                browser_site.close()
            except Exception:
                pass
        try:
            engine.close()
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="gomoku-bot", description="Rapfi + gomoku.com bot (MVP)")
    sub = p.add_subparsers(dest="mode", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--name", default="GomokuBot", help="nickname for our bot")
    common.add_argument("--engine", default=None, help="path to pbrain-rapfi exe (default: auto)")
    common.add_argument("--time-ms", type=int, default=1500, help="Rapfi thinking time per move")
    common.add_argument("--threads", type=int, default=2)
    common.add_argument("--strength", type=int, default=100, help="Rapfi STRENGTH 0..100")
    common.add_argument("--max-moves", type=int, default=100)
    common.add_argument("--poll-interval", type=float, default=0.05)
    common.add_argument("--confirm-timeout", type=float, default=5.0)
    common.add_argument("--start-timeout", type=float, default=300.0)
    common.add_argument("--click-delay", type=float, default=0.0)
    common.add_argument("--delay-min", type=float, default=0.0, help="minimum total seconds per move (from turn start to click)")
    common.add_argument("--delay-max", type=float, default=None, help="maximum total seconds per move; enables randomized delay")
    common.add_argument("--delay-mode", choices=["uniform", "fixed"], default="uniform")
    common.add_argument("--delay-seed", type=int, default=None, help="seed for reproducible random delays")
    common.add_argument("--dry-run", action="store_true", help="only print engine suggestions, never move")
    common.add_argument("--log-dir", default=None)
    common.add_argument("--verbose", action="store_true")

    sp = sub.add_parser("host", parents=[common], help="create private room and wait for an opponent")
    sp.set_defaults(func=lambda a: _run(a, "host"))
    jp = sub.add_parser("join", parents=[common], help="join a private room invite URL")
    jp.add_argument("--invite", required=True)
    jp.set_defaults(func=lambda a: _run(a, "join"))
    pp = sub.add_parser("selfplay", parents=[common], help="private room against scripted weak opponent")
    pp.add_argument("--opponent-name", default="ScriptedOpponent")
    pp.set_defaults(func=lambda a: _run(a, "selfplay"))
    pub = sub.add_parser("public", parents=[common], help="join public matchmaking queue")
    pub.set_defaults(func=lambda a: _run(a, "public"))

    bcommon = argparse.ArgumentParser(add_help=False)
    bcommon.add_argument("--profile", default=None, help="Chrome user-data-dir for the browser lane")
    bcommon.add_argument("--browser-mode", choices=["auto", "cdp", "playwright"], default="auto")
    bcommon.add_argument("--cdp-url", default=None, help="attach to an existing Chrome, e.g. http://127.0.0.1:9222")
    bcommon.add_argument("--debug-port", type=int, default=None)
    bcommon.add_argument("--slow-mo", type=int, default=0)
    bcommon.add_argument("--cf-wait", type=float, default=45.0, help="seconds to wait for Cloudflare clearance")
    bsp = sub.add_parser("browser-selfplay", parents=[common, bcommon], help="browser DOM clicks vs scripted headless opponent (private room)")
    bsp.add_argument("--opponent-name", default="ScriptedOpponent")
    bsp.set_defaults(func=lambda a: _run(a, "browser-selfplay"))
    bhp = sub.add_parser("browser-host", parents=[common, bcommon], help="browser creates a private room and plays via DOM clicks")
    bhp.set_defaults(func=lambda a: _run(a, "browser-host"))
    bjp = sub.add_parser("browser-join", parents=[common, bcommon], help="browser joins a private invite URL and plays via DOM clicks")
    bjp.add_argument("--invite", required=True)
    bjp.set_defaults(func=lambda a: _run(a, "browser-join"))
    bpp = sub.add_parser("browser-public", parents=[common, bcommon], help="browser guest public matchmaking + DOM clicks (plays real strangers)")
    bpp.set_defaults(func=lambda a: _run(a, "browser-public"))
    sgp = sub.add_parser("single", parents=[common, bcommon], help="play gomoku.com single-player vs the site AI via browser DOM clicks")
    sgp.add_argument("--difficulty", choices=["easy", "medium", "hard", "extreme"], default="extreme")
    sgp.add_argument("--side", choices=["black", "white"], default="black")
    sgp.add_argument("--login-wait", type=float, default=0.0, help="seconds to wait for manual login in the Chrome window before starting")
    sgp.set_defaults(func=lambda a: _run(a, "browser-single"))
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
