"""Company isolation through the API: a member of company A never sees or changes company B.

The route lists below are checked against the app's real routes, so adding a router without an
isolation check here makes `test_every_route_is_covered` fail.
"""

import re
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_all_companies, get_company, session_factory
from app.core.security import create_access_token
from app.db.session import scope_session
from app.main import app
from app.models import Alert, BankTransaction, Company, DetectionRun, MlModel
from app.services.companies import add_member
from app.services.users import create_user
from tests.conftest import new_company
from tests.helpers import invoice_body, make_invoice, make_party, make_payment

API = "/api/v1"

# routes that are not about one company's records, and why
NOT_COMPANY_SCOPED = {
    ("GET", "/health"): "public",
    ("GET", "/health/db"): "public",
    ("POST", "/auth/login"): "public",
    ("GET", "/auth/me"): "the user's own account",
    ("GET", "/me/companies"): "the user's own memberships",
    ("GET", "/companies"): "company admin, tested in test_companies.py",
    ("POST", "/companies"): "superuser, tested in test_companies.py",
    ("PATCH", "/companies/{company_id}"): "superuser, tested in test_companies.py",
    ("GET", "/companies/{company_id}/members"): "company admin, tested in test_companies.py",
    ("POST", "/companies/{company_id}/members"): "company admin, tested in test_companies.py",
    ("PATCH", "/companies/{company_id}/members/{user_id}"): "company admin, test_companies.py",
    ("DELETE", "/companies/{company_id}/members/{user_id}"): "company admin, test_companies.py",
}
# routes that read one record of the company by id: B's id must answer 404
FOREIGN_ID = {
    ("GET", "/parties/{party_id}"): ("party", None),
    ("PATCH", "/parties/{party_id}"): ("party", {"name": "Taken over"}),
    ("DELETE", "/parties/{party_id}"): ("party", None),
    ("GET", "/parties/{party_id}/summary"): ("party", None),
    ("GET", "/parties/{party_id}/profile"): ("party", None),
    ("GET", "/invoices/{invoice_id}"): ("invoice", None),
    ("PUT", "/invoices/{invoice_id}"): ("invoice", "invoice_body"),
    ("POST", "/invoices/{invoice_id}/cancel"): ("invoice", None),
    ("GET", "/payments/{payment_id}"): ("payment", None),
    ("GET", "/imports/{batch_id}"): ("batch", None),
    ("GET", "/detection/runs/{run_id}"): ("run", None),
    ("GET", "/parties/{party_id}/alerts"): ("party", None),
    ("GET", "/alerts/{alert_id}"): ("alert", None),
    ("PATCH", "/alerts/{alert_id}"): ("alert", {"status": "in_review"}),
    ("POST", "/alerts/{alert_id}/notes"): ("alert", {"note": "taking over"}),
    # B's alert id stands in for the attachment id too: the alert is looked up first
    ("GET", "/alerts/{alert_id}/attachments/{attachment_id}"): ("alert", None),
    ("POST", "/alerts/{alert_id}/explain"): ("alert", None),
    ("POST", "/alerts/{alert_id}/report"): ("alert", None),
}
# lists and figures: checked in test_lists_and_figures_show_only_own_company
LISTS = {
    ("GET", "/parties"),
    ("GET", "/invoices"),
    ("GET", "/payments"),
    ("GET", "/bank-transactions"),
    ("GET", "/imports"),
    ("GET", "/detection/runs"),
    ("GET", "/alerts"),
    ("GET", "/alerts/assignees"),
    ("GET", "/dashboard/summary"),
    ("GET", "/dashboard/monthly"),
    ("GET", "/dashboard/ageing"),
    ("GET", "/dashboard/top-parties"),
}
# writes: checked in test_writes_stay_inside_the_company
WRITES = {
    ("POST", "/parties"),
    ("POST", "/invoices"),
    ("POST", "/payments"),
    ("POST", "/imports/{entity}"),
    ("POST", "/bank-transactions/auto-match"),
    ("POST", "/detection/runs"),
    ("POST", "/alerts/{alert_id}/attachments"),
}
# company settings: checked in test_settings_belong_to_one_company
SETTINGS = {("GET", "/settings/approval-limits"), ("PUT", "/settings/approval-limits")}
# detection models: checked in test_models_belong_to_one_company
MODELS = {
    ("GET", "/detection/models"),
    ("POST", "/detection/models/train"),
    ("POST", "/detection/models/{model_id}/activate"),
    ("POST", "/detection/models/{model_id}/switch-off"),
}
# forecasts and opening balance: checked in test_forecasts_belong_to_one_company
FORECASTS = {
    ("POST", "/forecast/runs"),
    ("GET", "/forecast/latest"),
    ("GET", "/forecast/comparison"),
    ("GET", "/forecast/payment-behaviour"),
    ("GET", "/forecast/price-trends"),
    ("GET", "/settings/opening-balance"),
    ("PUT", "/settings/opening-balance"),
}
# reports and their export: checked in test_reports_belong_to_one_company
REPORTS = {("GET", "/reports/{name}"), ("GET", "/reports/{name}/export")}
# the assistant: checked in test_the_assistant_sees_only_its_company
ASSISTANT = {("GET", "/assistant/status"), ("POST", "/assistant/ask")}
# same for every company
SHARED = {("GET", "/imports/templates/{entity}"): "an empty template file"}
CONSOLIDATED = {
    ("GET", "/dashboard/consolidated/summary"),
    ("GET", "/dashboard/consolidated/monthly"),
    ("GET", "/dashboard/consolidated/ageing"),
    ("GET", "/forecast/consolidated"),
}


def fill(path: str, value: object) -> str:
    """The path with every {placeholder} replaced; an import {entity} becomes "parties"."""
    return re.sub(r"\{(\w+)\}", lambda m: "parties" if m[1] == "entity" else str(value), path)


def _depends_on(route: APIRoute, function) -> bool:
    pending = list(route.dependant.dependencies)
    while pending:
        dependency = pending.pop()
        if dependency.call is function:
            return True
        pending += dependency.dependencies
    return False


def api_routes() -> list[tuple[str, str, APIRoute]]:
    """(method, path without /api/v1, route) for every API endpoint. FastAPI keeps included
    routers as wrappers that hold the prefix and the original routes."""
    found = []
    for entry in app.routes:
        included = getattr(entry, "original_router", None)
        if included is None:
            continue
        prefix = entry.include_context.prefix
        for route in included.routes:
            if isinstance(route, APIRoute) and prefix == API:
                found += [(method, route.path, route) for method in route.methods]
    assert len(found) > 30, "routes not found: has FastAPI changed how it stores them?"
    return found


def test_every_route_is_covered():
    company_routes, other = set(), set()
    for method, path, route in api_routes():
        if _depends_on(route, get_company):
            company_routes.add((method, path))
        elif _depends_on(route, get_all_companies):
            assert (method, path) in CONSOLIDATED, f"consolidated route not tested: {path}"
        else:
            other.add((method, path))
    assert other == set(NOT_COMPANY_SCOPED), "routes without a company: add a check or a reason"
    covered = set(FOREIGN_ID) | LISTS | WRITES | SETTINGS | MODELS | ASSISTANT | FORECASTS
    covered |= REPORTS
    covered |= set(SHARED)
    assert company_routes == covered, (
        f"not covered: {company_routes - covered}; stale: {covered - company_routes}"
    )


# ---------- two companies with data ----------


@pytest.fixture
def background_in_test_session(db: Session):
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)


def bank_csv(reference: str) -> bytes:
    return (
        "txn_date,description,external_reference,amount,direction\n"
        f"2026-03-11,NEFT IN,{reference},100.00,in\n"
    ).encode()


def seed(client: TestClient, headers: dict, only_code: str, bank_reference: str) -> dict:
    """A customer C1 (the same code in both companies), a duplicated invoice, a payment and a
    bank line; then a detection run."""
    customer = make_party(client, headers, "customer", "C1")
    only = make_party(client, headers, "customer", only_code)
    invoice = make_invoice(client, headers, customer["id"], invoice_number="INV-1")
    copy = make_invoice(client, headers, customer["id"], invoice_number="INV-1")
    payment = make_payment(client, headers, customer["id"], "100.00",
                           allocations=[(invoice["id"], "100.00")],
                           external_reference=f"PAY-{only_code}")  # fmt: skip
    batch = client.post(
        f"{API}/imports/bank-transactions",
        files={"file": ("bank.csv", bank_csv(bank_reference))},
        headers=headers,
    )
    assert batch.status_code == 201, batch.text
    run = client.post(f"{API}/detection/runs", headers=headers)
    assert run.status_code == 202, run.text
    alerts = client.get(f"{API}/alerts", headers=headers).json()["items"]
    assert len(alerts) == 1, alerts  # the duplicated invoice
    upload = client.post(
        f"{API}/alerts/{alerts[0]['id']}/attachments",
        files={"file": ("proof.csv", b"a,b\n1,2\n")},
        headers=headers,
    )
    assert upload.status_code == 201, upload.text
    return {
        "alert": alerts[0]["id"],
        "attachment": upload.json()["id"],
        "party": customer["id"],
        "only_party": only["id"],
        "invoice": invoice["id"],
        "copy": copy["id"],
        "payment": payment["id"],
        "batch": batch.json()["id"],
        "run": run.json()["id"],
        "sales": sum(float(i["total"]) for i in (invoice, copy)),
    }


@pytest.fixture
def two(client, db: Session, company: Company, headers_for, background_in_test_session):
    other = new_company(db, "Other Company")
    headers_b = headers_for("analyst", in_company=other)
    # B's bank line carries A's payment reference: A must never match it
    b = seed(client, headers_b, "ONLYB", bank_reference="PAY-ONLYA")
    headers_a = headers_for("analyst")
    a = seed(client, headers_a, "ONLYA", bank_reference="NOTHING-MATCHES")
    return {"a": a, "b": b, "headers_a": headers_a, "headers_b": headers_b, "company_b": other}


def test_a_company_the_user_does_not_belong_to_is_not_found(client, two):
    """Every company route answers 404 for a company id the user is not a member of."""
    headers = {**two["headers_a"], "X-Company-Id": str(two["company_b"].id)}
    for method, path, route in api_routes():
        if not _depends_on(route, get_company):
            continue
        response = client.request(method, API + fill(path, 1), headers=headers)
        assert response.status_code == 404, (method, path, response.status_code)

    missing = {k: v for k, v in two["headers_a"].items() if k != "X-Company-Id"}
    assert client.get(f"{API}/parties", headers=missing).status_code == 400
    unknown = {**two["headers_a"], "X-Company-Id": "999999999"}
    assert client.get(f"{API}/parties", headers=unknown).status_code == 404


def test_records_of_another_company_are_not_found(client, two):
    b, headers = two["b"], two["headers_a"]
    for (method, path), (kind, body) in FOREIGN_ID.items():
        url = API + fill(path, b[kind])
        if body == "invoice_body":  # a valid edit, so only the company decides the answer
            body = invoice_body(two["a"]["party"])
            del body["invoice_type"]
        response = client.request(method, url, json=body, headers=headers)
        assert response.status_code == 404, (method, path, response.text)


def _ids(client, url: str, headers: dict) -> set[int]:
    response = client.get(url, headers=headers, params={"page_size": 100})
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


def test_lists_and_figures_show_only_own_company(client, two):
    """Exact sets: B's rows (same party code C1, same invoice numbers) never appear."""
    a, headers = two["a"], two["headers_a"]
    assert _ids(client, f"{API}/parties", headers) == {a["party"], a["only_party"]}
    assert _ids(client, f"{API}/invoices", headers) == {a["invoice"], a["copy"]}
    assert _ids(client, f"{API}/payments", headers) == {a["payment"]}
    assert _ids(client, f"{API}/imports", headers) == {a["batch"]}
    assert _ids(client, f"{API}/detection/runs", headers) == {a["run"]}
    assert _ids(client, f"{API}/alerts", headers) == {a["alert"]}
    assert _ids(client, f"{API}/alerts", two["headers_b"]) == {b_alert(two)}
    lines = client.get(f"{API}/bank-transactions", headers=headers).json()["items"]
    assert len(lines) == 1 and lines[0]["external_reference"] == "NOTHING-MATCHES"

    summary = client.get(f"{API}/dashboard/summary", headers=headers).json()
    assert float(summary["sales_total"]) == a["sales"]
    assert summary["sales_count"] == 2 and summary["open_flags"] == 1
    months = client.get(f"{API}/dashboard/monthly", headers=headers).json()["months"]
    assert sum(float(m["sales"]) for m in months) == a["sales"]
    ageing = client.get(f"{API}/dashboard/ageing", headers=headers).json()
    assert sum(row["count"] for row in ageing["receivables"]) == 2
    top = client.get(f"{API}/dashboard/top-parties", params={"type": "customer"},
                     headers=headers).json()  # fmt: skip
    assert [row["party"]["id"] for row in top] == [a["party"]]


def b_alert(two) -> int:
    return two["b"]["alert"]


def test_writes_stay_inside_the_company(client, db: Session, two):
    a, b, headers = two["a"], two["b"], two["headers_a"]

    # nothing can be attached to B's case, and B's file cannot be fetched through A's case
    upload = client.post(f"{API}/alerts/{b['alert']}/attachments", headers=headers,
                         files={"file": ("x.csv", b"a,b\n")})  # fmt: skip
    assert upload.status_code == 404
    path = f"{API}/alerts/%s/attachments/%s"
    assert client.get(path % (b["alert"], b["attachment"]), headers=headers).status_code == 404
    assert client.get(path % (a["alert"], b["attachment"]), headers=headers).status_code == 404
    assert client.get(path % (a["alert"], a["attachment"]), headers=headers).status_code == 200

    # a party created in A is not in B, even with the same code as B's
    created = client.post(
        f"{API}/parties",
        headers=headers,
        json={"party_type": "customer", "code": "ONLYB", "name": "Mine"},
    )
    assert created.status_code == 201  # codes are unique per company, not globally
    assert created.json()["id"] not in _ids(client, f"{API}/parties", two["headers_b"])

    # B's party and invoice cannot be used from A
    response = client.post(f"{API}/invoices", json=invoice_body(b["party"]), headers=headers)
    assert response.status_code == 422 and "does not exist" in response.text
    payment = {"direction": "in", "party_id": b["party"], "payment_date": "2026-03-10",
               "amount": "10.00", "method": "bank", "allocations": []}  # fmt: skip
    assert client.post(f"{API}/payments", json=payment, headers=headers).status_code == 422
    payment |= {"party_id": a["party"], "allocations": [{"invoice_id": b["copy"], "amount": "1"}]}
    response = client.post(f"{API}/payments", json=payment, headers=headers)
    assert response.status_code == 422 and "does not exist" in response.text

    # an import may refer only to the company's own parties
    csv = ("invoice_type,party_code,invoice_number,invoice_date,due_date,tax_pct,"
           "item_description,quantity,unit_price,discount_pct\n"
           "sales,ONLYB-X,N-1,2026-03-01,2026-03-31,18,Wire,1,10,0\n")  # fmt: skip
    response = client.post(f"{API}/imports/invoices", headers=headers,
                           files={"file": ("i.csv", csv.encode())})  # fmt: skip
    assert response.json()["status"] == "failed"
    # the same file can be imported by another company (the duplicate check is per company)
    bank = client.post(f"{API}/imports/bank-transactions", headers=headers,
                       files={"file": ("bank.csv", bank_csv("PAY-ONLYA"))})  # fmt: skip
    assert bank.status_code == 201, bank.text

    # A's auto-match never touches B's bank line, though it carries A's payment reference
    client.post(f"{API}/bank-transactions/auto-match", headers=headers)
    scope_session(db, [two["company_b"].id])
    b_line = db.scalar(
        select(BankTransaction).where(BankTransaction.company_id == two["company_b"].id)
    )
    assert b_line.matched_payment_id is None

    # detection in A flags only A's records; B's alerts are untouched
    in_b = Alert.company_id == two["company_b"].id
    b_alerts = set(db.scalars(select(Alert.entity_id).where(in_b)))
    assert b_alerts == {b["copy"]}
    client.post(f"{API}/detection/runs", headers=headers)
    scope_session(db, [two["company_b"].id])
    assert set(db.scalars(select(Alert.entity_id).where(in_b))) == b_alerts


def test_roles_are_per_company(client, db: Session, company: Company):
    other = new_company(db, "Other Company")
    user = create_user(db, "two-roles@example.com", "password-for-tests")
    add_member(db, company, user, "analyst")
    add_member(db, other, user, "viewer")
    token, _ = create_access_token(user.id)
    party = {"party_type": "customer", "code": "C9", "name": "Nine"}

    def post(company_id: int) -> int:
        headers = {"Authorization": f"Bearer {token}", "X-Company-Id": str(company_id)}
        return client.post(f"{API}/parties", json=party, headers=headers).status_code

    assert post(company.id) == 201
    assert post(other.id) == 403
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert {c["name"]: c["role"] for c in me["companies"]} == {
        "Test Company": "analyst",
        "Other Company": "viewer",
    }


def test_consolidated_view_adds_up_only_the_users_companies(client, db: Session, two):
    a, b = two["a"], two["b"]
    both = create_user(db, "both@example.com", "password-for-tests")
    add_member(db, db.get(Company, int(two["headers_a"]["X-Company-Id"])), both, "viewer")
    add_member(db, two["company_b"], both, "viewer")
    third = new_company(db, "Not Mine")  # the user is not a member: never counted
    assert third.id
    token, _ = create_access_token(both.id)
    headers = {"Authorization": f"Bearer {token}"}

    result = client.get(f"{API}/dashboard/consolidated/summary", headers=headers).json()
    assert float(result["total"]["sales_total"]) == a["sales"] + b["sales"]
    assert result["total"]["open_flags"] == 2
    assert sorted(c["company"]["name"] for c in result["companies"]) == [
        "Other Company", "Test Company",
    ]  # fmt: skip
    months = client.get(f"{API}/dashboard/consolidated/monthly", headers=headers).json()
    assert sum(float(m["sales"]) for m in months["months"]) == a["sales"] + b["sales"]
    ageing = client.get(f"{API}/dashboard/consolidated/ageing", headers=headers).json()
    assert sum(row["count"] for row in ageing["receivables"]) == 4

    # a member of A only sees A in the consolidated view
    only_a = client.get(f"{API}/dashboard/consolidated/summary", headers=two["headers_a"]).json()
    assert [c["company"]["id"] for c in only_a["companies"]] == [
        int(two["headers_a"]["X-Company-Id"])
    ]


def test_the_assistant_sees_only_its_company(client, two):
    """The model asks for B's party and B's record from A: the tools find nothing. The company
    comes from the request; no tool takes one."""
    from app.ai.assistant import SPECS
    from app.ai.client import FakeClient, ModelTurn, ToolCall, get_llm

    headers_a, headers_b = two["headers_a"], two["headers_b"]
    b_invoice = client.get(f"{API}/invoices/{two['b']['copy']}", headers=headers_b).json()
    a_alerts = client.get(f"{API}/alerts", headers=headers_a).json()["items"]
    calls = [
        ToolCall("party_profile", {"code_or_name": "ONLYB"}),
        ToolCall("record_detail", {"ref_code": b_invoice["ref_code"]}),
        ToolCall("list_alerts", {}),
        ToolCall("company_summary", {"company_id": two["company_b"].id}),
    ]
    answer = '{"summary": "Nothing found for that party.", "points": [], "caveats": []}'
    fake = FakeClient([ModelTurn(tool_calls=calls), answer])
    app.dependency_overrides[get_llm] = lambda: fake
    assert all("company" not in str(spec.parameters) for spec in SPECS)

    status = client.get(f"{API}/assistant/status", headers=headers_a).json()
    assert status["available"] is True and status["used_today"] == 0
    response = client.post(f"{API}/assistant/ask", json={"question": "How is ONLYB doing?"},
                           headers=headers_a)  # fmt: skip
    assert response.status_code == 200, response.text
    results = {r.call.name: r.content for r in fake.calls[1]["turns"][-1].results}
    assert "error" in results["party_profile"]
    assert "error" in results["record_detail"]
    assert [a["ref_code"] for a in results["list_alerts"]["alerts"]] == [
        a_alerts[0]["record"]["ref_code"]
    ]
    assert float(results["company_summary"]["sales_total"]) == two["a"]["sales"]
    # the answer is counted for A only
    assert client.get(f"{API}/assistant/status", headers=headers_a).json()["used_today"] == 1
    assert client.get(f"{API}/assistant/status", headers=headers_b).json()["used_today"] == 0


def test_settings_belong_to_one_company(client, db: Session, two, headers_for):
    """A's approval limits are not B's; B's admin cannot change A's through A's id."""
    admin_a = headers_for("admin")
    admin_b = headers_for("admin", in_company=two["company_b"])
    put = client.put(f"{API}/settings/approval-limits", headers=admin_a, json={"purchase": "5000"})
    assert put.status_code == 200
    mine = client.get(f"{API}/settings/approval-limits", headers=admin_a).json()
    theirs = client.get(f"{API}/settings/approval-limits", headers=admin_b).json()
    assert mine["purchase"] == "5000.00" and theirs["purchase"] is None
    # B's admin is no member of A: A's company id answers 404, and nothing changed
    across = {**admin_b, "X-Company-Id": admin_a["X-Company-Id"]}
    assert client.put(f"{API}/settings/approval-limits", headers=across,
                      json={"purchase": "1"}).status_code == 404  # fmt: skip
    assert (
        client.get(f"{API}/settings/approval-limits", headers=admin_a).json()["purchase"]
        == "5000.00"
    )


def test_models_belong_to_one_company(client, db: Session, two, headers_for):
    """Versions, weights, closed cases and switching stay inside a company, for its admin too."""
    company_b = two["company_b"]
    admin_a, admin_b = headers_for("admin"), headers_for("admin", in_company=company_b)
    models = f"{API}/detection/models"
    # B closes its case and has a learned model it used before
    client.patch(f"{API}/alerts/{two['b']['alert']}", headers=two["headers_b"],
                 json={"status": "resolved", "outcome": "duplicate_entry"})  # fmt: skip
    scope_session(db, [company_b.id])
    b_model = MlModel(company_id=company_b.id, kind="supervised", version=1, status="retired",
                      params={}, features=[], metrics={}, code_version="x",
                      activated_at=datetime.now(UTC))  # fmt: skip
    db.add(b_model)
    db.flush()
    b_id = b_model.id
    db.commit()

    a, b = (client.get(models, headers=h).json() for h in (two["headers_a"], two["headers_b"]))
    assert a["cases"]["closed"] == 0 and b["cases"]["closed"] == 1
    assert all(w["closed"] == 0 for w in a["weights"])
    assert not {v["id"] for v in a["versions"]} & {v["id"] for v in b["versions"]}
    assert [v["kind"] for v in a["versions"]].count("supervised") == 0

    # B's versions do not exist for A's admin, and nothing about them changed
    for version in b["versions"]:
        for action in ("activate", "switch-off"):
            url = f"{models}/{version['id']}/{action}"
            assert client.post(url, headers=admin_a).status_code == 404
    across = {**admin_b, "X-Company-Id": admin_a["X-Company-Id"]}
    assert client.post(f"{models}/train", headers=across).status_code == 404

    # learning in A starts a run in A and leaves B's versions as they were
    response = client.post(f"{models}/train", headers=admin_a)
    assert response.status_code == 202, response.text
    scope_session(db, [company_b.id])
    runs = select(DetectionRun.id).where(DetectionRun.company_id == company_b.id)
    assert set(db.scalars(runs)) == {two["b"]["run"]}
    again = client.get(models, headers=two["headers_b"]).json()["versions"]
    assert [(v["id"], v["status"]) for v in again] == [
        (v["id"], v["status"]) for v in b["versions"]
    ]
    assert client.post(f"{models}/{b_id}/activate", headers=admin_b).status_code == 200


def test_a_profile_counts_only_its_own_company(client, two):
    """Both companies have a party C1 with the same invoice numbers and a flagged duplicate."""
    for key, headers in (("a", two["headers_a"]), ("b", two["headers_b"])):
        body = client.get(f"{API}/parties/{two[key]['party']}/profile", headers=headers).json()
        assert body["invoice_count"] == 2 and body["alerts"]["total"] == 1


def test_forecasts_belong_to_one_company(client, db: Session, two, headers_for):
    """Each company's forecast, history, opening balance and behaviour figures are its own; the
    consolidated forecast adds up only the user's companies."""
    from datetime import date
    from decimal import Decimal

    from tests.helpers import set_today

    set_today(date(2026, 6, 15))
    a, b, headers_a, headers_b = two["a"], two["b"], two["headers_a"], two["headers_b"]
    # the two companies hold identical data; give A an extra April invoice so they differ
    extra = make_invoice(client, headers_a, a["party"], invoice_number="EXTRA",
                         invoice_date="2026-04-02", due_date="2026-05-02")  # fmt: skip

    assert client.get(f"{API}/forecast/latest", headers=headers_b).json()["run"] is None
    run_a = client.post(f"{API}/forecast/runs", headers=headers_a)
    assert run_a.status_code == 201, run_a.text
    # A's forecast exists; B still has none
    assert client.get(f"{API}/forecast/latest", headers=headers_b).json()["run"] is None
    run_b = client.post(f"{API}/forecast/runs", headers=headers_b)
    assert run_b.status_code == 201, run_b.text
    assert run_a.json()["run"]["id"] != run_b.json()["run"]["id"]

    def april_sales(view: dict) -> Decimal:
        sales = next(s for s in view["series"] if s["series"] == "sales")
        return Decimal(next(h["actual"] for h in sales["history"] if h["month"] == "2026-04"))

    seen_a = client.get(f"{API}/forecast/latest", headers=headers_a).json()
    seen_b = client.get(f"{API}/forecast/latest", headers=headers_b).json()
    assert seen_a["run"]["id"] == run_a.json()["run"]["id"]
    assert seen_b["run"]["id"] == run_b.json()["run"]["id"]
    assert april_sales(seen_a) == Decimal(str(extra["total"]))
    sales_b = next(s for s in seen_b["series"] if s["series"] == "sales")
    assert [h["month"] for h in sales_b["history"]] == ["2026-03"]  # nothing in April

    # how customers pay, and prices: only the company's own parties
    behaviour_a = client.get(f"{API}/forecast/payment-behaviour", headers=headers_a).json()
    behaviour_b = client.get(f"{API}/forecast/payment-behaviour", headers=headers_b).json()
    assert {c["party"]["id"] for c in behaviour_a["customers"]} == {a["party"]}
    assert {c["party"]["id"] for c in behaviour_b["customers"]} == {b["party"]}
    assert client.get(f"{API}/forecast/comparison", headers=headers_b).json()["rows"] == []

    # the opening balance is per company
    admin_a = headers_for("admin")
    body = {"amount": "5000.00", "as_of": "2026-05-31"}
    url = f"{API}/settings/opening-balance"
    assert client.put(url, json=body, headers=admin_a).status_code == 200
    assert client.get(url, headers=headers_a).json()["amount"] == "5000.00"
    assert client.get(url, headers=headers_b).json()["amount"] is None
    # a database session scoped to A sees A's runs and points only
    scope_session(db, [int(headers_a["X-Company-Id"])])
    from app.models import ForecastPoint, ForecastRun

    company_a = int(headers_a["X-Company-Id"])
    assert {r.company_id for r in db.scalars(select(ForecastRun))} == {company_a}
    assert {p.run_id for p in db.scalars(select(ForecastPoint))} == {run_a.json()["run"]["id"]}

    # the consolidated forecast adds up the user's companies, and only those
    both = create_user(db, "forecast-both@example.com", "password-for-tests")
    add_member(db, db.get(Company, int(headers_a["X-Company-Id"])), both, "viewer")
    add_member(db, two["company_b"], both, "viewer")
    token, _ = create_access_token(both.id)
    headers = {"Authorization": f"Bearer {token}"}
    total = client.get(f"{API}/forecast/consolidated", headers=headers).json()
    assert sorted(c["run_id"] for c in total["companies"]) == sorted(
        [run_a.json()["run"]["id"], run_b.json()["run"]["id"]]
    )
    month_one = {}
    for name, view in (("a", seen_a), ("b", seen_b)):
        sales = next(s for s in view["series"] if s["series"] == "sales")
        month_one[name] = Decimal(sales["points"][0]["predicted"])
    consolidated_sales = next(s for s in total["series"] if s["series"] == "sales")
    first = consolidated_sales["points"][0]
    assert Decimal(first["predicted"]) == month_one["a"] + month_one["b"]
    assert first["companies"] == 2
    only_a = client.get(f"{API}/forecast/consolidated", headers=headers_a).json()
    assert [c["company"]["id"] for c in only_a["companies"]] == [int(headers_a["X-Company-Id"])]
    third = new_company(db, "Not Mine")  # a company the user does not belong to is never counted
    assert third.id not in {c["company"]["id"] for c in total["companies"]}


def test_reports_belong_to_one_company(client, db: Session, two):
    """Both companies hold the same party code and invoice numbers: every report and export
    shows only the caller's rows, a foreign party is not found, and an export is audited only in
    the company that made it."""
    from sqlalchemy import select

    from app.models import AuditEvent

    def figure(report: dict, label: str) -> str:
        return next(f["value"] for f in report["figures"] if f["label"] == label)

    a, b, headers_a, headers_b = two["a"], two["b"], two["headers_a"], two["headers_b"]
    mine = {i["ref_code"] for i in client.get(f"{API}/invoices", headers=headers_a).json()["items"]}
    theirs = {
        i["ref_code"] for i in client.get(f"{API}/invoices", headers=headers_b).json()["items"]
    }
    assert mine and theirs and not mine & theirs

    def refs(report: dict) -> set[str]:
        return {row[0] for row in report["sections"][0]["rows"]}

    register = client.get(f"{API}/reports/sales", headers=headers_a).json()
    assert refs(register) == mine
    assert float(figure(register, "Total")) == a["sales"]
    assert refs(client.get(f"{API}/reports/sales", headers=headers_b).json()) == theirs

    flagged_a = client.get(f"{API}/reports/suspicious", headers=headers_a).json()
    assert [row[0] for row in flagged_a["sections"][0]["rows"]] == [a["alert"]]
    flagged_b = client.get(f"{API}/reports/suspicious", headers=headers_b).json()
    assert [row[0] for row in flagged_b["sections"][0]["rows"]] == [b["alert"]]

    summary = client.get(f"{API}/reports/financial-summary", headers=headers_a).json()
    assert float(figure(summary, "Sales")) == a["sales"]
    top = next(s for s in summary["sections"] if s["title"] == "Top customers")
    assert [row[0] for row in top["rows"]] == ["C1"] and top["rows"][0][2] == 2

    # B's party id is not found from A, for both the report and its export
    for url in ("sales", "sales/export", "suspicious"):
        found = client.get(
            f"{API}/reports/{url}", params={"party_id": b["party"]}, headers=headers_a
        )
        assert found.status_code == 404, url

    export = client.get(f"{API}/reports/sales/export", headers=headers_a)
    assert export.status_code == 200
    text = export.content.decode("utf-8")
    assert all(ref in text for ref in mine) and not any(ref in text for ref in theirs)
    assert client.get(f"{API}/reports/sales/export", headers=headers_b).status_code == 200
    company_a, company_b = int(headers_a["X-Company-Id"]), two["company_b"].id
    scope_session(db, [company_a, company_b])
    exported = db.execute(
        select(AuditEvent.company_id, AuditEvent.details["rows"].as_integer()).where(
            AuditEvent.action == "report.exported"
        )
    ).all()
    assert sorted(exported) == sorted([(company_a, len(mine)), (company_b, len(theirs))])
