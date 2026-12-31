"""Known answers: tests/lean/Waste.lean holds ordinary loops, each with one planted waste, and a
twin without it. tests/lean/recordings has what `record.py` measured of each."""

from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf import profile, read, record, repeats
from lean_perf.__main__ import main
from lean_perf.costs import COSTS
from lean_perf.parse import count
from lean_perf.record import Event, Machine, Recording, Row

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / "tests/lean/recordings"


def recorded(case: str, size: str) -> Recording:
    return record.load(RECORDINGS / f"{case}.{size}.json")


def extra(case: str) -> Recording:
    return read.less(recorded(case, "large"), recorded(case, "small"))


def each(cost: str):
    """How often one more unit does what belongs to a Cost."""

    def of(case: str) -> float:
        r = extra(case)
        return sum(e.times for e in r.events if e.cost == cost) / r.units

    return of


def guesses(case: str) -> float:
    r = extra(case)
    return r.total("guesses") / r.units


def nanoseconds(case: str) -> float:
    r = extra(case)
    return 1e9 * r.seconds / r.units


def grows(case: str) -> float:
    return read.power(recorded(case, "small"), recorded(case, "large"))


def again(case: str) -> float:
    """The largest share of instructions behind calls whose arguments came before."""
    r = recorded(case, "calls")
    seen = repeats.SEEN.validate_json((RECORDINGS / f"{case}.seen.json").read_text())
    shares = [
        (1 - s["different"] / s["calls"]) * f.instructions / r.total("instructions")
        for f in r.functions
        if (s := seen.get(f.symbol)) and s["calls"]
    ]
    return max(shares, default=0)


# The number that shows each waste, its twin, and a value between the two.
SHOWN = {
    "copies": (each("copies"), "copies-clean", 0.1),
    "data": (each("data"), "data-clean", 0.1),
    "abstractions": (each("abstractions"), "abstractions-clean", 0.1),
    "lists": (each("data"), "abstractions-clean", 0.1),
    "nat": (each("nat"), "nat-clean", 0.1),
    "threads": (each("threads"), "threads-clean", 0.1),
    "scaling": (grows, "scaling-clean", 1.5),
    "repeats": (again, "repeats-clean", 0.1),
    "literal": (again, "data-clean", 0.1),
    "guesses": (guesses, "guesses-clean", 0.1),
    "waiting": (nanoseconds, "waiting-clean", 50),
}


@pytest.mark.parametrize("case", sorted(SHOWN))
def test_the_number_that_shows_a_waste_tells_it_from_its_twin(case: str):
    number, twin, between = SHOWN[case]
    assert number(twin) < between < number(case)


def test_every_waste_and_every_cost_has_a_case():
    cases = {p.name.split(".")[0] for p in RECORDINGS.iterdir()}
    assert cases == SHOWN.keys() | {twin for _, twin, _ in SHOWN.values()}
    assert set(COSTS) <= SHOWN.keys()


@pytest.mark.parametrize("tool", ["spend", "waits", "growth"])
def test_a_tool_reports_waste_without_judging_it(tool: str, capsys: pytest.CaptureFixture[str]):
    """Every tool reads the same file, ends well whatever it found, and says what it can't see."""
    for case in ("nat", "nat-clean"):
        files = [str(RECORDINGS / f"{case}.{size}.json") for size in ("small", "large")]
        assert main([tool, *(files if tool == "growth" else files[1:])]) == 0
        out = capsys.readouterr().out
        assert recorded(case, "large").command in out
        assert any(limit in out for limit in ("lower bound", "says nothing", "can't tell"))


def test_the_function_that_asks_for_a_cost_is_named():
    text = read.spend(recorded("nat", "large"), "nat")
    assert "remaindersNat" in text.split("by who asks for them")[1]


amounts = st.integers(0, 10**9)


@given(
    st.dictionaries(st.integers(0, 50), st.tuples(amounts, amounts, amounts), min_size=1),
    st.sampled_from(["l_f", "memcpy", "lean_nat_add", "mi_free", "other"]),
)
def test_rows_add_up_to_all_that_was_counted(found: dict[int, tuple[int, int, int]], symbol: str):
    at, wrong, missed = (Counter({("app", a): n[i] for a, n in found.items()}) for i in range(3))
    names = {("app", a): symbol if a % 2 else "l_g" for a in found}
    p = profile.Profile("app", {}, dict(at), names, Counter(), Counter(), {}, wrong, missed)
    rows = record._Reader(p, Counter()).rows(Counter())
    for column, all_of_it in (("instructions", at), ("guesses", wrong), ("misses", missed)):
        assert sum(getattr(r, column) for r in rows) == all_of_it.total()


@given(st.integers(1, 10**6), st.integers(1, 10**6), amounts, amounts)
def test_a_fixed_part_and_a_part_for_each_unit_are_told_apart(
    small: int, more: int, fixed: int, one: int
):
    large = small + more
    found = read.split(small, large, fixed + one * small, fixed + one * large)
    assert found == pytest.approx((fixed, one), rel=1e-6, abs=1e-3 * large)


def a_recording(**change: object) -> Recording:
    r = Recording(
        command="app", unit="items", units=100, cpu=[1e-5], memory=1e6,
        rows=[Row(place="f", cost="", instructions=1000, misses=100, guesses=10, samples=5)],
        events=[Event(place="f", cost="data", times=200)], functions=[],
        machine=Machine(instruction=0.1, overlapped=5, dependent=80, mispredict=6),
    )  # fmt: skip
    return r.model_copy(update=change)


def test_waits_counts_what_was_executed():
    # 10 instructions, 1 miss and 0.1 wrong guesses per unit: 1 + 5 + 0.6 ns.
    text = read.waits(a_recording())
    assert "100 ns per unit, measured" in text
    assert "6.6 ns at least" in text
    assert "simulated" in text
    assert "counted" in read.waits(a_recording(counted_guesses=20))


def test_warnings_come_with_every_answer():
    r = a_recording(warnings=["assertions are on"])
    for text in (read.spend(r), read.waits(r), repeats.show(r, {})):
        assert "WARNING  assertions are on" in text


@pytest.mark.parametrize("other", [{"units": 0}, {"unit": "rows"}, {}])
def test_growth_needs_two_sizes_of_one_unit(other: dict[str, object]):
    with pytest.raises(SystemExit):
        read.growth(a_recording(), a_recording(**other))


def test_a_short_program_is_run_until_it_adds_up(tmp_path: Path):
    command = "sh -c 'echo items=3'"
    cpu, _, units = record._timed(tmp_path, [command], "items")[command]
    assert units == 3
    assert record.ROUNDS < len(cpu) <= record.MOST


@pytest.mark.parametrize(
    ("printed", "wrong"),
    [
        ("123,,branch-misses:u,100,100.00,,", 123),
        ("5,,cpu_core/branch-misses/u,1,50.00,,\n7,,cpu_atom/branch-misses/u,1,50.00,,", 12),
        ("<not supported>,,branch-misses:u,0,100.00,,", None),
    ],
)
def test_wrong_guesses_are_read_from_perf(
    printed: str, wrong: int | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    perf = tmp_path / "perf"
    perf.write_text(f"#!/bin/sh\ncat >&2 <<'END'\n{printed}\nEND\n")
    perf.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert record._guessed("app", tmp_path) == wrong


@pytest.mark.parametrize(
    ("chain", "kind"),
    [
        (("lean_unbox", "lean_nat_add", "l_f"), "nat"),
        (("lean_usize_to_nat", "l_f"), "nat"),
        (("lean_inc", "l_f"), "data"),
        (("mi_free",), "data"),
        (("lean_apply_2",), "abstractions"),
        (("lp_app_List_mapTR_loop___redArg",), "abstractions"),
        (("lean_copy_expand_array",), "copies"),
        (("lean_uint64_add", "l_f"), None),
        (("l_f", "lean_nat_add"), None),
    ],
)
def test_an_instruction_belongs_to_the_cost_it_was_inlined_from(
    chain: tuple[str, ...], kind: str | None
):
    assert record._kind(chain) == kind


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
    p = profile.Profile(
        "app",
        {"Ir": 1000},
        {("app", i): n for i, n in enumerate(own.values())},
        {("app", i): f for i, f in enumerate(own)},
        Counter(calls),
        Counter(inside),
        {f: Counter() for f in own},
    )
    assert {f.symbol: f.instructions for f in record._functions(p)} == {
        "l_body": 770,
        "l_score": 700,
        "l_once": 100,
        "l_any": 60,
    }


@given(st.sets(st.tuples(st.sampled_from("abcdef"), st.sampled_from("abcdef"))))
def test_a_circle_is_whoever_reaches_each_other(calls: set[tuple[str, str]]):
    p = profile.Profile("app", {}, {}, {}, Counter(dict.fromkeys(calls, 1)), Counter(), {})
    circle = record._circles(p)
    reach = {f: {f} for f in circle}
    for _ in circle:
        for a, b in calls:
            reach[a] |= reach[b]
    for a in circle:
        for b in circle:
            assert (circle[a] == circle[b]) == (a in reach[b] and b in reach[a])


def test_callgrind_output_is_read_by_address():
    text = """events: Ir Dr Dw I1mr D1mr D1mw ILmr DLmr DLmw Bc Bcm Bi Bim
ob=(1) /bin/app
fn=(1) l_f
0x10 1 5 0 0 0 0 0 0 2
+4 * 5
cfn=(2) lean_apply_1
calls=3 0x90
* * 40
fn=(2)
0x90 7 40 0 0 0 0 0 0 0 0 0 1
"""
    p = profile.callgrind(text, "/bin/app")
    assert p.totals == {"Ir": 50, "DLmr": 2, "Bcm": 1}
    assert p.at == {("/bin/app", 0x10): 5, ("/bin/app", 0x14): 5, ("/bin/app", 0x90): 40}
    assert p.calls == {("l_f", "lean_apply_1"): 3}
    assert p.inside == {("l_f", "lean_apply_1"): 40}
    assert p.sites["lean_apply_1"] == {0x14: 3}
    assert p.wrong == {("/bin/app", 0x90): 1}


@pytest.mark.parametrize(
    "text", ["items=1200", "did 1,200 items in 3 s", '{"items": 1200}', "1200 items"]
)
def test_a_count_is_found_as_programs_print_it(text: str):
    assert count(text, "items") == 1200


def test_no_count_is_none():
    assert count("12 itemsets, items=many", "items") is None
