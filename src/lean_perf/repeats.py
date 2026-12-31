"""Do the functions that hold the work get arguments they have just had?"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

from lean_perf.read import head
from lean_perf.record import HERE, Recording, error, program, shown, symbols

SEEN = TypeAdapter(dict[str, dict[str, int]])


def look(root: Path, r: Recording, often: int = 1000) -> dict[str, dict[str, int]]:
    """For each hot function, by symbol: calls read, how many differed, and if some were cut short."""
    start = symbols(program(r.command, root), root).get("main")
    if start is None or not shutil.which("gdb"):
        raise error("this needs gdb, and a program with symbols")
    hot = {f.symbol: f.sites for f in r.functions if f.calls >= often}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "seen.json"
        ask = json.dumps({"main": start, "out": str(out), "functions": hot})
        try:
            p = subprocess.run(
                ["gdb", "-q", "-batch", "-nx", "-x", str(HERE / "arguments.py"), "--args", *shlex.split(r.command)],
                cwd=root, env=os.environ | {"LEAN_PERF_ASK": ask}, capture_output=True, text=True, timeout=120,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise error("gdb took more than 120 s; use a smaller input") from None
        if not out.exists():
            raise error(
                f"gdb could not read the arguments; is there debug information?\n{p.stderr[-1000:]}"
            )
        return SEEN.validate_json(out.read_text())


def show(r: Recording, seen: dict[str, dict[str, int]]) -> str:
    whole = max(r.total("instructions"), 1)
    lines = [f"{'seen before':>12}{'calls read':>12}{'holds':>8}"]
    for f in r.functions:
        s = seen.get(f.symbol)
        if s and s["calls"]:
            again = 1 - s["different"] / s["calls"]
            note = "  (large arguments compared by address and first 4 KB)" if s["partly"] else ""
            lines.append(
                f"{again:>12.0%}{s['calls']:>12,}{f.instructions / whole:>8.0%}  {shown(f.symbol)}{note}"
            )
    if len(lines) == 1:
        lines = [
            "No function of the program that holds 1% of the instructions is called 1,000 times."
        ]
    return "\n\n".join([head(r), "\n".join(lines),
        "`holds` is the share of the instructions, with what the function calls. It read up to 2,000 calls in a row, so a "
        "repeat farther apart is not seen, nor is a function that the C compiler merged into its caller: a build with "
        "-g -fno-inline shows those. A repeat is wasted only if the function always gives the same result."])  # fmt: skip
