import pytest
from fastapi.testclient import TestClient

from app.services import audit
from app.services.normalize import normalize_name
from app.services.parties import PartyInUseError, delete_party, get_party
from tests.helpers import make_invoice, make_payment

URL = "/api/v1/parties"


@pytest.fixture
def writer(headers_for) -> dict[str, str]:
    return headers_for("analyst")


def create(client: TestClient, headers: dict[str, str], **fields):
    body = {"party_type": "customer", "code": "C001", "name": "Acme Traders"} | fields
    return client.post(URL, json=body, headers=headers)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  ACME  Traders, Pvt. Ltd. ", "acme traders pvt ltd"),
        ("Müller_GmbH", "müller gmbh"),
        ("राम ट्रेडर्स", "राम ट्रेडर्स"),
        ("Ｆｕｌｌｗｉｄｔｈ", "fullwidth"),
    ],
)
def test_normalize_name(raw: str, expected: str):
    assert normalize_name(raw) == expected


def test_create_cleans_input(client: TestClient, writer):
    response = create(
        client, writer, code=" c-001 ", name="  Acme Traders ", email=" A@Example.COM ", phone=" "
    )
    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "C-001"
    assert body["name"] == "Acme Traders"
    assert body["email"] == "a@example.com"
    assert body["phone"] is None


def test_duplicate_code_is_a_conflict(client: TestClient, writer):
    assert create(client, writer, code="C001").status_code == 201
    response = create(client, writer, code="c001", party_type="supplier")
    assert response.status_code == 409
    assert response.json() == {"detail": "A party with code C001 already exists"}


@pytest.mark.parametrize(
    "fields",
    [
        {"party_type": "employee"},
        {"code": ""},
        {"code": "has space"},
        {"name": "   "},
        {"email": "not-an-email"},
        {"is_admin": True},
    ],
)
def test_invalid_party_is_rejected(client: TestClient, writer, fields: dict):
    assert create(client, writer, **fields).status_code == 422


def test_viewer_can_read_but_not_change(client: TestClient, writer, headers_for):
    party_id = create(client, writer).json()["id"]
    viewer = headers_for("viewer")

    assert client.get(f"{URL}/{party_id}", headers=viewer).status_code == 200
    assert create(client, viewer, code="C002").status_code == 403
    patch = client.patch(f"{URL}/{party_id}", json={"name": "X"}, headers=viewer)
    assert patch.status_code == 403


def test_parties_need_sign_in(client: TestClient):
    assert client.get(URL).status_code == 401


def test_list_filters_searches_and_pages(client: TestClient, writer):
    create(client, writer, code="C001", name="Acme Traders")
    create(client, writer, code="C002", name="Bharat Foods")
    create(client, writer, code="S001", name="ACME Supplies Ltd.", party_type="supplier")
    create(client, writer, code="S002", name="Delta 100% Paper", party_type="supplier")

    def codes(**params) -> list[str]:
        response = client.get(URL, params=params, headers=writer)
        assert response.status_code == 200
        return [item["code"] for item in response.json()["items"]]

    assert codes(type="supplier") == ["S001", "S002"]
    assert codes(q="acme") == ["S001", "C001"]  # by name: "acme supplies" < "acme traders"
    assert codes(q="ACME, supplies") == ["S001"]  # punctuation and case ignored
    assert codes(q="s00") == ["S001", "S002"]  # code match
    assert codes(q="%") == []  # wildcards are literal
    assert codes(sort="-code") == ["S002", "S001", "C002", "C001"]

    page = client.get(URL, params={"page": 2, "page_size": 3}, headers=writer).json()
    assert page["total"] == 4
    assert [item["code"] for item in page["items"]] == ["S002"]


@pytest.mark.parametrize("params", [{"sort": "password"}, {"page_size": 101}, {"page": 0}])
def test_bad_list_parameters_are_rejected(client: TestClient, writer, params: dict):
    assert client.get(URL, params=params, headers=writer).status_code == 422


def test_update_changes_details_and_search_name(client: TestClient, writer):
    party_id = create(client, writer, email="old@example.com").json()["id"]

    response = client.patch(
        f"{URL}/{party_id}", json={"name": "Zenith Exports", "email": None}, headers=writer
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Zenith Exports"
    assert response.json()["email"] is None

    found = client.get(URL, params={"q": "zenith"}, headers=writer).json()["items"]
    assert [item["id"] for item in found] == [party_id]


@pytest.mark.parametrize("body", [{"code": "C999"}, {"party_type": "supplier"}, {"name": None}])
def test_type_code_and_name_cannot_be_removed_or_changed(client: TestClient, writer, body: dict):
    party_id = create(client, writer).json()["id"]
    assert client.patch(f"{URL}/{party_id}", json=body, headers=writer).status_code == 422


def test_missing_party_is_404(client: TestClient, writer):
    assert client.get(f"{URL}/999999999", headers=writer).status_code == 404
    assert client.patch(f"{URL}/999999999", json={}, headers=writer).status_code == 404


def test_delete_a_party_without_records(client: TestClient, db, company, writer, headers_for):
    party_id = create(client, writer).json()["id"]
    assert client.delete(f"{URL}/{party_id}", headers=headers_for("viewer")).status_code == 403

    assert client.delete(f"{URL}/{party_id}", headers=writer).status_code == 204
    assert client.get(f"{URL}/{party_id}", headers=writer).status_code == 404
    assert client.delete(f"{URL}/{party_id}", headers=writer).status_code == 404
    [(event, email)] = audit.events_for(db, company.id, audit.PARTY, party_id)
    assert event.action == "party.deleted"
    assert event.details == {"code": "C001", "name": "Acme Traders", "party_type": "customer"}
    assert email is not None
    assert create(client, writer).status_code == 201  # the code is free again


def test_a_party_with_records_is_kept(client: TestClient, writer):
    invoiced = create(client, writer, code="C001").json()["id"]
    paid = create(client, writer, code="C002").json()["id"]
    invoice = make_invoice(client, writer, invoiced)
    make_payment(client, writer, paid, "100.00")
    # a cancelled invoice stays on record, so its party does too
    assert client.post(f"/api/v1/invoices/{invoice['id']}/cancel", headers=writer).is_success

    for party_id in (invoiced, paid):
        response = client.delete(f"{URL}/{party_id}", headers=writer)
        assert response.status_code == 409
        assert "has invoices or payments" in response.json()["detail"]
        assert client.get(f"{URL}/{party_id}", headers=writer).status_code == 200


def test_a_record_added_meanwhile_keeps_the_party(client, db, company, writer, monkeypatch):
    """The check passes, then the foreign key refuses: the answer is the same clear error."""
    party_id = create(client, writer).json()["id"]
    make_invoice(client, writer, party_id)
    party = get_party(db, company.id, party_id)
    monkeypatch.setattr(db, "scalar", lambda *args, **kwargs: None)
    with pytest.raises(PartyInUseError):
        delete_party(db, party)
