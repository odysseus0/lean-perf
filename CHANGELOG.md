# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- `lean-perf record` and `lean-perf report` work like `perf record` and `perf
  report` and tell the costs of Lean's runtime apart from the program's own
  code. `lean-perf redundancy` shows which hot functions get arguments they have just
  had. Each number names its source, and what the machine can't measure is listed.
  [Profiling](skills/lean-perf/references/profiling.md) says how to use them.
- [Where compiled Lean is slow today](skills/lean-perf/references/lean-costs.md), with the sizes
  measured in the case study.
- `lean-perf costs <Module>` lists, function by function, where the costs of
  compiled Lean appear in the compiler's output, and prints a function's IR.
- `lean-perf layout <Module> "<Type>"` prints how a type is stored: the place
  of each field, the pointers to its data, and the heap objects and bytes of a
  value. It runs `#layout`, a Lean command in `src/lean_perf/Layout.lean`.
- `lean-perf compare "<old>" "<new>"` runs two commands in random alternation,
  checks that they do the same work, and gives the ratio with its 95% interval.
- A Witness can name a Lean `module` and `functions` in place of a command.
- `lean-perf check --strict` also fails when a Claim or Witness is MISSING.
- A [case study](docs/lean-model-checker.md) with measured results.
- [What must hold](docs/DESIGN.md#what-must-hold) of a comparison, a Run, a
  Claim and a Witness, and `tests/test_spec.py`, which checks it.

- `compare` prints CPU time and peak memory beside the time, and `--metric cpu`
  judges by CPU time. A Claim can name `cpu` or `memory`.
- `--metric` and `--counts` read the `measurement: <name> <value>` lines that
  Lean core's own benchmarks print.
- A Run records the frequency boost, the governor, hardware threads, memory and
  the versions of lean-perf and BenchExec. `check` warns when boost was on.
- `check` prints a 95% interval for every kind of Claim, and names the steps of
  an `order` that are within noise.

### Changed

- `compare` and `run` draw new orders each time. Both used one fixed seed, so a
  second set of runs repeated the first one's order. `run --seed` repeats one.
- `compare` gives each run an environment of another size.
- The example is a Lean program with a hidden copy. It was a C program.
- The skill lives in `skills/lean-perf/`, so installing it copies three files
  and not the whole package. The glossary, design and case study are in `docs/`.
- The skill states what a result must satisfy and leaves the search to the
  agent. It used to prescribe a fixed loop, records and an order of fixes.
- Renamed from perflab to lean-perf: the command is `lean-perf`, the Python
  package `lean_perf` and the skill `lean-perf`. It is now only about low-level
  work on Lean 4 programs.
- `lean-perf run --unisolated` records the machine's load and measures anyway.
  It used to wait up to 10 minutes a round for an idle machine, which a laptop
  or a coding agent's own VM may never be.

- The costs are named after Lean's runtime: `copy`, `alloc`, `box`, `rc`, `mt`,
  `closure` and `nat`, in place of `copies`, `data`, `abstractions`, `threads`
  and `nat`.
- `lean-perf report`, which printed an Experiment's table, is now `lean-perf
  results`.

### Fixed

- Two commands that print nothing were reported as doing the same work.
- A Run with several threads could be put on two hardware threads of one core.
- A Witness could pass on words in its own header, such as the name of the
  function or the claim. Only the compiler output counts now.
- A misspelt FileCheck directive was skipped. It is now an error.
- A Claim could be judged by a Run of another Experiment whose name starts
  the same, as `update` and `update-late` do.
- One entry of an event set could name several events and pass the limit of
  four. An event name with a comma is now refused.

### Removed

- `init`, `quick`, `record` and `report --dag`, with their log under `perf/`.
  `compare` needs no stored runs, and git keeps the history.
- `section` in `experiments.toml` and `witnesses.toml`.
- `preflight`, the cost model file, the theory reference and the two example
  reports with invented numbers.
