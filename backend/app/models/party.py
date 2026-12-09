from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import one_of


class Party(Record):
    __tablename__ = "parties"
    __table_args__ = (one_of("party_type", "customer", "supplier"),)

    party_type: Mapped[str]
    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    name_normalized: Mapped[str] = mapped_column(index=True)
    tax_id: Mapped[str | None]
    email: Mapped[str | None]
    phone: Mapped[str | None]
