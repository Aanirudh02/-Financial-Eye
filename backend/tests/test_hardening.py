"""What the API says and logs when things go wrong, and the settings that make it safe to run
as production."""

import logging
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import _check_production_settings, app
from app.services import reports as report_service
from tests.test_isolation import API

SECRET_WORD = "hunter2-very-secret"


# ---------- errors ----------


def test_a_validation_error_names_the_field_but_never_echoes_the_input(client: TestClient):
    response = client.post(
        f"{API}/auth/login", json={"email": ["a@example.com"], "password": SECRET_WORD}
    )
    assert response.status_code == 422
    assert SECRET_WORD not in response.text
    problem = response.json()["detail"][0]
    assert set(problem) == {"type", "loc", "msg"}
    assert problem["loc"] == ["body", "email"]


def test_a_value_the_database_cannot_hold_is_the_clients_error(client: TestClient, headers_for):
    headers = headers_for("analyst")
    response = client.get(f"{API}/invoices", headers=headers, params={"party_id": 2**70})
    assert response.status_code == 422
    assert "out of range" in response.json()["detail"]
    assert "bigint" not in response.text and "SELECT" not in response.text


def test_an_unexpected_error_hides_its_details_and_gives_a_request_id(
    client: TestClient, headers_for, monkeypatch, caplog
):
    def explode(*_args, **_kwargs):
        raise RuntimeError("password=hunter2 SELECT * FROM users")

    monkeypatch.setattr(report_service, "build", explode)
    headers = headers_for("analyst")
    quiet = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level(logging.ERROR, logger="app.errors"):
        response = quiet.get(f"{API}/reports/sales", headers=headers)
    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "Something went wrong on the server"
    assert body["request_id"] == response.headers["x-request-id"]
    assert "hunter2" not in response.text and "SELECT" not in response.text
    assert "Traceback" not in response.text
    # the server's own log has the full story, with the same id
    assert any(
        "hunter2" in (record.exc_text or "") or record.exc_info for record in caplog.records
    )
    assert any(body["request_id"] in record.getMessage() for record in caplog.records)


def test_not_found_and_wrong_method_are_plain(client: TestClient):
    assert client.get(f"{API}/nothing-here").status_code == 404
    assert client.delete(f"{API}/health").status_code == 405


# ---------- headers ----------


def test_every_answer_carries_the_security_headers(client: TestClient, headers_for):
    headers = headers_for("viewer")
    for response in (
        client.get(f"{API}/health"),
        client.get(f"{API}/auth/me"),  # 401
        client.get(f"{API}/nothing-here"),  # 404
        client.get(f"{API}/parties", headers=headers),
        client.post(f"{API}/parties", headers=headers, json={}),  # 403
    ):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["cache-control"] == "no-store"
        assert "default-src 'none'" in response.headers["content-security-policy"]
        assert len(response.headers["x-request-id"]) == 12
        assert "strict-transport-security" not in response.headers  # off unless HTTPS is set up


def test_request_ids_differ(client: TestClient):
    ids = {client.get(f"{API}/health").headers["x-request-id"] for _ in range(5)}
    assert len(ids) == 5


def test_a_downloads_own_headers_are_kept(client: TestClient, headers_for):
    headers = headers_for("analyst")
    response = client.get(f"{API}/reports/sales/export", headers=headers)
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("attachment;")


def test_hsts_is_sent_only_when_switched_on():
    from app.core.middleware import HardeningMiddleware

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    sent = []

    async def collect(message):
        sent.append(message)

    import asyncio

    scope = {"type": "http", "method": "GET", "path": "/x", "headers": []}

    async def call(hsts: bool):
        sent.clear()
        await HardeningMiddleware(inner, hsts=hsts)(scope.copy(), None, collect)
        return dict(sent[0]["headers"])

    assert b"strict-transport-security" not in asyncio.run(call(False))
    assert b"strict-transport-security" in asyncio.run(call(True))


# ---------- the access log ----------


def test_the_access_log_has_who_what_and_how_long_but_no_query_or_token(
    client: TestClient, headers_for, caplog
):
    headers = headers_for("analyst")
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get(f"{API}/parties", headers=headers, params={"q": "secretsearchterm"})
        client.post(
            f"{API}/auth/login", json={"email": "nobody@example.com", "password": SECRET_WORD}
        )
    lines = [record.getMessage() for record in caplog.records if record.name == "app.access"]
    parties = next(line for line in lines if "/api/v1/parties" in line)
    assert parties.startswith("GET /api/v1/parties 200 ") and "user=" in parties
    assert "user=-" not in parties
    login = next(line for line in lines if "/auth/login" in line)
    assert " 401 " in login and "user=-" in login
    everything = "\n".join(lines)
    for private in ("secretsearchterm", SECRET_WORD, headers["Authorization"].split()[1]):
        assert private not in everything


def test_health_checks_are_not_logged_at_info(client: TestClient, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        client.get(f"{API}/health")
    assert not [r for r in caplog.records if r.name == "app.access"]


# ---------- production ----------

GOOD = {
    "database_url": "postgresql+psycopg://app:S0me-long-secret@db.example.com/fe",
    "migration_database_url": "postgresql+psycopg://owner:An0ther-long-secret@db.example.com/fe",
    "cors_origins": "https://app.example.com",
    "app_env": "production",
}


def settings(**overrides) -> Settings:
    return Settings(_env_file=None, **{**GOOD, **overrides})


def test_a_proper_production_configuration_has_no_problems():
    assert settings().is_production
    assert settings().production_problems() == []


@pytest.mark.parametrize(
    ("overrides", "word"),
    [
        ({"database_url": "postgresql+psycopg://financial_eye_app:financial_eye_app_local@h/d"},
         "DATABASE_URL"),
        ({"migration_database_url": "postgresql+psycopg://financial_eye:financial_eye_local@h/d"},
         "MIGRATION_DATABASE_URL"),
        ({"cors_origins": "http://app.example.com"}, "https://"),
        ({"cors_origins": ""}, "empty"),
    ],
)  # fmt: skip
def test_development_defaults_are_refused_in_production(overrides, word):
    problems = settings(**overrides).production_problems()
    assert any(word in problem for problem in problems), problems


def test_the_app_will_not_start_as_production_with_development_defaults(monkeypatch):
    from app import main

    bad = settings(database_url="postgresql+psycopg://a:financial_eye_app_local@h/d")
    monkeypatch.setattr(main, "get_settings", lambda: bad)
    with pytest.raises(RuntimeError, match="Not safe to run as production"):
        _check_production_settings()
    monkeypatch.setattr(main, "get_settings", lambda: settings())
    _check_production_settings()  # a good configuration starts
    monkeypatch.setattr(main, "get_settings", lambda: settings(app_env="development",
                        database_url=bad.database_url))  # fmt: skip
    _check_production_settings()  # development keeps its defaults


def test_production_does_not_publish_the_documentation():
    code = (
        "from app.main import app; "
        "print(app.docs_url, app.redoc_url, app.openapi_url)"
    )
    env = {**os.environ, "APP_ENV": "production"}
    result = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    assert result.stdout.split() == ["None", "None", "None"]


def test_development_publishes_the_documentation(client: TestClient):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
    assert "content-security-policy" not in client.get("/docs").headers  # the page needs scripts
