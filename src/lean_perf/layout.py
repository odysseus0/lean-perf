"""Runs `#layout`, the command that Layout.lean defines, on types that a Lean module can name."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

from lean_perf.ir import lake

COMMAND = Path(__file__).with_name("Layout.lean")
POSITION = re.compile(r"^.*?:\d+:\d+: info: ", re.MULTILINE)


def show(root: Path, module: str, types: list[str], depth: int) -> str:
    """What `lean-perf layout` prints. The project gets no new file and no new dependency."""
    lake(root, "build", f"+{module}")
    asked = "\n".join(f"#layout (depth := {depth}) {t}" for t in types)
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "Layout.lean"
        source.write_text(f"import {module}\n{COMMAND.read_text()}\n{asked}\n")
        return POSITION.sub("", lake(root, "lean", str(source))).rstrip()
