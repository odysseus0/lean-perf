import re
import shlex
import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf.compare import compare, verdict
from lean_perf.stats import Estimate

bound = st.floats(0.01, 100)


def program(code: str) -> str:
    return shlex.join([sys.executable, "-c", code])


FAST = program("print('sum=6 ns=2')")
SLOW = program("import time; time.sleep(0.2); print('sum=6 ns=4')")


@given(st.tuples(bound, bound, bound), st.integers(1, 20))
def test_a_change_is_called_only_when_the_interval_excludes_one(
    ends: tuple[float, float, float], n: int
) -> None:
    low, mid, high = sorted(ends)
    called = verdict(Estimate(mid, low, high, low, high, n))
    assert (called == "lower") == (n >= 5 and high < 1)
    assert (called == "higher") == (n >= 5 and low > 1)


def test_wall_time_and_a_printed_metric(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert compare(tmp_path, SLOW, FAST, rounds=5, counts=["sum"]) == 0
    assert capsys.readouterr().out.rstrip().endswith("faster")
    assert compare(tmp_path, FAST, SLOW, rounds=5, counts=["sum"], metric="ns") == 0
    out = capsys.readouterr().out
    assert "sum=6 in every run" in out
    assert "new/old 2 " in out
    assert out.rstrip().endswith("higher")


def test_cpu_time_leaves_out_waiting(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    busy = program("import time\nwhile time.process_time() < 0.15: pass\nprint('sum=6')")
    waits = program("import time; time.sleep(0.3); print('sum=6')")
    assert compare(tmp_path, busy, waits, rounds=5, metric="cpu") == 0
    assert capsys.readouterr().out.rstrip().endswith("lower")


def test_too_few_rounds_decide_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert compare(tmp_path, SLOW, FAST, rounds=1, counts=["sum"]) == 0
    assert "fewer than 5 rounds" in capsys.readouterr().out


def test_different_work_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert compare(tmp_path, "echo sum=1", "echo sum=2", rounds=1) == 1
    assert "DIFFERENT WORK" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("new", "options", "message"),
    [
        (program("import time; print(time.time_ns())"), {}, "changes between runs"),
        (FAST, {"counts": ["states"]}, "printed no states"),
        (FAST, {"metric": "misses"}, "did not print a positive number for misses"),
        (program("import sys; sys.exit('boom')"), {}, "boom"),
        (program("import time; time.sleep(60)"), {"timeout": 0.5}, "out of time"),
        ("no-such-program", {}, "cannot run"),
    ],
)
def test_what_cannot_be_compared_says_why(
    tmp_path: Path, new: str, options: dict, message: str
) -> None:
    with pytest.raises(SystemExit, match=message):
        compare(tmp_path, FAST if options.get("metric") else new, new, rounds=2, **options)


def test_silent_commands_are_not_called_the_same(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert compare(tmp_path, "true", "sleep 0", rounds=1) == 0
    out = capsys.readouterr().out
    assert "not checked, both commands print nothing" in out
    assert "identical output" not in out


def test_memory_and_cpu_time_are_shown_beside_the_time(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    big = program("x = bytearray(200_000_000); print('sum=6')")
    assert compare(tmp_path, "echo sum=6", big, rounds=1) == 0
    out = capsys.readouterr().out
    found = re.search(
        r"CPU time (\S+) ms -> (\S+) ms, peak memory at most (\S+) MB -> (\S+) MB", out
    )
    assert found, out
    _, _, floor, used = (float(x) for x in found.groups())
    assert floor < 50
    assert 200 <= used <= 230


def test_each_run_starts_with_an_environment_of_another_size(tmp_path: Path) -> None:
    command = shlex.join(["sh", "-c", "env | wc -c >> sizes; echo same"])
    assert compare(tmp_path, command, command, rounds=10) == 0
    assert len(set((tmp_path / "sizes").read_text().split())) > 10
