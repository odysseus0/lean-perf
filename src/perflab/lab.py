"""Exploration context: Trials, fast VoI Runs, preflight, and DAG reporting.

Sources of Record under <root>/perf/:
  - runs/<run_id>.json  : immutable, script-generated Run records
  - model.md            : living Cost Model (bottleneck breakdown, planned Trials, falsified branches)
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
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from perflab.models import Machine, Preflight, Run, Sample, Trial
from perflab.parse import pairs

SCHEMA_VERSION = 1
SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
DEFAULT_FAILURE_TAIL_LINES = 30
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


def find_cached_run(runs_dir: Path, commit: str, experiment: str, tier: str) -> Path | None:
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
        ):
            return p
    return None


def cmd_init(root: Path) -> int:
    pdir = perf_dir(root)
    (pdir / "runs").mkdir(parents=True, exist_ok=True)
    ledger = pdir / "ledger.jsonl"
    if not ledger.exists():
        ledger.write_text("", encoding="utf-8")
    model = pdir / "model.md"
    if not model.exists():
        model.write_text(
            "# Cost Model\n\n"
            "## Current Bottleneck Breakdown\n\n"
            "## Planned Trials (Ranked)\n\n"
            "## Falsified Hypotheses\n",
            encoding="utf-8",
        )
    witnesses = root / "witnesses.toml"
    if not witnesses.exists():
        witnesses.write_text(
            "# Lower-layer IR/C/asm FileCheck witnesses.\n[witnesses]\n",
            encoding="utf-8",
        )
    print(f"initialized {pdir} and {witnesses}")
    return 0


def cmd_preflight(
    root: Path,
    *,
    oracle: str,
    workload: str,
    observability: str,
    bottleneck: str,
    heldout: str = "",
    budget: str = "",
) -> int:
    pdir = perf_dir(root)
    (pdir / "runs").mkdir(parents=True, exist_ok=True)
    preflight = Preflight(
        schema_version=SCHEMA_VERSION,
        timestamp_utc=dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ"),
        oracle=oracle,
        workload=workload,
        observability=observability,
        bottleneck=bottleneck,
        heldout=heldout,
        budget=budget,
    )
    atomic_write_text(pdir / "preflight.json", preflight.model_dump_json(indent=2) + "\n")
    print(f"wrote {pdir / 'preflight.json'}")
    return 0


def cmd_quick(
    root: Path,
    *,
    experiment: str,
    cmd: Sequence[str],
    oracle: str = "",
    timeout: float = 120.0,
    force: bool = False,
) -> int:
    argv = list(cmd)
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        raise SystemExit("error: provide a benchmark command after --")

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

    commit = git(root, "rev-parse", "HEAD")
    dirty = bool(git(root, "status", "--porcelain", "--", ".", ":!perf/"))
    runs_dir = perf_dir(root) / "runs"

    tier: Literal["quick"] = "quick"
    if not force and not dirty:
        cached = find_cached_run(runs_dir, commit, slug, tier)
        if cached is not None:
            print(cached.stem)
            return 0

    run_id = f"{ts}-{commit[:7]}-{slug}-{tier}"
    out_path = runs_dir / f"{run_id}.json"

    limit = None if not timeout or timeout <= 0 else float(timeout)
    t0 = time.perf_counter_ns()
    try:
        proc = subprocess.run(
            argv, cwd=root, env=sub_env, capture_output=True, check=False, timeout=limit
        )
    except subprocess.TimeoutExpired as exc:
        raise SystemExit(
            f"command timed out after {limit:g}s; pass --timeout <sec> (0 disables) or use a faster proxy"
        ) from exc
    wall_ns = time.perf_counter_ns() - t0
    if proc.returncode != 0:
        raw = (proc.stderr or proc.stdout).decode("utf-8", errors="replace")
        emit_capped_failure(root, run_id, raw)
        raise SystemExit(f"command failed with exit code {proc.returncode}")
    stdout_text = proc.stdout.decode("utf-8", errors="replace")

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
        orders=[[slug]],
        samples=[
            Sample(
                round=1,
                label=slug,
                exitcode=proc.returncode,
                output=parse_output(stdout_text),
                counters={},
                executor={"walltime": wall_ns / 1e9, "wall_ns": float(wall_ns)},
            )
        ],
    )
    atomic_write_text(out_path, run.model_dump_json(indent=2) + "\n")
    print(run_id)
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
    loaded: list[Run] = []
    for rid in runs:
        run_path = pdir / "runs" / f"{rid}.json"
        if not run_path.exists():
            raise SystemExit(f"error: run file not found: {run_path}")
        loaded.append(Run.model_validate_json(run_path.read_text(encoding="utf-8")))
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
    print("| Commit | Parents | Decision | Experiments | Tier | Wall (ms) | Hypothesis | Learned |")
    print("|---|---|---|---|---|---:|---|---|")
    for r in rows:
        loaded = [
            Run.model_validate_json((pdir / "runs" / f"{rid}.json").read_text(encoding="utf-8"))
            for rid in r.all_run_ids()
            if (pdir / "runs" / f"{rid}.json").exists()
        ]
        wall_ms = 0.0
        if loaded and loaded[0].samples:
            exec_info = loaded[0].samples[0].executor
            raw_ns = exec_info.get("wall_ns")
            raw_s = exec_info.get("walltime")
            if isinstance(raw_ns, (int, float)):
                wall_ms = float(raw_ns) / 1e6
            elif isinstance(raw_s, (int, float)):
                wall_ms = float(raw_s) * 1e3
        experiments = ",".join(run.experiment for run in loaded) or "?"
        tier = loaded[0].tier if loaded else "?"
        parents = ",".join(r.parents) or "-"
        print(
            f"| `{r.commit[:7]}` | `{parents}` | {r.decision} | "
            f"{experiments} | {tier} | {wall_ms:.2f} | "
            f"{r.hypothesis} | {r.learned} |"
        )
    return 0
