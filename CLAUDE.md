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
- `invoices.amount_paid` has no upper bound (only `>= 0`). A duplicate payment can overpay an invoice, and that row must be storable so detection can flag it.

## Where things are

- Plan: [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) and [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md)
- How to run: [README.md](README.md)

## Where we left off (9 December 2026)

Phase 1 is in progress on the local branch `feature/phase-1`, uncommitted.

- Done and committed: database models and migration `0001`, schema tests (`tests/test_schema.py`; the `db` fixture in `conftest.py` rolls back each test).
- Done, not yet committed: login. Backend `POST /auth/login`, `GET /auth/me`, the `CurrentUser` and `Writer` dependencies in `app/api/deps.py`, `scripts/create_user.py`, `tests/test_auth.py`. Frontend login page, auth store, route guard and sign-out button. Checked with curl against a running server; not yet tried in a browser.
- Not yet done: customers and suppliers; data generator; CSV/Excel import; layout, import and parties pages.
- Postponed to Phase 5 as planned: rate limit on login.
- Next: customers and suppliers (`/parties`), then the data generator.
- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
