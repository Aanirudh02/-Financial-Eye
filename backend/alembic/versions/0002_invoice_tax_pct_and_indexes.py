"""invoice tax rate and dashboard indexes

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invoices",
        sa.Column("tax_pct", sa.Numeric(5, 2), nullable=False, server_default="0"),
    )
    # existing invoices: the rate rebuilt from the stored amounts
    op.execute(
        """
        UPDATE invoices
        SET tax_pct = LEAST(100, round(tax_amount * 100 / (subtotal - discount_amount), 2))
        WHERE subtotal - discount_amount > 0
        """
    )
    op.alter_column("invoices", "tax_pct", server_default=None)
    op.create_check_constraint(
        op.f("ck_invoices_tax_pct_range"), "invoices", "tax_pct BETWEEN 0 AND 100"
    )
    op.create_index(
        "ix_invoices_type_status_due", "invoices", ["invoice_type", "status", "due_date"]
    )
    op.create_index("ix_payments_direction_date", "payments", ["direction", "payment_date"])


def downgrade() -> None:
    op.drop_index("ix_payments_direction_date", table_name="payments")
    op.drop_index("ix_invoices_type_status_due", table_name="invoices")
    op.drop_constraint(op.f("ck_invoices_tax_pct_range"), "invoices", type_="check")
    op.drop_column("invoices", "tax_pct")
