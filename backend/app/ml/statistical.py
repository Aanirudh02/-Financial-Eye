"""The statistical detector: a robust z-score (median and MAD) for each record, needing no model.

A record is compared with earlier records only, on a log scale (twice the usual amount is as far
out as half of it):
- its amount against the party's earlier amounts of the same kind;
- each line's unit price against the item's earlier prices, and its quantity against what the
  party usually has for that item.
When the same party (or item) has records in the same calendar month of earlier years, the
distance from those counts if it is smaller: a summer electricity bill is compared with summers.

It works from a handful of records, so it is what a company too small for the models falls back
to. The highest of the z-scores is the record's score.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from app.ml.frames import Frames
from app.ml.params import POINTS, StatParams
from app.ml.signals import Signal, money
from app.ml.stats import ROBUST_Z

Key = tuple[str, int]


@dataclass(frozen=True)
class StatScore:
    z: float
    kind: str  # amount, price or quantity
    value: float
    usual: float
    history: int
    item: str | None = None


def _robust(
    values: np.ndarray,
    when: pd.Series,
    params: StatParams,
    floor: float,
    since: pd.Timestamp | None,
) -> list[tuple[float, float, int] | None]:
    """For each value (in date order): (signed z, usual value, history size), from earlier days."""
    dates, months = when.to_numpy(), when.dt.month.to_numpy()
    start = 0 if since is None else int(np.searchsorted(dates, np.datetime64(since), side="left"))
    logs = np.log(np.maximum(values, 0.01))
    out: list[tuple[float, float, int] | None] = [None] * start
    for i in range(start, len(values)):
        before = int(np.searchsorted(dates, dates[i], side="left"))
        if before < params.min_history:
            out.append(None)
            continue
        history = logs[:before]
        median = float(np.median(history))
        least = floor or params.count_noise(float(np.exp(median)))
        spread = max(float(np.median(np.abs(history - median))), least)
        z = ROBUST_Z * (logs[i] - median) / spread
        same_month = history[months[:before] == months[i]]
        if len(same_month) >= params.min_season:
            season = float(np.median(same_month))
            seasonal = ROBUST_Z * (logs[i] - season) / spread
            if abs(seasonal) < abs(z):
                z, median = seasonal, season
        out.append((float(z), float(np.exp(median)), before))
    return out


def stat_scores(
    frames: Frames, params: StatParams, since: pd.Timestamp | None = None
) -> dict[Key, StatScore]:
    """The strongest deviation of every record (dated from `since` on) with enough history."""
    best: dict[Key, StatScore] = {}

    def consider(key: Key, score: StatScore) -> None:
        if key not in best or score.z > best[key].z:
            best[key] = score

    sources = [
        ("invoice", frames.invoices, "invoice_type", "invoice_date", "total"),
        ("payment", frames.payments, "direction", "payment_date", "amount"),
    ]
    for entity, frame, kind_column, date_column, amount_column in sources:
        if frame.empty:
            continue
        for _, group in frame.groupby(["party_id", kind_column], sort=False):
            values = group[amount_column].to_numpy()
            dates = group[date_column]
            found = _robust(values, dates, params, params.amount_floor, since)
            for record_id, value, result in zip(group["id"], values, found, strict=True):
                if result is not None:  # only a rise: a small amount is rarely a problem
                    z, usual, history = result
                    consider((entity, int(record_id)),
                             StatScore(z, "amount", float(value), usual, history))  # fmt: skip

    items = frames.items
    if not items.empty:
        for keys, column, kind, floor in (
            (["invoice_type", "item_key"], "unit_price", "price", params.price_floor),
            (["party_id", "item_key"], "quantity", "quantity", 0.0),
        ):
            for _, group in items.groupby(keys, sort=False):
                values = group[column].to_numpy()
                dates = group["invoice_date"]
                found = _robust(values, dates, params, floor, since)
                for invoice_id, name, value, result in zip(
                    group["invoice_id"], group["description"], values, found, strict=True
                ):
                    if result is None:
                        continue
                    z, usual, history = result
                    z = abs(z) if kind == "price" else z  # too cheap is as odd as too dear
                    consider(("invoice", int(invoice_id)),
                             StatScore(z, kind, float(value), usual, history, name))  # fmt: skip
    return best


def stat_signal(key: Key, score: StatScore) -> Signal:
    ratio = score.value / score.usual if score.usual > 0 else float("inf")
    if score.kind == "amount":
        text = (f"Amount {money(score.value)} is unusual for this party: {ratio:.1f} times its "
                f"usual {money(score.usual)}")  # fmt: skip
    elif score.kind == "price":
        text = (f"'{score.item}' at {money(score.value)} is unusual: its usual price is "
                f"{money(score.usual)}")  # fmt: skip
    else:
        text = (f"'{score.item}' quantity {score.value:g} is unusual for this party: usually "
                f"about {score.usual:.0f}")  # fmt: skip
    evidence = {
        "compared": score.kind, "value": round(score.value, 2), "usual": round(score.usual, 2),
        "robust_z": round(score.z, 1), "history_count": score.history,
    }  # fmt: skip
    if score.item is not None:
        evidence["item"] = score.item
    return Signal(key[0], key[1], "STAT_OUTLIER", "ml", POINTS["STAT_OUTLIER"], text, evidence)


def run_statistical(scores: dict[Key, StatScore], params: StatParams) -> list[Signal]:
    """Signals for the records beyond the threshold."""
    return [stat_signal(key, s) for key, s in scores.items() if s.z >= params.threshold]
