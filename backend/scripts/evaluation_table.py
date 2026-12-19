"""One row per record of a generated company: what detection said then, the record's features,
and the truth from the answer key. scripts/evaluate_models.py works on this table.

Each month is replayed (app/ml/history.py), so nothing a detector says uses later records. The
Isolation Forest and Local Outlier Factor learn only from records dated before the month they
score, and never from a record after the training window.
"""

from concurrent.futures import ProcessPoolExecutor

import pandas as pd
from threadpoolctl import threadpool_limits

from app.ml import supervised
from app.ml.anomaly import group_scores, groups
from app.ml.frames import Frames
from app.ml.history import month_view, replay_month
from app.ml.params import DetectionParams
from scripts.evaluation_data import Truth, frames_of
from scripts.generate_data import generate

TRAIN_MONTHS = 24  # months 1-24 train, 25-30 validate, 31-36 test
WINDOWS = {"validate": (25, 30), "test": (31, 36)}


def _one_thread() -> None:
    """Each worker keeps to one core; otherwise every one of them starts a thread per core."""
    threadpool_limits(1)


def _month_rows(
    args: tuple[Frames, DetectionParams, pd.Period, pd.Timestamp, bool],
) -> list[dict]:
    frames, params, month, train_end, with_lof = args
    wanted, found = replay_month(frames, params, month, train_end)
    signals = found.signals_of()
    rows = {}
    for key in sorted(wanted):
        own = signals.get(key, [])
        rows[key] = {
            "entity": key[0],
            "id": key[1],
            "signals": own,
            "isolation_forest": found.percentile.get(key, 0.0),
            "statistical": found.stat[key].z if key in found.stat else 0.0,
            "lof": 0.0,
            "features": supervised.row(key, own, found) if own else None,
        }
    if with_lof:
        fit_before = min(month.start_time, train_end)
        for group in groups(month_view(frames, month)):
            scores = group_scores(group, "lof", params.model, fit_before)
            if scores is None:
                continue
            for record_id, percentile in zip(group.ids, scores[1], strict=True):
                key = (group.entity_type, int(record_id))
                if key in rows:
                    rows[key]["lof"] = float(percentile)
    return list(rows.values())


def _label(row: dict, truth: Truth, shift_parties: dict[int, pd.Timestamp]) -> float | None:
    """1 planted, 0 not, None left out: planted, but not visible yet in that month."""
    key = (row["entity"], row["id"])
    codes = {s.code for s in row["signals"]}
    kind = truth.planted.get(key)
    if kind == "behaviour_shift" or key in truth.not_visible_before:
        # a change of behaviour shows after a few records, a shared detail once both parties exist
        both_known = (
            key in truth.not_visible_before and row["date"] >= truth.not_visible_before[key]
        )
        return 1.0 if codes or both_known else None
    if kind is not None:
        return 1.0
    start = shift_parties.get(row["party_id"])
    if start is not None and row["date"] >= start and "BEHAVIOUR_SHIFT" in codes:
        return 1.0  # the party's shift, noticed on a record after the planted ones
    return 0.0


def build(
    seed: int, size: str = "large", last_month: int = 30, workers: int = 5, with_lof: bool = False
) -> pd.DataFrame:
    """The table for months 1 to `last_month` of a 36-month history. The test window (31-36) is
    left out unless asked for: it is looked at once."""
    params = DetectionParams()
    frames, truth = frames_of(generate(seed, size=size, months=36))
    first = min(frames.invoices["invoice_date"].min(), frames.payments["payment_date"].min())
    periods = [first.to_period("M") + n for n in range(last_month)]
    train_end = (first.to_period("M") + TRAIN_MONTHS).start_time
    jobs = [(frames, params, period, train_end, with_lof) for period in periods]
    with ProcessPoolExecutor(workers, initializer=_one_thread) as pool:
        # the latest months cost most: hand them out first
        results = list(pool.map(_month_rows, jobs[::-1]))[::-1]
    rows = [{**row, "month": n} for n, month in enumerate(results, 1) for row in month]

    dates, parties = {}, {}
    for entity, frame, column in (
        ("invoice", frames.invoices, "invoice_date"),
        ("payment", frames.payments, "payment_date"),
    ):
        for i, day, party in zip(frame["id"], frame[column], frame["party_id"], strict=True):
            dates[(entity, i)], parties[(entity, i)] = day, party
    shifts: dict[int, pd.Timestamp] = {}
    for key, kind in truth.planted.items():
        if kind == "behaviour_shift":
            shifts[parties[key]] = min(dates[key], shifts.get(parties[key], dates[key]))
    for row in rows:
        key = (row["entity"], row["id"])
        row["date"], row["party_id"] = dates[key], parties[key]
        row["type"] = truth.planted.get(key, "")
        row["y"] = _label(row, truth, shifts)
    table = pd.DataFrame(rows).sort_values(["month", "date", "entity", "id"])
    return table.reset_index(drop=True)
