import pydantic
import pytest
from hypothesis import given
from hypothesis import strategies as st

from lean_perf.models import Witness
from lean_perf.witnesses import excerpt

IR = """; ModuleID = 'sum.c'
define i64 @f(ptr %0) {
  %2 = load i32, ptr %0
  ret i64 0
}

define i64 @g(ptr %0) {
  ret i64 1
}"""


def test_excerpt_takes_each_selected_block_through_its_end():
    assert excerpt(IR, [r"^define .*@g\("], "^}") == "define i64 @g(ptr %0) {\n  ret i64 1\n}"
    assert excerpt(IR, [r"@f\(", r"@g\("], "^}").count("define") == 2


def test_excerpt_without_select_keeps_everything():
    assert excerpt(IR + "\n", [], "^}") == IR


def test_excerpt_refuses_a_pattern_that_matches_nothing():
    with pytest.raises(SystemExit):
        excerpt(IR, ["@h"], "^}")


@given(st.lists(st.sampled_from(["a", "}", "x"]), max_size=20))
def test_excerpt_is_a_contiguous_run_starting_at_the_match(lines: list[str]):
    text = "\n".join(["start", *lines])
    out = excerpt(text, ["^start$"], "^}").splitlines()
    assert out == ["start", *lines][: len(out)]


@pytest.mark.parametrize(
    "source",
    [
        {},
        {"module": "M", "command": ["lean"]},
        {"module": "M", "stage": "c", "functions": ["f"]},
        {"command": ["lean"], "functions": ["f"]},
        {"module": "M", "functions": ["f"], "select": ["^def f"]},
    ],
)
def test_a_witness_names_one_source_and_one_way_to_pick_from_it(source: dict):
    fields = {"claim": "c", "sources": ["M.lean"], "check": "CHECK: x"}
    assert Witness.model_validate(fields | {"module": "M", "functions": ["f"]})
    with pytest.raises(pydantic.ValidationError):
        Witness.model_validate(fields | source)
