"""Find, in a module's IR, the places where Lean's hidden costs are.

Each rule names one section of skills/lean-perf/references/lean-costs.md. A
hit is what the compiler emitted, not a verdict: it says nothing about how
much time the place takes.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from lean_perf.ir import Function, Stmt, emit, find, parse, readable

PAGE = "https://github.com/odysseus0/lean-perf/blob/main/skills/lean-perf/references/lean-costs.md"
# Each is named after the functions of Lean's runtime that do it, such as `lean_copy_byte_array`,
# and has a section of the page that says why it happens and what gets around it.
SECTIONS = {
    "copy": "whether-an-update-copies-is-invisible",
    "alloc": "data-lives-behind-pointers",
    "box": "data-lives-behind-pointers",
    "rc": "threads-write-to-data-they-only-read",
    "mt": "threads-write-to-data-they-only-read",
    "closure": "abstractions-cost-whatever-the-compiler-fails-to-remove",
    "nat": "the-default-number-type-is-not-a-machine-integer",
}
COSTS = tuple(SECTIONS)
LEGEND = f"""This says where a cost is, not how much time it takes.
{PAGE} explains the word at the left of a line."""
UPDATE = re.compile(
    r"^(Array\.(push|pop|set!?|uset|setIfInBounds|swap|swapIfInBounds)"
    r"|(Byte|Float)Array\.(push|set!?|uset\w*)"
    r"|String\.(push|append|set|Pos\.Raw\.set))$"
)
ELEMENT = re.compile(r"^Array\.u?get")
NAT = re.compile(
    r"^(Nat\.(add|sub|mul|div|mod|pow|shiftLeft|shiftRight|land|lor|xor|log2|dec\w+|beq|ble)"
    r"|(UInt\d+|USize|Float)\.toNat)$"
)
TASK = re.compile(r"^(Task|IO|BaseIO|EIO)\.(spawn|map|bind|asTask|mapTasks?|bindTask)\b")
BOXED = {"u64": "UInt64", "usize": "USize", "float": "Float", "float32": "Float32"}
WORD = re.compile(r"\"(?:[^\"\\]|\\.)*\"|\S+")
CTOR = re.compile(r"^ctor_\d+[\d.]*\[(.*?)\]")


@dataclass(frozen=True)
class Hit:
    cost: str
    what: str


@dataclass(frozen=True)
class Point:
    """An instruction, with what can still run after it and what ran before it."""

    stmt: Stmt
    after: frozenset[str]
    before: frozenset[str]
    shared_only: bool


@dataclass(frozen=True)
class Report:
    function: Function
    where: str
    hits: Counter[Hit]


def _names(s: Stmt) -> frozenset[str]:
    called = {s.head} if s.op == "let" else set()
    return frozenset(called | set(s.args))


class Flow:
    """One function's instructions in execution order, following its jumps."""

    def __init__(self, f: Function) -> None:
        self.f = f
        self.types = dict(f.params)
        self.defs: dict[str, Stmt] = {}
        self.blocks: dict[str, Stmt] = {}
        self.jumps: dict[str, list[list[str]]] = {}
        self._reach: dict[str, frozenset[str]] = {}
        self._index(f.body)
        self.points = list(self._walk(f.body, frozenset(), False))

    def _index(self, body: tuple[Stmt, ...]) -> None:
        for s in body:
            if s.op == "let":
                self.defs[s.var] = s
                self.types[s.var] = s.type
            if s.op == "block":
                self.blocks[s.var] = s
                self.types.update(s.params)
            if s.op == "jmp":
                label, *args = s.text.rstrip(";").split(" ")[1:]
                self.jumps.setdefault(label, []).append(args)
            for _, arm in s.branches:
                self._index(arm)

    def _rest(self, body: tuple[Stmt, ...]) -> frozenset[str]:
        """Every variable and function named by `body` or by a block it can jump to."""
        out: frozenset[str] = frozenset()
        for s in body:
            if s.op == "block":
                continue
            out |= _names(s)
            for _, arm in s.branches:
                out |= self._rest(arm)
            if s.op == "jmp":
                label = s.text.rstrip(";").split(" ")[1]
                if label not in self._reach:
                    self._reach[label] = frozenset()
                    self._reach[label] = self._rest(self.blocks[label].branches[0][1])
                out |= self._reach[label]
        return out

    def _walk(
        self, body: tuple[Stmt, ...], before: frozenset[str], shared_only: bool
    ) -> Iterator[Point]:
        after = [frozenset[str]()] * (len(body) + 1)
        for i in range(len(body) - 1, -1, -1):
            after[i] = after[i + 1] | self._rest(body[i : i + 1])
        for i, s in enumerate(body):
            yield Point(s, after[i + 1], before, shared_only)
            checks_sharing = s.op == "case" and self._is_shared(s.var)
            for name, arm in s.branches:
                copying = checks_sharing and name == "Bool.true"
                yield from self._walk(arm, before, shared_only or copying)
            if s.op != "block":
                before |= _names(s)

    def _given(self, var: str) -> set[str]:
        """What jumps pass for a block parameter; nothing for any other variable."""
        for label, block in self.blocks.items():
            for i, (name, _) in enumerate(block.params):
                if name == var:
                    return {args[i] for args in self.jumps.get(label, [])}
        return set()

    def _is_shared(self, var: str) -> bool:
        """Whether `var` answers `isShared`, so its true branch runs only for a shared object."""
        s = self.defs.get(var)
        if s is not None:
            return s.head == "isShared"
        given = self._given(var)
        return bool(given) and all(self._is_shared(g) for g in given)

    def sources(self, var: str, seen: frozenset[str] = frozenset()) -> set[str]:
        """The variables `var` was read out of, through fields, elements and block parameters."""
        if var in seen:
            return set()
        seen |= {var}
        s = self.defs.get(var)
        if s is not None:
            if (s.head.startswith("proj[") or ELEMENT.match(s.head)) and s.args:
                return {s.args[0]} | self.sources(s.args[0], seen)
            return set()
        given = {g for g in self._given(var) if g.startswith("x_")}
        return {o for g in given for o in {g} | self.sources(g, seen)}

    def constant(self, var: str) -> bool:
        origins = {var} | self.sources(var)
        return any("._closed_" in self.defs[o].head for o in origins if o in self.defs)

    def describe(self, var: str) -> str:
        """A variable in the terms of the Lean source, as far as the IR keeps them."""
        for i, (name, _) in enumerate(self.f.params, start=1):
            if name == var:
                return f"argument {i}"
        s = self.defs.get(var)
        if s is not None and s.head.startswith("proj[") and s.args:
            return f"field {s.head[5:-1]} of {self.describe(s.args[0])}"
        if s is not None and ELEMENT.match(s.head) and s.args:
            return f"an element of {self.describe(s.args[0])}"
        return f"{var}"


def _cycles(calls: dict[str, set[str]]) -> dict[str, set[str]]:
    """For each function, the functions on a call cycle with it (itself included)."""
    reach: dict[str, set[str]] = {}
    for start in calls:
        seen: set[str] = set()
        stack = list(calls[start])
        while stack:
            name = stack.pop()
            if name not in seen:
                seen.add(name)
                stack += calls.get(name, set())
        reach[start] = seen
    return {f: {g for g in reach[f] if f in reach.get(g, set())} for f in calls}


class Module:
    def __init__(self, functions: list[Function]) -> None:
        self.flows = {f.name: Flow(f) for f in functions}
        self.closures = {
            p.stmt.rhs.split(" ")[1]
            for flow in self.flows.values()
            for p in flow.points
            if p.stmt.head == "pap"
        }
        self.calls = {
            name: {g for p in flow.points for g in self._callees(p.stmt)}
            for name, flow in self.flows.items()
        }
        self.cycles = _cycles(self.calls)
        self.updates = self._updated_arguments()

    def _callees(self, s: Stmt) -> set[str]:
        """The module's functions `s` may run; a closure call may run any function made a closure."""
        if s.head == "app":
            return self.closures & self.flows.keys()
        return {s.head} & self.flows.keys()

    def _updated(self, s: Stmt) -> list[str]:
        """The variables whose object `s` updates in place if nothing else holds it."""
        if s.op != "let":
            return []
        if UPDATE.match(s.head):
            return s.args[:1]
        words = WORD.findall(s.rhs)[1:]
        return [
            words[i]
            for i in sorted(self.updates.get(s.head, set()))
            if i < len(words) and words[i].startswith("x_")
        ]

    def _updated_arguments(self) -> dict[str, set[int]]:
        """Which arguments each function updates, itself or through the functions it calls."""
        self.updates: dict[str, set[int]] = {name: set() for name in self.flows}
        changed = True
        while changed:
            changed = False
            for name, flow in self.flows.items():
                position = {v: i for i, (v, _) in enumerate(flow.f.params)}
                for p in flow.points:
                    for y in self._updated(p.stmt):
                        if self._holders(flow, p, y):
                            continue
                        for origin in {y} | flow.sources(y):
                            i = position.get(origin)
                            if i is not None and i not in self.updates[name]:
                                self.updates[name].add(i)
                                changed = True
        return self.updates

    def _holders(self, flow: Flow, p: Point, y: str) -> list[str]:
        """What still refers to `y`'s object when `p` updates it: `y` itself or what it came from."""
        borrowed = {v for v, t in flow.f.params if t.startswith("@&")}
        return [o for o in [y, *sorted(flow.sources(y))] if o in p.after or o in borrowed]

    def repeats(self, name: str, p: Point) -> bool:
        """Whether a loop through this function passes this instruction on every turn."""
        return bool((p.after | p.before | _names(p.stmt)) & self.cycles[name])

    def hot(self) -> dict[str, str]:
        """The functions that loop, and those that a loop calls."""
        out = {name: "loop" for name in self.flows if self.cycles[name]}
        stack = [
            g
            for name in out
            for p in self.flows[name].points
            if self.repeats(name, p)
            for g in self._callees(p.stmt)
        ]
        while stack:
            name = stack.pop()
            if name not in out:
                out[name] = "called in a loop"
                stack += self.calls[name]
        return out

    def hits(self, name: str, p: Point) -> Iterator[Hit]:
        flow, s = self.flows[name], p.stmt
        for y in self._updated(s):
            if flow.constant(y):
                yield Hit("alloc", f"builds a new collection: {readable(s.head)}")
                continue
            if held := self._holders(flow, p, y):
                yield Hit(
                    "copy",
                    f"{readable(s.head)} updates {flow.describe(y)} while {flow.describe(held[0])} "
                    "is still in use, so it copies",
                )
        if s.op == "let":
            if s.head == "box" and flow.types.get(s.args[0]) in BOXED:
                yield Hit("box", f"boxes a {BOXED[flow.types[s.args[0]]]}")
            if (m := CTOR.match(s.rhs)) and s.args:
                when = " when it cannot reuse the old one" if p.shared_only else ""
                yield Hit("alloc", f"allocates {m[1]}{when}")
            if s.head == "app":
                yield Hit("closure", "calls a function it was passed")
            if s.head == "pap":
                yield Hit("closure", f"builds a closure of {s.rhs.split(' ')[1]}")
            if re.match(r"^(Array|ByteArray|FloatArray)\.(mkEmpty|replicate|emptyWith)", s.head):
                yield Hit("alloc", f"builds a new collection: {s.head}")
            if NAT.match(s.head):
                yield Hit("nat", s.head)
        if s.op == "inc":
            for i, (v, t) in enumerate(flow.f.params):
                if v in s.args and not t.startswith("@&") and self._passed_on(name, i, v):
                    yield Hit("rc", f"counts references to argument {i + 1}, which it only reads")

    def _passed_on(self, name: str, i: int, var: str) -> bool:
        again = [p.stmt for p in self.flows[name].points if p.stmt.head == name]
        return bool(again) and all(WORD.findall(s.rhs)[1:][i] == var for s in again)

    def reports(self, everything: bool = False) -> list[Report]:
        """Functions with hits, loops first. Without `everything`, only what a loop repeats."""
        hot = self.hot()
        out = []
        for name, flow in self.flows.items():
            if "._closed_" in name or "._boxed_const_" in name:
                continue
            if name.endswith("._boxed") and name not in self.closures:
                continue
            where = hot.get(name, "")
            found: Counter[Hit] = Counter()
            for p in flow.points:
                if p.stmt.op == "let" and TASK.match(p.stmt.head):
                    found[Hit("mt", f"hands values to another thread: {p.stmt.head}")] += 1
                repeated = where == "called in a loop" or (where and self.repeats(name, p))
                if everything or repeated:
                    found.update(self.hits(name, p))
            if found:
                out.append(Report(flow.f, where or "outside loops", found))
        order = {"loop": 0, "called in a loop": 1, "outside loops": 2}
        return sorted(out, key=lambda r: order[r.where])


def render(reports: list[Report]) -> str:
    out: list[str] = []
    for r in reports:
        out.append(f"\n{readable(r.function.name)}  ({r.where})")
        for cost in COSTS:
            hits = [(h.what, n) for h, n in r.hits.items() if h.cost == cost]
            if cost == "nat" and hits:
                hits = [
                    (", ".join(f"{what} x{n}" for what, n in sorted(hits, key=lambda h: -h[1])), 1)
                ]
            for what, n in hits:
                out.append(f"  {cost:13} {what}" + (f"  x{n}" if n > 1 else ""))
    return "\n".join(out).lstrip("\n")


def show(root: Path, module: str, names: list[str], everything: bool) -> str:
    """What `lean-perf costs` prints: the hits, and the IR of any function named."""
    functions = parse(emit(root, module))
    if not functions:
        raise SystemExit(f"error: {module} has no compiled functions")
    chosen = {find(functions, name).name for name in names}
    reports = Module(functions).reports(everything or bool(chosen))
    if not chosen:
        body = render(reports) or "No costs inside loops; --all shows the rest."
        return f"{body}\n\n{LEGEND}"
    out = [render([r for r in reports if r.function.name in chosen]) or "No costs found."]
    out += [f.text for f in functions if f.name in chosen]
    return "\n\n".join([*out, LEGEND])
