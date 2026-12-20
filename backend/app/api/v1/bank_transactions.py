from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import or_, select

from app.api.deps import CompanyScope, CompanyWriter, DbSession
from app.api.limits import AutoMatchLimit
from app.api.pagination import Page, Paging, Sort, like_pattern, order_by, paginate
from app.models import BankTransaction, Payment
from app.schemas.finance import AutoMatchResult, BankTransactionOut, Direction, RecordRef
from app.services.bank import auto_match

router = APIRouter(prefix="/bank-transactions", tags=["bank transactions"])

SORTABLE = {"txn_date": BankTransaction.txn_date, "amount": BankTransaction.amount}


@router.get("")
def list_bank_transactions(
    db: DbSession,
    ctx: CompanyScope,
    paging: Paging,
    matched: bool | None = None,
    direction: Direction | None = None,
    q: Annotated[str | None, Query(max_length=64, description="Description or reference")] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Sort = "-txn_date",
) -> Page[BankTransactionOut]:
    statement = (
        select(BankTransaction)
        .where(BankTransaction.company_id == ctx.company_id)
        .order_by(order_by(sort, SORTABLE), BankTransaction.id.desc())
    )
    if matched is True:
        statement = statement.where(BankTransaction.matched_payment_id.is_not(None))
    elif matched is False:
        statement = statement.where(BankTransaction.matched_payment_id.is_(None))
    if direction:
        statement = statement.where(BankTransaction.direction == direction)
    if date_from:
        statement = statement.where(BankTransaction.txn_date >= date_from)
    if date_to:
        statement = statement.where(BankTransaction.txn_date <= date_to)
    if q and q.strip():
        pattern = like_pattern(q.strip())
        statement = statement.where(
            or_(
                BankTransaction.description.ilike(pattern, escape="\\"),
                BankTransaction.external_reference.ilike(pattern, escape="\\"),
            )
        )

    rows, total = paginate(db, statement, paging)
    payment_ids = [row.matched_payment_id for row in rows if row.matched_payment_id]
    codes = dict(
        db.execute(
            select(Payment.id, Payment.ref_code).where(
                Payment.company_id == ctx.company_id, Payment.id.in_(payment_ids)
            )
        ).all()
    )
    return Page(
        items=[
            BankTransactionOut(
                id=row.id,
                ref_code=row.ref_code,
                txn_date=row.txn_date,
                description=row.description,
                external_reference=row.external_reference,
                amount=row.amount,
                direction=row.direction,
                matched_payment=(
                    RecordRef(id=row.matched_payment_id, ref_code=codes[row.matched_payment_id])
                    if row.matched_payment_id
                    else None
                ),
            )
            for row in rows
        ],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/auto-match")
def run_auto_match(db: DbSession, ctx: CompanyWriter, _limit: AutoMatchLimit) -> AutoMatchResult:
    matched, unmatched = auto_match(db, ctx.company_id)
    db.commit()
    return AutoMatchResult(matched=matched, still_unmatched=unmatched)
