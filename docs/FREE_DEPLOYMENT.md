# Free Deployment (₹0/month)

Checked against official pages on **8 December 2026**. Free tiers change; check again before deploying.

## Recommendation

| Need | Service |
|---|---|
| Frontend and subdomain | Cloudflare Pages (`*.pages.dev`) |
| Backend and subdomain | Render free web service (`*.onrender.com`) |
| Database | Neon Free |
| File storage | None in the MVP |
| Code and CI | GitHub + GitHub Actions |
| LLM | Gemini API free tier; Groq as fallback |

## Limits

| Service | Free limits | Card | Sleep | Type |
|---|---|---|---|---|
| [Cloudflare Pages](https://developers.cloudflare.com/pages/platform/limits/) | 500 builds/month, 20,000 files, 25 MiB per file. No bandwidth cap listed | Not stated | None for static files | Ongoing free plan |
| [Render web service](https://render.com/docs/free) | 750 hours/month per workspace, 0.1 CPU, 512 MB RAM, temporary disk. Bandwidth and build minutes are capped | Not stated on the docs page; confirm at sign-up | After 15 idle minutes; about 1 minute to wake | Ongoing free instance |
| [Neon](https://neon.com/pricing) | 1 GB storage per project, 100 CU-hours/month, 5 GB egress | Not required | After 5 idle minutes | Permanent free plan |
| [GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions) | Free on standard runners for public repositories | Not required | — | Ongoing |
| [Gemini API](https://ai.google.dev/gemini-api/docs/pricing) | Some Flash models free; rate limits shown per project in AI Studio | Not required (third-party sources) | — | Free tier; **data may be used to improve Google products** |
| [Groq](https://console.groq.com/docs/rate-limits) | For example 30 requests/min and 1,000/day on `openai/gpt-oss-120b` | Not required (third-party sources) | — | Check your console for current free limits |

If Render has no payment method and a usage cap is exceeded, services are suspended instead of billed. Keep it that way: **do not add a card**.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| [Render PostgreSQL](https://render.com/docs/free) | Free database expires after 30 days |
| [Hugging Face Docker Spaces](https://huggingface.co/docs/hub/spaces-overview) | Creating one now requires a paid plan |
| Koyeb | Third-party sources report a card is required |
| [Supabase](https://supabase.com/pricing) | 500 MB database, and projects pause after 1 week idle |
| [Cloudflare R2](https://developers.cloudflare.com/r2/pricing/) | Not needed; whether a payment method is required to enable it is unconfirmed |
| [FastAPI Cloud](https://fastapicloud.com/pricing) | **Backup choice.** No card, but 180 replica-hours and 5 GB outbound on Hobby |

If file storage is needed later, Supabase Storage offers 1 GB free (50 MB per file per third-party sources).

## Communication and security

```mermaid
flowchart LR
    B[Browser] -->|HTTPS| P[pages.dev: static files]
    B -->|HTTPS + token, CORS allowlist| R[onrender.com: FastAPI]
    R -->|TLS, sslmode=require| N[(Neon)]
    R -->|HTTPS + API key| L[LLM]
```

## Deployment steps

Choose the Singapore region for both Neon and Render if offered; it is close to India and keeps the API next to the database.

### 1. Neon
1. Sign up and create a project.
2. Copy the pooled connection string for the app and the direct one for migrations.
3. Use the `postgresql+psycopg://` prefix and keep `sslmode=require`. With the pooled string, disable psycopg prepared statements (`prepare_threshold=None`).

### 2. Render
1. New → Web Service → connect the repository.
2. Root directory `backend`; runtime Python; instance type **Free**.
3. Build: `pip install -r requirements.txt`
4. Start: `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
5. Environment variables: `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `JWT_SECRET`, `CORS_ORIGINS`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `PYTHON_VERSION`.
6. Health check path: `/api/v1/health`.

### 3. Cloudflare
1. Workers & Pages → create a Pages project from the repository.
2. Root `frontend`; build `npm run build`; output `dist`.
3. Variable `VITE_API_BASE_URL=https://<service>.onrender.com/api/v1`.
4. Add the final Pages URL to `CORS_ORIGINS` on Render.

### 4. Data and CI
1. Run the user and sample-data scripts once from your computer against Neon.
2. Add a GitHub Actions workflow for tests and builds. Render and Pages deploy from the branch themselves.

## Behaviour to expect

- The first request after idle can take about a minute. The UI should say the server is waking.
- Anything written to the Render disk is lost.
- Do not add uptime pingers to defeat sleep; it uses up free hours and database compute.
- Free services are for demos, not production financial data.
- Render and Pages URLs work without buying a domain.
