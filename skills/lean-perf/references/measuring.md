# Measuring a compiled Lean program

Six small tools. Each answers one question in numbers and says what it can't
see. None says that a program is optimized: that depends on what the program is
for, and on versions nobody has written yet. You decide which question to ask next.

| Question | Tool |
|---|---|
| Where do the time and the instructions go? | `spend` |
| How far is the time from the least this machine needs for the same instructions, misses and wrong guesses? | `waits` |
| What is paid once, what does each unit take, and does that grow? | `growth` |
| Do hot functions get arguments they have just had? | `repeats` |
| How does it compare with another program, such as an older version or a floor? | `compare` |
| All but `compare`, on one measurement | `survey` |

## One measurement, many questions

Measuring is the slow part: counting runs the program 50 to 200 times slower.
`record` does it once and writes a file, and every tool but `compare` takes that file or
a command.

```sh
lean-perf record ".lake/build/bin/app small.txt" --unit rows -o small.json
lean-perf record ".lake/build/bin/app large.txt" --unit rows -o large.json
lean-perf spend large.json
lean-perf spend large.json --cost nat        # who asks for Nat arithmetic
lean-perf spend large.json --less small.json # without start-up
lean-perf waits large.json --less small.json
lean-perf growth small.json large.json
lean-perf repeats small.json
```

`lean-perf survey "<large>" "<small>" --unit rows` runs them together and keeps
both files in `survey/`.

- `--unit` is a word the program prints a count of, as `rows=120` or `120 rows`.
  It turns totals into amounts per unit. `growth` needs it.
- Build with `moreLeancArgs = ["-g"]` on the `lean_exe`. It adds names and
  changes no instruction. A bare `leanc` also needs `-O3 -DNDEBUG`.
- Read a `WARNING` line first. With assertions on, no other number means much.
- It needs Linux. A run of 0.2 to 1 s is best; a shorter one is repeated.

## The file

A Recording is plain JSON, so a question of your own needs no new measurement.

- `rows`: for each function (`place`) and `cost`, its `instructions`, `misses`,
  wrong `guesses` and time `samples`. They add up to the whole run. An empty `cost` is the
  function's own work, `moves` is memory moved but not copied, as when an array grows.
- `events`: how often a function asked for something: copies, allocations (`data`),
  closure calls (`abstractions`), Nat operations, atomic counts (`threads`).
- `functions`: how often each hot function is called, and what its calls hold.

```sh
jq '[.events[] | select(.cost == "data") | .times] | add' large.json
```

## Reading the answers

- **`spend`** uses the five [costs of compiled Lean](lean-costs.md), which say
  what gets around each. For the line and the reason of a copy or an allocation,
  use [leanprof](https://github.com/lambdaclass/leanprof).
- **Wrong guesses at a branch** cost time in ways no profile of functions shows. Computing
  both answers and selecting one, or sorting the cases first, avoids them. The count is
  simulated unless `waits` says *counted*, which needs a machine
  where `perf stat -e branch-misses` works; most virtual machines hide it.
- **Reads that wait for each other** show in `waits` as time far above the least.
  Computing a batch of addresses first lets the reads overlap.
- **A large fixed part** in `growth` can be a table larger than the input needs.
- **`repeats`** can't see functions that the C compiler merged into their caller.
  Build once more with `-g -fno-inline` and ask that program.
- **One of two equal functions.** The compiler keeps one copy of identical small
  functions, so a line can name one you never call, such as one of Lean's parser.

## Is there more to gain?

No tool can answer this. These help you to judge it:

- **Write a floor.** A second program that does only what you believe can't be
  avoided: the same reads on a table of the same size, the same bytes scanned.
  Let it do the same units and `compare` the two. The gap is what this design could still
  gain, and it is only as good as your belief.
- **Question the design, which the floor takes for granted.** Model checkers that kept one
  bit for each case and worked on 64 at once became 5 to 60 times faster, from
  versions with no visible waste. It need not be small for that: if items differ in a few
  independent bits, those bits can index into one word and save most look-ups.
- **Don't trust a high share.** One build with assertions on spent 87% of its
  time in lookups and looked finished.
- **Check the whole program on several sizes.** A larger table made one loop
  faster and its small input 41% slower.
