"""Combine a record's signals into a review priority (docs/ML_PIPELINE.md, section 4).

Each signal's points say how often a record with that signal alone was a real problem. Signals are
combined as independent reasons (a "noisy OR"): the chance that at least one of them is right,

    risk_score = 100 x (1 - (1 - p1/100) x (1 - p2/100) x ...)

so 60 and 45 make 78. A flag raised only by models is capped below High. The score orders the
review queue; it is not a probability of fraud.

A company with enough reviewed alerts may switch on a model learned from them
(app/ml/supervised.py). It then sets the score, and its reasons are added to the alert.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import prod

from app.ml.params import LEVELS, MODEL_ONLY_CAP, STANDARD_WEIGHTS
from app.ml.signals import EntityType, Signal

# the learned model's entry among an alert's signals: it ranks, it is not a reason of its own
LEARNED = "REVIEW_MODEL"
LOWEST_ALERT = LEVELS[-1][1]


@dataclass(frozen=True)
class Scored:
    entity_type: EntityType
    entity_id: int
    risk_score: int
    risk_level: str | None  # None below the lowest level: no alert
    signals: list[Signal]


def level_for(score: int) -> str | None:
    return next((name for name, low in LEVELS if score >= low), None)


def noisy_or(points: Iterable[float]) -> float:
    return 100 * (1 - prod(1 - p / 100 for p in points))


def reweigh(signals: list[Signal], weights: dict[str, int]) -> list[Signal]:
    """The signals with this company's weights. A code's variants move by the same factor."""
    out = []
    for signal in signals:
        standard = STANDARD_WEIGHTS.get(signal.code)
        weight = weights.get(signal.code, standard)
        if standard and weight != standard:
            points = min(max(round(signal.points * weight / standard), LOWEST_ALERT), 97)
            signal = replace(signal, points=points)
        out.append(signal)
    return out


def combine(signals: list[Signal]) -> int:
    return cap(round(noisy_or(s.points for s in signals)), signals)


def cap(score: int, signals: list[Signal]) -> int:
    """A model-only flag is never High: it needs support from at least one rule."""
    if all(s.source == "ml" for s in signals):
        return min(score, MODEL_ONLY_CAP)
    return min(score, 100)


def score_all(signals: list[Signal]) -> list[Scored]:
    by_record: dict[tuple[str, int], list[Signal]] = defaultdict(list)
    for signal in signals:
        by_record[(signal.entity_type, signal.entity_id)].append(signal)
    results = []
    for (entity_type, entity_id), found in by_record.items():
        score = combine(found)
        ordered = sorted(found, key=lambda s: (-s.points, s.code))
        results.append(Scored(entity_type, entity_id, score, level_for(score), ordered))  # type: ignore[arg-type]
    return results
