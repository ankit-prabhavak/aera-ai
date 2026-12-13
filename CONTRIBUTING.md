# Contributing to AERA

Thanks for your interest. Bug reports, fixes and ideas are welcome.

## Before you start

- For anything larger than a small fix, open an issue first so we can agree on the approach.
- Security problems: do not open a public issue. See [SECURITY.md](SECURITY.md).

## Set up

Follow "Run it locally" in the [README](README.md). You need Python 3.11+, Node 22+ and PostgreSQL 16 with pgvector (Docker is the easiest way).

## Make a change

1. Fork the repo and create a branch: `git checkout -b fix/short-description`.
2. Keep each pull request focused on one thing.
3. Add or update tests. Backend tests run against a real PostgreSQL database, not a mock.
4. Run the checks below and make sure they pass.
5. Open a pull request against `main` and fill in the template.

## Checks to run

```bash
# Backend
cd backend
ruff check .
mypy app
pytest -q

# Frontend
cd frontend
npm run lint
npx tsc --noEmit
npm test
```

CI runs the same checks plus a dependency audit and a Docker build.

## Project rules

These keep the product honest and safe. Pull requests that break them will not be merged.

- No fake or placeholder features presented as complete, and no hardcoded model responses.
- Enforce authorization and tenant or workspace filters on the backend before any retrieval.
- Never invent citations. Answers must cite passages that were actually retrieved.
- Do not trust arguments produced by an LLM tool call; validate them on the server.
- Never log passwords, tokens, API keys or unnecessary document content.
- Do not put secrets in the frontend or commit `.env` files.
- Do not silently ignore ingestion failures; surface them.

## Commit messages

Use a short imperative summary (for example, "Fix token refresh on expired cookie"), with details in the body if needed.

## Code of conduct

Be respectful and assume good intent. Harassment or personal attacks are not tolerated, and maintainers may remove comments or block users who engage in them.
