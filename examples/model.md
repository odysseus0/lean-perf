# Cost Model (`perf/model.md` — Example Layout)

*Living document updated in place after every Trial. Numbers below are an illustrative layout based on a finite-state model checker.*

## Speed-of-Light Lower Bound

| Resource | Workload demand | Machine ceiling | Theoretical floor | Current | Gap |
|---|---:|---:|---:|---:|---:|
| DRAM bandwidth | 2.1M states × 16 B = 33.6 MB | 400 GB/s | ~0.1 ms | 237 ms | ~2,000× (latency/compute bound) |
| Instructions / state | ~65 ops/transition (hash + bit-ops) | ~12B inst/s (8t) | ~12 ms | 237 ms | ~20× |

## Current Bottleneck Breakdown (Top-Down)

| Bucket | Share | Evidence (PMU / IR / C) |
|---|---:|---|
| Boxed state allocation & RC churn | 54% | `perf`: 41% cycles in `lean_alloc_object` / `lean_dec_ref` |
| Generic hash-set probe & boxing | 28% | `.c` Witness: `HashSet.insert` calls `lean_apply_1` on `Hashable` |
| Single-thread frontier loop | 14% | `samply`: 1 core at 100%, 7 cores idle |
| Other | 4% | — |

## Ranked Trial Queue (by VoI)

1. **Pack state into unboxed `UInt64` words (`PackedK`)** — eliminates boxed state allocs + RC traffic (est. 5–8×).
2. **Inline open-addressed `FlatPackedKSet`** — eliminates `HashSet` node allocs & indirect `Hashable` calls (est. 2–3×).
3. **8-shard parallel frontier** — utilizes 8 cores once per-state cost is low (est. 3–5×).

## Falsified Hypotheses (Do Not Retry)

- *Micro-tuning `HashSet` initial capacity (`2^16` → `2^20`):* Trial `run_004` reverted (`−1.2%`, within noise); pointer chasing dominates, not resizing.
