"""Run every detector over a company's books: rules, Isolation Forest and the statistical one.

Besides the signals it keeps what the learned model needs for each record: its features, how
unusual the Isolation Forest found it and its strongest robust z-score.
"""

from dataclasses import dataclass, field

import pandas as pd

from app.ml.anomaly import anomaly_signals, group_scores, groups
from app.ml.frames import Frames
from app.ml.params import DetectionParams
from app.ml.rules import run_rules
from app.ml.signals import Signal
from app.ml.statistical import StatScore, run_statistical, stat_scores

Key = tuple[str, int]


@dataclass
class Assessment:
    signals: list[Signal] = field(default_factory=list)
    features: dict[Key, dict[str, float]] = field(default_factory=dict)
    group: dict[Key, str] = field(default_factory=dict)  # sales_invoices, payments_in, ...
    percentile: dict[Key, float] = field(default_factory=dict)  # Isolation Forest
    stat: dict[Key, StatScore] = field(default_factory=dict)
    # records each group's Isolation Forest scored; 0 where the group is too small
    model_scored: dict[str, int] = field(default_factory=dict)

    def signals_of(self) -> dict[Key, list[Signal]]:
        found: dict[Key, list[Signal]] = {}
        for signal in self.signals:
            found.setdefault((signal.entity_type, signal.entity_id), []).append(signal)
        return found


def assess(
    frames: Frames,
    params: DetectionParams,
    fit_before: pd.Timestamp | None = None,
    since: pd.Timestamp | None = None,
) -> Assessment:
    """Signals and figures for every record. When replaying the past, `fit_before` keeps the
    records being judged out of the model's training data, and only records from `since` on get
    statistical scores (the others are not asked about)."""
    result = Assessment(signals=run_rules(frames, params.rules))
    result.stat = stat_scores(frames, params.stat, since)
    result.signals += run_statistical(result.stat, params.stat)
    for group in groups(frames):
        keys = [(group.entity_type, int(i)) for i in group.ids]
        result.features.update(zip(keys, group.features.to_dict("records"), strict=True))
        result.group.update(dict.fromkeys(keys, group.key))
        scores = group_scores(group, "isolation_forest", params.model, fit_before)
        result.model_scored[group.key] = 0 if scores is None else len(keys)
        if scores is not None:
            raw, percentile = scores
            result.percentile.update(zip(keys, (float(p) for p in percentile), strict=True))
            result.signals += anomaly_signals(group, raw, percentile, params.model)
    return result
