# Architecture

Brought up to date on 21 December 2026 (Phase 11b). It describes what is **built**; [PROJECT_OVERVIEW.md](PROJECT_OVERVIEW.md) is the one-document tour (stack, flows, detection, AI, forecasting) and [CLAUDE.md](../CLAUDE.md) holds every decision. Where this text and the code differ, the code wins.

Deployment is not decided, so no diagram here names a host. What is left to decide is in [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md).

## 1. System architecture

```mermaid
flowchart LR
    U[User browser]
    SPA[Vue 3 single-page app]
    subgraph API[FastAPI, one process]
        MW[Middleware: request id, access log, headers, body cap, errors]
        R[Routers: api/v1]
        SVC[Services]
        DET[Detection: app/ml]
        FC[Forecasting: app/forecast]
        AI[AI layer: app/ai]
    end
    DB[(PostgreSQL)]
    LLM[Gemini API]

    U --> SPA
    SPA -->|JSON, Bearer token, X-Company-Id| MW --> R
    R --> SVC
    SVC --> DB
    R -->|background task, own session| DET
    DET --> DB
    R --> FC
    FC --> DB
    R --> AI
    SVC -->|evidence pack| AI
    AI -->|evidence only, server-side key| LLM
```

The browser talks only to the API. It never holds the database password or the LLM key. The AI layer never reads the database itself: services build the evidence and the AI layer only sees that. Without an LLM key everything but free-form questions works.

There are two database logins. `DATABASE_URL` (`financial_eye_app`) owns no tables, so row-level security applies to it; `MIGRATION_DATABASE_URL` is the owner, used only by Alembic and `scripts.setup_app_role`.

## 2. Repository structure

```text
Finance Eye/
├── CLAUDE.md  README.md  docker-compose.yml  .env.example
├── .github/workflows/ci.yml
├── backend/
│   ├── app/
│   │   ├── main.py            app, CORS, routers, startup checks
│   │   ├── core/              config, security (JWT, Argon2), errors, middleware, ratelimit
│   │   ├── db/                engine and sessions, scope_session (row-level security), roles check
│   │   ├── models/            SQLAlchemy tables
│   │   ├── schemas/           Pydantic request and response models
│   │   ├── api/               deps.py (user, company, role, today, throttle), limits.py,
│   │   │                      pagination.py, v1/ (one router per resource)
│   │   ├── services/          business logic: invoices, payments, ledger, bank, imports, alerts,
│   │   │                      attachments, audit, profiles, behaviour, forecasts, dashboard,
│   │   │                      reports, report_export, companies, users, ...
│   │   ├── importers/         file parsing, validation, column definitions
│   │   ├── ml/                detection: rules, patterns, statistics, Isolation Forest, scoring,
│   │   │                      learning from closed cases, history replay, runner
│   │   ├── forecast/          methods, books (as of a day), cash, engine
│   │   └── ai/                client, evidence, prompts, validate, templates, service, assistant
│   ├── alembic/versions/      0001 to 0008
│   ├── scripts/               data generator and loaders, create_user, evaluation scripts
│   └── tests/                 about 530 tests against real PostgreSQL
├── frontend/src/
│   ├── api/                   typed HTTP client, one file per area
│   ├── stores/auth.ts         user, token, current company and role
│   ├── router/                routes and guards
│   ├── views/                 one per page
│   ├── components/            shared pieces (dialogs, pagination, empty and error states, ...)
│   ├── ui/                    toast and confirm, icons, theme
│   └── style.css              design tokens and component classes
├── data/samples/              two small hand-made files for the import page
├── data/generated/            generated books and answer keys (gitignored)
└── docs/
```

## 3. Module dependencies

```mermaid
flowchart TD
    AUTH[Sign-in and companies] --> PAR[Parties]
    AUTH --> IMP[Data import]
    PAR --> INV[Sales and purchase invoices]
    IMP --> INV
    INV --> PAY[Payments and bank transactions]
    INV --> DASH[Dashboard]
    PAY --> DASH
    INV --> DET[Detection]
    PAY --> DET
    DET --> CASE[Investigation centre]
    CASE --> AI[AI explanations, reports, assistant]
    DASH --> AI
    INV --> FC[Forecasting]
    PAY --> FC
    DASH --> REP[Reports and export]
    CASE --> REP
    INV --> REP
```

Inside the backend, dependencies point one way: `api → services → models`. Routers hold no business logic. `ml/` and `forecast/` work on DataFrames and arrays, so they are tested without a web server. Every company route depends on `CompanyScope` (any member) or `CompanyWriter`/`CompanyAdmin` (by role) from `app/api/deps.py`; a new route needs an entry in `tests/test_isolation.py`, and if it changes data, a role.

## 4. Frontend pages

Sidebar groups, with their routes. Sales and purchases share the invoice screens, switched by a `type` query.

| Group | Route | Page |
|---|---|---|
| (public) | `/login` | Sign in |
| Overview | `/` | Dashboard (one company, or all of the user's companies added up) |
| | `/forecast` | Forecast, how customers pay, price trends |
| | `/reports/:name?` | Reports: sales, purchases, financial summary, flagged transactions; filters, paging, CSV and Excel download, print |
| | `/assistant` | Ask the AI about the books |
| Records | `/invoices`, `/invoices/new`, `/invoices/:id` | Invoice list, form, detail (editing is a dialog) |
| | `/payments`, `/payments/new`, `/payments/:id` | Payment list, form, detail |
| | `/bank` | Bank lines and auto-match |
| | `/parties`, `/parties/:id` | Customers and suppliers, party profile |
| Review | `/investigation`, `/investigation/:id` | Case queue, one case |
| | `/investigation/:id/report` | Printable case report |
| | `/detection` | Runs, approval limits, learned models |
| Set up | `/import` | Upload, validation results, history |
| | `/companies` | Company and member admin (company admins and superusers) |
| | `/no-company` | Shown to a user with no company |

Pages that change data are reachable only by admins and analysts (`meta.writer`); viewers read and export. A view's data is rebuilt when the company is switched.

## 5. Authentication and security

**Authentication**

- Email and password, hashed with Argon2id. No public sign-up: users are made with `scripts.create_user`.
- A JWT (HS256, 8 hours) in the `Authorization: Bearer` header. The frontend and API are on different origins, so cookies are avoided.
- The token is kept in `sessionStorage` **on purpose**: closing the browser signs out, and it is not sent automatically with other sites' requests. The price is that XSS must be guarded against: no `v-html` with record or AI text anywhere. There is no "keep me signed in".
- Failed sign-ins are limited in memory (5 per address and email, 30 per address, in 15 minutes).
- Roles are **per company**: `admin` (everything, including settings and models), `analyst` (data and cases), `viewer` (read, explain, report, ask, export). `users.is_superuser` creates companies and users and gives no data access.

**Company isolation** has three layers: the `X-Company-Id` header with a membership check (unknown or foreign company: 404), forced row-level security on every company table, and an application database login that cannot bypass it. See PROJECT_OVERVIEW section 6.

**Security controls**

| Area | Control |
|---|---|
| Transport | HTTPS in any deployment (an `http://` origin stops a production start); `ENABLE_HSTS` for the API |
| Secrets | Environment variables; `.env` ignored by Git; never in `VITE_*` variables, which are public. A test scans tracked files for secrets |
| CORS | Exact allowlist from `CORS_ORIGINS`; `X-Company-Id` must stay in `allow_headers` |
| Input | Pydantic with a limit on every text and list; unknown fields refused; SQLAlchemy bound parameters; 1 MiB body cap (6 MiB for the two upload routes) |
| Uploads | Extension and content checked; 5 MB; imports 20,000 rows; parsed in memory; attachments served only as downloads |
| Export | Cells starting with `=`, `+`, `-`, `@`, tab or newline get a leading apostrophe; at most 20,000 rows; audited |
| Rate limits | Per user, in memory: login failures; AI requests (10 a minute); report export (20); import upload (10); attachment upload (20); detection runs (5, runs and training together); forecast runs (5); bank auto-match (10). Over the limit: 429 with `Retry-After`. Counted in one process; several processes would each count alone |
| LLM | Evidence packs only; record text treated as data; every output validated; output rendered as plain text |
| Errors | No stack traces, SQL or echoed input; unexpected errors are 500 with a request id |
| Audit | Append-only `audit_events` |
| Production switch | `APP_ENV=production` turns off `/docs` and `/openapi.json` and refuses development passwords at startup |

**Postponed:** refresh tokens, password reset by the user, MFA, a shared rate-limit store, row-level security for `company_members`, `users` and `companies` (see [PHASE_11_BACKLOG.md](PHASE_11_BACKLOG.md)).

## 6. Testing strategy

| Level | Tool | What it covers |
|---|---|---|
| Unit | pytest | Validators, ledger and payment status, each detection rule, score combination, forecast methods |
| API | pytest + TestClient | Auth, roles, import, invoice and payment flows, reports, limits |
| Isolation | pytest | `test_isolation.py`: every endpoint, a member of A gets 404 for B's records; `test_rls.py`: with the app login an unfiltered query sees only the current company |
| Security | pytest | `test_security.py` (every route needs sign-in, a company and a role; every company table has forced row-level security; the login's privileges), `test_input_limits.py`, `test_hardening.py`, `test_repo_secrets.py`, `test_rate_limits.py` |
| Data checks | pytest | Dashboard and report totals against known fixtures |
| ML | pytest on generated data | Planted anomalies are found (fixed seeds); `test_ml_history.py` is the no-hindsight leak test |
| AI | pytest with a fake LLM | Validation, retries, template fallback, limits |
| Frontend | `vue-tsc` and `vite build` | Type and build errors |
| Pages | By hand, in a browser | Light, dark and phone size, from a scratch build (`vite preview --outDir ... --bypass-lock`) |
| Component and end-to-end | Vitest, Playwright | Postponed |

API tests run against real PostgreSQL (Docker locally, a service container in CI), not SQLite, because the schema uses `JSONB`, `NUMERIC`, row-level security and advisory locks. Test files can run as parallel groups (the database setup takes a lock): about a minute and a half, against about six minutes in one process.

CI on every push: `ruff check`, `alembic upgrade head`, `pytest` on a PostgreSQL service container, then `npm ci` and `npm run build`.
