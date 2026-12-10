# Financial Eye

**AI-Powered Financial Intelligence & Anomaly Detection Platform**

Financial Eye imports sales, purchase, payment and bank data, shows the financial position on a dashboard, flags suspicious transactions with rules and an Isolation Forest model, and answers questions about those flags using the actual records.

> **Status: Phase 3 (detection) built, awaiting review.** Sign-in, customers and suppliers, CSV/Excel import, the synthetic data generator, invoices, payments, bank auto-matching, the dashboard and detection (rules plus Isolation Forest) work. The investigation queue and AI explanations come in Phase 4.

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
| AI | LLM API (Gemini free tier, Groq as fallback) |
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
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m scripts.create_user you@example.com --role admin   # asks for a password
cd ..
backend\.venv\Scripts\uvicorn app.main:app --reload --app-dir backend

# frontend (second terminal)  -> http://localhost:5180
cd frontend
npm install
npm run dev
```

**Sample data:** `cd backend; .venv\Scripts\python -m scripts.generate_data --xlsx` writes a synthetic distributor's books (about 3,100 invoices and 2,900 payments over 18 months) to `data/generated/`, with about 3% injected anomalies. The answer key goes to `data/generated/evaluation/` and is only for measuring detection; never import it. The same `--seed` always gives the same files.

**Trying the import page:** `data/samples/` has two small files: four parties, then invoices with deliberate mistakes. See [data/samples/README.md](data/samples/README.md).

The API will not start without `JWT_SECRET` (at least 32 characters). There is no sign-up: users are created with `scripts.create_user`, with role `admin`, `analyst` or `viewer`. Add `--reset-password` to change a password.

Checks: `cd backend; .venv\Scripts\pytest; .venv\Scripts\ruff check .` and `cd frontend; npm run build`.

## Documentation

| Document | Contents |
|---|---|
| [Master plan](docs/MASTER_PLAN.md) | Goals, scope, key decisions, risks |
| [Architecture](docs/ARCHITECTURE.md) | Diagrams, folder structure, security, testing |
| [Features](docs/FEATURES.md) | MVP, optional and postponed features |
| [Database schema](docs/DATABASE_SCHEMA.md) | ER diagram and table definitions |
| [API plan](docs/API_PLAN.md) | REST endpoints |
| [ML pipeline](docs/ML_PIPELINE.md) | Rules, model, scoring, evaluation |
| [Phase roadmap](docs/PHASE_ROADMAP.md) | Three-day schedule |
| [Free deployment](docs/FREE_DEPLOYMENT.md) | ₹0/month hosting and its limits |
| [Learning roadmap](docs/LEARNING_ROADMAP.md) | What to study, in build order |

## Data warning

This repository is public and the demo is meant to run on free services. Use **synthetic data only**. Never commit real financial records, API keys or database passwords.
