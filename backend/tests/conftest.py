from collections.abc import Iterator

import pytest
from sqlalchemy.orm import Session

from app.db.session import engine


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
