"""Point the app at a separate test database, created and migrated before any test runs.

Imported by conftest.py before any app module, because settings and the engine are created
once at import. Tests never touch the development database.
"""

import os
from pathlib import Path

from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from alembic import command
from app.core.config import Settings

BACKEND = Path(__file__).resolve().parents[1]


def use_test_database() -> str:
    base = make_url(os.environ.get("DATABASE_URL") or Settings().database_url)
    name = base.database if base.database.endswith("_test") else f"{base.database}_test"
    url = base.set(database=name).render_as_string(hide_password=False)
    os.environ["DATABASE_URL"] = url
    os.environ.pop("MIGRATION_DATABASE_URL", None)  # alembic must migrate the test database

    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        exists = connection.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}
        )
        if not exists:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")
    return url
