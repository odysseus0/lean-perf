"""Run one command, isolated by BenchExec's RunExecutor, with perf stat inside.

RunExecutor (Beyer, Löwe and Wendler, STTT 2019) pins the run to its cores,
puts it in its own cgroup, and reports CPU time, wall time, peak memory and
the cgroup's CPU pressure (the time some task waited for a CPU, a per-run
signal of neighbour noise). perf stat counts the user-space events.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from lean_perf.parse import pairs, perf_csv

KEPT = ("PATH", "HOME", "LANG")
SPAWN = Path(__file__).with_name("spawn.py")


@dataclass(frozen=True)
class Outcome:
    exitcode: int
    output: dict[str, str]
    counters: dict[str, float]
    executor: dict[str, float | str]


@dataclass(frozen=True)
class Measured:
    """One command as its own process: times in seconds, peak memory in bytes.

    When `hidden`, the command used at most `memory`: less than what started it.
    """

    exitcode: int
    walltime: float
    cputime: float
    memory: float
    hidden: bool
    stdout: str
    stderr: str


def measure(
    argv: list[str], *, cwd: Path | None = None, env: dict[str, str], timeout: float = 0
) -> Measured:
    """Run one command through spawn.py; `timeout` is in seconds, and 0 means none.

    Raises TimeoutError, or OSError when the command cannot be started.
    """
    read, write = os.pipe()
    with open(read) as report:
        try:
            p = subprocess.run(
                [sys.executable, "-I", "-S", str(SPAWN), str(write), str(timeout), *argv],
                cwd=cwd,
                env=env,
                pass_fds=(write,),
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
        finally:
            os.close(write)
        text = report.read()
    if not text:
        raise RuntimeError(f"spawn.py reported nothing: {p.stderr}")
    r = json.loads(text)
    if "error" in r:
        raise OSError(r["error"])
    if r["late"]:
        raise TimeoutError
    return Measured(
        exitcode=r["exitcode"],
        walltime=r["walltime"],
        cputime=r["cputime"],
        memory=r["memory"],
        hidden=r["memory"] <= r["floor"],
        stdout=p.stdout,
        stderr=p.stderr,
    )


class Executor(Protocol):
    isolated: bool

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome: ...


def perf_argv(argv: list[str], events: list[str]) -> list[str]:
    if not events:
        return argv
    perf = shutil.which("perf") or "perf"
    return [perf, "stat", "-x,", "--no-big-num", "-e", ",".join(events), "--", *argv]


def worker_argv() -> list[str]:
    """The worker's command: in its own delegated systemd scope on Linux.

    RunExecutor needs a cgroup v2 subtree it may write and that holds no
    other process; a transient scope with Delegate=yes, holding only the
    worker, is that.
    """
    argv = [sys.executable, "-m", "lean_perf.worker"]
    if sys.platform != "linux":
        return argv
    return [
        "systemd-run",
        "--quiet",
        "--scope",
        "--slice=benchexec",
        "-p",
        "Delegate=yes",
        "--",
        *argv,
    ]


class Isolated:
    """The real executor: RunExecutor in a read-only container.

    RunExecutor clones its child, and a clone from a process that already
    runs threads (numpy's and Polars' pools) can hang the child (BenchExec
    issue 656). So the executor lives in a worker process that imports
    nothing but BenchExec, and this class talks to it in JSON lines.
    """

    isolated = True

    def __init__(self) -> None:
        self.worker = subprocess.Popen(
            worker_argv(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome:
        assert self.worker.stdin is not None
        assert self.worker.stdout is not None
        request = {"argv": argv, "cores": cores, "env": env, "events": events}
        try:
            self.worker.stdin.write(json.dumps(request) + "\n")
            self.worker.stdin.flush()
            line = self.worker.stdout.readline()
        except BrokenPipeError:
            line = ""
        if not line:
            raise SystemExit(
                "the runexec worker exited: BenchExec needs cgroup v2 with systemd; "
                "use --unisolated on a machine without them"
            )
        reply = json.loads(line)
        return Outcome(reply["exitcode"], reply["output"], reply["counters"], reply["executor"])


def runexec_once(
    executor: Any, argv: list[str], cores: list[int], env: dict[str, str], events: list[str]
) -> Outcome:
    """One run in the worker process; `executor` is a RunExecutor."""
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "output.log"
        result = executor.execute_run(
            perf_argv(argv, events),
            str(log),
            cores=cores,
            environments={"keepEnv": dict.fromkeys(KEPT, ""), "newEnv": env},
            workingDir=os.getcwd(),
            write_header=False,
        )
        text = log.read_text()
    code = result.get("exitcode")
    exitcode = code.value if code is not None and code.value is not None else -1
    measured: dict[str, float | str] = {}
    for key in ("walltime", "cputime", "memory", "pressure-cpu-some", "terminationreason"):
        if key in result:
            v = result[key]
            measured[key] = v if isinstance(v, str) else float(v)
    return Outcome(exitcode, pairs(text), perf_csv(text), measured)


class Unisolated:
    """No isolation and no counters: for a machine without delegated cgroups or perf.

    Each results file says `isolated: false`, and `check` warns about it.
    Memory is the largest process's peak resident set, where BenchExec gives
    the peak of the run's whole cgroup. It is missing when too small to see.
    """

    isolated = False

    def __call__(
        self, argv: list[str], *, cores: list[int], env: dict[str, str], events: list[str]
    ) -> Outcome:
        m = measure(argv, env={**{k: os.environ[k] for k in KEPT if k in os.environ}, **env})
        used: dict[str, float | str] = {"walltime": m.walltime, "cputime": m.cputime}
        if not m.hidden:
            used["memory"] = m.memory
        return Outcome(m.exitcode, pairs(m.stdout + m.stderr), {}, used)
