"""Pydantic models for every file lean-perf reads or writes."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_EVENTS = 4
DIRECTIVE = re.compile(r"CHECK(-(NEXT|SAME|NOT|DAG|LABEL|EMPTY|COUNT-\d+))?(\{LITERAL\})?:")


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Program(Frozen):
    """One binary and how to build it.

    `build` is an argv run from the root, in which `{out}` stands
    for `out`, the binary's path under the root. `sources` are the files it
    is built from, hashed into each results file.
    """

    build: list[str] = Field(min_length=1)
    out: str
    sources: list[str] = Field(min_length=1)


class Variant(Frozen):
    """One measured command: a program, its arguments, and what to call it."""

    label: str
    program: str
    args: list[str] | None = None
    cores: int = Field(default=1, ge=1)
    pad: int = Field(default=0, ge=0)
    events: str | None = None
    factors: dict[str, str] = {}


class Experiment(Frozen):
    """The variants compared, under one protocol.

    `timer` is the output key holding the program's own time per unit, in
    nanoseconds; without it the run's wall time is used. `unit` is the
    output key counting the units of work (counters are divided by it).
    `counts` are output keys every run of every variant must report alike.
    """

    title: str
    rounds: int = Field(ge=1)
    args: list[str] = []
    events: str = "none"
    timer: str = ""
    unit: str
    counts: list[str] = []
    variants: list[Variant] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_labels(self) -> Experiment:
        labels = [v.label for v in self.variants]
        if len(set(labels)) != len(labels):
            raise ValueError(f"{self.title}: duplicate variant labels")
        return self


class Experiments(Frozen):
    """experiments.toml.

    `events` names sets of perf events, each a map from the metric's name to
    the perf event, one each; "none" is the empty set. `toolchains` maps a tool's name
    to the argv whose first output line records its version. `factors`
    describes each program as a vector of design choices, in full or as
    `base` (another program) plus the choices that differ from it; a
    variant adds its own (what its arguments choose), and its cores and pad
    are implicit factors.
    """

    programs: dict[str, Program]
    events: dict[str, dict[str, str]] = {}
    toolchains: dict[str, list[str]] = {}
    experiments: dict[str, Experiment]
    factors: dict[str, dict[str, str]] = {}

    @model_validator(mode="after")
    def consistent(self) -> Experiments:
        for name, chosen in self.events.items():
            if len(chosen) > MAX_EVENTS:
                raise ValueError(
                    f"event set {name} has {len(chosen)} events; more than {MAX_EVENTS} "
                    "makes perf multiplex the hardware counters"
                )
            for metric, event in chosen.items():
                if "," in event:
                    raise ValueError(
                        f"event set {name}: {metric} = {event!r} is more than one event to perf "
                        "or its output; name one without commas, such as `r5f:u`"
                    )
        sets = {*self.events, "none"}
        for name, e in self.experiments.items():
            for v in e.variants:
                if v.program not in self.programs:
                    raise ValueError(f"{name}/{v.label}: no program {v.program}")
                if (v.events or e.events) not in sets:
                    raise ValueError(f"{name}/{v.label}: no event set {v.events or e.events}")
        return self

    def program_factors(self, name: str) -> dict[str, str]:
        own = dict(self.factors.get(name, {}))
        base = own.pop("base", None)
        return {**(self.program_factors(base) if base else {}), **own}

    def variant_factors(self, experiment: str, label: str) -> dict[str, str]:
        v = next(v for v in self.experiments[experiment].variants if v.label == label)
        implicit = {"threads": str(v.cores), "pad": str(v.pad)}
        return {**implicit, **self.program_factors(v.program), **v.factors}

    def differences(self, experiment: str, of: str, to: str) -> dict[str, tuple[str, str]]:
        """The factors two variants both declare and set differently."""
        a = self.variant_factors(experiment, of)
        b = self.variant_factors(experiment, to)
        return {k: (a[k], b[k]) for k in a.keys() & b.keys() if a[k] != b[k]}

    def event_set(self, name: str) -> dict[str, str]:
        return self.events.get(name, {})

    def metrics(self, experiment: str) -> set[str]:
        """Every metric a claim on this experiment may name."""
        e = self.experiments[experiment]
        names = {"ns", "cpu", "memory", "pressure", *e.counts}
        for v in e.variants:
            names |= set(self.event_set(v.events or e.events))
        if {"instructions", "cycles"} <= names:
            names.add("ipc")
        return names

    @classmethod
    def load(cls, path: Path) -> Experiments:
        return cls.model_validate(tomllib.loads(path.read_text()))


class Band(Frozen):
    low: float
    high: float

    @model_validator(mode="after")
    def ordered(self) -> Band:
        if self.low > self.high:
            raise ValueError("band low above high")
        return self


class Claim(Frozen):
    """A sentence you publish, and what must hold for it.

    kind ratio: median(metric of `of`) / median(metric of `to`) lies in band.
      It names the one factor (`change`) in which `of` and `to` differ, or,
      for a contrast of two wholes by design, what it `compares`.
    kind value: median(metric of `of`) lies in band.
    kind order: the medians of `series` rise (or fall) in the order given.
    kind level: every variant in `series` lies within band times the first.
    kind each: the median of every variant in `series` lies in band.
    kind source: a number taken from another artifact, not reproduced here.
    """

    text: str
    kind: Literal["ratio", "value", "order", "level", "each", "source"]
    experiment: str = ""
    metric: str = "ns"
    of: str = ""
    to: str = ""
    series: list[str] = []
    direction: Literal["rising", "falling"] = "rising"
    band: Band | None = None
    source: str = ""
    change: str = ""
    compares: str = ""

    @model_validator(mode="after")
    def complete(self) -> Claim:
        needs_band = self.kind in ("ratio", "value", "level", "each")
        if needs_band and self.band is None:
            raise ValueError(f"a {self.kind} claim needs a band")
        if self.kind == "ratio" and not (self.of and self.to):
            raise ValueError("a ratio claim needs of and to")
        if self.kind == "ratio" and bool(self.change) == bool(self.compares):
            raise ValueError("a ratio claim names its change or what it compares")
        if self.kind == "value" and not self.of:
            raise ValueError("a value claim needs of")
        if self.kind in ("order", "level", "each") and len(self.series) < 2:
            raise ValueError(f"an {self.kind} claim needs a series of two or more")
        if self.kind == "source" and not self.source:
            raise ValueError("a source claim names its source")
        if self.kind != "source" and not self.experiment:
            raise ValueError(f"a {self.kind} claim names its experiment")
        return self

    def labels(self) -> list[str]:
        return [*self.series, *(x for x in (self.of, self.to) if x)]


class Claims(Frozen):
    claims: dict[str, Claim]

    @classmethod
    def load(cls, path: Path) -> Claims:
        return cls.model_validate(tomllib.loads(path.read_text()))


class Machine(Frozen):
    """`settings` are the frequency boost, the governor, hardware threads and memory (build.py)."""

    name: str
    cpu: str
    cores: int
    kernel: str
    toolchains: dict[str, str]
    sources: dict[str, str] = {}
    settings: dict[str, str] = {}


class IdleCheck(Frozen):
    """The machine as sampled for one second before a round (see idle.py).

    busy and steal are in cores (summed over all CPUs); processes lists every
    other process that used more than 2 percent of a core, as "pid comm cores".
    """

    time: str
    checked: bool = True
    load1: float = 0.0
    busy: float = 0.0
    steal: float = 0.0
    processes: list[str] = Field(default_factory=list)


class Sample(Frozen):
    """One execution of one variant in one round."""

    round: int
    label: str
    exitcode: int
    output: dict[str, str]
    counters: dict[str, float]
    executor: dict[str, float | str]


class Run(Frozen):
    """Everything one experiment produced on one machine."""

    schema_version: int = 1
    experiment: str
    started: str
    machine: Machine
    isolated: bool
    seed: int
    orders: list[list[str]]
    samples: list[Sample]
    idle: list[IdleCheck] = Field(default_factory=list)


class Witness(Frozen):
    """An excerpt of compiler output, and the FileCheck directives it must satisfy.

    The output is a Lean `module`'s IR or generated C (`stage`), or whatever
    the argv `command`, run from the root, prints. The excerpt is the IR of
    each of `functions`, or, for each `select` regex, the lines from its first
    match to the next line matching `end`, or everything. `sources` are hashed
    into the witness's header. `check` holds the directives, one a line:
    FileCheck skips a line it can't read, so a misspelt one is refused here.
    """

    claim: str
    module: str = ""
    stage: Literal["ir", "c"] = "ir"
    functions: list[str] = []
    command: list[str] = []
    sources: list[str] = Field(min_length=1)
    select: list[str] = []
    end: str = "^}"
    version: list[str] = []
    check: str

    @model_validator(mode="after")
    def complete(self) -> Witness:
        if bool(self.module) == bool(self.command):
            raise ValueError("a witness names a Lean module or a command")
        if self.functions and not (self.module and self.stage == "ir"):
            raise ValueError("`functions` picks from a module's IR; use `select` elsewhere")
        if self.functions and self.select:
            raise ValueError("a witness has `functions` or `select`, not both")
        directives = [line.strip() for line in self.check.splitlines() if line.strip()]
        if not directives:
            raise ValueError("a witness carries FileCheck directives")
        for line in directives:
            if not DIRECTIVE.match(line):
                raise ValueError(f"not a FileCheck directive: {line}")
        return self


class Witnesses(Frozen):
    witnesses: dict[str, Witness]

    @classmethod
    def load(cls, path: Path) -> Witnesses:
        return cls.model_validate(tomllib.loads(path.read_text()))
