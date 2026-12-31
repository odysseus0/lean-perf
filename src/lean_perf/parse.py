"""Parsers for a benchmark program's output and for `perf stat -x,`."""

from __future__ import annotations

import re

PAIR = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_:]*)=(\S+)")
MEASUREMENT = re.compile(r"^measurement: (\S+) (\S+)(?: \S+)?$", re.MULTILINE)


def pairs(text: str) -> dict[str, str]:
    """Every `key=value` token of a program's output; a later key wins.

    A line `measurement: <name> <value>[ <unit>]`, which Lean core's own
    benchmarks print, counts as `<name>=<value>`.
    """
    return dict(MEASUREMENT.findall(text)) | dict(PAIR.findall(text))


def perf_csv(text: str) -> dict[str, float]:
    """Counter values from `perf stat -x,` lines: value,unit,event,time,percent.

    A counter perf could not read (`<not counted>`, `<not supported>`) is left
    out, so a missing key means missing, never zero. Each event's percent of
    the run its counter was live goes under `running:<event>`; below 100,
    perf multiplexed the counters and scaled the value.
    """
    out: dict[str, float] = {}
    for line in text.splitlines():
        fields = line.split(",")
        if len(fields) < 3:
            continue
        value, event = fields[0], fields[2]
        try:
            out[event] = float(value)
        except ValueError:
            continue
        if len(fields) > 4:
            try:
                out[f"running:{event}"] = float(fields[4])
            except ValueError:
                continue
    return out


def count(text: str, unit: str) -> int | None:
    """How many of `unit` a program says it did: `unit=9`, `"unit": 9` or `9 unit`."""
    word = re.escape(unit)
    found = pairs(text).get(unit)
    if found is None:
        m = re.search(rf'"{word}"\s*:\s*(\d+)', text) or re.search(rf"(\d[\d,_]*)\s+{word}\b", text)
        found = m[1] if m else ""
    digits = re.sub(r"[,_]", "", found)
    return int(digits) if digits.isdigit() else None
