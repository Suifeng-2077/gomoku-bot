#!/usr/bin/env python3
"""在线 rematch 实网验收脚本（QA，仅写 logs/rematch_qa*）。

场景 C（--only c）: 对手先发起 rematch，浏览器端 GomokuSite.rematch() 应点击页面上的
    “接受再来一局 / Accept rematch” 按钮并重开。复用 gomoku_bot.cli 的浏览器/无头适配器与
    _play_series，但把脚本对手换成「结束时先调用 HeadlessClient.rematch()」的 QA 版本；
    浏览器侧 rematch 调用前先等对手请求发出（gate），保证顺序为「对手先发起 → 浏览器接受」。
场景 D（--only d）: 真实 Tk GUI，模式「浏览器·自测（私人房）」，连续 2 局，auto_rematch=True。
    隔离：gui_mod.load_config/save_config → logs/rematch_qa_gui_config.json；
    gui_mod.DEFAULT_STATS_PATH → logs/rematch_qa_gui_stats.jsonl；
    gamerecords.RECORDS_DIR → logs/rematch_qa_gui_records。
用法：
    python tests/manual/rematch_acceptance.py --only c --fresh
    python tests/manual/rematch_acceptance.py --only d --fresh
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import shutil
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOGS = ROOT / "logs"
C_STATS = LOGS / "rematch_qa_stats_c.jsonl"
C_RECORDS = LOGS / "rematch_qa_records_c"
C_RESULTS = LOGS / "rematch_qa_c_results.json"
D_CONFIG = LOGS / "rematch_qa_gui_config.json"
D_STATS = LOGS / "rematch_qa_gui_stats.jsonl"
D_RECORDS = LOGS / "rematch_qa_gui_records"
D_RESULTS = LOGS / "rematch_qa_gui_results.json"
D_SHOT = LOGS / "rematch_qa_gui_series_end.png"
REAL_ROOT_CONFIG = ROOT / "gui_config.json"
REAL_HISTORY = ROOT / "games" / "history.jsonl"
REAL_RECORDS_DIR = ROOT / "games" / "records"
SELFPLAY_LABEL = "浏览器·自测（私人房）"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_file(path: Path) -> Optional[str]:
    import hashlib

    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except Exception:
        return None


def file_meta(path: Path) -> Dict[str, Any]:
    try:
        st = path.stat()
        return {"exists": True, "sha256": sha256_file(path), "size": st.st_size, "mtime": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds")}
    except Exception:
        return {"exists": False, "sha256": None, "size": None, "mtime": None}


def dir_meta(path: Path) -> Dict[str, Any]:
    try:
        st = path.stat()
        return {"exists": True, "mtime": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"), "entries": sorted(p.name for p in path.iterdir())[:40]}
    except Exception:
        return {"exists": False, "mtime": None, "entries": None}


def read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def chrome_count() -> int:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-Process chrome -ErrorAction SilentlyContinue | Measure-Object).Count"], capture_output=True, text=True, timeout=20)
        return int((out.stdout or "0").strip().splitlines()[-1])
    except Exception:
        return -1


def parse_game_lines(text: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("GAME="):
            try:
                rec = json.loads(s[len("GAME="):])
                if isinstance(rec, dict):
                    out.append(rec)
            except Exception:
                pass
        elif s.startswith("GAME "):
            try:
                rec = json.loads(s[len("GAME "):])
                if isinstance(rec, dict):
                    out.append(rec)
            except Exception:
                pass
    return out


def parse_result_line(text: str) -> Optional[Dict[str, Any]]:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("RESULT="):
            payload = s[len("RESULT="):]
            try:
                return json.loads(payload)
            except Exception:
                pass
        elif s.startswith("RESULT "):
            payload = s[len("RESULT "):].strip()
            try:
                return ast.literal_eval(payload)
            except Exception:
                pass
    return None


def stone_counts(moves: Any) -> Tuple[int, int]:
    b = w = 0
    for m in moves or []:
        try:
            if int(m[2]) == 1:
                b += 1
            elif int(m[2]) == 2:
                w += 1
        except Exception:
            pass
    return b, w


# =========================================================================== C
def run_scenario_c(timeout: float = 240.0) -> Dict[str, Any]:
    from gomoku_bot import cli

    for p in (C_STATS, C_RECORDS, C_RESULTS):
        try:
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
        except Exception:
            pass
    argv = [
        "browser-selfplay", "--name", "RematchC", "--opponent-name", "DummyC", "--games", "2",
        "--time-ms", "400", "--delay-min", "0.2", "--delay-max", "0.5", "--max-moves", "80",
        "--stats-path", str(C_STATS), "--records-dir", str(C_RECORDS), "--log-dir", str(LOGS), "--cf-wait", "45",
    ]
    args = cli.build_parser().parse_args(argv)
    log_dir = Path(args.log_dir).resolve()
    bot_log_path = cli._setup_logging(log_dir, False)
    log = logging.getLogger("gomoku_bot.qa_rematch")
    log.info("QA scenario C (opponent-initiated rematch): argv=%s", argv)

    store = cli._make_stats_store(args)
    runner = cli._make_series_runner(args, "browser-selfplay", store)
    engine = cli._make_engine(args)
    guest = None
    browser_site = None
    stop = threading.Event()
    request_sent = threading.Event()
    thread_holder: Dict[str, Any] = {}
    state: Dict[str, Any] = {"opponent_rematch_response": None, "opponent_rematch_error": None, "gate_wait_ok": None, "initiations": 0, "guest_moves": 0}
    rc: Any = None
    error = ""
    t0 = time.monotonic()
    try:
        engine.start()
        browser_site = cli._make_browser_site(args, "browser_selfplay_RematchC")
        room = browser_site.create_private_room("RematchC")
        if not room or not room.get("invite_url"):
            raise RuntimeError(f"browser could not create private room: {browser_site.last_error}")
        invite = room["invite_url"]
        print(f"INVITE_URL={invite}", flush=True)
        guest = cli._make_client("DummyC", log_dir, "opponent")
        joined = guest.join_room(invite_url=invite, nickname="DummyC")
        log.info("QA guest joined: color=%s", joined.get("yourColor"))

        def opponent_first_loop() -> None:
            olog = logging.getLogger("gomoku_bot.opponent")
            last_end_marker = None
            try:
                while not stop.is_set():
                    st = guest.state()
                    if st.get("ended"):
                        gid = st.get("gameId")
                        req = st.get("rematchRequestedBy")
                        if not req and gid != last_end_marker and state["initiations"] < 1:
                            last_end_marker = gid
                            state["initiations"] += 1
                            try:
                                res = guest.rematch()
                                state["opponent_rematch_response"] = res if isinstance(res, (dict, list, str, int, float, bool, type(None))) else str(res)
                                olog.info("QA opponent INITIATED rematch (first): %s", json.dumps(res, ensure_ascii=False, default=str)[:400])
                            except Exception as exc:  # noqa: BLE001
                                state["opponent_rematch_error"] = repr(exc)
                                olog.warning("QA opponent initiate rematch failed: %r", exc)
                            request_sent.set()
                        time.sleep(0.03)
                        continue
                    if st.get("gameActive") and st.get("yourTurn"):
                        board = st.get("board")
                        move = cli._first_empty(board) if board else (7, 7)
                        if move is not None:
                            guest.move(move[0], move[1])
                            state["guest_moves"] += 1
                    time.sleep(0.03)
            except Exception as exc:  # noqa: BLE001
                olog.warning("QA opponent loop stopped: %r", exc)

        th = threading.Thread(target=opponent_first_loop, daemon=True)
        th.start()
        thread_holder["th"] = th

        orig_rematch = browser_site.rematch

        def gated_rematch(timeout: float = 30.0) -> bool:
            ok_wait = request_sent.wait(timeout=10.0)
            state["gate_wait_ok"] = ok_wait
            log.info("QA gate: opponent-first request observed=%s; now letting browser click Accept/rematch", ok_wait)
            return orig_rematch(timeout=timeout)

        browser_site.rematch = gated_rematch  # type: ignore[assignment]
        stamp = time.strftime("%Y%m%d_%H%M%S")
        rc = cli._play_series(
            args, "browser-selfplay", engine=engine, site_client=browser_site, site_adapter=browser_site,
            browser_site=browser_site, runner=runner, log_dir=log_dir, is_browser=True, stamp=stamp,
        )
    except Exception:  # noqa: BLE001
        error = traceback.format_exc()
        print(error, flush=True)
    finally:
        stop.set()
        th = thread_holder.get("th")
        if th is not None:
            th.join(timeout=3.0)
        for client in (guest,):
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
    elapsed = time.monotonic() - t0
    result = {"scenario": "C_opponent_initiated_rematch", "argv": argv, "exit_code": rc, "elapsed_s": round(elapsed, 2), "error": error, "state": state, "bot_log": str(bot_log_path), "stats_file": str(C_STATS), "records_dir": str(C_RECORDS)}
    try:
        C_RESULTS.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    except Exception:
        pass
    return result


# =========================================================================== D
def run_scenario_d(timeout: float = 260.0) -> Dict[str, Any]:
    import tkinter as tk
    from tkinter import ttk  # noqa: F401

    import gomoku_bot.gui as gui_mod
    from gomoku_bot import gamerecords
    from gomoku_bot.gui import GomokuGui, format_stats_text
    from gomoku_bot.gui_config import DEFAULT_CONFIG
    from gomoku_bot.gui_config import load_config as real_load
    from gomoku_bot.gui_config import save_config as real_save
    from gomoku_bot.stats import StatsStore

    for p in (D_CONFIG, D_STATS, D_RESULTS, D_SHOT):
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass
    try:
        if D_RECORDS.exists():
            shutil.rmtree(D_RECORDS)
    except Exception:
        pass
    checks: Dict[str, bool] = {}
    evidence: Dict[str, Any] = {}
    dialogs: List[Tuple[str, str]] = []
    originals = {
        "load_config": gui_mod.load_config, "save_config": gui_mod.save_config,
        "DEFAULT_STATS_PATH": gui_mod.DEFAULT_STATS_PATH, "ROOT": gui_mod.ROOT, "RECORDS_DIR": gamerecords.RECORDS_DIR,
        "msg": {n: getattr(gui_mod.messagebox, n) for n in ("showinfo", "showwarning", "showerror", "askyesno")},
    }
    gui_mod.load_config = lambda path=None: real_load(D_CONFIG if path is None else path)  # type: ignore[assignment]
    gui_mod.save_config = lambda cfg, path=None: real_save(cfg, D_CONFIG if path is None else path)  # type: ignore[assignment]
    gui_mod.DEFAULT_STATS_PATH = D_STATS  # type: ignore[assignment]
    gamerecords.RECORDS_DIR = D_RECORDS  # type: ignore[assignment]

    def mk(kind: str):
        def _fn(title: str, message: str, **kw: Any):
            dialogs.append((kind, str(title)))
            return True if kind == "askyesno" else "ok"
        return _fn

    gui_mod.messagebox.showinfo = mk("showinfo")  # type: ignore[assignment]
    gui_mod.messagebox.showwarning = mk("showwarning")  # type: ignore[assignment]
    gui_mod.messagebox.showerror = mk("showerror")  # type: ignore[assignment]
    gui_mod.messagebox.askyesno = mk("askyesno")  # type: ignore[assignment]

    before = {"started_at": now_iso(), "chrome_before": chrome_count(), "real_root_config": file_meta(REAL_ROOT_CONFIG), "real_history": file_meta(REAL_HISTORY), "real_records_dir": dir_meta(REAL_RECORDS_DIR), "files": {n: file_meta(ROOT / n) for n in ("gomoku_bot/gui.py", "gomoku_bot/site.py", "gomoku_bot/cli.py")}}
    error = ""
    root = None
    g = None
    try:
        if sys.platform == "win32":
            try:
                import ctypes

                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                pass
        root = tk.Tk()
        root.geometry("1620x1140+24+24")
        g = GomokuGui(root)
        root.geometry("1620x1140+24+24")
        for _ in range(25):
            root.update()
            time.sleep(0.01)

        def setv(var: Any, value: Any) -> None:
            var.set(value)

        setv(g.v_mode, SELFPLAY_LABEL)
        setv(g.v_name, "RematchD")
        setv(g.v_opponent, "DummyD")
        setv(g.v_time, "400")
        setv(g.v_threads, "2")
        setv(g.v_strength, "100")
        setv(g.v_delay_min, "0.2")
        setv(g.v_delay_max, "0.5")
        setv(g.v_seed, "42")
        setv(g.v_max_moves, "80")
        setv(g.v_cf_wait, "45")
        setv(g.v_invite, "")
        setv(g.v_difficulty, "easy")
        setv(g.v_side, "black")
        setv(g.v_games, "2")
        setv(g.v_auto_rematch, True)
        setv(g.v_stop_on_loss, False)
        setv(g.v_profile, "browser_single")
        setv(g.v_hint_only, False)
        setv(g.v_delay_dist, "uniform")
        setv(g.v_long_think_prob, "0.0")
        setv(g.v_long_think_extra, "0.0")
        setv(g.v_delay_schedule, "")
        setv(g.v_always_on_top, False)
        setv(g.v_sound_on, False)
        for _ in range(10):
            root.update()
            time.sleep(0.01)
        evidence["initial_widgets"] = {"mode": g.v_mode.get(), "name": g.v_name.get(), "opponent": g.v_opponent.get(), "games": g.v_games.get(), "auto_rematch": bool(g.v_auto_rematch.get()), "time": g.v_time.get(), "delay_min": g.v_delay_min.get(), "delay_max": g.v_delay_max.get(), "max_moves": g.v_max_moves.get(), "cf_wait": g.v_cf_wait.get(), "opponent_name": g.v_opponent.get()}
        g._clear_log()
        before_events = set(LOGS.glob("events_gui_*.jsonl"))
        transitions: List[Dict[str, Any]] = []
        last = {"v": None}
        t0 = time.monotonic()
        g.btn_start.invoke()
        root.update()
        immediate = {"running": bool(g.running), "status": g.v_status.get(), "btn_start": "disabled" if g.btn_start.instate(["disabled"]) else "normal", "btn_stop": "disabled" if g.btn_stop.instate(["disabled"]) else "normal"}
        transitions.append({"t": 0.0, "status": immediate["status"]})
        last["v"] = immediate["status"]
        finished = False
        deadline = t0 + float(timeout)
        while True:
            root.update()
            st = g.v_status.get()
            if st != last["v"]:
                last["v"] = st
                transitions.append({"t": round(time.monotonic() - t0, 2), "status": st})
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
            ts = time.monotonic()
            while g.running and time.monotonic() - ts < 20:
                root.update()
                time.sleep(0.05)
        end = time.monotonic() + 0.8
        while time.monotonic() < end:
            root.update()
            time.sleep(0.02)
        total = time.monotonic() - t0
        status = g.v_status.get()
        panel = g.v_stats_text.get()
        log = g.log_text.get("1.0", "end")
        final = {"running": bool(g.running), "status": status, "btn_start": "disabled" if g.btn_start.instate(["disabled"]) else "normal", "btn_stop": "disabled" if g.btn_stop.instate(["disabled"]) else "normal", "worker_alive": bool(g.worker is not None and g.worker.is_alive())}
        # screenshot (deiconify if needed)
        shot: Dict[str, Any] = {}
        try:
            from PIL import ImageGrab
            import ctypes
            from ctypes import wintypes

            try:
                if str(root.state()) in ("iconic", "withdrawn"):
                    root.deiconify()
                    root.update()
            except Exception:
                pass
            root.lift()
            root.attributes("-topmost", True)
            for _ in range(30):
                root.update()
                time.sleep(0.01)
            hwnd = int(root.wm_frame(), 16)
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.left + rect.right - rect.left, rect.top + rect.bottom - rect.top), all_screens=True)
            img.save(D_SHOT)
            root.attributes("-topmost", False)
            shot = {"path": str(D_SHOT), "pixels": list(img.size)}
        except Exception as exc:  # noqa: BLE001
            shot = {"error": repr(exc)}
        games = parse_game_lines(log)
        result_line = parse_result_line(log)
        saved_cfg = read_json(D_CONFIG)
        summary = StatsStore(D_STATS).summary()
        records = sorted(D_RECORDS.glob("*.json"), key=lambda p: (p.stat().st_mtime, p.name)) if D_RECORDS.exists() else []
        rec_docs: List[Dict[str, Any]] = []
        for p in records:
            try:
                doc = gamerecords.load_game(p)
                rec_docs.append({"name": p.name, "schema": doc.get("schema"), "index": (doc.get("record") or {}).get("index"), "mode": (doc.get("record") or {}).get("mode"), "result": (doc.get("record") or {}).get("result"), "status": (doc.get("record") or {}).get("status"), "my_color": (doc.get("record") or {}).get("my_color"), "moves_len": len(doc.get("moves") or []), "record_moves": (doc.get("record") or {}).get("moves"), "moves_clicked": (doc.get("record") or {}).get("moves_clicked"), "stones": list(stone_counts(doc.get("moves"))), "first_move": (doc.get("moves") or [None])[0], "last_move": (doc.get("moves") or [None])[-1]})
            except Exception as exc:  # noqa: BLE001
                rec_docs.append({"name": p.name, "error": repr(exc)})
        new_events = sorted(set(LOGS.glob("events_gui_*.jsonl")) - before_events, key=lambda p: p.stat().st_mtime)
        ev_counts: List[Dict[str, Any]] = []
        for i, p in enumerate(new_events, 1):
            counts: Dict[str, int] = {}
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    k = str(json.loads(line).get("event", "?"))
                    counts[k] = counts.get(k, 0) + 1
                except Exception:
                    pass
            dst = LOGS / f"rematch_qa_gui_events_g{i}.jsonl"
            try:
                shutil.copyfile(p, dst)
            except Exception:
                pass
            ev_counts.append({"src": p.name, "copy": dst.name, "counts": counts})

        recs_ok = len(rec_docs) == 2 and all("error" not in d for d in rec_docs)
        g1 = next((r for r in games if r.get("index") == 1), {})
        g2 = next((r for r in games if r.get("index") == 2), {})
        checks.update({
            "D_chrome_zero_before_start": before["chrome_before"] == 0,
            "D_start_running_buttons": immediate["running"] is True and immediate["btn_start"] == "disabled" and immediate["btn_stop"] == "normal",
            "D_finished_before_timeout": finished and not timed_out,
            "D_two_GAME_lines": len(games) == 2 and [r.get("index") for r in games] == [1, 2],
            "D_both_games_ended_win_selfplay": all(r.get("status") == "ended" and r.get("result") == "win" and r.get("error") is None and r.get("mode") == "browser-selfplay" and r.get("opponent") == "DummyD" for r in games),
            # 首局颜色由服务器分配（实测浏览器建房方可能执黑也可能执白）；rematch 后双方必须换色。
            "D_colors_swapped_between_games": g1.get("my_color") in ("black", "white") and g2.get("my_color") in ("black", "white") and g1.get("my_color") != g2.get("my_color"),
            "D_status_shows_game_1_of_2": any("第 1/2 局" in t["status"] for t in transitions),
            "D_status_shows_game_2_of_2": any("第 2/2 局" in t["status"] for t in transitions),
            "D_final_status_ended_2_of_2": status.startswith("已结束：") and "状态=ended" in status and "第 2/2 局" in status and "胜者=RematchD" in status and "负者=DummyD" in status,
            "D_log_clicked_online_play_again": "rematch: clicked #online-play-again" in log,
            "D_log_new_game_started_after_game_restart": "rematch: new game started (status=playing" in log,
            "D_log_new_game_ready": "新一局已就绪：即将开始第 2/2 局" in log,
            "D_log_both_game_banners": "—— 第 1/2 局开始 ——" in log and "—— 第 2/2 局开始 ——" in log,
            "D_log_no_rematch_error": ("REMATCH_ERROR" not in log) and ("再来一局未成功" not in log) and ("ERROR " not in log) and ("出错：" not in log),
            "D_log_has_RESULT": isinstance(result_line, dict) and result_line.get("status") == "ended",
            "D_two_event_files": len([e for e in ev_counts if e["counts"].get("game_end", 0) >= 1]) >= 2,
            "D_two_records_saved": len(records) == 2 and recs_ok,
            "D_records_match_GAME": recs_ok and [d["index"] for d in rec_docs] == [1, 2] and all(d["schema"] == "gomoku-bot/game-record@1" and d["mode"] == "browser-selfplay" and d["result"] == "win" and d["status"] == "ended" and d["moves_len"] == d["record_moves"] and d["moves_len"] > 0 for d in rec_docs),
            "D_records_color_and_stones_consistent": recs_ok and rec_docs[0]["my_color"] == g1.get("my_color") and rec_docs[1]["my_color"] == g2.get("my_color") and rec_docs[0]["my_color"] != rec_docs[1]["my_color"] and all((d["stones"][0] if d["my_color"] == "black" else d["stones"][1]) == d["moves_clicked"] for d in rec_docs),
            "D_stats_panel_total_2_wins_2": summary.get("total") == 2 and summary.get("wins") == 2 and summary.get("losses") == 0 and "共 2 局" in panel and panel == format_stats_text(summary),
            "D_stats_black1_white1": summary.get("black", {}).get("games") == 1 and summary.get("white", {}).get("games") == 1 and summary.get("recent") == ["W", "W"],
            "D_config_saved_25_keys": isinstance(saved_cfg, dict) and len(saved_cfg) == 25 and set(saved_cfg.keys()) == set(DEFAULT_CONFIG.keys()),
            "D_config_values": isinstance(saved_cfg, dict) and saved_cfg.get("mode") == SELFPLAY_LABEL and saved_cfg.get("name") == "RematchD" and saved_cfg.get("opponent_name") == "DummyD" and saved_cfg.get("games") == 2 and saved_cfg.get("auto_rematch") is True and saved_cfg.get("stop_on_loss") is False and saved_cfg.get("time_ms") == 400 and saved_cfg.get("max_moves") == 80 and abs(saved_cfg.get("delay_min", -1) - 0.2) < 1e-9 and abs(saved_cfg.get("delay_max", -1) - 0.5) < 1e-9 and saved_cfg.get("hint_only") is False and abs(saved_cfg.get("cf_wait", -1) - 45.0) < 1e-9,
            "D_buttons_restored_and_worker_exited": final["running"] is False and final["btn_start"] == "normal" and final["btn_stop"] == "disabled" and final["worker_alive"] is False,
            "D_no_error_dialogs": not any(k in ("showerror",) for k, _ in dialogs),
        })
        evidence.update({
            "immediate_after_start": immediate, "finished": finished, "timed_out": timed_out, "total_s": round(total, 2),
            "final": final, "status_transitions": transitions, "stats_panel": panel, "stats_summary": summary,
            "game_records_from_log": games, "result_line": result_line, "records": rec_docs, "records_dir": str(D_RECORDS),
            "saved_config": saved_cfg, "event_files": ev_counts, "screenshot": shot, "dialogs": dialogs,
            "log_line_count": len([ln for ln in log.splitlines() if ln.strip()]),
            "log_key_lines": [ln for ln in log.splitlines() if any(k in ln for k in ("rematch", "新一局", "第 1/2 局", "第 2/2 局", "GAME ", "RESULT ", "对局记录已保存", "单人人机", "browser-selfplay", "DummyD", "joined", "开始：", "连续对局"))][:80],
            "log_tail": [ln for ln in log.splitlines() if ln.strip()][-25:],
        })
    except Exception:  # noqa: BLE001
        error = traceback.format_exc()
        print(error, flush=True)
    finally:
        try:
            if g is not None:
                g.stop_event.set()
        except Exception:
            pass
        try:
            if root is not None:
                root.destroy()
        except Exception:
            pass
        try:
            gui_mod.load_config = originals["load_config"]  # type: ignore[assignment]
            gui_mod.save_config = originals["save_config"]  # type: ignore[assignment]
            gui_mod.DEFAULT_STATS_PATH = originals["DEFAULT_STATS_PATH"]  # type: ignore[assignment]
            gui_mod.ROOT = originals["ROOT"]  # type: ignore[assignment]
            gamerecords.RECORDS_DIR = originals["RECORDS_DIR"]  # type: ignore[assignment]
            for n, fn in originals["msg"].items():
                setattr(gui_mod.messagebox, n, fn)
        except Exception:
            pass
    time.sleep(1.0)
    after = {"ended_at": now_iso(), "chrome_after": chrome_count(), "real_root_config": file_meta(REAL_ROOT_CONFIG), "real_history": file_meta(REAL_HISTORY), "real_records_dir": dir_meta(REAL_RECORDS_DIR), "files": {n: file_meta(ROOT / n) for n in before["files"]}}
    checks["D_chrome_zero_after_finish"] = after["chrome_after"] == 0
    checks["D_source_files_unchanged"] = all(before["files"][n]["sha256"] == after["files"][n]["sha256"] for n in before["files"])
    checks["D_real_root_gui_config_unchanged"] = before["real_root_config"]["sha256"] == after["real_root_config"]["sha256"] and before["real_root_config"]["exists"] == after["real_root_config"]["exists"]
    checks["D_real_history_and_games_records_untouched"] = before["real_history"]["sha256"] == after["real_history"]["sha256"] and before["real_history"]["exists"] == after["real_history"]["exists"] and before["real_records_dir"]["exists"] == after["real_records_dir"]["exists"] and before["real_records_dir"]["entries"] == after["real_records_dir"]["entries"]
    checks["D_harness_completed_without_exception"] = not error
    failed = [k for k, v in checks.items() if not v]
    result = {"scenario": "D_gui_browser_selfplay_two_games", "status": "PASS" if not failed else "FAIL", "checks": checks, "failed": failed, "meta": {"before": before, "after": after, "error": error}, "evidence": evidence}
    D_RESULTS.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return result


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Online rematch acceptance: scenario C (opponent-first accept) and D (GUI browser selfplay 2 games)")
    p.add_argument("--only", choices=["c", "d", "all"], default="all")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--timeout", type=float, default=260.0)
    a = p.parse_args(argv)
    rc = 0
    if a.only in ("c", "all"):
        print("=== scenario C: opponent-initiated rematch ===", flush=True)
        r = run_scenario_c(timeout=a.timeout)
        print("C_EXIT_CODE=%r ELAPSED=%ss ERROR=%s" % (r["exit_code"], r["elapsed_s"], "yes" if r["error"] else "no"), flush=True)
        print("C_STATE=" + json.dumps(r["state"], ensure_ascii=False, default=str)[:800], flush=True)
        if r["exit_code"] != 0 or r["error"]:
            rc = 1
    if a.only in ("d", "all"):
        print("=== scenario D: GUI browser-selfplay 2 games ===", flush=True)
        r = run_scenario_d(timeout=a.timeout)
        for k, v in r["checks"].items():
            if not v:
                print("  FAIL check:", k)
        print("D_CHECKS=%d/%d STATUS=%s" % (sum(1 for v in r["checks"].values() if v), len(r["checks"]), r["status"]), flush=True)
        if r["status"] != "PASS":
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
