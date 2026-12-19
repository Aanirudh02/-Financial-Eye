"""A generated dataset as detection sees it, without a database, and its answer key as labels.

`frames_of` builds the same frames as importing the dataset's files and calling `app.ml.frames.load`
(tests compare the two), so the model evaluation runs in memory. Only evaluation reads the labels.
"""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

import pandas as pd

from app.ml.frames import Frames
from app.services.invoice_math import LineInput, compute_amounts
from app.services.normalize import (
    normalize_email,
    normalize_invoice_number,
    normalize_name,
    normalize_phone,
    normalize_reference,
    normalize_tax_id,
)
from scripts.generate_data import Dataset

Key = tuple[str, int]  # (entity type, record id)


@dataclass
class Truth:
    """What the answer key says about each record."""

    planted: dict[Key, str]  # record -> anomaly type
    related: dict[Key, Key]  # duplicate -> its original
    settles_planted: set[Key]  # payments that settle a planted invoice
    # related parties: no one can see the link before both parties have traded
    not_visible_before: dict[Key, pd.Timestamp]


def frames_of(data: Dataset) -> tuple[Frames, Truth]:
    party_ids = {id(p): n for n, p in enumerate(data.parties, 1)}
    parties = pd.DataFrame(
        [
            {
                "id": party_ids[id(p)], "party_type": p.party_type, "code": p.code, "name": p.name,
                "name_key": normalize_name(p.name), "tax_id_key": normalize_tax_id(p.tax_id),
                "email_key": normalize_email(p.email), "phone_key": normalize_phone(p.phone),
                "is_related": False, "related_note": None,
            }
            for p in data.parties
        ]
    )  # fmt: skip

    ids: dict[int, Key] = {}
    invoice_rows, item_rows = [], []
    totals: dict[int, Decimal] = {}
    by_number: dict[tuple, list[int]] = defaultdict(list)  # oldest first, as the importer looks
    for n, inv in enumerate(data.invoices, 1):
        ids[id(inv)] = ("invoice", n)
        amounts = compute_amounts(
            [LineInput(li.quantity, li.unit_price, li.discount_pct) for li in inv.lines],
            inv.tax_pct,
        )
        totals[n] = amounts.total
        number_key = normalize_invoice_number(inv.invoice_number)
        by_number[(id(inv.party), inv.invoice_type, number_key)].append(n)
        ref = f"{'SI' if inv.invoice_type == 'sales' else 'PI'}-{n:06d}"
        shared = {"invoice_type": inv.invoice_type, "party_id": party_ids[id(inv.party)],
                  "invoice_date": inv.invoice_date, "ref_code": ref}  # fmt: skip
        invoice_rows.append({
            **shared, "id": n, "party_code": inv.party.code, "party_name": inv.party.name,
            "invoice_number": inv.invoice_number, "number_key": number_key,
            "due_date": inv.due_date, "subtotal": float(amounts.subtotal),
            "discount_amount": float(amounts.discount_amount), "total": float(amounts.total),
            "total_paise": int(amounts.total * 100),
        })  # fmt: skip
        item_rows += [
            {**shared, "invoice_id": n, "description": li.description,
             "item_key": normalize_name(li.description), "unit_price": float(li.unit_price),
             "quantity": float(li.quantity)}
            for li in inv.lines
        ]  # fmt: skip

    payment_rows = []
    left = dict(totals)
    settled: dict[int, object] = {}
    settles: dict[int, int] = {}  # payment id -> invoice id
    for n, pay in enumerate(data.payments, 1):
        ids[id(pay)] = ("payment", n)
        payment_rows.append({
            "id": n, "ref_code": f"PM-{n:06d}", "direction": pay.direction,
            "party_id": party_ids[id(pay.party)], "party_code": pay.party.code,
            "party_name": pay.party.name, "payment_date": pay.payment_date,
            "amount": float(pay.amount), "amount_paise": int(pay.amount * 100),
            "method": pay.method, "external_reference": pay.external_reference or "",
            "reference_key": normalize_reference(pay.external_reference),
        })  # fmt: skip
        if pay.invoice_number is None:
            continue
        kind = "sales" if pay.direction == "in" else "purchase"
        candidates = by_number[
            (id(pay.party), kind, normalize_invoice_number(pay.invoice_number))
        ]  # fmt: skip
        target = next((i for i in candidates if left[i] > 0), None)
        if target is not None:
            left[target] -= min(pay.amount, left[target])
            settles[n] = target
            if left[target] == 0:
                settled[target] = pay.payment_date  # payments are in date order

    invoices, items = pd.DataFrame(invoice_rows), pd.DataFrame(item_rows)
    payments = pd.DataFrame(payment_rows)
    for frame in (invoices, payments):
        frame["created_by"] = pd.array([pd.NA] * len(frame), dtype="Int64")
    for column in ("invoice_date", "due_date"):
        invoices[column] = pd.to_datetime(invoices[column])
    items["invoice_date"] = pd.to_datetime(items["invoice_date"])
    payments["payment_date"] = pd.to_datetime(payments["payment_date"])
    invoices["discount_pct"] = (
        100 * invoices["discount_amount"] / invoices["subtotal"].where(invoices["subtotal"] > 0)
    ).fillna(0.0)
    invoices["settled_date"] = pd.to_datetime(invoices["id"].map(settled))
    limits = {k: float(v) for k, v in data.settings.get("approval_limits", {}).items()}
    frames = Frames(invoices, items, payments, parties, limits)

    planted = {ids[id(label.record)]: label.anomaly_type for label in data.labels}
    related = {
        ids[id(label.record)]: ids[id(label.related)] for label in data.labels if label.related
    }
    downstream = {("payment", p) for p, i in settles.items() if ("invoice", i) in planted}
    first_seen: dict[str, pd.Timestamp] = {}
    for frame, column in ((invoices, "invoice_date"), (payments, "payment_date")):
        for code, day in frame.groupby("party_code")[column].min().items():
            first_seen[code] = min(day, first_seen.get(code, day))
    partners = {
        ids[id(label.record)]: first_seen[label.detail.rsplit(" ", 1)[-1]]
        for label in data.labels
        if label.anomaly_type == "related_party"
    }
    return frames, Truth(planted, related, downstream, partners)
