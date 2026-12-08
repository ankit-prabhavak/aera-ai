# Deployment (Phase 8)

Target topology: **Vercel** (Next.js frontend) -> **Render** (FastAPI API + ingestion worker) -> **Supabase Postgres** (pgvector) and **Cloudflare R2** (documents). An LLM provider key is optional: without one AERA answers with cited passages only.

> **Status:** the configuration below is written and partly verified (see "What was verified"), but **nothing has been deployed**. Creating Render/Vercel/Supabase/R2 accounts needs your credentials, which this build environment does not have, so there is no public demo URL yet.

## What was verified, and what was not

| Item | Status |
|---|---|
| Production settings validation (fails at startup on local storage, localhost/http CORS, disabled rate limits) | Unit-tested |
| `/health` and `/ready` (DB + migrations; 503 without leaking details) | Unit-tested; run live under `ENVIRONMENT=production` (docs disabled, HSTS on) |
| Backend start command (`alembic upgrade head && uvicorn ...`) | Run against a real Postgres 16 + pgvector with production settings |
| Next.js standalone build and server (security headers, CSP with the API origin) | Built and served locally |
| `docker-compose.yml` and `render.yaml` | Parsed/validated (`docker compose config`, YAML load) |
| **Docker image builds** (both Dockerfiles) | **Not built here: no Docker daemon.** CI's `docker` job builds both images and boots the API in production mode on every push |
| Torch/model install in the image, model baking, image size | **Unverified** |
| Render, Vercel, Supabase, R2 integration | **Unverified** (no accounts) |

## 1. Supabase (database)

1. Create a project; in SQL editor run `create extension if not exists vector;` (the migration also does this).
2. Use the **direct connection** or the **session pooler** (port 5432) string. **Do not use the transaction pooler (port 6543):** asyncpg prepared statements and the LangGraph checkpointer (psycopg) break under PgBouncer transaction mode.
3. Set `DATABASE_URL=postgresql+asyncpg://USER:PASSWORD@HOST:5432/postgres?ssl=require` (the app rewrites it for psycopg internally).

## 2. Cloudflare R2 (documents)

Create a bucket (private), an API token with read/write on that bucket, and note the S3 endpoint `https://<account-id>.r2.cloudflarestorage.com`. Set `OBJECT_STORAGE_ENDPOINT`, `OBJECT_STORAGE_BUCKET`, `OBJECT_STORAGE_ACCESS_KEY`, `OBJECT_STORAGE_SECRET_KEY`. Production refuses to start with local storage.

## 3. Render (API + worker)

`render.yaml` defines `aera-api` (health check `/ready`) and `aera-worker` (`python -m app.workers.ingest`). Use "New > Blueprint", then fill the `sync: false` variables. Notes:

- **Memory:** the embedding model plus PyTorch needs about 1.5 GB RAM. Pick an instance of 2 GB or more; the 512 MB tier will be OOM-killed. (Plan names and prices change; check Render's current pricing.)
- API and worker both load the embedder (API for query embedding, worker for indexing).
- Migrations run on API start. With more than one API replica, run `alembic upgrade head` as a pre-deploy step instead and override the start command to just uvicorn (concurrent migrations can race).
- **Client IPs:** set `TRUSTED_PROXY_COUNT=1` on Render and the same random `BFF_SHARED_SECRET` (32+ chars) on the API and the Vercel project; without them every user behind the proxy shares one rate-limit bucket. After deploying, check that an audit-log IP is yours.
- Several API replicas are supported in principle: rate limits are shared through an UNLOGGED Postgres table (`RATE_LIMIT_BACKEND=postgres`), ingestion jobs use `FOR UPDATE SKIP LOCKED`, login lockout is an atomic update, and a live workflow heartbeats so another replica only resumes a run whose owner stopped (idle for `WORKFLOW_STALE_SECONDS`, claimed by compare-and-set). **This has not been load- or failure-tested with real replicas here**, so start with one and scale deliberately. Run migrations as a pre-deploy step (not on every replica's start) once you have more than one.
- Set `CORS_ORIGINS` to the exact Vercel origin (https only).
- Optional: `OPENROUTER_API_KEY` (+ `LLM_MODEL`, `LLM_FALLBACK_MODELS`, see `backend/.env.example`). Free models can disappear: set a fallback chain.

## 3b. Resend (email)

Create a Resend account, verify your sending domain (DNS records), and create an API key. Set `EMAIL_BACKEND=resend`, `RESEND_API_KEY`, `EMAIL_FROM` (`AERA <no-reply@your-domain>`) and `APP_BASE_URL` (the https Vercel origin, used in links). Production refuses to start with `EMAIL_BACKEND=log` or a Resend config missing its key/sender. Until a domain is verified Resend only delivers to your own address, so test with that. Delivery was **not** exercised against the real API here (no network); tests use a mock transport to pin the request.

## 4. Vercel (frontend)

Import the repo, set **Root Directory** to `frontend`, and set `NEXT_PUBLIC_API_URL` to the Render API URL (public, no secrets). Redeploy whenever it changes because it is inlined at build time and in the CSP `connect-src`.

## 5. First-run checklist

1. `curl https://<api>/ready` returns `{"status":"ready"}`.
2. Register an account in the UI, create a workspace, upload the documents in `evaluation/corpus/` (fictional sample policies); wait for status `indexed`.
3. Ask a question; confirm cited sources. Without an LLM key you get "degraded" cited passages.
4. As owner open the workspace Analytics panel.
5. Run the evaluation against a *scratch* database (`docs/evaluation.md`) before trusting retrieval thresholds.

## Local production-like run

```bash
export JWT_SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_urlsafe(48))")
docker compose --profile full up --build      # db + API (+ in-process worker) + production frontend on :3000
INSTALL_ML=false docker compose up --build    # skip the embedding model (indexing will fail loudly)
```

## Operations

- Logs are redacted for secrets and bearer tokens; do not add request bodies to logs.
- Back up Supabase and the R2 bucket independently; deleting a document removes its object and chunks, backups follow your provider's retention.
- Rotate `JWT_SECRET_KEY` to invalidate all access tokens (refresh tokens are server-side and rotate on use).
