from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from perflab.models import Preflight, Run, Trial


def run_cli(root: Path, *args: str) -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "perflab", "--root", str(root), *args],
        capture_output=True,
        text=True,
        check=True,
        env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
    )
    return proc.stdout.strip()


def test_idempotent_quick_run_dag_and_revert_patch(tmp_path: Path) -> None:
    root = tmp_path
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=root, check=True)
    (root / "a.txt").write_text("v1\n")
    subprocess.run(["git", "add", "a.txt"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=root, check=True)
    base_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()

    run_cli(root, "init")
    assert (root / "witnesses.toml").is_file()
    assert not (root / "perf" / "witnesses.toml").exists()
    assert (root / "perf" / "ledger.jsonl").is_file()
    assert (root / "perf" / "model.md").is_file()

    run_cli(root, "witnesses")
    run_cli(root, "check")

    subprocess.run(["git", "add", "perf", "witnesses.toml"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init perf"], cwd=root, check=True)

    r1 = run_cli(
        root,
        "quick",
        "--experiment",
        "tpc8",
        "--",
        sys.executable,
        "-c",
        "print('ns=62.8')",
    )
    r2 = run_cli(
        root,
        "quick",
        "--experiment",
        "tpc8",
        "--",
        sys.executable,
        "-c",
        "print('ns=999.0')",
    )
    assert r1 == r2

    run_data = Run.model_validate_json((root / "perf" / "runs" / f"{r1}.json").read_text())
    assert run_data.schema_version == 1
    assert run_data.tier == "quick"
    assert run_data.experiment == "tpc8"
    assert run_data.dirty is False
    assert run_data.samples[0].output["ns"] == "62.8"
    assert float(run_data.samples[0].executor["wall_ns"]) > 0

    r_other = run_cli(
        root,
        "quick",
        "--experiment",
        "german33",
        "--",
        sys.executable,
        "-c",
        "print('ns=822.0')",
    )

    run_cli(
        root,
        "record",
        "--run",
        r1,
        "--run",
        r_other,
        "--parents",
        f"{base_sha},{run_data.commit}",
        "--hypothesis",
        "test hypothesis",
        "--decision",
        "revert",
        "--learned",
        "no gain",
    )
    patch_file = root / "perf" / "patches" / f"{r1}.patch"
    assert patch_file.is_file()
    assert "init perf" in patch_file.read_text()
    ledger_lines = [
        line for line in (root / "perf" / "ledger.jsonl").read_text().splitlines() if line.strip()
    ]
    assert len(ledger_lines) == 1
    trial = Trial.model_validate_json(ledger_lines[0])
    assert trial.schema_version == 1
    assert trial.run_id == r1
    assert trial.run_ids == [r1, r_other]
    assert trial.commit == run_data.commit
    assert trial.parents == [base_sha, run_data.commit]
    assert trial.hypothesis == "test hypothesis"
    assert trial.decision == "revert"
    assert trial.learned == "no gain"
    assert trial.patch == f"perf/patches/{r1}.patch"
    no_ref = subprocess.run(
        ["git", "rev-parse", "--verify", f"refs/perf/{r1}"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    assert no_ref.returncode != 0

    table = run_cli(root, "report", "--dag")
    assert "revert" in table
    assert "tpc8,german33" in table
    assert base_sha[:7] in table

    run_cli(
        root,
        "preflight",
        "--oracle",
        "true",
        "--workload",
        "tpc8",
        "--observability",
        "perf,lcnf,c",
        "--bottleneck",
        "memory-bound",
        "--heldout",
        "german33,paxos",
        "--budget",
        "10 trials; stop after 3 <3%",
    )
    preflight_path = root / "perf" / "preflight.json"
    assert preflight_path.exists()
    preflight = Preflight.model_validate_json(preflight_path.read_text())
    assert preflight.schema_version == 1
    assert preflight.oracle == "true"
    assert preflight.workload == "tpc8"
    assert preflight.observability == "perf,lcnf,c"
    assert preflight.bottleneck == "memory-bound"
    assert preflight.heldout == "german33,paxos"
    assert preflight.budget == "10 trials; stop after 3 <3%"
    before_runs = set((root / "perf" / "runs").glob("*.json"))
    bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "perflab",
            "--root",
            str(root),
            "quick",
            "--experiment",
            "bad",
            "--oracle",
            "false",
            "--",
            "true",
        ],
        capture_output=True,
        text=True,
        env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
        check=False,
    )
    assert bad.returncode != 0
    assert set((root / "perf" / "runs").glob("*.json")) == before_runs

    slow = subprocess.run(
        [
            sys.executable,
            "-m",
            "perflab",
            "--root",
            str(root),
            "quick",
            "--experiment",
            "slow",
            "--timeout",
            "0.2",
            "--",
            sys.executable,
            "-c",
            "import time; time.sleep(5)",
        ],
        capture_output=True,
        text=True,
        env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
        check=False,
    )
    assert slow.returncode != 0
    assert "timed out" in slow.stderr
    assert set((root / "perf" / "runs").glob("*.json")) == before_runs

    noisy = subprocess.run(
        [
            sys.executable,
            "-m",
            "perflab",
            "--root",
            str(root),
            "quick",
            "--experiment",
            "noisy",
            "--",
            sys.executable,
            "-c",
            (
                "import sys; "
                "sys.stderr.write('\\n'.join(f'\\x1b[31mspin\\rline-{i}\\x1b[0m' for i in range(120)) + '\\n'); "
                "sys.exit(2)"
            ),
        ],
        capture_output=True,
        text=True,
        env=os.environ | {"PYTHONPATH": os.pathsep.join(sys.path)},
        check=False,
    )
    assert noisy.returncode != 0
    assert "\x1b[" not in noisy.stderr
    assert "spin" not in noisy.stderr
    assert "lines omitted; full log:" in noisy.stderr
    assert "line-119" in noisy.stderr
    assert "line-0\n" not in noisy.stderr
    logs = list((root / "perf" / "logs").glob("*.log"))
    assert len(logs) == 1
    assert "line-0" in logs[0].read_text()
