"""Load the records detection looks at into pandas.

Amounts are kept twice: as whole paise (exact, for "same amount" comparisons) and as floats (for
statistics). Cancelled invoices are left out: they no longer count anywhere. Only one company's
records are loaded: baselines and models never mix companies.
"""

from dataclasses import dataclass

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Invoice, InvoiceItem, Party, Payment
from app.services.normalize import normalize_reference


@dataclass
class Frames:
    invoices: pd.DataFrame
    items: pd.DataFrame
    payments: pd.DataFrame


def _paise(series: pd.Series) -> pd.Series:
    return series.map(lambda value: int(value * 100)).astype("int64")


def load(db: Session, company_id: int) -> Frames:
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
            )
            .join(Party, Party.id == Invoice.party_id)
            .where(Invoice.company_id == company_id, Invoice.status != "cancelled")
            .order_by(Invoice.invoice_date, Invoice.id)
        ).all(),
        columns=[
            "id", "ref_code", "invoice_type", "party_id", "party_code", "party_name",
            "invoice_number", "number_key", "invoice_date", "due_date", "subtotal",
            "discount_amount", "total",
        ],
    )  # fmt: skip
    items = pd.DataFrame(
        db.execute(
            select(
                InvoiceItem.invoice_id,
                InvoiceItem.description,
                InvoiceItem.item_key,
                InvoiceItem.unit_price,
            )
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .where(
                InvoiceItem.company_id == company_id,
                Invoice.company_id == company_id,
                Invoice.status != "cancelled",
            )
            .order_by(Invoice.invoice_date, Invoice.id, InvoiceItem.id)
        ).all(),
        columns=["invoice_id", "description", "item_key", "unit_price"],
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
            )
            .join(Party, Party.id == Payment.party_id)
            .where(Payment.company_id == company_id)
            .order_by(Payment.payment_date, Payment.id)
        ).all(),
        columns=[
            "id", "ref_code", "direction", "party_id", "party_code", "party_name",
            "payment_date", "amount", "method", "external_reference",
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
        meta = invoices.set_index("id")[["invoice_type", "invoice_date", "party_id", "ref_code"]]
        items = items.join(meta, on="invoice_id")
    if not payments.empty:
        payments["payment_date"] = pd.to_datetime(payments["payment_date"])
        payments["amount_paise"] = _paise(payments["amount"])
        payments["amount"] = payments["amount"].astype(float)
        # pandas loads a missing reference as NaN when other payments have one
        payments["external_reference"] = payments["external_reference"].fillna("")
        payments["reference_key"] = payments["external_reference"].map(normalize_reference)
    return Frames(invoices=invoices, items=items, payments=payments)
