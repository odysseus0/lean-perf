# A Lean model checker, from 749 to 97 ns a state, with its proof

The program is the core loop of an explicit-state model checker, written in
Lean 4 and run on Peterson's filter lock with six processes. Every version
must report the same 1,827,936 states, so a version that got faster by doing
less work fails.

The full write-up is [Making Lean as fast as safe Rust](https://tj-zhang.com/blog/making-lean-fast/).
The code, raw runs, claims and compiler output are in
[lean-model-checker-perf](https://github.com/odysseus0/lean-model-checker-perf).
Its harness is the one lean-perf was extracted from: the same protocol,
statistics and claim format, with its witnesses named *receipts*.

## The ladder

Ten interleaved rounds on a cloud VM (AMD Zen 5, 4 vCPU, Linux 6.12). Times
are medians with 95% bootstrap intervals; counters are per state.

| Version | ns per state | 95% interval | Instructions | Last-level misses |
|---|---:|---:|---:|---:|
| As first written, hash set presized | 748.6 | 742.2 to 766.8 | 9,084 | 14.2 |
| State packed into one 64-bit word | 312.7 | 308.5 to 357.6 | 1,026 | 9.6 |
| Hash set replaced by a flat array | 168.4 | 165.0 to 181.7 | 1,283 | 4.1 |
| Table read 64 bits at a time, unboxed | 129.1 | 126.6 to 144.5 | 1,194 | 2.4 |
| Search and table proved correct | **97.2** | 96.3 to 114.2 | 901 | 4.3 |
| *Safe Rust of the same design, for reference* | 57.4 | 56.5 to 58.1 | 625 | 2.2 |

That is 7.7 times faster than the presized baseline. Batching insertions with
a read-ahead pass then closes the rest of the gap. In a separate experiment,
with the step written field by field in both languages, the proved Lean
checker takes 59.4 ns and Rust with the same batching 63.2 (ratio 0.94, 95%
interval 0.93 to 0.95).

## What each Lean cost came to

The sizes here of the [general costs](../skills/lean-perf/references/lean-costs.md), in ns a
state unless the row says otherwise. They belong to this program. The last
column names entries in the repository's `claims.toml` and `receipts.toml`.

| Cost | With it | Without it | Evidence |
|---|---:|---:|---|
| State in a two-field structure, not one word | 183 | 159 | `boxed_field`, `two_fields_boxed` |
| `Std.HashSet`, a heap node per entry, not a flat array | 313 | 168 | `flatten_time` |
| `Array UInt64`, not `ByteArray` read a word at a time | 168 | 129 | `u64` |
| A record still holding the table during updates | 1.5 ms | 173 | `silent_copy`, `stray_reference_ir` |
| Successors returned as an `Array`, not through `ForIn` | 229 | 166 | `generic_array`, `forin_level` |
| `for` loops with several `let mut` variables, not recursion | 418 | 182 | `steelman_loops`, `tuple_loop_boxes` |
| `Nat` bounds check, not a proof | not timed | not timed | `bounds_check_nat` |
| Four threads reading one table, owned, not borrowed (ns a read) | 89 | 3.0 | `owned_read_threads`, `owned_counts` |

The rows come from separate experiments, so their gains do not multiply. The
first is not settled: its ratio is 1.15 with a 95% interval of 0.996 to 1.29.

## Why the counters matter

Time alone would have hidden the reason for two of these steps.

- Replacing the hash set took **25% more instructions** and 46% less time.
  The gain is memory: misses fell from 9.6 to 4.1 a state. An instruction
  count used as the only proxy would have rejected the change.
- One version ran about **8,500 times slower** than its twin (1.5 ms against
  173 ns a state, on five processes) with the same output. The witness shows
  why: a record still held the table when it was written, so every insert
  copied the whole table.

## Claims that can fail

Each number in the post is a claim with a band, checked against the raw runs:

```
PASS    flatten_time: PackedHash/Packed ns = 1.86 (95% CI 1.73 to 2.11), band 1.5 to 2.2
PASS    flatten_instructions: Packed/PackedHash instructions = 1.25 (95% CI 1.25 to 1.25), band 1.15 to 1.35
PASS    silent_copy: packedshared/packedinplace ns = 8.54e+03 (95% CI 7.98e+03 to 8.81e+03), band 6000 to 12000
```

To check them yourself, clone the repository and run
`nix run .#bench -- --machine epyc-zen5-vm check`. It reads the committed runs and needs no
benchmark machine.

## Limits

One program, on one x86 machine for the counter results. The optimization was
worked out by a person with coding agents, not by one unattended run of this
skill.
