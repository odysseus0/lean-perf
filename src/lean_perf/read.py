"""Questions to a Recording. Each answers one, in numbers, and says what it can't see.

None of them says that a program is good or bad: that depends on what it is for.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict

from lean_perf.record import NAT_INSTRUCTIONS, Event, Recording, Row, error

COLUMNS = {
    "samples": "time",
    "instructions": "instr.",
    "misses": "misses",
    "guesses": "wrong guesses",
}
COSTS = {
    "copies": "copies",
    "data": "allocations",
    "abstractions": "closure calls",
    "nat": "Nat operations",
    "threads": "atomic counts",
    "moves": "",
    "kernel": "",
    "": "",
}
OWN = "own work"
WIDEST = 60


def _number(x: float) -> str:
    return f"{x:,.0f}" if x >= 1000 else f"{x:.3g}"


def _each(r: Recording, n: float, what: str) -> str:
    return f"{_number(n / r.units)} {what} per unit" if r.units else f"{_number(n)} {what}"


def head(r: Recording) -> str:
    text = f"{r.command}: {r.seconds:.3g} s of CPU, {r.memory / 1e6:.0f} MB at the peak"
    if r.units:
        text += f", {r.units:,} {r.unit}, {1e9 * r.seconds / r.units:.3g} ns per unit"
    return "\n".join([text, *(f"WARNING  {w}" for w in r.warnings)])


def _name(place: str, cost: str) -> str:
    place = place if len(place) <= WIDEST else f"{place[: WIDEST - 1]}…"
    return f"{place} [{cost}]" if cost else place


def _table(r: Recording, rows: dict[str, Counter[str]], notes: dict[str, str]) -> str:
    totals = {c: max(r.total(c), 1) for c in COLUMNS}
    width = max((len(name) for name in rows), default=0)
    lines = [" " * width + "".join(f"  {title:>13}" for title in COLUMNS.values())]
    for name, amounts in rows.items():
        cells = "".join(f"  {amounts[c] / totals[c]:>13.1%}" for c in COLUMNS)
        lines.append(f"{name:{width}}{cells}  {notes.get(name, '')}".rstrip())
    return "\n".join(lines)


def less(large: Recording, small: Recording) -> Recording:
    """The larger run without what the smaller one took, which leaves out start-up."""
    if large.seconds <= small.seconds or (large.units and large.units <= small.units):
        raise error("the second command must do less than the first")

    def amounts(r: Recording, row: Row) -> Counter[str]:
        share = row.samples / max(r.total("samples"), 1)
        # Each was sampled for as long as it took to see enough, so make them nanoseconds.
        out = Counter({c: getattr(row, c) for c in COLUMNS})
        out["samples"] = round(1e9 * r.seconds * share)
        return out

    rows: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    events: Counter[tuple[str, str]] = Counter()
    for r, sign in ((large, 1), (small, -1)):
        for row in r.rows:
            for column, n in amounts(r, row).items():
                rows[row.place, row.cost][column] += sign * n
        for e in r.events:
            events[e.cost, e.place] += sign * e.times
    warnings = list(large.warnings)
    if large.seconds < 1.1 * small.seconds:
        warnings.append("the two took nearly the same time, so their difference is mostly noise")
    counted = None
    if large.counted_guesses is not None and small.counted_guesses is not None:
        counted = max(large.counted_guesses - small.counted_guesses, 0)
    return large.model_copy(update={
        "command": f"{large.command}, without what {small.command} took",
        "units": large.units - small.units,
        "cpu": [large.seconds - small.seconds],
        "rows": [Row(place=f, cost=c, **{k: max(n, 0) for k, n in v.items()}) for (f, c), v in rows.items()],
        "events": [Event(place=f, cost=c, times=n) for (c, f), n in events.most_common() if n > 0],
        "counted_guesses": counted,
        "warnings": warnings,
    })  # fmt: skip


def spend(r: Recording, cost: str = "", top: int = 12) -> str:
    """Where the time and the instructions go: by Cost, then by function."""
    if cost and cost not in COSTS:
        raise error(f"no cost {cost}; there are {', '.join(c for c in COSTS if c)}")
    by_cost: dict[str, Counter[str]] = {c or OWN: Counter() for c in COSTS}
    by_place: dict[str, Counter[str]] = defaultdict(Counter)
    for row in r.rows:
        amounts = {c: getattr(row, c) for c in COLUMNS}
        by_cost[row.cost or OWN].update(amounts)
        if not cost or row.cost == cost:
            name = _name(row.place, row.cost)
            by_place[name].update(amounts)
    often: Counter[str] = Counter()
    for event in r.events:
        often[event.cost] += event.times
    notes = {c: f"{_each(r, n, COSTS[c])}" for c, n in often.items() if n}
    if operations := often["nat"]:
        share = NAT_INSTRUCTIONS * operations / max(r.total("instructions"), 1)
        notes["nat"] += (
            f", about {min(share, 1):.0%} of the instructions at {NAT_INSTRUCTIONS} each"
        )
    totals = {c: max(r.total(c), 1) for c in ("samples", "instructions")}
    first = sorted(
        by_place, key=lambda f: max(by_place[f][c] / n for c, n in totals.items()), reverse=True
    )
    parts = [head(r)]
    if not cost:
        parts.append(_table(r, by_cost, notes))
    parts.append(_table(r, {f: by_place[f] for f in first[:top]}, {}))
    if cost:
        where = [
            f"{_number(e.times / (r.units or 1)):>12}  {e.place}"
            for e in r.events
            if e.cost == cost and e.place
        ]
        if where:
            parts.append(
                "\n".join(
                    [
                        f"{COSTS[cost]}{' per unit' if r.units else ''}, by who asks for them",
                        *where[:top],
                    ]
                )
            )
    parts.append(
        "Misses and wrong guesses are simulated. The C compiler mixes Nat arithmetic with the code around "
        "it, so its row is a lower bound and the count is exact. `leanprof` gives the line and the reason of a copy or an allocation."
    )
    return "\n\n".join(parts)


def waits(r: Recording) -> str:
    """The time taken, against the least that what it executed can take on this machine."""
    if not r.machine:
        raise error("this needs a C compiler, to measure the machine")
    m, units = r.machine, r.units or 1
    counted = r.counted_guesses is not None
    guesses = r.counted_guesses if r.counted_guesses is not None else r.total("guesses")
    parts = {
        "instructions": (r.total("instructions"), m.instruction),
        "reads from memory": (r.total("misses"), m.overlapped),
        f"wrong guesses, {'counted' if counted else 'simulated'}": (guesses, m.mispredict),
    }
    ns = 1e9 * r.seconds / units
    least = sum(n * each for n, each in parts.values()) / units
    chained = r.total("misses") * (m.dependent - m.overlapped) / units
    per = " per unit" if r.units else ""
    lines = [f"{ns:12.4g} ns{per}, measured", f"{least:12.4g} ns at least, for what it executes:"]
    lines += [
        f"{n * each / units:12.4g} ns  {n / units:.3g} {what}, {each:.3g} ns each"
        for what, (n, each) in parts.items()
    ]
    lines.append(f"{chained:12.4g} ns more, if every read had to wait for the one before")
    return "\n\n".join([head(r), "\n".join(lines),
        "Time above the least is spent waiting for an earlier result, or in slow instructions such as division. "
        "The least assumes that nothing waits, which no real program reaches, and it says nothing about work that could be left out."
        + ("" if counted else " A real processor guesses better than the simulated one.")])  # fmt: skip


def split(small: int, large: int, x: float, y: float) -> tuple[float, float]:
    """What is paid once and what each unit takes, if `x` and `y` lie on a line."""
    each = (y - x) / (large - small)
    return max(y - each * large, 0), each


def power(a: Recording, b: Recording) -> float:
    """1 when the instructions grow as the units do."""
    more = b.total("instructions") / max(a.total("instructions"), 1)
    return math.log(more) / math.log(b.units / a.units)


def growth(a: Recording, b: Recording) -> str:
    """What one more unit takes, and what is paid once, from two sizes of the input."""
    if not (a.units and b.units) or a.unit != b.unit:
        raise error("both need a count of the same --unit")
    a, b = sorted((a, b), key=lambda r: r.units)
    if a.units == b.units:
        raise error(f"both did {a.units:,} {a.unit}: use inputs of two sizes")
    times = b.units / a.units
    lines = [
        f"{'':14}{'fixed':>14}{'share':>8}{'per unit':>16}  for {times:.3g} times the {b.unit}"
    ]

    def line(what: str, x: float, y: float, unit: str = "") -> None:
        fixed, each = split(a.units, b.units, x, y)
        grows = f"{y / x:.3g} times" if x else "-"
        lines.append(
            f"{what:14}{_number(fixed) + unit:>14}{fixed / max(y, 1e-12):>8.0%}{_number(each) + unit:>16}  {grows}"
        )

    line("time", 1e9 * a.seconds, 1e9 * b.seconds, " ns")
    line("instructions", a.total("instructions"), b.total("instructions"))
    line("misses", a.total("misses"), b.total("misses"))
    line("peak memory", a.memory, b.memory, " B")
    for cost, what in COSTS.items():
        x, y = (sum(e.times for e in r.events if e.cost == cost) for r in (a, b))
        if y:
            line(what, x, y)
    y = b.total("instructions")
    lines.append(f"\nInstructions grow as {b.unit} to the power {power(a, b):.2f}.")
    spent: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
    for size, r in enumerate((a, b)):
        for row in r.rows:
            spent[row.place, row.cost][size] += row.instructions
    over = Counter({k: round(n[1] - times * n[0]) for k, n in spent.items() if n[0]})
    faster = [(k, n) for k, n in over.most_common(5) if n > 0.01 * y]
    if faster:
        lines.append(f"These grew faster than the {b.unit}, by this share of all instructions:")
        lines += [f"{n / y:12.0%}  {_name(place, cost)}" for (place, cost), n in faster]
    return "\n\n".join([f"{head(a)}\n{head(b)}", "\n".join(lines),
        "Two sizes can't tell a cost that is fixed from one that jumps, as when a table doubles. Starting Lean takes a few ms itself."])  # fmt: skip
