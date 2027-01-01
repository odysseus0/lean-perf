# Design

## Use the tools that exist

Until 2026-12-31 this was also a command-line tool. We ran each command and an
existing tool on the same programs, and removed every command that found nothing
the other missed.

| Removed | Use instead | What the test showed |
|---|---|---|
| `record`, `report`: time by function, with Lean's runtime apart | `perf report -s sym,srcline` | The same split, on a build with `-g`: every inlined runtime function has its lines in `lean.h` |
| `costs`: copies, boxes and allocations in the compiler's output | leanprof, `perf` | On the case study's hidden copy both find it, and leanprof also gives the line and a fix. On our own test file it named a copy that `costs` left out of its default list. The boxes, counts and `Nat` checks that only `costs` listed show in `perf` with the time they take |
| `compare`: two commands timed in alternation | `leanprof measure-pair` | On two versions of a model checker, 47% less time, with an interval, and it checks that the output is the same |
| `run`, `check`, `witnesses`: published numbers that fail when they go stale | Your own benchmark's harness | Nothing used them but their own example. The case study has its own |

Known gaps, none worth a tool:

- `leanprof explain --static` at `fbf425d` doesn't know `ByteArray.usetUInt64LE`. `leanprof run`
  does count its copies.
- `measure-pair` compares the whole output, or skips whole lines. Strip a time
  that is printed beside a result with a small wrapper script.
- It doesn't report peak memory. `leanprof stat` does.

Before you add a tool here, run the existing ones on the same question.

## `#layout` asks the compiler and checks the runtime

`Layout.lean` defines the Lean command `#layout T`. It calls the functions the
compiler itself uses to place fields (`getCtorLayout`, `toImpureType`,
`hasTrivialImpureStructure?`), so a rule that changes in the compiler changes
here too. The compiler doesn't state the size of an object's header, of a box
or of an empty array. Those few numbers are copied from `lean.h`, and are the
part most likely to go stale. The test therefore compares the command with the
C runtime and not with our reading of the source.

It is checked on Lean 4.37.1, and prints the same on 4.38.0-rc2. The compiler
functions are not a stable interface. When one is renamed, the command stops
with an error.

It is one Lean file, read together with the module it asks about, so the project
gets no new dependency. To use `#layout` in an editor, copy `Layout.lean` into the project.

It gives no size where the value decides it: `Array`, `String`, `ByteArray`,
`FloatArray`, closures, and a `Nat` or `Int` too big for a word. It prints the
fixed part and what each element adds. It leaves out the memory a task holds
while it runs, and the allocator's own overhead.

**Why here.** We found nothing that prints this (searched 2026-12-25). Lean
4.37.1 has no such command or option. It was
[asked for in 2024](https://leanprover-community.github.io/archive/stream/270676-lean4/topic/Print.20memory.20representation.20for.20a.20structure.20type.3F.html),
and the answer was the FFI manual.
[lean-object-model](https://github.com/kim-em/lean-object-model) reads the same
compiler functions to derive FFI instances. leanprof says what a run did. It
supports Lean from 4.27, and would need a second version of this for the
releases before these functions existed in this form. If the command proves
useful, Lean core is the better home, since it can change the command together
with the layout.

**Not built: misses per operation.** `#layout` gives the pointers an operation
must follow, so it gives a guess at its cache misses: about one for each object
it reaches, once the data is much larger than the last cache. To test the guess:

1. Take one operation, such as a lookup in an `Array` of structures, at a data
   size well past the last-level cache, in random order.
2. Write the expected misses from `#layout` before running it.
3. Time it against a second version with `USize` indices into a `ByteArray` holding the
   same data, and read last-level misses per operation.
4. Compare. A gap means prefetching, objects that share a cache line, or a
   pointer the count left out.

Step 3 needs basic hardware counters under Linux. Many virtual machines offer
them: `perf stat -e cache-misses true` says whether yours does.
