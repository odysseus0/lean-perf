"""What one command did, measured once and kept in a file that every other tool reads.

A Recording says how much of what was spent where. It judges nothing, and nothing in it
depends on what the program is for. Callgrind gives exact instructions and calls, and
simulated misses and wrong guesses; `perf` gives the time; the clock and the kernel give the whole.
"""

from __future__ import annotations

import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from lean_perf import profile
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
LONGEST = 240
# Rows below this share of everything are added up under one name.
SMALL = 1e-3
REST = "(the rest)"
# The C library's function has another name on every machine.
MOVER = "memmove"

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
ALLOCATE = re.compile(r"^lean_alloc_(small_object_core|object|small)$")
DROP = "lean_dec_ref_cold"
FREE = re.compile(r"^(mi_free\w*|(lean::)?lean_del_core.*|lean_free_\w+)$")
COUNTING = re.compile(r"^lean_(inc|dec)(_ref\w*)?$")
NAT_CALL = re.compile(r"\blean_(?:(?:nat|int)_(?!dec_ref)\w+|u(?:int\d+|size)_(?:to|of)_nat)\(")
# Tagging, testing or untagging, and the operation itself: the least one takes.
NAT_INSTRUCTIONS = 4
# Between a cost and the reason for it: a Nat's tag is read by `lean_unbox` inside `lean_nat_add`.
NEUTRAL = {"lean_unbox", "lean_box", "lean_is_scalar", "lean_ptr_tag", "lean_dec", "lean_inc"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Row(_Model):
    """What one function spent on one Cost, or on its own work when `cost` is empty.

    `cost` is also `moves` for memory moved but not copied, as when an array grows, and
    `kernel`. `samples` counts moments of time; the rest are counts of the whole run.
    """

    place: str
    cost: str
    instructions: int = 0
    misses: int = 0
    guesses: int = 0
    samples: int = 0


class Event(_Model):
    """How often `place` did one thing that belongs to a Cost, such as an allocation for `data`."""

    place: str
    cost: str
    times: int


class Function(_Model):
    """A function of the program that is called: `instructions` include what it calls."""

    symbol: str
    calls: int
    instructions: int
    sites: list[tuple[int, int]]


class Machine(_Model):
    """Nanoseconds for one of each, when nothing waits for anything else but `dependent`."""

    instruction: float
    overlapped: float
    dependent: float
    mispredict: float


class Recording(_Model):
    command: str
    unit: str = ""
    units: int = 0
    cpu: list[float]
    memory: float
    # What makes the numbers mean less than they seem to.
    warnings: list[str] = []
    rows: list[Row]
    events: list[Event]
    functions: list[Function]
    # Wrong guesses as the processor counted them, where it lets us.
    counted_guesses: int | None = None
    machine: Machine | None = None

    @property
    def seconds(self) -> float:
        return median(self.cpu).median

    def total(self, column: str) -> int:
        return sum(getattr(r, column) for r in self.rows)


def load(path: Path) -> Recording:
    try:
        return Recording.model_validate_json(path.read_text())
    except ValidationError as e:
        raise error(f"{path} is not a Recording: {e}") from None


def find(root: Path, what: str, unit: str = "") -> Recording:
    """The Recording in a file, or a new one of a command."""
    if what.endswith(".json") and (root / what).is_file():
        return load(root / what)
    return record(root, [what], unit)[0]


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


def error(message: str) -> SystemExit:
    return SystemExit(f"error: {message}")


def program(command: str, root: Path) -> str:
    word = shlex.split(command)[0]
    path = root / word if "/" in word else Path(shutil.which(word) or word)
    if not path.is_file():
        raise error(f"no program {word}")
    path = path.resolve()
    with path.open("rb") as f:
        if f.read(4) != b"\x7fELF":
            raise error(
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
        raise error(
            f"{tool} took more than {LONGEST} s. Counting is 50 to 200 times slower than running: use a smaller input"
        ) from None
    if p.returncode != 0:
        raise error(f"{tool} failed on this program\n{(p.stderr or p.stdout)[-2000:]}")
    return p.stdout


def _units(text: str, unit: str, command: str) -> int:
    n = count(text, unit)
    if not n:
        raise error(
            f"`{command}` printed no count of {unit}. Make it print one, as `{unit}=123` or `123 {unit}`"
        )
    return n


def _counted(command: str, root: Path, folder: Path, name: str) -> Profile:
    out = folder / name
    _output(
        ["valgrind", "--tool=callgrind", "--dump-instr=yes", "--cache-sim=yes", "--branch-sim=yes",
         "--LL=2097152,16,64", f"--callgrind-out-file={out}", *shlex.split(command)],
        root, "valgrind",
    )  # fmt: skip
    return profile.callgrind(out.read_text(errors="replace"), program(command, root))


def _sampled(command: str, root: Path, folder: Path, times: int) -> Counter[tuple[str, int]]:
    """Moments of time over `times` runs, in one recording since starting `perf` is slow."""
    data = str(folder / "perf")
    again = 'n=$1; shift; while [ $n -gt 0 ]; do "$@" >/dev/null || exit; n=$((n-1)); done'
    argv = ["sh", "-c", again, "sh", str(times), *shlex.split(command)]
    _output(["perf", "record", "-e", "cpu-clock", "-F", "5000", "-o", data, *argv], root, "perf")
    only = Path(program(command, root)).name[:15]  # the kernel keeps no more of a name
    fields = ["-F", "ip,sym,dso,dsoff", "--comm", only]
    return profile.samples(_output(["perf", "script", "-i", data, *fields], root, "perf"))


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


def _functions(p: Profile) -> list[Function]:
    """The program's functions that are called and hold at least 1% of the instructions."""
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
    return [
        Function(symbol=f, calls=calls[f], instructions=n, sites=p.sites[f].most_common(8))
        for f, n in inside.most_common()
        if LEAN.match(f) and 100 * n >= p.totals["Ir"]
    ]


def _readable_c(symbol: str) -> str:
    """A compiled name near its Lean name: `l_List_map___at___00main_spec__2` is `List_map in main`."""
    name = re.sub(r"^(l|lp_[A-Za-z0-9]+)_+", "", symbol).replace("___at___00", "._at_.")
    name = re.sub(r"(_spec__\d+)+(___redArg)?", "", name)
    return readable(name)


def symbols(path: str, root: Path) -> dict[str, int]:
    lines = [line.split() for line in _output(["nm", path], root, "nm").splitlines()]
    return {fields[2]: int(fields[0], 16) for fields in lines if len(fields) == 3}


def _unoptimized(path: str, root: Path) -> list[str]:
    """Helpers of `lean.h` so small that any optimizing compiler leaves no function of them."""
    return sorted(HELPERS & symbols(path, root).keys())


def _asserts(path: str) -> list[str]:
    return sorted({m.decode() for m in ASSERT.findall(Path(path).read_bytes())})


def shown(symbol: str) -> str:
    """The name to print for a symbol of the program or of Lean's runtime."""
    return _readable_c(symbol) if LEAN.match(symbol) else symbol or "(code without a name)"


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

    def rows(self, samples: Counter[tuple[str, int]]) -> list[Row]:
        columns = {
            "instructions": self.p.at,
            "misses": self.p.missed,
            "guesses": self.p.wrong,
            "samples": samples,
        }
        copied = self.copied()
        drops = sum(n for (_, callee), n in self.p.calls.items() if callee == DROP)
        shared = 2 * _atomic(self.p) > drops
        spent: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for column, weights in columns.items():
            for key, n in weights.items():
                chain = self.chain(key)
                symbol, host = chain[-1], self.host(chain)
                if key[0] == KERNEL:
                    spent["the kernel", "kernel"][column] += n
                elif MOVES.match(symbol) or (not symbol and LIBC.search(key[0])):
                    spent[MOVER, "copies"][column] += round(n * copied)
                    spent[MOVER, "moves"][column] += n - round(n * copied)
                else:
                    kind = _kind(chain) or ""
                    if shared and kind == "data" and any(COUNTING.match(name) for name in chain):
                        kind = "threads"
                    spent[host, kind][column] += n
        totals = {c: max(sum(w.values()), 1) for c, w in columns.items()}
        out: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for (place, cost), amounts in spent.items():
            small = all(n < SMALL * totals[c] for c, n in amounts.items())
            out[REST if small else shown(place), cost].update(amounts)
        return [Row(place=place, cost=cost, **n) for (place, cost), n in sorted(out.items())]

    def events(self) -> list[Event]:
        """Exact counts of calls, and for `nat` of lines of the generated C."""
        found: dict[str, Counter[str]] = defaultdict(Counter)
        for (caller, callee), n in self.p.calls.items():
            if ALLOCATE.match(callee) and not caller.startswith("lean_alloc"):
                found["data"][caller] += n
            if COPY.match(callee) and not COPY.match(caller):
                found["copies"][caller] += n
            if callee.startswith("lean_apply_") and not caller.startswith("lean_apply_"):
                found["abstractions"][caller] += n
        found["nat"] = self.nat_operations()
        found["threads"][""] = _atomic(self.p)
        out: list[Event] = []
        for cost, places in sorted(found.items()):
            merged: Counter[str] = Counter()
            for place, n in places.items():
                merged[REST if n < 0.01 * places.total() else shown(place)] += n
            out += [Event(place=f, cost=cost, times=n) for f, n in merged.most_common() if n]
        return out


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


def _timed(root: Path, commands: list[str], unit: str) -> dict[str, tuple[list[float], float, int]]:
    """Every command ROUNDS times or more, in random alternation, until even a short one adds up."""
    cpu: dict[str, list[float]] = {c: [] for c in commands}
    units: dict[str, set[int]] = {c: set() for c in commands}
    memory: dict[str, float] = {}
    for done, order in enumerate(orders(commands, MOST, secrets.randbits(32))):
        for c in order:
            if done >= ROUNDS and sum(cpu[c]) >= ENOUGH:
                continue
            m = measure(shlex.split(c), cwd=root, env=dict(os.environ), timeout=LONGEST)
            if m.exitcode != 0:
                raise error(f"`{c}` exited with {m.exitcode}\n{m.stderr[-1000:]}")
            cpu[c].append(m.cputime)
            memory[c] = max(m.memory, memory.get(c, 0))
            units[c].add(_units(m.stdout, unit, c) if unit else 0)
    for c, seen in units.items():
        if len(seen) > 1:
            raise error(f"`{c}` prints another count of {unit} each time")
    return {c: (cpu[c], memory[c], units[c].pop()) for c in commands}


def record(root: Path, commands: list[str], unit: str = "") -> list[Recording]:
    """Time the commands in turn, then count them at the same time, which timing can't share."""
    for tool in ("valgrind", "perf", "llvm-symbolizer"):
        if not shutil.which(tool):
            raise error(f"this needs {tool}; the flake of lean-perf brings every tool")
    programs = {c: program(c, root) for c in commands}
    timed = _timed(root, commands, unit)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        samples = {}
        for c in commands:
            times = math.ceil(ENOUGH / max(median(timed[c][0]).median, 1e-3))
            samples[c] = _sampled(c, root, folder, min(times, MOST))
        guessed = {c: _guessed(c, root) for c in commands}
        machines = {c: _machine(timed[c][1], folder) for c in commands}
        with ThreadPoolExecutor(min(len(commands), os.cpu_count() or 1)) as pool:
            counts = pool.map(
                lambda i: _counted(commands[i], root, folder, f"counts{i}"), range(len(commands))
            )
            profiles = dict(zip(commands, counts, strict=True))
    out = []
    for c in commands:
        p, (cpu, memory, units) = profiles[c], timed[c]
        reader = _Reader(p, samples[c])
        out.append(
            Recording(
                command=c, unit=unit, units=units, cpu=cpu, memory=memory,
                warnings=_warnings(programs[c], root, reader, cpu), rows=reader.rows(samples[c]),
                events=reader.events(), functions=_functions(p),
                counted_guesses=guessed[c], machine=machines[c],
            )
        )  # fmt: skip
    return out


def _warnings(path: str, root: Path, reader: _Reader, cpu: list[float]) -> list[str]:
    p, out = reader.p, []
    if asserts := _asserts(path):
        out.append(
            f"Lean's assertions are on ({asserts[0]}): compile with -O3 -DNDEBUG, as Lake does"
        )
    if helpers := _unoptimized(path, root):
        out.append(f"the C compiler did not optimize: {', '.join(helpers)} are still functions")
    interpreted = sum(n for key, n in p.at.items() if INTERPRETER.search(p.function[key]))
    if interpreted > 0.01 * p.totals["Ir"]:
        out.append(
            f"{interpreted / p.totals['Ir']:.0%} of the instructions run in Lean's interpreter"
        )
    if not any(len(place.chain) > 1 for place in reader.places.values()):
        out.append("no debug information: inlined code counts as its caller's own work, and Nat operations "
                   'are not counted. Build with moreLeancArgs = ["-g"], which changes no instruction')  # fmt: skip
    ordered = sorted(cpu)
    if (slow := ordered[4 * len(cpu) // 5 - 1]) > SPREAD * ordered[0]:
        out.append(f"noisy machine: runs took {ordered[0]:.3g} to {slow:.3g} s")
    return out
