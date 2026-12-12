from sqlalchemy import BigInteger, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Record
from app.models.types import company_key, one_of

AI_KINDS = ("explanation", "answer", "report")


class AiOutput(Record):
    """One text the AI layer produced, with the checks it passed or failed.

    Append-only, like the audit trail: what the AI said, and on what evidence (`input_hash`), stays
    on record. `model` is the provider's model name, or "template" when no AI wrote the text.
    """

    __tablename__ = "ai_outputs"
    __table_args__ = (
        one_of("kind", *AI_KINDS),
        UniqueConstraint("company_id", "id"),
        Index("ix_ai_outputs_subject", "company_id", "subject_type", "subject_id"),
        Index("ix_ai_outputs_created_at", "company_id", "created_at"),
    )

    company_id: Mapped[int] = company_key()
    kind: Mapped[str]
    # what the text is about: ("alert", id) for explanations and reports; none for answers
    subject_type: Mapped[str | None]
    subject_id: Mapped[int | None] = mapped_column(BigInteger)
    prompt_version: Mapped[str]
    model: Mapped[str]
    # SHA-256 of the evidence pack the text was written from
    input_hash: Mapped[str]
    # {"summary": ..., "points": [{"text": ..., "cites": [...]}], "caveats": [...]}
    output: Mapped[dict] = mapped_column(JSONB)
    # every attempt's check results (app/ai/validate.py)
    validation: Mapped[dict] = mapped_column(JSONB)
    used_fallback: Mapped[bool]
    # whether an AI model was called (counts towards the company's daily cap)
    called_model: Mapped[bool]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
