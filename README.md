# AERA - Assistant for Quick Response and Action

Enterprise knowledge intelligence platform: permissioned document search, source-grounded answers, document analysis and human-approved agent workflows.

**Status: Phases 1-6 of 8 complete.** AERA ingests documents, answers questions with verified citations, runs a human-approved research-brief agent, and summarizes, compares, extracts from and reports on documents. Evaluation and deployment are not built yet. **Neither the real embedding model nor a live LLM provider has been run** (the sandbox cannot reach them); see the Phase 3 caveats.

## Phase checklist

| Phase | Scope | Status |
|---|---|---|
| 1 | Foundation: auth, orgs/workspaces, RBAC, tenant isolation, audit log, migrations, frontend shell | **Done** (tested) |
| 2 | Uploads, object storage, extraction, chunking, embeddings, pgvector, ingestion status | **Done**, with one caveat (below) |
| 3 | Hybrid retrieval, reranking, citations, LLM provider abstraction, streaming chat | **Done**, with caveats (below) |
| 4 | LangGraph agents, verification loop, human approval, checkpointing | **Done**, with caveats (below) |
| 5 | Summarize, compare, extract, reports | **Done**, with caveats (below) |
| 6 | Prompt-injection defense, tool allowlists, expanded audit, hardened rate limiting | **Done**, with caveats (below) |
| 7 | Evaluation dataset and metrics, LangSmith, analytics | **Done**, with caveats (below) |
| 8 | Production Docker, Vercel/Render/Supabase/R2 deployment, public demo | **Config done, not deployed**: images unbuilt locally, no public demo (see `docs/deployment.md`) |

### Phase 6 details

Done and tested (261 backend tests, 63 frontend tests). Control-by-control table with test names: `docs/security.md` ("Phase 6: hardening").
- Per-user rate limits, rolling 24h LLM token quotas (user and org), workspace storage cap
- Prompt-injection signals on retrieved text, delimited untrusted sources, output sanitization against exfiltration links/images and system-prompt leakage, defanging of echoed document text
- Adversarial end-to-end tests with a model that *obeys* the attack: chat, analyses and the approval workflow hold
- Log redaction, security headers (API and UI CSP/HSTS), org-wide audit trail endpoint for org owners/admins

**Caveats:** the adversarial tests prove our controls, not that a real model resists injection; detection is regex-based; rate limits are shared across replicas through Postgres (`RATE_LIMIT_BACKEND`), and workflow runs heartbeat so recovery is lease-like, but multi-replica operation has not been tested here; the CSP is nonce-based for scripts (checked in Chromium on the auth pages only; styles still allow inline); account lockout exists (5 failures, 15 minutes) and password reset and workspace invitations work by email (Resend, `docs/deployment.md`), email verification is supported (not required to sign in; it blocks adding unverified accounts to workspaces), and accounts can add TOTP two-factor authentication (owners can require it for their organization and can reset single-organization members; no WebAuthn).

### Phase 7 details

Done and tested (302 backend tests, 66 frontend tests). Full write-up: `docs/evaluation.md`.

- **Evaluation corpus and dataset** (`evaluation/`): 8 synthetic, fictional "Northwind Logistics" documents and 83 labelled questions across factual, numeric/date, procedural, multi-document (comparisons), unanswerable, adversarial and paraphrase-style questions. Every question carries verbatim evidence quotes and required facts; tests prove each quote exists in a gold document *and* lies wholly inside one real chunk.
- **Harness** (`python -m app.evaluation.run`): uploads the corpus into a throwaway organization via the real API, runs the real worker, scores retrieval with the same `retrieve_chunks` code chat uses, then scores real `/chat` answers. Retrieval: hit@k, recall@k, doc-hit@k, MRR, evidence-gate accuracy plus a threshold sweep. Answers: fact coverage, forbidden strings (injection/leak), citation precision, refusal correctness, latency. Optional `--judge` adds an LLM faithfulness check, labelled model-graded and excluded from the gate. `--min-hit-rate` / `--min-fact-coverage` give a non-zero exit for CI.
- **LangSmith** (opt-in, `LANGSMITH_TRACING=true` + key): metadata-only runs (category, counts, timings, warning codes) through an allowlist, a client that discards inputs/outputs, and forced `LANGSMITH_HIDE_INPUTS/OUTPUTS`. Disabled by default; a no-op without a key.
- **Analytics** (`GET /workspaces/{id}/analytics?days=`, admins/owners): questions per day, grounded/degraded/no-evidence rates, latency p50/p95, feedback, token usage by operation and model, document and workflow counts, and cost only when `LLM_COST_PER_1K_*` prices are configured. A Recharts panel (with a table view) shows it on the workspace page.

**Caveats:**
- **No real-model numbers exist yet.** This sandbox cannot reach Hugging Face or any LLM provider. The only run was a plumbing check with a lexical hashing baseline, which the report labels "Not a quality result". Run the harness with `requirements-ml.txt` installed and an LLM key to get real figures.
- On that baseline the evidence gate let through essentially every unanswerable question (the "2 shared keywords" path is permissive). I did not retune thresholds against a bag-of-words embedder; use the gate sweep in a real-embedder run, then set `MIN_SIMILARITY`. Until then, refusing unanswerable questions depends on the LLM following the prompt.
- Dataset questions were written by the same author as the corpus, so the dataset flatters lexical overlap; the 8 paraphrases only partly counter that. The corpus is small and synthetic.
- Fact/refusal checks are string-based and approximate; the judge is optional and model-graded.
- LangSmith delivery could not be tested offline; tests pin what would be sent.
- Run the harness against a scratch database: it refuses to start if other documents are queued, and deletes its own organization afterwards.

### Phase 5 details

Done and tested (228 backend tests, 61 frontend tests):
- **Summarize** one document: single call, or map-reduce over batches for long ones; very long documents are sampled evenly and the coverage ("used 60 of 400 passages") is reported
- **Compare** 2-4 documents: evidence retrieved per document so each is represented; structured JSON output; any claim without a valid source, or naming a document that was not selected, is dropped and reported
- **Extract** user-defined fields (string/number/date/boolean/list): each value needs a verbatim quote that really appears in the cited passage, otherwise it is withheld (`unverified`); type mismatches are `invalid_type`; fields with no relevant passage make no model call
- **Reports**: composed deterministically from saved analyses (no model call, nothing new asserted), exported as Markdown or Word (.docx). Results are private to the user who ran them
- No LLM configured -> HTTP 503 `llm_not_configured`; nothing is faked

**Caveats:** prompts have only run against a scripted model. Analyses are synchronous requests (a long map-reduce can take a while; a background job variant is future work). Quote verification proves the quote exists in the cited passage, not that the extracted value is the right reading of it. Comparison cites passages retrieved for the focus, so it can miss content outside them. Report section numbering restarts per section. Word export is plain structure (headings, bullets, tables), not a designed template.

### Phase 4 details

Done and tested (214 backend tests, 56 frontend tests, real Postgres checkpointing):
- `research_brief` LangGraph workflow: plan -> research -> draft -> verify (bounded retry) -> **human approval interrupt** -> publish. Design and safety properties in `docs/architecture.md` section 5
- Tool allowlist with validated arguments, server-side scope, approval-gated side effects, per-call audit; tests prove a planner cannot call unlisted/side-effect tools or widen scope
- Postgres checkpoints: approval survives restarts, failed runs resume from the failed node without redoing work, crashed runs are recovered, double approval is rejected (409)
- Endpoints: start/list/get run, decision (owner/admin), retry, saved briefings. UI: run progress, draft review with citations, approve/reject, resume

**Caveats:** only one workflow exists so far, and the planner/drafter prompts have never run against a real model. The starter can approve their own run. Recovery assumes one API replica. LangSmith tracing arrived in Phase 7. Verification checks citation validity, not whether each claim is entailed by its source.

### Phase 3 details

Done and tested (197 backend tests, 49 frontend tests at the time of Phase 3):
- Provider-agnostic LLM layer (OpenRouter, Groq, Gemini, or any OpenAI-compatible endpoint): no hardcoded model, retry with backoff and `Retry-After`, error classification, model fallback chain, fast/strong tiers, streaming, per-attempt usage records
- Query understanding (LLM with cache, rule-based fallback), hybrid retrieval (pgvector cosine + Postgres full-text fused by RRF), optional cross-encoder reranker, token-budgeted context with per-document caps
- Retrieved text is delimited as untrusted sources; `[n]` citations are verified against the sources actually sent, invalid ones are removed, uncited answers are flagged ungrounded
- No evidence -> explicit "not found" with no model call; no LLM or provider failure before the first token -> retrieval-only answer with cited passages (`degraded`)
- Endpoints: `POST /workspaces/{id}/chat` (SSE), `POST .../search`, conversations (private to their owner), message feedback. Viewers can search but not chat
- Frontend: streaming chat panel with citations, degraded/ungrounded notices and feedback

**Caveats - not verified against real services:** the SentenceTransformer embedder and cross-encoder (no Hugging Face access), live OpenRouter/Groq/Gemini calls (tests use a scripted provider and `httpx.MockTransport`), and the Docker build (no daemon). Relevance thresholds (`MIN_SIMILARITY` etc.) are untuned defaults: the Phase 7 evaluation set exists but has not yet been run with the real embedder. Per-user chat rate limits and prompt-injection testing arrive in Phase 6.

### Phase 2 details

Done and tested (132 backend tests, real Postgres + pgvector, S3 path against `moto`):
- Upload validation by content signature, MIME, size, zip-bomb checks; malicious and disguised files rejected and audited
- PDF (page numbers, outline sections), DOCX (headings, tables), TXT, Markdown (sections), CSV (self-describing rows) extraction
- Configurable recursive chunking with overlap and per-chunk metadata; tenant-denormalized chunk rows
- S3-compatible object storage (R2/S3/MinIO); a local-disk backend for dev/tests that is refused in production
- DB-backed ingestion worker: SKIP LOCKED claims, exponential-backoff retry, crash recovery, permanent-vs-transient failures, manual retry, duplicate detection by SHA-256
- Document API (upload/list/get/delete/retry) with RBAC, filters, pagination, audit; frontend documents panel with live status polling
- Verified against a running server: upload 202, duplicate 409, disguised executable 422, oversized body 413, unauthenticated 401

**Caveat - the real embedding model has not been run.** The sandbox could not reach Hugging Face, so `SentenceTransformerEmbedder` (BGE-small, 384-dim) is implemented but unexecuted; tests use a deterministic hashing embedder that exists only under `backend/tests/`. Before relying on indexing, install `requirements-ml.txt`, run the worker once on a sample file, and confirm chunks are written. Also unverified: real Cloudflare R2 (only `moto`).

Known limits: no OCR (scanned PDFs fail with a clear message), no `.doc`, no document versioning workflow, upload rate limiting arrives in Phase 6.

### Phase 1 details

Done and covered by tests:
- Register, login, logout, refresh-token rotation with reuse detection (stolen-token replay revokes the whole token family)
- Argon2 password hashing, short-lived access JWT (15 min), type-checked claims, `alg=none` and expired/forged token rejection
- Organizations (tenant boundary), workspaces, memberships, four roles (owner/admin/member/viewer) enforced in the backend
- Tenant isolation: non-members get `404` (not `403`) so workspace existence is not leaked; foreign-org writes are rejected
- Last-owner protection; admins cannot grant or modify owners
- Audit log for sign-ins, membership changes and denied access (secrets redacted)
- Rate limiting on auth routes, consistent error envelope with request IDs, validation errors never echo submitted values
- Alembic migration (also enables `pgvector`), CORS allow-list, security headers
- Frontend: landing, register, login, dashboard, workspace + member management, light/dark theme, refresh token kept in an httpOnly cookie (never in page JavaScript)

Not done yet (deliberately not faked):
- **Password reset** - needs an email provider; the endpoint and page are not built
- **Email invitations** - members are added by email only if they already have an account
- Document upload/search/assistant/analytics/workflow pages (Phases 2-7)
- **Docker image build is unverified**: the dev sandbox had no Docker daemon, so `backend/Dockerfile` and `docker-compose.yml` were only syntax-checked (`docker compose config`). The CI workflow builds the image; check its first run.
- shadcn/ui: its registry was unreachable from the dev sandbox, so `components/ui/*` are hand-written with the same stack (class-variance-authority, clsx, tailwind-merge). They can be swapped for generated shadcn components later.
- Not yet deployed; no public URL exists.

## Verification performed

- **Browser smoke test** (`e2e/smoke.py`, Chromium, real API + Postgres + production frontend): register, enrol TOTP, sign out, MFA login, reload, workspace page; asserts httpOnly refresh cookie, zero CSP violations, zero page errors. It is a manual script, not yet wired into CI

- Backend: 40 pytest tests pass against real PostgreSQL 16 + pgvector with the schema built by Alembic; `ruff` and `mypy` clean; `pip-audit` reports no known vulnerabilities
- Frontend: 20 vitest tests pass; `eslint`, `tsc` and `next build` clean; `npm audit` found 0 vulnerabilities at install time
- Manual end-to-end run of the built frontend against the backend: register, cookie flag check, rotation, replay rejection, logout, wrong password, CORS allow/deny

## Run locally

Prerequisites: Python 3.11+, Node 22+, PostgreSQL 16 with the `pgvector` extension (or Docker).

```bash
# Database (Docker option)
docker run -d --name aera-db -e POSTGRES_USER=aera -e POSTGRES_PASSWORD=aera_dev_pw -e POSTGRES_DB=aera -p 5432:5432 pgvector/pgvector:pg16

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env     # then set JWT_SECRET_KEY (see comment in the file)
alembic upgrade head
uvicorn app.main:app --reload          # http://localhost:8000/docs

# Worker (indexes uploaded documents; needs the ML extra and downloads the model on first run)
pip install -r requirements-ml.txt
python -m app.workers.ingest           # or set RUN_INGESTION_WORKER=true to run it inside the API

# Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev                            # http://localhost:3000
```

Or run the database and API together: `JWT_SECRET_KEY=<32+ chars> docker compose up --build`.

### Tests

```bash
# create a test database once
createdb -h localhost -U aera aera_test && psql -h localhost -U aera -d aera_test -c "CREATE EXTENSION vector"
cd backend && pytest -q          # also: ruff check . && mypy app
cd frontend && npm test
```

## Repository layout

```
backend/    FastAPI app (api -> services -> models), Alembic migrations, tests
frontend/   Next.js App Router, Tailwind, session route handlers (BFF)
docs/       architecture.md, security.md
.github/    CI: lint, types, tests, dependency audit, Docker build, frontend build
```

Empty backend packages (`agents/`, `graphs/`, `rag/`, `ingestion/`, `workers/`, `repositories/`) are placeholders for the phases that will fill them.

## Key decisions

See `docs/architecture.md` and `docs/security.md`. In short: modular monolith, Postgres for relational data and vectors, scope-carrying `WorkspaceContext` for all tenant data access, backend-for-frontend cookie handling for refresh tokens.
