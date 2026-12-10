# Project notes

## Working rules

- Keep all project notes and memory in this repository. Do not create `MEMORY.md` or other memory files on the C: drive. Record new decisions here.
- This repository is public: no real financial records, keys or passwords.

## Decisions

- Build with generated data first. Real data is preferred as a truer test and will be tried after the MVP works.
  - Sales candidate: [UCI Online Retail II](https://archive.ics.uci.edu/dataset/502/online+retail+ii) (CC BY 4.0, no payment records).
  - Purchase candidate: supplier payment CSVs published by public bodies.
  - Generated data is still needed to measure what detection misses.
- The LLM is optional: everything except free-form questions must work without a key.
- A party's code is required, stored upper-case and unique; imports refer to parties by code. Type and code cannot be edited after creation.
- Name matching uses `normalize_name`: Unicode-aware (keeps letters, marks and digits in any script), case-folded, punctuation dropped.
- Import files: invoices have one row per line item with the invoice fields repeated; totals are never imported but computed from lines with `compute_amounts`. Payments name at most one invoice. Columns are in `app/importers/columns.py`.
- Payment allocation (importer and form): a payment is allocated at most up to an invoice's balance; a payment with nothing left to allocate is stored unallocated, not rejected (duplicate payments must be storable). When an imported invoice number matches several invoices of the party, the oldest with a balance is used. All changes to `amount_paid` and status go through `app/services/ledger.py`.
- Invoices keep the entered `tax_pct` (migration `0002`) so editing shows the rate typed, not one rebuilt from rounded tax. Invoice type never changes; the party cannot change once payments are allocated; the total cannot drop below the amount paid.
- An invoice with payments allocated cannot be cancelled (there is no way to remove allocations yet). Cancelled invoices count nowhere.
- Duplicates typed into the invoice or payment form are saved with warnings, never blocked.
- Bank auto-match: same direction and amount, bank date 2 days before to 5 days after the payment, cash excluded. A matching reference decides; a different reference rules a payment out; otherwise only a single candidate is matched. Ambiguous lines are left for a person.
- Dashboard: sales, purchases, money received and paid follow the date range; receivables, payables, overdue, ageing and unallocated are balances today, whatever the range. "Today" comes from the `today` dependency in `app/api/deps.py` (tests override it with `set_today`).
- Detection compares unit prices per invoice type and item: sales and purchase prices of the same item differ by design (purchases are about 68% of the sales price).
- Generated data goes to `data/generated/` (gitignored); the answer key is in `data/generated/evaluation/` and is read only by evaluation. Purchases are calibrated to about 72% of sales.
- `invoices.amount_paid` has no upper bound (only `>= 0`). The importer never allocates more than an invoice's balance, so overpayment shows as unallocated payments; the relaxed check is kept as a safety margin.
- Import is all-or-nothing by default: a file with any invalid row imports nothing. `skip_invalid` saves only the valid rows (status `completed_with_errors`). Reason: duplicate invoices must be accepted, so re-uploading a corrected file after a partial import would duplicate rows.

## Where things are

- Plan: [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) and [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md)
- How to run: [README.md](README.md)

## Where we left off (10 December 2026, Phase 2 merged)

- Phases 1 and 2 are merged into `main` locally (not pushed). Phase 2: invoice, payment, bank and dashboard endpoints; party summary; migration `0002`; pages for the dashboard, invoices (list, detail, form), payments (list, detail, form), bank statement with auto-match, and party detail. 148 backend tests pass; the frontend builds.
- The local database is migrated to `0002`. Auto-match has not been run on it yet.
- Not built (optional in the plan): manual bank match/unmatch screen; risk distribution chart.
- UI plan: during Phases 3 and 4, fix only real problems and keep new screens in the current simple style. A full design pass (colours, spacing, dashboard polish, dark mode, mobile) comes as its own phase after Phase 4, before deployment.
- Next: Phase 3 (detection), but only when the user says to start it.
- The local database holds the seed-42 generated data, imported through the importer, and a local admin `admin@example.com` (password given to the user in chat, not stored here). Uploading the same generated files again is refused as a duplicate; use another `--seed` or reset the database.
- Postponed: rate limit on login to Phase 5 as planned.

## Environment notes

- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
- Tests run against `financial_eye_test`, created and migrated automatically; they never touch the development database.
- `uvicorn --reload` on this machine sometimes misses changes to `app/main.py`; restart the server if a change does not show.
- Tests can get signed-in headers with the `headers_for(role)` fixture in `conftest.py`.
