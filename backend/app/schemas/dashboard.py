from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.schemas.finance import PartyRef


class Summary(BaseModel):
    """Totals over the date range, and balances as they stand today (`as_of`)."""

    date_from: date | None
    date_to: date | None
    as_of: date
    sales_total: Decimal
    sales_count: int
    purchases_total: Decimal
    purchases_count: int
    received_total: Decimal
    paid_total: Decimal
    receivables: Decimal
    payables: Decimal
    overdue_receivables: Decimal
    overdue_payables: Decimal
    overdue_sales_count: int
    overdue_purchases_count: int
    unallocated_received: Decimal
    unallocated_paid: Decimal
    open_flags: int


class Month(BaseModel):
    month: str  # "2026-01"
    sales: Decimal
    purchases: Decimal
    received: Decimal
    paid: Decimal


class Monthly(BaseModel):
    months: list[Month]


AgeBucket = Literal["current", "1-30", "31-60", "61-90", "90+"]


class AgeingRow(BaseModel):
    bucket: AgeBucket
    amount: Decimal
    count: int


class Ageing(BaseModel):
    as_of: date
    receivables: list[AgeingRow]
    payables: list[AgeingRow]


class TopParty(BaseModel):
    party: PartyRef
    invoiced: Decimal
    invoice_count: int
    outstanding: Decimal


class PartySummary(BaseModel):
    party: PartyRef
    as_of: date
    invoiced_total: Decimal
    invoice_count: int
    outstanding: Decimal
    overdue: Decimal
    open_invoice_count: int
    payments_total: Decimal
    payment_count: int
    unallocated: Decimal
    last_invoice_date: date | None
    last_payment_date: date | None
    open_flags: int
