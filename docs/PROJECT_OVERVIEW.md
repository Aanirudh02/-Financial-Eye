# Project Overview

Written 20 December 2026, after Phase 10 was merged; brought up to date on 21 December 2026 (Phase 11b). This is the one document that describes the whole of Financial Eye: what it is for, the technology, how the pieces fit, how the data flows, how we work. It describes what is **built**, and it points to the detailed documents instead of repeating them. Where a plan and the code differ, the code is described here.

Deployment is **not decided** (section 14). Nothing here assumes a host.

## 1. What Financial Eye is

A web application for a small or medium business, or for an accountant looking after several. A user:

1. **Imports** customers, suppliers, sales invoices, purchase invoices, payments and bank lines from CSV or Excel, or types them in.
2. **Sees the position**: sales, purchases, receivables, payables, overdue amounts, ageing, money received and paid, per company or all of the user's companies added up.
3. **Gets flags**: every invoice and payment is checked by rules and statistical models; the suspicious ones get a score from 0 to 100 and the reasons.
4. **Investigates**: a flag becomes a case that can be assigned, noted, given attachments and closed with an outcome. Every change is audited.
5. **Asks the AI** to explain a case, write an investigation report or answer a question about the books. Every AI text is checked against the records before it is shown.
6. **Looks ahead**: a six-month forecast of sales, purchases and cash, with a range and the error the method made on the past.

**A flag means "worth reviewing".** The system never says that something is fraud, and the validator rejects AI text that does.

The project is public, and every record in it is generated. There is no real financial data and there are no real keys in the repository.

## 2. Technology

| Layer | Technology | Notes |
|---|---|---|
| Frontend | Vue 3.5, TypeScript 6, Vite 8, Tailwind CSS 4, Pinia, Vue Router, Chart.js (vue-chartjs) | No UI kit, no icon package: icons are SVG paths in `src/ui/icons.ts`; system fonts |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2, Alembic, Uvicorn | Synchronous SQLAlchemy sessions; background work uses FastAPI background tasks |
| Database | PostgreSQL 17 | Row-level security, composite foreign keys, `NUMERIC` money, `JSONB`, advisory locks |
| Data and ML | pandas 3, NumPy 2, scikit-learn 1.9 | Isolation Forest, logistic regression, gradient boosting (for comparison). No `xgboost`, no `shap` |
| Forecasting | NumPy only | Moving average, Holt, seasonal naive |
| AI | Gemini over plain HTTPS with `httpx` | No SDK. Optional: everything but free-form questions works without a key |
| Files | `openpyxl` (Excel), `python-multipart` (uploads) | |
| Security | `pyjwt` (HS256), `pwdlib[argon2]` (Argon2id) | |
| Tests and lint | pytest, ruff (`E F I UP B`, line length 100) | `vue-tsc` for the frontend types |
| CI | GitHub Actions (`.github/workflows/ci.yml`) | Backend: ruff, `alembic upgrade head`, pytest on a PostgreSQL service container. Frontend: `npm ci`, `npm run build` |
| Local infrastructure | Docker Compose (PostgreSQL only) | Binds to `127.0.0.1` |

**Not used, on purpose:** a queue or Celery, Redis, object storage, a vector database or RAG, text-to-SQL, a separate ML service, an LLM SDK, a UI component library, Prophet or statsmodels, multi-currency, OCR, server-made PDFs, email. The rule from the enhancement plan is one FastAPI app, one Vue app, one PostgreSQL database, and a new library only when a measurement says it earns its place (`xgboost` was tried and dropped for that reason).

## 3. System shape

```mermaid
flowchart LR
    U[Browser] --> SPA[Vue 3 single-page app]
    SPA -->|JSON, Bearer token, X-Company-Id| API
    subgraph API[FastAPI, one process]
        R[Routers: api/v1]
        S[Services]
        ML[Detection: app/ml]
        FC[Forecasting: app/forecast]
        AI[AI layer: app/ai]
    end
    R --> S
    S --> DB[(PostgreSQL)]
    R -->|background task| ML
    ML --> DB
    R --> FC
    FC --> DB
    R --> AI
    AI -->|evidence pack only| LLM[Gemini API]
    S --> AI
```

The browser talks only to the API. It never holds the database password or the LLM key.

**Dependency direction in the backend:** `api → services → models`. Routers hold no business logic. `ml/` and `forecast/` work on DataFrames and arrays, so they are tested without a web server. `ai/` never reads the database by itself: services build the evidence, the AI layer only sees that.

## 4. Repository layout

```text
Finance Eye/
├── CLAUDE.md                 working rules, decisions, the Checkpoint (read first in every session)
├── README.md                 how to run
├── docker-compose.yml        local PostgreSQL
├── .env.example              settings (copy to .env, never commit .env)
├── .github/workflows/ci.yml
├── backend/
│   ├── app/
│   │   ├── main.py           app, CORS, routers, startup checks
│   │   ├── core/             config, security (JWT, Argon2), errors, middleware, ratelimit
│   │   ├── db/               engine and sessions, scope_session (row-level security), roles check
│   │   ├── models/           SQLAlchemy tables
│   │   ├── schemas/          Pydantic request and response models
│   │   ├── api/              deps.py (user, company, role, today, throttle), limits.py, pagination, v1/ routers
│   │   ├── services/         business logic (invoices, payments, ledger, bank, imports, alerts,
│   │   │                     attachments, audit, profiles, behaviour, forecasts, dashboard, reports, ...)
│   │   ├── importers/        file parsing, validation, column definitions
│   │   ├── ml/               detection (section 8)
│   │   ├── forecast/         forecasting (section 10)
│   │   └── ai/               AI layer (section 9)
│   ├── alembic/versions/     migrations 0001 to 0008
│   ├── scripts/              data generator, loaders, user creation, evaluation scripts
│   └── tests/                about 530 tests
├── frontend/src/
│   ├── api/                  typed HTTP client, one file per area
│   ├── stores/auth.ts        user, token, current company and role
│   ├── router/               routes and guards
│   ├── views/                one per page
│   ├── components/           shared pieces
│   ├── ui/                   feedback (toast, confirm), icons, theme
│   └── style.css             design tokens and component classes
├── data/samples/             two small hand-made files for the import page
├── data/generated/           generated books and answer keys (gitignored)
└── docs/                     see section 13
```

## 5. Data model

Migrations `0001` to `0008`, in `backend/alembic/versions/`. Full columns: [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) (brought up to date in Phase 11b).

| Area | Tables | Notes |
|---|---|---|
| People | `users`, `companies`, `company_members`, `company_settings` | Role per company (`admin`, `analyst`, `viewer`); `users.is_superuser` creates companies and users, gives no data access |
| Books | `parties`, `invoices`, `invoice_items`, `payments`, `payment_allocations`, `bank_transactions`, `import_batches` | Invoices keep the entered `tax_pct`; totals are computed from lines; overdue is derived, never stored |
| Detection | `detection_runs`, `alerts`, `alert_signals`, `alert_notes`, `alert_attachments`, `ml_models` | Alerts are upserted per record; models are versioned and never rewritten |
| Audit | `audit_events` | Append-only |
| AI | `ai_outputs` | Append-only; every model call's attempts |
| Forecast | `forecast_runs`, `forecast_points` | Append-only |

Rules that hold everywhere:

- Money is `NUMERIC(14,2)` and travels as a string in the API. No floating point for money.
- Every company-owned table has `company_id`, and composite foreign keys (for example `(company_id, party_id)`) stop a row pointing at another company's row.
- Financial rows are not hard-deleted. Invoices are cancelled; a party can be deleted only if it has no invoice (cancelled ones count) and no payment.
- `invoices.amount_paid` and status change only through `app/services/ledger.py`.
- Append-only tables (`audit_events`, `ai_outputs`, `forecast_runs`, `forecast_points`) give the application's database login INSERT and SELECT only. `ml_models` allows an update of status and activation columns only.

## 6. Multi-company isolation (the most important property)

Three layers, so that one mistake does not leak data:

1. **Application.** Every company route depends on `CompanyScope` (any member) or `CompanyWriter` (admin or analyst) in `app/api/deps.py`. The company comes from the `X-Company-Id` header. A company that does not exist and one the user is not a member of both answer **404**, so company ids cannot be discovered. A request without the header gets 400. The role is the user's role *in that company*.
2. **Database.** PostgreSQL row-level security is forced on every company table, with the policy `company_id = ANY(current_setting('app.company_ids')::bigint[])`. `scope_session` sets the setting for the request (one company, or all the user's companies for the consolidated view). Background work sets it at the start of its own session.
3. **Two database logins.** `DATABASE_URL` is `financial_eye_app`, which does **not** own the tables, so row-level security applies to it. `MIGRATION_DATABASE_URL` is the owner, used only by Alembic and `scripts.setup_app_role`. On startup the API warns if its login could bypass row-level security.

The consolidated views (dashboard, forecast) cover only the companies the user belongs to, are read-only, and need no company header. **No machine-learning data is shared between companies**, not even for small ones; a small company falls back to rules and the statistical detector.

Isolation is tested in `tests/test_isolation.py` (every endpoint: a member of A gets 404 for B's records, lists never contain B's rows; a test fails if a new router is not covered) and `tests/test_rls.py` (with the app login, an unfiltered query sees only the current company).

## 7. Security model

| Area | What is done |
|---|---|
| Sign-in | Email and password, Argon2id. JWT (HS256, 8 hours) in the `Authorization` header. No cookies. No sign-up: users are made with `scripts.create_user` |
| Token storage | `sessionStorage`, on purpose (ARCHITECTURE.md section 5): closing the browser signs out. This makes XSS the risk to guard, so there is no `v-html` with data or AI text |
| Login limit | In memory: 5 failures per (address, email) or 30 per address in 15 minutes, then 429 with `Retry-After`. Resets on restart; several processes would each count alone |
| Request limits | Per user, in memory, 429 with `Retry-After`: report export 20 a minute, import upload 10, attachment upload 20, detection runs 5 (runs and training together), forecast runs 5, bank auto-match 10, AI 10. The limit sits after the role check, so a refused role is 403 and not counted (`app/api/limits.py`, `tests/test_rate_limits.py`) |
| Secrets | `JWT_SECRET` (32 characters or more) is required: the API refuses to start without it. `.env` is ignored by Git. Secrets are never in `VITE_*` variables, which are public |
| CORS | Exact allowlist from `CORS_ORIGINS`; `X-Company-Id` must stay in `allow_headers` |
| Input | Pydantic validation; SQLAlchemy bound parameters; no text-to-SQL anywhere |
| Uploads (import) | Extension and content checked, 5 MB and 20,000 rows, parsed in memory |
| Attachments | PDF, PNG, JPEG, CSV; 5 MB each, 100 MB per company; content checked against the extension; stored in the database; served only as `application/octet-stream` with `Content-Disposition: attachment`, `nosniff` and a sandbox CSP |
| Audit | Append-only `audit_events`: case changes, invoice created/updated (with a field diff)/cancelled, payment created, import finished, detection runs, settings and party changes, forecast runs, report exports |
| Errors | No stack traces, SQL or echoed input in any answer: validation errors keep field and reason only; a value the database cannot hold is 422; anything unexpected is 500 with a request id, logged in full on the server |
| Request limits | 1 MiB body (6 MiB for the two upload routes), 413 above; every text and list input has a maximum (a test scans the API's own schema); request models refuse unknown fields; exports limited to 20,000 rows; expensive routes limited per user (see above) |
| Headers and logs | `nosniff`, `DENY` framing, no referrer, no-store, a closed content policy and an `X-Request-Id` on every answer; the access log has method, path, status, time and user, never the query string, a body or a token |
| Production switch | `APP_ENV=production` turns off `/docs` and `/openapi.json` and refuses development database passwords and `http://` origins at startup |
| AI | The model sees only an evidence pack (no database ids, no email addresses); text from records is treated as data; every output is validated; limits per user and per company |

Phase 11 reviewed all of this and keeps it true with tests: `tests/test_security.py` (every route needs sign-in, a company and the right role; every company table has forced row-level security; the API login's database privileges), `test_input_limits.py`, `test_hardening.py` and `test_repo_secrets.py`. **Accepted exception:** `company_members` has no row-level security, because it is read to find the user's companies before any company can be chosen (`users` and `companies` are the same). It holds only user, company and role; putting it under row-level security would need a per-request user setting (see PHASE_11_BACKLOG.md).

## 8. Detection

Code: `backend/app/ml/`. Full method and measured figures: [ML_PIPELINE.md](ML_PIPELINE.md).

```mermaid
flowchart LR
    DB[(Books)] --> L[Load into pandas]
    L --> R[Rules: 15 codes]
    L --> Z[Statistical detector]
    L --> F[Features] --> IF[Isolation Forest]
    R & Z & IF --> S[Score: noisy OR of signal weights, or learned model]
    S --> A[(Alerts and signals)]
    C[(Closed cases)] -->|admin starts training| T[Learned weights and ranking]
    T -->|admin switches on| S
```

- **Rules** (`rules.py`, `patterns.py`): duplicate invoices and payments, amount outliers, unusual discounts, price variation per party and per item, bursts of activity, a new party with a large invoice, amounts just under an approval limit, prices above other suppliers, related parties, behaviour shifts, payment bursts and unusual purchases. Detection compares unit prices per invoice type and item.
- **Statistical detector** (`statistical.py`, code `STAT_OUTLIER`): also serves companies too small for Isolation Forest.
- **Isolation Forest** (`anomaly.py`): fitted per group (sales invoices, purchase invoices, payments in, payments out); model-only flags are capped at 74.
- **Score**: a noisy OR of per-signal weights (`POINTS` in `params.py`, measured on seed 42). Levels: 75 and above High, 50 Medium, 25 Low.
- **Learning from reviews**: an admin starts training; closed cases (resolved or false alarm) give candidate signal weights (20 closed cases per code) and, with 375 closed cases, a logistic-regression ranking model. Candidates change nothing until an admin switches them on; a version that does worse cannot be switched on. Versions are rows in `ml_models`, plain numbers, never unpickled.
- **No hindsight**: past months are replayed as the books were a week after the month, with Isolation Forest fitted on earlier records only (`history.py`; `tests/test_ml_history.py` is the leak test).
- **Alerts**: upserted per record. A run never changes status or notes; it clears the cached explanation only when the signals change; alerts no longer flagged become inactive, not deleted. One run at a time per company (advisory lock); a run still "running" after 30 minutes is treated as dead.
- **A new signal code needs** `POINTS`, AI coverage words and a template in `app/ai/`, and `SIGNAL_NAMES` in the frontend. Change `CODE_VERSION` in `params.py` when a detector or a standard weight changes.

## 9. AI layer

Code: `backend/app/ai/`. Design: [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md) section 7 and [ML_PIPELINE.md](ML_PIPELINE.md) section 7.

```mermaid
sequenceDiagram
    participant U as User
    participant A as API
    participant S as Service
    participant L as Gemini
    U->>A: Explain, report or ask
    A->>S: Build the evidence pack for this company
    S->>L: Prompt + evidence only
    L->>S: Draft text
    S->>S: Validate (shape, citations, numbers, claims, coverage)
    alt fails
        S->>L: One retry with the reasons
        S->>S: Still fails: template text
    end
    S->>U: Text, source (model or template), references
```

- **Without a key** explanations and reports use templates; free-form questions answer 503. Everything else is unaffected.
- **Evidence packs** (`evidence.py`) hold no database ids and no emails; reviewers appear as "Reviewer 1". The allowed reference codes are only records the service looked up for the company, never codes found in text.
- **Validator** (`validate.py`): numbers must equal a value in the pack rounded to the decimals written; text under data keys is removed before checking, so a supplier name cannot inject claims; any word "fraud" fails unless negated, and "suspected fraud" passes only for a case resolved with outcome `suspected_fraud`.
- **Assistant** (`assistant.py`): six fixed read-only tools, none takes a company (it comes from the request); at most 20 rows per result and 4 tool rounds.
- **Stored**: `ai_outputs` keeps every model call's attempts. Only a validated explanation is cached (`alerts.explanation_id`); a status change or changed signals clears it. Reports are never cached.
- **Limits**: 10 model requests a minute per user (429); 300 a day per company, above which explanations and reports use templates and questions get 429.
- **Model**: `gemini-flash-lite-latest` (about 1 to 2 seconds a call), timeout 90 seconds. The free Gemini tier may use what it is sent, so **only synthetic data goes to it**. Real company data needs a paid tier or another provider (a deployment decision, section 14).
- Quality is measured by `scripts.evaluate_ai` on a golden set of 64 cases (16 signal codes by 4 parties).

## 10. Forecasting

Code: `backend/app/forecast/`, `services/forecasts.py`, `services/behaviour.py`. Method and figures: [FORECASTING.md](FORECASTING.md).

- Sales, purchases, money in and money out for six months ahead. Cash balance only when an admin has entered an opening balance.
- Methods: 6-month moving average, Holt's trend, same month last year (from 24 months of history). The last 6 months are held back, the lowest error wins, and a more complex method must beat a simpler one by 30%.
- Range: 5th to 95th percentile of past errors. Measured coverage is about 75%, so the page says "about three months in four".
- Cash is built from open invoices at their due date plus the party's average days late, plus expected new invoicing, and is compared in a backtest with a direct forecast of the payments.
- `Books` answers "what did the books say on day X" without hindsight. Stored runs are append-only; the comparison page sets each finished month against the latest run made before it began.
- Everything is labelled an estimate. The honest limit: the generated sales have no trend or season, so a plain average is about as good as anything.

## 11. Frontend

- **Pages** (sidebar groups): Dashboard, Forecast, Reports, Assistant; Invoices, Payments, Bank, Customers and suppliers; Investigation (queue, case, case report), Detection; Import; Companies (company admins and superusers). Sales and purchases share the invoice screens, switched by type.
- **State**: Pinia `auth` store holds the user, token and current company; the API client adds `Authorization` and `X-Company-Id` to every request and signs the user out on 401. Switching company clears loaded data.
- **Design system** (Emerald Ledger, Phase 7 and its review): every colour is a CSS variable in `style.css`, exposed to Tailwind with `@theme inline`. Never write colours in components: use the tokens and the component classes (`card`, `btn*`, `field`, `input`, `badge*`, `notice*`, `table*`). Light is the default; dark is a teal variant; print is always light. Text pairs are at least 4.5:1 in both modes; the chart pair is blue and orange, checked for colour blindness.
- **Shared pieces**: `AppDialog`, `askConfirm` and `toast` (no `window.confirm`), `ErrorNote`, `EmptyState`, `SkeletonRows`, `PageSkeleton`, `PaginationBar` (`‹ ›` with 10/25/50/100 rows), `PartyFilter` (an optional party choice for filters).
- **Reports page** (`ReportsView.vue`, `/reports/:name?`): the report is in the address and so are the filters, so a link or Back returns to the same view. Only the filters the chosen report accepts are shown and sent (the API refuses the others). Downloads go through `apiDownload`, which sends the bearer token and `X-Company-Id`; the API's 422 and 429 messages are shown above the table. A few detail columns (subtotal, discount, tax and similar) are hidden on screens narrower than 1536 px so the totals fit; print and the downloads have every column. Printing shows the page's rows with the filters and the row range in a header; the sidebar and filters are left out and it is always light.
- **Checks**: `vue-tsc` and `vite build`. There are no component or end-to-end tests yet; each page is checked by hand in a browser in light, dark and phone size.

## 12. How data moves: the main flows

**Import.** Upload → file size, extension and content check → parse (cells cleaned, dates and amounts parsed, names normalised with `normalize_name`) → row-by-row validation with row number and reason → all-or-nothing by default (`skip_invalid` saves only valid rows, status `completed_with_errors`) → an identical file already imported is refused (SHA-256). Invoices are one row per line item; totals are computed from lines with `compute_amounts`. Parties are referred to by code.

**Payments.** A payment names at most one invoice. It is allocated at most up to the invoice's balance; a payment with nothing to allocate is stored unallocated (duplicate payments must be storable). Cash is excluded from bank auto-matching; matching uses same direction and amount, bank date from 2 days before to 5 days after, and a reference that decides.

**Detection run.** `POST /detection/runs` → 202 → background task with its own session → load → rules, statistics, Isolation Forest → score → upsert alerts and signals → audit events (started, finished or failed). The page polls the run.

**Case.** Open → in review (assigning an open case moves it there) → resolved (with an outcome: duplicate entry, pricing error, suspected fraud, other issue) or false alarm (with a reason). A closed case can only be reopened into review. Only admins and analysts can be assignees or change cases.

**Forecast.** `POST /forecast/runs` → books as of today → three methods and a backtest per series → stored run with points → the page reads the latest run.

## 13. Documentation map

| Document | Contents | Current? |
|---|---|---|
| [CLAUDE.md](../CLAUDE.md) | Working rules, every decision as built, the Checkpoint | Yes: the source of truth for decisions |
| [README.md](../README.md) | How to run, scripts, settings | Yes (21 December 2026) |
| [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md) | The approved plan for Phases 4 to 11, risks, estimates | Plan; the phases built differ in details, CLAUDE.md wins |
| [ML_PIPELINE.md](ML_PIPELINE.md) | Rules, scoring, evaluation, AI, learning from reviews | Yes |
| [FORECASTING.md](FORECASTING.md) | Forecast methods, evaluation, limits | Yes |
| [API_PLAN.md](API_PLAN.md) | Endpoints, conventions, per-user limits | Yes |
| [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md) | Tables, constraints, row-level security | Yes (21 December 2026) |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Diagram, layout, pages, security controls, testing strategy | Yes (21 December 2026) |
| [PHASE_11_BACKLOG.md](PHASE_11_BACKLOG.md), [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md) | What is not built; what the owner still has to do | Yes |
| [PHASE_ROADMAP.md](PHASE_ROADMAP.md) | Schedule and the state of every phase | Yes (its second half is the original MVP plan, kept as history) |
| [MASTER_PLAN.md](MASTER_PLAN.md), [FEATURES.md](FEATURES.md) | MVP goals, feature list | History |
| [FREE_DEPLOYMENT.md](FREE_DEPLOYMENT.md) | A free-hosting proposal (Cloudflare Pages, Render, Neon) | A proposal only: not decided |
| [LEARNING_ROADMAP.md](LEARNING_ROADMAP.md) | What to study | Reference |

## 14. Working process

- **Phases.** One feature branch per phase (`feature/phase-N` from `main`), backend then frontend with tests alongside, then all checks, then the user reviews, then the merge into `main`. Push only when asked. Phases so far: 0 to 3 MVP; 4 multi-company; 5 investigation centre; 6 AI; 7 UI design; 8 risk profiles and new rules; 9 advanced ML; 10 forecasting (all merged). Phase 11 is reports and hardening (high-priority items merged locally); Phase 11b is the medium-priority items.
- **Checks before review.** The backend tests run as parallel groups of files (about a minute; about six minutes in one process); `ruff check app tests scripts` (never `ruff format` over old code); `npm run build`; each new endpoint and table gets isolation tests; each new page is checked in light, dark and phone size from a scratch build (`vite preview --outDir ... --bypass-lock`). Database-heavy evaluations never run while the test suite runs.
- **Evaluation discipline.** Generated data with fixed seeds: 42 to develop, 7 to validate, 1234 to test and look at once per phase. Never tune on 1234. The answer key is read only by evaluation scripts.
- **Notes.** All notes and memory live in this repository (`CLAUDE.md`). The user's "stop" saves a checkpoint commit; "restore" continues from it. At the end of a phase the reply ends with a ready-to-paste prompt for the next chat, headed by the recommended model and effort.
- **Public repository.** Synthetic data only; no keys, passwords or real records.

## 15. Running it locally

See [README.md](../README.md). In short: `docker compose up -d`; set `JWT_SECRET` in `.env`; `alembic upgrade head` as the owner; `python -m scripts.setup_app_role`; create a user with `scripts.create_user`; start `uvicorn app.main:app --app-dir backend` and `npm run dev` (port 5180). Port 8000 may be taken by another local project; then use 8001 and set `VITE_API_BASE_URL`. `uvicorn --reload` is unreliable on this machine: restart the server after backend changes.

## 16. What is open

| Item | State |
|---|---|
| Reports page | Built in Phase 11b (awaiting review) |
| Hardening | Done in Phases 11 and 11b except a shared rate-limit store (needed only with more than one API process) and row-level security for `company_members`, `users` and `companies` (backlog) |
| **Deployment** | **Not decided, and not part of Phase 11.** The full list of what is left is in [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md). Open questions: where the API and database run; a paid or other LLM provider if real data is ever used (the free Gemini tier may train on its inputs); whether the login limit must be shared across processes; backups; memory limits for detection on a small host (detection and forecasting were not measured on a 512 MB server) |
| Real data test | Wanted after the MVP: UCI Online Retail II for sales, public supplier payment files for purchases. Generated data stays needed to measure what detection misses |
| Component and end-to-end tests | Postponed |
| Manual bank match screen, risk distribution chart | Optional, not built |
| Seed 1234 for Phase 10 | Not looked at; look once for the final forecast figures |
| Forecast ranges | Cover about 75%, below the 80% aimed for |
| Stale documents | None known: README, ARCHITECTURE, DATABASE_SCHEMA, API_PLAN, PHASE_ROADMAP and this file were refreshed on 21 December 2026 |
