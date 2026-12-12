from sqlalchemy import Index, UniqueConstraint
from sqlalchemy.orm import Mapped

from app.db.base import Record
from app.models.types import company_key, one_of


class Party(Record):
    __tablename__ = "parties"
    __table_args__ = (
        one_of("party_type", "customer", "supplier"),
        # codes are unique inside a company; two companies may both have a customer C001
        UniqueConstraint("company_id", "code"),
        UniqueConstraint("company_id", "id"),
        Index("ix_parties_name_normalized", "company_id", "name_normalized"),
    )

    company_id: Mapped[int] = company_key()
    party_type: Mapped[str]
    code: Mapped[str]
    name: Mapped[str]
    name_normalized: Mapped[str]
    tax_id: Mapped[str | None]
    email: Mapped[str | None]
    phone: Mapped[str | None]
