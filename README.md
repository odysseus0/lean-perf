# lean-perf

Low-level optimization of Lean 4 programs with a coding agent: an agent skill
with the checks a speedup must pass and the costs we found in compiled Lean,
and a command-line tool that measures and keeps the evidence.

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
[The case study](case-studies/lean-model-checker.md) has the intervals, the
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
> The output must stay byte-identical. Stop after 10 trials.

## Quickstart

The bundled example checks that the measuring tool works on your machine. It
is a small C program, so it needs a C compiler and no Lean, and takes about ten
seconds.

```sh
git clone https://github.com/odysseus0/lean-perf && cd lean-perf/examples/toy
lean-perf run order --rounds 5 --unisolated
lean-perf check
```

`check` tests each written claim against the measurements:

```
PASS    order counts: every run reports items=16777216, sum=8380134720
PASS    order_gap: cols/rows ns = 9 (95% CI 8.68 to 11), band 3 to 1000
MISSING order_misses: no llc for rows
PASS    witness vectorized_rows: At -O2, clang vectorizes the row-order loop and not the column-order one, ...
```

`order_misses` needs hardware counters. On Linux with `perf` and cgroups v2,
drop `--unisolated` to measure it.

For your own Lean program, compare two commits:

```sh
lean-perf init
base=$(lean-perf quick --experiment parse --oracle "make test" -- ./bench)
# edit, rebuild, commit
new=$(lean-perf quick --experiment parse --oracle "make test" -- ./bench)
lean-perf compare "$base" "$new"    # ratio, 95% interval, and lower / higher / inconclusive
lean-perf record --run "$new" --hypothesis "..." --decision keep --learned "..."
```

## How it works

The skill tells the agent what a result must satisfy, gives it the facts we
found about Lean, and leaves the search to it.

- **Checks.** Same output, a gain that survives a second set of runs, and
  explanations confirmed in the compiler's own output.
- **Facts.** [Where compiled Lean is slow today](references/lean-costs.md): data
  behind pointers, hidden copies, abstractions the compiler leaves in, `Nat`
  arithmetic, and threads that write to what they only read.
- **Tool.** `quick` and `compare` for a fast answer; `run` for interleaved
  rounds on isolated cores with hardware counters; `check`, which fails when a
  published number or a statement about compiled code stops being true.

If you only want to time two commands, use
[hyperfine](https://github.com/sharkdp/hyperfine). lean-perf is for when you
also need to know why one is faster, and to have that stay checkable.

## What's in the box

| Path | Purpose |
|---|---|
| [`SKILL.md`](SKILL.md) | What a result must satisfy |
| [`references/lean-costs.md`](references/lean-costs.md) | Where compiled Lean is slow today |
| [`references/tooling.md`](references/tooling.md) | How to see each stage from Lean to assembly |
| [`case-studies/`](case-studies/) | Measured results |
| [`examples/toy/`](examples/toy/) | The experiment the quickstart runs |
| [`GLOSSARY.md`](GLOSSARY.md) | The terms the tool uses |
| [`CHANGELOG.md`](CHANGELOG.md) | What changed |

## License

[MIT](LICENSE)
