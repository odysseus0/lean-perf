"""What one run of a program did, instruction by instruction, and in which code.

Callgrind gives exact counts and calls; `perf` samples where the time goes. Both
name machine addresses. The debug information then says which function of
`lean.h` or of the program each address was inlined from, which is what a
profile by function can't show: a check on a `Nat` is never a call.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

NAMED = re.compile(r"^(c?(?:ob|fn|fi|fl|fe))=\((\d+)\)(?: (.*))?$")
SEGMENT = re.compile(r"LOAD\s+(0x\S+)\s+(0x\S+)\s+0x\S+\s+(0x\S+)")
SAMPLE = re.compile(r"^\s*(?:[0-9a-f]+)\s+(.*?)\s+\((.*?)(?:\+0x([0-9a-f]+))?\)$")
KERNEL = "[kernel]"
# How a line of counts starts: with an address, a step from the last one, or the same one.
POSITION = "0+-*"


Address = tuple[str, int]


@dataclass
class Counts:
    """Exact counts of one run. An Address is an object file and a place in it."""

    program: str
    # Instructions executed at each address, and the function it is in.
    at: Counter[Address] = field(default_factory=Counter)
    function: dict[Address, str] = field(default_factory=dict)
    # Simulated, and empty unless it was asked for.
    branch_misses: Counter[Address] = field(default_factory=Counter)
    cache_misses: Counter[Address] = field(default_factory=Counter)
    # By caller and callee: calls, and the instructions inside them.
    calls: Counter[tuple[str, str]] = field(default_factory=Counter)
    inside: Counter[tuple[str, str]] = field(default_factory=Counter)
    # Where in the program each function is called from.
    sites: dict[str, Counter[int]] = field(default_factory=lambda: defaultdict(Counter))

    @property
    def total(self) -> int:
        return self.at.total()


def plain(name: str) -> str:
    """Callgrind marks a function on a cycle with a quote and a number."""
    return re.sub(r"'\d+$", "", name)


def parse(text: str, program: str) -> Counts:
    """Read an output file written with --dump-instr=yes."""
    names: dict[tuple[str, str], str] = {}
    now = {"ob": "", "fn": "", "cob": "", "cfn": ""}
    out = Counts(program)
    address, calling = 0, 0
    caller = callee = ""
    misses: list[tuple[int, Counter[Address]]] = []
    for line in text.splitlines():
        if line[:1] in POSITION and line:
            where, _, *numbers = line.split()
            if where[0] == "0":
                address = int(where, 16)
            elif where != "*":
                address += int(where)
            instructions = int(numbers[0]) if numbers else 0
            if calling:
                out.calls[caller, callee] += calling
                out.inside[caller, callee] += instructions
                if now["ob"] == program:
                    out.sites[callee][address] += calling
                calling = 0
                continue
            out.at[now["ob"], address] += instructions
            out.function[now["ob"], address] = caller
            for i, found in misses:
                if i < len(numbers) and numbers[i] != "0":
                    found[now["ob"], address] += int(numbers[i])
        elif m := NAMED.match(line):
            kind, number, name = m.groups()
            table = kind[-2:] if kind[-2:] in ("ob", "fn") else "file"
            if name is not None:
                names[table, number] = name
            if kind in now:
                now[kind] = names[table, number]
                caller, callee = plain(now["fn"]), plain(now["cfn"])
        elif line.startswith("events:"):
            order = line.split()[1:]
            simulated = {"Bcm": out.branch_misses, "DLmr": out.cache_misses}
            misses = [(order.index(e), found) for e, found in simulated.items() if e in order]
        elif line.startswith("calls="):
            calling = int(line[6:].split(" ")[0])
    return out


def _segments(path: str) -> list[tuple[int, int, int]]:
    text = subprocess.run(["readelf", "-lW", path], capture_output=True, text=True).stdout
    return [(int(a, 16), int(b, 16), int(c, 16)) for a, b, c in SEGMENT.findall(text)]


def samples(perf_script: str) -> Counter[tuple[str, int]]:
    """Read `perf script -F ip,sym,dso,dsoff`; a kernel sample keeps no address."""
    out: Counter[tuple[str, int]] = Counter()
    segments: dict[str, list[tuple[int, int, int]]] = {}
    for line in perf_script.splitlines():
        if not (m := SAMPLE.match(line)):
            continue
        path, offset = m[2], int(m[3], 16) if m[3] else 0
        if path.startswith("["):
            out[KERNEL, 0] += 1
            continue
        if path not in segments:
            segments[path] = _segments(path)
        for start, address, size in segments[path]:
            if start <= offset < start + size:
                offset += address - start
                break
        out[path, offset] += 1
    return out


@dataclass(frozen=True)
class Place:
    """Where an address comes from: the functions it was inlined through, innermost first,
    and the line of the generated C."""

    chain: tuple[str, ...]
    line: tuple[str, int]


def places(path: str, addresses: list[int]) -> dict[int, Place]:
    if not addresses or not Path(path).exists() or not shutil.which("llvm-symbolizer"):
        return {}
    asked = "\n".join(hex(a) for a in addresses)
    text = subprocess.run(
        ["llvm-symbolizer", "--output-style=GNU", "-a", "-f", "-i", "-e", path],
        input=asked,
        capture_output=True,
        text=True,
    ).stdout
    out: dict[int, Place] = {}
    for block in re.split(r"^(?=0x[0-9a-f]+$)", text, flags=re.MULTILINE):
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        source, _, number = lines[-1].partition(" ")[0].rpartition(":")
        chain = tuple(n for n in lines[1::2] if n != "??")
        out[int(lines[0], 16)] = Place(chain, (source, int(number) if number.isdigit() else 0))
    return out
