"""Do hot functions get arguments they have just had? Value profiling, for Lean objects.

Two arguments are the same when the objects have the same content, which only a tool that
knows how Lean lays them out can tell.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import TypeAdapter

from lean_perf.record import HERE, Profile, error, program, shown, symbols
from lean_perf.report import head

SEEN = TypeAdapter(dict[str, dict[str, int]])
OFTEN = 1000


def look(p: Profile, root: Path) -> dict[str, dict[str, int]]:
    """For each hot function: calls read, how many differed, and if some were cut short."""
    start = symbols(program(p.command, root), root).get("main")
    if start is None or not shutil.which("gdb"):
        raise error("this needs gdb, and a program with symbols")
    hot = {c.symbol: c.sites for c in p.calls if c.calls >= OFTEN}
    if not hot:
        return {}
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "seen.json"
        ask = json.dumps({"main": start, "out": str(out), "functions": hot})
        try:
            ran = subprocess.run(
                ["gdb", "-q", "-batch", "-nx", "-x", str(HERE / "arguments.py"), "--args", *p.command],
                cwd=root, env=os.environ | {"LEAN_PERF_ASK": ask}, capture_output=True, text=True, timeout=120,
            )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise error("gdb took more than 120 s; use a smaller input") from None
        if not out.exists():
            raise error(
                f"gdb could not read the arguments; is there debug information?\n{ran.stderr[-1000:]}"
            )
        return SEEN.validate_json(out.read_text())


def show(p: Profile, seen: dict[str, dict[str, int]]) -> str:
    lines = [f"{'Repeated':>9}{'Inclusive':>11}{'Calls read':>12}  Function"]
    for c in p.calls:
        s = seen.get(c.symbol)
        if s and s["calls"]:
            repeated = 1 - s["different"] / s["calls"]
            note = "  (large arguments compared by address and first 4 KB)" if s["partly"] else ""
            share = c.inclusive / max(p.instructions, 1)
            lines.append(
                f"{repeated:>9.0%}{share:>11.0%}{s['calls']:>12,}  {shown(c.symbol)}{note}"
            )
    if len(lines) == 1:
        lines = [f"No function that holds 1% of the instructions is called {OFTEN:,} times."]
    return "\n\n".join([head(p), "\n".join(lines),
        "It reads up to 2,000 calls in a row, so repeats farther apart don't show, nor do functions that the C compiler "
        "merged into their caller: a build with -g -fno-inline shows those. A repeat is wasted work only if the "
        "function has no effects."])  # fmt: skip
