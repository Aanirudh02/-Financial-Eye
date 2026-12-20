# Financial Eye

**AI-Powered Financial Intelligence & Anomaly Detection Platform**

Financial Eye imports sales, purchase, payment and bank data, shows the financial position on a dashboard, flags suspicious transactions with rules and an Isolation Forest model, and answers questions about those flags using the actual records.

> **Status: Phase 11 (reports and hardening) built, awaiting review; Phase 10 (forecasting) is merged. Deployment is not decided: see [what is left](docs/DEPLOYMENT_TODO.md).** Sign-in, several independent companies with a role per company, customers and suppliers (with a profile of how each usually behaves), CSV/Excel import, the synthetic data generator, invoices, payments, bank auto-matching, the dashboard (per company, or all your companies added up), detection (fifteen rules, a statistical detector and Isolation Forest, per company, with scores that can learn from closed cases, including amounts just under an approval limit, prices above other suppliers, related parties, behaviour shifts, payment bursts and unusual purchases), the investigation centre (queue, cases, notes, attachments, audit trail) and the AI layer (case explanations, investigation reports, an assistant for questions, every AI text checked before it is shown) work, in the Emerald Ledger design with a light and a dark mode. The Forecast page (sales, purchases and cash six months ahead with a range, an expected balance when an opening balance is entered, how customers pay, supplier prices, and forecasts compared with what happened; labelled as an estimate) is described in [the forecasting notes](docs/FORECASTING.md). Reports (sales and purchase registers, a financial summary and flagged transactions, with filters and CSV or Excel export) are served by the API; their page is in [the backlog](docs/PHASE_11_BACKLOG.md). Next: the owner's deployment decision, then the backlog.

## What the MVP does

- Imports CSV and Excel files with row-level validation
- Manages sales invoices, purchase invoices and payments
- Shows sales, purchases, receivables, payables and monthly trends
- Flags duplicates, unusual amounts, unusual frequency, discounts and price changes
- Scores each flag 0–100 (High / Medium / Low) with stored evidence
- Lets a reviewer set a status and add investigation notes
- Answers questions with transaction references
- Exports filtered results to CSV

A flag means "worth reviewing". The system does not decide that something is fraud.

## Stack

| Layer | Technology |
|---|---|
| Frontend | Vue 3, TypeScript, Vite, Tailwind CSS, Chart.js |
| Backend | Python 3.13, FastAPI, Pydantic, SQLAlchemy, Alembic |
| Database | PostgreSQL |
| ML | Pandas, NumPy, scikit-learn (Isolation Forest) |
| AI | Gemini API over plain HTTPS (optional; standard texts without a key) |
| Infrastructure | Docker (local database), GitHub Actions |
| Hosting | Cloudflare Pages, Render, Neon |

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

**Reports:** `GET /api/v1/reports/{sales|purchases|financial-summary|suspicious}` (with `date_from`, `date_to`, `party_id`, `status`, `overdue`, `level`, `type` where they apply) and `/export?format=csv|xlsx`, for the company in `X-Company-Id`. Exports are limited to 20,000 rows and 20 a minute per user, are audited, and never contain a formula: text that starts with `=`, `+`, `-` or `@` gets a leading apostrophe.

**Safety settings:** `APP_ENV=production` turns off `/docs` and `/openapi.json` and stops the API from starting with the development database passwords or an `http://` CORS origin; `LOG_LEVEL` sets the log level; `ENABLE_HSTS=true` sends Strict-Transport-Security (only behind HTTPS). Every answer carries security headers and an `X-Request-Id` that also appears in the access log (method, path, status, time, user; never the query string, a body or a token). A request body may be 1 MiB (6 MiB for an import file or an attachment); anything larger gets 413.

**Evaluate the scoring:** `python -m scripts.evaluate_models --seed 42` replays 36 generated months without a database (about a minute) and compares the ways to score; add `--detectors` or `--learners` for more comparisons. Seed 1234 and `--window test` are kept for a phase's final figures.

**AI (optional):** set `LLM_API_KEY` in `.env` (a Gemini key; `LLM_MODEL` defaults to `gemini-flash-lite-latest`, `LLM_TIMEOUT_SECONDS` to 90). The key stays on the server. Without it everything works except free-form questions: explanations and reports use standard texts built from the records. With it, the case page's **Explain** button, the **Investigation report** and the **Assistant** page use the model. The model sees only an evidence pack the server builds from the current company's records (no ids, no email addresses), and every text is checked before it is shown: cited records must be in the evidence, every amount, date and count must match it, and nothing may call a record fraud. A text that fails gets one retry, then the standard text. Each user may make 10 AI requests a minute and each company 300 a day (`AI_REQUESTS_PER_MINUTE`, `AI_DAILY_CAP_PER_COMPANY`). The free Gemini tier may use what it is sent, so send it synthetic data only. Score the explanations with `cd backend; .venv\Scripts\python -m scripts.evaluate_ai` (templates), `--live --pause 5` (the model, on a synthetic golden set of 40 alerts), or `--live --company DEMO` (generated data only).
Checks: `cd backend; .venv\Scripts\pytest; .venv\Scripts\ruff check .` and `cd frontend; npm run build`.

## Documentation

| Document | Contents |
|---|---|
| [Master plan](docs/MASTER_PLAN.md) | Goals, scope, key decisions, risks |
| [Architecture](docs/ARCHITECTURE.md) | Diagrams, folder structure, security, testing |
| [Features](docs/FEATURES.md) | MVP, optional and postponed features |
| [Database schema](docs/DATABASE_SCHEMA.md) | ER diagram and table definitions |
| [API plan](docs/API_PLAN.md) | REST endpoints |
| [ML pipeline](docs/ML_PIPELINE.md) | Rules, models, scoring, learning from reviews, evaluation |
| [Phase roadmap](docs/PHASE_ROADMAP.md) | Three-day schedule |
| [Free deployment](docs/FREE_DEPLOYMENT.md) | ₹0/month hosting and its limits |
| [Learning roadmap](docs/LEARNING_ROADMAP.md) | What to study, in build order |

## Data warning

This repository is public and the demo is meant to run on free services. Use **synthetic data only**. Never commit real financial records, API keys or database passwords.
