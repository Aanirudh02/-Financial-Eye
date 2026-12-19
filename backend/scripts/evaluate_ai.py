"""Score AI explanations on the golden set, or on a company's alerts (plan section 7.4).

Run from backend/:
    .venv\\Scripts\\python -m scripts.evaluate_ai                    # templates only, no AI
    .venv\\Scripts\\python -m scripts.evaluate_ai --live             # the model in .env
    .venv\\Scripts\\python -m scripts.evaluate_ai --live --company DEMO --limit 20

The golden set is synthetic. With --company the packs are built from that company's alerts:
only use --live with --company on synthetic (generated) data, because a free AI tier may keep
what it is sent. Nothing is written to the database. Record live scores in
docs/ENHANCEMENT_PLAN.md.
"""

import argparse
import json
from collections import defaultdict
from datetime import date

from sqlalchemy import select


def company_cases(code: str, limit: int):
    from app.ai.evidence import explanation_pack
    from app.ai.golden import required_facts
    from app.db.session import SessionLocal, scope_session
    from app.models import Alert, AlertSignal, Company
    from app.services.normalize import normalize_code

    with SessionLocal() as db:
        company = db.scalar(select(Company).where(Company.code == normalize_code(code)))
        if company is None:
            raise SystemExit(f"No company with code {code}.")
        scope_session(db, [company.id])
        # spread over signal types: take alerts by their strongest signal, round robin
        by_code: dict[str, list[Alert]] = defaultdict(list)
        rows = db.execute(
            select(Alert, AlertSignal.code)
            .join(AlertSignal, AlertSignal.alert_id == Alert.id)
            .where(Alert.company_id == company.id, Alert.is_active)
            .order_by(Alert.id, AlertSignal.points.desc())
        )
        seen = set()
        for alert, signal_code in rows:
            if alert.id not in seen:
                seen.add(alert.id)
                by_code[signal_code].append(alert)
        chosen = []
        while len(chosen) < limit and any(by_code.values()):
            for alerts in by_code.values():
                if alerts and len(chosen) < limit:
                    chosen.append(alerts.pop(0))
        cases = []
        for alert in chosen:
            pack = explanation_pack(db, alert, date.today())
            cases.append((pack, required_facts(pack)))
        db.rollback()
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--live", action="store_true", help="call the model set in .env")
    parser.add_argument("--company", help="use this company's alerts instead of the golden set")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--rows", action="store_true", help="print one line per case")
    parser.add_argument("--pause", type=float, default=0.0,
                        help="seconds between cases (free tiers limit requests a minute)")
    args = parser.parse_args()

    from app.ai.client import client_from_settings
    from app.ai.evaluation import evaluate
    from app.ai.golden import golden_set
    from app.core.config import get_settings

    llm = client_from_settings(get_settings()) if args.live else None
    if args.live and llm is None:
        raise SystemExit("No LLM_API_KEY in .env.")
    cases = company_cases(args.company, args.limit) if args.company else golden_set()[: args.limit]
    scores = evaluate(cases, llm, pause=args.pause)
    rows = scores.pop("rows")
    print(json.dumps(scores, indent=2))
    if args.rows:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
