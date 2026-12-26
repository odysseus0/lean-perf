"""Time an old and a new command in alternation, and check that they print the same."""

from __future__ import annotations

import os
import random
import secrets
import shlex
import time
from pathlib import Path

from lean_perf.execute import Measured, measure
from lean_perf.parse import pairs
from lean_perf.plan import orders
from lean_perf.stats import Estimate, median, ratio
from lean_perf.summary import number

MIN_ROUNDS = 5
FAILURE_LINES = 30
SHIFT = 4096


def verdict(e: Estimate, lower: str = "lower", higher: str = "higher") -> str:
    """Of new/old, for a metric where lower is better."""
    if e.n < MIN_ROUNDS:
        return f"inconclusive, fewer than {MIN_ROUNDS} rounds"
    if e.high < 1:
        return lower
    if e.low > 1:
        return higher
    return "inconclusive, the interval contains 1"


def _time(root: Path, command: str, deadline: float) -> Measured:
    """Run it once, in an environment of random size.

    A process's environment and the path it was started by shift its stack,
    which alone can change its speed (Mytkowicz et al., ASPLOS 2009). An old
    and a new binary have different paths, so that effect would be the same in
    every round and look like the change.
    """
    env = os.environ | {"LEAN_PERF_SHIFT": "x" * random.randrange(SHIFT)}
    left = max(deadline - time.monotonic(), 0.001)
    try:
        run = measure(shlex.split(command), cwd=root, env=env, timeout=left)
    except TimeoutError:
        raise SystemExit(
            f"error: out of time while running `{command}`; raise --timeout, "
            "or use fewer --rounds or a smaller input"
        ) from None
    except OSError as e:
        raise SystemExit(f"error: cannot run `{command}`: {e}") from None
    if run.exitcode != 0:
        tail = "\n".join((run.stderr or run.stdout).splitlines()[-FAILURE_LINES:])
        raise SystemExit(f"error: `{command}` exited with {run.exitcode}\n{tail}")
    return run


def _work(run: Measured, counts: list[str], command: str) -> str:
    """What must agree between runs: the whole output, or the named keys of it."""
    if not counts:
        return run.stdout
    printed = pairs(run.stdout)
    if absent := [k for k in counts if k not in printed]:
        raise SystemExit(f"error: `{command}` printed no {', '.join(absent)}")
    return ", ".join(f"{k}={printed[k]}" for k in counts)


def _series(runs: list[Measured], metric: str, command: str) -> list[float]:
    if metric == "wall":
        return [r.walltime * 1e3 for r in runs]
    if metric == "cpu":
        return [r.cputime * 1e3 for r in runs]
    values = [number(pairs(r.stdout).get(metric)) for r in runs]
    found = [v for v in values if v is not None and v > 0]
    if len(found) != len(values):
        raise SystemExit(f"error: `{command}` did not print a positive number for {metric}")
    return found


def _cpu_time(runs: list[Measured]) -> str:
    return f"{median([r.cputime * 1e3 for r in runs]).median:.4g} ms"


def _peak_memory(runs: list[Measured]) -> str:
    most = "at most " if any(r.hidden for r in runs) else ""
    return f"{most}{median([r.memory / 1e6 for r in runs]).median:.3g} MB"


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
    runs: dict[str, list[Measured]] = {"old": [], "new": []}
    for order in orders(["old", "new"], rounds, secrets.randbits(32)):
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
    if any(seen.strip() for seen in work["old"]):
        print(f"same work: {', '.join(work['old']) if keys else 'identical output'} in every run")
    else:
        print("same work: not checked, both commands print nothing")

    cpu, memory = (
        " -> ".join(show(runs[label]) for label in runs) for show in (_cpu_time, _peak_memory)
    )
    print(f"CPU time {cpu}, peak memory {memory} (medians)")
    xs, ys = (_series(runs[label], metric, command[label]) for label in ("old", "new"))
    e = ratio(ys, xs)
    unit = " ms" if metric in ("wall", "cpu") else ""
    words = ("faster", "slower") if metric == "wall" else ("lower", "higher")
    print(
        f"{metric}: {median(xs).median:.4g}{unit} -> {median(ys).median:.4g}{unit}, "
        f"new/old {e.median:.3g} (95% CI {e.low:.3g} to {e.high:.3g}, {rounds} rounds): "
        f"{verdict(e, *words)}"
    )
    return 0
