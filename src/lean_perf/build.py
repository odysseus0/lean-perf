"""Build every program from source, and describe the machine."""

from __future__ import annotations

import hashlib
import os
import platform
import subprocess
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from lean_perf.models import Experiments, Machine, Program


def sh(argv: list[str], cwd: Path) -> str:
    print("+", " ".join(argv), flush=True)
    p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        raise SystemExit(f"failed ({p.returncode}): {' '.join(argv)}\n{p.stdout}{p.stderr}")
    return p.stdout


def build_one(root: Path, p: Program) -> Path:
    out = root / p.out
    out.parent.mkdir(parents=True, exist_ok=True)
    sh([a.replace("{out}", p.out) for a in p.build], root)
    return out


def build(root: Path, experiments: Experiments) -> dict[str, Path]:
    return {name: build_one(root, p) for name, p in experiments.programs.items()}


def first_line(argv: list[str], cwd: Path) -> str:
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return "absent"
    if p.returncode != 0:
        return "unknown"
    text = (p.stdout or p.stderr).strip()
    return text.splitlines()[0] if text else ""


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "not installed"


def _first(paths: dict[str, dict[str, str]]) -> str:
    """The meaning of the first of these kernel files that exists, or "unknown"."""
    for path, meaning in paths.items():
        try:
            text = Path(path).read_text().strip()
        except OSError:
            continue
        return meaning.get(text, text)
    return "unknown"


def settings() -> dict[str, str]:
    """What else changes a time on this machine; the boost files are the ones BenchExec reads."""
    cpu = "/sys/devices/system/cpu"
    try:
        memory = str(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
    except OSError, ValueError:
        memory = "unknown"
    return {
        "boost": _first(
            {
                f"{cpu}/cpufreq/boost": {"0": "off", "1": "on"},
                f"{cpu}/intel_pstate/no_turbo": {"0": "on", "1": "off"},
            }
        ),
        "governor": _first({f"{cpu}/cpu0/cpufreq/scaling_governor": {}}),
        "hardware threads": _first({f"{cpu}/smt/active": {"0": "off", "1": "on"}}),
        "memory": memory,
    }


def machine(root: Path, name: str, experiments: Experiments) -> Machine:
    cpu = platform.processor()
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        cpu = next(
            (
                line.split(":", 1)[1].strip()
                for line in cpuinfo.read_text().splitlines()
                if line.startswith("model name")
            ),
            cpu,
        )
    sources = sorted({s for p in experiments.programs.values() for s in p.sources})
    return Machine(
        name=name,
        cpu=cpu,
        cores=os.cpu_count() or 0,
        kernel=platform.release(),
        toolchains={"python": platform.python_version()}
        | {name: _version(name) for name in ("lean-perf", "benchexec")}
        | {tool: first_line(argv, root) for tool, argv in experiments.toolchains.items()},
        sources={s: digest(root / s) for s in sources},
        settings=settings(),
    )
