"""Rule detectors (docs/ML_PIPELINE.md, section 2).

Rules are precise and explainable: each signal says what was compared with what. Party baselines
use only records dated before the one being checked, so a record never vouches for itself.
For a duplicate pair, the later record is flagged and the earlier one is named as related.
"""

from collections.abc import Callable, Iterator

import numpy as np
import pandas as pd

from app.ml.frames import Frames
from app.ml.params import POINTS, RuleParams
from app.ml.signals import Signal, money

ROBUST_Z = 0.6745


def _day(value: pd.Timestamp) -> str:
    return value.strftime("%Y-%m-%d")


def robust_z(value: float, history: np.ndarray) -> tuple[float | None, float, float]:
    """(z, median, MAD). z is None when MAD is zero: then only the ratio to the median counts."""
    median = float(np.median(history))
    mad = float(np.median(np.abs(history - median)))
    if mad == 0:
        return None, median, mad
    return ROBUST_Z * (value - median) / mad, median, mad


# ---------- duplicates ----------


def duplicate_invoices_exact(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Same type, party, normalised number and total: the same invoice entered again."""
    invoices = frames.invoices
    if invoices.empty:
        return
    keys = ["invoice_type", "party_id", "number_key", "total_paise"]
    for _, group in invoices.groupby(keys, sort=False):
        if len(group) < 2:
            continue
        first = group.iloc[0]  # frames are sorted by date, then id
        for _, row in group.iloc[1:].iterrows():
            yield Signal(
                "invoice", int(row.id), "DUP_INVOICE_EXACT", "rule", POINTS["DUP_INVOICE_EXACT"],
                f"Same number and total as {first.ref_code} ({_day(first.invoice_date)})",
                {
                    "related": [first.ref_code],
                    "invoice_number": row.invoice_number,
                    "related_invoice_number": first.invoice_number,
                    "total": row.total,
                },
            )  # fmt: skip


def duplicate_invoices_near(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Same party, type and total within a few days, under a different number."""
    invoices = frames.invoices
    if invoices.empty:
        return
    window = pd.Timedelta(days=params.near_duplicate_invoice_days)
    for _, group in invoices.groupby(["invoice_type", "party_id", "total_paise"], sort=False):
        if len(group) < 2:
            continue
        rows = list(group.itertuples())
        for i, row in enumerate(rows):
            earlier = next(
                (
                    other
                    for other in reversed(rows[:i])
                    if row.invoice_date - other.invoice_date <= window
                    and other.number_key != row.number_key
                ),
                None,
            )
            if earlier is None:
                continue
            days = (row.invoice_date - earlier.invoice_date).days
            yield Signal(
                "invoice", int(row.id), "DUP_INVOICE_NEAR", "rule", POINTS["DUP_INVOICE_NEAR"],
                f"Same total {money(row.total)} as {earlier.ref_code} {days} days earlier, "
                f"under a different number ({earlier.invoice_number})",
                {"related": [earlier.ref_code], "days_apart": days, "total": row.total},
            )  # fmt: skip


def duplicate_payments_by_reference(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Same direction, external reference and amount: the same payment recorded twice."""
    payments = frames.payments
    if payments.empty:
        return
    with_reference = payments[payments["reference_key"] != ""]
    for _, group in with_reference.groupby(
        ["direction", "reference_key", "amount_paise"], sort=False
    ):
        if len(group) < 2:
            continue
        first = group.iloc[0]
        for _, row in group.iloc[1:].iterrows():
            yield Signal(
                "payment", int(row.id), "DUP_PAYMENT_REF", "rule", POINTS["DUP_PAYMENT_REF"],
                f"Same reference {row.external_reference} and amount {money(row.amount)} as "
                f"{first.ref_code} ({_day(first.payment_date)})",
                {"related": [first.ref_code], "reference": row.external_reference,
                 "amount": row.amount},
            )  # fmt: skip


def duplicate_payments_near(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Same party, direction and amount within a few days, under a different reference."""
    payments = frames.payments
    if payments.empty:
        return
    window = pd.Timedelta(days=params.near_duplicate_payment_days)
    for _, group in payments.groupby(["direction", "party_id", "amount_paise"], sort=False):
        if len(group) < 2:
            continue
        rows = list(group.itertuples())
        for i, row in enumerate(rows):
            earlier = next(
                (
                    other
                    for other in reversed(rows[:i])
                    if row.payment_date - other.payment_date <= window
                    # the same reference is DUP_PAYMENT_REF's case
                    and not (row.reference_key and other.reference_key == row.reference_key)
                ),
                None,
            )
            if earlier is None:
                continue
            days = (row.payment_date - earlier.payment_date).days
            yield Signal(
                "payment", int(row.id), "DUP_PAYMENT_NEAR", "rule", POINTS["DUP_PAYMENT_NEAR"],
                f"Same party and amount {money(row.amount)} as {earlier.ref_code} "
                f"{days} days earlier",
                {"related": [earlier.ref_code], "days_apart": days, "amount": row.amount},
            )  # fmt: skip


# ---------- party behaviour ----------


def amount_outliers(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """An invoice total far above the party's earlier invoices of the same type."""
    invoices = frames.invoices
    if invoices.empty:
        return
    for _, group in invoices.groupby(["party_id", "invoice_type"], sort=False):
        totals = group["total"].to_numpy()
        dates = group["invoice_date"].to_numpy()
        for i, row in enumerate(group.itertuples()):
            history = totals[dates < dates[i]]
            if len(history) < params.outlier_min_history:
                continue
            z, median, mad = robust_z(row.total, history)
            ratio = row.total / median if median > 0 else float("inf")
            # both: far out statistically (or no spread at all) and a large multiple
            if ratio < params.outlier_min_ratio or (z is not None and z <= params.outlier_z):
                continue
            party = "customer" if row.invoice_type == "sales" else "supplier"
            yield Signal(
                "invoice", int(row.id), "AMOUNT_OUTLIER", "rule", POINTS["AMOUNT_OUTLIER"],
                f"Total {money(row.total)} is {ratio:.1f} times this {party}'s median "
                f"of {money(median)}",
                {"total": row.total, "median": round(median, 2), "mad": round(mad, 2),
                 "robust_z": None if z is None else round(z, 1),
                 "history_count": int(len(history))},
            )  # fmt: skip


def frequency_bursts(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Many invoices from one party inside a short window, far above its usual rate."""
    invoices = frames.invoices
    if invoices.empty:
        return
    window = pd.Timedelta(days=params.burst_window_days - 1)
    for _, group in invoices.groupby(["party_id", "invoice_type"], sort=False):
        if len(group) < params.burst_min_history + params.burst_min_count:
            continue
        dates = group["invoice_date"].reset_index(drop=True)
        # usual count per window, from the party's whole span of activity
        span_days = max((dates.iloc[-1] - dates.iloc[0]).days + 1, params.burst_window_days)
        usual = len(dates) * params.burst_window_days / span_days
        threshold = max(params.burst_min_count, params.burst_rate_multiple * usual)
        in_burst: dict[int, tuple[int, pd.Timestamp]] = {}
        end = 0
        for start in range(len(dates)):
            end = max(end, start)
            while end + 1 < len(dates) and dates[end + 1] - dates[start] <= window:
                end += 1
            count = end - start + 1
            if count >= threshold and start >= params.burst_min_history:
                for k in range(start, end + 1):
                    if k not in in_burst or in_burst[k][0] < count:
                        in_burst[k] = (count, dates[start])
        rows = group.reset_index(drop=True)
        for k, (count, first) in in_burst.items():
            row = rows.iloc[k]
            yield Signal(
                "invoice", int(row.id), "FREQ_BURST", "rule", POINTS["FREQ_BURST"],
                f"{count} invoices from this party within {params.burst_window_days} days of "
                f"{_day(first)}; usually about {usual:.1f}",
                {"count": count, "usual_per_window": round(usual, 2),
                 "window_start": _day(first)},
            )  # fmt: skip


def new_party_large(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A party with almost no history and a total above most invoices of its type."""
    invoices = frames.invoices
    if invoices.empty:
        return
    data_start = invoices["invoice_date"].min()
    grace_end = data_start + pd.Timedelta(days=params.new_party_grace_days)
    for invoice_type, of_type in invoices.groupby("invoice_type", sort=False):
        cutoff = float(np.percentile(of_type["total"], params.new_party_percentile))
        for _, group in of_type.groupby("party_id", sort=False):
            if group["invoice_date"].iloc[0] <= grace_end:
                continue  # already trading when the data starts: not new
            dates = group["invoice_date"].to_numpy()
            for i, row in enumerate(group.itertuples()):
                earlier = int((dates < dates[i]).sum())
                if earlier > params.new_party_max_history or row.total <= cutoff:
                    continue
                party = "customer" if invoice_type == "sales" else "supplier"
                yield Signal(
                    "invoice", int(row.id), "NEW_PARTY_LARGE", "rule", POINTS["NEW_PARTY_LARGE"],
                    f"New {party} ({earlier} earlier invoices) with a total of {money(row.total)}, "
                    f"above {params.new_party_percentile:.0f}% of {invoice_type} invoices "
                    f"({money(cutoff)})",
                    {"total": row.total, "earlier_invoices": earlier,
                     "percentile_value": round(cutoff, 2),
                     "first_seen": _day(group["invoice_date"].iloc[0])},
                )  # fmt: skip


def unusual_discounts(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A discount far above the party's usual discount. A party with too little history is
    compared with all earlier invoices of the same type instead."""
    invoices = frames.invoices
    if invoices.empty:
        return
    for invoice_type, of_type in invoices.groupby("invoice_type", sort=False):
        all_pcts = of_type["discount_pct"].to_numpy()
        all_dates = of_type["invoice_date"].to_numpy()
        for _, group in of_type.groupby("party_id", sort=False):
            pcts = group["discount_pct"].to_numpy()
            dates = group["invoice_date"].to_numpy()
            for i, row in enumerate(group.itertuples()):
                history = pcts[dates < dates[i]]
                baseline = "this party's"
                if len(history) < params.discount_min_history:
                    history = all_pcts[all_dates < dates[i]]
                    baseline = f"the usual {invoice_type}"
                    if len(history) < params.discount_min_history:
                        continue
                usual = float(np.median(history))
                if row.discount_pct < usual + params.discount_extra_points:
                    continue
                yield Signal(
                    "invoice", int(row.id), "DISCOUNT_UNUSUAL", "rule", POINTS["DISCOUNT_UNUSUAL"],
                    f"Discount of {row.discount_pct:.1f}%; {baseline} discount is {usual:.1f}%",
                    {"discount_pct": round(row.discount_pct, 2), "usual_pct": round(usual, 2),
                     "baseline": "party" if baseline == "this party's" else "all parties",
                     "discount_amount": row.discount_amount, "history_count": int(len(history))},
                )  # fmt: skip


def price_variations(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A unit price far from the item's recent median. Sales and purchase prices are compared
    separately: they differ by design."""
    items = frames.items
    if items.empty:
        return
    lookback = np.timedelta64(params.price_lookback_days, "D")
    worst: dict[int, dict] = {}  # invoice id -> the line that deviates most
    for (_, _), group in items.groupby(["invoice_type", "item_key"], sort=False):
        prices = group["unit_price"].to_numpy()
        dates = group["invoice_date"].to_numpy()
        for i, row in enumerate(group.itertuples()):
            recent = prices[(dates < dates[i]) & (dates >= dates[i] - lookback)]
            if len(recent) < params.price_min_history:
                continue
            median = float(np.median(recent))
            if median <= 0:
                continue
            deviation = row.unit_price / median - 1
            if abs(deviation) <= params.price_deviation:
                continue
            best = worst.get(row.invoice_id)
            if best is None or abs(deviation) > abs(best["deviation"]):
                worst[row.invoice_id] = {
                    "deviation": deviation,
                    "item": row.description,
                    "unit_price": row.unit_price,
                    "median": median,
                    "history_count": int(len(recent)),
                }
    for invoice_id, line in worst.items():
        direction = "above" if line["deviation"] > 0 else "below"
        yield Signal(
            "invoice", int(invoice_id), "PRICE_VARIATION", "rule", POINTS["PRICE_VARIATION"],
            f"'{line['item']}' at {money(line['unit_price'])} is {abs(line['deviation']):.0%} "
            f"{direction} its recent median of {money(line['median'])}",
            {"item": line["item"], "unit_price": line["unit_price"],
             "median": round(line["median"], 2), "deviation_pct": round(100 * line["deviation"], 1),
             "history_count": line["history_count"]},
        )  # fmt: skip


RULES: list[Callable[[Frames, RuleParams], Iterator[Signal]]] = [
    duplicate_invoices_exact,
    duplicate_invoices_near,
    duplicate_payments_by_reference,
    duplicate_payments_near,
    amount_outliers,
    frequency_bursts,
    new_party_large,
    unusual_discounts,
    price_variations,
]


def run_rules(frames: Frames, params: RuleParams) -> list[Signal]:
    return [signal for rule in RULES for signal in rule(frames, params)]
