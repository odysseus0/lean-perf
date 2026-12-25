# Design

## `costs` reads the compiler's IR

The IR is the last stage that keeps Lean's own names while boxing, allocation
and reference counts are already explicit. The C below it is a line-by-line
rendering with the names mangled. The compiler passes above it haven't placed
the reference counts yet, so a copy can't be seen there.

An update copies when something else still holds the object. `costs` follows
the IR's jumps and reports an update when the object, or a record it was read
out of, is named again on some path after the update. It says "copies" only
for that case, and follows updates through the module's own functions but not
into other modules. The other four costs are single instructions.

By default it lists what a loop repeats: functions on a call cycle, and what
they call. Lean compiles a loop to a recursive function, so that finds the
module's own loops. A closure that another module's loop runs shows only with
`--all`.

It gives no score and no advice. The IR doesn't say how often a branch runs or
how large the data is, so ranking the lines would be a guess, and the reader
has a profiler and a timer.

## `layout` asks the compiler and checks the runtime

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

`lean-perf layout` puts the module's import, `Layout.lean` and one `#layout`
line per type into a temporary file, and has Lake run it. The project gets no new
dependency. To use `#layout` in an editor, copy `Layout.lean` into the project.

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

**Not built: misses per operation.** `layout` gives the pointers an operation
must follow, so it gives a guess at its cache misses: about one for each object
it reaches, once the data is much larger than the last cache. To test the guess:

1. Take one operation, such as a lookup in an `Array` of structures, at a data
   size well past the last-level cache, in random order.
2. Write the expected misses from `layout` before running it.
3. Make it an Experiment, with `USize` indices into a `ByteArray` holding the
   same data as the second variant, and read last-level misses per operation.
4. Compare. A gap means prefetching, objects that share a cache line, or a
   pointer the count left out.

Step 3 needs hardware counters, which cloud machines usually hide, so it needs
bare hardware running Linux.

## `compare` holds nothing

It takes two commands, runs them in alternation and prints the answer. Slow
drift on a shared machine then falls on both. The user keeps the old binary. An
earlier version timed one command at a time, stored each result under its
commit and kept a log of attempts; git and the agent's own notes already do
that, and timing one after the other measured the drift too.

## `run` never checks out another commit

Every variant in `experiments.toml` builds from the current tree. Building old
commits in temporary worktrees throws away `.lake/build`, breaks when the build
script has changed, and fails for a reader who has a release without history.

## Isolation is optional

`run` uses BenchExec, `perf` and an idle check where Linux allows it.
`--unisolated` records the load and measures anyway, because a laptop or an
agent's cloud machine may never be idle, and `check` prints a warning for it.
