import io
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.importers import table
from app.importers.cells import Row
from app.importers.columns import INVOICE_COLUMNS, PARTY_COLUMNS, PAYMENT_COLUMNS
from app.importers.table import FileError, SourceRow, read_table
from app.models import BankTransaction, Invoice, Party, Payment
from scripts.generate_data import generate, write

URL = "/api/v1/imports"
SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"

PARTIES_CSV = """party_type,code,name,tax_id,email,phone
customer,C1,Acme Traders,,,
supplier,S1,Bharat Cables Ltd,,,
"""


@pytest.fixture
def writer(headers_for) -> dict[str, str]:
    return headers_for("analyst")


def upload(client, headers, entity, content, name=None, skip_invalid=False):
    if isinstance(content, str):
        content = content.encode()
    name = name or f"{entity}.csv"
    return client.post(
        f"{URL}/{entity}",
        files={"file": (name, content)},
        data={"skip_invalid": str(skip_invalid).lower()},
        headers=headers,
    )


def imported(client, headers, entity, content, **kwargs) -> dict:
    response = upload(client, headers, entity, content, **kwargs)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "completed", body["errors"]
    return body


def csv_of(columns: list[str], *rows: str) -> str:
    return "\n".join([",".join(columns), *rows]) + "\n"


# ---------- cell parsing ----------


def row_of(**values) -> Row:
    return Row(SourceRow(2, values))


@pytest.mark.parametrize(
    "value",
    ["2026-03-05", "05-03-2026", "05/03/2026", "05.03.2026", datetime(2026, 3, 5, 0, 0)],
)
def test_dates_in_common_formats(value):
    row = row_of(d=value)
    assert row.date("d") == date(2026, 3, 5) and row.ok


@pytest.mark.parametrize("value", ["2026-13-01", "03/05/26", "yesterday"])
def test_bad_dates_are_reported(value):
    row = row_of(d=value)
    assert row.date("d") is None
    assert "is not a date" in row.errors[0].message


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1,00,000.50", Decimal("100000.50")),
        ("₹ 2,400", Decimal("2400.00")),
        ("Rs. 99.9", Decimal("99.90")),
        (1250.0, Decimal("1250.00")),
        (0.1 + 0.2, Decimal("0.30")),  # float noise from an Excel formula
    ],
)
def test_amounts_are_cleaned(value, expected):
    row = row_of(a=value)
    assert row.decimal("a", 2) == expected and row.ok


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("12.345", "more than 2 decimal places"),
        ("abc", "is not a number"),
        ("NaN", "is not a number"),
        ("1e40", "is too large"),
        ("-5", "greater than 0"),
        ("", "is required"),
    ],
)
def test_bad_amounts_are_reported(value, message):
    row = row_of(a=value)
    assert row.decimal("a", 2, positive=True) is None
    assert message in row.errors[0].message


# ---------- reading files ----------


def test_rows_are_numbered_as_in_excel_and_blank_rows_skipped():
    content = b"name,code,extra\nA,1,x\n,,\nB,2,y\n"
    rows = read_table("f.csv", content, ["code", "name"])
    assert [(r.number, r.values) for r in rows] == [
        (2, {"code": "1", "name": "A"}),
        (4, {"code": "2", "name": "B"}),
    ]


def test_headers_ignore_case_spaces_and_a_byte_order_mark():
    rows = read_table("f.csv", "﻿Party Type , CODE\nx,y\n".encode(), ["party_type", "code"])
    assert rows[0].values == {"party_type": "x", "code": "y"}


def test_old_excel_csv_encoding_is_read():
    rows = read_table("f.csv", "name\nCafé\n".encode("cp1252"), ["name"])
    assert rows[0].values["name"] == "Café"


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("f.txt", b"a\n1\n", "Upload a .csv or .xlsx file"),
        ("f.csv", b"", "empty"),
        ("f.csv", b"a,b\n", "no data rows"),
        ("f.csv", b"a\n1\n", "Missing columns: b"),
        ("f.csv", b"a,b,A\n1,2,3\n", "more than once: a"),
        ("f.csv", b"a,b\n\x00\x01,2\n", "does not look like a CSV"),
        ("f.xlsx", b"not a zip", "valid .xlsx"),
    ],
)
def test_unreadable_files_are_rejected(name, content, message):
    with pytest.raises(FileError, match=message):
        read_table(name, content, ["a", "b"])


def test_row_limit(monkeypatch):
    monkeypatch.setattr(table, "MAX_ROWS", 2)
    with pytest.raises(FileError, match="more than 2 rows"):
        read_table("f.csv", b"a\n1\n2\n3\n", ["a"])


# ---------- the API ----------


def test_templates_have_the_expected_columns(client: TestClient, headers_for):
    viewer = headers_for("viewer")
    response = client.get(f"{URL}/templates/invoices", headers=viewer)
    assert response.status_code == 200
    assert 'filename="invoices_template.csv"' in response.headers["content-disposition"]
    assert response.text.lstrip("﻿").strip() == ",".join(INVOICE_COLUMNS)

    response = client.get(f"{URL}/templates/payments", params={"format": "xlsx"}, headers=viewer)
    sheet = load_workbook(io.BytesIO(response.content)).active
    assert [cell.value for cell in sheet[1]] == PAYMENT_COLUMNS


def test_only_writers_can_import(client: TestClient, headers_for):
    assert upload(client, {}, "parties", PARTIES_CSV).status_code == 401
    assert upload(client, headers_for("viewer"), "parties", PARTIES_CSV).status_code == 403


def test_parties_import_and_the_same_file_is_refused_twice(client: TestClient, writer, db: Session):
    body = imported(client, writer, "parties", PARTIES_CSV)
    assert (body["rows_total"], body["rows_imported"], body["errors"]) == (2, 2, [])
    assert db.scalar(select(Party).where(Party.code == "S1")).name_normalized == "bharat cables ltd"

    again = upload(client, writer, "parties", PARTIES_CSV, name="renamed.csv")
    assert again.status_code == 409
    assert "already imported" in again.json()["detail"]


def test_party_errors_are_explained(client: TestClient, writer):
    imported(client, writer, "parties", PARTIES_CSV)
    content = csv_of(
        PARTY_COLUMNS,
        "customer,C1,Exists Already,,,",
        "vendor,C2,Bad Type,,,",
        "customer,C 3,Bad Code,,,",
        "customer,C4,,,,",
        "customer,C5,Bad Email,,nope,",
        "customer,C6,First,,,",
        "customer,c6,Repeated,,,",
    )
    body = upload(client, writer, "parties", content).json()
    errors = {(e["row"], e["column"]): e["message"] for e in body["errors"]}
    assert errors == {
        (2, "code"): "C1 already exists",
        (3, "party_type"): "must be customer or supplier",
        (4, "code"): "use up to 32 letters, digits, - or _, starting with a letter or digit",
        (5, "name"): "is required",
        (6, "email"): "is not a valid email address",
        (8, "code"): "C6 is also on row 7",
    }
    assert body["status"] == "failed" and body["rows_imported"] == 0


def test_sample_with_errors_imports_nothing_by_default(client: TestClient, writer, db: Session):
    imported(client, writer, "parties", (SAMPLES / "parties_sample.csv").read_bytes())
    sample = (SAMPLES / "invoices_with_errors.csv").read_bytes()

    body = upload(client, writer, "invoices", sample).json()
    assert body["status"] == "failed"
    assert (body["rows_total"], body["rows_imported"], body["rows_failed"]) == (13, 0, 13)
    assert {e["row"] for e in body["errors"]} == {6, 7, 8, 9, 10, 11, 12, 13, 14}
    assert db.scalar(select(func.count(Invoice.id))) == 0

    # a failed file may be uploaded again
    assert upload(client, writer, "invoices", sample).status_code == 201


def test_sample_with_errors_can_import_only_the_valid_invoices(
    client: TestClient, writer, db: Session
):
    imported(client, writer, "parties", (SAMPLES / "parties_sample.csv").read_bytes())
    sample = (SAMPLES / "invoices_with_errors.csv").read_bytes()

    body = upload(client, writer, "invoices", sample, skip_invalid=True).json()
    assert body["status"] == "completed_with_errors"
    assert (body["rows_imported"], body["rows_failed"]) == (4, 9)

    invoices = {i.invoice_number: i for i in db.scalars(select(Invoice))}
    assert set(invoices) == {"DEMO/0001", "DEMO/0002", "DCI-7781"}
    two_lines = invoices["DEMO/0001"]
    # 20 x 650 + 100 x 85 = 21,500; 5% discount = 1,075; 18% tax on 20,425 = 3,676.50
    assert (two_lines.subtotal, two_lines.discount_amount) == (Decimal("21500"), Decimal("1075"))
    assert (two_lines.tax_amount, two_lines.total) == (Decimal("3676.50"), Decimal("24101.50"))
    assert [item.item_key for item in two_lines.items] == [
        "led panel light 18w",
        "modular switch 6a",
    ]
    assert invoices["DEMO/0002"].invoice_date == date(2026, 10, 5)
    assert invoices["DEMO/0002"].total == Decimal("33984.00")  # "2,400.00" x 12 + 18%
    assert invoices["DCI-7781"].invoice_number_normalized == "DCI7781"
    assert all(i.import_batch_id == body["id"] for i in invoices.values())


def invoice_rows(*rows: tuple) -> str:
    return csv_of(INVOICE_COLUMNS, *(",".join(map(str, r)) for r in rows))


def test_payments_settle_invoices_and_duplicates_are_kept_unallocated(
    client: TestClient, writer, db: Session
):
    imported(client, writer, "parties", PARTIES_CSV)
    imported(
        client, writer, "invoices",
        invoice_rows(
            ("purchase", "S1", "B-001", "2026-01-05", "2026-02-04", 0, "Wire", 10, "100.00", 0),
            ("purchase", "S1", "B-002", "2026-01-20", "2026-02-19", 0, "Wire", 5, "100.00", 0),
        ),
    )  # fmt: skip
    payments = csv_of(
        PAYMENT_COLUMNS,
        "out,S1,2026-02-01,600.00,NEFT,N1,b 001",  # part of B-001, number typed differently
        "out,S1,2026-02-10,400.00,bank,N2,B-001",  # rest of B-001
        "out,S1,2026-02-11,400.00,bank,N2,B-001",  # duplicate: nothing left to settle
        "out,S1,2026-02-15,500.00,cheque,CHQ1,B-002",
        "out,S1,2026-02-16,50.00,upi,U1,",  # not for a specific invoice
    )
    body = imported(client, writer, "payments", payments)
    assert body["rows_imported"] == 5

    first, second = db.scalars(select(Invoice).order_by(Invoice.invoice_date)).all()
    db.refresh(first)
    assert (first.amount_paid, first.status) == (Decimal("1000.00"), "paid")
    assert (second.amount_paid, second.status) == (Decimal("500.00"), "paid")
    unallocated = db.scalars(select(Payment).where(~Payment.allocations.any())).all()
    assert sorted(p.external_reference for p in unallocated) == ["N2", "U1"]
    assert db.scalar(select(Payment).where(Payment.external_reference == "N1")).method == "bank"


def test_payment_errors_are_explained(client: TestClient, writer):
    imported(client, writer, "parties", PARTIES_CSV)
    imported(
        client, writer, "invoices",
        invoice_rows(("sales", "C1", "INV-1", "2026-01-05", "2026-02-04", 18, "Fan", 1, "100", 0)),
    )  # fmt: skip
    payments = csv_of(
        PAYMENT_COLUMNS,
        "in,C1,2026-02-01,50.00,bank,R1,INV-9",
        "out,C1,2026-02-01,50.00,bank,R2,",
        "in,C1,2026-02-01,50.00,barter,R3,",
        "out,S1,2026-02-01,50.00,bank,R4,INV-1",
    )
    body = upload(client, writer, "payments", payments).json()
    errors = {(e["row"], e["column"]): e["message"] for e in body["errors"]}
    assert errors == {
        (2, "invoice_number"): "C1 has no sales invoice numbered INV-9",
        (3, "party_code"): "C1 is a customer, not a supplier",
        (4, "method"): "'barter' is not one of: bank, upi, cash, cheque, card",
        (5, "invoice_number"): "S1 has no purchase invoice numbered INV-1",
    }


def test_excel_files_with_real_dates_and_numbers(client: TestClient, writer, db: Session):
    imported(client, writer, "parties", PARTIES_CSV)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(INVOICE_COLUMNS)
    sheet.append(
        ["sales", "C1", 1001, datetime(2026, 4, 1), datetime(2026, 5, 1), 18, "Fan", 2, 99.5, 0]
    )
    data = io.BytesIO()
    workbook.save(data)

    imported(client, writer, "invoices", data.getvalue(), name="march.xlsx")
    invoice = db.scalar(select(Invoice))
    assert invoice.invoice_number == "1001"  # not "1001.0"
    assert invoice.invoice_date == date(2026, 4, 1)
    assert invoice.total == Decimal("234.82")  # 199.00 + 18%


def test_bank_transactions(client: TestClient, writer, db: Session):
    content = "txn_date,description,external_reference,amount,direction\n"
    content += "2026-03-01,NEFT/N1/ACME,N1,1500.00,in\n2026-03-31,BANK CHARGES,,118.00,out\n"
    imported(client, writer, "bank-transactions", content)
    rows = db.scalars(select(BankTransaction).order_by(BankTransaction.txn_date)).all()
    assert [(r.amount, r.direction, r.external_reference) for r in rows] == [
        (Decimal("1500.00"), "in", "N1"),
        (Decimal("118.00"), "out", None),
    ]


def test_unreadable_file_is_recorded_as_a_failed_import(client: TestClient, writer):
    body = upload(client, writer, "parties", "code,name\nC1,A\n").json()
    assert body["status"] == "failed" and body["rows_total"] == 0
    assert body["errors"][0]["row"] is None
    assert body["errors"][0]["message"].startswith("Missing columns: party_type, tax_id")


def test_file_over_5_mb_is_refused(client: TestClient, writer):
    response = upload(client, writer, "parties", b"x" * (5 * 1024 * 1024 + 1))
    assert response.status_code == 413


def test_history_and_details(client: TestClient, writer, headers_for):
    first = imported(client, writer, "parties", PARTIES_CSV)
    second = upload(client, writer, "invoices", "nonsense").json()
    viewer = headers_for("viewer")

    history = client.get(URL, headers=viewer).json()
    assert [item["id"] for item in history["items"]] == [second["id"], first["id"]]
    assert "errors" not in history["items"][0]
    only_parties = client.get(URL, params={"entity": "parties"}, headers=viewer).json()
    assert [item["id"] for item in only_parties["items"]] == [first["id"]]

    detail = client.get(f"{URL}/{second['id']}", headers=viewer).json()
    assert detail["errors"][0]["message"].startswith("Missing columns")
    assert client.get(f"{URL}/999999999", headers=viewer).status_code == 404


def test_the_generated_data_set_imports_without_errors(
    client: TestClient, writer, db: Session, tmp_path
):
    data = generate(seed=3)
    write(data, tmp_path)
    for entity, name in [
        ("parties", "parties"),
        ("invoices", "invoices"),
        ("payments", "payments"),
        ("bank-transactions", "bank_transactions"),
    ]:
        imported(client, writer, entity, (tmp_path / f"{name}.csv").read_bytes())

    assert db.scalar(select(func.count(Invoice.id))) == len(data.invoices)
    assert db.scalar(select(func.sum(Invoice.total))) == sum(i.total for i in data.invoices)
    assert db.scalar(select(func.count(Payment.id))) == len(data.payments)
    # a payment with nothing left to settle is kept unallocated; every such payment is a planted
    # one: an injected duplicate (which can still settle an unpaid duplicate invoice, so not all
    # are), or a burst or near-limit payment, which name no invoice
    planted = {
        (label.record.external_reference, label.record.payment_date)
        for label in data.labels
        if hasattr(label.record, "payment_date")
    }
    # a duplicate that overpays an invoice leaves its last real instalment nothing to settle
    overpaid = {
        (label.record.party.code, label.record.invoice_number)
        for label in data.labels
        if label.anomaly_type.startswith("dup_payment")
    }
    planted |= {
        (p.external_reference, p.payment_date)
        for p in data.payments
        if (p.party.code, p.invoice_number) in overpaid
    }
    duplicates = {
        (label.record.external_reference, label.record.payment_date)
        for label in data.labels
        if label.anomaly_type.startswith("dup_payment")
    }
    unallocated = {
        (p.external_reference, p.payment_date)
        for p in db.scalars(select(Payment).where(~Payment.allocations.any()))
    }
    assert unallocated <= planted
    assert len(unallocated) >= len(duplicates) - 3
