import subprocess
from pathlib import Path

from lean_perf.check import check
from lean_perf.idle import observe


def test_strict_check_fails_on_an_unmeasured_claim(tmp_path: Path) -> None:
    (tmp_path / "claims.toml").write_text(
        '[claims.c]\ntext = ""\nkind = "value"\nexperiment = "e"\nof = "a"\n'
        "band = { low = 1, high = 2 }\n"
    )
    assert check(tmp_path, tmp_path) == 0
    assert check(tmp_path, tmp_path, strict=True) == 1


def test_observe_returns_whatever_the_load() -> None:
    lines: list[str] = []
    busy = subprocess.Popen(["sh", "-c", "while :; do :; done"])
    try:
        seen = observe(lines.append)
    finally:
        busy.kill()
        busy.wait()
    assert not seen.checked or (seen.busy > 0.1 and "measuring anyway" in lines[0])
