"""Company settings that detection reads. Members see them; admins change them."""

from decimal import Decimal

from fastapi import APIRouter, HTTPException

from app.api.deps import CompanyAdmin, CompanyScope, DbSession, Today
from app.models import CompanySettings
from app.schemas.forecast import OpeningBalance
from app.schemas.settings import ApprovalLimits
from app.services import audit

router = APIRouter(prefix="/settings", tags=["settings"])

KINDS = ("sales", "purchase", "in", "out")
CENT = Decimal("0.01")


def _settings(db: DbSession, company_id: int) -> CompanySettings:
    row = db.query(CompanySettings).filter(CompanySettings.company_id == company_id).first()
    if row is None:
        row = CompanySettings(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def _limits(row: CompanySettings) -> ApprovalLimits:
    stored = row.approval_limits or {}
    return ApprovalLimits.model_validate(
        {kind: stored.get(kind) for kind in KINDS if stored.get(kind)}
    )


@router.get("/approval-limits", response_model_by_alias=True)
def get_limits(db: DbSession, ctx: CompanyScope) -> ApprovalLimits:
    return _limits(_settings(db, ctx.company_id))


@router.put("/approval-limits", response_model_by_alias=True)
def put_limits(body: ApprovalLimits, db: DbSession, ctx: CompanyAdmin) -> ApprovalLimits:
    """Replace the limits. A kind left out (or null) has no limit."""
    row = _settings(db, ctx.company_id)
    given = {"sales": body.sales, "purchase": body.purchase, "in": body.in_, "out": body.out}
    new = {kind: str(v.quantize(CENT)) for kind, v in given.items() if v is not None}
    if new != (row.approval_limits or {}):
        audit.record(
            db, ctx.company_id, ctx.user, "settings.approval_limits_changed", audit.SETTINGS,
            ctx.company_id, before=row.approval_limits or {}, after=new,
        )  # fmt: skip
        row.approval_limits = new
    db.commit()
    return _limits(row)


def _opening(row: CompanySettings) -> OpeningBalance:
    return OpeningBalance(amount=row.opening_cash_balance, as_of=row.opening_cash_date)


@router.get("/opening-balance")
def get_opening_balance(db: DbSession, ctx: CompanyScope) -> OpeningBalance:
    return _opening(_settings(db, ctx.company_id))


@router.put("/opening-balance")
def put_opening_balance(
    body: OpeningBalance, db: DbSession, ctx: CompanyAdmin, today: Today
) -> OpeningBalance:
    """Set the cash in the bank at the end of a day, so the forecast can show an expected balance.
    Leave both empty to remove it."""
    if body.as_of and body.as_of > today:
        raise HTTPException(status_code=422, detail="The date cannot be in the future")
    row = _settings(db, ctx.company_id)
    amount = body.amount.quantize(CENT) if body.amount is not None else None
    if (amount, body.as_of) != (row.opening_cash_balance, row.opening_cash_date):
        audit.record(
            db, ctx.company_id, ctx.user, "settings.opening_balance_changed", audit.SETTINGS,
            ctx.company_id,
            before={"amount": row.opening_cash_balance, "as_of": row.opening_cash_date},
            after={"amount": amount, "as_of": body.as_of},
        )  # fmt: skip
        row.opening_cash_balance, row.opening_cash_date = amount, body.as_of
    db.commit()
    return _opening(row)
