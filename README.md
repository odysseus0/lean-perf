# perflab

Self-contained performance engineering skill and Python package (`perflab`)
covering the **Trials** that explore, the **Experiments** and **Runs** that
measure, and the **Claims** and **Witnesses** that verify; see [GLOSSARY.md](GLOSSARY.md). The
package is also laid out so a published benchmark artifact can earn the ACM
badges (Available, Functional, Reusable, Results Reproduced). The bundled toy
measures one Experiment: summing a 4096 by 4096 matrix of `int32` in row order
and in column order (`toy/sum.c`).

Each section below is one an artifact needs; the text in it is the toy's,
written as a model for yours. Sections that map to a badge say which.

## Install (no Nix required)

```sh
# 1. Install the CLI (Python 3.14+ via uv or pipx)
uv tool install git+https://github.com/odysseus0/perflab
# or: pipx install git+https://github.com/odysseus0/perflab

# 2. Install the agent skill (Claude Code, Codex, Cursor, Antigravity, etc.)
npx skills add odysseus0/perflab
```

## Quickstart: Exploration Loop

```
preflight ──▶ quick / record (repeat) ──▶ run / check ──▶ report --dag
```

```sh
perflab init
perflab preflight --oracle "pytest" --workload "tpc8" --observability "perf,ir,c" --bottleneck "memory-bound"
run_id=$(perflab quick --experiment tpc8 --oracle "pytest" -- ./bench)
perflab record --run "$run_id" --hypothesis "pack hot struct" --decision keep --learned "22% fewer LLC misses"
perflab report --dag
```

## Bundled Toy Artifact (Optional Nix; Functional, ~5 minutes)

For isolated Linux x86-64 hardware counters (`perf` + `benchexec`) and ACM badge
reproducibility, an optional Nix flake is included (on macOS or without `perf`,
pass `--unisolated` to `perflab run`):

```sh
nix develop                       # Python, uv, clang, perf
nix run .#perflab -- build        # every program, from source
nix run .#perflab -- run order --rounds 3
nix run .#perflab -- check
```

`build` compiles every program named in `experiments.toml`. One `run` of
three rounds takes under a minute and prints the rows of Plot 1;
`check` then prints one line per Claim and Witness:

```
PASS    order counts: every run reports items=16777216, sum=8380134720
PASS    order_gap: cols/rows ns = 10.9 (95% CI 10.2 to 11.6), band 3 to 30
PASS    order_misses: rising: rows 0.07, cols 1.02
PASS    witness vectorized_rows: At -O2, clang vectorizes the row-order loop ...
```

On a machine without perf or delegated cgroups (macOS included), add
`--unisolated` to `run`: no isolation and no counters, times only. Counter
Claims then print MISSING, and `check` warns that the Run was not isolated.

## From claims to commands (Results Reproduced)

[`experiments.toml`](experiments.toml) declares every Experiment: its
programs, arguments, rounds, the perf events it reads, and the output keys
that count its work. [`claims.toml`](claims.toml) states each Claim that
carries a number, the Experiment that measures it and the band it must fall
in: a ratio, a value, an order, a level, or each. `check` evaluates every
Claim against the newest Runs on this machine; Claims taken from other work
print SKIP, "not reproduced here".

A ratio Claim says what it isolates. `[factors]` in `experiments.toml`
describes each program as a vector of design choices, or as the program it
is built from plus the one choice that differs, and a variant adds what its
arguments choose. Each ratio Claim names its `change`, and a test fails
unless its two variants differ in exactly that factor, so no number is
credited to a change it does not isolate. A contrast of two wholes by
design (a tuned version against the fastest rival) names what it
`compares` instead.

| Experiment | Paper | Command |
|---|---|---|
| `order` | Plot 1 | `perflab run order` |
| witnesses | Plot 1, threats to validity | `perflab witnesses` |

`perflab run all` runs every Experiment. Runs land in
`results/<machine>/<experiment>-<time>.json`; `perflab report` prints each
Experiment from its newest file (`perflab report --dag` prints the Trial DAG),
`perflab check` prints the verdicts. Commit the Runs the paper cites under
`results/`.

## Witnesses: claims about compiler output

Some claims rest not on a timing but on what the compiler emits: here, that
clang vectorizes the row-order loop and not the column-order one, a
confound of Plot 1 (part of the gap is vectorization, not the cache).
[`witnesses.toml`](witnesses.toml) lists each Witness with the command
whose output is its evidence. `perflab witnesses` regenerates each one into
`results/witnesses/<id>.txt`, with a header naming the toolchain, each
source's SHA-256 and the command; `perflab check` runs the Witness's
FileCheck directives against it, so a toolchain change that breaks a
mechanism fails like a number out of its band. The directives are LLVM's
FileCheck language (`CHECK`, `CHECK-NEXT`, `CHECK-NOT`, `CHECK-LABEL`),
run by the `filecheck` Python port in the locked dependencies, so committed
Witnesses check without an LLVM build.

## Rules every variant follows

Variants are comparable only if they do the same work, so each keeps to
rules like these, after the identical-and-idiomatic rules of Are We Fast Yet
(Marr, Daloze and Mössenböck 2016):

- **Same work.** Every variant prints the same `items` and `sum`; the
  Experiment lists them as `counts`, and `perflab check` fails if any Run differs.
- **Same timer.** Each program times its own kernel and prints
  `ns_per_item`; process start, setup and printing are outside.
- **One change a variant.** Each variant differs from its baseline in one
  named respect (here, traversal order), and the comparison names it.
- **Same build.** One compiler, one optimisation level, no profile-guided
  or CPU-specific flags unless every variant gets them.

## Protocol

- **Executor.** Each gated Run goes through BenchExec's `RunExecutor` (Beyer,
  Löwe and Wendler 2019), in a container with `/` read-only, pinned to the
  last core (CPU 0 takes most interrupts on a cloud guest), or to the last
  `k` for a `k`-core variant, in its own cgroup v2. It records CPU time,
  wall time, peak memory and `pressure-cpu-some`, the time some task of the
  Run waited for a CPU. Every Run gets the same small environment (`PATH`,
  `HOME`, `LANG`). Runs go through a worker process that imports only
  BenchExec, in its own systemd scope with `Delegate=yes`, because a
  `RunExecutor` started from a process running thread pools can hang its
  child (BenchExec issue 656).
- **Idle machine.** Before each round the harness samples the whole machine
  for one second (busy and steal time, the load average, and every process
  using over 2 percent of a core) and starts only when nothing else is
  busy; otherwise it waits, and stops after `--idle-timeout` seconds. Every
  reading is in the Run file. A lock file keeps two Runs from overlapping.
- **Counters.** `perf stat -x,` inside the Run counts user-space events,
  at most four per set (`experiments.toml` refuses more), because a typical
  core exposes four general-purpose counters and a fifth makes perf
  multiplex them. Each Run records each event's live percentage, and
  `perflab check` warns on any below 100.
- **Order.** Randomized multiple interleaved rounds (Abedi and Brecht
  2017): each round runs every variant once, in an order drawn from a
  seeded numpy generator. The seed and every round's order are in the
  Run file.
- **Statistics.** Per variant, the median and its 95 percent bootstrap
  interval (`scipy.stats.bootstrap`, percentile method), beside the minimum
  and maximum. Each claimed ratio is a ratio of medians with its own
  bootstrap interval, following Kalibera and Jones (2013) and, for cloud
  machines, Laaber, Scheuner and Leitner (2019).
- **Correctness.** Every Run's counts are recorded and must agree, and
  `perflab check` fails any Experiment with a non-zero exit.

BenchExec's benchmark definitions and `table-generator` are not used: they
run every Run of one tool before the next, so variants are never
interleaved within a round, and they read no hardware counters.

## On other hardware

Claims are ratios, orders and levels wherever the paper allows, because
those carry to another machine: a Run reproduces the paper if every ratio
falls in its band and every order holds. Absolute times are the reference
machine's. The toy's gap depends on the last-level cache being smaller than
the 64 MB matrix and on the hardware prefetcher; a machine with a larger
cache narrows it.

## Requirements

- Nix with flakes; everything else comes from [`flake.nix`](flake.nix)
  (nixpkgs pinned in `flake.lock`).
- Linux with `perf_event_paranoid` at most 2 for the counters, and cgroup
  v2 with systemd for BenchExec (controllers `cpuset`, `cpu`, `memory`,
  `pids`). Root, or a user allowed to create delegated scopes.
- 1 GB of memory and one free core.

The reference machine: name it, with CPU, cores, memory, kernel and
whether its PMU is virtual. Each Run file records the CPU, kernel,
every toolchain's version and each source's SHA-256.

## Threats to validity

- **A shared host.** On a cloud VM other tenants change cache and memory
  bandwidth. Interleaving spreads periodic interference across variants,
  the intervals show the remaining spread, and each Run's
  `pressure-cpu-some` records the CPU contention it saw; interference
  through shared caches from other VMs is invisible to the guest.
- **Layout and environment.** Code and stack alignment can move a time by
  several percent (Mytkowicz et al. 2009). Give a variant `pad = <bytes>`
  to grow its environment and test whether a result survives.
- **Confounds the Witnesses show.** The row-order loop is also vectorized
  (Witness `vectorized_rows`), so the toy's gap is cache and SIMD together.
- **Toolchain drift.** The flake pins every tool; each Run file records
  their versions.

## Adding a variant or an experiment (Reusable)

1. Write the program so it takes its size on the command line, times its
   own kernel, and prints one line of `key=value` pairs with the work it
   did and its time per unit (every pair is recorded).
2. Add it under `[programs]` in `experiments.toml`: the argv that builds it
   (`{out}` is its path), and its sources.
3. Add it as a variant of an Experiment, or a new Experiment, and state
   what it should show in `claims.toml`. A Witness on compiler output goes
   in `witnesses.toml`, then run `perflab witnesses` and commit the file it
   writes.
4. Run `uv run pytest`: it checks that every Claim names a real Experiment,
   variant and metric, every Experiment is claimed, every source exists,
   and every committed Witness passes its directives.

## Layout

- `SKILL.md`, `GLOSSARY.md`, `references/`: agent skill instructions,
  canonical language, foundations, and SOTA tooling.
- `toy/`: the measured programs (replace with yours).
- `experiments.toml`, `claims.toml`, `witnesses.toml`: declarative
  Experiments, falsifiable Claims, and compiler-output Witnesses.
- `src/perflab/`: the `perflab` package; `tests/`: its tests; `results/`:
  raw Runs by machine and committed Witnesses.

The harness's own gate:
`uv run ruff format --check && uv run ruff check && uv check && uv run pytest`.

## Availability (Available)

Archive a tagged release with a DOI (Zenodo) and cite it in the paper;
give the licence here.

## References

- ACM. [Artifact Review and Badging](https://www.acm.org/publications/policies/artifact-review-and-badging-current), version 1.1, 2020. The badges this README is laid out by.
- Berger, E., Blackburn, S., Hauswirth, M. and Hicks, M. [SIGPLAN Empirical Evaluation Guidelines](https://www.sigplan.org/Resources/EmpiricalEvaluation/), 2018. The checklist a reviewer reads the Claims against.
- [PLDI 2026 research artifacts](https://pldi26.sigplan.org/track/pldi-2026-pldi-research-artifacts) and [POPL 2026 artifact evaluation](https://popl26.sigplan.org/track/POPL-2026-artifact-evaluation): what evaluators are asked to check.
- Beyer, D., Löwe, S. and Wendler, P. [Reliable Benchmarking: Requirements and Solutions](https://doi.org/10.1007/s10009-017-0469-y). STTT 21, 2019. BenchExec, the executor.
- Abedi, A. and Brecht, T. [Conducting Repeatable Experiments in Highly Variable Cloud Computing Environments](https://doi.org/10.1145/3030207.3030229). ICPE 2017. Randomized interleaved rounds.
- Mytkowicz, T., Diwan, A., Hauswirth, M. and Sweeney, P. F. [Producing Wrong Data Without Doing Anything Obviously Wrong!](https://doi.org/10.1145/1508244.1508275) ASPLOS 2009. Layout and environment bias.
- Kalibera, T. and Jones, R. [Rigorous Benchmarking in Reasonable Time](https://doi.org/10.1145/2464157.2464160). ISMM 2013. Ratios of two versions with intervals.
- Laaber, C., Scheuner, J. and Leitner, P. [Software Microbenchmarking in the Cloud. How Bad is it Really?](https://doi.org/10.1007/s10664-019-09681-1) EMSE 24, 2019.
- Marr, S., Daloze, B. and Mössenböck, H. [Cross-Language Compiler Benchmarking: Are We Fast Yet?](https://doi.org/10.1145/2989225.2989232) DLS 2016. Identical, idiomatic variants.
- Reinking, A., Xie, N., de Moura, L. and Leijen, D. [Perceus: Garbage Free Reference Counting with Reuse](https://doi.org/10.1145/3453483.3454032). PLDI 2021. An artifact of this form.
- Ni, N., Garza, N., Stinehour, J., Goppert, M., Friedman, M. and Witchel, E. [Arctic: A Practical Lock-Free Adaptive Radix Tree](https://www.usenix.org/conference/osdi26/presentation/ni). OSDI 2026. A Nix flake, one section per plot, archived raw Runs.
- LLVM. [FileCheck](https://llvm.org/docs/CommandGuide/FileCheck.html), the directive language of Witnesses.
