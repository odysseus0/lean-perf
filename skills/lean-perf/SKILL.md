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

## Look before you tune

Once you know the hot loop, read what the compiler made of it, from the top
of this table down. Go to the next stage only if this one looks clean and the
loop is still slow. [tooling.md](references/tooling.md) has the command for
each stage.

| Stage | Catches | Sign in the hot loop |
|---|---|---|
| Source | [an array filled twice](references/lean-costs.md#a-new-array-is-filled-before-you-fill-it) | `replicate`, then a write to every slot |
| IR | [records and wide numbers on the heap](references/lean-costs.md#data-lives-behind-pointers) | `ctor`, `proj`, `box`, `unbox` |
| IR | [a constant looked up on each use](references/lean-costs.md#some-constants-are-looked-up-on-each-use) | a name ending in `_closed_0` where you wrote a number |
| IR | [`Nat` arithmetic](references/lean-costs.md#the-default-number-type-is-not-a-machine-integer) | `Nat.add`, `Nat.decLt` |
| IR | [a function that was not specialised](references/lean-costs.md#abstractions-cost-whatever-the-compiler-fails-to-remove) | `ap` |
| IR | [a hidden copy](references/lean-costs.md#whether-an-update-copies-is-invisible) | `inc x` before an update of `x` |
| Assembly | sums that could go two or more at a time | `add` where you expect `paddq` or `vpaddq` |
| Timing only | [wide reads that cross cache lines](references/lean-costs.md#array-data-starts-24-bytes-in) | the loop gets faster when the data moves by 8 bytes |

To list the signs in the IR of one hot function, here `step`, and of the loops
the compiler split off from it:

```sh
lake lean Foo.lean -- -Dtrace.compiler.ir.result=true |
  awk -v f=step '/^ *def /{name=$2; on=index(name, f) && !/_boxed|_closed_[0-9]+ :/}
    on && /:= ([^ ]*_closed_[0-9]+;|(ctor|proj|box|unbox|ap|Nat)[^a-z])/{print name ": " $0}'
```

A sign in code that runs once costs nothing, so start from where the time goes.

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
