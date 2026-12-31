"""The lean-perf command line."""

from __future__ import annotations

import secrets
import socket
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter

from lean_perf import (
    build,
    check,
    compare,
    costs,
    execute,
    idle,
    layout,
    read,
    record,
    repeats,
    runner,
    summary,
    witnesses,
)
from lean_perf.models import Experiments, Witnesses

app = App(
    name="lean-perf",
    help="See where compiled Lean is slow, time a change, and keep the evidence checkable.",
)


@dataclass
class _Context:
    root: Path = field(default_factory=lambda: Path.cwd().resolve())
    machine: str = field(default_factory=lambda: socket.gethostname().split(".")[0])


_ctx = _Context()


@app.meta.default
def _launcher(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    root: Annotated[Path | None, Parameter(help="the project to work in (default: cwd)")] = None,
    machine: Annotated[str | None, Parameter(help="machine subdirectory under `results/`")] = None,
) -> int:
    _ctx.root = (root if root is not None else Path.cwd()).resolve()
    _ctx.machine = machine if machine is not None else socket.gethostname().split(".")[0]
    res = app(tokens, result_action="return_value")
    return res if isinstance(res, int) else 0


@app.command(name="costs", group="Look")
def cmd_costs(
    module: Annotated[str, Parameter(help="a Lean module (`Foo.Bar`) or file of the Lake project")],
    *functions: Annotated[str, Parameter(help="only these, with the compiler's IR of each")],
    everything: Annotated[
        bool, Parameter(name="--all", negative="", help="also what no loop repeats")
    ] = False,
) -> int:
    """List, function by function, where a Lean module's hidden costs are."""
    print(costs.show(_ctx.root, module, list(functions), everything))
    return 0


@app.command(name="layout", group="Look")
def cmd_layout(
    module: Annotated[str, Parameter(help="a Lean module (`Foo.Bar`) of the Lake project")],
    *types: Annotated[str, Parameter(help='Lean types, as in "Array UInt64"')],
    depth: Annotated[int, Parameter(help="how many pointers to follow from the value")] = 2,
) -> int:
    """Show how types are stored: scalars, pointers, heap objects and bytes."""
    if not types:
        raise SystemExit("error: provide at least one type")
    print(layout.show(_ctx.root, module, list(types), depth))
    return 0


@app.command(name="compare", group="Time")
def cmd_compare(
    old: str,
    new: str,
    *,
    rounds: Annotated[int, Parameter(help="timed runs of each command")] = 10,
    counts: Annotated[
        str,
        Parameter(help="comma-separated key=value keys that must agree (default: all output)"),
    ] = "",
    metric: Annotated[
        str,
        Parameter(help="`wall`, `cpu`, or a number the program prints (lower is better)"),
    ] = "wall",
    timeout: Annotated[float, Parameter(help="seconds for the whole comparison")] = 300.0,
) -> int:
    """Time two commands in alternation; exit 1 if they do different work."""
    keys = [k.strip() for k in counts.split(",") if k.strip()]
    return compare.compare(
        _ctx.root, old, new, rounds=rounds, metric=metric, counts=keys, timeout=timeout
    )


SOURCE = "a file that `record` wrote, or a command to record now"
Unit = Annotated[
    str, Parameter(help="what the program prints a count of, as `items=12` or `12 items`")
]


Less = Annotated[
    str, Parameter(name="--less", help="take away what this smaller run took, such as start-up")
]


def _find(source: str, without: str, unit: str) -> record.Recording:
    r = record.find(_ctx.root, source, unit)
    return read.less(r, record.find(_ctx.root, without, unit)) if without else r


@app.command(name="record", group="Measure")
def cmd_record(
    command: Annotated[str, Parameter(help="the compiled program with its input")],
    *,
    output: Annotated[Path, Parameter(alias="-o", help="the file to write")] = Path(
        "recording.json"
    ),
    unit: Unit = "",
) -> int:
    """Measure one command once, into a file that the tools below read."""
    r = record.record(_ctx.root, [command], unit)[0]
    (_ctx.root / output).write_text(r.model_dump_json(indent=1) + "\n")
    print(f"{read.head(r)}\nwrote {output}")
    return 0


@app.command(name="spend", group="Measure")
def cmd_spend(
    source: Annotated[str, Parameter(help=SOURCE)],
    *,
    cost: Annotated[str, Parameter(help="only this cost, and who asks for it")] = "",
    without: Less = "",
    unit: Unit = "",
) -> int:
    """Where the time goes: by cost of compiled Lean, and by function."""
    print(read.spend(_find(source, without, unit), cost))
    return 0


@app.command(name="waits", group="Measure")
def cmd_waits(
    source: Annotated[str, Parameter(help=SOURCE)], *, without: Less = "", unit: Unit = ""
) -> int:
    """How the time compares with the least its instructions, misses and wrong guesses take."""
    print(read.waits(_find(source, without, unit)))
    return 0


@app.command(name="growth", group="Measure")
def cmd_growth(
    small: Annotated[str, Parameter(help=SOURCE)],
    large: Annotated[str, Parameter(help="the same for a larger input")],
    *,
    unit: Unit = "",
) -> int:
    """What is paid once and what each unit of input takes, from two sizes."""
    print(read.growth(*(record.find(_ctx.root, s, unit) for s in (small, large))))
    return 0


@app.command(name="repeats", group="Measure")
def cmd_repeats(source: Annotated[str, Parameter(help=SOURCE)], *, unit: Unit = "") -> int:
    """How often hot functions get arguments they have just had."""
    r = record.find(_ctx.root, source, unit)
    print(repeats.show(r, repeats.look(_ctx.root, r)))
    return 0


@app.command(name="survey", group="Measure")
def cmd_survey(
    command: Annotated[str, Parameter(help="the compiled program with its input")],
    small: Annotated[str, Parameter(help="the same with a smaller input, for `growth`")] = "",
    *,
    unit: Unit = "",
    output: Annotated[Path, Parameter(alias="-o", help="the folder for the files")] = Path(
        "survey"
    ),
) -> int:
    """Run the tools of this group on one measurement, and print what each says."""
    found = record.record(_ctx.root, [command, *([small] if small else [])], unit)
    folder = _ctx.root / output
    folder.mkdir(parents=True, exist_ok=True)
    for name, r in zip(("large", "small"), found, strict=False):
        (folder / f"{name}.json").write_text(r.model_dump_json(indent=1) + "\n")
    r = found[0]
    looks = {
        "spend": lambda: read.spend(r),
        "waits": lambda: read.waits(read.less(r, found[1]) if small else r),
    }
    if small and unit:
        looks["growth"] = lambda: read.growth(found[1], r)
    looks["repeats"] = lambda: repeats.show(r, repeats.look(_ctx.root, r))
    for name, look in looks.items():
        try:
            print(f"== {name}\n{look()}\n")
        except SystemExit as e:
            print(f"== {name}\n{e}\n")
    print(f"wrote {output}/*.json")
    return 0


@app.command(name="build", group="Time")
def cmd_build() -> int:
    """Build every program in experiments.toml."""
    experiments = Experiments.load(_ctx.root / "experiments.toml")
    build.build(_ctx.root, experiments)
    return 0


@app.command(name="run", group="Time")
def cmd_run(
    *experiments: str,
    rounds: Annotated[int | None, Parameter(help="override round count per experiment")] = None,
    seed: Annotated[
        int | None,
        Parameter(help="repeat the order of an earlier Run (default: a new one, recorded)"),
    ] = None,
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
    """Build, then run Experiments from experiments.toml in interleaved rounds."""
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
                seed=secrets.randbits(32) if seed is None else seed,
                rounds=rounds,
                idle=idle.observe if unisolated else lambda: idle.wait_idle(idle_timeout),
            )
            path = results / f"{name}-{res.started.replace(':', '')}.json"
            path.write_text(res.model_dump_json(indent=1))
            print(f"wrote {path.relative_to(_ctx.root)}")
            labels = [v.label for v in spec.experiments[name].variants]
            print(summary.table(summary.frame(res, spec), labels))
    return 0


@app.command(name="report", group="Time")
def cmd_report(*experiments: str) -> int:
    """Print each Experiment's table from its newest Run."""
    spec = Experiments.load(_ctx.root / "experiments.toml")
    results = _ctx.root / "results" / _ctx.machine
    for name in experiments or list(spec.experiments):
        res = check.latest(results, name)
        if res is None:
            continue
        e = spec.experiments[name]
        print(
            f"\n## {e.title} ({name}, {res.machine.name}, {res.started}, "
            f"{len(res.orders)} rounds)\n"
        )
        print(summary.table(summary.frame(res, spec), [v.label for v in e.variants]))
    return 0


@app.command(name="witnesses", group="Keep the evidence")
def cmd_witnesses(*ids: str) -> int:
    """Regenerate the compiler output behind each Witness."""
    spec = Witnesses.load(_ctx.root / "witnesses.toml").witnesses
    out = _ctx.root / "results" / "witnesses"
    out.mkdir(parents=True, exist_ok=True)
    for wid in ids or list(spec):
        (out / f"{wid}.txt").write_text(witnesses.generate(_ctx.root, wid, spec[wid]))
        print(f"wrote results/witnesses/{wid}.txt")
    return 0


@app.command(name="check", group="Keep the evidence")
def cmd_check(
    *,
    strict: Annotated[
        bool, Parameter(negative="", help="also exit 1 when a Claim or Witness is MISSING")
    ] = False,
) -> int:
    """Check counts, Claims and Witnesses; exit 1 on any FAIL."""
    return check.check(_ctx.root, _ctx.root / "results" / _ctx.machine, strict=strict)


def main(argv: list[str] | None = None) -> int:
    res = app.meta(argv, result_action="return_value")
    return res if isinstance(res, int) else 0


if __name__ == "__main__":
    sys.exit(main())
