"""Isolation Forest over invoices and payments (docs/ML_PIPELINE.md, sections 3 to 5).

Random splits isolate unusual records in fewer steps than normal ones. The model finds odd
combinations no single rule looks for. It gives no reasons, so a flag lists the features furthest
from the group's median: a description of the record, not an account of the model's decision.

Separate models for sales invoices, purchase invoices and payments; a group below the minimum
size is skipped (rules only). Party features use only records dated before the one scored.
"""

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.ml.frames import Frames
from app.ml.params import ModelParams
from app.ml.signals import EntityType, Signal

INVOICE_FEATURES = [
    "log_amount", "amount_to_party_median", "days_since_prev", "party_count_7d",
    "party_count_30d", "discount_pct", "max_price_deviation", "credit_days", "is_weekend",
    "is_round_amount",
]  # fmt: skip
PAYMENT_FEATURES = [
    "log_amount", "amount_to_party_median", "days_since_prev", "party_count_7d",
    "party_count_30d", "is_weekend", "is_round_amount",
]  # fmt: skip

FEATURE_NAMES = {
    "log_amount": "amount",
    "amount_to_party_median": "amount against the party's usual",
    "days_since_prev": "days since the party's previous record",
    "party_count_7d": "records from the party in 7 days",
    "party_count_30d": "records from the party in 30 days",
    "discount_pct": "discount",
    "max_price_deviation": "unit price against the item's usual",
    "credit_days": "credit days",
    "is_weekend": "weekend date",
    "is_round_amount": "round amount",
}


def _party_features(frame: pd.DataFrame, date_col: str, amount_col: str) -> pd.DataFrame:
    """Per-party history features, using only earlier records (and same-day ones before it)."""
    out = pd.DataFrame(index=frame.index)
    out["amount_to_party_median"] = 1.0  # neutral when there is no history
    out["days_since_prev"] = 30.0
    out["party_count_7d"] = 0.0
    out["party_count_30d"] = 0.0
    for _, group in frame.groupby("party_id", sort=False):
        dates = group[date_col].to_numpy().astype("datetime64[D]").astype(np.int64)
        amounts = group[amount_col].to_numpy()
        ratios, gaps, week, month = [], [], [], []
        for i in range(len(group)):
            earlier = amounts[:i]
            median = float(np.median(earlier)) if i else 0.0
            ratios.append(amounts[i] / median if median > 0 else 1.0)
            gaps.append(float(dates[i] - dates[i - 1]) if i else 30.0)
            week.append(float((dates[:i] > dates[i] - 7).sum()))
            month.append(float((dates[:i] > dates[i] - 30).sum()))
        out.loc[group.index, "amount_to_party_median"] = ratios
        out.loc[group.index, "days_since_prev"] = gaps
        out.loc[group.index, "party_count_7d"] = week
        out.loc[group.index, "party_count_30d"] = month
    return out


def _common(frame: pd.DataFrame, date_col: str, amount_col: str) -> pd.DataFrame:
    features = _party_features(frame, date_col, amount_col)
    features["log_amount"] = np.log1p(frame[amount_col].clip(lower=0))
    features["is_weekend"] = (frame[date_col].dt.day_of_week >= 5).astype(float)
    features["is_round_amount"] = ((frame[amount_col] % 1000) == 0).astype(float)
    return features


def invoice_features(frames: Frames) -> pd.DataFrame:
    invoices = frames.invoices
    features = _common(invoices, "invoice_date", "total")
    features["discount_pct"] = invoices["discount_pct"]
    features["credit_days"] = (invoices["due_date"] - invoices["invoice_date"]).dt.days.astype(
        float
    )
    features["max_price_deviation"] = (
        _max_price_deviation(frames).reindex(invoices["id"]).fillna(0.0).to_numpy()
    )
    return features[INVOICE_FEATURES]


def _max_price_deviation(frames: Frames) -> pd.Series:
    """Per invoice: the largest |unit price / item's earlier median - 1| over its lines."""
    items = frames.items
    if items.empty:
        return pd.Series(dtype=float)
    deviations = pd.Series(0.0, index=items.index)
    for _, group in items.groupby(["invoice_type", "item_key"], sort=False):
        prices = group["unit_price"].to_numpy()
        dates = group["invoice_date"].to_numpy()
        values = []
        for i in range(len(group)):
            history = prices[dates < dates[i]]
            median = float(np.median(history)) if len(history) else 0.0
            values.append(abs(prices[i] / median - 1) if median > 0 else 0.0)
        deviations.loc[group.index] = values
    return deviations.groupby(items["invoice_id"]).max()


def payment_features(frames: Frames) -> pd.DataFrame:
    return _common(frames.payments, "payment_date", "amount")[PAYMENT_FEATURES]


def _score_group(
    entity_type: EntityType,
    ids: pd.Series,
    features: pd.DataFrame,
    params: ModelParams,
    group_name: str,
) -> tuple[list[Signal], int]:
    """Signals for the top `contamination` share of one group, and the number scored."""
    if len(features) < params.min_group_size:
        return [], 0
    model = IsolationForest(
        n_estimators=params.n_estimators,
        max_samples="auto",
        contamination=params.contamination,
        random_state=params.random_state,
    )
    values = features.to_numpy(dtype=float)
    model.fit(values)
    raw = -model.score_samples(values)  # higher = more unusual
    percentile = pd.Series(raw).rank(pct=True).to_numpy() * 100
    cutoff = 100 * (1 - params.contamination)

    median = features.median()
    spread = (features - median).abs().median().replace(0, np.nan)
    # where most values are equal (e.g. weekend flags), fall back to the standard deviation
    spread = spread.fillna(features.std().replace(0, np.nan)).fillna(1.0)
    distance = ((features - median).abs() / spread).to_numpy()

    signals = []
    for row in np.flatnonzero(percentile > cutoff):
        share = (percentile[row] - cutoff) / (100 - cutoff)
        points = round(params.min_points + share * (params.max_points - params.min_points))
        top = np.argsort(-distance[row])[:3]
        unusual = [features.columns[k] for k in top]
        signals.append(
            Signal(
                entity_type, int(ids.iloc[row]), "ML_ANOMALY", "ml", int(points),
                "Unusual compared with other " + group_name + ": "
                + ", ".join(FEATURE_NAMES[name] for name in unusual),
                {
                    "percentile": round(float(percentile[row]), 1),
                    "anomaly_score": round(float(raw[row]), 4),
                    "unusual_characteristics": {
                        name: {
                            "value": round(float(features.iloc[row][name]), 3),
                            "group_median": round(float(median[name]), 3),
                        }
                        for name in unusual
                    },
                },
            )
        )  # fmt: skip
    return signals, len(features)


def run_model(frames: Frames, params: ModelParams) -> tuple[list[Signal], dict[str, int]]:
    """ML signals, and how many records each group's model scored (0 if skipped)."""
    signals: list[Signal] = []
    scored: dict[str, int] = {}
    invoices = frames.invoices
    if not invoices.empty:
        features = invoice_features(frames)
        for invoice_type, name in (("sales", "sales invoices"), ("purchase", "purchase invoices")):
            mask = (invoices["invoice_type"] == invoice_type).to_numpy()
            found, count = _score_group(
                "invoice", invoices["id"][mask], features[mask].reset_index(drop=True), params, name
            )
            signals += found
            scored[f"{invoice_type}_invoices"] = count
    if not frames.payments.empty:
        payments = frames.payments
        features = payment_features(frames)
        for direction, name in (("in", "payments received"), ("out", "payments made")):
            mask = (payments["direction"] == direction).to_numpy()
            found, count = _score_group(
                "payment", payments["id"][mask], features[mask].reset_index(drop=True), params, name
            )
            signals += found
            scored[f"payments_{direction}"] = count
    return signals, scored
