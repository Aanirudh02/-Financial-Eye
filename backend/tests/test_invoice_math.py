from decimal import Decimal as D

import pytest

from app.services.invoice_math import LineInput, compute_amounts
from app.services.normalize import normalize_invoice_number


def test_amounts_add_up_like_the_database_check():
    amounts = compute_amounts(
        [LineInput(D(3), D("99.99"), D(10)), LineInput(D("2.5"), D("40.00"))], tax_pct=D(18)
    )
    assert amounts.subtotal == D("399.97")  # 299.97 + 100.00
    assert amounts.line_totals == (D("269.97"), D("100.00"))  # 299.97 * 0.9 = 269.973
    assert amounts.discount_amount == D("30.00")
    assert amounts.tax_amount == D("66.59")  # 369.97 * 0.18 = 66.5946
    assert amounts.total == amounts.subtotal - amounts.discount_amount + amounts.tax_amount
    assert amounts.total == D("436.56")


def test_half_cents_round_up():
    assert compute_amounts([LineInput(D(1), D("0.125"))], D(0)).total == D("0.13")


def test_no_lines_means_zero():
    assert compute_amounts([], D(18)).total == D(0)


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        ("INV/25-26/00042", "INV252600042"),
        ("inv-25-26-00042", "INV252600042"),
        ("INV / 25-26 / 00042", "INV252600042"),
        ("Ｂ０００１", "B0001"),
    ],
)
def test_normalize_invoice_number(number: str, expected: str):
    assert normalize_invoice_number(number) == expected
