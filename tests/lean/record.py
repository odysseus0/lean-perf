"""Record the programs of Waste.lean again: `uv run --project ../.. python record.py [case...]`."""

import json
import sys
from pathlib import Path

from lean_perf import record, redundancy

HERE = Path(__file__).parent
# How many items each program does. `rc` runs four tasks.
ITEMS = {
    "copy": 2000, "copy-clean": 4000000,
    "alloc": 800000, "alloc-clean": 8000000,
    "nat": 2000000, "nat-clean": 8000000,
    "closure": 800000, "closure-clean": 8000000,
    "rc": 400000, "rc-clean": 4000000,
    "redundancy": 80000, "redundancy-clean": 80000,
    "literal": 800000,
}  # fmt: skip


def main(only: list[str]) -> None:
    (HERE / "profiles").mkdir(exist_ok=True)
    for case, items in ITEMS.items():
        if only and case not in only:
            continue
        p = record.record([".lake/build/bin/waste", case, str(items)], HERE)
        # A build without inlining, where every function's arguments can be read.
        whole = record.record([".lake/build/bin/waste-calls", case, str(items // 4)], HERE)
        seen = json.dumps(redundancy.look(whole, HERE))
        for name, text in {
            case: p.model_dump_json(),
            f"{case}.calls": whole.model_dump_json(),
            f"{case}.seen": seen,
        }.items():
            (HERE / "profiles" / f"{name}.json").write_text(text + "\n")
        print(case, flush=True)


main(sys.argv[1:])
