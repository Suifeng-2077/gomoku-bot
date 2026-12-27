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
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, Dict, Optional, Tuple

from . import gamerecords
from .board import BLACK, EMPTY, WHITE
from .controller import BotController
from .delay_policy import DISTRIBUTIONS as DELAY_DISTRIBUTIONS, DelayPolicy, parse_schedule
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

#: 棋盘坐标：列 A–O（col 0=A … col 14=O），行 1–15（row 0 在最上方 = 第 1 行，row 14 在最下方 = 第 15 行）。
COLUMN_LETTERS = "ABCDEFGHIJKLMNO"
BOARD_PIXELS = 420
BOARD_MARGIN = 32          # 棋盘四周给坐标标签留出的像素
HINT_COLOR = "#00a651"     # 仅提示模式的绿色建议圆环


# --------------------------------------------------------------------------- #
# 纯函数：战绩文本 / 错误翻译
# --------------------------------------------------------------------------- #
def _shorten(text: str, limit: int = 200) -> str:
    """把多行英文异常压成一行并截断，便于放进中文提示里当原始信息。"""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(flat) > limit:
        return flat[: limit - 1] + "…"
    return flat


def coord_name(row: int, col: int) -> str:
    """把 0-based ``(row, col)`` 转成棋盘坐标名，例如天元 ``(7, 7)`` → ``"H8"``。

    * 列：``col`` 0..14 → ``A``..``O``（左→右）；
    * 行：``row`` 0..14 → ``1``..``15``（``row=0`` 在最上方显示为第 1 行）。

    越界或非整数抛中文 ``ValueError``。记录、日志、复盘与测试共用这一套命名。
    """
    if isinstance(row, bool) or isinstance(col, bool):
        raise ValueError(f"棋盘坐标必须是整数：row={row!r}, col={col!r}")
    try:
        r = int(row)
        c = int(col)
    except (TypeError, ValueError):
        raise ValueError(f"棋盘坐标必须是整数：row={row!r}, col={col!r}") from None
    if not (0 <= r < 15 and 0 <= c < 15):
        raise ValueError(f"棋盘坐标越界：row={row!r}, col={col!r}（合法范围 0..14）")
    return f"{COLUMN_LETTERS[c]}{r + 1}"


def _safe_coord(row: Any, col: Any) -> str:
    """coord_name 的不抛异常版本（给日志/状态栏用）：非法坐标退回 ``(row,col)``。"""
    try:
        return coord_name(row, col)
    except Exception:
        return f"({row},{col})"


def _enable_windows_dpi_awareness() -> Optional[str]:
    """Windows：进程级开启 Per-Monitor DPI 感知（shcore 优先，退回 user32）。失败忽略。"""
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return "shcore.SetProcessDpiAwareness(2)"
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
                return "user32.SetProcessDPIAware()"
            except Exception:
                return None
    except Exception:
        return None


def _apply_tk_dpi_scaling(root: tk.Tk) -> None:
    """Windows：按实际屏幕 DPI 设置 Tk 缩放（pixels-per-point = dpi/72）。仅 main() 调用，失败忽略。"""
    if sys.platform != "win32":
        return
    try:
        px_per_inch = float(root.winfo_fpixels("1i"))
        if px_per_inch > 0:
            root.tk.call("tk", "scaling", px_per_inch / 72.0)
    except Exception:
        pass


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
        self.root.title("五子棋自动机器人 v0.3.0")
        # Tall enough for the 420px board + stats panel + a readable log area.
        self.root.geometry("1120x900")
        self.root.minsize(1000, 820)
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: Optional[threading.Thread] = None
        self.running = False
        self._last_board_key: Any = None
        self._current_game_idx = 0
        self._series_total = 1
        # P1：棋盘提示点 / 最近一帧棋盘视图（提示到达时用同一帧重绘）/ 最近记录 / 复盘窗口。
        self._hint: Optional[Tuple[int, int]] = None
        self._view_board: Any = None
        self._view_last: Any = None
        self._view_moves: Any = None
        self._last_record_path: Optional[str] = None
        self._run_hint_only = False
        self._review_win: Optional[tk.Toplevel] = None
        self._review_canvas: Optional[tk.Canvas] = None
        self._review_label_var: Optional[tk.StringVar] = None
        self._review_info_var: Optional[tk.StringVar] = None
        self._review_btn_prev: Any = None
        self._review_btn_next: Any = None
        self._review_moves: list = []
        self._review_pos = 0

        self.cfg = load_config()
        self._run_hint_only = bool(self.cfg.get("hint_only", False))
        # 战绩存储：默认 games/history.jsonl（与 CLI 共用同一份历史）。
        self.stats = StatsStore(DEFAULT_STATS_PATH)
        self._build_vars()
        self._build_ui()
        # P1：窗口置顶配置在启动时生效，并在勾选框变化时实时切换。
        try:
            self.v_always_on_top.trace_add("write", lambda *_: self._apply_topmost())
        except Exception:
            pass
        self._apply_topmost()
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
        # P1：仅提示 / 延迟策略 / 窗口体验。
        self.v_hint_only = tk.BooleanVar(value=bool(cfg.get("hint_only", False)))
        self.v_delay_dist = tk.StringVar(value=str(cfg.get("delay_dist", "uniform")))
        self.v_long_think_prob = tk.StringVar(value=str(cfg.get("long_think_prob", 0.0)))
        self.v_long_think_extra = tk.StringVar(value=str(cfg.get("long_think_extra", 0.0)))
        self.v_delay_schedule = tk.StringVar(value=str(cfg.get("delay_schedule", "")))
        self.v_always_on_top = tk.BooleanVar(value=bool(cfg.get("always_on_top", False)))
        self.v_sound_on = tk.BooleanVar(value=bool(cfg.get("sound_on", False)))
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
        # Status line gets its own row so long messages (e.g. end summary) are
        # never clipped by the window edge.
        status_row = ttk.Frame(self.root, padding=(10, 0, 10, 4))
        status_row.pack(fill="x")
        self.lbl_status = ttk.Label(status_row, textvariable=self.v_status, foreground="#0b5394", anchor="w")
        self.lbl_status.pack(side="left", fill="x", expand=True)

        body = ttk.Frame(self.root, padding=(10, 0, 10, 8))
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="设置", padding=6)
        left.pack(side="left", fill="y", padx=(0, 8))
        right = ttk.Frame(body)
        right.pack(side="left", fill="both", expand=True)

        # P1：设置项变多，左侧改为分页；所有控件仍是 self.v_* 属性，QA 可直接访问。
        self.notebook = ttk.Notebook(left)
        self.notebook.pack(fill="both", expand=True)
        tab_basic = ttk.Frame(self.notebook, padding=6)
        tab_series = ttk.Frame(self.notebook, padding=6)
        tab_delay = ttk.Frame(self.notebook, padding=6)
        self.notebook.add(tab_basic, text="基本")
        self.notebook.add(tab_series, text="连续对局")
        self.notebook.add(tab_delay, text="延迟与提示")

        def _add_entry(parent: ttk.Frame, row: int, label: str, var: tk.Variable) -> ttk.Entry:
            ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
            entry = ttk.Entry(parent, textvariable=var, width=18)
            entry.grid(row=row, column=1, sticky="we", pady=2, padx=(8, 0))
            return entry

        # ---- 页 1：基本（原 14 键对应的全部旧控件 + 人机难度/先后手/邀请链接） ----
        rows = [
            ("昵称", self.v_name), ("脚本对手名", self.v_opponent),
            ("思考时间 ms", self.v_time), ("线程数", self.v_threads),
            ("强度 0-100", self.v_strength), ("延迟最小 s", self.v_delay_min),
            ("延迟最大 s", self.v_delay_max), ("随机种子", self.v_seed),
            ("最多手数", self.v_max_moves), ("CF 等待 s", self.v_cf_wait),
        ]
        for i, (label, var) in enumerate(rows):
            _add_entry(tab_basic, i, label, var)
        r = len(rows)
        ttk.Label(tab_basic, text="人机难度").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(tab_basic, textvariable=self.v_difficulty, values=["easy", "medium", "hard", "extreme"],
                     state="readonly", width=16).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        r += 1
        ttk.Label(tab_basic, text="先后手").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Combobox(tab_basic, textvariable=self.v_side, values=["black", "white"],
                     state="readonly", width=16).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        r += 1
        ttk.Label(tab_basic, text="邀请链接").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Entry(tab_basic, textvariable=self.v_invite, width=18).grid(row=r, column=1, sticky="we", pady=3, padx=(8, 0))
        ttk.Button(tab_basic, text="复制", width=5, command=self._copy_invite).grid(row=r, column=2, sticky="w", pady=3, padx=(4, 0))
        hint_basic = (
            "提示：\n"
            "• 浏览器模式会弹出真实 Chrome 窗口，可在窗口里看棋盘；遇到 Cloudflare 验证页请手动点一下勾选框。\n"
            "• 用账号打人机：到【连续对局】页选【账号配置】并点上方【登录账号】，在弹出的 Chrome 里登录一次并关闭，再点开始。\n"
            "• 延迟最小/最大 s 是每手总等待范围（含思考时间）；分布/长考/序列见【延迟与提示】页。\n"
            "• 公开匹配会打真人，注意平台条款风险；自测/私人房不碰陌生人。"
        )
        ttk.Label(tab_basic, text=hint_basic, wraplength=270, justify="left", foreground="#555").grid(
            row=r + 1, column=0, columnspan=3, sticky="w", pady=(8, 0)
        )

        # ---- 页 2：连续对局与账号配置（P0） ----
        ttk.Label(tab_series, text="连续局数").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(tab_series, textvariable=self.v_games, width=18).grid(row=0, column=1, sticky="we", pady=3, padx=(8, 0))
        ttk.Checkbutton(tab_series, text="自动再来一局", variable=self.v_auto_rematch).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=3
        )
        ttk.Checkbutton(tab_series, text="输一局就停", variable=self.v_stop_on_loss).grid(
            row=2, column=0, columnspan=3, sticky="w", pady=3
        )
        ttk.Label(tab_series, text="账号配置").grid(row=3, column=0, sticky="w", pady=3)
        profile_values = list_profiles(ROOT)
        current_profile = self.v_profile.get().strip()
        if current_profile and current_profile not in profile_values:
            profile_values = sorted(set(profile_values) | {current_profile})
        self.profile_box = ttk.Combobox(tab_series, textvariable=self.v_profile, values=profile_values,
                                        state="readonly", width=16)
        self.profile_box.grid(row=3, column=1, sticky="we", pady=3, padx=(8, 0))
        ttk.Button(tab_series, text="清除登录", width=8, command=self._on_clear_profile).grid(
            row=3, column=2, sticky="w", pady=3, padx=(4, 0)
        )
        hint_series = (
            "连续对局：\n"
            "• 连续局数 >1 且勾选【自动再来一局】时，一局正常结束后自动开下一局（公开匹配不续局）；勾选【输一局就停】则输棋后不再续局。\n"
            "• 异常/超时/被停止/达到最多手数的局不会自动续局。\n"
            "账号配置：\n"
            "• 每个配置是一套独立的 Chrome 登录数据，只作用于【登录账号】与【单人人机】模式。\n"
            "• 【清除登录】会删除所选配置的 Cookie/缓存，下次需要重新登录；请先关闭占用它的 Chrome 窗口。"
        )
        ttk.Label(tab_series, text=hint_series, wraplength=270, justify="left", foreground="#555").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )

        # ---- 页 3：延迟策略与提示（P1） ----
        ttk.Checkbutton(tab_delay, text="仅提示（不落子）", variable=self.v_hint_only).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=3
        )
        ttk.Label(tab_delay, text="延迟分布").grid(row=1, column=0, sticky="w", pady=3)
        self.delay_dist_box = ttk.Combobox(tab_delay, textvariable=self.v_delay_dist,
                                           values=list(DELAY_DISTRIBUTIONS), state="readonly", width=16)
        self.delay_dist_box.grid(row=1, column=1, sticky="we", pady=3, padx=(8, 0))
        _add_entry(tab_delay, 2, "长考概率 0-1", self.v_long_think_prob)
        _add_entry(tab_delay, 3, "长考加时 s", self.v_long_think_extra)
        _add_entry(tab_delay, 4, "延迟序列 s", self.v_delay_schedule)
        ttk.Checkbutton(tab_delay, text="窗口置顶", variable=self.v_always_on_top).grid(
            row=5, column=0, columnspan=3, sticky="w", pady=3
        )
        ttk.Checkbutton(tab_delay, text="提示音", variable=self.v_sound_on).grid(
            row=6, column=0, columnspan=3, sticky="w", pady=3
        )
        hint_delay = (
            "延迟策略（每手从轮到我到落子的目标总秒数，思考时间算在内）：\n"
            "• 分布：uniform=区间均匀；fixed=固定取最小；normal=正态截断；lognormal=对数正态截断。\n"
            "• 长考概率 0-1：按概率额外加上【长考加时 s】；长考加时为 0 则不起作用。\n"
            "• 延迟序列：逗号分隔的秒数（如 2,1.5,1），按我方第 n 手取固定值、越界沿用最后一个；非空时忽略分布。\n"
            "仅提示（不落子）：\n"
            "• 机器人只计算并在棋盘上用绿环标出建议落点，不会替你点击；请自己在 Chrome 窗口落子。\n"
            "• 状态栏显示「仅提示：建议 H8（请在 Chrome 窗口落子）」，日志记录「建议落子：H8」。"
        )
        ttk.Label(tab_delay, text=hint_delay, wraplength=270, justify="left", foreground="#555").grid(
            row=7, column=0, columnspan=3, sticky="w", pady=(10, 0)
        )
        for tab in (tab_basic, tab_series, tab_delay):
            tab.columnconfigure(1, weight=1)

        board_frame = ttk.LabelFrame(right, text="实时棋盘", padding=6)
        board_frame.pack(fill="x")
        self.canvas = tk.Canvas(board_frame, width=BOARD_PIXELS, height=BOARD_PIXELS, bg="#dcb35c", highlightthickness=0)
        self.canvas.pack()
        self._draw_board(None)

        stats_frame = ttk.LabelFrame(right, text="战绩", padding=(8, 4))
        stats_frame.pack(fill="x", pady=(8, 0))
        self.lbl_stats = ttk.Label(stats_frame, textvariable=self.v_stats_text, justify="left", anchor="w",
                                   foreground="#0b5394", wraplength=620)
        self.lbl_stats.pack(side="top", fill="x")
        stats_btns = ttk.Frame(stats_frame)
        stats_btns.pack(side="top", fill="x", pady=(4, 0))
        self.btn_reset_stats = ttk.Button(stats_btns, text="重置战绩", command=self._on_reset_stats)
        self.btn_reset_stats.pack(side="right", padx=(6, 0))
        self.btn_export_sgf = ttk.Button(stats_btns, text="导出 SGF", command=self._on_export_sgf)
        self.btn_export_sgf.pack(side="right", padx=(6, 0))
        self.btn_review = ttk.Button(stats_btns, text="复盘上一局", command=self._on_review_last)
        self.btn_review.pack(side="right", padx=(6, 0))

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
    @staticmethod
    def _normalize_move_list(moves: Any) -> list:
        """把快照/记录里的 moves 统一成 [(row, col, stone), ...]（容忍 dict/list/tuple；非法项丢弃）。"""
        out: list = []
        if not isinstance(moves, (list, tuple)):
            return out
        for item in moves:
            try:
                if isinstance(item, dict):
                    r, c = int(item["row"]), int(item["col"])
                    stone = int(item.get("stone", item.get("stoneType", 0)) or 0)
                else:
                    r, c, stone = int(item[0]), int(item[1]), int(item[2])
            except Exception:
                continue
            out.append((r, c, stone))
        return out

    def _draw_board(self, board, last_move=None, moves=None) -> None:
        """重绘主棋盘；``moves`` 为按落子顺序的 (row, col, stone) 列表（可 None），用于在棋子上标手数。"""
        self._paint_board(self.canvas, board, last_move=last_move, moves=moves, hint=self._hint)

    def _paint_board(self, canvas: tk.Canvas, board, last_move=None, moves=None, hint=None) -> None:
        """把棋盘画到任意 Canvas（主棋盘与复盘窗口共用）。

        * 列坐标 A–O 画在棋盘上、下两侧（col0=A … col14=O）；
        * 行坐标 1–15 画在左、右两侧（row0=1 在最上方，row14=15 在最下方）；
        * ``moves``（按落子顺序的 (row, col, stone)）在每个棋子上用小号数字标出第几手（1-based）；
          最后一手的中心红点保留（红点在下、手数叠印在上）；
        * ``hint=(row, col)`` 时在该交叉点画绿色圆环（仅提示模式的建议落点）。
        """
        c = canvas
        c.delete("all")
        size = BOARD_PIXELS
        margin = BOARD_MARGIN
        step = (size - 2 * margin) / 14.0
        grid_end = margin + 14 * step
        label_font = ("Arial", 8)
        num_font = ("Arial", 7, "bold")

        def pt(row: int, col: int):
            return margin + col * step, margin + row * step

        # ---- 坐标：列 A–O（上/下），行 1–15（左/右） ----
        for i in range(15):
            x, _ = pt(0, i)
            c.create_text(x, margin - 13, text=COLUMN_LETTERS[i], fill="#5b3a1a", font=label_font, tags=("coord",))
            c.create_text(x, grid_end + 13, text=COLUMN_LETTERS[i], fill="#5b3a1a", font=label_font, tags=("coord",))
            _, y = pt(i, 0)
            c.create_text(margin - 14, y, text=str(i + 1), fill="#5b3a1a", font=label_font, tags=("coord",))
            c.create_text(grid_end + 14, y, text=str(i + 1), fill="#5b3a1a", font=label_font, tags=("coord",))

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
                    try:
                        stone = int(board[r][col]) if r < len(board) and col < len(board[r]) else 0
                    except Exception:
                        stone = 0
                    if stone not in (BLACK, WHITE):
                        continue
                    x, y = pt(r, col)
                    fill = "#111111" if stone == BLACK else "#f5f5f5"
                    c.create_oval(x - radius, y - radius, x + radius, y + radius, fill=fill, outline="#000000", width=1)
            if last_move:
                try:
                    lr, lc = int(last_move["row"]), int(last_move["col"])
                    x, y = pt(lr, lc)
                    c.create_oval(x - 3, y - 3, x + 3, y + 3, fill="#e53935", outline="")
                except Exception:
                    pass
        # ---- 手数（1-based，按 moves 顺序）：黑子白字、白子黑字；最后一手红点在下、数字在上 ----
        for idx, (mr, mc, mstone) in enumerate(self._normalize_move_list(moves), start=1):
            if not (0 <= mr < 15 and 0 <= mc < 15):
                continue
            x, y = pt(mr, mc)
            number_color = "#ffffff" if mstone == BLACK else "#111111"
            try:
                c.create_text(x, y, text=str(idx), fill=number_color, font=num_font, tags=("move_number",))
            except Exception:
                pass
        # ---- 仅提示：绿色圆环 ----
        if hint is not None:
            try:
                hr, hc = int(hint[0]), int(hint[1])
                if 0 <= hr < 15 and 0 <= hc < 15:
                    x, y = pt(hr, hc)
                    ring = step * 0.52
                    c.create_oval(x - ring, y - ring, x + ring, y + ring, outline=HINT_COLOR, width=3, tags=("hint_ring",))
            except Exception:
                pass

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

    # --------------------------------------------------- P1 window / sound
    def _apply_topmost(self) -> None:
        """把【窗口置顶】勾选状态同步到 Tk 窗口（``-topmost``）；任何失败静默。"""
        try:
            want = bool(self.v_always_on_top.get())
        except Exception:
            want = False
        try:
            self.root.attributes("-topmost", want)
        except Exception:
            pass

    def _play_sound(self) -> None:
        """【提示音】勾选时播放系统提示音（Windows ``winsound.MessageBeep``）；无 winsound/失败静默。"""
        try:
            if not bool(self.v_sound_on.get()):
                return
        except Exception:
            return
        try:
            import winsound

            winsound.MessageBeep()
        except Exception:
            pass

    def _save_error_screenshot(self, browser_site: Any, logger: logging.Logger) -> Optional[str]:
        """worker 异常时尽力保存一张 Chrome 截图到 ``logs/error_gui_<ts>.png``；失败只写日志、绝不抛出。"""
        if browser_site is None:
            return None
        try:
            page = getattr(browser_site, "page", None)
            if page is None:
                return None
            shot = getattr(page, "screenshot", None)
            if not callable(shot):
                return None
            logs_dir = Path(ROOT) / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            out_path = logs_dir / f"error_gui_{time.strftime('%Y%m%d_%H%M%S')}.png"
            res = shot(path=str(out_path))
            if isinstance(res, (bytes, bytearray)) and not out_path.exists():
                out_path.write_bytes(bytes(res))  # 极少数实现只返回字节不落盘
            if out_path.exists():
                logger.info("异常截图已保存：%s", out_path)
                return str(out_path)
            if isinstance(res, str) and res:
                logger.info("异常截图已保存：%s", res)
                return res
            logger.warning("异常截图未生成：page.screenshot 没有写出文件")
        except Exception as shot_exc:
            try:
                logger.warning("保存异常截图失败（忽略）：%s", shot_exc)
            except Exception:
                pass
        return None

    # ----------------------------------------------------- records / review
    def _latest_record_path(self) -> Optional[Path]:
        """最近一局记录文件：优先 ``self._last_record_path``，否则 ``gamerecords.list_games()`` 的最新一条。"""
        last = getattr(self, "_last_record_path", None)
        if last:
            try:
                candidate = Path(last)
                if candidate.is_file():
                    return candidate
            except Exception:
                pass
        try:
            games = gamerecords.list_games()
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").warning("读取对局记录列表失败：%s", exc)
            return None
        if isinstance(games, list) and games:
            first = games[0] if isinstance(games[0], dict) else None
            raw_path = first.get("path") if first else None
            if raw_path:
                try:
                    candidate = Path(raw_path)
                    if candidate.is_file():
                        return candidate
                except Exception:
                    pass
        return None

    def _on_export_sgf(self) -> None:
        """把最近一局记录经 ``gamerecords.export_sgf`` 导出为 SGF（用户选择保存路径）。"""
        path = self._latest_record_path()
        if path is None:
            messagebox.showinfo(
                "导出 SGF",
                "还没有可导出的对局记录：先下完一局（记录保存在 games/records/）。",
                parent=self.root,
            )
            return
        try:
            game = gamerecords.load_game(path)
        except Exception as exc:
            messagebox.showerror("导出 SGF", f"读取对局记录失败：{exc}", parent=self.root)
            self._log(f"导出 SGF 失败：读取记录失败：{exc}")
            return
        record = game.get("record") if isinstance(game.get("record"), dict) else {}
        mode_slug = str(record.get("mode") or "game")
        safe_mode = re.sub(r"[^A-Za-z0-9_-]+", "_", mode_slug).strip("_") or "game"
        index = record.get("index")
        initial = f"gomoku_{safe_mode}_g{index if index is not None else 1}.sgf"
        try:
            out = filedialog.asksaveasfilename(
                parent=self.root,
                title="导出 SGF",
                defaultextension=".sgf",
                initialfile=initial,
                filetypes=[("SGF 棋谱", "*.sgf"), ("所有文件", "*.*")],
            )
        except Exception as exc:
            self._log(f"打开保存对话框失败：{exc}")
            return
        if not out:
            self._log("已取消导出 SGF")
            return
        try:
            dest = gamerecords.export_sgf(game, out)
        except Exception as exc:
            messagebox.showerror("导出 SGF", f"导出 SGF 失败：{exc}", parent=self.root)
            self._log(f"导出 SGF 失败：{exc}")
            return
        self._log(f"已导出 SGF：{dest}")
        try:
            messagebox.showinfo("导出 SGF", f"已导出 SGF：\n{dest}", parent=self.root)
        except Exception:
            pass

    def _on_review_last(self) -> None:
        """打开复盘窗口回放最近一局（优先 ``_last_record_path``，否则最新记录文件）。"""
        path = self._latest_record_path()
        if path is None:
            messagebox.showinfo(
                "复盘上一局",
                "还没有可复盘的对局记录：先下完一局（记录保存在 games/records/）。",
                parent=self.root,
            )
            return
        try:
            game = gamerecords.load_game(path)
        except Exception as exc:
            messagebox.showerror("复盘上一局", f"读取对局记录失败：{exc}", parent=self.root)
            self._log(f"复盘失败：读取记录出错：{exc}")
            return
        try:
            self._open_review_window(game, path)
        except Exception as exc:
            logging.getLogger("gomoku_bot.gui").exception("打开复盘窗口失败：%s", exc)
            messagebox.showerror("复盘上一局", f"打开复盘窗口失败：{exc}", parent=self.root)

    def _open_review_window(self, game: Dict[str, Any], path: Optional[Path] = None) -> tk.Toplevel:
        """创建复盘 Toplevel：420x420 Canvas + 「◀ 上一步」「下一步 ▶」「关闭」+ 标签 ``第 k / n 手``。

        默认显示终局（第 n / n 手）：点「◀ 上一步」逐步回退，「下一步 ▶」前进；每步都重建棋盘、
        手数与最后一手红点。已有复盘窗口会先关闭再重建。
        """
        old = getattr(self, "_review_win", None)
        if old is not None:
            try:
                if old.winfo_exists():
                    old.destroy()
            except Exception:
                pass
        record = game.get("record") if isinstance(game.get("record"), dict) else {}
        moves = self._normalize_move_list(game.get("moves"))
        n = len(moves)
        win = tk.Toplevel(self.root)
        win.title(f"复盘上一局 · {record.get('mode') or '对局'} · 共 {n} 手")
        try:
            win.geometry("520x580")
            win.transient(self.root)
        except Exception:
            pass
        win.protocol("WM_DELETE_WINDOW", self._review_close)
        self._review_win = win
        self._review_moves = moves
        self._review_pos = n
        self._review_label_var = tk.StringVar(master=win, value=f"第 {n} / {n} 手")
        try:
            duration = float(record.get("duration_s") or 0.0)
        except Exception:
            duration = 0.0
        info = (
            f"{record.get('my_name') or '?'} vs {record.get('opponent') or '?'} · 我={record.get('my_color') or '-'} · "
            f"结果={record.get('result') or 'unknown'} · 手数={n} · 耗时={duration:.1f}s"
        )
        if path is not None:
            info += f" · {Path(path).name}"
        self._review_info_var = tk.StringVar(master=win, value=info)
        ttk.Label(win, textvariable=self._review_info_var, foreground="#0b5394", wraplength=490, justify="left").pack(
            fill="x", padx=10, pady=(8, 4)
        )
        canvas = tk.Canvas(win, width=BOARD_PIXELS, height=BOARD_PIXELS, bg="#dcb35c", highlightthickness=0)
        canvas.pack(padx=10, pady=4)
        self._review_canvas = canvas
        bar = ttk.Frame(win, padding=(10, 6))
        bar.pack(fill="x")
        self._review_btn_prev = ttk.Button(bar, text="◀ 上一步", command=lambda: self._review_step(-1))
        self._review_btn_prev.pack(side="left")
        ttk.Label(bar, textvariable=self._review_label_var, foreground="#0b5394").pack(side="left", padx=12)
        self._review_btn_next = ttk.Button(bar, text="下一步 ▶", command=lambda: self._review_step(1))
        self._review_btn_next.pack(side="left", padx=(0, 8))
        ttk.Button(bar, text="关闭", command=self._review_close).pack(side="right")
        self._review_show(n)
        return win

    def _review_show(self, k: int) -> None:
        """复盘窗口显示前 k 手（0≤k≤n）：重建棋盘/手数/最后手红点，更新「第 k / n 手」标签与按钮可用态。"""
        win = getattr(self, "_review_win", None)
        canvas = getattr(self, "_review_canvas", None)
        if win is None or canvas is None:
            return
        moves = list(getattr(self, "_review_moves", []) or [])
        n = len(moves)
        k = max(0, min(n, int(k)))
        self._review_pos = k
        board = [[EMPTY] * 15 for _ in range(15)]
        for r, c, stone in moves[:k]:
            if 0 <= r < 15 and 0 <= c < 15 and stone in (BLACK, WHITE):
                board[r][c] = stone
        last = None
        if k > 0:
            lr, lc, _ = moves[k - 1]
            last = {"row": lr, "col": lc}
        self._paint_board(canvas, board, last_move=last, moves=moves[:k], hint=None)
        try:
            if self._review_label_var is not None:
                self._review_label_var.set(f"第 {k} / {n} 手")
            if self._review_btn_prev is not None:
                self._review_btn_prev.configure(state="normal" if k > 0 else "disabled")
            if self._review_btn_next is not None:
                self._review_btn_next.configure(state="normal" if k < n else "disabled")
        except Exception:
            pass

    def _review_step(self, delta: int) -> None:
        """复盘前进/后退 ``delta`` 手（越界自动夹取到 0..n）。"""
        self._review_show(int(getattr(self, "_review_pos", 0)) + int(delta))

    def _review_close(self) -> None:
        """关闭复盘窗口并清理引用（可重复调用）。"""
        win = getattr(self, "_review_win", None)
        self._review_win = None
        self._review_canvas = None
        self._review_label_var = None
        self._review_info_var = None
        self._review_btn_prev = None
        self._review_btn_next = None
        self._review_moves = []
        self._review_pos = 0
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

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
        self._run_hint_only = bool(cfg.get("hint_only", False))
        # 新的一次运行：清掉上一局残留的提示/手数视图，并让【窗口置顶】立即生效。
        self._hint = None
        self._view_board = None
        self._view_last = None
        self._view_moves = None
        self._last_board_key = None
        self._draw_board(None)
        self._apply_topmost()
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
        self._log(
            f"延迟与提示：仅提示={'开' if cfg.get('hint_only') else '关'}；分布={cfg.get('delay_dist')}；"
            f"长考概率={cfg.get('long_think_prob')}；长考加时={cfg.get('long_think_extra')}s；"
            f"延迟序列={cfg.get('delay_schedule') or '（无）'}；"
            f"窗口置顶={'开' if cfg.get('always_on_top') else '关'}；提示音={'开' if cfg.get('sound_on') else '关'}"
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
            # P1：仅提示 / 延迟策略 / 窗口体验
            "hint_only": bool(self.v_hint_only.get()),
            "delay_dist": self.v_delay_dist.get().strip(),
            "long_think_prob": as_float("长考概率", self.v_long_think_prob),
            "long_think_extra": as_float("长考加时", self.v_long_think_extra),
            "delay_schedule": self.v_delay_schedule.get().strip(),
            "always_on_top": bool(self.v_always_on_top.get()),
            "sound_on": bool(self.v_sound_on.get()),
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
        # 只有异常本身明显来自 Playwright/Chromium 才套浏览器类中文提示；
        # 无浏览器协议（headless）或业务层的普通异常原样返回，避免张冠李戴。
        browser_ctx = any(
            marker in low
            for marker in (
                "playwright",
                "connect_over_cdp",
                "browsertype",
                "target page, context or browser",
                "protocol error",
                "locator.",
                "browsercontext",
                "browser has been closed",
                "browser closed",
            )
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
            "browsercontext",
            "protocol error",
            "target page",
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
        hint_only = bool(cfg.get("hint_only", False))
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
            # ---- P1：构造每手延迟策略（满足任一条件才启用；否则沿用旧的 delay_min/max/seed 路径） ----
            delay_policy: Optional[DelayPolicy] = None
            try:
                schedule_values = parse_schedule(cfg.get("delay_schedule", ""))
            except ValueError as exc:
                raise RuntimeError(f"延迟序列无效：{exc}") from exc
            if (
                cfg.get("delay_max") is not None
                or str(cfg.get("delay_dist", "uniform")) != "uniform"
                or str(cfg.get("delay_schedule", "")).strip()
                or float(cfg.get("long_think_prob", 0.0) or 0.0) > 0
                or float(cfg.get("long_think_extra", 0.0) or 0.0) > 0
            ):
                delay_policy = DelayPolicy(
                    mode=cfg.get("delay_dist", "uniform"),
                    min_s=cfg["delay_min"],
                    max_s=cfg["delay_max"],
                    seed=cfg["delay_seed"],
                    long_think_prob=float(cfg.get("long_think_prob", 0.0) or 0.0),
                    long_think_extra=float(cfg.get("long_think_extra", 0.0) or 0.0),
                    schedule=schedule_values,
                )
                logger.info("延迟策略已启用：%s", delay_policy)
            if hint_only:
                logger.info("仅提示模式：机器人只标出建议落点，不会自动点击；请在 Chrome 窗口自行落子")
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
                controller_kwargs: Dict[str, Any] = {
                    "time_ms": cfg["time_ms"],
                    "poll_interval": 0.08,
                    "confirm_timeout": 5.0,
                    "start_timeout": 300.0,
                    "max_moves": cfg["max_moves"],
                    "delay_min": cfg["delay_min"],
                    "delay_max": cfg["delay_max"],
                    "delay_mode": "uniform",
                    "delay_seed": cfg["delay_seed"],
                    "dry_run": hint_only,
                    "log_path": str(ROOT / "logs" / f"events_gui_{series_ts}_g{game_idx}.jsonl"),
                    "on_event": lambda ev: self.q.put(("event", ev)),
                    "on_snapshot": lambda s: self.q.put(("snapshot", s)),
                    "should_stop": self.stop_event.is_set,
                }
                if delay_policy is not None:
                    controller_kwargs["delay_policy"] = delay_policy
                controller = BotController(engine, site_adapter, **controller_kwargs)
                result = controller.run()
                last_result = result
                final: Optional[Dict[str, Any]] = None
                try:
                    final = site_client.snapshot() if is_browser else site_client.state()
                except Exception as snap_exc:
                    logger.warning("读取对局结束状态失败（本局战绩可能记为 unknown）：%s", snap_exc)
                last_final = final
                result_dict = result.to_dict()
                if hint_only:
                    # 仅提示 = 人自己下、机器人只给建议：练习不计入战绩与对局记录。
                    logger.info("仅提示模式：本次练习不计入战绩与对局记录")
                    break
                rec = runner.record_game(result_dict, final)
                # P1：把本局写盘为可复盘记录（失败只警告，不影响对局/战绩）。
                try:
                    record_path = gamerecords.save_game(
                        rec.to_dict(),
                        result_dict.get("moves") or [],
                        final_state=final,
                    )
                    self.q.put(("record_saved", str(record_path)))
                    logger.info("对局记录已保存：%s", record_path)
                except Exception as save_exc:
                    logger.warning("保存对局记录失败（不影响对局与战绩）：%s", save_exc)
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
            try:
                self._save_error_screenshot(browser_site, logger)
            except Exception:
                pass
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
                # 页面“再来一局/接受再来一局(60)”倒计时为 60 秒，给真人对手留足时间。
                ok = bool(rematch(timeout=65.0))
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
    def _handle_controller_event(self, ev: Any) -> None:
        """处理 BotController ``on_event`` 事件：hint → 绿色高亮 + 状态栏 + 日志 + 提示音；click → 坐标日志。"""
        if not isinstance(ev, dict):
            return
        name = ev.get("event")
        row, col = ev.get("row"), ev.get("col")
        if name == "hint":
            try:
                r, c = int(row), int(col)
            except (TypeError, ValueError):
                return
            if not (0 <= r < 15 and 0 <= c < 15):
                return
            self._hint = (r, c)
            # 用当前这一帧棋盘视图重绘（叠绿色圆环）；还没有任何快照时至少画出空棋盘+绿环。
            self._draw_board(self._view_board, self._view_last, self._view_moves)
            coord = coord_name(r, c)
            self._log(f"建议落子：{coord}")
            if self._run_hint_only:
                self.v_status.set(f"仅提示：建议 {coord}（请在 Chrome 窗口落子）")
            self._play_sound()
        elif name == "click":
            coord = _safe_coord(row, col)
            moves_n = ev.get("moves")
            try:
                if moves_n is not None:
                    self._log(f"落子：{coord}（第 {int(moves_n) + 1} 手）")
                else:
                    self._log(f"落子：{coord}")
            except Exception:
                self._log(f"落子：{coord}")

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
                        # 局面变化：旧提示作废（等 controller 对新局面给出新的 hint），记录当前视图供提示重绘。
                        self._hint = None
                        self._view_board = board
                        self._view_last = last
                        self._view_moves = list(moves) if isinstance(moves, (list, tuple)) else moves
                        self._draw_board(board, last, moves)
                    if snap.get("in_game") and not self.stop_event.is_set():
                        if self._run_hint_only and self._hint is not None:
                            # 仅提示模式：保持显示当前建议点，不被高频快照覆盖。
                            self.v_status.set(f"仅提示：建议 {_safe_coord(*self._hint)}（请在 Chrome 窗口落子）")
                        else:
                            color = snap.get("my_color")
                            turn = "轮到我" if snap.get("my_turn") else "等对手"
                            if self._series_total > 1:
                                self.v_status.set(
                                    f"运行中 · 第 {self._current_game_idx}/{self._series_total} 局 · 我={color} · {turn}"
                                )
                            else:
                                self.v_status.set(f"运行中 · 我={color} · {turn}")
                elif kind == "event":
                    self._handle_controller_event(item[1] if len(item) > 1 else None)
                elif kind == "record_saved":
                    self._last_record_path = str(item[1])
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
                    self._play_sound()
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
    # P1：Windows 进程级 DPI 感知（必须在创建任何 Tk 窗口之前）；直接构造 GomokuGui 的测试不受影响。
    _enable_windows_dpi_awareness()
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
        _apply_tk_dpi_scaling(root)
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
