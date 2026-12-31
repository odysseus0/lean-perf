"""Known answers: tests/lean/Waste.lean holds ordinary loops, each with one planted waste, and a
twin without it. tests/lean/profiles has what tests/lean/record.py recorded of each."""

from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf import callgrind, record, redundancy, report
from lean_perf.__main__ import main
from lean_perf.callgrind import Counts
from lean_perf.costs import COSTS
from lean_perf.record import Profile, Row

PROFILES = Path(__file__).resolve().parent / "lean/profiles"


def recorded(case: str) -> Profile:
    return record.load(PROFILES / f"{case}.json")


def share(case: str, *costs: str) -> float:
    p = recorded(case)
    return sum(r.instructions for r in p.rows if r.cost in costs) / p.instructions


def repeated(case: str) -> float:
    """The largest share of instructions inside calls whose arguments came before."""
    p = recorded(f"{case}.calls")
    seen = redundancy.SEEN.validate_json((PROFILES / f"{case}.seen.json").read_text())
    shares = [
        (1 - s["different"] / s["calls"]) * c.inclusive / p.instructions
        for c in p.calls
        if (s := seen.get(c.symbol)) and s["calls"]
    ]
    return max(shares, default=0)


@pytest.mark.parametrize(
    ("case", "cost"),
    [("copy", "copy"), ("alloc", "alloc"), ("nat", "nat"), ("closure", "closure"), ("rc", "mt")],
)
def test_the_cost_of_a_waste_shows_and_its_twin_has_none(case: str, cost: str):
    assert share(f"{case}-clean", cost) < 0.05
    assert share(case, cost) > 0.1


def test_repeated_arguments_show_and_the_twin_has_none():
    assert repeated("redundancy-clean") < 0.05
    for case in ("redundancy", "literal"):
        assert repeated(case) > 0.2


@pytest.mark.parametrize("case", ["nat", "nat-clean"])
def test_a_report_says_where_and_never_whether_it_is_good(
    case: str, capsys: pytest.CaptureFixture[str]
):
    assert main(["report", "-i", str(PROFILES / f"{case}.json")]) == 0
    out = capsys.readouterr().out
    assert "remainders" in out
    assert "the least it can be" in out


def test_the_function_that_does_nat_arithmetic_is_named():
    assert "remaindersNat" in report.report(recorded("nat"), "nat").split("Nat operations")[1]


def test_an_unknown_cost_or_file_is_an_error(tmp_path: Path):
    with pytest.raises(SystemExit, match="no cost bignum"):
        report.report(recorded("nat"), "bignum")
    with pytest.raises(SystemExit, match="lean-perf record"):
        record.load(tmp_path / "none.json")
    (tmp_path / "old.json").write_text("{}")
    with pytest.raises(SystemExit, match="not from this version"):
        record.load(tmp_path / "old.json")


def test_warnings_come_with_every_answer():
    p = Profile(command=["app"], machine="m", sources={}, missing={}, topdown={}, seconds=1, warnings=["assertions are on"], rows=[Row(function="f", cost="")], nat=[], calls=[])  # fmt: skip
    for text in (report.report(p), redundancy.show(p, {})):
        assert "WARNING  assertions are on" in text


@given(
    st.dictionaries(st.integers(0, 50), st.tuples(st.integers(0, 10**9), st.integers(0, 999))),
    st.sampled_from(["l_f", "memcpy", "lean_nat_add", "mi_free", "other"]),
)
def test_rows_add_up_to_all_that_was_recorded(found: dict[int, tuple[int, int]], symbol: str):
    at = Counter({("app", a): n for a, (n, _) in found.items()})
    samples = Counter({("app", a): n for a, (_, n) in found.items()})
    p = Counts("app", at, {("app", a): symbol if a % 2 else "l_g" for a in found})
    rows = record._Reader(p, {}).rows({"samples": samples, "instructions": at})
    assert sum(r.instructions for r in rows) == at.total()
    assert sum(r.samples for r in rows) == samples.total()


@pytest.mark.parametrize(
    ("chain", "cost"),
    [
        (("lean_unbox", "lean_nat_add", "l_f"), "nat"),
        (("lean_usize_to_nat", "l_f"), "nat"),
        (("lean_inc_ref", "l_f"), "rc"),
        (("lean_dec", "l_f"), "rc"),
        (("lean_dec_ref_cold",), "rc"),
        (("lean_mark_mt",), "mt"),
        (("mi_free",), "alloc"),
        (("lean_alloc_ctor", "l_f"), "alloc"),
        (("lean_unbox_uint64", "l_f"), "box"),
        (("lean_apply_2",), "closure"),
        (("lean_copy_expand_array",), "copy"),
        (("lean_uint64_add", "l_f"), ""),
        (("l_f", "lean_nat_add"), ""),
    ],
)
def test_an_instruction_belongs_to_the_runtime_function_it_came_from(
    chain: tuple[str, ...], cost: str
):
    assert record.cost_of(chain) == cost


def test_both_tools_use_the_same_costs():
    assert record.RUNTIME.keys() == set(COSTS)


def test_work_in_a_circle_of_calls_is_counted_once():
    """Callgrind gives each call in a circle nearly all of it: 90% here for `any` and its closure."""
    calls = {
        ("main", "l_any"): 1,
        ("l_any", "lean_apply_1"): 5000,
        ("lean_apply_1", "l_body"): 5000,
        ("l_body", "l_any"): 5000,
        ("l_body", "l_score"): 5000,
        ("main", "l_once"): 5000,
    }
    inside = dict.fromkeys(calls, 900) | {("l_body", "l_score"): 700, ("main", "l_once"): 100}
    own = {"main": 0, "l_any": 60, "lean_apply_1": 70, "l_body": 70, "l_score": 700, "l_once": 100}
    p = Counts(
        "app",
        Counter({("app", i): n for i, n in enumerate(own.values())}),
        {("app", i): f for i, f in enumerate(own)},
        calls=Counter(calls),
        inside=Counter(inside),
    )
    assert {c.symbol: c.inclusive for c in record._calls(p)} == {
        "l_body": 770,
        "l_score": 700,
        "l_once": 100,
        "l_any": 60,
    }


@given(st.sets(st.tuples(st.sampled_from("abcdef"), st.sampled_from("abcdef"))))
def test_a_circle_is_whoever_reaches_each_other(calls: set[tuple[str, str]]):
    p = Counts("app", calls=Counter(dict.fromkeys(calls, 1)))
    circle = record._circles(p)
    reach = {f: {f} for f in circle}
    for _ in circle:
        for a, b in calls:
            reach[a] |= reach[b]
    for a in circle:
        for b in circle:
            assert (circle[a] == circle[b]) == (a in reach[b] and b in reach[a])


def test_simulated_numbers_are_marked_and_missing_ones_listed():
    p = recorded("nat")
    text = report.report(p)
    for event in ("Branch misses", "Cache misses"):
        assert (f"{event}*" in text) == ("simulated" in p.sources[event.lower().replace(" ", "_")])
    real = p.model_copy(update={"sources": dict.fromkeys(p.sources, "perf"), "missing": {}})
    assert "*" not in report.report(real)
    lacking = p.model_copy(update={"missing": {"topdown": "no counters"}})
    assert "Missing topdown: no counters" in report.report(lacking)


STAT = """
{"counter-value" : "8123.000000", "unit" : "", "event" : "branch-misses:u", "pcnt-running" : 100.00}
{"counter-value" : "<not supported>", "unit" : "", "event" : "cache-misses:u", "pcnt-running" : 100.00}
{"metric-value" : "31.5", "metric-unit" : "%  tma_backend_bound"}
"""


@pytest.mark.parametrize("hidden", [True, False])
def test_the_best_source_of_the_machine_is_used(
    hidden: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A counter that is there is sampled; for one that is not, callgrind simulates."""
    path = ("app", 1)
    counted = Counts(
        "app", Counter({path: 10}), {path: "l_f"}, Counter({path: 3}), Counter({path: 4})
    )
    asked = []
    stat = {} if hidden else {"branch-misses:u": 8.0, "cache-misses:u": 9.0}

    def sampled(*args: object):
        asked.append(args[3] if len(args) > 3 else "time")
        return Counter({path: 50}), 1

    def count(*_: object, simulate: bool) -> Counts:
        assert simulate == hidden
        return counted

    for name, fake in {
        "_sampled": sampled, "_counted": count, "program": lambda *_: "app",
        "_stat": lambda *args: ({} if hidden else {"backend": 31.5}) if "--topdown" in args else stat,
        "_warnings": lambda *_: [],
    }.items():  # fmt: skip
        monkeypatch.setattr(record, name, fake)
    monkeypatch.setattr(record.shutil, "which", lambda tool: tool)
    monkeypatch.setattr(callgrind, "places", lambda *_: {})
    p = record.record(["app"], tmp_path)
    assert asked == (["time"] if hidden else ["time", *record.EVENTS])
    assert p.rows[0].branch_misses == (3 if hidden else 50)
    assert ("simulated" in p.sources["branch_misses"]) == hidden
    assert set(p.missing) == ({"topdown", *record.EVENTS} if hidden else set())
    assert bool(p.topdown) != hidden


def test_perf_stat_is_read_without_what_is_not_supported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    perf = tmp_path / "perf"
    perf.write_text(f"#!/bin/sh\ncat >&2 <<'END'{STAT}END\n")
    perf.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    found = record._stat(["app"], tmp_path)
    assert found == {"branch-misses:u": 8123, "%  tma_backend_bound": 31.5}


def test_callgrind_output_is_read_by_address():
    text = """events: Ir DLmr Bcm
ob=(1) /bin/app
fn=(1) l_f
0x10 1 5 2
+4 * 5
cfn=(2) lean_apply_1
calls=3 0x90
* * 40
fn=(2)
0x90 7 40 0 1
"""
    p = callgrind.parse(text, "/bin/app")
    assert p.at == {("/bin/app", 0x10): 5, ("/bin/app", 0x14): 5, ("/bin/app", 0x90): 40}
    assert p.function["/bin/app", 0x90] == "lean_apply_1"
    assert p.calls == {("l_f", "lean_apply_1"): 3}
    assert p.inside == {("l_f", "lean_apply_1"): 40}
    assert p.cache_misses == {("/bin/app", 0x10): 2}
    assert p.branch_misses == {("/bin/app", 0x90): 1}
    assert p.sites["lean_apply_1"] == {0x14: 3}


@pytest.mark.parametrize("missing", ["perf", "valgrind"])
def test_a_missing_tool_is_named(missing: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(record.shutil, "which", lambda tool: None if tool == missing else tool)
    with pytest.raises(SystemExit, match=f"needs {missing}"):
        record.record(["app"], tmp_path)
