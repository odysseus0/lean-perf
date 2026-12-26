"""Everything `lean-perf check` tests under one root: counts, Claims and Witnesses."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from lean_perf import claims, summary, witnesses
from lean_perf.models import Claims, Experiments, Run, Witnesses

Lines = list[tuple[str, str]]


def latest(results: Path, name: str) -> Run | None:
    for path in sorted(results.glob(f"{name}-*.json"), reverse=True):
        run = Run.model_validate_json(path.read_text())
        if run.experiment == name:
            return run
    return None


def _experiment(name: str, run: Run, df: pl.DataFrame, counts: list[str]) -> Lines:
    out: Lines = []
    if not run.isolated:
        out.append(("WARN", f"{name}: run with --unisolated, no isolation and no counters"))
    if run.machine.settings.get("boost") == "on":
        out.append(
            ("WARN", f"{name}: the CPU could raise its clock (boost on), so times may drift")
        )
    if bad := df.filter(df["exitcode"] != 0).height:
        out.append(("FAIL", f"{name}: {bad} runs exited non-zero"))
    if m := int(df["multiplexed"].sum()):
        out.append(("WARN", f"{name}: {m} runs had multiplexed counters (scaled by perf)"))
    if counts:
        v = claims.counts(df, counts)
        out.append((v.status, f"{name} counts: {v.detail}"))
    return out


def lines(root: Path, results: Path) -> Lines:
    """One status and sentence for each thing checked."""
    out: Lines = []
    spec = root / "experiments.toml"
    loaded = Experiments.load(spec) if spec.exists() else Experiments(programs={}, experiments={})
    experiments = loaded.experiments
    frames: dict[str, pl.DataFrame] = {}
    for name, e in experiments.items():
        run = latest(results, name)
        if run is not None:
            frames[name] = summary.frame(run, loaded)
            out += _experiment(name, run, frames[name], e.counts)
    if (path := root / "claims.toml").exists():
        for cid, c in Claims.load(path).claims.items():
            exact = set(experiments[c.experiment].counts) if c.experiment in experiments else set()
            v = claims.check(c, frames.get(c.experiment), exact)
            out.append((v.status, f"{cid}: {v.detail}"))
    if (path := root / "witnesses.toml").exists():
        for wid, w in Witnesses.load(path).witnesses.items():
            v = witnesses.check(root / "results" / "witnesses" / f"{wid}.txt", w)
            out.append((v.status, f"witness {wid}: {v.detail}"))
    return out


def check(root: Path, results: Path, *, strict: bool = False) -> int:
    out = lines(root, results)
    for status, detail in out:
        print(f"{status:7} {detail}")
    statuses = {status for status, _ in out}
    if "MISSING" in statuses:
        print("MISSING is not a pass: it was not measured here (--strict fails on it)")
    return int("FAIL" in statuses or (strict and "MISSING" in statuses))
