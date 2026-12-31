# Design

## What must hold

The contract of `compare`, `run` and `check`. A change to the code must keep
these, and a change to one of these starts here.
[`tests/test_spec.py`](../tests/test_spec.py) checks each, in a section of the
same number.

1. **Counters.** `perf` opens the events an Experiment names and no others,
   at most four. How many a machine can count at once isn't known before the
   run: a cloud guest may have fewer, or none. So `check` warns when `perf`
   reports that a counter ran for less than the whole run, and an event it
   could not count is missing, never zero.
2. **Order.** Each round runs every variant once, in an order drawn afresh:
   every order is as likely as any other, whatever the last one was. Running
   the command again draws new orders. A Run records its seed, and that seed
   gives the same orders again.
3. **Idle.** A round starts only right after a one-second sample that found
   less than 0.1 cores busy and no other process above 0.02 cores. If none does
   in time, `run` stops. With `--unisolated` it records the load and measures
   anyway.
4. **Claims.** A Claim passes when its value is inside its band, ends
   included, and fails otherwise. The value is the one its kind defines
   (`Claim` in `models.py`), from the newest Run of its own Experiment. Every
   kind prints its interval, which does not decide; `order` also names the
   steps whose interval contains no change. A Claim with no Run is MISSING,
   which fails under `--strict`. So is a Witness with no output.
5. **Witnesses.** A Witness passes when the compiler output in its file matches
   its directives, and fails otherwise. The header above the output counts for
   nothing, and a line FileCheck would skip as unreadable is refused.
6. **Statistics.** The interval of a median is the 95% percentile bootstrap,
   and a time is per unit of work. For two versions that take the same time,
   the interval of their ratio leaves out 1 in at most 5% of comparisons, as
   long as one run's noise says nothing about the next one's.
7. **Same work.** `compare` fails when the two outputs, or the named counts,
   differ. When both commands print nothing it says that nothing was checked.
8. **Cores.** A Run's threads get different physical cores while there are
   enough, since two hardware threads of one core share its caches.
9. **Memory and CPU time.** Both are measured for the command alone, not for
   the tool that starts it. Peak memory too small to see is shown as *at
   most*, and is missing from a Run.

10. **Profiles.** The rows of a Profile add up to all that was recorded. Every
   column names its source, a simulated one is marked wherever it is shown, and
   what the machine could not measure is listed. `report` and `redundancy` never
   say that a program is good or bad ([`tests/test_profile.py`](../tests/test_profile.py)).

One FAIL makes `check` exit 1.

**What these leave open.**

- The idle check is for a round and not for each run in it. A sample takes a
  second, which would often be longer than the run. Load that starts in the
  middle of a round falls on variants in random order, and BenchExec records
  each run's CPU pressure.
- `check` reads the recorded Run and Witness. It doesn't compare the source
  hashes in them with the files, so it can't see that a source has changed
  since. `tests/test_files.py` compares them for the example's Witness.
- No test here reads a hardware counter, so the counts themselves are taken on
  trust from `perf`. To check a machine, run a program with a known answer on
  it: a pointer chase has one miss in flight, and independent loads have many.

To check the suite itself, break the code on purpose for one property and see
its test fail.

## `record` and `report` are `perf` for Lean

The reader is someone, often a model, who has a slow Lean program and needs to
find what to change, change it, and confirm that it helped. So the shape and the words
are those of [`perf`](https://man7.org/linux/man-pages/man1/perf-record.1.html):
`record` measures once, readers ask. We add only what knows Lean, and
leave the rest to tools that exist.

| Question | Who answers it |
|---|---|
| How much time do Lean's costs take, where they are inlined? | `report`. `perf` and `leanprof sample` go by function, so they charge it to the caller |
| How much `Nat` arithmetic is there? | `report`. leanprof counts only what goes to big numbers |
| Does a function get equal Lean objects again? | `redundancy`. We found no tool that reads them |
| Which line copies or allocates, and why? | [leanprof](https://github.com/lambdaclass/leanprof), exactly |
| What is the processor waiting for? | `perf stat --topdown`; `record` keeps its answer |
| Did a change help? | `compare` |

Checked against leanprof `fbf425d` in December 2026.

Earlier versions had `audit`, which said if a program was optimized, and then
`waits`, `growth` and `survey`. The first claimed more than anyone can know. The others
did what general tools do.

**Sources.** `record` asks `perf stat` what the machine counts. Where branch and cache misses
are counted, it samples them. Where they are hidden, as on most cloud machines, callgrind
simulates them, which doubles the time it needs. The Profile says which. Nobody
has yet run the counted path on a real machine with counters; the tests use
stand-ins for it.

**Departures from `perf`.** The file is JSON, so that `jq` can read it. A short
program is run many times, since one run gives too few samples. The
default file is `lean-perf.json`, to keep `perf.data` free.

**How a cost is found.**

- Most of Lean's runtime is inlined, so a profile by function can't show it.
  The debug information says which function of `lean.h` each instruction came
  from.
- The C compiler merges `Nat` arithmetic with the code around it, so much of
  it loses that mark. `record` therefore also counts how often each line of the
  generated C that asks for a `Nat` operation ran. In one program the marks
  showed 11% of the instructions where the real share was over half.
- A reference dropped by `lean_dec_ref_cold` that frees nothing was on an
  object shared between threads, and its count is atomic. When
  most drops are like that, reference counts go to `mt`.
- Functions that call each other in a circle each hold nearly all of the
  circle's work in callgrind's count. `calls` counts for such a function
  what it does itself and what it calls outside the circle.

## `costs` reads the compiler's IR

The IR is the last stage that keeps Lean's own names while boxing, allocation
and reference counts are already explicit. The C below it is a line-by-line
rendering with the names mangled. The compiler passes above it haven't placed
the reference counts yet, so a copy can't be seen there.

An update copies when something else still holds the object. `costs` follows
the IR's jumps and reports an update when the object, or a record it was read
out of, is named again on some path after the update. It says "copies" only
for that case, and follows updates through the module's own functions but not
into other modules. The other costs are single instructions.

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

## `compare` changes the environment's size on every run

Where a program's stack starts depends on the size of its environment and on
the path it was started by, and that alone
[can change its speed](https://doi.org/10.1145/1508244.1508275). An old and a
new binary have different paths, so the effect would be the same in every round
and look like the change. A variable of random length turns it into noise the
interval covers, as hyperfine does. `run` keeps the environment fixed and has
`pad` to test for the effect.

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

A Run records the frequency boost, the governor, whether hardware threads are on
and the memory of the machine, and `check` warns when boost was on. The tool
changes none of them, since that needs root and outlives the run.
[`rebench-denoise`](https://rebench.readthedocs.io/en/latest/denoise/) does it.
