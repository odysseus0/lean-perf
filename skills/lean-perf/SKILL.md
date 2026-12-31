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
  you time. `leanprof measure-pair` checks this. A proof that covers the change
  also counts.
- **The gain survives a second set of runs** taken after you chose the change,
  with old and new alternating, and its 95% interval leaves out zero change. One
  `leanprof measure-pair` is one such set.
- **The gain reaches the user.** It shows in the time of the whole program, on
  an input you did not tune on.
- **An explanation is checked where it would show.** If you say a value is no
  longer boxed, the [compiler's output](references/tooling.md)
  shows it. Without that, report the speedup and leave the cause open.
- **Every part of the final patch still pays.** Take each part out and compare
  again; drop the ones that change nothing.

Report what you tried and dropped too.

## When to stop

No tool can say that a program is as fast as it can be. Before you stop, know
where the remaining time goes, how far the program is from a lower bound you wrote,
and which other design you ruled out and why. Report those three.
[references/tooling.md](references/tooling.md#where-the-time-goes) shows how to see the first.

## The tools

- [`perf`](references/tooling.md#where-the-time-goes): where the time goes, with
  Lean's runtime told apart from your code.
- [leanprof](https://github.com/lambdaclass/leanprof): which line copies or
  allocates, and why. It also [times two versions](references/tooling.md#whether-a-change-helped).
- [`#layout`](references/tooling.md#how-a-type-is-stored): how a type is stored,
  and how many pointers lead to its data.

## References

- [references/lean-costs.md](references/lean-costs.md): where compiled Lean
  is slow today, how to see each cost, and what gets around it. It describes
  the December 2026 compiler, so trust the generated code over it.
- [references/tooling.md](references/tooling.md): how to see where the time
  goes, how a type is stored and whether a change helped, and how to print each
  stage from Lean to assembly.
