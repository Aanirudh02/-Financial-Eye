"""The database role the API connects as.

Migration 0003 creates the role `financial_eye_app` (no login) and grants it the tables. The login
named in DATABASE_URL must not own the tables, be a superuser or bypass row-level security;
otherwise the database would not enforce company isolation.
"""

from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

APP_ROLE = "financial_eye_app"


def ensure_app_login(owner_url: str, app_url: str) -> str:
    """Create or update the login from `app_url` (user and password) as the owner.

    Returns the login's name. The role is shared by every database on the server.
    """
    owner, app = make_url(owner_url), make_url(app_url)
    if not app.username or not app.password:
        raise RuntimeError("DATABASE_URL must name a user and a password")
    if app.username == owner.username:
        raise RuntimeError(
            "DATABASE_URL and MIGRATION_DATABASE_URL use the same role; the API must connect "
            f"as a separate role (for example {APP_ROLE}) so row-level security applies"
        )
    engine = create_engine(owner, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with engine.connect() as connection:
            raw = connection.connection.driver_connection
            name = sql.Identifier(app.username)
            password = sql.Literal(app.password)
            found = connection.execute(
                text("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = :n"),
                {"n": app.username},
            ).first()
            if found is None:
                statement = sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(name, password)
            elif found[0]:
                raise RuntimeError(
                    f"{app.username} is a superuser or bypasses row-level security; "
                    "use another role for DATABASE_URL"
                )
            else:
                statement = sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(name, password)
            connection.exec_driver_sql(statement.as_string(raw))
            if app.username != APP_ROLE:
                has_group = connection.scalar(
                    text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": APP_ROLE}
                )
                if has_group:
                    grant = sql.SQL("GRANT {} TO {}").format(sql.Identifier(APP_ROLE), name)
                    connection.exec_driver_sql(grant.as_string(raw))
    finally:
        engine.dispose()
    return app.username


def bypasses_isolation(connection) -> bool:
    """True when the current role is not subject to row-level security."""
    return bool(
        connection.scalar(
            text(
                "SELECT rolsuper OR rolbypassrls "
                "OR EXISTS (SELECT 1 FROM pg_tables WHERE tablename = 'invoices' "
                "           AND tableowner = current_user) "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    )
