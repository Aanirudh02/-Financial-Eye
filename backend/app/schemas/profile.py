from datetime import date
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.dashboard import PartyRef


class MonthRow(BaseModel):
    month: str  # YYYY-MM
    due: int  # invoices whose due date falls in the month
    late: int  # ... of which were paid after the due date, or are still unpaid and past it
    average_days_late: float | None  # over those paid late


class ItemPrice(BaseModel):
    item: str
    lines: int
    first_price: Decimal
    latest_price: Decimal
    latest_date: date
    change_pct: float | None  # latest against first
    others_median_price: Decimal | None  # other suppliers, same item, 180 days to the latest line
    others_suppliers: int
    versus_others_pct: float | None  # latest against others_median_price


class AlertCounts(BaseModel):
    total: int
    active: int  # still flagged by the latest run
    by_level: dict[str, int]  # active alerts
    by_signal: dict[str, int]  # signal code -> alerts that carry it, active alerts
    by_outcome: dict[str, int]  # resolved cases, by outcome
    false_alarms: int


class PartyProfile(BaseModel):
    party: PartyRef
    as_of: date
    is_related_party: bool
    related_note: str | None
    first_activity: date | None
    last_activity: date | None
    invoice_count: int
    average_invoice: Decimal | None
    median_invoice: Decimal | None
    largest_invoice: Decimal | None
    # customers and suppliers alike: how long after the due date invoices are settled
    settled_count: int
    average_days_late: float | None  # over settled invoices; early counts as 0
    share_paid_late: float | None  # of settled invoices
    open_overdue_count: int
    overdue_by_month: list[MonthRow]  # the last 12 months
    items: list[ItemPrice]  # suppliers only
    alerts: AlertCounts
