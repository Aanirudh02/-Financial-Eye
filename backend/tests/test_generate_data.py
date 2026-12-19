"""Generated data must be valid, repeatable, and contain the anomalies its answer key lists."""

import csv
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

import pytest

from app.importers.columns import (
    BANK_TRANSACTION_COLUMNS,
    INVOICE_COLUMNS,
    PARTY_COLUMNS,
    PAYMENT_COLUMNS,
)
from app.services.normalize import normalize_invoice_number
from scripts.generate_data import (
    ANOMALY_COUNTS,
    SIZES,
    Dataset,
    Invoice,
    Payment,
    answer_key_rows,
    company_plan,
    generate,
    invoice_rows,
    payment_rows,
    robust_z,
    write,
)


@pytest.fixture(scope="module")
def data() -> Dataset:
    return generate(seed=42)


def labels_of(data: Dataset, anomaly_type: str):
    found = [label for label in data.labels if label.anomaly_type == anomaly_type]
    assert found, f"no {anomaly_type} injected"
    return found


def test_same_seed_gives_identical_files():
    first, second = generate(seed=5), generate(seed=5)
    assert invoice_rows(first) == invoice_rows(second)
    assert payment_rows(first) == payment_rows(second)
    assert answer_key_rows(first) == answer_key_rows(second)
    assert invoice_rows(generate(seed=6)) != invoice_rows(first)


def test_volumes_match_the_plan(data: Dataset):
    customers = [p for p in data.parties if p.party_type == "customer"]
    assert len(customers) == 40
    assert 25 <= len(data.parties) - len(customers) <= 40  # incl. suppliers planted as related
    assert 2700 <= len(data.invoices) <= 3600
    assert 2300 <= len(data.payments) <= 3600
    sales = sum(i.total for i in data.invoices if i.invoice_type == "sales")
    purchases = sum(i.total for i in data.invoices if i.invoice_type == "purchase")
    assert (
        Decimal("0.4") < purchases / sales < Decimal("0.95")
    )  # a business that trades at a margin


def test_invoices_are_valid(data: Dataset):
    codes = {p.code: p for p in data.parties}
    for invoice in data.invoices:
        assert codes[invoice.party.code].party_type == (
            "customer" if invoice.invoice_type == "sales" else "supplier"
        )
        assert invoice.due_date >= invoice.invoice_date
        assert invoice.invoice_number
        assert invoice.total > 0
        for line in invoice.lines:
            assert line.quantity > 0 and line.unit_price > 0
            assert 0 <= line.discount_pct <= 100


def test_records_can_be_told_apart(data: Dataset):
    """The answer key identifies records by these keys, so they must be unique."""
    invoice_keys = Counter(i.key for i in data.invoices)
    payment_keys = Counter(p.key for p in data.payments)
    assert max(invoice_keys.values()) == 1
    assert max(payment_keys.values()) == 1


def test_payments_match_their_invoices(data: Dataset):
    planted = {id(label.record) for label in data.labels if isinstance(label.record, Payment)}
    duplicates = planted
    invoices = {(i.party.code, i.invoice_number): i for i in data.invoices}
    paid: dict[tuple, Decimal] = defaultdict(Decimal)
    for payment in data.payments:
        assert payment.amount > 0
        if payment.method == "cash":
            assert payment.amount <= 20000
        if payment.invoice_number is None:  # planted payments that settle nothing
            assert id(payment) in planted
            continue
        key = (payment.party.code, payment.invoice_number)
        invoice = invoices[key]
        assert payment.direction == ("in" if invoice.invoice_type == "sales" else "out")
        if id(payment) not in duplicates:
            paid[key] += payment.amount

    for key, amount in paid.items():
        assert amount <= invoices[key].total  # only injected duplicates overpay


def test_answer_key_covers_every_type_at_about_five_percent(data: Dataset):
    assert {label.anomaly_type for label in data.labels} == set(ANOMALY_COUNTS)
    records = len(data.invoices) + len(data.payments)
    assert 0.03 <= len(data.labels) / records <= 0.07
    ids = {id(r) for r in [*data.invoices, *data.payments]}
    assert all(id(label.record) in ids for label in data.labels)


def test_exact_duplicate_invoices(data: Dataset):
    for label in labels_of(data, "dup_invoice_exact"):
        copy, original = label.record, label.related
        assert isinstance(copy, Invoice) and isinstance(original, Invoice)
        assert copy.party is original.party and copy.invoice_type == original.invoice_type
        assert normalize_invoice_number(copy.invoice_number) == normalize_invoice_number(
            original.invoice_number
        )
        assert copy.total == original.total
        assert copy.invoice_date > original.invoice_date


def test_near_duplicate_invoices(data: Dataset):
    for label in labels_of(data, "dup_invoice_near"):
        copy, original = label.record, label.related
        assert copy.party is original.party and copy.total == original.total
        assert normalize_invoice_number(copy.invoice_number) != normalize_invoice_number(
            original.invoice_number
        )
        assert timedelta(0) < copy.invoice_date - original.invoice_date <= timedelta(days=7)


def test_duplicate_payments(data: Dataset):
    for label in labels_of(data, "dup_payment_ref"):
        copy, original = label.record, label.related
        assert copy.external_reference == original.external_reference
        assert copy.amount == original.amount and copy.payment_date > original.payment_date
    for label in labels_of(data, "dup_payment_near"):
        copy, original = label.record, label.related
        assert copy.external_reference != original.external_reference
        assert copy.party is original.party and copy.direction == original.direction
        assert copy.amount == original.amount
        assert timedelta(0) <= copy.payment_date - original.payment_date <= timedelta(days=3)


def test_amount_outliers_stand_out_from_the_party_history(data: Dataset):
    for label in labels_of(data, "amount_outlier"):
        invoice = label.record
        earlier = [
            float(i.total)
            for i in data.invoices
            if i.party is invoice.party and i.invoice_date < invoice.invoice_date
        ]
        assert len(earlier) >= 8
        assert robust_z(float(invoice.total), earlier) > 3.5


def test_bursts_are_far_above_the_usual_rate(data: Dataset):
    by_party = defaultdict(list)
    for label in labels_of(data, "freq_burst"):
        by_party[label.record.party.code].append(label.record.invoice_date)
    for dates in by_party.values():
        assert len(dates) >= 6
        assert max(dates) - min(dates) <= timedelta(days=6)


def test_new_parties_have_little_history_and_large_amounts(data: Dataset):
    purchase_totals = sorted(float(i.total) for i in data.invoices if i.invoice_type == "purchase")
    p95 = purchase_totals[int(len(purchase_totals) * 0.95)]
    for label in labels_of(data, "new_party_large"):
        history = [i for i in data.invoices if i.party is label.record.party]
        assert len(history) <= 2
        assert float(label.record.total) > p95


def test_unusual_discounts_and_prices(data: Dataset):
    for label in labels_of(data, "discount_unusual"):
        assert all(line.discount_pct >= 30 for line in label.record.lines)
        assert label.record.party.discount_pct <= 5

    for label in labels_of(data, "price_variation"):
        invoice = label.record
        prices = defaultdict(list)
        for other in data.invoices:
            if other.invoice_type == invoice.invoice_type and other is not invoice:
                for line in other.lines:
                    prices[line.description].append(float(line.unit_price))
        deviations = [
            abs(
                float(line.unit_price)
                / sorted(prices[line.description])[len(prices[line.description]) // 2]
                - 1
            )
            for line in invoice.lines
        ]
        assert max(deviations) > 0.3


# ---------- Phase 8 patterns ----------


def test_near_limit_records_sit_just_under_the_limit(data: Dataset):
    limit = Decimal(data.settings["approval_limits"]["purchase"])
    out_limit = Decimal(data.settings["approval_limits"]["out"])
    assert limit == out_limit
    for label in labels_of(data, "near_approval_limit"):
        record = label.record
        amount = record.total if isinstance(record, Invoice) else record.amount
        assert limit * Decimal("0.95") <= amount < limit
        if isinstance(record, Invoice):
            assert record.invoice_type == "purchase"
        else:
            assert record.direction == "out"


def test_supplier_price_high_lines_are_dearer_than_other_suppliers(data: Dataset):
    for label in labels_of(data, "supplier_price_high"):
        invoice = label.record
        assert invoice.invoice_type == "purchase"
        excess = []
        for line in invoice.lines:
            others = sorted(
                float(other_line.unit_price)
                for other in data.invoices
                if other.invoice_type == "purchase" and other.party is not invoice.party
                for other_line in other.lines
                if other_line.description == line.description
            )
            if len(others) >= 3:
                excess.append(float(line.unit_price) / others[len(others) // 2] - 1)
        assert excess and max(excess) > 0.25, label.detail
    parties = {label.record.party.code for label in data.labels
               if label.anomaly_type == "supplier_price_high"}  # fmt: skip
    assert len(parties) >= 2


def test_related_parties_share_an_identifier_with_another_party(data: Dataset):
    def digits(text):
        return "".join(c for c in (text or "") if c.isdigit())[-10:]

    for label in labels_of(data, "related_party"):
        party = label.record.party
        others = [p for p in data.parties if p is not party]
        assert any(
            (p.tax_id and party.tax_id and p.tax_id.lower() == party.tax_id.lower())
            or (digits(p.phone) and digits(p.phone) == digits(party.phone))
            or (p.email and party.email and p.email.lower() == party.email.lower())
            or p.name.split()[:2] == party.name.split()[:2]
            for p in others
        ), label.detail


def test_payment_bursts_are_many_payments_to_one_supplier_in_a_week(data: Dataset):
    by_party = defaultdict(list)
    for label in labels_of(data, "payment_burst"):
        assert label.record.direction == "out"
        by_party[label.record.party.code].append(label.record.payment_date)
    for dates in by_party.values():
        assert len(dates) >= 7
        assert max(dates) - min(dates) <= timedelta(days=6)


def test_purchase_unusual_records_are_purchases_of_long_standing_suppliers(data: Dataset):
    for label in labels_of(data, "purchase_unusual"):
        invoice = label.record
        assert invoice.invoice_type == "purchase"
        history = [
            i for i in data.invoices
            if i.party is invoice.party and i.invoice_date < invoice.invoice_date
        ]  # fmt: skip
        assert len(history) >= 6


def test_behaviour_shifts_come_in_runs_by_one_party(data: Dataset):
    by_party = defaultdict(list)
    for label in labels_of(data, "behaviour_shift"):
        by_party[label.record.party.code].append(label.record)
    assert len(by_party) >= 3
    for records in by_party.values():
        assert len(records) >= 3


def test_written_files_have_template_columns_and_a_separate_answer_key(tmp_path, data: Dataset):
    write(data, tmp_path, xlsx=True)
    expected = {
        "parties": PARTY_COLUMNS,
        "invoices": INVOICE_COLUMNS,
        "payments": PAYMENT_COLUMNS,
        "bank_transactions": BANK_TRANSACTION_COLUMNS,
    }
    for name, columns in expected.items():
        with (tmp_path / f"{name}.csv").open(encoding="utf-8") as file:
            assert next(csv.reader(file)) == columns
        assert (tmp_path / f"{name}.xlsx").exists()
    assert not (tmp_path / "answer_key.csv").exists()
    with (tmp_path / "evaluation" / "answer_key.csv").open(encoding="utf-8") as file:
        assert sum(1 for _ in file) == len(data.labels) + 1


# ---------- company sizes (--companies N) ----------


@pytest.mark.parametrize("seed", [42, 43, 7])
def test_a_tiny_company_has_under_200_records(seed):
    data = generate(seed=seed, size="tiny")
    assert len(data.invoices) + len(data.payments) < 200
    planted = Counter(label.anomaly_type for label in data.labels)
    assert planted == Counter({k: v for k, v in SIZES["tiny"].anomalies.items() if v})


def test_sizes_differ_and_large_is_the_original():
    records = {
        size: len(d.invoices) + len(d.payments)
        for size, d in ((s, generate(seed=43, size=s)) for s in ("large", "medium", "tiny"))
    }
    assert records["large"] > records["medium"] > records["tiny"]
    assert invoice_rows(generate(seed=5, size="large")) == invoice_rows(generate(seed=5))


def test_company_plan():
    assert [size for _, _, size in company_plan(3)] == ["large", "medium", "tiny"]
    plan = company_plan(6)
    assert len({code for code, _, _ in plan}) == 6 and plan[-1][2] == "medium"
