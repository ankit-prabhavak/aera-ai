# AERA Security Notes

## Implemented

| Control | Where | Test |
|---|---|---|
| Argon2id password hashing, no plaintext anywhere | `core/security.py` | `test_passwords_are_stored_hashed` |
| Constant-work login (dummy hash for unknown emails), generic failure message | `auth_service.login` | `test_login_success_and_failures_are_generic` |
| Access JWT: `exp`, `sub`, `type` required; `alg` pinned; `alg=none`, wrong key, expired, refresh-as-access, wrong type rejected | `decode_access_token` | `tests/test_auth.py` JWT section |
| Refresh tokens: opaque, only SHA-256 stored, rotate on every use, reuse revokes the whole family | `auth_service.refresh` | rotation and family tests |
| Browser holds the refresh token only in an httpOnly, SameSite=Lax cookie scoped to `/api/session`; access token lives in memory only | `frontend/lib/session-server.ts` | manual end-to-end run |
| RBAC from one permission matrix; backend enforced | `security/permissions.py`, `api/deps.py` | `test_workspaces.py`, `test_units.py` |
| Tenant isolation: 404 for foreign workspaces, identical to nonexistent; foreign-org writes rejected | `get_workspace_context` | `test_tenant_isolation.py` |
| Audit log (no FK so it outlives entities; secret-like keys redacted recursively) | `audit_service` | `test_units.py`, audit tests |
| Rate limiting on auth routes | `core/rate_limit.py` | `test_auth_rate_limit_enforced` |
| Validation errors omit submitted values | `main.py` | `test_register_rejects_weak_password_without_echoing_it` |
| CORS explicit allow-list, wildcard refused at startup | `core/config.py` | manual preflight check |
| Docs UI disabled in production | `main.py` | - |

## Phase 2 additions

| Control | Where | Test |
|---|---|---|
| Content-based file type detection; extension, MIME and signature must agree | `ingestion/validation.py` | `test_upload_validation.py` |
| Zip-bomb defence for DOCX (uncompressed size, ratio, entry count, traversal paths) | `check_zip_safety` | bomb and traversal tests |
| Body size limit before buffering (Content-Length and counted chunked bytes) | `core/middleware.py` | middleware tests, live 23 MB check |
| Server-generated storage keys; user filename sanitized, display-only | `document_service` | `test_upload_returns_202...` |
| Documents scoped by workspace AND organization on every query; foreign ids give 404 | `document_service` | `test_cross_tenant_documents_are_invisible` |
| Objects encrypted at rest (SSE) in S3 mode; local storage refused in production | `core/storage.py` | storage tests |
| Parsing failures are contained: stored reason, audit record, no stack traces to clients | `workers/ingest.py` | worker failure tests |
| Chunk rows carry organization_id/workspace_id for join-free tenant filtering | `models/document.py` | tenant-scoped vector query test |

Gaps: PDF/DOCX parsing runs in-process (a parser exploit would run with API privileges; sandboxing is a future hardening step); no antivirus scanning; no per-user upload rate limit yet; uploaded text is not yet screened for prompt injection (Phase 6, applied at retrieval and generation time).

## Phase 3 additions
- Retrieval always filters by `organization_id` and `workspace_id` in SQL; tests prove another tenant's chunks are never returned from search or chat
- Conversations and feedback are owner-private; other members get 404
- `knowledge:query` (chat) is separate from `knowledge:search`; viewers cannot spend LLM budget
- Retrieved passages are delimited and labelled untrusted; LLM output cannot invent citations (verified against sources sent)
- API keys are `SecretStr`, never logged or sent to the frontend; provider error bodies are not surfaced to users; audit records store sizes and categories, not question text
- Every model attempt (including failures and fallbacks) is recorded in `model_usage`

## Phase 4 additions
- Agent tools are a closed allowlist; the model can request only read tools, arguments are schema-validated (`extra=forbid`), and tenant scope is never an argument
- The one side effect (saving a briefing) needs a recorded human approver with `actions:approve`, is idempotent, and cannot be reached by the model
- The drafter has no tools and sees sources as untrusted data; a drafted answer that fails citation verification is never shown to an approver
- Bounded loops (attempt cap + hard step limit); approval/retry use compare-and-set transitions; every tool call, decision and run outcome is audited without document text

## Phase 5 additions
- Analyses read only the caller's workspace documents; foreign or unindexed document ids are 404; results are private to their author
- Sources are delimited and labelled untrusted in every analysis prompt; claims, citations and extracted quotes are verified server-side before being returned
- Export responses are attachments with `nosniff`; filenames are slugged from titles

## Phase 6: hardening

| Threat | Control | Where | Test |
|---|---|---|---|
| Abuse / cost runaway by one user | Per-user sliding-window limits (chat 20, search 60, analysis 10, workflow 10, upload 20 per minute; configurable), `429` + `Retry-After`, audited | `core/user_limits.py`, `api/limits.py` | `test_search_rate_limit_is_per_user_with_retry_after`, `test_sliding_window_unit` |
| Anonymous traffic burning a user's budget | Limit dependency runs after authentication and membership | `api/limits.py` | `test_unauthenticated_requests_do_not_consume_a_users_budget` |
| LLM spend | Rolling 24h token quota per user (default 500k) and optional per org, from the `model_usage` ledger (estimated usage counts); enforced on chat, analyses, workflows | `services/quota.py` | `test_daily_token_quota_*`, `test_org_quota_*` |
| Storage exhaustion | Per-workspace byte cap (default 1 GiB) -> `413 storage_quota_exceeded` | `document_service` | `test_storage_quota_rejects_upload` |
| Prompt injection via documents | Sources delimited and declared untrusted; closing tags neutralised; instruction-like passages detected (6 categories), labelled `notice=` in the prompt, and surfaced to the user/approver; categories logged, never text | `security/injection.py`, `rag/context.py` | detector table tests, `test_chat_survives_poisoned_document_and_obedient_model` |
| Injection causing actions | Drafter/answerer have no tools; planner can request only allowlisted read tools; the only side effect is a fixed step behind human approval | `agents/` | `test_workflow_cannot_be_pushed_past_approval_by_a_poisoned_document` |
| Data exfiltration via rendered markdown | Model output: images always removed, links/URLs kept only if present in the sources. Echoed *document* text (citation excerpts, search hits, degraded answers, extraction quotes) is defanged too, because exports are markdown | `security/output.py` | `test_output_sanitizer`, `test_echoed_document_text_is_defanged_*` |
| System-prompt leakage | Output containing our prompt wording (not present in sources) is replaced with a fixed notice | `security/output.py` | `test_chat_blocks_system_prompt_leak` |
| Secrets in logs | Every formatted log line (incl. tracebacks) is redacted: bearer/JWT/`sk-`/`gsk_`/`AIza` keys, `password=`/`api_key=` pairs, `?key=` URL params; `SecretStr` for all keys | `core/log_redaction.py` | `test_redact_text_patterns`, `test_logging_output_is_redacted_including_tracebacks`, `test_secret_settings_do_not_appear_in_repr` |
| Browser-side attacks on the API | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Cache-Control: no-store`, API CSP `default-src 'none'`, HSTS in production; route-set headers (SSE) preserved | `core/security_headers.py` | `test_security_headers_*`, `test_hsts_only_when_enabled` |
| Browser-side attacks on the UI | CSP (self + API origin, no frames/objects), HSTS in production | `frontend/next.config.ts` | build check |
| Forensics | Org-wide audit trail endpoint, filterable, org owners/admins only; all workflow, tool, analysis, rate-limit and decision events carry the organization | `api/v1/audit.py` | `test_audit_trail_is_org_admin_only_and_org_scoped` |

Dependency scans at this commit: `pip-audit` and `npm audit --omit=dev` report no known vulnerabilities.

## Known limitations (to address, not hide)
- Workflow starters can approve their own runs; stale-run recovery is single-replica
- Prompt-injection resistance is layered mitigation, not a guarantee; the adversarial tests use a scripted model that *obeys* the attack, so they prove our controls hold, not that any real model resists. Re-test with the real model and the Phase 7 evaluation set
- Rate limits live in Postgres (`app/core/rate_limiter.py`, sliding-window counter, shared by replicas; if the check itself fails the request is allowed and the error logged); the injection detector is regex-based (misses paraphrases, false-positives on security documentation, which is why flagged passages are labelled, not dropped)
- Streamed chat tokens reach the client before output sanitization; the final `done.answer` replaces them and the UI renders plain text, but a system-prompt leak is visible for a moment before it is replaced
- The audit trail is organization-wide (no per-workspace column), so only organization owners/admins can read it
- CSP is per-request and nonce-based (`frontend/proxy.ts`): `script-src 'self' 'nonce-…'`, no `unsafe-inline` for scripts, no `strict-dynamic`. Next stamps the nonce on its own inline scripts, which requires dynamic rendering, so the root layout is `force-dynamic` and `cacheComponents` is off (nothing used it). The theme-flash script is a static file (`public/theme-init.js`). Checked in Chromium against a production build: no violations on the auth pages, and an injected inline script and inline event handler are both blocked. `style-src` still allows `'unsafe-inline'` because React inline `style` attributes need it; style injection is a much weaker attack than script injection but not zero. `e2e/smoke.py` also drives the signed-in flow (register, TOTP enrolment, MFA login with a recovery code, reload, the workspace page with all its panels) against the real API and production frontend with zero violations and zero page errors. Not checked: pages reached only with uploaded documents or running workflows, other browsers, or the Vercel deployment

1. **Rate-limit key is the client IP, resolved conservatively.** By default only the socket peer is used. `TRUSTED_PROXY_COUNT=N` reads the Nth `X-Forwarded-For` entry from the right (entries a client prepends are ignored); a short or invalid header falls back to the peer. uvicorn's own proxy-header rewriting is off, because with a wildcard it trusted a client-supplied header (an earlier version of the Dockerfile did this, so spoofing worked). Login, register and refresh pass through the Next.js server, which would otherwise make every user share Vercel's address, so it sends `X-Client-IP` plus `X-BFF-Secret` (`BFF_SHARED_SECRET`, same value on both sides) and the API trusts that address only when the secret matches. Not verified against real Render and Vercel traffic: confirm the client IP in an audit-log row after deploying. Per-account login lockout exists, and limiter state is shared across instances.
2. **Account enumeration via registration.** Registering an existing email returns 409. Mitigated by the rate limit only. Adding a member by email also reveals whether an address has an account (admins only).
3. **MFA is TOTP only.** Optional per account (RFC 6238, SHA-1, 6 digits, checked against the RFC test vectors). The shared secret is Fernet-encrypted at rest (`MFA_ENCRYPTION_KEY`, a Fernet key; required in production and validated at startup. In development, if unset, it is derived from `JWT_SECRET_KEY`, so rotating that would lock out enrolled users). With MFA on, `/auth/login` returns only a 5-minute challenge token (not an access token) after the password; `/auth/mfa/verify` issues the session. A time step is single-use (atomic UPDATE), so a code cannot be replayed; ten recovery codes are random, stored as SHA-256, single-use. Wrong codes count toward the same lockout as wrong passwords, and a locked account refuses even a correct code. Turning MFA off needs the password and a code. **Organization policy:** an owner can require MFA for the whole organization (`PATCH /workspaces/{id}/security`, `require_mfa`). It is enforced in `get_workspace_context`, the single entry point to every workspace-scoped route, so a member without TOTP gets `403 mfa_required` there (outsiders still get 404, so the policy is not disclosed to them). The account and `/auth/mfa/*` endpoints stay reachable so the member can comply. Safeguards: an owner must have MFA on before enabling it (the policy cannot lock out its author); the response says how many members will be blocked; nobody can turn their own MFA off while any of their organizations requires it; disabling the policy is owner-only and both changes are audited. It applies per organization: a user in two organizations is blocked only in the one that requires it. Not covered: the requirement is checked when a workspace is entered, not when sessions start, so an enrolled member's already-open session keeps working, and an owner's reset of a member in a requiring org simply sends that member back to enrol. Gaps: no WebAuthn/passkeys, a recovery path for a user who lost both device and codes exists but is narrow: a workspace **owner** (not an admin) can reset a member's MFA (`POST /workspaces/{id}/members/{user_id}/mfa-reset`), only when every organization that account belongs to is the owner's own, never for themselves, with the member's sessions revoked and an audit entry written. Accounts that span organizations cannot be reset this way (an owner here must not weaken a factor protecting access elsewhere); those need operator database access. Owners also see which members have MFA on (others see nothing). Enrolling does not sign out existing sessions. Email verification exists: registration sends a single-use link (SHA-256 stored, `EMAIL_VERIFICATION_HOURS`, default 48, newest link wins, 60-second resend cooldown); a successful password reset or accepted invitation also verifies the address because the link reached that inbox. Verification is not required to sign in. Its security job is to stop address squatting: when email is configured, an admin cannot add an existing but unverified account to a workspace by address (they must send an invitation instead), so registering a victim's address first gains nothing. With `EMAIL_BACKEND=disabled` the check is off, since verification cannot happen. Invitations: random single-use tokens (SHA-256 stored), 7-day expiry, newest link per address wins, accepting requires being signed in with the invited address, a send failure revokes the link, and the invited address is kept out of the audit log. The emailed token, not just the address, is what proves the invitee. Password reset exists: single-use tokens stored as SHA-256, 30-minute expiry, only the newest link works, 60-second cooldown per account, identical 202 response for known and unknown emails (mail is sent after the response), and a successful reset signs out every session and clears any lockout. Account lockout exists: `LOGIN_MAX_FAILURES` (default 5) consecutive failures lock the account for `LOGIN_LOCKOUT_MINUTES` (default 15). While locked, even the correct password is rejected with the same response as any failed login, so a guesser learns nothing about lock state or password correctness; the counter resets on success. The trade-off is that someone who knows an email can keep that account locked (a denial of service); the per-IP auth rate limit and short lock window limit this, and CAPTCHA would be the next step (MFA does not help, because lockout triggers on the password step).
4. **Access tokens are not revocable before expiry (15 min).** Logout revokes the refresh family; a stolen access token remains valid until it expires. A deactivated user is rejected immediately because the user row is checked on every request.
5. **Audit writes are best-effort**: a failure to write is logged but does not fail the request.
6. **Secure cookie flag** is on when `NODE_ENV=production`; Safari will not store it over plain `http://localhost`, so test production builds locally in Chrome/Firefox or over HTTPS.

## Planned (later phases)

Still open: WebAuthn/passkeys and org-enforced MFA, a recovery path for multi-organization accounts, and real-world confirmation of client-IP handling behind Render and Vercel.
