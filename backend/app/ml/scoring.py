"""Combine a record's signals into a review priority (docs/ML_PIPELINE.md, section 4).

risk_score = min(100, strongest signal + 10 for each other signal). A model-only flag is capped
below High. The score orders the review queue; it is not a probability of fraud.
"""

from collections import defaultdict
from dataclasses import dataclass

from app.ml.params import LEVELS, MODEL_ONLY_CAP
from app.ml.signals import EntityType, Signal


@dataclass(frozen=True)
class Scored:
    entity_type: EntityType
    entity_id: int
    risk_score: int
    risk_level: str | None  # None below the lowest level: no alert
    signals: list[Signal]


def level_for(score: int) -> str | None:
    return next((name for name, low in LEVELS if score >= low), None)


def combine(signals: list[Signal]) -> int:
    ordered = sorted(signals, key=lambda s: s.points, reverse=True)
    score = min(100, ordered[0].points + 10 * (len(ordered) - 1))
    if all(s.source == "ml" for s in signals):
        score = min(score, MODEL_ONLY_CAP)
    return score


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
