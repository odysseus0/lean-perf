"""Check each claim against the newest results on one machine, and each experiment's counts."""

from __future__ import annotations

import itertools
from dataclasses import dataclass

import polars as pl

from lean_perf.models import Claim
from lean_perf.stats import Estimate, median, ratio
from lean_perf.summary import values


@dataclass(frozen=True)
class Verdict:
    status: str
    detail: str


def inside(x: float, claim: Claim) -> bool:
    assert claim.band is not None
    return claim.band.low <= x <= claim.band.high


def shown(e: Estimate) -> str:
    return f"{e.median:.4g} (95% CI {e.low:.4g} to {e.high:.4g})"


def counts(df: pl.DataFrame, keys: list[str]) -> Verdict:
    """Every run of every variant reports the same value of each count: the same work was done."""
    seen = []
    for key in keys:
        if key not in df.columns or df[key].null_count():
            return Verdict("FAIL", f"a run did not report {key}")
        distinct = df[key].unique().sort().to_list()
        if len(distinct) != 1:
            return Verdict("FAIL", f"{key} differs between runs: {distinct[:5]}")
        seen.append(f"{key}={distinct[0]:.0f}")
    return Verdict("PASS", f"every run reports {', '.join(seen)}")


def check(claim: Claim, df: pl.DataFrame | None, exact: set[str] | None = None) -> Verdict:
    """`exact` are metrics (the experiment's counts) whose every run, not the median, must lie in band."""
    exact = exact or set()
    if claim.kind == "source":
        return Verdict("SKIP", f"not reproduced here: {claim.source}")
    if df is None:
        return Verdict("MISSING", f"no results for experiment {claim.experiment}")
    if claim.kind == "ratio":
        a, b = values(df, claim.of, claim.metric), values(df, claim.to, claim.metric)
        if not a or not b:
            return Verdict("MISSING", f"no {claim.metric} for {claim.of} or {claim.to}")
        e = ratio(a, b)
        assert claim.band is not None
        return Verdict(
            "PASS" if inside(e.median, claim) else "FAIL",
            f"{claim.of}/{claim.to} {claim.metric} = {e.median:.3g} "
            f"(95% CI {e.low:.3g} to {e.high:.3g}), band {claim.band.low:g} to {claim.band.high:g}",
        )
    if claim.kind == "value":
        xs = values(df, claim.of, claim.metric)
        if not xs:
            return Verdict("MISSING", f"no {claim.metric} for {claim.of}")
        e = median(xs)
        assert claim.band is not None
        tested = (e.min, e.max) if claim.metric in exact else (e.median,)
        return Verdict(
            "PASS" if all(inside(x, claim) for x in tested) else "FAIL",
            f"{claim.of} {claim.metric} median {shown(e)}, range {e.min:.4g} to {e.max:.4g}, "
            f"band {claim.band.low:g} to {claim.band.high:g}",
        )
    series: list[list[float]] = []
    for label in claim.series:
        xs = values(df, label, claim.metric)
        if not xs:
            return Verdict("MISSING", f"no {claim.metric} for {label}")
        series.append(xs)
    estimates = [median(xs) for xs in series]
    medians = [e.median for e in estimates]
    listed = ", ".join(f"{s} {shown(e)}" for s, e in zip(claim.series, estimates, strict=True))
    if claim.kind == "order":
        steps = list(itertools.pairwise(medians))
        ok = (
            all(a < b for a, b in steps)
            if claim.direction == "rising"
            else all(a > b for a, b in steps)
        )
        pairs = zip(itertools.pairwise(claim.series), itertools.pairwise(series), strict=True)
        near = [f"{a} to {b}" for (a, b), (x, y) in pairs if _within_noise(x, y)]
        noise = f"; within noise: {', '.join(near)}" if near else ""
        return Verdict("PASS" if ok else "FAIL", f"{claim.direction}: {listed}{noise}")
    if claim.kind == "each":
        tested = [x for xs in series for x in xs] if claim.metric in exact else medians
        ok = all(inside(x, claim) for x in tested)
        return Verdict("PASS" if ok else "FAIL", f"each inside the band: {listed}")
    ok = all(inside(m / medians[0], claim) for m in medians)
    return Verdict("PASS" if ok else "FAIL", f"each within band of the first: {listed}")


def _within_noise(x: list[float], y: list[float]) -> bool:
    e = ratio(y, x)
    return e.low <= 1 <= e.high
