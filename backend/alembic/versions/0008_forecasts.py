"""stored forecasts: what was predicted, and when

`forecast_runs` is one forecast made for one company on one day; `forecast_points` are its months,
one row per series and month. Both are append-only for the app's login (like `ai_outputs`), so a
stored forecast cannot be edited after the months it predicted have passed.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "financial_eye_app"
SERIES = "'sales', 'purchases', 'cash_in', 'cash_out', 'cash_balance'"


def upgrade() -> None:
    jsonb = postgresql.JSONB(astext_type=sa.Text())
    op.create_table(
        "forecast_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("horizon_months", sa.Integer(), nullable=False),
        sa.Column("history_months", sa.Integer(), nullable=False),
        sa.Column("method_by_series", jsonb, nullable=False),
        sa.Column("backtest", jsonb, nullable=False),
        sa.Column("details", jsonb, nullable=False),
        sa.Column("created_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.CheckConstraint("horizon_months BETWEEN 1 AND 24",
                           name=op.f("ck_forecast_runs_horizon_valid")),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"],
                                name=op.f("fk_forecast_runs_company_id_companies")),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"],
                                name=op.f("fk_forecast_runs_created_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecast_runs")),
        sa.UniqueConstraint("company_id", "id", name=op.f("uq_forecast_runs_company_id_id")),
    )  # fmt: skip
    op.create_index(op.f("ix_forecast_runs_as_of"), "forecast_runs", ["company_id", "as_of", "id"])

    op.create_table(
        "forecast_points",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("series", sa.String(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("predicted", sa.Numeric(14, 2), nullable=False),
        sa.Column("low", sa.Numeric(14, 2), nullable=False),
        sa.Column("high", sa.Numeric(14, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),
        sa.CheckConstraint(f"series IN ({SERIES})", name=op.f("ck_forecast_points_series_valid")),
        sa.CheckConstraint("EXTRACT(day FROM month) = 1",
                           name=op.f("ck_forecast_points_month_is_first_day")),
        sa.CheckConstraint("low <= predicted AND predicted <= high",
                           name=op.f("ck_forecast_points_range_holds_prediction")),
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"],
                                name=op.f("fk_forecast_points_company_id_companies")),
        sa.ForeignKeyConstraint(
            ["company_id", "run_id"], ["forecast_runs.company_id", "forecast_runs.id"],
            name=op.f("fk_forecast_points_company_id_forecast_runs"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecast_points")),
        sa.UniqueConstraint("company_id", "run_id", "series", "month",
                            name=op.f("uq_forecast_points_company_id_run_id_series_month")),
    )  # fmt: skip
    op.create_index(op.f("ix_forecast_points_series_month"), "forecast_points",
                    ["company_id", "series", "month"])  # fmt: skip

    for table in ("forecast_runs", "forecast_points"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY company_read ON {table} FOR SELECT "
            "USING (company_id = ANY (app_company_ids()))"
        )
        op.execute(
            f"CREATE POLICY company_append ON {table} FOR INSERT "
            "WITH CHECK (company_id = ANY (app_company_ids()))"
        )
        op.execute(f"GRANT SELECT, INSERT ON {table} TO {APP_ROLE}")
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")


def downgrade() -> None:
    op.drop_table("forecast_points")
    op.drop_table("forecast_runs")
