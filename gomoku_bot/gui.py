"""Tkinter desktop GUI for gomoku-bot.

Run:  python -m gomoku_bot.gui
or double-click the launcher .bat in the project root.

P0 功能（连续对局 / 战绩面板 / 账号配置管理）：
- 设置区新增「连续局数」「自动再来一局」「输一局就停」「账号配置」与「清除登录」；
- 棋盘下方新增「战绩」面板（来自 ``games/history.jsonl``，每局结束自动刷新，可重置）；
- worker 用 :class:`gomoku_bot.session.SeriesRunner` 记录每局并决定是否续局：
  browser-single 用 ``restart``；无浏览器私人房用 ``HeadlessClient.rematch``；
  浏览器在线私人房用 ``GomokuSite.rematch``（缺失时安全中止续局）；公开匹配不续局；
- ``main()`` 用本机回环端口独占绑定实现单实例；退出时释放。
"""

from __future__ import annotations

import json
import logging
import queue
import re
import subprocess
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk
from typing import Any, Dict, Optional, Tuple

from .board import BLACK, EMPTY, WHITE
from .controller import BotController
from .gui_config import load_config, save_config, validate_config
from .headless_site import HeadlessSite
from .profiles import (
    DEFAULT_PROFILE,
    acquire_gui_lock,
    clear_profile,
    list_profiles,
    profile_busy,
    profile_path,
    release_gui_lock,
)
from .session import SeriesRunner
from .stats import DEFAULT_STATS_PATH, StatsStore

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

#: 账号配置被占用 / Chrome 启动异常时给用户看的中文提示。
PROFILE_BUSY_MESSAGE = (
    "Chrome 配置目录正被占用或已关闭：请先关闭其他机器人窗口/登录窗口，或换一个账号配置"
)

#: 各模式的「再来一局」方式。
_SINGLE_MODE = "browser-single"
_BROWSER_REMATCH_MODES = ("browser-host", "browser-join", "browser-selfplay")
_HEADLESS_REMATCH_MODES = ("selfplay", "host", "join")
_PUBLIC_MODES = ("public", "browser-public")


# --------------------------------------------------------------------------- #
# 纯函数：战绩文本 / 错误翻译
# --------------------------------------------------------------------------- #
def _shorten(text: str, limit: int = 200) -> str:
    """把多行英文异常压成一行并截断，便于放进中文提示里当原始信息。"""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(flat) > limit:
        return flat[: limit - 1] + "…"
    return flat


def format_stats_text(summary: Optional[Dict[str, Any]]) -> str:
    """把 :meth:`StatsStore.summary` 的 dict 格式化成一行中文战绩文本。

    示例::

        共 12 局 | 胜 8 负 3 和 1 | 胜率 66.7% | 当前连胜 3 | 最佳 5 | 执黑 6-2 | 执白 2-1 | 平均 32.5 手 / 41.2s

    * 胜率 = wins / (wins + losses + draws)，保留一位小数；
    * streak > 0 显示「当前连胜 n」，< 0 显示「当前连败 n」，= 0 显示「当前连胜 0」；
    * 执黑/执白为「胜-负」；
    * 只有在 unknown > 0 时才追加「未知 n」（和棋已计入「和」）。
    传入 None、缺键或类型异常时按 0 处理，绝不抛异常（面板不能因历史文件损坏而崩）。
    """

    def _int(value: Any) -> int:
        if isinstance(value, bool):
            return 0
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    def _float(value: Any) -> float:
        if isinstance(value, bool):
            return 0.0
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0.0
        if number != number or number in (float("inf"), float("-inf")):
            return 0.0
        return number

    data = summary if isinstance(summary, dict) else {}
    total = _int(data.get("total", 0))
    wins = _int(data.get("wins", 0))
    losses = _int(data.get("losses", 0))
    draws = _int(data.get("draws", 0))
    unknown = _int(data.get("unknown", 0))
    win_rate = _float(data.get("win_rate", 0.0))
    streak = _int(data.get("streak", 0))
    best = _int(data.get("best_streak", 0))
    black = data.get("black") if isinstance(data.get("black"), dict) else {}
    white = data.get("white") if isinstance(data.get("white"), dict) else {}
    avg_moves = _float(data.get("avg_moves", 0.0))
    avg_duration = _float(data.get("avg_duration_s", 0.0))

    if streak > 0:
        streak_text = f"当前连胜 {streak}"
    elif streak < 0:
        streak_text = f"当前连败 {-streak}"
    else:
        streak_text = "当前连胜 0"

    parts = [
        f"共 {total} 局",
        f"胜 {wins} 负 {losses} 和 {draws}",
    ]
    if unknown > 0:
        parts.append(f"未知 {unknown}")
    parts.extend(
        [
            f"胜率 {win_rate * 100:.1f}%",
            streak_text,
            f"最佳 {best}",
            f"执黑 {_int(black.get('wins', 0))}-{_int(black.get('losses', 0))}",
            f"执白 {_int(white.get('wins', 0))}-{_int(white.get('losses', 0))}",
            f"平均 {avg_moves:.1f} 手 / {avg_duration:.1f}s",
        ]
    )
    return " | ".join(parts)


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
        self._current_game_idx = 0
        self._series_total = 1

        self.cfg = load_config()
        # 战绩存储：默认 games/history.jsonl（与 CLI 共用同一份历史）。
        self.stats = StatsStore(DEFAULT_STATS_PATH)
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
        # P0：连续对局 / 账号配置 / 战绩。
        self.v_games = tk.StringVar(value=str(cfg.get("games", 1)))
        self.v_auto_rematch = tk.BooleanVar(value=bool(cfg.get("auto_rematch", True)))
        self.v_stop_on_loss = tk.BooleanVar(value=bool(cfg.get("stop_on_loss", False)))
        profile = str(cfg.get("profile") or DEFAULT_PROFILE)
        self.v_profile = tk.StringVar(value=profile)
        self.v_stats_text = tk.StringVar(value=self._initial_stats_text())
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

        # ---- P0：连续对局与账号配置 ----
        r += 1
        ttk.Label(left, text="连续局数").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(left, textvariable=self.v_games, width=18).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        r += 1
        ttk.Checkbutton(left, text="自动再来一局", variable=self.v_auto_rematch).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=2
        )
        r += 1
        ttk.Checkbutton(left, text="输一局就停", variable=self.v_stop_on_loss).grid(
            row=r, column=0, columnspan=3, sticky="w", pady=2
        )
        r += 1
        ttk.Label(left, text="账号配置").grid(row=r, column=0, sticky="w", pady=3)
        profile_values = list_profiles(ROOT)
        current_profile = self.v_profile.get().strip()
        if current_profile and current_profile not in profile_values:
            profile_values = sorted(set(profile_values) | {current_profile})
        self.profile_box = ttk.Combobox(left, textvariable=self.v_profile, values=profile_values,
                                        state="readonly", width=16)
        self.profile_box.grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        ttk.Button(left, text="清除登录", width=8, command=self._on_clear_profile).grid(
            row=r, column=2, sticky="w", pady=3, padx=(4, 0)
        )

        hint = (
            "提示：\n"
            "• 浏览器模式会弹出真实 Chrome 窗口，可在窗口里看棋盘和落子。\n"
            "• 遇到 Cloudflare 验证页，请在 Chrome 里手动点一下勾选框。\n"
            "• 想用登录账号打人机：先选好【账号配置】并点上方【登录账号】，在弹出的 Chrome 里登录一次并关闭窗口，再点开始。\n"
            "• 连续局数 >1 且勾选【自动再来一局】时，一局结束后自动开下一局（公开匹配不续局）；勾选【输一局就停】则输棋后不再续局。\n"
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

        stats_frame = ttk.LabelFrame(right, text="战绩", padding=(8, 4))
        stats_frame.pack(fill="x", pady=(8, 0))
        self.btn_reset_stats = ttk.Button(stats_frame, text="重置战绩", command=self._on_reset_stats)
        self.btn_reset_stats.pack(side="right", padx=(8, 0))
        self.lbl_stats = ttk.Label(stats_frame, textvariable=self.v_stats_text, justify="left", anchor="w",
                                   foreground="#0b5394", wraplength=560)
        self.lbl_stats.pack(side="left", fill="x", expand=True)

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

    # --------------------------------------------------------------- stats
    def _initial_stats_text(self) -> str:
        """启动时从 StatsStore 读取历史战绩；历史文件损坏也不能让 GUI 起不来。"""
        try:
            return format_stats_text(self.stats.summary())
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").warning("读取战绩失败：%s", exc)
            return f"战绩读取失败：{exc}"

    def _refresh_stats_text(self) -> str:
        """重新从磁盘汇总战绩并刷新面板，返回最新文本。"""
        try:
            text = format_stats_text(self.stats.summary())
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").warning("读取战绩失败：%s", exc)
            text = f"战绩读取失败：{exc}"
        try:
            self.v_stats_text.set(text)
        except Exception:
            pass
        return text

    def _on_reset_stats(self) -> None:
        if self.running:
            self._log("正在运行中：请先点“停止”，再重置战绩")
            return
        try:
            confirmed = messagebox.askyesno(
                "重置战绩",
                "确定要清空全部历史战绩吗？\n将删除 games/history.jsonl，操作无法恢复。",
                parent=self.root,
            )
        except Exception:
            confirmed = False
        if not confirmed:
            return
        try:
            self.stats.reset()
        except Exception as exc:
            messagebox.showerror("重置战绩失败", f"清空战绩失败：{exc}", parent=self.root)
            self._log(f"重置战绩失败：{exc}")
            return
        text = self._refresh_stats_text()
        self._log("战绩已重置：" + text)

    # ------------------------------------------------------------- profiles
    def _refresh_profiles(self) -> None:
        """重新扫描 profiles/ 目录并刷新账号配置下拉框（保留当前选择）。"""
        try:
            current = (self.v_profile.get() or "").strip()
        except Exception:
            current = ""
        values = list_profiles(ROOT)
        if current and current not in values:
            values = sorted(set(values) | {current})
        try:
            self.profile_box.configure(values=values)
        except Exception:
            pass

    def _on_clear_profile(self) -> None:
        """删除所选账号配置目录（Cookie/缓存），下次需要重新登录。"""
        if self.running:
            self._log("正在运行中：请先点“停止”，再清除登录")
            return
        name = (self.v_profile.get() or "").strip()
        try:
            path = profile_path(name, ROOT)
        except ValueError as exc:
            messagebox.showerror("账号配置", str(exc), parent=self.root)
            return
        try:
            exists = path.exists()
        except OSError:
            exists = False
        if not exists:
            self._log(f"账号配置“{name}”还没有登录数据（目录不存在），无需清除")
            self._refresh_profiles()
            return
        if profile_busy(name, ROOT):
            messagebox.showwarning(
                "账号配置正被占用",
                f"账号配置“{name}”正被 Chrome 占用：\n请先关闭使用它的 Chrome 窗口/机器人窗口，再清除登录。",
                parent=self.root,
            )
            return
        try:
            confirmed = messagebox.askyesno(
                "清除登录",
                f"确定要清除账号配置“{name}”的全部登录数据吗？\n（Cookie、缓存都会删除，下次需要重新登录）",
                parent=self.root,
            )
        except Exception:
            confirmed = False
        if not confirmed:
            return
        try:
            removed = clear_profile(name, ROOT)
        except (RuntimeError, ValueError) as exc:
            messagebox.showerror("清除登录失败", str(exc), parent=self.root)
            self._log(f"清除登录失败：{exc}")
            return
        self._refresh_profiles()
        if removed:
            self._log(f"已清除账号配置“{name}”的登录数据：请关闭可能残留的 Chrome 窗口，然后重新点【登录账号】登录。")
        else:
            self._log(f"账号配置“{name}”目录不存在，无需清除")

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
        self._current_game_idx = 0
        self._series_total = int(cfg.get("games", 1) or 1)
        self.btn_start.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self.v_status.set("运行中…")
        self._log("=" * 60)
        self._log(f"开始：{cfg['mode']}  昵称={cfg['name']}")
        self._log(
            f"连续对局：共 {cfg['games']} 局；自动再来一局={'开' if cfg.get('auto_rematch') else '关'}；"
            f"输一局就停={'开' if cfg.get('stop_on_loss') else '关'}；"
            f"账号配置={cfg.get('profile') or DEFAULT_PROFILE}"
        )
        self._refresh_stats_text()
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
        """Open the selected account profile's persistent Chrome so the user can log in once."""
        if self.running:
            self._log("正在运行中：请先点“停止”，再打开登录窗口")
            return
        name = (self.v_profile.get() or "").strip() or DEFAULT_PROFILE
        try:
            profile = profile_path(name, ROOT)
        except ValueError as exc:
            messagebox.showerror("账号配置", str(exc), parent=self.root)
            return
        if profile_busy(name, ROOT):
            self._log(f"账号配置“{name}”正被 Chrome 占用：请先关闭使用它的 Chrome/机器人窗口，或换一个账号配置。")
            try:
                messagebox.showwarning(
                    "账号配置正被占用",
                    f"账号配置“{name}”正被 Chrome 占用：\n请先关闭使用它的 Chrome 窗口/机器人窗口，或换一个账号配置。",
                    parent=self.root,
                )
            except Exception:
                pass
            return
        try:
            from .single_site import _default_executable

            exe = _default_executable() or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            profile.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [exe, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
                 "--new-window", "https://www.gomoku.com/zh-cn/single-player/"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            self._refresh_profiles()
            self._log(
                f"已打开登录窗口（账号配置：{name}）：请在 Chrome 右上角点“登录”，登录 gomoku.com 账号；"
                "登录成功后关闭该 Chrome 窗口，再点“开始”。以后会自动记住这个账号。"
            )
        except Exception as exc:
            friendly = self._friendly_error(exc, {"mode": _SINGLE_MODE, "profile": name})
            self._log(f"打开登录窗口失败：{friendly}")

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
            # P0：连续对局 / 账号配置
            "games": as_int("连续局数", self.v_games),
            "auto_rematch": bool(self.v_auto_rematch.get()),
            "stop_on_loss": bool(self.v_stop_on_loss.get()),
            "profile": self.v_profile.get().strip(),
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

    # ------------------------------------------------------------- errors
    def _friendly_error(self, exc: BaseException, cfg: Optional[Dict[str, Any]] = None) -> str:
        """把英文 Playwright/Chrome 异常翻译成可操作的中文提示；其他错误原样返回。"""
        raw = str(exc) or exc.__class__.__name__
        low = raw.lower()
        if raw.startswith(PROFILE_BUSY_MESSAGE):
            return raw  # 已经翻译过（例如 _open_single_site 里先转了一次），不要重复套娃
        busy_markers = (
            "user data directory is already in use",
            "processsingleton",
            "singletonlock",
            "failed to create a processsingleton",
            "lockfile",
            "already in use",
            "already in use by another",
        )
        if any(marker in low for marker in busy_markers):
            return f"{PROFILE_BUSY_MESSAGE}（原始信息：{_shorten(raw)}）"
        mode = str((cfg or {}).get("mode") or "")
        if mode.startswith("browser-"):
            name = str((cfg or {}).get("profile") or DEFAULT_PROFILE)
            try:
                if profile_busy(name, ROOT):
                    return f"{PROFILE_BUSY_MESSAGE}（原始信息：{_shorten(raw)}）"
            except Exception:
                pass
        # 只有浏览器模式（或异常本身明显来自 Playwright/Chromium）才套浏览器类中文提示；
        # 无浏览器协议（headless）的英文异常原样返回，避免张冠李戴。
        browser_ctx = mode.startswith("browser-") or any(
            marker in low for marker in ("playwright", "connect_over_cdp", "browsertype", "target page, context or browser")
        )
        closed_markers = (
            "target page, context or browser has been closed",
            "target closed",
            "browser has been closed",
            "browser closed",
            "connection closed",
            "has been closed",
            "targetclosederror",
        )
        if browser_ctx and any(marker in low for marker in closed_markers):
            return (
                "Chrome 浏览器窗口已被关闭或启动失败：请重试，并在运行期间不要关闭弹出的 Chrome 窗口。"
                f"（原始信息：{_shorten(raw)}）"
            )
        missing_markers = (
            "executable doesn't exist",
            "no such file or directory",
            "cannot find the file",
            "enoent",
        )
        if browser_ctx and any(marker in low for marker in missing_markers):
            return (
                "找不到 Chrome/Edge 浏览器：请先安装 Chrome，或确认浏览器可执行文件路径正确。"
                f"（原始信息：{_shorten(raw)}）"
            )
        browser_markers = (
            "playwright",
            "connect_over_cdp",
            "browsertype",
            "locator.",
            "page.",
            "browser ",
            "browsercontext",
            "cdp",
            "websocket",
        )
        if browser_ctx and any(marker in low for marker in browser_markers):
            return (
                "浏览器启动或运行失败（Chrome 可能未响应、配置目录被占用或网络异常）："
                "请关闭残留的 Chrome 窗口后重试，或换一个账号配置。"
                f"（原始信息：{_shorten(raw)}）"
            )
        return raw

    # -------------------------------------------------------------- worker
    def _worker(self, cfg: Dict[str, Any]) -> None:
        from .engine import RapfiEngine

        logger = logging.getLogger("gomoku_bot.gui")
        mode = cfg["mode"]
        is_browser = mode.startswith("browser-")
        max_games = int(cfg.get("games", 1) or 1)
        auto_rematch = bool(cfg.get("auto_rematch", True))
        store = StatsStore(DEFAULT_STATS_PATH)
        runner = SeriesRunner(
            max_games=max_games,
            stop_on_loss=bool(cfg.get("stop_on_loss", False)),
            store=store,
            mode=mode,
            name=cfg.get("name", ""),
            opponent=cfg.get("opponent_name", ""),
            difficulty=cfg.get("single_difficulty") if mode == _SINGLE_MODE else None,
            should_stop=self.stop_event.is_set,
        )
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
            elif mode == _SINGLE_MODE:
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

            # ---- 连续对局循环：每局新建 BotController，用 SeriesRunner 记录/裁决 ----
            series_ts = time.strftime("%Y%m%d_%H%M%S")
            last_result: Any = None
            last_final: Optional[Dict[str, Any]] = None
            while True:
                game_idx = runner.games_played + 1
                if game_idx > max_games:
                    break
                self.q.put(("game_start", game_idx, max_games))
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
                    log_path=str(ROOT / "logs" / f"events_gui_{series_ts}_g{game_idx}.jsonl"),
                    on_snapshot=lambda s: self.q.put(("snapshot", s)),
                    should_stop=self.stop_event.is_set,
                )
                result = controller.run()
                last_result = result
                final: Optional[Dict[str, Any]] = None
                try:
                    final = site_client.snapshot() if is_browser else site_client.state()
                except Exception as snap_exc:
                    logger.warning("读取对局结束状态失败（本局战绩可能记为 unknown）：%s", snap_exc)
                last_final = final
                rec = runner.record_game(result.to_dict(), final)
                summary_text = format_stats_text(store.summary())
                self.q.put(("game_done", rec.to_dict(), summary_text))

                if not auto_rematch:
                    if max_games > 1 and runner.should_continue(rec):
                        logger.info("已关闭自动再来一局：第 %d/%d 局结束后停止（共打了 %d 局）", rec.index, max_games, runner.games_played)
                    break
                if not runner.should_continue(rec):
                    if max_games > 1:
                        if rec.status in ("error", "timeout", "stopped", "max_moves"):
                            logger.info("第 %d 局状态为 %s（未正常下完），不自动续局", rec.index, rec.status)
                        elif rec.result == "loss" and cfg.get("stop_on_loss"):
                            logger.info("第 %d 局输了且已勾选【输一局就停】，连续对局结束", rec.index)
                        elif self.stop_event.is_set():
                            logger.info("已请求停止，连续对局结束")
                    break
                ok, reason = self._prepare_next_game(mode, browser_site, site_client, is_browser, cfg)
                if not ok:
                    if reason:
                        logger.info("连续对局结束：%s", reason)
                    break
                logger.info("新一局已就绪：即将开始第 %d/%d 局", game_idx + 1, max_games)

            if last_result is not None:
                summary = self._summary(last_result, last_final, is_browser)
                played = runner.games_played
                if played or max_games > 1:
                    summary += f"  |  第 {played}/{max_games} 局"
                self.q.put(("done", last_result.to_dict(), summary))
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").exception("worker failed: %s", exc)
            self.q.put(("error", self._friendly_error(exc, cfg)))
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

    # --------------------------------------------------- next-game handoff
    @staticmethod
    def _headless_in_game(state: Any) -> bool:
        """HeadlessClient.state() 是否表示新一局已经真正开始（未结束、棋盘活跃）。"""
        if not isinstance(state, dict):
            return False
        return (
            state.get("status") == "in_game"
            and bool(state.get("gameActive"))
            and not bool(state.get("ended"))
        )

    @staticmethod
    def _safe_headless_state(client: Any) -> Dict[str, Any]:
        try:
            st = client.state()
        except Exception:
            return {}
        return st if isinstance(st, dict) else {}

    def _wait_headless_in_game(self, client: Any, timeout: float = 25.0) -> bool:
        """轮询无浏览器客户端，直到新一局开始（in_game 且 gameActive 且未 ended）。"""
        deadline = time.monotonic() + float(timeout)
        while True:
            if self.stop_event.is_set():
                return False
            if self._headless_in_game(self._safe_headless_state(client)):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.25)

    def _wait_snapshot_in_game(self, site: Any, timeout: float = 30.0) -> bool:
        """轮询浏览器单人页快照，直到 in_game 为真（restart 成功后应立刻满足）。"""
        deadline = time.monotonic() + float(timeout)
        while True:
            if self.stop_event.is_set():
                return False
            try:
                snap = site.snapshot()
            except Exception:
                snap = None
            if isinstance(snap, dict) and snap.get("in_game"):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.25)

    def _prepare_next_game(
        self,
        mode: str,
        browser_site: Any,
        site_client: Any,
        is_browser: bool,
        cfg: Dict[str, Any],
    ) -> Tuple[bool, str]:
        """在当前一局正常结束后为下一局做准备；返回 ``(是否就绪, 失败原因)``。"""
        logger = logging.getLogger("gomoku_bot.gui")
        if self.stop_event.is_set():
            return False, ""
        if mode == _SINGLE_MODE:
            if browser_site is None:
                return False, "浏览器单人会话已关闭，无法再来一局"
            try:
                ok = bool(browser_site.restart(difficulty=cfg["single_difficulty"], side=cfg["single_side"]))
            except Exception as exc:
                return False, f"调用人机页面重新开始失败：{_shorten(str(exc))}"
            if not ok:
                return False, f"人机页面无法重新开始：{getattr(browser_site, 'last_error', None)}"
            if self._wait_snapshot_in_game(browser_site, timeout=30.0):
                return True, ""
            return False, f"等待人机新一局开始超时（30 秒）：{getattr(browser_site, 'last_error', None)}"
        if mode in _BROWSER_REMATCH_MODES:
            rematch = getattr(browser_site, "rematch", None) if browser_site is not None else None
            if not callable(rematch):
                return False, "当前浏览器站点适配器不支持自动再来一局（缺少 rematch 方法），请手动重新开始一局"
            try:
                ok = bool(rematch(timeout=30.0))
            except TypeError:
                try:
                    ok = bool(rematch())
                except Exception as exc:
                    return False, f"调用页面“再来一局”失败：{_shorten(str(exc))}"
            except Exception as exc:
                return False, f"调用页面“再来一局”失败：{_shorten(str(exc))}"
            if ok:
                return True, ""
            return False, (
                f"再来一局未成功：{getattr(browser_site, 'last_error', None) or '对手可能拒绝了再来一局或等待超时'}"
            )
        if mode in _HEADLESS_REMATCH_MODES:
            client = site_client
            if client is None:
                return False, "无浏览器连接已关闭，无法再来一局"
            try:
                res = client.rematch()
            except Exception as exc:
                return False, f"请求再来一局失败：{_shorten(str(exc))}"
            res = res if isinstance(res, dict) else {}
            if res.get("declined"):
                return False, "对手拒绝了再来一局"
            if not res.get("ok"):
                # 对手可能已经先发起并已被服务器直接重开：先看当前是否已是新局。
                if not self._headless_in_game(self._safe_headless_state(client)):
                    return False, f"再来一局未成功：{res.get('message') or res.get('reason') or '未知原因'}"
            # status=requested（已发出/接受请求，等服务器重开）或 started（已重开）都轮询到新局真正开始。
            if self._wait_headless_in_game(client, timeout=25.0):
                return True, ""
            return False, "等待对手接受再来一局超时（25 秒）或已被拒绝"
        if mode in _PUBLIC_MODES:
            return False, "公开匹配不会自动续局：每局都需要重新排队匹配对手，请手动再点【开始】"
        return False, f"当前模式 {mode} 不支持自动再来一局"

    # ------------------------------------------------------- site factories
    def _make_headless(self, name: str, tag: str):
        from .headless import HeadlessClient

        log_dir = ROOT / "logs"
        log_dir.mkdir(exist_ok=True)
        return HeadlessClient(name, log_path=log_dir / f"headless_{tag}.log")

    def _open_browser_site(self, cfg: Dict[str, Any], profile_name: str):
        from .site import GomokuSite

        profile = ROOT / "profiles" / profile_name
        # 在线模式沿用各自固定的 Chrome 数据目录（browser_public / browser_host / browser_join_<昵称> ...）。
        if profile_busy(profile_name, ROOT):
            raise RuntimeError(PROFILE_BUSY_MESSAGE)
        site = GomokuSite(headless=False, user_data_dir=str(profile), mode="auto")
        try:
            site.start()
        except Exception as exc:
            raise RuntimeError(self._friendly_error(exc, cfg)) from exc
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

        profile_name = str(cfg.get("profile") or DEFAULT_PROFILE)
        profile = profile_path(profile_name, ROOT)
        if profile_busy(profile_name, ROOT):
            raise RuntimeError(PROFILE_BUSY_MESSAGE)
        site = SinglePlayerSite(headless=False, user_data_dir=str(profile), mode="auto")
        try:
            site.start()
        except Exception as exc:
            raise RuntimeError(self._friendly_error(exc, cfg)) from exc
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
        """脚本对手（自测模式里的第二个无浏览器客户端）。

        - 轮到自己就按「天元优先、离中心最近」落子；
        - 对局结束后不退出：若看到对手（房主/机器人）发起了再来一局
          （``ended`` 且 ``rematchRequestedBy`` 非空），调用 ``client.rematch()`` 接受，
          等服务器重开新局后继续下；
        - 直到 GUI 的 ``stop_event`` 置位才退出。
        """
        logger = logging.getLogger("gomoku_bot.gui")
        accepted_for: Any = None
        try:
            while not self.stop_event.is_set():
                st = client.state()
                if st.get("ended"):
                    by = st.get("rematchRequestedBy")
                    if by and by != accepted_for:
                        # 脚本对手自己从不主动请求，因此任何非空值都来自对手 → 接受。
                        try:
                            res = client.rematch()
                            logger.info(
                                "脚本对手已接受再来一局：%s",
                                (res or {}).get("status") or (res or {}).get("message") or res,
                            )
                        except Exception as exc:
                            logger.warning("脚本对手接受再来一局失败：%s", exc)
                        accepted_for = by
                        time.sleep(0.1)
                        continue
                    time.sleep(0.05)
                    continue
                # 新一局已经开始（或仍在进行）：允许下一次对局结束后再次接受请求。
                accepted_for = None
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
            logger.warning("scripted opponent stopped: %s", exc)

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
                elif kind == "game_start":
                    self._current_game_idx = int(item[1])
                    self._series_total = int(item[2])
                    self._log(f"—— 第 {self._current_game_idx}/{self._series_total} 局开始 ——")
                    if not self.stop_event.is_set():
                        if self._series_total > 1:
                            self.v_status.set(f"运行中 · 第 {self._current_game_idx}/{self._series_total} 局")
                        else:
                            self.v_status.set("运行中…")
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
                        if self._series_total > 1:
                            self.v_status.set(
                                f"运行中 · 第 {self._current_game_idx}/{self._series_total} 局 · 我={color} · {turn}"
                            )
                        else:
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
                elif kind == "game_done":
                    rec = item[1] if isinstance(item[1], dict) else {}
                    try:
                        self.v_stats_text.set(str(item[2]))
                    except Exception:
                        pass
                    try:
                        self._log("GAME " + json.dumps(rec, ensure_ascii=False))
                        self._log(
                            "第 {idx} 局战绩：结果={result} 状态={status} 我={color} 胜者={winner} 负者={loser} "
                            "手数={moves} 点击={clicked} 耗时={dur}s".format(
                                idx=rec.get("index"),
                                result=rec.get("result"),
                                status=rec.get("status"),
                                color=rec.get("my_color"),
                                winner=rec.get("winner"),
                                loser=rec.get("loser"),
                                moves=rec.get("moves"),
                                clicked=rec.get("moves_clicked"),
                                dur=rec.get("duration_s"),
                            )
                        )
                    except Exception:
                        pass
                    self._log("战绩：" + str(item[2]))
                elif kind == "done":
                    self._log("RESULT " + str(item[1]))
                    self.v_status.set("已结束：" + str(item[2]))
                    self._refresh_stats_text()
                elif kind == "error":
                    self._log("ERROR " + str(item[1]))
                    self.v_status.set("出错：" + str(item[1])[:80])
                elif kind == "finished":
                    self.running = False
                    self.btn_start.configure(state="normal")
                    self.btn_stop.configure(state="disabled")
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)


def main() -> None:
    lock = acquire_gui_lock()
    if lock is None:
        # 已有实例在运行：弹中文提示后直接退出，不再创建第二个窗口。
        try:
            hint_root = tk.Tk()
            hint_root.withdraw()
            messagebox.showinfo(
                "五子棋机器人",
                "已经有一个窗口在运行了：请先关闭已打开的机器人窗口，再重新启动。\n"
                "（如果刚才异常退出，请稍等几秒后重试。）",
                parent=hint_root,
            )
            hint_root.destroy()
        except Exception:
            print("五子棋机器人：已经有一个窗口在运行了")
        return
    try:
        root = tk.Tk()
        try:
            style = ttk.Style(root)
            if "vista" in style.theme_names():
                style.theme_use("vista")
        except Exception:
            pass
        GomokuGui(root)
        root.mainloop()
    finally:
        release_gui_lock(lock)


if __name__ == "__main__":
    main()
