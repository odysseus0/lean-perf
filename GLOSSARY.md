# Performance Engineering (`perflab`)

Ubiquitous language for controlled performance optimization, reproducible measurement, and falsifiable verification across the `perf-engineering` skill and `perflab` package.

## Context Map

- **Exploration**: maintains the living **Cost Model** (`perf/model.md`) and navigates the design space of code changes, hypotheses, and decisions as an append-only DAG of **Trials**.
- **Measurement**: executes controlled comparisons (Experiments) and records immutable raw Runs with machine, toolchain, and source provenance.
- **Verification**: gates performance and mechanism assertions (Claims and Witnesses) against measured Runs and captured compiler output.

### Relationships

- **Exploration → Measurement**: the Cost Model proposes the next crucial Trial, which triggers a quick or gated Run (`perflab quick` or `perflab run`) and records its commit SHA (and plain-text `.patch` on revert) alongside the Run ID; the resulting Run and Witness prune falsified hypotheses and update the Cost Model in place.
- **Measurement → Verification**: Claims evaluate statistical bands and invariants over an Experiment's Runs; Witnesses verify the compiler output emitted for the same sources.

## Language

### Exploration

**Cost Model**:
The living, in-place working model of where execution cost sits across bottleneck regimes (`perf/model.md`), holding the current breakdown against the Speed-of-Light bound, the ranked queue of planned Trials, and pointers to falsified hypotheses (Platt's Strong Inference).
_Avoid_: Roadmap, notes, backlog, scratchpad

**Trial**:
One node in the exploration DAG (`perf/ledger.jsonl`, plus a plain-text `perf/patches/<run_id>.patch` on revert or `--save-patch`), recording `parents`, `commit`, `hypothesis`, `decision` (`keep|revert|inconclusive`), and `learned`.
_Avoid_: Step, attempt, iteration, branch, ledger entry

### Measurement

**Experiment**:
A declarative controlled comparison in `experiments.toml` specifying variants (program, arguments, named factors), correctness oracle (command or invariant counts), and hardware performance events.
_Avoid_: Benchmark suite, config, table, figure

**Run**:
One immutable raw measurement record (`results/<machine>/<experiment>-*.json` for gated interleaved Experiments, or `perf/runs/<run_id>.json` for fast `perflab quick` screens) carrying machine, toolchain, and source SHA-256 provenance.
_Avoid_: Sample, execution, measurement, result file

### Verification

**Claim**:
A falsifiable quantitative assertion in `claims.toml` over an Experiment's Runs (`ratio`, `value`, `order`, `level`, `each`, or `source`), declaring single-factor isolation (`change`) or a whole-system contrast (`compares`).
_Avoid_: Assertion, metric check, band check

**Witness**:
Captured compiler, IR, C, or assembly output (`witnesses.toml` and `results/witnesses/<id>.txt`) verified by LLVM `FileCheck` directives against a pinned toolchain and source digest.
_Avoid_: Receipt, guard, dump, snapshot
