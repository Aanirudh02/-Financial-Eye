"""Load the records detection looks at into pandas.

Amounts are kept twice: as whole paise (exact, for "same amount" comparisons) and as floats (for
statistics). Cancelled invoices are left out: they no longer count anywhere. Only one company's
records are loaded: baselines and models never mix companies.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date

import pandas as pd
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import CompanySettings, Invoice, InvoiceItem, Party, Payment, PaymentAllocation
from app.services.normalize import normalize_reference


@dataclass
class Frames:
    invoices: pd.DataFrame
    items: pd.DataFrame
    payments: pd.DataFrame
    parties: pd.DataFrame = field(default_factory=pd.DataFrame)
    # the company's approval limits in rupees, by "sales", "purchase", "in" or "out"
    approval_limits: dict[str, float] = field(default_factory=dict)


def as_of(frames: Frames, day: date | pd.Timestamp) -> Frames:
    """The books as they stood at the end of `day`: no later invoice, payment or settlement, and
    only the parties already traded with. Rules look both ways in time (a burst flags its first
    records too), so a record's signals are free of hindsight only when computed on such a view.

    A company's approval limits have no history and are taken as they are."""
    end = pd.Timestamp(day)
    invoices, items, payments, parties = (
        frames.invoices, frames.items, frames.payments, frames.parties,
    )  # fmt: skip
    if not invoices.empty:
        invoices = invoices[invoices["invoice_date"] <= end].reset_index(drop=True)
        if "settled_date" in invoices:
            settled = invoices["settled_date"]
            invoices["settled_date"] = settled.where(settled <= end)
    if not items.empty:
        items = items[items["invoice_date"] <= end].reset_index(drop=True)
    if not payments.empty:
        payments = payments[payments["payment_date"] <= end].reset_index(drop=True)
    if not parties.empty:
        known: set[int] = set()
        for frame in (invoices, payments):
            if not frame.empty:
                known |= set(frame["party_id"])
        parties = parties[parties["id"].isin(known)].reset_index(drop=True)
    return Frames(invoices, items, payments, parties, frames.approval_limits)


def _paise(series: pd.Series) -> pd.Series:
    return series.map(lambda value: int(value * 100)).astype("int64")


def load(db: Session, company_id: int, cancelled: Collection[int] = ()) -> Frames:
    """The company's books. Cancelled invoices are left out, except those named in
    `cancelled`: training needs the duplicates that a reviewer confirmed and then cancelled."""
    kept = or_(Invoice.status != "cancelled", Invoice.id.in_(cancelled))
    invoices = pd.DataFrame(
        db.execute(
            select(
                Invoice.id,
                Invoice.ref_code,
                Invoice.invoice_type,
                Invoice.party_id,
                Party.code.label("party_code"),
                Party.name.label("party_name"),
                Invoice.invoice_number,
                Invoice.invoice_number_normalized,
                Invoice.invoice_date,
                Invoice.due_date,
                Invoice.subtotal,
                Invoice.discount_amount,
                Invoice.total,
                Invoice.created_by,
            )
            .join(Party, Party.id == Invoice.party_id)
            .where(Invoice.company_id == company_id, kept)
            .order_by(Invoice.invoice_date, Invoice.id)
        ).all(),
        columns=[
            "id", "ref_code", "invoice_type", "party_id", "party_code", "party_name",
            "invoice_number", "number_key", "invoice_date", "due_date", "subtotal",
            "discount_amount", "total", "created_by",
        ],
    )  # fmt: skip
    items = pd.DataFrame(
        db.execute(
            select(
                InvoiceItem.invoice_id,
                InvoiceItem.description,
                InvoiceItem.item_key,
                InvoiceItem.unit_price,
                InvoiceItem.quantity,
            )
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .where(
                InvoiceItem.company_id == company_id,
                Invoice.company_id == company_id,
                kept,
            )
            .order_by(Invoice.invoice_date, Invoice.id, InvoiceItem.id)
        ).all(),
        columns=["invoice_id", "description", "item_key", "unit_price", "quantity"],
    )
    payments = pd.DataFrame(
        db.execute(
            select(
                Payment.id,
                Payment.ref_code,
                Payment.direction,
                Payment.party_id,
                Party.code.label("party_code"),
                Party.name.label("party_name"),
                Payment.payment_date,
                Payment.amount,
                Payment.method,
                Payment.external_reference,
                Payment.created_by,
            )
            .join(Party, Party.id == Payment.party_id)
            .where(Payment.company_id == company_id)
            .order_by(Payment.payment_date, Payment.id)
        ).all(),
        columns=[
            "id", "ref_code", "direction", "party_id", "party_code", "party_name",
            "payment_date", "amount", "method", "external_reference", "created_by",
        ],
    )  # fmt: skip

    if not invoices.empty:
        invoices["invoice_date"] = pd.to_datetime(invoices["invoice_date"])
        invoices["due_date"] = pd.to_datetime(invoices["due_date"])
        invoices["total_paise"] = _paise(invoices["total"])
        for column in ("subtotal", "discount_amount", "total"):
            invoices[column] = invoices[column].astype(float)
        invoices["discount_pct"] = (
            100 * invoices["discount_amount"] / invoices["subtotal"].where(invoices["subtotal"] > 0)
        ).fillna(0.0)
    if not items.empty:
        items["unit_price"] = items["unit_price"].astype(float)
        items["quantity"] = items["quantity"].astype(float)
        meta = invoices.set_index("id")[["invoice_type", "invoice_date", "party_id", "ref_code"]]
        items = items.join(meta, on="invoice_id")
    if not payments.empty:
        payments["payment_date"] = pd.to_datetime(payments["payment_date"])
        payments["amount_paise"] = _paise(payments["amount"])
        payments["amount"] = payments["amount"].astype(float)
        # pandas loads a missing reference as NaN when other payments have one
        payments["external_reference"] = payments["external_reference"].fillna("")
        payments["reference_key"] = payments["external_reference"].map(normalize_reference)
        payments["created_by"] = payments["created_by"].astype("Int64")
    if not invoices.empty:
        invoices["created_by"] = invoices["created_by"].astype("Int64")
        invoices["settled_date"] = _settled_dates(db, company_id, invoices)
    return Frames(
        invoices=invoices,
        items=items,
        payments=payments,
        parties=_parties(db, company_id),
        approval_limits=_approval_limits(db, company_id),
    )


def _settled_dates(db: Session, company_id: int, invoices: pd.DataFrame) -> pd.Series:
    """The day each invoice was fully paid: when its allocations first add up to the total.
    NaT while it is not fully paid."""
    allocations = pd.DataFrame(
        db.execute(
            select(PaymentAllocation.invoice_id, Payment.payment_date, PaymentAllocation.amount)
            .join(Payment, Payment.id == PaymentAllocation.payment_id)
            .where(PaymentAllocation.company_id == company_id, Payment.company_id == company_id)
        ).all(),
        columns=["invoice_id", "payment_date", "amount"],
    )
    if allocations.empty:
        return pd.Series(pd.NaT, index=invoices.index, dtype="datetime64[ns]")
    allocations["payment_date"] = pd.to_datetime(allocations["payment_date"])
    allocations["amount"] = allocations["amount"].astype(float)
    allocations = allocations.sort_values(["invoice_id", "payment_date"])
    allocations["paid"] = allocations.groupby("invoice_id")["amount"].cumsum()
    allocations["total"] = allocations["invoice_id"].map(invoices.set_index("id")["total"])
    done = allocations[allocations["paid"] >= allocations["total"] - 0.005]
    if done.empty:
        return pd.Series(pd.NaT, index=invoices.index, dtype="datetime64[ns]")
    first = done.groupby("invoice_id")["payment_date"].min()
    return pd.to_datetime(invoices["id"].map(first))


def _parties(db: Session, company_id: int) -> pd.DataFrame:
    return pd.DataFrame(
        db.execute(
            select(
                Party.id, Party.party_type, Party.code, Party.name, Party.name_normalized,
                Party.tax_id_key, Party.email_key, Party.phone_key,
                Party.is_related_party, Party.related_note,
            )
            .where(Party.company_id == company_id)
            .order_by(Party.id)
        ).all(),
        columns=[
            "id", "party_type", "code", "name", "name_key", "tax_id_key", "email_key",
            "phone_key", "is_related", "related_note",
        ],
    )  # fmt: skip


def _approval_limits(db: Session, company_id: int) -> dict[str, float]:
    stored = db.scalar(
        select(CompanySettings.approval_limits).where(CompanySettings.company_id == company_id)
    )
    limits = {}
    for kind, value in (stored or {}).items():
        try:
            amount = float(value)
        except (TypeError, ValueError):
            continue
        if kind in ("sales", "purchase", "in", "out") and amount > 0:
            limits[kind] = amount
    return limits
