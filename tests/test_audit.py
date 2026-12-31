"""Known answers: tests/lean/Waste.lean holds ordinary loops, each with one planted waste, and a
twin without it. tests/lean/audits has the template and the recorded evidence of each."""

from collections import Counter
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf import audit, profile
from lean_perf.audit import Evidence, Plan, Repeats, Timing
from lean_perf.costs import COSTS
from lean_perf.parse import count

ROOT = Path(__file__).resolve().parents[1]
AUDITS = ROOT / "tests/lean/audits"
CASES = sorted(p.stem for p in AUDITS.glob("*.toml"))
# The checks that may fail. A closure over numbers and a list both allocate too.
PLANTED = {
    "copies": {"copies"},
    "data": {"data"},
    "nat": {"nat"},
    "abstractions": {"abstractions", "data"},
    "lists": {"abstractions", "data"},
    "scaling": {"scaling"},
    "threads": {"threads"},
    "repeats": {"repeats"},
    "literal": {"repeats"},
    "guesses": {"guesses"},
    "waiting": {"waiting"},
}


def recorded(case: str) -> tuple[Evidence, Plan]:
    evidence = Evidence.model_validate_json((AUDITS / f"{case}.json").read_text())
    if case == "guesses":
        # Recorded where the processor's counter was hidden: half of the guesses are wrong.
        evidence.guessed = {"run": 32_000_000, "small": 100_000}
    return evidence, Plan.load(AUDITS / f"{case}.toml")


def failed(e: Evidence, plan: Plan) -> set[str]:
    return {f.check for f in audit.judge(e, plan, ROOT) if f.status == "FAIL"}


def finished() -> tuple[Evidence, Plan]:
    """A clean twin with a floor: every check has an answer."""
    e, plan = recorded("nat-clean")
    assert e.run
    return e.model_copy(update={"floors": {"floor": e.run}}), plan


@pytest.mark.parametrize("case", sorted(PLANTED))
def test_the_planted_waste_is_named_and_nothing_else(case: str):
    assert failed(*recorded(case)) == PLANTED[case]


@pytest.mark.parametrize("case", [c for c in CASES if c.endswith("-clean")])
def test_the_clean_twin_passes_all_but_the_floor(case: str):
    findings = audit.judge(*recorded(case), ROOT)
    assert {f.check for f in findings if f.status != "PASS"} == {"floor"}
    assert audit.verdict(findings)[0] == 2


def test_every_waste_has_a_case():
    assert set(CASES) == PLANTED.keys() | {c for c in CASES if c.endswith("-clean")}
    assert set(COSTS) <= set().union(*PLANTED.values())


def test_a_finished_program_is_optimized():
    assert audit.verdict(audit.judge(*finished(), ROOT))[0] == 0


@given(
    st.sets(
        st.sampled_from(["small", "repeats", "machine", "floors", "debug", "sampled", "needed"]),
        min_size=1,
    )
)
def test_what_was_not_looked_at_never_passes(missing: set[str]):
    e, plan = finished()
    gone = {"debug": False, "sampled": False, "floors": {}}
    e = e.model_copy(update={k: gone.get(k) for k in missing - {"needed"}})
    if "needed" in missing:
        plan = plan.model_copy(update={"needed": {}})
    assert audit.verdict(audit.judge(e, plan, ROOT))[0] == 2


@pytest.mark.parametrize(
    "change",
    [
        {"asserts": ["lean_is_ctor(o)"]},
        {"unoptimized": ["lean_box"]},
        {"interpreted": 0.5},
        {"original": 1},
    ],
)
def test_an_invalid_measurement_ends_the_audit(change: dict[str, object]):
    e, plan = finished()
    findings = audit.judge(e.model_copy(update=change), plan, ROOT)
    assert [(f.check, f.status) for f in findings] == [("measurement", "FAIL")]


@given(st.floats(1.0, 100.0))
def test_the_floor_passes_within_its_limit(times: float):
    e, plan = finished()
    assert e.run
    ns = audit._nanoseconds(e.run, e.start)
    floor = Timing(units=1_000_000_000, cpu=[ns / times] * 5, memory=0)
    status = {
        f.check: f.status
        for f in audit.judge(e.model_copy(update={"floors": {"f": floor}}), plan, ROOT)
    }
    if abs(times - plan.limits.floor) > 1e-6:
        assert status["floor"] == ("PASS" if times < plan.limits.floor else "FAIL")


def test_time_before_the_first_unit_needs_a_reason():
    """The `waiting` programs fill a table of 64 MB first, which the cost of one unit leaves out."""
    e, plan = recorded("waiting-clean")
    bare = plan.model_copy(update={"needed": {}})
    status = {f.check: f.status for f in audit.judge(e, bare, ROOT)}
    assert (status["startup"], status["waiting"]) == ("OPEN", "PASS")


def test_a_short_program_is_run_until_it_adds_up(tmp_path: Path):
    timed = audit._timed({"run": "sh -c 'echo items=3'"}, tmp_path, "items")["run"]
    assert audit.ROUNDS < len(timed.cpu) <= audit.MOST


def test_simulated_wrong_guesses_only_leave_the_question_open():
    e, plan = recorded("guesses")
    e = e.model_copy(update={"guessed": {}})
    status = {f.check: f.status for f in audit.judge(e, plan, ROOT)}
    assert status["guesses"] == "OPEN"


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
    assert audit._guessed("app", tmp_path) == wrong


def test_arguments_seen_only_in_part_leave_repeats_open():
    e, plan = finished()
    seen = {"f": Repeats(share=0.9, calls=2000, different=1000, partly=True)}
    e = e.model_copy(update={"repeats": seen})
    status = {f.check: f.status for f in audit.judge(e, plan, ROOT)}
    assert status["repeats"] == "OPEN"


@pytest.mark.parametrize(("code", "status"), [(0, "PASS"), (1, "FAIL"), (2, "OPEN")])
def test_a_check_of_the_project_reads_the_evidence(code: int, status: str):
    e, plan = finished()
    run = f"""sh -c 'grep -o "\\"unit\\":\\"items\\""; exit {code}'"""
    own = audit.Check(name="mine", run=run)
    findings = audit.judge(e, plan.model_copy(update={"check": [own]}), ROOT)
    assert findings[-1] == audit.Finding("mine", status, '"unit":"items"')


def test_the_template_loads_and_names_the_real_defaults():
    path = ROOT / "skills/lean-perf/assets/audit.toml"
    plan = Plan.load(path)
    text = path.read_text()
    for name, value in plan.limits.model_dump().items():
        assert f"# {name} = {value:.2f}" in text or f"# {name} = {value}" in text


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
    assert audit._kind(chain) == kind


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
        {},
    )
    assert audit._hot_functions(p) == {"l_body": 0.77, "l_score": 0.7, "l_once": 0.1, "l_any": 0.06}


@given(st.sets(st.tuples(st.sampled_from("abcdef"), st.sampled_from("abcdef"))))
def test_a_circle_is_whoever_reaches_each_other(calls: set[tuple[str, str]]):
    p = profile.Profile("app", {}, {}, {}, Counter(dict.fromkeys(calls, 1)), Counter(), {})
    circle = audit._circles(p)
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
