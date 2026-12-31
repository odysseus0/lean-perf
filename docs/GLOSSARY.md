# Glossary

The terms of the `lean-perf` tool, its files and its skill.

**Cost**:
One of the five ways compiled Lean is slower than its source suggests, each a section of [lean-costs.md](../skills/lean-perf/references/lean-costs.md) and a word in the output of `lean-perf costs`: `copies`, `data`, `abstractions`, `nat`, `threads`.
_Avoid_: Issue, smell, bug, violation

**Audit**:
The judgement whether a program is optimized well enough (`lean-perf audit`): the answers of a project in `audit.toml`, judged against the Evidence.
_Avoid_: Checker, score, benchmark

**Evidence**:
What one audit measured, in counts and seconds for each unit of work (`audit.json`). It says nothing of the kind of program, and every rule reads only it and `audit.toml`.
_Avoid_: Profile, report, intermediate representation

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
