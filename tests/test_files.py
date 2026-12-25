from pathlib import Path

import pytest

from lean_perf.build import digest
from lean_perf.models import Claims, Experiments, Witnesses
from lean_perf.witnesses import check

ROOT = Path(__file__).resolve().parents[1] / "examples" / "silent-copy"
EXPERIMENTS = Experiments.load(ROOT / "experiments.toml")
CLAIMS = Claims.load(ROOT / "claims.toml").claims
WITNESSES = Witnesses.load(ROOT / "witnesses.toml").witnesses


@pytest.mark.parametrize("cid", sorted(CLAIMS))
def test_claim_names_a_real_measurement(cid: str):
    c = CLAIMS[cid]
    if c.kind == "source":
        return
    e = EXPERIMENTS.experiments[c.experiment]
    assert set(c.labels()) <= {v.label for v in e.variants}
    assert c.metric in EXPERIMENTS.metrics(c.experiment)


def test_every_experiment_is_claimed():
    assert set(EXPERIMENTS.experiments) <= {c.experiment for c in CLAIMS.values()}


def test_every_source_exists():
    for p in EXPERIMENTS.programs.values():
        assert all((ROOT / s).is_file() for s in p.sources), p.sources
    for w in WITNESSES.values():
        assert all((ROOT / s).is_file() for s in w.sources), w.sources


@pytest.mark.parametrize("wid", sorted(WITNESSES))
def test_committed_witness_passes_its_directives(wid: str):
    path = ROOT / "results" / "witnesses" / f"{wid}.txt"
    v = check(path, WITNESSES[wid])
    assert v.status == "PASS", v.detail
    for s in WITNESSES[wid].sources:
        assert f"source: {s} sha256 {digest(ROOT / s)}" in path.read_text(), f"{s} changed since"
