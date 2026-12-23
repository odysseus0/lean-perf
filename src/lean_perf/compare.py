"""Time an old and a new command in alternation, and check that they print the same."""

from __future__ import annotations

import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from lean_perf.parse import pairs
from lean_perf.plan import orders
from lean_perf.stats import Estimate, median, ratio
from lean_perf.summary import number

MIN_ROUNDS = 5
FAILURE_LINES = 30
SEED = 20261217


@dataclass(frozen=True)
class Timed:
    wall_ms: float
    stdout: str


def verdict(e: Estimate, lower: str = "lower", higher: str = "higher") -> str:
    """Of new/old, for a metric where lower is better."""
    if e.n < MIN_ROUNDS:
        return f"inconclusive, fewer than {MIN_ROUNDS} rounds"
    if e.high < 1:
        return lower
    if e.low > 1:
        return higher
    return "inconclusive, the interval contains 1"


def _time(root: Path, command: str, deadline: float) -> Timed:
    start = time.perf_counter_ns()
    try:
        p = subprocess.run(
            shlex.split(command),
            cwd=root,
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            timeout=max(deadline - time.monotonic(), 0.001),
        )
    except subprocess.TimeoutExpired:
        raise SystemExit(
            f"error: out of time while running `{command}`; raise --timeout, "
            "or use fewer --rounds or a smaller input"
        ) from None
    except OSError as e:
        raise SystemExit(f"error: cannot run `{command}`: {e.strerror}") from None
    wall = (time.perf_counter_ns() - start) / 1e6
    if p.returncode != 0:
        tail = "\n".join((p.stderr or p.stdout).splitlines()[-FAILURE_LINES:])
        raise SystemExit(f"error: `{command}` exited with {p.returncode}\n{tail}")
    return Timed(wall, p.stdout)


def _work(run: Timed, counts: list[str], command: str) -> str:
    """What must agree between runs: the whole output, or the named keys of it."""
    if not counts:
        return run.stdout
    printed = pairs(run.stdout)
    if absent := [k for k in counts if k not in printed]:
        raise SystemExit(f"error: `{command}` printed no {', '.join(absent)}")
    return ", ".join(f"{k}={printed[k]}" for k in counts)


def _series(runs: list[Timed], metric: str, command: str) -> list[float]:
    if metric == "wall":
        return [r.wall_ms for r in runs]
    values = [number(pairs(r.stdout).get(metric)) for r in runs]
    found = [v for v in values if v is not None and v > 0]
    if len(found) != len(values):
        raise SystemExit(f"error: `{command}` did not print a positive number for {metric}")
    return found


def compare(
    root: Path,
    old: str,
    new: str,
    *,
    rounds: int = 10,
    metric: str = "wall",
    counts: list[str] | None = None,
    timeout: float = 300.0,
) -> int:
    """Run each command once untimed, then both once a round in random order. 1 if outputs differ."""
    if rounds < 1:
        raise SystemExit("error: --rounds must be at least 1")
    keys = counts or []
    command = {"old": old, "new": new}
    deadline = time.monotonic() + timeout
    warm = {label: _time(root, c, deadline) for label, c in command.items()}
    runs: dict[str, list[Timed]] = {"old": [], "new": []}
    for order in orders(["old", "new"], rounds, SEED):
        for label in order:
            runs[label].append(_time(root, command[label], deadline))

    work = {
        label: {_work(r, keys, command[label]) for r in [warm[label], *runs[label]]}
        for label in runs
    }
    for label, seen in work.items():
        if len(seen) > 1:
            hint = "" if keys else "; name the keys that must agree with --counts"
            raise SystemExit(f"error: the {label} command's output changes between runs{hint}")
    if work["old"] != work["new"]:
        print("DIFFERENT WORK: the two commands do not print the same")
        for label, (seen,) in work.items():
            print(f"  {label}: {seen.strip()[:300]}")
        return 1
    print(f"same work: {', '.join(work['old']) if keys else 'identical output'} in every run")

    xs, ys = (_series(runs[label], metric, command[label]) for label in ("old", "new"))
    e = ratio(ys, xs)
    unit = " ms" if metric == "wall" else ""
    words = ("faster", "slower") if metric == "wall" else ("lower", "higher")
    print(
        f"{metric}: {median(xs).median:.4g}{unit} -> {median(ys).median:.4g}{unit}, "
        f"new/old {e.median:.3g} (95% CI {e.low:.3g} to {e.high:.3g}, {rounds} rounds): "
        f"{verdict(e, *words)}"
    )
    return 0
