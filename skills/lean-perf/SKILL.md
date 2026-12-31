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
  you time. `lean-perf compare` checks this. A proof that covers the change
  also counts.
- **The gain survives a second set of runs** taken after you chose the change,
  with old and new alternating, and its 95% interval excludes 1. One
  `lean-perf compare` is one such set.
- **The gain reaches the user.** It shows in the time of the whole program, on
  an input you did not tune on.
- **An explanation is checked where it would show.** If you say a value is no
  longer boxed, the compiler's output shows it: `lean-perf costs <Module>
  <function>` prints it. Without that, report the speedup and leave the cause
  open.
- **Every part of the final patch still pays.** Take each part out and compare
  again; drop the ones that change nothing.

Report what you tried and dropped too.

## When to stop

No tool can say that a program is as fast as it can be. Before you stop, know
where the remaining time goes, how far the program is from a floor you wrote,
and which other design you ruled out and why. Report those three.
[references/measuring.md](references/measuring.md) shows how to find them.

## The tool

Install with `uv tool install git+https://github.com/odysseus0/lean-perf`, and
run it in the Lake project.

**`lean-perf costs <Module>`** lists, for each function a loop runs, where five
costs of compiled Lean appear. The word at the left of a line is a section of
[references/lean-costs.md](references/lean-costs.md), which says what gets
around it. Add a function's name to read its IR.

- It shows where a cost is, not how much time it takes. A profiler shows which
  functions matter; a `copies` line inside a loop is worth a look first, since
  its cost grows with the data.
- It reads one module and follows no call into another. A copy it can't see is
  still possible: `dbgTraceIfShared` settles it at run time.

**`lean-perf spend`, `waits`, `growth`, `repeats`** each answer one question
about a compiled program: where the time goes, how much of it is waiting, what
each unit of input takes, and whether work is done twice. **`record`** measures once
for all of them, and **`survey`** runs them together. They report and don't judge.
They need Linux with valgrind, perf, gdb, llvm-symbolizer and a C compiler,
which the flake brings: `nix develop github:odysseus0/lean-perf`.

**`lean-perf layout <Module> "<Type>"`** prints how a type is stored: which
fields are erased, which sit in the object as scalars and at which byte, which
are pointers and to what, and the heap objects and bytes of one value.

- `Fin 3 = Nat` means that one field is left at run time and is stored in place
  of the structure.
- *at least* means that the rest depends on the value: the capacity of an
  array, the length of a string, a number too big for a word, the constructor
  that was used, or pointers past `--depth`.
- The totals assume that nothing is shared. A value that points to one object
  twice needs less.

**`lean-perf compare "<old command>" "<new command>"`** times the two in random
alternation. Keep the old binary: `cp .lake/build/bin/app /tmp/app-old`.

- `--counts states,depth` compares those `key=value` fields when the full
  output includes times. Exit code 1 means the two did different work. A
  program that prints nothing can't be checked: make it print a count.
- *inconclusive* means this run can't tell. Raise `--rounds`, or use an input
  that runs longer; process start-up hides a gain in a program of a few
  milliseconds.
- `--metric ns_per_item` compares a number the program prints. `--metric cpu`
  compares CPU time, which helps on a busy machine but hides waiting.
- Peak memory is printed too. A table made larger in advance can buy its speed
  there, so report both.

**`lean-perf run` and `check`** are for numbers you publish: experiments on
isolated cores with hardware counters, and a check that fails when a stated
number or a statement about compiled code stops being true. The
[example](https://github.com/odysseus0/lean-perf/tree/main/examples/silent-copy)
has one of each file they read, and the
[glossary](https://github.com/odysseus0/lean-perf/blob/main/docs/GLOSSARY.md)
their terms.

## References

- [references/lean-costs.md](references/lean-costs.md): where compiled Lean
  is slow today, how to see each cost, and what gets around it. It describes
  the December 2026 compiler, so trust the generated code over it.
- [references/measuring.md](references/measuring.md): which tool answers which
  question about a compiled program, and how to look for what is left to gain.
- [references/tooling.md](references/tooling.md): how to print each stage from
  Lean to assembly.
