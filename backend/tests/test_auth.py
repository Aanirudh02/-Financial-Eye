from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import CompanyScope, CompanyWriter
from app.core.security import ALGORITHM, signing_key
from app.db.session import get_db
from app.models import Company, User
from app.services.companies import add_member
from app.services.users import create_user

PASSWORD = "correct horse battery"


def add_user(db: Session, email: str = "Analyst@Example.com") -> User:
    return create_user(db, email, PASSWORD)


def login(client: TestClient, email: str, password: str = PASSWORD):
    return client.post("/api/v1/auth/login", json={"email": email, "password": password})


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_a_token_that_identifies_the_user(
    client: TestClient, db: Session, company: Company
):
    user = add_user(db)
    add_member(db, company, user, "analyst")

    response = login(client, "  analyst@EXAMPLE.com ")
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 8 * 3600

    me = client.get("/api/v1/auth/me", headers=bearer(body["access_token"]))
    assert me.status_code == 200
    assert me.json() == {
        "id": user.id,
        "email": "analyst@example.com",
        "is_superuser": False,
        "companies": [
            {"id": company.id, "code": company.code, "name": company.name, "role": "analyst"}
        ],
    }


def test_password_is_stored_hashed(db: Session):
    user = add_user(db)
    assert PASSWORD not in user.password_hash
    assert user.password_hash.startswith("$argon2id$")


@pytest.mark.parametrize(
    ("email", "password"),
    [("analyst@example.com", "wrong password!"), ("nobody@example.com", PASSWORD)],
)
def test_failed_login_does_not_say_which_part_was_wrong(
    client: TestClient, db: Session, email: str, password: str
):
    add_user(db)
    response = login(client, email, password)
    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}


def test_inactive_user_cannot_log_in_or_use_an_old_token(client: TestClient, db: Session):
    user = add_user(db)
    token = login(client, user.email).json()["access_token"]
    user.is_active = False
    db.flush()

    assert login(client, user.email).status_code == 401
    assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer not-a-token"},
        {"Authorization": "Basic YWJjOmRlZg=="},
    ],
)
def test_me_needs_a_valid_token(client: TestClient, headers: dict[str, str]):
    response = client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def forged_token(user_id: int, secret: str, expires_in: timedelta) -> str:
    claims = {"sub": str(user_id), "exp": datetime.now(UTC) + expires_in}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def test_expired_or_wrongly_signed_tokens_are_rejected(client: TestClient, db: Session):
    user = add_user(db)
    expired = forged_token(user.id, signing_key(), timedelta(seconds=-1))
    wrong_key = forged_token(user.id, "x" * 48, timedelta(hours=1))

    for token in (expired, wrong_key):
        assert client.get("/api/v1/auth/me", headers=bearer(token)).status_code == 401


def test_unsigned_token_is_rejected(client: TestClient, db: Session):
    user = add_user(db)
    unsigned = jwt.encode(
        {"sub": str(user.id), "exp": datetime.now(UTC) + timedelta(hours=1)}, None, "none"
    )
    assert client.get("/api/v1/auth/me", headers=bearer(unsigned)).status_code == 401


@pytest.fixture
def writer_client(db: Session) -> TestClient:
    """A small app with one read route and one write route, to test the role guards."""
    router = APIRouter()

    @router.get("/read")
    def read(ctx: CompanyScope) -> dict[str, str]:
        return {"role": ctx.role}

    @router.post("/write")
    def write(ctx: CompanyWriter) -> dict[str, str]:
        return {"role": ctx.role}

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_db] = lambda: db
    return TestClient(test_app)


@pytest.mark.parametrize(
    ("role", "write_status"), [("admin", 200), ("analyst", 200), ("viewer", 403)]
)
def test_viewers_can_read_but_not_write(
    client: TestClient,
    writer_client: TestClient,
    db: Session,
    company: Company,
    role: str,
    write_status: int,
):
    user = add_user(db, f"{role}@example.com")
    add_member(db, company, user, role)
    headers = bearer(login(client, user.email).json()["access_token"])
    headers["X-Company-Id"] = str(company.id)

    assert writer_client.get("/read", headers=headers).status_code == 200
    assert writer_client.post("/write", headers=headers).status_code == write_status


def test_create_user_rejects_a_weak_password(db: Session):
    with pytest.raises(ValueError):
        create_user(db, "new@example.com", "short")


def test_membership_rejects_an_unknown_role(db: Session, company: Company):
    with pytest.raises(ValueError):
        add_member(db, company, add_user(db), "superuser")


def test_short_or_missing_secret_stops_the_app(monkeypatch: pytest.MonkeyPatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "jwt_secret", "too-short")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        signing_key()
