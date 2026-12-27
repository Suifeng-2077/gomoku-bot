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
import math
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .board import EMPTY
from .controller import BotController
from . import gamerecords
from .delay_policy import DISTRIBUTIONS, DelayPolicy, parse_schedule
from .headless_site import HeadlessSite
from .session import GameRecord, SeriesRunner
from .stats import DEFAULT_STATS_PATH, StatsStore, normalize_result

ROOT = Path(__file__).resolve().parent.parent

_REMATCH_POLL_S = 0.1
_SINGLE_RESTART_TIMEOUT_S = 30.0
_HEADLESS_REMATCH_TIMEOUT_S = 25.0
# The page's rematch invite countdown is 60 s ("接受再来一局（60）"), so give a
# human opponent the full window plus a little slack before giving up.
_BROWSER_REMATCH_TIMEOUT_S = 65.0
_HEADLESS_REMATCH_MODES = frozenset({"selfplay", "host", "join"})
_BROWSER_ONLINE_REMATCH_MODES = frozenset({"browser-selfplay", "browser-host", "browser-join"})
_NO_REMATCH_MODES = frozenset({"public", "browser-public"})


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


def _scripted_opponent_loop(
    client,
    stop: threading.Event,
    delay: float = 0.03,
    own_name: Optional[str] = None,
) -> None:
    """A deliberately weak opponent that also accepts rematch invitations.

    On the browser-free protocol a rematch needs both sides to agree:
    ``rematch-requested`` sets ``state()["rematchRequestedBy"]`` to the
    requester's nickname and the other client emits ``rematch`` to accept.
    When the requester is not this scripted client, call ``client.rematch()``
    to accept, then keep playing as soon as ``gameActive``/``yourTurn`` are
    true again.  The thread only ends when ``stop`` is set (or the bridge
    fails), because it must survive any number of restarted games.
    """
    log = logging.getLogger("gomoku_bot.opponent")
    own = own_name if own_name is not None else getattr(client, "nickname", None)
    last_accept_marker: Optional[Tuple[Any, str]] = None
    last_accept_at = 0.0
    try:
        while not stop.is_set():
            st = client.state()
            if st.get("ended"):
                requester = st.get("rematchRequestedBy")
                if requester:
                    identities = [own, getattr(client, "nickname", None), getattr(client, "socketId", None)]
                    req_text = str(requester).strip().casefold()
                    is_own_request = any(
                        isinstance(name, str) and name.strip() and name.strip().casefold() == req_text
                        for name in identities
                    )
                    if not is_own_request:
                        marker = (st.get("gameId"), str(requester))
                        now = time.monotonic()
                        # Retry a failed accept at most once a second; never spam
                        # the request while a previous accept is still settling.
                        if marker != last_accept_marker or (now - last_accept_at) >= 1.0:
                            last_accept_marker = marker
                            last_accept_at = now
                            try:
                                res = client.rematch()
                                status = res.get("status") if isinstance(res, dict) else res
                                log.info("scripted opponent accepted rematch: %s", status)
                            except Exception as exc:
                                log.warning("scripted opponent rematch failed: %s", exc)
                time.sleep(delay)
                continue
            if st.get("gameActive") and st.get("yourTurn"):
                board = st.get("board")
                move = _first_empty(board) if board else (7, 7)
                if move is not None:
                    client.move(move[0], move[1])
            time.sleep(delay)
    except Exception as exc:  # surfaced in the main log by the caller
        log.warning("scripted opponent stopped: %s", exc)


def _make_stats_store(args: argparse.Namespace) -> Optional[StatsStore]:
    """Build the history store for this invocation (``None`` with --no-stats)."""
    if bool(getattr(args, "no_stats", False)):
        return None
    raw_path = getattr(args, "stats_path", None)
    path = Path(raw_path) if raw_path else DEFAULT_STATS_PATH
    return StatsStore(path)


def _make_series_runner(
    args: argparse.Namespace, mode: str, store: Optional[StatsStore]
) -> SeriesRunner:
    opponent = ""
    if mode in ("selfplay", "browser-selfplay"):
        opponent = str(getattr(args, "opponent_name", "") or "")
    difficulty = getattr(args, "difficulty", None) if mode == "browser-single" else None
    return SeriesRunner(
        max_games=int(getattr(args, "games", 1) or 1),
        stop_on_loss=bool(getattr(args, "stop_on_loss", False)),
        store=store,
        mode=mode,
        name=str(getattr(args, "name", "") or ""),
        opponent=opponent,
        difficulty=difficulty,
    )


def _poll_until(
    predicate: Callable[[], Any],
    timeout: float,
    poll: Optional[float] = None,
) -> Tuple[bool, Optional[str]]:
    """Poll ``predicate`` until truthy or ``timeout`` expires.

    Exceptions are treated as "not ready yet" so transient page/bridge errors
    during a restart do not abort the whole wait.  Returns ``(ready, detail)``;
    ``detail`` describes the last error/timeout when not ready.
    """
    interval = _REMATCH_POLL_S if poll is None else float(poll)
    limit = max(0.0, float(timeout))
    deadline = time.monotonic() + limit
    last_exc: Optional[Exception] = None
    while True:
        try:
            if predicate():
                return True, None
            last_exc = None
        except Exception as exc:
            last_exc = exc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if last_exc is not None:
                return False, f"last error: {last_exc!r}"
            return False, f"condition not met within {limit:.1f}s"
        time.sleep(min(max(interval, 0.001), remaining))


def _headless_state_in_game(st: Any) -> bool:
    """True only once the server has restarted a fresh, active headless game."""
    return (
        isinstance(st, dict)
        and st.get("status") == "in_game"
        and bool(st.get("gameActive"))
        and not bool(st.get("ended"))
    )


def _request_browser_single_rematch(
    browser_site: Any, args: argparse.Namespace
) -> Tuple[bool, Optional[str], bool]:
    """Start the next single-player game via SinglePlayerSite.restart()."""
    if browser_site is None:
        return False, "single-player browser site is not available", True
    difficulty = getattr(args, "difficulty", None) or "extreme"
    side = getattr(args, "side", None) or "black"
    try:
        ok = browser_site.restart(difficulty=difficulty, side=side)
    except Exception as exc:
        return False, f"restart raised {exc!r}", True
    if not ok:
        reason = getattr(browser_site, "last_error", None) or "restart returned False"
        return False, f"single-player restart failed: {reason}", True

    def _in_game() -> bool:
        snap = browser_site.snapshot()
        return isinstance(snap, dict) and bool(snap.get("in_game"))

    ready, detail = _poll_until(_in_game, _SINGLE_RESTART_TIMEOUT_S)
    if not ready:
        return False, f"single-player game did not become in_game: {detail}", True
    return True, None, True


def _request_headless_rematch(
    host: Any,
) -> Tuple[bool, Optional[str], bool]:
    """Ask/accept a rematch on the browser-free protocol and wait for in_game."""
    if host is None:
        return False, "headless client is not available", True
    try:
        res = host.rematch()
    except Exception as exc:
        return False, f"rematch raised {exc!r}", True
    rejected = (isinstance(res, dict) and res.get("ok") is False) or res is False
    if rejected:
        # The opponent may have requested/restarted first: our emit can then be
        # rejected as "not_ended" because the client is already in the new game.
        # That race is success, not a rematch failure.
        try:
            if _headless_state_in_game(host.state()):
                return True, None, True
        except Exception:
            pass
        reason = (res.get("reason") or res.get("error") or res) if isinstance(res, dict) else "rematch returned False"
        message = res.get("message") if isinstance(res, dict) else None
        detail = f"{reason}: {message}" if reason and message and str(message) not in str(reason) else str(reason)
        return False, f"rematch failed: {detail}", True
    ready, detail = _poll_until(
        lambda: _headless_state_in_game(host.state()),
        _HEADLESS_REMATCH_TIMEOUT_S,
    )
    if not ready:
        status = res.get("status") if isinstance(res, dict) else None
        return False, f"rematch did not restart the game (response status={status!r}): {detail}", True
    return True, None, True


def _request_browser_online_rematch(
    browser_site: Any,
) -> Tuple[bool, Optional[str], bool]:
    """Click Play Again / Accept rematch on the online-battle page."""
    if browser_site is None:
        return False, "browser site is not available", True
    try:
        ok = browser_site.rematch(timeout=_BROWSER_REMATCH_TIMEOUT_S)
    except Exception as exc:
        return False, f"browser rematch raised {exc!r}", True
    if not ok:
        reason = getattr(browser_site, "last_error", None) or "rematch returned False"
        return False, f"browser rematch failed: {reason}", True
    return True, None, True


def _request_rematch(
    mode: str,
    args: argparse.Namespace,
    browser_site: Any,
    host: Any,
) -> Tuple[bool, Optional[str], bool]:
    """Dispatch auto-rematch by mode.

    Returns ``(started, reason, attempted)``.  ``attempted=False`` means the
    mode intentionally has no automatic continuation (public matchmaking or an
    unsupported mode), which ends the loop gracefully instead of as an error.
    """
    if mode == "browser-single":
        return _request_browser_single_rematch(browser_site, args)
    if mode in _HEADLESS_REMATCH_MODES:
        return _request_headless_rematch(host)
    if mode in _BROWSER_ONLINE_REMATCH_MODES:
        return _request_browser_online_rematch(browser_site)
    if mode in _NO_REMATCH_MODES:
        return False, f"{mode} mode does not auto-rematch; requeue manually", False
    return False, f"mode {mode!r} does not support automatic rematch", False


def _legacy_result_out(
    run_dict: Dict[str, Any], final_state: Optional[Dict[str, Any]], is_browser: bool
) -> Dict[str, Any]:
    """Keep the historical RESULT=<json> payload, including final_state."""
    out: Dict[str, Any] = dict(run_dict)
    out["reason"] = out.get("reason") or ""
    if not isinstance(final_state, dict):
        return out
    try:
        res_obj = (
            (final_state.get("end_info") or final_state.get("result"))
            if is_browser
            else final_state.get("result")
        )
        if isinstance(res_obj, dict):
            res_obj = {k: res_obj.get(k) for k in ("outcome", "winner", "loser", "type", "reason")}
        out["final_state"] = {
            "status": final_state.get("status"),
            "result": res_obj,
            "moveNumber": (
                final_state.get("moveNumber")
                if not is_browser
                else len(final_state.get("moves") or [])
            ),
            "yourColor": final_state.get("yourColor") if not is_browser else final_state.get("my_color"),
            "ended": final_state.get("ended") if not is_browser else (final_state.get("status") == "ended"),
            "gameActive": final_state.get("gameActive") if not is_browser else bool(final_state.get("in_game")),
        }
    except Exception:
        pass
    return out


def _read_final_state(site_client: Any, is_browser: bool) -> Optional[Dict[str, Any]]:
    try:
        raw = site_client.snapshot() if is_browser else site_client.state()
    except Exception as exc:
        logging.getLogger("gomoku_bot").warning("could not read adapter final state: %r", exc)
        return None
    return raw if isinstance(raw, dict) else None


def _build_delay_policy(args: argparse.Namespace) -> Optional[DelayPolicy]:
    """Build a DelayPolicy only when any new delay option is active.

    With no explicit delay-max/dist/schedule and no long-think options this
    returns ``None`` so ``_play_series`` omits the ``delay_policy`` keyword
    entirely and BotController keeps its legacy delay path unchanged.
    """
    delay_dist = getattr(args, "delay_dist", None)
    delay_max = getattr(args, "delay_max", None)
    raw_schedule = getattr(args, "delay_schedule", "") or ""
    schedule = parse_schedule(raw_schedule)
    long_prob = getattr(args, "long_think_prob", 0.0)
    long_prob = 0.0 if long_prob is None else float(long_prob)
    long_extra = getattr(args, "long_think_extra", 0.0)
    long_extra = 0.0 if long_extra is None else float(long_extra)
    if not math.isfinite(long_prob) or not 0.0 <= long_prob <= 1.0:
        raise ValueError(f"长思考概率 long_think_prob 必须在 0 到 1 之间，当前为 {long_prob!r}")
    if not math.isfinite(long_extra) or long_extra < 0.0:
        raise ValueError(f"长思考加时 long_think_extra 不能为负数，当前为 {long_extra!r}")
    wants_policy = (
        delay_max is not None
        or delay_dist is not None
        or bool(schedule)
        or long_prob > 0
        or long_extra > 0
    )
    if not wants_policy:
        return None
    return DelayPolicy(
        mode=delay_dist or getattr(args, "delay_mode", "uniform"),
        min_s=getattr(args, "delay_min", 0.0),
        max_s=delay_max,
        seed=getattr(args, "delay_seed", None),
        long_think_prob=long_prob,
        long_think_extra=long_extra,
        schedule=schedule,
    )


def _play_series(
    args: argparse.Namespace,
    mode: str,
    *,
    engine: Any,
    site_client: Any,
    site_adapter: Any,
    browser_site: Any,
    runner: SeriesRunner,
    log_dir: Path,
    is_browser: bool,
    stamp: str,
) -> int:
    """Play up to ``runner.max_games`` games, rematching between finished ones.

    One fresh :class:`BotController` and one fresh per-game event log
    (``events_<mode>_<stamp>_g<index>.jsonl``) are created for every game.
    A series-wide DelayPolicy is built only when delay options request it.
    Prints ``GAME=`` per game, then optional ``RECORD=``/``SGF=``, then
    ``SUMMARY=``, ``GAMES=``, the final game's historical ``RESULT=`` line and
    optional ``CSV=``.  Returns 0 when every played game finished as
    ``ended``/``max_moves`` and any attempted rematch succeeded; game
    error/timeout/stopped or a failed rematch returns 1; invalid delay options
    return 2.
    """
    log = logging.getLogger("gomoku_bot")
    records_out: List[Dict[str, Any]] = []
    final_out: Optional[Dict[str, Any]] = None
    had_bad_status = False
    rematch_failed = False
    auto_rematch = bool(getattr(args, "auto_rematch", True))
    hint_only = bool(getattr(args, "hint_only", False))
    dry_run = bool(getattr(args, "dry_run", False) or hint_only)
    try:
        delay_policy = _build_delay_policy(args)
    except (ValueError, TypeError) as exc:
        print(f"DELAY_ERROR={exc}", file=sys.stderr, flush=True)
        log.error("invalid delay options: %s", exc)
        return 2

    while True:
        game_no = runner.games_played + 1
        event_path = log_dir / f"events_{mode}_{stamp}_g{game_no}.jsonl"
        controller_kwargs: Dict[str, Any] = {
            "time_ms": args.time_ms,
            "poll_interval": args.poll_interval,
            "confirm_timeout": args.confirm_timeout,
            "start_timeout": args.start_timeout,
            "max_moves": args.max_moves,
            "dry_run": dry_run,
            "click_delay": args.click_delay,
            "delay_min": args.delay_min,
            "delay_max": args.delay_max,
            "delay_mode": args.delay_mode,
            "delay_seed": args.delay_seed,
            "log_path": str(event_path),
        }
        if delay_policy is not None:
            controller_kwargs["delay_policy"] = delay_policy
        controller = BotController(engine, site_adapter, **controller_kwargs)
        result = controller.run()
        result_dict = result.to_dict()
        final_state = _read_final_state(site_client, is_browser)
        rec: GameRecord = runner.record_game(result_dict, final_state)
        rec_out = rec.to_dict()
        records_out.append(rec_out)
        print("GAME=" + json.dumps(rec_out, ensure_ascii=False), flush=True)

        no_stats = bool(getattr(args, "no_stats", False))
        no_records = bool(getattr(args, "no_records", False))
        if not no_stats and not no_records:
            moves = result_dict.get("moves") or []
            try:
                record_path = gamerecords.save_game(
                    rec.to_dict(),
                    moves,
                    final_state=final_state,
                    directory=getattr(args, "records_dir", None),
                )
            except Exception as exc:
                print(f"RECORD_ERROR={exc}", flush=True)
                log.warning("could not save game record: %s", exc)
            else:
                print("RECORD=" + str(record_path), flush=True)
                sgf_dir = getattr(args, "export_sgf", None)
                if sgf_dir:
                    sgf_target = Path(sgf_dir) / f"{Path(record_path).stem}.sgf"
                    try:
                        game_doc = dict(rec_out)
                        game_doc["moves"] = moves
                        sgf_path = gamerecords.export_sgf(game_doc, sgf_target)
                    except Exception as exc:
                        print(f"SGF_ERROR={exc}", flush=True)
                        log.warning("could not export SGF: %s", exc)
                    else:
                        print("SGF=" + str(sgf_path), flush=True)

        final_out = _legacy_result_out(result_dict, final_state, is_browser)
        if rec.status not in ("ended", "max_moves"):
            had_bad_status = True

        if not runner.should_continue(rec):
            break
        if not auto_rematch:
            log.info("auto-rematch disabled; ending series after game %d", rec.index)
            break
        started, reason, attempted = _request_rematch(mode, args, browser_site, site_client)
        if not started:
            if attempted:
                print("REMATCH_ERROR=" + str(reason), flush=True)
                log.warning("rematch failed after game %d: %s", rec.index, reason)
                rematch_failed = True
            else:
                print("REMATCH_SKIPPED=" + str(reason), flush=True)
                log.info("auto-rematch skipped after game %d: %s", rec.index, reason)
            break
        log.info("rematch accepted; starting game %d/%d", runner.games_played + 1, runner.max_games)

    summary = runner.summary()
    print("SUMMARY=" + json.dumps(summary, ensure_ascii=False), flush=True)
    print("GAMES=" + json.dumps(records_out, ensure_ascii=False), flush=True)
    if final_out is not None:
        print("RESULT=" + json.dumps(final_out, ensure_ascii=False), flush=True)
    export_csv = getattr(args, "export_csv", None)
    if export_csv:
        try:
            csv_path = gamerecords.export_csv(records_out, export_csv)
        except Exception as exc:
            print(f"CSV_ERROR={exc}", flush=True)
            log.warning("could not export CSV: %s", exc)
        else:
            print("CSV=" + str(csv_path), flush=True)
    return 1 if (had_bad_status or rematch_failed) else 0


def _run(args: argparse.Namespace, mode: str) -> int:
    log_dir = Path(args.log_dir).resolve() if args.log_dir else ROOT / "logs"
    log_path = _setup_logging(log_dir, args.verbose)
    logging.getLogger("gomoku_bot").info("mode=%s log=%s", mode, log_path)

    store = _make_stats_store(args)
    runner = _make_series_runner(args, mode, store)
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
            opponent_thread = threading.Thread(
                target=_scripted_opponent_loop,
                args=(guest, stop, 0.03, args.opponent_name),
                daemon=True,
            )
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
            opponent_thread = threading.Thread(
                target=_scripted_opponent_loop,
                args=(guest, stop, 0.03, args.opponent_name),
                daemon=True,
            )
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
        stamp = time.strftime("%Y%m%d_%H%M%S")
        return _play_series(
            args,
            mode,
            engine=engine,
            site_client=site_client,
            site_adapter=site_adapter,
            browser_site=browser_site,
            runner=runner,
            log_dir=log_dir,
            is_browser=is_browser,
            stamp=stamp,
        )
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


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"invalid positive integer: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError("--games must be >= 1")
    return number


def _probability_arg(value: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"invalid probability: {value!r}") from None
    if not math.isfinite(number) or not 0.0 <= number <= 1.0:
        raise argparse.ArgumentTypeError(f"--long-think-prob must be between 0 and 1, got {value!r}")
    return number


def _non_negative_float_arg(value: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from None
    if not math.isfinite(number) or number < 0.0:
        raise argparse.ArgumentTypeError(f"value must be a finite number >= 0, got {value!r}")
    return number


def _schedule_arg(value: str) -> str:
    try:
        parse_schedule(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None
    return value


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
    common.add_argument(
        "--delay-dist",
        choices=list(DISTRIBUTIONS),
        default=None,
        help="per-move delay distribution (default: follow --delay-mode)",
    )
    common.add_argument(
        "--long-think-prob",
        type=_probability_arg,
        default=0.0,
        help="probability in [0,1] of adding the long-think bonus",
    )
    common.add_argument(
        "--long-think-extra",
        type=_non_negative_float_arg,
        default=0.0,
        help="extra seconds added on a long-think move",
    )
    common.add_argument(
        "--delay-schedule",
        type=_schedule_arg,
        default="",
        help="comma-separated per-move delays in seconds; overrides the distribution",
    )
    common.add_argument("--dry-run", action="store_true", help="only print engine suggestions, never move")
    common.add_argument("--hint-only", action="store_true", help="compute and emit hints only; never click (same as --dry-run)")
    common.add_argument("--no-records", action="store_true", help="do not save replayable per-game JSON records")
    common.add_argument(
        "--records-dir",
        default=None,
        help="directory for replayable game records (default: games/records)",
    )
    common.add_argument("--export-sgf", default=None, metavar="DIR", help="also export each saved game as SGF into DIR")
    common.add_argument("--export-csv", default=None, metavar="PATH", help="export this series as CSV to PATH")
    common.add_argument("--log-dir", default=None)
    common.add_argument("--verbose", action="store_true")
    common.add_argument("--games", type=_positive_int, default=1, help="total games to play in this series (default: 1)")
    common.add_argument(
        "--auto-rematch",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="automatically ask/accept a rematch when --games > 1 (default: enabled)",
    )
    common.add_argument("--stop-on-loss", action="store_true", help="stop the series after the first recorded loss")
    common.add_argument(
        "--stats-path",
        default=None,
        help="JSONL history file for game statistics (default: games/history.jsonl)",
    )
    common.add_argument("--no-stats", action="store_true", help="do not read or write the persistent stats history")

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
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("已中断（Ctrl+C）", file=sys.stderr)
        return 130
    except Exception as exc:
        # Network / room-level protocol errors should read as one friendly line
        # instead of a full traceback (e.g. Cloudflare blocking the WebSocket).
        try:
            from .headless import HeadlessError

            is_headless_error = isinstance(exc, HeadlessError)
        except Exception:
            is_headless_error = False
        if is_headless_error:
            print(f"ERROR: gomoku.com 连接/协议失败：{exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main())
