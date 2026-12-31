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

10. **Audit.** `audit` says OPTIMIZED only when every check passed. A check
   that could not look is OPEN, and a wrong build ends the audit
   ([`tests/test_audit.py`](../tests/test_audit.py)).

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

## `audit` measures first and judges after

Optimizing is a search with no end. Whether a program still has waste of a known kind is
a question with an answer, so `audit` answers only that. It has two halves with
a file between them:

- **Measuring** (`gather`) runs the program under callgrind for exact counts,
  perf for time, and gdb for the arguments of hot functions, and writes the
  Evidence. Nothing in it depends on what the program is for.
- **Judging** (`judge`) is a function of the Evidence and `audit.toml`. New
  limits, reasons or checks need no new measurement, and the tests judge
  recorded Evidence with no Lean installed.

All that differs between programs is in `audit.toml`: the unit, the inputs, the
floor, the reasons, the limits, and commands of the project's own that read the
Evidence. If a rule needs to know what kind of program it judges, it
belongs there.

**Why not leanprof alone.** We ran
[leanprof](https://github.com/lambdaclass/leanprof) (`fbf425d`) on the planted
programs of [`Waste.lean`](../tests/lean/Waste.lean) on 2026-12-30. It counts
copies, allocations, closure calls and atomic reference counts exactly, with
the line and often the reason, so `audit` sends the reader there for the cause.
It doesn't show `Nat` arithmetic, repeated work, work that grows with the input,
or reads that wait for each other. Its `judge` compares two versions, so it
can't say that one is good enough. `audit` takes its own counts of the four
costs since they fall out of the run it needs anyway, on the
program as shipped; leanprof measures an instrumented build.

**How a cost is found.**

- Most of Lean's runtime is inlined, so a profile by function can't show it.
  The debug information says which function of `lean.h` each instruction came
  from.
- The C compiler merges `Nat` arithmetic with the code around it, so much of
  it loses that mark. `audit` therefore also counts how often each line of the generated C
  that asks for a `Nat` operation ran, and takes four instructions for each.
  Without this it saw 11% of the instructions where the real share was over half.
- A reference dropped by `lean_dec_ref_cold` that frees nothing was on an
  object shared between threads, and its count is atomic.

**Two thresholds for a cost**, time and instructions. Allocations took 7% of
the instructions and 3% of the time in a program that mostly waits for memory,
and `Nat` checks can hide behind the same misses the other way round.

**Wrong guesses at branches** have a check of their own, since `waiting` counts them
as part of the least time: a filter that lost 64% of its time to them passed
every other check but the floor. Callgrind simulates a simple predictor, and real ones do
better, so a low simulated count passes and a high one stays OPEN. Only the
processor's own counter can fail a program.

**Start-up is judged apart.** The cost of a unit is the difference between two
inputs, so a table far too large for its input would vanish from it. `startup`
shows that fixed time and asks for a reason; it can't tell waste from need.

**Limits.** 5% because a search may stop when the next gain is under that.
The least time of `waiting` assumes that nothing depends on anything else,
which no program reaches; 2.5 times it was chosen on the programs in
`tests/lean/audits` and one model checker, and it fails only when misses can
explain the gap.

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
