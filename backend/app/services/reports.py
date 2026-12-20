"""Reports: the books of one company in a form that can be read, printed or exported.

Four reports: the sales and purchase registers, a financial summary, and the flagged
transactions. Each one is built for a single company; a party or record of another company is
never reachable (every query filters by `company_id`, and row-level security sits underneath).

Figures follow the same rules as the dashboard: cancelled invoices count nowhere, and receivables,
payables, overdue amounts and ageing are balances as of today whatever the date range. A flag
means "worth reviewing", never "fraud".
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import Alert, Company, Invoice, Party
from app.schemas.reports import (
    Cell,
    Report,
    ReportColumn,
    ReportFigure,
    ReportName,
    ReportSection,
)
from app.services import alerts as alert_service
from app.services import dashboard
from app.services.ledger import OPEN_STATUSES, balance, is_overdue
from app.services.parties import get_party

# A report this long is not something a person reads; ask for a narrower period instead.
MAX_EXPORT_ROWS = 20_000
CHUNK = 500
ZERO = Decimal("0.00")

INVOICE_STATUS_NAMES = {
    "unpaid": "Unpaid",
    "partial": "Partly paid",
    "paid": "Paid",
    "cancelled": "Cancelled",
}
LEVEL_NAMES = {"high": "High", "medium": "Medium", "low": "Low"}

# which filters each report accepts; anything else is refused instead of silently ignored
ACCEPTS = {
    "sales": {"date_from", "date_to", "party_id", "status", "overdue"},
    "purchases": {"date_from", "date_to", "party_id", "status", "overdue"},
    "financial-summary": {"date_from", "date_to"},
    "suspicious": {"date_from", "date_to", "party_id", "status", "level", "entity_type"},
}
TITLES = {
    "sales": "Sales register",
    "purchases": "Purchase register",
    "financial-summary": "Financial summary",
    "suspicious": "Flagged transactions",
}
INVOICE_STATUSES = set(INVOICE_STATUS_NAMES)
ALERT_STATUSES = set(alert_service.STATUS_NAMES)


class ReportError(Exception):
    """The request cannot be answered as asked (shown to the user, 422)."""


class ReportNotFound(ReportError):
    """The party named in the filters is not in this company (404)."""


class TooManyRows(ReportError):
    """The report is longer than an export may be (422)."""


@dataclass(frozen=True)
class ReportFilters:
    date_from: date | None = None
    date_to: date | None = None
    party_id: int | None = None
    status: tuple[str, ...] = ()
    overdue: bool | None = None
    level: tuple[str, ...] = ()
    entity_type: str | None = None

    def given(self) -> set[str]:
        return {
            name
            for name in ACCEPTS["sales"] | ACCEPTS["suspicious"]
            if getattr(self, name) not in (None, ())
        }


def money(value) -> str:
    return format(Decimal(value or 0).quantize(ZERO), "f")


def _text(value: str, label: str) -> ReportFigure:
    return ReportFigure(label=label, value=value, kind="text")


def _check(name: ReportName, filters: ReportFilters) -> None:
    unused = filters.given() - ACCEPTS[name]
    if unused:
        raise ReportError(
            f"The {TITLES[name].lower()} cannot be limited by {', '.join(sorted(unused))}"
        )
    if filters.date_from and filters.date_to and filters.date_to < filters.date_from:
        raise ReportError("date_to is before date_from")
    allowed = INVOICE_STATUSES if name in ("sales", "purchases") else ALERT_STATUSES
    bad = [s for s in filters.status if s not in allowed]
    if bad:
        raise ReportError(f"Unknown status {bad[0]!r}; use one of: {', '.join(sorted(allowed))}")


def _filter_lines(db: Session, company_id: int, filters: ReportFilters) -> list[ReportFigure]:
    lines: list[ReportFigure] = []
    if filters.date_from:
        lines.append(_text(filters.date_from.isoformat(), "From"))
    if filters.date_to:
        lines.append(_text(filters.date_to.isoformat(), "To"))
    if filters.party_id is not None:
        party = get_party(db, company_id, filters.party_id)
        if party is None:
            raise ReportNotFound("Party not found")
        lines.append(_text(f"{party.code} {party.name}", "Party"))
    if filters.status:
        names = INVOICE_STATUS_NAMES | alert_service.STATUS_NAMES
        lines.append(_text(", ".join(names[s] for s in filters.status), "Status"))
    if filters.overdue is not None:
        lines.append(_text("overdue only" if filters.overdue else "not overdue", "Overdue"))
    if filters.level:
        lines.append(_text(", ".join(LEVEL_NAMES[x] for x in filters.level), "Level"))
    if filters.entity_type:
        lines.append(_text(filters.entity_type, "Record type"))
    return lines


def _paged(rows_wanted: int | None, page: int | None, page_size: int | None):
    """(offset, limit) for one page, or everything when `page` is None (an export)."""
    if page is None or page_size is None:
        return 0, rows_wanted
    return (page - 1) * page_size, page_size


def build(
    db: Session,
    company: Company,
    name: ReportName,
    filters: ReportFilters,
    today: date,
    page: int | None = 1,
    page_size: int | None = 25,
) -> Report:
    """The report. `page=None` returns every row (for an export), up to MAX_EXPORT_ROWS."""
    _check(name, filters)
    lines = _filter_lines(db, company.id, filters)
    if name in ("sales", "purchases"):
        figures, sections, notes = _register(db, company.id, name, filters, today, page, page_size)
    elif name == "suspicious":
        figures, sections, notes = _flagged(db, company.id, filters, page, page_size)
    else:
        figures, sections, notes = _summary(db, company.id, filters, today)
    return Report(
        name=name,
        title=TITLES[name],
        company=company.name,
        as_of=today,
        filters=lines,
        figures=figures,
        sections=sections,
        notes=notes,
        page=page or 1,
        page_size=page_size or 0,
    )


# ---------- sales and purchase registers ----------

REGISTER_COLUMNS = (
    ("ref_code", "Reference", "text"),
    ("invoice_number", "Invoice number", "text"),
    ("party_code", "{party} code", "text"),
    ("party_name", "{party}", "text"),
    ("invoice_date", "Date", "date"),
    ("due_date", "Due date", "date"),
    ("subtotal", "Subtotal", "money"),
    ("discount", "Discount", "money"),
    ("tax", "Tax", "money"),
    ("total", "Total", "money"),
    ("paid", "Paid", "money"),
    ("balance", "Balance", "money"),
    ("status", "Status", "text"),
    ("days_overdue", "Days overdue", "int"),
)


def _register(
    db: Session,
    company_id: int,
    name: str,
    filters: ReportFilters,
    today: date,
    page: int | None,
    page_size: int | None,
):
    kind = "sales" if name == "sales" else "purchase"
    party_word = "Customer" if kind == "sales" else "Supplier"
    conditions = [Invoice.company_id == company_id, Invoice.invoice_type == kind]
    if filters.status:
        conditions.append(Invoice.status.in_(filters.status))
    else:
        conditions.append(Invoice.status != "cancelled")  # cancelled count nowhere
    if filters.party_id is not None:
        conditions.append(Invoice.party_id == filters.party_id)
    if filters.date_from:
        conditions.append(Invoice.invoice_date >= filters.date_from)
    if filters.date_to:
        conditions.append(Invoice.invoice_date <= filters.date_to)
    late = Invoice.status.in_(OPEN_STATUSES) & (Invoice.due_date < today)
    if filters.overdue is True:
        conditions.append(late)
    elif filters.overdue is False:
        conditions.append(~late)

    live = Invoice.status != "cancelled"
    open_balance = Invoice.total - Invoice.amount_paid
    count, total, paid, owed, late_amount = db.execute(
        select(
            func.count(),
            func.sum(Invoice.total),
            func.sum(Invoice.amount_paid),
            func.sum(open_balance),
            func.sum(case((late, open_balance), else_=0)),
        ).where(*conditions, live)
    ).one()
    total_rows = db.scalar(select(func.count()).select_from(Invoice).where(*conditions)) or 0
    if page is None and total_rows > MAX_EXPORT_ROWS:
        raise TooManyRows(
            f"{total_rows} rows is more than an export may hold ({MAX_EXPORT_ROWS}). "
            "Narrow the dates or pick a party."
        )

    offset, limit = _paged(None, page, page_size)
    statement = (
        select(Invoice, Party)
        .join(Party, (Party.company_id == Invoice.company_id) & (Party.id == Invoice.party_id))
        .where(*conditions)
        .order_by(Invoice.invoice_date, Invoice.id)
        .offset(offset)
    )
    if limit is not None:
        statement = statement.limit(limit)
    rows: list[list[Cell]] = []
    for invoice, party in db.execute(statement):
        cancelled = invoice.status == "cancelled"
        overdue = is_overdue(invoice, today)
        rows.append(
            [
                invoice.ref_code,
                invoice.invoice_number,
                party.code,
                party.name,
                invoice.invoice_date.isoformat(),
                invoice.due_date.isoformat(),
                money(invoice.subtotal),
                money(invoice.discount_amount),
                money(invoice.tax_amount),
                money(invoice.total),
                money(invoice.amount_paid),
                money(ZERO if cancelled else balance(invoice)),
                INVOICE_STATUS_NAMES[invoice.status],
                (today - invoice.due_date).days if overdue else 0,
            ]
        )
    columns = [
        ReportColumn(key=key, label=label.format(party=party_word), kind=kind_)
        for key, label, kind_ in REGISTER_COLUMNS
    ]
    figures = [
        ReportFigure(label="Invoices", value=count or 0, kind="int"),
        ReportFigure(label="Total", value=money(total), kind="money"),
        ReportFigure(label="Paid", value=money(paid), kind="money"),
        ReportFigure(label="Balance owed", value=money(owed), kind="money"),
        ReportFigure(
            label=f"Overdue as of {today.isoformat()}", value=money(late_amount), kind="money"
        ),
    ]
    notes = ["Cancelled invoices are left out of the figures."]
    if "cancelled" in filters.status:
        notes = ["Cancelled invoices are listed but count in no figure."]
    section = ReportSection(
        title=TITLES[name], columns=columns, rows=rows, total_rows=total_rows
    )
    return figures, [section], notes


# ---------- flagged transactions ----------

FLAGGED_COLUMNS = (
    ("case", "Case", "int"),
    ("level", "Level", "text"),
    ("score", "Score", "int"),
    ("status", "Status", "text"),
    ("outcome", "Outcome", "text"),
    ("record", "Record", "text"),
    ("kind", "Kind", "text"),
    ("party_code", "Party code", "text"),
    ("party_name", "Party", "text"),
    ("record_date", "Record date", "date"),
    ("amount", "Amount", "money"),
    ("reasons", "Why it was flagged", "text"),
    ("assignee", "Assigned to", "text"),
    ("notes", "Notes", "int"),
    ("flagged_on", "Flagged on", "date"),
    ("closed_on", "Closed on", "date"),
)


def _flagged(
    db: Session, company_id: int, filters: ReportFilters, page: int | None, page_size: int | None
):
    statement = alert_service.filtered(
        company_id,
        alert_service.AlertFilters(
            level=list(filters.level) or None,
            status=list(filters.status) or None,
            entity_type=filters.entity_type,
            party_id=filters.party_id,
            date_from=filters.date_from,
            date_to=filters.date_to,
        ),
    )
    subquery = statement.order_by(None).subquery()
    by_level: dict[str, int] = {}
    working = 0
    for level, status, count in db.execute(
        select(subquery.c.risk_level, subquery.c.status, func.count()).group_by(
            subquery.c.risk_level, subquery.c.status
        )
    ):
        by_level[level] = by_level.get(level, 0) + count
        if status in ("open", "in_review"):
            working += count
    total_rows = sum(by_level.values())
    if page is None and total_rows > MAX_EXPORT_ROWS:
        raise TooManyRows(
            f"{total_rows} rows is more than an export may hold ({MAX_EXPORT_ROWS}). "
            "Narrow the dates or the level."
        )

    ordered = statement.order_by(Alert.risk_score.desc(), Alert.id.desc())
    offset, limit = _paged(None, page, page_size)
    alerts: list[Alert] = []
    if limit is not None:
        alerts = list(db.scalars(ordered.offset(offset).limit(limit)))
    else:  # everything, read in chunks so the summaries stay small
        position = 0
        while chunk := list(db.scalars(ordered.offset(position).limit(CHUNK))):
            alerts += chunk
            position += CHUNK
    rows: list[list[Cell]] = []
    for item in alert_service.summaries(db, company_id, alerts):
        record = item.record
        rows.append(
            [
                item.id,
                LEVEL_NAMES[item.risk_level],
                item.risk_score,
                alert_service.STATUS_NAMES[item.status],
                alert_service.OUTCOME_NAMES[item.outcome].capitalize() if item.outcome else None,
                record.ref_code if record else None,
                record.kind if record else None,
                record.party.code if record else None,
                record.party.name if record else None,
                record.date.isoformat() if record else None,
                money(record.amount) if record else None,
                " | ".join(reason.message for reason in item.reasons),
                item.assignee.email if item.assignee else None,
                item.note_count,
                item.created_at.date().isoformat(),
                item.closed_at.date().isoformat() if item.closed_at else None,
            ]
        )
    columns = [ReportColumn(key=k, label=label, kind=kind) for k, label, kind in FLAGGED_COLUMNS]
    figures = [
        ReportFigure(label="Flagged records", value=total_rows, kind="int"),
        ReportFigure(label="High", value=by_level.get("high", 0), kind="int"),
        ReportFigure(label="Medium", value=by_level.get("medium", 0), kind="int"),
        ReportFigure(label="Low", value=by_level.get("low", 0), kind="int"),
        ReportFigure(label="Still open or in review", value=working, kind="int"),
    ]
    notes = [
        "A flag means the record is worth reviewing. It is not a finding that anything is wrong.",
        "Records a later detection run no longer flags are left out unless a case is in review.",
    ]
    section = ReportSection(
        title=TITLES["suspicious"], columns=columns, rows=rows, total_rows=total_rows
    )
    return figures, [section], notes


# ---------- financial summary ----------


def _summary(db: Session, company_id: int, filters: ReportFilters, today: date):
    figures_of = dashboard.summary(db, company_id, filters.date_from, filters.date_to, today)
    monthly = dashboard.monthly(db, company_id, filters.date_from, filters.date_to)
    ageing = dashboard.ageing(db, company_id, today)
    as_of = today.isoformat()

    def fig(label: str, value, kind: str = "money") -> ReportFigure:
        shown = money(value) if kind == "money" else value
        return ReportFigure(label=label, value=shown, kind=kind)

    figures = [
        fig("Sales", figures_of.sales_total),
        fig("Purchases", figures_of.purchases_total),
        fig("Money received", figures_of.received_total),
        fig("Money paid", figures_of.paid_total),
        fig(f"Receivables as of {as_of}", figures_of.receivables),
        fig(f"Payables as of {as_of}", figures_of.payables),
        fig(f"Overdue receivables as of {as_of}", figures_of.overdue_receivables),
        fig(f"Overdue payables as of {as_of}", figures_of.overdue_payables),
        fig(f"Unallocated money received as of {as_of}", figures_of.unallocated_received),
        fig(f"Unallocated money paid as of {as_of}", figures_of.unallocated_paid),
        fig(f"Open flags as of {as_of}", figures_of.open_flags, "int"),
    ]

    def section(title: str, columns: list[tuple[str, str, str]], rows: list[list[Cell]]):
        return ReportSection(
            title=title,
            columns=[ReportColumn(key=k, label=label, kind=kind) for k, label, kind in columns],
            rows=rows,
            total_rows=len(rows),
        )

    ageing_columns = [
        ("bucket", "Days overdue", "text"),
        ("count", "Invoices", "int"),
        ("amount", "Amount", "money"),
    ]

    def ageing_rows(rows) -> list[list[Cell]]:
        names = {"current": "Not yet due"}
        return [[names.get(r.bucket, r.bucket), r.count, money(r.amount)] for r in rows]

    top_columns = [
        ("code", "Code", "text"),
        ("name", "Name", "text"),
        ("count", "Invoices", "int"),
        ("invoiced", "Invoiced", "money"),
        ("outstanding", "Still owed", "money"),
    ]

    def top_rows(kind: str) -> list[list[Cell]]:
        found = dashboard.top_parties(
            db, company_id, kind, filters.date_from, filters.date_to, limit=10
        )
        return [
            [t.party.code, t.party.name, t.invoice_count, money(t.invoiced), money(t.outstanding)]
            for t in found
        ]

    sections = [
        section(
            "Month by month",
            [
                ("month", "Month", "text"),
                ("sales", "Sales", "money"),
                ("purchases", "Purchases", "money"),
                ("received", "Money received", "money"),
                ("paid", "Money paid", "money"),
            ],
            [
                [m.month, money(m.sales), money(m.purchases), money(m.received), money(m.paid)]
                for m in monthly.months
            ],
        ),
        section("Receivables by age", ageing_columns, ageing_rows(ageing.receivables)),
        section("Payables by age", ageing_columns, ageing_rows(ageing.payables)),
        section("Top customers", top_columns, top_rows("customer")),
        section("Top suppliers", top_columns, top_rows("supplier")),
    ]
    notes = [
        "Sales, purchases, money received and money paid follow the date range. Receivables, "
        f"payables, overdue amounts, ageing and unallocated money are balances as of {as_of}, "
        "whatever the range.",
        "Cancelled invoices count nowhere.",
    ]
    return figures, sections, notes
