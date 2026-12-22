---
name: perf-engineering
description: Performance analysis, controlled optimization loops, and reproducible benchmark reports (including Lean 4). Use when diagnosing bottlenecks, tuning hot paths, or building causal perf reports.
---

# Performance Engineering

Use the `perflab` CLI and its six canonical terms ([GLOSSARY.md](GLOSSARY.md)): **Cost Model**, **Trial**, **Experiment**, **Run**, **Claim**, and **Witness**.

## 0. Preflight

First check that the target is worth optimizing. Profile what its user actually waits on, end to end, and compute the gain if the target took zero time. If that gain is small, stop and pick the largest share instead. A clear rival or a perfect oracle is no substitute: it is easy to spend days tuning a sub-component that turns out to be <10% of end-to-end wall time.

Check the four world assumptions before editing code ([references/foundations.md](references/foundations.md)):
1. **Sparse bottleneck dominance (Amdahl / Roofline):** 1–2 hardware resources dominate runtime *(if flat: refactor structurally before hot-loop tuning)*.
2. **Low-order interactions & white-box modeling:** Evaluate each Trial against its *mechanistic prediction* (counters, RAM, IR/C/asm) so enabling changes in deceptive valleys stay on track.
3. **Mechanistic observability:** Hardware counters and IR/C/asm Witnesses sit causally between code and wall time *(if absent: instrument first)*.
4. **Fast inner loop & cheap equivalence oracle ($p \models S$):** Maximize $\operatorname{VoI}/\text{second}$ (Howard VoI / Wald SPRT / multi-fidelity screening) across the *whole* Trial loop (build + oracle + quick screen). *(If any part takes minutes or lacks a timeout: build a fast, regime-representative proxy—smaller scale or bounded work—and speed up the oracle before optimizing.)*
5. **Generalization split & stopping budget:** When optimizing a general library/compiler, stratify the **train** workloads across distinct bottleneck regimes, freeze a **held-out** set (untouched until section 3), and fix a **budget / stopping rule** (max Trials or wall-clock, target bar, or diminishing-returns cutoff).

**Done when:** `perflab preflight --oracle ... --workload ... --observability ... --bottleneck ... --heldout ... --budget ...` writes `perf/preflight.json`.

## 1. Exploration & Verification Sources of Record

Keep five `perflab`-owned Sources of Record; regenerate all tables and reports on demand:
- **Cost Model (`perf/model.md`):** Living, in-place bottleneck breakdown vs. Speed-of-Light, ranked queue of planned Trials, and pointers to falsified hypotheses (updated after each Trial; git tracks its history).
- **Trial (`perf/ledger.jsonl` + `perf/patches/<run_id>.patch`):** `perflab record` appends the Trial (`parents`, `commit`, `hypothesis`, `decision`, `learned`) and saves a plain-text `.patch` on `revert` (or `--save-patch`), keeping `main` free to squash or rebase with zero hidden `.git/` state.
- **Experiment (`experiments.toml`):** Declarative controlled comparison of variants (program, args, named factors), correctness oracle (command or invariant counts), and perf events.
- **Run (`perf/runs/<run_id>.json` or `results/<machine>/<experiment>-*.json`):** Immutable raw record (idempotent cache hit on clean `(commit, experiment, tier)` in `perflab quick` unless `--force`).
- **Claim (`claims.toml`) & Witness (`witnesses.toml`, `results/witnesses/<id>.txt`):** Falsifiable quantitative bands over Runs plus LLVM `FileCheck` compiler/IR/C/asm Witnesses.

## 2. Two-Tier Scientific Loop

1. **Baseline & Top-Down split:** Run `perflab quick --experiment <e> --oracle <o> -- <cmd>` with hardware counters (Yasin Top-Down / Gregg USE). **Done when:** baseline `run_id` exists in `perf/runs/`.
2. **Falsifiable hypothesis (Platt's Strong Inference):** Pick the highest-VoI lever against the current Speed-of-Light gap in `perf/model.md` (prefer structural/representation wins over small local tweaks); state the exact mechanism and predicted counter shift before editing, targeting generalistic fixes.
3. **Lower-layer confirmation:** Inspect the highest representation where the phenomenon becomes explicit ([references/tooling.md](references/tooling.md)) to confirm the defect exists.
4. **One controlled edit & VoI-ranked Run:**
   - **Quick screen (`perflab quick`):** Screen on low-noise proxies (small workload, instruction/cache counters, IR Witness) and few runs whenever the effect clearly exceeds the noise.
   - **Gated Experiment (`perflab run <experiment|all>`):** Full isolated interleaved Kalibera & Jones rounds, bootstrap CIs, and link-order checks when the effect sits near the noise floor or at publication.
   - **Parallel orthogonal Trials:** When fanning out disjoint bottlenecks across worktrees, serialize timing runs (atomic lock) so CPU contention never corrupts measurements, and merge winners asynchronously without a fan-in barrier.
   - **Done when:** `perflab quick --oracle <o> ...` exits 0 and writes `perf/runs/<run_id>.json`.
5. **Record, lock & update Cost Model:** Run `perflab record` for every keep and revert, add a `FileCheck` Witness to `witnesses.toml` on `keep`, and reconcile `perf/model.md` in place (prune falsified hypotheses, update the bottleneck breakdown, re-rank planned Trials). **Done when:** `perf/ledger.jsonl`, `perf/model.md`, and (on revert) `perf/patches/<run_id>.patch` are updated.

**Anti-cheat invariants:** Never weaken the equivalence oracle, drop a slow workload from `heldout`, or keep a rung whose LOO ablation sits within measurement noise.

## 3. Report Projection

1. Project the winning path into a **bottleneck-ordered Causal Ladder** (`baseline → s₁ → … → final`), stating that each rung measures conditional gain given prior rungs.
2. Run **Leave-One-Out (LOO) ablations** (`final \ {sᵢ}` vs. `final`); cut any change that no longer moves cost.
3. Run `perflab run all` and `perflab witnesses` on the final ladder, LOO rungs, **held-out workloads** (from `preflight.json`), and layout-perturbed variants (`Variant.pad` for cost-model / trade-off changes), then verify `claims.toml` and `witnesses.toml`. **Done when:** `perflab report`, `perflab report --dag`, and `perflab check` pass cleanly.

## Appendices (Load on Demand)
- [GLOSSARY.md](GLOSSARY.md) — Three Bounded Contexts and six canonical terms (`Cost Model`, `Trial`, `Experiment`, `Run`, `Claim`, `Witness`).
- [examples/model.md](examples/model.md) & [examples/causal-ladder.md](examples/causal-ladder.md) — Sample layouts for `perf/model.md` and the final Causal Ladder + LOO report.
- [references/tooling.md](references/tooling.md) — Descriptive representation layers (LCNF → Lean IR → C → LLVM/asm → PMU), verified Lean `v4.36.0` trace classes, and SOTA tools.
- [references/foundations.md](references/foundations.md) — Zave & Jackson $W, S \vdash R$ refinement chain, Speed-of-Light lower bound, VoI/SPRT math, and canonical papers.
