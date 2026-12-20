import os

# Before any app import: settings are read once and cached.
os.environ["JWT_SECRET"] = "test-secret-not-used-anywhere-else-0123456789"
# tests never call a real AI model, even when .env holds a key (environment variables win)
os.environ["LLM_API_KEY"] = ""

from tests.database_setup import use_test_database  # noqa: E402

use_test_database()

from collections.abc import Callable, Iterator  # noqa: E402
from uuid import uuid4  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.ai.service import ai_limiter  # noqa: E402
from app.core.ratelimit import login_limiter, reset_throttles  # noqa: E402
from app.core.security import create_access_token  # noqa: E402
from app.db.session import engine, get_db, scope_session  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Company  # noqa: E402
from app.services.companies import add_member, create_company  # noqa: E402
from app.services.users import create_user  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_login_limiter() -> None:
    """Failed sign-ins are counted in memory; one test's failures must not lock out another."""
    login_limiter.reset()
    ai_limiter.reset()
    reset_throttles()


@pytest.fixture
def db() -> Iterator[Session]:
    """A session whose work is rolled back after the test, even if the test commits.

    It connects as the app role, so row-level security applies, as it does for the API.
    Needs PostgreSQL; the test database is created and migrated by tests/database_setup.py.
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


def new_company(db: Session, name: str = "Test Company") -> Company:
    return create_company(db, f"T{uuid4().hex[:8]}", name)


@pytest.fixture
def company(db: Session) -> Company:
    """The company existing tests work in. The test's own session is scoped to it."""
    created = new_company(db)
    scope_session(db, [created.id])
    return created


@pytest.fixture
def headers_for(db: Session, company: Company) -> Callable[..., dict[str, str]]:
    """Authorization and company headers for a new user with the given role in a company
    (the `company` fixture unless another is given)."""

    def make(role: str = "analyst", in_company: Company | None = None) -> dict[str, str]:
        target = in_company or company
        user = create_user(db, f"{role}-{uuid4().hex[:8]}@example.com", "password-for-tests")
        add_member(db, target, user, role)
        token, _ = create_access_token(user.id)
        return {"Authorization": f"Bearer {token}", "X-Company-Id": str(target.id)}

    return make
