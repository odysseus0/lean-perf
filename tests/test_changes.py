"""Each ratio claim times one declared change: its pair differs in exactly that factor.

A factor only one of the two declares (a choice one language has and the
other lacks) is not compared. A contrast of two wholes by design says what
it compares instead and is exempt, but its pair must differ somewhere.
"""

from pathlib import Path

import pytest

from lean_perf.models import Claims, Experiments

ROOT = Path(__file__).resolve().parents[1] / "examples" / "silent-copy"
EXPERIMENTS = Experiments.load(ROOT / "experiments.toml")
RATIOS = {
    cid: c for cid, c in Claims.load(ROOT / "claims.toml").claims.items() if c.kind == "ratio"
}


@pytest.mark.parametrize("cid", sorted(RATIOS))
def test_ratio_claim_isolates_its_change(cid: str):
    c = RATIOS[cid]
    d = EXPERIMENTS.differences(c.experiment, c.of, c.to)
    if c.compares:
        assert d, f"{cid} compares two variants with the same factors"
    else:
        assert set(d) == {c.change}, f"{cid}: declared {c.change}, differs in {d}"


def test_factor_bases_exist():
    for name, f in EXPERIMENTS.factors.items():
        assert name in EXPERIMENTS.programs, name
        assert f.get("base", name) in EXPERIMENTS.factors, name


@pytest.mark.parametrize("experiment", sorted(EXPERIMENTS.experiments))
def test_distinct_commands_have_distinct_factors(experiment: str):
    seen: dict[tuple[tuple[str, str], ...], str] = {}
    for v in EXPERIMENTS.experiments[experiment].variants:
        key = tuple(sorted(EXPERIMENTS.variant_factors(experiment, v.label).items()))
        assert key not in seen, f"{v.label} and {seen[key]} share every factor"
        seen[key] = v.label
