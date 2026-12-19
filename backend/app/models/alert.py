from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Record
from app.models.types import company_key, one_of, same_company

ALERT_STATUSES = ("open", "in_review", "resolved", "false_alarm")
CLOSED_STATUSES = ("resolved", "false_alarm")
# why a case was resolved; a resolved alert always has one
ALERT_OUTCOMES = ("duplicate_entry", "pricing_error", "suspected_fraud", "other_issue")
_OUTCOME_LIST = ", ".join(f"'{o}'" for o in ALERT_OUTCOMES)


class DetectionRun(Record):
    __tablename__ = "detection_runs"
    __table_args__ = (
        one_of("status", "running", "done", "failed"),
        UniqueConstraint("company_id", "id"),
    )

    company_id: Mapped[int] = company_key()
    status: Mapped[str] = mapped_column(default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    # {kind: {"id": ..., "version": ...}} of the ml_models versions the run used
    model_versions: Mapped[dict] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    records_scored: Mapped[int] = mapped_column(default=0)
    alerts_raised: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]


class Alert(Record):
    __tablename__ = "alerts"
    __table_args__ = (
        one_of("entity_type", "invoice", "payment"),
        one_of("risk_level", "high", "medium", "low"),
        one_of("status", *ALERT_STATUSES),
        CheckConstraint(
            f"outcome IS NULL OR outcome IN ({_OUTCOME_LIST})",
            name="outcome_valid",
        ),
        # resolved needs an outcome; no other status has one
        CheckConstraint(
            "(status = 'resolved') = (outcome IS NOT NULL)", name="outcome_matches_status"
        ),
        CheckConstraint(
            "(status IN ('resolved', 'false_alarm')) = (closed_at IS NOT NULL)",
            name="closed_matches_status",
        ),
        CheckConstraint("risk_score BETWEEN 0 AND 100", name="risk_score_range"),
        UniqueConstraint("company_id", "entity_type", "entity_id"),
        UniqueConstraint("company_id", "id"),
        same_company("last_run_id", "detection_runs"),
        same_company("explanation_id", "ai_outputs"),
        Index("ix_alerts_status", "company_id", "status", "risk_score"),
        Index("ix_alerts_assigned_to", "company_id", "assigned_to"),
    )

    company_id: Mapped[int] = company_key()
    entity_type: Mapped[str]
    # points to invoices or payments, so there is no foreign key
    entity_id: Mapped[int] = mapped_column(BigInteger)
    risk_score: Mapped[int]
    risk_level: Mapped[str]
    status: Mapped[str] = mapped_column(default="open")
    last_run_id: Mapped[int] = mapped_column(BigInteger)
    is_active: Mapped[bool] = mapped_column(default=True)
    # the cached AI explanation; a run clears it when the signals change
    explanation_id: Mapped[int | None] = mapped_column(BigInteger)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str | None]
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class AlertSignal(Record):
    __tablename__ = "alert_signals"
    __table_args__ = (
        one_of("source", "rule", "ml"),
        same_company("alert_id", "alerts", ondelete="CASCADE"),
        Index("ix_alert_signals_alert_id", "company_id", "alert_id"),
    )

    company_id: Mapped[int] = company_key()
    alert_id: Mapped[int] = mapped_column(BigInteger)
    code: Mapped[str]
    source: Mapped[str]
    points: Mapped[int]
    message: Mapped[str]
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)


class AlertNote(Record):
    __tablename__ = "alert_notes"
    __table_args__ = (
        same_company("alert_id", "alerts", ondelete="CASCADE"),
        Index("ix_alert_notes_alert_id", "company_id", "alert_id"),
    )

    company_id: Mapped[int] = company_key()
    alert_id: Mapped[int] = mapped_column(BigInteger)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str]


# what may be attached to a case, by kind (see app/services/attachments.py)
ATTACHMENT_KINDS = ("pdf", "png", "jpeg", "csv")


class AlertAttachment(Record):
    """A file kept with a case. The bytes live in the database, so a backup holds everything."""

    __tablename__ = "alert_attachments"
    __table_args__ = (
        same_company("alert_id", "alerts", ondelete="CASCADE"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index("ix_alert_attachments_alert_id", "company_id", "alert_id"),
    )

    company_id: Mapped[int] = company_key()
    alert_id: Mapped[int] = mapped_column(BigInteger)
    file_name: Mapped[str]
    content_type: Mapped[str]
    size_bytes: Mapped[int]
    sha256: Mapped[str]
    # not loaded with the row: lists and cases show only the details above
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class AuditEvent(Record):
    """Who did what, and when. Append-only: the app's database role cannot update or delete."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_entity", "company_id", "entity_type", "entity_id"),
        Index("ix_audit_events_at", "company_id", "at"),
    )

    company_id: Mapped[int] = company_key()
    # null when the system acted (a detection run finishing)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    action: Mapped[str]
    entity_type: Mapped[str]
    entity_id: Mapped[int] = mapped_column(BigInteger)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
