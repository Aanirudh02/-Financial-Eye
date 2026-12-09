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
- `invoices.amount_paid` has no upper bound (only `>= 0`). A duplicate payment can overpay an invoice, and that row must be storable so detection can flag it.

## Where things are

- Plan: [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) and [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md)
- How to run: [README.md](README.md)

## Where we left off (9 December 2026)

Phase 1 is in progress on the local branch `feature/phase-1`, uncommitted.

- Done and committed: database models and migration `0001` with schema tests; login (backend endpoints, `CurrentUser`/`Writer` guards in `app/api/deps.py`, `scripts/create_user.py`, frontend login page, auth store and route guard).
- Done, not yet committed: customers and suppliers. `GET/POST /parties`, `GET/PATCH /parties/{id}`, list helpers in `app/api/pagination.py` (reuse for every list), name cleaning in `app/services/normalize.py` (reuse in import and detection), `tests/test_parties.py`. Frontend parties page with tabs, search, pages and an add/edit form, plus header navigation. Checked with curl; the frontend has not yet been tried in a browser.
- Tests can get signed-in headers with the `headers_for(role)` fixture in `conftest.py`.
- Not yet done: data generator; CSV/Excel import; import page.
- Postponed: `/parties/{id}/summary` to Phase 2 (needs invoices and payments); rate limit on login to Phase 5 as planned.
- Next: the synthetic data generator, then CSV/Excel import.
- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
