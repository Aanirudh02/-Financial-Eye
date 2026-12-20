# Financial Eye

**AI-Powered Financial Intelligence & Anomaly Detection Platform**

Financial Eye imports sales, purchase, payment and bank data, shows the financial position on a dashboard, flags suspicious transactions with rules and an Isolation Forest model, and answers questions about those flags using the actual records.

> **Status (21 December 2026): Phases 1 to 11 are built and merged into `main` locally; Phase 11b (the reports page, more rate limits, this documentation refresh) is awaiting review. Deployment is not decided: see [what is left](docs/DEPLOYMENT_TODO.md).**

What works: sign-in; several independent companies with a role per company; customers and suppliers, each with a profile of how they usually behave; CSV and Excel import; a synthetic data generator; invoices, payments and bank auto-matching; the dashboard (per company, or all your companies added up); detection (fifteen rules, a statistical detector and Isolation Forest per company, with scores that can learn from closed cases); the investigation centre (queue, cases, notes, attachments, audit trail); the AI layer (case explanations, investigation reports and an assistant, every AI text checked before it is shown); the Forecast page (sales, purchases and cash six months ahead with a range, labelled as an estimate, see [the forecasting notes](docs/FORECASTING.md)); and the Reports page (sales and purchase registers, a financial summary and flagged transactions, with filters, CSV and Excel download and a print layout). The design is Emerald Ledger, with a light and a dark mode. The whole project in one document: [Project overview](docs/PROJECT_OVERVIEW.md).

## What it does

- Imports CSV and Excel files with row-level validation
- Manages sales invoices, purchase invoices, payments and bank lines, for one or several companies
- Shows sales, purchases, receivables, payables, ageing and monthly trends
- Flags duplicates, unusual amounts, prices, discounts, bursts, related parties and more
- Scores each flag 0–100 (High / Medium / Low) with the reasons behind it
- Runs investigations: assign, note, attach files, close with an outcome, audit every change
- Explains cases, writes investigation reports and answers questions, citing records
- Forecasts sales, purchases and cash, with a range
- Reports and exports to CSV and Excel

A flag means "worth reviewing". The system does not decide that something is fraud.

## Stack

| Layer | Technology |
|---|---|
| Frontend | Vue 3, TypeScript, Vite, Tailwind CSS, Chart.js |
| Backend | Python 3.13, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL |
| ML and forecasting | pandas, NumPy, scikit-learn (Isolation Forest, logistic regression); forecasts in NumPy |
| AI | Gemini API over plain HTTPS (optional; standard texts without a key) |
| Infrastructure | Docker (local database), GitHub Actions |
| Hosting | Not decided ([proposal](docs/FREE_DEPLOYMENT.md), [what is left](docs/DEPLOYMENT_TODO.md)) |

## Run locally

Needs Python 3.13, Node 22 and Docker Desktop. Commands are for PowerShell, from the repository root.

```powershell
# database
docker compose up -d

# secret for sign-in tokens (once): copy .env.example to .env and set JWT_SECRET to the output of
python -c "import secrets; print(secrets.token_urlsafe(48))"

# backend  -> http://localhost:8000/docs
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements-dev.txt
cd backend
.venv\Scripts\alembic upgrade head                 # as the table owner (MIGRATION_DATABASE_URL)
.venv\Scripts\python -m scripts.setup_app_role     # the API's own login (DATABASE_URL)
.venv\Scripts\python -m scripts.create_user you@example.com --superuser --company DEMO --company-name "Demo Company" --role admin   # asks for a password
cd ..
backend\.venv\Scripts\uvicorn app.main:app --app-dir backend

# frontend (second terminal)  -> http://localhost:5180
cd frontend
npm install
npm run dev
```

**Sign-in limit:** five failed sign-ins for the same email from the same address, or thirty from one address, block further attempts for 15 minutes (HTTP 429). The counts are kept in the server process's memory, so a restart resets them and several server processes would each count alone. Behind a proxy, start uvicorn with `--proxy-headers` so the visitor's address is used, not the proxy's.

**Sample data:** `cd backend; .venv\Scripts\python -m scripts.generate_data --xlsx` writes a synthetic distributor's books (about 3,100 invoices and 2,900 payments over 18 months) to `data/generated/`, with about 3% injected anomalies. The answer key goes to `data/generated/evaluation/` and is only for measuring detection; never import it. The same `--seed` always gives the same files.

**Several companies:** `generate_data --companies 3` writes a large, a medium and a tiny company (under 200 records), one folder each with its own answer key, listed in `data/generated/companies.csv`. `python -m scripts.load_generated --user you@example.com --detect` creates those companies, makes you their admin, imports them through the normal importer and runs detection. Compare detection without and with the Phase 8 rules with `python -m scripts.compare_rules --company NORTH --answer-key ..\data\generated\north\evaluation\answer_key.csv`. Score one company with `python -m scripts.evaluate_detection --company NORTH --answer-key ..\data\generated\north\evaluation\answer_key.csv`.

**Trying the import page:** `data/samples/` has two small files: four parties, then invoices with deliberate mistakes. See [data/samples/README.md](data/samples/README.md).

The API will not start without `JWT_SECRET` (at least 32 characters). There is no sign-up: users are created with `scripts.create_user`. Roles (`admin`, `analyst`, `viewer`) are per company: `--company CODE --role analyst` adds a user to a company, and company admins manage members on the Companies page. `--superuser` lets a user create companies; it gives no access to company data by itself. Add `--reset-password` to change a password.

**Company isolation:** every company-owned row carries `company_id`. The API checks the user's membership of the company named in the `X-Company-Id` header (an unknown company gives 404), filters every query by it, and PostgreSQL row-level security enforces the same rule underneath. That only works if the API connects as a role that does not own the tables: `DATABASE_URL` is that role (`financial_eye_app`), and `MIGRATION_DATABASE_URL` is the owner, used only by Alembic and `setup_app_role`. The API logs a warning at startup if `DATABASE_URL` can bypass row-level security.

**Reports:** the **Reports** page in the sidebar (any member, viewers too) picks one of four reports, offers the filters that report accepts, shows headline figures and a paged table, downloads the whole report as CSV or Excel, and prints. Behind it: `GET /api/v1/reports/{sales|purchases|financial-summary|suspicious}` (with `date_from`, `date_to`, `party_id`, `status`, `overdue`, `level`, `type` where they apply; a filter a report does not use is refused with 422) and `/export?format=csv|xlsx`, for the company in `X-Company-Id`. Exports are limited to 20,000 rows, are audited, and never contain a formula: text that starts with `=`, `+`, `-` or `@` gets a leading apostrophe.

**Request limits (per user, in memory):** report export 20 a minute, import upload 10, attachment upload 20, detection runs 5 (a plain run and a training run share the count), forecast runs 5, bank auto-match 10, AI requests 10; over the limit the API answers 429 with `Retry-After`. Like the sign-in limit, the counts live in the server process.

**Safety settings:** `APP_ENV=production` turns off `/docs` and `/openapi.json` and stops the API from starting with the development database passwords or an `http://` CORS origin; `LOG_LEVEL` sets the log level; `ENABLE_HSTS=true` sends Strict-Transport-Security (only behind HTTPS). Every answer carries security headers and an `X-Request-Id` that also appears in the access log (method, path, status, time, user; never the query string, a body or a token). A request body may be 1 MiB (6 MiB for an import file or an attachment); anything larger gets 413.

**Evaluate the scoring:** `python -m scripts.evaluate_models --seed 42` replays 36 generated months without a database (about a minute) and compares the ways to score; add `--detectors` or `--learners` for more comparisons. Seed 1234 and `--window test` are kept for a phase's final figures.

**AI (optional):** set `LLM_API_KEY` in `.env` (a Gemini key; `LLM_MODEL` defaults to `gemini-flash-lite-latest`, `LLM_TIMEOUT_SECONDS` to 90). The key stays on the server. Without it everything works except free-form questions: explanations and reports use standard texts built from the records. With it, the case page's **Explain** button, the **Investigation report** and the **Assistant** page use the model. The model sees only an evidence pack the server builds from the current company's records (no ids, no email addresses), and every text is checked before it is shown: cited records must be in the evidence, every amount, date and count must match it, and nothing may call a record fraud. A text that fails gets one retry, then the standard text. Each user may make 10 AI requests a minute and each company 300 a day (`AI_REQUESTS_PER_MINUTE`, `AI_DAILY_CAP_PER_COMPANY`). The free Gemini tier may use what it is sent, so send it synthetic data only. Score the explanations with `cd backend; .venv\Scripts\python -m scripts.evaluate_ai` (templates), `--live --pause 5` (the model, on a synthetic golden set of 64 cases), or `--live --company DEMO` (generated data only).
Checks: `cd backend; .venv\Scripts\pytest; .venv\Scripts\ruff check .` and `cd frontend; npm run build`.

## Documentation

| Document | Contents |
|---|---|
| [Project overview](docs/PROJECT_OVERVIEW.md) | The whole project in one document: stack, structure, security, flows, process |
| [Architecture](docs/ARCHITECTURE.md) | Diagram, folder structure, pages, security controls, testing |
| [Database schema](docs/DATABASE_SCHEMA.md) | ER diagram and table definitions |
| [API plan](docs/API_PLAN.md) | REST endpoints |
| [ML pipeline](docs/ML_PIPELINE.md) | Rules, models, scoring, learning from reviews, evaluation |
| [Forecasting](docs/FORECASTING.md) | Forecast methods, evaluation, limits |
| [Enhancement plan](docs/ENHANCEMENT_PLAN.md) | The approved plan for Phases 4 to 11 |
| [Phase roadmap](docs/PHASE_ROADMAP.md) | Schedule and state of every phase |
| [Phase 11 backlog](docs/PHASE_11_BACKLOG.md) | Medium and low priority items not built |
| [Deployment to do](docs/DEPLOYMENT_TODO.md) | What the owner still has to decide and do |
| [Master plan](docs/MASTER_PLAN.md), [Features](docs/FEATURES.md) | MVP goals, scope and feature list (history) |
| [Free deployment](docs/FREE_DEPLOYMENT.md) | A ₹0/month hosting proposal (not decided) |
| [Learning roadmap](docs/LEARNING_ROADMAP.md) | What to study, in build order |

## Data warning

This repository is public and the demo is meant to run on free services. Use **synthetic data only**. Never commit real financial records, API keys or database passwords.
