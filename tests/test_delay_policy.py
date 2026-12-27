"""Unit tests for gomoku_bot.delay_policy (pure standard library, offline)."""

from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gomoku_bot.delay_policy import DISTRIBUTIONS, DelayPolicy, parse_schedule


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


# --------------------------------------------------------------------------
# DISTRIBUTIONS / parse_schedule
# --------------------------------------------------------------------------
def test_distributions_constant():
    assert isinstance(DISTRIBUTIONS, tuple)
    assert DISTRIBUTIONS == ("uniform", "fixed", "normal", "lognormal")


@pytest.mark.parametrize("text", ["", "   ", "\t\n  \r\n", None, " \u3000 "])
def test_parse_schedule_blank_returns_empty(text):
    assert parse_schedule(text) == []


@pytest.mark.parametrize(
    "text, expected",
    [
        ("2,1.5, 1", [2.0, 1.5, 1.0]),
        (" 0.5 , 0.25 ", [0.5, 0.25]),
        ("0", [0.0]),
        ("1.25", [1.25]),
        ("0,0,0", [0.0, 0.0, 0.0]),
        ("2，1.5", [2.0, 1.5]),  # full-width comma
        ("1e-1, 2.5e0", [0.1, 2.5]),
        ("+1, .5", [1.0, 0.5]),
    ],
)
def test_parse_schedule_valid(text, expected):
    values = parse_schedule(text)
    assert values == expected
    assert all(isinstance(v, float) for v in values)


@pytest.mark.parametrize(
    "text",
    [
        "abc",
        "1,abc,2",
        "1,,2",
        "1,",
        ",1",
        "1, ,2",
        "-1",
        "1,-0.5",
        "nan",
        "1,inf",
        "-inf",
        "1 2",
        "1;2",
        "--1",
    ],
)
def test_parse_schedule_invalid_raises_value_error(text):
    with pytest.raises(ValueError) as excinfo:
        parse_schedule(text)
    assert _has_chinese(str(excinfo.value))


@pytest.mark.parametrize("bad", [123, 1.5, [1.0, 2.0], ("1",), {"a": 1}, b"1,2"])
def test_parse_schedule_non_string_raises_value_error(bad):
    with pytest.raises(ValueError) as excinfo:
        parse_schedule(bad)
    assert _has_chinese(str(excinfo.value))


# --------------------------------------------------------------------------
# Constructor validation and exposed attributes
# --------------------------------------------------------------------------
def test_defaults_and_attributes():
    policy = DelayPolicy()
    assert policy.mode == "uniform"
    assert policy.min_s == 0.0 and isinstance(policy.min_s, float)
    assert policy.max_s is None
    assert policy.seed is None
    assert policy.long_think_prob == 0.0
    assert policy.long_think_extra == 0.0
    assert policy.schedule == []
    # uniform with no upper bound degenerates to min_s
    assert policy.sample() == 0.0
    assert isinstance(policy.sample(), float)

    custom = DelayPolicy(
        mode="fixed",
        min_s=1,
        max_s=3,
        seed=7,
        long_think_prob=0.25,
        long_think_extra=0.5,
        schedule=[],
    )
    assert custom.mode == "fixed"
    assert custom.min_s == 1.0 and isinstance(custom.min_s, float)
    assert custom.max_s == 3.0 and isinstance(custom.max_s, float)
    assert custom.seed == 7
    assert custom.long_think_prob == 0.25
    assert custom.long_think_extra == 0.5
    assert custom.schedule == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "FIXED", "min_s": 1.5},
        {"mode": " Normal ", "min_s": 1.0, "max_s": 3.0},
        {"mode": "LogNormal", "min_s": 0.5, "max_s": 2.0},
        {"min_s": 0, "max_s": 0},
        {"min_s": 2.0, "max_s": 2.0},
        {"long_think_prob": 0},
        {"long_think_prob": 1},
        {"long_think_extra": 0},
        {"schedule": [0.0, 0.5]},
    ],
)
def test_constructor_accepts_boundaries(kwargs):
    policy = DelayPolicy(**kwargs)
    assert isinstance(policy.sample(0), float)


def test_mode_is_normalised_to_lowercase():
    assert DelayPolicy(mode="FIXED", min_s=1.5).mode == "fixed"
    assert DelayPolicy(mode="  Normal ", min_s=1.0, max_s=3.0).mode == "normal"
    assert DelayPolicy(mode="LogNormal", min_s=0.5, max_s=2.0).mode == "lognormal"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": "gauss"},
        {"mode": ""},
        {"mode": None},
        {"mode": 123},
        {"min_s": -0.1},
        {"min_s": float("nan")},
        {"min_s": float("inf")},
        {"min_s": "1.0"},
        {"min_s": True},
        {"min_s": None},
        {"min_s": 2.0, "max_s": 1.0},
        {"min_s": 0.0, "max_s": -1.0},
        {"min_s": 0.0, "max_s": float("inf")},
        {"min_s": 0.0, "max_s": float("nan")},
        {"max_s": "2.0"},
        {"long_think_prob": -0.01},
        {"long_think_prob": 1.01},
        {"long_think_prob": float("nan")},
        {"long_think_prob": "0.5"},
        {"long_think_prob": True},
        {"long_think_extra": -0.1},
        {"long_think_extra": float("nan")},
        {"long_think_extra": "1"},
        {"long_think_extra": True},
        {"schedule": [-1]},
        {"schedule": [0.5, -0.1]},
        {"schedule": [float("nan")]},
        {"schedule": [float("inf")]},
        {"schedule": ["1"]},
        {"schedule": [True]},
        {"schedule": [None]},
        {"schedule": 5},
        {"schedule": b"1,2"},
        {"schedule": "1,abc"},
    ],
)
def test_constructor_invalid_arguments_raise_chinese_value_error(kwargs):
    with pytest.raises(ValueError) as excinfo:
        DelayPolicy(**kwargs)
    assert _has_chinese(str(excinfo.value))


# --------------------------------------------------------------------------
# fixed
# --------------------------------------------------------------------------
def test_fixed_mode_always_returns_min_s():
    policy = DelayPolicy(mode="fixed", min_s=1.25, max_s=3.0, seed=1)
    assert [policy.sample(i) for i in range(25)] == [1.25] * 25
    # fixed ignores max_s / distribution draws; max_s=None is also fine
    bare = DelayPolicy(mode="fixed", min_s=0.75)
    assert [bare.sample(i) for i in range(10)] == [0.75] * 10
    assert bare.sample(-4) == 0.75


# --------------------------------------------------------------------------
# uniform
# --------------------------------------------------------------------------
def test_uniform_range_and_spread():
    policy = DelayPolicy(mode="uniform", min_s=0.5, max_s=2.5, seed=123)
    values = [policy.sample(i) for i in range(400)]
    assert all(isinstance(v, float) for v in values)
    assert all(0.5 <= v <= 2.5 for v in values)
    assert len(set(values)) > 100
    assert min(values) < 0.8
    assert max(values) > 2.2


def test_uniform_is_reproducible_with_same_seed():
    policy_a = DelayPolicy(mode="uniform", min_s=0.8, max_s=2.0, seed=2024)
    policy_b = DelayPolicy(mode="uniform", min_s=0.8, max_s=2.0, seed=2024)
    seq_a = [policy_a.sample(i) for i in range(60)]
    seq_b = [policy_b.sample(i) for i in range(60)]
    assert seq_a == seq_b
    assert len(set(seq_a)) > 10


def test_different_seeds_produce_different_sequences():
    a = DelayPolicy(mode="uniform", min_s=0.0, max_s=1.0, seed=1)
    b = DelayPolicy(mode="uniform", min_s=0.0, max_s=1.0, seed=2)
    seq_a = [a.sample(i) for i in range(30)]
    seq_b = [b.sample(i) for i in range(30)]
    assert seq_a != seq_b


def test_uniform_respects_odd_bounds_without_overshoot():
    # 0.1 + 0.2 style float addition must never push a sample past max_s.
    for seed in range(20):
        policy = DelayPolicy(mode="uniform", min_s=0.1, max_s=0.3, seed=seed)
        for i in range(100):
            value = policy.sample(i)
            assert 0.1 <= value <= 0.3


# --------------------------------------------------------------------------
# normal
# --------------------------------------------------------------------------
def test_normal_range_mean_and_reproducibility():
    policy = DelayPolicy(mode="normal", min_s=1.0, max_s=4.0, seed=11)
    values = [policy.sample(i) for i in range(3000)]
    assert all(1.0 <= v <= 4.0 for v in values)
    mean = sum(values) / len(values)
    assert 2.2 <= mean <= 2.8  # centred on (1 + 4) / 2 = 2.5
    interior = sum(1 for v in values if 1.0 < v < 4.0)
    assert interior > 0.95 * len(values)
    assert min(values) < 1.8 and max(values) > 3.2

    again = [DelayPolicy(mode="normal", min_s=1.0, max_s=4.0, seed=11).sample(i) for i in range(40)]
    fresh = [DelayPolicy(mode="normal", min_s=1.0, max_s=4.0, seed=11).sample(i) for i in range(40)]
    assert again == fresh


def test_normal_degenerate_range_returns_mean():
    policy = DelayPolicy(mode="normal", min_s=2.0, max_s=2.0, seed=5)
    assert [policy.sample(i) for i in range(10)] == [2.0] * 10
    no_upper = DelayPolicy(mode="normal", min_s=1.5)
    assert [no_upper.sample(i) for i in range(10)] == [1.5] * 10


# --------------------------------------------------------------------------
# lognormal
# --------------------------------------------------------------------------
def test_lognormal_range_median_and_reproducibility():
    policy = DelayPolicy(mode="lognormal", min_s=0.5, max_s=2.0, seed=5)
    values = [policy.sample(i) for i in range(2000)]
    assert all(math.isfinite(v) for v in values)
    assert all(0.5 <= v <= 2.0 for v in values)
    ordered = sorted(values)
    median = ordered[len(ordered) // 2]
    # geometric centre of [0.5, 2.0] is 1.0
    assert 0.85 <= median <= 1.15
    assert min(values) < 0.9
    assert max(values) > 1.1

    seq_a = [DelayPolicy(mode="lognormal", min_s=0.5, max_s=2.0, seed=5).sample(i) for i in range(30)]
    seq_b = [DelayPolicy(mode="lognormal", min_s=0.5, max_s=2.0, seed=5).sample(i) for i in range(30)]
    assert seq_a == seq_b


def test_lognormal_with_zero_lower_bound_uses_positive_floor():
    policy = DelayPolicy(mode="lognormal", min_s=0.0, max_s=1.0, seed=8)
    values = [policy.sample(i) for i in range(1000)]
    assert all(math.isfinite(v) and 0.0 <= v <= 1.0 for v in values)
    assert sum(1 for v in values if v > 0.01) > 500

    # no upper bound at all -> degenerate to min_s
    degenerate = DelayPolicy(mode="lognormal", min_s=0.0)
    assert degenerate.sample(0) == 0.0


def test_lognormal_tiny_range_does_not_crash():
    for lo, hi in [(0.0, 1e-9), (1e-12, 2e-12), (0.0, 1e-12)]:
        policy = DelayPolicy(mode="lognormal", min_s=lo, max_s=hi, seed=1)
        for i in range(20):
            value = policy.sample(i)
            assert math.isfinite(value)
            assert lo <= value <= hi


def test_all_distributions_stay_non_negative_with_default_bounds():
    for mode in DISTRIBUTIONS:
        for min_s, max_s in [(0.0, None), (0.0, 0.0), (0.0, 1.0), (0.3, 0.3), (0.3, 2.7)]:
            policy = DelayPolicy(mode=mode, min_s=min_s, max_s=max_s, seed=3)
            values = [policy.sample(i) for i in range(50)]
            assert all(isinstance(v, float) and v >= 0.0 for v in values)
            upper = max_s if max_s is not None else min_s
            assert all(min_s <= v <= upper for v in values)


# --------------------------------------------------------------------------
# schedule
# --------------------------------------------------------------------------
def test_schedule_overrides_distribution_and_clamps_index():
    policy = DelayPolicy(
        mode="uniform",
        min_s=9.0,
        max_s=10.0,
        seed=1,
        schedule=[0.1, 0.2, 0.3],
    )
    assert policy.sample(0) == 0.1
    assert policy.sample(1) == 0.2
    assert policy.sample(2) == 0.3
    assert policy.sample(3) == 0.3
    assert policy.sample(999) == 0.3
    assert policy.sample(-1) == 0.1
    assert policy.sample(-999) == 0.1
    # repeated calls at the same index are stable and consume no RNG
    assert [policy.sample(0) for _ in range(5)] == [0.1] * 5


def test_schedule_values_are_not_clipped_to_min_max():
    policy = DelayPolicy(mode="fixed", min_s=1.0, max_s=2.0, schedule=[0.01, 5.0])
    assert policy.sample(0) == 0.01
    assert policy.sample(1) == 5.0


def test_schedule_accepts_string_generator_and_ignores_empty():
    from_text = DelayPolicy(schedule="2, 1.5, 1")
    assert from_text.schedule == [2.0, 1.5, 1.0]
    assert from_text.sample(0) == 2.0
    assert from_text.sample(1) == 1.5
    assert from_text.sample(9) == 1.0

    from_gen = DelayPolicy(schedule=(x for x in (0.4, 0.6)))
    assert from_gen.schedule == [0.4, 0.6]
    assert from_gen.sample(1) == 0.6

    empty_list = DelayPolicy(mode="fixed", min_s=1.0, schedule=[])
    assert empty_list.sample(0) == 1.0
    empty_text = DelayPolicy(mode="fixed", min_s=1.0, schedule="  ")
    assert empty_text.sample(0) == 1.0


def test_schedule_attribute_is_a_defensive_copy():
    source = [0.5, 1.0]
    policy = DelayPolicy(schedule=source)
    source[0] = 7.0
    source.append(9.0)
    assert policy.schedule == [0.5, 1.0]
    assert policy.sample(0) == 0.5


def test_schedule_index_sequences_are_reproducible():
    indices = [0, 5, 2, -3, 1, 100, 0]
    a = DelayPolicy(schedule=[1.0, 2.0, 3.0], seed=42)
    b = DelayPolicy(schedule=[1.0, 2.0, 3.0], seed=42)
    assert [a.sample(i) for i in indices] == [b.sample(i) for i in indices]
    assert [a.sample(i) for i in indices] == [1.0, 3.0, 3.0, 1.0, 2.0, 3.0, 1.0]


# --------------------------------------------------------------------------
# long think
# --------------------------------------------------------------------------
def test_long_think_prob_zero_never_adds():
    base = DelayPolicy(mode="uniform", min_s=0.5, max_s=1.5, seed=3)
    with_extra = DelayPolicy(
        mode="uniform", min_s=0.5, max_s=1.5, seed=3, long_think_prob=0.0, long_think_extra=10.0
    )
    assert [base.sample(i) for i in range(40)] == [with_extra.sample(i) for i in range(40)]
    fixed = DelayPolicy(mode="fixed", min_s=0.5, long_think_prob=0.0, long_think_extra=10.0)
    assert [fixed.sample(i) for i in range(10)] == [0.5] * 10


def test_long_think_prob_one_always_adds_and_can_exceed_max():
    base = DelayPolicy(mode="uniform", min_s=0.5, max_s=1.5, seed=77)
    boosted = DelayPolicy(
        mode="uniform", min_s=0.5, max_s=1.5, seed=77, long_think_prob=1.0, long_think_extra=3.0
    )
    seq_base = [base.sample(i) for i in range(40)]
    seq_boosted = [boosted.sample(i) for i in range(40)]
    assert seq_boosted == [v + 3.0 for v in seq_base]
    assert all(3.5 <= v <= 4.5 for v in seq_boosted)  # beyond max_s on purpose
    assert all(v > 1.5 for v in seq_boosted)

    fixed = DelayPolicy(mode="fixed", min_s=1.0, long_think_prob=1.0, long_think_extra=2.0)
    assert [fixed.sample(i) for i in range(5)] == [3.0] * 5


def test_long_think_fraction_and_extra_zero():
    policy = DelayPolicy(mode="fixed", min_s=0.0, long_think_prob=0.5, long_think_extra=2.0, seed=123)
    values = [policy.sample(i) for i in range(4000)]
    assert set(values) <= {0.0, 2.0}
    boosted = sum(1 for v in values if v == 2.0)
    assert 0.45 * len(values) <= boosted <= 0.55 * len(values)

    zero_extra = DelayPolicy(mode="fixed", min_s=0.75, long_think_prob=1.0, long_think_extra=0.0)
    assert [zero_extra.sample(i) for i in range(10)] == [0.75] * 10


def test_long_think_same_seed_same_add_positions():
    a = DelayPolicy(mode="uniform", min_s=0.0, max_s=1.0, seed=31, long_think_prob=0.5, long_think_extra=2.0)
    b = DelayPolicy(mode="uniform", min_s=0.0, max_s=1.0, seed=31, long_think_prob=0.5, long_think_extra=5.0)
    seq_a = [a.sample(i) for i in range(200)]
    seq_b = [b.sample(i) for i in range(200)]
    boosted = 0
    for va, vb in zip(seq_a, seq_b):
        if math.isclose(vb - va, 3.0, abs_tol=1e-12):
            boosted += 1  # both drew "long think": extra differs by 5 - 2 seconds
        else:
            assert va == vb  # neither drew "long think": same base delay
    assert boosted > 50
    # Every boosted sample of policy ``a`` sits exactly 2 s above its base [0, 1].
    assert all(0.0 <= v <= 1.0 or 2.0 <= v <= 3.0 for v in seq_a)


def test_long_think_combines_with_schedule():
    policy = DelayPolicy(schedule=[1.0, 2.0], long_think_prob=1.0, long_think_extra=0.5, seed=1)
    assert policy.sample(0) == 1.5
    assert policy.sample(1) == 2.5
    assert policy.sample(5) == 2.5

    alternating = DelayPolicy(
        schedule=[0.5], long_think_prob=0.5, long_think_extra=1.0, seed=2026
    )
    values = [alternating.sample(i) for i in range(600)]
    assert set(values) <= {0.5, 1.5}
    assert 0.35 * len(values) <= sum(1 for v in values if v == 1.5) <= 0.65 * len(values)


# --------------------------------------------------------------------------
# misc API details
# --------------------------------------------------------------------------
def test_sample_accepts_keyword_and_rejects_bad_index():
    policy = DelayPolicy(schedule=[0.25, 0.5])
    assert policy.sample(move_index=1) == 0.5
    assert policy.sample(move_index=0) == 0.25
    for bad in ("abc", None, float("nan")):
        with pytest.raises(ValueError) as excinfo:
            policy.sample(bad)
        assert _has_chinese(str(excinfo.value))


def test_replay_with_same_seed_and_interleaved_indices():
    # Same seed + same call sequence => identical results, whatever indices are used.
    indices = [0, 0, 3, 1, 1, 2, 0]
    seq_a = []
    policy_a = DelayPolicy(mode="normal", min_s=0.2, max_s=1.8, seed=9, long_think_prob=0.3, long_think_extra=1.0)
    for i in indices:
        seq_a.append(policy_a.sample(i))
    policy_b = DelayPolicy(mode="normal", min_s=0.2, max_s=1.8, seed=9, long_think_prob=0.3, long_think_extra=1.0)
    seq_b = [policy_b.sample(i) for i in indices]
    assert seq_a == seq_b
    assert all(v >= 0.2 for v in seq_a)
