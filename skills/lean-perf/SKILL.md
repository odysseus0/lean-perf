---
name: lean-perf
description: Low-level performance optimization of Lean 4 programs. Use when tuning a hot path in Lean, or explaining why a Lean program is slow.
---

# Lean performance

Make the program faster, and be able to show that it is faster and still
correct. How you search is yours to decide: what to try, in what order, and
how deep to look.

## What must hold

A change counts only when all of these are true.

- **It does the same work.** The output, or a count that would expose skipped
  work such as the number of states found, matches the original on every run
  you time. A proof that covers the change also counts.
- **The gain survives a second set of runs** taken after you chose the change,
  with old and new alternating, and its 95% interval excludes 1.
- **The gain reaches the user.** It shows in the time of the whole program, on
  an input you did not tune on.
- **An explanation is checked where it would show.** If you say a value is no
  longer boxed, the generated C shows it. Without that, report the speedup and
  leave the cause open.
- **Every part of the final patch still pays.** Take each part out and measure
  again; drop the ones that change nothing.

Report what you tried and dropped too.

## What is here

- [references/lean-costs.md](references/lean-costs.md): where compiled Lean
  is slow today, how to see each cost, and what gets around it. It describes
  the December 2026 compiler, so trust the generated code over it.
- [references/tooling.md](references/tooling.md): how to print each stage from
  Lean to assembly.
- `lean-perf --help`: the measuring tool, installed with
  `uv tool install git+https://github.com/odysseus0/lean-perf`. `quick` and `compare`
  give a ratio with its interval, `run` a careful experiment with hardware
  counters, and `check` fails when a stated number or a statement about
  compiler output stops being true. Its [README](https://github.com/odysseus0/lean-perf)
  has the commands and its
  [glossary](https://github.com/odysseus0/lean-perf/blob/main/docs/GLOSSARY.md) the terms.
