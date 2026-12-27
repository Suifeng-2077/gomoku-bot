"""Unit tests for the bot state machine using fake site/engine adapters."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gomoku_bot.board import BLACK, EMPTY, WHITE, new_board
from gomoku_bot.controller import BotController
from gomoku_bot.delay_policy import DelayPolicy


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


# ==========================================================================
# delay_policy integration (P1)
# ==========================================================================
class RecordingPolicy:
    """Fake delay policy: records every sample() call and replays fixed targets."""

    def __init__(self, targets):
        self.targets = list(targets)
        self.calls = []

    def sample(self, move_index=0):
        self.calls.append(move_index)
        if not self.targets:
            return 0.0
        return float(self.targets[min(move_index, len(self.targets) - 1)])


class TimedSite:
    """Multi-move fake site on a FakeClock.

    Our click is recorded with the clock time; the opponent answers instantly
    inside ``click_cell`` so it is our turn again right away.  ``end_after``
    ends the game after that many of our clicks.
    """

    def __init__(self, clock, my_color="black", opponent_replies=(), end_after=None,
                 report_color=True, initial_moves=()):
        self.clock = clock
        self.my_color = my_color
        self.me = BLACK if my_color == "black" else WHITE
        self.opponent = WHITE if self.me == BLACK else BLACK
        self.opponent_replies = list(opponent_replies)
        self.end_after = end_after
        self.report_color = report_color
        self.moves = list(initial_moves)
        self.clicks = []  # (time, row, col)
        self.in_game = True
        self.my_turn = True

    def snapshot(self):
        return {
            "in_game": self.in_game,
            "my_color": self.my_color if self.report_color else None,
            "my_turn": self.in_game and self.my_turn,
            "board": new_board(),
            "moves": list(self.moves),
            "status": "playing",
        }

    def click_cell(self, r, c):
        if not self.in_game:
            return False
        if any(mr == r and mc == c for mr, mc, _ in self.moves):
            return False
        self.clicks.append((self.clock.now(), r, c))
        self.moves.append((r, c, self.me))
        if self.opponent_replies:
            orow, ocol = self.opponent_replies.pop(0)
            self.moves.append((orow, ocol, self.opponent))
        self.my_turn = True
        if self.end_after is not None and len(self.clicks) >= self.end_after:
            self.in_game = False
        return True


class TimedEngine(FirstEmptyEngine):
    """Engine that spends ``seconds`` of FakeClock time per best_move call."""

    def __init__(self, clock, seconds, order=None):
        super().__init__(order=order)
        self.clock = clock
        self.seconds = seconds

    def best_move(self, moves, our_color, time_ms=None):
        self.clock.t += self.seconds
        return super().best_move(moves, our_color, time_ms=time_ms)


def test_policy_sampled_with_move_index_and_target_wait_honoured():
    clock = FakeClock()
    site = TimedSite(
        clock,
        my_color="black",
        opponent_replies=[(14, 0), (14, 2), (14, 4), (14, 6)],
        end_after=4,
    )
    engine = TimedEngine(clock, 0.2, order=[(0, 0), (0, 2), (0, 4), (0, 6)])
    policy = RecordingPolicy([1.0, 0.5, 0.0, 2.0])
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    assert result.moves_clicked == 4
    assert bot.delay_policy is policy
    # 0-based index == number of our own stones already on the board
    assert policy.calls == [0, 1, 2, 3]
    # target 1.0: engine 0.2 counts -> click at 1.0
    # target 0.5: turn starts at 1.0, engine 0.2 -> click at 1.5
    # target 0.0: engine already overran it -> click immediately at 1.7
    # target 2.0: turn starts at 1.7, engine 0.2 -> click at 3.7
    clicked = [t for t, _, _ in site.clicks]
    assert clicked == pytest.approx([1.0, 1.5, 1.7, 3.7], abs=1e-9)


def test_policy_engine_time_counts_and_overrun_clicks_immediately():
    # Engine finishes before the target: wait only the remainder.
    clock = FakeClock()
    site = TimedSite(clock, end_after=1)
    policy = RecordingPolicy([1.0])
    bot = BotController(
        TimedEngine(clock, 0.6), site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    assert bot.run().status == "ended"
    assert site.clicks[0][0] == pytest.approx(1.0, abs=1e-9)

    # Engine slower than the target: no extra sleep, click as soon as ready.
    clock2 = FakeClock()
    site2 = TimedSite(clock2, end_after=1)
    policy2 = RecordingPolicy([0.5])
    bot2 = BotController(
        TimedEngine(clock2, 0.9), site2, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy2, sleep=clock2.sleep, clock=clock2.now,
    )
    assert bot2.run().status == "ended"
    assert site2.clicks[0][0] == pytest.approx(0.9, abs=1e-9)
    assert policy2.calls == [0]


def test_policy_takes_precedence_over_legacy_delay_min_max():
    # Legacy range wants 5..6 s, policy says 0.75 s -> policy wins.
    clock = FakeClock()
    site = TimedSite(clock, end_after=1)
    policy = RecordingPolicy([0.75])
    bot = BotController(
        FirstEmptyEngine(), site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_min=5.0, delay_max=6.0, delay_mode="uniform", delay_seed=1,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    assert bot.run().status == "ended"
    assert site.clicks[0][0] == pytest.approx(0.75, abs=1e-9)
    assert policy.calls == [0]

    # Legacy range wants 0.1..0.2 s, policy says 7.5 s -> policy still wins.
    clock2 = FakeClock()
    site2 = TimedSite(clock2, end_after=1)
    policy2 = RecordingPolicy([7.5])
    bot2 = BotController(
        FirstEmptyEngine(), site2, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_min=0.1, delay_max=0.2, delay_mode="uniform", delay_seed=1,
        delay_policy=policy2, sleep=clock2.sleep, clock=clock2.now,
    )
    assert bot2.run().status == "ended"
    assert site2.clicks[0][0] == pytest.approx(7.5, abs=1e-9)


def test_policy_zero_target_skips_click_delay_and_legacy_defaults_unchanged():
    # With a policy the sampling replaces click_delay too (same branch as legacy delay_max).
    clock = FakeClock()
    site = TimedSite(clock, end_after=1)
    bot = BotController(
        TimedEngine(clock, 0.2), site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        click_delay=3.0, delay_policy=RecordingPolicy([0.0]),
        sleep=clock.sleep, clock=clock.now,
    )
    assert bot.run().status == "ended"
    assert site.clicks[0][0] == pytest.approx(0.2, abs=1e-9)

    # delay_policy=None keeps the old behaviour: no delay params -> click immediately.
    clock2 = FakeClock()
    site2 = TimedSite(clock2, end_after=1)
    bot2 = BotController(
        TimedEngine(clock2, 0.2), site2, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        sleep=clock2.sleep, clock=clock2.now,
    )
    assert bot2.delay_policy is None
    assert bot2.run().status == "ended"
    assert site2.clicks[0][0] == pytest.approx(0.2, abs=1e-9)

    # delay_policy=None with legacy fixed delay: unchanged behaviour (0.75 s total).
    clock3 = FakeClock()
    site3 = TimedSite(clock3, end_after=1)
    bot3 = BotController(
        TimedEngine(clock3, 0.2), site3, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_min=0.75, delay_max=0.75, delay_mode="fixed",
        sleep=clock3.sleep, clock=clock3.now,
    )
    assert bot3.run().status == "ended"
    assert site3.clicks[0][0] == pytest.approx(0.75, abs=1e-9)


def test_policy_move_index_counts_our_stones_when_playing_white():
    clock = FakeClock()
    # Black (opponent) opened at (7, 7); it is our (White) turn.
    site = TimedSite(
        clock,
        my_color="white",
        opponent_replies=[(14, 0), (14, 2), (14, 4)],
        end_after=3,
        initial_moves=[(7, 7, BLACK)],
    )
    engine = TimedEngine(clock, 0.1, order=[(0, 0), (0, 2), (0, 4)])
    policy = RecordingPolicy([0.4, 0.2, 0.0])
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    assert result.my_color == "white"
    assert policy.calls == [0, 1, 2]  # white stones on the board before each move
    clicked = [t for t, _, _ in site.clicks]
    assert clicked == pytest.approx([0.4, 0.6, 0.7], abs=1e-9)
    assert [stone for _, _, stone in site.moves] == [BLACK, WHITE, BLACK, WHITE, BLACK, WHITE, BLACK]


def test_policy_move_index_uses_inferred_color_when_adapter_reports_none():
    clock = FakeClock()
    site = TimedSite(
        clock,
        my_color="white",
        report_color=False,  # adapter does not report my_color; inferred from counts
        opponent_replies=[(14, 0)],
        end_after=2,
        initial_moves=[(7, 7, BLACK)],
    )
    engine = TimedEngine(clock, 0.1, order=[(0, 0), (0, 2)])
    policy = RecordingPolicy([0.3, 0.3])
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    assert result.my_color == "white"
    assert policy.calls == [0, 1]
    clicked = [t for t, _, _ in site.clicks]
    assert clicked == pytest.approx([0.3, 0.6], abs=1e-9)


def test_real_delay_policy_schedule_drives_controller():
    clock = FakeClock()
    site = TimedSite(
        clock,
        opponent_replies=[(14, 0), (14, 2)],
        end_after=3,
    )
    engine = TimedEngine(clock, 0.0, order=[(0, 0), (0, 2), (0, 4)])
    policy = DelayPolicy(
        mode="uniform", min_s=9.0, max_s=10.0, seed=42, schedule=[0.2, 0.4, 0.6]
    )
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    clicked = [t for t, _, _ in site.clicks]
    # cumulative: 0.2, then +0.4, then +0.6 (schedule overrides the 9..10 s range)
    assert clicked == pytest.approx([0.2, 0.6, 1.2], abs=1e-9)


def test_real_delay_policy_long_think_reaches_controller():
    clock = FakeClock()
    site = TimedSite(clock, opponent_replies=[(14, 0)], end_after=2)
    engine = TimedEngine(clock, 0.0, order=[(0, 0), (0, 2)])
    policy = DelayPolicy(
        mode="fixed", min_s=0.25, schedule=[0.25], long_think_prob=1.0, long_think_extra=1.0
    )
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, confirm_timeout=0.2,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    assert bot.run().status == "ended"
    clicked = [t for t, _, _ in site.clicks]
    assert clicked == pytest.approx([1.25, 2.5], abs=1e-9)


def test_policy_in_dry_run_samples_once_per_position_and_never_clicks():
    class PollLimitSite(OneMoveSite):
        def __init__(self, clock, limit):
            super().__init__(clock)
            self.limit = limit
            self.polls = 0

        def snapshot(self):
            snap = super().snapshot()
            self.polls += 1
            if self.polls > self.limit:
                self.in_game = False
            return snap

    clock = FakeClock()
    site = PollLimitSite(clock, limit=5)
    engine = FirstEmptyEngine()
    policy = RecordingPolicy([0.5])
    bot = BotController(
        engine, site, time_ms=10, poll_interval=0.0, dry_run=True,
        delay_policy=policy, sleep=clock.sleep, clock=clock.now,
    )
    result = bot.run()
    assert result.status == "ended"
    assert site.clicked_at is None
    assert len(site.moves) == 0
    assert len(engine.calls) == 1  # hint only once for the unchanged position
    assert policy.calls == [0]  # sampled once per distinct position, not per poll


def test_controller_rejects_invalid_delay_policy():
    clock = FakeClock()
    site = TimedSite(clock, end_after=1)
    with pytest.raises(ValueError):
        BotController(FirstEmptyEngine(), site, delay_policy=object())
    with pytest.raises(ValueError):
        BotController(FirstEmptyEngine(), site, delay_policy="not-a-policy")
    # a duck-typed object with a callable sample() is accepted
    assert BotController(FirstEmptyEngine(), site, delay_policy=RecordingPolicy([0.0])).delay_policy is not None
