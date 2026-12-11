# Architecture

> Describes the MVP as built. Planned changes for multi-company, investigation, AI, ML and forecasting are in [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md) (sections 3 and 4).

## 1. System architecture

```mermaid
flowchart LR
    U[User browser]
    subgraph CF[Cloudflare Pages]
        SPA[Vue 3 SPA]
    end
    subgraph RD[Render web service]
        API[FastAPI routers]
        SVC[Services]
        DET[Detection engine]
        AI[AI investigator]
    end
    DB[(Neon PostgreSQL)]
    LLM[LLM API]

    U -->|HTTPS| SPA
    SPA -->|HTTPS JSON + bearer token| API
    API --> SVC
    API --> DET
    API --> AI
    SVC -->|TLS| DB
    DET -->|TLS| DB
    AI -->|read-only queries| SVC
    AI -->|HTTPS, server-side key| LLM
```

The browser talks only to the API. It never holds the database password or the LLM key.

## 2. Repository structure (to be created after approval)

```text
financial-eye/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/          # config, security, logging
│   │   ├── db/            # engine, session
│   │   ├── models/        # SQLAlchemy models
│   │   ├── schemas/       # Pydantic request/response models
│   │   ├── api/v1/        # routers, one file per resource
│   │   ├── services/      # business logic
│   │   ├── importers/     # CSV/Excel parsing and validation
│   │   ├── ml/            # features, rules, model, scoring
│   │   └── ai/            # LLM client, tools, prompts
│   ├── alembic/
│   ├── scripts/           # synthetic data, create user
│   ├── tests/
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/           # typed HTTP client
│   │   ├── router/
│   │   ├── stores/        # Pinia
│   │   ├── views/         # one per page
│   │   ├── components/    # tables, forms, charts
│   │   ├── composables/
│   │   └── types/
│   └── package.json
├── data/samples/          # synthetic files only
├── docs/
├── .github/workflows/ci.yml
├── docker-compose.yml     # local PostgreSQL
├── .env.example
├── .gitignore
└── README.md
```

## 3. Module dependencies

```mermaid
flowchart TD
    AUTH[Auth] --> IMP[Data import]
    AUTH --> PAR[Parties]
    PAR --> INV[Sales and purchase invoices]
    IMP --> INV
    INV --> PAY[Payments and bank transactions]
    INV --> DASH[Dashboard]
    PAY --> DASH
    INV --> DET[Rules and ML detection]
    PAY --> DET
    DET --> CASE[Investigation centre]
    CASE --> AI[AI investigator]
    DASH --> AI
    DASH --> REP[Reports and export]
    CASE --> REP
```

Inside the backend, dependencies point one way: `api → services → models`. Routers hold no business logic, and `ml/` works on DataFrames so it can be tested without a web server.

## 4. Frontend pages

| Route | Page |
|---|---|
| `/login` | Sign in |
| `/` | Dashboard |
| `/import` | Upload, validation results, history |
| `/parties` | Customers and suppliers |
| `/sales` | Sales invoices (list, create, detail) |
| `/purchases` | Purchase invoices (list, create, detail) |
| `/payments` | Payments and bank transactions |
| `/investigations` | Flag queue and case detail |
| `/assistant` | AI investigator |
| `/reports` | Filtered reports and export |

Sales and purchases share the same components, switched by a `type` prop.

## 5. Authentication and security

**Authentication**

- Email and password. Passwords hashed with Argon2.
- A short-lived JWT (8 hours) sent as `Authorization: Bearer`. The frontend and API are on different sites, so cross-site cookies are avoided.
- The token is kept in `sessionStorage`. This is acceptable for an MVP and requires care against XSS: no `v-html` with data or LLM output.
- No public sign-up. Users are created with a script.
- Roles: `admin` (everything), `analyst` (data and reviews), `viewer` (read-only, for demos).

**Security controls**

| Area | Control |
|---|---|
| Transport | HTTPS everywhere; database connection requires TLS |
| Secrets | Host environment variables; `.env` ignored by Git; never in `VITE_*` variables, which are public |
| CORS | Exact allowlist of the frontend origin and localhost |
| Input | Pydantic validation; SQLAlchemy bound parameters |
| Uploads | Extension and content check, 5 MB and 20,000-row limits, parsed in memory |
| Export | Escape cells starting with `=`, `+`, `-`, `@` to stop spreadsheet formula injection |
| Rate limits | Login and assistant endpoints |
| LLM | Read-only tools with validated arguments; record text treated as data, not instructions; output rendered as plain text |
| Errors | No stack traces or SQL in responses |

**Postponed:** refresh tokens, password reset, MFA, full audit log.

## 6. Testing strategy

| Level | Tool | What it covers | Priority |
|---|---|---|---|
| Unit | pytest | Validators, payment status, each detection rule, score combination | Must |
| API | pytest + TestClient | Auth, permissions, import, invoice and payment flows | Must |
| Data checks | pytest | Dashboard totals against known fixtures | Must |
| ML | pytest | Injected anomalies are found; fixed random seed gives repeatable results | Must |
| AI | pytest with a fake LLM | Tool calls, citation checking, fallback | Must |
| Frontend | `vue-tsc` and build | Type and build errors | Must |
| Component / end-to-end | Vitest, Playwright | UI behaviour | Postponed |
| Manual | Demo script | The full demo story before each deploy | Must |

API tests run against real PostgreSQL (Docker locally, a service container in CI), not SQLite, because the schema uses `JSONB` and `NUMERIC`.

CI on every push: lint (`ruff`), `pytest`, type check and frontend build.
