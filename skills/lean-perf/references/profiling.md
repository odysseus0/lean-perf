# Profiling a compiled Lean program

`lean-perf record` and `lean-perf report` work like `perf record` and `perf report`:
measure once, then ask. What they add is Lean. Most of Lean's runtime is
inlined into your functions, so a general profiler charges reference counts and
`Nat` checks to your code. `report` tells them apart.

```sh
lean-perf record -- .lake/build/bin/app large.txt   # writes lean-perf.json
lean-perf report                                    # by cost, then by function
lean-perf report --cost nat                         # which functions do Nat arithmetic
lean-perf redundancy                                # which calls repeat their arguments
```

`-o` and `-i` name another file. It needs Linux.

## From a slow program to a faster one

1. **Build it so that it can be read.** Set `moreLeancArgs = ["-g"]` on the
   `lean_exe`. It adds names and changes no instruction. A bare `leanc` also
   needs `-O3 -DNDEBUG`. If a `WARNING` line comes up, fix that first.
2. **Find what to change.** `report` shows how much of the time each cost
   takes, and in which function.
3. **See it in the code.** `lean-perf costs <Module> <function>` prints where the
   compiler put that cost. [lean-costs.md](lean-costs.md) says why it is there and
   what gets around it. For a copy, `leanprof explain` names the reason.
4. **Check that the change helped.** `lean-perf compare "<old>" "<new>"` times
   the two and checks that they do the same work.

## Lean's costs

Each is named after the functions of Lean's runtime that do it.

| Cost | Runtime functions | What happens |
|---|---|---|
| `copy` | `lean_copy_*` | an array or string that something else still uses is copied before an update |
| `alloc` | `lean_alloc_*`, `lean_free_*` | an object on the heap is made or freed |
| `box` | `lean_box_*`, `lean_unbox_*` | a wide number, such as a `UInt64`, is put into an object or read from it |
| `rc` | `lean_inc*`, `lean_dec*` | a reference count changes |
| `mt` | `lean_mark_mt`, tasks | the same for an object that threads share, where each change is atomic |
| `closure` | `lean_apply_*` | a function is called through a value |
| `nat` | `lean_nat_*`, `lean_int_*` | a `Nat` or `Int` is checked for its size and computed |

## Standard terms in the output

- **Self**: time in the function's own instructions, without what it calls, as in
  a [flat profile](https://sourceware.org/binutils/docs/gprof/Flat-Profile.html).
- **Inclusive**: with [what it calls](https://valgrind.org/docs/manual/cl-manual.html).
- **Branch misses**, **Cache misses**: how the misses are spread over the program.
  A branch miss is a branch whose way the processor guessed wrong.
- **Top-down**: the share of the processor's slots that wait for memory, wait for
  instructions, are lost to wrong guesses, or do work
  ([`perf stat --topdown`](https://man7.org/linux/man-pages/man1/perf-stat.1.html)).

## Where a number comes from

`record` uses the best source that the machine has. The end of every report
names the source of each column and lists what is missing.

- With hardware counters, branch and cache misses are the processor's own. Most cloud
  machines hide the counters. There, callgrind simulates both, and a star marks
  the column. A real processor guesses better than the simulated one.
- Don't compare profiles of two machines, or a simulated column with a counted one.
- The row `nat` is the least it can be, since the C compiler mixes `Nat`
  arithmetic with the code around it. The number of `Nat` operations is exact.
- The compiler keeps one copy of identical small functions, so a line can name
  a function you never call, such as one of Lean's parser.

`redundancy` reads 2,000 calls in a row of each hot function and compares
arguments by content. It can't see repeats that are farther apart, or functions that the C
compiler merged into their caller. A build with `-g -fno-inline` shows those.

The file is plain JSON, for a question of your own:

```sh
jq -r '.rows[] | select(.cost == "rc") | [.instructions, .function] | @tsv' lean-perf.json
```

## What to use other tools for

| Question | Tool |
|---|---|
| Which line makes a copy or an allocation, and why? | [`leanprof run`](https://github.com/lambdaclass/leanprof) and `leanprof explain` |
| What do the processor's counters say? | `perf stat` |
| What changed between two versions? | `lean-perf compare`, `leanprof compare` |

## Is there more to gain?

No tool can answer this. A profile shows waste, not a better design. These help you judge:

- **Write a lower bound**: a second program that does only what you believe
  can't be avoided, such as the same reads on a table of the same size. Time both. The bound is
  only as good as your belief.
- **Question the data layout.** Model checkers that kept one bit for each case
  and worked on 64 at once became 5 to 60 times faster, from versions with no
  visible waste. If items differ in a few independent bits, those bits can
  index into one word and save most look-ups.
- **Try several input sizes.** A larger table made one loop faster and its
  small input 41% slower.
