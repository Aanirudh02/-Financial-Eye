from datetime import date
from decimal import Decimal

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import MONEY, one_of

COMPANY_ROLES = ("admin", "analyst", "viewer")


class Company(Record):
    """An independent business. Every financial record belongs to exactly one company."""

    __tablename__ = "companies"

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)


class CompanyMember(Record):
    """A user's role in one company. The same user can have different roles elsewhere."""

    __tablename__ = "company_members"
    __table_args__ = (
        one_of("role", *COMPANY_ROLES),
        UniqueConstraint("user_id", "company_id"),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str]


class CompanySettings(Record):
    """One row per company. Used by later phases (approval limits, cash forecast, detection)."""

    __tablename__ = "company_settings"

    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), unique=True
    )
    # {"sales": "500000.00", "purchase": ..., "in": ..., "out": ...}; empty means no limits
    approval_limits: Mapped[dict] = mapped_column(JSONB, default=dict)
    opening_cash_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    opening_cash_date: Mapped[date | None]
    fiscal_year_start_month: Mapped[int] = mapped_column(default=4)  # April, as in India
    # detection thresholds that differ from the defaults, by parameter name
    detection_overrides: Mapped[dict] = mapped_column(JSONB, default=dict)
