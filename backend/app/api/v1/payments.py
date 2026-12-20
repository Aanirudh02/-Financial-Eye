from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload

from app.api.deps import CompanyScope, CompanyWriter, DbSession
from app.api.pagination import Page, Paging, Sort, like_pattern, order_by, paginate
from app.models import BankTransaction, Invoice, Payment, PaymentAllocation
from app.schemas.finance import (
    Direction,
    Method,
    PartyRef,
    PaymentAllocationOut,
    PaymentCreate,
    PaymentOut,
    PaymentSaved,
    PaymentSummary,
    RecordRef,
)
from app.services.payments import PaymentError, create_payment, duplicate_warnings

router = APIRouter(prefix="/payments", tags=["payments"])

SORTABLE = {
    "payment_date": Payment.payment_date,
    "amount": Payment.amount,
    "ref_code": Payment.id,
}


def summary_of(payment: Payment) -> dict:
    return dict(
        id=payment.id,
        ref_code=payment.ref_code,
        direction=payment.direction,
        party=PartyRef.model_validate(payment.party),
        payment_date=payment.payment_date,
        amount=payment.amount,
        method=payment.method,
        external_reference=payment.external_reference,
        allocated=payment.allocated_amount,
        unallocated=payment.amount - payment.allocated_amount,
        created_at=payment.created_at,
    )


def detail_of(db: DbSession, payment: Payment) -> PaymentOut:
    allocations = db.execute(
        select(PaymentAllocation, Invoice)
        .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
        .where(
            PaymentAllocation.company_id == payment.company_id,
            PaymentAllocation.payment_id == payment.id,
        )
        .order_by(Invoice.invoice_date, Invoice.id)
    )
    bank = db.scalar(
        select(BankTransaction).where(
            BankTransaction.company_id == payment.company_id,
            BankTransaction.matched_payment_id == payment.id,
        )
    )
    return PaymentOut(
        **summary_of(payment),
        allocations=[
            PaymentAllocationOut(
                invoice=RecordRef(id=invoice.id, ref_code=invoice.ref_code),
                invoice_number=invoice.invoice_number,
                amount=allocation.amount,
            )
            for allocation, invoice in allocations
        ],
        bank_transaction=RecordRef(id=bank.id, ref_code=bank.ref_code) if bank else None,
        import_batch_id=payment.import_batch_id,
    )


@router.get("")
def list_payments(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    direction: Direction | None = None,
    party_id: int | None = None,
    method: Method | None = None,
    unallocated: Annotated[
        bool | None, Query(description="true: only payments with an unallocated part")
    ] = None,
    q: Annotated[str | None, Query(max_length=64, description="Reference or PM- code")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Sort = "-payment_date",
) -> Page[PaymentSummary]:
    statement = (
        select(Payment)
        .where(Payment.company_id == ctx.company_id)
        .options(selectinload(Payment.party))
        .order_by(order_by(sort, SORTABLE), Payment.id.desc())
    )
    if direction:
        statement = statement.where(Payment.direction == direction)
    if party_id is not None:
        statement = statement.where(Payment.party_id == party_id)
    if method:
        statement = statement.where(Payment.method == method)
    if unallocated is True:
        statement = statement.where(Payment.allocated_amount < Payment.amount)
    elif unallocated is False:
        statement = statement.where(Payment.allocated_amount >= Payment.amount)
    if date_from:
        statement = statement.where(Payment.payment_date >= date_from)
    if date_to:
        statement = statement.where(Payment.payment_date <= date_to)
    if q and q.strip():
        pattern = like_pattern(q.strip())
        statement = statement.where(
            or_(
                Payment.ref_code.ilike(pattern, escape="\\"),
                Payment.external_reference.ilike(pattern, escape="\\"),
            )
        )

    rows, total = paginate(db, statement, paging)
    return Page(
        items=[PaymentSummary(**summary_of(row)) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create(body: PaymentCreate, db: DbSession, ctx: CompanyWriter) -> PaymentSaved:
    try:
        payment = create_payment(db, ctx.company_id, body, ctx.user)
    except PaymentError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    warnings = duplicate_warnings(db, payment)
    db.commit()
    return PaymentSaved(payment=detail_of(db, payment), warnings=warnings)


@router.get("/{payment_id}")
def get(payment_id: int, db: DbSession, ctx: CompanyScope) -> PaymentOut:
    payment = db.scalar(
        select(Payment).where(Payment.company_id == ctx.company_id, Payment.id == payment_id)
    )
    if payment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    return detail_of(db, payment)
