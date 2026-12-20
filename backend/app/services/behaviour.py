"""How customers pay and how supplier prices move: the company-wide figures behind the forecast
page. Computed on request from the books; nothing is stored."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.forecast.books import Books, InvoiceRow, load_books, month_index, month_start
from app.models import Invoice, InvoiceItem, Party
from app.schemas.finance import PartyRef
from app.schemas.forecast import (
    CustomerBehaviour,
    OverduePoint,
    PaymentBehaviour,
    PriceMonth,
    PriceTrend,
    PriceTrends,
)

CENT = Decimal("0.01")
RECENT_DAYS = 183  # "recent" settlements: about the last six months
TREND_DAYS = 5  # a change in average days late smaller than this is "steady"
TREND_MIN = 2  # settled invoices needed in each period before a trend is claimed
MAX_CUSTOMERS = 20
TREND_MONTHS = 12
TOP_ITEMS = 10
PRICE_MONTHS = 24


def _dec(value: float) -> Decimal:
    return Decimal(str(round(value, 2))).quantize(CENT)


def _end_of(index: int, today: date) -> date:
    """The last day of a month, but not later than today."""
    following = month_start(index + 1) - timedelta(days=1)
    return min(following, today)


def _overdue_trend(books: Books, today: date) -> list[OverduePoint]:
    points = []
    for index in range(month_index(today) - TREND_MONTHS + 1, month_index(today) + 1):
        day = _end_of(index, today)
        figures = {}
        for kind in ("sales", "purchase"):
            open_now = books.open_balances(day, kind)
            figures[kind] = (
                sum(balance for _, balance in open_now),
                sum(balance for invoice, balance in open_now if invoice.due < day),
            )
        points.append(
            OverduePoint(
                month=f"{index // 12:04d}-{index % 12 + 1:02d}",
                receivable_open=_dec(figures["sales"][0]),
                receivable_overdue=_dec(figures["sales"][1]),
                payable_open=_dec(figures["purchase"][0]),
                payable_overdue=_dec(figures["purchase"][1]),
            )
        )
    return points


def _average(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def payment_behaviour(db: Session, company_id: int, today: date) -> PaymentBehaviour:
    books = load_books(db, company_id)
    customers = {
        p.id: p
        for p in db.scalars(
            select(Party).where(Party.company_id == company_id, Party.party_type == "customer")
        )
    }
    by_party: dict[int, list[InvoiceRow]] = defaultdict(list)
    for invoice in books.invoices:
        if invoice.kind == "sales" and invoice.date <= today:
            by_party[invoice.party_id].append(invoice)

    rows = []
    every_late: list[int] = []
    recent_from = today - timedelta(days=RECENT_DAYS)
    for party_id, invoices in by_party.items():
        party = customers.get(party_id)
        if party is None:
            continue
        late_all: list[int] = []
        recent: list[int] = []
        earlier: list[int] = []
        open_amount = overdue_amount = 0.0
        for invoice in invoices:
            settled = books.settled_on(invoice, today)
            if settled is not None:
                days = max((settled - invoice.due).days, 0)
                late_all.append(days)
                (recent if settled >= recent_from else earlier).append(days)
            else:
                balance = invoice.total - books.paid(invoice.id, today)
                if balance > 0.005:
                    open_amount += balance
                    if invoice.due < today:
                        overdue_amount += balance
        every_late += late_all
        recent_avg, earlier_avg = _average(recent), _average(earlier)
        trend = None
        if len(recent) >= TREND_MIN and len(earlier) >= TREND_MIN:
            change = recent_avg - earlier_avg
            trend = (
                "slower"
                if change >= TREND_DAYS
                else "faster"
                if change <= -TREND_DAYS
                else "steady"
            )
        rows.append(
            CustomerBehaviour(
                party=PartyRef.model_validate(party),
                settled=len(late_all),
                average_days_late=_average(late_all),
                share_paid_late=(
                    round(sum(1 for d in late_all if d > 0) / len(late_all), 3)
                    if late_all
                    else None
                ),
                recent_days_late=recent_avg,
                earlier_days_late=earlier_avg,
                open_amount=_dec(open_amount),
                overdue_amount=_dec(overdue_amount),
                trend=trend,
            )
        )
    rows.sort(key=lambda r: (-r.overdue_amount, -r.open_amount, r.party.code))
    return PaymentBehaviour(
        as_of=today,
        customers=rows[:MAX_CUSTOMERS],
        overdue_trend=_overdue_trend(books, today),
        average_days_late=_average(every_late),
        note=(
            "Days late count from the due date to the day the invoice was paid in full; paying "
            "early counts as zero."
        ),
    )


def price_trends(db: Session, company_id: int, today: date) -> PriceTrends:
    """Per item bought, the average unit price paid each month (weighted by quantity; before
    discounts), and how the last three months compare with a year earlier."""
    first = month_start(month_index(today) - PRICE_MONTHS + 1)
    lines = db.execute(
        select(
            InvoiceItem.item_key,
            InvoiceItem.description,
            InvoiceItem.quantity,
            InvoiceItem.unit_price,
            InvoiceItem.line_total,
            Invoice.invoice_date,
            Invoice.party_id,
        )  # fmt: skip
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .where(
            InvoiceItem.company_id == company_id,
            Invoice.company_id == company_id,
            Invoice.invoice_type == "purchase",
            Invoice.status != "cancelled",
            Invoice.invoice_date >= first,
            Invoice.invoice_date <= today,
        )
        .order_by(Invoice.invoice_date)
    ).all()
    by_item: dict[str, list] = defaultdict(list)
    for line in lines:
        by_item[line.item_key].append(line)
    ranked = sorted(
        by_item.items(), key=lambda kv: (-sum(float(r.line_total) for r in kv[1]), kv[0])
    )[:TOP_ITEMS]

    items = []
    now = month_index(today)
    for _key, rows in ranked:
        paid: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])  # month -> [price*qty, qty]
        for r in rows:
            cell = paid[month_index(r.invoice_date)]
            cell[0] += float(r.unit_price) * float(r.quantity)
            cell[1] += float(r.quantity)
        price = {m: cell[0] / cell[1] for m, cell in paid.items() if cell[1] > 0}
        if not price:
            continue

        def window(end: int, price=price, paid=paid) -> float | None:
            months = [m for m in range(end - 2, end + 1) if m in price]
            weight = sum(paid[m][1] for m in months)
            return sum(price[m] * paid[m][1] for m in months) / weight if weight else None

        latest, year_ago = window(now), window(now - 12)
        compared = "the last three months against the same months a year earlier"
        change = None
        if latest and year_ago:
            change = round(100 * (latest - year_ago) / year_ago, 1)
        else:
            # not a year of history: the first three months seen against the last three
            earliest = min(price)
            if now - earliest >= 6:
                start_price = window(earliest + 2)
                if latest and start_price:
                    change = round(100 * (latest - start_price) / start_price, 1)
                    compared = "the last three months against the first three on record"
            if change is None:
                compared = "not enough months to compare"
        ordered = sorted(price)
        items.append(
            PriceTrend(
                item=rows[-1].description,
                suppliers=len({r.party_id for r in rows}),
                lines=len(rows),
                spend=_dec(sum(float(r.line_total) for r in rows)),
                first_price=_dec(price[ordered[0]]),
                latest_price=_dec(price[ordered[-1]]),
                change_pct=change,
                compared=compared,
                months=[
                    PriceMonth(
                        month=f"{m // 12:04d}-{m % 12 + 1:02d}",
                        price=_dec(price[m]),
                        quantity=_dec(paid[m][1]),
                    )
                    for m in ordered
                ],
            )
        )
    return PriceTrends(as_of=today, items=items)
