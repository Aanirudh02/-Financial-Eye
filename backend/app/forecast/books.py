"""The company's invoices and what had been paid on them, held in memory, as they stood on any day.

Cash forecasting needs "what was open on 31 May, and how late had each customer paid by then", so
every question here takes a cutoff and looks only at invoices dated up to it and payments dated up
to it. A payment counts on its payment date, not on the day it was typed in.

Cancelled invoices are left out altogether: when an invoice was cancelled is not recorded, so a
backtest cannot know whether it had been cancelled yet. Invoices cancelled later therefore never
appear in a past view (a small hindsight that makes past views look slightly better than the
live ones).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Invoice, Payment, PaymentAllocation

CENT = 0.005
MIN_SETTLED = 3  # settled invoices before a party's own delay is trusted over its side's
PATTERN_MONTHS = 12  # invoice months the collection pattern is learned from
PATTERN_LAGS = 6  # months after invoicing that payments are followed


def month_index(day: date) -> int:
    return day.year * 12 + day.month - 1


def month_start(index: int) -> date:
    return date(index // 12, index % 12 + 1, 1)


@dataclass(frozen=True)
class InvoiceRow:
    id: int
    party_id: int
    kind: str  # "sales" or "purchase"
    date: date
    due: date
    total: float


@dataclass
class Delays:
    """How many days past the due date invoices were paid: per party and for the side as a whole."""

    by_party: dict[int, tuple[float, int]]  # party -> (average days late, invoices settled)
    side: tuple[float, int]

    def for_party(self, party_id: int) -> float:
        average, count = self.by_party.get(party_id, (0.0, 0))
        if count >= MIN_SETTLED:
            return average
        return self.side[0] if self.side[1] >= MIN_SETTLED else 0.0


@dataclass
class Books:
    invoices: list[InvoiceRow]
    # invoice -> [(payment date, amount)], oldest first
    allocations: dict[int, list[tuple[date, float]]] = field(default_factory=dict)

    def paid(self, invoice_id: int, cutoff: date) -> float:
        return sum(a for d, a in self.allocations.get(invoice_id, ()) if d <= cutoff)

    def known(self, cutoff: date, kind: str) -> list[InvoiceRow]:
        return [i for i in self.invoices if i.kind == kind and i.date <= cutoff]

    def open_balances(self, cutoff: date, kind: str) -> list[tuple[InvoiceRow, float]]:
        found = []
        for invoice in self.known(cutoff, kind):
            balance = invoice.total - self.paid(invoice.id, cutoff)
            if balance > CENT:
                found.append((invoice, balance))
        return found

    def settled_on(self, invoice: InvoiceRow, cutoff: date) -> date | None:
        """The day the payments up to the cutoff first added up to the invoice total."""
        running = 0.0
        for day, amount in self.allocations.get(invoice.id, ()):
            if day > cutoff:
                break
            running += amount
            if running >= invoice.total - CENT:
                return day
        return None

    def delays(self, cutoff: date, kind: str) -> Delays:
        """The same figure as a party's profile: days past the due date when the invoice was
        settled, early counted as zero."""
        late: dict[int, list[int]] = defaultdict(list)
        for invoice in self.known(cutoff, kind):
            settled = self.settled_on(invoice, cutoff)
            if settled is not None:
                late[invoice.party_id].append(max((settled - invoice.due).days, 0))
        everything = [d for days in late.values() for d in days]
        return Delays(
            {party: (sum(days) / len(days), len(days)) for party, days in late.items()},
            (sum(everything) / len(everything), len(everything)) if everything else (0.0, 0),
        )

    def collection_pattern(self, cutoff: date, kind: str) -> list[float] | None:
        """Of every rupee invoiced in a month, the share paid in that month, the next, and so on
        for six months. Learned from the twelve invoice months that ended at least six months
        before the cutoff's month, so that every lag can already have happened. None when there
        are fewer than three months of such invoices; what is never paid in six months is simply
        not in the pattern."""
        latest = month_index(cutoff) - PATTERN_LAGS
        earliest = latest - PATTERN_MONTHS + 1
        window = [i for i in self.known(cutoff, kind) if earliest <= month_index(i.date) <= latest]
        if len({month_index(i.date) for i in window}) < 3:
            return None
        invoiced = sum(i.total for i in window)
        if invoiced <= 0:
            return None
        paid = [0.0] * PATTERN_LAGS
        for invoice in window:
            for day, amount in self.allocations.get(invoice.id, ()):
                if day > cutoff:
                    break
                lag = max(month_index(day) - month_index(invoice.date), 0)
                if lag < PATTERN_LAGS:
                    paid[lag] += amount
        return [p / invoiced for p in paid]

    def invoiced_between(self, first: date, last: date, kind: str) -> float:
        return sum(i.total for i in self.invoices if i.kind == kind and first <= i.date <= last)


def load_books(db: Session, company_id: int) -> Books:
    """All live invoices of the company and the allocations on them."""
    invoices = [
        InvoiceRow(i.id, i.party_id, i.invoice_type, i.invoice_date, i.due_date, float(i.total))
        for i in db.scalars(
            select(Invoice).where(Invoice.company_id == company_id, Invoice.status != "cancelled")
        )
    ]
    allocations: dict[int, list[tuple[date, float]]] = defaultdict(list)
    rows = db.execute(
        select(PaymentAllocation.invoice_id, Payment.payment_date, PaymentAllocation.amount)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(PaymentAllocation.company_id == company_id, Payment.company_id == company_id)
        .order_by(Payment.payment_date, Payment.id)
    )
    wanted = {i.id for i in invoices}
    for invoice_id, day, amount in rows:
        if invoice_id in wanted:
            allocations[invoice_id].append((day, float(amount)))
    return Books(invoices, dict(allocations))
