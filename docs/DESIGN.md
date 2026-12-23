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
