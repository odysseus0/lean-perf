# Glossary

The terms of the `lean-perf` tool, its files and its skill.

**Cost**:
Work that Lean's runtime does and the source doesn't show, named after the runtime functions that do it: `copy`, `alloc`, `box`, `rc`, `mt`, `closure`, `nat`. `lean-perf costs` finds them in compiled code, `lean-perf report` in a Profile, and [lean-costs.md](../skills/lean-perf/references/lean-costs.md) explains them.
_Avoid_: Issue, smell, bug, violation

**Profile**:
What `lean-perf record` saw of one run (`lean-perf.json`): time, instructions and misses by function and Cost, and the source of each. Used as in `perf` and [gprof](https://sourceware.org/binutils/docs/gprof/Flat-Profile.html), as are self, inclusive, branch miss and cache miss.
_Avoid_: Recording, audit, survey, verdict

**Redundancy**:
Calls that get arguments the function has just had (`lean-perf redundancy`). The method is [value profiling](https://prg.is.titech.ac.jp/papers/pdf/wnasc2004.pdf), on the content of Lean objects.
_Avoid_: Repeats, duplicates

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
