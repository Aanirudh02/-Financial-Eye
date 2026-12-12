"""multi-company: companies, memberships, company_id everywhere, row-level security

Every existing row moves to a new company "Demo Company" and every existing user becomes a member
of it with their old role; existing admins also become superusers, so someone can create the next
company. A fresh database gets no company.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-11 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "financial_eye_app"

# parents first: the composite foreign keys below need their (company_id, id) keys
COMPANY_TABLES = [
    "parties",
    "import_batches",
    "detection_runs",
    "invoices",
    "invoice_items",
    "payments",
    "payment_allocations",
    "bank_transactions",
    "alerts",
    "alert_signals",
    "alert_notes",
]
# tables other tables point to with (company_id, id)
PARENTS = ["parties", "import_batches", "detection_runs", "invoices", "payments", "alerts"]
# (table, column, target, on delete)
LINKS = [
    ("invoices", "party_id", "parties", None),
    ("invoices", "import_batch_id", "import_batches", None),
    ("invoice_items", "invoice_id", "invoices", "CASCADE"),
    ("payments", "party_id", "parties", None),
    ("payments", "import_batch_id", "import_batches", None),
    ("payment_allocations", "payment_id", "payments", "CASCADE"),
    ("payment_allocations", "invoice_id", "invoices", None),
    ("bank_transactions", "matched_payment_id", "payments", None),
    ("bank_transactions", "import_batch_id", "import_batches", None),
    ("alerts", "last_run_id", "detection_runs", None),
    ("alert_signals", "alert_id", "alerts", "CASCADE"),
    ("alert_notes", "alert_id", "alerts", "CASCADE"),
]
# (table, old name, old columns, new name, new columns): every index now starts with company_id
INDEXES = [
    ("parties", "ix_parties_name_normalized", ["name_normalized"],
     "ix_parties_name_normalized", ["company_id", "name_normalized"]),
    ("invoices", "ix_invoices_invoice_number_normalized", ["invoice_number_normalized"],
     "ix_invoices_number", ["company_id", "invoice_number_normalized"]),
    ("invoices", "ix_invoices_party_date", ["party_id", "invoice_date"],
     "ix_invoices_party_date", ["company_id", "party_id", "invoice_date"]),
    ("invoices", "ix_invoices_party_total", ["party_id", "total"],
     "ix_invoices_party_total", ["company_id", "party_id", "total"]),
    ("invoices", "ix_invoices_type_date", ["invoice_type", "invoice_date"],
     "ix_invoices_type_date", ["company_id", "invoice_type", "invoice_date"]),
    ("invoices", "ix_invoices_type_status_due", ["invoice_type", "status", "due_date"],
     "ix_invoices_type_status_due", ["company_id", "invoice_type", "status", "due_date"]),
    ("invoice_items", "ix_invoice_items_invoice_id", ["invoice_id"],
     "ix_invoice_items_invoice_id", ["company_id", "invoice_id"]),
    ("invoice_items", "ix_invoice_items_item_key", ["item_key"],
     "ix_invoice_items_item_key", ["company_id", "item_key"]),
    ("payments", "ix_payments_external_reference", ["external_reference"],
     "ix_payments_external_reference", ["company_id", "external_reference"]),
    ("payments", "ix_payments_party_date", ["party_id", "payment_date"],
     "ix_payments_party_date", ["company_id", "party_id", "payment_date"]),
    ("payments", "ix_payments_direction_date", ["direction", "payment_date"],
     "ix_payments_direction_date", ["company_id", "direction", "payment_date"]),
    ("payment_allocations", "ix_payment_allocations_invoice_id", ["invoice_id"],
     "ix_payment_allocations_invoice_id", ["company_id", "invoice_id"]),
    ("bank_transactions", "ix_bank_transactions_txn_date", ["txn_date"],
     "ix_bank_transactions_txn_date", ["company_id", "txn_date"]),
    ("bank_transactions", "ix_bank_transactions_external_reference", ["external_reference"],
     "ix_bank_transactions_external_reference", ["company_id", "external_reference"]),
    ("alert_signals", "ix_alert_signals_alert_id", ["alert_id"],
     "ix_alert_signals_alert_id", ["company_id", "alert_id"]),
    ("alert_notes", "ix_alert_notes_alert_id", ["alert_id"],
     "ix_alert_notes_alert_id", ["company_id", "alert_id"]),
]  # fmt: skip
# (table, old name, old columns, new name, new columns)
UNIQUES = [
    ("parties", "uq_parties_code", ["code"], "uq_parties_company_id_code", ["company_id", "code"]),
    ("alerts", "uq_alerts_entity_type_entity_id", ["entity_type", "entity_id"],
     "uq_alerts_company_id_entity_type_entity_id", ["company_id", "entity_type", "entity_id"]),
]  # fmt: skip
# tables protected by row-level security
RLS_TABLES = [*COMPANY_TABLES, "company_settings"]


def _old_fk(table: str, column: str, target: str) -> str:
    return f"fk_{table}_{column}_{target}"


def _new_fk(table: str, target: str) -> str:
    return f"fk_{table}_company_id_{target}"


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),  # fmt: skip
        sa.PrimaryKeyConstraint("id", name=op.f("pk_companies")),
        sa.UniqueConstraint("code", name=op.f("uq_companies_code")),
    )
    op.create_table(
        "company_members",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),  # fmt: skip
        sa.CheckConstraint("role IN ('admin', 'analyst', 'viewer')",
                           name=op.f("ck_company_members_role_valid")),  # fmt: skip
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE",
                                name=op.f("fk_company_members_company_id_companies")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE",
                                name=op.f("fk_company_members_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_members")),
        sa.UniqueConstraint("user_id", "company_id",
                            name=op.f("uq_company_members_user_id_company_id")),
    )  # fmt: skip
    op.create_index(op.f("ix_company_members_company_id"), "company_members", ["company_id"])
    op.create_table(
        "company_settings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("company_id", sa.BigInteger(), nullable=False),
        sa.Column("approval_limits", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("opening_cash_balance", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("opening_cash_date", sa.Date(), nullable=True),
        sa.Column("fiscal_year_start_month", sa.Integer(), nullable=False),
        sa.Column("detection_overrides", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
                  nullable=False),  # fmt: skip
        sa.ForeignKeyConstraint(["company_id"], ["companies.id"], ondelete="CASCADE",
                                name=op.f("fk_company_settings_company_id_companies")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_company_settings")),
        sa.UniqueConstraint("company_id", name=op.f("uq_company_settings_company_id")),
    )  # fmt: skip

    # ---------- existing data goes to Demo Company ----------
    exists = " OR ".join(f"EXISTS (SELECT 1 FROM {t})" for t in [*COMPANY_TABLES, "users"])
    has_data = bool(op.get_bind().scalar(sa.text(f"SELECT {exists}")))
    if has_data:
        op.execute(
            "INSERT INTO companies (code, name, is_active) VALUES ('DEMO', 'Demo Company', true)"
        )
        op.execute(
            """
            INSERT INTO company_settings
                (company_id, approval_limits, fiscal_year_start_month, detection_overrides)
            SELECT id, '{}', 4, '{}' FROM companies WHERE code = 'DEMO'
            """
        )
    demo = "(SELECT id FROM companies WHERE code = 'DEMO')"

    for table in COMPANY_TABLES:
        op.add_column(table, sa.Column("company_id", sa.BigInteger(), nullable=True))
        if has_data:
            op.execute(f"UPDATE {table} SET company_id = {demo}")
        op.alter_column(table, "company_id", nullable=False)
        op.create_foreign_key(
            _new_fk(table, "companies"), table, "companies", ["company_id"], ["id"]
        )

    # ---------- users: roles move to memberships ----------
    op.add_column(
        "users",
        sa.Column("is_superuser", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("users", "is_superuser", server_default=None)
    if has_data:
        op.execute(
            f"INSERT INTO company_members (user_id, company_id, role) "
            f"SELECT id, {demo}, role FROM users"
        )
        op.execute("UPDATE users SET is_superuser = true WHERE role = 'admin'")
    op.drop_constraint(op.f("ck_users_role_valid"), "users", type_="check")
    op.drop_column("users", "role")

    # ---------- keys and indexes ----------
    for table in PARENTS:
        op.create_unique_constraint(f"uq_{table}_company_id_id", table, ["company_id", "id"])
    for table, old, _old_columns, new, new_columns in UNIQUES:
        op.drop_constraint(old, table, type_="unique")
        op.create_unique_constraint(new, table, new_columns)
    op.drop_index("uq_import_batches_loaded_file", table_name="import_batches")
    op.create_index(
        "uq_import_batches_loaded_file", "import_batches", ["company_id", "file_sha256"],
        unique=True, postgresql_where=sa.text("rows_imported > 0"),
    )  # fmt: skip
    for table, column, target, ondelete in LINKS:
        op.drop_constraint(_old_fk(table, column, target), table, type_="foreignkey")
        op.create_foreign_key(
            _new_fk(table, target), table, target,
            ["company_id", column], ["company_id", "id"], ondelete=ondelete,
        )  # fmt: skip
    for table, old, _old_columns, new, new_columns in INDEXES:
        op.drop_index(old, table_name=table)
        op.create_index(new, table, new_columns)

    # ---------- row-level security ----------
    # NULLIF: once set in a session, the setting reads '' after the transaction ends
    op.execute(
        """
        CREATE FUNCTION app_company_ids() RETURNS bigint[]
        LANGUAGE sql STABLE
        AS $$ SELECT NULLIF(current_setting('app.company_ids', true), '')::bigint[] $$
        """
    )
    for table in RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY company_isolation ON {table} "
            f"USING (company_id = ANY (app_company_ids())) "
            f"WITH CHECK (company_id = ANY (app_company_ids()))"
        )

    # ---------- the role the API runs as ----------
    # NOLOGIN here; scripts/setup_app_role.py gives a login (password from DATABASE_URL) to it
    op.execute(
        f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} NOLOGIN;
            END IF;
        END $$
        """
    )
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"REVOKE ALL ON alembic_version FROM {APP_ROLE}")
    op.execute(f"GRANT SELECT ON alembic_version TO {APP_ROLE}")
    # tables added by later migrations are granted too
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {APP_ROLE}"
    )


def downgrade() -> None:
    bind = op.get_bind()
    if (bind.scalar(sa.text("SELECT count(*) FROM companies")) or 0) > 1:
        raise RuntimeError("Cannot downgrade: more than one company holds data")

    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {APP_ROLE}"
    )
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"REVOKE USAGE, SELECT ON SEQUENCES FROM {APP_ROLE}"
    )
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_ROLE}")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {APP_ROLE}")
    # the role itself is shared by every database on the server, so it is left in place

    for table in RLS_TABLES:
        op.execute(f"DROP POLICY company_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION app_company_ids()")

    for table, old, old_columns, new, _new_columns in INDEXES:
        op.drop_index(new, table_name=table)
        op.create_index(old, table, old_columns)
    for table, column, target, ondelete in LINKS:
        op.drop_constraint(_new_fk(table, target), table, type_="foreignkey")
        op.create_foreign_key(
            _old_fk(table, column, target), table, target, [column], ["id"], ondelete=ondelete
        )
    op.drop_index("uq_import_batches_loaded_file", table_name="import_batches")
    op.create_index(
        "uq_import_batches_loaded_file", "import_batches", ["file_sha256"],
        unique=True, postgresql_where=sa.text("rows_imported > 0"),
    )  # fmt: skip
    for table, old, old_columns, new, _new_columns in UNIQUES:
        op.drop_constraint(new, table, type_="unique")
        op.create_unique_constraint(old, table, old_columns)
    for table in PARENTS:
        op.drop_constraint(f"uq_{table}_company_id_id", table, type_="unique")

    op.add_column("users", sa.Column("role", sa.String(), nullable=True))
    op.execute(
        """
        UPDATE users SET role = COALESCE(
            (SELECT role FROM company_members m WHERE m.user_id = users.id LIMIT 1),
            CASE WHEN is_superuser THEN 'admin' ELSE 'viewer' END
        )
        """
    )
    op.alter_column("users", "role", nullable=False)
    op.create_check_constraint(
        op.f("ck_users_role_valid"), "users", "role IN ('admin', 'analyst', 'viewer')"
    )
    op.drop_column("users", "is_superuser")

    for table in reversed(COMPANY_TABLES):
        op.drop_constraint(_new_fk(table, "companies"), table, type_="foreignkey")
        op.drop_column(table, "company_id")

    op.drop_table("company_settings")
    op.drop_index(op.f("ix_company_members_company_id"), table_name="company_members")
    op.drop_table("company_members")
    op.drop_table("companies")
