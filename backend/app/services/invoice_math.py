"""Invoice amounts from line items. Used by the importer, the invoice form and the data generator,
so every invoice satisfies the database check `total = subtotal - discount_amount + tax_amount`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
MAX_MONEY = Decimal("999999999999.99")  # numeric(14, 2)
MAX_QUANTITY = Decimal("999999999.999")  # numeric(12, 3)


def round_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class LineInput:
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal = Decimal(0)


@dataclass(frozen=True)
class InvoiceAmounts:
    line_totals: tuple[Decimal, ...]  # after the line discount, before tax
    subtotal: Decimal  # before discounts
    discount_amount: Decimal
    tax_amount: Decimal
    total: Decimal


def compute_amounts(lines: Sequence[LineInput], tax_pct: Decimal) -> InvoiceAmounts:
    gross = [round_money(line.quantity * line.unit_price) for line in lines]
    net = [
        round_money(amount * (HUNDRED - line.discount_pct) / HUNDRED)
        for amount, line in zip(gross, lines, strict=True)
    ]
    subtotal = sum(gross, Decimal(0))
    discount_amount = subtotal - sum(net, Decimal(0))
    tax_amount = round_money((subtotal - discount_amount) * tax_pct / HUNDRED)
    return InvoiceAmounts(
        line_totals=tuple(net),
        subtotal=subtotal,
        discount_amount=discount_amount,
        tax_amount=tax_amount,
        total=subtotal - discount_amount + tax_amount,
    )
