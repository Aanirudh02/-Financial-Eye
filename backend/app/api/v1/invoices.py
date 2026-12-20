from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import CompanyScope, CompanyWriter, DbSession, Today
from app.api.pagination import Page, Paging, Sort, like_pattern, order_by, paginate
from app.models import Invoice, Payment, PaymentAllocation
from app.schemas.finance import (
    InvoiceAllocationOut,
    InvoiceCreate,
    InvoiceItemOut,
    InvoiceOut,
    InvoiceSaved,
    InvoiceStatus,
    InvoiceSummary,
    InvoiceType,
    InvoiceUpdate,
    PartyRef,
    RecordRef,
)
from app.services.invoices import (
    InvoiceConflict,
    InvoiceError,
    cancel_invoice,
    create_invoice,
    duplicate_warnings,
    get_invoice,
    replace_invoice,
)
from app.services.ledger import OPEN_STATUSES, balance, is_overdue
from app.services.normalize import normalize_invoice_number

router = APIRouter(prefix="/invoices", tags=["invoices"])

SORTABLE = {
    "invoice_date": Invoice.invoice_date,
    "due_date": Invoice.due_date,
    "total": Invoice.total,
    "balance": Invoice.total - Invoice.amount_paid,
    "ref_code": Invoice.id,
}


def summary_of(invoice: Invoice, today: date) -> dict:
    overdue = is_overdue(invoice, today)
    return dict(
        id=invoice.id,
        ref_code=invoice.ref_code,
        invoice_type=invoice.invoice_type,
        party=PartyRef.model_validate(invoice.party),
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        due_date=invoice.due_date,
        total=invoice.total,
        amount_paid=invoice.amount_paid,
        balance=balance(invoice) if invoice.status != "cancelled" else Decimal("0.00"),
        status=invoice.status,
        is_overdue=overdue,
        days_overdue=(today - invoice.due_date).days if overdue else 0,
        created_at=invoice.created_at,
    )


def detail_of(db: DbSession, invoice: Invoice, today: date) -> InvoiceOut:
    allocations = db.execute(
        select(PaymentAllocation, Payment)
        .join(Payment, Payment.id == PaymentAllocation.payment_id)
        .where(
            PaymentAllocation.company_id == invoice.company_id,
            PaymentAllocation.invoice_id == invoice.id,
        )
        .order_by(Payment.payment_date, Payment.id)
    )
    return InvoiceOut(
        **summary_of(invoice, today),
        tax_pct=invoice.tax_pct,
        subtotal=invoice.subtotal,
        discount_amount=invoice.discount_amount,
        tax_amount=invoice.tax_amount,
        items=[InvoiceItemOut.model_validate(item) for item in invoice.items],
        allocations=[
            InvoiceAllocationOut(
                payment=RecordRef(id=payment.id, ref_code=payment.ref_code),
                payment_date=payment.payment_date,
                method=payment.method,
                amount=allocation.amount,
            )
            for allocation, payment in allocations
        ],
        import_batch_id=invoice.import_batch_id,
    )


def get_or_404(db: DbSession, company_id: int, invoice_id: int, lock: bool = False) -> Invoice:
    invoice = get_invoice(db, company_id, invoice_id, lock=lock)
    if invoice is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invoice not found")
    return invoice


def _http_error(error: Exception) -> HTTPException:
    code = status.HTTP_409_CONFLICT if isinstance(error, InvoiceConflict) else 422
    return HTTPException(status_code=code, detail=str(error))


@router.get("")
def list_invoices(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    today: Today,
    type: InvoiceType | None = None,
    party_id: int | None = None,
    status: Annotated[list[InvoiceStatus] | None, Query(max_length=4)] = None,
    overdue: bool | None = None,
    q: Annotated[str | None, Query(max_length=64, description="Number or reference")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Sort = "-invoice_date",
) -> Page[InvoiceSummary]:
    statement = (
        select(Invoice)
        .where(Invoice.company_id == ctx.company_id)
        .options(selectinload(Invoice.party))
        .order_by(order_by(sort, SORTABLE), Invoice.id.desc())
    )
    if type:
        statement = statement.where(Invoice.invoice_type == type)
    if party_id is not None:
        statement = statement.where(Invoice.party_id == party_id)
    if status:
        statement = statement.where(Invoice.status.in_(status))
    late = Invoice.status.in_(OPEN_STATUSES) & (Invoice.due_date < today)
    if overdue is True:
        statement = statement.where(late)
    elif overdue is False:
        statement = statement.where(~late)
    if date_from:
        statement = statement.where(Invoice.invoice_date >= date_from)
    if date_to:
        statement = statement.where(Invoice.invoice_date <= date_to)
    if q and q.strip():
        conditions = [Invoice.ref_code.ilike(like_pattern(q.strip()), escape="\\")]
        if number := normalize_invoice_number(q):
            conditions.append(
                Invoice.invoice_number_normalized.like(like_pattern(number), escape="\\")
            )
        statement = statement.where(or_(*conditions))

    rows, total = paginate(db, statement, paging)
    return Page(
        items=[InvoiceSummary(**summary_of(row, today)) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: InvoiceCreate, db: DbSession, ctx: CompanyWriter, today: Today) -> InvoiceSaved:
    try:
        invoice = create_invoice(db, ctx.company_id, body, ctx.user)
    except InvoiceError as error:
        raise _http_error(error) from error
    warnings = duplicate_warnings(db, invoice)
    db.commit()
    return InvoiceSaved(invoice=detail_of(db, invoice, today), warnings=warnings)


@router.get("/{invoice_id}")
def get(invoice_id: int, db: DbSession, ctx: CompanyScope, today: Today) -> InvoiceOut:
    return detail_of(db, get_or_404(db, ctx.company_id, invoice_id), today)


@router.put("/{invoice_id}")
def replace(
    invoice_id: int, body: InvoiceUpdate, db: DbSession, ctx: CompanyWriter, today: Today
) -> InvoiceSaved:
    invoice = get_or_404(db, ctx.company_id, invoice_id, lock=True)
    try:
        replace_invoice(db, invoice, body, ctx.user)
    except (InvoiceError, InvoiceConflict) as error:
        raise _http_error(error) from error
    warnings = duplicate_warnings(db, invoice)
    db.commit()
    return InvoiceSaved(invoice=detail_of(db, invoice, today), warnings=warnings)


@router.post("/{invoice_id}/cancel")
def cancel(invoice_id: int, db: DbSession, ctx: CompanyWriter, today: Today) -> InvoiceOut:
    invoice = get_or_404(db, ctx.company_id, invoice_id, lock=True)
    try:
        cancel_invoice(db, invoice, ctx.user)
    except InvoiceConflict as error:
        raise _http_error(error) from error
    db.commit()
    return detail_of(db, invoice, today)
