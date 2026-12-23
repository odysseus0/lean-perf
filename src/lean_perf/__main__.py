"""lean-perf: exploration Trials, controlled Experiments and Runs, Claims and Witnesses."""

from __future__ import annotations

import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from cyclopts import App, Parameter

from lean_perf import build, claims, execute, idle, lab, runner, summary, witnesses
from lean_perf.models import Claims, Experiments, Run, Witnesses

app = App(
    name="lean-perf",
    help="Performance engineering lab: exploration Trials, controlled Experiments and Runs, Claims and Witnesses.",
)


@dataclass
class _Context:
    root: Path = field(default_factory=lambda: Path.cwd().resolve())
    machine: str = field(default_factory=lambda: socket.gethostname().split(".")[0])


_ctx = _Context()


def latest(results: Path, name: str) -> Run | None:
    files = sorted(results.glob(f"{name}-*.json"))
    return Run.model_validate_json(files[-1].read_text()) if files else None


@app.meta.default
def _launcher(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    root: Annotated[Path | None, Parameter(help="the repo or artifact root (default: cwd)")] = None,
    machine: Annotated[str | None, Parameter(help="machine subdirectory under `results/`")] = None,
) -> int:
    _ctx.root = (root if root is not None else Path.cwd()).resolve()
    _ctx.machine = machine if machine is not None else socket.gethostname().split(".")[0]
    res = app(tokens, result_action="return_value")
    return res if isinstance(res, int) else 0


@app.command(name="init", group="Exploration")
def cmd_init() -> int:
    """Initialize perf/ exploration directory."""
    return lab.cmd_init(_ctx.root)


@app.command(name="quick", group="Exploration")
def cmd_quick(
    *cmd: str,
    experiment: Annotated[str, Parameter(help="experiment slug")],
    oracle: Annotated[
        str,
        Parameter(help="optional equivalence oracle shell command; must exit 0 before measuring"),
    ] = "",
    rounds: Annotated[int, Parameter(help="times to run the command")] = 5,
    timeout: Annotated[
        float,
        Parameter(help="safety ceiling in seconds for all rounds together (0 disables)"),
    ] = 120.0,
    force: Annotated[
        bool,
        Parameter(negative="", help="ignore the cached Run of the same commit and command"),
    ] = False,
) -> int:
    """Time a command a few times and write perf/runs/<run_id>.json."""
    return lab.cmd_quick(
        _ctx.root,
        experiment=experiment,
        cmd=cmd,
        oracle=oracle,
        rounds=rounds,
        timeout=timeout,
        force=force,
    )


@app.command(name="compare", group="Exploration")
def cmd_compare(
    base: str,
    new: str,
    *,
    metric: Annotated[
        str, Parameter(help="`wall`, or a numeric key=value the program prints (lower is better)")
    ] = "wall",
) -> int:
    """Ratio of two quick Runs with its 95% interval, and whether it excludes 1."""
    return lab.cmd_compare(_ctx.root, base, new, metric=metric)


@app.command(name="record", group="Exploration")
def cmd_record(
    *,
    run: Annotated[
        list[str],
        Parameter(help="one or more run_ids from `lean-perf quick` (repeatable)"),
    ],
    hypothesis: Annotated[str, Parameter(help="hypothesis tested by this Trial")],
    decision: Annotated[
        Literal["keep", "revert", "inconclusive"],
        Parameter(help="Trial outcome"),
    ],
    learned: Annotated[str, Parameter(help="what this Trial established")],
    parents: Annotated[str, Parameter(help="comma-separated parent SHAs or run_ids")] = "",
    commit: Annotated[
        str, Parameter(help="override commit SHA (default: HEAD on clean keep, else Run commit)")
    ] = "",
    save_patch: Annotated[
        bool,
        Parameter(
            negative="",
            help="also save perf/patches/<run_id>.patch for keep/inconclusive Trials",
        ),
    ] = False,
) -> int:
    """Append Trial to perf/ledger.jsonl (saves perf/patches/<run_id>.patch on revert)."""
    return lab.cmd_record(
        _ctx.root,
        runs=run,
        hypothesis=hypothesis,
        decision=decision,
        learned=learned,
        parents=parents,
        commit=commit,
        save_patch=save_patch,
    )


@app.command(name="build", group="Measurement")
def cmd_build() -> int:
    """Build every program in experiments.toml."""
    experiments = Experiments.load(_ctx.root / "experiments.toml")
    build.build(_ctx.root, experiments)
    return 0


@app.command(name="run", group="Measurement")
def cmd_run(
    *experiments: str,
    rounds: Annotated[int | None, Parameter(help="override round count per experiment")] = None,
    seed: Annotated[int, Parameter(help="RNG seed for interleaved variant ordering")] = 20261217,
    unisolated: Annotated[
        bool,
        Parameter(negative="", help="no BenchExec isolation, no counters"),
    ] = False,
    idle_timeout: Annotated[
        float,
        Parameter(
            help="seconds to wait for an idle machine before a round, then stop; "
            "--unisolated records the load and never waits"
        ),
    ] = 600.0,
) -> int:
    """Build, then measure Experiments in interleaved rounds."""
    if not experiments:
        raise SystemExit("error: provide at least one experiment name or 'all'")
    spec = Experiments.load(_ctx.root / "experiments.toml")
    unknown = [e for e in experiments if e not in spec.experiments and e != "all"]
    if unknown:
        raise SystemExit(f"error: unknown experiments: {unknown}; see experiments.toml")
    names = list(spec.experiments) if "all" in experiments else list(experiments)
    results = _ctx.root / "results" / _ctx.machine
    with idle.exclusive():
        binaries = build.build(_ctx.root, spec)
        executor = execute.Unisolated() if unisolated else execute.Isolated()
        machine = build.machine(_ctx.root, _ctx.machine, spec)
        results.mkdir(parents=True, exist_ok=True)
        for name in names:
            res = runner.run(
                name,
                spec,
                binaries,
                machine,
                executor,
                seed=seed,
                rounds=rounds,
                idle=idle.observe if unisolated else lambda: idle.wait_idle(idle_timeout),
            )
            path = results / f"{name}-{res.started.replace(':', '')}.json"
            path.write_text(res.model_dump_json(indent=1))
            print(f"wrote {path.relative_to(_ctx.root)}")
            labels = [v.label for v in spec.experiments[name].variants]
            print(summary.table(summary.frame(res, spec), labels))
    return 0


@app.command(name="report", group="Measurement")
def cmd_report(
    *experiments: str,
    dag: Annotated[
        bool, Parameter(negative="", help="print the exploration DAG of Trials")
    ] = False,
) -> int:
    """Print Experiment tables from newest Runs (or --dag for exploration Trials)."""
    if dag:
        return lab.cmd_dag(_ctx.root)
    spec = Experiments.load(_ctx.root / "experiments.toml")
    results = _ctx.root / "results" / _ctx.machine
    for name in experiments or list(spec.experiments):
        res = latest(results, name)
        if res is None:
            continue
        e = spec.experiments[name]
        print(
            f"\n## {e.title} ({name}, {res.machine.name}, {res.started}, "
            f"{len(res.orders)} rounds)\n"
        )
        print(summary.table(summary.frame(res, spec), [v.label for v in e.variants]))
    return 0


@app.command(name="witnesses", group="Verification")
def cmd_witnesses(*ids: str) -> int:
    """Regenerate the compiler output behind each Witness."""
    spec = Witnesses.load(_ctx.root / "witnesses.toml").witnesses
    out = _ctx.root / "results" / "witnesses"
    out.mkdir(parents=True, exist_ok=True)
    for wid in ids or list(spec):
        (out / f"{wid}.txt").write_text(witnesses.generate(_ctx.root, wid, spec[wid]))
        print(f"wrote results/witnesses/{wid}.txt")
    return 0


def check(
    root: Path, results: Path, experiments: Experiments | None, *, strict: bool = False
) -> int:
    failed = missing = 0
    frames = {}
    if experiments is not None:
        for name, e in experiments.experiments.items():
            res = latest(results, name)
            if res is None:
                frames[name] = None
                continue
            df = frames[name] = summary.frame(res, experiments)
            if not res.isolated:
                print(f"WARN    {name}: run with --unisolated, no isolation and no counters")
            if bad := df.filter(df["exitcode"] != 0).height:
                failed += 1
                print(f"FAIL    {name}: {bad} runs exited non-zero")
            if m := int(df["multiplexed"].sum()):
                print(f"WARN    {name}: {m} runs had multiplexed counters (scaled by perf)")
            if e.counts:
                v = claims.counts(df, e.counts)
                failed += v.status == "FAIL"
                print(f"{v.status:7} {name} counts: {v.detail}")
    claims_path = root / "claims.toml"
    if claims_path.exists():
        for cid, c in Claims.load(claims_path).claims.items():
            exact = (
                set(experiments.experiments[c.experiment].counts)
                if experiments is not None and c.experiment
                else set()
            )
            v = claims.check(c, frames.get(c.experiment), exact)
            failed += v.status == "FAIL"
            missing += v.status == "MISSING"
            print(f"{v.status:7} {cid}: {v.detail}")
    witnesses_path = root / "witnesses.toml"
    if witnesses_path.exists():
        for wid, w in Witnesses.load(witnesses_path).witnesses.items():
            wv = witnesses.check(root / "results" / "witnesses" / f"{wid}.txt", w)
            failed += wv.status == "FAIL"
            missing += wv.status == "MISSING"
            print(f"{wv.status:7} witness {wid}: {wv.detail}")
    if missing:
        print(f"{missing} not measured here: MISSING is not a pass (--strict fails on it)")
    return 1 if failed or (strict and missing) else 0


@app.command(name="check", group="Verification")
def cmd_check(
    *,
    strict: Annotated[
        bool, Parameter(negative="", help="also exit 1 when a Claim or Witness is MISSING")
    ] = False,
) -> int:
    """Check counts, Claims and Witnesses; exit 1 on any FAIL."""
    exp_path = _ctx.root / "experiments.toml"
    experiments = Experiments.load(exp_path) if exp_path.exists() else None
    results = _ctx.root / "results" / _ctx.machine
    return check(_ctx.root, results, experiments, strict=strict)


def main(argv: list[str] | None = None) -> int:
    res = app.meta(argv, result_action="return_value")
    return res if isinstance(res, int) else 0


if __name__ == "__main__":
    sys.exit(main())
