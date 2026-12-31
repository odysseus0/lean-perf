# Is it optimized well enough?

Making a program fast is an open search. Checking whether it is done is not:
this page is the checklist, and `lean-perf audit` runs it.

## The steps

1. **Build it so that it can be read.** Set `moreLeancArgs = ["-g"]` on the
   `lean_exe`. That adds names and changes no instruction. Make the program
   print how many units of work it did.
2. **Fill in the template.** Copy [assets/audit.toml](../assets/audit.toml) into
   the project. The unit and two inputs are enough to start.
3. **Run `lean-perf audit`** on Linux, with nothing else running. It takes
   under a minute on small inputs, prints one line for each check, and writes what it
   measured to `audit.json`.
4. **Fix each FAIL**, by the table below, and run it again.
5. **Close each OPEN.** An OPEN check has not been answered, so it never counts
   as a pass. `lean-perf audit --again` judges the same measurements after you
   edit the template.
6. **Stop at OPTIMIZED**, exit code 0. Commit `audit.toml`.

## The checks

| Check | What it asks | When it fails |
|---|---|---|
| `measurement` | Is this the optimized build, with assertions off, doing the same work each time? | Fix this first: no other number means anything. A bare `leanc` needs `-O3 -DNDEBUG`; Lake passes them |
| `copies`, `data`, `abstractions`, `nat`, `threads` | How much goes to each [cost of Lean](lean-costs.md)? | Read that section. For all but `nat`, [`leanprof run --allocs --counters --frees`](https://github.com/lambdaclass/leanprof) names the line, and `leanprof explain` the reason for a copy |
| `startup` | How much of the run is fixed, whatever the input? The other checks look at one more unit and leave this out | Size tables to the input, or give the reason under `startup` in `[needed]` |
| `scaling` | Does one more unit cost the same on a larger input? | Look for a copy, a list searched from the start, or a loop inside the loop |
| `repeats` | Does a hot function get inputs it has just had? | Keep the result, or compute it once outside the loop |
| `guesses` | Does the processor often guess a branch wrong? | Compute both answers and select one, always write and move on only if it counts, or sort the cases first. Without a hardware counter, as in most virtual machines, a high count is simulated and stays OPEN |
| `waiting` | Is the time near what its instructions and cache misses need? | Compute a batch of addresses first, then read them together |
| `floor` | How far is it from the part that no version can avoid? | The gap has a name in one of the other checks or in `left` |
| `left` | What does all the other time go to? | Remove it, or write down why it must be there |

## The two that need you

**The floor.** Write a second program that does only what can't be avoided: the
same reads on a table of the same size, the same bytes scanned, the same
arithmetic. Time it with the tricks you would allow the real one, such as
batches, since they lower the floor. A floor that is too slow makes any program pass, so
get it reviewed like a test.

**What is left.** A high share for the part that must be there proves nothing.
One build with assertions on spent 87% of its time in lookups and looked
finished. So give each function a reason in numbers, such as instructions for
each unit, and not "it is the main loop".

## What it can't see

- **A better algorithm or data layout.** OPTIMIZED means that this one is carried
  out well. Model checkers that kept one bit for each case and worked on 64 at once
  became 5 to 60 times faster, and the version before can pass every check. Ask
  first whether the work can be packed that way. It need not be small for that:
  if items differ in a few independent bits, those bits can index into one word
  and save most of the look-ups. Write the floor for the best layout you know.
- **What a faster loop costs elsewhere.** A larger table made one loop faster and
  its small input 41% slower overall. Time the whole program on small and large
  inputs with `lean-perf compare`, which also shows the peak memory.
- **Repeated work that is far apart.** It reads 2,000 calls in a row of each
  hot function. Without `calls`, it can't see functions that the C
  compiler merged into their caller, and says so.
- **Which of two equal functions it is.** The compiler keeps one copy of
  identical small functions, so a line can name a function you never call,
  such as one of Lean's parser.
- **Another machine.** Times and the least costs are this machine's.
- **Work outside the processor**, such as waiting for a disk or a network. It
  measures CPU time.
