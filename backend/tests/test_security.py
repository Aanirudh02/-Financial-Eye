"""The security review as tests, so it keeps being true.

Routes are listed from the app itself, so a new route that forgets sign-in, a company or a role
makes a test here fail. Tables and privileges are read from the database catalogue, so a new
table without row-level security does too.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import (
    get_all_companies,
    get_company,
    require_company_admin,
    require_company_writer,
    require_superuser,
)
from app.core.security import create_access_token
from app.main import app
from app.services.users import create_user
from tests.test_isolation import (
    API,
    NOT_COMPANY_SCOPED,
    _depends_on,
    api_routes,
    fill,
)

PUBLIC = {("GET", "/health"), ("GET", "/health/db"), ("POST", "/auth/login")}
# company routes that change something but may be used by a viewer, and why
MEMBER_MAY_POST = {
    ("POST", "/alerts/{alert_id}/explain"): "AI texts change nothing in the books",
    ("POST", "/alerts/{alert_id}/report"): "AI texts change nothing in the books",
    ("POST", "/assistant/ask"): "a question changes nothing",
}


def routes():
    return sorted(api_routes(), key=lambda item: (item[1], item[0]))


# ---------- sign-in ----------


def test_every_route_but_the_public_ones_needs_a_sign_in(client: TestClient):
    checked = 0
    for method, path, _route in routes():
        if (method, path) in PUBLIC:
            continue
        response = client.request(method, API + fill(path, 1))
        assert response.status_code == 401, (method, path, response.status_code)
        assert response.headers["www-authenticate"] == "Bearer"
        checked += 1
    assert checked > 50


@pytest.mark.parametrize(
    "header",
    ["Bearer", "Bearer ", "Bearer abc", "Bearer a.b.c", "Basic dXNlcjpwdw==", "token", ""],
)
def test_a_bad_authorization_header_is_refused(client: TestClient, header: str):
    assert client.get(f"{API}/auth/me", headers={"Authorization": header}).status_code == 401


def test_public_routes_are_exactly_these(client: TestClient):
    """Anything reachable without a token must be named here."""
    open_routes = set()
    for method, path, route in routes():
        scoped = _depends_on(route, get_company) or _depends_on(route, get_all_companies)
        if not scoped and (method, path) not in NOT_COMPANY_SCOPED:
            open_routes.add((method, path))
    assert open_routes == set()
    public = {key for key in NOT_COMPANY_SCOPED if NOT_COMPANY_SCOPED[key] == "public"}
    assert public == PUBLIC


def test_a_token_for_a_deleted_or_disabled_user_stops_working(client: TestClient, db: Session):
    user = create_user(db, "gone@example.com", "password-for-tests")
    token, _ = create_access_token(user.id)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 200
    user.is_active = False
    db.flush()
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401
    nobody, _ = create_access_token(2**40)
    stranger = {"Authorization": f"Bearer {nobody}"}
    assert client.get(f"{API}/auth/me", headers=stranger).status_code == 401


# ---------- company and role ----------


def test_every_company_route_needs_a_company(client: TestClient, headers_for):
    bare = {"Authorization": headers_for("admin")["Authorization"]}
    for method, path, route in routes():
        if _depends_on(route, get_company):
            response = client.request(method, API + fill(path, 1), headers=bare)
            assert response.status_code == 400, (method, path, response.status_code)


def test_every_changing_route_has_a_role(client: TestClient):
    """A new POST, PUT, PATCH or DELETE must choose writer, admin or superuser (or be listed)."""
    unguarded = []
    for method, path, route in routes():
        if method in ("GET", "HEAD", "OPTIONS") or (method, path) in PUBLIC:
            continue
        guarded = any(
            _depends_on(route, rule)
            for rule in (require_company_writer, require_company_admin, require_superuser)
        )
        if not guarded and (method, path) not in MEMBER_MAY_POST:
            unguarded.append((method, path, NOT_COMPANY_SCOPED.get((method, path))))
    # company management is guarded inside the handler (404 for anyone who may not manage it)
    unguarded = [item for item in unguarded if item[0:2] not in COMPANY_MANAGEMENT]
    assert unguarded == [], unguarded


COMPANY_MANAGEMENT = {
    ("POST", "/companies/{company_id}/members"),
    ("PATCH", "/companies/{company_id}/members/{user_id}"),
    ("DELETE", "/companies/{company_id}/members/{user_id}"),
    ("PATCH", "/companies/{company_id}"),
}


def test_viewers_cannot_change_anything_and_analysts_cannot_change_settings(
    client: TestClient, headers_for
):
    viewer, analyst = headers_for("viewer"), headers_for("analyst")
    writers = admins = 0
    for method, path, route in routes():
        url = API + fill(path, 1)
        if _depends_on(route, require_company_admin):
            admins += 1
            response = client.request(method, url, headers=analyst)
            assert response.status_code == 403, ("analyst", method, path, response.status_code)
        if _depends_on(route, require_company_writer) or _depends_on(route, require_company_admin):
            writers += 1
            response = client.request(method, url, headers=viewer)
            assert response.status_code == 403, ("viewer", method, path, response.status_code)
    assert writers > 15 and admins > 3  # a floor, so the loop cannot silently find nothing


def test_a_plain_user_cannot_manage_companies(client: TestClient, db: Session, headers_for):
    plain = headers_for("admin")  # an admin of their own company, not a superuser
    other = {"Authorization": plain["Authorization"]}
    new = client.post(f"{API}/companies", headers=other, json={"code": "X1", "name": "X"})
    assert new.status_code == 403
    for method, path, route in routes():
        if not _depends_on(route, require_superuser):
            continue
        response = client.request(method, API + fill(path, 10**9), headers=other)
        assert response.status_code == 403, (method, path, response.status_code)
    bodies = {
        "POST": {"email": "a@example.com", "role": "viewer"},
        "PATCH": {"role": "viewer"},
    }
    for method, path in (
        ("GET", "/companies/{company_id}/members"),
        ("POST", "/companies/{company_id}/members"),
        ("PATCH", "/companies/{company_id}/members/{user_id}"),
        ("DELETE", "/companies/{company_id}/members/{user_id}"),
    ):
        response = client.request(
            method, API + fill(path, 10**9), headers=other, json=bodies.get(method)
        )
        assert response.status_code == 404, (method, path, response.status_code)


# ---------- odd input never causes a server error ----------


HUGE = 2**70


def test_ids_outside_the_database_range_never_cause_a_server_error(
    client: TestClient, db: Session, headers_for
):
    admin = headers_for("admin")
    db.commit()  # keep the user; a refused statement below only rolls back to here
    for method, path, _route in routes():
        if (method, path) in PUBLIC or method in ("HEAD", "OPTIONS"):
            continue
        response = client.request(method, API + fill(path, HUGE), headers=admin)
        assert response.status_code < 500, (method, path, response.status_code, response.text)
        db.rollback()
    for header in ("abc", "-1", "0", str(HUGE), "1; DROP TABLE users", " 1 "):
        response = client.get(f"{API}/parties", headers={**admin, "X-Company-Id": header})
        assert response.status_code in (400, 404, 422), (header, response.status_code)
        db.rollback()


def test_query_values_outside_the_database_range_never_cause_a_server_error(
    client: TestClient, db: Session, headers_for
):
    admin = headers_for("admin")
    db.commit()
    cases = [
        ("invoices", {"party_id": HUGE}),
        ("payments", {"party_id": HUGE}),
        ("alerts", {"party_id": HUGE, "assignee": str(HUGE)}),
        ("reports/sales", {"party_id": HUGE}),
        ("reports/suspicious", {"party_id": HUGE}),
        ("parties", {"page": HUGE}),
        ("invoices", {"page": HUGE, "page_size": 100}),
    ]
    for path, params in cases:
        response = client.get(f"{API}/{path}", headers=admin, params=params)
        assert response.status_code < 500, (path, params, response.status_code, response.text)
        db.rollback()


@pytest.mark.parametrize("probe", ["' OR 1=1 --", "%", "_", "\\", "\x00", "a" * 5000, "\u202e"])
def test_search_text_is_data_never_a_pattern_or_sql(
    client: TestClient, db: Session, headers_for, probe: str
):
    analyst = headers_for("analyst")
    party = client.post(
        f"{API}/parties",
        headers=analyst,
        json={"party_type": "customer", "code": "C1", "name": "Plain Ltd"},
    ).json()
    db.commit()
    for path in ("parties", "invoices", "payments", "alerts", "bank-transactions"):
        response = client.get(f"{API}/{path}", headers=analyst, params={"q": probe})
        db.rollback()
        assert response.status_code in (200, 422), (path, probe, response.status_code)
        if response.status_code == 200 and probe in ("%", "_", "' OR 1=1 --", "\\"):
            items = response.json()["items"]
            assert [i["id"] for i in items] == [], (path, probe)  # not a wildcard
    assert party["id"]


def test_a_body_cannot_choose_the_company_or_other_protected_fields(
    client: TestClient, db: Session, headers_for
):
    """Request models refuse fields they do not define, so nothing like `company_id`, `id`
    or `created_at` can be slipped in."""
    from tests.conftest import new_company

    mine, other = headers_for("analyst"), new_company(db, "Not mine")
    base = {"party_type": "customer", "code": "C9", "name": "Mine"}
    for extra in ({"company_id": other.id}, {"id": 1}, {"created_at": "2001-01-01T00:00:00Z"}):
        refused = client.post(f"{API}/parties", headers=mine, json=base | extra)
        assert refused.status_code == 422, extra
        assert "extra_forbidden" in refused.text
    created = client.post(f"{API}/parties", headers=mine, json=base)
    assert created.status_code == 201, created.text
    url = f"{API}/parties/{created.json()['id']}"
    for field in ({"party_type": "supplier"}, {"code": "ZZ"}, {"company_id": other.id}):
        assert client.patch(url, headers=mine, json=field).status_code == 422, field
    body = client.patch(url, headers=mine, json={"name": "Renamed"}).json()
    assert body["party_type"] == "customer" and body["code"] == "C9" and body["name"] == "Renamed"


def test_every_request_model_refuses_unknown_fields():
    """The rule above, for all of them: a new request model must forbid extra fields."""
    schemas = app.openapi()["components"]["schemas"]
    sent = set()
    for item in app.openapi()["paths"].values():
        for operation in item.values():
            body = operation.get("requestBody", {}).get("content", {}).get("application/json")
            if body and "$ref" in body["schema"]:
                sent.add(body["schema"]["$ref"].rsplit("/", 1)[1])
    assert len(sent) > 10
    loose = [
        name for name in sorted(sent) if schemas[name].get("additionalProperties") is not False
    ]
    assert loose == [], f"request models that accept unknown fields: {loose}"


# ---------- cross-origin ----------


def test_only_the_configured_origin_may_call_the_api_from_a_browser(client: TestClient):
    allowed = client.options(
        f"{API}/parties",
        headers={
            "Origin": "http://localhost:5180",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,x-company-id",
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5180"
    assert "x-company-id" in allowed.headers["access-control-allow-headers"].lower()
    assert "access-control-allow-credentials" not in allowed.headers  # tokens are not cookies
    for origin in ("https://evil.example", "http://localhost:5181", "null"):
        denied = client.options(
            f"{API}/parties",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert "access-control-allow-origin" not in denied.headers, origin
    plain = client.get(f"{API}/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in plain.headers


# ---------- the database: row-level security and privileges ----------

# tables that are not owned by one company, and why
NOT_PER_COMPANY = {
    "users": "people belong to companies through company_members",
    "companies": "the company list itself; membership is checked by the application",
    "alembic_version": "migration bookkeeping",
}
# company tables that row-level security cannot cover yet, and why (accepted risk, see
# docs/PHASE_11_BACKLOG.md): who belongs to which company is read BEFORE a company is chosen
NOT_FORCED = {
    "company_members": "read while finding the user's companies, before a scope can be set",
}
APPEND_ONLY = ("audit_events", "ai_outputs", "forecast_runs", "forecast_points")

TABLES = text(
    """
    SELECT c.relname AS name, c.relrowsecurity AS rls, c.relforcerowsecurity AS forced,
           EXISTS (SELECT 1 FROM information_schema.columns k
                   WHERE k.table_schema = 'public' AND k.table_name = c.relname
                     AND k.column_name = 'company_id') AS has_company
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p')
    ORDER BY c.relname
    """
)


def test_every_company_table_has_forced_row_level_security(db: Session):
    tables = db.execute(TABLES).all()
    assert len(tables) > 20
    missing, unexplained = [], []
    for name, rls, forced, has_company in tables:
        if has_company and not (rls and forced) and name not in NOT_FORCED:
            missing.append(name)
        if not has_company and name not in NOT_PER_COMPANY:
            unexplained.append(name)
    assert missing == [], f"company tables without forced row-level security: {missing}"
    assert unexplained == [], f"tables with no company_id and no reason listed: {unexplained}"


def test_every_policy_is_tied_to_the_requests_companies(db: Session):
    policies = db.execute(
        text("SELECT tablename, policyname, cmd, qual, with_check FROM pg_policies "
             "WHERE schemaname = 'public'")  # fmt: skip
    ).all()
    per_table: dict[str, list] = {}
    for table, name, cmd, qual, check in policies:
        per_table.setdefault(table, []).append((name, cmd, qual, check))
        for expression in (qual, check):
            if expression:
                assert "app_company_ids()" in expression and "company_id" in expression, (
                    table, name, expression,
                )  # fmt: skip
    source = db.scalar(text("SELECT prosrc FROM pg_proc WHERE proname = 'app_company_ids'"))
    assert "app.company_ids" in source  # the policies read the setting made per request
    company_tables = [
        name for name, _r, _f, has in db.execute(TABLES).all() if has and name not in NOT_FORCED
    ]
    for table in company_tables:
        found = per_table.get(table, [])
        assert found, f"{table} has row-level security on but no policy for reading"
        commands = {cmd for _name, cmd, _q, _c in found}
        assert commands & {"SELECT", "ALL"}, table
        if table in APPEND_ONLY:
            assert commands <= {"SELECT", "INSERT"}, (table, commands)


def test_the_api_login_has_only_the_rights_it_needs(db: Session):
    row = db.execute(
        text(
            "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication "
            "FROM pg_roles WHERE rolname = current_user"
        )
    ).one()
    assert not any(row), row
    assert not db.scalar(text("SELECT has_schema_privilege(current_user, 'public', 'CREATE')"))
    assert not db.scalar(
        text("SELECT has_database_privilege(current_user, current_database(), 'CREATE')")
    )
    names = [name for name, *_ in db.execute(TABLES).all()]
    for table in names:
        for right in ("TRUNCATE", "TRIGGER", "REFERENCES"):
            granted = db.scalar(
                text("SELECT has_table_privilege(current_user, :t, :r)"), {"t": table, "r": right}
            )
            assert not granted, f"the API login may {right} {table}"  # TRUNCATE skips security
    for table in APPEND_ONLY:
        for right in ("UPDATE", "DELETE"):
            granted = db.scalar(
                text("SELECT has_table_privilege(current_user, :t, :r)"), {"t": table, "r": right}
            )
            assert not granted, f"{table} is append-only but the API login may {right} it"
    assert not db.scalar(
        text("SELECT has_table_privilege(current_user, 'alembic_version', 'UPDATE')")
    )


def test_stored_passwords_and_secrets_are_not_readable_through_the_api(
    client: TestClient, headers_for
):
    admin = headers_for("admin")
    me = client.get(f"{API}/auth/me", headers=admin).json()
    assert set(me) == {"id", "email", "is_superuser", "companies"}
    members = client.get(f"{API}/companies/{admin['X-Company-Id']}/members", headers=admin)
    assert members.status_code == 200
    for member in members.json():
        assert set(member) == {"user_id", "email", "role", "created_at"}
    assert "password" not in str(app.openapi()["components"]["schemas"].get("UserOut", {}))
