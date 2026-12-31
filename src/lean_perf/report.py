"""Where the time of a compiled Lean program goes: by Cost, then by function, like `perf report`."""

from __future__ import annotations

import shlex
from collections import Counter

from lean_perf.costs import COSTS
from lean_perf.record import Profile, error

WIDEST = 70
# A function below this share is left out.
LEAST = 0.01
# Testing two tags, the operation, and testing for overflow: the least a small Nat takes.
NAT_INSTRUCTIONS = 4
SELF = "(own work)"


COLUMNS = {
    "samples": "Self",
    "instructions": "Instructions",
    "branch_misses": "Branch misses",
    "cache_misses": "Cache misses",
}


def head(p: Profile) -> str:
    text = f"{shlex.join(p.command)}: {p.seconds:.3g} s of CPU, {p.instructions:,} instructions, on {p.machine}"
    return "\n".join([text, *(f"WARNING  {w}" for w in p.warnings)])


def _table(p: Profile, rows: dict[str, Counter[str]], title: str) -> str:
    totals = {c: max(sum(getattr(r, c) for r in p.rows), 1) for c in COLUMNS}
    # A star marks what was simulated, on every table.
    names = [t + "*" * ("simulated" in p.sources.get(c, "")) for c, t in COLUMNS.items()]
    lines = ["".join(f"{name:>15}" for name in names) + f"  {title}"]
    for name, n in rows.items():
        short = name if len(name) <= WIDEST else f"{name[: WIDEST - 1]}…"
        lines.append("".join(f"{n[c] / t:>15.1%}" for c, t in totals.items()) + f"  {short}")
    return "\n".join(lines)


def _sources(p: Profile) -> str:
    titles = COLUMNS | {"nat": "Nat operations", "topdown": "Top-down"}
    lines = [f"  {titles[c]}: {source}" for c, source in p.sources.items()]
    lines += [f"  Missing {name}: {why}" for name, why in p.missing.items()]
    return "\n".join(["Where the numbers come from", *lines])


def report(p: Profile, cost: str = "", top: int = 15) -> str:
    if cost and cost not in COSTS:
        raise error(f"no cost {cost}; there are {', '.join(COSTS)}")
    by_cost: dict[str, Counter[str]] = {c: Counter() for c in [*COSTS, SELF]}
    by_function: dict[str, Counter[str]] = {}
    for r in p.rows:
        spent = Counter({c: getattr(r, c) for c in COLUMNS})
        by_cost[r.cost or SELF].update(spent)
        if not cost or r.cost == cost:
            name = f"{r.function}  [{r.cost}]" if r.cost else r.function
            by_function.setdefault(name, Counter()).update(spent)
    whole = {
        "samples": max(sum(r.samples for r in p.rows), 1),
        "instructions": max(p.instructions, 1),
    }
    size = {f: max(n[c] / total for c, total in whole.items()) for f, n in by_function.items()}
    first = [f for f in sorted(size, key=lambda f: -size[f]) if size[f] >= LEAST]
    parts = [head(p)]
    if not cost:
        parts.append(_table(p, by_cost, "Cost"))
    parts.append(_table(p, {f: by_function[f] for f in first[:top]}, "Function"))
    if (operations := sum(n.operations for n in p.nat)) and cost in ("", "nat"):
        share = min(NAT_INSTRUCTIONS * operations / max(p.instructions, 1), 1)
        found = by_cost["nat"]["instructions"] / max(p.instructions, 1)
        lines = [f"{operations:,} Nat operations"]
        if share > found:
            lines[0] += f", about {share:.0%} of the instructions at {NAT_INSTRUCTIONS} each"
        if cost:
            lines += [f"{n.operations:>16,}  {n.function}" for n in p.nat[:top]]
        parts.append("\n".join(lines))
    if p.topdown:
        parts.append(
            "\n".join(f"{share:>15.1f}%  {name.lstrip('% ')}" for name, share in p.topdown.items())
        )
    parts.append(_sources(p))
    parts.append(
        "The C compiler mixes Nat arithmetic with the code around it, so the row `nat` is the least it "
        "can be.\nNext: `lean-perf costs <Module> <function>` shows where the code has each cost, `leanprof explain` "
        "why a value is copied, and `lean-perf compare` whether a change helped."
    )
    return "\n\n".join(parts)
