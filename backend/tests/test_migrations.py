"""Migrations on a separate, throwaway database: 0003 moves existing data into Demo Company
without changing any total, can be undone, and leaves the schema matching the models."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from alembic import command
from app.db.base import Base

BACKEND = Path(__file__).resolve().parents[1]
COMPANY_TABLES = [
    "parties", "import_batches", "detection_runs", "invoices", "invoice_items", "payments",
    "payment_allocations", "bank_transactions", "alerts", "alert_signals", "alert_notes",
]  # fmt: skip

# data as the single-company schema (0002) stored it
OLD_DATA = """
INSERT INTO users (id, email, password_hash, role, is_active) OVERRIDING SYSTEM VALUE VALUES
    (1, 'admin@example.com', 'x', 'admin', true),
    (2, 'viewer@example.com', 'x', 'viewer', true);
INSERT INTO parties (id, party_type, code, name, name_normalized) OVERRIDING SYSTEM VALUE VALUES
    (1, 'customer', 'C001', 'Acme', 'acme');
INSERT INTO import_batches (id, file_name, file_sha256, entity_type, status, rows_total,
    rows_imported, rows_failed, errors, uploaded_by) OVERRIDING SYSTEM VALUE VALUES
    (1, 'i.csv', 'abc', 'invoices', 'completed', 2, 2, 0, '[]', 1);
INSERT INTO invoices (id, invoice_type, party_id, invoice_number, invoice_number_normalized,
    invoice_date, due_date, tax_pct, subtotal, discount_amount, tax_amount, total, amount_paid,
    status, import_batch_id) OVERRIDING SYSTEM VALUE VALUES
    (1, 'sales', 1, 'A-1', 'a1', '2026-01-01', '2026-01-31', 18, 100, 0, 18, 118, 118, 'paid', 1),
    (2, 'sales', 1, 'A-1', 'a1', '2026-01-02', '2026-02-01', 18, 100, 0, 18, 118, 0, 'unpaid', 1);
INSERT INTO invoice_items (invoice_id, description, item_key, quantity, unit_price,
    discount_pct, line_total) VALUES
    (1, 'Wire', 'wire', 1, 100, 0, 100), (2, 'Wire', 'wire', 1, 100, 0, 100);
INSERT INTO payments (id, direction, party_id, payment_date, amount, method, external_reference)
    OVERRIDING SYSTEM VALUE VALUES (1, 'in', 1, '2026-01-10', 118, 'bank', 'UTR1');
INSERT INTO payment_allocations (payment_id, invoice_id, amount) VALUES (1, 1, 118);
INSERT INTO bank_transactions (txn_date, external_reference, amount, direction,
    matched_payment_id) VALUES ('2026-01-11', 'UTR1', 118, 'in', 1);
INSERT INTO detection_runs (id, status, params, records_scored, alerts_raised)
    OVERRIDING SYSTEM VALUE VALUES (1, 'done', '{}', 3, 1);
INSERT INTO alerts (id, entity_type, entity_id, risk_score, risk_level, status, last_run_id,
    is_active) OVERRIDING SYSTEM VALUE VALUES (1, 'invoice', 2, 85, 'high', 'dismissed', 1, true);
INSERT INTO alert_signals (alert_id, code, source, points, message, evidence) VALUES
    (1, 'DUP_INVOICE_EXACT', 'rule', 85, 'Same as SI-000001', '{"related": ["SI-000001"]}');
INSERT INTO alert_notes (alert_id, user_id, note) VALUES (1, 1, 'checked');
"""
TOTALS = """
SELECT (SELECT sum(total) FROM invoices), (SELECT sum(amount) FROM payments),
       (SELECT count(*) FROM alerts), (SELECT count(*) FROM alert_notes)
"""


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    owner = make_url(os.environ["MIGRATION_DATABASE_URL"])
    name = "financial_eye_migration_test"
    admin = create_engine(owner.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    migrated = create_engine(owner.set(database=name), poolclass=NullPool)
    try:
        yield migrated
    finally:
        migrated.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def migrate(engine: Engine, action: str, revision: str) -> None:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        getattr(command, action)(config, revision)


def test_existing_data_moves_to_demo_company(engine: Engine):
    migrate(engine, "upgrade", "0002")
    with engine.begin() as connection:
        connection.execute(text(OLD_DATA))
        before = connection.execute(text(TOTALS)).one()

    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        demo = connection.execute(text("SELECT id, name FROM companies")).all()
        assert [name for _, name in demo] == ["Demo Company"]
        demo_id = demo[0][0]
        for table in COMPANY_TABLES:
            ids = connection.scalars(text(f"SELECT DISTINCT company_id FROM {table}")).all()
            assert ids == [demo_id], table
        assert connection.execute(text(TOTALS)).one() == before
        members = connection.execute(text(
            "SELECT u.email, m.role, u.is_superuser FROM company_members m "
            "JOIN users u ON u.id = m.user_id ORDER BY u.email"
        )).all()  # fmt: skip
        assert members == [("admin@example.com", "admin", True),
                           ("viewer@example.com", "viewer", False)]  # fmt: skip
        assert connection.scalar(text("SELECT count(*) FROM company_settings")) == 1
        protected = connection.execute(text(
            "SELECT relname FROM pg_class WHERE relrowsecurity AND relforcerowsecurity"
        )).scalars().all()  # fmt: skip
        assert set(COMPANY_TABLES) | {"company_settings"} <= set(protected)

    # and back: the old shape, with the roles restored
    migrate(engine, "downgrade", "0002")
    with engine.connect() as connection:
        assert connection.execute(text(TOTALS)).one() == before
        roles = connection.execute(text("SELECT email, role FROM users ORDER BY email")).all()
        assert roles == [("admin@example.com", "admin"), ("viewer@example.com", "viewer")]
        assert connection.scalar(text(
            "SELECT count(*) FROM information_schema.columns WHERE column_name = 'company_id'"
        )) == 0  # fmt: skip
    migrate(engine, "upgrade", "head")


def test_alert_statuses_move_to_the_new_workflow_and_back(engine: Engine):
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    migrate(engine, "upgrade", "0003")
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO companies (id, code, name, is_active) OVERRIDING SYSTEM VALUE
                VALUES (1, 'C', 'C', true);
            INSERT INTO detection_runs (id, company_id, status, params, records_scored,
                alerts_raised) OVERRIDING SYSTEM VALUE VALUES (1, 1, 'done', '{}', 0, 0);
            INSERT INTO alerts (id, company_id, entity_type, entity_id, risk_score, risk_level,
                status, last_run_id, is_active) OVERRIDING SYSTEM VALUE VALUES
                (1, 1, 'invoice', 1, 80, 'high', 'confirmed', 1, true),
                (2, 1, 'invoice', 2, 80, 'high', 'dismissed', 1, true),
                (3, 1, 'invoice', 3, 80, 'high', 'in_review', 1, true),
                (4, 1, 'invoice', 4, 80, 'high', 'open', 1, true);
        """))  # fmt: skip
    migrate(engine, "upgrade", "0004")
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT id, status, outcome, closed_at IS NOT NULL FROM alerts ORDER BY id"
        )).all()  # fmt: skip
        assert rows == [
            (1, "resolved", "other_issue", True),
            (2, "false_alarm", None, True),
            (3, "in_review", None, False),
            (4, "open", None, False),
        ]
        append_only = connection.scalar(text(
            "SELECT NOT has_table_privilege('financial_eye_app', 'audit_events', 'UPDATE') "
            "AND NOT has_table_privilege('financial_eye_app', 'audit_events', 'DELETE') "
            "AND has_table_privilege('financial_eye_app', 'audit_events', 'INSERT')"
        ))  # fmt: skip
        assert append_only
    migrate(engine, "downgrade", "0003")
    with engine.connect() as connection:
        statuses = connection.scalars(text("SELECT status FROM alerts ORDER BY id")).all()
        assert statuses == ["confirmed", "dismissed", "in_review", "open"]
    migrate(engine, "upgrade", "head")


def test_schema_matches_the_models(engine: Engine):
    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert differences == []


def test_a_fresh_database_gets_no_company(engine: Engine):
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM companies")) == 0


def test_ai_outputs_are_append_only_and_the_old_column_comes_back(engine: Engine):
    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        privileges = connection.execute(text(
            "SELECT has_table_privilege('financial_eye_app', 'ai_outputs', 'INSERT'), "
            "has_table_privilege('financial_eye_app', 'ai_outputs', 'UPDATE'), "
            "has_table_privilege('financial_eye_app', 'ai_outputs', 'DELETE')"
        )).one()  # fmt: skip
        assert tuple(privileges) == (True, False, False)
        secured = connection.scalar(text(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname = 'ai_outputs'"
        ))  # fmt: skip
        assert secured
    migrate(engine, "downgrade", "0004")
    with engine.connect() as connection:
        columns = connection.scalars(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'alerts' "
            "AND column_name LIKE 'explanation%'"
        )).all()  # fmt: skip
        assert columns == ["explanation"]
        assert connection.scalar(text("SELECT to_regclass('ai_outputs')")) is None
    migrate(engine, "upgrade", "head")


def test_party_keys_are_filled_for_existing_parties_and_removed_on_downgrade(engine: Engine):
    from app.services.normalize import normalize_email, normalize_phone, normalize_tax_id

    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    migrate(engine, "upgrade", "0005")
    details = [
        (1, "29abcde 1234-f1z5", "Buyer@Example.COM ", "+91 98765-43210"),
        (2, None, "", "12"),  # a phone with fewer than seven digits is no identifier
    ]
    with engine.begin() as connection:
        connection.execute(text("""
            INSERT INTO companies (id, code, name, is_active) OVERRIDING SYSTEM VALUE
                VALUES (1, 'C', 'C', true);
        """))  # fmt: skip
        for party_id, tax_id, email, phone in details:
            connection.execute(
                text(
                    "INSERT INTO parties (id, company_id, party_type, code, name, "
                    "name_normalized, tax_id, email, phone) OVERRIDING SYSTEM VALUE "
                    "VALUES (:i, 1, 'supplier', :code, 'N', 'n', :tax, :email, :phone)"
                ),
                {
                    "i": party_id,
                    "code": f"S{party_id}",
                    "tax": tax_id,
                    "email": email,
                    "phone": phone,
                },  # fmt: skip
            )
    migrate(engine, "upgrade", "0006")
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT id, tax_id_key, email_key, phone_key, is_related_party, related_note "
            "FROM parties ORDER BY id"
        )).all()  # fmt: skip
        assert rows == [
            (1, normalize_tax_id(details[0][1]), "buyer@example.com", "9876543210", False, None),
            (2, None, None, None, False, None),
        ]
        # the migration's own copy of the cleaning agrees with the app's
        assert rows[0][1] == normalize_tax_id(details[0][1]) == "29ABCDE1234F1Z5"
        assert rows[0][2] == normalize_email(details[0][2])
        assert rows[0][3] == normalize_phone(details[0][3])
    migrate(engine, "downgrade", "0005")
    with engine.connect() as connection:
        columns = connection.scalars(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'parties' "
            "AND (column_name LIKE '%\\_key' OR column_name LIKE 'related%' "
            "OR column_name = 'is_related_party')"
        )).all()  # fmt: skip
        assert "tax_id_key" not in columns and "is_related_party" not in columns
        assert connection.scalar(text("SELECT count(*) FROM parties")) == 2
    migrate(engine, "upgrade", "head")


def test_model_versions_are_kept_and_protected(engine: Engine):
    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        privileges = connection.execute(text(
            "SELECT has_table_privilege(r, 'ml_models', 'SELECT'), "
            "has_table_privilege(r, 'ml_models', 'INSERT'), "
            "has_table_privilege(r, 'ml_models', 'UPDATE'), "
            "has_table_privilege(r, 'ml_models', 'DELETE'), "
            "has_column_privilege(r, 'ml_models', 'status', 'UPDATE'), "
            "has_column_privilege(r, 'ml_models', 'params', 'UPDATE') "
            "FROM (VALUES ('financial_eye_app')) AS t(r)"
        )).one()  # fmt: skip
        assert tuple(privileges) == (True, True, False, False, True, False)
        secured = connection.scalar(text(
            "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
            "WHERE relname = 'ml_models'"
        ))  # fmt: skip
        assert secured
    migrate(engine, "downgrade", "0006")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT to_regclass('ml_models')")) is None
        columns = connection.scalars(text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'detection_runs'"
        )).all()  # fmt: skip
        assert "model_versions" not in columns
    migrate(engine, "upgrade", "head")


def test_forecasts_are_kept_and_protected(engine: Engine):
    migrate(engine, "upgrade", "head")
    with engine.connect() as connection:
        for table in ("forecast_runs", "forecast_points"):
            privileges = connection.execute(text(
                f"SELECT has_table_privilege(r, '{table}', 'SELECT'), "
                f"has_table_privilege(r, '{table}', 'INSERT'), "
                f"has_table_privilege(r, '{table}', 'UPDATE'), "
                f"has_table_privilege(r, '{table}', 'DELETE') "
                "FROM (VALUES ('financial_eye_app')) AS t(r)"
            )).one()  # fmt: skip
            assert tuple(privileges) == (True, True, False, False), table
            assert connection.scalar(text(
                f"SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                f"WHERE relname = '{table}'"
            )), table  # fmt: skip
    migrate(engine, "downgrade", "0007")
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT to_regclass('forecast_points')")) is None
        assert connection.scalar(text("SELECT to_regclass('forecast_runs')")) is None
    migrate(engine, "upgrade", "head")
