"""model versions: which detectors, weights and learned models each company uses

`ml_models` keeps every version of a company's detection parts. The app's login may add versions
and change which one is in use, but not rewrite or delete one. A partial unique index allows one
active version per kind and company. `detection_runs.model_versions` records what a run used.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-19 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "financial_eye_app"
KINDS = "'isolation_forest', 'statistical', 'aggregator', 'supervised'"


def upgrade() -> None:
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "ml_models",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True),
                  server_default=sa.text("clock_timestamp()"), nullable=False),
        sa.Column("train_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("train_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("features", jsonb, nullable=False),
        sa.Column("params", jsonb, nullable=False),
        sa.Column("metrics", jsonb, nullable=False),
        sa.Column("code_version", sa.String(), nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.CheckConstraint(f"kind IN ({KINDS})", name=op.f("ck_ml_models_kind_valid")),
        sa.CheckConstraint("status IN ('candidate', 'active', 'retired')",
                           name=op.f("ck_ml_models_status_valid")),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"],
                                name=op.f("fk_ml_models_company_id_companies")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"],
                                name=op.f("fk_ml_models_created_by_users")),
        sa.ForeignKeyConstraint(["activated_by"], ["users.id"],
                                name=op.f("fk_ml_models_activated_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ml_models")),
        sa.UniqueConstraint("company_id", "kind", "version",
                            name=op.f("uq_ml_models_company_id_kind_version")),
    )  # fmt: skip
    op.create_index(
        "uq_ml_models_one_active",
        "ml_models",
        ["company_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.add_column(
        "detection_runs",
        sa.Column("model_versions", jsonb, server_default=sa.text("'{}'::jsonb"), nullable=False),
    )

    op.execute("ALTER TABLE ml_models ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE ml_models FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_isolation ON ml_models "
        "USING (company_id = ANY (app_company_ids())) "
        "WITH CHECK (company_id = ANY (app_company_ids()))"
    )
    # default privileges gave the app everything; take back rewriting and deleting
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON ml_models FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT ON ml_models TO {APP_ROLE}")
    op.execute(f"GRANT UPDATE (status, activated_at, activated_by) ON ml_models TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_column("detection_runs", "model_versions")
    op.drop_table("ml_models")
