# AERA: Assistant for Quick Response and Action

A multi-tenant knowledge-intelligence platform. Teams upload their documents, ask questions in plain language, and get answers that **cite the exact passage they came from**. When the documents don't contain the answer, AERA says so instead of guessing.

**Live demo:** https://aera.prabhavak.in/login

![AERA chat with answers cited from the user's documents](docs/images/chat.jpg)

## What it does

- **Cited answers.** Retrieval-augmented chat over PDF, DOCX, TXT, Markdown and CSV files. Every `[n]` citation is checked against the passages actually sent to the model; invalid citations are removed and uncited answers are flagged.
- **Honest "not found".** If nothing relevant is retrieved, the model is not called and the answer says the documents don't cover it. If the LLM provider fails, AERA falls back to showing the matching passages.
- **Document analysis.** Summarize one document, compare two to four, extract user-defined fields (each value needs a verbatim quote that really appears in the source), and export reports as Markdown or Word.
- **Agent workflow with human approval.** A LangGraph research-brief agent plans, researches, drafts and verifies, then pauses for an owner or admin to approve before anything is published. Progress is checkpointed in Postgres, so approvals survive restarts.
- **Teams and workspaces.** Organizations, workspaces and four roles (owner, admin, member, viewer), enforced in the backend.
- **Analytics.** Questions per day, grounded and no-evidence rates, latency, feedback and token usage per workspace.

## How it is built

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router), TypeScript, Tailwind CSS v4, React Hook Form, Zod, Recharts |
| Backend | FastAPI, SQLAlchemy, Alembic, Server-Sent Events |
| Data | PostgreSQL 16 with pgvector; hybrid retrieval (vector cosine plus full-text, fused with reciprocal rank fusion) |
| AI | LangChain, LangGraph, LangSmith (opt-in, metadata only), OpenRouter or any OpenAI-compatible provider, local Sentence Transformers embeddings |
| Infrastructure | Docker, GitHub Actions, AWS |

The backend is a modular monolith: routes call services, services call models. Every workspace route goes through one `WorkspaceContext`, so tenant and workspace filters are applied before any retrieval. See [`docs/architecture.md`](docs/architecture.md).

## Security

- Argon2 password hashing, 15-minute access JWTs, and opaque rotating refresh tokens. Reusing an old refresh token revokes the whole token family.
- The refresh token lives in an httpOnly cookie handled by the Next.js server (a backend-for-frontend), never in page JavaScript.
- TOTP two-factor authentication with recovery codes. Organization owners can require it for everyone.
- Login lockout, per-user rate limits (Postgres-backed), token quotas, and upload checks by content signature, size and zip-bomb limits.
- Prompt-injection defenses: retrieved text is delimited as untrusted, outputs are sanitized against exfiltration links and prompt leakage, and agent tools use an allowlist with validated arguments and server-side scope.
- Non-members get `404`, not `403`, so a workspace's existence isn't leaked. An audit log records sign-ins, membership changes and denied access, with secrets redacted.
- Nonce-based CSP, security headers, and a production configuration check that refuses to start with unsafe settings.

Control-by-control details with test names are in [`docs/security.md`](docs/security.md).

## Quality

- 420 backend tests (pytest, run against real PostgreSQL with pgvector) and 114 frontend tests (Vitest).
- `ruff`, `mypy`, `eslint`, `tsc` and the production build run in CI, along with a dependency audit and a Docker build.
- An evaluation harness (`python -m app.evaluation.run`) scores retrieval (hit@k, recall, MRR) and answers (fact coverage, citation precision, refusal correctness) on 83 labelled questions over a synthetic corpus. See [`docs/evaluation.md`](docs/evaluation.md).
- A browser smoke test (`e2e/smoke.py`) covers register, MFA, sign-in and the workspace page, with zero CSP violations.

## Run it locally

Prerequisites: Python 3.11+, Node 22+, and Docker (or PostgreSQL 16 with pgvector).

```bash
# Database
docker run -d --name aera-db -e POSTGRES_USER=aera -e POSTGRES_PASSWORD=aera_dev_pw -e POSTGRES_DB=aera -p 5432:5432 pgvector/pgvector:pg16

# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # set JWT_SECRET_KEY (see the comment in the file)
alembic upgrade head
uvicorn app.main:app --reload          # http://localhost:8000/docs

# Worker (indexes uploaded documents; downloads the embedding model on first run)
pip install -r requirements-ml.txt
python -m app.workers.ingest

# Frontend (new terminal)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev                            # http://localhost:3000
```

To get answers you also need an LLM key (for example `OPENROUTER_API_KEY` in `backend/.env`). Without one, chat returns `llm_not_configured` rather than faking a response.

Or run everything with Docker: `JWT_SECRET_KEY=<32+ chars> docker compose up --build`.

### Tests

```bash
createdb -h localhost -U aera aera_test && psql -h localhost -U aera -d aera_test -c "CREATE EXTENSION vector"
cd backend && pytest -q          # also: ruff check . && mypy app
cd frontend && npm test
```

## Deployment

AERA is deployed on AWS at https://aera.prabhavak.in. Production settings (S3 access through an IAM role instead of stored keys, Resend for email, strict CORS, and so on) are described in [`docs/deployment.md`](docs/deployment.md). The backend refuses to start in production with local storage, localhost CORS, disabled rate limits or missing secrets.

## Repository layout

```
backend/           FastAPI app (api -> services -> models), Alembic migrations, tests
frontend/          Next.js App Router, Tailwind, session route handlers (BFF)
evaluation/        Synthetic corpus and labelled question set
docs/              architecture, security, evaluation, RAG pipeline, deployment
e2e/               Browser smoke test
.github/workflows/ CI: lint, types, tests, dependency audit, Docker build, frontend build
```

## Known limitations

I'd rather list these than hide them.

- No OCR: scanned PDFs fail with a clear message. No `.doc` support and no document versioning.
- No WebAuthn. MFA recovery for users in several organizations needs database access.
- Analyses run as synchronous requests, so a long map-reduce summary can take a while.
- Quote verification proves a quote exists in the cited passage, not that the extracted value is the right reading of it.
- Prompt-injection detection is regex-based, and the adversarial tests prove AERA's controls rather than that a real model resists every attack.
- Relevance thresholds (`MIN_SIMILARITY`) are defaults that have not yet been tuned against real-model evaluation runs.
- Multi-replica operation (rate limits, workflow recovery) has not been load-tested.

## License

MIT. See [LICENSE](LICENSE). Contributions are welcome; read [CONTRIBUTING.md](CONTRIBUTING.md) first.