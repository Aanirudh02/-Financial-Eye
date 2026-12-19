"""Generate a synthetic distributor's books with known anomalies.

Writes import files (parties, invoices, payments, bank transactions) and, in a separate
`evaluation/` folder, an answer key listing every injected anomaly. Detection never reads the
answer key; evaluation compares alerts against it. All names, IDs and numbers are random.

With --companies N, writes one folder per company, of different sizes (one large, one medium, one
tiny with under 200 records, then medium), each with its own answer key, plus companies.csv.
Load them with scripts/load_generated.py.

With --months 36 (used to evaluate the models, docs/ML_PIPELINE.md section 8) the planted patterns
grow with the history and are spread over all of it, so every time window holds some of each.

Run from backend/:
    .venv\\Scripts\\python -m scripts.generate_data                 # seed 42 -> data/generated/
    .venv\\Scripts\\python -m scripts.generate_data --seed 7 --xlsx
    .venv\\Scripts\\python -m scripts.generate_data --companies 3   # data/generated/<code>/
"""

import argparse
import csv
import json
import math
from collections import defaultdict
from collections.abc import Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import numpy as np
from openpyxl import Workbook

from app.core.config import REPO_ROOT
from app.importers.columns import (
    BANK_TRANSACTION_COLUMNS,
    INVOICE_COLUMNS,
    PARTY_COLUMNS,
    PAYMENT_COLUMNS,
)
from app.services.invoice_math import LineInput, compute_amounts, round_money

DEFAULT_OUT = REPO_ROOT / "data" / "generated"
DEFAULT_END = date(2026, 11, 30)
MONTHS = 18
TAX_PCT = Decimal(18)
CASH_LIMIT = Decimal(20000)

# How many of each anomaly to inject. Bursts and new parties produce several records each.
ANOMALY_COUNTS = {
    "dup_invoice_exact": 20,
    "dup_invoice_near": 15,
    "dup_payment_ref": 15,
    "dup_payment_near": 15,
    "amount_outlier": 25,
    "freq_burst": 4,
    "new_party_large": 3,
    "discount_unusual": 20,
    "price_variation": 20,
    # Phase 8 patterns; each count is the number of "stories" (see the inject_* methods)
    "near_approval_limit": 4,
    "supplier_price_high": 2,
    "behaviour_shift": 6,
    "purchase_unusual": 16,
    "related_party": 4,
    "payment_burst": 3,
}

# (description, sales price in rupees)
PRODUCTS = [
    ("LED Panel Light 18W", 650),
    ("LED Bulb 9W", 95),
    ("Ceiling Fan 1200mm", 2400),
    ("Copper Wire 1.5 sq mm 90m", 1850),
    ("Copper Wire 2.5 sq mm 90m", 2950),
    ("MCB 32A Double Pole", 540),
    ("RCCB 40A 30mA", 1980),
    ("Modular Switch 6A", 85),
    ("Modular Socket 16A", 160),
    ("Extension Board 4-way", 420),
    ("PVC Conduit Pipe 20mm", 60),
    ("Distribution Board 8-way", 1650),
    ("Exhaust Fan 250mm", 1350),
    ("LED Tube Light 20W", 280),
    ("Industrial Socket 63A", 2100),
    ("Cable Tray 2m", 900),
    ("Inverter Battery 150Ah", 13500),
    ("Voltage Stabiliser 5kVA", 7800),
    ("Smoke Detector", 1150),
    ("Street Light 60W", 4200),
    ("Solar Panel 335W", 9800),
    ("Earthing Electrode Kit", 2300),
    ("Armoured Cable 4 core 10m", 3600),
    ("Flood Light 100W", 2750),
]
PURCHASE_MARGIN = 0.68  # stock is bought at about 68% of the sales price
PURCHASES_TO_SALES = 0.72  # all purchases, including services, as a share of sales

NAME_FIRST = [
    "Shree", "Apex", "Sunrise", "Metro", "Kaveri", "Everest", "Lotus", "Pioneer", "Prime",
    "Vardhan", "Nova", "Orbit", "Crest", "Indus", "Galaxy", "Pinnacle", "Unity", "Sahyadri",
    "Narmada", "Trident", "Vertex", "Aravali", "Coral", "Zenith", "Harbour", "Saffron",
]  # fmt: skip
NAME_SECOND = [
    "Electricals", "Industrial", "Builders", "Hardware", "Engineering", "Infra", "Facilities",
    "Projects", "Power", "Lighting", "Contractors", "Developers", "Systems", "Agencies",
]  # fmt: skip
NAME_SUFFIX = ["Pvt Ltd", "LLP", "& Co", "Enterprises", "Traders", "Ltd"]

# kind: (count, description, base price, monthly invoices, credit days)
SERVICE_SUPPLIERS = {
    "rent": (1, "Office and Warehouse Rent", 85000, 1.0, 10),
    "power": (1, "Electricity Charges", 22000, 1.0, 15),
    "freight": (2, "Freight Charges - Local Delivery", 3200, 4.0, 30),
    "internet": (1, "Internet Leased Line", 6500, 1.0, 15),
    "maintenance": (2, "Electrical Maintenance Visit", 4200, 1.0, 30),
}
STOCK_SUPPLIERS = 18
CUSTOMERS = 40


@dataclass(frozen=True)
class Size:
    """How big a generated business is. "large" is the original single-company dataset."""

    name: str
    customers: int
    stock_suppliers: int
    service_kinds: tuple[str, ...]  # keys of SERVICE_SUPPLIERS
    months: int
    anomalies: dict[str, int]
    # patterns spread over the whole history instead of near its end (set by `over`)
    long_history: bool = False

    def over(self, months: int | None) -> "Size":
        """The same business with a longer history, and proportionally more planted patterns."""
        if months is None or months == self.months:
            return self
        if months < self.months:
            raise ValueError(f"a {self.name} company needs at least {self.months} months")
        factor = months / self.months
        counts = {name: round(count * factor) for name, count in self.anomalies.items()}
        return replace(self, months=months, anomalies=counts, long_history=True)


SIZES = {
    "large": Size("large", CUSTOMERS, STOCK_SUPPLIERS, tuple(SERVICE_SUPPLIERS), MONTHS,
                  ANOMALY_COUNTS),
    "medium": Size("medium", 15, 7, ("rent", "power", "freight"), 12, {
        "dup_invoice_exact": 8, "dup_invoice_near": 5, "dup_payment_ref": 5,
        "dup_payment_near": 5, "amount_outlier": 8, "freq_burst": 2, "new_party_large": 1,
        "discount_unusual": 6, "price_variation": 6,
        "near_approval_limit": 2, "supplier_price_high": 1, "behaviour_shift": 3,
        "purchase_unusual": 6, "related_party": 2, "payment_burst": 1,
    }),
    # under 200 invoices and payments: too few for the model, so detection relies on rules
    "tiny": Size("tiny", 4, 2, ("rent",), 4, {
        "dup_invoice_exact": 2, "dup_invoice_near": 1, "dup_payment_ref": 1,
        "dup_payment_near": 1, "amount_outlier": 0, "freq_burst": 0, "new_party_large": 0,
        "discount_unusual": 1, "price_variation": 1,
        "near_approval_limit": 0, "supplier_price_high": 0, "behaviour_shift": 0,
        "purchase_unusual": 0, "related_party": 0, "payment_burst": 0,
    }),
}  # fmt: skip
# --companies N: (code, name, size) of each company, in order; more than four are medium
COMPANY_PLAN = [
    ("NORTH", "Northwind Electricals", "large"),
    ("RIVER", "Riverside Traders", "medium"),
    ("LAMP", "Little Lamp Shop", "tiny"),
    ("HILL", "Hillcrest Supplies", "medium"),
]

PAY_STYLES = {
    "customer": (["prompt", "late", "split", "slow"], [0.5, 0.3, 0.15, 0.05]),
    "supplier": (["prompt", "late", "split"], [0.6, 0.3, 0.1]),
}


@dataclass(frozen=True)
class Item:
    description: str
    price: float  # price at the start of the period


@dataclass(eq=False)
class Party:
    party_type: str
    code: str
    name: str
    tax_id: str | None
    email: str | None
    phone: str | None
    kind: str = "customer"
    scale: float = 1.0  # order size
    monthly_rate: float = 1.0
    credit_days: int = 30
    discount_pct: Decimal = Decimal(0)
    pay_style: str = "prompt"
    method: str = "bank"
    items: list[Item] = field(default_factory=list)
    number_format: str = "{seq}"
    next_seq: int = 1


@dataclass(eq=False)
class Line:
    description: str
    quantity: Decimal
    unit_price: Decimal
    discount_pct: Decimal = Decimal(0)


@dataclass(eq=False)
class Invoice:
    invoice_type: str
    party: Party
    invoice_date: date
    due_date: date
    lines: list[Line]
    tax_pct: Decimal = TAX_PCT
    invoice_number: str = ""

    @property
    def total(self) -> Decimal:
        lines = [LineInput(li.quantity, li.unit_price, li.discount_pct) for li in self.lines]
        return compute_amounts(lines, self.tax_pct).total

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.invoice_type, self.party.code, self.invoice_number, str(self.invoice_date))


@dataclass(eq=False)
class Payment:
    direction: str
    party: Party
    payment_date: date
    amount: Decimal
    method: str
    external_reference: str
    invoice_number: str | None

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.direction, self.party.code, self.external_reference, str(self.payment_date))


@dataclass(eq=False)
class BankTxn:
    txn_date: date
    description: str
    external_reference: str | None
    amount: Decimal
    direction: str


@dataclass(eq=False)
class Label:
    anomaly_type: str
    record: Invoice | Payment
    detail: str
    related: Invoice | Payment | None = None


@dataclass
class Dataset:
    parties: list[Party]
    invoices: list[Invoice]
    payments: list[Payment]
    bank: list[BankTxn]
    labels: list[Label]
    # what the company would enter in its settings, e.g. approval limits (not part of the answers)
    settings: dict = field(default_factory=dict)


def fy(day: date) -> str:
    """Indian financial year label, April to March: 2025-06-01 -> '25-26'."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


def robust_z(value: float, history: list[float]) -> float:
    median = float(np.median(history))
    mad = float(np.median(np.abs(np.array(history) - median)))
    if mad == 0:
        return math.inf if value > median else 0.0
    return 0.6745 * (value - median) / mad


class Generator:
    def __init__(self, seed: int, end: date, size: Size = SIZES["large"]):
        self.rng = np.random.default_rng(seed)
        # the Phase 8 patterns draw from their own stream, so adding them left the draws of the
        # older parts of the data as they were
        self.rng_extra = np.random.default_rng([seed, 8])
        self.end = end
        self.size = size
        self.start = self._months_before(end, size.months)
        self.parties: list[Party] = []
        self.invoices: list[Invoice] = []
        self.payments: list[Payment] = []
        self.bank: list[BankTxn] = []
        self.labels: list[Label] = []
        self.anomalous: set[int] = set()  # ids of records already used by an anomaly
        self.labelled: set[int] = set()  # ids of records that have an answer-key row
        self.used_refs: set[str] = set()
        self.used_names: set[str] = set()
        self.used_stems: set[str] = set()  # first two words: also the e-mail domain
        self.approval_limit: Decimal | None = None
        # party -> (from this day, to this day, extra days)
        self.slowdowns: dict[Party, tuple[date, date, int]] = {}
        # limits on "not too busy" parties are counts per 18 months
        self.busy = max(1.0, size.months / MONTHS)
        self.related_pairs: list[tuple[Party, Party, str]] = []  # (new, original, what is shared)

    # ---------- helpers ----------

    @contextmanager
    def extra_stream(self):
        """Run a block with the Phase 8 random stream in place of the main one."""
        main, self.rng = self.rng, self.rng_extra
        try:
            yield
        finally:
            self.rng = main

    @staticmethod
    def _months_before(end: date, months: int) -> date:
        month_index = end.year * 12 + end.month - 1 - months + 1
        return date(month_index // 12, month_index % 12 + 1, 1)

    def since(self, days_before_end: int) -> date:
        """Where patterns planted "in the last N days" begin: with a long history, anywhere after
        the first five months."""
        if self.size.long_history:
            return self.start + timedelta(days=150)
        return self.end - timedelta(days=days_before_end)

    def chance(self, p: float) -> bool:
        return bool(self.rng.random() < p)

    def randint(self, low: int, high: int) -> int:
        """Inclusive on both ends."""
        return int(self.rng.integers(low, high + 1))

    def pick[T](self, options: list[T]) -> T:
        return options[int(self.rng.integers(len(options)))]

    def random_date(self, low: date, high: date) -> date:
        """Business-like dates: Sundays are rare and Saturdays quieter."""
        span = (high - low).days
        while True:
            day = low + timedelta(days=self.randint(0, span))
            if day.weekday() == 6 and self.chance(0.85):
                continue
            if day.weekday() == 5 and self.chance(0.4):
                continue
            return day

    def company_name(self) -> str:
        while True:
            first, second = self.pick(NAME_FIRST), self.pick(NAME_SECOND)
            name = f"{first} {second} {self.pick(NAME_SUFFIX)}"
            # a stem is used once: look-alike names and shared e-mail domains between ordinary
            # parties are left to the planted related parties (real books have a few of both)
            if name not in self.used_names and f"{first} {second}" not in self.used_stems:
                self.used_names.add(name)
                self.used_stems.add(f"{first} {second}")
                return name

    def tax_id(self) -> str:
        """Shaped like a GSTIN, but random."""
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        state = self.randint(1, 37)
        pan = "".join(self.pick(list(letters)) for _ in range(5))
        check = self.randint(0, 9)
        return f"{state:02d}{pan}{self.randint(0, 9999):04d}{self.pick(list(letters))}1Z{check}"

    def contact(self, name: str) -> tuple[str | None, str | None]:
        slug = "".join(
            c for c in name.lower().split(" ")[0] + name.lower().split(" ")[1] if c.isalnum()
        )
        email = f"accounts@{slug}.example" if self.chance(0.8) else None
        # Indian mobile numbers start with 6-9, so a leading 0 cannot be anyone's real number
        phone = (
            f"+91 0{self.randint(0, 9999):04d} {self.randint(0, 99999):05d}"
            if self.chance(0.7)
            else None
        )
        return email, phone

    def price(self, item: Item, day: date, factor: float = 1.0) -> Decimal:
        """About 6% inflation a year plus small noise."""
        years = (day - self.start).days / 365
        value = item.price * factor * (1 + 0.06 * years) * (1 + self.rng.normal(0, 0.015))
        return round_money(Decimal(str(max(value, 1.0))))

    def quantity(self, item: Item, scale: float) -> Decimal:
        typical = max(1.0, min(200.0, 20000 / item.price)) * scale
        return Decimal(max(1, int(self.rng.poisson(typical))))

    def reference(self, method: str) -> str:
        while True:
            match method:
                case "bank":
                    ref = f"N{self.randint(10**11, 10**12 - 1)}"
                case "upi":
                    ref = f"{self.randint(10**11, 10**12 - 1)}"
                case "cheque":
                    ref = f"CHQ{self.randint(100000, 999999)}"
                case "card":
                    ref = f"CARD{self.randint(10**7, 10**8 - 1)}"
                case _:
                    ref = f"CR-{self.randint(10000, 99999)}"
            if ref not in self.used_refs:
                self.used_refs.add(ref)
                return ref

    def label(self, anomaly_type: str, record, detail: str, related=None) -> None:
        """One label per record: when two plants hit the same record, the first one counts."""
        if id(record) in self.labelled:
            return
        self.labelled.add(id(record))
        self.labels.append(Label(anomaly_type, record, detail, related))
        self.anomalous.add(id(record))

    def invoices_of(self, party: Party, before: date | None = None) -> list[Invoice]:
        return [
            inv
            for inv in self.invoices
            if inv.party is party and (before is None or inv.invoice_date < before)
        ]

    def new_invoice(self, invoice_type: str, party: Party, day: date, lines: list[Line]) -> Invoice:
        invoice = Invoice(invoice_type, party, day, day + timedelta(days=party.credit_days), lines)
        self.invoices.append(invoice)
        return invoice

    # ---------- normal trading ----------

    def make_parties(self) -> None:
        catalogue = [Item(d, p) for d, p in PRODUCTS]
        for n in range(1, self.size.customers + 1):
            name = self.company_name()
            email, phone = self.contact(name)
            styles, weights = PAY_STYLES["customer"]
            chosen = self.rng.choice(len(catalogue), size=self.randint(8, 15), replace=False)
            self.parties.append(
                Party(
                    "customer", f"C{n:03d}", name, self.tax_id(), email, phone,
                    scale=float(self.rng.lognormal(0, 0.5)),
                    monthly_rate=float(self.rng.lognormal(np.log(2.2), 0.5)),
                    credit_days=int(self.pick([15, 30, 30, 45, 60])),
                    discount_pct=Decimal(self.pick([0, 0, 2, 5, 5, 8])),
                    pay_style=str(self.rng.choice(styles, p=weights)),
                    method=self.pick(["bank", "bank", "bank", "upi", "cheque"]),
                    items=[catalogue[i] for i in chosen],
                )
            )  # fmt: skip

        code = 0
        for _ in range(self.size.stock_suppliers):
            code += 1
            self.parties.append(self.stock_supplier(code, catalogue))
        for kind, (count, description, price, rate, credit) in SERVICE_SUPPLIERS.items():
            if kind not in self.size.service_kinds:
                continue
            for _ in range(count):
                code += 1
                name = self.company_name()
                email, phone = self.contact(name)
                self.parties.append(
                    Party(
                        "supplier", f"S{code:03d}", name, self.tax_id(), email, phone,
                        kind=kind, monthly_rate=rate, credit_days=credit,
                        pay_style="prompt", method="bank",
                        items=[Item(description, price)],
                        number_format=self.number_format(name),
                    )
                )  # fmt: skip

    def stock_supplier(self, number: int, catalogue: list[Item]) -> Party:
        name = self.company_name()
        email, phone = self.contact(name)
        styles, weights = PAY_STYLES["supplier"]
        chosen = self.rng.choice(len(catalogue), size=self.randint(4, 8), replace=False)
        return Party(
            "supplier", f"S{number:03d}", name, self.tax_id(), email, phone,
            kind="stock",
            scale=float(self.rng.lognormal(np.log(1.05), 0.4)),
            monthly_rate=float(self.rng.lognormal(np.log(3.2), 0.35)),
            credit_days=int(self.pick([30, 45, 60])),
            pay_style=str(self.rng.choice(styles, p=weights)),
            method=self.pick(["bank", "bank", "cheque"]),
            items=[Item(catalogue[i].description, catalogue[i].price * PURCHASE_MARGIN)
                   for i in chosen],
            number_format=self.number_format(name),
            next_seq=self.randint(1, 900),
        )  # fmt: skip

    def number_format(self, name: str) -> str:
        """Each supplier numbers its own invoices in its own style."""
        initials = "".join(word[0] for word in name.split() if word[0].isalpha()).upper()
        return self.pick(
            [
                f"{initials}/{{fy}}/{{seq:04d}}",
                f"{initials}-{{seq:05d}}",
                "B{seq:06d}",
                "{fy2}{seq:04d}",
            ]
        )

    def months(self) -> Iterable[date]:
        day = self.start
        while day <= self.end:
            yield day
            day = date(day.year + day.month // 12, day.month % 12 + 1, 1)

    def trade_lines(self, party: Party, day: date) -> list[Line]:
        count = min(len(party.items), self.randint(1, 4))
        chosen = self.rng.choice(len(party.items), size=count, replace=False)
        lines = []
        for i in chosen:
            item = party.items[i]
            discount = party.discount_pct if self.chance(0.7) else Decimal(0)
            lines.append(
                Line(
                    item.description,
                    self.quantity(item, party.scale),
                    self.price(item, day),
                    discount,
                )
            )
        return lines

    def service_lines(self, party: Party, day: date) -> list[Line]:
        item = party.items[0]
        match party.kind:
            case "rent":  # fixed, with a 5% rise after a year
                years = (day - self.start).days // 365
                price = round_money(Decimal(item.price) * Decimal("1.05") ** years)
                return [Line(item.description, Decimal(1), price)]
            case "internet":
                return [Line(item.description, Decimal(1), Decimal(item.price))]
            case "power":  # higher in summer
                season = 1 + 0.3 * math.sin((day.month - 1) / 12 * 2 * math.pi)
                return [Line(item.description, Decimal(1), self.price(item, day, season))]
            case _:  # freight trips, maintenance visits
                return [Line(item.description, Decimal(self.randint(1, 5)), self.price(item, day))]

    def normal_trading(self) -> None:
        for party in self.parties:
            invoice_type = "sales" if party.party_type == "customer" else "purchase"
            if party.kind in ("rent", "power", "internet"):
                for month in self.months():
                    day_of_month = {"rent": (1, 5), "power": (8, 12), "internet": (3, 6)}[
                        party.kind
                    ]
                    day = month.replace(day=self.randint(*day_of_month))
                    if day <= self.end:
                        self.new_invoice(invoice_type, party, day, self.service_lines(party, day))
                continue
            count = int(self.rng.poisson(party.monthly_rate * self.size.months))
            for _ in range(count):
                day = self.random_date(self.start, self.end)
                lines = (
                    self.service_lines(party, day)
                    if party.kind in ("freight", "maintenance")
                    else self.trade_lines(party, day)
                )
                self.new_invoice(invoice_type, party, day, lines)

    # ---------- anomalies that change or add invoices (before numbering) ----------

    def calibrate_purchases(self) -> None:
        """Scale stock quantities so the business buys about PURCHASES_TO_SALES of what it sells.

        Random order sizes otherwise let some seeds buy more than they sell.
        """
        sales = sum(i.total for i in self.invoices if i.invoice_type == "sales")
        stock = [i for i in self.invoices if i.party.kind == "stock"]
        services = sum(i.total for i in self.invoices if i.invoice_type == "purchase") - sum(
            i.total for i in stock
        )
        factor = float(
            (sales * Decimal(str(PURCHASES_TO_SALES)) - services) / sum(i.total for i in stock)
        )
        for invoice in stock:
            for line in invoice.lines:
                line.quantity = Decimal(max(1, round(float(line.quantity) * factor)))
        for party in self.parties:
            if party.kind == "stock":
                party.scale *= factor  # later invoices from these suppliers match

    def eligible(self, invoices: Iterable[Invoice]) -> list[Invoice]:
        return [inv for inv in invoices if id(inv) not in self.anomalous]

    def inject_amount_outliers(self, count: int) -> None:
        trading = [p for p in self.parties if p.kind in ("customer", "stock")]
        for _ in range(count):
            party = self.pick([p for p in trading if len(self.invoices_of(p)) >= 14])
            history = sorted(self.invoices_of(party), key=lambda inv: inv.invoice_date)
            day = self.random_date(history[10].invoice_date, self.end)
            earlier = [float(inv.total) for inv in history if inv.invoice_date < day]
            invoice_type = "sales" if party.party_type == "customer" else "purchase"
            invoice = self.new_invoice(invoice_type, party, day, self.trade_lines(party, day))
            factor = (
                float(self.rng.uniform(5, 10)) * float(np.median(earlier)) / float(invoice.total)
            )
            while True:
                for line in invoice.lines:
                    line.quantity = Decimal(max(1, round(float(line.quantity) * factor)))
                z = robust_z(float(invoice.total), earlier)
                if z >= 5:
                    break
                factor = 1.3  # not far enough out yet: scale up a little more
            ratio = float(invoice.total) / float(np.median(earlier))
            self.label(
                "amount_outlier",
                invoice,
                f"total {ratio:.1f}x the party's median, robust z {z:.1f}",
            )

    def inject_bursts(self, count: int) -> None:
        stock = [p for p in self.parties if p.kind == "stock"]
        chosen = self.rng.choice(len(stock), size=min(count, len(stock)), replace=False)
        for i in chosen:
            party = stock[i]
            first = self.random_date(
                self.start + timedelta(days=120), self.end - timedelta(days=10)
            )
            size = self.randint(6, 9)
            for _ in range(size):
                day = first + timedelta(days=self.randint(0, 6))
                invoice = self.new_invoice("purchase", party, day, self.trade_lines(party, day))
                self.label("freq_burst", invoice, f"{size} invoices within 7 days from {first}")

    def inject_new_party_large(self, count: int) -> None:
        catalogue = [Item(d, p) for d, p in PRODUCTS]
        totals = [float(inv.total) for inv in self.invoices if inv.invoice_type == "purchase"]
        p95 = float(np.percentile(totals, 95))
        last_code = max(int(p.code[1:]) for p in self.parties if p.party_type == "supplier")
        for n in range(count):
            party = self.stock_supplier(last_code + n + 1, catalogue)
            self.parties.append(party)
            for _ in range(self.randint(1, 2)):
                day = self.random_date(self.since(180), self.end)
                invoice = self.new_invoice("purchase", party, day, self.trade_lines(party, day))
                target = p95 * float(self.rng.uniform(1.3, 2.0))
                factor = target / float(invoice.total)
                for line in invoice.lines:
                    line.quantity = Decimal(max(1, math.ceil(float(line.quantity) * factor)))
                self.label(
                    "new_party_large", invoice,
                    f"new supplier; total {float(invoice.total) / p95:.1f}x the 95th percentile",
                )  # fmt: skip

    def inject_unusual_discounts(self, count: int) -> None:
        pool = self.eligible(
            inv for inv in self.invoices
            if inv.invoice_type == "sales" and inv.party.discount_pct <= 5
        )  # fmt: skip
        for i in self.rng.choice(len(pool), size=count, replace=False):
            invoice = pool[i]
            discount = Decimal(self.randint(30, 50))
            for line in invoice.lines:
                line.discount_pct = discount
            self.label(
                "discount_unusual", invoice,
                f"{discount}% discount; usual for this customer is {invoice.party.discount_pct}%",
            )  # fmt: skip

    def inject_price_changes(self, count: int) -> None:
        pool = self.eligible(
            inv for inv in self.invoices if inv.party.kind in ("customer", "stock")
        )
        for i in self.rng.choice(len(pool), size=count, replace=False):
            invoice = pool[i]
            line = self.pick(invoice.lines)
            # sales below price (a favour to a customer) or purchases above price (overcharging)
            if invoice.invoice_type == "sales":
                factor = Decimal(str(round(self.rng.uniform(0.45, 0.6), 2)))
            else:
                factor = Decimal(str(round(self.rng.uniform(1.45, 1.9), 2)))
            line.unit_price = round_money(line.unit_price * factor)
            self.label(
                "price_variation", invoice,
                f"'{line.description}' at {factor}x its usual unit price",
            )  # fmt: skip

    # ---------- numbering and payments ----------

    def assign_numbers(self) -> None:
        self.invoices.sort(key=lambda inv: (inv.invoice_date, inv.party.code))
        sales_seq: dict[str, int] = defaultdict(int)
        for invoice in self.invoices:
            if invoice.invoice_type == "sales":
                year = fy(invoice.invoice_date)
                sales_seq[year] += 1
                invoice.invoice_number = f"INV/{year}/{sales_seq[year]:05d}"
            else:
                invoice.invoice_number = self.supplier_number(invoice.party, invoice.invoice_date)

    def supplier_number(self, party: Party, day: date) -> str:
        year = fy(day)
        number = party.number_format.format(fy=year, fy2=year[:2], seq=party.next_seq)
        party.next_seq += 1
        return number

    def pay(self, invoice: Invoice, amount: Decimal, day: date) -> Payment | None:
        if day > self.end:
            return None
        party = invoice.party
        method = party.method if self.chance(0.85) else "bank"
        if invoice.invoice_type == "sales" and amount <= CASH_LIMIT and self.chance(0.1):
            method = "cash"
        payment = Payment(
            "in" if invoice.invoice_type == "sales" else "out",
            party, day, amount, method, self.reference(method), invoice.invoice_number,
        )  # fmt: skip
        self.payments.append(payment)
        return payment

    def make_payments(self) -> None:
        for invoice in self.invoices:
            party = invoice.party
            due = invoice.due_date
            match party.pay_style:
                case "slow" if self.chance(0.25):
                    continue  # never paid
                case "slow":
                    self.pay(invoice, invoice.total, due + timedelta(days=self.randint(20, 90)))
                case "late":
                    self.pay(invoice, invoice.total, due + timedelta(days=self.randint(10, 60)))
                case "split":
                    share = Decimal(str(round(self.rng.uniform(0.4, 0.7), 2)))
                    first = round_money(invoice.total * share)
                    day = due + timedelta(days=self.randint(-5, 5))
                    if self.pay(invoice, first, max(day, invoice.invoice_date)):
                        self.pay(
                            invoice,
                            invoice.total - first,
                            day + timedelta(days=self.randint(15, 45)),
                        )
                case _:
                    day = due + timedelta(days=self.randint(-5, 3))
                    slowdown = self.slowdowns.get(party)
                    if slowdown and slowdown[0] <= invoice.invoice_date <= slowdown[1]:
                        day += timedelta(days=slowdown[2])  # no random draw: the stream is kept
                    self.pay(invoice, invoice.total, max(day, invoice.invoice_date))

    # ---------- duplicates (after numbering, so copies share numbers) ----------

    def inject_duplicate_invoices(self, exact: int, near: int) -> None:
        cutoff = self.end - timedelta(days=21)
        pool = self.eligible(
            inv for inv in self.invoices
            if inv.invoice_date <= cutoff and inv.party.kind in ("customer", "stock")
        )  # fmt: skip
        purchases = [inv for inv in pool if inv.invoice_type == "purchase"]
        sales = [inv for inv in pool if inv.invoice_type == "sales"]

        for n in range(exact):
            source = purchases if n < exact * 0.7 else sales
            original = source.pop(int(self.rng.integers(len(source))))
            day = original.invoice_date + timedelta(days=self.randint(1, 20))
            copy = self.new_invoice(
                original.invoice_type, original.party, day, self.copy_lines(original)
            )
            copy.invoice_number = self.rekey(original.invoice_number)
            self.label("dup_invoice_exact", copy, "same number and total entered again", original)
            self.anomalous.add(id(original))

        for _ in range(near):
            original = purchases.pop(int(self.rng.integers(len(purchases))))
            day = original.invoice_date + timedelta(days=self.randint(1, 7))
            copy = self.new_invoice("purchase", original.party, day, self.copy_lines(original))
            copy.invoice_number = self.supplier_number(original.party, day)
            self.label(
                "dup_invoice_near", copy, "same total billed again under a new number", original
            )
            self.anomalous.add(id(original))

    @staticmethod
    def copy_lines(invoice: Invoice) -> list[Line]:
        return [
            Line(li.description, li.quantity, li.unit_price, li.discount_pct)
            for li in invoice.lines
        ]

    def rekey(self, number: str) -> str:
        """The same number typed differently; it normalises to the same value."""
        variants = [number, number.lower(), number.replace("/", "-"), number.replace("/", " / ")]
        return self.pick(variants)

    def inject_duplicate_payments(self, by_ref: int, near: int) -> None:
        cutoff = self.end - timedelta(days=5)
        pool = [
            p for p in self.payments
            if p.payment_date <= cutoff and p.method != "cash" and id(p) not in self.anomalous
        ]  # fmt: skip
        outgoing = [p for p in pool if p.direction == "out"]
        incoming = [p for p in pool if p.direction == "in"]

        for _ in range(by_ref):
            original = outgoing.pop(int(self.rng.integers(len(outgoing))))
            day = original.payment_date + timedelta(days=self.randint(1, 5))
            copy = self.copy_payment(original, day, original.external_reference)
            self.label("dup_payment_ref", copy, "same reference and amount paid again", original)

        for n in range(near):
            source = outgoing if n < near * 0.7 else incoming
            original = source.pop(int(self.rng.integers(len(source))))
            day = original.payment_date + timedelta(days=self.randint(0, 3))
            copy = self.copy_payment(original, day, self.reference(original.method))
            self.label("dup_payment_near", copy, "same party and amount within 3 days", original)

    def copy_payment(self, original: Payment, day: date, reference: str) -> Payment:
        copy = Payment(
            original.direction, original.party, day, original.amount, original.method,
            reference, original.invoice_number,
        )  # fmt: skip
        self.payments.append(copy)
        self.anomalous.add(id(original))
        return copy

    # ---------- bank statement ----------

    def make_bank(self) -> None:
        prefix = {"bank": "NEFT", "upi": "UPI", "cheque": "CLG", "card": "POS"}
        for payment in self.payments:
            if payment.method == "cash":
                continue
            delay = self.randint(2, 4) if payment.method == "cheque" else int(self.chance(0.2))
            day = payment.payment_date + timedelta(days=delay)
            if day > self.end:
                continue  # still in transit
            payee = payment.party.name.upper()[:24]
            narration = f"{prefix[payment.method]}/{payment.external_reference}/{payee}"
            self.bank.append(
                BankTxn(
                    day, narration, payment.external_reference, payment.amount, payment.direction
                )
            )
        for month in self.months():
            last = date(month.year + month.month // 12, month.month % 12 + 1, 1) - timedelta(days=1)
            if last <= self.end:
                charge = round_money(Decimal(str(self.rng.uniform(100, 500))) * Decimal("1.18"))
                self.bank.append(BankTxn(last, "BANK CHARGES INCL GST", None, charge, "out"))
            if month.month in (3, 6, 9, 12) and last <= self.end:
                interest = round_money(Decimal(str(self.rng.uniform(1500, 4000))))
                self.bank.append(BankTxn(last, "INTEREST CREDIT", None, interest, "in"))

    # ---------- Phase 8 patterns (all drawn from the extra random stream) ----------

    def stock_suppliers_with(self, minimum: int) -> list[Party]:
        return [
            p for p in self.parties if p.kind == "stock" and len(self.invoices_of(p)) >= minimum
        ]

    def by_date(self, party: Party) -> list[Invoice]:
        return sorted(self.invoices_of(party), key=lambda inv: inv.invoice_date)

    def set_approval_limit(self) -> None:
        """A limit a little above the 98th percentile of purchase totals, in round rupees."""
        totals = [float(i.total) for i in self.invoices if i.invoice_type == "purchase"]
        p98 = float(np.percentile(totals, 98))
        step = 50000 if p98 > 100000 else 10000
        self.approval_limit = Decimal(math.ceil(p98 / step) * step)

    def fit_total(self, invoice: Invoice, low: Decimal, high: Decimal) -> bool:
        """Scale the quantities, then nudge the biggest price by a few percent, until the total
        lands inside [low, high]. Restores the invoice when it cannot."""
        backup = [(li, li.quantity, li.unit_price) for li in invoice.lines]
        target = (low + high) / 2
        for _ in range(8):
            total = invoice.total
            if low <= total <= high:
                return True
            factor = target / total
            if abs(factor - 1) > Decimal("0.04"):
                for line in invoice.lines:
                    line.quantity = Decimal(max(1, round(float(line.quantity * factor))))
            else:
                line = max(invoice.lines, key=lambda li: li.quantity * li.unit_price)
                line.unit_price = round_money(line.unit_price * factor)
        if low <= invoice.total <= high:
            return True
        for line, quantity, unit_price in backup:
            line.quantity, line.unit_price = quantity, unit_price
        return False

    def inject_near_limit_invoices(self, stories: int) -> None:
        """A supplier whose invoices keep landing just under the purchase approval limit."""
        limit = self.approval_limit
        low, high = limit * Decimal("0.957"), limit * Decimal("0.99")
        suppliers = self.stock_suppliers_with(25)
        for i in self.rng.choice(len(suppliers), size=min(stories, len(suppliers)), replace=False):
            party = suppliers[i]
            base = self.random_date(
                self.start + timedelta(days=150), self.end - timedelta(days=150)
            )
            window = self.eligible(
                inv for inv in self.invoices_of(party)
                if base <= inv.invoice_date <= base + timedelta(days=100)
            )  # fmt: skip
            self.rng.shuffle(window)
            done = 0
            for invoice in window:
                if done == 3:
                    break
                if self.fit_total(invoice, low, high):
                    below = 100 * (1 - invoice.total / limit)
                    self.label(
                        "near_approval_limit", invoice,
                        f"total {invoice.total} is {below:.1f}% below the {limit} approval limit",
                    )  # fmt: skip
                    done += 1

    def inject_near_limit_payments(self, stories: int) -> None:
        """A supplier paid in several amounts just under the payment approval limit."""
        limit = self.approval_limit
        suppliers = self.stock_suppliers_with(25)
        for i in self.rng.choice(len(suppliers), size=min(stories, len(suppliers)), replace=False):
            party = suppliers[i]
            first = self.random_date(
                self.start + timedelta(days=150), self.end - timedelta(days=70)
            )
            for _ in range(3):
                day = first + timedelta(days=self.randint(0, 60))
                amount = round_money(limit * Decimal(str(round(self.rng.uniform(0.957, 0.99), 4))))
                payment = self.add_payment("out", party, day, amount, "bank")
                below = 100 * (1 - amount / limit)
                self.label(
                    "near_approval_limit", payment,
                    f"payment {amount} is {below:.1f}% below the {limit} approval limit",
                )  # fmt: skip

    def add_payment(
        self, direction: str, party: Party, day: date, amount: Decimal, method: str
    ) -> Payment:
        payment = Payment(direction, party, day, amount, method, self.reference(method), None)
        self.payments.append(payment)
        return payment

    def inject_supplier_price_high(self, count: int) -> None:
        """A supplier that charges 40-70% more than the others for one item: always, or for a
        year of a long history."""
        sellers: dict[str, set[Party]] = defaultdict(set)
        for party in self.parties:
            if party.kind == "stock":
                for item in party.items:
                    sellers[item.description].add(party)
        pairs = []
        for party in self.parties:
            if party.kind != "stock":
                continue
            for item in party.items:
                lines = [
                    (inv, li) for inv in self.invoices_of(party) for li in inv.lines
                    if li.description == item.description
                ]  # fmt: skip
                if len(sellers[item.description]) < 4:
                    continue
                if self.size.long_history:
                    start = self.random_date(
                        self.start + timedelta(days=90), self.end - timedelta(days=365)
                    )
                    lines = [
                        (inv, li) for inv, li in lines
                        if start <= inv.invoice_date <= start + timedelta(days=365)
                    ]  # fmt: skip
                    if len(lines) < 6:
                        continue
                    pairs.append((party, item, lines))
                elif 12 <= len(lines) <= 30:
                    pairs.append((party, item, lines))
        used: set[Party] = set()
        for i in self.rng.permutation(len(pairs)):
            party, item, lines = pairs[i]
            if party in used or len(used) == count:
                continue
            used.add(party)
            factor = Decimal(str(round(self.rng.uniform(1.4, 1.7), 2)))
            for _, line in lines:
                line.unit_price = round_money(line.unit_price * factor)
            for invoice in {id(inv): inv for inv, _ in lines}.values():
                self.label(
                    "supplier_price_high", invoice,
                    f"'{item.description}' charged at {factor}x what other suppliers charge",
                )  # fmt: skip

    def inject_size_shifts(self, count: int) -> None:
        """A party's invoices jump to about three times their usual size and stay there."""
        trading = [
            p for p in self.parties
            if p.kind in ("customer", "stock")
            and 30 * self.busy <= len(self.invoices_of(p)) <= 48 * self.busy
        ]  # fmt: skip
        # a busy party's 60-day window holds too many ordinary invoices for six big ones to move
        # its median: that is an amount outlier, not a change of behaviour
        done = 0
        for i in self.rng.permutation(len(trading)):
            if done == count:
                break
            ordered = self.by_date(trading[i])
            for _ in range(10):
                s = self.randint(10, len(ordered) - 6)
                shifted = ordered[s : s + 6]
                if (
                    # six months of history before the 60-day window
                    shifted[0].invoice_date >= self.start + timedelta(days=250)
                    and shifted[-1].invoice_date - shifted[0].invoice_date <= timedelta(days=80)
                    and all(id(inv) not in self.anomalous for inv in shifted)
                    and sum(
                        shifted[-1].invoice_date - timedelta(days=60) < inv.invoice_date
                        <= shifted[-1].invoice_date
                        for inv in ordered
                    ) <= 8
                ):
                    break
            else:
                continue
            factor = float(self.rng.uniform(3.0, 3.6))
            for invoice in shifted:
                for line in invoice.lines:
                    line.quantity = Decimal(max(1, round(float(line.quantity) * factor)))
            for invoice in shifted:
                self.label(
                    "behaviour_shift", invoice,
                    f"invoice size about {factor:.1f}x the party's usual",
                )  # fmt: skip
            done += 1

    def plan_slowdowns(self, count: int) -> None:
        """Parties that used to pay on time and, from a date on, pay 5-8 weeks late."""
        prompt = [
            p for p in self.parties
            if p.kind in ("customer", "stock") and p.pay_style == "prompt"
            and 25 * self.busy <= len(self.invoices_of(p)) <= 48 * self.busy
        ]  # fmt: skip
        for i in self.rng.permutation(len(prompt))[:count]:
            start = self.end - timedelta(days=240)
            if self.size.long_history:
                start = self.random_date(self.start + timedelta(days=270), start)
            until = start + timedelta(days=240)
            self.slowdowns[prompt[i]] = (start, until, self.randint(35, 60))

    def label_slowdowns(self) -> None:
        """After payments exist: every invoice settled after the slowdown began."""
        for party, (since, until, extra) in self.slowdowns.items():
            paid_numbers = {
                p.invoice_number for p in self.payments
                if p.party is party and p.invoice_number
            }  # fmt: skip
            settled = [
                inv for inv in self.by_date(party)
                if since <= inv.invoice_date <= until and inv.invoice_number in paid_numbers
                and id(inv) not in self.anomalous
            ]  # fmt: skip
            for invoice in settled:
                self.label("behaviour_shift", invoice, f"paying {extra} days later than before")

    def inject_unusual_purchases(self, count: int) -> None:
        """Half: an item the supplier never billed before. Half: a quantity 6-10 times usual."""
        catalogue = [Item(d, p) for d, p in PRODUCTS]
        suppliers = self.stock_suppliers_with(30)
        order = [int(i) for i in self.rng.permutation(len(suppliers))]
        if self.size.long_history:  # more stories than suppliers: go round again
            order = [i for _ in range(math.ceil(count / len(order))) for i in order]
        new_items, spikes = (count + 1) // 2, count // 2
        for n, i in enumerate(order[: new_items + spikes]):
            party = suppliers[i]
            ordered = [inv for inv in self.by_date(party)]
            if n < new_items:
                owned = {item.description for item in party.items}
                item = self.pick([it for it in catalogue if it.description not in owned])
                candidates = [
                    inv for inv in ordered[20:]
                    if inv.invoice_date >= self.start + timedelta(days=210)
                    and id(inv) not in self.anomalous
                ]  # fmt: skip
                if not candidates:
                    continue
                invoice = self.pick(candidates)
                price = Item(item.description, item.price * PURCHASE_MARGIN)
                invoice.lines.append(
                    Line(item.description, self.quantity(price, party.scale),
                         self.price(price, invoice.invoice_date))  # fmt: skip
                )
                self.label(
                    "purchase_unusual", invoice,
                    f"'{item.description}' never billed by this supplier",
                )  # fmt: skip
            else:
                options = []
                for k, invoice in enumerate(ordered):
                    if k < 15 or id(invoice) in self.anomalous:
                        continue
                    for line in invoice.lines:
                        history = [
                            float(li.quantity) for earlier in ordered[:k] for li in earlier.lines
                            if li.description == line.description
                        ]  # fmt: skip
                        if len(history) >= 8 and line.unit_price < 1000:
                            options.append((invoice, line, float(np.median(history))))
                if not options:
                    continue
                invoice, line, usual = self.pick(options)
                line.quantity = Decimal(max(int(usual * 7), int(usual) + 15))
                self.label(
                    "purchase_unusual", invoice,
                    f"'{line.description}' quantity {line.quantity} against a usual {usual:g}",
                )  # fmt: skip

    def inject_related_parties(self, count: int) -> None:
        """New suppliers that share a tax id, phone, e-mail or (nearly) the name of a party the
        company already deals with. Each gets a few invoices that are paid."""
        catalogue = [Item(d, p) for d, p in PRODUCTS]
        last_code = max(int(p.code[1:]) for p in self.parties if p.party_type == "supplier")
        customers = [p for p in self.parties if p.party_type == "customer"]
        suppliers = [p for p in self.parties if p.kind == "stock"]
        for n in range(count):
            kind = ["tax_id", "phone", "email", "name"][n % 4]
            pool = customers if kind in ("phone", "email") else suppliers
            pool = [
                p for p in pool
                if len(self.invoices_of(p)) >= 5
                and (p.phone if kind == "phone" else p.email if kind == "email" else True)
            ]  # fmt: skip
            original = self.pick(pool)
            party = self.stock_supplier(last_code + n + 1, catalogue)
            match kind:
                case "tax_id":
                    party.tax_id = original.tax_id.lower()
                case "phone":
                    digits = "".join(c for c in original.phone if c.isdigit())[-10:]
                    party.phone = f"{digits[:5]}-{digits[5:]}"
                case "email":
                    party.email = original.email.upper()
                case "name":
                    words = original.name.split()
                    party.name = f"{words[0]} {words[1]} Private Limited"
            self.parties.append(party)
            first, last = self.since(300), self.end - timedelta(days=60)
            if self.size.long_history:  # a few invoices within eight months, at any time
                first = self.random_date(first, self.end - timedelta(days=300))
                last = first + timedelta(days=240)
            for day in sorted(
                self.random_date(first, last) for _ in range(self.randint(2, 4))
            ):
                invoice = self.new_invoice("purchase", party, day, self.trade_lines(party, day))
                invoice.invoice_number = self.supplier_number(party, day)
                due = invoice.due_date + timedelta(days=self.randint(-5, 3))
                self.pay(invoice, invoice.total, due)
            self.related_pairs.append((party, original, kind))

    def label_related_parties(self) -> None:
        """After the final sort: the rule flags the first invoice of each party in a pair."""
        said: set[int] = set()
        for new, original, kind in self.related_pairs:
            for party, other in ((new, original), (original, new)):
                first = next(inv for inv in self.invoices if inv.party is party)
                if id(first) in said or id(first) in self.anomalous:
                    continue
                said.add(id(first))
                self.label(
                    "related_party", first, f"{party.code} shares its {kind} with {other.code}"
                )  # fmt: skip

    def weekly_payment_rate(self, party: Party) -> float:
        """Payments made to a supplier per week over its active span.

        A busy supplier hides a burst; at 0.5 a week, seven in one week stands out."""
        days = sorted(p.payment_date for p in self.payments if p.party is party)
        if len(days) < 2:
            return 0.0
        return len(days) * 7 / max((days[-1] - days[0]).days + 1, 7)

    def inject_payment_bursts(self, count: int) -> None:
        """7-9 unallocated payments to one supplier within six days, in different amounts."""
        suppliers = [
            p for p in self.stock_suppliers_with(25) if self.weekly_payment_rate(p) <= 0.5
        ]
        if len(suppliers) < count:  # keep the quietest ones
            suppliers = sorted(self.stock_suppliers_with(25), key=self.weekly_payment_rate)[:count]
        for i in self.rng.choice(len(suppliers), size=min(count, len(suppliers)), replace=False):
            party = suppliers[i]
            totals = [float(inv.total) for inv in self.invoices_of(party)]
            usual = Decimal(str(float(np.median(totals))))
            first = self.random_date(
                self.start + timedelta(days=150), self.end - timedelta(days=10)
            )
            size = self.randint(7, 9)
            for _ in range(size):
                day = first + timedelta(days=self.randint(0, 5))
                amount = round_money(usual * Decimal(str(round(self.rng.uniform(0.2, 0.9), 3))))
                payment = self.add_payment("out", party, day, amount, self.pick(["bank", "cheque"]))
                self.label(
                    "payment_burst", payment, f"{size} payments to the supplier within 6 days"
                )

    # ---------- run ----------

    def run(self) -> Dataset:
        counts = self.size.anomalies
        self.make_parties()
        self.normal_trading()
        self.calibrate_purchases()
        self.inject_amount_outliers(counts["amount_outlier"])
        self.inject_bursts(counts["freq_burst"])
        self.inject_new_party_large(counts["new_party_large"])
        self.inject_unusual_discounts(counts["discount_unusual"])
        self.inject_price_changes(counts["price_variation"])
        with self.extra_stream():
            self.inject_supplier_price_high(counts["supplier_price_high"])
            # a change of payment delay needs six months of earlier history and then months of
            # settled invoices: more than a year of books
            delay_shifts = counts["behaviour_shift"] // 2 if self.size.months >= 18 else 0
            self.inject_size_shifts(counts["behaviour_shift"] - delay_shifts)
            self.inject_unusual_purchases(counts["purchase_unusual"])
            if counts["near_approval_limit"]:
                self.set_approval_limit()
                payment_stories = 0
                if counts["near_approval_limit"] >= 2:
                    payment_stories = max(1, round(self.busy))
                self.inject_near_limit_invoices(counts["near_approval_limit"] - payment_stories)
            self.plan_slowdowns(delay_shifts)
        self.assign_numbers()
        self.make_payments()
        self.inject_duplicate_invoices(counts["dup_invoice_exact"], counts["dup_invoice_near"])
        self.inject_duplicate_payments(counts["dup_payment_ref"], counts["dup_payment_near"])
        with self.extra_stream():
            self.label_slowdowns()
            self.inject_related_parties(counts["related_party"])
            if counts["payment_burst"]:
                self.inject_payment_bursts(counts["payment_burst"])
            if counts["near_approval_limit"] >= 2:
                self.inject_near_limit_payments(max(1, round(self.busy)))
        self.make_bank()

        self.invoices.sort(key=lambda inv: (inv.invoice_date, inv.invoice_type, inv.party.code))
        self.payments.sort(key=lambda p: (p.payment_date, p.direction, p.party.code))
        self.bank.sort(key=lambda b: (b.txn_date, b.direction, b.description))
        self.label_related_parties()
        settings = {}
        if self.approval_limit is not None:
            settings["approval_limits"] = {
                "purchase": str(self.approval_limit), "out": str(self.approval_limit)
            }  # fmt: skip
        return Dataset(
            self.parties, self.invoices, self.payments, self.bank, self.labels, settings
        )


def generate(
    seed: int = 42, end: date = DEFAULT_END, size: str = "large", months: int | None = None
) -> Dataset:
    """`months` lengthens the history (never shortens it); None keeps the size's own."""
    return Generator(seed, end, SIZES[size].over(months)).run()


def company_plan(count: int) -> list[tuple[str, str, str]]:
    """(code, name, size) for --companies N."""
    plan = COMPANY_PLAN[:count]
    plan += [(f"CO{n}", f"Company {n}", "medium") for n in range(len(plan) + 1, count + 1)]
    return plan


# ---------- output ----------


def party_rows(data: Dataset) -> list[list]:
    return [[p.party_type, p.code, p.name, p.tax_id, p.email, p.phone] for p in data.parties]


def invoice_rows(data: Dataset) -> list[list]:
    return [
        [
            inv.invoice_type,
            inv.party.code,
            inv.invoice_number,
            inv.invoice_date,
            inv.due_date,
            inv.tax_pct,
            line.description,
            line.quantity,
            line.unit_price,
            line.discount_pct,
        ]  # fmt: skip
        for inv in data.invoices
        for line in inv.lines
    ]


def payment_rows(data: Dataset) -> list[list]:
    return [
        [
            p.direction,
            p.party.code,
            p.payment_date,
            p.amount,
            p.method,
            p.external_reference,
            p.invoice_number,
        ]  # fmt: skip
        for p in data.payments
    ]


def bank_rows(data: Dataset) -> list[list]:
    return [
        [b.txn_date, b.description, b.external_reference, b.amount, b.direction] for b in data.bank
    ]


ANSWER_KEY_COLUMNS = [
    "anomaly_type", "entity", "record_type", "party_code", "number_or_reference", "record_date",
    "amount", "related_number_or_reference", "related_date", "detail",
]  # fmt: skip


def describe(record: Invoice | Payment) -> list:
    if isinstance(record, Invoice):
        return ["invoice", record.invoice_type, record.party.code, record.invoice_number,
                record.invoice_date, record.total]  # fmt: skip
    return ["payment", record.direction, record.party.code, record.external_reference,
            record.payment_date, record.amount]  # fmt: skip


def answer_key_rows(data: Dataset) -> list[list]:
    rows = []
    for label in data.labels:
        related = describe(label.related)[3:5] if label.related else [None, None]
        rows.append([label.anomaly_type, *describe(label.record), *related, label.detail])
    return rows


def write_csv(path: Path, columns: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        writer.writerows(["" if value is None else value for value in row] for row in rows)


def write_xlsx(path: Path, columns: list[str], rows: list[list]) -> None:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("data")
    sheet.append(columns)
    for row in rows:
        sheet.append(row)  # dates stay real Excel dates; the importer must handle both
    workbook.save(path)


def write(data: Dataset, out: Path, xlsx: bool = False) -> None:
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "parties": (PARTY_COLUMNS, party_rows(data)),
        "invoices": (INVOICE_COLUMNS, invoice_rows(data)),
        "payments": (PAYMENT_COLUMNS, payment_rows(data)),
        "bank_transactions": (BANK_TRANSACTION_COLUMNS, bank_rows(data)),
    }
    for name, (columns, rows) in files.items():
        write_csv(out / f"{name}.csv", columns, rows)
        if xlsx:
            write_xlsx(out / f"{name}.xlsx", columns, rows)

    if data.settings:  # what the company would enter itself; load_generated applies it
        (out / "company_settings.json").write_text(
            json.dumps(data.settings, indent=2), encoding="utf-8"
        )
    evaluation = out / "evaluation"
    evaluation.mkdir(exist_ok=True)
    write_csv(evaluation / "answer_key.csv", ANSWER_KEY_COLUMNS, answer_key_rows(data))


def summary(data: Dataset) -> str:
    records = len(data.invoices) + len(data.payments)
    line_count = sum(len(i.lines) for i in data.invoices)
    by_type: dict[str, int] = defaultdict(int)
    for label in data.labels:
        by_type[label.anomaly_type] += 1
    lines = [
        f"parties            {len(data.parties)}",
        f"invoices           {len(data.invoices)} ({line_count} lines)",
        f"payments           {len(data.payments)}",
        f"bank transactions  {len(data.bank)}",
        f"anomalous records  {len(data.labels)} ({len(data.labels) / records:.1%} of all records)",
    ]
    lines += [f"  {name:<20} {count}" for name, count in sorted(by_type.items())]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--end", type=date.fromisoformat, default=DEFAULT_END, help="last day, YYYY-MM-DD"
    )
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--xlsx", action="store_true", help="also write Excel files")
    parser.add_argument("--months", type=int, help="a longer history, for example 36")
    parser.add_argument("--companies", type=int, default=1,
                        help="write N companies of different sizes, one folder each")  # fmt: skip
    args = parser.parse_args()

    if args.companies <= 1:
        data = generate(args.seed, args.end, months=args.months)
        write(data, args.out, args.xlsx)
        print(summary(data))
        print(f"\nImport files: {args.out}\n"
              f"Answer key:   {args.out / 'evaluation'} (never import this)")  # fmt: skip
        return

    rows = []
    for index, (code, name, size) in enumerate(company_plan(args.companies)):
        seed = args.seed + index  # the first company is the same as a single-company run
        data = generate(seed, args.end, size, args.months)
        folder = code.lower()
        write(data, args.out / folder, args.xlsx)
        rows.append([code, name, size, seed, folder])
        print(f"\n{name} ({code}, {size}, seed {seed})\n{summary(data)}")
    write_csv(args.out / "companies.csv", ["code", "name", "size", "seed", "folder"], rows)
    print(f"\nOne folder per company in {args.out}, listed in companies.csv; each answer key is "
          "in its folder's evaluation/ (never import it).\n"
          "Load them with: python -m scripts.load_generated")  # fmt: skip


if __name__ == "__main__":
    main()
