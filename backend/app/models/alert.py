from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import company_key, one_of, same_company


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
    records_scored: Mapped[int] = mapped_column(default=0)
    alerts_raised: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None]


class Alert(Record):
    __tablename__ = "alerts"
    __table_args__ = (
        one_of("entity_type", "invoice", "payment"),
        one_of("risk_level", "high", "medium", "low"),
        one_of("status", "open", "in_review", "confirmed", "dismissed"),
        CheckConstraint("risk_score BETWEEN 0 AND 100", name="risk_score_range"),
        UniqueConstraint("company_id", "entity_type", "entity_id"),
        UniqueConstraint("company_id", "id"),
        same_company("last_run_id", "detection_runs"),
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
    explanation: Mapped[str | None]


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
