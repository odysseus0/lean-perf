"""Run one experiment: randomized interleaved rounds, each variant once per round."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from lean_perf.execute import Executor
from lean_perf.idle import wait_idle
from lean_perf.models import Experiments, IdleCheck, Machine, Run, Sample
from lean_perf.plan import orders


def cores_for(k: int) -> list[int]:
    """The last k CPUs: CPU 0 takes most interrupts on a cloud guest."""
    n = os.cpu_count() or k
    return list(range(max(n - k, 0), n))


def run(
    name: str,
    experiments: Experiments,
    binaries: dict[str, Path],
    machine: Machine,
    executor: Executor,
    *,
    seed: int,
    rounds: int | None = None,
    idle: Callable[[], IdleCheck] | None = None,
) -> Run:
    """Run the plan; before each round, `idle` waits for an idle machine (default wait_idle)."""
    experiment = experiments.experiments[name]
    gate = idle or (lambda: wait_idle(600))
    by_label = {v.label: v for v in experiment.variants}
    plan = orders(list(by_label), rounds or experiment.rounds, seed)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    samples: list[Sample] = []
    checks: list[IdleCheck] = []
    for i, order in enumerate(plan, start=1):
        checks.append(gate())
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
