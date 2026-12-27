#!/usr/bin/env python3
"""Independent GUI acceptance smoke test for the single-player mode.

Target: GomokuGui mode 「浏览器·单人人机对战」 (worker slug ``browser-single``)
driven through the real Tk widgets (StringVars + btn_start.invoke() /
btn_stop.invoke()) with the Tk event loop pumped by ``root.update()``.

Cases (``--only`` accepts a comma separated subset):
    easy_black        easy + black, full game vs the site AI, winner/loser shown
    extreme_white     extreme + white, max_moves=3: AI moves first, bot auto-clicks 3 whites
    config_roundtrip  saved gui_config contains single_difficulty/single_side; next launch restores
    extreme_stop      extreme + white long game: press stop after first click, buttons/log recover
    log_text          log box non-empty and contains start / single started / clicks / RESULT / stop

This file lives in ``tests/manual/``; ``ROOT`` is the nearest ancestor of this
file that contains the ``gomoku_bot`` package (normally ``parents[2]``), so
``ROOT/logs``, ``ROOT/gomoku_bot``, ``ROOT/profiles`` and ``ROOT/gui_config.json``
all stay anchored at the project root regardless of the current directory.
The self-reinvocation for ``restore_check`` uses this file's absolute path
with ``cwd=ROOT``, so it keeps working after the move.

The real GUI persists its config to ROOT/gui_config.json and loads it at start.
To keep the user's saved configuration untouched, this harness redirects
``gomoku_bot.gui.load_config`` / ``save_config`` to the QA-scoped file
``logs/gui_single_qa_config.json`` (the real functions still do validation and
atomic writes).  The root gui_config.json hash is recorded before/after.

Only the single-player page is used; no online matchmaking is touched.
Outputs (all inside the QA scope): logs/gui_single_qa_results.json,
logs/gui_single_qa_*.png, logs/gui_single_qa_*events.jsonl,
logs/gui_single_qa_config*.json.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Locate the project root: the nearest ancestor that contains the gomoku_bot
# package.  For tests/manual/gui_single_smoke.py this is parents[2].
ROOT = next(
    (p for p in Path(__file__).resolve().parents if (p / "gomoku_bot").is_dir()),
    Path(__file__).resolve().parents[2],
)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

import gomoku_bot.gui as gui_mod  # noqa: E402
from gomoku_bot.gui import MODES, GomokuGui  # noqa: E402
from gomoku_bot.gui_config import DEFAULT_CONFIG  # noqa: E402
from gomoku_bot.gui_config import load_config as _real_load_config  # noqa: E402
from gomoku_bot.gui_config import save_config as _real_save_config  # noqa: E402

LOGS = ROOT / "logs"
RESULTS_PATH = LOGS / "gui_single_qa_results.json"
QA_CONFIG_PATH = LOGS / "gui_single_qa_config.json"
ROOT_CONFIG_PATH = ROOT / "gui_config.json"
SINGLE_MODE_LABEL = "浏览器·单人人机对战"

STAR_FILL = "#5b3a1a"
BLACK_FILL = "#111111"
WHITE_FILL = "#f5f5f5"
MARKER_FILL = "#e53935"

ALL_CASES = ["easy_black", "extreme_white", "config_roundtrip", "extreme_stop", "log_text"]

SINGLE_BASE = dict(
    mode=SINGLE_MODE_LABEL,
    name="QA_SingleBot",
    opponent="QA_Dummy",
    time="500",
    threads="2",
    strength="100",
    delay_min="0.2",
    delay_max="0.5",
    seed="42",
    max_moves="100",
    invite="",
    cf_wait="45",
    difficulty="easy",
    side="black",
)


# --------------------------------------------------------------------------- utils
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return None


def mtime_iso(path: Path) -> Optional[str]:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    except Exception:
        return None


def read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def pump(root: tk.Tk, seconds: float = 0.05) -> None:
    end = time.monotonic() + seconds
    while True:
        try:
            root.update()
        except tk.TclError:
            return
        if time.monotonic() >= end:
            break
        time.sleep(0.01)


def wait_for(root: tk.Tk, pred: Callable[[], bool], timeout: float, interval: float = 0.05) -> Tuple[bool, float]:
    t0 = time.monotonic()
    while True:
        try:
            root.update()
        except tk.TclError:
            return False, time.monotonic() - t0
        try:
            if pred():
                return True, time.monotonic() - t0
        except Exception:
            pass
        if time.monotonic() - t0 >= timeout:
            return False, time.monotonic() - t0
        time.sleep(interval)


def btn_state(btn: Any) -> str:
    try:
        return "disabled" if btn.instate(["disabled"]) else "normal"
    except Exception:
        try:
            return str(btn.cget("state"))
        except Exception:
            return "unknown"


def set_vars(g: GomokuGui, **kw: Any) -> None:
    mapping = {
        "mode": g.v_mode,
        "name": g.v_name,
        "opponent": g.v_opponent,
        "time": g.v_time,
        "threads": g.v_threads,
        "strength": g.v_strength,
        "delay_min": g.v_delay_min,
        "delay_max": g.v_delay_max,
        "seed": g.v_seed,
        "max_moves": g.v_max_moves,
        "invite": g.v_invite,
        "cf_wait": g.v_cf_wait,
        "difficulty": g.v_difficulty,
        "side": g.v_side,
    }
    for key, value in kw.items():
        if key not in mapping:
            raise KeyError(key)
        mapping[key].set(str(value))


def ui_state(g: GomokuGui) -> Dict[str, Any]:
    return {
        "running": bool(g.running),
        "status": g.v_status.get(),
        "btn_start": btn_state(g.btn_start),
        "btn_stop": btn_state(g.btn_stop),
        "stop_event": bool(g.stop_event.is_set()),
        "worker_alive": bool(g.worker is not None and g.worker.is_alive()),
        "mode": g.v_mode.get(),
        "difficulty": g.v_difficulty.get(),
        "side": g.v_side.get(),
        "max_moves": g.v_max_moves.get(),
        "time_ms": g.v_time.get(),
    }


def log_text(g: GomokuGui) -> str:
    try:
        return g.log_text.get("1.0", "end")
    except Exception as exc:  # pragma: no cover
        return f"<log read failed: {exc!r}>"


def log_tail(text: str, n: int = 25) -> List[str]:
    return [ln for ln in text.splitlines() if ln.strip()][-n:]


def canvas_stats(canvas: tk.Canvas) -> Dict[str, Any]:
    out: Dict[str, Any] = {"total_items": 0, "lines": 0, "texts": 0, "ovals": 0, "stars": [], "stones": [], "markers": [], "other_ovals": []}
    items = canvas.find_all()
    out["total_items"] = len(items)
    for item in items:
        kind = canvas.type(item)
        if kind == "line":
            out["lines"] += 1
        elif kind == "text":
            out["texts"] += 1
        elif kind == "oval":
            out["ovals"] += 1
            fill = canvas.itemcget(item, "fill")
            outline = canvas.itemcget(item, "outline")
            coords = [round(float(v), 2) for v in canvas.coords(item)]
            rec = {"fill": fill, "outline": outline, "coords": coords,
                   "center": [round((coords[0] + coords[2]) / 2.0, 2), round((coords[1] + coords[3]) / 2.0, 2)],
                   "radius": round((coords[2] - coords[0]) / 2.0, 2)}
            if fill == STAR_FILL and outline == "":
                out["stars"].append(rec)
            elif fill in (BLACK_FILL, WHITE_FILL):
                out["stones"].append(rec)
            elif fill == MARKER_FILL:
                out["markers"].append(rec)
            else:
                out["other_ovals"].append(rec)
    return out


def stones_brief(canvas: tk.Canvas) -> Dict[str, Any]:
    st = canvas_stats(canvas)
    black = sum(1 for s in st["stones"] if s["fill"] == BLACK_FILL)
    white = sum(1 for s in st["stones"] if s["fill"] == WHITE_FILL)
    return {"total_items": st["total_items"], "lines": st["lines"], "ovals": st["ovals"], "stars": len(st["stars"]),
            "stones": len(st["stones"]), "black": black, "white": white, "markers": len(st["markers"])}


def summarize_events(path: Path) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    rows: List[Dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return {"path": str(path), "error": repr(exc)}
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        rows.append(rec)
        ev = str(rec.get("event", "?"))
        counts[ev] = counts.get(ev, 0) + 1
    clicks = [{"row": r.get("row"), "col": r.get("col"), "color": r.get("color"), "moves": r.get("moves")} for r in rows if r.get("event") == "click"]
    confirms = [{"row": r.get("row"), "col": r.get("col"), "moves": r.get("moves")} for r in rows if r.get("event") == "move_confirmed"]
    game_seen = next((r for r in rows if r.get("event") == "game_seen"), None)
    return {"path": str(path), "events": len(rows), "counts": counts, "first": rows[0] if rows else None,
            "last": rows[-1] if rows else None, "clicks": clicks, "confirms": confirms, "game_seen": game_seen}


def new_files(pattern: str, before: set) -> List[Path]:
    try:
        now = set(LOGS.glob(pattern))
    except Exception:
        return []
    return sorted(now - before, key=lambda p: p.stat().st_mtime)


def copy_evidence(src: Optional[Path], dest_name: str) -> Optional[str]:
    if not src:
        return None
    try:
        if not src.exists():
            return None
        dst = LOGS / dest_name
        shutil.copyfile(src, dst)
        return str(dst)
    except Exception:
        return None


def parse_result_line(text: str) -> Optional[Dict[str, Any]]:
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("RESULT "):
            payload = line[len("RESULT "):].strip()
            try:
                return ast.literal_eval(payload)
            except Exception:
                try:
                    return json.loads(payload)
                except Exception:
                    return {"_unparsed": payload[:500]}
    return None


def kv_from_status(status: str, key: str) -> str:
    for tok in status.replace("：", " ").split():
        if tok.startswith(key + "="):
            val = tok.split("=", 1)[1].strip()
            if val and val.lower() not in ("none", "null"):
                return val
    return ""


def enable_dpi_awareness() -> Optional[str]:
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return "shcore.SetProcessDpiAwareness(2)"
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
            return "user32.SetProcessDPIAware()"
    except Exception as exc:
        return f"failed: {exc!r}"


def window_rect(root: tk.Tk) -> Tuple[int, int, int, int]:
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(root.wm_frame(), 16)
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    except Exception:
        pass
    return root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()


def take_screenshot(root: tk.Tk, name: str) -> Dict[str, Any]:
    try:
        from PIL import ImageGrab  # type: ignore

        try:
            root.lift()
            root.attributes("-topmost", True)
        except Exception:
            pass
        pump(root, 0.35)
        root.update_idletasks()
        x, y, w, h = window_rect(root)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        path = LOGS / f"gui_single_qa_{name}.png"
        img.save(path)
        try:
            root.attributes("-topmost", False)
        except Exception:
            pass
        return {"path": str(path), "bbox": [x, y, w, h], "pixels": list(img.size)}
    except Exception as exc:
        try:
            root.attributes("-topmost", False)
        except Exception:
            pass
        return {"error": repr(exc)}


def moves_alternate(moves: List[Any], first_stone: int = 1) -> bool:
    try:
        for i, m in enumerate(moves):
            r, c, s = int(m[0]), int(m[1]), int(m[2])
            if not (0 <= r < 15 and 0 <= c < 15):
                return False
            if s != (first_stone if i % 2 == 0 else (3 - first_stone)):
                return False
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------- restore check (fresh process)
def run_restore_check(config_path: Path) -> int:
    """Fresh-process launch: load the QA-saved config and report the restored widgets."""
    gui_mod.load_config = lambda path=None: _real_load_config(config_path if path is None else path)  # type: ignore[assignment]
    root = tk.Tk()
    try:
        root.withdraw()
        g = GomokuGui(root)
        pump(root, 0.3)
        data = {
            "config_path": str(config_path),
            "v_mode": g.v_mode.get(),
            "v_difficulty": g.v_difficulty.get(),
            "v_side": g.v_side.get(),
            "v_time": g.v_time.get(),
            "v_threads": g.v_threads.get(),
            "v_strength": g.v_strength.get(),
            "v_delay_min": g.v_delay_min.get(),
            "v_delay_max": g.v_delay_max.get(),
            "v_seed": g.v_seed.get(),
            "v_max_moves": g.v_max_moves.get(),
            "v_cf_wait": g.v_cf_wait.get(),
            "v_name": g.v_name.get(),
            "v_opponent": g.v_opponent.get(),
            "v_invite": g.v_invite.get(),
            "v_status": g.v_status.get(),
            "pid": os.getpid(),
        }
    finally:
        try:
            root.destroy()
        except Exception:
            pass
    print("RESTORE_CHECK_JSON " + json.dumps(data, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- harness
class SingleQaHarness:
    def __init__(self, args: argparse.Namespace, results: Dict[str, Any], dpi_mode: Optional[str] = None) -> None:
        self.args = args
        self.results = results
        self.scale = 1.0
        if dpi_mode and not dpi_mode.startswith("failed") and sys.platform == "win32":
            try:
                import ctypes

                self.scale = max(1.0, float(ctypes.windll.user32.GetDpiForSystem()) / 96.0)
            except Exception:
                self.scale = 1.0
        self.saved_configs: List[Dict[str, Any]] = []
        self.log_obs: Dict[str, str] = {}
        # Isolation: redirect config persistence / loading to the QA-scoped file.
        gui_mod.save_config = self._qa_save_config  # type: ignore[assignment]
        gui_mod.load_config = self._qa_load_config  # type: ignore[assignment]
        self.root = tk.Tk()
        win_w, win_h = int(round(1080 * self.scale)), int(round(760 * self.scale))
        self.root.geometry(f"{win_w}x{win_h}+24+24")
        self.g = GomokuGui(self.root)
        try:
            self.root.geometry(f"{win_w}x{win_h}+24+24")
            self.root.lift()
        except Exception:
            pass
        pump(self.root, 0.3)

    # ---------------------------------------------------------------- plumbing
    def _qa_save_config(self, cfg: Any, path: Any = None) -> Path:
        out = _real_save_config(cfg, path=QA_CONFIG_PATH)
        self.saved_configs.append({"at": now_iso(), "path": str(out), "cfg": dict(cfg)})
        return out

    def _qa_load_config(self, path: Any = None) -> Dict[str, Any]:
        return _real_load_config(QA_CONFIG_PATH if path is None else path)

    def last_saved_config(self) -> Optional[Dict[str, Any]]:
        return self.saved_configs[-1] if self.saved_configs else None

    def save(self) -> None:
        LOGS.mkdir(exist_ok=True)
        tmp = RESULTS_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.results, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, RESULTS_PATH)

    def record(self, case: Dict[str, Any]) -> None:
        cases = self.results.setdefault("cases", [])
        cases[:] = [c for c in cases if c.get("id") != case["id"]]
        cases.append(case)
        order = {cid: i for i, cid in enumerate(ALL_CASES)}
        cases.sort(key=lambda c: order.get(c.get("id", ""), 99))
        self.save()

    def safe_stop(self, limit: float = 15.0) -> Dict[str, Any]:
        g = self.g
        info: Dict[str, Any] = {}
        try:
            self.root.update()
        except Exception:
            pass
        if g.running:
            t0 = time.monotonic()
            g.btn_stop.invoke()
            ok, waited = wait_for(self.root, lambda: not g.running, limit)
            info["stopped"] = ok
            info["waited_s"] = round(time.monotonic() - t0, 2)
            pump(self.root, 0.4)
        else:
            info["stopped"] = True
            info["waited_s"] = 0.0
        info["state"] = ui_state(g)
        return info

    def _wait_finished(self, timeout: float, on_tick: Optional[Callable[[float], None]] = None) -> Tuple[bool, float]:
        g = self.g
        t0 = time.monotonic()
        while True:
            try:
                self.root.update()
            except tk.TclError:
                return False, time.monotonic() - t0
            if not g.running:
                return True, time.monotonic() - t0
            el = time.monotonic() - t0
            if on_tick is not None:
                try:
                    on_tick(el)
                except Exception:
                    pass
            if el >= self.args.timeout_scale * timeout:
                return False, el
            time.sleep(0.05)

    def _transitions_recorder(self) -> Tuple[List[Dict[str, Any]], Callable[[float], None]]:
        g = self.g
        transitions: List[Dict[str, Any]] = []
        last = {"v": None, "t": -99.0}

        def on_tick(el: float) -> None:
            st = g.v_status.get()
            if st != last["v"]:
                last["v"] = st
                transitions.append({"t": round(el, 2), "status": st})
            elif el - last["t"] >= 10.0:
                last["t"] = el
                transitions.append({"t": round(el, 2), "status": st, "heartbeat": True, "running": bool(g.running)})

        return transitions, on_tick

    @staticmethod
    def _page_blocked(status: str, log: str) -> bool:
        blob = (status + "\n" + log).lower()
        markers = ["单人页面未就绪", "无法开始单人人机对战", "cloudflare", "challenge", "turnstile", "人机验证", "验证页"]
        return any(m.lower() in blob for m in markers)

    # ------------------------------------------------------------------- case 1
    def test_easy_black(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(g, **{**SINGLE_BASE, "name": "QA_SingleBot", "time": "500", "max_moves": "80", "difficulty": "easy", "side": "black"})
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions, on_tick = self._transitions_recorder()

        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last = {"v": immediate["status"]}

        def tick(el: float) -> None:
            st = g.v_status.get()
            if st != last["v"]:
                last["v"] = st
                transitions.append({"t": round(el, 2), "status": st})

        finished, waited = self._wait_finished(self.args.easy_timeout, tick)
        timed_out = not finished
        stop_info = self.safe_stop(self.args.stop_limit) if timed_out else None
        pump(root, 0.5)
        final = ui_state(g)
        total = time.monotonic() - t0
        status = g.v_status.get()
        log = log_text(g)
        self.log_obs["easy_black"] = log
        lines = [ln for ln in log.splitlines() if ln.strip()]
        result = parse_result_line(log)
        winner = kv_from_status(status, "胜者")
        loser = kv_from_status(status, "负者")
        shot = take_screenshot(root, "easy_black_end")
        cb = stones_brief(g.canvas)
        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_single_qa_easy_events.jsonl")
        saved = self.last_saved_config()
        saved_file = read_json(QA_CONFIG_PATH)
        cfg_copy = copy_evidence(QA_CONFIG_PATH, "gui_single_qa_config_after_easy.json")
        counts = (ev_summary or {}).get("counts", {})
        moves = (result or {}).get("moves") if isinstance(result, dict) else None
        res_status = result.get("status") if isinstance(result, dict) else None
        res_error = result.get("error") if isinstance(result, dict) else None
        clicked = result.get("moves_clicked") if isinstance(result, dict) else None
        my_color = result.get("my_color") if isinstance(result, dict) else None

        last_stone_ok = False
        if isinstance(moves, list) and moves and winner in ("me", "ai"):
            last_stone = int(moves[-1][2])
            last_stone_ok = (winner == "me" and last_stone == 1 and len(moves) % 2 == 1) or (winner == "ai" and last_stone == 2 and len(moves) % 2 == 0)

        checks = {
            "finished_before_timeout": finished,
            "start_sets_running_and_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "status_contains_已结束": "已结束" in status,
            "status_contains_winner_and_loser": winner in ("me", "ai") and loser in ("me", "ai"),
            "winner_loser_pair_is_me_ai": {winner, loser} == {"me", "ai"},
            "result_status_ended": res_status == "ended",
            "result_error_none": res_error is None,
            "result_my_color_black": my_color == "black",
            "moves_were_clicked": isinstance(clicked, int) and clicked > 0,
            "moves_alternate_black_first": isinstance(moves, list) and len(moves) > 0 and moves_alternate(moves, 1),
            "winner_consistent_with_last_stone": last_stone_ok,
            "events_show_game_end": counts.get("game_end", 0) >= 1 and counts.get("click", 0) >= 1 and counts.get("move_confirmed", 0) >= 1 and counts.get("game_seen", 0) >= 1,
            "canvas_shows_stones_after_game": cb["stones"] > 0 and cb["black"] > 0 and cb["white"] > 0,
            "canvas_stones_match_moves": isinstance(moves, list) and cb["stones"] == len(moves),
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "running_false": final["running"] is False,
            "worker_thread_exited": final["worker_alive"] is False,
            "log_contains_start_banner": "开始：浏览器·单人人机对战" in log,
            "log_contains_single_started": "单人人机对战已开始：difficulty=easy side=black" in log,
            "saved_config_has_single_fields": isinstance(saved_file, dict) and saved_file.get("single_difficulty") == "easy" and saved_file.get("single_side") == "black",
            "saved_config_mode_label": isinstance(saved_file, dict) and saved_file.get("mode") == SINGLE_MODE_LABEL,
            "saved_config_18_keys": isinstance(saved_file, dict) and set(saved_file.keys()) == set(DEFAULT_CONFIG.keys()) and len(saved_file) == len(DEFAULT_CONFIG),
        }

        if finished and status.startswith("已结束：") and res_status == "ended" and winner in ("me", "ai"):
            verdict = "PASS" if all(checks.values()) else "FAIL"
            reason = "easy+black 完整一局结束并显示胜者/负者" if verdict == "PASS" else "对局结束但部分检查点未通过：" + ", ".join(k for k, v in checks.items() if not v)
        elif self._page_blocked(status, log):
            verdict = "BLOCKED"
            reason = "单人页面未就绪/Cloudflare 阻塞：" + status[:120]
        else:
            verdict = "FAIL"
            reason = "未正常结束：" + status[:160]
        return {
            "id": "easy_black",
            "title": "浏览器·单人人机对战 easy + black 完整一局（胜者/负者、Canvas、日志、配置保存）",
            "status": verdict,
            "reason": reason,
            "summary": f"[{verdict}] {reason}; finished={finished} in {total:.1f}s; status='{status}'; result.status={res_status} my_color={my_color} clicks={clicked} moves={len(moves) if isinstance(moves, list) else None}; canvas={cb}",
            "checks": checks,
            "evidence": {
                "config": {"mode": SINGLE_MODE_LABEL, "difficulty": "easy", "side": "black", "name": "QA_SingleBot", "time_ms": 500, "threads": 2, "strength": 100, "delay_min": 0.2, "delay_max": 0.5, "delay_seed": 42, "max_moves": 80, "cf_wait": 45},
                "immediate_after_start": immediate,
                "finished": finished,
                "timed_out": timed_out,
                "total_s": round(total, 2),
                "status": status,
                "winner": winner,
                "loser": loser,
                "result": result,
                "final": final,
                "stop_info_if_timeout": stop_info,
                "status_transitions": transitions,
                "log_line_count": len(lines),
                "log_head": lines[:8],
                "log_tail": lines[-16:],
                "canvas_after_game": cb,
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "config_saved_by_on_start": saved,
                "saved_config_file": str(QA_CONFIG_PATH),
                "saved_config_copy": cfg_copy,
                "saved_config_content": saved_file,
                "screenshot": shot,
            },
            "repro": [
                "python tests/manual/gui_single_smoke.py --only easy_black",
                "手动等价：模式选“浏览器·单人人机对战”，人机难度 easy，先后手 black，思考 500ms，延迟 0.2–0.5，最多手数 80，点开始；等状态栏出现“已结束：状态=ended 胜者=… 负者=…”（约 15–30 秒）。",
            ],
            "suggestion": "" if verdict == "PASS" else "见 checks 中为 False 的项与 evidence.log_tail / events_summary。",
        }

    # ------------------------------------------------------------------- case 2
    def test_extreme_white(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(g, **{**SINGLE_BASE, "name": "QA_SingleWhite", "time": "1500", "max_moves": "2", "difficulty": "extreme", "side": "white"})
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions: List[Dict[str, Any]] = []

        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last = {"v": immediate["status"]}

        def tick(el: float) -> None:
            st = g.v_status.get()
            if st != last["v"]:
                last["v"] = st
                transitions.append({"t": round(el, 2), "status": st})

        finished, waited = self._wait_finished(self.args.extreme_timeout, tick)
        timed_out = not finished
        stop_info = self.safe_stop(self.args.stop_limit) if timed_out else None
        pump(root, 0.5)
        final = ui_state(g)
        total = time.monotonic() - t0
        status = g.v_status.get()
        log = log_text(g)
        self.log_obs["extreme_white"] = log
        lines = [ln for ln in log.splitlines() if ln.strip()]
        result = parse_result_line(log)
        shot = take_screenshot(root, "extreme_white_end")
        cb = stones_brief(g.canvas)
        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_single_qa_extreme_white_events.jsonl")
        saved = self.last_saved_config()
        saved_file = read_json(QA_CONFIG_PATH)
        cfg_copy = copy_evidence(QA_CONFIG_PATH, "gui_single_qa_config_after_extreme.json")
        counts = (ev_summary or {}).get("counts", {})
        clicks = (ev_summary or {}).get("clicks", [])
        confirms = (ev_summary or {}).get("confirms", [])
        game_seen = (ev_summary or {}).get("game_seen") or {}
        res_status = result.get("status") if isinstance(result, dict) else None
        res_error = result.get("error") if isinstance(result, dict) else None
        res_reason = result.get("reason") if isinstance(result, dict) else None
        clicked = result.get("moves_clicked") if isinstance(result, dict) else None
        my_color = result.get("my_color") if isinstance(result, dict) else None
        moves = result.get("moves") if isinstance(result, dict) else None

        ai_first = bool(isinstance(moves, list) and len(moves) >= 1 and int(moves[0][2]) == 1)
        clicks_match = False
        if isinstance(moves, list) and len(clicks) == 2 and len(moves) >= 4:
            clicks_match = all(
                [clicks[k]["row"], clicks[k]["col"]] == [int(moves[1 + 2 * k][0]), int(moves[1 + 2 * k][1])] and int(moves[1 + 2 * k][2]) == 2
                for k in range(2)
            )
        ai_replied_between = bool(isinstance(moves, list) and len(moves) >= 4 and int(moves[2][2]) == 1)
        turn_texts = [t["status"] for t in transitions if "status" in t]
        white_turn_seen = any("我=white · 轮到我" in s for s in turn_texts)
        white_wait_seen = any("我=white · 等对手" in s for s in turn_texts)
        black_color_seen = any("我=black" in s for s in turn_texts)

        checks = {
            "finished_before_timeout": finished,
            "start_sets_running_and_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "status_contains_已结束": "已结束" in status,
            "status_shows_max_moves": "状态=max_moves" in status,
            "status_shows_clicked_2": "点击=2手" in status,
            "result_status_max_moves": res_status == "max_moves",
            "result_reason_clicked_2": isinstance(res_reason, str) and "clicked 2 moves" in res_reason,
            "result_error_none": res_error is None,
            "result_my_color_white": my_color == "white",
            "moves_clicked_equals_2": clicked == 2,
            "ai_first_stone_black_at_move_0": ai_first,
            "game_seen_after_ai_first_move": game_seen.get("my_color") == "white" and game_seen.get("moves") == 1,
            "first_click_only_after_ai_move": len(clicks) >= 1 and clicks[0].get("moves") == 1,
            "two_clicks_all_white": len(clicks) == 2 and all(c.get("color") == "white" for c in clicks),
            "clicks_match_white_stones_in_moves": clicks_match,
            "ai_replied_between_clicks": ai_replied_between,
            "moves_alternate_ai_black_first": isinstance(moves, list) and len(moves) >= 4 and moves_alternate(moves, 1),
            "at_least_1_move_confirmation_event": len(confirms) >= 1,
            "first_confirm_matches_first_click": len(confirms) >= 1 and len(clicks) >= 1 and confirms[0].get("row") == clicks[0].get("row") and confirms[0].get("col") == clicks[0].get("col") and confirms[0].get("moves") == 2,
            "status_turn_white_mine_seen": white_turn_seen,
            "status_turn_white_waiting_seen": white_wait_seen,
            "status_never_says_my_color_black": not black_color_seen,
            "canvas_white_stones_equal_2_clicks": cb["white"] == 2,
            "canvas_black_stones_at_least_2": cb["black"] >= 2,
            "canvas_stones_equal_black_plus_white": cb["stones"] == cb["black"] + cb["white"] and cb["stones"] >= 4,
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "running_false": final["running"] is False,
            "worker_thread_exited": final["worker_alive"] is False,
            "log_contains_single_started": "单人人机对战已开始：difficulty=extreme side=white" in log,
            "log_contains_result_max_moves": "'status': 'max_moves'" in log or '"status": "max_moves"' in log,
            "saved_config_has_extreme_white": isinstance(saved_file, dict) and saved_file.get("single_difficulty") == "extreme" and saved_file.get("single_side") == "white" and saved_file.get("max_moves") == 2 and saved_file.get("time_ms") == 1500,
        }

        if finished and "状态=max_moves" in status and res_status == "max_moves":
            verdict = "PASS" if all(checks.values()) else "FAIL"
            reason = "extreme+white：AI 先手落子、机器人自动点击 2 手后按 max_moves 结束" if verdict == "PASS" else "max_moves 正常结束但部分检查点未通过：" + ", ".join(k for k, v in checks.items() if not v)
        elif self._page_blocked(status, log):
            verdict = "BLOCKED"
            reason = "单人页面未就绪/Cloudflare 阻塞：" + status[:120]
        else:
            verdict = "FAIL"
            reason = "未按 max_moves=2 结束：" + status[:160]
        return {
            "id": "extreme_white",
            "title": "浏览器·单人人机对战 extreme + white，max_moves=2：AI 先手、自动点击、颜色/轮次正确",
            "status": verdict,
            "reason": reason,
            "summary": f"[{verdict}] {reason}; finished={finished} in {total:.1f}s; status='{status}'; result.status={res_status} my_color={my_color} clicks={clicked} moves={len(moves) if isinstance(moves, list) else None}; canvas={cb}",
            "checks": checks,
            "evidence": {
                "config": {"mode": SINGLE_MODE_LABEL, "difficulty": "extreme", "side": "white", "name": "QA_SingleWhite", "time_ms": 1500, "threads": 2, "strength": 100, "delay_min": 0.2, "delay_max": 0.5, "delay_seed": 42, "max_moves": 2, "cf_wait": 45},
                "immediate_after_start": immediate,
                "finished": finished,
                "timed_out": timed_out,
                "total_s": round(total, 2),
                "status": status,
                "result": result,
                "final": final,
                "stop_info_if_timeout": stop_info,
                "status_transitions": transitions,
                "log_line_count": len(lines),
                "log_head": lines[:10],
                "log_tail": lines[-24:],
                "canvas_after_game": cb,
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "ai_first_move": moves[0] if ai_first else None,
                "click_events": clicks,
                "confirm_events": confirms,
                "notes": "controller 在 max_moves 达到时先于 pending 确认处理而退出，因此最后一手点击不会产生 move_confirmed 事件；该手落子已由 RESULT.moves 中的白子（与 click_events 坐标一致）及 Canvas 白子数=2 证实。",
                "config_saved_by_on_start": saved,
                "saved_config_copy": cfg_copy,
                "saved_config_content": saved_file,
                "screenshot": shot,
            },
            "repro": [
                "python tests/manual/gui_single_smoke.py --only extreme_white",
                "手动等价：模式选“浏览器·单人人机对战”，人机难度 extreme，先后手 white，思考 1500ms，延迟 0.2–0.5，最多手数 2，点开始；观察 AI 先落一颗黑子，机器人随后自动点 2 颗白子后以“已结束：状态=max_moves 点击=2手 …”收尾。",
            ],
            "suggestion": "" if verdict == "PASS" else "见 checks 中为 False 的项与 evidence.log_tail / events_summary。",
        }

    # ------------------------------------------------------------------- case 3
    def test_config_roundtrip(self) -> Dict[str, Any]:
        g = self.g
        saved_file = read_json(QA_CONFIG_PATH)
        loaded = _real_load_config(QA_CONFIG_PATH)
        easy_snapshot = read_json(LOGS / "gui_single_qa_config_after_easy.json")

        # fresh-process "next launch": the real GomokuGui.__init__ loads the saved file
        restore: Dict[str, Any] = {}
        restore_err = ""
        cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "--only", "restore_check", "--config-path", str(QA_CONFIG_PATH)]
        proc_info: Dict[str, Any] = {"cmd": cmd}
        try:
            proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            proc_info["returncode"] = proc.returncode
            proc_info["stderr_tail"] = (proc.stderr or "").strip()[-600:]
            for line in (proc.stdout or "").splitlines():
                if line.startswith("RESTORE_CHECK_JSON "):
                    restore = json.loads(line[len("RESTORE_CHECK_JSON "):])
            if not restore:
                restore_err = "no RESTORE_CHECK_JSON in stdout: " + (proc.stdout or "")[-400:]
        except Exception as exc:
            restore_err = repr(exc)

        # extras through the real GUI _read_config()
        set_vars(g, **{**SINGLE_BASE, "name": "QA_CfgProbe", "difficulty": "extreme", "side": "white", "time": "1500", "max_moves": "2"})

        def read_with(overrides: Dict[str, Any]) -> Tuple[str, Any]:
            set_vars(g, **{**SINGLE_BASE, "name": "QA_CfgProbe"})
            set_vars(g, **overrides)
            try:
                return "ok", g._read_config()
            except ValueError as exc:
                return "ValueError", str(exc)
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__, str(exc)

        st_bad_d, val_bad_d = read_with({"difficulty": "nightmare"})
        st_bad_s, val_bad_s = read_with({"side": "green"})
        st_norm, val_norm = read_with({"difficulty": " EASY ", "side": " White "})
        st_ok, val_ok = read_with({"difficulty": "extreme", "side": "white", "time": "1500", "max_moves": "2"})

        # invalid save must raise and not create the target file
        bad_save_path = LOGS / "gui_single_qa_config_bad_save.json"
        try:
            if bad_save_path.exists():
                bad_save_path.unlink()
        except Exception:
            pass
        bad_save_err = ""
        try:
            _real_save_config({**DEFAULT_CONFIG, "single_difficulty": "nightmare"}, path=bad_save_path)
        except ValueError as exc:
            bad_save_err = str(exc)
        except Exception as exc:  # noqa: BLE001
            bad_save_err = f"{type(exc).__name__}: {exc}"
        bad_save_absent = not bad_save_path.exists()

        # corrupt single fields in a saved file -> load falls back only those fields
        bad_load_path = LOGS / "gui_single_qa_config_bad.json"
        bad_payload = {"mode": SINGLE_MODE_LABEL, "name": "KeepMe", "single_difficulty": "nightmare", "single_side": "green", "time_ms": 777, "max_moves": 55}
        bad_load_path.write_text(json.dumps(bad_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        bad_loaded = _real_load_config(bad_load_path)

        set_vars(g, **SINGLE_BASE)
        pump(self.root, 0.05)

        checks = {
            "saved_file_exists_and_is_json": isinstance(saved_file, dict),
            "saved_file_has_18_keys": isinstance(saved_file, dict) and set(saved_file.keys()) == set(DEFAULT_CONFIG.keys()) and len(saved_file) == len(DEFAULT_CONFIG),
            "saved_mode_is_single_label": isinstance(saved_file, dict) and saved_file.get("mode") == SINGLE_MODE_LABEL,
            "saved_single_difficulty_extreme": isinstance(saved_file, dict) and saved_file.get("single_difficulty") == "extreme",
            "saved_single_side_white": isinstance(saved_file, dict) and saved_file.get("single_side") == "white",
            "saved_other_fields_from_extreme_run": isinstance(saved_file, dict) and saved_file.get("name") == "QA_SingleWhite" and saved_file.get("time_ms") == 1500 and saved_file.get("max_moves") == 2 and saved_file.get("delay_min") == 0.2 and saved_file.get("delay_max") == 0.5 and saved_file.get("delay_seed") == 42,
            "after_easy_snapshot_saved_easy_black": isinstance(easy_snapshot, dict) and easy_snapshot.get("single_difficulty") == "easy" and easy_snapshot.get("single_side") == "black" and easy_snapshot.get("max_moves") == 80 and easy_snapshot.get("time_ms") == 500 and easy_snapshot.get("delay_min") == 0.2 and easy_snapshot.get("delay_max") == 0.5,
            "load_config_returns_same_dict": isinstance(loaded, dict) and isinstance(saved_file, dict) and loaded == saved_file,
            "load_config_single_fields": isinstance(loaded, dict) and loaded.get("single_difficulty") == "extreme" and loaded.get("single_side") == "white",
            "next_launch_process_ok": proc_info.get("returncode") == 0 and bool(restore),
            "next_launch_restores_mode": restore.get("v_mode") == SINGLE_MODE_LABEL,
            "next_launch_restores_difficulty_extreme": restore.get("v_difficulty") == "extreme",
            "next_launch_restores_side_white": restore.get("v_side") == "white",
            "next_launch_restores_other_fields": restore.get("v_time") == "1500" and restore.get("v_max_moves") == "2" and restore.get("v_delay_min") == "0.2" and restore.get("v_delay_max") == "0.5" and restore.get("v_seed") == "42" and restore.get("v_name") == "QA_SingleWhite",
            "read_config_rejects_bad_difficulty": st_bad_d == "ValueError" and "single_difficulty" in str(val_bad_d),
            "read_config_rejects_bad_side": st_bad_s == "ValueError" and "single_side" in str(val_bad_s),
            "read_config_normalizes_case_and_space": st_norm == "ok" and val_norm.get("single_difficulty") == "easy" and val_norm.get("single_side") == "white",
            "read_config_accepts_extreme_white": st_ok == "ok" and val_ok.get("single_difficulty") == "extreme" and val_ok.get("single_side") == "white",
            "save_config_rejects_bad_difficulty": "single_difficulty" in bad_save_err and bad_save_absent,
            "load_config_bad_single_fields_fallback": isinstance(bad_loaded, dict) and bad_loaded.get("single_difficulty") == "extreme" and bad_loaded.get("single_side") == "black" and bad_loaded.get("name") == "KeepMe" and bad_loaded.get("time_ms") == 777 and bad_loaded.get("max_moves") == 55 and bad_loaded.get("mode") == SINGLE_MODE_LABEL,
        }
        passed = all(checks.values())
        return {
            "id": "config_roundtrip",
            "title": "gui_config 保存含 single_difficulty/single_side，下一次启动（新进程 GomokuGui）恢复",
            "status": "PASS" if passed else "FAIL",
            "summary": f"saved single_difficulty={saved_file.get('single_difficulty') if isinstance(saved_file, dict) else None!r} single_side={saved_file.get('single_side') if isinstance(saved_file, dict) else None!r}; next-launch restored v_difficulty={restore.get('v_difficulty')!r} v_side={restore.get('v_side')!r} v_mode={restore.get('v_mode')!r}; failed={[k for k, v in checks.items() if not v]}",
            "checks": checks,
            "evidence": {
                "qa_config_path": str(QA_CONFIG_PATH),
                "saved_file_content": saved_file,
                "after_easy_snapshot": easy_snapshot,
                "load_config_result": loaded,
                "restore_check_subprocess": proc_info,
                "restore_check_values": restore,
                "restore_check_error": restore_err,
                "read_config_bad_difficulty": {"input": "nightmare", "outcome": st_bad_d, "message": val_bad_d},
                "read_config_bad_side": {"input": "green", "outcome": st_bad_s, "message": val_bad_s},
                "read_config_normalized": {"input": {"difficulty": " EASY ", "side": " White "}, "outcome": st_norm, "returned": {"single_difficulty": val_norm.get("single_difficulty"), "single_side": val_norm.get("single_side")} if st_norm == "ok" else val_norm},
                "save_config_bad_difficulty": {"error": bad_save_err, "file_absent": bad_save_absent},
                "load_config_bad_file": {"input": bad_payload, "returned_subset": {k: bad_loaded.get(k) for k in ("mode", "name", "time_ms", "max_moves", "single_difficulty", "single_side")} if isinstance(bad_loaded, dict) else None},
                "config_saved_by_on_start": self.last_saved_config(),
            },
            "repro": [
                "python tests/manual/gui_single_smoke.py --only easy_black,extreme_white,config_roundtrip",
                "手动等价：选“浏览器·单人人机对战”，难度 easy/先后手 black 点开始（保存），再改成 extreme/white 点开始（保存）；查看 gui_config.json 的 single_difficulty/single_side；关闭后重新打开 GUI，控件应恢复为上次保存的模式/难度/先后手。",
            ],
            "suggestion": "" if passed else "见 checks 中为 False 的项；注意 QA 为不覆盖真实 gui_config.json，把 load/save 重定向到了 logs/gui_single_qa_config.json，真实函数与 GUI 启动代码路径未改动。",
        }

    # ------------------------------------------------------------------- case 4
    def test_extreme_stop(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(g, **{**SINGLE_BASE, "name": "QA_SingleStop", "time": "1500", "max_moves": "100", "difficulty": "extreme", "side": "white"})
        g._clear_log()
        # Reset the canvas so the "first white stone" predicate cannot see stones from the previous case.
        g._draw_board(None)
        g._last_board_key = None
        pump(root, 0.08)
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)

        def first_click_seen() -> bool:
            if not g.running:
                return True
            if " INFO click {" not in log_text(g):
                return False
            cb = stones_brief(g.canvas)
            return cb["white"] >= 1

        got_click, click_wait = wait_for(root, first_click_seen, self.args.first_click_timeout)
        pump(root, 0.12)
        pre_stop = ui_state(g)
        cb_before = stones_brief(g.canvas)
        log_before = log_text(g)
        shot_before = take_screenshot(root, "extreme_stop_before")

        t_req = time.monotonic()
        g.btn_stop.invoke()
        status_sync = g.v_status.get()  # set synchronously by _on_stop, before queued snapshots are processed
        root.update()
        right_after = ui_state(g)
        stopped, waited = wait_for(root, lambda: not g.running, self.args.stop_limit)
        latency = time.monotonic() - t_req
        pump(root, 0.5)
        final = ui_state(g)
        status = g.v_status.get()
        log = log_text(g)
        self.log_obs["extreme_stop"] = log
        lines = [ln for ln in log.splitlines() if ln.strip()]
        result = parse_result_line(log)
        cb_after = stones_brief(g.canvas)
        shot_after = take_screenshot(root, "extreme_stop_end")
        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_single_qa_extreme_stop_events.jsonl")
        counts = (ev_summary or {}).get("counts", {})
        clicks = (ev_summary or {}).get("clicks", [])
        res_status = result.get("status") if isinstance(result, dict) else None
        res_error = result.get("error") if isinstance(result, dict) else None
        clicked = result.get("moves_clicked") if isinstance(result, dict) else None
        my_color = result.get("my_color") if isinstance(result, dict) else None

        checks = {
            "start_sets_running_and_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "first_white_click_observed_before_stop": got_click and cb_before["white"] >= 1,
            "still_running_when_stop_invoked": pre_stop["running"] is True and pre_stop["btn_stop"] == "normal",
            "stop_sets_stop_event": right_after["stop_event"] is True,
            "stop_sets_status_stopping_synchronously": status_sync == "正在停止…",
            "stop_log_request_line_present": "已请求停止，等待当前操作结束…" in log,
            "running_false_within_limit": stopped and latency < self.args.stop_limit,
            "final_status_ended_stopped": status.startswith("已结束：") and "状态=stopped" in status,
            "result_status_stopped": res_status == "stopped",
            "result_error_none": res_error is None,
            "result_my_color_white": my_color == "white",
            "some_moves_were_clicked_before_stop": isinstance(clicked, int) and clicked >= 1 and len(clicks) >= 1 and all(c.get("color") == "white" for c in clicks),
            "events_contain_stopped": counts.get("stopped", 0) >= 1,
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "running_false": final["running"] is False,
            "worker_thread_exited": final["worker_alive"] is False,
            "log_contains_stop_request": "已请求停止，等待当前操作结束…" in log,
            "log_contains_single_started": "单人人机对战已开始：difficulty=extreme side=white" in log,
            "canvas_keeps_stones": cb_after["stones"] >= 2 and cb_after["white"] >= 1,
        }
        passed = all(checks.values())
        return {
            "id": "extreme_stop",
            "title": "单人模式对局中按“停止”：stop_event 生效、15s 内 running=False、按钮/日志正常",
            "status": "PASS" if passed else "FAIL",
            "summary": f"first white click after {click_wait:.2f}s; stop latency={latency:.2f}s (<{self.args.stop_limit}s); final status='{status}'; result.status={res_status} clicks={clicked}; buttons start={final['btn_start']} stop={final['btn_stop']} worker_alive={final['worker_alive']}",
            "checks": checks,
            "evidence": {
                "config": {"mode": SINGLE_MODE_LABEL, "difficulty": "extreme", "side": "white", "name": "QA_SingleStop", "time_ms": 1500, "max_moves": 100, "delay_min": 0.2, "delay_max": 0.5},
                "immediate_after_start": immediate,
                "first_click_wait_s": round(click_wait, 2),
                "state_before_stop": pre_stop,
                "canvas_before_stop": cb_before,
                "right_after_btn_stop_invoke": right_after,
                "status_immediately_after_invoke": status_sync,
                "status_after_root_update": right_after["status"],
                "status_overwritten_by_inflight_snapshot": status_sync == "正在停止…" and right_after["status"] != "正在停止…",
                "stop_latency_s": round(latency, 3),
                "final": final,
                "status": status,
                "result": result,
                "log_line_count": len(lines),
                "log_tail": lines[-22:],
                "canvas_after_stop": cb_after,
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "config_saved_by_on_start": self.last_saved_config(),
                "screenshot_before_stop": shot_before,
                "screenshot_after_stop": shot_after,
                "notes": "_on_stop() 同步把状态设为“正在停止…”；若此刻队列里已有 worker 在停止前发出的 snapshot，_poll_queue 的 snapshot 分支会把状态短暂改回“运行中 · 我=… · 等对手”，随后 finished 到达时变为“已结束：状态=stopped …”。属显示层的瞬时覆盖，不影响停止本身。",
            },
            "repro": [
                "python tests/manual/gui_single_smoke.py --only extreme_stop",
                "手动等价：模式选“浏览器·单人人机对战”，难度 extreme，先后手 white，最多手数 100，点开始；等机器人自动落下第一颗白子后点“停止”，观察状态先变“正在停止…”，随后在数秒内变“已结束：状态=stopped …”，开始按钮恢复、停止按钮变灰。",
            ],
            "suggestion": "" if passed else "见 checks 中为 False 的项；若 stop latency 偏大，检查 BotController 轮询与 SinglePlayerSite.close() 的耗时。",
        }

    # ------------------------------------------------------------------- case 5
    def test_log_text(self) -> Dict[str, Any]:
        combined = "\n".join(v for v in self.log_obs.values() if v)
        easy_log = self.log_obs.get("easy_black", "")
        extreme_log = self.log_obs.get("extreme_white", "")
        stop_log = self.log_obs.get("extreme_stop", "")
        lines = [ln for ln in combined.splitlines() if ln.strip()]
        checks = {
            "log_non_empty": len(lines) > 0,
            "easy_log_non_empty": len([ln for ln in easy_log.splitlines() if ln.strip()]) > 0,
            "extreme_log_non_empty": len([ln for ln in extreme_log.splitlines() if ln.strip()]) > 0,
            "stop_log_non_empty": len([ln for ln in stop_log.splitlines() if ln.strip()]) > 0,
            "log_contains_start_banner": "开始：浏览器·单人人机对战" in combined,
            "log_contains_single_started_easy": "单人人机对战已开始：difficulty=easy side=black" in combined,
            "log_contains_single_started_extreme_white": "单人人机对战已开始：difficulty=extreme side=white" in combined,
            "log_contains_controller_events": ("INFO click {" in combined) and ("INFO move_confirmed {" in combined) and ("INFO game_seen {" in combined),
            "log_contains_result_lines": combined.count("RESULT ") >= 3,
            "log_contains_result_ended": "'status': 'ended'" in combined,
            "log_contains_result_max_moves": "'status': 'max_moves'" in combined,
            "log_contains_stop_request": "已请求停止，等待当前操作结束…" in combined,
            "log_contains_result_stopped": "'status': 'stopped'" in combined,
            "log_contains_game_end_event": "INFO game_end {" in combined,
        }
        passed = all(checks.values())
        return {
            "id": "log_text",
            "title": "日志文本框：非空，含开始横幅、单人开局日志、逐手事件、RESULT 与停止提示",
            "status": "PASS" if passed else "FAIL",
            "summary": f"{len(lines)} non-empty lines across easy/extreme/stop logs; failed={[k for k, v in checks.items() if not v]}",
            "checks": checks,
            "evidence": {
                "observed_in": sorted(self.log_obs.keys()),
                "line_counts": {"easy_black": len([ln for ln in easy_log.splitlines() if ln.strip()]), "extreme_white": len([ln for ln in extreme_log.splitlines() if ln.strip()]), "extreme_stop": len([ln for ln in stop_log.splitlines() if ln.strip()])},
                "easy_log_head": log_tail(easy_log, 8),
                "easy_log_tail": log_tail(easy_log, 10),
                "extreme_log_tail": log_tail(extreme_log, 18),
                "stop_log_tail": log_tail(stop_log, 14),
            },
            "repro": ["python tests/manual/gui_single_smoke.py --only easy_black,extreme_white,extreme_stop,log_text", "查看“日志”文本框内容。"],
            "suggestion": "" if passed else "见 checks 中为 False 的项。",
        }


# --------------------------------------------------------------------------- main
def load_results(fresh: bool) -> Dict[str, Any]:
    if not fresh and RESULTS_PATH.exists():
        try:
            data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("cases"), list):
                return data
        except Exception:
            pass
    return {"meta": {}, "runs": [], "cases": []}


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="gomoku-bot GUI single-player acceptance smoke test")
    parser.add_argument("--only", default=",".join(ALL_CASES), help="comma separated cases: " + ",".join(ALL_CASES) + ",restore_check")
    parser.add_argument("--fresh", action="store_true", help="discard previous logs/gui_single_qa_results.json and QA config")
    parser.add_argument("--easy-timeout", type=float, default=300.0)
    parser.add_argument("--extreme-timeout", type=float, default=180.0)
    parser.add_argument("--first-click-timeout", type=float, default=120.0)
    parser.add_argument("--stop-limit", type=float, default=15.0)
    parser.add_argument("--timeout-scale", type=float, default=1.0, help="multiply all run timeouts (debug)")
    parser.add_argument("--config-path", default=str(QA_CONFIG_PATH), help="config path used by --only restore_check")
    args = parser.parse_args(argv)

    selected = [c.strip() for c in args.only.split(",") if c.strip()]
    allowed = ALL_CASES + ["restore_check"]
    unknown = [c for c in selected if c not in allowed]
    if unknown:
        parser.error(f"unknown cases: {unknown}; choose from {allowed}")
    if selected == ["restore_check"]:
        return run_restore_check(Path(args.config_path))

    LOGS.mkdir(exist_ok=True)
    if args.fresh:
        for p in (RESULTS_PATH, QA_CONFIG_PATH, LOGS / "gui_single_qa_config_after_easy.json", LOGS / "gui_single_qa_config_after_extreme.json"):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass

    dpi_mode = enable_dpi_awareness()
    results = load_results(args.fresh)

    def file_meta(path: Path) -> Dict[str, Any]:
        return {"sha256": sha256_file(path), "mtime": mtime_iso(path), "size": path.stat().st_size if path.exists() else None}

    run_meta: Dict[str, Any] = {
        "started_at": now_iso(),
        "argv": list(sys.argv[1:] if argv is None else argv),
        "only": selected,
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "platform": platform.platform(),
        "tk_version": str(tk.TkVersion),
        "cwd": os.getcwd(),
        "dpi_awareness": dpi_mode,
        "files": {
            "gui.py": file_meta(ROOT / "gomoku_bot" / "gui.py"),
            "single_site.py": file_meta(ROOT / "gomoku_bot" / "single_site.py"),
            "gui_config.py": file_meta(ROOT / "gomoku_bot" / "gui_config.py"),
            "controller.py": file_meta(ROOT / "gomoku_bot" / "controller.py"),
        },
        "root_gui_config_json_sha_before": sha256_file(ROOT_CONFIG_PATH),
        "root_gui_config_json_exists_before": ROOT_CONFIG_PATH.exists(),
        "qa_config_path": str(QA_CONFIG_PATH),
        "pillow_available": False,
    }
    try:
        import PIL  # type: ignore

        run_meta["pillow_available"] = True
        run_meta["pillow_version"] = getattr(PIL, "__version__", "?")
    except Exception:
        pass
    results.setdefault("runs", []).append(run_meta)
    results["meta"] = run_meta

    print(f"=== gomoku-bot GUI single-player QA === {run_meta['started_at']}")
    for name, meta in run_meta["files"].items():
        print(f"  {name}: sha256={meta['sha256']} mtime={meta['mtime']} size={meta['size']}")
    print(f"cases: {selected}")

    harness: Optional[SingleQaHarness] = None
    try:
        harness = SingleQaHarness(args, results, dpi_mode)
        results["meta"]["window_geometry"] = f"{int(round(1080 * harness.scale))}x{int(round(760 * harness.scale))}+24+24"
        results["meta"]["dpi_scale"] = harness.scale
        results["meta"]["initial_widgets"] = {
            "v_mode": harness.g.v_mode.get(), "v_difficulty": harness.g.v_difficulty.get(), "v_side": harness.g.v_side.get(),
            "v_time": harness.g.v_time.get(), "v_max_moves": harness.g.v_max_moves.get(),
        }
        for cid in selected:
            print(f"\n--- running case: {cid} ---", flush=True)
            t0 = time.monotonic()
            try:
                if cid == "easy_black":
                    case = harness.test_easy_black()
                elif cid == "extreme_white":
                    case = harness.test_extreme_white()
                elif cid == "config_roundtrip":
                    case = harness.test_config_roundtrip()
                elif cid == "extreme_stop":
                    case = harness.test_extreme_stop()
                elif cid == "log_text":
                    case = harness.test_log_text()
                else:  # pragma: no cover
                    raise RuntimeError(cid)
                case["duration_s"] = round(time.monotonic() - t0, 2)
                case["finished_at"] = now_iso()
                case["files_at_case"] = {name: sha256_file(ROOT / "gomoku_bot" / name) for name in ("gui.py", "single_site.py", "gui_config.py")}
            except Exception as exc:  # noqa: BLE001
                tb = traceback.format_exc()
                print(tb, flush=True)
                stop_info = harness.safe_stop(10.0)
                case = {"id": cid, "title": cid, "status": "FAIL", "summary": f"harness exception: {exc!r}", "traceback": tb, "stop_info_after_exception": stop_info, "duration_s": round(time.monotonic() - t0, 2), "finished_at": now_iso()}
            harness.record(case)
            print(f"[{case['status']}] {case['id']} ({case.get('duration_s')}s): {case['summary']}", flush=True)
    finally:
        if harness is not None:
            try:
                harness.safe_stop(10.0)
            except Exception:
                pass
            try:
                results["meta"]["ended_at"] = now_iso()
                results["meta"]["files_end"] = {name: sha256_file(ROOT / "gomoku_bot" / name) for name in ("gui.py", "single_site.py", "gui_config.py", "controller.py")}
                results["meta"]["source_changed_during_run"] = any(results["meta"]["files_end"].get(name) != meta.get("sha256") for name, meta in results["meta"]["files"].items())
                results["meta"]["root_gui_config_json_sha_after"] = sha256_file(ROOT_CONFIG_PATH)
                results["meta"]["root_gui_config_json_unchanged"] = results["meta"]["root_gui_config_json_sha_after"] == results["meta"]["root_gui_config_json_sha_before"]
                harness.save()
            except Exception:
                pass
            try:
                harness.root.destroy()
            except Exception:
                pass

    cases = results.get("cases", [])
    print("\n=== summary ===")
    for c in cases:
        print(f"{c['status']:7s} {c['id']:16s} {c.get('summary', '')[:170]}")
    fails = [c["id"] for c in cases if c.get("status") == "FAIL"]
    blocked = [c["id"] for c in cases if c.get("status") == "BLOCKED"]
    exit_code = 1 if fails else (2 if blocked else 0)
    print(f"results: {RESULTS_PATH}")
    print(f"FAIL={fails} BLOCKED={blocked} exit={exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
