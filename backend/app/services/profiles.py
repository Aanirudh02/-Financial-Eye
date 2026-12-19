"""A party's profile: how it usually behaves, in figures a reviewer can check by hand.

Everything is computed from the party's own invoices, payments and alerts. Price comparison for a
supplier looks at other suppliers of the same company only.
"""

from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ml.scoring import LEARNED
from app.models import (
    Alert,
    AlertSignal,
    Invoice,
    InvoiceItem,
    Party,
    Payment,
    PaymentAllocation,
)
from app.schemas.dashboard import PartyRef
from app.schemas.profile import AlertCounts, ItemPrice, MonthRow, PartyProfile
from app.services.ledger import OPEN_STATUSES

MONTHS = 12
COMPARE_DAYS = 180
MIN_OTHER_SUPPLIERS = 2
TOP_ITEMS = 10
CENT = Decimal("0.01")


def _money(value: float | Decimal | None) -> Decimal | None:
    return None if value is None else Decimal(str(round(float(value), 2))).quantize(CENT)


def _months(today: date) -> list[str]:
    year, month = today.year, today.month
    keys = []
    for _ in range(MONTHS):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return keys[::-1]


def _settled_dates(db: Session, company_id: int, invoices: list[Invoice]) -> dict[int, date]:
    """The day each invoice was fully paid: when its allocations first add up to the total."""
    ids = [inv.id for inv in invoices]
    if not ids:
        return {}
    rows = db.execute(
        select(PaymentAllocation.invoice_id, Payment.payment_date, PaymentAllocation.amount)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.company_id == company_id,
            Payment.company_id == company_id,
            PaymentAllocation.invoice_id.in_(ids),
        )
        .order_by(PaymentAllocation.invoice_id, Payment.payment_date, Payment.id)
    ).all()
    totals = {inv.id: inv.total for inv in invoices}
    paid: dict[int, Decimal] = defaultdict(Decimal)
    settled: dict[int, date] = {}
    for invoice_id, day, amount in rows:
        paid[invoice_id] += amount
        if invoice_id not in settled and paid[invoice_id] >= totals[invoice_id]:
            settled[invoice_id] = day
    return settled


def _timing(invoices: list[Invoice], settled: dict[int, date], today: date) -> dict:
    late_days: list[int] = []
    for inv in invoices:
        if inv.id in settled:
            late_days.append(max((settled[inv.id] - inv.due_date).days, 0))
    open_overdue = [i for i in invoices if i.status in OPEN_STATUSES and i.due_date < today]

    by_month: dict[str, list[int | None]] = defaultdict(list)  # None: unpaid and past due
    for inv in invoices:
        if inv.id in settled:
            by_month[inv.due_date.strftime("%Y-%m")].append(
                max((settled[inv.id] - inv.due_date).days, 0)
            )
        elif inv.status in OPEN_STATUSES and inv.due_date < today:
            by_month[inv.due_date.strftime("%Y-%m")].append(None)
        else:
            by_month[inv.due_date.strftime("%Y-%m")].append(-1)  # settled on time or not due yet
    rows = []
    for key in _months(today):
        days = by_month.get(key, [])
        late = [d for d in days if d is None or d > 0]
        paid_late = [d for d in days if d is not None and d > 0]
        rows.append(
            MonthRow(
                month=key,
                due=len(days),
                late=len(late),
                average_days_late=round(sum(paid_late) / len(paid_late), 1) if paid_late else None,
            )
        )
    return {
        "settled_count": len(late_days),
        "average_days_late": round(sum(late_days) / len(late_days), 1) if late_days else None,
        "share_paid_late": (
            round(sum(1 for d in late_days if d > 0) / len(late_days), 3) if late_days else None
        ),
        "open_overdue_count": len(open_overdue),
        "overdue_by_month": rows,
    }


def _items(db: Session, party: Party, invoices: list[Invoice]) -> list[ItemPrice]:
    """Per item the supplier billed: first and latest price, and the latest against what other
    suppliers charged for the same item in the 180 days up to the latest line."""
    if not invoices:
        return []
    lines = db.execute(
        select(
            InvoiceItem.item_key,
            InvoiceItem.description,
            InvoiceItem.unit_price,
            Invoice.invoice_date,
            Invoice.id,
        )  # fmt: skip
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            InvoiceItem.company_id == party.company_id,
            Invoice.company_id == party.company_id,
            Invoice.party_id == party.id,
            Invoice.status != "cancelled",
        )
        .order_by(Invoice.invoice_date, Invoice.id, InvoiceItem.id)
    ).all()
    by_item: dict[str, list] = defaultdict(list)
    for line in lines:
        by_item[line.item_key].append(line)
    top = sorted(by_item.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:TOP_ITEMS]
    if not top:
        return []

    others = db.execute(
        select(InvoiceItem.item_key, InvoiceItem.unit_price, Invoice.invoice_date, Invoice.party_id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            InvoiceItem.company_id == party.company_id,
            Invoice.company_id == party.company_id,
            Invoice.invoice_type == "purchase",
            Invoice.party_id != party.id,
            Invoice.status != "cancelled",
            InvoiceItem.item_key.in_([key for key, _ in top]),
        )
    ).all()
    others_by_item: dict[str, list] = defaultdict(list)
    for row in others:
        others_by_item[row.item_key].append(row)

    result = []
    for key, rows in top:
        first, latest = rows[0], rows[-1]
        first_price, latest_price = float(first.unit_price), float(latest.unit_price)
        window_start = latest.invoice_date - timedelta(days=COMPARE_DAYS)
        peers = [
            r for r in others_by_item.get(key, [])
            if window_start <= r.invoice_date <= latest.invoice_date
        ]  # fmt: skip
        suppliers = {r.party_id for r in peers}
        peer_median = (
            median(float(r.unit_price) for r in peers)
            if len(suppliers) >= MIN_OTHER_SUPPLIERS
            else None
        )
        result.append(
            ItemPrice(
                item=latest.description,
                lines=len(rows),
                first_price=_money(first_price),
                latest_price=_money(latest_price),
                latest_date=latest.invoice_date,
                change_pct=(
                    round(100 * (latest_price - first_price) / first_price, 1)
                    if first_price > 0 and len(rows) > 1
                    else None
                ),
                others_median_price=_money(peer_median),
                others_suppliers=len(suppliers),
                versus_others_pct=(
                    round(100 * (latest_price - peer_median) / peer_median, 1)
                    if peer_median
                    else None
                ),
            )
        )
    return result


def _alerts(db: Session, party: Party) -> AlertCounts:
    in_party = (
        (Alert.entity_type == "invoice")
        & Alert.entity_id.in_(select(Invoice.id).where(Invoice.party_id == party.id))
    ) | (
        (Alert.entity_type == "payment")
        & Alert.entity_id.in_(select(Payment.id).where(Payment.party_id == party.id))
    )
    alerts = db.execute(
        select(Alert.id, Alert.is_active, Alert.risk_level, Alert.status, Alert.outcome)
        .where(Alert.company_id == party.company_id, in_party)
    ).all()  # fmt: skip
    active = [a for a in alerts if a.is_active]
    codes: Counter[str] = Counter()
    if active:
        for _, code in db.execute(
            select(AlertSignal.alert_id, AlertSignal.code)
            .where(
                AlertSignal.company_id == party.company_id,
                AlertSignal.alert_id.in_([a.id for a in active]),
                AlertSignal.code != LEARNED,  # a ranking, not a reason
            )
            .distinct()
        ):
            codes[code] += 1
    return AlertCounts(
        total=len(alerts),
        active=len(active),
        by_level=dict(Counter(a.risk_level for a in active)),
        by_signal=dict(sorted(codes.items(), key=lambda kv: (-kv[1], kv[0]))),
        by_outcome=dict(Counter(a.outcome for a in alerts if a.outcome)),
        false_alarms=sum(1 for a in alerts if a.status == "false_alarm"),
    )


def party_profile(db: Session, party: Party, today: date) -> PartyProfile:
    invoices = list(
        db.scalars(
            select(Invoice)
            .where(
                Invoice.company_id == party.company_id,
                Invoice.party_id == party.id,
                Invoice.status != "cancelled",
            )
            .order_by(Invoice.invoice_date, Invoice.id)
        )
    )
    last_payment, first_payment = db.execute(
        select(func.max(Payment.payment_date), func.min(Payment.payment_date)).where(
            Payment.company_id == party.company_id, Payment.party_id == party.id
        )
    ).one()
    totals = [float(i.total) for i in invoices]
    dates = [i.invoice_date for i in invoices] + [d for d in (first_payment, last_payment) if d]
    timing = _timing(invoices, _settled_dates(db, party.company_id, invoices), today)
    return PartyProfile(
        party=PartyRef.model_validate(party),
        as_of=today,
        is_related_party=party.is_related_party,
        related_note=party.related_note,
        first_activity=min(dates) if dates else None,
        last_activity=max(dates) if dates else None,
        invoice_count=len(invoices),
        average_invoice=_money(sum(totals) / len(totals)) if totals else None,
        median_invoice=_money(median(totals)) if totals else None,
        largest_invoice=_money(max(totals)) if totals else None,
        items=_items(db, party, invoices) if party.party_type == "supplier" else [],
        alerts=_alerts(db, party),
        **timing,
    )
