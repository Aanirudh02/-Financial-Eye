"""party profiles and new rules: related parties, cleaned contact details

Parties get `is_related_party` and `related_note` (declared by the company) and three cleaned copies
of tax id, e-mail and phone (`*_key`) with indexes, so detection can find parties that share
details. The keys of existing parties are filled here, with the same cleaning as
app/services/normalize.py (copied, so this migration keeps working if that file changes).

Profiles need no table: they are computed on request from the existing records.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19 18:00:00
"""

import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _tax_id_key(value: str | None) -> str | None:
    if not value:
        return None
    text = unicodedata.normalize("NFKC", value).upper()
    return "".join(c for c in text if unicodedata.category(c)[0] in "LMN") or None


def _email_key(value: str | None) -> str | None:
    return (value.strip().casefold() if value else "") or None


def _phone_key(value: str | None) -> str | None:
    digits = "".join(c for c in (value or "") if c.isdigit())
    return digits[-10:] if len(digits) >= 7 else None


def upgrade() -> None:
    op.add_column("parties", sa.Column("tax_id_key", sa.String(), nullable=True))
    op.add_column("parties", sa.Column("email_key", sa.String(), nullable=True))
    op.add_column("parties", sa.Column("phone_key", sa.String(), nullable=True))
    op.add_column(
        "parties",
        sa.Column("is_related_party", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("parties", sa.Column("related_note", sa.String(), nullable=True))

    connection = op.get_bind()
    parties = sa.table(
        "parties",
        sa.column("id", sa.BigInteger),
        sa.column("tax_id", sa.String),
        sa.column("email", sa.String),
        sa.column("phone", sa.String),
        sa.column("tax_id_key", sa.String),
        sa.column("email_key", sa.String),
        sa.column("phone_key", sa.String),
    )
    rows = connection.execute(sa.select(parties.c.id, parties.c.tax_id, parties.c.email,
                                        parties.c.phone)).all()  # fmt: skip
    for party_id, tax_id, email, phone in rows:
        connection.execute(
            parties.update()
            .where(parties.c.id == party_id)
            .values(
                tax_id_key=_tax_id_key(tax_id),
                email_key=_email_key(email),
                phone_key=_phone_key(phone),
            )
        )

    for column in ("tax_id_key", "email_key", "phone_key"):
        op.create_index(op.f(f"ix_parties_{column}"), "parties", ["company_id", column])


def downgrade() -> None:
    for column in ("phone_key", "email_key", "tax_id_key"):
        op.drop_index(op.f(f"ix_parties_{column}"), table_name="parties")
    for column in ("related_note", "is_related_party", "phone_key", "email_key", "tax_id_key"):
        op.drop_column("parties", column)
