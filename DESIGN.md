# `perflab` Operational Design

Software and operational architecture of the `perflab` package, kept separate from the tool-agnostic scientific methodology in [references/foundations.md](references/foundations.md).

## Operational Ends

1. **Portability across machines and evaluators:** Any collaborator, cloud VM, Copybara export, or external ACM evaluator can pick up the exact lab state and reproduce or continue the work from the checked-out tree alone.
2. **Low-friction exploration without losing causal auditability:** `main` stays free to squash, rebase, and `git reset --hard` during exploration while every dead end remains readable afterward.

## Orthogonal Axes & Consumer Profiles

Every consumer profile projects onto three independent axes (VCS/transport drops out because every Source of Record is a plain file in the tree):

| Axis | Orthogonal choices | Owns |
|---|---|---|
| **1. Workflow (Bounded Context)** | **Explore** (`Trial` + `quick`) vs. **Verify** (`Experiment` + `Claim` + `Witness`) | Which subcommands and SoR files are touched. |
| **2. Packaging / Build Adapter** | **`uv` core** (baseline) + optional **`flake.nix`** + optional **`BUILD.bazel`** | How `perflab` is installed, locked, and tested. Zero effect on measurements. |
| **3. Run Backend** | **Isolated** (`BenchExec` + `perf` + idle gate) vs. **Unisolated** (`--unisolated`) | Fidelity of a Run (`isolated`, hardware PMU counters vs. wall time only). |

Host OS/VM is not a fourth axis — it is an environment constraint selecting which backend is available: Linux with delegated cgroup v2 + PMU supports **Isolated**; macOS and restricted containers/VMs fall back to **Unisolated** (`--unisolated`).

Consumer coordinates:
- **Monorepo user / agent:** `(Explore + Verify, uv + Nix + Bazel, Unisolated on macOS / Isolated on Linux)`
- **External skill user:** `(Explore + Verify, uv [+ optional Nix], Unisolated or Isolated)`
- **ACM / paper evaluator:** `(Verify only, uv or Nix, Isolated on Linux [or Unisolated smoke check])`

## Key Architectural Trade-offs

### Plain `.patch` files over hidden git refs (`refs/perf/*`)

**Choice:** `perflab record` stores the commit SHA in `perf/ledger.jsonl` and writes a plain-text diff to `perf/patches/<run_id>.patch` on `revert` (or `--save-patch`), following the W&B / MLflow pattern rather than DVC's custom `refs/exps/*`.

**Why:** Custom git refs are invisible in normal git/GitHub UIs, local-only by default (vanishing across MacBook ↔ cloud VM handoffs), and stripped by Copybara exports and release tarballs. Plain `.patch` files never mutate `.git/`, travel automatically with the tree, and stay `cat`-readable after squashes or resets.

### Git-free Runs (`experiments.toml`)

**Choice:** `perflab run` never runs `git checkout` or `git worktree`; every Variant in `experiments.toml` is a buildable command/flag in the current tree.

**Why:** Building old commits in ephemeral worktrees blows away incremental build caches (`.lake/build`, `target/`), breaks across build-script drift, and fails for external evaluators running from a tarball without git history. In live repos, expose ablations via runtime/compile flags; in standalone paper artifacts, place distinct implementations side-by-side only when their data structures differ.
