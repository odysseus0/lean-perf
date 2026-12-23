import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from lean_perf.plan import orders
from lean_perf.stats import median, ratio

times = st.lists(st.floats(1, 1e6, allow_nan=False), min_size=2, max_size=12)
bootstrap_is_slow = settings(deadline=None, max_examples=30)


@bootstrap_is_slow
@given(times)
def test_median_interval_brackets_the_median_inside_the_range(xs: list[float]):
    e = median(xs)
    assert e.min <= e.low <= e.median <= e.high <= e.max
    assert e.median == np.median(xs)


@bootstrap_is_slow
@given(times, st.floats(0.01, 100, allow_nan=False))
def test_ratio_of_a_scaled_copy_is_the_scale(xs: list[float], k: float):
    e = ratio([x * k for x in xs], xs)
    assert np.isclose(e.median, k)


@bootstrap_is_slow
@given(times, times)
def test_ratio_interval_brackets_the_point(a: list[float], b: list[float]):
    e = ratio(a, b)
    assert e.low <= e.median * (1 + 1e-9)
    assert e.median <= e.high * (1 + 1e-9)
    assert e.min <= e.median <= e.max


@given(
    st.lists(st.text(min_size=1), min_size=1, max_size=8, unique=True),
    st.integers(1, 20),
    st.integers(0, 2**32),
)
def test_every_round_runs_every_variant_once(labels: list[str], rounds: int, seed: int):
    plan = orders(labels, rounds, seed)
    assert len(plan) == rounds
    assert all(sorted(r) == sorted(labels) for r in plan)
    assert plan == orders(labels, rounds, seed)


def test_orders_vary_between_rounds():
    plan = orders([str(i) for i in range(6)], 10, 1)
    assert len({tuple(r) for r in plan}) > 1
