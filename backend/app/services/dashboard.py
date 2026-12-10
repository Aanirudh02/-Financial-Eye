"""Dashboard and party figures, computed in SQL.

Cancelled invoices count nowhere. Sales, purchases, money received and money paid follow the date
range. Receivables, payables, overdue amounts, ageing and unallocated payments are balances as they
stand today, whatever the range.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import ColumnElement, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.models import Alert, Invoice, Party, Payment
from app.schemas.dashboard import (
    Ageing,
    AgeingRow,
    Month,
    Monthly,
    PartySummary,
    Summary,
    TopParty,
)
from app.schemas.finance import PartyRef
from app.services.ledger import OPEN_STATUSES

ZERO = Decimal("0.00")
OPEN_ALERT_STATUSES = ("open", "in_review")
# (label, most days overdue); "current" is not yet due
AGE_BUCKETS = (("1-30", 30), ("31-60", 60), ("61-90", 90))


def _between(column, date_from: date | None, date_to: date | None) -> list[ColumnElement]:
    conditions = []
    if date_from:
        conditions.append(column >= date_from)
    if date_to:
        conditions.append(column <= date_to)
    return conditions


def _money(value) -> Decimal:
    return Decimal(value or 0).quantize(ZERO)


LIVE_INVOICE = Invoice.status != "cancelled"
OPEN_INVOICE = Invoice.status.in_(OPEN_STATUSES)
INVOICE_BALANCE = Invoice.total - Invoice.amount_paid


def _open_flags(db: Session, *scope: ColumnElement) -> int:
    statement = (
        select(func.count())
        .select_from(Alert)
        .where(Alert.is_active, Alert.status.in_(OPEN_ALERT_STATUSES), *scope)
    )
    return db.scalar(statement) or 0


def summary(db: Session, date_from: date | None, date_to: date | None, today: date) -> Summary:
    flows = {
        kind: (_money(total), count)
        for kind, total, count in db.execute(
            select(Invoice.invoice_type, func.sum(Invoice.total), func.count())
            .where(LIVE_INVOICE, *_between(Invoice.invoice_date, date_from, date_to))
            .group_by(Invoice.invoice_type)
        )
    }
    cash = {
        direction: _money(total)
        for direction, total in db.execute(
            select(Payment.direction, func.sum(Payment.amount))
            .where(*_between(Payment.payment_date, date_from, date_to))
            .group_by(Payment.direction)
        )
    }
    overdue = Invoice.due_date < today
    balances = {
        kind: (_money(owed), _money(late), late_count)
        for kind, owed, late, late_count in db.execute(
            select(
                Invoice.invoice_type,
                func.sum(INVOICE_BALANCE),
                func.sum(case((overdue, INVOICE_BALANCE), else_=0)),
                func.count().filter(overdue),
            )
            .where(OPEN_INVOICE)
            .group_by(Invoice.invoice_type)
        )
    }
    unallocated = {
        direction: _money(total)
        for direction, total in db.execute(
            select(Payment.direction, func.sum(Payment.amount - Payment.allocated_amount)).group_by(
                Payment.direction
            )
        )
    }
    no_balance = (ZERO, ZERO, 0)
    return Summary(
        date_from=date_from,
        date_to=date_to,
        as_of=today,
        sales_total=flows.get("sales", (ZERO, 0))[0],
        sales_count=flows.get("sales", (ZERO, 0))[1],
        purchases_total=flows.get("purchase", (ZERO, 0))[0],
        purchases_count=flows.get("purchase", (ZERO, 0))[1],
        received_total=cash.get("in", ZERO),
        paid_total=cash.get("out", ZERO),
        receivables=balances.get("sales", no_balance)[0],
        payables=balances.get("purchase", no_balance)[0],
        overdue_receivables=balances.get("sales", no_balance)[1],
        overdue_payables=balances.get("purchase", no_balance)[1],
        overdue_sales_count=balances.get("sales", no_balance)[2],
        overdue_purchases_count=balances.get("purchase", no_balance)[2],
        unallocated_received=unallocated.get("in", ZERO),
        unallocated_paid=unallocated.get("out", ZERO),
        open_flags=_open_flags(db),
    )


def _month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def monthly(db: Session, date_from: date | None, date_to: date | None) -> Monthly:
    """Every month from the first to the last with any activity in the range, gaps as zero."""
    invoice_month = func.date_trunc("month", Invoice.invoice_date)
    payment_month = func.date_trunc("month", Payment.payment_date)
    values: dict[str, dict[str, Decimal]] = {}
    rows = list(
        db.execute(
            select(invoice_month, Invoice.invoice_type, func.sum(Invoice.total))
            .where(LIVE_INVOICE, *_between(Invoice.invoice_date, date_from, date_to))
            .group_by(invoice_month, Invoice.invoice_type)
        )
    )
    rows += list(
        db.execute(
            select(payment_month, Payment.direction, func.sum(Payment.amount))
            .where(*_between(Payment.payment_date, date_from, date_to))
            .group_by(payment_month, Payment.direction)
        )
    )
    field = {"sales": "sales", "purchase": "purchases", "in": "received", "out": "paid"}
    for month, kind, total in rows:
        values.setdefault(_month_key(month), {})[field[kind]] = _money(total)
    if not values:
        return Monthly(months=[])

    months = []
    first, last = min(values), max(values)
    year, month = int(first[:4]), int(first[5:])
    while (key := f"{year:04d}-{month:02d}") <= last:
        found = values.get(key, {})
        months.append(Month(month=key, **{name: found.get(name, ZERO) for name in field.values()}))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return Monthly(months=months)


def ageing(db: Session, today: date) -> Ageing:
    """Open balances by how many days past the due date they are."""
    bucket = case(
        (Invoice.due_date >= today, "current"),
        *[(Invoice.due_date >= today - timedelta(days=days), label) for label, days in AGE_BUCKETS],
        else_="90+",
    )
    found: dict[tuple[str, str], tuple[Decimal, int]] = {
        (kind, label): (_money(amount), count)
        for kind, label, amount, count in db.execute(
            select(Invoice.invoice_type, bucket, func.sum(INVOICE_BALANCE), func.count())
            .where(OPEN_INVOICE)
            .group_by(Invoice.invoice_type, bucket)
        )
    }
    labels = ["current", *(label for label, _ in AGE_BUCKETS), "90+"]

    def rows(kind: str) -> list[AgeingRow]:
        return [
            AgeingRow(bucket=label, amount=found.get((kind, label), (ZERO, 0))[0],
                      count=found.get((kind, label), (ZERO, 0))[1])
            for label in labels
        ]  # fmt: skip

    return Ageing(as_of=today, receivables=rows("sales"), payables=rows("purchase"))


def top_parties(
    db: Session, party_type: str, date_from: date | None, date_to: date | None, limit: int
) -> list[TopParty]:
    invoice_type = "sales" if party_type == "customer" else "purchase"
    invoiced = func.sum(Invoice.total)
    statement = (
        select(
            Party,
            invoiced,
            func.count(Invoice.id),
            func.sum(case((OPEN_INVOICE, INVOICE_BALANCE), else_=0)),
        )
        .join(Invoice, Invoice.party_id == Party.id)
        .where(
            Invoice.invoice_type == invoice_type,
            LIVE_INVOICE,
            *_between(Invoice.invoice_date, date_from, date_to),
        )
        .group_by(Party.id)
        .order_by(invoiced.desc(), Party.id)
        .limit(limit)
    )
    return [
        TopParty(
            party=PartyRef.model_validate(party),
            invoiced=_money(total),
            invoice_count=count,
            outstanding=_money(outstanding),
        )
        for party, total, count, outstanding in db.execute(statement)
    ]


def party_summary(db: Session, party: Party, today: date) -> PartySummary:
    overdue = Invoice.due_date < today
    invoiced, count, owed, late, open_count, last_invoice = db.execute(
        select(
            func.sum(Invoice.total),
            func.count(),
            func.sum(case((OPEN_INVOICE, INVOICE_BALANCE), else_=0)),
            func.sum(case((and_(OPEN_INVOICE, overdue), INVOICE_BALANCE), else_=0)),
            func.count().filter(OPEN_INVOICE),
            func.max(Invoice.invoice_date),
        ).where(Invoice.party_id == party.id, LIVE_INVOICE)
    ).one()
    paid, payment_count, unallocated, last_payment = db.execute(
        select(
            func.sum(Payment.amount),
            func.count(),
            func.sum(Payment.amount - Payment.allocated_amount),
            func.max(Payment.payment_date),
        ).where(Payment.party_id == party.id)
    ).one()
    flags = _open_flags(
        db,
        or_(
            and_(
                Alert.entity_type == "invoice",
                Alert.entity_id.in_(select(Invoice.id).where(Invoice.party_id == party.id)),
            ),
            and_(
                Alert.entity_type == "payment",
                Alert.entity_id.in_(select(Payment.id).where(Payment.party_id == party.id)),
            ),
        ),
    )
    return PartySummary(
        party=PartyRef.model_validate(party),
        as_of=today,
        invoiced_total=_money(invoiced),
        invoice_count=count,
        outstanding=_money(owed),
        overdue=_money(late),
        open_invoice_count=open_count,
        payments_total=_money(paid),
        payment_count=payment_count,
        unallocated=_money(unallocated),
        last_invoice_date=last_invoice,
        last_payment_date=last_payment,
        open_flags=flags,
    )
