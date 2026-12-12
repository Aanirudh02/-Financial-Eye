"""investigation centre: alert workflow, audit trail, attachments, who created a record

Alert statuses become open, in_review, resolved (with an outcome) and false_alarm. Existing
`confirmed` alerts become `resolved` with the outcome `other_issue` (the old status did not say
what was wrong); `dismissed` become `false_alarm`. Both are closed "now", by nobody in particular.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "financial_eye_app"
OUTCOMES = "'duplicate_entry', 'pricing_error', 'suspected_fraud', 'other_issue'"


def _created_at() -> sa.Column:
    return sa.Column(
        "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    # ---------- alerts ----------
    op.drop_constraint(op.f("ck_alerts_status_valid"), "alerts", type_="check")
    op.add_column("alerts", sa.Column("assigned_to", sa.BigInteger(), nullable=True))
    op.add_column("alerts", sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("alerts", sa.Column("outcome", sa.String(), nullable=True))
    op.add_column("alerts", sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("alerts", sa.Column("closed_by", sa.BigInteger(), nullable=True))
    op.execute(
        "UPDATE alerts SET status = 'resolved', outcome = 'other_issue', closed_at = now() "
        "WHERE status = 'confirmed'"
    )
    op.execute(
        "UPDATE alerts SET status = 'false_alarm', closed_at = now() WHERE status = 'dismissed'"
    )
    op.create_check_constraint(
        op.f("ck_alerts_status_valid"),
        "alerts",
        "status IN ('open', 'in_review', 'resolved', 'false_alarm')",
    )
    op.create_check_constraint(
        op.f("ck_alerts_outcome_valid"), "alerts", f"outcome IS NULL OR outcome IN ({OUTCOMES})"
    )
    op.create_check_constraint(
        op.f("ck_alerts_outcome_matches_status"),
        "alerts",
        "(status = 'resolved') = (outcome IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_alerts_closed_matches_status"),
        "alerts",
        "(status IN ('resolved', 'false_alarm')) = (closed_at IS NOT NULL)",
    )
    for column in ("assigned_to", "closed_by"):
        op.create_foreign_key(
            op.f(f"fk_alerts_{column}_users"), "alerts", "users", [column], ["id"]
        )
    op.create_index(op.f("ix_alerts_status"), "alerts", ["company_id", "status", "risk_score"])
    op.create_index(op.f("ix_alerts_assigned_to"), "alerts", ["company_id", "assigned_to"])

    # ---------- who created a record ----------
    for table in ("invoices", "payments"):
        op.add_column(table, sa.Column("created_by", sa.BigInteger(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_created_by_users"), table, "users", ["created_by"], ["id"]
        )

    # ---------- attachments ----------
    op.create_table(
        "alert_attachments",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("alert_id", sa.BigInteger(), nullable=False),
        sa.Column("file_name", sa.String(), nullable=False),
        sa.Column("content_type", sa.String(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("uploaded_by", sa.BigInteger(), nullable=False),
        _created_at(),
        sa.CheckConstraint("size_bytes > 0", name=op.f("ck_alert_attachments_size_positive")),
        sa.ForeignKeyConstraint(
            ["company_id", "alert_id"], ["alerts.company_id", "alerts.id"], ondelete="CASCADE",
            name=op.f("fk_alert_attachments_company_id_alerts"),
        ),  # fmt: skip
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name=op.f("fk_alert_attachments_company_id_companies"),
        ),  # fmt: skip
        sa.ForeignKeyConstraint(
            ["uploaded_by"], ["users.id"], name=op.f("fk_alert_attachments_uploaded_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_attachments")),
    )
    op.create_index(
        op.f("ix_alert_attachments_alert_id"), "alert_attachments", ["company_id", "alert_id"]
    )

    # ---------- audit trail ----------
    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("clock_timestamp()"),
            nullable=False,
        ),  # fmt: skip
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("entity_type", sa.String(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _created_at(),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], name=op.f("fk_audit_events_company_id_companies")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_audit_events_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_entity"), "audit_events", ["company_id", "entity_type", "entity_id"]
    )
    op.create_index(op.f("ix_audit_events_at"), "audit_events", ["company_id", "at"])

    # ---------- row-level security ----------
    op.execute("ALTER TABLE alert_attachments ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE alert_attachments FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_isolation ON alert_attachments "
        "USING (company_id = ANY (app_company_ids())) "
        "WITH CHECK (company_id = ANY (app_company_ids()))"
    )
    # the audit trail is append-only: reading and adding are allowed, nothing else, and the
    # privileges below back this up
    op.execute("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY company_read ON audit_events FOR SELECT "
        "USING (company_id = ANY (app_company_ids()))"
    )
    op.execute(
        "CREATE POLICY company_append ON audit_events FOR INSERT "
        "WITH CHECK (company_id = ANY (app_company_ids()))"
    )
    op.execute(f"GRANT SELECT, INSERT ON audit_events TO {APP_ROLE}")
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("alert_attachments")

    for table in ("payments", "invoices"):
        op.drop_constraint(op.f(f"fk_{table}_created_by_users"), table, type_="foreignkey")
        op.drop_column(table, "created_by")

    op.drop_index(op.f("ix_alerts_assigned_to"), table_name="alerts")
    op.drop_index(op.f("ix_alerts_status"), table_name="alerts")
    for column in ("closed_by", "assigned_to"):
        op.drop_constraint(op.f(f"fk_alerts_{column}_users"), "alerts", type_="foreignkey")
    for name in (
        "closed_matches_status", "outcome_matches_status", "outcome_valid", "status_valid"
    ):  # fmt: skip
        op.drop_constraint(op.f(f"ck_alerts_{name}"), "alerts", type_="check")
    # the outcome and the reason notes are lost; the old statuses cannot say more
    op.execute("UPDATE alerts SET status = 'confirmed' WHERE status = 'resolved'")
    op.execute("UPDATE alerts SET status = 'dismissed' WHERE status = 'false_alarm'")
    for column in ("closed_by", "closed_at", "outcome", "assigned_at", "assigned_to"):
        op.drop_column("alerts", column)
    op.create_check_constraint(
        op.f("ck_alerts_status_valid"),
        "alerts",
        "status IN ('open', 'in_review', 'confirmed', 'dismissed')",
    )
