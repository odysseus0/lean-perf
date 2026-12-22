# SOTA Tooling & Intermediate Representations

**Right level of abstraction:** Inspect the *highest* representation where the phenomenon of interest becomes explicit—higher stages abstract it away, lower stages add noise.

| Representation | What becomes explicit at this layer | How to inspect |
|---|---|---|
| **LCNF base / mono** | Inlining, specialization, monomorphization, join points, closed-term extraction | `trace.Compiler.{specialize,toMono,extractClosed}` |
| **LCNF impure & Lean IR** | Boxing/unboxing, reset/reuse (FBIP), borrow inference (`@&`), `inc`/`dec` placement | `trace.Compiler.{resetReuse,inferBorrow,explicitBoxing,explicitRc,coalesceRc,result}`, `trace.compiler.ir.result` |
| **Generated C** | Exact runtime ABI calls (`lean_box*`, `lean_alloc_*`, `lean_apply_*`, `lean_inc`/`dec`, `___closed__`) | `.lake/build/ir/*.c` |
| **LLVM IR / Native asm** | Bounds checks, SIMD/vectorization, register spilling, branch layout, instruction sequence | `clang -O3 -S -fverbose-asm`, `llvm-objdump -d`, `cargo-show-asm`, `RUSTFLAGS="--emit=llvm-ir,asm"` |
| **Runtime & Hardware PMU** | Dynamic execution costs: Top-Down stalls, LLC/DRAM misses, cache-line contention, runtime RC copies | `perf stat -M TopdownL1`, `perf record -g`, `xctrace`, `samply`, `Array.markLinear` (`LEAN_ABORT_ON_NONLINEAR=1`), [`leanprof`](https://github.com/lambdaclass/leanprof) |

## Verified Lean 4 Lowering Chain (`leanprover/lean4` `v4.36.0`)

Verified directly against `src/lean/Lean/Compiler/` in `v4.36.0`:

`Surface Lean → Core Expr → LCNF base (saveBase) → LCNF mono (toMono, saveMono) → LCNF impure (toImpure, resetReuse, inferBorrow, explicitBoxing, explicitRc, saveImpure) → Lean IR (IR.lean) → C (.lake/build/ir/*.c) → Clang/LLVM (LLVM IR → MachineIR) → native asm`

*(Planned 2027 verified backend per Leonardo de Moura, VeriCodeGen NeurIPS 2026: `Lean → HIR → MIR → LIR → Imperative IR → Kraken-verified asm`.)*

## Benchmarking, Witnesses, & Trust Gates

- **Quick wall-clock screen:** `hyperfine`, `perflab quick`.
- **Gated Experiments:** `BenchExec` (`runexec`) via `perflab run <experiment|all>` (interleaved rounds, ratios of medians, bootstrap CIs, link-order checks).
- **Lower-layer Witnesses:** LLVM `FileCheck` over IR / `.c` / asm declared in `witnesses.toml` and verified by `perflab check`.
- **Lean 4 profiler (`leanprof`):** [lambdaclass/leanprof](https://github.com/lambdaclass/leanprof) — runtime allocation & hidden array/string RC-copy tracking (mapped back to IR causes), parallel compile-time tactic/typeclass profiling, and build critical-path analysis.
- **Lean trust boundary:** `#guard_msgs in #print axioms <thm>` asserting strictly `{propext, Classical.choice, Quot.sound}`.
