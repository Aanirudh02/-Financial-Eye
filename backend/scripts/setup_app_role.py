"""Create or update the database login the API uses, from DATABASE_URL, as the table owner.

Run from backend/ after `alembic upgrade head` (and again after changing the password):
    .venv\\Scripts\\python -m scripts.setup_app_role

MIGRATION_DATABASE_URL must be the owner. The login gets the table rights of the role
financial_eye_app, and row-level security limits it to the companies of each request.
"""

from app.core.config import get_settings
from app.db.roles import ensure_app_login


def main() -> None:
    settings = get_settings()
    name = ensure_app_login(settings.migration_database_url, settings.database_url)
    print(f"Login {name} is ready. The API connects with DATABASE_URL.")


if __name__ == "__main__":
    main()
