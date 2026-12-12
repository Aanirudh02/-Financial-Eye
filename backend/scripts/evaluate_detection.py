"""Score the latest detection results against the generator's answer key.

Run from backend/ after importing a generated dataset into a company and running detection:
    .venv\\Scripts\\python -m scripts.evaluate_detection --company DEMO [--answer-key PATH]

This is the only code that reads the answer key. The numbers show the pipeline finds the patterns
the generator plants; they do not measure real-world fraud accuracy
(docs/ML_PIPELINE.md, section 6).
"""

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, AlertSignal, Company, Invoice, Party, Payment
from app.services.normalize import normalize_invoice_number, normalize_reference

DEFAULT_KEY = Path(__file__).resolve().parents[2] / "data" / "generated" / "evaluation"
TOP_N = 50


@dataclass
class Report:
    labelled: int
    unmatched_labels: int
    recall_by_type: dict[str, tuple[int, int]]  # type -> (caught, total)
    alerts: int
    precision_top_n: float
    high_alerts: int
    high_precision: float
    false_positives_by_code: dict[str, int] = field(default_factory=dict)

    def lines(self) -> list[str]:
        out = [
            f"labelled records   {self.labelled} "
            f"({self.unmatched_labels} not found in the database)"
        ]
        out.append("recall by anomaly type (caught / planted):")
        for name, (caught, total) in sorted(self.recall_by_type.items()):
            out.append(f"  {name:<20} {caught:>3} / {total:<3} {caught / total:6.0%}")
        caught = sum(c for c, _ in self.recall_by_type.values())
        total = sum(t for _, t in self.recall_by_type.values())
        out.append(f"  {'all':<20} {caught:>3} / {total:<3} {caught / max(total, 1):6.0%}")
        out.append(f"active alerts      {self.alerts}")
        out.append(f"precision, top {TOP_N}  {self.precision_top_n:.0%}")
        out.append(
            f"High alerts        {self.high_alerts}, {self.high_precision:.0%} of them planted"
        )
        if self.false_positives_by_code:
            out.append("signals on records that were not planted:")
            for code, count in sorted(self.false_positives_by_code.items(), key=lambda kv: -kv[1]):
                out.append(f"  {code:<20} {count}")
        return out


def _label_index(db: Session, company_id: int) -> dict[tuple, list[tuple[str, int]]]:
    """(entity, kind, party, normalised number or reference, date, amount) -> records."""
    index: dict[tuple, list[tuple[str, int]]] = defaultdict(list)
    for invoice, code in db.execute(
        select(Invoice, Party.code)
        .join(Party, Party.id == Invoice.party_id)
        .where(Invoice.company_id == company_id, Invoice.status != "cancelled")
    ):
        key = ("invoice", invoice.invoice_type, code, invoice.invoice_number_normalized,
               str(invoice.invoice_date), invoice.total)  # fmt: skip
        index[key].append(("invoice", invoice.id))
    for payment, code in db.execute(
        select(Payment, Party.code)
        .join(Party, Party.id == Payment.party_id)
        .where(Payment.company_id == company_id)
    ):
        key = ("payment", payment.direction, code, normalize_reference(payment.external_reference),
               str(payment.payment_date), payment.amount)  # fmt: skip
        index[key].append(("payment", payment.id))
    return index


def evaluate(db: Session, company_id: int, answer_rows: list[dict]) -> Report:
    """Compare one company's active alerts with the answer key generated for that company."""
    index = _label_index(db, company_id)
    planted: dict[tuple[str, int], str] = {}
    by_type: dict[str, list[tuple[str, int] | None]] = defaultdict(list)
    unmatched = 0
    for row in answer_rows:
        number = row["number_or_reference"] or ""
        normalized = (
            normalize_invoice_number(number)
            if row["entity"] == "invoice"
            else normalize_reference(number)
        )
        key = (row["entity"], row["record_type"], row["party_code"], normalized,
               row["record_date"], Decimal(row["amount"]))  # fmt: skip
        found = [record for record in index.get(key, []) if record not in planted]
        if not found:
            unmatched += 1
            by_type[row["anomaly_type"]].append(None)
            continue
        planted[found[0]] = row["anomaly_type"]
        by_type[row["anomaly_type"]].append(found[0])

    alerts = list(
        db.scalars(
            select(Alert)
            .where(Alert.company_id == company_id, Alert.is_active)
            .order_by(Alert.risk_score.desc(), Alert.id)
        )
    )
    alerted = {(a.entity_type, a.entity_id) for a in alerts}
    recall = {
        name: (sum(1 for record in records if record in alerted), len(records))
        for name, records in by_type.items()
    }
    top = alerts[:TOP_N]
    high = [a for a in alerts if a.risk_level == "high"]

    false_positive_ids = [a.id for a in alerts if (a.entity_type, a.entity_id) not in planted]
    by_code: dict[str, int] = defaultdict(int)
    if false_positive_ids:
        for (code,) in db.execute(
            select(AlertSignal.code).where(AlertSignal.alert_id.in_(false_positive_ids))
        ):
            by_code[code] += 1

    def share(subset: list[Alert]) -> float:
        hits = sum(1 for a in subset if (a.entity_type, a.entity_id) in planted)
        return hits / len(subset) if subset else 0.0

    return Report(
        labelled=len(answer_rows),
        unmatched_labels=unmatched,
        recall_by_type=recall,
        alerts=len(alerts),
        precision_top_n=share(top),
        high_alerts=len(high),
        high_precision=share(high),
        false_positives_by_code=dict(by_code),
    )


def read_answer_key(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as file:
        return list(csv.DictReader(file))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--company", default="DEMO", help="company code (default DEMO)")
    parser.add_argument("--answer-key", type=Path, default=DEFAULT_KEY / "answer_key.csv")
    args = parser.parse_args()

    from app.db.session import SessionLocal, scope_session
    from app.services.normalize import normalize_code

    with SessionLocal() as db:
        company = db.scalar(select(Company).where(Company.code == normalize_code(args.company)))
        if company is None:
            raise SystemExit(f"No company with code {args.company}.")
        scope_session(db, [company.id])
        report = evaluate(db, company.id, read_answer_key(args.answer_key))
    print(f"Company: {company.name} ({company.code})")
    print("\n".join(report.lines()))
    print("\nThese numbers test the pipeline on planted patterns, not real-world accuracy.")


if __name__ == "__main__":
    main()
