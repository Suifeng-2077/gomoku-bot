#!/usr/bin/env python3
"""P1 手动验收：延迟策略 / 对局记录 / 复盘窗口 / 导出 SGF / 窗口置顶 / 仅提示（绿色圆环）。

用法（独占 profiles/browser_single，勿与其它 GUI/脚本并发）::

    python tests/manual/p1_acceptance.py --fresh

场景 A（真实 GUI + 真实 Chrome，浏览器·单人人机对战 easy + black，连续 2 局）:
    延迟策略 normal 0.3–0.8 + 长考 0.3/+0.5s + seed 42，always_on_top=True，sound_on=False。
    核对：2 局完成、战绩面板、2 条记录 JSON、25 键配置落盘、窗口置顶生效、
    Notebook 三页与 P1 控件变量、复盘上一局（Toplevel / 第 n / n 手 / ◀ 上一步 / 关闭）、
    导出 SGF（filedialog 打桩到 logs/p1_qa_export.sgf）；截图 logs/p1_qa_gui_series_end.png。
场景 B（真实 GUI + Chrome，hint_only=True）:
    等待日志 `建议落子：` 与状态 `仅提示：建议 …`，Canvas 绿色圆环（tag hint_ring，outline #00a651），
    无自动落子（日志无 click、事件无 click、棋盘无子）；然后点停止；截图 logs/p1_qa_gui_hint_only.png。
场景 C（离线）: _save_error_screenshot 健壮性（临时 ROOT，不写真实 logs/error_gui_*）；P1 字段校验。
场景 D（离线）: tests/manual/p0_acceptance.py --help 可运行。

隔离：gui_mod.load_config/save_config → logs/p1_qa_gui_config.json；
gui_mod.DEFAULT_STATS_PATH → logs/p1_qa_stats_gui.jsonl；
gamerecords.RECORDS_DIR → logs/p1_qa_gui_records；真实 gui_config.json / games/ 不被写入。
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402

import gomoku_bot.gui as gui_mod  # noqa: E402
from gomoku_bot import gamerecords  # noqa: E402
from gomoku_bot.delay_policy import DelayPolicy, parse_schedule  # noqa: E402
from gomoku_bot.gui import GomokuGui, coord_name, format_stats_text  # noqa: E402
from gomoku_bot.gui_config import DEFAULT_CONFIG  # noqa: E402
from gomoku_bot.gui_config import load_config as _real_load_config  # noqa: E402
from gomoku_bot.gui_config import save_config as _real_save_config  # noqa: E402
from gomoku_bot.stats import StatsStore  # noqa: E402

LOGS = ROOT / "logs"
QA_CONFIG = LOGS / "p1_qa_gui_config.json"
QA_CONFIG_AFTER_A = LOGS / "p1_qa_gui_config_after_A.json"
QA_STATS = LOGS / "p1_qa_stats_gui.jsonl"
QA_RECORDS = LOGS / "p1_qa_gui_records"
QA_EXPORT = LOGS / "p1_qa_export.sgf"
RESULTS_PATH = LOGS / "p1_qa_gui_results.json"
REAL_ROOT_CONFIG = ROOT / "gui_config.json"
REAL_HISTORY = ROOT / "games" / "history.jsonl"
REAL_RECORDS_DIR = ROOT / "games" / "records"
REAL_PROFILE_DIR = ROOT / "profiles" / "browser_single"
SINGLE_MODE_LABEL = "浏览器·单人人机对战"
HINT_COLOR = "#00a651"
BOARD_MARGIN = 24.0
STEP = (420.0 - 2 * BOARD_MARGIN) / 14.0


# --------------------------------------------------------------------------- helpers
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return None


def dir_meta(path: Path) -> Dict[str, Any]:
    try:
        st = path.stat()
        return {"exists": True, "mtime": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
                "entries": sorted(p.name for p in path.iterdir())[:30] if path.is_dir() else None}
    except Exception:
        return {"exists": False, "mtime": None, "entries": None}


def file_meta(path: Path) -> Dict[str, Any]:
    try:
        st = path.stat()
        return {"exists": True, "sha256": sha256_file(path), "size": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")}
    except Exception:
        return {"exists": False, "sha256": None, "size": None, "mtime": None}


def read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def pump(root: tk.Misc, seconds: float = 0.05) -> None:
    end = time.monotonic() + seconds
    while True:
        try:
            root.update()
        except tk.TclError:
            return
        if time.monotonic() >= end:
            break
        time.sleep(0.01)


def btn_state(btn: Any) -> str:
    try:
        return "disabled" if btn.instate(["disabled"]) else "normal"
    except Exception:
        return "unknown"


def ui_state(g: GomokuGui) -> Dict[str, Any]:
    return {
        "running": bool(g.running),
        "status": g.v_status.get(),
        "btn_start": btn_state(g.btn_start),
        "btn_stop": btn_state(g.btn_stop),
        "stop_event": bool(g.stop_event.is_set()),
        "worker_alive": bool(g.worker is not None and g.worker.is_alive()),
        "games": g.v_games.get(),
        "hint_only": bool(g.v_hint_only.get()),
        "always_on_top": bool(g.v_always_on_top.get()),
    }


def log_text(g: GomokuGui) -> str:
    try:
        return g.log_text.get("1.0", "end")
    except Exception as exc:
        return f"<log read failed: {exc!r}>"


def all_widgets(widget: tk.Misc) -> List[tk.Misc]:
    out: List[tk.Misc] = []
    try:
        children = widget.winfo_children()
    except Exception:
        return out
    for ch in children:
        out.append(ch)
        out.extend(all_widgets(ch))
    return out


def widget_texts(widget: tk.Misc) -> List[Tuple[str, str]]:
    res: List[Tuple[str, str]] = []
    for w in all_widgets(widget):
        try:
            text = w.cget("text")
        except Exception:
            text = None
        if text:
            res.append((w.winfo_class(), str(text)))
    return res


def find_button(widget: tk.Misc, text: str) -> Optional[tk.Misc]:
    for w in all_widgets(widget):
        try:
            if w.winfo_class() in ("TButton", "Button") and str(w.cget("text")) == text:
                return w
        except Exception:
            continue
    return None


def canvas_info(canvas: tk.Canvas) -> Dict[str, Any]:
    out: Dict[str, Any] = {"items": 0, "stones": 0, "black": 0, "white": 0, "markers": 0, "hint_rings": [], "move_numbers": 0, "lines": 0}
    for item in canvas.find_all():
        out["items"] += 1
        kind = canvas.type(item)
        if kind == "line":
            out["lines"] += 1
        elif kind == "text":
            try:
                if "move_number" in canvas.gettags(item):
                    out["move_numbers"] += 1
            except Exception:
                pass
        elif kind == "oval":
            fill = canvas.itemcget(item, "fill")
            outline = canvas.itemcget(item, "outline")
            coords = [round(float(v), 2) for v in canvas.coords(item)]
            cx = round((coords[0] + coords[2]) / 2.0, 2)
            cy = round((coords[1] + coords[3]) / 2.0, 2)
            if fill == "#111111":
                out["stones"] += 1
                out["black"] += 1
            elif fill == "#f5f5f5":
                out["stones"] += 1
                out["white"] += 1
            elif fill == "#e53935":
                out["markers"] += 1
            if outline.upper() == HINT_COLOR.upper():
                out["hint_rings"].append({"coords": coords, "center": [cx, cy], "outline": outline, "width": canvas.itemcget(item, "width"), "tags": list(canvas.gettags(item))})
    return out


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


def window_rect(win: tk.Misc) -> Tuple[int, int, int, int]:
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(win.wm_frame(), 16)
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    except Exception:
        pass
    return win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()


def take_screenshot(win: tk.Misc, name: str) -> Dict[str, Any]:
    """Grab the outer rectangle of a Tk root/Toplevel (restores its previous topmost flag)."""
    try:
        from PIL import ImageGrab  # type: ignore

        state_before = ""
        try:
            state_before = str(win.state())
        except Exception:
            pass
        # transient Toplevels are hidden while their master is iconic: restore master first
        try:
            master = win.master if isinstance(win, tk.Toplevel) else None
            if master is not None and str(master.state()) in ("iconic", "withdrawn"):
                master.deiconify()
                master.update()
                pump(master, 0.25)
        except Exception:
            pass
        try:
            if str(win.state()) in ("iconic", "withdrawn"):
                win.deiconify()
                win.update()
                pump(win, 0.3)
        except Exception:
            pass
        prev_top = None
        try:
            prev_top = win.attributes("-topmost")
            win.lift()
            win.attributes("-topmost", True)
        except Exception:
            pass
        pump(win, 0.55)
        win.update_idletasks()
        x, y, w, h = window_rect(win)
        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        path = LOGS / f"p1_qa_gui_{name}.png"
        img.save(path)
        try:
            win.attributes("-topmost", prev_top if prev_top is not None else False)
        except Exception:
            pass
        state_after = ""
        try:
            state_after = str(win.state())
        except Exception:
            pass
        return {"path": str(path), "bbox": [x, y, w, h], "pixels": list(img.size), "state_before": state_before, "state_at_capture": state_after}
    except Exception as exc:
        return {"error": repr(exc)}


def parse_game_lines(log: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in log.splitlines():
        s = line.strip()
        if s.startswith("GAME "):
            try:
                rec = json.loads(s[len("GAME "):])
                if isinstance(rec, dict):
                    out.append(rec)
            except Exception:
                pass
    return out


def parse_result_line(log: str) -> Optional[Dict[str, Any]]:
    for line in log.splitlines():
        s = line.strip()
        if s.startswith("RESULT "):
            payload = s[len("RESULT "):].strip()
            try:
                return ast.literal_eval(payload)
            except Exception:
                try:
                    return json.loads(payload)
                except Exception:
                    return {"_unparsed": payload[:300]}
    return None


def topmost_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    try:
        return bool(int(value))
    except Exception:
        return str(value).strip().lower() in ("1", "true", "yes", "on")


def summarize_events(path: Path) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    clicks: List[Dict[str, Any]] = []
    hints: List[Dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return {"path": str(path), "error": repr(exc)}
    for line in raw.splitlines():
        try:
            rec = json.loads(line)
        except Exception:
            continue
        k = str(rec.get("event", "?"))
        counts[k] = counts.get(k, 0) + 1
        if k == "click":
            clicks.append(rec)
        elif k == "hint":
            hints.append(rec)
    return {"path": str(path), "counts": counts, "clicks": clicks, "hints": hints}


# --------------------------------------------------------------------------- acceptance
class P1Acceptance:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.checks: Dict[str, bool] = {}
        self.observations: List[str] = []
        self.evidence: Dict[str, Any] = {}
        self.originals: Dict[str, Any] = {}
        self.dialogs: List[Tuple[str, str]] = []
        self.root: Optional[tk.Tk] = None
        self.g: Optional[GomokuGui] = None
        self.scale = 1.0
        self.record_count_after_a = 0

    # ---------------------------------------------------------------- setup
    def setup(self) -> None:
        LOGS.mkdir(exist_ok=True)
        for p in (QA_CONFIG, QA_CONFIG_AFTER_A, QA_STATS, QA_EXPORT, RESULTS_PATH, LOGS / "p1_qa_gui_series_end.png", LOGS / "p1_qa_gui_review.png", LOGS / "p1_qa_gui_hint_only.png"):
            try:
                if p.exists():
                    p.unlink()
            except Exception:
                pass
        try:
            if QA_RECORDS.exists():
                shutil.rmtree(QA_RECORDS)
        except Exception:
            pass
        dpi = enable_dpi_awareness()
        if dpi and not dpi.startswith("failed") and sys.platform == "win32":
            try:
                import ctypes

                self.scale = max(1.0, float(ctypes.windll.user32.GetDpiForSystem()) / 96.0)
            except Exception:
                self.scale = 1.0
        self.evidence["dpi_awareness"] = dpi
        self.evidence["dpi_scale"] = self.scale

        self.originals = {
            "load_config": gui_mod.load_config,
            "save_config": gui_mod.save_config,
            "DEFAULT_STATS_PATH": gui_mod.DEFAULT_STATS_PATH,
            "ROOT": gui_mod.ROOT,
            "RECORDS_DIR": gamerecords.RECORDS_DIR,
            "asksaveasfilename": gui_mod.filedialog.asksaveasfilename,
            "msg": {n: getattr(gui_mod.messagebox, n) for n in ("showinfo", "showwarning", "showerror", "askyesno")},
        }
        gui_mod.load_config = lambda path=None: _real_load_config(QA_CONFIG if path is None else path)  # type: ignore[assignment]
        gui_mod.save_config = lambda cfg, path=None: _real_save_config(cfg, QA_CONFIG if path is None else path)  # type: ignore[assignment]
        gui_mod.DEFAULT_STATS_PATH = QA_STATS  # type: ignore[assignment]
        gamerecords.RECORDS_DIR = QA_RECORDS  # type: ignore[assignment]

        def rec_info(title: str, message: str, **kw: Any) -> str:
            self.dialogs.append(("showinfo", str(title)))
            return "ok"

        def rec_warn(title: str, message: str, **kw: Any) -> str:
            self.dialogs.append(("showwarning", str(title)))
            return "ok"

        def rec_err(title: str, message: str, **kw: Any) -> str:
            self.dialogs.append(("showerror", str(title)))
            return "ok"

        def rec_yes(title: str, message: str, **kw: Any) -> bool:
            self.dialogs.append(("askyesno", str(title)))
            return True

        gui_mod.messagebox.showinfo = rec_info  # type: ignore[assignment]
        gui_mod.messagebox.showwarning = rec_warn  # type: ignore[assignment]
        gui_mod.messagebox.showerror = rec_err  # type: ignore[assignment]
        gui_mod.messagebox.askyesno = rec_yes  # type: ignore[assignment]

        self.root = tk.Tk()
        win_w, win_h = int(round(1080 * self.scale)), int(round(760 * self.scale))
        self.root.geometry(f"{win_w}x{win_h}+24+24")
        self.g = GomokuGui(self.root)
        try:
            self.root.geometry(f"{win_w}x{win_h}+24+24")
            self.root.lift()
        except Exception:
            pass
        pump(self.root, 0.35)

    def restore(self) -> None:
        try:
            if self.g is not None:
                self.g.stop_event.set()
        except Exception:
            pass
        try:
            if self.root is not None:
                self.root.destroy()
        except Exception:
            pass
        try:
            gui_mod.load_config = self.originals.get("load_config", gui_mod.load_config)  # type: ignore[assignment]
            gui_mod.save_config = self.originals.get("save_config", gui_mod.save_config)  # type: ignore[assignment]
            gui_mod.DEFAULT_STATS_PATH = self.originals.get("DEFAULT_STATS_PATH", gui_mod.DEFAULT_STATS_PATH)  # type: ignore[assignment]
            gui_mod.ROOT = self.originals.get("ROOT", gui_mod.ROOT)  # type: ignore[assignment]
            gamerecords.RECORDS_DIR = self.originals.get("RECORDS_DIR", gamerecords.RECORDS_DIR)  # type: ignore[assignment]
            gui_mod.filedialog.asksaveasfilename = self.originals.get("asksaveasfilename", gui_mod.filedialog.asksaveasfilename)  # type: ignore[assignment]
            for n, fn in (self.originals.get("msg") or {}).items():
                setattr(gui_mod.messagebox, n, fn)
        except Exception:
            pass

    def _set(self, g: GomokuGui, **kw: Any) -> None:
        mapping = {
            "mode": g.v_mode, "name": g.v_name, "opponent": g.v_opponent, "time": g.v_time, "threads": g.v_threads,
            "strength": g.v_strength, "delay_min": g.v_delay_min, "delay_max": g.v_delay_max, "seed": g.v_seed,
            "max_moves": g.v_max_moves, "cf_wait": g.v_cf_wait, "invite": g.v_invite, "difficulty": g.v_difficulty,
            "side": g.v_side, "games": g.v_games, "profile": g.v_profile, "delay_dist": g.v_delay_dist,
            "long_think_prob": g.v_long_think_prob, "long_think_extra": g.v_long_think_extra, "delay_schedule": g.v_delay_schedule,
        }
        bools = {"auto_rematch": g.v_auto_rematch, "stop_on_loss": g.v_stop_on_loss, "hint_only": g.v_hint_only,
                 "always_on_top": g.v_always_on_top, "sound_on": g.v_sound_on}
        for k, v in kw.items():
            if k in bools:
                bools[k].set(bool(v))
            elif k in mapping:
                mapping[k].set(str(v))
            else:
                raise KeyError(k)

    # ------------------------------------------------------------ scenario A
    def scenario_a(self) -> None:
        g, root = self.g, self.root
        assert g is not None and root is not None
        ev = self.evidence
        ev["config_default_keys"] = {"count": len(DEFAULT_CONFIG), "keys": list(DEFAULT_CONFIG.keys())}
        self.checks["default_config_has_25_keys"] = len(DEFAULT_CONFIG) == 25 and all(k in DEFAULT_CONFIG for k in ("hint_only", "delay_dist", "long_think_prob", "long_think_extra", "delay_schedule", "always_on_top", "sound_on"))

        # widgets / variables
        notebook_ok = False
        tab_texts: List[str] = []
        try:
            notebook_ok = isinstance(g.notebook, ttk.Notebook)
            for tab_id in g.notebook.tabs():
                tab_texts.append(str(g.notebook.tab(tab_id, "text")))
        except Exception:
            notebook_ok = False
        texts = widget_texts(root)
        btn_texts = [t for cls, t in texts if cls in ("TButton", "Button")]
        vars_present = all(hasattr(g, n) for n in ("v_hint_only", "v_delay_dist", "v_long_think_prob", "v_long_think_extra", "v_delay_schedule", "v_always_on_top", "v_sound_on"))
        ev["widgets"] = {"notebook": notebook_ok, "tabs": tab_texts, "buttons": btn_texts, "p1_vars_present": vars_present,
                         "delay_dist_values": [str(v) for v in g.delay_dist_box.cget("values")]}
        self.checks["notebook_exists_with_three_tabs"] = notebook_ok and tab_texts == ["基本", "连续对局", "延迟与提示"]
        self.checks["p1_variables_exist"] = vars_present
        self.checks["delay_dist_values_include_four_distributions"] = all(d in ev["widgets"]["delay_dist_values"] for d in ("uniform", "fixed", "normal", "lognormal"))
        self.checks["review_and_export_buttons_exist"] = "复盘上一局" in btn_texts and "导出 SGF" in btn_texts and hasattr(g, "btn_review") and hasattr(g, "btn_export_sgf")

        # ---- configure scenario A
        self._set(
            g, mode=SINGLE_MODE_LABEL, name="QA_P1Bot", opponent="QA_Dummy", time="400", threads="2", strength="100",
            delay_min="0.3", delay_max="0.8", seed="42", max_moves="80", cf_wait="45", invite="", difficulty="easy",
            side="black", games="2", auto_rematch=True, stop_on_loss=False, profile="browser_single",
            hint_only=False, delay_dist="normal", long_think_prob="0.3", long_think_extra="0.5", delay_schedule="",
            always_on_top=True, sound_on=False,
        )
        pump(root, 0.15)
        topmost_before_start = root.attributes("-topmost")
        ev["topmost_before_start"] = topmost_before_start
        self.checks["always_on_top_var_true_and_tk_topmost_true"] = bool(g.v_always_on_top.get()) is True and topmost_truthy(topmost_before_start)

        g._clear_log()
        before_records = set(QA_RECORDS.glob("*.json")) if QA_RECORDS.exists() else set()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions: List[Dict[str, Any]] = []
        last_status = {"v": None}
        root_state = {"v": ""}
        try:
            root_state["v"] = str(root.state())
        except Exception:
            pass
        window_states: List[Dict[str, Any]] = [{"t": 0.0, "state": root_state["v"]}]
        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last_status["v"] = immediate["status"]
        finished = False
        deadline = t0 + float(self.args.timeout)
        while True:
            root.update()
            st = g.v_status.get()
            if st != last_status["v"]:
                last_status["v"] = st
                transitions.append({"t": round(time.monotonic() - t0, 2), "status": st})
            try:
                rs_now = str(root.state())
            except Exception:
                rs_now = ""
            if rs_now != root_state["v"]:
                root_state["v"] = rs_now
                window_states.append({"t": round(time.monotonic() - t0, 2), "state": rs_now})
            if not g.running:
                finished = True
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        timed_out = not finished
        if timed_out:
            try:
                g.btn_stop.invoke()
            except Exception:
                pass
            t_stop = time.monotonic()
            while g.running and time.monotonic() - t_stop < 20.0:
                root.update()
                time.sleep(0.05)
        pump(root, 0.8)
        total = time.monotonic() - t0
        final = ui_state(g)
        status = g.v_status.get()
        panel = g.v_stats_text.get()
        log = log_text(g)
        topmost_after = root.attributes("-topmost")
        shot = take_screenshot(root, "series_end")
        games = parse_game_lines(log)
        result_line = parse_result_line(log)
        saved_cfg = read_json(QA_CONFIG)
        try:
            shutil.copyfile(QA_CONFIG, QA_CONFIG_AFTER_A)
        except Exception:
            pass
        summary = StatsStore(QA_STATS).summary()
        expected_panel = format_stats_text(summary)
        records = sorted(QA_RECORDS.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name)) if QA_RECORDS.exists() else []
        record_docs: List[Dict[str, Any]] = []
        for p in records:
            try:
                doc = gamerecords.load_game(p)
                record_docs.append({"path": str(p), "name": p.name, "schema": doc.get("schema"), "record": doc.get("record"), "moves": doc.get("moves"), "final_state": doc.get("final_state")})
            except Exception as exc:
                record_docs.append({"path": str(p), "name": p.name, "error": repr(exc)})
        new_events = sorted(set(LOGS.glob("events_gui_*.jsonl")) - before_events, key=lambda p: p.stat().st_mtime)
        event_summaries = [summarize_events(p) for p in new_events]
        event_copies: List[str] = []
        for i, p in enumerate(new_events, 1):
            dst = LOGS / f"p1_qa_gui_events_A_g{i}.jsonl"
            try:
                shutil.copyfile(p, dst)
                event_copies.append(str(dst))
            except Exception:
                pass

        recs_sorted = sorted([d for d in record_docs if "record" in d], key=lambda d: int(d["record"].get("index") or 0))
        a_records_ok = (
            len(records) == 2 and len(recs_sorted) == 2
            and [int(d["record"].get("index")) for d in recs_sorted] == [1, 2]
            and all(d.get("schema") == "gomoku-bot/game-record@1" for d in recs_sorted)
            and all(d["record"].get("mode") == "browser-single" for d in recs_sorted)
            and all(isinstance(d.get("moves"), list) and len(d["moves"]) == int(d["record"].get("moves") or -1) and len(d["moves"]) > 0 for d in recs_sorted)
            and all(d["record"].get("status") == "ended" and d["record"].get("difficulty") == "easy" and d["record"].get("my_color") == "black" for d in recs_sorted)
        )
        self.checks.update({
            "A_start_sets_running_and_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "A_series_finished_before_timeout": finished and not timed_out,
            "A_two_GAME_records": len(games) == 2 and [r.get("index") for r in games] == [1, 2],
            "A_game_records_ended_win_easy_black": all(r.get("status") == "ended" and r.get("result") == "win" and r.get("error") is None and r.get("difficulty") == "easy" and r.get("my_color") == "black" and r.get("mode") == "browser-single" for r in games),
            "A_log_has_both_game_banners": "—— 第 1/2 局开始 ——" in log and "—— 第 2/2 局开始 ——" in log,
            "A_log_has_p1_banner": "延迟与提示：仅提示=关；分布=normal；长考概率=0.3；长考加时=0.5s；延迟序列=（无）；窗口置顶=开；提示音=关" in log,
            "A_log_has_delay_policy_enabled": "延迟策略已启用：DelayPolicy(mode='normal'" in log,
            "A_log_has_RESULT": isinstance(result_line, dict) and result_line.get("status") == "ended",
            "A_status_transitions_show_1_of_2_and_2_of_2": any("第 1/2 局" in t["status"] for t in transitions) and any("第 2/2 局" in t["status"] for t in transitions),
            "A_final_status_ended_2_of_2": status.startswith("已结束：") and "第 2/2 局" in status and "胜者=" in status and "负者=" in status,
            "A_stats_panel_updated_to_2_games": "共 2 局" in panel and summary.get("total") == 2 and summary.get("wins") == 2 and summary.get("losses") == 0,
            "A_stats_panel_matches_format_stats_text": panel == expected_panel,
            "A_stats_summary_black_2_wins": summary.get("black", {}).get("games") == 2 and summary.get("black", {}).get("wins") == 2,
            "A_stats_recent_WW": summary.get("recent") == ["W", "W"] and summary.get("streak") == 2 and summary.get("best_streak") == 2,
            "A_two_record_files_saved": len(records) == 2,
            "A_records_loadable_with_matching_moves": a_records_ok,
            "A_log_has_two_record_saved_lines": log.count("对局记录已保存：") >= 2,
            "A_two_event_files_with_game_end": len(event_summaries) >= 2 and all(e["counts"].get("game_end", 0) >= 1 and e["counts"].get("click", 0) >= 1 for e in event_summaries[:2]),
            "A_config_saved_25_keys": isinstance(saved_cfg, dict) and len(saved_cfg) == 25 and set(saved_cfg.keys()) == set(DEFAULT_CONFIG.keys()),
            "A_config_values_correct": isinstance(saved_cfg, dict) and saved_cfg.get("mode") == SINGLE_MODE_LABEL and saved_cfg.get("name") == "QA_P1Bot" and saved_cfg.get("single_difficulty") == "easy" and saved_cfg.get("single_side") == "black" and saved_cfg.get("games") == 2 and saved_cfg.get("auto_rematch") is True and saved_cfg.get("stop_on_loss") is False and saved_cfg.get("profile") == "browser_single" and saved_cfg.get("hint_only") is False and saved_cfg.get("delay_dist") == "normal" and abs(saved_cfg.get("long_think_prob", -1) - 0.3) < 1e-9 and abs(saved_cfg.get("long_think_extra", -1) - 0.5) < 1e-9 and saved_cfg.get("delay_schedule") == "" and saved_cfg.get("always_on_top") is True and saved_cfg.get("sound_on") is False and saved_cfg.get("time_ms") == 400 and saved_cfg.get("max_moves") == 80 and abs(saved_cfg.get("delay_min", -1) - 0.3) < 1e-9 and abs(saved_cfg.get("delay_max", -1) - 0.8) < 1e-9 and saved_cfg.get("delay_seed") == 42 and abs(saved_cfg.get("cf_wait", -1) - 45.0) < 1e-9,
            "A_always_on_top_var_and_tk_topmost_after_series": bool(g.v_always_on_top.get()) is True and topmost_truthy(topmost_after),
            "A_buttons_restored_after_series": final["running"] is False and final["btn_start"] == "normal" and final["btn_stop"] == "disabled" and final["worker_alive"] is False,
        })
        ev["scenario_a"] = {
            "config_vars": {"mode": SINGLE_MODE_LABEL, "difficulty": "easy", "side": "black", "games": 2, "auto_rematch": True, "time_ms": 400, "delay_min": 0.3, "delay_max": 0.8, "delay_dist": "normal", "long_think_prob": 0.3, "long_think_extra": 0.5, "delay_seed": 42, "sound_on": False, "always_on_top": True, "max_moves": 80},
            "immediate_after_start": immediate, "finished": finished, "timed_out": timed_out, "total_s": round(total, 2),
            "final_state": final, "final_status": status, "topmost_before_start": topmost_before_start, "topmost_after_series": topmost_after,
            "stats_panel": panel, "stats_summary": summary, "game_records_from_log": games, "result_line": result_line,
            "saved_config": saved_cfg, "saved_config_path": str(QA_CONFIG), "saved_config_copy": str(QA_CONFIG_AFTER_A),
            "records_dir": str(QA_RECORDS), "records": [{k: v for k, v in d.items() if k not in ("moves", "final_state")} | {"moves_len": len(d.get("moves") or []), "first_move": (d.get("moves") or [None])[0], "last_move": (d.get("moves") or [None])[-1], "final_state_keys": sorted((d.get("final_state") or {}).keys())} for d in record_docs],
            "event_files": [{"path": e["path"], "counts": e["counts"]} for e in event_summaries], "event_files_copied": event_copies,
            "status_transitions": transitions, "log_line_count": len([ln for ln in log.splitlines() if ln.strip()]),
            "window_states_during_series": window_states,
            "log_tail": [ln for ln in log.splitlines() if ln.strip()][-22:], "screenshot_series_end": shot,
        }
        self.record_count_after_a = len(records)

        # ---- review window (last record = game 2)
        last = recs_sorted[-1]
        n = len(last["moves"])
        self.dialogs.clear()
        g.btn_review.invoke()
        pump(root, 0.5)
        win = getattr(g, "_review_win", None)
        win_exists = False
        try:
            win_exists = win is not None and bool(win.winfo_exists())
        except Exception:
            win_exists = False
        title = ""
        win_class = ""
        try:
            title = win.title() if win_exists else ""
            win_class = win.winfo_class() if win_exists else ""
        except Exception:
            pass
        label0 = ""
        try:
            label0 = g._review_label_var.get()
        except Exception:
            pass
        review_shot = take_screenshot(win, "review") if win_exists else {"error": "no review window"}
        prev0 = btn_state(g._review_btn_prev) if win_exists else "unknown"
        next0 = btn_state(g._review_btn_next) if win_exists else "unknown"
        steps: List[Dict[str, Any]] = []
        close_btn = None
        if win_exists:
            for action, btn, expect in (("prev", g._review_btn_prev, n - 1), ("prev", g._review_btn_prev, n - 2), ("next", g._review_btn_next, n - 1)):
                btn.invoke()
                pump(root, 0.2)
                info = canvas_info(g._review_canvas)
                steps.append({"action": action, "label": g._review_label_var.get(), "pos": int(getattr(g, "_review_pos", -1)), "expect": expect, "stones": info["stones"], "markers": info["markers"], "move_numbers": info["move_numbers"], "prev_state": btn_state(g._review_btn_prev), "next_state": btn_state(g._review_btn_next)})
            close_btn = find_button(win, "关闭")
            if close_btn is not None:
                close_btn.invoke()
            pump(root, 0.4)
        win_after_close_exists = False
        try:
            win_after_close_exists = win is not None and bool(win.winfo_exists())
        except Exception:
            win_after_close_exists = False
        review_checks = {
            "review_window_opens_as_toplevel": win_exists and win_class == "Toplevel",
            "review_title_mentions_replay": "复盘上一局" in title,
            "review_initial_label_n_of_n": label0 == f"第 {n} / {n} 手",
            "review_initial_buttons_prev_enabled_next_disabled": prev0 == "normal" and next0 == "disabled",
            "review_prev_decrements_label": len(steps) == 3 and steps[0]["label"] == f"第 {n-1} / {n} 手" and steps[1]["label"] == f"第 {n-2} / {n} 手",
            "review_prev_redraws_fewer_stones": len(steps) == 3 and steps[0]["stones"] == n - 1 and steps[1]["stones"] == n - 2 and steps[0]["move_numbers"] == n - 1,
            "review_next_increments_label": len(steps) == 3 and steps[2]["label"] == f"第 {n-1} / {n} 手" and steps[2]["stones"] == n - 1,
            "review_buttons_states_follow_position": len(steps) == 3 and steps[0]["next_state"] == "normal" and steps[1]["prev_state"] == "normal" and steps[1]["next_state"] == "normal" and steps[2]["prev_state"] == "normal",
            "review_close_button_destroys_window": close_btn is not None and not win_after_close_exists and getattr(g, "_review_win", None) is None,
        }
        self.checks.update(review_checks)
        ev["review"] = {"record_path": last["path"], "n_moves": n, "title": title, "win_class": win_class, "label_initial": label0, "prev_state_initial": prev0, "next_state_initial": next0, "steps": steps, "close_button_found": close_btn is not None, "window_exists_after_close": win_after_close_exists, "dialogs": list(self.dialogs), "screenshot": review_shot}

        # ---- export SGF (file dialog stubbed to logs/p1_qa_export.sgf)
        self.dialogs.clear()
        gui_mod.filedialog.asksaveasfilename = lambda *a, **k: str(QA_EXPORT)  # type: ignore[assignment]
        g.btn_export_sgf.invoke()
        pump(root, 0.4)
        export_text = ""
        try:
            if QA_EXPORT.exists():
                export_text = QA_EXPORT.read_text(encoding="utf-8")
        except Exception:
            pass
        expected_sgf = ""
        try:
            expected_sgf = gamerecords.to_sgf(gamerecords.load_game(last["path"]))
        except Exception:
            pass
        log_after_export = log_text(g)
        import re as _re
        b_cnt = len(_re.findall(r";B\[", export_text))
        w_cnt = len(_re.findall(r";W\[", export_text))
        move_stones = [int(m[2]) for m in last["moves"]]
        export_checks = {
            "export_sgf_file_created": QA_EXPORT.exists() and QA_EXPORT.stat().st_size > 0,
            "export_sgf_contains_header_tags": all(tag in export_text for tag in ("FF[4]", "GM[4]", "SZ[15]", "CA[UTF-8]", "RU[Freestyle]", "AP[gomoku-bot:0.3.0]")),
            "export_sgf_contains_both_colors_and_result": ";B[" in export_text and ";W[" in export_text and "RE[" in export_text,
            "export_sgf_stone_counts_match_last_record": b_cnt == move_stones.count(1) and w_cnt == move_stones.count(2) and b_cnt + w_cnt == n,
            "export_sgf_equals_gamerecords_to_sgf": bool(expected_sgf) and export_text == expected_sgf,
            "export_sgf_logged_and_showinfo": "已导出 SGF：" in log_after_export and ("showinfo", "导出 SGF") in self.dialogs,
        }
        self.checks.update(export_checks)
        ev["export_sgf"] = {"path": str(QA_EXPORT), "size": QA_EXPORT.stat().st_size if QA_EXPORT.exists() else None, "text": export_text, "B_count": b_cnt, "W_count": w_cnt, "expected_from_to_sgf": expected_sgf, "dialogs": list(self.dialogs), "log_tail": [ln for ln in log_after_export.splitlines() if ln.strip()][-5:]}
        ev["last_record_path_attr"] = str(getattr(g, "_last_record_path", ""))
        self.checks["latest_record_path_points_to_game2_record"] = str(getattr(g, "_last_record_path", "")) == last["path"]

    # ------------------------------------------------------------ scenario B
    def scenario_b(self) -> None:
        g, root = self.g, self.root
        assert g is not None and root is not None
        ev = self.evidence
        self._set(
            g, mode=SINGLE_MODE_LABEL, name="QA_P1Hint", opponent="QA_Dummy", time="500", threads="2", strength="100",
            delay_min="0.2", delay_max="0.4", seed="42", max_moves="80", cf_wait="45", invite="", difficulty="easy",
            side="black", games="1", auto_rematch=True, stop_on_loss=False, profile="browser_single",
            hint_only=True, delay_dist="uniform", long_think_prob="0.0", long_think_extra="0.0", delay_schedule="",
            always_on_top=False, sound_on=False,
        )
        pump(root, 0.15)
        g._clear_log()
        g._draw_board(None)
        g._hint = None
        g._last_board_key = None
        pump(root, 0.1)
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        records_before = set(QA_RECORDS.glob("*.json")) if QA_RECORDS.exists() else set()
        topmost_b = root.attributes("-topmost")

        transitions: List[Dict[str, Any]] = []
        last_status = {"v": None}
        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = ui_state(g)
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last_status["v"] = immediate["status"]
        hint_seen = False
        shot: Dict[str, Any] = {}
        hint_info: Dict[str, Any] = {}
        deadline = t0 + float(self.args.hint_timeout)
        while True:
            root.update()
            st = g.v_status.get()
            if st != last_status["v"]:
                last_status["v"] = st
                transitions.append({"t": round(time.monotonic() - t0, 2), "status": st})
            info = canvas_info(g.canvas)
            log_now = log_text(g)
            if ("仅提示：建议" in st) and info["hint_rings"] and ("建议落子：" in log_now):
                hint_seen = True
                hint_info = {"t": round(time.monotonic() - t0, 2), "status": st, "canvas": info, "log_has_hint": "建议落子：" in log_now}
                shot = take_screenshot(root, "hint_only")
                break
            if not g.running:
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)

        # keep waiting ~3 s to prove no automatic move happens
        pump(root, 3.0)
        still_running_after_wait = bool(g.running)
        status_during_hint = g.v_status.get()
        log_during_hint = log_text(g)
        canvas_during_hint = canvas_info(g.canvas)
        new_events = sorted(set(LOGS.glob("events_gui_*.jsonl")) - before_events, key=lambda p: p.stat().st_mtime)
        ev_summary = summarize_events(new_events[-1]) if new_events else {"counts": {}}
        ev_copy = None
        if new_events:
            try:
                dst = LOGS / "p1_qa_gui_events_B_hint.jsonl"
                shutil.copyfile(new_events[-1], dst)
                ev_copy = str(dst)
            except Exception:
                pass
        import re as _re
        m = _re.search(r"仅提示：建议 ([A-O])(\d+)", status_during_hint)
        coord = f"{m.group(1)}{m.group(2)}" if m else ""
        ring_expected_center = None
        if m:
            col = ord(m.group(1)) - ord("A")
            row = int(m.group(2)) - 1
            ring_expected_center = [round(BOARD_MARGIN + col * STEP, 2), round(BOARD_MARGIN + row * STEP, 2)]
        rings = canvas_during_hint["hint_rings"]
        ring_center_ok = bool(rings and ring_expected_center and abs(rings[0]["center"][0] - ring_expected_center[0]) <= 0.8 and abs(rings[0]["center"][1] - ring_expected_center[1]) <= 0.8)
        ring_tagged = bool(rings and "hint_ring" in rings[0]["tags"])
        ring_width_ok = bool(rings and str(rings[0]["width"]) in ("3", "3.0"))
        click_log_lines = [ln for ln in log_during_hint.splitlines() if "INFO click {" in ln or _re.match(r"^\d\d:\d\d:\d\d INFO click \{", ln.strip()) or ln.strip().startswith("落子：")]
        auto_click_log_absent = len(click_log_lines) == 0
        hint_checks = {
            "B_hint_seen_with_status_log_and_ring": hint_seen,
            "B_hint_only_var_true": bool(g.v_hint_only.get()) is True and bool(g.v_always_on_top.get()) is False and not topmost_truthy(topmost_b),
            "B_log_has_hint_mode_banner": "仅提示模式：机器人只标出建议落点，不会自动点击" in log_during_hint,
            "B_log_has_suggestion_line": "建议落子：" in log_during_hint,
            "B_status_shows_hint_suggestion": "仅提示：建议" in status_during_hint and "请在 Chrome 窗口落子" in status_during_hint,
            "B_canvas_has_single_green_hint_ring": len(rings) == 1,
            "B_hint_ring_outline_00a651_width3_tag_hint_ring": bool(rings and rings[0]["outline"].upper() == HINT_COLOR.upper() and ring_width_ok and ring_tagged),
            "B_hint_ring_center_matches_suggested_coord": ring_center_ok,
            "B_no_automatic_stones_on_canvas": canvas_during_hint["stones"] == 0,
            "B_no_click_in_log": auto_click_log_absent,
            "B_events_have_hint_but_no_click": ev_summary["counts"].get("hint", 0) >= 1 and ev_summary["counts"].get("click", 0) == 0 and ev_summary["counts"].get("move_confirmed", 0) == 0,
            "B_still_running_after_3s_wait": still_running_after_wait,
        }
        self.checks.update(hint_checks)
        ev["scenario_b_hint"] = {"config": {"mode": SINGLE_MODE_LABEL, "difficulty": "easy", "side": "black", "hint_only": True, "time_ms": 500}, "immediate_after_start": immediate, "hint_seen": hint_seen, "hint_info": hint_info, "status_during_hint": status_during_hint, "suggested_coord": coord, "ring_expected_center": ring_expected_center, "canvas_during_hint": canvas_during_hint, "click_log_lines": click_log_lines[:5], "still_running_after_3s_wait": still_running_after_wait, "events": ev_summary, "events_copy": ev_copy, "status_transitions": transitions, "screenshot": shot, "log_tail": [ln for ln in log_during_hint.splitlines() if ln.strip()][-18:]}

        # ---- stop
        t_req = time.monotonic()
        g.btn_stop.invoke()
        status_sync = g.v_status.get()
        root.update()
        right_after = ui_state(g)
        stopped = False
        deadline = t_req + float(self.args.stop_limit)
        while time.monotonic() < deadline:
            root.update()
            if not g.running:
                stopped = True
                break
            time.sleep(0.05)
        latency = time.monotonic() - t_req
        pump(root, 0.7)
        final = ui_state(g)
        final_status = g.v_status.get()
        log_final = log_text(g)
        canvas_final = canvas_info(g.canvas)
        records_after = sorted(QA_RECORDS.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name)) if QA_RECORDS.exists() else []
        new_records_b = [p for p in records_after if p not in records_before]
        stats_after_b = StatsStore(QA_STATS).summary()
        saved_cfg_b = read_json(QA_CONFIG)
        hint_stop_checks = {
            "B_stop_sets_stop_event": right_after["stop_event"] is True,
            "B_stop_sets_status_stopping_synchronously": status_sync == "正在停止…",
            "B_running_false_within_limit": stopped and latency < float(self.args.stop_limit),
            "B_final_status_ended_stopped": final_status.startswith("已结束：") and "状态=stopped" in final_status,
            "B_log_contains_stop_request": "已请求停止，等待当前操作结束…" in log_final,
            "B_buttons_restored_and_worker_exited": final["running"] is False and final["btn_start"] == "normal" and final["btn_stop"] == "disabled" and final["worker_alive"] is False,
            "B_still_no_click_after_stop": ev_summary["counts"].get("click", 0) == 0 and canvas_final["stones"] == 0,
            "B_config_saved_hint_only_true_25_keys": isinstance(saved_cfg_b, dict) and len(saved_cfg_b) == 25 and saved_cfg_b.get("hint_only") is True and saved_cfg_b.get("delay_dist") == "uniform" and saved_cfg_b.get("always_on_top") is False and saved_cfg_b.get("sound_on") is False,
        }
        self.checks.update(hint_stop_checks)
        ev["scenario_b_stop"] = {"status_immediately_after_invoke": status_sync, "right_after": right_after, "stopped": stopped, "latency_s": round(latency, 3), "final": final, "final_status": final_status, "canvas_after_stop": canvas_final, "new_records_after_hint_stop": [p.name for p in new_records_b], "records_total_after_b": len(records_after), "stats_summary_after_b": stats_after_b, "saved_config_after_b": saved_cfg_b, "log_tail": [ln for ln in log_final.splitlines() if ln.strip()][-10:]}
        if new_records_b:
            self.observations.append(f"仅提示（hint_only）会话被停止后仍被写入 1 条对局记录 {[p.name for p in new_records_b]} 并计入战绩（stats total={stats_after_b.get('total')}, unknown={stats_after_b.get('unknown')}, wins={stats_after_b.get('wins')}, recent={stats_after_b.get('recent')}）。若希望仅提示练习不计入战绩/复盘，可在 worker 中对 hint_only 跳过 record_game/save_game。")

    # ------------------------------------------------------------ scenario C/D
    def scenario_cd(self) -> None:
        g = self.g
        assert g is not None
        ev = self.evidence
        # ---- C: error screenshot helper with temporary ROOT (never writes real logs/error_gui_*)
        orig_root = gui_mod.ROOT
        c_ev: Dict[str, Any] = {}
        try:
            with tempfile.TemporaryDirectory(prefix="p1qa_errshot_") as tmp:
                troot = Path(tmp)
                gui_mod.ROOT = troot  # type: ignore[assignment]
                logger = logging.getLogger("p1_qa_errshot")
                records: List[str] = []

                class Capture(logging.Handler):
                    def emit(self, record: logging.LogRecord) -> None:
                        records.append(record.getMessage())

                handler = Capture()
                logger.addHandler(handler)
                logger.setLevel(logging.INFO)

                class FakePage:
                    def screenshot(self, path: str) -> None:
                        Path(path).write_bytes(b"\x89PNG\r\n\x1a\nFAKE")

                class FakeSite:
                    page = FakePage()

                class BadPage:
                    def screenshot(self, path: str) -> None:
                        raise RuntimeError("boom")

                class BadSite:
                    page = BadPage()

                p1 = g._save_error_screenshot(FakeSite(), logger)
                exists1 = bool(p1 and Path(p1).exists() and Path(p1).name.startswith("error_gui_") and Path(p1).parent == troot / "logs")
                p2 = g._save_error_screenshot(None, logger)
                p3 = g._save_error_screenshot(BadSite(), logger)
                c_ev = {"ok_path": p1, "ok_exists_under_temp_logs": exists1, "none_site_returns_none": p2 is None, "bad_site_returns_none_without_raise": p3 is None, "logger_messages": records[:6], "real_logs_error_gui_before": sorted(p.name for p in (LOGS).glob("error_gui_*.png"))}
                logger.removeHandler(handler)
        finally:
            gui_mod.ROOT = orig_root  # type: ignore[assignment]
        real_error_after = sorted(p.name for p in LOGS.glob("error_gui_*.png"))
        c_ev["real_logs_error_gui_after"] = real_error_after
        ev["scenario_c_error_screenshot"] = c_ev
        self.checks.update({
            "C_error_screenshot_saved_under_roots_logs": bool(c_ev.get("ok_exists_under_temp_logs")),
            "C_error_screenshot_logger_info": any("异常截图已保存" in m for m in c_ev.get("logger_messages", [])),
            "C_error_screenshot_none_and_bad_site_are_safe": bool(c_ev.get("none_site_returns_none") and c_ev.get("bad_site_returns_none_without_raise")),
            "C_no_error_screenshot_written_to_real_logs": c_ev.get("real_logs_error_gui_before") == real_error_after,
        })

        # ---- P1 config validation through real GUI _read_config
        base = dict(mode=SINGLE_MODE_LABEL, name="QA_P1Cfg", opponent="QA_Dummy", time="400", threads="2", strength="100",
                    delay_min="0.3", delay_max="0.8", seed="42", max_moves="80", cf_wait="45", invite="", difficulty="easy",
                    side="black", games="1", profile="browser_single", hint_only=False, delay_dist="normal",
                    long_think_prob="0.3", long_think_extra="0.5", delay_schedule="", always_on_top=False, sound_on=False)

        def read_with(**over: Any) -> Tuple[str, Any]:
            vals = dict(base)
            for _bk in ("auto_rematch", "stop_on_loss", "hint_only", "always_on_top", "sound_on"):
                vals.pop(_bk, None)
            vals.update({k: v for k, v in over.items() if k not in ("auto_rematch", "stop_on_loss", "hint_only", "always_on_top", "sound_on")})
            self._set(g, **vals, auto_rematch=True, stop_on_loss=False, hint_only=bool(over.get("hint_only", False)), always_on_top=bool(over.get("always_on_top", False)), sound_on=bool(over.get("sound_on", False)))
            try:
                return "ok", g._read_config()
            except ValueError as exc:
                return "ValueError", str(exc)
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__, str(exc)

        st_ok, val_ok = read_with()
        st_dist, val_dist = read_with(delay_dist="bogus")
        st_prob, val_prob = read_with(long_think_prob="1.5")
        st_extra, val_extra = read_with(long_think_extra="-1")
        st_sched, val_sched = read_with(delay_schedule="abc")
        st_sched_ok, val_sched_ok = read_with(delay_schedule="0.4,0.6,0.8")
        st_sched_neg, val_sched_neg = read_with(delay_schedule="0.4,-1,0.8")
        st_bool, val_bool = read_with(hint_only=True, always_on_top=True, sound_on=True)
        cfg_checks = {
            "P1_read_config_valid_25_keys": st_ok == "ok" and len(val_ok) == 25 and val_ok.get("delay_dist") == "normal" and abs(val_ok.get("long_think_prob", -1) - 0.3) < 1e-9 and abs(val_ok.get("long_think_extra", -1) - 0.5) < 1e-9,
            "P1_read_config_rejects_bad_delay_dist": st_dist == "ValueError" and "delay_dist" in str(val_dist),
            "P1_read_config_rejects_prob_gt_1": st_prob == "ValueError" and "long_think_prob" in str(val_prob),
            "P1_read_config_rejects_negative_extra": st_extra == "ValueError" and "long_think_extra" in str(val_extra),
            "P1_read_config_rejects_bad_schedule": st_sched == "ValueError" and "delay_schedule" in str(val_sched),
            "P1_read_config_rejects_negative_schedule": st_sched_neg == "ValueError" and "delay_schedule" in str(val_sched_neg),
            "P1_read_config_accepts_schedule": st_sched_ok == "ok" and parse_schedule(val_sched_ok.get("delay_schedule")) == [0.4, 0.6, 0.8],
            "P1_read_config_accepts_bools": st_bool == "ok" and val_bool.get("hint_only") is True and val_bool.get("always_on_top") is True and val_bool.get("sound_on") is True,
        }
        ev["p1_config_checks"] = {"valid": {"outcome": st_ok, "returned_subset": {k: val_ok.get(k) for k in ("hint_only", "delay_dist", "long_think_prob", "long_think_extra", "delay_schedule", "always_on_top", "sound_on")} if st_ok == "ok" else val_ok}, "bad_dist": {"outcome": st_dist, "message": val_dist}, "prob_gt_1": {"outcome": st_prob, "message": val_prob}, "extra_neg": {"outcome": st_extra, "message": val_extra}, "bad_schedule": {"outcome": st_sched, "message": val_sched}, "neg_schedule": {"outcome": st_sched_neg, "message": val_sched_neg}, "schedule_ok": {"outcome": st_sched_ok, "delay_schedule": val_sched_ok.get("delay_schedule") if st_sched_ok == "ok" else val_sched_ok}, "bools": {"outcome": st_bool, "returned": {k: val_bool.get(k) for k in ("hint_only", "always_on_top", "sound_on")} if st_bool == "ok" else val_bool}}
        self.checks.update(cfg_checks)

        # DelayPolicy sample determinism / bounds (normal 0.3–0.8 + long think 0.3 / +0.5, seed 42)
        p1 = DelayPolicy(mode="normal", min_s=0.3, max_s=0.8, seed=42, long_think_prob=0.3, long_think_extra=0.5)
        p2 = DelayPolicy(mode="normal", min_s=0.3, max_s=0.8, seed=42, long_think_prob=0.3, long_think_extra=0.5)
        s1 = [p1.sample() for _ in range(10)]
        s2 = [p2.sample() for _ in range(10)]
        ev["delay_policy_normal_seed42_prob0.3_extra0.5"] = {"samples": [round(v, 3) for v in s1], "deterministic": s1 == s2, "all_within_0.3_1.3": all(0.3 - 1e-9 <= v <= 1.3 + 1e-9 for v in s1), "str": str(p1)}
        self.checks["delay_policy_normal_deterministic_and_within_bounds"] = s1 == s2 and all(0.3 - 1e-9 <= v <= 1.3 + 1e-9 for v in s1)

        # ---- D: p0_acceptance.py --help still runs
        d_ev: Dict[str, Any] = {}
        try:
            proc = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "tests" / "manual" / "p0_acceptance.py"), "--help"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            d_ev = {"returncode": proc.returncode, "stdout_head": (proc.stdout or "").strip().splitlines()[:6], "stderr_tail": (proc.stderr or "").strip()[-300:]}
        except Exception as exc:
            d_ev = {"error": repr(exc)}
        ev["scenario_d_p0_help"] = d_ev
        self.checks["D_p0_acceptance_help_runs"] = d_ev.get("returncode") == 0 and any("usage" in ln.lower() for ln in d_ev.get("stdout_head", []))
        self.observations.append("场景 D 仅运行 tests/manual/p0_acceptance.py --help；未重跑 p0 GUI 实机场景（其未重定向 gamerecords.RECORDS_DIR，会写入真实 games/records）。P0 回归由离线 10 文件（含 gui_config 25 键/CLI 会话/profiles）与本次场景 A 的连续 2 局、战绩面板、配置落盘、置顶等覆盖。")

    # ------------------------------------------------------------------ run
    def run(self) -> Dict[str, Any]:
        started = now_iso()
        src_files = ["gomoku_bot/gui.py", "gomoku_bot/cli.py", "gomoku_bot/controller.py", "gomoku_bot/delay_policy.py", "gomoku_bot/gamerecords.py", "gomoku_bot/gui_config.py", "gomoku_bot/engine.py"]
        before = {
            "started_at": started, "python": sys.version.split()[0], "platform": platform.platform(), "tk_version": str(tk.TkVersion),
            "argv": sys.argv[1:], "files": {n: file_meta(ROOT / n) for n in src_files},
            "real_root_config": file_meta(REAL_ROOT_CONFIG), "real_history": file_meta(REAL_HISTORY),
            "real_records_dir": dir_meta(REAL_RECORDS_DIR), "real_profile_dir": dir_meta(REAL_PROFILE_DIR),
        }
        error = ""
        try:
            self.setup()
            self.scenario_a()
            self.scenario_b()
            self.scenario_cd()
        except Exception:  # noqa: BLE001
            error = traceback.format_exc()
            print(error, flush=True)
            self.checks["harness_completed_without_exception"] = False
        finally:
            self.restore()
        after = {
            "ended_at": now_iso(), "files": {n: file_meta(ROOT / n) for n in src_files},
            "real_root_config": file_meta(REAL_ROOT_CONFIG), "real_history": file_meta(REAL_HISTORY),
            "real_records_dir": dir_meta(REAL_RECORDS_DIR), "real_profile_dir": dir_meta(REAL_PROFILE_DIR),
        }
        self.checks["source_files_unchanged_during_run"] = all(before["files"][n]["sha256"] == after["files"][n]["sha256"] for n in src_files)
        self.checks["real_root_gui_config_unchanged"] = before["real_root_config"]["sha256"] == after["real_root_config"]["sha256"] and before["real_root_config"]["exists"] == after["real_root_config"]["exists"]
        self.checks["real_history_and_games_records_untouched"] = (before["real_history"]["exists"] == after["real_history"]["exists"] and before["real_history"]["sha256"] == after["real_history"]["sha256"] and before["real_records_dir"]["exists"] == after["real_records_dir"]["exists"] and before["real_records_dir"]["entries"] == after["real_records_dir"]["entries"] and before["real_records_dir"]["mtime"] == after["real_records_dir"]["mtime"])
        self.checks["real_browser_single_profile_exists_after_run"] = after["real_profile_dir"]["exists"] is True
        failed = [k for k, v in self.checks.items() if not v]
        result = {"status": "PASS" if not failed and not error else "FAIL", "checks": self.checks, "failed": failed, "observations": self.observations, "meta": {"before": before, "after": after, "error": error}, "evidence": self.evidence}
        LOGS.mkdir(exist_ok=True)
        RESULTS_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return result


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="P1 GUI acceptance: series + normal delay + replay + SGF export + topmost + 25-key config + hint-only")
    parser.add_argument("--timeout", type=float, default=240.0, help="seconds for scenario A (2 games)")
    parser.add_argument("--hint-timeout", type=float, default=90.0, help="seconds to wait for hint in scenario B")
    parser.add_argument("--stop-limit", type=float, default=20.0)
    parser.add_argument("--fresh", action="store_true")
    args = parser.parse_args(argv)
    acc = P1Acceptance(args)
    result = acc.run()
    print("=== P1 GUI acceptance ===")
    for k, v in result["checks"].items():
        if not v:
            print(f"  FAIL check: {k}")
    print(f"checks: {sum(1 for v in result['checks'].values() if v)}/{len(result['checks'])} passed")
    print(f"status: {result['status']}")
    for ob in result.get("observations", []):
        print("  OBS:", ob[:220])
    print(f"results: {RESULTS_PATH}")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
