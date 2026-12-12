from sqlalchemy import ForeignKey, Index, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import company_key, one_of


class User(Record):
    """A person who can sign in. Roles are per company (company_members), not here."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)
    # platform tasks only (creating companies, managing members); gives no access to company data
    is_superuser: Mapped[bool] = mapped_column(default=False)


class ImportBatch(Record):
    __tablename__ = "import_batches"
    __table_args__ = (
        one_of("entity_type", "parties", "invoices", "payments", "bank-transactions"),
        one_of("status", "completed", "completed_with_errors", "failed"),
        UniqueConstraint("company_id", "id"),
        # a company cannot load the same file twice, but a file that loaded nothing may be retried
        Index(
            "uq_import_batches_loaded_file",
            "company_id",
            "file_sha256",
            unique=True,
            postgresql_where=text("rows_imported > 0"),
        ),
    )

    company_id: Mapped[int] = company_key()

    file_name: Mapped[str]
    file_sha256: Mapped[str]
    entity_type: Mapped[str]
    status: Mapped[str]
    rows_total: Mapped[int]
    rows_imported: Mapped[int]
    rows_failed: Mapped[int]
    errors: Mapped[list] = mapped_column(JSONB, default=list)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
