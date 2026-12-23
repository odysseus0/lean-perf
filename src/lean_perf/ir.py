"""Lean's compiler IR for one module: get it from Lake, and parse it.

The IR (`trace.compiler.ir.result`) is the last stage that keeps Lean's own
names while boxing, allocation and reference counts are already explicit. The
C that follows is a line-by-line rendering of it.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

TRACE = ["-Dtrace.compiler.ir.result=true", "-Dformat.width=1000000"]
DEF = re.compile(r"^\s*def (?P<name>.+?)(?P<params>(?: \(x_\d+ : [^()]*\))*) : (?P<type>.+) :=$")
PARAM = re.compile(r"\((x_\d+) : ([^()]*)\)")
BLOCK = re.compile(r"^(block_\d+)(.*) :=$")
CASE = re.compile(r"^case (x_\d+) : .* of$")
LET = re.compile(r"^let (x_\d+) : (.+?) := (.*);$")
VAR = re.compile(r"\bx_\d+\b")
LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')


@dataclass(frozen=True)
class Stmt:
    """One IR instruction. `op` is let, inc, dec, set, ret, jmp, case or block."""

    op: str
    text: str
    var: str = ""
    type: str = ""
    rhs: str = ""
    params: tuple[tuple[str, str], ...] = ()
    branches: tuple[tuple[str, tuple[Stmt, ...]], ...] = ()

    @property
    def head(self) -> str:
        """The function or operation a `let` applies."""
        return self.rhs.split(" ", 1)[0]

    @property
    def args(self) -> list[str]:
        """The variables the instruction names, in order, without the one it defines."""
        return VAR.findall(LITERAL.sub("", self.rhs if self.op == "let" else self.text))


@dataclass(frozen=True)
class Function:
    name: str
    params: tuple[tuple[str, str], ...]
    body: tuple[Stmt, ...]
    text: str = field(repr=False)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _body(lines: list[str], start: int, end: int) -> tuple[Stmt, ...]:
    """The statements in lines[start:end], which share the first line's indentation."""
    out: list[Stmt] = []
    i = start
    while i < end:
        depth, text = _indent(lines[i]), lines[i].strip()
        stop = next((j for j in range(i + 1, end) if _indent(lines[j]) <= depth), end)
        if m := BLOCK.match(text):
            params = tuple(PARAM.findall(m.group(2)))
            branches = (("", _body(lines, i + 1, stop)),)
            out.append(Stmt("block", text, var=m.group(1), params=params, branches=branches))
        elif m := CASE.match(text):
            arms = []
            while (
                stop < end and lines[stop].rstrip().endswith("→") and _indent(lines[stop]) == depth
            ):
                after = next((j for j in range(stop + 1, end) if _indent(lines[j]) <= depth), end)
                name = lines[stop].strip().removesuffix("→").strip()
                arms.append((name, _body(lines, stop + 1, after)))
                stop = after
            out.append(Stmt("case", text, var=m.group(1), branches=tuple(arms)))
        elif m := LET.match(text):
            out.append(Stmt("let", text, var=m.group(1), type=m.group(2), rhs=m.group(3)))
        else:
            word = text.split(" ", 1)[0].split("[", 1)[0]
            op = "set" if word in {"set", "uset", "sset"} else word
            out.append(Stmt(op, text))
        i = stop
    return tuple(out)


def parse(text: str) -> list[Function]:
    """Every function in the output of `trace.compiler.ir.result`."""
    lines = text.splitlines()
    out: list[Function] = []
    for i, line in enumerate(lines):
        if not (m := DEF.match(line)):
            continue
        end = next(
            (j for j in range(i + 1, len(lines)) if _indent(lines[j]) <= _indent(line)), len(lines)
        )
        out.append(
            Function(
                m["name"],
                tuple(PARAM.findall(m["params"])),
                _body(lines, i + 1, end),
                "\n".join(lines[i:end]),
            )
        )
    return out


def readable(name: str) -> str:
    """`Array.foldlMUnsafe.fold in violates` for the copy of a library loop made for `violates`."""
    first, *hosts = name.split("._at_.")
    short = [re.sub(r"^_private\..*?\.0\.", "", n) for n in (first, *hosts[-1:])]
    host = re.sub(r"(\.spec_\d+)+(\._redArg)?$", "", short[-1])
    return f"{short[0]} in {host}" if hosts else short[0]


def find(functions: list[Function], name: str) -> Function:
    """The function called `name`, in full, as `readable` shows it, or without its namespace."""
    for matches in (
        lambda n: name in (n, readable(n)),
        lambda n: readable(n).endswith(f".{name}"),
    ):
        found = [f for f in functions if matches(f.name)]
        if len(found) == 1:
            return found[0]
        if found:
            raise SystemExit(f"error: {name} could be {', '.join(f.name for f in found)}")
    raise SystemExit(f"error: no function {name} in the compiled module (it may be inlined away)")


def _lake(root: Path, *args: str) -> str:
    try:
        p = subprocess.run(["lake", *args], cwd=root, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise SystemExit("error: `lake` is not on PATH; install Lean with elan") from None
    if p.returncode != 0:
        output = (p.stderr + p.stdout).strip()
        raise SystemExit(f"error: `lake {' '.join(args)}` failed in {root}\n{output[-3000:]}")
    return p.stdout


def emit(root: Path, module: str, stage: str = "ir") -> str:
    """The IR (`ir`) or generated C (`c`) of a module, under its own Lake configuration.

    `module` is a module name, or for the IR also the path of a Lean file.
    """
    if stage == "c":
        path = _lake(root, "query", f"+{module}:c").strip().splitlines()[-1]
        return (root / path).read_text()
    if module.endswith(".lean"):
        return _lake(root, "lean", module, "--", *TRACE)
    source = _lake(root, "query", f"+{module}:lean").strip().splitlines()[-1]
    return _lake(root, "lean", source, "--", *TRACE)
