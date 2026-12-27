"""Tkinter desktop GUI for gomoku-bot.

Run:  python -m gomoku_bot.gui
or double-click the launcher .bat in the project root.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any, Dict, Optional

from .board import BLACK, EMPTY, WHITE
from .controller import BotController
from .gui_config import load_config, save_config, validate_config
from .headless_site import HeadlessSite

ROOT = Path(__file__).resolve().parent.parent

MODES = {
    "浏览器·单人人机对战": "browser-single",
    "浏览器·公开匹配（游客）": "browser-public",
    "浏览器·私人房开房": "browser-host",
    "浏览器·加入私人房": "browser-join",
    "浏览器·自测（私人房）": "browser-selfplay",
    "无浏览器·公开匹配（游客）": "public",
    "无浏览器·自测（私人房）": "selfplay",
    "无浏览器·私人房开房": "host",
    "无浏览器·加入私人房": "join",
}


class QueueHandler(logging.Handler):
    def __init__(self, q: "queue.Queue[tuple]"):
        super().__init__()
        self.q = q
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.q.put(("log", self.format(record)))
        except Exception:
            pass


class GomokuGui:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("五子棋自动机器人 v0.1")
        self.root.geometry("1080x760")
        self.root.minsize(980, 680)
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: Optional[threading.Thread] = None
        self.running = False
        self._last_board_key: Any = None

        self.cfg = load_config()
        self._build_vars()
        self._build_ui()
        self._setup_logging()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_queue)

    # ------------------------------------------------------------- variables
    def _build_vars(self) -> None:
        cfg = self.cfg
        mode = cfg.get("mode", "浏览器·公开匹配（游客）")
        if mode not in MODES:
            # Unknown/corrupt mode: never silently fall back to public matchmaking.
            mode = "无浏览器·自测（私人房）"
        seed = cfg.get("delay_seed")
        self.v_mode = tk.StringVar(value=mode)
        self.v_name = tk.StringVar(value=str(cfg.get("name", "MyBot")))
        self.v_opponent = tk.StringVar(value=str(cfg.get("opponent_name", "Dummy")))
        self.v_time = tk.StringVar(value=str(cfg.get("time_ms", 1500)))
        self.v_threads = tk.StringVar(value=str(cfg.get("threads", 2)))
        self.v_strength = tk.StringVar(value=str(cfg.get("strength", 100)))
        self.v_delay_min = tk.StringVar(value=str(cfg.get("delay_min", 0.8)))
        self.v_delay_max = tk.StringVar(value=str(cfg.get("delay_max", 2.5)))
        self.v_seed = tk.StringVar(value="" if seed is None else str(seed))
        self.v_max_moves = tk.StringVar(value=str(cfg.get("max_moves", 100)))
        self.v_difficulty = tk.StringVar(value=str(cfg.get("single_difficulty", "extreme")))
        self.v_side = tk.StringVar(value=str(cfg.get("single_side", "black")))
        self.v_invite = tk.StringVar(value=str(cfg.get("invite", "")))
        self.v_cf_wait = tk.StringVar(value=str(cfg.get("cf_wait", 45)))
        self.v_status = tk.StringVar(value="空闲")

    # -------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        top = ttk.Frame(self.root, padding=(10, 8))
        top.pack(fill="x")
        ttk.Label(top, text="模式").pack(side="left")
        self.mode_box = ttk.Combobox(top, textvariable=self.v_mode, values=list(MODES), state="readonly", width=28)
        self.mode_box.pack(side="left", padx=(6, 14))
        self.btn_start = ttk.Button(top, text="▶ 开始", command=self._on_start)
        self.btn_start.pack(side="left", padx=4)
        self.btn_stop = ttk.Button(top, text="■ 停止", command=self._on_stop, state="disabled")
        self.btn_stop.pack(side="left", padx=4)
        ttk.Button(top, text="清空日志", command=self._clear_log).pack(side="left", padx=4)
        ttk.Button(top, text="登录账号", command=self._on_login).pack(side="left", padx=4)
        ttk.Label(top, textvariable=self.v_status, foreground="#0b5394").pack(side="right")

        body = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="设置", padding=8)
        left.pack(side="left", fill="y", padx=(0, 8))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        rows = [
            ("昵称", self.v_name), ("脚本对手名", self.v_opponent),
            ("思考时间 ms", self.v_time), ("线程数", self.v_threads),
            ("强度 0-100", self.v_strength), ("延迟最小 s", self.v_delay_min),
            ("延迟最大 s", self.v_delay_max), ("随机种子", self.v_seed),
            ("最多手数", self.v_max_moves), ("CF 等待 s", self.v_cf_wait),
        ]
        for i, (label, var) in enumerate(rows):
            ttk.Label(left, text=label).grid(row=i, column=0, sticky="w", pady=3)
            ttk.Entry(left, textvariable=var, width=18).grid(row=i, column=1, sticky="we", pady=3, padx=(8, 0))
        r = len(rows)
        ttk.Label(left, text="人机难度").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(left, textvariable=self.v_difficulty, values=["easy", "medium", "hard", "extreme"],
                     state="readonly", width=16).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        r += 1
        ttk.Label(left, text="先后手").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(left, textvariable=self.v_side, values=["black", "white"],
                     state="readonly", width=16).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        r += 1
        ttk.Label(left, text="邀请链接").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(left, textvariable=self.v_invite, width=18).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        ttk.Button(left, text="复制", width=5, command=self._copy_invite).grid(row=r, column=2, sticky="w", pady=3, padx=(4, 0))
        hint = (
            "提示：\n"
            "• 浏览器模式会弹出真实 Chrome 窗口，可在窗口里看棋盘和落子。\n"
            "• 遇到 Cloudflare 验证页，请在 Chrome 里手动点一下勾选框。\n"
            "• 想用登录账号打人机：先点上方【登录账号】，在弹出的 Chrome 里登录一次并关闭窗口，再点开始。\n"
            "• 延迟 min/max 是每手从轮到我到点击的总秒数范围，思考时间算在内。\n"
            "• 公开匹配会打真人，注意平台条款风险；自测/私人房不碰陌生人。"
        )
        ttk.Label(left, text=hint, wraplength=285, justify="left", foreground="#555").grid(
            row=r + 1, column=0, columnspan=3, sticky="w", pady=(12, 0)
        )

        board_frame = ttk.LabelFrame(right, text="实时棋盘", padding=6)
        board_frame.pack(fill="x")
        self.canvas = tk.Canvas(board_frame, width=420, height=420, bg="#dcb35c", highlightthickness=0)
        self.canvas.pack()
        self._draw_board(None)

        log_frame = ttk.LabelFrame(right, text="日志", padding=6)
        log_frame.pack(fill="both", expand=True, pady=(8, 0))
        self.log_text = scrolledtext.ScrolledText(log_frame, height=14, state="disabled", wrap="word", font=("Consolas", 9))
        self.log_text.pack(fill="both", expand=True)

    def _setup_logging(self) -> None:
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        for h in list(root_logger.handlers):
            root_logger.removeHandler(h)
        root_logger.addHandler(QueueHandler(self.q))

    # ---------------------------------------------------------------- board
    def _draw_board(self, board, last_move=None) -> None:
        c = self.canvas
        c.delete("all")
        size = 420
        margin = 24
        step = (size - 2 * margin) / 14.0

        def pt(row: int, col: int):
            return margin + col * step, margin + row * step

        for i in range(15):
            x0, y0 = pt(i, 0)
            x1, y1 = pt(i, 14)
            c.create_line(x0, y0, x1, y1, fill="#5b3a1a")
            x0, y0 = pt(0, i)
            x1, y1 = pt(14, i)
            c.create_line(x0, y0, x1, y1, fill="#5b3a1a")
        for r, cc in ((3, 3), (3, 11), (7, 7), (11, 3), (11, 11)):
            x, y = pt(r, cc)
            c.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#5b3a1a", outline="")
        if board:
            radius = step * 0.42
            for r in range(15):
                for col in range(15):
                    stone = int(board[r][col]) if r < len(board) and col < len(board[r]) else 0
                    if stone not in (BLACK, WHITE):
                        continue
                    x, y = pt(r, col)
                    fill = "#111111" if stone == BLACK else "#f5f5f5"
                    outline = "#000000"
                    c.create_oval(x - radius, y - radius, x + radius, y + radius, fill=fill, outline=outline, width=1)
            if last_move:
                try:
                    lr, lc = int(last_move["row"]), int(last_move["col"])
                    x, y = pt(lr, lc)
                    c.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#e53935", outline="")
                except Exception:
                    pass
        c.create_text(size - 6, 10, text="15×15", anchor="ne", fill="#5b3a1a", font=("Arial", 8))

    # ----------------------------------------------------------------- log
    def _log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _copy_invite(self) -> None:
        url = self.v_invite.get().strip()
        if not url:
            self._log("没有邀请链接可复制")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(url)
            self.root.update_idletasks()
            self._log("已复制邀请链接到剪贴板")
        except Exception as exc:
            self._log(f"复制失败：{exc}")

    # ------------------------------------------------------------- actions
    def _on_start(self) -> None:
        if self.running:
            return
        try:
            cfg = self._read_config()
        except ValueError as exc:
            messagebox.showerror("参数错误", str(exc))
            return
        try:
            save_config(cfg)
        except Exception as exc:
            self._log(f"保存配置失败（忽略）：{exc}")
        worker_cfg = dict(cfg)
        worker_cfg["mode"] = MODES[cfg["mode"]]
        self.stop_event.clear()
        self.running = True
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.v_status.set("运行中…")
        self._log("=" * 60)
        self._log(f"开始：{cfg['mode']}  昵称={cfg['name']}")
        self.worker = threading.Thread(target=self._worker, args=(worker_cfg,), daemon=True)
        self.worker.start()

    def _on_stop(self) -> None:
        if self.running:
            self.stop_event.set()
            self.v_status.set("正在停止…")
            self._log("已请求停止，等待当前操作结束…")

    def _on_close(self) -> None:
        self.stop_event.set()
        self.root.destroy()

    def _on_login(self) -> None:
        """Open the bot's persistent Chrome profile so the user can log in once."""
        if self.running:
            self._log("正在运行中：请先点“停止”，再打开登录窗口")
            return
        try:
            from .single_site import _default_executable

            exe = _default_executable() or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            profile = ROOT / "profiles" / "browser_single"
            profile.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [exe, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                 "--new-window", "https://www.gomoku.com/zh-cn/single-player/"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._log("已打开登录窗口：请在 Chrome 右上角点“登录”，登录 gomoku.com 账号；登录成功后关闭该 Chrome 窗口，再点“开始”。以后会自动记住这个账号。")
        except Exception as exc:
            self._log(f"打开登录窗口失败：{exc}")

    def _read_config(self) -> Dict[str, Any]:
        def as_int(name: str, var: tk.StringVar) -> int:
            try:
                return int(var.get().strip())
            except ValueError:
                raise ValueError(f"{name} 必须是整数")

        def as_float(name: str, var: tk.StringVar) -> float:
            try:
                return float(var.get().strip())
            except ValueError:
                raise ValueError(f"{name} 必须是数字")

        mode_label = self.v_mode.get()
        if mode_label not in MODES:
            raise ValueError("未知模式")
        raw: Dict[str, Any] = {
            "mode": mode_label,
            "name": self.v_name.get().strip() or "MyBot",
            "opponent_name": self.v_opponent.get().strip() or "Dummy",
            "time_ms": as_int("思考时间", self.v_time),
            "threads": as_int("线程数", self.v_threads),
            "strength": as_int("强度", self.v_strength),
            "delay_min": as_float("延迟最小", self.v_delay_min),
            "delay_max": as_float("延迟最大", self.v_delay_max),
            "max_moves": as_int("最多手数", self.v_max_moves),
            "cf_wait": as_float("CF等待", self.v_cf_wait),
            "invite": self.v_invite.get().strip(),
            "single_difficulty": self.v_difficulty.get().strip(),
            "single_side": self.v_side.get().strip(),
        }
        seed_txt = self.v_seed.get().strip()
        if seed_txt:
            try:
                raw["delay_seed"] = int(seed_txt)
            except ValueError:
                raise ValueError("随机种子必须是整数")
        else:
            raw["delay_seed"] = None
        cfg = validate_config(raw)
        if cfg["mode"] in ("浏览器·加入私人房", "无浏览器·加入私人房") and not cfg["invite"]:
            raise ValueError("加入私人房需要填写邀请链接")
        return cfg

    # -------------------------------------------------------------- worker
    def _worker(self, cfg: Dict[str, Any]) -> None:
        from .engine import RapfiEngine

        mode = cfg["mode"]
        is_browser = mode.startswith("browser-")
        engine = RapfiEngine(time_ms=cfg["time_ms"], threads=cfg["threads"], rule=0, strength=cfg["strength"])
        host = None
        guest = None
        browser_site = None
        opponent_thread: Optional[threading.Thread] = None
        try:
            engine.start()
            if mode == "browser-public":
                browser_site = self._open_browser_site(cfg, "browser_public")
                if not browser_site.join_as_guest(cfg["name"]):
                    raise RuntimeError(f"浏览器无法进入公开队列：{browser_site.last_error}")
                site_client = browser_site
            elif mode == "browser-single":
                browser_site = self._open_single_site(cfg)
                try:
                    ls = browser_site.login_state()
                    if ls.get("logged_in"):
                        logging.getLogger("gomoku_bot.gui").info(
                            "当前登录账号：%s", ls.get("username") or "已登录"
                        )
                    else:
                        logging.getLogger("gomoku_bot.gui").warning(
                            "当前 Chrome 配置未登录 gomoku.com，将以游客身份人机对战；要使用账号请先停止并点【登录账号】登录一次"
                        )
                except Exception:
                    pass
                if not browser_site.start_game(difficulty=cfg["single_difficulty"], side=cfg["single_side"]):
                    raise RuntimeError(f"无法开始单人人机对战：{getattr(browser_site, 'last_error', None)}")
                logging.getLogger("gomoku_bot.gui").info(
                    "单人人机对战已开始：difficulty=%s side=%s", cfg["single_difficulty"], cfg["single_side"]
                )
                site_client = browser_site
            elif mode == "browser-host":
                browser_site = self._open_browser_site(cfg, "browser_host")
                room = browser_site.create_private_room(cfg["name"])
                if not room or not room.get("invite_url"):
                    raise RuntimeError(f"浏览器无法创建私人房：{browser_site.last_error}")
                self.q.put(("invite", room["invite_url"]))
                site_client = browser_site
            elif mode == "browser-join":
                browser_site = self._open_browser_site(cfg, f"browser_join_{cfg['name']}")
                if not browser_site.join_private_room(cfg["invite"], cfg["name"]):
                    raise RuntimeError(f"浏览器无法加入私人房：{browser_site.last_error}")
                site_client = browser_site
            elif mode == "browser-selfplay":
                browser_site = self._open_browser_site(cfg, f"browser_selfplay_{cfg['name']}")
                room = browser_site.create_private_room(cfg["name"])
                if not room or not room.get("invite_url"):
                    raise RuntimeError(f"浏览器无法创建私人房：{browser_site.last_error}")
                self.q.put(("invite", room["invite_url"]))
                guest = self._make_headless(cfg["opponent_name"], "opponent")
                guest.join_room(invite_url=room["invite_url"], nickname=cfg["opponent_name"])
                opponent_thread = threading.Thread(target=self._scripted_opponent_loop, args=(guest,), daemon=True)
                opponent_thread.start()
                site_client = browser_site
            elif mode == "public":
                host = self._make_headless(cfg["name"], "public")
                host.join_public(cfg["name"])
                site_client = host
            elif mode == "selfplay":
                host = self._make_headless(cfg["name"], "host")
                room = host.create_room()
                self.q.put(("invite", room.get("inviteUrl") or ""))
                guest = self._make_headless(cfg["opponent_name"], "opponent")
                guest.join_room(invite_url=room["inviteUrl"], nickname=cfg["opponent_name"])
                opponent_thread = threading.Thread(target=self._scripted_opponent_loop, args=(guest,), daemon=True)
                opponent_thread.start()
                site_client = host
            elif mode == "host":
                host = self._make_headless(cfg["name"], "host")
                room = host.create_room()
                self.q.put(("invite", room.get("inviteUrl") or ""))
                site_client = host
            elif mode == "join":
                host = self._make_headless(cfg["name"], "guest")
                host.join_room(invite_url=cfg["invite"], nickname=cfg["name"])
                site_client = host
            else:
                raise RuntimeError(f"未知模式 {mode}")

            site_adapter = site_client if is_browser else HeadlessSite(site_client)
            controller = BotController(
                engine,
                site_adapter,
                time_ms=cfg["time_ms"],
                poll_interval=0.08,
                confirm_timeout=5.0,
                start_timeout=300.0,
                max_moves=cfg["max_moves"],
                delay_min=cfg["delay_min"],
                delay_max=cfg["delay_max"],
                delay_mode="uniform",
                delay_seed=cfg["delay_seed"],
                log_path=str(ROOT / "logs" / f"events_gui_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"),
                on_snapshot=lambda s: self.q.put(("snapshot", s)),
                should_stop=self.stop_event.is_set,
            )
            result = controller.run()
            final = None
            try:
                final = site_client.snapshot() if is_browser else site_client.state()
            except Exception:
                pass
            self.q.put(("done", result.to_dict(), self._summary(result, final, is_browser)))
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").exception("worker failed: %s", exc)
            self.q.put(("error", str(exc)))
        finally:
            self.stop_event.set()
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
            self.q.put(("finished",))

    def _make_headless(self, name: str, tag: str):
        from .headless import HeadlessClient

        log_dir = ROOT / "logs"
        log_dir.mkdir(exist_ok=True)
        return HeadlessClient(name, log_path=log_dir / f"headless_{tag}.log")

    def _open_browser_site(self, cfg: Dict[str, Any], profile_name: str):
        from .site import GomokuSite

        profile = ROOT / "profiles" / profile_name
        site = GomokuSite(headless=False, user_data_dir=str(profile), mode="auto")
        site.start()
        ok = site.open()
        if not ok:
            self.q.put(("log", f"浏览器页面未就绪：{site.last_error}；等待 Cloudflare（可在 Chrome 窗口里点勾选框）…"))
            deadline = time.monotonic() + float(cfg["cf_wait"])
            while not ok and time.monotonic() < deadline and not self.stop_event.is_set():
                time.sleep(1.0)
                try:
                    ok = site.wait_for_ready(timeout=min(5.0, max(1.0, deadline - time.monotonic())))
                except Exception:
                    ok = False
        if not ok:
            raise RuntimeError(f"浏览器页面未就绪：{site.last_error}")
        return site

    def _open_single_site(self, cfg: Dict[str, Any]):
        from .single_site import SinglePlayerSite

        profile = ROOT / "profiles" / "browser_single"
        site = SinglePlayerSite(headless=False, user_data_dir=str(profile), mode="auto")
        site.start()
        ok = site.open()
        if not ok:
            self.q.put(("log", f"单人页面未就绪：{getattr(site, 'last_error', None)}；等待 Cloudflare（可在 Chrome 窗口里点勾选框）…"))
            deadline = time.monotonic() + float(cfg["cf_wait"])
            while not ok and time.monotonic() < deadline and not self.stop_event.is_set():
                time.sleep(1.0)
                try:
                    ok = site.wait_for_ready(timeout=min(5.0, max(1.0, deadline - time.monotonic())))
                except Exception:
                    ok = False
        if not ok:
            raise RuntimeError(f"单人页面未就绪：{getattr(site, 'last_error', None)}")
        return site

    def _scripted_opponent_loop(self, client: Any) -> None:
        try:
            while not self.stop_event.is_set():
                st = client.state()
                if st.get("ended"):
                    return
                if st.get("gameActive") and st.get("yourTurn"):
                    board = st.get("board")
                    occupied = {(r, c) for r in range(15) for c in range(15) if board[r][c] != EMPTY}
                    if not occupied:
                        move = (7, 7)
                    else:
                        cells = sorted(((r, c) for r in range(15) for c in range(15)),
                                       key=lambda rc: abs(rc[0] - 7) + abs(rc[1] - 7))
                        move = next((rc for rc in cells if rc not in occupied), None)
                    if move is None:
                        return
                    client.move(move[0], move[1])
                time.sleep(0.05)
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").warning("scripted opponent stopped: %s", exc)

    def _summary(self, result: Any, final: Optional[Dict[str, Any]], is_browser: bool) -> str:
        winner = loser = rtype = None
        if isinstance(final, dict):
            res = (final.get("end_info") or final.get("result")) if is_browser else final.get("result")
            if isinstance(res, dict):
                winner, loser, rtype = res.get("winner"), res.get("loser"), res.get("type")
        parts = [f"状态={result.status}"]
        if result.error:
            parts.append(f"错误={result.error}")
        if winner:
            parts.append(f"胜者={winner}")
        if loser:
            parts.append(f"负者={loser}")
        if rtype:
            parts.append(f"类型={rtype}")
        parts.append(f"点击={result.moves_clicked}手")
        parts.append(f"耗时={result.elapsed_s:.1f}s")
        return "  ".join(parts)

    # --------------------------------------------------------------- polling
    def _poll_queue(self) -> None:
        try:
            for _ in range(300):
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._log(item[1])
                elif kind == "snapshot":
                    snap = item[1]
                    board = snap.get("board")
                    moves = snap.get("moves") or []
                    last = snap.get("last_move")
                    if not last and moves:
                        try:
                            last = {"row": moves[-1][0], "col": moves[-1][1]}
                        except Exception:
                            last = None
                    key = (str(board), len(moves), (last or {}).get("row"), (last or {}).get("col"))
                    if key != self._last_board_key:
                        self._last_board_key = key
                        self._draw_board(board, last)
                    if snap.get("in_game") and not self.stop_event.is_set():
                        color = snap.get("my_color")
                        turn = "轮到我" if snap.get("my_turn") else "等对手"
                        self.v_status.set(f"运行中 · 我={color} · {turn}")
                elif kind == "invite":
                    if item[1]:
                        self.v_invite.set(item[1])
                        try:
                            self.root.clipboard_clear()
                            self.root.clipboard_append(item[1])
                            self._log("邀请链接已自动复制到剪贴板")
                        except Exception:
                            pass
                elif kind == "done":
                    self._log("RESULT " + str(item[1]))
                    self.v_status.set("已结束：" + str(item[2]))
                elif kind == "error":
                    self._log("ERROR " + str(item[1]))
                    self.v_status.set("出错：" + str(item[1])[:60])
                elif kind == "finished":
                    self.running = False
                    self.btn_start.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)


def main() -> None:
    root = tk.Tk()
    try:
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
    except Exception:
        pass
    GomokuGui(root)
    root.mainloop()


if __name__ == "__main__":
    main()
