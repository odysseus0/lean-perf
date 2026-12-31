"""Run a compiled Lean program under `perf` and callgrind, and join what they say.

Like `perf record`, this only measures; `report` and `redundancy` read the file. `perf` gives
the time and callgrind exact counts. What neither knows is Lean: most of its runtime is
inlined, so its cost hides in the functions of the program. The debug information says which
instruction came from which function of `lean.h`.
"""

from __future__ import annotations

import json
import math
import platform
import re
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from functools import cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from lean_perf import callgrind
from lean_perf.callgrind import KERNEL, Address, Counts
from lean_perf.ir import readable

HERE = Path(__file__).parent
FILE = Path("lean-perf.json")
HERTZ = 5000
# A program too short to give this many samples is run again, up to MOST times.
ENOUGH = 1500
MOST = 100
LONGEST = 600
# Rows below this share of everything are added up under one name.
SMALL = 1e-3
REST = "[other]"
# The processor's counters to use where the machine shows them; callgrind simulates both.
EVENTS = ("branch-misses", "cache-misses")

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
# Each Cost, by the functions of Lean's runtime that it is named after.
RUNTIME = {
    "copy": COPY,
    "mt": re.compile(
        r"^(lean_(inc_ref(_n)?_cold|mark_mt|is_mt|task_\w+|io_as_task\w*)|lean::mark_mt.*)$"
    ),
    "nat": re.compile(
        r"^(lean_(nat|int|big|cstr_to_nat)\w*|lean_u(int\d+|size)_(to|of)_(big_)?nat\w*"
        r"|lean_bool_to_nat|lean::mpz.*|.*(mpz|__gmp).*)$"
    ),
    "closure": re.compile(r"^(lean_apply_\w+|lean_closure\w*|lean_alloc_closure)$"),
    "box": re.compile(r"^lean_(un)?box_(uint64|usize|float|float32|uint32)$"),
    "alloc": re.compile(
        r"^(lean_(alloc|free|del)_\w+|lean_small_object\w*|lean::lean_del\w*.*"
        r"|_?mi_.*|malloc|free|calloc|realloc|cfree|operator (new|delete).*|_Z(nw|dl)\w*)$"
    ),
    "rc": re.compile(r"^lean_(inc|dec|is_exclusive)\w*$"),
}
DROP = "lean_dec_ref_cold"
FREE = re.compile(r"^(mi_free\w*|(lean::)?lean_del_core.*|lean_free_\w+)$")
NAT_CALL = re.compile(r"\blean_(?:(?:nat|int)_(?!dec_ref)\w+|u(?:int\d+|size)_(?:to|of)_nat)\(")
# Inside a cost these belong to it: `lean_nat_add` reads the tag of a Nat with `lean_unbox`.
NEUTRAL = {"lean_unbox", "lean_box", "lean_is_scalar", "lean_ptr_tag", "lean_dec", "lean_inc"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Row(_Model):
    """What one function spent itself on one Cost, or on its own work when `cost` is empty."""

    function: str
    cost: str
    samples: int = 0
    instructions: int = 0
    branch_misses: int = 0
    cache_misses: int = 0


class NatCount(_Model):
    function: str
    operations: int


class Call(_Model):
    """A function of the program that is called; `inclusive` counts what it calls too."""

    symbol: str
    calls: int
    inclusive: int
    # Where it is called from, with how often.
    sites: list[tuple[int, int]]


class Profile(_Model):
    command: list[str]
    # Profiles of two machines are not comparable.
    machine: str
    # For each column of `rows`, and for `nat` and `topdown`, the tool that gave it and if it is exact.
    sources: dict[str, str]
    # What this machine could not tell, and why.
    missing: dict[str, str]
    seconds: float
    # What makes the numbers mean less than they seem to.
    warnings: list[str]
    # Percentages by name, as `perf stat --topdown` gives them.
    topdown: dict[str, float]
    rows: list[Row]
    nat: list[NatCount]
    calls: list[Call]

    @property
    def instructions(self) -> int:
        return sum(r.instructions for r in self.rows)


def load(path: Path) -> Profile:
    if not path.is_file():
        raise error(f"no {path}: run `lean-perf record -- <program>` first")
    try:
        return Profile.model_validate_json(path.read_text())
    except ValidationError as e:
        raise error(f"{path} is not from this version of `lean-perf record`: {e}") from None


@cache
def cost_of(chain: tuple[str, ...]) -> str:
    """The Cost an instruction belongs to, from the functions it was inlined through."""
    fallback = ""
    for name in chain:
        cost = next((k for k, p in RUNTIME.items() if p.match(name)), "")
        if name in NEUTRAL:
            fallback = fallback or ("rc" if name in ("lean_inc", "lean_dec") else "")
            continue
        if cost:
            return cost
        if not name.startswith("lean_"):
            break
    return fallback


def error(message: str) -> SystemExit:
    return SystemExit(f"error: {message}")


def program(command: list[str], root: Path) -> str:
    word = command[0]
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


def _sampled(
    command: list[str], root: Path, folder: Path, event: str = "cpu-clock"
) -> tuple[Counter[Address], int]:
    """At which addresses `event` was seen, sampled HERTZ times a second, and over how many runs."""
    data = str(folder / "perf.data")
    # One recording of many runs, since starting `perf` takes longer than a short program.
    again = 'n=$1; shift; while [ $n -gt 0 ]; do "$@" >/dev/null || exit; n=$((n-1)); done'
    only = Path(program(command, root)).name[:15]  # the kernel keeps no more of a name

    def sample(runs: int) -> Counter[Address]:
        argv = ["sh", "-c", again, "sh", str(runs), *command]
        rate = ["-e", event, "-F", str(HERTZ)]
        _output(["perf", "record", *rate, "-o", data, "--", *argv], root, "perf")
        fields = ["-F", "ip,sym,dso,dsoff", "--comm", only]
        return callgrind.samples(_output(["perf", "script", "-i", data, *fields], root, "perf"))

    once = sample(1)
    runs = min(math.ceil(ENOUGH / max(once.total(), 1)), MOST)
    return (once, 1) if runs == 1 else (sample(runs), runs)


def _stat(command: list[str], root: Path, *options: str) -> dict[str, float]:
    """What `perf stat` counts, by event or metric, without what the machine doesn't support."""
    argv = ["perf", "stat", "-j", *options, "--", *command]
    p = subprocess.run(argv, cwd=root, capture_output=True, text=True, errors="replace")
    out: dict[str, float] = {}
    for line in p.stderr.splitlines() if p.returncode == 0 else []:
        if not line.startswith("{"):
            continue
        said = json.loads(line)
        for value, name in (("counter-value", "event"), ("metric-value", "metric-unit")):
            try:
                out[str(said[name]).strip()] = float(said[value])
            except KeyError, ValueError:
                continue
    return out


def _counted(command: list[str], root: Path, folder: Path, simulate: bool) -> Counts:
    out = folder / "callgrind.out"
    tool = ["valgrind", "--tool=callgrind", "--dump-instr=yes", f"--callgrind-out-file={out}"]
    if simulate:
        tool += ["--branch-sim=yes", "--cache-sim=yes", "--LL=2097152,16,64"]
    _output([*tool, *command], root, "valgrind")
    return callgrind.parse(out.read_text(errors="replace"), program(command, root))


def _circles(p: Counts) -> dict[str, str]:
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


def _calls(p: Counts) -> list[Call]:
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
        Call(symbol=f, calls=calls[f], inclusive=n, sites=p.sites[f].most_common(8))
        for f, n in inside.most_common()
        if LEAN.match(f) and 100 * n >= p.total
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
    """Names the Cost and the function of every address."""

    def __init__(self, p: Counts, places: dict[int, callgrind.Place]) -> None:
        self.p = p
        self.places = places

    def chain(self, key: tuple[str, int]) -> tuple[str, ...]:
        symbol = self.p.function.get(key, "")
        place = self.places.get(key[1]) if key[0] == self.p.program else None
        inline = place.chain if place else ()
        return (*inline[:-1], symbol or (inline[-1] if inline else ""))

    @staticmethod
    def host(chain: tuple[str, ...]) -> str:
        """The function of the program that the code was written in, or the symbol it is in."""
        return next((n for n in chain if LEAN.match(n)), chain[-1])

    def nat(self) -> list[NatCount]:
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
        merged: Counter[str] = Counter()
        for f, n in out.items():
            merged[REST if n < 0.01 * out.total() else shown(f)] += n
        return [NatCount(function=f, operations=n) for f, n in merged.most_common() if n]

    def rows(self, columns: dict[str, Counter[Address]]) -> list[Row]:
        """Each column says how much of one thing was seen at an address."""
        # The C library's memmove copies Lean objects, and also moves an array that grows.
        moves = Counter[bool]()
        for (caller, callee), n in self.p.inside.items():
            if MOVES.match(callee):
                moves[bool(COPY.match(caller))] += n
        copied = moves[True] / max(moves.total(), 1)
        shared = _mostly_shared(self.p)
        spent: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for column, weights in columns.items():
            for key, n in weights.items():
                chain = self.chain(key)
                if key[0] == KERNEL:
                    spent[KERNEL, ""][column] += n
                elif MOVES.match(chain[-1]) or (not chain[-1] and LIBC.search(key[0])):
                    spent["memmove", "copy"][column] += round(n * copied)
                    spent["memmove", ""][column] += n - round(n * copied)
                else:
                    cost = cost_of(chain)
                    if cost == "rc" and shared:
                        cost = "mt"
                    spent[self.host(chain), cost][column] += n
        totals = {c: max(sum(w.values()), 1) for c, w in columns.items()}
        out: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
        for (function, cost), amounts in spent.items():
            small = all(n < SMALL * totals[c] for c, n in amounts.items())
            out[REST if small else shown(function), cost].update(amounts)
        return [Row(function=f, cost=c, **n) for (f, c), n in sorted(out.items())]


def _mostly_shared(p: Counts) -> bool:
    """Are most references that go through `lean_dec_ref_cold` to objects that threads share?

    It is called for the last reference, and then frees the object, and for any
    reference to a shared one, and then counts atomically.
    """
    drops = sum(n for (_, callee), n in p.calls.items() if callee == DROP)
    freed = sum(
        n for (caller, callee), n in p.calls.items() if caller == DROP and FREE.match(callee)
    )
    return 2 * (drops - freed) > drops


def record(command: list[str], root: Path) -> Profile:
    for tool in ("perf", "valgrind", "llvm-symbolizer", "nm"):
        if not shutil.which(tool):
            raise error(f"this needs {tool}; the flake of lean-perf brings every tool")
    path = program(command, root)
    sources = {
        "samples": f"perf, time sampled at {HERTZ} Hz",
        "instructions": "callgrind, exact",
        "nat": "callgrind, exact, by line of the generated C",
    }
    missing: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        samples, runs = _sampled(command, root, Path(tmp))
        counters = _stat(command, root, "-e", ",".join(EVENTS))
        there = [e for e in EVENTS if any(name.startswith(e) for name in counters)]
        columns = {e.replace("-", "_"): _sampled(command, root, Path(tmp), e)[0] for e in there}
        p = _counted(command, root, Path(tmp), simulate=len(there) < len(EVENTS))
    for event in EVENTS:
        column = event.replace("-", "_")
        if event in there:
            sources[column] = "perf, the processor's counter, sampled"
        else:
            sources[column] = "callgrind, simulated"
            missing[event] = "this machine hides the processor's counter"
            columns[column] = getattr(p, column)
    topdown = _stat(command, root, "--topdown")
    if topdown:
        sources["topdown"] = "perf stat --topdown"
    else:
        missing["topdown"] = "perf stat --topdown does not work on this machine"
    columns |= {"samples": samples, "instructions": p.at}
    addresses = {a for found in columns.values() for ob, a in found if ob == path}
    places = callgrind.places(path, sorted(addresses))
    reader = _Reader(p, places)
    return Profile(
        command=command, machine=_machine(), sources=sources, missing=missing,
        seconds=samples.total() / HERTZ / runs, warnings=_warnings(path, root, p, places),
        topdown=topdown, rows=reader.rows(columns), nat=reader.nat(), calls=_calls(p),
    )  # fmt: skip


def _machine() -> str:
    info = Path("/proc/cpuinfo")
    text = info.read_text() if info.exists() else ""
    model = re.search(r"^model name\s*: (.*)$", text, re.MULTILINE)
    return model[1] if model else platform.machine()


def _warnings(path: str, root: Path, p: Counts, places: dict[int, callgrind.Place]) -> list[str]:
    out = []
    if asserts := sorted({m.decode() for m in ASSERT.findall(Path(path).read_bytes())}):
        out.append(
            f"Lean's assertions are on ({asserts[0]}): compile with -O3 -DNDEBUG, as Lake does"
        )
    if helpers := sorted(HELPERS & symbols(path, root).keys()):
        out.append(f"the C compiler did not optimize: {', '.join(helpers)} are still functions")
    interpreted = sum(n for key, n in p.at.items() if INTERPRETER.search(p.function[key]))
    if (share := interpreted / max(p.total, 1)) > 0.01:
        out.append(f"{share:.0%} of the instructions run in Lean's interpreter")
    if not any(len(place.chain) > 1 for place in places.values()):
        out.append(
            "no debug information, so inlined runtime code counts as its caller's own work and Nat "
            'operations are not counted. Build with moreLeancArgs = ["-g"], which changes no instruction'
        )
    return out
