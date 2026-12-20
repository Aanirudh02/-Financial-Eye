"""Reports: the registers, the financial summary, the flagged transactions and the CSV export."""

import csv
import io
from contextlib import nullcontext
from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import session_factory
from app.main import app
from app.models import AuditEvent
from app.schemas.reports import Report, ReportColumn, ReportSection
from app.services import report_export
from app.services import reports as service
from tests.helpers import make_invoice, make_party, make_payment, set_today

API = "/api/v1"
TODAY = date(2026, 3, 1)


@pytest.fixture(autouse=True)
def fixed_today():
    set_today(TODAY)


@pytest.fixture
def background_in_test_session(db: Session):
    app.dependency_overrides[session_factory] = lambda: lambda: nullcontext(db)


@pytest.fixture
def analyst(headers_for) -> dict:
    return headers_for("analyst")


@pytest.fixture
def books(client, analyst) -> dict:
    """Two live sales invoices (one part paid, one unpaid), one cancelled, one purchase.
    Each sales invoice is 2 x 500 plus 18% tax = 1180.00."""
    customer = make_party(client, analyst, "customer", "C1")
    supplier = make_party(client, analyst, "supplier", "S1")
    first = make_invoice(
        client, analyst, customer["id"], invoice_number="INV-1",
        invoice_date="2026-01-10", due_date="2026-02-09",
    )  # fmt: skip
    second = make_invoice(
        client, analyst, customer["id"], invoice_number="INV-2",
        invoice_date="2026-02-10", due_date="2026-03-12",
    )  # fmt: skip
    dropped = make_invoice(
        client, analyst, customer["id"], invoice_number="INV-3",
        invoice_date="2026-02-20", due_date="2026-03-20",
    )  # fmt: skip
    assert client.post(f"{API}/invoices/{dropped['id']}/cancel", headers=analyst).status_code == 200
    bought = make_invoice(
        client, analyst, supplier["id"], invoice_type="purchase", invoice_number="B-1",
        invoice_date="2026-01-15", due_date="2026-02-14",
    )  # fmt: skip
    make_payment(client, analyst, customer["id"], "400.00", allocations=[(first["id"], "400.00")])
    return {
        "customer": customer,
        "supplier": supplier,
        "first": first,
        "second": second,
        "dropped": dropped,
        "bought": bought,
    }


def get(client, headers, name: str, **params):
    return client.get(f"{API}/reports/{name}", headers=headers, params=params)


def figures(report: dict) -> dict:
    return {f["label"]: f["value"] for f in report["figures"]}


def rows_of(report: dict) -> list[dict]:
    section = report["sections"][0]
    keys = [c["key"] for c in section["columns"]]
    return [dict(zip(keys, row, strict=True)) for row in section["rows"]]


# ---------- registers ----------


def test_sales_register_lists_live_invoices_in_date_order(client, analyst, books):
    response = get(client, analyst, "sales")
    assert response.status_code == 200, response.text
    report = response.json()
    rows = rows_of(report)
    assert [r["invoice_number"] for r in rows] == ["INV-1", "INV-2"]  # the cancelled one is out
    first = rows[0]
    assert first["party_code"] == "C1" and first["party_name"] == "C1 Ltd"
    assert (first["total"], first["paid"], first["balance"]) == ("1180.00", "400.00", "780.00")
    assert first["status"] == "Partly paid" and first["days_overdue"] == 20
    assert rows[1]["days_overdue"] == 0 and rows[1]["status"] == "Unpaid"
    assert report["title"] == "Sales register"
    assert report["sections"][0]["columns"][2]["label"] == "Customer code"

    shown = figures(report)
    assert shown["Invoices"] == 2
    assert shown["Total"] == "2360.00" and shown["Paid"] == "400.00"
    assert shown["Balance owed"] == "1960.00"
    assert shown["Overdue as of 2026-03-01"] == "780.00"


def test_purchase_register_has_only_purchases_and_supplier_columns(client, analyst, books):
    report = get(client, analyst, "purchases").json()
    assert [r["invoice_number"] for r in rows_of(report)] == ["B-1"]
    assert report["sections"][0]["columns"][3]["label"] == "Supplier"


def test_cancelled_invoices_are_listed_only_when_asked_and_never_counted(client, analyst, books):
    report = get(client, analyst, "sales", status="cancelled").json()
    rows = rows_of(report)
    assert [r["invoice_number"] for r in rows] == ["INV-3"]
    assert rows[0]["status"] == "Cancelled" and rows[0]["balance"] == "0.00"
    shown = figures(report)
    assert shown["Invoices"] == 0 and shown["Total"] == "0.00"  # counts in no figure
    both = get(client, analyst, "sales", status=["unpaid", "cancelled"]).json()
    assert [r["invoice_number"] for r in rows_of(both)] == ["INV-2", "INV-3"]


def test_register_filters(client, analyst, books):
    by_date = get(client, analyst, "sales", date_from="2026-02-01").json()
    assert [r["invoice_number"] for r in rows_of(by_date)] == ["INV-2"]
    by_end = get(client, analyst, "sales", date_to="2026-01-31").json()
    assert [r["invoice_number"] for r in rows_of(by_end)] == ["INV-1"]
    late = get(client, analyst, "sales", overdue=True).json()
    assert [r["invoice_number"] for r in rows_of(late)] == ["INV-1"]
    on_time = get(client, analyst, "sales", overdue=False).json()
    assert [r["invoice_number"] for r in rows_of(on_time)] == ["INV-2"]
    one_party = get(client, analyst, "sales", party_id=books["customer"]["id"]).json()
    assert len(rows_of(one_party)) == 2
    assert [f["label"] for f in one_party["filters"]] == ["Party"]
    assert one_party["filters"][0]["value"] == "C1 C1 Ltd"


def test_register_is_paged_but_its_figures_cover_all_rows(client, analyst, books):
    report = get(client, analyst, "sales", page=2, page_size=1).json()
    assert [r["invoice_number"] for r in rows_of(report)] == ["INV-2"]
    assert report["sections"][0]["total_rows"] == 2
    assert figures(report)["Invoices"] == 2 and figures(report)["Total"] == "2360.00"
    assert report["page"] == 2 and report["page_size"] == 1


# ---------- refused requests ----------


def test_bad_filters_are_refused(client, analyst, books):
    assert get(client, analyst, "sales", status="open").status_code == 422  # a case status
    assert get(client, analyst, "suspicious", status="paid").status_code == 422
    assert get(client, analyst, "financial-summary", party_id=1).status_code == 422
    assert get(client, analyst, "sales", level="high").status_code == 422
    assert get(client, analyst, "suspicious", overdue=True).status_code == 422
    backwards = get(client, analyst, "sales", date_from="2026-03-01", date_to="2026-01-01")
    assert backwards.status_code == 422 and "date_to" in backwards.text
    assert get(client, analyst, "nonsense").status_code == 422
    assert get(client, analyst, "sales", party_id=0).status_code == 422
    assert get(client, analyst, "sales", page_size=101).status_code == 422
    assert get(client, analyst, "sales", status=["unpaid"] * 7).status_code == 422
    assert get(client, analyst, "sales", party_id=999999).status_code == 404


def test_signed_out_and_without_a_company_are_refused(client, analyst, books):
    assert client.get(f"{API}/reports/sales").status_code == 401
    bare = {"Authorization": analyst["Authorization"]}
    assert client.get(f"{API}/reports/sales", headers=bare).status_code == 400
    assert client.get(f"{API}/reports/sales/export").status_code == 401


# ---------- financial summary ----------


def test_summary_matches_the_dashboard(client, analyst, books):
    report = get(client, analyst, "financial-summary").json()
    dash = client.get(f"{API}/dashboard/summary", headers=analyst).json()
    shown = figures(report)
    assert shown["Sales"] == dash["sales_total"] == "2360.00"
    assert shown["Purchases"] == dash["purchases_total"] == "1180.00"
    assert shown["Money received"] == dash["received_total"] == "400.00"
    assert shown["Receivables as of 2026-03-01"] == dash["receivables"] == "1960.00"
    titles = [s["title"] for s in report["sections"]]
    assert titles == [
        "Month by month",
        "Receivables by age",
        "Payables by age",
        "Top customers",
        "Top suppliers",
    ]
    months = report["sections"][0]["rows"]
    assert months == [  # month, sales, purchases, received, paid
        ["2026-01", "1180.00", "1180.00", "0.00", "0.00"],
        ["2026-02", "1180.00", "0.00", "0.00", "0.00"],
        ["2026-03", "0.00", "0.00", "400.00", "0.00"],  # the payment is dated 10 March
    ]
    customers = report["sections"][3]["rows"]
    assert customers == [["C1", "C1 Ltd", 2, "2360.00", "1960.00"]]
    assert any("balances as of 2026-03-01" in note for note in report["notes"])


def test_summary_follows_the_date_range_for_flows_not_balances(client, analyst, books):
    report = get(client, analyst, "financial-summary", date_from="2026-02-01").json()
    shown = figures(report)
    assert shown["Sales"] == "1180.00"  # only INV-2 is in the range
    assert shown["Receivables as of 2026-03-01"] == "1960.00"  # a balance today, whatever the range


# ---------- flagged transactions ----------


@pytest.fixture
def flagged(client, analyst, books, background_in_test_session) -> dict:
    copy = make_invoice(
        client, analyst, books["customer"]["id"], invoice_number="inv 1",
        invoice_date="2026-01-10", due_date="2026-02-09",
    )  # fmt: skip
    assert client.post(f"{API}/detection/runs", headers=analyst).status_code == 202
    alerts = client.get(f"{API}/alerts", headers=analyst).json()["items"]
    assert len(alerts) == 1 and alerts[0]["record"]["ref_code"] == copy["ref_code"]
    return {"alert": alerts[0], "copy": copy}


def test_flagged_report_lists_cases_with_reasons(client, analyst, flagged):
    report = get(client, analyst, "suspicious").json()
    row = rows_of(report)[0]
    alert = flagged["alert"]
    assert row["case"] == alert["id"] and row["record"] == flagged["copy"]["ref_code"]
    assert row["level"] == alert["risk_level"].capitalize() and row["score"] == alert["risk_score"]
    assert row["status"] == "Open" and row["kind"] == "sales invoice"
    assert row["party_code"] == "C1" and row["amount"] == "1180.00"
    assert row["reasons"] and row["notes"] == 0 and row["closed_on"] is None
    shown = figures(report)
    assert shown["Flagged records"] == 1 and shown["Still open or in review"] == 1
    assert shown[alert["risk_level"].capitalize()] == 1
    assert any("worth reviewing" in note for note in report["notes"])
    assert "fraud" not in " ".join(note.lower() for note in report["notes"]).replace("not", "")


def test_flagged_report_filters(client, analyst, flagged):
    level = flagged["alert"]["risk_level"]
    other = "low" if level != "low" else "high"
    assert len(rows_of(get(client, analyst, "suspicious", level=level).json())) == 1
    assert rows_of(get(client, analyst, "suspicious", level=other).json()) == []
    assert rows_of(get(client, analyst, "suspicious", status="resolved").json()) == []
    assert rows_of(get(client, analyst, "suspicious", type="payment").json()) == []
    assert len(rows_of(get(client, analyst, "suspicious", type="invoice").json())) == 1
    assert rows_of(get(client, analyst, "suspicious", date_from="2026-02-01").json()) == []


def test_a_closed_case_shows_its_outcome(client, analyst, flagged):
    patch = client.patch(
        f"{API}/alerts/{flagged['alert']['id']}",
        json={"status": "resolved", "outcome": "duplicate_entry"},
        headers=analyst,
    )
    assert patch.status_code == 200, patch.text
    report = get(client, analyst, "suspicious").json()
    row = rows_of(report)[0]
    assert row["status"] == "Resolved" and row["outcome"] == "Duplicate entry"
    assert row["closed_on"] is not None
    assert figures(report)["Still open or in review"] == 0


# ---------- export ----------


def parse(response) -> list[list[str]]:
    assert response.headers["content-type"].startswith("text/csv")
    body = response.content.decode("utf-8")
    assert body.startswith("\ufeff")
    return list(csv.reader(io.StringIO(body.removeprefix("\ufeff"))))


def test_export_is_a_plain_table_with_a_file_name(client, analyst, books, company):
    response = client.get(f"{API}/reports/sales/export", headers=analyst)
    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"] == (
        f'attachment; filename="sales_{company.code}_2026-03-01.csv"'
    )
    assert response.headers["cache-control"] == "no-store"
    rows = parse(response)
    assert rows[0][:5] == ["Reference", "Invoice number", "Customer code", "Customer", "Date"]
    assert [r[1] for r in rows[1:]] == ["INV-1", "INV-2"]  # all rows, not one page
    assert rows[1][9] == "1180.00" and rows[1][11] == "780.00"


def test_export_follows_the_filters_and_ignores_paging(client, analyst, books):
    response = client.get(
        f"{API}/reports/sales/export",
        headers=analyst,
        params={"overdue": True, "page": 2, "page_size": 1},
    )
    assert [r[1] for r in parse(response)[1:]] == ["INV-1"]


def test_summary_export_is_written_as_titled_blocks(client, analyst, books):
    rows = parse(client.get(f"{API}/reports/financial-summary/export", headers=analyst))
    flat = [row[0] for row in rows if row]
    assert flat[0] == "Financial summary"
    for title in ("Month by month", "Receivables by age", "Top customers", "Top suppliers"):
        assert title in flat
    assert ["Sales", "2360.00"] in rows


def test_export_never_carries_a_formula(client, analyst):
    """Names, numbers and reasons are typed by people: a cell may not start a formula."""
    evil = client.post(
        f"{API}/parties",
        headers=analyst,
        json={"party_type": "customer", "code": "EVIL", "name": '=HYPERLINK("http://x","go")'},
    )
    assert evil.status_code == 201, evil.text
    make_invoice(client, analyst, evil.json()["id"], invoice_number="@SUM(A1)")
    make_invoice(
        client, analyst, evil.json()["id"], invoice_number="-2+3", invoice_date="2026-03-02"
    )
    rows = parse(client.get(f"{API}/reports/sales/export", headers=analyst))
    assert len(rows) == 3
    for row in rows[1:]:
        assert row[3] == '\'=HYPERLINK("http://x","go")'
    assert {row[1] for row in rows[1:]} == {"'@SUM(A1)", "'-2+3"}
    for row in rows:  # no cell of the whole file starts a formula
        assert not any(cell.startswith(("=", "+", "-", "@")) for cell in row), row


def test_safe_text():
    assert report_export.safe_text("=1+1") == "'=1+1"
    assert report_export.safe_text("+1") == "'+1"
    assert report_export.safe_text("-1") == "'-1"
    assert report_export.safe_text("@x") == "'@x"
    assert report_export.safe_text("\t=1") == "'\t=1"
    assert report_export.safe_text("Plain") == "Plain"
    assert report_export.safe_text("a=b") == "a=b"
    assert report_export.safe_text(None) == ""


def test_money_columns_are_not_altered():
    """Only text cells are escaped: a negative amount stays a number."""
    column = ReportColumn(key="m", label="M", kind="money")
    section = ReportSection(title="T", columns=[column], rows=[["-5.00"]], total_rows=1)
    report = Report(
        name="sales", title="T", company="=Co", as_of=TODAY, filters=[], figures=[],
        sections=[section], notes=[], page=1, page_size=25,
    )  # fmt: skip
    assert report_export.to_csv(report).decode("utf-8-sig") == "M\r\n-5.00\r\n"


def test_file_name_is_safe():
    report = Report(
        name="sales", title="T", company="C", as_of=TODAY, filters=[], figures=[],
        sections=[], notes=[], page=1, page_size=1,
    )  # fmt: skip
    assert report_export.file_name(report, 'A"/\\..B') == "sales_AB_2026-03-01.csv"
    assert report_export.file_name(report, "///") == "sales_company_2026-03-01.csv"


def test_a_report_too_long_to_export_is_refused_but_can_still_be_read(
    client, analyst, books, monkeypatch
):
    monkeypatch.setattr(service, "MAX_EXPORT_ROWS", 1)
    refused = client.get(f"{API}/reports/sales/export", headers=analyst)
    assert refused.status_code == 422 and "Narrow" in refused.json()["detail"]
    assert get(client, analyst, "sales").status_code == 200
    assert client.get(f"{API}/reports/sales/export?party_id=0", headers=analyst).status_code == 422


def test_exports_are_audited(client, db: Session, analyst, books, company):
    client.get(f"{API}/reports/sales/export", headers=analyst, params={"overdue": True})
    events = list(
        db.scalars(
            select(AuditEvent).where(
                AuditEvent.company_id == company.id, AuditEvent.action == "report.exported"
            )
        )
    )
    assert len(events) == 1
    event = events[0]
    assert event.user_id is not None and event.entity_type == "report"
    assert event.details["report"] == "sales" and event.details["rows"] == 1
    assert event.details["filters"] == {"Overdue": "overdue only"}
    # reading a report is not an export and leaves no event
    get(client, analyst, "sales")
    assert db.scalar(select(AuditEvent).where(AuditEvent.id > event.id)) is None


def test_exports_are_limited_per_user(client, analyst, headers_for, books):
    for _ in range(20):
        assert client.get(f"{API}/reports/sales/export", headers=analyst).status_code == 200
    blocked = client.get(f"{API}/reports/sales/export", headers=analyst)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) >= 1
    assert get(client, analyst, "sales").status_code == 200  # reading is not limited
    other = headers_for("viewer")  # another user is not affected
    assert client.get(f"{API}/reports/sales/export", headers=other).status_code == 200


def test_a_viewer_may_read_and_export(client, headers_for, books):
    viewer = headers_for("viewer")
    assert get(client, viewer, "sales").status_code == 200
    assert client.get(f"{API}/reports/financial-summary/export", headers=viewer).status_code == 200


# ---------- Excel ----------


def workbook(response):
    from openpyxl import load_workbook

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == report_export.XLSX_TYPE
    return load_workbook(io.BytesIO(response.content))


def test_excel_export_has_an_overview_and_typed_cells(client, analyst, books, company):
    response = client.get(f"{API}/reports/sales/export", headers=analyst, params={"format": "xlsx"})
    assert response.headers["content-disposition"] == (
        f'attachment; filename="sales_{company.code}_2026-03-01.xlsx"'
    )
    book = workbook(response)
    assert book.sheetnames == ["Overview", "Sales register"]
    overview = {row[0].value: row[1].value for row in book["Overview"].iter_rows() if row[0].value}
    assert overview["Invoices"] == 2 and float(overview["Total"]) == 2360.0
    sheet = book["Sales register"]
    header = [c.value for c in sheet[1]]
    assert header[:3] == ["Reference", "Invoice number", "Customer code"]
    first = {name: cell for name, cell in zip(header, sheet[2], strict=True)}
    assert first["Invoice number"].value == "INV-1"
    assert float(first["Total"].value) == 1180.0 and first["Total"].number_format == "#,##0.00"
    assert float(first["Balance"].value) == 780.0  # a number, so a column can be summed
    assert first["Date"].value.date() == date(2026, 1, 10)
    assert first["Date"].number_format == "yyyy-mm-dd"
    assert first["Days overdue"].value == 20 and isinstance(first["Days overdue"].value, int)
    assert sheet.freeze_panes == "A2" and sheet.auto_filter.ref
    assert sheet.max_row == 3  # header and two invoices: all rows, not a page


def test_excel_summary_has_a_sheet_per_table(client, analyst, books):
    book = workbook(
        client.get(
            f"{API}/reports/financial-summary/export", headers=analyst, params={"format": "xlsx"}
        )
    )
    assert book.sheetnames == [
        "Overview", "Month by month", "Receivables by age", "Payables by age",
        "Top customers", "Top suppliers",
    ]  # fmt: skip
    months = book["Month by month"]
    assert [c.value for c in months[2]][0] == "2026-01"
    assert float(months[2][1].value) == 1180.0


def test_excel_never_holds_a_formula(client, analyst):
    evil = client.post(
        f"{API}/parties",
        headers=analyst,
        json={"party_type": "customer", "code": "EVIL", "name": '=HYPERLINK("http://x","go")'},
    ).json()
    make_invoice(client, analyst, evil["id"], invoice_number="@SUM(A1)")
    make_invoice(client, analyst, evil["id"], invoice_number="=1+1", invoice_date="2026-03-02")
    response = client.get(f"{API}/reports/sales/export", headers=analyst, params={"format": "xlsx"})
    book = workbook(response)
    seen = 0
    for sheet in book:
        for row in sheet.iter_rows():
            for cell in row:
                assert cell.data_type != "f", (sheet.title, cell.coordinate, cell.value)
                if isinstance(cell.value, str):
                    assert not cell.value.startswith(("=", "+", "-", "@")), cell.value
                    seen += 1
    assert seen > 5
    sheet = book["Sales register"]
    names = {sheet.cell(row=r, column=4).value for r in (2, 3)}
    assert names == {'\'=HYPERLINK("http://x","go")'}
    assert {sheet.cell(row=r, column=2).value for r in (2, 3)} == {"'@SUM(A1)", "'=1+1"}
    # the file itself holds no formula element at all
    import zipfile

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        for name in archive.namelist():
            if name.startswith("xl/worksheets/"):
                assert b"<f>" not in archive.read(name), name


def test_excel_names_and_limits(client, analyst, books, monkeypatch):
    assert client.get(
        f"{API}/reports/sales/export", headers=analyst, params={"format": "pdf"}
    ).status_code == 422
    monkeypatch.setattr(service, "MAX_EXPORT_ROWS", 1)
    refused = client.get(f"{API}/reports/sales/export", headers=analyst, params={"format": "xlsx"})
    assert refused.status_code == 422


def test_sheet_names_are_valid_and_unique():
    taken: set[str] = set()
    first = report_export._sheet_name("Top: customers/suppliers?", taken)
    assert first == "Top  customers suppliers"
    assert report_export._sheet_name("Top: customers/suppliers?", taken).endswith(" 2")
    long = report_export._sheet_name("x" * 80, taken)
    assert len(long) == 31


def test_excel_export_is_audited_with_its_format(client, db: Session, analyst, books, company):
    client.get(f"{API}/reports/purchases/export", headers=analyst, params={"format": "xlsx"})
    event = db.scalar(
        select(AuditEvent).where(
            AuditEvent.company_id == company.id, AuditEvent.action == "report.exported"
        )
    )
    assert event.details["format"] == "xlsx" and event.details["report"] == "purchases"
