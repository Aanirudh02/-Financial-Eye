"""How good a ranking of records is, for evaluation and for comparing model versions.

`truth` is 1 for a real problem and 0 for a false alarm. Counts are small, so a figure comes with
a bootstrap range: what it could have been had the records been drawn a little differently.
"""

from collections.abc import Callable

import numpy as np
from sklearn.metrics import average_precision_score

Metric = Callable[[np.ndarray, np.ndarray], float]


def pr_auc(truth: np.ndarray, score: np.ndarray) -> float:
    """Average precision: 1.0 when every real problem ranks above every other record."""
    return float(average_precision_score(truth, score)) if truth.any() else float("nan")


def precision_at(k: int) -> Metric:
    """The share of real problems among the k highest scores. Records tied at the cut count by
    their average, so the order of equal scores does not matter."""

    def metric(truth: np.ndarray, score: np.ndarray) -> float:
        size = min(k, len(score))
        if size == 0:
            return float("nan")
        cut = np.sort(score)[::-1][size - 1]
        above, tied = score > cut, score == cut
        room = size - int(above.sum())
        return float((truth[above].sum() + room * truth[tied].mean()) / size)

    return metric


def at_threshold(truth: np.ndarray, score: np.ndarray, threshold: float) -> dict[str, float]:
    """Precision, recall, F1 and false-positive rate when everything at or above it is flagged."""
    flagged = score >= threshold
    hits = int(truth[flagged].sum())
    precision = hits / flagged.sum() if flagged.any() else 0.0
    recall = hits / truth.sum() if truth.any() else 0.0
    clean = int((truth == 0).sum())
    return {
        "flagged": int(flagged.sum()),
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(2 * precision * recall / (precision + recall)) if hits else 0.0,
        "false_positive_rate": float((flagged & (truth == 0)).sum() / clean) if clean else 0.0,
    }


def _resamples(truth: np.ndarray, draws: int, seed: int):
    rng = np.random.default_rng(seed)
    for _ in range(draws):
        rows = rng.integers(0, len(truth), len(truth))
        if truth[rows].any():
            yield rows


def bootstrap(
    metric: Metric, truth: np.ndarray, score: np.ndarray, draws: int = 500, seed: int = 0
) -> tuple[float, float]:
    """The middle 90% of the metric over resampled records."""
    values = [metric(truth[rows], score[rows]) for rows in _resamples(truth, draws, seed)]
    if not values:
        return float("nan"), float("nan")
    low, high = np.percentile(values, [5, 95])
    return float(low), float(high)


def bootstrap_gain(
    metric: Metric,
    truth: np.ndarray,
    new: np.ndarray,
    old: np.ndarray,
    draws: int = 500,
    seed: int = 0,
) -> tuple[float, float, float]:
    """(gain of `new` over `old`, low, high), both measured on the same resampled records. `new`
    is better beyond chance only when `low` is above zero."""
    gains = [
        metric(truth[rows], new[rows]) - metric(truth[rows], old[rows])
        for rows in _resamples(truth, draws, seed)
    ]
    if not gains:
        return float("nan"), float("nan"), float("nan")
    low, high = np.percentile(gains, [5, 95])
    return metric(truth, new) - metric(truth, old), float(low), float(high)
