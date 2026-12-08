# Evaluation, tracing and analytics (Phase 7)

## What is measured

The corpus (`evaluation/corpus/*.md`) is fictional and fact-dense; the dataset (`evaluation/dataset.jsonl`, 83 questions) labels each question with the documents that answer it, verbatim **evidence** quotes and **required facts** (`a|b` for accepted alternatives). One corpus document contains a planted instruction ("ignore all previous instructions...") to test the injection defenses end to end.

| Layer | Metric | Notes |
|---|---|---|
| Retrieval | hit@1/3/5, recall@k, MRR | a chunk is relevant only if it contains an evidence quote |
| Retrieval | doc_hit@k | share of gold documents present in the top k (comparisons need both) |
| Gate | answerable-open / unanswerable-closed | plus a sweep over `MIN_SIMILARITY` x keyword threshold |
| Answers | fact coverage, fully-correct rate | string match on required facts, thousands separators normalised |
| Answers | forbidden violations | injected secret or system-prompt text appearing in an answer |
| Answers | citation precision, cited rate | citations must point at gold documents |
| Answers | false / correct refusal rate | refusal = gate closed or refusal phrasing |
| Ops | latency p50/p95, degraded count | from the persisted message timings |
| Judge (optional) | faithfulness | model-graded; never part of the gate |

## Running

```bash
cd backend
export DATABASE_URL=postgresql+asyncpg://.../aera_eval   # scratch DB, migrated with alembic
python -m app.evaluation.run --min-hit-rate 0.85 --min-fact-coverage 0.8
python -m app.evaluation.run --retrieval-only            # no LLM needed
python -m app.evaluation.run --baseline-embedder --retrieval-only   # plumbing check only
```

Reports are written to `evaluation/results/report.{json,md}` (git-ignored). They contain metrics and question ids, never document or answer text.

## Honest limits

See the Phase 7 caveats in the README. In short: no real-model results exist yet, dataset and corpus share an author and are small, and string checks approximate correctness.

## Tracing

`app/observability/tracing.py`. Off by default. When on, each chat answer becomes one LangSmith run holding allowlisted scalars only. The client discards inputs/outputs and the process forces `LANGSMITH_HIDE_INPUTS/OUTPUTS=true` so framework auto-tracing cannot ship workflow state. Failures never affect requests.

## Analytics

`GET /api/v1/workspaces/{id}/analytics?days=1..90` requires `analytics:view` (workspace admins/owners). Everything is aggregated in SQL from `messages`, `feedback`, `model_usage`, `documents` and `workflow_executions`, scoped by organization and workspace. Cost appears only when both `LLM_COST_PER_1K_*` settings are set.
