import os

# Before any app import: settings are read once and cached.
os.environ["JWT_SECRET"] = "test-secret-not-used-anywhere-else-0123456789"

from tests.database_setup import use_test_database  # noqa: E402

use_test_database()

from collections.abc import Callable, Iterator  # noqa: E402
from uuid import uuid4  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.security import create_access_token  # noqa: E402
from app.db.session import engine, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.services.users import create_user  # noqa: E402


@pytest.fixture
def db() -> Iterator[Session]:
    """A session whose work is rolled back after the test, even if the test commits.

    Needs PostgreSQL with the migrations applied (`alembic upgrade head`).
    """
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    """An API client that uses the test's rolled-back session."""
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def headers_for(db: Session) -> Callable[[str], dict[str, str]]:
    """Authorization headers for a new user with the given role."""

    def make(role: str = "analyst") -> dict[str, str]:
        user = create_user(db, f"{role}-{uuid4().hex[:8]}@example.com", "password-for-tests", role)
        token, _ = create_access_token(user.id)
        return {"Authorization": f"Bearer {token}"}

    return make
