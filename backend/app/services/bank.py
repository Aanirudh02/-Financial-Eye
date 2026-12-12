"""Match bank statement lines to recorded payments.

A line matches a payment with the same direction and amount, dated from 2 days before to 5 days
after the payment (cheques take a few days to clear). A matching reference decides between
candidates and a different reference rules a payment out; otherwise a line is matched only when
exactly one payment fits. Ambiguous lines
are left for a person, because a wrong match would hide a duplicate payment.
"""

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import BankTransaction, Payment
from app.services.normalize import normalize_reference

DAYS_BEFORE_PAYMENT = 2
DAYS_AFTER_PAYMENT = 5
# any fixed number: with the company id, makes concurrent auto-match runs of one company wait
AUTO_MATCH_LOCK = 4_817_001


def auto_match(db: Session, company_id: int) -> tuple[int, int]:
    """Returns (lines matched now, lines still unmatched). The caller commits."""
    db.execute(
        text("SELECT pg_advisory_xact_lock(:key, CAST(:company AS integer))"),
        {"key": AUTO_MATCH_LOCK, "company": company_id},
    )
    lines = list(
        db.scalars(
            select(BankTransaction)
            .where(
                BankTransaction.company_id == company_id,
                BankTransaction.matched_payment_id.is_(None),
            )
            .order_by(BankTransaction.txn_date, BankTransaction.id)
        )
    )
    if not lines:
        return 0, 0

    taken = select(BankTransaction.matched_payment_id).where(
        BankTransaction.company_id == company_id,
        BankTransaction.matched_payment_id.is_not(None),
    )
    first = min(line.txn_date for line in lines) - timedelta(days=DAYS_AFTER_PAYMENT)
    last = max(line.txn_date for line in lines) + timedelta(days=DAYS_BEFORE_PAYMENT)
    payments = db.scalars(
        select(Payment).where(
            Payment.company_id == company_id,
            Payment.method != "cash",
            Payment.payment_date.between(first, last),
            Payment.id.not_in(taken),
        )
    )
    by_amount: dict[tuple, list[Payment]] = defaultdict(list)
    for payment in payments:
        by_amount[(payment.direction, payment.amount)].append(payment)

    used: set[int] = set()
    matched = 0
    for line in lines:
        candidates = [
            p
            for p in by_amount.get((line.direction, line.amount), [])
            if p.id not in used
            and -DAYS_BEFORE_PAYMENT <= (line.txn_date - p.payment_date).days <= DAYS_AFTER_PAYMENT
        ]
        reference = normalize_reference(line.external_reference)
        same_reference = [
            p
            for p in candidates
            if reference and normalize_reference(p.external_reference) == reference
        ]
        # two different references mean two different payments
        no_conflict = [
            p for p in candidates if not reference or not normalize_reference(p.external_reference)
        ]
        if same_reference:
            choice = min(same_reference, key=lambda p: abs((line.txn_date - p.payment_date).days))
        elif len(no_conflict) == 1:
            choice = no_conflict[0]
        else:
            continue
        line.matched_payment_id = choice.id
        used.add(choice.id)
        matched += 1
    db.flush()
    return matched, len(lines) - matched
