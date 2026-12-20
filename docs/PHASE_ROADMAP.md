# Phase Roadmap

## Current roadmap (approved 11 December 2026)

The MVP (Phases 0–3) and Phases 4–11 (multi-company, investigation centre, AI, UI design, risk profiles, advanced ML, forecasting, reports and hardening) are built. The approved enhancement turns Financial Eye into a multi-company AI financial intelligence and anomaly detection platform. Full technical plan: [ENHANCEMENT_PLAN.md](ENHANCEMENT_PLAN.md).

| Phase | Name | Hours | Status |
|---|---|---|---|
| 0 | Setup | — | ✅ Done |
| 1 | Data foundation | — | ✅ Done |
| 2 | Invoices, payments, dashboard | — | ✅ Done |
| 3 | Detection: 9 rules, Isolation Forest, scoring | — | ✅ Done |
| 4 | Multi-company foundation | 14–18 | ✅ Done (merged 12 December 2026) |
| 5 | Investigation centre | 8–11 | ✅ Done (merged 12 December 2026) |
| 6 | AI: explanations, assistant, reports | 12–16 | ✅ Done (merged 19 December 2026) |
| 7 | UI design (Emerald Ledger, light and dark) | 10–14 | ✅ Done (merged 19 December 2026) |
| 8 | Risk profiles and advanced transaction analysis | 12–16 | ✅ Done (merged 19 December 2026) |
| 9 | Advanced ML (statistical detector, evaluated scoring, learning from reviews; LOF and XGBoost evaluated, not used) | 20–28 | ✅ Done (merged 19 December 2026) |
| 10 | Financial intelligence and forecasting | 10–14 | ✅ Done (merged locally 20 December 2026; seed 1234 not yet looked at) |
| 11 | Reports, hardening, deployment | 8–12 | ✅ High-priority items done (reports API with CSV and Excel export, security review and tests, input limits, errors and headers; merged locally 21 December 2026) |
| 11b | Medium-priority items | 3–5 | 🟡 Reports page, rate limits on the expensive routes, documentation refresh built (awaiting review); row-level security for `company_members`, `users` and `companies` is the last item (see CLAUDE.md). Deployment is the owner's: [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md) |

Total for Phases 4–11: about 94–129 hours. What remains is the backlog ([PHASE_11_BACKLOG.md](PHASE_11_BACKLOG.md)) and the owner's deployment. Order and reasons: [ENHANCEMENT_PLAN.md, section 2](ENHANCEMENT_PLAN.md#2-phase-order). Cut list if time is short: [section 8](ENHANCEMENT_PLAN.md#8-estimates).

---

## Original MVP plan (kept for history)

The phases below were the plan for the MVP. Phases 0–3 were built from it. Its Phases 4 and 5 are replaced by Phases 4–11 above; multi-company and XGBoost, postponed here, are now approved.

About **35 hours over 3 days**, with Claude Code writing most of the code and you reviewing it. The estimates have little spare time.

| Day | Phases | Hours | End of day |
|---|---|---|---|
| 1 | 0, 1, start of 2 | 11.5 | Data imports and shows in lists |
| 2 | rest of 2, 3 | 12.5 | Dashboard and flags work |
| 3 | 4, 5 | 11 | Investigator, reports, live URL |

## Phase 0 — Setup (2 h)

| Item | Detail |
|---|---|
| Tasks | Folders, `.gitignore`, `.env.example`, dependencies, local database, CI; create Neon, Render and Cloudflare accounts |
| Frontend | Vite + Vue + TypeScript + Tailwind + Router + Pinia + Chart.js |
| Backend | Virtual environment, FastAPI skeleton, `/health` |
| Database | PostgreSQL in Docker Compose, Alembic |
| AI/ML | Install Pandas, NumPy, scikit-learn; get an LLM key |
| Output | Both apps run locally; empty apps deployed once |
| Depends on | Plan approval |

Deploying the empty apps on Day 1 finds hosting problems early.

## Phase 1 — Data foundation (7 h)

| Item | Detail |
|---|---|
| Tasks | Schema, login, parties, synthetic data, import |
| Frontend (2 h) | Layout, login, import page, parties page |
| Backend (3 h) | Auth, parties, CSV/Excel parsing and validation |
| Database (1 h) | All tables in the first migration |
| AI/ML (1 h) | Synthetic data generator with injected anomalies |
| Output | Sample files import with clear row errors |
| Depends on | Phase 0 |

## Phase 2 — Invoices, payments, dashboard (9 h)

| Item | Detail |
|---|---|
| Tasks | Invoice and payment flows, matching, dashboard |
| Frontend (4.5 h) | Shared invoice list, form and detail; payments; dashboard charts and filters |
| Backend (4 h) | Invoice, payment, matching and dashboard endpoints |
| Database (0.5 h) | Indexes, aggregate queries |
| AI/ML | None |
| Output | Correct totals, statuses and ageing |
| Depends on | Phase 1 |

## Phase 3 — Detection (6 h)

| Item | Detail |
|---|---|
| Tasks | Rules, features, Isolation Forest, scoring, evaluation |
| Frontend (0.5 h) | "Run detection" button and status |
| Backend (1 h) | Run endpoints, background task |
| Database (0.5 h) | Alert upsert that preserves review data |
| AI/ML (4 h) | Rules, features, model, scoring, tests |
| Output | Alerts with evidence; evaluation numbers |
| Depends on | Phase 2 |

## Phase 4 — Investigation and AI (6 h)

| Item | Detail |
|---|---|
| Tasks | Alert queue and detail, notes, explanations, assistant |
| Frontend (2.5 h) | Queue, case detail, assistant page with record links |
| Backend (1 h) | Alert and note endpoints |
| Database | None new |
| AI/ML (2.5 h) | LLM client, tools, citation check, template fallback |
| Output | Flags can be explained, reviewed and questioned |
| Depends on | Phase 3 |

## Phase 5 — Reports, hardening, deployment (4 h + 1 h buffer)

| Item | Detail |
|---|---|
| Tasks | Reports, CSV export, security checks, tests, deploy, demo script |
| Frontend (1 h) | Reports page, loading, empty and error states |
| Backend (1 h) | Report and export endpoints, rate limits |
| Database (0.5 h) | Migrate and seed Neon |
| AI/ML (0.5 h) | Verify detection on the hosted server |
| Deployment (1 h) | Final deploy and smoke test |
| Output | Public demo |
| Depends on | All earlier phases |

## Scope control

**Must have:** import, invoices, payments, dashboard, rules, Isolation Forest, investigation centre, AI explanations and questions, CSV export, login, deployment.

**Optional:** manual bank matching, Excel export, extra charts, automatic detection after import, fuzzy party names.

**Postponed:** XGBoost, SHAP, multi-company, multi-currency, GST engine, OCR, integrations, notifications, PDF reports.

**If behind, cut in this order**

1. All optional items
2. Invoice and payment editing screens (rely on import and create)
3. Reports page (put export buttons on existing lists)
4. Free-form assistant (keep "Explain this flag" and the summary)

Do not cut: validation, detection tests, evidence display, or authentication.

**Two-day version:** apply cuts 1–4 and skip bank matching. This drops about 8–10 hours, leaving two very long days.

## Checkpoint after each phase

Run the tests, try the feature by hand, commit, and explain back in your own words how it works.
