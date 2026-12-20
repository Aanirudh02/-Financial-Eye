"""Per-user limits on the routes that cost the most (app/api/limits.py).

A request that is refused for its role is not counted; one that is counted but then fails for
another reason (an empty file, nothing to forecast) still uses up the allowance, which is the point
for a script that loops.
"""

from contextlib import nullcontext

import pytest
from sqlalchemy.orm import Session

from app.api import limits
from app.api.deps import session_factory
from app.main import app

API = "/api/v1"
CSV = b"code,name,type\nC1,Customer One,customer\n"


@pytest.fixture(autouse=True)
def background_uses_test_session(db: Session):
    """Detection runs work in the background; here they share the test's session."""
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)


def upload_import(client, headers):
    return client.post(
        f"{API}/imports/parties", headers=headers, files={"file": ("parties.csv", CSV)}
    )


def upload_attachment(client, headers):
    # the case does not exist (404): the allowance is used before the case is looked up
    files = {"file": ("a.csv", b"a,b\n1,2\n")}
    return client.post(f"{API}/alerts/999999/attachments", headers=headers, files=files)


def start_detection(client, headers):
    return client.post(f"{API}/detection/runs", headers=headers)


def make_forecast(client, headers):
    return client.post(f"{API}/forecast/runs", headers=headers)


def auto_match(client, headers):
    return client.post(f"{API}/bank-transactions/auto-match", headers=headers)


ROUTES = [
    pytest.param(upload_import, limits.IMPORT_UPLOADS_PER_MINUTE, id="import upload"),
    pytest.param(upload_attachment, limits.ATTACHMENT_UPLOADS_PER_MINUTE, id="attachment upload"),
    pytest.param(start_detection, limits.DETECTION_STARTS_PER_MINUTE, id="detection run"),
    pytest.param(make_forecast, limits.FORECAST_RUNS_PER_MINUTE, id="forecast run"),
    pytest.param(auto_match, limits.AUTO_MATCHES_PER_MINUTE, id="bank auto-match"),
]


@pytest.mark.parametrize(("call", "limit"), ROUTES)
def test_the_route_is_limited_per_user(client, headers_for, call, limit):
    analyst = headers_for("analyst")
    for _ in range(limit):
        assert call(client, analyst).status_code != 429
    blocked = call(client, analyst)
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "Try again in" in blocked.json()["detail"]
    # another user, even in the same company, is not affected
    assert call(client, headers_for("analyst")).status_code != 429


@pytest.mark.parametrize(("call", "limit"), ROUTES)
def test_a_refused_role_is_not_counted(client, headers_for, call, limit):
    viewer = headers_for("viewer")
    for _ in range(limit + 2):
        assert call(client, viewer).status_code == 403  # the role is checked first, never 429


def test_each_route_has_its_own_allowance(client, headers_for):
    analyst = headers_for("analyst")
    for _ in range(limits.IMPORT_UPLOADS_PER_MINUTE):
        upload_import(client, analyst)
    assert upload_import(client, analyst).status_code == 429
    assert auto_match(client, analyst).status_code == 200
    assert make_forecast(client, analyst).status_code != 429


def test_training_and_plain_runs_share_one_detection_allowance(client, headers_for):
    admin = headers_for("admin")
    for _ in range(limits.DETECTION_STARTS_PER_MINUTE - 1):
        start_detection(client, admin)
    assert client.post(f"{API}/detection/models/train", headers=admin).status_code != 429
    assert start_detection(client, admin).status_code == 429
    assert client.post(f"{API}/detection/models/train", headers=admin).status_code == 429


def test_reading_is_not_limited(client, headers_for):
    analyst = headers_for("analyst")
    for _ in range(limits.DETECTION_STARTS_PER_MINUTE + 1):
        start_detection(client, analyst)
    assert client.get(f"{API}/detection/runs", headers=analyst).status_code == 200
    assert client.get(f"{API}/forecast", headers=analyst).status_code != 429
