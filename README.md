# Financial Eye

**AI-Powered Financial Intelligence & Anomaly Detection Platform**

Financial Eye imports sales, purchase, payment and bank data, shows the financial position on a dashboard, flags suspicious transactions with rules and an Isolation Forest model, and answers questions about those flags using the actual records.

> **Status: Phase 0 (setup) done.** The apps start and connect to the database. No business features exist yet.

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

# backend  -> http://localhost:8000/docs
python -m venv backend\.venv
backend\.venv\Scripts\pip install -r backend\requirements-dev.txt
backend\.venv\Scripts\uvicorn app.main:app --reload --app-dir backend

# frontend (second terminal)  -> http://localhost:5180
cd frontend
npm install
npm run dev
```

Copy `.env.example` to `.env` only if you need to change a default.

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
