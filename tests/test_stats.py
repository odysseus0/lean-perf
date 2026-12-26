import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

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


@pytest.mark.parametrize("noise", ["even", "with slow runs"])
def test_equal_versions_are_rarely_called_different(noise: str):
    """At 5%, more than 32 of 400 would be a 2.7 sigma surprise; the draws are seeded."""
    rng = np.random.default_rng(1)

    def runs() -> list[float]:
        spread = rng.normal(0, 0.02, 10) if noise == "even" else rng.lognormal(-4, 1, 10)
        return list(100 * (1 + spread))

    called = sum(not e.low <= 1 <= e.high for e in (ratio(runs(), runs()) for _ in range(400)))
    assert called <= 32
