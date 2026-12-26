"""The conformance suite for "What must hold" in docs/DESIGN.md, one section for each property.

Each expected answer comes from the property's own words and a simpler
computation, never from the code. No test needs perf, cgroups or Lean.
"""

import json
import os
import shlex
import statistics
import subprocess
import sys
from collections import Counter
from fractions import Fraction
from itertools import groupby, pairwise
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pydantic
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from lean_perf import claims, execute, idle, runner, witnesses
from lean_perf.__main__ import main
from lean_perf.compare import compare
from lean_perf.execute import Outcome, Unisolated, perf_argv, runexec_once
from lean_perf.idle import wait_idle
from lean_perf.models import Claim, Experiments, IdleCheck, Machine, Run, Witness
from lean_perf.plan import orders
from lean_perf.runner import run
from lean_perf.stats import median, ratio

MACHINE = Machine(name="m", cpu="", cores=4, kernel="", toolchains={})
QUIET = IdleCheck(time="t")
LABELS = ["a", "b", "c"]


def spec(labels: list[str] = LABELS, **experiment: object) -> dict:
    return {
        "programs": {"p": {"build": ["true"], "out": "p", "sources": ["p"]}},
        "experiments": {
            "e": {
                "title": "e",
                "rounds": 3,
                "unit": "items",
                "timer": "ns",
                "counts": ["items"],
                "variants": [{"label": x, "program": "p", "args": [x]} for x in labels],
            }
            | experiment
        },
    }


class Recorder:
    """An executor that runs nothing and logs what it was asked to run."""

    isolated = True

    def __init__(self, log: list | None = None) -> None:
        self.log = [] if log is None else log

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome:
        self.log.append(("run", argv[1], perf_argv(argv, events)))
        return Outcome(0, {"items": "10", "ns": "2"}, {}, {})


def go(raw: dict, executor: execute.Executor, *, seed: int = 0, gate=lambda: QUIET) -> Run:
    e = Experiments.model_validate(raw)
    return run("e", e, {"p": Path("p")}, MACHINE, executor, seed=seed, idle=gate)


# 1. Counters: perf opens the events the Experiment names, at most four, and
#    a Run whose counters were shared anyway says so.

event = st.sampled_from(["cycles:u", "r5f:u", "r24:u", "faults"] * 3 + ["a:u,b:u", "cpu/x=1,y=2/"])
event_set = st.dictionaries(st.sampled_from("mnopqrs"), event, max_size=6)


def opened(argv: list[str]) -> list[str]:
    """What a perf command line opens; without -e, perf opens a default set of its own."""
    if Path(argv[0]).name != "perf":
        return []
    ours = argv[: argv.index("--")]
    assert ours.count("-e") == 1
    return ours[ours.index("-e") + 1].split(",")


@settings(deadline=None)
@given(event_set, event_set)
@example(dict.fromkeys("mnop", "cycles:u"), {})
@example(dict.fromkeys("mnopq", "cycles:u"), {})
def test_perf_opens_the_named_events_and_never_more_than_four(one: dict, other: dict) -> None:
    raw = spec(["a", "b"], events="one") | {"events": {"one": one, "other": other}}
    raw["experiments"]["e"]["variants"][1]["events"] = "other"
    fits = all(len(s) <= 4 and not any("," in e for e in s.values()) for s in (one, other))
    if not fits:
        with pytest.raises(pydantic.ValidationError, match=r"multiplex|more than one event"):
            Experiments.model_validate(raw)
        return
    executor = Recorder()
    go(raw, executor)
    assert {label: opened(argv) for _, label, argv in executor.log} == {
        "a": list(one.values()),
        "b": list(other.values()),
    }


class Perf:
    """The real executor's parsing over a canned log, in place of BenchExec and perf."""

    isolated = True

    def __init__(self, live: str) -> None:
        self.live = live

    def execute_run(self, argv: list[str], log: str, **_: object) -> dict:
        Path(log).write_text(
            f"items=10 ns=2\n1000,,cycles:u,90,{self.live},,\n<not counted>,,r5f:u,0,0.00,,\n"
        )
        return {"exitcode": SimpleNamespace(value=0), "walltime": 0.5}

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome:
        return runexec_once(self, argv, cores, env, events)


@pytest.mark.parametrize(("live", "warned"), [("100.00", False), ("62.50", True)])
def test_check_warns_when_perf_shared_the_counters(
    project: Path, capsys: pytest.CaptureFixture[str], live: str, warned: bool
) -> None:
    raw = spec(events="two") | {"events": {"two": {"cycles": "cycles:u", "l1": "r5f:u"}}}
    save(project, raw, go(raw, Perf(live)))
    claim(project, "cycles", {"low": 100, "high": 100})
    assert verdict(project) == 0
    out = capsys.readouterr().out
    assert ("9 runs had multiplexed counters" in out) == warned
    assert "PASS    c: a cycles median 100" in out
    claim(project, "l1", {"low": 0, "high": 0})
    assert verdict(project, "--strict") == 1, "an event perf could not count is not zero"


# 2. Order: each round runs every variant once, in an order drawn afresh.


@settings(deadline=None)
@given(
    st.lists(st.text(min_size=1), min_size=1, max_size=8, unique=True),
    st.integers(1, 20),
    st.integers(0, 2**32),
)
def test_every_round_runs_every_variant_once_in_the_recorded_order(
    labels: list[str], rounds: int, seed: int
) -> None:
    executor = Recorder()
    r = go(spec(labels, rounds=rounds), executor, seed=seed)
    assert [sorted(order) for order in r.orders] == [sorted(labels)] * rounds
    ran = [label for _, label, _ in executor.log]
    assert ran == [s.label for s in r.samples] == [x for order in r.orders for x in order]
    assert r.orders == orders(labels, rounds, seed)


def test_every_order_is_equally_likely_and_owes_nothing_to_the_last() -> None:
    drawn = [tuple(o) for o in go(spec(rounds=6000), Recorder(), seed=1).orders]
    five_sigma = 5 * (6000 * 1 / 6 * 5 / 6) ** 0.5
    assert len(Counter(drawn)) == 6
    assert all(abs(n - 1000) < five_sigma for n in Counter(drawn).values())
    assert abs(sum(a == b for a, b in pairwise(drawn)) - 1000) < five_sigma
    assert orders(LABELS, 20, 1) != orders(LABELS, 20, 2)


def test_compare_shuffles_each_round(tmp_path: Path) -> None:
    old, new = (shlex.join(["sh", "-c", f"echo {x} >> log; echo same"]) for x in ("old", "new"))
    assert compare(tmp_path, old, new, rounds=20) == 0
    ran = (tmp_path / "log").read_text().split()
    assert ran[:2] == ["old", "new"]
    assert set(zip(ran[2::2], ran[3::2], strict=True)) == {("old", "new"), ("new", "old")}


def test_a_command_run_twice_draws_new_orders_unless_given_a_seed(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save(project, spec(LABELS, rounds=12, timer=""))
    monkeypatch.setattr(execute, "Unisolated", Recorder)
    monkeypatch.setattr(idle, "observe", lambda: QUIET)
    command = ["--root", str(project), "--machine", "m", "run", "e", "--unisolated"]

    def recorded(*options: str) -> Run:
        assert main([*command, *options]) == 0
        (saved,) = (project / "results" / "m").glob("e-*.json")
        r = Run.model_validate_json(saved.read_text())
        saved.unlink()
        return r

    one, two = recorded(), recorded()
    assert one.orders != two.orders
    assert recorded("--seed", str(one.seed)).orders == one.orders


@given(st.integers(1, 6), st.integers(1, 2), st.booleans(), st.data())
def test_a_run_gets_different_physical_cores_while_there_are_any(
    cores: int, threads: int, adjacent: bool, data: st.DataObject
) -> None:
    def core(cpu: int) -> int:
        return cpu // threads if adjacent else cpu % cores

    cpus = range(cores * threads)
    k = data.draw(st.integers(1, len(cpus)))
    with pytest.MonkeyPatch.context() as m:
        m.setattr(runner.os, "sched_getaffinity", lambda _: set(cpus), raising=False)
        m.setattr(runner, "siblings", lambda c: str([x for x in cpus if core(x) == core(c)]))
        chosen = runner.cores_for(k)
    assert len(set(chosen)) == k
    assert set(chosen) <= set(cpus)
    assert len({core(c) for c in chosen}) == min(k, cores)
    assert 0 not in chosen or k > cores - (threads == 1)


# 3. Idle: a round starts only right after a sample that found the machine idle.


@pytest.fixture(scope="module")
def proc(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Enable mocked load samples even on hosts without /proc/stat."""
    root = tmp_path_factory.mktemp("proc")
    (root / "stat").touch()
    return root


@settings(deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from([0.0, 0.05, 0.09, 0.1, 0.11, 0.9, 3.0]),
            st.sampled_from([[], [], ["7 lake 0.50"]]),
        ),
        max_size=12,
    )
)
def test_no_round_starts_until_a_sample_finds_the_machine_idle(
    proc: Path,
    load: list[tuple[float, list[str]]],
) -> None:
    trace: list[tuple] = []
    clock = [0.0]

    def sample(_: set[int]) -> IdleCheck:
        clock[0] += 1
        busy, processes = load.pop(0) if load else (3.0, [])
        trace.append(("sample", busy < 0.10 and not processes))
        return IdleCheck(time="t", busy=busy, processes=processes)

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    stopped = False
    with pytest.MonkeyPatch.context() as m:
        m.setattr(idle, "PROC", proc)
        m.setattr(idle, "sample", sample)
        m.setattr(idle, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
        try:
            go(spec(), Recorder(trace), gate=lambda: wait_idle(30, log=lambda _: None))
        except SystemExit:
            stopped = True

    rounds = 0
    found_idle = False
    for kind, entries in groupby(trace, key=lambda t: t[0]):
        if kind == "sample":
            found_idle = list(entries)[-1][1]
        else:
            assert found_idle
            assert sorted(label for _, label, _ in entries) == LABELS
            rounds += 1
    assert stopped == (rounds < 3)


@pytest.mark.skipif(not Path("/proc/stat").exists(), reason="the idle check reads /proc")
def test_a_busy_process_stops_the_run_by_name() -> None:
    busy = subprocess.Popen(["sh", "-c", "while :; do :; done"])
    try:
        with pytest.raises(SystemExit, match=rf"not idle.*\b{busy.pid} sh "):
            wait_idle(0)
    finally:
        busy.kill()
        busy.wait()


def test_a_sample_reads_known_load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    hz, cpus = os.sysconf("SC_CLK_TCK"), os.cpu_count() or 1

    def write(busy: int, steal: int, total: int, ticks: dict[int, int]) -> None:
        rest = total - busy - steal
        (tmp_path / "stat").write_text(f"cpu  {busy} 0 0 {rest} 0 0 0 {steal} 0 0\n")
        for pid, t in ticks.items():
            (tmp_path / str(pid)).mkdir(exist_ok=True)
            fields = f"S {'0 ' * 10}{t} 0 0"
            (tmp_path / str(pid) / "stat").write_text(f"{pid} (p{pid}) {fields}")

    write(0, 0, 0, {1: 0, 2: 0, 3: 0})
    later = (hz // 2, hz // 4, hz * cpus, {1: hz * 3 // 100, 2: hz // 100, 3: hz})
    monkeypatch.setattr(idle, "PROC", tmp_path)
    monkeypatch.setattr(idle, "time", SimpleNamespace(sleep=lambda _: write(*later)))
    seen = idle.sample({3})
    assert (seen.busy, seen.steal) == (0.5, 0.25)
    assert seen.processes == ["1 p1 0.03"]


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project whose program sleeps 50 ms, and a harness lock of its own."""
    program = tmp_path / "p"
    program.write_text("#!/bin/sh\nsleep 0.05\necho items=10\n")
    program.chmod(0o755)
    (tmp_path / "results" / "m").mkdir(parents=True)
    held = idle.exclusive
    monkeypatch.setattr(idle, "exclusive", lambda: held(tmp_path / "lock"))
    return tmp_path


def test_the_command_refuses_a_busy_machine_unless_told_to_measure_anyway(
    project: Path, proc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw = spec(timer="")
    save(project, raw)
    executor = Recorder()
    monkeypatch.setattr(execute, "Isolated", lambda: executor)
    monkeypatch.setattr(idle, "PROC", proc)
    monkeypatch.setattr(idle, "sample", lambda _: IdleCheck(time="t", busy=1.0))
    command = ["--root", str(project), "--machine", "m", "run", "e", "--rounds", "1"]
    with pytest.raises(SystemExit, match="not idle"):
        main([*command, "--idle-timeout", "-1"])
    assert executor.log == []
    with idle.exclusive(), pytest.raises(SystemExit, match="another lean-perf run"):
        main([*command, "--unisolated"])
    assert main([*command, "--unisolated"]) == 0
    (saved,) = (project / "results" / "m").glob("e-*.json")
    r = Run.model_validate_json(saved.read_text())
    assert [c.busy for c in r.idle] == [1.0]
    assert not r.isolated


# 4. Claims: a Claim fails exactly when its value leaves its band, and a FAIL
#    fails the command.


def save(root: Path, raw: dict, r: Run | None = None) -> None:
    """Write experiments.toml, and a Run to where the command looks for it."""
    lines = []
    for name, p in raw["programs"].items():
        lines += [f"[programs.{name}]", *(f"{k} = {json.dumps(v)}" for k, v in p.items())]
    for name, events in raw.get("events", {}).items():
        lines += [f"[events.{name}]", *(f"{k} = {json.dumps(v)}" for k, v in events.items())]
    for name, e in raw["experiments"].items():
        lines += [f"[experiments.{name}]"]
        lines += [f"{k} = {json.dumps(v)}" for k, v in e.items() if k != "variants"]
        for v in e["variants"]:
            lines += [f"[[experiments.{name}.variants]]"]
            lines += [f"{k} = {json.dumps(x)}" for k, x in v.items()]
    (root / "experiments.toml").write_text("\n".join(lines))
    if r is not None:
        name = f"{r.experiment}-{r.started.replace(':', '')}.json"
        (root / "results" / "m" / name).write_text(r.model_dump_json())


def claim(root: Path, metric: str, band: dict[str, float]) -> None:
    (root / "claims.toml").write_text(
        f'[claims.c]\ntext = ""\nkind = "value"\nexperiment = "e"\nof = "a"\nmetric = "{metric}"\n'
        f"band = {{ low = {band['low']}, high = {band['high']} }}\n"
    )


def verdict(root: Path, *options: str) -> int:
    return main(["--root", str(root), "--machine", "m", "check", *options])


small = st.integers(1, 5)
runs = st.lists(small, min_size=1, max_size=4)
BY_KIND = {
    "value": {"of": "a"},
    "ratio": {"of": "a", "to": "b", "change": "x"},
    "each": {"series": LABELS},
    "level": {"series": LABELS},
    "order": {"series": LABELS},
}


def holds(kind: str, xs: dict[str, list[int]], low: int, high: int, rising: bool, exact: bool):
    """The glossary's Claim kinds, in exact arithmetic."""
    mid = {label: statistics.median(map(Fraction, v)) for label, v in xs.items()}
    a, b, c = (mid[label] for label in LABELS)
    match kind:
        case "value":
            return all(low <= x <= high for x in (xs["a"] if exact else [a]))
        case "ratio":
            return low <= a / b <= high
        case "each":
            every = [x for v in xs.values() for x in v]
            return all(low <= x <= high for x in (every if exact else mid.values()))
        case "level":
            return all(low <= m / a <= high for m in mid.values())
        case _:
            return a < b < c if rising else a > b > c


@pytest.mark.parametrize("kind", BY_KIND)
@settings(deadline=None, max_examples=60)
@given(
    st.fixed_dictionaries({x: runs for x in LABELS}),
    st.tuples(small, small),
    st.booleans(),
    st.booleans(),
)
@example({"a": [2], "b": [2], "c": [2]}, (1, 1), True, False)
@example({"a": [1], "b": [2], "c": [3]}, (1, 3), True, False)
@example({"a": [3], "b": [2], "c": [1]}, (3, 3), False, False)
@example({"a": [1, 3, 3], "b": [3], "c": [3]}, (3, 3), True, True)
def test_a_claim_passes_exactly_when_its_value_is_in_its_band(
    kind: str, xs: dict[str, list[int]], ends: tuple[int, int], rising: bool, exact: bool
) -> None:
    low, high = sorted(ends)
    c = Claim.model_validate(
        {"text": "", "kind": kind, "experiment": "e", "band": {"low": low, "high": high}}
        | {"direction": "rising" if rising else "falling"}
        | BY_KIND[kind]
    )
    df = pl.DataFrame([{"label": label, "ns": float(x)} for label, v in xs.items() for x in v])
    v = claims.check(c, df, {"ns"} if exact else None)
    assert v.status == ("PASS" if holds(kind, xs, low, high, rising, exact) else "FAIL"), v.detail


def test_a_planted_wrong_number_fails_the_command(project: Path) -> None:
    raw = spec()
    assert verdict(project) == 0
    save(project, raw, go(raw, Recorder()))
    claim(project, "ns", {"low": 2, "high": 2})
    assert verdict(project) == 0
    claim(project, "ns", {"low": 2.1, "high": 9})
    assert verdict(project) == 1


def test_a_claim_is_judged_by_the_newest_run_of_its_own_experiment(project: Path) -> None:
    raw = spec()
    r = go(raw, Recorder())

    def variant(started: str, ns: str, experiment: str = "e") -> None:
        samples = [s.model_copy(update={"output": {"items": "10", "ns": ns}}) for s in r.samples]
        changed = {"started": started, "samples": samples, "experiment": experiment}
        save(project, raw, r.model_copy(update=changed))

    claim(project, "ns", {"low": 2, "high": 2})
    variant("2026-01-01T00:00:00+00:00", "7")
    assert verdict(project) == 1
    variant("2026-01-02T00:00:00+00:00", "2")
    assert verdict(project) == 0
    variant("2026-01-03T00:00:00+00:00", "7", "e-late")
    assert verdict(project) == 0


@pytest.mark.parametrize(
    "fault",
    [{"exitcode": 1}, {"output": {"ns": "2"}}, {"output": {"ns": "2", "items": "11"}}],
    ids=["a run failed", "a count is missing", "a run did other work"],
)
def test_one_bad_run_fails_the_command(project: Path, fault: dict) -> None:
    raw = spec()
    r = go(raw, Recorder())
    *good, last = r.samples
    save(project, raw, r.model_copy(update={"samples": [*good, last.model_copy(update=fault)]}))
    assert verdict(project) == 1


def test_an_unmeasured_claim_fails_only_a_strict_check(project: Path) -> None:
    save(project, spec())
    claim(project, "ns", {"low": 1, "high": 2})
    assert verdict(project) == 0
    assert verdict(project, "--strict") == 1


@pytest.mark.parametrize("kind", BY_KIND)
def test_every_claim_prints_the_interval_it_was_not_judged_by(kind: str) -> None:
    c = Claim.model_validate(
        {"text": "", "kind": kind, "experiment": "e", "band": {"low": 0, "high": 99}}
        | BY_KIND[kind]
    )
    rows = {"a": [1, 2, 3, 4, 5], "b": [2, 3, 4, 5, 6], "c": [20, 21, 22, 23, 24]}
    df = pl.DataFrame([{"label": x, "ns": float(v)} for x, vs in rows.items() for v in vs])
    v = claims.check(c, df)
    assert v.status == "PASS"
    assert v.detail.count("95% CI") == (3 if "series" in BY_KIND[kind] else 1)
    if kind == "order":
        assert v.detail.endswith("within noise: a to b")


# 5. Witnesses: a Witness fails exactly when the recorded compiler output, and
#    not the header above it, stops matching its directives.


def witness(root: Path, output: list[str], directives: str, text: str = "f copies") -> str:
    (root / "output.ir").write_text("\n".join(output))
    w = Witness(claim=text, command=["cat", "output.ir"], sources=["output.ir"], check=directives)
    path = root / "w.txt"
    path.write_text(witnesses.generate(root, "w", w).rstrip("\n"))
    return witnesses.check(path, w).status


@settings(deadline=None, max_examples=15)
@given(st.permutations(["inc x_1;", "dec x_1;", "ret x_2;", "proj[0] x_1;"]), st.data())
def test_a_witness_passes_until_a_line_of_the_output_changes(
    tmp_path_factory: pytest.TempPathFactory, lines: list[str], data: st.DataObject
) -> None:
    root = tmp_path_factory.mktemp("w")
    first, *rest = lines
    directives = "\n".join([f"CHECK: {first}", *(f"CHECK-NEXT: {x}" for x in rest)])
    directives += "\nCHECK-NOT: lean_alloc_ctor"
    assert witness(root, lines, directives, f"{first} lean_alloc_ctor") == "PASS"
    i = data.draw(st.integers(0, len(lines) - 1))
    new = data.draw(st.sampled_from([[], ["jmp block_1"], [lines[i], "lean_alloc_ctor"]]))
    assert witness(root, [*lines[:i], *new, *lines[i + 1 :]], directives, first) == "FAIL"


@pytest.mark.parametrize("directives", ["CHECK: f copies", "CHECK: sha256", "CHECK: cat"])
def test_the_header_of_a_witness_proves_nothing(tmp_path: Path, directives: str) -> None:
    assert witness(tmp_path, ["ret x_1;"], directives) == "FAIL"


@pytest.mark.parametrize("line", ["", "CHECK-NXT: a", "CHEKC: a", "CHECK a", "check: a"])
def test_a_directive_filecheck_would_skip_is_refused(line: str) -> None:
    fields = {"claim": "", "module": "M", "sources": ["M.lean"]}
    good = "CHECK: a\nCHECK-NEXT: b\n\n  CHECK-COUNT-2: c\nCHECK-LABEL: d\nCHECK-EMPTY:\n"
    assert Witness.model_validate(fields | {"check": good})
    with pytest.raises(pydantic.ValidationError, match="directive"):
        Witness.model_validate(fields | {"check": line and good + line})


def test_a_planted_wrong_directive_fails_the_command(project: Path) -> None:
    (project / "results" / "witnesses").mkdir()
    (project / "output.ir").write_text("inc x_1;\n")

    def check(directive: str, *options: str) -> int:
        (project / "witnesses.toml").write_text(
            '[witnesses.w]\nclaim = ""\ncommand = ["cat", "output.ir"]\nsources = ["output.ir"]\n'
            f'check = "{directive}"\n'
        )
        return verdict(project, *options)

    assert check("CHECK: inc x_1;") == 0
    assert check("CHECK: inc x_1;", "--strict") == 1, "not generated yet"
    assert main(["--root", str(project), "witnesses"]) == 0
    assert check("CHECK: inc x_1;", "--strict") == 0
    assert check("CHECK: dec x_1;") == 1


# 6. Known answers: a time and an interval that can be worked out by hand.


def test_a_known_sleep_is_timed_per_unit_of_work(project: Path) -> None:
    raw = spec(["a"], timer="", rounds=1)
    e = Experiments.model_validate(raw)
    r = run("e", e, {"p": project / "p"}, MACHINE, Unisolated(), seed=0, idle=lambda: QUIET)
    save(project, raw, r)
    claim(project, "ns", {"low": 0.05e9 / 10, "high": 5e9 / 10})
    assert verdict(project) == 0


@settings(deadline=None, max_examples=20)
@given(st.data())
@pytest.mark.parametrize(("n", "k"), [(5, 1), (7, 2), (9, 2), (11, 3), (13, 4)])
def test_the_interval_of_a_median_is_the_exact_bootstrap_one(
    n: int, k: int, data: st.DataObject
) -> None:
    """The median of n resampled values is at most the k-th smallest with
    probability P(Binomial(n, k/n) > n/2) (Efron 1979), so the 95% percentile
    interval runs from the first k where that passes 0.025 to its mirror."""
    xs = data.draw(st.lists(st.integers(1, 10**6), min_size=n, max_size=n, unique=True))
    low, high = sorted(xs)[k - 1], sorted(xs)[n - k]
    e = median([float(x) for x in xs])
    assert (e.low, e.high) == (low, high)
    r = ratio([float(x) for x in xs], [4.0, 4.0])
    assert np.allclose([r.low, r.high], [low / 4, high / 4])


def test_cpu_time_and_peak_memory_are_measured_and_can_be_claimed(project: Path) -> None:
    """A process that fills 60 MB, however large the process that started it is."""
    program = project / "p"
    code = "x = bytearray(60_000_000)\nfor i in range(3_000_000): pass\nprint('items=10')"
    program.write_text(f"#!{sys.executable} -IS\n{code}\n")
    ballast = np.ones(40_000_000)
    raw = spec(["a"], timer="", rounds=1)
    e = Experiments.model_validate(raw)
    r = run("e", e, {"p": program}, MACHINE, Unisolated(), seed=0, idle=lambda: QUIET)
    assert ballast.nbytes == 320e6
    save(project, raw, r)
    claim(project, "memory", {"low": 60e6, "high": 120e6})
    assert verdict(project) == 0
    claim(project, "cpu", {"low": 0.005e9 / 10, "high": 5e9 / 10})
    assert verdict(project) == 0


def test_check_warns_when_the_clock_could_change(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = spec()
    r = go(raw, Recorder())
    for boost in ("off", "unknown", "on"):
        m = MACHINE.model_copy(update={"settings": {"boost": boost}})
        save(project, raw, r.model_copy(update={"machine": m}))
        assert verdict(project) == 0
        assert ("boost on" in capsys.readouterr().out) == (boost == "on")
