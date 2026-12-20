# Phase 11 backlog: medium and low priority

Written 20 December 2026 at the owner's request: Phase 11 does the **high-priority** items only; everything below is noted here and left for later. Deployment is separate: see [DEPLOYMENT_TODO.md](DEPLOYMENT_TODO.md).

## What Phase 11 does now (high priority)

| Item | Why it is high |
|---|---|
| Reports API: sales and purchase registers, financial summary, flagged transactions, with filters and CSV export | A "Must" feature in [FEATURES.md](FEATURES.md); the data leaves the system, so it needs escaping, limits and an audit event |
| Report tests, including company isolation and roles | A new endpoint without isolation tests is not allowed (ENHANCEMENT_PLAN section 10) |
| Security review: every route needs sign-in, a company and the right role; every company table has row-level security; fixes | Cross-company leaks are the most serious risk |
| Input limits and a request body size cap | A public API must bound what it reads |
| Errors, headers and a production switch: no stack traces, no echoed input, security headers, `/docs` off in production | Information leaks |
| Secret and dependency checks | The repository is public |
| Final run: tests, lint, build, checkpoint | |

## Done after this note was written

At the owner's request Excel export of reports was added (20 December 2026). The request id, access log (no bodies, tokens or query strings) and log level were built together with the error handling because they share one middleware.

## Medium priority (noted, not done)

| Item | Hours | Notes |
|---|---|---|
| **Reports page** in the Phase 7 style: report picker, filters (dates, party, status, level), totals, table with paging, export and print buttons | 1.25–1.75 | Until then the reports are used through the API (`/docs`) or by link. Use the existing tokens, `PaginationBar`, `ErrorNote`, `EmptyState`. Download with the bearer token like the import templates do, not a plain link |
| Browser check of the reports page in light, dark and phone size | 0.25–0.5 | Build to a scratch folder and `vite preview --outDir ... --bypass-lock`; stop only servers that were started |
| Row-level security for `company_members`, `users` and `companies` | 1–1.5 | Needs the user id as a per-request database setting, with policies such as "my own memberships or my companies' members"; touches login and company management, so it needs its own migration and tests. Today the application guards these tables (tests in test_companies.py and test_security.py) |
| Rate limits on the other expensive routes: import upload, attachment upload, detection and forecast runs, bank auto-match | 0.25–0.5 | The `throttle` dependency in `app/api/deps.py` exists and is used by the report export; add it to the others. Counts are in memory (single process) |
| Documentation refresh: README status line, API plan, ARCHITECTURE (MVP-era), DATABASE_SCHEMA main text (MVP), PHASE_ROADMAP (Phase 10 still "planned") | 0.5–0.75 | The list of stale documents is in PROJECT_OVERVIEW section 13 |

## Low priority (noted, not done)

| Item | Notes |
|---|---|
| Print layout for reports | The case report already prints; reports could reuse its print rules |
| Shared rate-limit store | Needed only with more than one API process (deployment) |
| Scheduled or emailed reports, PDF reports | "Later" in FEATURES.md; email and server-made PDFs are not planned |
| Dependency audit as a CI job | Run once by hand in Phase 11; a CI job would fail on new advisories without a code change, so it is the owner's call |
| Component and end-to-end tests (Vitest, Playwright) | Postponed since the MVP |
| Manual bank match screen, risk distribution chart | Optional, never built |
| Seed 1234 figures for Phase 10 | Look once; never tune on it |
| Real-data test (UCI Online Retail II, public supplier payment files) | After the MVP; see CLAUDE.md Decisions |
| Forecast ranges cover about 75%, not 80% | Known limit (FORECASTING.md) |
