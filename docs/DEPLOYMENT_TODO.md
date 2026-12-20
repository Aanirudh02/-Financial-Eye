# Deployment: what is left to do

Written 20 December 2026. **Deployment is not part of Phase 11 and nothing here is done.** The owner decides the host and does this later. This note lists what has to be decided and done, so the work is not rediscovered. [FREE_DEPLOYMENT.md](FREE_DEPLOYMENT.md) is an older proposal (Cloudflare Pages, Render, Neon, about 0 per month), not a decision.

Phase 11 (reports and hardening) makes the application safe to deploy and adds the settings listed in section 2, but it does not choose or configure a host.

## 1. Decisions the owner must make first

| Decision | Why it matters |
|---|---|
| **Is real company data ever used?** | If yes: no free Gemini tier (it may use inputs to improve Google's products), so a paid tier or another provider, or no AI. If no (demo with generated data only): the free tier is fine |
| Host for the API | The API is one FastAPI process plus background tasks. It needs persistent connections to PostgreSQL and enough memory for detection (pandas and scikit-learn). **Memory has not been measured on a small host**: measure a detection run and a forecast run on the target size before choosing |
| Host for the database | PostgreSQL 17 with row-level security, two logins, `JSONB`. The host must allow creating a second (non-owner) login and must keep it non-superuser. Free databases pause or limit storage; attachments live in the database (100 MB per company) |
| Host for the frontend | Static files from `npm run build`. Any static host works |
| Domains and HTTPS | One origin for the page and one for the API, or the same origin through a proxy. HTTPS everywhere |
| Who creates users | There is no sign-up. An operator runs `scripts.create_user` (needs shell access to the API environment) or a small admin step must be added |
| Demo or real use | A demo wants synthetic data loaded and a read-only (viewer) account; real use wants none of the generated data |

## 2. Configuration to set (nothing secret goes into the repository)

| Setting | Notes |
|---|---|
| `DATABASE_URL` | The **app** login (`financial_eye_app`): not the owner, not a superuser, so row-level security applies. Use a new strong password, not the development one. TLS required (`sslmode=require` or stricter) |
| `MIGRATION_DATABASE_URL` | The table owner. Used only by Alembic and `scripts.setup_app_role`; do not give it to the running API |
| `JWT_SECRET` | At least 32 random characters; generate a new one for production; changing it signs everyone out |
| `JWT_EXPIRE_HOURS` | Default 8 |
| `CORS_ORIGINS` | Exactly the frontend origin(s); `X-Company-Id` must stay allowed (already in code) |
| `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `AI_REQUESTS_PER_MINUTE`, `AI_DAILY_CAP_PER_COMPANY` | Optional. Without a key everything works except free-form questions |
| `VITE_API_BASE_URL` | Build-time, public: the API's public URL. Never put a secret in any `VITE_*` variable |
| Phase 11 additions (added by the hardening work; see its section in CLAUDE.md for the final names) | An environment switch that turns off `/docs` and `/openapi.json` and refuses development defaults in production, a log level, an optional HSTS switch |

## 3. Steps once a host is chosen

1. **Database.** Create the database and the owner login; run `alembic upgrade head` as the owner; run `python -m scripts.setup_app_role` (it creates the app login and its grants); check the API's startup log has no "can bypass row-level security" warning.
2. **API.** Python 3.13; `pip install -r backend/requirements.txt` (no dev tools); run `uvicorn app.main:app --app-dir backend` behind HTTPS. Behind a proxy use `--proxy-headers` and trust only the proxy's address, or the login limit sees the proxy's address for everyone. Decide the number of workers (see section 4).
3. **Migrations on start or as a deploy step.** Decide which. Running `alembic upgrade head` as a separate release step (with the owner login) is safer than doing it inside the API process, which must not hold the owner login.
4. **Frontend.** `npm ci && npm run build` with `VITE_API_BASE_URL` set; publish `frontend/dist`. Single-page app: unknown paths must serve `index.html` (a fallback rule on the host).
5. **First users.** Create a superuser and a company (`scripts.create_user ... --superuser --company CODE --role admin`), then add members on the Companies page.
6. **Demo data (only for a demo).** `python -m scripts.generate_data --companies 3` and `python -m scripts.load_generated --user ... --detect`. Generated files stay out of Git (`data/generated/` is ignored).
7. **CI.** The existing workflow runs lint, migrations, tests and the frontend build on every push. Add a deploy job only after the host is chosen; give it secrets through the host's secret store, never the repository.
8. **Smoke test on the live URL.** Sign in, switch company, import the sample file, run detection, open a case, make a forecast, export a report, and sign out. Check as a viewer that no edit button appears. Check that company A's user gets 404 for company B's ids.

## 4. Things that need an answer before real use

| Topic | State today | To do |
|---|---|---|
| **Backups** | None | Daily database backups with a tested restore. The audit trail and every case live in the database. Decide retention |
| **Several API processes** | The login limit and the AI and export limits are in process memory | With more than one process or instance each counts alone. Either run one process, or move the counts to the database or a shared store |
| **Memory** | Not measured on a small host | Measure peak memory of a detection run (largest company), a training run and a forecast run; set record caps if needed |
| **Detection runs** | A FastAPI background task in the API process | Fine for one process. A run is lost if the process restarts mid-run (it is marked dead after 30 minutes); decide if that is acceptable |
| **Cold starts** | `/health` does not touch the database so a host can ping it | Free hosts sleep; the first request after sleep is slow. Say so on the demo |
| **Monitoring and alerts** | Phase 11 adds request logs with an id and no sensitive data | Choose where logs go, who is told when the API or database is down, and what "healthy" means (`/health`, `/health/db`) |
| **Secrets rotation** | Manual | Know how to rotate `JWT_SECRET`, the app login password and the LLM key, and what each breaks |
| **Database growth** | Attachments (up to 100 MB per company), `ai_outputs` and `audit_events` only grow | Watch size; decide an archive or cleanup rule (they are append-only for the app login, so cleanup is an owner task) |
| **Data protection** | Generated data only | Real data brings legal duties (consent, retention, where it is stored, who can see it). Decide before any real upload |
| **Updates** | Dependencies are pinned | Plan regular updates and run the dependency audit (`pip-audit`, `npm audit`) |
| **Real-data test** | Not done | After the MVP: UCI Online Retail II and public supplier payment files, to see how detection behaves outside generated data. Seed 1234 for Phase 10 is also still unlooked-at |

## 5. Checklist before telling anyone the URL

- [ ] `DATABASE_URL` login is not a superuser and does not own the tables (startup log has no warning)
- [ ] All migrations applied (`alembic current` shows `0008` or later)
- [ ] New `JWT_SECRET`, new database passwords, no development defaults anywhere
- [ ] `/docs` and `/openapi.json` are off in production
- [ ] CORS lists only the real frontend origin
- [ ] HTTPS on both origins; database connection uses TLS
- [ ] A working backup and a restore that was tried
- [ ] No real keys or data committed (`git log -p` scan; the repository is public)
- [ ] AI: either off, or a provider whose terms allow the data that will be sent
- [ ] The smoke test in section 3, step 8, passed on the live URL
