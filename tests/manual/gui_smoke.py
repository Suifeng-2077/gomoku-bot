#!/usr/bin/env python3
"""Independent GUI acceptance smoke test for gomoku-bot.

The script instantiates the real ``GomokuGui`` inside a Tk root, drives it
exclusively through its widgets / variables (``btn_start.invoke()``,
``btn_stop.invoke()``, ``StringVar.set``), pumps the Tk event loop with
``root.update()`` and records evidence for every case.

It never edits application source code. Outputs (all inside the QA scope):
    logs/gui_qa_results.json        machine readable results
    logs/gui_qa_*.png               screenshots of the GUI window (Pillow)
    logs/gui_qa_*_events.jsonl      copies of the controller event logs
    logs/gui_qa_*_headless_*.log    copies of the headless client logs

This file lives in ``tests/manual/``.  ``ROOT`` is resolved by walking up from
this file to the ancestor that contains the ``gomoku_bot`` package (normally
``tests/manual/gui_smoke.py -> parents[2]``), so every path below stays
anchored at the project root regardless of the current working directory:
``ROOT/logs`` (results, screenshots, event-log copies), ``ROOT/gomoku_bot``
(the GUI under test), ``ROOT/gui_config.json`` (the user's saved config,
never overwritten by this harness) and ``ROOT/profiles`` (browser profiles).

Usage:
    python tests/manual/gui_smoke.py                       # all cases
    python tests/manual/gui_smoke.py --only canvas,config  # subset
    python tests/manual/gui_smoke.py --only browser --fresh
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import platform
import shutil
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

# Locate the project root: the nearest ancestor that contains the gomoku_bot
# package.  For tests/manual/gui_smoke.py this is parents[2].
ROOT = next(
    (p for p in Path(__file__).resolve().parents if (p / "gomoku_bot").is_dir()),
    Path(__file__).resolve().parents[2],
)
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402

import gomoku_bot.gui as gui_mod  # noqa: E402
from gomoku_bot.gui import MODES, GomokuGui  # noqa: E402
from gomoku_bot.gui_config import save_config as _real_save_config  # noqa: E402

LOGS = ROOT / "logs"
RESULTS_PATH = LOGS / "gui_qa_results.json"
GUI_FILE = ROOT / "gomoku_bot" / "gui.py"

STAR_FILL = "#5b3a1a"
BLACK_FILL = "#111111"
WHITE_FILL = "#f5f5f5"
MARKER_FILL = "#e53935"

BOARD_SIZE = 420
BOARD_MARGIN = 24
STEP = (BOARD_SIZE - 2 * BOARD_MARGIN) / 14.0

ALL_CASES = ["canvas", "config", "host_stop", "invite", "selfplay", "log_text", "browser"]

DEFAULT_VALID = dict(
    mode="无浏览器·自测（私人房）",
    name="QA_Bot",
    opponent="QA_Dummy",
    time="300",
    threads="2",
    strength="100",
    delay_min="0.2",
    delay_max="0.5",
    seed="42",
    max_moves="100",
    invite="",
    cf_wait="45",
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


def pump(root: tk.Tk, seconds: float = 0.05) -> None:
    """Run the Tk event loop for ``seconds`` without blocking on mainloop()."""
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
        "invite": g.v_invite.get(),
        "mode": g.v_mode.get(),
    }


def log_text(g: GomokuGui) -> str:
    try:
        return g.log_text.get("1.0", "end")
    except Exception as exc:  # pragma: no cover - defensive
        return f"<log read failed: {exc!r}>"


def log_tail(text: str, n: int = 25) -> List[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-n:]


def canvas_stats(canvas: tk.Canvas) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "total_items": 0,
        "lines": 0,
        "texts": 0,
        "ovals": 0,
        "stars": [],
        "stones": [],
        "markers": [],
        "other_ovals": [],
    }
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
            cx = round((coords[0] + coords[2]) / 2.0, 2)
            cy = round((coords[1] + coords[3]) / 2.0, 2)
            rec = {
                "fill": fill,
                "outline": outline,
                "coords": coords,
                "center": [cx, cy],
                "radius": round((coords[2] - coords[0]) / 2.0, 2),
            }
            if fill == STAR_FILL and outline == "":
                out["stars"].append(rec)
            elif fill in (BLACK_FILL, WHITE_FILL):
                out["stones"].append(rec)
            elif fill == MARKER_FILL:
                out["markers"].append(rec)
            else:
                out["other_ovals"].append(rec)
    return out


def brief(stats: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "total_items": stats["total_items"],
        "lines": stats["lines"],
        "texts": stats["texts"],
        "ovals": stats["ovals"],
        "stars": len(stats["stars"]),
        "stones": len(stats["stones"]),
        "markers": len(stats["markers"]),
        "other_ovals": len(stats["other_ovals"]),
    }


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
    clicks = [r for r in rows if r.get("event") == "click"]
    return {
        "path": str(path),
        "events": len(rows),
        "counts": counts,
        "first": rows[0] if rows else None,
        "last": rows[-1] if rows else None,
        "click_cells": [[c.get("row"), c.get("col"), c.get("color")] for c in clicks][:40],
    }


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


def winner_from_status(status: str) -> str:
    for tok in status.replace("：", " ").split():
        if tok.startswith("胜者="):
            val = tok.split("=", 1)[1].strip()
            if val and val.lower() not in ("none", "null"):
                return val
    return ""


def enable_dpi_awareness() -> Optional[str]:
    """Make Tk/ImageGrab coordinates physical pixels on scaled Windows desktops."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            return "shcore.SetProcessDpiAwareness(2)"
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
            return "user32.SetProcessDPIAware()"
    except Exception as exc:
        return f"failed: {exc!r}"


def window_rect(root: tk.Tk) -> Tuple[int, int, int, int]:
    """Outer window rectangle (including title bar/borders) in physical pixels."""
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
        path = LOGS / f"gui_qa_{name}.png"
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


# --------------------------------------------------------------------------- harness
class GuiQaHarness:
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
        # Isolation: the real GUI persists its config to ROOT/gui_config.json on
        # every start.  QA must not clobber the user's saved configuration, so
        # redirect the persistence target into the QA log scope.  Validation and
        # serialization still run through the real save_config().
        gui_mod.save_config = self._qa_save_config
        self.root = tk.Tk()
        win_w, win_h = int(round(1080 * self.scale)), int(round(760 * self.scale))
        self.root.geometry(f"{win_w}x{win_h}+24+24")
        self.g = GomokuGui(self.root)
        self.log_obs: Dict[str, str] = {}
        try:
            self.root.geometry(f"{win_w}x{win_h}+24+24")
            self.root.lift()
        except Exception:
            pass
        pump(self.root, 0.3)

    # ---------------------------------------------------------------- plumbing
    def _qa_save_config(self, cfg: Any, path: Any = None) -> Path:
        target = LOGS / "gui_qa_saved_config.json"
        out = _real_save_config(cfg, path=target)
        self.saved_configs.append({"at": now_iso(), "path": str(out), "cfg": dict(cfg)})
        return out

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

    def safe_stop(self, limit: float = 20.0) -> Dict[str, Any]:
        g = self.g
        info: Dict[str, Any] = {}
        try:
            self.root.update()
        except Exception:
            pass
        if g.running:
            info["stop_requested_at"] = round(time.monotonic(), 3)
            g.btn_stop.invoke()
            ok, waited = wait_for(self.root, lambda: not g.running, limit)
            info["stopped"] = ok
            info["waited_s"] = round(waited, 2)
            pump(self.root, 0.3)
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
            if el >= timeout:
                return False, el
            time.sleep(0.05)

    # ------------------------------------------------------------------- case 5
    def test_canvas(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        pump(root, 0.2)
        base = canvas_stats(g.canvas)
        checks: Dict[str, bool] = {
            "base_30_grid_lines": base["lines"] == 30,
            "base_5_star_points": len(base["stars"]) == 5,
            "base_no_stones": len(base["stones"]) == 0,
            "base_no_marker": len(base["markers"]) == 0,
        }

        stones1 = {(7, 7): 1, (7, 6): 2, (8, 8): 1, (8, 7): 2, (6, 6): 1}
        board1 = [[0] * 15 for _ in range(15)]
        for (r, c), s in stones1.items():
            board1[r][c] = s
        moves1 = [[7, 7, 1], [7, 6, 2], [8, 8, 1], [8, 7, 2], [6, 6, 1]]
        snap1 = {
            "in_game": True,
            "my_color": "black",
            "my_turn": True,
            "board": board1,
            "moves": moves1,
            "last_move": {"row": 6, "col": 6},
            "status": "in_game",
        }
        g.q.put(("snapshot", snap1))
        got5, waited1 = wait_for(root, lambda: len(canvas_stats(g.canvas)["stones"]) == 5, 3.0)
        pump(root, 0.15)
        s1 = canvas_stats(g.canvas)
        status1 = g.v_status.get()

        expected1 = [
            (7, 7, BLACK_FILL),
            (7, 6, WHITE_FILL),
            (8, 8, BLACK_FILL),
            (8, 7, WHITE_FILL),
            (6, 6, BLACK_FILL),
        ]
        matches1: List[Dict[str, Any]] = []
        for r, c, fill in expected1:
            ex = BOARD_MARGIN + c * STEP
            ey = BOARD_MARGIN + r * STEP
            hit = [s for s in s1["stones"] if abs(s["center"][0] - ex) <= 0.6 and abs(s["center"][1] - ey) <= 0.6]
            matches1.append({
                "row": r,
                "col": c,
                "expected_fill": fill,
                "expected_center": [round(ex, 2), round(ey, 2)],
                "hits": len(hit),
                "actual_fill": hit[0]["fill"] if hit else None,
                "actual_center": hit[0]["center"] if hit else None,
                "radius": hit[0]["radius"] if hit else None,
                "ok": len(hit) == 1 and hit[0]["fill"] == fill and abs(hit[0]["radius"] - STEP * 0.42) <= 0.1,
            })
        last1 = (BOARD_MARGIN + 6 * STEP, BOARD_MARGIN + 6 * STEP)
        marker_ok1 = (
            len(s1["markers"]) == 1
            and abs(s1["markers"][0]["center"][0] - last1[0]) <= 0.6
            and abs(s1["markers"][0]["center"][1] - last1[1]) <= 0.6
        )
        checks.update({
            "snapshot_processed_within_3s": got5,
            "stones_drawn_5": len(s1["stones"]) == 5,
            "stones_fill_and_position_correct": all(m["ok"] for m in matches1),
            "last_move_marker_red_at_6_6": marker_ok1,
            "total_ovals_5_stars_plus_5_stones_plus_marker": s1["ovals"] == 11 and len(s1["stars"]) == 5,
            "status_shows_turn": status1 == "运行中 · 我=black · 轮到我",
            "grid_lines_still_30": s1["lines"] == 30,
        })
        shot = take_screenshot(root, "canvas")

        # second snapshot: redraw with a different board; old items must be cleared
        stones2 = dict(stones1)
        stones2[(0, 0)] = 1
        stones2[(14, 14)] = 2
        board2 = [[0] * 15 for _ in range(15)]
        for (r, c), s in stones2.items():
            board2[r][c] = s
        moves2 = moves1 + [[0, 0, 1], [14, 14, 2]]
        snap2 = {
            "in_game": True,
            "my_color": "white",
            "my_turn": False,
            "board": board2,
            "moves": moves2,
            "last_move": {"row": 14, "col": 14},
            "status": "in_game",
        }
        g.q.put(("snapshot", snap2))
        got7, _ = wait_for(root, lambda: len(canvas_stats(g.canvas)["stones"]) == 7, 3.0)
        pump(root, 0.15)
        s2 = canvas_stats(g.canvas)
        status2 = g.v_status.get()
        last2 = (BOARD_MARGIN + 14 * STEP, BOARD_MARGIN + 14 * STEP)
        marker_ok2 = (
            len(s2["markers"]) == 1
            and abs(s2["markers"][0]["center"][0] - last2[0]) <= 0.6
            and abs(s2["markers"][0]["center"][1] - last2[1]) <= 0.6
        )
        checks.update({
            "second_snapshot_redraw_7_stones": got7 and len(s2["stones"]) == 7,
            "redraw_clears_old_items_no_accumulation": s2["ovals"] == 13 and len(s2["stars"]) == 5,
            "second_last_move_marker_at_14_14": marker_ok2,
            "status_shows_opponent_turn": status2 == "运行中 · 我=white · 等对手",
        })

        passed = all(checks.values())
        return {
            "id": "canvas",
            "title": "棋盘 Canvas：snapshot 事件驱动绘制棋子",
            "status": "PASS" if passed else "FAIL",
            "summary": f"base={brief(base)}; after5={brief(s1)}; after7={brief(s2)}; status='{status1}' -> '{status2}'",
            "checks": checks,
            "evidence": {
                "base": brief(base),
                "after_snapshot_5_stones": brief(s1),
                "stones_after_snapshot_1": s1["stones"],
                "stone_matches_1": matches1,
                "markers_after_snapshot_1": s1["markers"],
                "status_1": status1,
                "wait_s_1": round(waited1, 3),
                "after_snapshot_7_stones": brief(s2),
                "markers_after_snapshot_2": s2["markers"],
                "status_2": status2,
                "expected_geometry": {"size": BOARD_SIZE, "margin": BOARD_MARGIN, "step": round(STEP, 4), "stone_radius": round(STEP * 0.42, 3)},
                "screenshot": shot,
            },
            "repro": [
                "python tests/manual/gui_smoke.py --only canvas",
                "等价手动：启动 GUI；构造 board[7][7]=1, board[7][6]=2, board[8][8]=1, board[8][7]=2, board[6][6]=1 的 snapshot，令 g.q.put(('snapshot', snap))；等待 100ms 轮询后观察“实时棋盘”。",
            ],
            "suggestion": "" if passed else "检查 _poll_queue 的 snapshot 分支 / _draw_board 的坐标与颜色映射，见 checks 中为 False 的项。",
        }

    # ------------------------------------------------------------------- case 4
    def test_config(self) -> Dict[str, Any]:
        g = self.g
        baseline = dict(DEFAULT_VALID)
        subcases: List[Dict[str, Any]] = []

        def read_with(overrides: Dict[str, Any]) -> Tuple[str, Any]:
            set_vars(g, **baseline)
            set_vars(g, **overrides)
            try:
                return "ok", g._read_config()
            except ValueError as exc:
                return "ValueError", str(exc)
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__, str(exc)

        # --- positive baseline
        st, val = read_with({})
        ok_base = (
            st == "ok"
            and isinstance(val, dict)
            and val.get("mode") == "无浏览器·自测（私人房）"
            and val.get("name") == "QA_Bot"
            and val.get("opponent_name") == "QA_Dummy"
            and val.get("time_ms") == 300
            and abs(val.get("delay_min", -1) - 0.2) < 1e-9
            and abs(val.get("delay_max", -1) - 0.5) < 1e-9
            and val.get("delay_seed") == 42
            and abs(val.get("cf_wait", -1) - 45.0) < 1e-9
            and val.get("invite") == ""
        )
        subcases.append({
            "label": "valid_baseline_selfplay",
            "required": True,
            "input": {},
            "expected": "返回 dict：mode=模式标签「无浏览器·自测（私人房）」, name=QA_Bot, opponent_name=QA_Dummy, time_ms=300, delay 0.2/0.5, seed=42, cf_wait=45.0（_on_start 再把标签映射为 worker 的 selfplay）",
            "outcome": st,
            "returned": val if st == "ok" else None,
            "message": val if st != "ok" else "",
            "passed": ok_base,
        })

        # --- required negative cases + extra edge cases
        negative_cases = [
            ("delay_min_gt_delay_max", True, {"delay_min": "2.0", "delay_max": "1.0"}, "延迟"),
            ("time_ms_too_small_10", True, {"time": "10"}, "不能小于 50"),
            ("join_missing_invite_headless", True, {"mode": "无浏览器·加入私人房", "invite": ""}, "邀请链接"),
            ("time_ms_boundary_49", False, {"time": "49"}, "不能小于 50"),
            ("delay_min_negative", False, {"delay_min": "-0.1", "delay_max": "1.0"}, "延迟"),
            ("delay_max_not_number", False, {"delay_max": "xyz"}, "必须是数字"),
            ("time_ms_not_integer", False, {"time": "abc"}, "必须是整数"),
            ("join_missing_invite_browser", False, {"mode": "浏览器·加入私人房", "invite": ""}, "邀请链接"),
            ("unknown_mode", False, {"mode": "不存在的模式"}, "未知模式"),
            ("seed_not_integer", False, {"seed": "abc"}, "随机种子必须是整数"),
        ]
        for label, required, overrides, substr in negative_cases:
            st, val = read_with(overrides)
            msg = val if isinstance(val, str) else ""
            passed = st == "ValueError" and substr in msg
            subcases.append({
                "label": label,
                "required": required,
                "input": overrides,
                "expected": f"ValueError，消息含 {substr!r}",
                "outcome": st,
                "message": msg,
                "passed": passed,
            })

        # --- extra positive cases
        st, val = read_with({"time": "50"})
        subcases.append({
            "label": "time_ms_boundary_50_accepted",
            "required": False,
            "input": {"time": "50"},
            "expected": "接受，time_ms=50",
            "outcome": st,
            "returned": {"time_ms": val.get("time_ms")} if st == "ok" else None,
            "message": val if st != "ok" else "",
            "passed": st == "ok" and val.get("time_ms") == 50,
        })

        st, val = read_with({"mode": "无浏览器·加入私人房", "invite": " https://gomoku.com/room/QA_TEST "})
        subcases.append({
            "label": "join_with_invite_accepted_and_trimmed",
            "required": False,
            "input": {"mode": "无浏览器·加入私人房", "invite": " https://gomoku.com/room/QA_TEST "},
            "expected": "接受，mode=「无浏览器·加入私人房」，invite 去除首尾空白",
            "outcome": st,
            "returned": {"mode": val.get("mode"), "invite": val.get("invite")} if st == "ok" else None,
            "message": val if st != "ok" else "",
            "passed": st == "ok" and val.get("mode") == "无浏览器·加入私人房" and val.get("invite") == "https://gomoku.com/room/QA_TEST",
        })

        st, val = read_with({"name": "", "opponent": "", "seed": ""})
        subcases.append({
            "label": "empty_name_opponent_seed_defaults",
            "required": False,
            "input": {"name": "", "opponent": "", "seed": ""},
            "expected": "空昵称回退 MyBot，空对手名回退 Dummy，空种子 -> None",
            "outcome": st,
            "returned": {"name": val.get("name"), "opponent_name": val.get("opponent_name"), "delay_seed": val.get("delay_seed")} if st == "ok" else None,
            "message": val if st != "ok" else "",
            "passed": st == "ok" and val.get("name") == "MyBot" and val.get("opponent_name") == "Dummy" and val.get("delay_seed") is None,
        })

        # restore a valid baseline for later cases
        set_vars(g, **baseline)
        pump(self.root, 0.05)

        required_failed = [s["label"] for s in subcases if s["required"] and not s["passed"]]
        extras_failed = [s["label"] for s in subcases if not s["required"] and not s["passed"]]
        passed = not required_failed
        if passed:
            summary = f"{sum(1 for s in subcases if s['passed'])}/{len(subcases)} 子用例通过；3 个必测非法输入全部抛 ValueError"
            if extras_failed:
                summary += f"；附加用例失败: {extras_failed}"
        else:
            summary = f"必测非法输入未被正确拒绝: {required_failed}"
        return {
            "id": "config",
            "title": "_read_config() 参数校验（非法输入应抛 ValueError，不弹窗）",
            "status": "PASS" if passed else "FAIL",
            "summary": summary,
            "required_failed": required_failed,
            "extras_failed": extras_failed,
            "subcases": subcases,
            "evidence": {"subcases": subcases},
            "repro": [
                "python tests/manual/gui_smoke.py --only config",
                "手动等价：设置 延迟最小=2.0、延迟最大=1.0 → 开始（会弹“参数错误：延迟要求 0 <= 最小 <= 最大”）；思考时间=10 → 弹“思考时间至少 50ms”；模式=无浏览器·加入私人房 且邀请链接为空 → 弹“加入私人房需要填写邀请链接”。",
            ],
            "suggestion": "" if passed else "见 subcases 中 passed=false 的项。",
        }

    # --------------------------------------------------------- case 3 (+ logs)
    def test_host_stop(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(
            g,
            mode="无浏览器·私人房开房",
            name="QA_HostBot",
            opponent="QA_Dummy",
            time="300",
            threads="2",
            strength="100",
            delay_min="0.2",
            delay_max="0.5",
            seed="42",
            max_moves="100",
            invite="",
            cf_wait="10",
        )
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        before_events_all = {p.name for p in before_events}

        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)

        # stay in the waiting state for ~1.6 s
        samples: List[Dict[str, Any]] = [{"t": 0.0, "status": immediate["status"], "running": immediate["running"]}]
        last_status = immediate["status"]
        while time.monotonic() - t0 < 1.6:
            pump(root, 0.05)
            st = g.v_status.get()
            if st != last_status:
                last_status = st
                samples.append({"t": round(time.monotonic() - t0, 2), "status": st, "running": bool(g.running)})
        pre_stop = ui_state(g)
        shot = take_screenshot(root, "host_waiting")

        t_req = time.monotonic()
        g.btn_stop.invoke()
        root.update()
        right_after = ui_state(g)
        stopped, waited = wait_for(root, lambda: not g.running, self.args.stop_limit)
        pump(root, 0.4)
        final = ui_state(g)
        elapsed_to_stop = time.monotonic() - t_req
        final_status = g.v_status.get()
        log = log_text(g)
        self.log_obs["host_stop"] = log

        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_qa_host_stop_events.jsonl")
        host_log_copy = copy_evidence(LOGS / "headless_host.log", "gui_qa_host_stop_headless_host.log")

        checks = {
            "start_sets_running_true": immediate["running"] is True,
            "start_disables_start_enables_stop": immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "still_running_in_wait_before_stop": pre_stop["running"] is True and pre_stop["btn_stop"] == "normal",
            "stop_sets_stop_event": right_after["stop_event"] is True,
            "stop_sets_status_stopping": right_after["status"] == "正在停止…",
            "running_false_within_limit": stopped and waited < self.args.stop_limit,
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "worker_thread_exited": final["worker_alive"] is False,
            "final_status_ended_stopped": final_status.startswith("已结束：") and "状态=stopped" in final_status,
        }
        passed = all(checks.values())
        return {
            "id": "host_stop",
            "title": "等待模式（无浏览器·私人房开房）启动后 1.6s 点“停止”：running 变 False、按钮恢复",
            "status": "PASS" if passed else "FAIL",
            "summary": f"stop latency={elapsed_to_stop:.2f}s (<{self.args.stop_limit}s); final status='{final_status}'; buttons start={final['btn_start']} stop={final['btn_stop']}; worker_alive={final['worker_alive']}",
            "checks": checks,
            "evidence": {
                "config": {"mode": "无浏览器·私人房开房", "name": "QA_HostBot"},
                "immediate_after_start": immediate,
                "status_samples_while_waiting": samples,
                "pre_stop": pre_stop,
                "right_after_btn_stop_invoke": right_after,
                "stop_latency_s": round(elapsed_to_stop, 3),
                "final": final,
                "final_status": final_status,
                "log_tail": log_tail(log, 20),
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "headless_host_log_copy": host_log_copy,
                "screenshot_before_stop": shot,
                "config_saved_by_on_start": self.last_saved_config(),
            },
            "repro": [
                "python tests/manual/gui_smoke.py --only host_stop",
                "手动等价：模式选“无浏览器·私人房开房”，昵称 QA_HostBot，点“开始”，等约 1.5 秒（此时状态应为“运行中…”并等待对手加入），点“停止”。",
            ],
            "suggestion": "" if passed else "见 checks 中为 False 的项；若 worker_thread_exited 为 False 需检查 _worker finally 是否在 create_room 阻塞期间无法退出。",
        }

    # --------------------------------------------------------------- case 6
    def test_invite(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(
            g,
            mode="无浏览器·私人房开房",
            name="QA_HostInvite",
            opponent="QA_Dummy",
            time="300",
            threads="2",
            strength="100",
            delay_min="0.2",
            delay_max="0.5",
            seed="42",
            max_moves="100",
            invite="",
            cf_wait="10",
        )
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        got_invite, waited = wait_for(
            root,
            lambda: g.v_invite.get().strip().startswith("http") or not g.running,
            self.args.invite_timeout,
        )
        invite = g.v_invite.get().strip()
        at_invite = ui_state(g)
        log_at_invite = log_text(g)
        self.log_obs["invite"] = log_at_invite
        shot = take_screenshot(root, "host_invite")
        clip: Dict[str, Any] = {}
        try:
            clip["value"] = root.clipboard_get()
        except Exception as exc:
            clip["error"] = repr(exc)

        stop_info = self.safe_stop(self.args.stop_limit)
        final = ui_state(g)
        log = log_text(g)
        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None

        invite_is_url = invite.startswith("https://") or invite.startswith("http://")
        checks = {
            "invite_filled_in_v_invite": got_invite and invite_is_url,
            "invite_looks_like_gomoku_link": ("gomoku" in invite.lower()) if invite else False,
            "host_still_running_waiting_when_invite_arrives": at_invite["running"] is True and at_invite["status"] == "运行中…",
            "invite_logged_as_auto_copied": "邀请链接已自动复制到剪贴板" in log_at_invite,
            "clipboard_equals_invite": clip.get("value") == invite if invite else False,
            "stopped_cleanly_after_invite": stop_info.get("stopped") is True and final["btn_start"] == "normal" and final["btn_stop"] == "disabled",
        }
        passed = all(checks.values())
        return {
            "id": "invite",
            "title": "host 模式邀请链接自动填入 v_invite（并自动复制到剪贴板）",
            "status": "PASS" if passed else "FAIL",
            "summary": f"invite='{invite}' after {waited:.2f}s; clipboard_match={checks['clipboard_equals_invite']}; status at invite='{at_invite['status']}'",
            "checks": checks,
            "evidence": {
                "config": {"mode": "无浏览器·私人房开房", "name": "QA_HostInvite"},
                "invite": invite,
                "invite_wait_s": round(waited, 3),
                "state_at_invite": at_invite,
                "log_at_invite": log_tail(log_at_invite, 12),
                "clipboard": clip,
                "stop_after_invite": stop_info,
                "final": final,
                "events_file": str(ev_path) if ev_path else None,
                "screenshot": shot,
                "config_saved_by_on_start": self.last_saved_config(),
            },
            "repro": [
                "python tests/manual/gui_smoke.py --only invite",
                "手动等价：模式选“无浏览器·私人房开房”，点“开始”，等待约 1–3 秒，观察“邀请链接”输入框自动出现 https://... 链接且日志出现“邀请链接已自动复制到剪贴板”。",
            ],
            "suggestion": "" if passed else "检查 _worker 的 host 分支是否 q.put(('invite', url)) 以及 _poll_queue 的 invite 分支。",
        }

    # ------------------------------------------------------------------- case 1
    def test_selfplay(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        set_vars(
            g,
            mode="无浏览器·自测（私人房）",
            name="QA_Bot",
            opponent="QA_Dummy",
            time="300",
            threads="2",
            strength="100",
            delay_min="0.2",
            delay_max="0.5",
            seed="42",
            max_moves="100",
            invite="",
            cf_wait="45",
        )
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions: List[Dict[str, Any]] = []
        last_status = {"v": None}

        def on_tick(el: float) -> None:
            st = g.v_status.get()
            if st != last_status["v"]:
                last_status["v"] = st
                transitions.append({"t": round(el, 2), "status": st})

        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last_status["v"] = immediate["status"]

        finished, waited = self._wait_finished(self.args.selfplay_timeout, on_tick)
        pump(root, 0.45)
        final = ui_state(g)
        total = time.monotonic() - t0
        status = g.v_status.get()
        log = log_text(g)
        self.log_obs["selfplay"] = log
        result = parse_result_line(log)
        winner = winner_from_status(status)
        canvas = canvas_stats(g.canvas)
        shot = take_screenshot(root, "selfplay_end")

        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_qa_selfplay_events.jsonl")
        host_copy = copy_evidence(LOGS / "headless_host.log", "gui_qa_selfplay_headless_host.log")
        opp_copy = copy_evidence(LOGS / "headless_opponent.log", "gui_qa_selfplay_headless_opponent.log")

        log_lines = [ln for ln in log.splitlines() if ln.strip()]
        res_status = result.get("status") if isinstance(result, dict) else None
        res_error = result.get("error") if isinstance(result, dict) else None
        clicked = result.get("moves_clicked") if isinstance(result, dict) else None
        counts = (ev_summary or {}).get("counts", {})

        checks = {
            "finished_before_timeout": finished,
            "status_contains_已结束": "已结束" in status,
            "status_contains_winner": bool(winner),
            "result_status_ended": res_status == "ended",
            "result_error_none": res_error is None,
            "moves_were_clicked": isinstance(clicked, int) and clicked > 0,
            "events_show_game_end": counts.get("game_end", 0) >= 1 and counts.get("move_confirmed", 0) >= 1,
            "canvas_shows_stones_after_game": len(canvas["stones"]) > 0,
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "running_false": final["running"] is False,
            "worker_thread_exited": final["worker_alive"] is False,
        }
        passed = all(checks.values())
        return {
            "id": "selfplay",
            "title": "无浏览器·自测（私人房）QA_Bot vs QA_Dummy：能结束并显示胜者",
            "status": "PASS" if passed else "FAIL",
            "summary": f"finished={finished} in {total:.1f}s; status='{status}'; winner='{winner}'; result.status={res_status}; clicks={clicked}; canvas stones={len(canvas['stones'])}",
            "checks": checks,
            "evidence": {
                "config": {"mode": "无浏览器·自测（私人房）", "name": "QA_Bot", "opponent_name": "QA_Dummy", "time_ms": 300, "delay_min": 0.2, "delay_max": 0.5},
                "immediate_after_start": immediate,
                "finished": finished,
                "total_s": round(total, 2),
                "status": status,
                "winner": winner,
                "result": result,
                "final": final,
                "status_transitions": transitions,
                "log_line_count": len(log_lines),
                "log_head": log_lines[:6],
                "log_tail": log_lines[-14:],
                "canvas_after_game": brief(canvas),
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "headless_host_log_copy": host_copy,
                "headless_opponent_log_copy": opp_copy,
                "screenshot": shot,
                "config_saved_by_on_start": self.last_saved_config(),
            },
            "repro": [
                "python tests/manual/gui_smoke.py --only selfplay",
                "手动等价：模式选“无浏览器·自测（私人房）”，昵称 QA_Bot，脚本对手名 QA_Dummy，思考时间 300，延迟 0.2–0.5，点“开始”，等待状态栏出现“已结束：…胜者=…”。",
            ],
            "suggestion": "" if passed else "见 checks 中为 False 的项；对照 logs/gui_qa_selfplay_events.jsonl 与 headless 日志定位。",
        }

    # ------------------------------------------------------------ log check (6)
    def test_log_text(self) -> Dict[str, Any]:
        g = self.g
        log = "\n".join([v for v in self.log_obs.values() if v]) + "\n" + log_text(g)
        selfplay_log = self.log_obs.get("selfplay", "")
        log_lines_count = len([ln for ln in (selfplay_log or log).splitlines() if ln.strip()])
        lines = [ln for ln in log.splitlines() if ln.strip()]
        checks = {
            "log_text_non_empty": len(lines) > 0,
            "log_contains_start_banner": "开始：" in log,
            "log_contains_result_line": "RESULT " in log,
            "log_contains_stop_request": "已请求停止" in log,
            "log_contains_auto_copy_notice": "邀请链接已自动复制到剪贴板" in log,
            "log_contains_move_events": "move_confirmed" in log or "click " in log,
        }
        passed = checks["log_text_non_empty"] and checks["log_contains_start_banner"] and checks["log_contains_result_line"]
        return {
            "id": "log_text",
            "title": "日志文本框非空且记录开始/RESULT（含停止与自动复制提示）",
            "status": "PASS" if passed else "FAIL",
            "summary": f"{log_lines_count} non-empty lines (selfplay log); start_banner={checks['log_contains_start_banner']}; RESULT={checks['log_contains_result_line']}; move_events={checks['log_contains_move_events']}; stop_notice={checks['log_contains_stop_request']}; auto_copy_notice={checks['log_contains_auto_copy_notice']}",
            "checks": checks,
            "evidence": {"selfplay_log_line_count": log_lines_count, "observed_in": sorted(self.log_obs.keys()), "log_tail": lines[-30:]},
            "repro": ["python tests/manual/gui_smoke.py --only selfplay,invite,log_text", "查看“日志”文本框是否出现开始分隔线、逐手事件与 RESULT 行。"],
            "suggestion": "" if passed else "检查 _setup_logging 是否把 QueueHandler 挂到 root logger，以及 _poll_queue 是否消费 log 消息。",
        }

    # ------------------------------------------------------------------- case 2
    def test_browser(self) -> Dict[str, Any]:
        g = self.g
        root = self.root
        profile_name = "browser_selfplay_QA_ClickBot"
        profile_dir = ROOT / "profiles" / profile_name
        profile_existed_at_start = profile_dir.exists()
        set_vars(
            g,
            mode="浏览器·自测（私人房）",
            name="QA_ClickBot",
            opponent="QA_Dummy",
            time="500",
            threads="2",
            strength="100",
            delay_min="0.5",
            delay_max="1.0",
            seed="42",
            max_moves="100",
            invite="",
            cf_wait="45",
        )
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions: List[Dict[str, Any]] = []
        last_status = {"v": None}
        last_sample = {"t": -99.0}

        def on_tick(el: float) -> None:
            st = g.v_status.get()
            if st != last_status["v"]:
                last_status["v"] = st
                transitions.append({"t": round(el, 2), "status": st})
            if el - last_sample["t"] >= 10.0:
                last_sample["t"] = el
                transitions.append({"t": round(el, 2), "status": st, "heartbeat": True, "running": bool(g.running)})

        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last_status["v"] = immediate["status"]

        finished, waited = self._wait_finished(self.args.browser_timeout, on_tick)
        timed_out = not finished
        if timed_out:
            shot_timeout = take_screenshot(root, "browser_timeout")
            stop_info = self.safe_stop(self.args.stop_limit)
        else:
            shot_timeout = None
            stop_info = None
        pump(root, 0.45)
        total = time.monotonic() - t0
        final = ui_state(g)
        status = g.v_status.get()
        log = log_text(g)
        lines = [ln for ln in log.splitlines() if ln.strip()]
        result = parse_result_line(log)
        winner = winner_from_status(status)
        canvas = canvas_stats(g.canvas)
        shot = take_screenshot(root, "browser_end")

        new_ev = new_files("events_gui_*.jsonl", before_events)
        ev_path = new_ev[-1] if new_ev else None
        ev_summary = summarize_events(ev_path) if ev_path else None
        ev_copy = copy_evidence(ev_path, "gui_qa_browser_events.jsonl")
        opp_copy = copy_evidence(LOGS / "headless_opponent.log", "gui_qa_browser_headless_opponent.log")

        res_status = result.get("status") if isinstance(result, dict) else None
        res_error = result.get("error") if isinstance(result, dict) else None
        res_reason = result.get("reason") if isinstance(result, dict) else None
        clicked = result.get("moves_clicked") if isinstance(result, dict) else None
        counts = (ev_summary or {}).get("counts", {})
        blob = (status + "\n" + log).lower()
        cf_markers = ["浏览器页面未就绪", "cloudflare", "challenge", "验证页", "人机验证", "cf 等待"]
        cf_hit = [m for m in cf_markers if m.lower() in blob]
        browser_unavailable = ("浏览器页面未就绪" in status) or ("浏览器无法创建私人房" in status) or ("浏览器无法加入私人房" in status)

        # ---- classification
        if finished and status.startswith("已结束：") and winner and res_status == "ended" and res_error is None:
            verdict = "PASS"
            reason = "浏览器自测完整结束并给出胜者"
        elif finished and browser_unavailable:
            verdict = "BLOCKED"
            reason = "浏览器页面未就绪/无法建房（Cloudflare 或页面环境阻塞），非对局逻辑失败"
        elif (not finished) and browser_unavailable:
            verdict = "BLOCKED"
            reason = "超时且状态显示浏览器页面未就绪（Cloudflare 阻塞）"
        elif finished and status.startswith("出错："):
            verdict = "FAIL"
            reason = "worker 抛错退出：" + status
        elif finished and "状态=stopped" in status and stop_info is None:
            verdict = "FAIL"
            reason = "未请求停止却以 stopped 结束（stop_event 被提前置位）"
        elif finished and "状态=max_moves" in status:
            verdict = "FAIL"
            reason = "达到 max_moves 仍未结束对局"
        elif finished and "状态=timeout" in status:
            verdict = "FAIL"
            reason = "等待开局超时（start_timeout）"
        elif finished and "状态=error" in status:
            verdict = "FAIL"
            reason = f"controller 以 error 结束：{res_error or res_reason}"
        elif timed_out:
            verdict = "BLOCKED" if cf_hit else "FAIL"
            reason = f"harness 等待 {self.args.browser_timeout}s 未结束，状态='{status}'，CF 标记={cf_hit}"
        else:
            verdict = "FAIL"
            reason = "未分类的异常结束状态：" + status

        checks = {
            "finished_before_timeout": finished,
            "status_contains_已结束": "已结束" in status,
            "status_contains_winner": bool(winner),
            "result_status_ended": res_status == "ended",
            "result_error_none": res_error is None,
            "moves_were_clicked": isinstance(clicked, int) and clicked > 0,
            "events_show_game_end": counts.get("game_end", 0) >= 1,
            "canvas_shows_stones_after_game": len(canvas["stones"]) > 0,
            "btn_start_restored_normal": final["btn_start"] == "normal",
            "btn_stop_disabled_again": final["btn_stop"] == "disabled",
            "running_false": final["running"] is False,
            "worker_thread_exited": final["worker_alive"] is False,
        }
        return {
            "id": "browser",
            "title": "浏览器·自测（私人房）QA_ClickBot vs QA_Dummy（Chrome+CDP，cf_wait=45）：能结束",
            "status": verdict,
            "reason": reason,
            "summary": f"[{verdict}] {reason}; finished={finished} in {total:.1f}s; status='{status}'; winner='{winner}'; result.status={res_status}; clicks={clicked}; cf_markers={cf_hit}",
            "checks": checks,
            "evidence": {
                "config": {"mode": "浏览器·自测（私人房）", "name": "QA_ClickBot", "opponent_name": "QA_Dummy", "time_ms": 500, "delay_min": 0.5, "delay_max": 1.0, "cf_wait": 45},
                "profile_dir": str(profile_dir),
                "profile_existed_before": profile_existed_at_start,
                "immediate_after_start": immediate,
                "finished": finished,
                "timed_out": timed_out,
                "total_s": round(total, 2),
                "status": status,
                "winner": winner,
                "result": result,
                "final": final,
                "status_transitions": transitions,
                "stop_info": stop_info,
                "log_line_count": len(lines),
                "log_tail": lines[-40:],
                "cf_markers_hit": cf_hit,
                "canvas_after_game": brief(canvas),
                "events_file": str(ev_path) if ev_path else None,
                "events_copy": ev_copy,
                "events_summary": ev_summary,
                "headless_opponent_log_copy": opp_copy,
                "screenshot_end": shot,
                "screenshot_timeout": shot_timeout,
                "config_saved_by_on_start": self.last_saved_config(),
            },
            "repro": [
                "python tests/manual/gui_smoke.py --only browser",
                "手动等价：模式选“浏览器·自测（私人房）”，昵称 QA_ClickBot，脚本对手名 QA_Dummy，思考时间 500，延迟 0.5–1.0，CF 等待 45，点“开始”；Chrome 弹出后若出现 Cloudflare 验证页，在 45 秒内手动点勾选框。",
            ],
            "suggestion": "" if verdict == "PASS" else ("环境阻塞：Cloudflare 未在 cf_wait 内自动通过。可重跑（持久化 profile 往往已带 cf_clearance），或在 Chrome 窗口内人工点一次验证；不建议把它记为对局逻辑缺陷。" if verdict == "BLOCKED" else "见 reason / log_tail / events_summary 定位。"),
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
    parser = argparse.ArgumentParser(description="gomoku-bot GUI acceptance smoke test")
    parser.add_argument("--only", default=",".join(ALL_CASES), help="comma separated cases: " + ",".join(ALL_CASES))
    parser.add_argument("--fresh", action="store_true", help="discard previous logs/gui_qa_results.json")
    parser.add_argument("--selfplay-timeout", type=float, default=180.0)
    parser.add_argument("--browser-timeout", type=float, default=240.0)
    parser.add_argument("--stop-limit", type=float, default=15.0)
    parser.add_argument("--invite-timeout", type=float, default=25.0)
    args = parser.parse_args(argv)
    dpi_mode = enable_dpi_awareness()

    selected = [c.strip() for c in args.only.split(",") if c.strip()]
    unknown = [c for c in selected if c not in ALL_CASES]
    if unknown:
        parser.error(f"unknown cases: {unknown}; choose from {ALL_CASES}")

    LOGS.mkdir(exist_ok=True)
    results = load_results(args.fresh)
    run_meta = {
        "started_at": now_iso(),
        "argv": list(sys.argv[1:] if argv is None else argv),
        "only": selected,
        "python": sys.version.split()[0],
        "executable": sys.executable,
        "platform": platform.platform(),
        "tk_version": str(tk.TkVersion),
        "cwd": os.getcwd(),
        "gui_file": str(GUI_FILE),
        "gui_sha256_start": sha256_file(GUI_FILE),
        "gui_mtime_start": mtime_iso(GUI_FILE),
        "gui_size_start": GUI_FILE.stat().st_size if GUI_FILE.exists() else None,
        "gui_config_module_present": (ROOT / "gomoku_bot" / "gui_config.py").exists(),
        "root_gui_config_json_exists_before": (ROOT / "gui_config.json").exists(),
        "root_gui_config_json_sha_before": sha256_file(ROOT / "gui_config.json"),
        "save_config_redirected_to": str(LOGS / "gui_qa_saved_config.json"),
        "pillow_available": False,
        "dpi_awareness": dpi_mode,
    }
    try:
        import PIL  # type: ignore

        run_meta["pillow_available"] = True
        run_meta["pillow_version"] = getattr(PIL, "__version__", "?")
    except Exception:
        pass
    results.setdefault("runs", []).append(run_meta)
    results["meta"] = run_meta

    print(f"=== gomoku-bot GUI QA smoke === {run_meta['started_at']}")
    print(f"gui.py sha256={run_meta['gui_sha256_start']} mtime={run_meta['gui_mtime_start']} size={run_meta['gui_size_start']}")
    print(f"cases: {selected}")

    harness: Optional[GuiQaHarness] = None
    exit_code = 0
    try:
        harness = GuiQaHarness(args, results, dpi_mode)
        results["meta"]["window_geometry"] = f"{int(round(1080 * harness.scale))}x{int(round(760 * harness.scale))}+24+24"
        results["meta"]["dpi_scale"] = harness.scale
        for cid in selected:
            print(f"\n--- running case: {cid} ---", flush=True)
            t0 = time.monotonic()
            try:
                if cid == "canvas":
                    case = harness.test_canvas()
                elif cid == "config":
                    case = harness.test_config()
                elif cid == "host_stop":
                    case = harness.test_host_stop()
                elif cid == "invite":
                    case = harness.test_invite()
                elif cid == "selfplay":
                    case = harness.test_selfplay()
                elif cid == "log_text":
                    case = harness.test_log_text()
                elif cid == "browser":
                    case = harness.test_browser()
                else:  # pragma: no cover
                    raise RuntimeError(cid)
                case["duration_s"] = round(time.monotonic() - t0, 2)
                case["finished_at"] = now_iso()
                case["gui_sha256_at_case"] = sha256_file(GUI_FILE)
            except Exception as exc:  # noqa: BLE001
                tb = traceback.format_exc()
                print(tb, flush=True)
                stop_info = harness.safe_stop(10.0)
                case = {
                    "id": cid,
                    "title": cid,
                    "status": "FAIL",
                    "summary": f"harness exception: {exc!r}",
                    "traceback": tb,
                    "stop_info_after_exception": stop_info,
                    "duration_s": round(time.monotonic() - t0, 2),
                    "finished_at": now_iso(),
                }
            harness.record(case)
            print(f"[{case['status']}] {case['id']} ({case.get('duration_s')}s): {case['summary']}", flush=True)
    finally:
        if harness is not None:
            try:
                harness.safe_stop(10.0)
            except Exception:
                pass
            try:
                results["meta"]["gui_sha256_end"] = sha256_file(GUI_FILE)
                results["meta"]["gui_mtime_end"] = mtime_iso(GUI_FILE)
                results["meta"]["gui_changed_during_run"] = results["meta"].get("gui_sha256_start") != results["meta"].get("gui_sha256_end")
                results["meta"]["root_gui_config_json_exists_after"] = (ROOT / "gui_config.json").exists()
                results["meta"]["root_gui_config_json_sha_after"] = sha256_file(ROOT / "gui_config.json")
                results["meta"]["ended_at"] = now_iso()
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
        print(f"{c['status']:7s} {c['id']:10s} {c.get('summary', '')[:160]}")
    fails = [c["id"] for c in cases if c.get("status") == "FAIL"]
    blocked = [c["id"] for c in cases if c.get("status") == "BLOCKED"]
    if fails:
        exit_code = 1
    elif blocked:
        exit_code = 2
    print(f"results: {RESULTS_PATH}")
    print(f"FAIL={fails} BLOCKED={blocked} exit={exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
