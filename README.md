# lean-perf

Low-level optimization of Lean 4 programs with a coding agent: an agent skill
with the checks a speedup must pass and the costs we found in compiled Lean,
and a command-line tool that finds those costs in your code and times changes.

It comes from making one Lean program fast, below, and claims no more than that.

## Results

A model checker written in Lean 4, every version checked to find the same
1,827,936 states:

| Version | ns per state | Last-level misses per state |
|---|---:|---:|
| As first written, hash set presized | 748.6 | 14.2 |
| State packed into one 64-bit word | 312.7 | 9.6 |
| Hash set replaced by a flat array | 168.4 | 4.1 |
| Array read 64 bits at a time | 129.1 | 2.4 |
| Search and array proved correct | **97.2** | 4.3 |

With batching added, it is on par with safe Rust of the same design.
[The case study](docs/lean-model-checker.md) has the intervals, the
limits and the raw data. It is the only case study so far.

## Install

Requires Python 3.14+ (`uv` or `pipx`).

```sh
# CLI
uv tool install git+https://github.com/odysseus0/lean-perf
# or: pipx install git+https://github.com/odysseus0/lean-perf

# Agent skill (Claude Code, Codex, Cursor, Antigravity, etc.)
npx skills add odysseus0/lean-perf
```

Then ask your agent, in the project you want faster:

> Use the lean-perf skill to speed up `.lake/build/bin/bench large.txt`.
> The output must stay byte-identical. Stop after 10 attempts.

## Quickstart

The bundled example is a small Lean program that hides a costly copy. It needs
[Lean](https://lean-lang.org/install/) and takes about ten seconds.

```sh
git clone https://github.com/odysseus0/lean-perf && cd lean-perf/examples/silent-copy
lake build
lean-perf costs Tally
```

`costs` reads what the compiler produced and lists, function by function, the
costs you can't see in the source:

```
tallyEager  (loop)
  copy          ByteArray.set! updates field 0 of argument 1 while argument 1 is still in use, so it copies
  alloc         allocates Tally.mk when it cannot reuse the old one  x2
  nat           USize.toNat x1, Nat.add x1

tallyLate  (loop)
  alloc         allocates Tally.mk when it cannot reuse the old one  x2
  nat           USize.toNat x1, Nat.add x1
```

`tallyEager` updates its table before it knows whether to keep the result, so
it copies all 65,536 bytes on every step. `tallyLate` tests first. `compare`
runs the two in alternation and checks that they do the same work:

```sh
old=".lake/build/bin/tally eager 65536 100000"
new=".lake/build/bin/tally late 65536 100000"
lean-perf compare "$old" "$new" --counts distinct,sum
```

```
same work: distinct=7929, sum=100000 in every run
CPU time 155 ms -> 4.643 ms, peak memory at most 13.5 MB -> at most 13.5 MB (medians)
wall: 354.1 ms -> 15.72 ms, new/old 0.0444 (95% CI 0.0333 to 0.0706, 10 rounds): faster
```

`layout` shows how a type is stored, and how many pointers lead to its data:

```sh
lean-perf layout Tally "Array Tally"
```

```
Array Tally: pointer to 24 bytes + 8 per slot of capacity
  [i]  Tally  pointer to 24 bytes, tag 0
    counts    ByteArray  at 8: pointer to 24 bytes + 1 per byte of capacity
    distinct  Nat        at 16: boxed scalar below 2^63, else pointer to a big integer
```

Offsets count from the start of the object, whose first 8 bytes are its header.

`record` and `report` work like `perf record` and `perf report`, for Lean. Most
of Lean's runtime is inlined into your functions, so other profilers charge it
to your code. `report` tells it apart. On Linux:

```sh
nix develop github:odysseus0/lean-perf
lean-perf record -- .lake/build/bin/app large.txt
lean-perf report
lean-perf redundancy
```

`redundancy` shows which hot functions get arguments they have just had. Each
number names its source, and what a machine can't measure is listed as missing.
[Profiling](skills/lean-perf/references/profiling.md) goes from a slow program
to a faster one.

To keep a result checkable, write it down as a claim. The example's
[`claims.toml`](examples/silent-copy/claims.toml) says the first version is at
least ten times slower per step, and
[`witnesses.toml`](examples/silent-copy/witnesses.toml) says why, as a check on
the compiler's output:

```sh
lean-perf run update --rounds 5 --unisolated
lean-perf check
```

```
PASS    update counts: every run reports items=100000, distinct=7929, sum=100000
PASS    silent_copy: eager/late ns = 328 (95% CI 222 to 404), band 10 to 100000
PASS    witness table_still_held: tallyEager takes a second reference to the table right before writing it, ...
```

On Linux with `perf` and cgroups v2, drop `--unisolated` to run on isolated
cores with hardware counters.

## How it works

The skill tells the agent what a result must satisfy, gives it the facts we
found about Lean, and leaves the search to it.

- **Checks.** Same output, a gain that survives a second set of runs, and
  explanations confirmed in the compiler's own output.
- **Facts.** [Where compiled Lean is slow today](skills/lean-perf/references/lean-costs.md): data
  behind pointers, hidden copies, abstractions the compiler leaves in, `Nat`
  arithmetic, and threads that write to what they only read.
- **Tool.** `costs` shows where those are in your code, `layout` what a
  type takes in memory, `compare` whether a change helped, `record` and `report` where the time went, `run` and `check` keep a published number from going stale.

`costs` says where a cost is, not how much time it takes: most of what it lists
won't matter in your program. `report` says that, and
[leanprof](https://github.com/lambdaclass/leanprof) says why a value is copied.

## Why not ReBench or hyperfine?

If one of them already answers your question, keep it. Read on 2026-12-26:

| Tool | Better at | What `compare` adds for one change |
|---|---|---|
| [hyperfine](https://github.com/sharkdp/hyperfine) 2.0 | A quick look at any command, with hardware counters and exports | It runs all of the first command, then all of the second, so drift lands on one of them. It gives the change with no interval, and doesn't compare what the two print |
| [ReBench](https://github.com/smarr/ReBench) | A suite of many programs, resumed after a stop, on a machine it quiets for you | It can mix the order (`-s random`), but [leaves the statistics to you](https://github.com/smarr/ReBench#non-goals) |
| [criterion](https://criterion-rs.github.io/book/analysis.html) | One Rust function, down to nanoseconds | It compares with a run saved earlier, so drift since then counts as change |
| [Lean's own suite](https://github.com/leanprover/lean4/blob/master/tests/README.md) | Changes to Lean itself, tracked per commit | It averages repeats of one version. `compare --metric` reads the `measurement:` lines its benchmarks print |

None of these ideas is new here. `compare` puts three together: random
alternation, a check that both versions did the same work, and an interval on
the ratio. `run` is a layer over [BenchExec](https://github.com/sosy-lab/benchexec),
which does the isolation.

What none of them has is the part about Lean: `costs`, `layout`, and a check
that the compiler still emits what you said it does.

## What's in the box

| Path | Purpose |
|---|---|
| [`skills/lean-perf/`](skills/lean-perf/SKILL.md) | The skill, with [Lean's costs](skills/lean-perf/references/lean-costs.md) and [how to see each compiler stage](skills/lean-perf/references/tooling.md) |
| [`src/lean_perf/`](src/lean_perf/) | The command-line tool |
| [`examples/silent-copy/`](examples/silent-copy/) | The Lean program the quickstart uses |
| [`docs/`](docs/) | The [case study](docs/lean-model-checker.md), the [glossary](docs/GLOSSARY.md) and the [design](docs/DESIGN.md) |

## License

[MIT](LICENSE)
