import subprocess

from hypothesis import given
from hypothesis import strategies as st

from lean_perf.idle import busy_processes, cpu_totals, observe, proc_ticks

jiffies = st.lists(st.integers(0, 10**9), min_size=8, max_size=10)


@given(jiffies)
def test_cpu_totals_partition_the_total(f: list[int]) -> None:
    busy, steal, total = cpu_totals("cpu  " + " ".join(map(str, f)) + "\ncpu0 1 2 3")
    idle = f[3] + f[4]
    assert busy + steal + idle == total == sum(f[:8])
    assert steal == f[7]


def test_proc_ticks_reads_a_command_with_spaces_and_parens() -> None:
    line = "42 (my (odd) cmd) R 1 42 42 0 -1 4194304 10 0 0 0 150 30 0 0 20 0 1 0 5 0 0"
    assert proc_ticks(line) == ("my (odd) cmd", 180)


def test_busy_processes_lists_only_those_above_the_floor() -> None:
    before = {1: ("lake", 0), 2: ("sshd", 0), 3: ("cargo", 0)}
    after = {1: ("lake", 100), 2: ("sshd", 1), 3: ("cargo", 0), 4: ("rustc", 50)}
    assert busy_processes(before, after, 1.0, 100) == ["1 lake 1.00", "4 rustc 0.50"]


def test_observe_returns_whatever_the_load() -> None:
    lines: list[str] = []
    busy = subprocess.Popen(["sh", "-c", "while :; do :; done"])
    try:
        seen = observe(lines.append)
    finally:
        busy.kill()
        busy.wait()
    assert not seen.checked or (seen.busy > 0.1 and "measuring anyway" in lines[0])
