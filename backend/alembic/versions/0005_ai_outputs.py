"""AI outputs: every explanation, answer and report the AI layer produced, with its checks

`alerts.explanation` (free text, never filled by any released version) is replaced by
`alerts.explanation_id`, a link inside the company to the cached explanation in `ai_outputs`.
Any text left in the old column is dropped: it was never validated.

`ai_outputs` is append-only for the app's login, like `audit_events`.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-12 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "financial_eye_app"


def upgrade() -> None:
    op.create_table(
        "ai_outputs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("subject_type", sa.String(), nullable=True),
        sa.Column("subject_id", sa.BigInteger(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("input_hash", sa.String(), nullable=False),
        sa.Column("output", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("validation", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("used_fallback", sa.Boolean(), nullable=False),
        sa.Column("called_model", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),  # fmt: skip
        sa.CheckConstraint(
            "kind IN ('explanation', 'answer', 'report')", name=op.f("ck_ai_outputs_kind_valid")
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name=op.f("fk_ai_outputs_company_id_companies")
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_ai_outputs_created_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ai_outputs")),
        sa.UniqueConstraint("company_id", "id", name=op.f("uq_ai_outputs_company_id_id")),
    )
    op.create_index(
        op.f("ix_ai_outputs_subject"), "ai_outputs", ["company_id", "subject_type", "subject_id"]
    )
    op.create_index(op.f("ix_ai_outputs_created_at"), "ai_outputs", ["company_id", "created_at"])

    op.drop_column("alerts", "explanation")
    op.add_column("alerts", sa.Column("explanation_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        op.f("fk_alerts_company_id_ai_outputs"), "alerts", "ai_outputs",
        ["company_id", "explanation_id"], ["company_id", "id"],
    )  # fmt: skip

    # row-level security: read and add inside the scoped companies, nothing else
    op.execute("ALTER TABLE ai_outputs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ai_outputs FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_read ON ai_outputs FOR SELECT "
        "USING (company_id = ANY (app_company_ids()))"
    )
    op.execute(
        "CREATE POLICY company_append ON ai_outputs FOR INSERT "
        "WITH CHECK (company_id = ANY (app_company_ids()))"
    )
    op.execute(f"GRANT SELECT, INSERT ON ai_outputs TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON ai_outputs FROM {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_constraint(op.f("fk_alerts_company_id_ai_outputs"), "alerts", type_="foreignkey")
    op.drop_column("alerts", "explanation_id")
    op.add_column("alerts", sa.Column("explanation", sa.String(), nullable=True))
    op.drop_table("ai_outputs")
