# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- [Where compiled Lean is slow today](skills/lean-perf/references/lean-costs.md), with the sizes
  measured in the case study.
- `lean-perf compare <base> <new>` gives the ratio of two quick Runs with its
  95% interval, and calls it `lower`, `higher` or `inconclusive`.
- `lean-perf check --strict` also fails when a Claim or Witness is MISSING.
- A [case study](docs/lean-model-checker.md) with measured results.

### Changed

- The skill lives in `skills/lean-perf/`, so installing it copies three files
  and not the whole package. The glossary, design and case study are in `docs/`.
- The skill states what a result must satisfy and leaves the search to the
  agent. It used to prescribe a fixed loop, records and an order of fixes.
- Renamed from perflab to lean-perf: the command is `lean-perf`, the Python
  package `lean_perf` and the skill `lean-perf`. It is now only about low-level
  work on Lean 4 programs.
- `lean-perf quick` runs the command 5 times instead of once (`--rounds`), and
  `--timeout` covers all rounds together.
- `lean-perf run --unisolated` records the machine's load and measures anyway.
  It used to wait up to 10 minutes a round for an idle machine, which a laptop
  or a coding agent's own VM may never be.

### Removed

- `preflight`, the cost model file, the theory reference and the two example
  reports with invented numbers.

### Fixed

- The toy example's claim failed on machines where the gap is larger than 30
  times (46 on a GitHub runner). Its ceiling is now 1000.
- `lean-perf quick` reused a cached Run when the commit matched but the command
  had changed.
- `lean-perf quick` in a project with no commit printed a traceback; it now says
  to commit first.
