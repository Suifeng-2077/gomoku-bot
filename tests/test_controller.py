"""Unit tests for the bot state machine using fake site/engine adapters."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gomoku_bot.board import BLACK, EMPTY, WHITE, new_board
from gomoku_bot.controller import BotController


def _five(board, stone):
    n = 15
    for r in range(n):
        for c in range(n):
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
                cells = [(r + dr * k, c + dc * k) for k in range(5)]
                if all(0 <= rr < n and 0 <= cc < n and board[rr][cc] == stone for rr, cc in cells):
                    return True
    return False


class FakeSite:
    def __init__(self, my_color="black", opponent_moves=None, report_color=True):
        self.board = new_board()
        self.moves = []
        self.my_color = my_color
        self.report_color = report_color
        self.opponent_moves = list(opponent_moves or [])
        self.in_game = True
        self.clicks = []

    def _place(self, r, c, stone):
        self.board[r][c] = stone
        self.moves.append((r, c, stone))

    def snapshot(self):
        if self.in_game and (_five(self.board, BLACK) or _five(self.board, WHITE)):
            self.in_game = False
        me = BLACK if self.my_color == "black" else WHITE
        next_stone = BLACK if len(self.moves) % 2 == 0 else WHITE
        return {
            "in_game": self.in_game,
            "my_color": self.my_color if self.report_color else None,
            "my_turn": self.in_game and next_stone == me,
            "board": [row[:] for row in self.board],
            "moves": list(self.moves),
            "status": "playing",
        }

    def click_cell(self, r, c):
        if not self.in_game or self.board[r][c] != EMPTY:
            return False
        self.clicks.append((r, c))
        self._place(r, c, BLACK if self.my_color == "black" else WHITE)
        if _five(self.board, BLACK if self.my_color == "black" else WHITE):
            self.in_game = False
            return True
        # opponent replies immediately for the test
        if self.opponent_moves:
            orow, ocol = self.opponent_moves.pop(0)
            if self.board[orow][ocol] == EMPTY:
                self._place(orow, ocol, WHITE if self.my_color == "black" else BLACK)
        return True


class FirstEmptyEngine:
    def __init__(self, order=None):
        self.calls = []
        self.order = order

    def best_move(self, moves, our_color, time_ms=None):
        self.calls.append((list(moves), our_color, time_ms))
        occupied = {(r, c) for r, c, _ in moves}
        if self.order:
            for r, c in self.order:
                if (r, c) not in occupied:
                    return r, c
        for r in range(15):
            for c in range(15):
                if (r, c) not in occupied:
                    return r, c
        raise RuntimeError("board full")


def test_black_wins_and_clicks_are_confirmed():
    # Black engine fills row 7; White opponent fills row 8. Black should win on 5th stone.
    engine = FirstEmptyEngine(order=[(7, c) for c in range(15)])
    site = FakeSite(my_color="black", opponent_moves=[(8, c) for c in range(15)])
    bot = BotController(engine, site, time_ms=10, poll_interval=0.001, confirm_timeout=0.2)
    result = bot.run()
    assert result.status == "ended"
    assert result.my_color == "black"
    assert len(site.clicks) == 5
    assert result.moves_clicked == 5
    assert result.moves[-1] == (7, 4, BLACK)
    assert engine.calls[0][1] == "black"
    assert all(call[2] == 10 for call in engine.calls)


def test_white_color_inferred_when_adapter_reports_none():
    # Black (opponent) already played H8; adapter cannot tell our color. We are White.
    engine = FirstEmptyEngine(order=[(7, 8), (0, 0), (0, 1), (0, 2), (0, 3), (0, 4)])
    site = FakeSite(my_color="white", report_color=False, opponent_moves=[(8, 0), (8, 2), (8, 4), (8, 6), (8, 8)])
    site._place(7, 7, BLACK)
    bot = BotController(engine, site, time_ms=10, poll_interval=0.001, confirm_timeout=0.2)
    result = bot.run()
    assert result.status == "ended"
    assert result.my_color == "white"
    assert engine.calls[0][1] == "white"
    assert site.clicks[0] == (7, 8)


def test_occupied_engine_move_is_rejected():
    class BadEngine:
        def best_move(self, moves, our_color, time_ms=None):
            return (7, 7)  # occupied in the fake position

    site = FakeSite(my_color="white")
    site._place(7, 7, BLACK)
    bot = BotController(BadEngine(), site, time_ms=10, poll_interval=0.001)
    result = bot.run()
    assert result.status == "error"
    assert "occupied" in result.reason
    assert site.clicks == []


def test_dry_run_never_clicks():
    class HintEngine:
        def __init__(self):
            self.n = 0

        def best_move(self, moves, our_color, time_ms=None):
            self.n += 1
            return (7, 7)

    class OneShotSite(FakeSite):
        def snapshot(self):
            snap = super().snapshot()
            # End the game after a few polls so dry-run can terminate.
            if self._polls >= 4:
                self.in_game = False
            self._polls += 1
            return snap

    site = OneShotSite(my_color="black")
    site._polls = 0
    engine = HintEngine()
    bot = BotController(engine, site, time_ms=10, poll_interval=0.001, dry_run=True)
    result = bot.run()
    assert result.status == "ended"
    assert site.clicks == []
    assert result.moves_clicked == 0
    assert engine.n == 1  # hint only once for the unchanged position


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += max(0.0, seconds)


class OneMoveSite:
    def __init__(self, clock):
        self.clock = clock
        self.in_game = True
        self.moves = []
        self.clicked_at = None

    def snapshot(self):
        return {
            "in_game": self.in_game,
            "my_color": "black",
            "my_turn": self.in_game and not self.moves,
            "board": new_board(),
            "moves": list(self.moves),
            "status": "playing",
        }

    def click_cell(self, r, c):
        self.clicked_at = self.clock.now()
        self.moves.append((r, c, BLACK))
        self.in_game = False
        return True


def test_delay_target_counts_engine_time():
    clock = FakeClock()
    site = OneMoveSite(clock)

    class SlowEngine:
        def best_move(self, moves, our_color, time_ms=None):
            clock.t += 0.2
            return 7, 7

    bot = BotController(
        SlowEngine(), site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_min=1.0, delay_max=1.0, delay_mode="fixed",
        sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    assert abs(site.clicked_at - 1.0) < 1e-9


def test_random_delay_range_and_seed():
    times = []
    for _ in range(2):
        clock = FakeClock()
        site = OneMoveSite(clock)
        bot = BotController(
            FirstEmptyEngine(), site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
            delay_min=0.8, delay_max=2.0, delay_mode="uniform", delay_seed=12345,
            sleep=clock.sleep, clock=clock.now,
        )
        assert bot.run().status == "ended"
        times.append(site.clicked_at)
    assert 0.8 <= times[0] <= 2.0
    assert times[0] == times[1]  # same seed -> same sampled target
