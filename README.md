# lean-perf

An agent skill for low-level optimization of Lean 4 programs: the checks a
speedup must pass, the costs we found in compiled Lean, and how to see each one
with tools that already exist.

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

```sh
# Claude Code, Codex, Cursor, Antigravity, etc.
npx skills add odysseus0/lean-perf
```

Then ask your agent, in the project you want faster:

> Use the lean-perf skill to speed up `.lake/build/bin/bench large.txt`.
> The output must stay byte-identical. Stop after 10 attempts.

It uses `perf` on Linux, and [leanprof](https://github.com/lambdaclass/leanprof#install).

## What's in it

- **[Checks](skills/lean-perf/SKILL.md).** Same output, a gain that survives a second set of runs, and
  explanations confirmed in the compiler's own output. The search is left to the agent.
- **[Where compiled Lean is slow today](skills/lean-perf/references/lean-costs.md).** Data
  behind pointers, hidden copies, abstractions the compiler leaves in, `Nat`
  arithmetic, and threads that write to what they only read.
- **[How to see it](skills/lean-perf/references/tooling.md).** Where the time goes, with Lean's
  inlined runtime told apart from your code; what each compiler stage prints;
  whether a change helped.
- **[`#layout`](skills/lean-perf/references/Layout.lean).** One Lean file that prints how a type is
  stored, which we found no other tool for:

  ```
  Array Tally: pointer to 24 bytes + 8 per slot of capacity
    [i]  Tally  pointer to 24 bytes, tag 0
      counts    ByteArray  at 8: pointer to 24 bytes + 1 per byte of capacity
      distinct  Nat        at 16: boxed scalar below 2^63, else pointer to a big integer
  ```

There was a command-line tool here too. We [removed it](docs/DESIGN.md#use-the-tools-that-exist)
once we saw that `perf` and leanprof already do what it did.

## License

[MIT](LICENSE)
