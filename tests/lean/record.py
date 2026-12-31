"""Record the programs of Waste.lean again: `uv run --project ../.. python record.py [case...]`."""

import sys
import tomllib
from pathlib import Path

from lean_perf import record, repeats

HERE = Path(__file__).parent


def main(only: list[str]) -> None:
    sizes: dict[str, list[int]] = tomllib.loads((HERE / "waste.toml").read_text())
    (HERE / "recordings").mkdir(exist_ok=True)
    for case, (small, large) in sizes.items():
        if only and case not in only:
            continue
        commands = [f".lake/build/bin/waste {case} {n}" for n in (small, large)]
        found = record.record(HERE, commands, "items")
        # A build without inlining, where every function's arguments can be read.
        (whole,) = record.record(HERE, [f".lake/build/bin/waste-calls {case} {small}"], "items")
        whole.functions = [f for f in whole.functions if f.calls >= 1000]
        seen = repeats.look(HERE, whole)
        for name, text in {
            "small": found[0].model_dump_json(),
            "large": found[1].model_dump_json(),
            "calls": whole.model_dump_json(),
            "seen": repeats.SEEN.dump_json(seen).decode(),
        }.items():
            (HERE / "recordings" / f"{case}.{name}.json").write_text(text + "\n")
        print(case, flush=True)


main(sys.argv[1:])
