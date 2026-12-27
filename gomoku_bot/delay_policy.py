"""Per-move delay sampling policies for the gomoku bot (pure standard library).

The controller already supports a simple delay (``delay_min`` / ``delay_max`` /
``delay_mode`` / ``delay_seed``).  This module adds a richer stand-alone policy
object that can be plugged into :class:`gomoku_bot.controller.BotController`
through its ``delay_policy=`` argument:

* ``uniform``   -- uniform draw on ``[min_s, max_s]`` (``max_s=None`` -> ``min_s``)
* ``fixed``     -- always ``min_s``
* ``normal``    -- Gaussian centred on the range midpoint with standard
                   deviation ``(max_s - min_s) / 6`` (i.e. +-3 sigma covers the
                   range), clipped to ``[min_s, max_s]``
* ``lognormal`` -- log-normal whose log-space mean / std are derived from the
                   log of the range bounds (``min_s <= 0`` uses a tiny positive
                   floor), clipped to ``[min_s, max_s]``
* ``schedule``  -- explicit per-move list of seconds; when non-empty it takes
                   precedence over the distribution above.  ``move_index`` is
                   clamped into ``[0, len(schedule) - 1]`` so the last value is
                   held for the rest of the game.
* long think   -- with probability ``long_think_prob`` the sample gets
                   ``long_think_extra`` seconds added on top of the base delay.
                   The extra is allowed to exceed ``max_s`` on purpose.

A policy owns a private ``random.Random(seed)`` instance, so two policies built
with the same seed and called with the same sequence of ``move_index`` values
produce exactly the same sequence of delays.  Returned delays are plain
``float`` values >= 0 (not rounded; callers may round for display).
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable
from typing import Any, List, Optional, Tuple

DISTRIBUTIONS: Tuple[str, ...] = ("uniform", "fixed", "normal", "lognormal")

# When ``min_s <= 0`` a log-normal has no positive lower bound to work with, so
# the lower bound is replaced by ``max(max_s * _LOGNORMAL_REL_FLOOR, _MIN_FLOOR)``
# (kept strictly below ``max_s``).
_LOGNORMAL_REL_FLOOR = 1e-3
_MIN_FLOOR = 1e-9


def _check_number(value: Any, name: str) -> float:
    """Return ``value`` as a finite float or raise a Chinese ValueError."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name}必须是数字，当前为 {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name}必须是有限数字（不能是 nan/inf），当前为 {value!r}")
    return number


def parse_schedule(text: Optional[str]) -> List[float]:
    """Parse a comma separated per-move delay schedule, e.g. ``"2, 1.5, 1"``.

    * ``None`` / empty / whitespace-only text -> ``[]``
    * ASCII ``,`` and full-width ``，`` are both accepted as separators
    * every item must be a finite, non-negative number; an empty item, a
      non-numeric item, ``nan``/``inf`` or a negative number raises a Chinese
      ``ValueError``.
    """
    if text is None:
        return []
    if not isinstance(text, str):
        raise ValueError(
            f"延迟计划必须是逗号分隔的字符串，当前类型为 {type(text).__name__}"
        )
    stripped = text.strip()
    if not stripped:
        return []
    parts = stripped.replace("，", ",").split(",")
    values: List[float] = []
    for position, raw in enumerate(parts, start=1):
        item = raw.strip()
        if not item:
            raise ValueError(
                f"延迟计划第 {position} 项为空，请检查逗号分隔（原文：{text!r}）"
            )
        try:
            number = float(item)
        except ValueError:
            raise ValueError(f"延迟计划第 {position} 项不是数字：{item!r}") from None
        if not math.isfinite(number):
            raise ValueError(f"延迟计划第 {position} 项必须是有限数字：{item!r}")
        if number < 0:
            raise ValueError(f"延迟计划第 {position} 项不能为负数：{item!r}")
        values.append(number)
    return values


class DelayPolicy:
    """Sample a per-move thinking delay in seconds.

    Parameters
    ----------
    mode:
        One of :data:`DISTRIBUTIONS` (case-insensitive).
    min_s, max_s:
        Delay range in seconds.  ``min_s >= 0``; ``max_s`` is ``None`` (meaning
        "same as ``min_s``", i.e. a fixed delay) or a number ``>= min_s``.
    seed:
        Seed for the private RNG; ``None`` picks fresh system entropy.
    long_think_prob:
        Probability in ``[0, 1]`` of adding the long-think bonus to a sample.
    long_think_extra:
        Seconds added on a long-think sample (``>= 0``).
    schedule:
        Optional explicit per-move delay list (numbers, or a comma separated
        string parsed by :func:`parse_schedule`).  When non-empty it overrides
        the distribution.
    """

    def __init__(
        self,
        mode: str = "uniform",
        min_s: float = 0.0,
        max_s: Optional[float] = None,
        seed: Any = None,
        long_think_prob: float = 0.0,
        long_think_extra: float = 0.0,
        schedule: Any = None,
    ) -> None:
        if not isinstance(mode, str) or mode.strip().lower() not in DISTRIBUTIONS:
            raise ValueError(
                f"延迟策略模式 mode 无效：{mode!r}，可选值为 "
                + " / ".join(DISTRIBUTIONS)
            )
        self.mode: str = mode.strip().lower()

        lower = _check_number(min_s, "延迟下限 min_s ")
        if lower < 0:
            raise ValueError(f"延迟下限 min_s 不能为负数，当前为 {min_s!r}")
        self.min_s: float = lower

        if max_s is None:
            self.max_s: Optional[float] = None
        else:
            upper = _check_number(max_s, "延迟上限 max_s ")
            if upper < self.min_s:
                raise ValueError(
                    f"延迟上限 max_s（{max_s!r}）不能小于下限 min_s（{min_s!r}）"
                )
            self.max_s = upper

        prob = _check_number(long_think_prob, "长思考概率 long_think_prob ")
        if not 0.0 <= prob <= 1.0:
            raise ValueError(
                f"长思考概率 long_think_prob 必须在 0 到 1 之间，当前为 {long_think_prob!r}"
            )
        self.long_think_prob: float = prob

        extra = _check_number(long_think_extra, "长思考加时 long_think_extra ")
        if extra < 0:
            raise ValueError(
                f"长思考加时 long_think_extra 不能为负数，当前为 {long_think_extra!r}"
            )
        self.long_think_extra: float = extra

        self.schedule: List[float] = self._normalise_schedule(schedule)
        self.seed = seed
        self._rng = random.Random(seed)

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _normalise_schedule(schedule: Any) -> List[float]:
        if schedule is None:
            return []
        if isinstance(schedule, str):
            return parse_schedule(schedule)
        if isinstance(schedule, (bytes, bytearray)) or not isinstance(schedule, Iterable):
            raise ValueError(
                "延迟计划 schedule 必须是数字序列或逗号分隔的字符串，"
                f"当前类型为 {type(schedule).__name__}"
            )
        out: List[float] = []
        for position, item in enumerate(schedule):
            number = _check_number(item, f"延迟计划 schedule 第 {position} 项")
            if number < 0:
                raise ValueError(
                    f"延迟计划 schedule 第 {position} 项不能为负数：{item!r}"
                )
            out.append(number)
        return out

    @staticmethod
    def _coerce_index(move_index: Any) -> int:
        try:
            return int(move_index)
        except (TypeError, ValueError):
            raise ValueError(f"move_index 必须是整数，当前为 {move_index!r}") from None

    def _upper(self) -> float:
        return self.max_s if self.max_s is not None else self.min_s

    def _clip(self, value: float) -> float:
        upper = self._upper()
        if value < self.min_s:
            return float(self.min_s)
        if value > upper:
            return float(upper)
        return float(value)

    def _sample_lognormal(self, lower: float, upper: float) -> float:
        """Log-normal draw whose log-space centre covers ``[lower, upper]``."""
        floor = lower if lower > 0 else max(upper * _LOGNORMAL_REL_FLOOR, _MIN_FLOOR)
        if floor >= upper:
            # Range too thin for the relative floor: fall back to the midpoint.
            floor = upper * 0.5
        if floor <= 0:
            return float(lower)
        log_lo = math.log(floor)
        log_hi = math.log(upper)
        mu = (log_lo + log_hi) / 2.0
        sigma = (log_hi - log_lo) / 6.0
        value = math.exp(self._rng.normalvariate(mu, sigma))
        return self._clip(value)

    def _long_think(self) -> bool:
        prob = self.long_think_prob
        if prob <= 0.0:
            return False
        if prob >= 1.0:
            return True
        return self._rng.random() < prob

    # -------------------------------------------------------------- public
    def sample(self, move_index: int = 0) -> float:
        """Return the delay in seconds for the move at 0-based ``move_index``.

        ``move_index`` is the number of our own stones already on the board
        (0 for our first move of the game).  With a non-empty ``schedule`` it
        selects the schedule entry (clamped to both ends) and the distribution
        is ignored; otherwise the distribution is sampled.
        """
        index = self._coerce_index(move_index)
        upper = self._upper()

        if self.schedule:
            slot = min(max(index, 0), len(self.schedule) - 1)
            base = float(self.schedule[slot])
        elif self.mode == "fixed" or upper <= self.min_s:
            # Degenerate range (max_s missing or == min_s): nothing to sample.
            base = float(self.min_s)
        elif self.mode == "uniform":
            base = self._clip(self._rng.uniform(self.min_s, upper))
        elif self.mode == "normal":
            mu = (self.min_s + upper) / 2.0
            sigma = (upper - self.min_s) / 6.0
            base = self._clip(self._rng.normalvariate(mu, sigma))
        else:  # lognormal
            base = self._sample_lognormal(self.min_s, upper)

        if self._long_think():
            base += self.long_think_extra
        return float(base)

    def __repr__(self) -> str:  # pragma: no cover - debugging helper
        return (
            "DelayPolicy(mode={0.mode!r}, min_s={0.min_s!r}, max_s={0.max_s!r}, "
            "seed={0.seed!r}, long_think_prob={0.long_think_prob!r}, "
            "long_think_extra={0.long_think_extra!r}, schedule={0.schedule!r})"
        ).format(self)
