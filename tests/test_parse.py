from hypothesis import given
from hypothesis import strategies as st

from lean_perf.parse import pairs, perf_csv

events = st.dictionaries(
    st.from_regex(r"[a-z][a-z0-9-]{0,12}:u", fullmatch=True),
    st.integers(0, 2**60),
    max_size=6,
)


@given(events)
def test_perf_csv_reads_back_what_perf_writes(counts: dict[str, int]):
    text = "\n".join(f"{v},,{k},1000,100.00,," for k, v in counts.items())
    got = perf_csv(text)
    assert {k: v for k, v in got.items() if not k.startswith("running:")} == {
        k: float(v) for k, v in counts.items()
    }
    assert all(got[f"running:{k}"] == 100.0 for k in counts)


def test_perf_csv_leaves_out_uncounted_events():
    text = "<not counted>,,r5f:u,0,0.00,,\n12,,cycles:u,1,100.00,,"
    assert perf_csv(text) == {"cycles:u": 12.0, "running:cycles:u": 100.0}


@given(st.dictionaries(st.from_regex(r"[a-z_]{1,8}", fullmatch=True), st.integers(), max_size=5))
def test_pairs_reads_back_a_key_value_line(kv: dict[str, int]):
    line = " ".join(f"{k}={v}" for k, v in kv.items())
    assert pairs(line) == {k: str(v) for k, v in kv.items()}


def test_pairs_reads_the_lines_lean_core_benchmarks_print():
    text = "sum=3\nmeasurement: insertHit 41.5 s\nmeasurement: iterations 42\nmeasurement: a b c d"
    assert pairs(text) == {"sum": "3", "insertHit": "41.5", "iterations": "42"}
