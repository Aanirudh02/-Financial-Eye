"""The Phase 8 rules on hand-made frames: what each flags, what it leaves alone, and why."""

from datetime import date, timedelta

import numpy as np
import pandas as pd

from app.ml import patterns
from app.ml.frames import Frames
from app.ml.params import RuleParams
from app.ml.stats import bursts

START = date(2025, 1, 1)
PARAMS = RuleParams()


def day(n: int) -> pd.Timestamp:
    return pd.Timestamp(START + timedelta(days=n))


def frames(invoices=(), payments=(), items=(), parties=(), limits=None) -> Frames:
    inv = pd.DataFrame(list(invoices))
    if not inv.empty:
        inv["ref_code"] = [f"PI-{i}" for i in inv["id"]]
        inv["total_paise"] = (inv["total"] * 100).round().astype("int64")
        inv["invoice_date"] = pd.to_datetime(inv["invoice_date"])
        inv["due_date"] = pd.to_datetime(inv["due_date"])
        inv = inv.sort_values(["invoice_date", "id"]).reset_index(drop=True)
    pay = pd.DataFrame(list(payments))
    if not pay.empty:
        pay["ref_code"] = [f"PAY-{i}" for i in pay["id"]]
        pay["amount_paise"] = (pay["amount"] * 100).round().astype("int64")
        pay["payment_date"] = pd.to_datetime(pay["payment_date"])
        pay = pay.sort_values(["payment_date", "id"]).reset_index(drop=True)
    itm = pd.DataFrame(list(items))
    if not itm.empty:
        itm["invoice_date"] = pd.to_datetime(itm["invoice_date"])
    par = pd.DataFrame(list(parties))
    return Frames(inv, itm, pay, par, limits or {})


def invoice(i, n, total, party=1, kind="purchase", **extra):
    return {
        "id": i, "invoice_type": kind, "party_id": party, "party_code": f"P{party}",
        "invoice_date": day(n), "due_date": day(n + 30), "total": float(total), **extra,
    }  # fmt: skip


def payment(i, n, amount, party=1, direction="out", **extra):
    return {
        "id": i, "direction": direction, "party_id": party, "payment_date": day(n),
        "amount": float(amount), **extra,
    }  # fmt: skip


def line(invoice_id, n, price, item="wire", party=1, qty=1.0, kind="purchase"):
    return {
        "invoice_id": invoice_id, "description": item.title(), "item_key": item,
        "unit_price": float(price), "quantity": float(qty), "invoice_type": kind,
        "invoice_date": day(n), "party_id": party,
    }  # fmt: skip


def codes(found):
    return [(s.entity_type, s.entity_id, s.code) for s in found]


# ---------- NEAR_APPROVAL_LIMIT ----------


def test_just_below_the_limit_is_flagged_and_the_limit_itself_is_not():
    data = frames(
        [invoice(1, 0, 96_000), invoice(2, 1, 100_000), invoice(3, 2, 90_000)],
        limits={"purchase": 100_000},
    )
    found = list(patterns.near_approval_limit(data, PARAMS))
    assert codes(found) == [("invoice", 1, "NEAR_APPROVAL_LIMIT")]
    assert found[0].points == 30 and found[0].evidence["percent_below"] == 4.0


def test_no_limit_means_no_flag():
    assert list(patterns.near_approval_limit(frames([invoice(1, 0, 96_000)]), PARAMS)) == []


def test_repeated_near_limit_records_from_one_party_score_higher():
    rows = [invoice(i, i * 10, 97_000 + i * 100) for i in range(1, 4)]
    found = list(patterns.near_approval_limit(frames(rows, limits={"purchase": 100_000}), PARAMS))
    assert len(found) == 3 and {s.points for s in found} == {55}
    assert found[0].evidence["near_limit_from_party"] == 3


def test_limits_are_per_kind_and_apply_to_payments():
    data = frames(
        [invoice(1, 0, 96_000, kind="sales")],  # a sales limit was never set
        [payment(1, 0, 48_000), payment(2, 5, 48_000, direction="in")],
        limits={"out": 50_000},
    )
    assert codes(patterns.near_approval_limit(data, PARAMS)) == [
        ("payment", 1, "NEAR_APPROVAL_LIMIT")
    ]


# ---------- SUPPLIER_PRICE_HIGH ----------


def price_frames(prices: dict[int, float], lines_each=2):
    invoices, items, n = [], [], 0
    for supplier, price in prices.items():
        for k in range(lines_each):
            n += 1
            invoices.append(invoice(n, 10 * k, price, party=supplier))
            items.append(line(n, 10 * k, price, party=supplier))
    return frames(invoices, items=items)


def test_a_supplier_far_above_the_others_is_flagged():
    data = price_frames({1: 100, 2: 102, 3: 98, 4: 140})
    found = list(patterns.supplier_price_high(data, PARAMS))
    assert {s.entity_id for s in found} == {7, 8}  # the fourth supplier's two invoices
    assert found[0].evidence["excess_pct"] > 30 and found[0].evidence["other_suppliers"] == 3


def test_similar_prices_and_too_few_suppliers_are_left_alone():
    assert list(patterns.supplier_price_high(price_frames({1: 100, 2: 110, 3: 105}), PARAMS)) == []
    assert list(patterns.supplier_price_high(price_frames({1: 100, 2: 200}), PARAMS)) == []


def test_sales_lines_are_not_compared_with_purchases():
    data = price_frames({1: 100, 2: 102, 3: 98, 4: 100})
    data.items["invoice_type"] = "sales"
    assert list(patterns.supplier_price_high(data, PARAMS)) == []


# ---------- RELATED_PARTY ----------


def party(i, kind, code, name, tax=None, email=None, phone=None, related=False, note=None):
    return {
        "id": i, "party_type": kind, "code": code, "name": name,
        "name_key": name.lower().replace(",", "").replace(".", ""), "tax_id_key": tax,
        "email_key": email, "phone_key": phone, "is_related": related, "related_note": note,
    }  # fmt: skip


def test_a_customer_and_a_supplier_with_one_tax_id_are_flagged_on_their_first_records():
    parties = [
        party(1, "customer", "C1", "Alpha Metals", tax="29ABCDE1234F1Z5"),
        party(2, "supplier", "S1", "Zeta Supplies", tax="29ABCDE1234F1Z5"),
        party(3, "supplier", "S2", "Other Supplies", tax="27XYZ"),
    ]
    data = frames(
        [invoice(1, 0, 100, party=1, kind="sales"), invoice(2, 5, 100, party=2),
         invoice(3, 6, 100, party=2), invoice(4, 7, 100, party=3)],
        parties=parties,
    )  # fmt: skip
    found = list(patterns.related_parties(data, PARAMS))
    assert sorted(codes(found)) == [
        ("invoice", 1, "RELATED_PARTY"),
        ("invoice", 2, "RELATED_PARTY"),
    ]
    assert {s.points for s in found} == {65}
    assert found[0].evidence["related_parties"][0]["shared"] == ["tax_id"]


def test_two_customers_sharing_a_phone_say_nothing():
    parties = [
        party(1, "customer", "C1", "Alpha Metals", phone="9876543210"),
        party(2, "customer", "C2", "Beta Traders", phone="9876543210"),
    ]
    rows = [invoice(1, 0, 1, party=1, kind="sales"), invoice(2, 1, 1, party=2, kind="sales")]
    data = frames(rows, parties=parties)
    assert list(patterns.related_parties(data, PARAMS)) == []


def test_near_identical_names_match_once_legal_words_are_ignored():
    parties = [
        party(1, "supplier", "S1", "Bharat Electricals Pvt Ltd"),
        party(2, "supplier", "S2", "Bharat Electricals Private Limited"),
        party(3, "supplier", "S3", "Bharat Plastics Pvt Ltd"),
    ]
    data = frames([invoice(i, i, 10, party=i) for i in (1, 2, 3)], parties=parties)
    found = list(patterns.related_parties(data, PARAMS))
    assert {s.entity_id for s in found} == {1, 2} and found[0].points == 45


def test_declared_related_party_flags_invoices_above_the_median():
    parties = [
        party(1, "supplier", "S1", "Relative Ltd", related=True, note="Brother of the owner"),
        party(2, "supplier", "S2", "Ordinary Ltd"),
    ]
    rows = [invoice(1, 0, 50, party=1), invoice(2, 1, 500, party=1)]
    rows += [invoice(i, i, 100, party=2) for i in range(3, 8)]
    found = list(patterns.related_parties(frames(rows, parties=parties), PARAMS))
    assert codes(found) == [("invoice", 2, "RELATED_PARTY")]
    assert found[0].points == 30 and "Brother of the owner" in found[0].message


# ---------- BEHAVIOUR_SHIFT ----------


def steady_then(jump: float, recent=5, history=18):
    """`history` invoices a fortnight apart of about 1000, then `recent` in 20 days."""
    rows = [
        invoice(i + 1, 14 * i, 1000 + 10 * (i % 3), party=1, kind="sales") for i in range(history)
    ]
    start = 14 * history + 30
    rows += [
        invoice(history + k + 1, start + 4 * k, 1000 * jump, party=1, kind="sales")
        for k in range(recent)
    ]
    return frames(rows)


def test_a_lasting_rise_in_invoice_size_is_flagged_on_its_first_records():
    found = list(patterns.behaviour_shifts(steady_then(3.0), PARAMS))
    assert found and all(s.evidence["kind"] == "size" for s in found)
    assert len(found) <= PARAMS.shift_max_flags
    assert found[0].evidence["ratio"] >= 2.5


def test_a_steady_party_and_a_fall_are_not_flagged():
    assert list(patterns.behaviour_shifts(steady_then(1.1), PARAMS)) == []
    assert list(patterns.behaviour_shifts(steady_then(0.3), PARAMS)) == []


def test_a_young_party_has_no_baseline():
    assert list(patterns.behaviour_shifts(steady_then(3.0, history=5), PARAMS)) == []


def test_payment_slowing_is_flagged_and_worded_in_days():
    rows = []
    for i in range(30):
        n = 14 * i
        slow = i >= 24
        rows.append(
            invoice(
                i + 1,
                n,
                1000,
                party=1,
                kind="sales",
                settled_date=day(n + 30 + (45 if slow else 0)),
            )  # fmt: skip
        )
    found = list(patterns.behaviour_shifts(frames(rows), PARAMS))
    assert found and all(s.evidence["kind"] == "delay" for s in found)
    assert "days after the due date" in found[0].message
    assert found[0].evidence["usual_median_days"] <= 1


# ---------- PAYMENT_BURST ----------


def test_many_payments_in_a_week_to_a_quiet_supplier_are_flagged():
    steady = [payment(i, 14 * i, 100 + i) for i in range(1, 15)]  # one a fortnight
    burst = [payment(100 + k, 300 + k, 90 + k) for k in range(7)]
    found = list(patterns.payment_bursts(frames(payments=steady + burst), PARAMS))
    assert {s.entity_id for s in found} == {100 + k for k in range(7)}
    assert found[0].evidence["count"] == 7


def test_a_busy_party_needs_more_than_a_quiet_one():
    """Five payments a week is normal for this party; six in one week is not a burst."""
    busy = [payment(i, i // 5 * 7 + i % 5, 100) for i in range(1, 160)]
    assert list(patterns.payment_bursts(frames(payments=busy), PARAMS)) == []


def test_burst_threshold_rises_with_the_usual_rate():
    dates = pd.Series(pd.to_datetime([day(i // 5 * 7 + i % 5) for i in range(150)]))
    quiet = pd.Series(pd.to_datetime([day(14 * i) for i in range(12)]))
    seven = pd.Series(pd.to_datetime([day(300 + k) for k in range(7)]))
    with_burst = pd.concat([quiet, seven], ignore_index=True)
    found, _ = bursts(with_burst, 7, 5, 4.0, 8, 1e-4)
    assert len(found) == 7
    none, usual = bursts(dates, 7, 5, 4.0, 8, 1e-4)
    assert none == {} and usual > 4


# ---------- PURCHASE_UNUSUAL ----------


def supplier_history(count=20, gap=15, qty=10.0):
    invoices = [invoice(i + 1, gap * i, 100, party=1) for i in range(count)]
    items = [line(i + 1, gap * i, 10, item="wire", qty=qty) for i in range(count)]
    return invoices, items


def test_a_new_item_from_a_long_standing_supplier_is_flagged():
    invoices, items = supplier_history()
    invoices.append(invoice(99, 400, 100, party=1))
    items.append(line(99, 400, 10, item="cement"))
    found = list(patterns.purchase_unusual(frames(invoices, items=items), PARAMS))
    assert codes(found) == [("invoice", 99, "PURCHASE_UNUSUAL")]
    assert found[0].evidence["reasons"][0]["kind"] == "new_item"


def test_a_new_item_from_a_young_supplier_is_normal():
    invoices, items = supplier_history(count=6, gap=10)
    invoices.append(invoice(99, 80, 100, party=1))
    items.append(line(99, 80, 10, item="cement"))
    assert list(patterns.purchase_unusual(frames(invoices, items=items), PARAMS)) == []


def test_a_far_larger_quantity_is_flagged():
    invoices, items = supplier_history()
    for k in range(len(items)):
        items[k]["quantity"] = 10.0 + (k % 3)
    invoices.append(invoice(99, 400, 100, party=1))
    items.append(line(99, 400, 10, item="wire", qty=90.0))
    found = list(patterns.purchase_unusual(frames(invoices, items=items), PARAMS))
    assert codes(found) == [("invoice", 99, "PURCHASE_UNUSUAL")]
    assert found[0].evidence["reasons"][0]["kind"] == "quantity"


def test_sales_are_not_looked_at():
    invoices, items = supplier_history()
    for row in items:
        row["invoice_type"] = "sales"
    items.append(line(99, 400, 10, item="cement", kind="sales"))
    assert list(patterns.purchase_unusual(frames(invoices, items=items), PARAMS)) == []


def test_every_rule_copes_with_empty_data():
    empty = Frames(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
    for rule in patterns.PATTERNS:
        assert list(rule(empty, PARAMS)) == []
    assert np.isfinite(PARAMS.payment_burst_max_chance)


def test_settled_dates_with_no_fully_paid_invoice_do_not_break_loading(db, company):
    """Regression: a company whose invoices were all only part paid made the run fail."""
    from app.ml.frames import load
    from app.models import Invoice, Party, Payment, PaymentAllocation

    party = Party(
        company_id=company.id, party_type="customer", code="C1", name="C", name_normalized="c"
    )
    db.add(party)
    db.flush()
    invoice = Invoice(
        company_id=company.id, invoice_type="sales", party_id=party.id, invoice_number="A",
        invoice_number_normalized="a", invoice_date=START, due_date=START + timedelta(days=30),
        subtotal=1000, total=1000, amount_paid=100, status="partial",
    )  # fmt: skip
    db.add(invoice)
    db.flush()
    pay = Payment(company_id=company.id, direction="in", party_id=party.id, payment_date=START,
                  amount=100, allocated_amount=100, method="bank")  # fmt: skip
    db.add(pay)
    db.flush()
    db.add(PaymentAllocation(company_id=company.id, payment_id=pay.id, invoice_id=invoice.id,
                             amount=100))  # fmt: skip
    db.flush()
    loaded = load(db, company.id)
    assert loaded.invoices["settled_date"].isna().all()
