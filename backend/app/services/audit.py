"""The audit trail: one row per change worth explaining later.

Events are written in the same transaction as the change, so they exist exactly when it does.
The table is append-only (the app's database role cannot update or delete). `user_id` is None
when the system acted, for example a detection run finishing.
"""

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, User

# entity types
ALERT = "alert"
INVOICE = "invoice"
PAYMENT = "payment"
PARTY = "party"
IMPORT = "import_batch"
DETECTION_RUN = "detection_run"
SETTINGS = "company_settings"
ML_MODEL = "ml_model"
FORECAST = "forecast_run"
REPORT = "report"  # an export; the entity id is the company id


def _plain(value: Any) -> Any:
    """JSON-safe: money and dates as text, so an event reads the same years later."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    return value


def record(
    db: Session,
    company_id: int,
    user: User | None,
    action: str,
    entity_type: str,
    entity_id: int,
    **details: Any,
) -> AuditEvent:
    event = AuditEvent(
        company_id=company_id,
        user_id=user.id if user else None,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=_plain(details),
    )
    db.add(event)
    db.flush()
    return event


def events_for(
    db: Session, company_id: int, entity_type: str, entity_id: int
) -> list[tuple[AuditEvent, str | None]]:
    """Oldest first, each with the email of whoever acted (None for the system)."""
    rows = db.execute(
        select(AuditEvent, User.email)
        .outerjoin(User, User.id == AuditEvent.user_id)
        .where(
            AuditEvent.company_id == company_id,
            AuditEvent.entity_type == entity_type,
            AuditEvent.entity_id == entity_id,
        )
        .order_by(AuditEvent.id)
    )
    return [(event, email) for event, email in rows]


def changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> dict[str, list]:
    """{field: [old, new]} for the fields that differ."""
    return {
        key: [_plain(before[key]), _plain(after[key])]
        for key in after
        if before.get(key) != after[key]
    }
