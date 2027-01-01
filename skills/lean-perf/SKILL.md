---
name: lean-perf
description: Low-level performance optimization of Lean 4 programs. Use when tuning a hot path in Lean, or explaining why a Lean program is slow.
---

# Lean performance

Make the program faster, and be able to show that it is faster and still
correct. How you search is yours to decide: what to try, in what order, and
how deep to look.

## What must hold

[Measuring performance](references/measuring.md) holds for any language: how to
set up the measurement, when a gain counts, and when to stop. Read it before
you time anything. In Lean, two of its rules have a tool:

- **The same work, timed in turns.** `leanprof measure-pair` alternates old and
  new and [fails when the outputs differ](references/tooling.md#whether-a-change-helped).
  One such run is one session.
- **The cause, checked where it would show.** If you say a value is no longer
  boxed, the [compiler's output](references/tooling.md) shows it.

Report what you tried and dropped too.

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
