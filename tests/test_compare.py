import json
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf.__main__ import check
from lean_perf.idle import observe
from lean_perf.lab import cmd_compare, cmd_quick, verdict
from lean_perf.models import Machine, Run, Sample
from lean_perf.stats import Estimate

MACHINE = Machine(name="m", cpu="", cores=4, kernel="", toolchains={})
bound = st.floats(0.01, 100)


def write_run(root: Path, name: str, walls_ms: list[float], cores: int = 4) -> None:
    run = Run(
        tier="quick",
        experiment=name,
        started="t",
        machine=MACHINE.model_copy(update={"cores": cores}),
        isolated=False,
        seed=0,
        orders=[[name]] * len(walls_ms),
        samples=[
            Sample(
                round=i,
                label=name,
                exitcode=0,
                output={"ns": str(w * 2)},
                counters={},
                executor={"wall_ns": w * 1e6},
            )
            for i, w in enumerate(walls_ms, start=1)
        ],
    )
    (root / "perf" / "runs").mkdir(parents=True, exist_ok=True)
    (root / "perf" / "runs" / f"{name}.json").write_text(run.model_dump_json())


@given(st.tuples(bound, bound, bound), st.integers(1, 20))
def test_a_change_is_called_only_when_the_interval_excludes_one(
    ends: tuple[float, float, float], n: int
) -> None:
    low, mid, high = sorted(ends)
    called = verdict(Estimate(mid, low, high, low, high, n))
    assert (called == "lower") == (n >= 5 and high < 1)
    assert (called == "higher") == (n >= 5 and low > 1)


@pytest.mark.parametrize("metric", ["wall", "ns"])
def test_compare_known_answers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], metric: str
) -> None:
    write_run(tmp_path, "base", [100, 101, 99, 100, 102])
    write_run(tmp_path, "half", [50, 51, 49, 50, 52])
    write_run(tmp_path, "same", [101, 99, 100, 103, 98])
    write_run(tmp_path, "once", [50])
    for new, expected in (
        ("half", ": lower"),
        ("same", "contains 1"),
        ("once", "fewer than 5 rounds"),
    ):
        assert cmd_compare(tmp_path, "base", new, metric=metric) == 0
        assert expected in capsys.readouterr().out


def test_compare_refuses_another_machine_and_an_unreported_metric(tmp_path: Path) -> None:
    write_run(tmp_path, "base", [1] * 5)
    write_run(tmp_path, "elsewhere", [1] * 5, cores=8)
    with pytest.raises(SystemExit, match="different machines"):
        cmd_compare(tmp_path, "base", "elsewhere")
    with pytest.raises(SystemExit, match="did not report misses"):
        cmd_compare(tmp_path, "base", "base", metric="misses")


@pytest.mark.parametrize("init", [False, True])
def test_quick_without_a_commit_says_to_commit(tmp_path: Path, init: bool) -> None:
    if init:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    with pytest.raises(SystemExit, match="commit first"):
        cmd_quick(tmp_path, experiment="e", cmd=["true"])


def test_strict_check_fails_on_an_unmeasured_claim(tmp_path: Path) -> None:
    claim = {"text": "", "kind": "value", "experiment": "e", "of": "a"}
    band = "{ low = 1, high = 2 }"
    body = "\n".join(f"{k} = {json.dumps(v)}" for k, v in claim.items())
    (tmp_path / "claims.toml").write_text(f"[claims.c]\n{body}\nband = {band}\n")
    assert check(tmp_path, tmp_path, None) == 0
    assert check(tmp_path, tmp_path, None, strict=True) == 1


def test_observe_returns_whatever_the_load() -> None:
    lines: list[str] = []
    busy = subprocess.Popen(["sh", "-c", "while :; do :; done"])
    try:
        seen = observe(lines.append)
    finally:
        busy.kill()
        busy.wait()
    assert not seen.checked or (seen.busy > 0.1 and "measuring anyway" in lines[0])
