"""Point the app at a separate test database, created and migrated before any test runs.

Imported by conftest.py before any app module, because settings and the engine are created
once at import. Tests never touch the development database. Like the API, tests connect as the
app role, so row-level security is active in every test.
"""

import os
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from alembic import command
from app.core.config import Settings
from app.db.roles import ensure_app_login

BACKEND = Path(__file__).resolve().parents[1]


def _test_url(url: URL) -> URL:
    name = url.database if url.database.endswith("_test") else f"{url.database}_test"
    return url.set(database=name)


def use_test_database() -> str:
    settings = Settings()
    owner = _test_url(make_url(os.environ.get("MIGRATION_DATABASE_URL")
                               or settings.migration_database_url))  # fmt: skip
    app = _test_url(make_url(os.environ.get("DATABASE_URL") or settings.database_url))
    owner_url = owner.render_as_string(hide_password=False)
    app_url = app.set(database=owner.database).render_as_string(hide_password=False)
    os.environ["MIGRATION_DATABASE_URL"] = owner_url  # alembic migrates the test database
    os.environ["DATABASE_URL"] = app_url

    admin = create_engine(owner.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        # several pytest processes may run at once: one of them prepares the database at a time
        connection.execute(text("SELECT pg_advisory_lock(hashtext('financial-eye-tests'))"))
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": owner.database}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{owner.database}"'))

        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        command.upgrade(config, "head")
        ensure_app_login(owner_url, app_url)
    admin.dispose()  # closes the connection, which releases the lock
    return app_url
