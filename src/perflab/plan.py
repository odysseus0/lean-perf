"""Randomized multiple interleaved trials (Abedi and Brecht, ICPE 2017).

Each round runs every variant once, in an order drawn afresh from a seeded
generator, so periodic interference on a shared host falls on no variant
more than another.
"""

from __future__ import annotations

import numpy as np


def orders(labels: list[str], rounds: int, seed: int) -> list[list[str]]:
    rng = np.random.default_rng(seed)
    return [[labels[i] for i in rng.permutation(len(labels))] for _ in range(rounds)]
