# Document ingestion and RAG pipeline (Phases 2-3)

Part 1 covers how documents become searchable chunks; part 2 (at the end) covers question answering.

```
POST /workspaces/{id}/documents  ->  validate -> hash/dedupe -> object storage -> row(status=uploaded)   [202]
                                                         |
worker (SKIP LOCKED queue)  claim -> read -> extract -> chunk -> embed -> replace chunks + status=indexed
```

## Decisions

| Decision | Reason |
|---|---|
| Upload routes are workspace-scoped (`/workspaces/{id}/documents`) | The tenant scope comes from one verified dependency instead of a client-supplied id in a form field. |
| Detect type from content, require agreement with extension and declared MIME | Filename and Content-Type are attacker-controlled. Text types must be valid UTF-8 with no binary signatures; DOCX is checked for zip bombs (size, ratio, entry count, path traversal). |
| Size limit enforced twice | ASGI middleware rejects by Content-Length / counted bytes before Starlette buffers the body; the service validates again. |
| DB-backed queue (`FOR UPDATE SKIP LOCKED`), no Redis | Jobs survive restarts, multiple workers are safe, and free-tier hosting needs one fewer service. Revisit if throughput outgrows Postgres. |
| Permanent vs transient failures | Corrupt, encrypted or text-less files fail at once; everything else retries with exponential backoff up to `INGESTION_MAX_ATTEMPTS`, then fails with a stored reason and an audit record. Crashed jobs are reclaimed after the lock timeout. |
| Chunks replaced in one transaction | A retry never duplicates chunks and a failure never leaves a half-indexed, searchable document. |
| Segments chunked independently | No chunk spans two pages or sections, so page_number / section_name stay accurate for citations. |
| `organization_id` and `workspace_id` copied onto each chunk | Every vector or full-text query can filter by tenant without a join. |
| `tsv` is a generated column + GIN index; embedding has an HNSW cosine index | Hybrid search (Phase 3) needs both. |
| Embedding model name stored per chunk; dimension checked against the column | Query and document vectors can never silently come from different models. |
| Duplicate = same SHA-256 within a workspace | Unique constraint; the 409 names the existing document. |

## Statuses
`uploaded` (queued or awaiting retry) -> `processing` -> `indexed` | `failed`. Failed documents can be retried by owners/admins.

## Not supported
Scanned PDFs (no OCR), password-protected PDFs, legacy `.doc`, document versioning beyond the stored `version` field (re-upload of changed content is a new document).

# Part 2: question answering (Phase 3)

```
question -> analyse (LLM fast tier | rules) -> embed -> vector + full-text (tenant-filtered in SQL)
         -> RRF fuse -> [cross-encoder rerank] -> evidence check -> context (budget, dedupe, per-doc cap)
         -> LLM stream -> verify [n] citations -> persist message + usage + audit
```

## Decisions

| Decision | Reason |
|---|---|
| `RetrievalScope` (org + workspace + optional document ids) is the only way to query chunks | Tenant filters are applied in SQL before ranking; there is no unscoped retrieval path. `document_ids` only narrows within the workspace. |
| Reciprocal Rank Fusion, k=60 | Cosine similarity and `ts_rank` are on unrelated scales; RRF needs no calibration and tolerates either retriever missing a chunk. |
| Full-text query is an OR of keywords | Natural-language questions rarely have every word in one passage; default AND semantics return nothing. Keywords are `[a-z0-9]+` only, so no tsquery syntax can be injected. |
| Evidence gate: similarity >= `MIN_SIMILARITY` or >= 2 shared keywords | An unrelated question gets an honest "not found" and no LLM call, instead of a plausible guess. Thresholds are heuristics to tune in Phase 7. |
| Sources wrapped as `<source id=n ...>` with the closing tag neutralised; the system prompt calls them untrusted data | Documents may contain instructions. This is a mitigation, not a guarantee; adversarial testing is Phase 6. |
| Citations are parsed from the answer and checked against the sources sent | The model can cite `[7]` when only 3 sources exist. Invalid markers are removed, the server's final text replaces the streamed text (`done.answer`), and an answer with no valid citation is flagged `grounded=false`. |
| Degraded mode returns cited passages when no LLM is available | Search stays useful during provider outages or before a key is configured. It is labelled as such and never presented as a generated answer. Fallback to the next model happens only before the first token. |
| Embedder or reranker failure degrades (lexical-only / fused order) and adds a warning | One optional component should not take answers down. |
| Short DB sessions per phase; own sessions inside the SSE generator | No connection is held while waiting on the LLM, and request-scoped ORM objects are not touched after the response starts. |
| Stored message `meta` holds category, counts, timings, model, warnings; audit stores sizes, not question text | Avoids logging document or question content unnecessarily. Message text itself is stored for the conversation history. |

## Analysis tools (Phase 5)

`app/analysis/` shares one contract: read tenant-scoped text -> number it as untrusted `<source>`s -> ask the model -> **verify against those sources** -> return only what verified, with explicit warnings for what was dropped.

| Tool | Evidence | Verification |
|---|---|---|
| summarize | all chunks in reading order (sampled evenly above `ANALYSIS_MAX_CHUNKS`), map-reduce in batches of `ANALYSIS_BATCH_TOKENS` | `[n]` markers checked; invalid removed; none cited -> `no_citations` warning |
| compare | hybrid retrieval per document on the focus (fallback: start of document) | each claim needs >=1 valid source and a selected document name; others dropped |
| extract | per-field hybrid retrieval, gated by the same evidence check as chat | quote must appear (whitespace/case-normalised) in the cited passage; value type-checked |
| report | stored results | none needed: snapshot rendered to Markdown/DOCX |

## Configuration
`LLM_PROVIDER`, provider API key, `LLM_MODEL` (alias `OPENROUTER_MODEL`), `LLM_FAST_MODEL`, `LLM_FALLBACK_MODELS`, `RETRIEVAL_*`, `RRF_K`, `MIN_SIMILARITY`, `CONTEXT_TOKEN_BUDGET`, `MAX_CHUNKS_PER_DOCUMENT`, `RERANKER_MODEL`, `HISTORY_MESSAGES`. See `backend/.env.example`. Free models change; nothing is hardcoded, so pick current ones from your provider.

## Limits
Citations show which passage supported an answer but do not prove each sentence is entailed by it. Token counts for context use a ~4 chars/token estimate. If a client disconnects mid-stream the partial answer is not saved (the question is).
