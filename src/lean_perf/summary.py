"""Per-sample metrics and per-variant summaries of a Run."""

from __future__ import annotations

import polars as pl

from lean_perf.models import Experiments, Run, Sample
from lean_perf.stats import Estimate, median


def number(text: str | None) -> float | None:
    try:
        return None if text is None else float(text)
    except ValueError:
        return None


def metrics(sample: Sample, experiments: Experiments, experiment: str) -> dict[str, float | None]:
    """ns, CPU ns and every counter per unit of work, the counts, peak memory and CPU pressure."""
    e = experiments.experiments[experiment]
    variant = next(v for v in e.variants if v.label == sample.label)
    units = number(sample.output.get(e.unit))
    ns = number(sample.output.get(e.timer)) if e.timer else None
    if ns is None and units and "walltime" in sample.executor:
        ns = float(sample.executor["walltime"]) * 1e9 / units
    row: dict[str, float | None] = {"ns": ns, "cpu": None}
    if units and "cputime" in sample.executor:
        row["cpu"] = float(sample.executor["cputime"]) * 1e9 / units
    chosen = experiments.event_set(variant.events or e.events)
    for name, event in chosen.items():
        v = sample.counters.get(event)
        row[name] = None if v is None or not units else v / units
    ins, cyc = row.get("instructions"), row.get("cycles")
    if "instructions" in chosen and "cycles" in chosen:
        row["ipc"] = ins / cyc if ins is not None and cyc else None
    row["multiplexed"] = float(
        any(v < 100.0 for k, v in sample.counters.items() if k.startswith("running:"))
    )
    for key in e.counts:
        row[key] = number(sample.output.get(key))
    for key, field in (("memory", "memory"), ("pressure", "pressure-cpu-some")):
        v = sample.executor.get(field)
        row[key] = None if v is None else float(v)
    return row


def frame(run: Run, experiments: Experiments) -> pl.DataFrame:
    labels = {v.label for v in experiments.experiments[run.experiment].variants}
    rows = [
        {"round": s.round, "label": s.label, "exitcode": s.exitcode}
        | metrics(s, experiments, run.experiment)
        for s in run.samples
        if s.label in labels
    ]
    return pl.DataFrame(rows, infer_schema_length=None)


def values(df: pl.DataFrame, label: str, metric: str) -> list[float]:
    if metric not in df.columns:
        return []
    return df.filter(pl.col("label") == label)[metric].drop_nulls().to_list()


def table(df: pl.DataFrame, labels: list[str]) -> str:
    """A Markdown table: ns median, its 95% interval and range, then each other metric's median."""
    fixed = {"round", "label", "exitcode", "ns", "multiplexed"}
    others = [c for c in df.columns if c not in fixed and df[c].drop_nulls().len()]
    head = ["Variant", "ns", "95% CI", "range", *others]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for label in labels:
        xs = values(df, label, "ns")
        if not xs:
            continue
        e: Estimate = median(xs)
        cells = [
            label,
            f"{e.median:,.2f}",
            f"{e.low:,.2f} to {e.high:,.2f}",
            f"{e.min:,.2f} to {e.max:,.2f}",
        ]
        for m in others:
            ys = values(df, label, m)
            cells.append(f"{median(ys).median:,.4g}" if ys else "")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
