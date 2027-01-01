# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added

- [Where compiled Lean is slow today](skills/lean-perf/references/lean-costs.md).
- [How to see it](skills/lean-perf/references/tooling.md) with `perf` and leanprof.
- What each compiler stage can catch, and its sign, on the skill's main page.
- Three costs: signed literals looked up on each use, array data that starts 24
  bytes in, and arrays filled twice.
- How to profile where `perf` is not installed, and how freeing the input gets
  into a timing.
- `#layout`, a Lean command that prints how a type is stored, in one file:
  `skills/lean-perf/references/Layout.lean`. It was `lean-perf layout`.
- A [case study](docs/lean-model-checker.md) with measured results.
- Measuring performance, for any language, in `skills/lean-perf/references/measuring.md`.
  The skill links to it and no longer states those rules itself.

### Changed

- The skill states what a result must satisfy and leaves the search to the agent.
- Renamed from perflab to lean-perf, and only about low-level work on Lean 4 programs.

### Removed

- The command-line tool: `costs`, `compare`, `build`, `run`, `report`, `check` and
  `witnesses`. [Existing tools](docs/DESIGN.md#use-the-tools-that-exist) do the same.
