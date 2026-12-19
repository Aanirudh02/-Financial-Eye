"""Company settings that detection reads. Members see them; admins change them."""

from decimal import Decimal

from fastapi import APIRouter

from app.api.deps import CompanyAdmin, CompanyScope, DbSession
from app.models import CompanySettings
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
