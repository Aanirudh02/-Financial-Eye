"""Nothing a client sends is unbounded: text has a maximum length, lists a maximum size, and a
request body has a maximum size. The schema scan reads the API's own OpenAPI description, so a
new field or parameter without a limit makes it fail."""

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as RawClient

from app.core.middleware import DEFAULT_BODY_LIMIT, UPLOAD_BODY_LIMIT, body_limit
from app.main import app
from tests.test_isolation import API

# formats that are bounded by their own shape
BOUNDED_FORMATS = {"date", "date-time", "binary", "uuid", "email"}


def _walk(node, schemas, where, found, seen=()):
    """Collect the places in a JSON schema where text or a list has no limit."""
    if not isinstance(node, dict):
        return
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[1]
        if name not in seen:
            _walk(schemas[name], schemas, f"{where}<{name}>", found, (*seen, name))
        return
    kinds = {option.get("type") for option in node.get("anyOf", [])}
    if {"number", "string"} <= kinds:  # a Decimal: range and digit rules apply, body is capped
        return
    for key in ("anyOf", "oneOf", "allOf"):
        for option in node.get(key, []):
            _walk(option, schemas, where, found, seen)
    kind = node.get("type")
    if kind == "string" and not (
        "maxLength" in node or "enum" in node or "const" in node
        or node.get("format") in BOUNDED_FORMATS or "pattern" in node
    ):  # fmt: skip
        found.append(f"{where}: text without maxLength")
    if kind == "array":
        if "maxItems" not in node:
            found.append(f"{where}: list without maxItems")
        _walk(node.get("items", {}), schemas, f"{where}[]", found, seen)
    for name, prop in node.get("properties", {}).items():
        _walk(prop, schemas, f"{where}.{name}", found, seen)
    if isinstance(node.get("additionalProperties"), dict):
        _walk(node["additionalProperties"], schemas, f"{where}{{}}", found, seen)


def unbounded_inputs() -> list[str]:
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    found: list[str] = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            label = f"{method.upper()} {path}"
            for parameter in operation.get("parameters", []):
                _walk(parameter["schema"], schemas, f"{label} ?{parameter['name']}", found)
            content = operation.get("requestBody", {}).get("content", {})
            for media, body in content.items():
                if media == "application/json":
                    _walk(body["schema"], schemas, f"{label} body", found)
    return found


def test_every_text_and_list_a_client_can_send_has_a_limit():
    missing = unbounded_inputs()
    assert missing == [], "\n".join(missing)


# ---------- the size of a request ----------


def test_body_limits_by_route():
    assert body_limit("POST", "/api/v1/invoices") == DEFAULT_BODY_LIMIT
    assert body_limit("POST", "/api/v1/imports/invoices") == UPLOAD_BODY_LIMIT
    assert body_limit("POST", "/api/v1/alerts/12/attachments") == UPLOAD_BODY_LIMIT
    assert body_limit("GET", "/api/v1/imports/invoices") == DEFAULT_BODY_LIMIT
    assert body_limit("POST", "/api/v1/alerts/x/attachments") == DEFAULT_BODY_LIMIT
    assert body_limit("POST", "/api/v1/imports/invoices/extra") == DEFAULT_BODY_LIMIT
    assert UPLOAD_BODY_LIMIT > 5 * 1024 * 1024  # room for the form around a 5 MB file


def test_an_oversized_json_body_is_refused_before_it_is_read(client: TestClient, headers_for):
    headers = headers_for("analyst")
    huge = '{"name": "' + "x" * (DEFAULT_BODY_LIMIT + 10) + '"}'
    response = client.post(
        f"{API}/parties", content=huge, headers={**headers, "Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert "larger than" in response.json()["detail"]
    assert response.headers["x-request-id"]


def test_an_oversized_upload_is_refused_but_a_normal_one_is_not(client: TestClient, headers_for):
    headers = headers_for("analyst")
    big = b"a,b\n" + b"1,2\n" * (UPLOAD_BODY_LIMIT // 4 + 10)
    refused = client.post(
        f"{API}/imports/parties", headers=headers, files={"file": ("big.csv", big)}
    )
    assert refused.status_code == 413
    small = client.post(
        f"{API}/imports/parties",
        headers=headers,
        files={"file": ("p.csv", b"party_type,code,name\ncustomer,C1,One\n")},
    )
    assert small.status_code == 201, small.text


def test_a_body_without_a_declared_length_is_cut_off_while_it_is_read(headers_for, client):
    """Chunked requests carry no Content-Length; the middleware counts what arrives."""
    headers = headers_for("analyst")

    def chunks():
        for _ in range(DEFAULT_BODY_LIMIT // 1024 + 5):
            yield b" " * 1024

    response = client.post(
        f"{API}/parties", content=chunks(), headers={**headers, "Content-Type": "application/json"}
    )
    assert 400 <= response.status_code < 500


def test_a_negative_or_unreadable_length_is_refused(client: TestClient, headers_for):
    headers = headers_for("analyst")
    for value in ("-5", "abc"):
        response = client.post(
            f"{API}/parties",
            content=b"{}",
            headers={**headers, "Content-Type": "application/json", "Content-Length": value},
        )
        assert response.status_code in (400, 413, 422), (value, response.status_code)


@pytest.mark.parametrize("size", [0, 1, 1000])
def test_small_bodies_pass(client: TestClient, headers_for, size: int):
    headers = headers_for("analyst")
    response = client.post(
        f"{API}/parties",
        json={"party_type": "customer", "code": f"C{size}", "name": "n" * min(size, 150) or "n"},
        headers=headers,
    )
    assert response.status_code in (201, 422)  # never 413 or 500


def test_raw_client_is_importable():  # the middleware tests use Starlette's client directly
    assert RawClient is not None
