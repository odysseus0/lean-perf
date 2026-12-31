# Glossary

The terms of the `lean-perf` tool, its files and its skill.

**Cost**:
Work that Lean's runtime does and the source doesn't show, named after the runtime functions that do it: `copy`, `alloc`, `box`, `rc`, `mt`, `closure`, `nat`. `lean-perf costs` finds them in compiled code, and [lean-costs.md](../skills/lean-perf/references/lean-costs.md) explains them.
_Avoid_: Issue, smell, bug, violation

**Experiment**:
A controlled comparison in `experiments.toml`: its variants (program, arguments, named factors), the counts that prove they did the same work, and the hardware events to read.
_Avoid_: Benchmark suite, config

**Run**:
The immutable raw record of one Experiment on one machine (`results/<machine>/<experiment>-*.json`), with the machine, the toolchain and the SHA-256 of the sources.
_Avoid_: Sample, execution, measurement, result file

**Claim**:
A sentence with a number in `claims.toml` (`ratio`, `value`, `order`, `level`, `each` or `source`) that a Run can prove wrong. A ratio names the one factor it times (`change`), or what it `compares` when the two differ in several.
_Avoid_: Assertion, metric check

**Witness**:
An excerpt of compiler output in `results/witnesses/<id>.txt`, declared in `witnesses.toml` with the FileCheck directives it must satisfy. It backs a statement about why code is fast or slow.
_Avoid_: Receipt, dump, snapshot
