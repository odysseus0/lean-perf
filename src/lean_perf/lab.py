"""Exploration context: Trials, quick Runs and DAG reporting.

Sources of Record under <root>/perf/:
  - runs/<run_id>.json  : immutable, script-generated Run records
  - ledger.jsonl        : append-only exploration DAG of Trials (keep|revert|inconclusive)
  - witnesses.toml      : optional lower-layer IR/C/asm FileCheck Witnesses
  - patches/<id>.patch  : plain-text diff saved on revert (or --save-patch); zero .git/ mutation
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from lean_perf.models import Machine, Run, Sample, Trial
from lean_perf.parse import pairs
from lean_perf.stats import Estimate, median, ratio
from lean_perf.summary import number

SCHEMA_VERSION = 1
SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
DEFAULT_FAILURE_TAIL_LINES = 30
MIN_COMPARE_ROUNDS = 5
QUIET_SUBPROCESS_ENV = {"TERM": "dumb", "NO_COLOR": "1", "CI": "1"}


def clean_output(text: str) -> str:
    """Strip ANSI escape codes and collapse \\r spinner overwrite frames."""
    stripped = ANSI_RE.sub("", text).replace("\r\n", "\n")
    lines = [line.rsplit("\r", 1)[-1] for line in stripped.split("\n")]
    return "\n".join(lines).rstrip("\n")


def emit_capped_failure(
    root: Path,
    log_stem: str,
    raw_output: str,
    *,
    max_lines: int = DEFAULT_FAILURE_TAIL_LINES,
) -> None:
    """Write full failure output to perf/logs/ and emit only the cleaned tail to stderr."""
    cleaned = clean_output(raw_output)
    lines = cleaned.splitlines()
    if len(lines) <= max_lines:
        if cleaned:
            sys.stderr.write(cleaned + ("\n" if not cleaned.endswith("\n") else ""))
        return
    log_path = perf_dir(root) / "logs" / f"{log_stem}.log"
    atomic_write_text(log_path, raw_output)
    omitted = len(lines) - max_lines
    tail = "\n".join(lines[-max_lines:])
    sys.stderr.write(f"[... {omitted} lines omitted; full log: {log_path}]\n{tail}\n")


def head_commit(root: Path) -> str:
    """HEAD's SHA; a Run is keyed by it, so a project without one cannot be measured."""
    try:
        return git(root, "rev-parse", "HEAD")
    except FileNotFoundError, subprocess.CalledProcessError:
        raise SystemExit(
            f"error: {root} has no git commit; lean-perf keys every Run by commit, so commit first"
        ) from None


def git(cwd: Path, *args: str, check: bool = True) -> str:
    proc = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check)
    return proc.stdout.strip()


def perf_dir(root: Path) -> Path:
    return root / "perf"


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def parse_output(stdout: str) -> dict[str, str]:
    """Parse key=value tokens and optional JSON-line metrics from stdout into strings."""
    output = pairs(stdout)
    for line in stdout.splitlines():
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    for k, v in obj.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            output[str(k)] = str(v)
            except json.JSONDecodeError:
                pass
    return output


def find_cached_run(
    runs_dir: Path, commit: str, experiment: str, tier: str, command: list[str], rounds: int
) -> Path | None:
    if not runs_dir.exists():
        return None
    for p in sorted(runs_dir.glob("*.json"), reverse=True):
        try:
            run = Run.model_validate_json(p.read_text(encoding="utf-8"))
        except OSError, ValidationError:
            continue
        if (
            run.commit == commit
            and run.experiment == experiment
            and run.tier == tier
            and run.dirty is False
            and run.command == command
            and len(run.samples) >= rounds
        ):
            return p
    return None


def cmd_init(root: Path) -> int:
    pdir = perf_dir(root)
    (pdir / "runs").mkdir(parents=True, exist_ok=True)
    ledger = pdir / "ledger.jsonl"
    if not ledger.exists():
        ledger.write_text("", encoding="utf-8")
    witnesses = root / "witnesses.toml"
    if not witnesses.exists():
        witnesses.write_text(
            "# Lower-layer IR/C/asm FileCheck witnesses.\n[witnesses]\n",
            encoding="utf-8",
        )
    print(f"initialized {pdir} and {witnesses}")
    return 0


def cmd_quick(
    root: Path,
    *,
    experiment: str,
    cmd: Sequence[str],
    oracle: str = "",
    rounds: int = 5,
    timeout: float = 120.0,
    force: bool = False,
) -> int:
    argv = list(cmd)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        raise SystemExit("error: provide a benchmark command after --")
    if rounds < 1:
        raise SystemExit("error: --rounds must be at least 1")
    commit = head_commit(root)

    sub_env = os.environ | QUIET_SUBPROCESS_ENV
    slug = SLUG_RE.sub("-", experiment).strip("-") or "experiment"
    now = dt.datetime.now(dt.UTC)
    ts = now.strftime("%Y%m%dT%H%M%SZ")

    if oracle:
        oracle_proc = subprocess.run(
            oracle, shell=True, cwd=root, env=sub_env, capture_output=True, check=False
        )
        if oracle_proc.returncode != 0:
            raw = (oracle_proc.stderr or oracle_proc.stdout).decode("utf-8", errors="replace")
            emit_capped_failure(root, f"{ts}-{slug}-oracle", raw)
            raise SystemExit(f"oracle failed with exit code {oracle_proc.returncode}")

    dirty = bool(git(root, "status", "--porcelain", "--", ".", ":!perf/"))
    runs_dir = perf_dir(root) / "runs"

    tier: Literal["quick"] = "quick"
    if not force and not dirty:
        cached = find_cached_run(runs_dir, commit, slug, tier, argv, rounds)
        if cached is not None:
            print(cached.stem)
            return 0

    run_id = f"{ts}-{commit[:7]}-{slug}-{tier}"
    out_path = runs_dir / f"{run_id}.json"
    n = 2
    while out_path.exists():
        run_id = f"{ts}-{commit[:7]}-{slug}-{tier}-{n}"
        out_path = runs_dir / f"{run_id}.json"
        n += 1

    limit = None if not timeout or timeout <= 0 else float(timeout)
    deadline = None if limit is None else time.monotonic() + limit
    samples: list[Sample] = []
    for i in range(1, rounds + 1):
        left = None if deadline is None else max(deadline - time.monotonic(), 0.001)
        t0 = time.perf_counter_ns()
        try:
            proc = subprocess.run(
                argv, cwd=root, env=sub_env, capture_output=True, check=False, timeout=left
            )
        except subprocess.TimeoutExpired as exc:
            raise SystemExit(
                f"command timed out after {limit:g}s in round {i} of {rounds}; pass --timeout <sec> "
                "(0 disables), fewer --rounds, or a faster proxy"
            ) from exc
        wall_ns = time.perf_counter_ns() - t0
        if proc.returncode != 0:
            raw = (proc.stderr or proc.stdout).decode("utf-8", errors="replace")
            emit_capped_failure(root, run_id, raw)
            raise SystemExit(f"command failed with exit code {proc.returncode}")
        samples.append(
            Sample(
                round=i,
                label=slug,
                exitcode=proc.returncode,
                output=parse_output(proc.stdout.decode("utf-8", errors="replace")),
                counters={},
                executor={"walltime": wall_ns / 1e9, "wall_ns": float(wall_ns)},
            )
        )

    run = Run(
        schema_version=SCHEMA_VERSION,
        tier=tier,
        commit=commit,
        dirty=dirty,
        oracle=oracle,
        command=argv,
        experiment=slug,
        started=now.isoformat(timespec="seconds"),
        machine=Machine(
            name=platform.node(),
            cpu=platform.processor() or platform.machine(),
            cores=os.cpu_count() or 0,
            kernel=platform.release(),
            toolchains={"python": platform.python_version()},
        ),
        isolated=False,
        seed=0,
        orders=[[slug]] * rounds,
        samples=samples,
    )
    atomic_write_text(out_path, run.model_dump_json(indent=2) + "\n")
    print(run_id)
    return 0


def load_run(root: Path, run_id: str) -> Run:
    path = perf_dir(root) / "runs" / f"{run_id}.json"
    if not path.exists():
        raise SystemExit(f"error: run file not found: {path}")
    return Run.model_validate_json(path.read_text(encoding="utf-8"))


def series(run: Run, metric: str) -> list[float]:
    """The metric in every round: `wall` in ms, else a numeric key the program printed."""
    if metric == "wall":
        return [float(s.executor["wall_ns"]) / 1e6 for s in run.samples]
    values = [number(s.output.get(metric)) for s in run.samples]
    found = [v for v in values if v is not None]
    if len(found) != len(values):
        raise SystemExit(f"error: {run.experiment}: a round did not report {metric}")
    return found


def verdict(e: Estimate) -> str:
    """Of new/base for a metric where lower is better."""
    if e.n < MIN_COMPARE_ROUNDS:
        return f"inconclusive: fewer than {MIN_COMPARE_ROUNDS} rounds"
    if e.high < 1:
        return "lower"
    if e.low > 1:
        return "higher"
    return "inconclusive: the interval contains 1"


def cmd_compare(root: Path, base: str, new: str, *, metric: str = "wall") -> int:
    b, n = load_run(root, base), load_run(root, new)
    if b.machine != n.machine:
        raise SystemExit("error: the two Runs come from different machines or toolchains")
    xs, ys = series(b, metric), series(n, metric)
    if min(xs) <= 0:
        raise SystemExit(f"error: {metric} in {base} is not positive, so no ratio exists")
    e = ratio(ys, xs)
    e = replace(e, n=min(len(xs), len(ys)))
    unit = " ms" if metric == "wall" else ""
    print(
        f"{metric}: {median(xs).median:.4g}{unit} -> {median(ys).median:.4g}{unit}, "
        f"new/base {e.median:.3g} (95% CI {e.low:.3g} to {e.high:.3g}, "
        f"{len(xs)} and {len(ys)} rounds): {verdict(e)}"
    )
    return 0


def cmd_record(
    root: Path,
    *,
    runs: list[str],
    hypothesis: str,
    decision: Literal["keep", "revert", "inconclusive"],
    learned: str,
    parents: str = "",
    commit: str = "",
    save_patch: bool = False,
) -> int:
    if not runs:
        raise SystemExit("error: provide at least one --run ID")
    pdir = perf_dir(root)
    loaded = [load_run(root, rid) for rid in runs]
    primary = runs[0]
    run_data = loaded[0]
    if commit:
        resolved_commit = commit
    elif decision == "keep" and not git(root, "status", "--porcelain", "--", ".", ":!perf/"):
        resolved_commit = git(root, "rev-parse", "HEAD")
    else:
        resolved_commit = run_data.commit
    commit = resolved_commit

    parent_list = [p.strip() for p in parents.split(",") if p.strip()] if parents else []

    patch_rel = ""
    if decision == "revert" or save_patch:
        diff_text = git(root, "show", "--patch", "--format=email", commit, check=False)
        if run_data.dirty:
            dirty_diff = git(root, "diff", "HEAD", "--", ".", ":!perf/", check=False)
            if dirty_diff:
                diff_text = f"{diff_text}\n# working-tree diff\n{dirty_diff}\n"
        patch_path = pdir / "patches" / f"{primary}.patch"
        atomic_write_text(patch_path, diff_text + ("\n" if not diff_text.endswith("\n") else ""))
        patch_rel = str(patch_path.relative_to(root))

    trial = Trial(
        schema_version=SCHEMA_VERSION,
        timestamp_utc=dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ"),
        parents=parent_list,
        commit=commit,
        run_id=primary,
        run_ids=list(runs),
        hypothesis=hypothesis,
        decision=decision,
        learned=learned,
        patch=patch_rel,
    )
    ledger = pdir / "ledger.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a", encoding="utf-8") as f:
        f.write(trial.model_dump_json() + "\n")
    suffix = f" (patch {patch_rel})" if patch_rel else ""
    print(f"recorded {decision} {','.join(runs)}{suffix}")
    return 0


def cmd_dag(root: Path) -> int:
    pdir = perf_dir(root)
    ledger = pdir / "ledger.jsonl"
    if not ledger.exists():
        raise SystemExit(f"error: no ledger at {ledger}")
    rows = [
        Trial.model_validate_json(line)
        for line in ledger.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    print(
        "| Commit | Parents | Decision | Experiments | Tier | Median wall (ms) | Hypothesis | Learned |"
    )
    print("|---|---|---|---|---|---:|---|---|")
    for r in rows:
        loaded = [
            Run.model_validate_json((pdir / "runs" / f"{rid}.json").read_text(encoding="utf-8"))
            for rid in r.all_run_ids()
            if (pdir / "runs" / f"{rid}.json").exists()
        ]
        wall = [
            float(x.executor["wall_ns"]) / 1e6
            for x in (loaded[0].samples if loaded else [])
            if "wall_ns" in x.executor
        ]
        shown = f"{median(wall).median:.2f}" if wall else "?"
        experiments = ",".join(run.experiment for run in loaded) or "?"
        tier = loaded[0].tier if loaded else "?"
        parents = ",".join(r.parents) or "-"
        print(
            f"| `{r.commit[:7]}` | `{parents}` | {r.decision} | "
            f"{experiments} | {tier} | {shown} | "
            f"{r.hypothesis} | {r.learned} |"
        )
    return 0
