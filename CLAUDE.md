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

- Done: database models in `backend/app/models/`; migration `0001_initial_schema.py` reviewed, applied, reversed and checked against the models (`alembic check`); schema tests in `backend/tests/test_schema.py` (rolled back by the `db` fixture in `conftest.py`).
- Not yet done: login; customers and suppliers; data generator; CSV/Excel import; frontend pages.
- Next: login (users, password hashing, JWT), then customers and suppliers.
- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
