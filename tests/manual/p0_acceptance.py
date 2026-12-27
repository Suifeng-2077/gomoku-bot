#!/usr/bin/env python3
"""P0 手动验收：GUI 连续对局 + 战绩面板 + 账号配置/单实例锁（真实 Tk + 真实 Chrome）。

用法（独占运行，勿与其它使用 profiles/browser_single 的 GUI/脚本并发）::

    python tests/manual/p0_acceptance.py --fresh

覆盖：
  A. 真实 GUI：模式「浏览器·单人人机对战」easy + black，连续局数 2，自动再来一局开，
     max_moves 80，time 400ms，delay 0.2–0.5 → 打完 2 局；核对 v_stats_text 战绩面板、
     状态栏“第 n/m 局”、日志 2 局 GAME/RESULT、配置保存含 games/auto_rematch/stop_on_loss/profile。
  B. 账号配置控件：profile 下拉含 browser_single、清除登录/登录账号/重置战绩按钮存在。
  C. _read_config 对 games/profile 的校验与布尔/规范化。
  D. profiles 临时 root 测试（list/profile_path/clear_profile/非法名/占用检测）——
     绝不触碰真实 profiles/browser_single。
  E. GUI“清除登录”接线：临时 root + monkeypatch gui_mod.ROOT 验证删除与日志；真实 profile 不受影响。
  F. 单实例锁 acquire_gui_lock：同进程互斥 + 跨进程互斥（临时端口）+ 默认端口可用。
  G. 战绩重置接线（QA 统计文件）与面板刷新。

隔离：gui_mod.load_config/save_config 重定向到 logs/p0_qa_gui_config.json；
gui_mod.DEFAULT_STATS_PATH 重定向到 logs/p0_qa_stats_gui.jsonl（真实 games/history.jsonl 不动）。
输出：logs/p0_qa_gui_results.json、logs/p0_qa_gui_*.png。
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
from gomoku_bot import profiles as profiles_mod  # noqa: E402
from gomoku_bot.gui import GomokuGui  # noqa: E402
from gomoku_bot.gui_config import DEFAULT_CONFIG  # noqa: E402
from gomoku_bot.gui_config import load_config as _real_load_config  # noqa: E402
from gomoku_bot.gui_config import save_config as _real_save_config  # noqa: E402
from gomoku_bot.profiles import (  # noqa: E402
    DEFAULT_PROFILE,
    acquire_gui_lock,
    clear_profile,
    list_profiles,
    profile_busy,
    profile_path,
    release_gui_lock,
)
from gomoku_bot.stats import StatsStore  # noqa: E402

LOGS = ROOT / "logs"
QA_CONFIG = LOGS / "p0_qa_gui_config.json"
QA_STATS = LOGS / "p0_qa_stats_gui.jsonl"
QA_STATS_AFTER = LOGS / "p0_qa_stats_gui_after_series.jsonl"
RESULTS_PATH = LOGS / "p0_qa_gui_results.json"
REAL_ROOT_CONFIG = ROOT / "gui_config.json"
REAL_HISTORY = ROOT / "games" / "history.jsonl"
REAL_PROFILE_DIR = ROOT / "profiles" / DEFAULT_PROFILE
SINGLE_MODE_LABEL = "浏览器·单人人机对战"


# --------------------------------------------------------------------------- helpers
def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> Optional[str]:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return None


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
        "auto_rematch": bool(g.v_auto_rematch.get()),
        "stop_on_loss": bool(g.v_stop_on_loss.get()),
        "profile": g.v_profile.get(),
        "current_game_idx": int(getattr(g, "_current_game_idx", -1)),
        "series_total": int(getattr(g, "_series_total", -1)),
    }


def log_text(g: GomokuGui) -> str:
    try:
        return g.log_text.get("1.0", "end")
    except Exception as exc:
        return f"<log read failed: {exc!r}>"


def canvas_stones(canvas: tk.Canvas) -> Dict[str, int]:
    out = {"stones": 0, "black": 0, "white": 0, "markers": 0, "ovals": 0, "lines": 0}
    for item in canvas.find_all():
        kind = canvas.type(item)
        if kind == "line":
            out["lines"] += 1
        elif kind == "oval":
            out["ovals"] += 1
            fill = canvas.itemcget(item, "fill")
            if fill == "#111111":
                out["stones"] += 1
                out["black"] += 1
            elif fill == "#f5f5f5":
                out["stones"] += 1
                out["white"] += 1
            elif fill == "#e53935":
                out["markers"] += 1
    return out


def all_widget_texts(widget: tk.Misc) -> List[Tuple[str, str]]:
    """(class, text) for every descendant widget that has a text option."""
    found: List[Tuple[str, str]] = []
    try:
        children = widget.winfo_children()
    except Exception:
        return found
    for child in children:
        try:
            text = child.cget("text")
        except Exception:
            text = None
        if text:
            found.append((child.winfo_class(), str(text)))
        found.extend(all_widget_texts(child))
    return found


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
        path = LOGS / f"p0_qa_gui_{name}.png"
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
                    return {"_unparsed": payload[:400]}
    return None


# --------------------------------------------------------------------------- acceptance
class P0GuiAcceptance:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.checks: Dict[str, bool] = {}
        self.evidence: Dict[str, Any] = {}
        self.notes: List[str] = []
        self.originals: Dict[str, Any] = {}
        self.root: Optional[tk.Tk] = None
        self.g: Optional[GomokuGui] = None
        self.scale = 1.0

    # ---------------------------------------------------------------- setup
    def setup(self) -> None:
        LOGS.mkdir(exist_ok=True)
        for p in (QA_CONFIG, QA_STATS, QA_STATS_AFTER):
            try:
                if p.exists():
                    p.unlink()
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

        # Redirect persistence so user config / real history are never touched.
        self.originals = {
            "load_config": gui_mod.load_config,
            "save_config": gui_mod.save_config,
            "DEFAULT_STATS_PATH": gui_mod.DEFAULT_STATS_PATH,
            "ROOT": gui_mod.ROOT,
        }
        gui_mod.load_config = lambda path=None: _real_load_config(QA_CONFIG if path is None else path)  # type: ignore[assignment]
        gui_mod.save_config = lambda cfg, path=None: _real_save_config(cfg, QA_CONFIG if path is None else path)  # type: ignore[assignment]
        gui_mod.DEFAULT_STATS_PATH = QA_STATS  # type: ignore[assignment]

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
        except Exception:
            pass

    # ---------------------------------------------------------- A. GUI series
    def run_series(self) -> None:
        g, root = self.g, self.root
        assert g is not None and root is not None
        ev = self.evidence
        ev["initial_widgets"] = {
            "v_mode": g.v_mode.get(), "v_games": g.v_games.get(), "v_auto_rematch": bool(g.v_auto_rematch.get()),
            "v_stop_on_loss": bool(g.v_stop_on_loss.get()), "v_profile": g.v_profile.get(),
            "v_stats_text": g.v_stats_text.get(), "v_difficulty": g.v_difficulty.get(), "v_side": g.v_side.get(),
            "v_time": g.v_time.get(), "v_max_moves": g.v_max_moves.get(),
        }
        initial_panel = g.v_stats_text.get()
        self.checks["initial_stats_panel_zero_games"] = "共 0 局" in initial_panel
        self.checks["initial_defaults_from_DEFAULT_CONFIG"] = (
            g.v_games.get() == "1" and bool(g.v_auto_rematch.get()) is True and bool(g.v_stop_on_loss.get()) is False
            and g.v_profile.get() == DEFAULT_PROFILE
        )

        # account widgets
        try:
            values = tuple(str(v) for v in g.profile_box.cget("values"))
        except Exception:
            values = ()
        texts = all_widget_texts(root)
        button_texts = [t for cls, t in texts if cls in ("TButton", "Button")]
        ev["account_widgets"] = {
            "profile_box_values": list(values),
            "profile_box_state": str(g.profile_box.cget("state")),
            "current_profile": g.v_profile.get(),
            "button_texts": button_texts,
            "has_stats_label": g.lbl_stats is not None and str(g.lbl_stats.cget("textvariable")) == str(g.v_stats_text),
            "has_reset_stats_button": g.btn_reset_stats is not None,
        }
        self.checks["profile_dropdown_exists_and_contains_browser_single"] = DEFAULT_PROFILE in values and str(g.profile_box.cget("state")) == "readonly"
        self.checks["clear_login_button_exists"] = "清除登录" in button_texts
        self.checks["login_account_button_exists"] = "登录账号" in button_texts
        self.checks["reset_stats_button_exists"] = "重置战绩" in button_texts
        self.checks["stats_label_bound_to_v_stats_text"] = bool(ev["account_widgets"]["has_stats_label"])

        # configure series
        g.v_mode.set(SINGLE_MODE_LABEL)
        g.v_name.set("QA_P0Bot")
        g.v_opponent.set("QA_Dummy")
        g.v_time.set("400")
        g.v_threads.set("2")
        g.v_strength.set("100")
        g.v_delay_min.set("0.2")
        g.v_delay_max.set("0.5")
        g.v_seed.set("42")
        g.v_max_moves.set("80")
        g.v_cf_wait.set("45")
        g.v_invite.set("")
        g.v_difficulty.set("easy")
        g.v_side.set("black")
        g.v_games.set("2")
        g.v_auto_rematch.set(True)
        g.v_stop_on_loss.set(False)
        g.v_profile.set(DEFAULT_PROFILE)
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))

        transitions: List[Dict[str, Any]] = []
        last_status = {"v": None}
        shot_game2: Dict[str, Any] = {}
        state = {"shot": False}

        def on_tick(el: float) -> None:
            st = g.v_status.get()
            if st != last_status["v"]:
                last_status["v"] = st
                transitions.append({"t": round(el, 2), "status": st})
            if not state["shot"] and ("第 2/2 局" in st or "第 2/2 局开始" in log_text(g)):
                state["shot"] = True
                shot_game2.update(take_screenshot(root, "game2_running"))
                shot_game2["status_at_shot"] = g.v_status.get()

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
            if not g.running:
                finished = True
                break
            el = time.monotonic() - t0
            on_tick(el)
            if el >= float(self.args.timeout):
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
        pump(root, 0.7)
        total = time.monotonic() - t0
        final = ui_state(g)
        status = g.v_status.get()
        panel = g.v_stats_text.get()
        log = log_text(g)
        shot_end = take_screenshot(root, "series_end")
        stones = canvas_stones(g.canvas)

        games = parse_game_lines(log)
        result_line = parse_result_line(log)
        saved_cfg = read_json(QA_CONFIG)
        summary = StatsStore(QA_STATS).summary()
        stats_rows: List[Dict[str, Any]] = []
        try:
            for line in QA_STATS.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    stats_rows.append(json.loads(line))
        except Exception:
            pass
        stats_copy = None
        try:
            if QA_STATS.exists():
                shutil.copyfile(QA_STATS, QA_STATS_AFTER)
                stats_copy = str(QA_STATS_AFTER)
        except Exception:
            pass
        expected_panel = gui_mod.format_stats_text(summary)

        new_events = sorted(set(LOGS.glob("events_gui_*.jsonl")) - before_events, key=lambda p: p.stat().st_mtime)
        event_files: List[Dict[str, Any]] = []
        for p in new_events:
            counts: Dict[str, int] = {}
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                k = str(rec.get("event", "?"))
                counts[k] = counts.get(k, 0) + 1
            event_files.append({"path": str(p), "name": p.name, "counts": counts, "bytes": p.stat().st_size})
        ev_files_copy = []
        for i, p in enumerate(new_events, 1):
            dst = LOGS / f"p0_qa_gui_events_g{i}.jsonl"
            try:
                shutil.copyfile(p, dst)
                ev_files_copy.append(str(dst))
            except Exception:
                pass

        wins = sum(1 for r in games if r.get("result") == "win")
        losses = sum(1 for r in games if r.get("result") == "loss")
        draws = sum(1 for r in games if r.get("result") == "draw")
        unknowns = sum(1 for r in games if r.get("result") == "unknown")
        expect_recent = [{"win": "W", "loss": "L", "draw": "D"}.get(str(r.get("result")), "?") for r in games]

        self.checks.update({
            "start_sets_running_and_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "series_finished_before_timeout": finished and not timed_out,
            "two_GAME_lines_in_log": len(games) == 2,
            "game_records_index_1_and_2": [r.get("index") for r in games] == [1, 2],
            "game_records_mode_browser_single": all(r.get("mode") == "browser-single" for r in games),
            "game_records_difficulty_easy_my_color_black": all(r.get("difficulty") == "easy" and r.get("my_color") == "black" for r in games),
            "game_records_status_ended_error_none": all(r.get("status") == "ended" and r.get("error") is None for r in games),
            "game_records_have_moves_and_clicked": all(isinstance(r.get("moves"), int) and r.get("moves") > 0 and isinstance(r.get("moves_clicked"), int) and r.get("moves_clicked") > 0 for r in games),
            "game_records_duration_positive": all(isinstance(r.get("duration_s"), (int, float)) and r.get("duration_s") > 0 for r in games),
            "second_game_auto_started": len(games) == 2 and "—— 第 2/2 局开始 ——" in log and "新一局已就绪：即将开始第 2/2 局" in log,
            "log_has_both_game_start_banners": "—— 第 1/2 局开始 ——" in log and "—— 第 2/2 局开始 ——" in log,
            "log_has_per_game_summary_lines": "第 1 局战绩：" in log and "第 2 局战绩：" in log,
            "log_has_series_banner": "连续对局：共 2 局；自动再来一局=开；输一局就停=关；账号配置=browser_single" in log,
            "log_has_start_banner": "开始：浏览器·单人人机对战  昵称=QA_P0Bot" in log,
            "log_has_single_started_line": "单人人机对战已开始：difficulty=easy side=black" in log,
            "log_has_RESULT_line": isinstance(result_line, dict) and result_line.get("status") == "ended",
            "two_event_log_files_created": len([e for e in event_files if "_g1" in e["name"] or "_g2" in e["name"]]) >= 2,
            "event_files_have_clicks_and_game_end": len(event_files) >= 2 and all(e["counts"].get("game_end", 0) >= 1 and e["counts"].get("click", 0) >= 1 for e in event_files[:2]),
            "status_shows_game_1_of_2": any("第 1/2 局" in s for s in [t.get("status", "") for t in transitions]),
            "status_shows_game_2_of_2": any("第 2/2 局" in s for s in [t.get("status", "") for t in transitions]),
            "final_status_ended_with_2_of_2": status.startswith("已结束：") and "第 2/2 局" in status and "胜者=" in status and "负者=" in status,
            "stats_panel_changed_from_initial": panel != initial_panel,
            "stats_panel_total_2": summary.get("total") == 2 and "共 2 局" in panel,
            "stats_panel_matches_format_stats_text": panel == expected_panel,
            "stats_summary_wins_losses_match_records": summary.get("wins") == wins and summary.get("losses") == losses and summary.get("draws") == draws and summary.get("unknown") == unknowns,
            "stats_summary_black_games_2": summary.get("black", {}).get("games") == 2 and summary.get("black", {}).get("wins") == wins and summary.get("black", {}).get("losses") == losses,
            "stats_summary_white_games_0": summary.get("white", {}).get("games") == 0,
            "stats_summary_recent_matches": summary.get("recent") == expect_recent,
            "stats_summary_streak_consistent": (summary.get("streak") == (wins if losses == 0 and wins > 0 else summary.get("streak"))),
            "stats_summary_avg_positive": summary.get("avg_moves", 0) > 0 and summary.get("avg_duration_s", 0) > 0,
            "stats_file_has_2_jsonl_rows": len(stats_rows) == 2,
            "stats_file_rows_match_GAME_records": len(stats_rows) == len(games) and [r.get("index") for r in stats_rows] == [1, 2],
            "stats_panel_text_has_expected_fields": all(k in panel for k in ("共 2 局", "胜率", "当前连胜", "最佳", "执黑", "执白", "平均")),
            "saved_config_18_keys": isinstance(saved_cfg, dict) and set(saved_cfg.keys()) == set(DEFAULT_CONFIG.keys()) and len(saved_cfg) == len(DEFAULT_CONFIG),
            "saved_config_games_2": isinstance(saved_cfg, dict) and saved_cfg.get("games") == 2,
            "saved_config_auto_rematch_true": isinstance(saved_cfg, dict) and saved_cfg.get("auto_rematch") is True,
            "saved_config_stop_on_loss_false": isinstance(saved_cfg, dict) and saved_cfg.get("stop_on_loss") is False,
            "saved_config_profile_browser_single": isinstance(saved_cfg, dict) and saved_cfg.get("profile") == "browser_single",
            "saved_config_other_fields": isinstance(saved_cfg, dict) and saved_cfg.get("mode") == SINGLE_MODE_LABEL and saved_cfg.get("single_difficulty") == "easy" and saved_cfg.get("single_side") == "black" and saved_cfg.get("time_ms") == 400 and saved_cfg.get("max_moves") == 80 and saved_cfg.get("delay_min") == 0.2 and saved_cfg.get("delay_max") == 0.5 and saved_cfg.get("delay_seed") == 42 and saved_cfg.get("name") == "QA_P0Bot",
            "buttons_restored_after_series": final["running"] is False and final["btn_start"] == "normal" and final["btn_stop"] == "disabled" and final["worker_alive"] is False,
            "canvas_has_stones_after_series": stones["stones"] > 0 and stones["black"] > 0 and stones["white"] > 0,
        })
        ev.update({
            "series_config": {"mode": SINGLE_MODE_LABEL, "difficulty": "easy", "side": "black", "games": 2, "auto_rematch": True, "stop_on_loss": False, "profile": "browser_single", "name": "QA_P0Bot", "time_ms": 400, "delay_min": 0.2, "delay_max": 0.5, "max_moves": 80, "cf_wait": 45},
            "immediate_after_start": immediate,
            "finished": finished, "timed_out": timed_out, "total_s": round(total, 2),
            "final_state": final, "final_status": status, "stats_panel_initial": initial_panel, "stats_panel_final": panel,
            "stats_summary": summary, "stats_rows": stats_rows, "stats_file_copy": stats_copy,
            "game_records_from_log": games, "result_line": result_line,
            "saved_config": saved_cfg, "saved_config_path": str(QA_CONFIG),
            "status_transitions": transitions,
            "log_line_count": len([ln for ln in log.splitlines() if ln.strip()]),
            "log_tail": [ln for ln in log.splitlines() if ln.strip()][-28:],
            "canvas_after_series": stones,
            "event_files": event_files, "event_files_copied": ev_files_copy,
            "screenshots": {"game2_running": shot_game2, "series_end": shot_end},
            "real_history_untouched_by_design": True,
        })

    # ------------------------------------------------- B/C/D/E/F/G offline checks
    def run_offline_checks(self) -> None:
        g = self.g
        assert g is not None
        ev = self.evidence
        orig_ask = gui_mod.messagebox.askyesno
        orig_warn = gui_mod.messagebox.showwarning
        orig_err = gui_mod.messagebox.showerror
        orig_info = gui_mod.messagebox.showinfo
        dialogs: List[Tuple[str, str]] = []

        def rec_yes(title: str, message: str, **kw: Any) -> bool:
            dialogs.append(("askyesno", str(title)))
            return True

        def rec_warn(title: str, message: str, **kw: Any) -> str:
            dialogs.append(("showwarning", str(title)))
            return "ok"

        def rec_err(title: str, message: str, **kw: Any) -> str:
            dialogs.append(("showerror", str(title)))
            return "ok"

        def rec_info(title: str, message: str, **kw: Any) -> str:
            dialogs.append(("showinfo", str(title)))
            return "ok"

        gui_mod.messagebox.askyesno = rec_yes  # type: ignore[assignment]
        gui_mod.messagebox.showwarning = rec_warn  # type: ignore[assignment]
        gui_mod.messagebox.showerror = rec_err  # type: ignore[assignment]
        gui_mod.messagebox.showinfo = rec_info  # type: ignore[assignment]

        try:
            # ---- C. _read_config validation
            base = dict(mode=SINGLE_MODE_LABEL, name="QA_Cfg", opponent="QA_Dummy", time="400", threads="2", strength="100",
                        delay_min="0.2", delay_max="0.5", seed="42", max_moves="80", invite="", cf_wait="45",
                        difficulty="easy", side="black", games="2", profile="browser_single")
            g.v_auto_rematch.set(True)
            g.v_stop_on_loss.set(False)

            def set_all(**over: Any) -> None:
                vals = dict(base)
                vals.update({k: v for k, v in over.items() if k not in ("auto_rematch", "stop_on_loss")})
                g.v_mode.set(vals["mode"]); g.v_name.set(vals["name"]); g.v_opponent.set(vals["opponent"])
                g.v_time.set(vals["time"]); g.v_threads.set(vals["threads"]); g.v_strength.set(vals["strength"])
                g.v_delay_min.set(vals["delay_min"]); g.v_delay_max.set(vals["delay_max"]); g.v_seed.set(vals["seed"])
                g.v_max_moves.set(vals["max_moves"]); g.v_invite.set(vals["invite"]); g.v_cf_wait.set(vals["cf_wait"])
                g.v_difficulty.set(vals["difficulty"]); g.v_side.set(vals["side"]); g.v_games.set(vals["games"])
                g.v_profile.set(vals["profile"])
                g.v_auto_rematch.set(bool(over.get("auto_rematch", True)))
                g.v_stop_on_loss.set(bool(over.get("stop_on_loss", False)))

            def read_with(**over: Any) -> Tuple[str, Any]:
                set_all(**over)
                try:
                    return "ok", g._read_config()
                except ValueError as exc:
                    return "ValueError", str(exc)
                except Exception as exc:  # noqa: BLE001
                    return type(exc).__name__, str(exc)

            st_ok, val_ok = read_with()
            st_g0, val_g0 = read_with(games="0")
            st_gabc, val_gabc = read_with(games="abc")
            st_pbad, val_pbad = read_with(profile="bad/name")
            st_pempty, val_pempty = read_with(profile="   ")
            st_ptrav, val_ptrav = read_with(profile="../evil")
            st_g3, val_g3 = read_with(games="3", auto_rematch=False, stop_on_loss=True, profile="qa-test_01")
            st_plong, val_plong = read_with(profile="x" * 41)
            cfg_checks = {
                "read_config_valid_returns_18_keys": st_ok == "ok" and isinstance(val_ok, dict) and set(val_ok.keys()) == set(DEFAULT_CONFIG.keys()) and len(val_ok) == len(DEFAULT_CONFIG),
                "read_config_valid_values": st_ok == "ok" and val_ok.get("games") == 2 and val_ok.get("auto_rematch") is True and val_ok.get("stop_on_loss") is False and val_ok.get("profile") == "browser_single",
                "read_config_games_0_rejected": st_g0 == "ValueError" and "连续局数" in str(val_g0),
                "read_config_games_abc_rejected": st_gabc == "ValueError" and "连续局数" in str(val_gabc),
                "read_config_profile_slash_rejected": st_pbad == "ValueError" and "profile" in str(val_pbad),
                "read_config_profile_empty_rejected": st_pempty == "ValueError" and "profile" in str(val_pempty),
                "read_config_profile_dotdot_rejected": st_ptrav == "ValueError" and "profile" in str(val_ptrav),
                "read_config_profile_too_long_rejected": st_plong == "ValueError" and "profile" in str(val_plong),
                "read_config_games3_bools_profile_accepted": st_g3 == "ok" and val_g3.get("games") == 3 and val_g3.get("auto_rematch") is False and val_g3.get("stop_on_loss") is True and val_g3.get("profile") == "qa-test_01",
            }
            ev["read_config_checks"] = {
                "valid": {"outcome": st_ok, "returned": val_ok if st_ok == "ok" else val_ok},
                "games_0": {"outcome": st_g0, "message": val_g0},
                "games_abc": {"outcome": st_gabc, "message": val_gabc},
                "profile_bad_slash": {"outcome": st_pbad, "message": val_pbad},
                "profile_empty": {"outcome": st_pempty, "message": val_pempty},
                "profile_dotdot": {"outcome": st_ptrav, "message": val_ptrav},
                "profile_too_long": {"outcome": st_plong, "message": val_plong},
                "games3_bools_profile": {"outcome": st_g3, "returned": {k: val_g3.get(k) for k in ("games", "auto_rematch", "stop_on_loss", "profile")} if st_g3 == "ok" else val_g3},
            }
            self.checks.update(cfg_checks)

            # ---- D. profiles with temp root
            with tempfile.TemporaryDirectory(prefix="p0qa_profiles_") as tmp:
                troot = Path(tmp)
                (troot / "profiles" / "browser_single").mkdir(parents=True)
                (troot / "profiles" / "browser_single" / "Cookies").write_text("fake", encoding="utf-8")
                (troot / "profiles" / "acc_test").mkdir(parents=True)
                (troot / "profiles" / "acc_test" / "data.bin").write_bytes(b"123")
                (troot / "outside.txt").write_text("keep", encoding="utf-8")
                listed = list_profiles(troot)
                pp = profile_path("acc_test", troot)
                busy_false = profile_busy("acc_test", troot)
                removed1 = clear_profile("acc_test", troot)
                removed2 = clear_profile("acc_test", troot)
                exists_after = (troot / "profiles" / "acc_test").exists()
                outside_ok = (troot / "outside.txt").exists()
                invalid_results: Dict[str, str] = {}
                for bad in ["", "..", "../x", "a/b", "a\\b", "x" * 41, "a b"]:
                    try:
                        profile_path(bad, troot)
                        invalid_results[bad] = "accepted"
                    except ValueError as exc:
                        invalid_results[bad] = "ValueError: " + str(exc)[:80]
                    except Exception as exc:  # noqa: BLE001
                        invalid_results[bad] = type(exc).__name__ + ": " + str(exc)[:80]
                empty_root_list = list_profiles(troot / "nonexistent_root")
                ev["profiles_temp_root"] = {
                    "root": str(troot), "list_profiles": listed, "profile_path": str(pp),
                    "profile_busy_missing": busy_false, "clear_first": removed1, "clear_second": removed2,
                    "dir_exists_after": exists_after, "outside_file_kept": outside_ok,
                    "invalid_names": invalid_results, "list_profiles_missing_root": empty_root_list,
                }
                self.checks.update({
                    "profiles_list_contains_default_and_created_sorted": DEFAULT_PROFILE in listed and "acc_test" in listed and listed == sorted(listed),
                    "profile_path_points_into_temp_profiles": pp == troot / "profiles" / "acc_test",
                    "profile_busy_false_for_idle_temp_profile": busy_false is False,
                    "clear_profile_removes_dir_returns_true": removed1 is True and exists_after is False,
                    "clear_profile_missing_returns_false": removed2 is False,
                    "clear_profile_never_deletes_outside_file": outside_ok is True,
                    "invalid_profile_names_rejected": all(v.startswith("ValueError") for v in invalid_results.values()),
                    "list_profiles_missing_root_contains_default": DEFAULT_PROFILE in empty_root_list,
                })

                # ---- E. GUI clear-login wiring against temp root (real profiles untouched)
                real_before = file_meta(REAL_PROFILE_DIR)
                (troot / "profiles" / "qa_gui_acc").mkdir(parents=True)
                (troot / "profiles" / "qa_gui_acc" / "Login Data").write_text("fake", encoding="utf-8")
                dialogs.clear()
                gui_mod.ROOT = troot  # type: ignore[assignment]
                g.v_profile.set("qa_gui_acc")
                try:
                    g._on_clear_profile()
                finally:
                    gui_mod.ROOT = self.originals["ROOT"]  # type: ignore[assignment]
                    g.v_profile.set(DEFAULT_PROFILE)
                    g._refresh_profiles()
                log_after_clear = log_text(g)
                ev["gui_clear_login_temp_root"] = {
                    "dialogs": list(dialogs), "temp_profile_exists_after": (troot / "profiles" / "qa_gui_acc").exists(),
                    "log_tail": [ln for ln in log_after_clear.splitlines() if ln.strip()][-6:],
                    "profile_values_after_restore": [str(v) for v in g.profile_box.cget("values")],
                }
                self.checks.update({
                    "gui_clear_login_deletes_temp_profile": not (troot / "profiles" / "qa_gui_acc").exists(),
                    "gui_clear_login_logs_success": "已清除账号配置“qa_gui_acc”的登录数据" in log_after_clear,
                    "gui_clear_login_used_confirm_only": [d[0] for d in dialogs] == ["askyesno"],
                    "gui_profile_dropdown_restored_to_real_profiles": DEFAULT_PROFILE in [str(v) for v in g.profile_box.cget("values")] and g.v_profile.get() == DEFAULT_PROFILE,
                })
                ev["real_profile_before"] = real_before
                ev["real_profile_after_clear_test"] = file_meta(REAL_PROFILE_DIR)
                self.checks["real_profile_untouched_by_clear_login_test"] = ev["real_profile_before"]["exists"] == ev["real_profile_after_clear_test"]["exists"] and ev["real_profile_before"]["mtime"] == ev["real_profile_after_clear_test"]["mtime"]

            # ---- F. single-instance lock
            lock_info: Dict[str, Any] = {}
            port_a = 47991
            s1 = acquire_gui_lock(port_a)
            s2 = acquire_gui_lock(port_a)
            lock_info["same_process_first"] = s1 is not None
            lock_info["same_process_second_is_none"] = s2 is None
            release_gui_lock(s1)
            s3 = acquire_gui_lock(port_a)
            lock_info["after_release_acquire_again"] = s3 is not None
            release_gui_lock(s3)

            port_b = 47992
            child_code = (
                "import sys, time\n"
                "from gomoku_bot.profiles import acquire_gui_lock, release_gui_lock\n"
                f"s = acquire_gui_lock({port_b})\n"
                "print('LOCKED' if s is not None else 'FAILED', flush=True)\n"
                "sys.stdin.readline()\n"
                "release_gui_lock(s)\n"
            )
            proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", child_code], cwd=str(ROOT), stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            child_line = ""
            try:
                assert proc.stdout is not None and proc.stdin is not None
                child_line = proc.stdout.readline().strip()
                parent_during_child = acquire_gui_lock(port_b)
                lock_info["child_line"] = child_line
                lock_info["parent_acquire_while_child_holds_is_none"] = parent_during_child is None
                proc.stdin.write("\n")
                proc.stdin.flush()
                proc.wait(timeout=15)
            finally:
                if proc.poll() is None:
                    proc.kill()
            s4 = acquire_gui_lock(port_b)
            lock_info["after_child_exit_acquire_ok"] = s4 is not None
            release_gui_lock(s4)

            sdef = acquire_gui_lock()
            lock_info["default_port_free_now"] = sdef is not None
            release_gui_lock(sdef)
            ev["gui_lock"] = lock_info
            self.checks.update({
                "lock_same_process_first_ok": lock_info["same_process_first"] is True,
                "lock_same_process_second_none": lock_info["same_process_second_is_none"] is True,
                "lock_reacquire_after_release": lock_info["after_release_acquire_again"] is True,
                "lock_child_holds": lock_info.get("child_line") == "LOCKED",
                "lock_parent_blocked_while_child_holds": lock_info.get("parent_acquire_while_child_holds_is_none") is True,
                "lock_acquire_ok_after_child_exit": lock_info["after_child_exit_acquire_ok"] is True,
                "lock_default_port_free_now": lock_info["default_port_free_now"] is True,
            })

            # ---- G. reset stats wiring on QA stats file only
            before_reset = g.v_stats_text.get()
            dialogs.clear()
            g._on_reset_stats()
            pump(self.root, 0.2)
            after_reset = g.v_stats_text.get()
            log_after_reset = log_text(g)
            ev["reset_stats"] = {
                "panel_before": before_reset, "panel_after": after_reset, "dialogs": list(dialogs),
                "qa_stats_file_exists_after": QA_STATS.exists(),
                "summary_after": StatsStore(QA_STATS).summary(),
                "log_tail": [ln for ln in log_after_reset.splitlines() if ln.strip()][-4:],
            }
            self.checks.update({
                "gui_reset_stats_clears_qa_history": not QA_STATS.exists() or StatsStore(QA_STATS).summary().get("total") == 0,
                "gui_reset_stats_refreshes_panel_to_zero": "共 0 局" in after_reset,
                "gui_reset_stats_logs": "战绩已重置：" in log_after_reset,
                "gui_reset_stats_confirm_dialog_used": [d[0] for d in dialogs] == ["askyesno"],
            })
        finally:
            gui_mod.messagebox.askyesno = orig_ask  # type: ignore[assignment]
            gui_mod.messagebox.showwarning = orig_warn  # type: ignore[assignment]
            gui_mod.messagebox.showerror = orig_err  # type: ignore[assignment]
            gui_mod.messagebox.showinfo = orig_info  # type: ignore[assignment]

    # ------------------------------------------------------------------ run
    def run(self) -> Dict[str, Any]:
        started = now_iso()
        src_files = ["gomoku_bot/gui.py", "gomoku_bot/cli.py", "gomoku_bot/stats.py", "gomoku_bot/session.py", "gomoku_bot/profiles.py", "gomoku_bot/gui_config.py", "gomoku_bot/site.py"]
        meta_before = {
            "started_at": started,
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "tk_version": str(tk.TkVersion),
            "files": {name: file_meta(ROOT / name) for name in src_files},
            "real_root_config": file_meta(REAL_ROOT_CONFIG),
            "real_history": file_meta(REAL_HISTORY),
            "real_profile_dir": file_meta(REAL_PROFILE_DIR),
            "argv": sys.argv[1:],
        }
        error = ""
        try:
            self.setup()
            self.run_series()
            self.run_offline_checks()
        except Exception as exc:  # noqa: BLE001
            error = traceback.format_exc()
            print(error, flush=True)
            self.checks["harness_completed_without_exception"] = False
        finally:
            self.restore()
        meta_after = {
            "ended_at": now_iso(),
            "files": {name: file_meta(ROOT / name) for name in src_files},
            "real_root_config": file_meta(REAL_ROOT_CONFIG),
            "real_history": file_meta(REAL_HISTORY),
            "real_profile_dir": file_meta(REAL_PROFILE_DIR),
        }
        source_changed = any(meta_before["files"][n]["sha256"] != meta_after["files"][n]["sha256"] for n in src_files)
        self.checks["source_files_unchanged_during_run"] = not source_changed
        self.checks["real_root_gui_config_unchanged"] = meta_before["real_root_config"]["sha256"] == meta_after["real_root_config"]["sha256"] and meta_before["real_root_config"]["exists"] == meta_after["real_root_config"]["exists"]
        self.checks["real_history_untouched"] = meta_before["real_history"]["sha256"] == meta_after["real_history"]["sha256"] and meta_before["real_history"]["exists"] == meta_after["real_history"]["exists"]
        # 真实 profile browser_single 会被本轮真实 GUI 单人局正常使用（Chrome 会写缓存，mtime 变化属预期）；
        # “清除登录”是否误伤真实 profile 由 real_profile_untouched_by_clear_login_test 判定（临时 root 前后对比）。
        self.checks["real_browser_single_profile_exists_after_run"] = meta_after["real_profile_dir"]["exists"] is True
        self.notes.append("真实 profile profiles/browser_single 被本轮真实 GUI 单人局使用，目录 mtime 变化属预期；临时 root 清除登录测试前后该目录 exists/mtime 完全一致。")
        failed = [k for k, v in self.checks.items() if not v]
        result = {
            "meta": {"before": meta_before, "after": meta_after, "error": error},
            "checks": self.checks,
            "failed": failed,
            "status": "PASS" if not failed and not error else "FAIL",
            "evidence": self.evidence,
            "notes": self.notes,
        }
        LOGS.mkdir(exist_ok=True)
        RESULTS_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return result


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="P0 GUI acceptance: series play, stats panel, profiles, single-instance lock")
    parser.add_argument("--timeout", type=float, default=240.0, help="seconds to wait for the 2-game GUI series")
    parser.add_argument("--fresh", action="store_true", help="clear QA config/stats before running")
    args = parser.parse_args(argv)
    acc = P0GuiAcceptance(args)
    result = acc.run()
    print("=== P0 GUI acceptance ===")
    for k, v in result["checks"].items():
        if not v:
            print(f"  FAIL check: {k}")
    print(f"checks: {sum(1 for v in result['checks'].values() if v)}/{len(result['checks'])} passed")
    print(f"status: {result['status']}")
    print(f"results: {RESULTS_PATH}")
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
