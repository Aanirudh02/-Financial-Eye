"""Companies and members: who may create companies, manage members, and see which companies."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.models import Company, CompanySettings, User
from app.services.companies import add_member
from app.services.users import create_user
from tests.conftest import new_company

API = "/api/v1"


def signed_in(db: Session, email: str, superuser: bool = False) -> tuple[User, dict]:
    user = create_user(db, email, "password-for-tests", is_superuser=superuser)
    token, _ = create_access_token(user.id)
    return user, {"Authorization": f"Bearer {token}"}


@pytest.fixture
def superuser(db: Session):
    return signed_in(db, "root@example.com", superuser=True)


def test_superuser_creates_a_company_and_becomes_its_admin(client: TestClient, db, superuser):
    user, headers = superuser
    response = client.post(f"{API}/companies", json={"code": " north-1 ", "name": "North"},
                           headers=headers)  # fmt: skip
    assert response.status_code == 201, response.text
    company = response.json()
    assert company["code"] == "NORTH-1" and company["member_count"] == 1
    settings = db.scalar(select(CompanySettings).where(CompanySettings.company_id == company["id"]))
    assert settings.fiscal_year_start_month == 4  # created with defaults

    mine = client.get(f"{API}/me/companies", headers=headers).json()
    assert mine == [{"id": company["id"], "code": "NORTH-1", "name": "North", "role": "admin"}]
    again = client.post(f"{API}/companies", json={"code": "north-1", "name": "Again"},
                        headers=headers)  # fmt: skip
    assert again.status_code == 409


def test_only_superusers_create_or_rename_companies(client: TestClient, db, company: Company):
    user, headers = signed_in(db, "admin@example.com")
    add_member(db, company, user, "admin")
    body = {"code": "X1", "name": "X"}
    assert client.post(f"{API}/companies", json=body, headers=headers).status_code == 403
    rename = client.patch(f"{API}/companies/{company.id}", json={"name": "Y"}, headers=headers)
    assert rename.status_code == 403


def test_inactive_company_is_hidden_from_members(client: TestClient, db, company, superuser,
                                                  headers_for):  # fmt: skip
    _, root = superuser
    analyst = headers_for("analyst")
    assert client.get(f"{API}/parties", headers=analyst).status_code == 200
    off = client.patch(f"{API}/companies/{company.id}", json={"is_active": False}, headers=root)
    assert off.status_code == 200 and off.json()["is_active"] is False
    assert client.get(f"{API}/parties", headers=analyst).status_code == 404
    me = client.get(f"{API}/auth/me", headers={"Authorization": analyst["Authorization"]})
    assert me.json()["companies"] == []


def test_company_admin_manages_members(client: TestClient, db: Session, company: Company):
    admin, headers = signed_in(db, "boss@example.com")
    add_member(db, company, admin, "admin")
    newcomer, _ = signed_in(db, "new@example.com")
    members = f"{API}/companies/{company.id}/members"

    added = client.post(members, json={"email": "NEW@example.com", "role": "viewer"},
                        headers=headers)  # fmt: skip
    assert added.status_code == 201 and added.json()["role"] == "viewer"
    twice = client.post(members, json={"email": "new@example.com", "role": "viewer"},
                        headers=headers)  # fmt: skip
    assert twice.status_code == 409
    unknown = client.post(members, json={"email": "ghost@example.com", "role": "viewer"},
                          headers=headers)  # fmt: skip
    assert unknown.status_code == 422

    promoted = client.patch(f"{members}/{newcomer.id}", json={"role": "analyst"}, headers=headers)
    assert promoted.json()["role"] == "analyst"
    listed = client.get(members, headers=headers).json()
    assert {m["email"]: m["role"] for m in listed} == {
        "boss@example.com": "admin",
        "new@example.com": "analyst",
    }
    assert [c["id"] for c in client.get(f"{API}/companies", headers=headers).json()] == [
        company.id
    ]

    # the last admin can be neither demoted nor removed
    demote = client.patch(f"{members}/{admin.id}", json={"role": "viewer"}, headers=headers)
    assert demote.status_code == 409 and "at least one admin" in demote.text
    assert client.delete(f"{members}/{admin.id}", headers=headers).status_code == 409
    assert client.delete(f"{members}/{newcomer.id}", headers=headers).status_code == 204
    assert client.delete(f"{members}/{newcomer.id}", headers=headers).status_code == 404


def test_members_cannot_manage_companies_they_do_not_admin(client: TestClient, db: Session,
                                                            company: Company):  # fmt: skip
    other = new_company(db, "Other")
    analyst, headers = signed_in(db, "analyst@example.com")
    add_member(db, company, analyst, "analyst")
    for company_id in (company.id, other.id, 999999999):
        members = f"{API}/companies/{company_id}/members"
        assert client.get(members, headers=headers).status_code == 404
        body = {"email": "analyst@example.com", "role": "admin"}
        assert client.post(members, json=body, headers=headers).status_code == 404
    assert client.get(f"{API}/companies", headers=headers).json() == []


def test_a_user_without_companies_sees_none(client: TestClient, db: Session):
    _, headers = signed_in(db, "lonely@example.com")
    assert client.get(f"{API}/me/companies", headers=headers).json() == []
    summary = client.get(f"{API}/dashboard/consolidated/summary", headers=headers).json()
    assert summary["companies"] == [] and summary["total"]["sales_total"] == "0.00"
