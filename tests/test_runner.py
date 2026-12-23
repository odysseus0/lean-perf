from pathlib import Path

import pydantic
import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf.claims import check, counts
from lean_perf.execute import Outcome
from lean_perf.models import Claim, Experiments, IdleCheck, Machine
from lean_perf.runner import run
from lean_perf.summary import frame

UNCHECKED = lambda: IdleCheck(time="t", checked=False)  # noqa: E731
MACHINE = Machine(name="test", cpu="", cores=4, kernel="", toolchains={})
EXPERIMENTS = Experiments.model_validate(
    {
        "programs": {
            "fast": {"build": ["true"], "out": "fast", "sources": ["fast.c"]},
            "slow": {"build": ["true"], "out": "slow", "sources": ["slow.c"]},
        },
        "events": {"std": {"instructions": "instructions:u", "cycles": "cycles:u"}},
        "experiments": {
            "t": {
                "title": "t",
                "section": "s",
                "rounds": 4,
                "events": "std",
                "timer": "ns_per_item",
                "unit": "items",
                "counts": ["items"],
                "variants": [
                    {"label": "fast", "program": "fast"},
                    {"label": "slow", "program": "slow"},
                ],
            }
        },
    }
)


class Fake:
    isolated = True

    def __init__(self, items: dict[str, int] | None = None) -> None:
        self.items = items or {}

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome:
        name = Path(argv[0]).name
        ns = {"fast": 100.0, "slow": 250.0}[name]
        n = self.items.get(name, 1000)
        return Outcome(
            0,
            {"items": str(n), "ns_per_item": str(ns)},
            {"instructions:u": ns * 4 * n, "cycles:u": ns * 2 * n},
            {"walltime": ns * n / 1e9},
        )


def result(executor: Fake | None = None):
    binaries = {"fast": Path("fast"), "slow": Path("slow")}
    return run("t", EXPERIMENTS, binaries, MACHINE, executor or Fake(), seed=3, idle=UNCHECKED)


def test_run_records_every_round_and_its_order():
    r = result()
    assert len(r.samples) == 8
    assert [x.label for x in r.samples] == [label for order in r.orders for label in order]


def test_counters_are_per_unit_of_work():
    df = frame(result(), EXPERIMENTS)
    assert set(df.filter(df["label"] == "slow")["instructions"].to_list()) == {1000.0}
    assert set(df["ipc"].to_list()) == {2.0}


def test_ratio_claim_passes_inside_its_band_and_fails_outside():
    df = frame(result(), EXPERIMENTS)
    claim = {
        "text": "",
        "kind": "ratio",
        "change": "x",
        "experiment": "t",
        "of": "slow",
        "to": "fast",
    }
    inside = Claim.model_validate(claim | {"band": {"low": 2, "high": 3}})
    outside = Claim.model_validate(claim | {"band": {"low": 3, "high": 4}})
    assert check(inside, df).status == "PASS"
    assert check(outside, df).status == "FAIL"


@given(st.integers(1, 10**6), st.integers(1, 10**6))
def test_counts_pass_only_when_every_variant_did_the_same_work(a: int, b: int):
    df = frame(result(Fake({"fast": a, "slow": b})), EXPERIMENTS)
    assert (counts(df, ["items"]).status == "PASS") == (a == b)


def test_more_than_four_events_is_refused():
    raw = EXPERIMENTS.model_dump()
    raw["events"]["std"] |= {"a": "a:u", "b": "b:u", "c": "c:u"}
    with pytest.raises(pydantic.ValidationError, match="multiplex"):
        Experiments.model_validate(raw)
