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
- Importer, still to build: a payment naming an invoice is allocated up to the invoice's balance; a payment with nothing left to allocate is stored unallocated, not rejected (duplicate payments must be storable). When an invoice number matches several invoices of the party, use the oldest with a balance.
- Detection compares unit prices per invoice type and item: sales and purchase prices of the same item differ by design (purchases are about 68% of the sales price).
- Generated data goes to `data/generated/` (gitignored); the answer key is in `data/generated/evaluation/` and is read only by evaluation. Purchases are calibrated to about 72% of sales.
- `invoices.amount_paid` has no upper bound (only `>= 0`). A duplicate payment can overpay an invoice, and that row must be storable so detection can flag it.

## Where things are

- Plan: [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) and [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md)
- How to run: [README.md](README.md)

## Where we left off (9 December 2026)

Phase 1 is in progress on the local branch `feature/phase-1`, uncommitted.

- Done and committed: database models and migration `0001` with schema tests; login (`CurrentUser`/`Writer` guards in `app/api/deps.py`, `scripts/create_user.py`, frontend login); customers and suppliers (`/parties`, list helpers in `app/api/pagination.py`, frontend parties page). The frontend has not yet been tried in a browser.
- Done, not yet committed: data generator `backend/scripts/generate_data.py` (tests in `tests/test_generate_data.py`). Import file columns in `app/importers/columns.py`; invoice arithmetic in `app/services/invoice_math.py`; `normalize_invoice_number`.
- Tests can get signed-in headers with the `headers_for(role)` fixture in `conftest.py`.
- Not yet done: CSV/Excel import (backend and import page); a small hand-made sample file with deliberate bad rows.
- Postponed: `/parties/{id}/summary` to Phase 2 (needs invoices and payments); rate limit on login to Phase 5 as planned.
- Next: CSV/Excel import.
- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
