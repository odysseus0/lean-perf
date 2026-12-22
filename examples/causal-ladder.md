# Causal Ladder & LOO Ablation (`examples/causal-ladder.md` — Example Layout)

*Projected from `perf/ledger.jsonl` onto the bottleneck-ordered winning path. Each rung measures conditional gain given all prior rungs.*

## Causal Ladder (Train: `tpc8`, 5-run median, 95% bootstrap CI)

| Rung | Change | Wall time | Ratio vs prev | Cumulative | Primary counter shift | Witness |
|---|---|---:|---:|---:|---|---|
| `s0` | Baseline (generic boxed state) | 4,010 ms | — | 1.0× | 41% cycles in alloc/RC | — |
| `s1` | Unboxed `PackedK` state layout | 1,740 ms | 2.30× | 2.3× | −68% heap allocs | `witness:no_box_state` |
| `s2` | Inline `FlatPackedKSet` | 1,182 ms | 1.47× | 3.4× | −52% LLC misses | `witness:flat_probe` |
| `s3` | 8-shard parallel BFS | **237 ms** | **4.99×** | **16.9×** | 6.1× IPC-weighted throughput | `witness:sharded_bfs` |

## Leave-One-Out (LOO) Ablations (`final \ {sᵢ}` vs `final`)

| Removed rung | Time without rung | Slowdown vs `final` | Verdict |
|---|---:|---:|---|
| `s1` (`PackedK`) | 1,420 ms | 5.99× | **Keep** (load-bearing) |
| `s2` (`FlatPackedKSet`) | 412 ms | 1.74× | **Keep** (load-bearing) |
| `s3` (8-shard parallel) | 1,182 ms | 4.99× | **Keep** (load-bearing) |

## Held-Out Generalization (Untouched Until Step 3)

| Held-out workload | Baseline | Final | Speedup | Oracle |
|---|---:|---:|---:|---|
| `german33` (1M states) | 1,180 ms | **160 ms** | **7.4×** | PASS (exact state count + trace match) |
| `bcastbyz4` (14.4k states) | 24.1 ms | **10.6 ms** | **2.3×** | PASS (exact state count match) |
