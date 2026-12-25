"""Regenerate the compiler output behind each Witness, and check it with FileCheck.

A Witness is an excerpt of what a pinned toolchain emits for a source file
(Lean's IR, C, assembly), written to results/witnesses/<id>.txt with
a header naming the toolchain, the sources' SHA-256 and the command. `check`
runs the Witness's FileCheck directives (LLVM's language: CHECK,
CHECK-NEXT, CHECK-NOT, CHECK-LABEL) against the excerpt, not the header,
with the `filecheck` Python port, so a toolchain change that breaks a
mechanism fails like a number out of its band, and committed Witnesses check
without Lean or LLVM.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from lean_perf import ir
from lean_perf.build import digest, first_line, sh
from lean_perf.models import Witness


def excerpt(text: str, select: list[str], end: str) -> str:
    """For each `select` regex, the lines from its first match through the next line matching `end`."""
    if not select:
        return text.rstrip("\n")
    lines = text.splitlines()
    out: list[str] = []
    for pattern in select:
        start = next((i for i, line in enumerate(lines) if re.search(pattern, line)), None)
        if start is None:
            raise SystemExit(f"no line matches {pattern!r}")
        stop = next(
            (i for i in range(start + 1, len(lines)) if re.search(end, lines[i])), len(lines) - 1
        )
        out += lines[start : stop + 1]
    return "\n".join(out)


def _output(root: Path, w: Witness) -> str:
    if not w.module:
        return excerpt(sh(w.command, root), w.select, w.end)
    text = ir.emit(root, w.module, w.stage)
    if w.stage == "ir" and not w.select:
        functions = ir.parse(text)
        if w.functions:
            functions = [ir.find(functions, name) for name in w.functions]
        return "\n\n".join(f.text for f in functions)
    return excerpt(text, w.select, w.end)


def generate(root: Path, wid: str, w: Witness) -> str:
    body = _output(root, w)
    if not body.strip():
        raise SystemExit(f"witness {wid}: the compiler printed nothing")
    nlines = len(body.splitlines())
    if w.select and nlines > 500:
        print(
            f"WARN    witness {wid}: selected excerpt is {nlines} lines "
            "(check if select matched a forward declaration)",
            file=sys.stderr,
        )
    tool = "lean" if w.module else w.command[0]
    header = [
        f"witness: {wid}",
        f"claim: {w.claim}",
        f"toolchain: {first_line(w.version or [tool, '--version'], root)}",
        *(f"source: {s} sha256 {digest(root / s)}" for s in w.sources),
        f"output of: {' '.join(w.command) or f'{w.stage} of module {w.module}'}",
        f"selected: {', '.join(w.functions or w.select) or 'everything'}",
        "",
    ]
    return "\n".join(header) + body + "\n"


def recorded(text: str) -> str:
    """The compiler output in a Witness file: what follows its header."""
    _, _, rest = text.partition("\nselected: ")
    return rest.partition("\n")[2].rstrip("\n") + "\n"


@dataclass(frozen=True)
class Verdict:
    status: str
    detail: str


def check(witness: Path, w: Witness) -> Verdict:
    if not witness.exists():
        return Verdict("MISSING", f"no {witness.name}; run `lean-perf witnesses`")
    with tempfile.TemporaryDirectory() as tmp:
        directives = Path(tmp) / "directives.check"
        directives.write_text(w.check)
        p = subprocess.run(
            [sys.executable, "-m", "filecheck", str(directives)],
            input=recorded(witness.read_text()),
            capture_output=True,
            text=True,
            check=False,
            env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
        )
    if p.returncode == 0:
        return Verdict("PASS", w.claim)
    first = (p.stderr or p.stdout).strip().splitlines()
    return Verdict("FAIL", f"{w.claim}: {first[0] if first else 'FileCheck failed'}")
