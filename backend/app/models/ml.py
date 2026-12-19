from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import company_key, one_of

# isolation_forest and statistical: refitted in every run; a version records parameters and code
# aggregator: the signal weights; supervised: the model learned from closed cases
MODEL_KINDS = ("isolation_forest", "statistical", "aggregator", "supervised")
MODEL_STATUSES = ("candidate", "active", "retired")


class MlModel(Record):
    """One version of one part of detection, for one company.

    Nothing about a version changes after it is created except which one is in use (the app's
    database role may update only those columns), and versions are never deleted, so every run can
    be traced to what it used. A model is stored as plain numbers in `params`, never as pickled
    code.
    """

    __tablename__ = "ml_models"
    __table_args__ = (
        one_of("kind", *MODEL_KINDS),
        one_of("status", *MODEL_STATUSES),
        UniqueConstraint("company_id", "kind", "version"),
        Index(
            "uq_ml_models_one_active",
            "company_id",
            "kind",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    company_id: Mapped[int] = company_key()
    kind: Mapped[str]
    version: Mapped[int]
    status: Mapped[str] = mapped_column(default="candidate")
    trained_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp()
    )
    # learned versions: the closing times of the first and last case learned from
    train_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    train_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    features: Mapped[list] = mapped_column(JSONB, default=list)
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    # how it did on cases closed after its training, next to the version then in use
    metrics: Mapped[dict] = mapped_column(JSONB, default=dict)
    code_version: Mapped[str]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # the last time it was put into use, and by whom (null: automatically)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    activated_by: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("users.id"))
