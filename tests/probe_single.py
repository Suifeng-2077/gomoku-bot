"""Live probe of the gomoku.com single-player page (human vs site AI) via SinglePlayerSite.

Only the single-player page is touched; no online matchmaking / socket events.

Usage (from the project root):

    python tests/probe_single.py                          # extreme + black, 3 manual clicks, engine autoplay, white test, undo-sim + restart, easy full game
    python tests/probe_single.py --difficulty hard --moves 2
    python tests/probe_single.py --skip-white --skip-finish-easy --no-engine
    python tests/probe_single.py --debug-port 9222        # attach to a Chrome already listening

Outputs:
    logs/single_probe.log   human readable log
    logs/single_probe.json  structured report (checks, snapshots, timings, console tail)
    logs/single_ready.png / single_black_first_reply.png / single_black_moves.png / single_white_first.png /
    single_white.png / single_end.png
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku_bot.board import BLACK, EMPTY, WHITE  # noqa: E402
from gomoku_bot.single_site import DIFFICULTIES, SIDES, SinglePlayerSite, derive_snapshot  # noqa: E402

LOG_DIR = PROJECT_ROOT / "logs"

try:  # make Chinese output readable on a cp936/GBK console
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

SNAP_KEYS = (
    "in_game", "my_color", "my_turn", "status", "difficulty", "turn_text", "turn_state", "turn_class",
    "turn_consistent", "board_class", "board_color", "board_count", "selected_side", "preview",
    "provisional", "moves_inferred", "board_mismatch", "marker_cell", "result", "result_text",
    "end_overlay_visible", "start_overlay_visible", "hook_attached", "last_move",
)


def summarize(snap: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: snap.get(k) for k in SNAP_KEYS}
    out["moves"] = [list(m) for m in (snap.get("moves") or [])]
    out["moves_count"] = len(out["moves"])
    out["hook"] = {k: (snap.get("hook") or {}).get(k) for k in ("attached", "grid", "resets", "anomalies", "orderInferred")}
    return out


def board_from_moves(moves: List[Tuple[int, int, int]]) -> List[List[int]]:
    b = [[0] * 15 for _ in range(15)]
    for r, c, s in moves:
        b[r][c] = s
    return b


def alternates(moves: List[Tuple[int, int, int]]) -> bool:
    for i, (_, _, s) in enumerate(moves):
        if s != (BLACK if i % 2 == 0 else WHITE):
            return False
    return True


def free_cells_by_center(board: List[List[int]]) -> List[Tuple[int, int]]:
    cells = [(r, c) for r in range(15) for c in range(15) if board[r][c] == EMPTY]
    cells.sort(key=lambda rc: (abs(rc[0] - 7) + abs(rc[1] - 7), rc[0], rc[1]))
    return cells


class Probe:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.results: Dict[str, Any] = {
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "args": vars(args),
            "checks": [],
            "phases": {},
            "console_tail": [],
            "page_errors": [],
        }
        self.console: List[str] = []
        self.page_errors: List[str] = []
        self.log = logging.getLogger("probe_single")

    # ------------------------------------------------------------------ helpers
    def check(self, name: str, ok: bool, detail: Any = None) -> bool:
        rec = {"name": name, "ok": bool(ok), "t": round(time.time(), 3)}
        if detail is not None:
            rec["detail"] = detail
        self.results["checks"].append(rec)
        self.log.info("[%s] %s%s", "PASS" if ok else "FAIL", name, ("" if detail is None else f"  -> {detail}"))
        return bool(ok)

    def snap(self, site: SinglePlayerSite) -> Dict[str, Any]:
        return site.snapshot()

    def wait_until(self, site: SinglePlayerSite, pred: Callable[[Dict[str, Any]], bool], timeout: float,
                   poll: float = 0.05, collect_turn_texts: bool = False) -> Tuple[bool, Dict[str, Any], float, List[str]]:
        t0 = time.monotonic()
        deadline = t0 + timeout
        seen_texts: List[str] = []
        last: Dict[str, Any] = {}
        while True:
            try:
                last = site.snapshot()
            except Exception as exc:  # navigation/CF reload etc.
                self.log.debug("snapshot during wait failed: %r", exc)
                last = {}
            if collect_turn_texts:
                tt = last.get("turn_text")
                if tt and tt not in seen_texts:
                    seen_texts.append(tt)
            if last and pred(last):
                return True, last, time.monotonic() - t0, seen_texts
            if time.monotonic() >= deadline:
                return False, last, time.monotonic() - t0, seen_texts
            time.sleep(poll)

    def screenshot(self, site: SinglePlayerSite, name: str) -> Optional[str]:
        try:
            path = LOG_DIR / name
            site.page.screenshot(path=str(path), full_page=False)
            self.log.info("screenshot -> %s", path)
            return str(path)
        except Exception as exc:
            self.log.warning("screenshot %s failed: %r", name, exc)
            return None

    # ------------------------------------------------------------------ open
    def open_site(self, site: SinglePlayerSite) -> bool:
        phase: Dict[str, Any] = {"open_attempts": []}
        self.results["phases"]["open"] = phase
        t0 = time.monotonic()
        ok = False
        try:
            ok = site.open()
        except Exception as exc:
            self.log.warning("open() raised: %r", exc)
        phase["open_attempts"].append({"seconds": round(time.monotonic() - t0, 2), "ok": ok, "error": site.last_error, "info": dict(site.last_open_info)})
        self.log.info("open() -> %s in %.2fs err=%s info=%s", ok, time.monotonic() - t0, site.last_error, site.last_open_info)
        deadline = time.monotonic() + float(self.args.cf_wait)
        while not ok and time.monotonic() < deadline:
            time.sleep(1.0)
            t1 = time.monotonic()
            try:
                ok = site.wait_for_ready(timeout=min(5.0, max(1.0, deadline - time.monotonic())))
            except Exception as exc:
                self.log.warning("wait_for_ready raised: %r", exc)
                ok = False
            phase["open_attempts"].append({"seconds": round(time.monotonic() - t1, 2), "ok": ok, "error": site.last_error, "info": dict(site.last_open_info)})
            self.log.info("wait_for_ready() -> %s err=%s", ok, site.last_error)
        phase["ok"] = ok
        phase["elapsed_s"] = round(time.monotonic() - t0, 2)
        phase["error"] = site.last_error
        return ok

    # ------------------------------------------------------------------ main
    def run(self) -> int:
        args = self.args
        site = SinglePlayerSite(
            headless=False,
            user_data_dir=args.profile or None,
            url=args.url,
            mode="auto",
            cdp_url=args.cdp_url,
            debug_port=args.debug_port,
            ready_timeout=args.ready_timeout,
            start_timeout=args.start_timeout,
        )
        if args.debug_port or args.cdp_url:
            site.attach_existing = True
        exit_code = 1
        try:
            site.start()
            try:
                site.page.on("console", lambda msg: self.console.append(f"{msg.type}: {msg.text}"[:400]))
                site.page.on("pageerror", lambda err: self.page_errors.append(str(err)[:400]))
            except Exception as exc:
                self.log.debug("console hook failed: %r", exc)
            ok = self.open_site(site)
            if not ok:
                self.check("page_ready", False, {"last_error": site.last_error, "last_open_info": site.last_open_info})
                self.screenshot(site, "single_open_failed.png")
                return 1
            self.check("page_ready", True, {"seconds": site.last_open_info.get("seconds"), "url": site.last_open_info.get("url"), "title": site.last_open_info.get("title")})
            snap0 = self.snap(site)
            self.results["phases"]["initial"] = summarize(snap0)
            self.log.info("initial snapshot: %s", json.dumps(summarize(snap0), ensure_ascii=False))
            self.check("initial_board_225", snap0["board_count"] == 225, snap0["board_count"])
            self.check("initial_hook_attached", bool(snap0["hook_attached"]), snap0.get("hook"))
            self.check("initial_status_idle", snap0["status"] == "idle", snap0["status"])
            self.check("initial_in_game_false", snap0["in_game"] is False, snap0["in_game"])
            self.check("initial_moves_empty", snap0["moves"] == [], snap0["moves"])
            self.screenshot(site, "single_ready.png")

            diff = args.difficulty
            self.results["phases"]["black"] = self.run_black(site, diff, args.moves)
            if not args.skip_white:
                self.results["phases"]["white"] = self.run_white(site, diff)
            if not args.skip_undo_sim:
                self.run_undo_sim(site)
            if not args.skip_finish_easy:
                self.results["phases"]["finish_easy"] = self.run_finish_easy(site)
            failed = [c["name"] for c in self.results["checks"] if not c["ok"]]
            self.results["failed_checks"] = failed
            exit_code = 0 if not failed else 1
            return exit_code
        except Exception as exc:
            self.log.exception("probe crashed")
            self.results["crash"] = {"error": repr(exc), "traceback": traceback.format_exc()}
            return 2
        finally:
            self.results["console_tail"] = self.console[-80:]
            self.results["page_errors"] = self.page_errors[-40:]
            try:
                site.close()
            except Exception as exc:
                self.log.warning("site.close failed: %r", exc)
            self.results["finished_at"] = datetime.now().isoformat(timespec="seconds")
            self.results["exit_code"] = exit_code
            self.write_report()

    def write_report(self) -> None:
        try:
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            out = Path(self.args.out) if self.args.out else LOG_DIR / "single_probe.json"
            if not out.is_absolute():
                out = PROJECT_ROOT / out
            out.write_text(json.dumps(self.results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            self.log.info("report -> %s", out)
        except Exception as exc:
            self.log.warning("write report failed: %r", exc)

    # ------------------------------------------------------------------ phases
    def play_one_round(self, site: SinglePlayerSite, label: str, target_player_moves: int, ai_timeout: float,
                       engine: Any = None, time_ms: int = 800, max_rounds: int = 80) -> Dict[str, Any]:
        """Click (engine or center heuristic) whenever it is our turn until target met / ended."""
        phase: Dict[str, Any] = {"rounds": [], "ai_timeouts": 0}
        player_moves_done = 0
        for _ in range(max_rounds):
            snap = self.snap(site)
            if snap.get("status") == "ended":
                break
            if not snap.get("in_game") or not snap.get("my_turn"):
                ok, snap, elapsed, texts = self.wait_until(
                    site, lambda s: bool(s.get("my_turn")) or s.get("status") == "ended", ai_timeout, collect_turn_texts=True)
                if not ok:
                    phase["ai_timeouts"] += 1
                    phase["last_timeout_snapshot"] = summarize(snap)
                    self.log.warning("[%s] wait for my turn timed out after %.1fs: %s", label, elapsed, summarize(snap))
                    break
            if snap.get("status") == "ended":
                break
            moves_before = list(snap.get("moves") or [])
            if engine is not None:
                t_e = time.monotonic()
                row, col = engine.best_move(moves_before, snap["my_color"], time_ms=time_ms)
                engine_s = round(time.monotonic() - t_e, 3)
            else:
                board = snap["board"]
                free = free_cells_by_center(board)
                if not free:
                    break
                row, col = free[0]
                engine_s = None
            if int(snap["board"][row][col]) != EMPTY:
                self.check(f"{label}: engine move on empty cell", False, [row, col])
                break
            t_click = time.monotonic()
            dispatched = site.click_cell(row, col)
            click_info = dict(site.last_click_info)
            if not dispatched:
                self.check(f"{label}: click dispatched at {(row, col)}", False, {"last_error": site.last_error, "moves_before": len(moves_before)})
                break
            n_after_click = len(moves_before) + 1
            ok_ai, snap_ai, ai_s, texts = self.wait_until(
                site,
                lambda s: s.get("status") == "ended" or (len(s.get("moves") or []) >= n_after_click + 1 and bool(s.get("my_turn"))),
                ai_timeout, collect_turn_texts=True)
            rec = {
                "player_move": [row, col], "engine_s": engine_s, "click": click_info,
                "ai_reply_s": round(ai_s, 3), "ai_reply_ok": bool(ok_ai), "turn_texts_seen": texts,
                "moves_after": [list(m) for m in (snap_ai.get("moves") or [])],
                "status_after": snap_ai.get("status"), "my_turn_after": snap_ai.get("my_turn"),
                "last_move": snap_ai.get("last_move"), "result": snap_ai.get("result"),
            }
            phase["rounds"].append(rec)
            player_moves_done += 1
            self.log.info("[%s] round %d: click (%d,%d) engine_s=%s click_confirmed=%s ai_reply_s=%.2f ok=%s moves=%d status=%s turn_texts=%s",
                          label, player_moves_done, row, col, engine_s, click_info.get("confirmed"), ai_s, ok_ai,
                          len(rec["moves_after"]), snap_ai.get("status"), texts)
            if not ok_ai:
                phase["ai_timeouts"] += 1
                phase["last_timeout_snapshot"] = summarize(snap_ai)
                break
            if snap_ai.get("status") == "ended":
                break
            if player_moves_done >= target_player_moves:
                break
        phase["player_moves_done"] = player_moves_done
        phase["final"] = summarize(self.snap(site))
        return phase

    def run_black(self, site: SinglePlayerSite, difficulty: str, manual_moves: int) -> Dict[str, Any]:
        args = self.args
        phase: Dict[str, Any] = {}
        self.log.info("===== phase BLACK (%s) =====", difficulty)
        t0 = time.monotonic()
        ok = site.start_game(difficulty=difficulty, side="black", timeout=args.start_timeout)
        phase["start"] = {"ok": ok, "elapsed_s": round(time.monotonic() - t0, 2), "info": dict(site.last_start_info), "error": site.last_error}
        self.log.info("start_game(%s, black) -> %s in %.2fs info=%s err=%s", difficulty, ok, time.monotonic() - t0, site.last_start_info, site.last_error)
        self.check("black: start_game returned True", ok, site.last_error)
        snap = self.snap(site)
        phase["after_start"] = summarize(snap)
        self.log.info("after start: %s", json.dumps(summarize(snap), ensure_ascii=False))
        if not ok:
            return phase
        self.check("black: in_game", snap["in_game"] is True)
        self.check("black: my_color black", snap["my_color"] == "black", snap["my_color"])
        self.check("black: my_turn", snap["my_turn"] is True, {"turn_state": snap["turn_state"], "turn_text": snap["turn_text"]})
        self.check("black: status playing", snap["status"] == "playing", snap["status"])
        self.check("black: difficulty applied", snap["difficulty"] == difficulty, snap["difficulty"])
        self.check("black: moves empty at start", snap["moves"] == [], snap["moves"])
        self.check("black: start overlay hidden", snap["start_overlay_visible"] is False, snap["start_overlay_visible"])
        self.check("black: hook resets advanced", int((snap.get("hook") or {}).get("resets") or 0) >= 1, (snap.get("hook") or {}).get("resets"))
        phase["turn_text_black"] = snap["turn_text"]
        phase["turn_class_black"] = snap["turn_class"]

        # --- first click + immediate AI-thinking observation + refusal checks
        row, col = 7, 7
        self.check("black: center empty", snap["board"][row][col] == EMPTY, snap["board"][row][col])
        t_click = time.monotonic()
        dispatched = site.click_cell(row, col)
        click_info = dict(site.last_click_info)
        phase["first_click"] = {"dispatched": dispatched, "info": click_info, "error": site.last_error}
        self.check("black: first click dispatched", dispatched, site.last_error)
        if not dispatched:
            return phase
        self.check("black: click confirmed", bool(click_info.get("confirmed")), click_info)
        s_think = self.snap(site)
        phase["right_after_click"] = summarize(s_think)
        self.log.info("right after click: %s", json.dumps(summarize(s_think), ensure_ascii=False))
        thinking_observed = (s_think["turn_state"] == "ai") and (s_think["my_turn"] is False)
        phase["ai_thinking_observed"] = thinking_observed
        phase["turn_text_ai"] = s_think["turn_text"] if thinking_observed else None
        phase["turn_class_ai"] = s_think["turn_class"] if thinking_observed else None
        if thinking_observed:
            self.check("black: AI thinking -> my_turn False, in_game stays True", s_think["in_game"] is True and s_think["my_turn"] is False,
                       {"turn_state": s_think["turn_state"], "turn_text": s_think["turn_text"], "turn_class": s_think["turn_class"]})
            self.check("black: moves contains player's stone while AI thinks", len(s_think["moves"]) >= 1 and s_think["moves"][0] == (row, col, BLACK), s_think["moves"][:3])
            # click while AI thinking must be refused
            free_now = free_cells_by_center(s_think["board"])
            if free_now and s_think["my_turn"] is False:
                r2, c2 = free_now[0]
                refused = site.click_cell(r2, c2)
                phase["click_while_ai_thinking"] = {"cell": [r2, c2], "returned": refused, "last_error": site.last_error}
                self.check("black: click while AI thinking refused", refused is False, site.last_error)
        else:
            self.log.warning("AI reply arrived before the thinking state could be sampled (or class not ai-turn): %s", summarize(s_think))

        # --- wait for AI reply
        site.last_error = None
        ok_ai, snap2, ai_s, texts = self.wait_until(
            site, lambda s: s.get("status") == "ended" or (len(s.get("moves") or []) >= 2 and bool(s.get("my_turn"))),
            args.ai_timeout, collect_turn_texts=True)
        phase["first_ai_reply"] = {"ok": ok_ai, "seconds": round(ai_s, 3), "turn_texts_seen": texts}
        phase["after_ai_reply"] = summarize(snap2)
        self.log.info("after AI reply (%.2fs, ok=%s, texts=%s): %s", ai_s, ok_ai, texts, json.dumps(summarize(snap2), ensure_ascii=False))
        self.check("black: AI replied", ok_ai and len(snap2.get("moves") or []) == 2, {"moves": snap2.get("moves"), "status": snap2.get("status"), "last_error": site.last_error})
        if ok_ai:
            mv = snap2["moves"]
            self.check("black: move order (7,7,1) then AI white", mv[0] == (7, 7, BLACK) and mv[1][2] == WHITE and mv[1][:2] != (7, 7), mv)
            self.check("black: moves alternate black/white", alternates(mv), mv)
            self.check("black: moves not inferred", snap2["moves_inferred"] is False and snap2["board_mismatch"] is False, {"moves_inferred": snap2["moves_inferred"], "board_mismatch": snap2["board_mismatch"]})
            self.check("black: board equals moves reconstruction", snap2["board"] == board_from_moves(mv))
            self.check("black: last_move == moves[-1]", snap2["last_move"] == {"row": mv[-1][0], "col": mv[-1][1], "stone": mv[-1][2]}, snap2["last_move"])
            self.check("black: my_turn restored True", snap2["my_turn"] is True, {"turn_state": snap2["turn_state"], "turn_text": snap2["turn_text"], "turn_consistent": snap2["turn_consistent"]})
            self.check("black: in_game still True", snap2["in_game"] is True and snap2["status"] == "playing")
            self.check("black: marker on last move", snap2["marker_cell"] == [mv[-1][0], mv[-1][1]], snap2["marker_cell"])
            # occupied cell refused
            refused = site.click_cell(7, 7)
            phase["click_occupied"] = {"returned": refused, "last_error": site.last_error}
            self.check("black: occupied cell click refused", refused is False and "occupied" in (site.last_error or ""), site.last_error)
            self.screenshot(site, "single_black_first_reply.png")

        # --- remaining manual clicks (center heuristic)
        remaining = max(0, manual_moves - 1)
        if remaining > 0 and snap2.get("status") != "ended":
            phase["manual_more"] = self.play_one_round(site, "black-manual", remaining, args.ai_timeout)
            final = self.snap(site)
            mv = final.get("moves") or []
            if final.get("status") != "ended":
                self.check("black: manual rounds all got AI replies", phase["manual_more"].get("ai_timeouts", 0) == 0 and len(mv) >= 2 * manual_moves, {"moves": len(mv), "timeouts": phase["manual_more"].get("ai_timeouts")})
            self.check("black: order/moves/board consistent after manual rounds", alternates(mv) and final["board"] == board_from_moves(mv) and final["moves_inferred"] is False, {"moves": [list(m) for m in mv][:12], "mismatch": final["board_mismatch"]})
            self.check("black: marker still on last move", final["marker_cell"] == ([mv[-1][0], mv[-1][1]] if mv else None), final["marker_cell"])

        self.screenshot(site, "single_black_moves.png")

        # --- optional engine autoplay (Rapfi native) for a few more moves
        if args.engine_moves > 0 and not args.no_engine and self.snap(site).get("status") != "ended":
            from gomoku_bot.engine import RapfiEngine

            engine = None
            try:
                t_e = time.monotonic()
                engine = RapfiEngine(time_ms=args.time_ms, threads=2)
                engine.start()
                phase["engine_start_s"] = round(time.monotonic() - t_e, 2)
                self.log.info("RapfiEngine started in %.2fs", phase["engine_start_s"])
                phase["engine_autoplay"] = self.play_one_round(site, "black-engine", args.engine_moves, args.ai_timeout, engine=engine, time_ms=args.time_ms)
                final = self.snap(site)
                mv = final.get("moves") or []
                self.check("black: engine autoplay progressed", phase["engine_autoplay"].get("player_moves_done", 0) >= 1, phase["engine_autoplay"].get("player_moves_done"))
                self.check("black: alternation+board consistent after engine moves", alternates(mv) and final["board"] == board_from_moves(mv) and final["moves_inferred"] is False, {"moves": len(mv), "status": final.get("status")})
            except Exception as exc:
                phase["engine_error"] = repr(exc)
                self.log.exception("engine autoplay failed")
                self.check("black: engine autoplay ran", False, repr(exc))
            finally:
                if engine is not None:
                    try:
                        engine.close()
                    except Exception:
                        pass
        phase["final"] = summarize(self.snap(site))
        self.results["phases"]["black"] = phase
        return phase

    def run_white(self, site: SinglePlayerSite, difficulty: str) -> Dict[str, Any]:
        args = self.args
        phase: Dict[str, Any] = {}
        self.log.info("===== phase WHITE (%s) =====", difficulty)
        t0 = time.monotonic()
        timeout = max(float(args.start_timeout), float(args.white_timeout))
        ok = site.start_game(difficulty=difficulty, side="white", timeout=timeout)
        phase["start"] = {"ok": ok, "elapsed_s": round(time.monotonic() - t0, 2), "info": dict(site.last_start_info), "error": site.last_error}
        self.log.info("start_game(%s, white) -> %s in %.2fs info=%s err=%s", difficulty, ok, time.monotonic() - t0, site.last_start_info, site.last_error)
        self.check("white: start_game returned True (AI first stone placed, my turn)", ok, site.last_error)
        snap = self.snap(site)
        phase["after_start"] = summarize(snap)
        self.log.info("white after start: %s", json.dumps(summarize(snap), ensure_ascii=False))
        if not ok:
            return phase
        mv = snap["moves"]
        self.check("white: my_color white", snap["my_color"] == "white", {"my_color": snap["my_color"], "board_class": snap["board_class"]})
        self.check("white: in_game playing", snap["in_game"] is True and snap["status"] == "playing", snap["status"])
        self.check("white: AI placed black first stone", len(mv) >= 1 and mv[0][2] == BLACK, mv)
        self.check("white: my_turn True after AI first move", snap["my_turn"] is True, {"turn_state": snap["turn_state"], "turn_text": snap["turn_text"], "turn_consistent": snap["turn_consistent"]})
        self.check("white: moves alternate", alternates(mv), mv)
        self.check("white: board equals moves reconstruction", snap["board"] == board_from_moves(mv) and snap["moves_inferred"] is False, {"mismatch": snap["board_mismatch"]})
        phase["turn_text_white"] = snap["turn_text"]
        phase["turn_class_white"] = snap["turn_class"]
        self.screenshot(site, "single_white_first.png")

        # one white move + AI reply
        free = free_cells_by_center(snap["board"])
        if free and snap.get("my_turn"):
            row, col = free[0]
            n0 = len(mv)
            dispatched = site.click_cell(row, col)
            phase["white_click"] = {"cell": [row, col], "dispatched": dispatched, "info": dict(site.last_click_info), "error": site.last_error}
            self.check("white: white click dispatched", dispatched, site.last_error)
            if dispatched:
                ok_ai, snap2, ai_s, texts = self.wait_until(
                    site, lambda s: s.get("status") == "ended" or (len(s.get("moves") or []) >= n0 + 2 and bool(s.get("my_turn"))),
                    args.ai_timeout, collect_turn_texts=True)
                phase["white_ai_reply"] = {"ok": ok_ai, "seconds": round(ai_s, 3), "turn_texts_seen": texts, "after": summarize(snap2)}
                self.log.info("white AI reply (%.2fs ok=%s texts=%s): %s", ai_s, ok_ai, texts, json.dumps(summarize(snap2), ensure_ascii=False))
                mv2 = snap2.get("moves") or []
                self.check("white: AI replied to white move", ok_ai and len(mv2) == n0 + 2 and mv2[n0] == (row, col, WHITE) and mv2[-1][2] == BLACK, mv2)
                self.check("white: my_turn restored after AI reply", snap2.get("my_turn") is True, {"turn_state": snap2.get("turn_state"), "turn_text": snap2.get("turn_text")})
                self.check("white: board/order consistent after white round", alternates(mv2) and snap2["board"] == board_from_moves(mv2) and snap2["moves_inferred"] is False, {"moves": len(mv2), "mismatch": snap2.get("board_mismatch")})
        phase["final"] = summarize(self.snap(site))
        self.screenshot(site, "single_white.png")
        self.results["phases"]["white"] = phase
        return phase

    def run_undo_sim(self, site: SinglePlayerSite) -> Dict[str, Any]:
        """Validate hook pruning (undo) + restart() without touching the rewarded-ad buttons.

        ``undoMove()`` calls ``removeStone()`` on the last AI stone and then the player's
        stone, i.e. it empties those two intersections.  The closure is unreachable, so we
        reproduce exactly that DOM effect and check that the observer prunes the recorded
        moves; then ``restart()`` (start buttons, not the ad-gated #single-restart) must
        give a fresh board with resets advanced.
        """
        args = self.args
        phase: Dict[str, Any] = {}
        self.log.info("===== phase UNDO-SIM + RESTART =====")
        ok = site.start_game(difficulty="easy", side="black", timeout=args.start_timeout)
        self.check("undo-sim: easy black game started", ok, site.last_error)
        if not ok:
            return phase
        if not site.click_cell(7, 7):
            self.check("undo-sim: click (7,7)", False, site.last_error)
            return phase
        ok_ai, snap, ai_s, _ = self.wait_until(
            site, lambda s: s.get("status") == "ended" or (len(s.get("moves") or []) >= 2 and bool(s.get("my_turn"))), args.ai_timeout)
        self.check("undo-sim: two stones placed", ok_ai and len(snap.get("moves") or []) == 2, snap.get("moves"))
        if not ok_ai:
            return phase
        cells = [[m[0], m[1]] for m in reversed(snap["moves"])]  # AI stone first, then player's (as undoMove does)
        resets_before = int((snap.get("hook") or {}).get("resets") or 0)
        res = site.page.evaluate(
            """(args) => {
                const removed = [];
                for (const rc of args.cells) {
                    const cell = document.querySelector('#single-player-board .board-intersection[data-row="' + rc[0] + '"][data-col="' + rc[1] + '"]');
                    if (!cell) continue;
                    while (cell.firstChild) cell.removeChild(cell.firstChild);
                    removed.push(rc);
                }
                return {removed: removed};
            }""",
            {"cells": cells},
        )
        time.sleep(0.15)
        after = self.snap(site)
        phase["after_simulated_undo"] = summarize(after)
        self.log.info("after simulated undo of %s: %s", cells, json.dumps(summarize(after), ensure_ascii=False))
        self.check("undo-sim: DOM stones removed", len(res.get("removed") or []) == 2, res)
        self.check("undo-sim: hook pruned both moves", after["moves"] == [], after["moves"])
        self.check("undo-sim: board empty after undo", all(v == 0 for row in after["board"] for v in row))
        self.check("undo-sim: moves not inferred / no mismatch", after["moves_inferred"] is False and after["board_mismatch"] is False,
                   {"moves_inferred": after["moves_inferred"], "board_mismatch": after["board_mismatch"]})
        self.check("undo-sim: last_move cleared", after["last_move"] is None, after["last_move"])
        self.check("undo-sim: hook resets unchanged by undo", int((after.get("hook") or {}).get("resets") or 0) == resets_before, after.get("hook"))
        # restart() via the start buttons (not the ad-gated #single-restart)
        t0 = time.monotonic()
        ok_r = site.restart(timeout=args.start_timeout)
        phase["restart"] = {"ok": ok_r, "elapsed_s": round(time.monotonic() - t0, 2), "error": site.last_error, "info": dict(site.last_start_info)}
        self.check("restart: returned True", ok_r, site.last_error)
        snap_r = self.snap(site)
        phase["after_restart"] = summarize(snap_r)
        self.log.info("after restart(): %s", json.dumps(summarize(snap_r), ensure_ascii=False))
        if ok_r:
            self.check("restart: fresh game (in_game, my_turn, black, easy)", snap_r["in_game"] is True and snap_r["my_turn"] is True
                       and snap_r["my_color"] == "black" and snap_r["difficulty"] == "easy", {"status": snap_r["status"], "my_color": snap_r["my_color"], "difficulty": snap_r["difficulty"]})
            self.check("restart: board cleared (moves empty)", snap_r["moves"] == [] and all(v == 0 for row in snap_r["board"] for v in row), snap_r["moves"])
            self.check("restart: hook resets advanced", int((snap_r.get("hook") or {}).get("resets") or 0) > resets_before, {"before": resets_before, "after": (snap_r.get("hook") or {}).get("resets")})
        self.results["phases"]["undo_sim"] = phase
        return phase

    def run_finish_easy(self, site: SinglePlayerSite) -> Dict[str, Any]:
        """Play a full game against the easy AI with Rapfi to validate end-of-game detection."""
        args = self.args
        phase: Dict[str, Any] = {}
        self.log.info("===== phase FINISH-EASY =====")
        t0 = time.monotonic()
        ok = site.start_game(difficulty="easy", side="black", timeout=args.start_timeout)
        phase["start"] = {"ok": ok, "elapsed_s": round(time.monotonic() - t0, 2), "info": dict(site.last_start_info), "error": site.last_error}
        self.check("easy: start_game returned True", ok, site.last_error)
        if not ok:
            return phase
        from gomoku_bot.engine import RapfiEngine

        engine = None
        try:
            engine = RapfiEngine(time_ms=args.easy_time_ms, threads=2)
            engine.start()
            phase["play"] = self.play_one_round(site, "easy-finish", 10 ** 6, args.ai_timeout, engine=engine, time_ms=args.easy_time_ms, max_rounds=args.easy_max_player_moves)
        except Exception as exc:
            phase["error"] = repr(exc)
            self.log.exception("easy finish failed")
        finally:
            if engine is not None:
                try:
                    engine.close()
                except Exception:
                    pass
        final = self.snap(site)
        phase["final"] = summarize(final)
        mv = final.get("moves") or []
        self.log.info("easy finish final: status=%s in_game=%s result=%s moves=%d", final.get("status"), final.get("in_game"), final.get("result"), len(mv))
        if final.get("status") == "ended":
            self.check("easy: end detected (in_game False, status ended)", final["in_game"] is False and final["status"] == "ended", {"status": final["status"], "in_game": final["in_game"]})
            self.check("easy: result parsed", bool(final.get("result")) and final["result"].get("outcome") in ("win", "lose", "draw"), final.get("result"))
            self.check("easy: result_text non-empty", bool(final.get("result_text")), final.get("result_text"))
            self.check("easy: board/order consistent at end", alternates(mv) and final["board"] == board_from_moves(mv) and final["moves_inferred"] is False, {"moves": len(mv), "mismatch": final.get("board_mismatch")})
            self.check("easy: end overlay visible", final.get("end_overlay_visible") is True, final.get("end_overlay_visible"))
            # clicking after the end must be refused
            refused = site.click_cell(*free_cells_by_center(final["board"])[0]) if free_cells_by_center(final["board"]) else False
            phase["click_after_end"] = {"returned": refused, "last_error": site.last_error}
            self.check("easy: click after end refused", refused is False, site.last_error)
            self.screenshot(site, "single_end.png")
        else:
            self.check("easy: game finished within budget", False, {"status": final.get("status"), "moves": len(mv), "player_moves": (phase.get("play") or {}).get("player_moves_done")})
        self.results["phases"]["finish_easy"] = phase
        return phase


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Probe gomoku.com single-player adapter (SinglePlayerSite)")
    p.add_argument("--difficulty", choices=list(DIFFICULTIES), default="extreme")
    p.add_argument("--side", choices=list(SIDES), default="black")
    p.add_argument("--moves", type=int, default=3, help="manual player clicks in the black test")
    p.add_argument("--engine-moves", type=int, default=3, help="extra player moves played by native RapfiEngine")
    p.add_argument("--no-engine", action="store_true")
    p.add_argument("--time-ms", type=int, default=800, help="RapfiEngine thinking time per move (probe)")
    p.add_argument("--easy-time-ms", type=int, default=500)
    p.add_argument("--easy-max-player-moves", type=int, default=80)
    p.add_argument("--skip-white", action="store_true")
    p.add_argument("--skip-undo-sim", action="store_true")
    p.add_argument("--skip-finish-easy", action="store_true")
    p.add_argument("--cf-wait", type=float, default=45.0)
    p.add_argument("--ready-timeout", type=float, default=30.0)
    p.add_argument("--start-timeout", type=float, default=40.0)
    p.add_argument("--white-timeout", type=float, default=90.0)
    p.add_argument("--ai-timeout", type=float, default=120.0)
    p.add_argument("--profile", default=None)
    p.add_argument("--url", default="https://www.gomoku.com/zh-cn/single-player/")
    p.add_argument("--cdp-url", default=None)
    p.add_argument("--debug-port", type=int, default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--log", default=None)
    return p


def setup_logging(path: Path) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in list(root.handlers):
        root.removeHandler(h)
    fh = logging.FileHandler(path, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    logging.getLogger("gomoku_bot.engine").setLevel(logging.WARNING)
    logging.getLogger("gomoku_bot.single_site").setLevel(logging.INFO)


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    log_path = Path(args.log) if args.log else LOG_DIR / "single_probe.log"
    if not log_path.is_absolute():
        log_path = PROJECT_ROOT / log_path
    setup_logging(log_path)
    probe = Probe(args)
    code = probe.run()
    log = logging.getLogger("probe_single")
    passed = sum(1 for c in probe.results.get("checks", []) if c["ok"])
    total = len(probe.results.get("checks", []))
    log.info("===== probe finished: exit=%s checks %d/%d passed =====", code, passed, total)
    if probe.results.get("failed_checks"):
        log.info("failed checks: %s", probe.results["failed_checks"])
    return code


if __name__ == "__main__":
    sys.exit(main())
