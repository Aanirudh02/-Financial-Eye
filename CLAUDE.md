# Project notes

## Working rules

- Keep all project notes and memory in this repository. Do not create `MEMORY.md` or other memory files on the C: drive. Record new decisions here.
- This repository is public: no real financial records, keys or passwords.
- **"stop" = save a restore point.** When the user's message is just "stop" (or "stop and save"):
  1. Finish or undo the single edit in progress so no file is left half-written; start nothing new; stop background servers this session started.
  2. Rewrite the "Checkpoint" section below: date and time, branch, what is done, the exact next step, uncommitted files, test and build status, anything running or temporary (backups, scratch files).
  3. Commit everything on the current feature branch as `wip: checkpoint <phase> <short note>` (never on `main`, never pushed, no `.env`).
  4. Reply with the checkpoint in a few lines and the restore phrase.
- **"restore" = continue from the restore point.** Read the "Checkpoint" section, `git log -1` and `git status`, confirm the state matches, then carry on with the next step. A `wip: checkpoint` commit is folded into the phase's real commit later (`git reset --soft` on the feature branch, only with the user's approval).
- **End of every phase: hand over the next chat's prompt.** When a phase is finished (merged or awaiting review), end the reply with a ready-to-paste prompt for a new chat, in a code block, headed by the recommended model and effort (for example "Model: Opus 5.5 · Effort: high"). The prompt says which phase, which branch to create, where the plan and decisions are (this file, `docs/ENHANCEMENT_PLAN.md`), what to build, how to check it (tests, lint, build, app), and to stop for the user's review before merging. Model and effort guide (the user's plan limits rule out xhigh and max; never recommend them): AI, advanced ML, security and design work Opus 5.5 high; other phases Sonnet 5.5 high; small fixes and docs Sonnet 5.5 medium. Phase order stays 5, 6, 7, 8, 9, 10, 11 (confirmed 12 December 2026).
- If a session dies before it saved a checkpoint (for example stuck compacting), its transcript is in `C:\Users\aanir\.claude\projects\e--Finance-Eye\*.jsonl` (newest by date). Read it only, never edit it, to find the last step.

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
- Multi-company as built (Phase 4, migration `0003`): two database logins. `DATABASE_URL` is `financial_eye_app`, which does not own the tables, so row-level security applies to it; `MIGRATION_DATABASE_URL` is the owner, used only by Alembic and `scripts.setup_app_role`. The API warns at startup if its login can bypass row-level security. Requests without `X-Company-Id` get 400; a company the user is not a member of gets 404. `X-Company-Id` must stay in CORS `allow_headers`. Existing data went to company DEMO ("Demo Company"). Detection and bank auto-match locks are per company (advisory lock on the company id). Generated companies: `generate_data --companies 3` writes NORTH (large), RIVER (medium) and LAMP (tiny), one folder each, loaded with `scripts.load_generated`.
- Investigation centre as built (Phase 5, migration `0004`): statuses `open`, `in_review`, `resolved` (needs an outcome: duplicate_entry, pricing_error, suspected_fraud, other_issue) and `false_alarm` (needs a reason, stored as a note); a closed case can only be reopened into review, which clears the outcome. Migrated `confirmed` became `resolved` with outcome `other_issue`, `dismissed` became `false_alarm`. Assigning an open case without naming a status moves it to `in_review`; only admins and analysts can be assignees or change cases; a closed case cannot be reassigned. The queue hides alerts a later run no longer flags unless they are `in_review` (`include_inactive` shows all); the date filter is the flagged record's date. Attachments: PDF, PNG, JPEG, CSV, 5 MB each, 100 MB per company, content checked against the extension, stored in the database (`BYTEA`, not loaded in lists), stored type set by the server, served only as `application/octet-stream` with `Content-Disposition: attachment`, `nosniff` and CSP `sandbox`. `audit_events` is append-only (the app role has INSERT and SELECT only, RLS policies for read and insert only); events: alert changes, invoice created/updated (with a field diff)/cancelled, payment created, import finished, detection started/finished/failed (system events have no user). `created_by` on invoices and payments is null for imported rows. Login rate limit: in memory (`app/core/ratelimit.py`), 5 failures per (client address, email) or 30 per address in 15 minutes, then 429 with `Retry-After`.
- AI layer as built (Phase 6, migration `0005`): `backend/app/ai/` = `client.py` (provider interface, Gemini over httpx with the key in the `x-goog-api-key` header, one retry on 503, `FakeClient` for tests; `get_llm` dependency, None without a key), `evidence.py` (packs per company: no database ids, no emails; reviewers appear as "Reviewer 1"; text from records under `DATA_TEXT_KEYS` is data), `validate.py` (shape, citations, numbers, claims, coverage), `templates.py`, `prompts.py` (`PROMPT_VERSION` stored with every output), `service.py` (explain, report, limits), `assistant.py` (six read-only tools; no tool takes a company), `golden.py` and `evaluation.py`. Default model `gemini-flash-lite-latest` (about 1–2 s a call; the Flash alias took 55 s), timeout 90 s. Validator rules: allowed reference codes are only records the service looked up for the company (`pack.refs`), never codes found in text; numbers must equal a pack value rounded to the decimals written (no relative tolerance); text under data keys is removed before the checks, so names cannot inject claims, codes or numbers; any "fraud" word fails unless negated before it in the sentence, and "suspected fraud" passes only when the case is resolved with outcome `suspected_fraud`. One retry with the reasons, then the template. `ai_outputs` is append-only (INSERT and SELECT for the app role, RLS read/insert policies) and stores every model call's attempts; without a key nothing is stored. Only a validated AI explanation is cached (`alerts.explanation_id`, a composite FK); a run with changed signals or any status/outcome change clears it. Reports are never cached. Any member (viewers too) may explain, report and ask. Limits: 10 model requests a minute per user (429), 300 a day per company (counted as `ai_outputs.called_model` rows; above it explanations and reports use templates, questions get 429). Questions without a key: 503. The free Gemini tier rate-limits bursts (the evaluation script has `--pause`).

## Where things are

- Plan: [docs/ENHANCEMENT_PLAN.md](docs/ENHANCEMENT_PLAN.md) (current, Phases 4–11), [docs/PHASE_ROADMAP.md](docs/PHASE_ROADMAP.md), [docs/MASTER_PLAN.md](docs/MASTER_PLAN.md) (MVP)
- How to run: [README.md](README.md)

## Checkpoint (12 December 2026, Phase 6 built, awaiting the user's review)

- Phase 5 was merged into `main` (merge commit `19d9066`) and pushed on 12 December 2026, with the user's approval.
- Branch `feature/phase-6` (from `main`): Phase 6 is one commit; nothing merged or pushed. Do not merge until the user has reviewed the app.
- Done: migration `0005_ai_outputs` (applied to the development database; it holds 3 AI outputs from the smoke test), `app/ai/`, `POST /alerts/{id}/explain`, `POST /alerts/{id}/report`, `GET /assistant/status`, `POST /assistant/ask`, frontend (Explanation panel on the case page, `/investigation/:id/report` with print styles, Assistant page and nav link, `AiText` component), tests, README, plan section 7.4 results.
- State: 305 backend tests pass, ruff check clean, frontend builds. Live check with the real key: golden set 30/32 answered cases passed first try, 2 on retry, 0 forbidden claims; the real API explained, reported and answered on DEMO in 1–2 s each. Not clicked through in a browser by Claude: the user's review is the first real UI check.
- Running: API on port 8001 (restarted by this session without reload; logs `api.out.log` / `api.err.log` in the scratchpad `C:\Users\aanir\AppData\Local\Temp\claude\s\414434742119\scratchpad`), Vite on 5180 (not started by this session).
- Next step: the user reviews at http://localhost:5180 (admin@example.com, company DEMO). Then, with approval, merge into `main` and push. After that Phase 7 (UI design), Opus 5.5 high.
- Development database backup from before migration `0005`: `C:\Users\aanir\AppData\Local\Temp\claude\s\414434742119\scratchpad\financial_eye_before_0005.dump` (temporary folder, may be cleared).
- Edit scripts: write files with the Edit tool or Python with explicit `utf-8`; Python heredocs fail with Windows paths (`\U`) and turn `\n` inside strings into real newlines, so use the Edit tool for such text.

## Where we left off (12 December 2026, Phase 5 merged, Phase 6 awaiting review)

- Phases 1 and 2 are merged into `main` and pushed to GitHub.
- Phase 3 (detection) is merged into `main` and pushed: nine rules, Isolation Forest, scoring, alert upsert, run endpoints (`/detection/runs`), evaluation script, Detection page with run history; the dashboard and party "open flags" figures now count real alerts. 168 backend tests pass; the frontend builds.
- On seed 42: 165 of 166 planted records caught (all duplicates), top-50 precision 92%, 94% of High alerts planted. Known false positives: seasonal electricity bills (PRICE_VARIATION) and normal invoices inside a planted burst.
- The local database has four detection runs (runs 1 to 3 show about 0.1 s because they ran before the timing fix) and 307 active alerts.
- The user approved an enhancement roadmap (multi-company, forecasting, risk profiles, advanced transaction analysis, advanced ML, investigation centre, AI). The plan is in `docs/ENHANCEMENT_PLAN.md`. New order: 4 multi-company, 5 investigation centre, 6 AI, 7 UI design, 8 risk profiles and new rules, 9 advanced ML, 10 forecasting, 11 reports, hardening and deployment.
- Phase 4 (multi-company foundation) is merged into `main` and pushed (12 December 2026). The development database is migrated to `0003`: all existing data is in company DEMO with totals unchanged, and `admin@example.com` is superuser and DEMO admin. Evaluation on three generated companies: NORTH 165/166, RIVER 60/60, LAMP 6/7 planted records caught.
- Phase 5 (investigation centre) is merged into `main` and pushed (12 December 2026).
- Phase 6 (AI) is built on `feature/phase-6` and awaits review (see the Checkpoint).
- Gemini key: in `.env` as `LLM_API_KEY` (never committed). Phase 6 uses `gemini-flash-lite-latest` (1–2 s a call on 12 December 2026); `gemini-flash-latest` took about 55 s for a trivial prompt. The 2.5 models are closed to new users.
- Parked (11 December 2026): a draft alert service and AI layer written for the old plan is on branch `wip/alerts-ai-draft` (one commit, untested, not for merging). Its Gemini client, citation idea and template explanations were reused (rewritten) in Phase 6, so the branch can be deleted. Branch `phase-4-investigation` holds nothing beyond `main` and can be deleted.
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
- Port 8000 may be taken by another local project (a Laravel `php -S 127.0.0.1:8000` for `E:\My_Tracker`); do not stop it. Then run the API on 8001 and start the frontend with `VITE_API_BASE_URL=http://localhost:8001/api/v1`.
- Docker Desktop does not start on its own after a reboot: start it, then `docker compose up -d`, before tests or the API.
- Tests can get signed-in headers with the `headers_for(role)` fixture in `conftest.py`.
