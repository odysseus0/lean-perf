"""Known answers: tests/lean/Costs.lean holds loops with a cost and without; Costs.ir is their IR."""

from pathlib import Path

import pytest

from lean_perf import costs, ir

LEAN = Path(__file__).resolve().parent / "lean"
FUNCTIONS = ir.parse((LEAN / "Costs.ir").read_text())
FOUND = {
    r.function.name: {(h.cost, h.what) for h in r.hits} for r in costs.Module(FUNCTIONS).reports()
}
PAGE = Path(__file__).resolve().parents[1] / "skills/lean-perf/references/lean-costs.md"


@pytest.mark.parametrize(
    ("function", "cost", "what"),
    [
        ("copies", "copies", "ByteArray.set! updates field 0 of argument 1 while argument 1"),
        ("boxes", "data", "boxes a UInt64"),
        ("indirect", "abstractions", "calls a function it was passed"),
        ("tuples", "abstractions", "allocates Prod.mk"),
        ("bigNumbers", "nat", "Nat.add"),
        ("counted", "threads", "counts references to argument 1"),
    ],
)
def test_each_cost_is_found(function: str, cost: str, what: str):
    assert any(c == cost and w.startswith(what) for c, w in FOUND[function])


@pytest.mark.parametrize(
    ("function", "cost"),
    [
        ("inPlace", "copies"),
        ("unboxed", "data"),
        ("direct", "abstractions"),
        ("direct", "nat"),
        ("uncounted", "threads"),
    ],
)
def test_the_twin_without_it_is_not_accused(function: str, cost: str):
    assert cost not in {c for c, _ in FOUND.get(function, set())}


def test_every_line_of_a_body_is_parsed():
    def count(body: tuple[ir.Stmt, ...]) -> int:
        return sum(1 + sum(bool(name) + count(arm) for name, arm in s.branches) for s in body)

    for f in FUNCTIONS:
        assert count(f.body) == len(f.text.splitlines()) - 1, f.name


def test_find_takes_a_short_name_and_refuses_an_unknown_one():
    assert ir.find(FUNCTIONS, "copies").name == "copies"
    with pytest.raises(SystemExit, match="no function nosuch"):
        ir.find(FUNCTIONS, "nosuch")


def test_every_cost_names_a_section_of_the_page():
    headings = {
        line[3:].lower().replace(" ", "-")
        for line in PAGE.read_text().splitlines()
        if line.startswith("## ")
    }
    assert set(costs.SECTIONS.values()) <= headings
