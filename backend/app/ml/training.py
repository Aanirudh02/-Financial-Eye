"""Learn from a company's closed cases: signal weights and, with enough cases, a ranking model.

The oldest four fifths of the cases (by closing time) are learned from; the newest fifth only
checks the result, against the version in use. So no label from after the training cutoff is ever
trained on, and the check is on cases the model has not seen. A case that shares a duplicate pair
with a training case is left out of the check.

Only this company's cases are used: the session is scoped to it, and every query filters by it.
"""

from dataclasses import dataclass, replace
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ml import supervised
from app.ml.feedback import MIN_REVIEWED, counts_by_code, learned_weights
from app.ml.frames import Frames, load
from app.ml.history import replay_month
from app.ml.metrics import bootstrap, pr_auc, precision_at
from app.ml.params import STANDARD_WEIGHTS, DetectionParams
from app.ml.scoring import LEARNED, combine, reweigh
from app.ml.signals import Signal
from app.models import CLOSED_STATUSES, Alert, AlertSignal, MlModel
from app.services import model_versions
from app.services.alerts import records_for

Key = tuple[str, int]

CHECK_SHARE = 0.2
MIN_CHECK = 20
# replaying the books month by month is the slow part; older cases say less about today anyway
MAX_MONTHS = 36
MAX_RECORDS = 50_000

NO_CHECK = (
    "The newest closed cases cannot check a new version yet: they need real problems and false "
    "alarms, closed after the ones learned from"
)


@dataclass
class Case:
    key: Key
    real: bool  # resolved (a real problem) or a false alarm
    closed_at: datetime
    date: pd.Timestamp
    signals: list[Signal]  # as stored on the alert
    pair: set[str]  # reference codes of the record and, for a duplicate, its original


def closed_cases(db: Session, company_id: int) -> list[Case]:
    """Every closed case that still has its signals, oldest closing first."""
    alerts = list(
        db.scalars(
            select(Alert)
            .where(Alert.company_id == company_id, Alert.status.in_(CLOSED_STATUSES))
            .order_by(Alert.closed_at, Alert.id)
        )
    )
    by_alert: dict[int, list[AlertSignal]] = {}
    for signal in db.scalars(
        select(AlertSignal)
        .where(
            AlertSignal.company_id == company_id,
            AlertSignal.alert_id.in_([a.id for a in alerts]),
            AlertSignal.code != LEARNED,
        )
        .order_by(AlertSignal.id)
    ):
        by_alert.setdefault(signal.alert_id, []).append(signal)
    records = records_for(db, company_id, [(a.entity_type, a.entity_id) for a in alerts])
    cases = []
    for alert in alerts:
        key = (alert.entity_type, alert.entity_id)
        stored, record = by_alert.get(alert.id), records.get(key)
        if not stored or record is None:
            continue
        pair = {record.ref_code}
        for signal in stored:
            if signal.code.startswith("DUP_"):
                pair |= set((signal.evidence or {}).get("related", []))
        cases.append(
            Case(
                key=key,
                real=alert.status == "resolved",
                closed_at=alert.closed_at,
                date=pd.Timestamp(record.date),
                signals=[Signal(*key, s.code, s.source, s.points, s.message) for s in stored],
                pair=pair,
            )
        )
    return cases


def split(cases: list[Case]) -> tuple[list[Case], list[Case]]:
    """(to learn from, to check on), by closing time."""
    check = max(round(len(cases) * CHECK_SHARE), MIN_CHECK)
    if len(cases) <= check:
        return cases, []
    cutoff = cases[-check - 1].closed_at
    train = [c for c in cases if c.closed_at <= cutoff]
    seen = set().union(*(c.pair for c in train))
    return train, [c for c in cases if c.closed_at > cutoff and not c.pair & seen]


def compare(labels: np.ndarray, new: np.ndarray, current: np.ndarray) -> dict:
    """Both rankings on the check cases. Precision is taken at 50, or at half of them if fewer
    than 100, because at "all of them" every ranking is equal."""
    k = min(50, max(len(labels) // 2, 1))
    figures = {}
    for name, score in (("new", new), ("current", current)):
        low, high = bootstrap(pr_auc, labels, score)
        figures[name] = {
            "pr_auc": round(pr_auc(labels, score), 3),
            "pr_auc_range": [round(low, 3), round(high, 3)],
            "precision_at_k": round(precision_at(k)(labels, score), 3),
        }
    return {
        "checked_on": len(labels),
        "checked_real": int(labels.sum()),
        "k": k,
        **figures,
        "not_worse": figures["new"]["precision_at_k"] >= figures["current"]["precision_at_k"],
    }


def _labels(cases: list[Case]) -> np.ndarray:
    return np.array([int(c.real) for c in cases])


def _usable_check(cases: list[Case]) -> bool:
    labels = _labels(cases)
    return len(labels) >= MIN_CHECK // 2 and 0 < labels.sum() < len(labels)


def _learned_from(train: list[Case]) -> dict:
    return {"cases": len(train), "cases_real": int(_labels(train).sum())}


def train_weights(
    db: Session, company_id: int, cases: list[Case], current: dict[str, int], user_id: int | None
) -> dict:
    """A candidate with weights learned from the closed cases, or the reason there is none."""
    train, check = split(cases)
    judged = [({s.code for s in c.signals}, c.real) for c in train]
    counts = counts_by_code(judged)
    if not any(n >= MIN_REVIEWED for n, _ in counts.values()):
        return {"skipped": f"No reason has been on {MIN_REVIEWED} closed cases yet"}
    weights = learned_weights(judged)
    if weights == current:
        return {"skipped": "The closed cases confirm the weights in use"}
    if not _usable_check(check):
        return {"skipped": NO_CHECK}

    def scores(with_weights: dict[str, int]) -> np.ndarray:
        # stored points carry the weights of their run: start again from the standard ones
        return np.array([
            combine(reweigh(
                [replace(s, points=STANDARD_WEIGHTS.get(s.code, s.points)) for s in c.signals],
                with_weights,
            ))
            for c in check
        ], dtype=float)  # fmt: skip

    row = model_versions.add_version(
        db,
        company_id,
        "aggregator",
        params={
            "method": "noisy_or",
            "source": "closed_cases",
            "weights": weights,
            "counts": {code: list(pair) for code, pair in sorted(counts.items())},
        },
        features=[],
        metrics=compare(_labels(check), scores(weights), scores(current)) | _learned_from(train),
        train_from=train[0].closed_at,
        train_to=train[-1].closed_at,
        user_id=user_id,
    )
    return {"version": row.version}


def replayed_rows(
    frames: Frames, params: DetectionParams, cases: list[Case]
) -> dict[Key, tuple[list[float], list[Signal]]]:
    """{record: (features, signals)} as they were in the record's own month. Cases that had no
    signal then (a finding that needed later records) are left out."""
    by_month: dict[pd.Period, list[Case]] = {}
    for case in cases:
        by_month.setdefault(case.date.to_period("M"), []).append(case)
    rows = {}
    for month in sorted(by_month)[-MAX_MONTHS:]:
        _, found = replay_month(frames, params, month)
        signals = found.signals_of()
        for case in by_month[month]:
            if own := signals.get(case.key):
                rows[case.key] = (supervised.row(case.key, own, found), own)
    return rows


def train_ranking(
    db: Session,
    company_id: int,
    cases: list[Case],
    params: DetectionParams,
    weights: dict[str, int],
    current: MlModel | None,
    user_id: int | None,
) -> dict:
    """A candidate ranking model, or the reason there is none."""
    train, _ = split(cases)
    need = (
        f"It needs {supervised.MIN_CASES} closed cases to learn from, at least "
        f"{supervised.MIN_REAL} of them real problems and {supervised.MIN_FALSE} false alarms"
    )
    if not supervised.enough(_labels(train)):  # before the slow part
        return {"skipped": f"{need}; there are {len(train)}"}
    frames = load(db, company_id, {c.key[1] for c in cases if c.key[0] == "invoice"})
    if len(frames.invoices) + len(frames.payments) > MAX_RECORDS:
        return {"skipped": f"There are more than {MAX_RECORDS:,} records, too many to replay"}
    rows = replayed_rows(frames, params, cases)
    train, check = split([c for c in cases if c.key in rows])
    if not supervised.enough(_labels(train)):
        return {"skipped": f"{need}; {len(train)} were already visible in their own month"}
    if not _usable_check(check):
        return {"skipped": NO_CHECK}

    learned = supervised.fit(np.array([rows[c.key][0] for c in train]), _labels(train))
    check_rows = np.array([rows[c.key][0] for c in check])
    in_use = (
        supervised.LearnedModel.from_dict(current.params, current.features) if current else None
    )
    if in_use is not None:
        old = in_use.predict(check_rows)
    else:
        old = np.array([combine(reweigh(rows[c.key][1], weights)) for c in check], dtype=float)
    row = model_versions.add_version(
        db,
        company_id,
        "supervised",
        params=learned.as_dict(),
        features=supervised.FEATURES,
        metrics=compare(_labels(check), learned.predict(check_rows), old) | _learned_from(train),
        train_from=train[0].closed_at,
        train_to=train[-1].closed_at,
        user_id=user_id,
    )
    return {"version": row.version}


def train(
    db: Session, company_id: int, params: DetectionParams, in_use: dict[str, MlModel]
) -> dict:
    """New candidates from the closed cases: what was learned, or why nothing was."""
    cases = closed_cases(db, company_id)
    weights = in_use["aggregator"].params["weights"]
    ranking = in_use.get("supervised")
    return {
        "aggregator": train_weights(db, company_id, cases, weights, params.user_id),
        "supervised": train_ranking(
            db, company_id, cases, params, weights, ranking, params.user_id
        ),
    }
