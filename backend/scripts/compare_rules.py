"""Run detection twice on one company, without and with the Phase 8 rules, and score both.

Run from backend/ after loading a generated dataset (see scripts/load_generated.py):
    .venv\\Scripts\\python -m scripts.compare_rules --company P8A --answer-key PATH

The first run switches the six Phase 8 rules off (`RuleParams.disabled`), the second uses the
default settings. Both are scored against the answer key. Alerts are upserted, so the company is
left with the result of the second run.
"""

import argparse
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal, scope_session
from app.ml.params import DetectionParams, RuleParams
from app.ml.runner import detect, start_run
from app.models import Company
from app.services.normalize import normalize_code
from scripts.evaluate_detection import DEFAULT_KEY, OWN_RULE, evaluate, read_answer_key

NEW_CODES = tuple(OWN_RULE.values())


def run_and_score(company_id: int, params: DetectionParams, answers: list[dict]):
    with SessionLocal() as db:
        scope_session(db, [company_id])
        run = start_run(db, company_id, params)
        db.flush()
        detect(db, company_id, run.id, params)
        run.status = "done"
        db.flush()
        report = evaluate(db, company_id, answers)
        db.commit()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--company", required=True)
    parser.add_argument("--answer-key", type=Path, default=DEFAULT_KEY / "answer_key.csv")
    args = parser.parse_args()
    with SessionLocal() as db:
        company = db.scalar(select(Company).where(Company.code == normalize_code(args.company)))
        if company is None:
            raise SystemExit(f"No company with code {args.company}.")
        company_id = company.id
    answers = read_answer_key(args.answer_key)
    off = DetectionParams(rules=RuleParams(disabled=NEW_CODES))
    before = run_and_score(company_id, off, answers)
    after = run_and_score(company_id, DetectionParams(), answers)
    print("=== BEFORE: the six new rules switched off ===")
    print("\n".join(before.lines()))
    print("\n=== AFTER: default settings ===")
    print("\n".join(after.lines()))


if __name__ == "__main__":
    main()
