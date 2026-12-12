from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health():
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_database_health():
    """Needs PostgreSQL: `docker compose up -d` locally, a service container in CI."""
    response = client.get("/api/v1/health/db")
    assert response.status_code == 200


def test_cors_allows_only_listed_origins():
    allowed = client.get("/api/v1/health", headers={"Origin": "http://localhost:5180"})
    other = client.get("/api/v1/health", headers={"Origin": "http://example.com"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5180"
    assert "access-control-allow-origin" not in other.headers


def test_browser_may_send_the_company_header(client):
    """The frontend runs on another origin; without this the browser blocks every request."""
    response = client.options(
        "/api/v1/invoices",
        headers={
            "Origin": "http://localhost:5180",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-company-id",
        },
    )
    assert response.status_code == 200
    assert "x-company-id" in response.headers["access-control-allow-headers"].lower()
