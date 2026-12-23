"""Medians with bootstrap intervals, and ratios of medians with theirs.

The intervals are scipy.stats.bootstrap percentile intervals, following
Kalibera and Jones (ISMM 2013) for a ratio of two versions' times and
Laaber et al. (EMSE 2019) for intervals on cloud measurements.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats

LEVEL = 0.95
RESAMPLES = 9_999


@dataclass(frozen=True)
class Estimate:
    median: float
    low: float
    high: float
    min: float
    max: float
    n: int


def _interval(interval: tuple[float, float], point: float) -> tuple[float, float]:
    low, high = interval
    if np.isnan(low) or np.isnan(high):
        return point, point
    return float(low), float(high)


def median(xs: list[float], seed: int = 0) -> Estimate:
    a = np.asarray(xs, dtype=float)
    point = float(np.median(a))
    if len(a) < 2 or np.ptp(a) == 0:
        return Estimate(point, point, point, float(a.min()), float(a.max()), len(a))
    r = stats.bootstrap(
        (a,),
        np.median,
        confidence_level=LEVEL,
        n_resamples=RESAMPLES,
        method="percentile",
        rng=np.random.default_rng(seed),
    )
    low, high = _interval(r.confidence_interval, point)
    lo, hi = float(a.min()), float(a.max())
    return Estimate(point, min(max(low, lo), point), max(min(high, hi), point), lo, hi, len(a))


def ratio(num: list[float], den: list[float], seed: int = 0) -> Estimate:
    """median(num) / median(den), with an independent two-sample bootstrap."""
    a, b = np.asarray(num, dtype=float), np.asarray(den, dtype=float)
    point = float(np.median(a) / np.median(b))
    ratios = a[:, None] / b[None, :]
    if len(a) < 2 or len(b) < 2 or (np.ptp(a) == 0 and np.ptp(b) == 0):
        return Estimate(point, point, point, float(ratios.min()), float(ratios.max()), len(a))

    def statistic(x: np.ndarray, y: np.ndarray, axis: int = -1) -> np.ndarray:
        return np.median(x, axis=axis) / np.median(y, axis=axis)

    r = stats.bootstrap(
        (a, b),
        statistic,
        confidence_level=LEVEL,
        n_resamples=RESAMPLES,
        method="percentile",
        rng=np.random.default_rng(seed),
    )
    low, high = _interval(r.confidence_interval, point)
    return Estimate(point, low, high, float(ratios.min()), float(ratios.max()), len(a))
