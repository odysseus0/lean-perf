"""Known answers: Layouts.txt is what `#layout` prints for the types of tests/lean/Layouts.lean, and
Layouts.jsonl is what a compiled program reads back from values of them through the C runtime."""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

LEAN = Path(__file__).resolve().parent / "lean"
FIXED = {245: 24, 246: 24, 248: 24, 249: 32}
"""Bytes before the contents of a closure, an array, a scalar array and a string."""
WIDTH = {
    **{"UInt8": 1, "UInt16": 2, "UInt32": 4, "UInt64": 8, "USize": 8, "Float32": 4, "Float": 8},
    **{"Bool": 1, "Color": 1},
}
ROW = re.compile(
    r"(?P<name>\S+)  +(?P<type>.*?)  +"
    r"(?:at (?P<offset>\d+)(?: of spill object (?P<spill>\d+))?: )?(?P<text>\S.*)"
)


@dataclass
class Line:
    text: str
    below: list[Line] = field(default_factory=list)


def tree(lines: list[str]) -> list[Line]:
    out: list[Line] = []
    path: list[Line] = []
    for line in lines:
        node = Line(line.strip())
        depth = (len(line) - len(line.lstrip(" "))) // 2
        (path[depth - 1].below if depth else out).append(node)
        path[depth:] = [node]
    return out


PRINTED = {
    line.text.split(": ", 1)[0]: Line(line.text.split(": ", 1)[1], line.below)
    for line in tree((LEAN / "Layouts.txt").read_text().splitlines())
}
READ = [json.loads(line) for line in (LEAN / "Layouts.jsonl").read_text().splitlines()]


def is_object(value: Any) -> bool:
    return isinstance(value, dict)


def stored_as(type: str) -> str:
    return type.split(" = ")[-1]


def heap(value: Any) -> tuple[int, int]:
    """The heap objects of a value and their bytes, without what grows with a capacity."""
    if not is_object(value):
        return 0, 0
    inner = [heap(v) for v in value.get("pointers", [])]
    own = FIXED.get(value["tag"], value["bytes"])
    return 1 + sum(n for n, _ in inner), own + sum(b for _, b in inner)


def agree(text: str, below: list[Line], value: Any, fields: dict[str, int]) -> None:
    """Assert that a value is stored as `text` and the lines below it say. `fields` are the values
    its fields have in the source, the bits of a scalar as a number."""
    if text == "boxed scalar":
        assert not is_object(value)
    elif m := re.fullmatch(r"boxed scalar (\d+)", text):
        assert value == int(m[1])
    elif text.startswith("boxed scalar below 2^63, else"):
        assert is_object(value) or value < 2**63
    elif text.startswith("boxed scalar if it fits 32 bits, else"):
        assert is_object(value) or value < 2**32
    elif m := re.search(r"pointer to a box of (\d+) bytes$", text):
        assert (value["tag"], value["bytes"], value["pointers"]) == (0, int(m[1]), [])
    elif m := re.match(r"(?:pointer to )?(\d+) bytes(.*), tag (\d+)", text):
        assert (value["bytes"], value["tag"]) == (int(m[1]), int(m[3]))
        total(text, value)
        chunks = [value]
        for size in re.findall(r"a spill object of (\d+)", m[2]):
            chunks.append(chunks[-1]["pointers"][-1])
            assert (chunks[-1]["tag"], chunks[-1]["bytes"]) == (0, int(size))
        for line in below:
            member(line, chunks, fields)
    elif m := re.match(r"pointer to (\d+) bytes \+ (\d+) per", text):
        assert value["bytes"] == int(m[1]) + int(m[2]) * value["capacity"]
        items(below, value)
    elif m := re.match(r"pointer to (\d+) bytes, a (thunk|task)", text):
        assert value["bytes"] == int(m[1])
        assert value["tag"] == {"thunk": 251, "task": 252}[m[2]]
        items(below, value)
    elif not text.endswith("as above"):
        assert text in ("pointer", "pointer or boxed scalar"), text
        assert is_object(value) or text != "pointer"
        tag = f", tag {value['tag']}" if is_object(value) else f"boxed scalar {value}"
        (line,) = [c for c in below if re.search(rf"{tag}(;|,|$)", c.text)]
        agree(re.sub(r"^\S+  +", "", line.text), line.below, value, fields)


def total(text: str, value: Any) -> None:
    if m := re.search(r"points to, (at least )?(\d+) objects?, (\d+) bytes", text):
        least = (int(m[2]), int(m[3]))
        objects, size = heap(value)
        assert (objects, size) == least or (m[1] and objects >= least[0] and size >= least[1])


def items(below: list[Line], value: Any) -> None:
    for line in below:
        m = ROW.fullmatch(line.text)
        assert m, line.text
        for item in value["pointers"]:
            agree(m["text"], line.below, item, {})


def member(line: Line, chunks: list[Any], fields: dict[str, int]) -> None:
    """Assert that a field is where its line puts it."""
    m = ROW.fullmatch(line.text)
    assert m, line.text
    if m["text"] == "erased":
        return
    offset, holder = int(m["offset"]), chunks[int(m["spill"] or 0)]
    first_scalar = 8 + 8 * len(holder["pointers"])
    if size := re.fullmatch(r"(\d+) bytes?", m["text"]):
        start, width = offset - first_scalar, int(size[1])
        assert start >= 0
        assert width == WIDTH[stored_as(m["type"])]
        if fields:
            stored = bytes(holder["scalars"][start : start + width])
            assert int.from_bytes(stored, "little") == fields[m["name"]], line.text
    else:
        assert offset < first_scalar
        value = holder["pointers"][(offset - 8) // 8]
        assert value == fields.get(m["name"], value), line.text
        agree(m["text"], line.below, value, {})


@pytest.mark.parametrize("read", READ, ids=[f"{i}-{r['type']}" for i, r in enumerate(READ)])
def test_the_running_program_stores_what_layout_prints(read: dict[str, Any]):
    ((type, line),) = [(t, x) for t, x in PRINTED.items() if t.split(" = ")[0] == read["type"]]
    unboxed, _, text = line.text.rpartition("; where a pointer is needed, ")
    if unboxed:
        width = WIDTH[stored_as(type)]
        assert unboxed == f"{width} byte{'s' * (width > 1)}, not on the heap"
    agree(text, line.below, read["value"], read["fields"])


def test_every_type_and_constructor_is_printed_and_read():
    printed = {
        (type.split(" = ")[0], m[0])
        for type, line in PRINTED.items()
        for row in line.below
        if (m := re.search(r"boxed scalar \d+$|tag \d+", row.text))
    }
    read = {
        (r["type"], f"tag {v['tag']}" if is_object(v) else f"boxed scalar {v}")
        for r in READ
        for v in [r["value"]]
    }
    assert {type.split(" = ")[0] for type in PRINTED} == {type for type, _ in read}
    assert printed
    assert printed <= read
