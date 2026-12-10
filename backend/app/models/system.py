from sqlalchemy import ForeignKey, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import one_of


class User(Record):
    __tablename__ = "users"
    __table_args__ = (one_of("role", "admin", "analyst", "viewer"),)

    email: Mapped[str] = mapped_column(unique=True)
    password_hash: Mapped[str]
    role: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)


class ImportBatch(Record):
    __tablename__ = "import_batches"
    __table_args__ = (
        one_of("entity_type", "parties", "invoices", "payments", "bank-transactions"),
        one_of("status", "completed", "completed_with_errors", "failed"),
        # the same file cannot be loaded twice, but a file that loaded nothing may be retried
        Index(
            "uq_import_batches_loaded_file",
            "file_sha256",
            unique=True,
            postgresql_where=text("rows_imported > 0"),
        ),
    )

    file_name: Mapped[str]
    file_sha256: Mapped[str]
    entity_type: Mapped[str]
    status: Mapped[str]
    rows_total: Mapped[int]
    rows_imported: Mapped[int]
    rows_failed: Mapped[int]
    errors: Mapped[list] = mapped_column(JSONB, default=list)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
