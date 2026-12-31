"""Is this program optimized well enough? Measure it, then judge what was measured.

`gather` runs the program under each tool and writes down what it saw as
Evidence, a file with nothing in it about any one kind of program. `judge`
reads only that file and the Plan, which holds all that a project decides for
itself. A check that could not look says OPEN and never PASS.
"""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from lean_perf import profile
from lean_perf.costs import COSTS
from lean_perf.execute import measure
from lean_perf.ir import readable
from lean_perf.parse import count
from lean_perf.plan import orders
from lean_perf.profile import KERNEL, Profile
from lean_perf.stats import median

HERE = Path(__file__).parent
ROUNDS = 5
# Seconds of a command to see in all, and the most runs to spend on that.
ENOUGH = 0.3
MOST = 60

RARE = 1e-3
SHORTEST = 0.15
LONGEST = 240
SPREAD = 1.25

ASSERT = re.compile(rb"\x00(lean_is_(?:ctor|array|sarray|string|scalar|exclusive)\(\w+\))\x00")
HELPERS = {
    "lean_is_scalar",
    "lean_unbox",
    "lean_box",
    "lean_ctor_get",
    "lean_ptr_tag",
    "lean_is_exclusive",
}
INTERPRETER = re.compile(r"ir_?interpreter|ir::interpreter")
COPY = re.compile(r"^lean_(copy_\w+|(byte|float)_array_copy_slice)$")
MOVES = re.compile(r"^_*(mem(cpy|move|set)|bzero)")
# The system's libc has no names for the moves it picks on this machine.
LIBC = re.compile(r"/libc[.-][^/]*$")
# A function of the program, in the names of the generated C.
LEAN = re.compile(r"^(l|lp_[A-Za-z0-9]+)_")
MOVING = "moving memory, as when an array grows"
KINDS = {
    "copies": COPY,
    "threads": re.compile(
        r"^(lean_(inc_ref(_n)?_cold|mark_mt|is_mt|task_\w+|io_as_task\w*)|lean::mark_mt.*)$"
    ),
    "nat": re.compile(
        r"^(lean_(nat|int|big|cstr_to_nat)\w*|lean_u(int\d+|size)_(to|of)_(big_)?nat\w*"
        r"|lean_bool_to_nat|lean::mpz.*|.*(mpz|__gmp).*)$"
    ),
    "abstractions": re.compile(
        r"^(lean_apply_\w+|lean_closure\w*|lean_alloc_closure|(l|lp_[A-Za-z0-9]+)_(List|Std_(DHashMap_Internal|DTreeMap))_\w+"
        r"|(l|lp_[A-Za-z0-9]+)_\w*(inst(Monad|Applicative|Functor)\w*___lam__\w+|___boxed))$"
    ),
    "data": re.compile(
        r"^(lean_(alloc|free|del|dec|inc|box|unbox)_\w+|lean_(inc|dec|is_exclusive\w*|small_object\w*)"
        r"|_?mi_.*|malloc|free|calloc|realloc|cfree|operator (new|delete).*|_Z(nw|dl)\w*)$"
    ),
}
DROP = "lean_dec_ref_cold"
FREE = re.compile(r"^(mi_free\w*|lean_del_core|lean_free_\w+)$")
COUNTING = re.compile(r"^lean_(inc|dec)(_ref\w*)?$")
NAT_CALL = re.compile(r"\blean_(?:(?:nat|int)_(?!dec_ref)\w+|u(?:int\d+|size)_(?:to|of)_nat)\(")
# Tagging, testing or untagging, and the operation itself: the least one takes.
NAT_INSTRUCTIONS = 4
# Between a cost and the reason for it: a Nat's tag is read by `lean_unbox` inside `lean_nat_add`.
NEUTRAL = {"lean_unbox", "lean_box", "lean_is_scalar", "lean_ptr_tag", "lean_dec", "lean_inc"}
WORDS = {
    "copies": "whole objects copied",
    "data": "allocating, freeing and counting references",
    "abstractions": "calls through closures, and lists",
    "nat": "arithmetic and checks on Nat or Int",
    "threads": "atomic counts and handing values to threads",
}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Limits(_Model):
    """How much is still good enough. The defaults stop where the next gain is under 5%."""

    time: float = 0.05
    # They cost less than their share where the program waits for memory.
    instructions: float = 0.10
    growth: float = 1.1
    guesses: float = 0.10
    waiting: float = 2.5
    floor: float = 1.10


class Floor(_Model):
    run: str
    why: str


class Check(_Model):
    name: str
    run: str


class Plan(_Model):
    """audit.toml: what a project decides for itself."""

    unit: str
    run: str
    small: str = ""
    count: str = ""
    calls: str = ""
    original: str = ""
    floor: list[Floor] = []
    needed: dict[str, str] = {}
    limits: Limits = Limits()
    check: list[Check] = []

    @staticmethod
    def load(path: Path) -> Plan:
        if not path.is_file():
            raise _error(
                f"no {path}: copy the template that comes with the skill, assets/audit.toml"
            )
        try:
            return Plan.model_validate(tomllib.loads(path.read_text()))
        except (ValidationError, tomllib.TOMLDecodeError) as e:
            raise _error(f"{path}: {e}") from None


class Timing(_Model):
    """A command as the user runs it, on its own: seconds of CPU for each run."""

    units: int
    cpu: list[float]
    memory: float


class Size(_Model):
    """One input under the counting tools."""

    units: int
    instructions: int
    misses: int
    mispredicts: int
    kinds: dict[str, int]
    events: dict[str, int]


class Repeats(_Model):
    share: float
    calls: int
    different: int
    partly: bool


class Machine(_Model):
    """Nanoseconds for one of each, when nothing waits for anything else."""

    instruction: float
    overlapped: float
    dependent: float
    mispredict: float


class Evidence(_Model):
    unit: str
    asserts: list[str] = []
    unoptimized: list[str] = []
    interpreted: float = 0
    debug: bool = True
    run: Timing | None = None
    start: Timing | None = None
    small: Size | None = None
    large: Size | None = None
    original: int | None = None
    sampled: bool = True
    kind_time: dict[str, float] = {}
    where: dict[str, list[str]] = {}
    left: dict[str, float] = {}
    repeats: dict[str, Repeats] | None = None
    every_call: bool = False
    machine: Machine | None = None
    # Wrong guesses the processor counted in `run` and `small`; empty where it has no counter.
    guessed: dict[str, int] = {}
    floors: dict[str, Timing] = {}


@dataclass(frozen=True)
class Finding:
    check: str
    status: str
    text: str


@cache
def _kind(chain: tuple[str, ...]) -> str | None:
    """The Lean cost an instruction belongs to, from the functions it was inlined through."""
    fallback = None
    for name in chain:
        kind = next((k for k, p in KINDS.items() if p.match(name)), None)
        if name in NEUTRAL:
            fallback = fallback or kind
            continue
        if kind:
            return kind
        if not name.startswith("lean_"):
            break
    return fallback


# Gathering


def _error(message: str) -> SystemExit:
    return SystemExit(f"error: {message}")


def _binary(command: str, root: Path) -> str:
    word = shlex.split(command)[0]
    path = root / word if "/" in word else Path(shutil.which(word) or word)
    if not path.is_file():
        raise _error(f"no program {word}")
    path = path.resolve()
    with path.open("rb") as f:
        if f.read(4) != b"\x7fELF":
            raise _error(
                f"{word} is not a Linux program. Name the compiled program itself, "
                "as in .lake/build/bin/app, and run this on Linux"
            )
    return str(path)


def _output(argv: list[str], root: Path, tool: str) -> str:
    try:
        p = subprocess.run(
            argv, cwd=root, capture_output=True, text=True, errors="replace", timeout=LONGEST
        )
    except subprocess.TimeoutExpired:
        raise _error(
            f"{tool} took more than {LONGEST} s. Counting is 50 to 200 times slower than running: use a smaller input"
        ) from None
    if p.returncode != 0:
        raise _error(f"{tool} failed on this program\n{(p.stderr or p.stdout)[-2000:]}")
    return p.stdout


def _units(text: str, unit: str, command: str) -> int:
    n = count(text, unit)
    if not n:
        raise _error(
            f"`{command}` printed no count of {unit}. Make it print one, as `{unit}=123` or `123 {unit}`"
        )
    return n


def _counted(command: str, root: Path, unit: str, folder: Path, name: str) -> tuple[Profile, int]:
    out = folder / name
    text = _output(
        ["valgrind", "--tool=callgrind", "--dump-instr=yes", "--cache-sim=yes", "--branch-sim=yes",
         "--LL=2097152,16,64", f"--callgrind-out-file={out}", *shlex.split(command)],
        root, "valgrind",
    )  # fmt: skip
    program = _binary(command, root)
    return profile.callgrind(out.read_text(errors="replace"), program), _units(text, unit, command)


def _sampled(command: str, root: Path, folder: Path, times: int) -> Counter[tuple[str, int]]:
    out: Counter[tuple[str, int]] = Counter()
    for _ in range(times):
        out += _sampled_once(command, root, folder)
    return out


def _sampled_once(command: str, root: Path, folder: Path) -> Counter[tuple[str, int]]:
    data = str(folder / "perf")
    _output(
        ["perf", "record", "-e", "cpu-clock", "-F", "5000", "-o", data, *shlex.split(command)],
        root,
        "perf",
    )
    return profile.samples(
        _output(["perf", "script", "-i", data, "-F", "ip,sym,dso,dsoff"], root, "perf")
    )


def _guessed(command: str, root: Path) -> int | None:
    """Wrong guesses as the processor counts them. Most virtual machines hide the counter."""
    p = subprocess.run(
        ["perf", "stat", "-x", ",", "-e", "branch-misses:u", *shlex.split(command)],
        cwd=root, capture_output=True, text=True, errors="replace", timeout=LONGEST,
    )  # fmt: skip
    # A processor with two kinds of core prints a line for each.
    lines = [line.split(",") for line in p.stderr.splitlines() if "branch-misses" in line]
    counts = [int(fields[0]) for fields in lines if fields[0].isdigit()]
    return sum(counts) if p.returncode == 0 and counts else None


def _machine(memory: float, folder: Path) -> Machine | None:
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not compiler:
        return None
    program = str(folder / "machine")
    _output([compiler, "-O2", "-o", program, str(HERE / "machine.c")], folder, "the C compiler")
    said = dict(
        p.split("=") for p in _output([program, str(int(memory))], folder, "machine.c").split()
    )
    return Machine.model_validate({k: float(said[k]) for k in Machine.model_fields})


def _circles(p: Profile) -> dict[str, str]:
    """For each function one that stands for its circle, those that call each other in turn."""
    nexts: dict[str, list[str]] = {}
    for caller, callee in p.calls:
        nexts.setdefault(caller, []).append(callee)
        nexts.setdefault(callee, [])
    # Tarjan's algorithm, without recursion: a chain of calls can be long.
    order: dict[str, int] = {}
    low: dict[str, int] = {}
    out: dict[str, str] = {}
    stack: list[str] = []
    for root in nexts:
        if root in order:
            continue
        order[root] = low[root] = len(order)
        stack.append(root)
        work = [(root, iter(nexts[root]))]
        while work:
            f, rest = work[-1]
            for g in rest:
                if g not in order:
                    order[g] = low[g] = len(order)
                    stack.append(g)
                    work.append((g, iter(nexts[g])))
                    break
                if g not in out:
                    low[f] = min(low[f], order[g])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[f])
                if low[f] == order[f]:
                    while f not in out:
                        out[stack.pop()] = f
    return out


def _hot_functions(p: Profile, share: float = 0.05, often: int = 1000) -> dict[str, float]:
    """The program's functions that are called often and hold at least `share` of the instructions."""
    inside: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    circle = _circles(p)
    alone = Counter(circle.values())
    for (caller, callee), n in p.calls.items():
        if caller == callee:
            continue
        calls[callee] += n
        if alone[circle[callee]] == 1:
            inside[callee] += p.inside[caller, callee]
        # In a circle every call holds the others, so callgrind counts the same work once for
        # each. Count what a function does itself, and what it calls outside the circle.
        if alone[circle[caller]] > 1 and circle[caller] != circle[callee]:
            inside[caller] += p.inside[caller, callee]
    for key, n in p.at.items():
        f = p.function[key]
        if alone[circle.get(f, f)] > 1:
            inside[f] += n
    total = p.totals["Ir"]
    return {
        f: n / total
        for f, n in inside.most_common()
        if LEAN.match(f) and n / total >= share and calls[f] >= often
    }


def _repeats(command: str, root: Path, p: Profile, folder: Path) -> dict[str, Repeats] | None:
    symbols = _output(["nm", p.program], root, "nm")
    start = next(
        (int(line.split()[0], 16) for line in symbols.splitlines() if line.split()[-1] == "main"),
        None,
    )
    if start is None or not shutil.which("gdb"):
        return None
    hot = _hot_functions(p)
    ask = {
        "main": start,
        "out": str(folder / "repeats.json"),
        "functions": {f: p.sites[f].most_common(8) for f in hot},
    }
    subprocess.run(
        ["gdb", "-q", "-batch", "-nx", "-x", str(HERE / "repeats.py"), "--args", *shlex.split(command)],
        cwd=root, env=os.environ | {"LEAN_PERF_ASK": json.dumps(ask)}, capture_output=True, timeout=120,
    )  # fmt: skip
    path = Path(ask["out"])
    if not path.exists():
        return None
    seen = json.loads(path.read_text())
    if hot and not any(s["calls"] for s in seen.values()):
        return None
    return {_shown(f): Repeats(share=hot[f], **s) for f, s in seen.items() if s["calls"]}


def readable_c(symbol: str) -> str:
    """A compiled name near its Lean name: `l_List_map___at___00main_spec__2` is `List_map in main`."""
    name = re.sub(r"^(l|lp_[A-Za-z0-9]+)_+", "", symbol).replace("___at___00", "._at_.")
    name = re.sub(r"(_spec__\d+)+(___redArg)?", "", name)
    return readable(name)


def _unoptimized(path: str, root: Path) -> list[str]:
    """Helpers of `lean.h` so small that any optimizing compiler leaves no function of them."""
    symbols = {line.split()[-1] for line in _output(["nm", path], root, "nm").splitlines() if line}
    return sorted(HELPERS & symbols)


def _asserts(path: str) -> list[str]:
    return sorted({m.decode() for m in ASSERT.findall(Path(path).read_bytes())})


class _Reader:
    """Names the cost and the function of every address of a profile."""

    def __init__(self, p: Profile, extra: Counter[tuple[str, int]]) -> None:
        self.p = p
        addresses = sorted({a for ob, a in [*p.at, *extra] if ob == p.program})
        self.places = profile.places(p.program, addresses)

    def chain(self, key: tuple[str, int]) -> tuple[str, ...]:
        symbol = self.p.function.get(key, "")
        place = self.places.get(key[1]) if key[0] == self.p.program else None
        inline = place.chain if place else ()
        return (*inline[:-1], symbol or (inline[-1] if inline else ""))

    @staticmethod
    def host(chain: tuple[str, ...]) -> str:
        """The function of the program that the code was written in, or the symbol it is in."""
        return next((n for n in chain if LEAN.match(n)), chain[-1])

    def nat_operations(self) -> Counter[str]:
        """How often the generated C asks for a Nat or Int operation, by the function that asks.

        The C compiler mixes such an operation with the code around it, so its
        instructions can't all be found. But a line ran at least as often as
        any one instruction that came from it.
        """
        ran: dict[tuple[str, int], tuple[int, str]] = {}
        for key, n in self.p.at.items():
            place = self.places.get(key[1]) if key[0] == self.p.program else None
            if place and n > ran.get(place.line, (0, ""))[0]:
                ran[place.line] = (n, self.host(place.chain) if place.chain else "")
        text: dict[str, list[str]] = {}
        out: Counter[str] = Counter()
        for (source, number), (n, function) in ran.items():
            if source not in text:
                path = Path(source)
                known = path.suffix == ".c" and path.is_file()
                text[source] = path.read_text(errors="replace").splitlines() if known else []
            if number and number <= len(text[source]):
                out[function] += n * len(NAT_CALL.findall(text[source][number - 1]))
        return out

    def copied(self) -> float:
        """The part of all memory moves that copy a whole Lean object."""
        moves = Counter[bool]()
        for (caller, callee), n in self.p.inside.items():
            if MOVES.match(callee):
                moves[bool(COPY.match(caller))] += n
        return moves[True] / max(moves.total(), 1)

    def split(self, weights: Counter[tuple[str, int]] | dict[tuple[str, int], int]):
        """What each cost took, and what each function took outside of them."""
        kinds: Counter[str] = Counter()
        rest: Counter[str] = Counter()
        hosts: dict[str, Counter[str]] = {k: Counter() for k in KINDS}
        copied = self.copied()
        drops = sum(n for (_, callee), n in self.p.calls.items() if callee == DROP)
        shared = 2 * _atomic(self.p) > drops
        for key, n in weights.items():
            chain = self.chain(key)
            symbol, host = chain[-1], self.host(chain)
            if key[0] == KERNEL:
                rest["the kernel, mostly for fresh memory"] += n
            elif MOVES.match(symbol) or (not symbol and LIBC.search(key[0])):
                kinds["copies"] += round(n * copied)
                rest[MOVING] += n - round(n * copied)
            elif kind := _kind(chain):
                if shared and kind == "data" and any(COUNTING.match(name) for name in chain):
                    kind = "threads"
                kinds[kind] += n
                if LEAN.match(host):
                    hosts[kind][host] += n
            else:
                rest[host or "code without a name"] += n
        return kinds, rest, hosts

    def callers(self, kind: str) -> Counter[str]:
        out: Counter[str] = Counter()
        for caller, callee in self.p.calls:
            if KINDS[kind].match(callee) and LEAN.match(caller):
                out[caller] += self.p.inside[caller, callee]
        return out


def _events(p: Profile) -> dict[str, int]:
    """How often: allocations, copies, calls through a closure."""
    out: Counter[str] = Counter()
    for (caller, callee), n in p.calls.items():
        if re.match(
            r"^lean_alloc_(small_object_core|object|small)$", callee
        ) and not caller.startswith("lean_alloc"):
            out["data"] += n
        if COPY.match(callee) and not COPY.match(caller):
            out["copies"] += n
        if callee.startswith("lean_apply_") and not caller.startswith("lean_apply_"):
            out["abstractions"] += n
    out["threads"] = _atomic(p)
    return dict(out)


def _atomic(p: Profile) -> int:
    """References dropped on objects that several threads share.

    `lean_dec_ref_cold` is called for the last reference, and then frees the
    object, and for any reference to a shared one, and then counts atomically.
    """
    drops = sum(n for (_, callee), n in p.calls.items() if callee == DROP)
    freed = sum(
        n for (caller, callee), n in p.calls.items() if caller == DROP and FREE.match(callee)
    )
    return max(drops - freed, 0)


def _timed(commands: dict[str, str], root: Path, unit: str) -> dict[str, Timing]:
    """Every command ROUNDS times or more, in random alternation, until even a short one adds up."""
    cpu: dict[str, list[float]] = {c: [] for c in commands}
    units: dict[str, set[int]] = {c: set() for c in commands}
    memory: dict[str, float] = {}
    for done, order in enumerate(orders(list(commands), MOST, secrets.randbits(32))):
        for label in order:
            if done >= ROUNDS and sum(cpu[label]) >= ENOUGH:
                continue
            m = measure(
                shlex.split(commands[label]), cwd=root, env=dict(os.environ), timeout=LONGEST
            )
            if m.exitcode != 0:
                raise _error(f"`{commands[label]}` exited with {m.exitcode}\n{m.stderr[-1000:]}")
            cpu[label].append(m.cputime)
            memory[label] = max(m.memory, memory.get(label, 0))
            units[label].add(_units(m.stdout, unit, commands[label]))
    for label, seen in units.items():
        if len(seen) > 1:
            raise _error(f"`{commands[label]}` prints another count of {unit} each time")
    return {c: Timing(units=units[c].pop(), cpu=cpu[c], memory=memory[c]) for c in commands}


def gather(root: Path, plan: Plan) -> Evidence:
    program = _binary(plan.run, root)
    e = Evidence(unit=plan.unit, asserts=_asserts(program), unoptimized=_unoptimized(program, root))
    if e.asserts or e.unoptimized:
        return e
    if not shutil.which("valgrind"):
        raise _error("this needs valgrind; the flake of lean-perf brings every tool")
    commands = {"run": plan.run} | ({"small": plan.small} if plan.small else {})
    timed = _timed(commands | {f.run: f.run for f in plan.floor}, root, plan.unit)
    e.run, e.start = timed["run"], timed.get("small")
    e.floors = {f.run: timed[f.run] for f in plan.floor}
    counted = {"large": plan.count or plan.run} | ({"small": plan.small} if plan.small else {})
    if plan.original:
        e.original = _units(
            _output(shlex.split(plan.original), root, "the original"), plan.unit, plan.original
        )
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        e.sampled = bool(shutil.which("perf"))
        times = min(math.ceil(ENOUGH / max(median(e.run.cpu).median, 1e-3)), MOST)
        samples = _sampled(plan.run, root, folder, times) if e.sampled else Counter()
        if e.sampled:
            guessed = {k: _guessed(c, root) for k, c in commands.items()}
            e.guessed = {k: n for k, n in guessed.items() if n is not None}
        e.machine = _machine(e.run.memory, folder)
        jobs = counted | ({"calls": plan.calls} if plan.calls else {})
        with ThreadPoolExecutor(min(len(jobs), os.cpu_count() or 1)) as pool:
            running = {
                k: pool.submit(_counted, c, root, plan.unit, folder, k) for k, c in jobs.items()
            }
        profiles = {k: j.result() for k, j in running.items()}
        e.every_call = bool(plan.calls)
        p = profiles["large"][0]
        called = profiles.pop("calls")[0] if plan.calls else p
        command = plan.calls or counted["large"]
        e.repeats = _repeats(command, root, called, folder)
    if "small" in profiles and profiles["large"][1] < 1.5 * profiles["small"][1]:
        raise _error(f"what is counted must do at least 1.5 times the {plan.unit} of `small`")
    same = program == p.program  # `count` may name a build of its own
    readers = {
        k: _Reader(seen, samples if same and k == "large" else Counter())
        for k, (seen, _) in profiles.items()
    }
    sizes = {k: _size(readers[k], n) for k, (_, n) in profiles.items()}
    e.large, e.small = sizes["large"], sizes.get("small")
    reader = readers["large"]
    e.debug = any(len(place.chain) > 1 for place in reader.places.values())
    interpreted = sum(n for key, n in p.at.items() if INTERPRETER.search(p.function[key]))
    e.interpreted = interpreted / p.totals["Ir"]
    weights = samples if e.sampled else p.at
    timed_in = reader if same else _Reader(replace(p, program=program, at={}, function={}), samples)
    kinds, rest, _ = timed_in.split(weights)
    if e.large.events.get("copies", 0) < RARE * e.large.units:
        rest[MOVING] += kinds.pop("copies", 0)  # an array that grows is copied too, but rarely
    everything = max(sum(weights.values()), 1)
    e.kind_time = {k: n / everything for k, n in kinds.items()}
    e.left = {_shown(f): n / everything for f, n in rest.most_common() if n / everything >= 0.01}
    _, _, hosts = reader.split(p.at)
    for kind in KINDS:
        found = hosts[kind] + reader.callers(kind)
        if kind == "nat":
            found += reader.nat_operations()
        e.where[kind] = _most(found)
    wrong: Counter[str] = Counter()
    for key, n in p.wrong.items():
        wrong[reader.host(reader.chain(key))] += n
    e.where["guesses"] = _most(wrong)
    return e


def _most(found: Counter[str]) -> list[str]:
    return [_shown(f) for f, n in found.most_common(3) if f and 10 * n >= found.total()]


def _shown(function: str) -> str:
    return readable_c(function) if LEAN.match(function) else function


def _size(reader: _Reader, units: int) -> Size:
    p = reader.p
    kinds, _, _ = reader.split(p.at)
    events = _events(p)
    events["nat"] = reader.nat_operations().total()
    kinds["nat"] = max(kinds["nat"], NAT_INSTRUCTIONS * events["nat"])
    return Size(
        units=units, instructions=p.totals["Ir"], misses=p.totals["DLmr"], mispredicts=p.totals["Bcm"],
        kinds={k: round(v) for k, v in kinds.items()}, events=events,
    )  # fmt: skip


# Judging


def _per_unit(e: Evidence, of: Callable[[Size], float]) -> float:
    """What one more unit takes, which leaves out what starting the program takes."""
    assert e.large
    if e.small is None:
        return of(e.large) / e.large.units
    return max((of(e.large) - of(e.small)) / (e.large.units - e.small.units), 0)


def _nanoseconds(run: Timing, start: Timing | None) -> float:
    spent, units = median(run.cpu).median, run.units
    if start and start.units < units:
        spent, units = spent - median(start.cpu).median, units - start.units
    return 1e9 * max(spent, 0) / units


def _measurement(e: Evidence) -> Finding:
    name = "measurement"
    if e.asserts:
        return Finding(name, "FAIL", f"Lean's assertions are on ({e.asserts[0]}): compile with -O3 -DNDEBUG, as Lake does "
                       "for a release build. Nothing else was measured, since no other number would mean anything.")  # fmt: skip
    if e.unoptimized:
        return Finding(
            name,
            "FAIL",
            f"the C compiler did not optimize: {', '.join(e.unoptimized)} are still functions. Use -O3.",
        )
    if e.interpreted > 0.01:
        return Finding(
            name,
            "FAIL",
            f"{e.interpreted:.0%} of the instructions run in Lean's interpreter: build a program.",
        )
    assert e.run
    if e.original is not None and e.original != e.run.units:
        return Finding(
            name,
            "FAIL",
            f"different work: {e.run.units} {e.unit}, and the original did {e.original}.",
        )
    if sum(e.run.cpu) < SHORTEST:
        return Finding(
            name,
            "OPEN",
            f"all runs together took {sum(e.run.cpu):.2f} s, too short to measure. Use a larger input.",
        )
    if not e.debug:
        return Finding(name, "OPEN", "no debug information, so nothing inlined can be seen. Build with "
                       'moreLeancArgs = ["-g"], which does not change the code.')  # fmt: skip
    if not e.sampled:
        return Finding(name, "OPEN", "no `perf`, so shares are of instructions and not of time.")
    cpu = sorted(e.run.cpu)
    slow = cpu[4 * len(cpu) // 5 - 1]
    if slow > SPREAD * cpu[0]:
        return Finding(
            name, "OPEN", f"noisy machine: runs took {cpu[0]:.3g} to {cpu[-1]:.3g} s. Run it again."
        )
    same = (
        "the same count as the original"
        if e.original is not None
        else "the same count in every run"
    )
    return Finding(
        name,
        "PASS",
        f"optimized build, assertions off, {same} ({e.run.units} {e.unit}), "
        f"{e.run.memory / 1e6:.0f} MB at the peak",
    )


def _cost(e: Evidence, plan: Plan, kind: str) -> Finding:
    time = e.kind_time.get(kind, 0)
    instructions = _per_unit(e, lambda r: r.kinds.get(kind, 0)) / max(
        _per_unit(e, lambda r: r.instructions), 1e-9
    )
    often = _per_unit(e, lambda r: r.events.get(kind, 0))
    bad = time >= plan.limits.time or instructions >= plan.limits.instructions
    if kind == "copies" and often < RARE:
        bad = False
    what = {"copies": "copies", "data": "allocations", "abstractions": "closure calls", "nat": "operations",
            "threads": "atomic counts"}[kind]  # fmt: skip
    text = f"{WORDS[kind]}: {time:.1%} of the time, {instructions:.1%} of the instructions, {often:.3g} {what} per unit"
    if bad and e.where.get(kind):
        text += f"; in {', '.join(e.where[kind])}"
    if bad and kind != "nat":
        text += ". `leanprof run` and `leanprof explain` say why"
    status = "FAIL" if bad else "PASS" if e.debug else "OPEN"
    return Finding(kind, status, text)


def _startup(e: Evidence, plan: Plan) -> Finding:
    """What the other checks leave out, because they look at one more unit."""
    if e.start is None:
        return Finding("startup", "OPEN", "not looked at: it needs `small` too.")
    assert e.run
    whole = median(e.run.cpu).median
    fixed = max(whole - e.run.units * _nanoseconds(e.run, e.start) / 1e9, 0)
    text = f"{1000 * fixed:.3g} ms, {fixed / whole:.0%} of the run, goes to work that does not grow with the {e.unit}"
    if fixed < plan.limits.time * whole:
        return Finding("startup", "PASS", text)
    if reason := plan.needed.get("startup"):
        return Finding("startup", "PASS", f"{text}: {reason}")
    return Finding(
        "startup",
        "OPEN",
        f"{text}. Look for a table larger than this input needs, or give the reason under [needed]. Starting Lean itself takes a few ms",
    )


def _scaling(e: Evidence, plan: Plan) -> Finding:
    assert e.large
    if e.small is None:
        return Finding(
            "scaling", "OPEN", "not looked at: give the program on a smaller input as `small`."
        )
    more = e.large.units / e.small.units
    power = math.log(e.large.instructions / e.small.instructions) / math.log(more)
    text = f"{more:.3g} times the {e.unit} takes {e.large.instructions / e.small.instructions:.3g} times the instructions"
    if power > plan.limits.growth:
        return Finding(
            "scaling",
            "FAIL",
            f"{text}: the work per unit grows. Look for copies, or a search through a list.",
        )
    return Finding("scaling", "PASS", text)


def _repeated(e: Evidence, plan: Plan) -> Finding:
    if e.repeats is None:
        return Finding("repeats", "OPEN", "not looked at: it needs gdb and debug information.")
    covered = max((r.share for r in e.repeats.values()), default=0)
    if covered < 0.5 and not e.every_call:
        return Finding("repeats", "OPEN", "the C compiler merged most of the work into one function, so its inputs can't be seen. "
                       "Pass the same program built with -g -fno-inline as `calls`.")  # fmt: skip
    bad, unsure = [], []
    for f, r in e.repeats.items():
        again = 1 - r.different / r.calls
        if r.share * again < plan.limits.time or f in plan.needed:
            continue
        text = f"{f} got arguments it had seen in {again:.0%} of {r.calls} calls and holds {r.share:.0%} of the instructions"
        (unsure if r.partly else bad).append(text)
    if bad:
        return Finding("repeats", "FAIL", "; ".join(bad))
    if unsure:
        return Finding(
            "repeats",
            "OPEN",
            "; ".join(unsure)
            + ". Its large arguments were compared by address and first 4 KB, so check by hand.",
        )
    return Finding(
        "repeats",
        "PASS",
        f"{len(e.repeats)} hot functions called, none mostly with arguments seen just before",
    )


def _guesses(e: Evidence, plan: Plan) -> Finding:
    if e.machine is None:
        return Finding("guesses", "OPEN", "not looked at: it needs a C compiler.")
    assert e.run
    counted = "run" in e.guessed and (e.start is None or "small" in e.guessed)
    if counted:
        wrong, units = e.guessed["run"], e.run.units
        if e.start:
            wrong, units = wrong - e.guessed["small"], units - e.start.units
        n = max(wrong, 0) / units
    else:
        n = _per_unit(e, lambda r: r.mispredicts)
    share = n * e.machine.mispredict / max(_nanoseconds(e.run, e.start), 1e-9)
    text = f"{n:.3g} branches guessed wrong per unit, about {min(share, 1):.0%} of the time"
    if share < plan.limits.guesses:
        return Finding("guesses", "PASS", text)
    if reason := plan.needed.get("guesses"):
        return Finding("guesses", "PASS", f"{text}: {reason}")
    if e.where.get("guesses"):
        text += f"; in {', '.join(e.where['guesses'])}"
    text += ". Compute both answers and select one, or sort the cases first"
    if counted:
        return Finding("guesses", "FAIL", text)
    return Finding("guesses", "OPEN", f"{text}. This is a simulated count, and a real processor guesses better: "
                   "run the audit where `perf stat -e branch-misses` works.")  # fmt: skip


def _waiting(e: Evidence, plan: Plan) -> Finding:
    if e.machine is None:
        return Finding("waiting", "OPEN", "not looked at: it needs a C compiler.")
    assert e.run
    ns = _nanoseconds(e.run, e.start)
    m = e.machine
    parts = {
        "instructions": (_per_unit(e, lambda r: r.instructions), m.instruction),
        "cache misses": (_per_unit(e, lambda r: r.misses), m.overlapped),
        "wrong guesses at a branch": (_per_unit(e, lambda r: r.mispredicts), m.mispredict),
    }
    least = sum(n * each for n, each in parts.values())
    ledger = ", ".join(f"{n:.3g} {what} {n * each:.3g} ns" for what, (n, each) in parts.items())
    text = f"{ns:.3g} ns per unit, and at best {least:.3g} ns for what it executes ({ledger})"
    waited = _per_unit(e, lambda r: r.misses) * (m.dependent - m.overlapped)
    if ns > plan.limits.waiting * least and waited > ns / 2:
        return Finding(
            "waiting",
            "FAIL",
            f"{text}. Each miss seems to wait for the one before. Look up in batches, so they overlap.",
        )
    if ns > plan.limits.waiting * least:
        text += ". It misses too rarely to blame memory: each step needs the result of the last, or uses slow instructions such as division"
    return Finding("waiting", "PASS", text)


def _floor(e: Evidence, plan: Plan) -> Finding:
    if not e.floors:
        return Finding("floor", "OPEN", "not timed. Write the part that no version can avoid as a program of its own, "
                       "and name it under [[floor]].")  # fmt: skip
    assert e.run
    ns, least = _nanoseconds(e.run, e.start), sum(_nanoseconds(f, None) for f in e.floors.values())
    text = f"{ns:.3g} ns per unit against {least:.3g} ns for the part that can't be avoided, {ns / least:.2f} times"
    return Finding("floor", "PASS" if ns <= plan.limits.floor * least else "FAIL", text)


def _left(e: Evidence, plan: Plan) -> Finding:
    listed = {f: s for f, s in e.left.items() if s >= plan.limits.time}
    unnamed = {f: s for f, s in listed.items() if f not in plan.needed}
    shown = ", ".join(f"{f} {s:.0%}" for f, s in (unnamed or listed).items())
    if unnamed:
        return Finding(
            "left",
            "OPEN",
            f"{shown}. Remove each, or write under [needed] why no version can avoid it.",
        )
    if not listed:
        return Finding("left", "PASS", f"nothing else takes {plan.limits.time:.0%} of the time")
    return Finding(
        "left", "PASS", f"every function above {plan.limits.time:.0%} has a reason: {shown}"
    )


def _own(check: Check, e: Evidence, root: Path) -> Finding:
    """A project's check: a command that reads the evidence and exits 0, 1, or 2 for undecided."""
    p = subprocess.run(
        shlex.split(check.run), cwd=root, input=e.model_dump_json(), capture_output=True, text=True
    )
    status = {0: "PASS", 1: "FAIL"}.get(p.returncode, "OPEN")
    return Finding(check.name, status, " ".join((p.stdout or p.stderr).split()))


def judge(e: Evidence, plan: Plan, root: Path) -> list[Finding]:
    first = _measurement(e)
    if e.large is None or first.status == "FAIL":
        return [first]
    general = (_startup, _scaling, _repeated, _guesses, _waiting, _floor, _left)
    return [first, *(_cost(e, plan, k) for k in COSTS), *(rule(e, plan) for rule in general),
            *(_own(c, e, root) for c in plan.check)]  # fmt: skip


def render(findings: list[Finding]) -> str:
    return "\n".join(f"{f.status}  {f.check:12} {f.text}" for f in findings)


def verdict(findings: list[Finding]) -> tuple[int, str]:
    failed = [f.check for f in findings if f.status == "FAIL"]
    still = [f.check for f in findings if f.status == "OPEN"]
    if failed == ["measurement"]:
        return 1, "INVALID: fix the measurement first."
    if failed:
        return 1, f"NOT OPTIMIZED: {', '.join(failed)}."
    if still:
        return 2, f"UNDECIDED: nothing failed, but {', '.join(still)} still open."
    return 0, "OPTIMIZED: every check passed. This holds for this algorithm and data layout."
