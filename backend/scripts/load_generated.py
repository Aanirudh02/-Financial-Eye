"""Load generated companies into the database, through the same importer as uploads.

Run from backend/ after `python -m scripts.generate_data --companies 3`:
    .venv\\Scripts\\python -m scripts.load_generated --user admin@example.com --detect

Reads data/generated/companies.csv, creates each company that does not exist yet, makes the user
an admin of it, applies its company_settings.json (approval limits), imports its parties, invoices,
payments and bank transactions, and with --detect runs detection for it. A file a company
already imported is refused, as in the app.
For a single-company dataset (no companies.csv), name the company with --company and
--company-name.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

from sqlalchemy import select

from app.db.session import SessionLocal, scope_session
from app.ml.params import DetectionParams
from app.ml.runner import execute_run, start_run
from app.models import CompanySettings, DetectionRun
from app.services.companies import add_member, create_company, find_company, membership
from app.services.imports import AlreadyImportedError, run_import
from app.services.users import find_by_email
from scripts.generate_data import DEFAULT_OUT

FILES = [
    ("parties", "parties"),
    ("invoices", "invoices"),
    ("payments", "payments"),
    ("bank-transactions", "bank_transactions"),
]


def load_company(code: str, name: str, folder: Path, email: str, detect: bool) -> None:
    with SessionLocal() as db:
        user = find_by_email(db, email)
        if user is None:
            sys.exit(f"No user {email}. Create one with scripts/create_user.py first.")
        company = find_company(db, code) or create_company(db, code, name)
        if membership(db, company.id, user.id) is None:
            add_member(db, company, user, "admin")
        scope_session(db, [company.id])
        settings_file = folder / "company_settings.json"
        if settings_file.exists():  # what the company would enter in its settings (see the docs)
            wanted = json.loads(settings_file.read_text(encoding="utf-8"))
            settings = db.scalar(
                select(CompanySettings).where(CompanySettings.company_id == company.id)
            )
            settings.approval_limits = wanted.get("approval_limits", {})
        db.commit()
        print(f"\n{company.name} ({company.code}) from {folder}")
        for entity, file_name in FILES:
            path = folder / f"{file_name}.csv"
            try:
                batch = run_import(db, company.id, user, entity, path.name, path.read_bytes(),
                                   skip_invalid=False)  # fmt: skip
            except AlreadyImportedError as error:
                db.rollback()
                print(f"  {file_name:<18} skipped: {error}")
                continue
            db.commit()
            print(f"  {file_name:<18} {batch.status}: {batch.rows_imported} rows")
            for problem in batch.errors[:5]:
                print(f"    row {problem['row']}: {problem['message']}")
        if detect:
            run = start_run(db, company.id, DetectionParams())
            db.commit()
            run_id = run.id
    if detect:
        execute_run(SessionLocal, company.id, run_id, DetectionParams())
        with SessionLocal() as db:
            scope_session(db, [company.id])
            run = db.get(DetectionRun, run_id)
            note = f": {run.error}" if run.error else ""
            print(f"  detection run #{run.id} {run.status}, {run.alerts_raised} flagged{note}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folder", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--user", required=True, help="the user who uploads (made an admin)")
    parser.add_argument("--company", help="company code, for a single-company folder")
    parser.add_argument("--company-name", help="its name, if the company must be created")
    parser.add_argument("--detect", action="store_true", help="run detection after loading")
    args = parser.parse_args()

    listing = args.folder / "companies.csv"
    if listing.exists():
        with listing.open(encoding="utf-8") as file:
            for row in csv.DictReader(file):
                load_company(row["code"], row["name"], args.folder / row["folder"], args.user,
                             args.detect)  # fmt: skip
    elif args.company:
        load_company(args.company, args.company_name or args.company, args.folder, args.user,
                     args.detect)  # fmt: skip
    else:
        sys.exit(f"No companies.csv in {args.folder}; give --company for a single dataset.")


if __name__ == "__main__":
    main()
