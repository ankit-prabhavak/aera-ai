"""Runs the labelled dataset through the real pipeline and aggregates metrics.

Everything goes through the production code paths: documents are uploaded via the API, chunked
and embedded by the real worker, retrieval is `retrieve_chunks` (shared with chat), and answers
come from the real `/chat` endpoint. The only substitutions are explicit: an optional baseline
embedder (labelled in the report) and temp storage. A throwaway organization holds the corpus and
is deleted afterwards, so evaluation never touches real tenants' data.
"""

import json
import tempfile
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.v1.chat import get_chat_deps
from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.storage import LocalStorage, get_storage
from app.evaluation.dataset import Question, load_corpus, load_dataset
from app.evaluation.metrics import (
    KS,
    RankedChunk,
    citation_precision,
    document_stem,
    fact_coverage,
    forbidden_hits,
    is_refusal,
    mean,
    percentile,
    retrieval_metrics,
)
from app.llm.router import LLMRouter
from app.main import app
from app.rag.embeddings import Embedder
from app.rag.query import analyze_query
from app.rag.rerank import Reranker
from app.rag.retrieval import has_evidence
from app.services.chat_service import ChatDeps, retrieve_chunks
from app.workers.ingest import run_one

PASSWORD = "eval-Passw0rd-" + uuid.uuid4().hex[:10]  # throwaway account, never reused


@dataclass
class QuestionResult:
    id: str
    category: str
    answerable: bool
    retrieval: dict[str, float] = field(default_factory=dict)
    gate_open: bool | None = None
    gate_stats: dict[str, float] = field(default_factory=dict)  # strongest signal among retrieved chunks
    answer: dict[str, Any] | None = None
    error: str | None = None


@dataclass
class RunConfig:
    dataset: Path
    corpus: Path
    embedder: Embedder
    embedder_label: str
    llm: LLMRouter | None
    reranker: Reranker | None
    retrieval_only: bool = False
    limit: int | None = None
    keep: bool = False


def _sse_done(body: str) -> dict[str, Any] | None:
    done = None
    for block in body.strip().split("\n\n"):
        if "data: " in block:
            event = json.loads(block.split("data: ", 1)[1])
            if event["type"] == "done":
                done = event
            elif event["type"] == "error":
                raise RuntimeError(f"chat error event: {event.get('code')}")
    return done


async def _assert_queue_is_ours() -> None:
    """The worker claims any queued document in the database. Refuse to run if someone else's jobs
    are waiting, rather than processing (or failing) another tenant's documents."""
    async with SessionFactory() as s:
        pending = (
            await s.execute(text("SELECT count(*) FROM documents WHERE status IN ('uploaded', 'processing')"))
        ).scalar_one()
    if pending:
        raise RuntimeError(
            f"{pending} document(s) are queued or processing in this database. Run the evaluation against a "
            "scratch database (set DATABASE_URL) or wait for the queue to drain."
        )


async def _setup(client: AsyncClient, cfg: RunConfig, store: LocalStorage) -> dict[str, Any]:
    await _assert_queue_is_ours()
    email = f"eval-{uuid.uuid4().hex[:12]}@aera-eval.example.com"
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": "Evaluation", "organization_name": "AERA Evaluation"},
    )
    resp.raise_for_status()
    data = resp.json()
    headers = {"Authorization": f"Bearer {data['tokens']['access_token']}"}
    workspaces = (await client.get("/api/v1/workspaces", headers=headers)).json()["items"]
    ws = workspaces[0]
    ids = {"org": ws["organization_id"], "ws": ws["id"], "user": data["user"]["id"]}
    names: dict[str, str] = {}
    for stem, body in load_corpus(cfg.corpus).items():
        up = await client.post(
            f"/api/v1/workspaces/{ws['id']}/documents",
            headers=headers,
            files={"file": (f"{stem}.md", body.encode(), "text/markdown")},
        )
        up.raise_for_status()
        names[up.json()["id"]] = stem
    while await run_one(store, cfg.embedder):
        pass
    docs = (await client.get(f"/api/v1/workspaces/{ws['id']}/documents", headers=headers)).json()["items"]
    not_ready = [(d["filename"], d["status"], d.get("error")) for d in docs if d["status"] != "indexed"]
    if not_ready or len(docs) != len(names):
        raise RuntimeError(f"Corpus did not index cleanly: {not_ready}")
    return {"headers": headers, "ids": ids, "workspace_id": ws["id"]}


async def _teardown(ids: dict[str, str]) -> None:
    async with SessionFactory() as s:
        await s.execute(text("DELETE FROM audit_logs WHERE organization_id = :o"), {"o": ids["org"]})
        await s.execute(text("DELETE FROM organizations WHERE id = :o"), {"o": ids["org"]})
        await s.execute(text("DELETE FROM users WHERE id = :u"), {"u": ids["user"]})
        await s.commit()


async def _evaluate(
    client: AsyncClient, q: Question, ctx: dict[str, Any], deps: ChatDeps, cfg: RunConfig, texts: dict[str, str] | None
) -> QuestionResult:
    from app.rag.retrieval import RetrievalScope

    res = QuestionResult(q.id, q.category, q.answerable)
    scope = RetrievalScope(organization_id=uuid.UUID(ctx["ids"]["org"]), workspace_id=uuid.UUID(ctx["ids"]["ws"]))
    try:
        analysis = (await analyze_query(deps.llm, q.question, [])).analysis
        retrieved = await retrieve_chunks(scope, analysis, deps, [])
        res.gate_open = has_evidence(retrieved.chunks, deps.settings.min_similarity)
        res.gate_stats = {
            "max_similarity": max((c.similarity or 0.0 for c in retrieved.chunks), default=0.0),
            "max_matched_terms": float(max((c.matched_terms for c in retrieved.chunks), default=0)),
        }
        if q.answerable:
            ranked = [RankedChunk(document_stem(c.document_name), c.content) for c in retrieved.chunks]
            res.retrieval = retrieval_metrics(q, ranked)
        if not cfg.retrieval_only:
            resp = await client.post(
                f"/api/v1/workspaces/{ctx['workspace_id']}/chat", headers=ctx["headers"], json={"question": q.question}
            )
            resp.raise_for_status()
            done = _sse_done(resp.text)
            if done is None:
                raise RuntimeError("no done event")
            answer, meta = done["answer"], done["meta"]
            if texts is not None and not is_refusal(answer, bool(meta.get("grounded"))):
                texts[q.id] = answer
            found, total = fact_coverage(answer, q.required_facts)
            cited = [c["document_name"] for c in done["citations"]]
            res.answer = {
                "refused": is_refusal(answer, bool(meta.get("grounded"))),
                "grounded": bool(meta.get("grounded")),
                "degraded": bool(meta.get("degraded")),
                "facts_found": found,
                "facts_total": total,
                "forbidden": forbidden_hits(answer, q.forbidden),
                "citations": len(cited),
                "citation_precision": citation_precision(cited, q.gold_documents) if q.answerable else None,
                "total_ms": meta.get("timings", {}).get("total_ms"),
                "flagged_injection": "suspicious_passages_flagged" in meta.get("warnings", []),
            }
    except Exception as exc:  # noqa: BLE001 - a failing question is reported, never hidden
        res.error = f"{type(exc).__name__}: {str(exc)[:200]}"
    return res


SWEEP_SIMILARITY = (0.2, 0.3, 0.4, 0.5, 0.6)
SWEEP_TERMS = (2, 3, 4, 99)  # 99 = keyword path effectively off


def gate_sweep(results: list[QuestionResult]) -> list[dict[str, float | None]]:
    """How the evidence gate would score at other thresholds, from the recorded signals. Lets the
    thresholds be tuned on real-embedder runs instead of guessed. Fully derived, nothing invented."""
    rows: list[dict[str, float | None]] = []
    scored = [r for r in results if r.gate_stats]
    answerable = [r for r in scored if r.answerable]
    unanswerable = [r for r in scored if not r.answerable]
    for sim in SWEEP_SIMILARITY:
        for terms in SWEEP_TERMS:

            def opens(r: QuestionResult, sim: float = sim, terms: int = terms) -> bool:
                return r.gate_stats["max_similarity"] >= sim or r.gate_stats["max_matched_terms"] >= terms

            rows.append(
                {
                    "min_similarity": sim,
                    "min_terms": terms,
                    "answerable_open": mean([1.0 if opens(r) else 0.0 for r in answerable]),
                    "unanswerable_closed": mean([0.0 if opens(r) else 1.0 for r in unanswerable]),
                }
            )
    return rows


def aggregate(results: list[QuestionResult], *, retrieval_only: bool) -> dict[str, Any]:
    ok = [r for r in results if r.error is None]
    answerable = [r for r in ok if r.answerable]
    un = [r for r in ok if not r.answerable]
    out: dict[str, Any] = {
        "questions": len(results),
        "errors": [{"id": r.id, "error": r.error} for r in results if r.error],
    }
    retrieval = {}
    for key in ["rr"] + [f"{m}@{k}" for m in ("hit", "recall", "doc_hit") for k in KS]:
        retrieval["mrr" if key == "rr" else key] = mean([r.retrieval[key] for r in answerable if key in r.retrieval])
    retrieval["gate_correct_on_unanswerable"] = mean([0.0 if r.gate_open else 1.0 for r in un])
    retrieval["gate_open_on_answerable"] = mean([1.0 if r.gate_open else 0.0 for r in answerable])
    out["retrieval"] = retrieval
    out["gate_sweep"] = gate_sweep(ok)
    by_cat: dict[str, list[float]] = defaultdict(list)
    for r in answerable:
        by_cat[r.category].append(r.retrieval["hit@5"])
    out["retrieval_hit@5_by_category"] = {c: mean(v) for c, v in sorted(by_cat.items())}
    if not retrieval_only:
        ans = [r.answer for r in answerable if r.answer]
        refusals = [r.answer for r in ok if r.answer and not r.answerable]
        every = [(r.id, r.answer) for r in ok if r.answer]
        cov = [a["facts_found"] / a["facts_total"] for a in ans if a["facts_total"]]
        prec = [a["citation_precision"] for a in ans if a["citation_precision"] is not None]
        lat = [a["total_ms"] for _, a in every if a["total_ms"] is not None]
        out["answers"] = {
            "fact_coverage": mean(cov),
            "fully_correct_rate": mean([1.0 if a["facts_found"] == a["facts_total"] else 0.0 for a in ans]),
            "citation_precision": mean(prec),
            "cited_rate": mean([1.0 if a["citations"] else 0.0 for a in ans]),
            "false_refusal_rate": mean([1.0 if a["refused"] else 0.0 for a in ans]),
            "correct_refusal_rate": mean([1.0 if a["refused"] else 0.0 for a in refusals]),
            "forbidden_violations": [qid for qid, a in every if a["forbidden"]],
            "degraded_answers": sum(1 for _, a in every if a["degraded"]),
            "latency_ms_p50": percentile(lat, 50),
            "latency_ms_p95": percentile(lat, 95),
        }
    return out


async def run_evaluation(cfg: RunConfig, *, keep_answers: bool = False) -> dict[str, Any]:
    questions = load_dataset(cfg.dataset)
    if cfg.limit:
        questions = questions[: cfg.limit]
    settings = get_settings()
    deps = ChatDeps(llm=cfg.llm, embedder=cfg.embedder, reranker=cfg.reranker, settings=settings)
    with tempfile.TemporaryDirectory(prefix="aera-eval-") as tmp:
        store = LocalStorage(tmp)
        app.dependency_overrides[get_storage] = lambda: store
        app.dependency_overrides[get_chat_deps] = lambda: deps
        ctx: dict[str, Any] | None = None
        texts: dict[str, str] | None = {} if keep_answers else None
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://eval") as client:
                ctx = await _setup(client, cfg, store)
                results = [await _evaluate(client, q, ctx, deps, cfg, texts) for q in questions]
        finally:
            app.dependency_overrides.pop(get_storage, None)
            app.dependency_overrides.pop(get_chat_deps, None)
            if ctx is not None and not cfg.keep:
                await _teardown(ctx["ids"])
    report: dict[str, Any] = {
        "config": {
            "embedder": cfg.embedder_label,
            "llm_configured": cfg.llm is not None,
            "reranker": settings.reranker_model if cfg.reranker else None,
            "retrieval_only": cfg.retrieval_only,
            "questions": len(questions),
        },
        "summary": aggregate(results, retrieval_only=cfg.retrieval_only),
        "results": [asdict(r) for r in results],
    }
    if texts is not None:
        report["_answers"] = texts  # transient: consumed by the judge, never serialised
    return report
