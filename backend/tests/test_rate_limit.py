"""Login rate limit: repeated failures are refused without checking the password."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.ratelimit import LoginLimiter, login_limiter
from app.services.users import create_user

URL = "/api/v1/auth/login"
PASSWORD = "correct horse battery"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(login_limiter, "clock", clock)
    return clock


def attempt(client: TestClient, email: str, password: str = "wrong-password"):
    return client.post(URL, json={"email": email, "password": password})


def test_five_failures_lock_the_account_for_the_window(client, db: Session, clock):
    create_user(db, "locked@example.com", PASSWORD)
    for _ in range(5):
        assert attempt(client, "locked@example.com").status_code == 401

    blocked = attempt(client, "locked@example.com", PASSWORD)  # even the right password
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 15 * 60
    assert "Try again" in blocked.json()["detail"]

    clock.now += 15 * 60 - 1  # the first failure is still inside the window
    assert attempt(client, "locked@example.com", PASSWORD).status_code == 429
    clock.now += 2
    assert attempt(client, "locked@example.com", PASSWORD).status_code == 200


def test_the_email_is_compared_without_case_or_spaces(client, db: Session, clock):
    create_user(db, "case@example.com", PASSWORD)
    for email in ("case@example.com", "CASE@example.com", " case@example.com", "Case@Example.com",
                  "case@example.com"):  # fmt: skip
        attempt(client, email)
    assert attempt(client, "CASE@EXAMPLE.COM", PASSWORD).status_code == 429


def test_other_accounts_are_not_affected(client, db: Session, clock):
    create_user(db, "victim@example.com", PASSWORD)
    create_user(db, "bystander@example.com", PASSWORD)
    for _ in range(5):
        attempt(client, "victim@example.com")
    assert attempt(client, "bystander@example.com", PASSWORD).status_code == 200


def test_success_forgets_earlier_failures(client, db: Session, clock):
    create_user(db, "forgetful@example.com", PASSWORD)
    for _ in range(4):
        attempt(client, "forgetful@example.com")
    assert attempt(client, "forgetful@example.com", PASSWORD).status_code == 200
    for _ in range(4):  # a fresh count: still not locked
        assert attempt(client, "forgetful@example.com").status_code == 401
    assert attempt(client, "forgetful@example.com", PASSWORD).status_code == 200


def test_unknown_emails_are_limited_the_same_way(client, clock):
    for _ in range(5):
        assert attempt(client, "nobody@example.com").status_code == 401
    assert attempt(client, "nobody@example.com").status_code == 429


def test_one_client_guessing_many_emails_is_stopped(client, clock):
    for i in range(30):
        assert attempt(client, f"guess{i}@example.com").status_code == 401
    assert attempt(client, "guess-new@example.com").status_code == 429


def test_failures_expire_one_by_one():
    clock = Clock()
    limiter = LoginLimiter(clock=clock, window=100, per_account=3, per_client=99)
    limiter.failed("1.1.1.1", "a@x")
    clock.now += 40
    limiter.failed("1.1.1.1", "a@x")
    limiter.failed("1.1.1.1", "a@x")
    assert limiter.retry_after("1.1.1.1", "a@x") == 60  # when the first failure leaves
    clock.now += 60
    assert limiter.retry_after("1.1.1.1", "a@x") == 0
    assert limiter.retry_after("2.2.2.2", "a@x") == 0  # another client address


def test_memory_stays_bounded(monkeypatch):
    clock = Clock()
    limiter = LoginLimiter(clock=clock, window=10)
    monkeypatch.setattr("app.core.ratelimit._PURGE_ABOVE", 50)
    for i in range(60):
        limiter.failed("1.1.1.1", f"user{i}@x")
    clock.now += 11
    limiter.failed("1.1.1.1", "late@x")  # purges what expired
    assert len(limiter._failures) <= 3
