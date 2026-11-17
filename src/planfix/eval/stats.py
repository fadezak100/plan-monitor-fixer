"""Cluster bootstrap for means and paired differences.

Failed plans from the same task family (same customer and orders, plain and long form,
three runs) are not independent, so whole families are resampled with replacement. With
few clusters the percentile interval is approximate; report the cluster count with it.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Sequence


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def cluster_bootstrap(
    values: Sequence[float],
    clusters: Sequence[str],
    n_boot: int = 10_000,
    seed: int = 884,
    level: float = 0.95,
) -> tuple[float, float, float]:
    """Mean of `values` with a percentile CI, resampling clusters. Returns (mean, lo, hi).

    For a paired comparison pass the per-item differences as `values`.
    """
    if len(values) != len(clusters) or not values:
        raise ValueError("values and clusters must be non-empty and the same length")
    groups: dict[str, list[float]] = defaultdict(list)
    for v, c in zip(values, clusters):
        groups[c].append(v)
    sums = [(sum(g), len(g)) for g in groups.values()]
    rng = random.Random(seed)
    means = []
    for _ in range(n_boot):
        draw = rng.choices(sums, k=len(sums))
        means.append(sum(s for s, _ in draw) / sum(n for _, n in draw))
    means.sort()
    tail = (1 - level) / 2
    lo = means[int(tail * n_boot)]
    hi = means[min(n_boot - 1, int((1 - tail) * n_boot))]
    return _mean(values), lo, hi
