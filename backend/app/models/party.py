from sqlalchemy import Boolean, Index, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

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
        # find parties that share a tax id, e-mail address or phone number (RELATED_PARTY)
        Index("ix_parties_tax_id_key", "company_id", "tax_id_key"),
        Index("ix_parties_email_key", "company_id", "email_key"),
        Index("ix_parties_phone_key", "company_id", "phone_key"),
    )

    company_id: Mapped[int] = company_key()
    party_type: Mapped[str]
    code: Mapped[str]
    name: Mapped[str]
    name_normalized: Mapped[str]
    tax_id: Mapped[str | None]
    email: Mapped[str | None]
    phone: Mapped[str | None]
    # the same details, cleaned for comparison (services/normalize.py); None when empty
    tax_id_key: Mapped[str | None]
    email_key: Mapped[str | None]
    phone_key: Mapped[str | None]
    # declared by the company: transactions with this party deserve a second look
    is_related_party: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    related_note: Mapped[str | None]
