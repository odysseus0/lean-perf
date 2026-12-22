# Foundations & Canonical References

## Marr Level 1: The Three Irreducible Ends

Given a specification $S$, a machine and workload $(M, W)$, and the space of equivalent implementations $P \models S$, performance engineering has only **three irreducible ends** (everything else—Step 0, Top-Down, VoI, Trials, Witnesses, ablations—is a means):

1. **Correctness ($p^* \models S$):** The final program satisfies the specification.
2. **Performance (Speed-of-Light / Roofline + Little's Law bound):** Drive work, data-movement, and latency amplification down toward the hardware's physical **Speed-of-Light (SOL)** lower bound:
   $$\text{Time} \ge \max\!\left(\frac{\text{Essential Work}}{\text{Peak Throughput}},\; \frac{\text{Essential Bytes Moved}}{\text{Peak Bandwidth}},\; \frac{\text{Random Accesses} \times \text{DRAM Latency}}{\text{Max MLP}}\right)$$
   - *Work amplification:* actual instructions / essential algorithmic work (boxing, RC `inc`/`dec`, closures).
   - *Data-movement amplification:* actual bytes moved / information-theoretic minimum state width.
   - *Latency / serialization amplification:* serialized stalls / minimum critical-path latency (unbatched MLP=1, cache-line bouncing).
3. **Justified minimalism:** Every kept complexity in $p^*$ is measurably load-bearing and causally explained—zero dead weight, zero superstition, zero unverified Claims.

## The Four Domain Assumptions & When They Break

1. **Sparse bottleneck dominance:** Most runtime sits on 1–2 concrete hardware resources. *Breaks on:* flat profiles ("datacenter tax" across hundreds of functions), where structural/architectural changes beat hot-loop tuning.
2. **Low-order interactions:** Optimizations are mostly additive or form shallow dependency chains. *Breaks on:* deceptive valleys where change A hurts alone until paired with change B—handled by white-box mechanistic evaluation and multi-step Trial DAGs.
3. **Mechanistic observability:** Hardware counters and IR/C/asm Witnesses act as low-noise causal mediators. *Breaks on:* opaque black-box services or uninstrumented drivers, forcing slower high-N end-to-end A/B testing.
4. **Cheap equivalence oracle & Value-of-Information (VoI) loop:** Correctness is cheap enough to check inside every iteration, and measurement effort is calibrated by:
   - **Howard (1966) Value of Information:** Pay for more measurement iff $\operatorname{VoI} = \mathbb{E}[\text{payoff with measurement}] - \mathbb{E}[\text{payoff without}] > \text{cost of waiting}$.
   - **Wald (1945) Sequential Probability Ratio Test (SPRT):** Test after every sample and stop once evidence crosses the `keep` or `revert` boundary, spending large $N$ only in the ambiguous noise band.
   - **Multi-Fidelity Screening:** Maximize $\operatorname{VoI} / \text{second}$ using cheap low-noise proxies (`perflab quick`) before promoting winners to gated Experiments (`perflab run`).

## Exploration as Model-Based Control

The Exploration loop is a closed model-based RL / Bayesian Experimental Design loop:
- **World model / belief state:** `Cost Model` (`perf/model.md` — current bottleneck breakdown vs. SOL, ranked hypotheses, falsified branches).
- **Policy:** Howard VoI (Level 1 objective: $\max \operatorname{VoI}/\text{s}$) executed via Platt's Strong Inference (Level 2: pick the crucial edit discriminating competing hypotheses).
- **Action:** `Trial` (`perf/ledger.jsonl` + `.patch` on revert).
- **Observation & model update:** `Run` (metrics/counters) + `Witness` (IR/C/asm) → reconcile `perf/model.md` in place before choosing the next `Trial`.
- **Reward:** Hard constraint ($-\infty$ if violated) on correctness ($p \models S$); soft trade-off between generalizing SOL speedup and justified minimalism (no rigid complexity cap).

## Generalization ($W, S \vdash R$ for External Validity & Nuisance Factors)

When optimizing a general library or compiler pass $T$ rather than one fixed binary, generalization splits along two canonical compiler-theory and Design-of-Experiments axes (zero i.i.d. assumption):

- **Unconditionally profitable (Pareto-dominating) vs. cost-model / trade-off transformations** (Cooper & Torczon):
  - *Unconditionally profitable:* strictly reduces an essential SOL cost term (e.g., dead-code elimination, algebraic `pack(unpack(s))` cancellation, removing RC bumps) without inflating another hardware resource. Generalization follows from the **causal mechanism**: verify via an IR/C `Witness` (`FileCheck`) plus a regime-stratified regression check.
  - *Cost-model / trade-off:* trades one resource against another (inlining/unrolling vs. I-cache and register pressure, batch size vs. L1 residency, load factor vs. probe length). Generalization must be established empirically across both **external validity** and **nuisance factors** (SIGPLAN Empirical Evaluation Guidelines; Box, Hunter & Hunter):
    - **External validity:** stratify the **train** set across distinct hardware bottleneck regimes (compute, L1/L2, DRAM/MLP, allocator/RC, branch-bound), freeze a **held-out** test set of unseen programs and larger input scales (crossing cache tiers) until the final gate (`preflight.json` `--heldout`), state Claims as portable ratios/orders across hardware microarchitectures, and pin toolchains via `Witness` checks.
    - **Nuisance factors (internal validity):** integrate out memory/code/stack layout bias via `Variant.pad` / link-order perturbation (Mytkowicz; Curtsinger & Berger *Stabilizer*).

## Vertical Refinement Chain (Zave & Jackson: $W, S \vdash R$, then $I \models S$)

World Assumptions ($W$) and Requirements / Ends ($R$) sit at the **same top level**—$W$ is not derived from $R$. Together they determine the Level 2 Specification ($S$) such that $W, S \vdash R$, which then refines to Level 3 Implementation ($I$):

| Requirement / End ($R$) | World Assumption ($W$) | Level 2 Specification ($S$) | Level 3 Implementation ($I$) |
|---|---|---|---|
| **1. Correctness** ($p^* \models S$) | A4 (cheap oracle) | Every evaluated edit satisfies the equivalence oracle | Kernel proof (`#print axioms`) / differential test gated inside `perflab quick` and `Experiment` counts |
| **2. Performance** (SOL bound) | A1 (sparse bottlenecks) | Target the single dominant hardware resource first | Yasin Top-Down (`perf stat -M TopdownL1`) & Gregg USE |
| **2. Performance** (fast convergence) | A3 + A4 (observability + VoI) | Measure only to the precision needed for the decision | Two-tier loop (`perflab quick` proxies/1–3 runs; `perflab run` Kalibera & Jones interleaved rounds) |
| **2. Performance** (non-regression & valleys) | A2 + A3 (low-order + white-box) | Judge by mechanistic prediction; never lose a kept win or repeat dead ends | IR/C/asm inspection ([tooling.md](tooling.md)), `witnesses.toml` (`FileCheck`), living `perf/model.md` Cost Model, `perf/ledger.jsonl` Trials + `perf/patches/<run_id>.patch` |
| **3. Justified minimalism** | A2 (shallow interactions) | Every kept change is causally explained and still load-bearing in `final` | Trial DAG → bottleneck-ordered Causal Ladder + final LOO ablations → `claims.toml` & `perflab check` |
| **3. Generalization** (anti-overfitting) | A2 + A3 (mechanism + layout noise) | Wins survive unseen workloads/scales and memory-layout perturbation | Stratified train vs. frozen `--heldout` split in `preflight.json`, IR/C `Witness` checks, and `Variant.pad` layout checks at gate |

## Canonical References (Mapped to Each Assumption)

- **Requirements refinement ($W, S \vdash R$):** Zave & Jackson (1997), *Four Dark Corners of Requirements Engineering* (ACM TOSEM); Jackson (2001), *Problem Frames*.
- **Assumption 1 — Sparse bottleneck dominance & SOL bound:** Amdahl (1967), *Validity of the Single Processor Approach to Achieving Large Scale Computing Capabilities*; Little (1961), *A Proof for the Queuing Formula: L = λW* (Operations Research); Williams, Waterman & Patterson (2009), *Roofline: An Insightful Visual Performance Model for Multicore Architectures* (CACM); Hennessy & Patterson (2019), *Computer Architecture: A Quantitative Approach* (6th ed.); Yasin (2014), *A Top-Down Method for Performance Analysis and Counters Architecture* (ISPASS); Kanev et al. (2015), *Profiling a Warehouse-Scale Computer* (ISCA); Knuth (1974), *Structured Programming with go to Statements*.
- **Assumption 2 — Low-order interactions & causal attribution:** Box, Hunter & Hunter (2005), *Statistics for Experimenters* (Design of Experiments — ladders, interactions, leave-one-out ablations); Platt (1964), *Strong Inference* (Science).
- **Assumption 3 — Mechanistic observability & measurement rigor:** Gregg (2020), *Systems Performance: Enterprise and the Cloud* (2nd ed. — USE method, differential flame graphs); Kalibera & Jones (2013), *Rigorous Benchmarking in Reasonable Time* (ISMM); Mytkowicz et al. (2009), *Producing Wrong Data Without Doing Anything Obviously Wrong!* (ASPLOS); Curtsinger & Berger (2013), *Stabilizer: Statistically Sound Performance Evaluation* (ASPLOS — randomized layout perturbation against layout overfitting); Beyer, Löwe & Wendler (2017), *Reliable Benchmarking: Requirements and Solutions* (STTT / BenchExec).
- **Generalization, compiler profitability & external validity:** Cooper & Torczon (2011), *Engineering a Compiler* (2nd ed. — unconditionally profitable vs. cost-model transformations); Berger et al. (2018), *SIGPLAN Empirical Evaluation Guidelines* (external validity); Ashouri et al. (2018), *A Survey on Compiler Autotuning using Machine Learning* (ACM Computing Surveys — held-out / cross-suite generalization).
- **Assumption 4 — Cheap equivalence oracle & VoI loop:** Howard (1966), *Information Value Theory* (IEEE TSSC); Wald (1945), *Sequential Tests of Statistical Hypotheses* (Ann. Math. Stat.); Klein et al. (2009), *seL4: Formal Verification of an OS Kernel* (SOSP); Erbsen et al. (2019), *Simple High-Level Code for Cryptographic Arithmetic* (Fiat Cryptography, IEEE S&P); Morrison (2026), *Why Lean is Faster than Rust* (`lean-zip`).
