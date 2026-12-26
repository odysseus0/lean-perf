"""Run one experiment: randomized interleaved rounds, each variant once per round."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from lean_perf.execute import Executor
from lean_perf.models import Experiments, IdleCheck, Machine, Run, Sample
from lean_perf.plan import orders

SIBLINGS = "/sys/devices/system/cpu/cpu{}/topology/thread_siblings_list"


def siblings(cpu: int) -> str:
    """The CPUs that share a physical core with this one, as the kernel lists them."""
    try:
        return Path(SIBLINGS.format(cpu)).read_text().strip()
    except OSError:
        return str(cpu)


def cores_for(k: int) -> list[int]:
    """k CPUs, on k different physical cores as long as there are that many.

    Two hardware threads of one core share its caches and execution units, so
    a run on both is not a run on two cores. CPUs are taken from the last,
    since CPU 0 takes most interrupts on a cloud guest.
    """
    usable = sorted(
        os.sched_getaffinity(0) if hasattr(os, "sched_getaffinity") else range(os.cpu_count() or k),
        reverse=True,
    )
    first: dict[str, int] = {}
    for cpu in usable:
        first.setdefault(siblings(cpu), cpu)
    chosen = list(first.values())
    return sorted([*chosen, *(c for c in usable if c not in chosen)][:k])


def run(
    name: str,
    experiments: Experiments,
    binaries: dict[str, Path],
    machine: Machine,
    executor: Executor,
    *,
    seed: int,
    rounds: int | None = None,
    idle: Callable[[], IdleCheck],
) -> Run:
    """Run the plan; before each round, `idle` waits for an idle machine."""
    experiment = experiments.experiments[name]
    by_label = {v.label: v for v in experiment.variants}
    plan = orders(list(by_label), rounds or experiment.rounds, seed)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    samples: list[Sample] = []
    checks: list[IdleCheck] = []
    for i, order in enumerate(plan, start=1):
        checks.append(idle())
        for label in order:
            v = by_label[label]
            args = v.args if v.args is not None else experiment.args
            events = list(experiments.event_set(v.events or experiment.events).values())
            env: dict[str, str] = {"PAD": "x" * v.pad} if v.pad else {}
            o = executor(
                [str(binaries[v.program]), *args], cores=cores_for(v.cores), env=env, events=events
            )
            shown = o.output.get(experiment.timer, "") if experiment.timer else ""
            print(f"round {i} {label}: exit {o.exitcode} {shown}", flush=True)
            samples.append(
                Sample(
                    round=i,
                    label=label,
                    exitcode=o.exitcode,
                    output=o.output,
                    counters=o.counters,
                    executor=o.executor,
                )
            )
    return Run(
        experiment=name,
        started=started,
        machine=machine,
        isolated=executor.isolated,
        seed=seed,
        orders=plan,
        samples=samples,
        idle=checks,
    )
