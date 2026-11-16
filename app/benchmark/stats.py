"""Small, dependency-free statistics for benchmark analysis.

* ``wilson`` - Wilson score interval for a binomial proportion (better than the normal
  approximation for small n and rates near 0 or 1).
* ``cluster_bootstrap_*`` - percentile bootstrap that resamples CASES (clusters), so repeated
  trials of the same case are not treated as independent observations.
* ``mcnemar_exact`` - exact (binomial) McNemar test on discordant pairs of a paired design.
* ``holm`` - Holm-Bonferroni adjustment within a family of comparisons.
"""

from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence

Z_95 = 1.959963984540054


def wilson(successes: int, n: int, z: float = Z_95) -> tuple[float | None, float | None]:
    if n <= 0:
        return None, None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolation percentile (q in [0, 100])."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * q / 100
    low, high = math.floor(rank), math.ceil(rank)
    return float(ordered[low] + (ordered[high] - ordered[low]) * (rank - low))


def _ci(samples: list[float], alpha: float) -> tuple[float | None, float | None]:
    low, high = percentile(samples, 100 * alpha / 2), percentile(samples, 100 * (1 - alpha / 2))
    return (
        round(low, 4) if low is not None else None,
        round(high, 4) if high is not None else None,
    )


def cluster_bootstrap_mean(
    clusters: Mapping[str, Sequence[float]],
    *,
    iterations: int = 2000,
    seed: int = 20260101,
    alpha: float = 0.05,
) -> tuple[float | None, float | None]:
    keys = [k for k, v in clusters.items() if v]
    if not keys:
        return None, None
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    samples = []
    for _ in range(iterations):
        drawn = [clusters[rng.choice(keys)] for _ in keys]
        values = [v for cluster in drawn for v in cluster]
        samples.append(sum(values) / len(values))
    return _ci(samples, alpha)


def cluster_bootstrap_difference(
    pairs: Mapping[str, Sequence[tuple[float, float]]],
    *,
    iterations: int = 2000,
    seed: int = 20260101,
    alpha: float = 0.05,
) -> tuple[float | None, float | None]:
    """CI of mean(a - b) over paired observations, resampling cases."""
    diffs = {k: [a - b for a, b in v] for k, v in pairs.items() if v}
    return cluster_bootstrap_mean(diffs, iterations=iterations, seed=seed, alpha=alpha)


def mcnemar_exact(b: int, c: int) -> float:
    """Two-sided exact McNemar p-value; b, c = discordant pair counts."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail: float = sum(math.comb(n, i) for i in range(k + 1)) / float(2**n)
    return min(1.0, 2 * tail)


def sign_flip_test(
    differences: Sequence[float],
    *,
    exact_limit: int = 20,
    iterations: int = 100_000,
    seed: int = 20260101,
) -> tuple[float, str]:
    """Two-sided paired permutation (sign-flip) test of mean difference = 0.

    One value per case (e.g. the case's mean success difference over its repetitions), so
    repetitions are never treated as independent. Under H0 every case's difference is equally
    likely to have either sign. Exact enumeration up to ``exact_limit`` non-zero cases, Monte
    Carlo with a fixed seed above (returned method says which). With one repetition and binary
    outcomes this is the exact McNemar / sign test.
    """
    values = [d for d in differences if d != 0]
    n = len(values)
    if n == 0:
        return 1.0, "exact"
    observed = abs(sum(values))
    tolerance = 1e-12
    if n <= exact_limit:
        hits = 0
        for mask in range(2**n):
            total = sum(-v if (mask >> i) & 1 else v for i, v in enumerate(values))
            hits += abs(total) >= observed - tolerance
        return min(1.0, hits / 2**n), "exact"
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    hits = 0
    for _ in range(iterations):
        total = sum(v if rng.random() < 0.5 else -v for v in values)
        hits += abs(total) >= observed - tolerance
    return min(1.0, (hits + 1) / (iterations + 1)), "monte_carlo"


def holm(pvalues: Mapping[str, float]) -> dict[str, float]:
    """Holm-Bonferroni adjusted p-values (monotone, capped at 1)."""
    ordered = sorted(pvalues.items(), key=lambda kv: kv[1])
    m = len(ordered)
    adjusted: dict[str, float] = {}
    running = 0.0
    for i, (key, p) in enumerate(ordered):
        running = max(running, min(1.0, (m - i) * p))
        adjusted[key] = round(running, 6)
    return adjusted
