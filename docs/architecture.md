# AERA Architecture

AERA (Assistant for Quick Response and Action) is a multi-tenant enterprise knowledge platform: RAG + LangGraph agents over permissioned documents, with human-approved actions.

## 1. System overview

```
Browser -> Next.js (Vercel) -> FastAPI /api/v1 (Render)
                                  |- auth / RBAC / tenant guard
                                  |- ingestion workers (async background jobs)
                                  |- RAG service (hybrid retrieval, rerank, cite)
                                  |- LangGraph orchestrator (checkpointed)
                                  |- LLM provider abstraction (OpenRouter | Groq | Gemini)
                                  v
                       PostgreSQL + pgvector (Supabase)     Object storage (Cloudflare R2)
```

### Key decisions (and why)

| Decision | Reason |
|---|---|
| Modular monolith, not microservices | One deployable backend keeps free-tier hosting viable; module boundaries (`rag/`, `graphs/`, `ingestion/`) allow later extraction. |
| Postgres for everything incl. vectors | One system for tenancy, permissions and retrieval means isolation filters live in a single SQL `WHERE`, not synced across stores. |
| Routes -> services -> repositories | Business logic is testable without HTTP; every repository query takes a tenant scope argument. |
| Async SQLAlchemy 2.0 + asyncpg | I/O-bound workload; matches FastAPI. |
| Short-lived access JWT + rotating refresh token (hashed in DB) | Revocable sessions; stolen refresh token is detected on reuse. |
| Local sentence-transformers embeddings | Indexing costs no API credits. Model name and dimension are stored per chunk so query/document models cannot silently mismatch. |
| RRF for hybrid fusion | Combines ranked lists without calibrating incomparable BM25/cosine scores. |
| LangGraph with Postgres checkpointer | Approval interrupts can survive restarts and resume after a human decision. |

## 2. Tenancy and authorization model

- `organizations` is the tenant. Every tenant-owned table carries `organization_id`.
- `workspaces` belong to one organization; `workspace_members` link users to workspaces with a role (`owner|admin|member|viewer`).
- A request resolves a `WorkspaceContext(user, workspace, role)` through one dependency. Services receive that context, never a bare id, so a repository cannot be called without a scope.
- Non-members receive `404` (not `403`) for workspaces, so existence is not leaked.
- Permission matrix is defined once in `app/security/permissions.py` and enforced via `require_role(...)`.

| Capability | owner | admin | member | viewer |
|---|---|---|---|---|
| Manage members / settings | yes | members only (not owners) | no | no |
| Upload / retry / delete documents | yes | yes | no | no |
| List / read documents | yes | yes | yes | yes |
| Search passages (`knowledge:search`) | yes | yes | yes | yes |
| Ask the assistant / conversations (`knowledge:query`) | yes | yes | yes | no |
| Summarize, compare (Phase 5) | yes | yes | yes | no |
| Approve actions | yes | yes | no | no |
| View analytics | yes | yes | no | no |

## 3. Database schema (target, 14+ entities)

All tables: UUID PK, `created_at`, `updated_at`. FK constraints with `ON DELETE` chosen per table.

- `users` (email unique, password_hash, full_name, is_active)
- `refresh_tokens` (user_id, token_hash, family_id, expires_at, revoked_at) *— supports rotation and reuse detection*
- `organizations` (name, slug unique)
- `workspaces` (organization_id, name, description, settings JSONB)
- `workspace_members` (workspace_id, user_id, role; unique pair)
- `documents` (organization_id, workspace_id, uploaded_by, filename, mime_type, size_bytes, sha256, storage_key, status, error, version, retry_count; unique `(workspace_id, sha256)` for dedup)
- `document_chunks` (document_id, workspace_id, organization_id, chunk_index, page_number, section_name, content, `embedding vector(N)`, `tsv tsvector`, embedding_model; HNSW index + GIN index)
- `conversations`, `messages` (role, content, citations JSONB, token counts)
- `workflows`, `workflow_executions` (graph thread_id, state summary, status, retries)
- `approval_requests` (execution_id, action JSONB, status, decided_by, decided_at)
- `audit_logs` (actor, organization_id, action, resource, outcome, metadata JSONB — no secrets or document bodies)
- `feedback` (message_id, user_id, rating, comment)
- `model_usage` (provider, model, prompt/completion tokens, latency_ms, operation)

Also in the schema: `organization_members` (organization_id, user_id, role; unique pair). It records who belongs to a tenant and who may create workspaces (org owner/admin), separately from per-workspace roles.

Phases 1-2 implement: users, refresh_tokens, organizations, organization_members, workspaces, workspace_members, audit_logs, documents, document_chunks. The rest arrive with the phase that needs them (each via an Alembic migration).

### Session handling (decision)

The browser never sees the refresh token. Next.js route handlers (`/api/session/*`) call the backend and store the refresh token in an httpOnly, SameSite=Lax cookie scoped to `/api/session`; the access token is returned to page code and kept in memory. This removes the main XSS token-theft path of localStorage-based JWTs at the cost of one thin server hop for login/refresh/logout. Data requests still go directly from the browser to FastAPI with the bearer token.

## 4. API contract (Phase 1 subset)

```
POST /api/v1/auth/register        {email, password, full_name, organization_name} -> user + tokens
POST /api/v1/auth/login           {email, password} -> tokens
POST /api/v1/auth/refresh         {refresh_token} -> rotated tokens
POST /api/v1/auth/logout          {refresh_token} -> 204
GET  /api/v1/users/me
GET  /api/v1/workspaces                      workspaces the caller belongs to
POST /api/v1/workspaces                      owner/admin of the org
GET  /api/v1/workspaces/{id}
GET  /api/v1/workspaces/{id}/members
POST /api/v1/workspaces/{id}/members         add existing user by email with role
PATCH/DELETE /api/v1/workspaces/{id}/members/{user_id}
GET  /health
```

Errors use one envelope: `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.

## 5. LangGraph workflow (Phase 4, as built)

The original sketch (a general router over simple/analytical/action questions) was narrowed: question answering already
lives in the Phase 3 chat pipeline, so the graph is used where it earns its keep - a multi-step run that pauses for a
human and has a real side effect. Phase 5 adds more graphs on the same runtime.

```
START -> plan -> research -+-(no usable evidence)-> END (completed, outcome=no_evidence)
                           +-> draft -> verify -+-> approval  [INTERRUPT: human] -+-> publish -> END
                                  ^             |                                 +-> reject  -> END
                                  +-- (fail, attempts < max) --+
                                                +-(attempts exhausted)-> give_up -> END (failed, verification_failed)
```

| Property | How |
|---|---|
| Tools | `app/agents/tools.py` allowlist. Planner may request only `llm_callable` read tools (`search_documents`, `list_documents`); unknown, side-effect or badly-argued calls are dropped, counted and audited. |
| Scope | `ToolContext` is rebuilt from the stored execution row (org, workspace, user). It is never a tool argument, so a model cannot widen it. |
| Side effects | `save_briefing` is a fixed graph step, refuses to run without a recorded human approver, and is idempotent per execution (unique constraint), so a replayed step cannot duplicate. |
| Loops | Draft attempts capped by `WORKFLOW_MAX_DRAFT_ATTEMPTS`; LangGraph `recursion_limit` (`WORKFLOW_RECURSION_LIMIT`) is a second, hard cap. |
| Verification | Deterministic: every factual paragraph must carry a valid `[n]`; no invented source numbers. Failures feed back into the next draft. Unverified drafts never reach an approver. |
| Durability | `AsyncPostgresSaver` checkpoints after every node (`thread_id` = execution id). Approval can arrive hours later after a restart; a crash resumes from the last completed node. |
| Approval | Owners/admins only (`actions:approve`). Status flips with compare-and-set, so double clicks / two admins cannot resume twice. The starter may approve their own run (no separation of duties yet). |
| Failure | Provider outage -> `failed`, `resumable`; the Resume action continues at the failed node without redoing research. No LLM configured -> `llm_not_configured` (no invented draft). |
| Recovery | `recover_stale` (run at API start) resumes runs left `running` by a dead process once idle for `WORKFLOW_STALE_SECONDS`. Single-replica safe; multi-replica needs a lease. |
| Visibility | Members see their own runs; owners/admins see all runs in the workspace. Foreign workspaces are 404. |

LangGraph's checkpoint tables are created by `AsyncPostgresSaver.setup()` on first use, not by Alembic; the app tables
(`workflow_executions`, `briefings`) are in migration 0004.

## 6. Threats and mitigations

| Risk | Mitigation |
|---|---|
| Cross-tenant data access | Scope in every query; 404 on foreign resources; dedicated isolation tests |
| Prompt injection via documents | Retrieved text wrapped as untrusted data, injection heuristics flag chunks, system prompt never concatenated with context, verifier checks answer against evidence only |
| Malicious uploads | Extension + MIME + magic-byte check, size cap, parsing in worker, no execution of content |
| Token theft | Short access TTL, hashed rotating refresh tokens, reuse detection revokes the family |
| Credential stuffing | Rate limiting on auth routes, generic login errors, constant-time compare |
| Secret leakage | Secrets only in backend env; logs and traces redact keys and document bodies |
| Runaway agents / cost | Bounded retries, small model for classification, token tracking, quota fallback |

## 7. External dependencies

OpenRouter (LLM; model chosen via config, never hardcoded), Hugging Face model hub (embedding weights, first download), Supabase Postgres, Cloudflare R2, LangSmith (optional tracing).

## 8. Phase status

See the checklist in the root `README.md`.
