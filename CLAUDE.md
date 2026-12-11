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
- Enhancement decisions (11 December 2026, details in `docs/ENHANCEMENT_PLAN.md`):
  - Tenancy: shared tables with `company_id`, request header `X-Company-Id`, membership check (unknown company → 404), PostgreSQL row-level security as a safety net, composite foreign keys. Roles are per company; `users.role` becomes memberships plus `is_superuser`. The consolidated view covers only the user's own companies.
  - No ML data pooling across companies; small companies fall back to rules and the statistical detector.
  - No new services; new library only `xgboost` (CPU), kept only if it beats scikit-learn's gradient boosting. SHAP via XGBoost's own `pred_contribs`. Forecasting in NumPy.
  - Alert statuses become open, in_review, resolved (with an outcome), false_alarm. Resolved and false alarm are the labels for feedback learning.
  - AI sees only evidence packs built by services; every output is validated (citations, numbers, no confirmed-fraud claims) with retry and template fallback.
  - ML evaluation: seeds 42 (develop), 7 (validate), 1234 (test, looked at once); months 1–24 train, 25–30 validate, 31–36 test. Known leaks to fix first: new-party percentile over all invoices, Isolation Forest fitted on the whole period.
- Detection compares unit prices per invoice type and item: sales and purchase prices of the same item differ by design (purchases are about 68% of the sales price).
- Detection lives in `backend/app/ml/` (params, frames, rules, anomaly, scoring, runner). Thresholds were tuned on seed 42 and checked on seed 7; the tuned values and evaluation results are in `docs/ML_PIPELINE.md`. For a duplicate pair the later record is flagged. Isolation Forest groups: sales invoices, purchase invoices, payments in, payments out.
- Alerts are upserted per record: a run never changes status or notes; it clears the cached explanation only when the signals change; alerts no longer flagged become inactive, not deleted.
- Runs execute as a FastAPI background task with their own session (`session_factory` dependency; tests override it). One run at a time; a run still "running" after 30 minutes is treated as dead. Run times use `clock_timestamp()`, because `now()` is the transaction start.
- Generated data goes to `data/generated/` (gitignored); the answer key is in `data/generated/evaluation/` and is read only by evaluation. Purchases are calibrated to about 72% of sales.
- `invoices.amount_paid` has no upper bound (only `>= 0`). The importer never allocates more than an invoice's balance, so overpayment shows as unallocated payments; the relaxed check is kept as a safety margin.
- Import is all-or-nothing by default: a file with any invalid row imports nothing. `skip_invalid` saves only the valid rows (status `completed_with_errors`). Reason: duplicate invoices must be accepted, so re-uploading a corrected file after a partial import would duplicate rows.

## Where things are

- Plan: [docs/ENHANCEMENT_PLAN.md](docs/ENHANCEMENT_PLAN.md) (current, Phases 4–11), [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md), [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) (MVP)
- How to run: [README.md](README.md)

## Where we left off (11 December 2026, enhancement plan approved)

- Phases 1 and 2 are merged into `main` and pushed to GitHub.
- Phase 3 (detection) is merged into `main` and pushed: nine rules, Isolation Forest, scoring, alert upsert, run endpoints (`/detection/runs`), evaluation script, Detection page with run history; the dashboard and party "open flags" figures now count real alerts. 168 backend tests pass; the frontend builds.
- On seed 42: 165 of 166 planted records caught (all duplicates), top-50 precision 92%, 94% of High alerts planted. Known false positives: seasonal electricity bills (PRICE_VARIATION) and normal invoices inside a planted burst.
- The local database has four detection runs (runs 1 to 3 show about 0.1 s because they ran before the timing fix) and 307 active alerts.
- The user approved an enhancement roadmap (multi-company, forecasting, risk profiles, advanced transaction analysis, advanced ML, investigation centre, AI). The plan is in `docs/ENHANCEMENT_PLAN.md`; nothing of it is built. New order: 4 multi-company, 5 investigation centre, 6 AI, 7 UI design, 8 risk profiles and new rules, 9 advanced ML, 10 forecasting, 11 reports, hardening and deployment.
- Next: Phase 4 (multi-company foundation), only when the user says so. The user is getting a Gemini API key; it goes in `.env` as `LLM_API_KEY`, never committed.
- UI plan: until Phase 7, fix only real problems and keep new screens in the current simple style. Phase 7 is the full design pass (after investigation and AI, as agreed), so Phases 8–10 are built in the final style.
- UI wishes from the user for the design phase (Phase 7):
  - Pagination as `<` `>` buttons with a rows-per-page picker (10/25/50/100) and "1–10 of N".
  - Edit opens in a dialog; every list row has edit and delete actions.
  - General CSS polish.
  - "Delete" needs care: invoices are cancelled, not deleted, and only with no payments allocated; a party can be deleted only if it has no records.
- Decided (10 December 2026): the theme is **Emerald Ledger**, with both a light and a dark mode (a switch in the header, defaulting to the system setting, choice remembered). Light: navigation #0b3b2e, primary #047857, background #f5f8f6, cards #ffffff, text #10231b. Dark mode is an emerald version built like the Midnight preview, validated for contrast. Rules: the "Paid" badge is not green (teal or slate), so green belongs to the brand; destructive buttons (delete, cancel) are red; High/Overdue red and Medium amber keep their meaning; charts keep blue for customers and orange for suppliers. Colours live in one set of theme variables, not scattered through components.
- Not built (optional in the plan): manual bank match/unmatch screen; risk distribution chart.
- The local database holds the seed-42 generated data, imported through the importer, and a local admin `admin@example.com` (password given to the user in chat, not stored here). Uploading the same generated files again is refused as a duplicate; use another `--seed` or reset the database.
- Postponed: rate limit on login to Phase 5 as planned.

## Environment notes

- Docker Desktop is installed per-user: `%LOCALAPPDATA%\Programs\DockerDesktop\Docker Desktop.exe`.
- Tests run against `financial_eye_test`, created and migrated automatically; they never touch the development database.
- `uvicorn --reload` on this machine is unreliable: it has missed changes to `app/main.py` and once logged a reload without starting the new process, so old code kept running. Restart the server after backend changes, or run without `--reload`.
- Tests can get signed-in headers with the `headers_for(role)` fixture in `conftest.py`.
