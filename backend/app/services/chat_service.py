"""Chat orchestration: understand -> retrieve -> rerank -> build context -> generate -> verify citations.

Design notes
- Authorization happened in the route (WorkspaceContext). Everything here works from plain ids and
  a RetrievalScope derived from that context; retrieval cannot run without a scope.
- Short DB sessions per phase: no connection is held open while waiting on the LLM.
- Failure ladder: no LLM / LLM down -> retrieval-only answer (degraded); embedder down -> lexical-only
  retrieval; reranker down -> fused order; nothing relevant -> an explicit "not found", never a guess.
- Events are plain dicts; the route serialises them as Server-Sent Events.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select

from app.api.deps import WorkspaceContext
from app.core.config import Settings
from app.core.database import SessionFactory
from app.core.errors import NotFound
from app.llm.base import ChatMessage, LLMError, UsageEvent
from app.llm.router import LLMRouter
from app.models import Conversation, Document, DocumentStatus, Feedback, Message, MessageRole, ModelUsage
from app.observability.tracing import record_run
from app.rag import prompts
from app.rag.citations import Citation, extract_citations, strip_invalid_markers
from app.rag.context import BuiltContext, build_context, source_text, suspicious
from app.rag.embeddings import Embedder
from app.rag.query import analyze_query
from app.rag.rerank import Reranker, rerank
from app.rag.retrieval import RetrievalScope, RetrievedChunk, has_evidence, hybrid_search
from app.schemas.chat import SearchHit, SearchResponse
from app.security.output import defang, sanitize_output
from app.services import audit_service

logger = logging.getLogger("aera.chat")


@dataclass
class ChatDeps:
    llm: LLMRouter | None
    embedder: Embedder
    reranker: Reranker | None
    settings: Settings


def scope_for(ctx: WorkspaceContext, document_ids: list[uuid.UUID] | None = None) -> RetrievalScope:
    return RetrievalScope(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace.id,
        document_ids=frozenset(document_ids) if document_ids is not None else None,
    )


# ---------------------------------------------------------------- conversations


async def get_conversation(session, ctx: WorkspaceContext, conversation_id: uuid.UUID) -> Conversation:  # type: ignore[no-untyped-def]
    """Conversations are private to their owner within the workspace; others get 404."""
    convo = (
        await session.execute(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.workspace_id == ctx.workspace.id,
                Conversation.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if convo is None:
        raise NotFound("Conversation not found")
    return convo


async def start_conversation(  # type: ignore[no-untyped-def]
    session, ctx: WorkspaceContext, conversation_id: uuid.UUID | None, question: str
) -> uuid.UUID:
    if conversation_id is not None:
        return (await get_conversation(session, ctx, conversation_id)).id
    convo = Conversation(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace.id,
        user_id=ctx.user.id,
        title=" ".join(question.split())[:80],
    )
    session.add(convo)
    await session.flush()
    return convo.id


async def list_conversations(session, ctx: WorkspaceContext, limit: int, offset: int):  # type: ignore[no-untyped-def]
    base = (Conversation.workspace_id == ctx.workspace.id, Conversation.user_id == ctx.user.id)
    total = (await session.execute(select(func.count()).select_from(Conversation).where(*base))).scalar_one()
    rows = (
        (
            await session.execute(
                select(Conversation).where(*base).order_by(Conversation.updated_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return rows, total


async def conversation_messages(session, convo: Conversation) -> list[Message]:  # type: ignore[no-untyped-def]
    return list(
        (
            await session.execute(
                select(Message).where(Message.conversation_id == convo.id).order_by(Message.created_at, Message.id)
            )
        )
        .scalars()
        .all()
    )


async def delete_conversation(session, ctx: WorkspaceContext, conversation_id: uuid.UUID) -> None:  # type: ignore[no-untyped-def]
    convo = await get_conversation(session, ctx, conversation_id)
    await session.delete(convo)
    await session.commit()
    await audit_service.record(
        "conversation.delete", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="conversation", resource_id=convo.id, ip_address=ctx.ip,
    )  # fmt: skip


async def submit_feedback(session, ctx: WorkspaceContext, message_id: uuid.UUID, rating: int, comment: str | None):  # type: ignore[no-untyped-def]
    """Feedback is allowed only on assistant messages in the caller's own conversations."""
    msg = (
        await session.execute(
            select(Message)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(
                Message.id == message_id,
                Message.role == MessageRole.ASSISTANT,
                Conversation.workspace_id == ctx.workspace.id,
                Conversation.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if msg is None:
        raise NotFound("Message not found")
    existing = (
        await session.execute(select(Feedback).where(Feedback.message_id == msg.id, Feedback.user_id == ctx.user.id))
    ).scalar_one_or_none()
    if existing:
        existing.rating, existing.comment = rating, comment
    else:
        session.add(
            Feedback(message_id=msg.id, organization_id=ctx.organization_id, user_id=ctx.user.id,
                     rating=rating, comment=comment)
        )  # fmt: skip
    await session.commit()
    await audit_service.record(
        "feedback.submit", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="message", resource_id=msg.id, ip_address=ctx.ip, details={"rating": rating},
    )  # fmt: skip


# ---------------------------------------------------------------- search (no LLM)


async def _embed_queries(embedder: Embedder, queries: list[str]) -> list[list[float]] | None:
    try:
        return [await asyncio.to_thread(embedder.embed_query, q) for q in queries]
    except Exception:  # noqa: BLE001 - model missing/offline: fall back to lexical retrieval
        logger.warning("Query embedding failed; using lexical retrieval only", exc_info=True)
        return None


async def search(
    ctx: WorkspaceContext, query: str, document_ids: list[uuid.UUID] | None, limit: int, deps: ChatDeps
) -> SearchResponse:
    s = deps.settings
    vectors = await _embed_queries(deps.embedder, [query])
    async with SessionFactory() as session:
        chunks = await hybrid_search(
            session, scope_for(ctx, document_ids), queries=[query], embeddings=vectors,
            candidates=s.retrieval_candidates, rrf_k=s.rrf_k, limit=limit,
        )  # fmt: skip
    hits = [
        SearchHit(
            chunk_id=c.chunk_id, document_id=c.document_id, document_name=c.document_name,
            page_number=c.page_number, section_name=c.section_name,
            excerpt=defang(" ".join(c.content.split())[:400]), similarity=c.similarity, score=c.fused_score,
        )
        for c in chunks
    ]  # fmt: skip
    await audit_service.record(
        "knowledge.search", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="workspace", resource_id=ctx.workspace.id, ip_address=ctx.ip,
        details={"results": len(hits), "query_chars": len(query)},
    )  # fmt: skip
    return SearchResponse(
        hits=hits, grounded=has_evidence(chunks, s.min_similarity), mode="hybrid" if vectors is not None else "lexical"
    )


# ---------------------------------------------------------------- chat


def _degraded_answer(built: BuiltContext) -> tuple[str, list[Citation]]:
    lines = ["AI answer generation is unavailable right now. Here are the most relevant passages from your documents:"]
    for src in built.sources:
        c = src.chunk
        where = f"{c.document_name}" + (f", page {c.page_number}" if c.page_number is not None else "")
        lines.append(f"\n[{src.number}] {where}\n{defang(' '.join(c.content.split())[:500])}")
    text = "\n".join(lines)
    cites, _ = extract_citations(text, built.sources)
    return text, cites


def usage_recorder(ctx_ids: dict[str, uuid.UUID]):  # type: ignore[no-untyped-def]
    async def record(event: UsageEvent) -> None:
        async with SessionFactory() as session:
            session.add(
                ModelUsage(
                    organization_id=ctx_ids["org"], workspace_id=ctx_ids["ws"], user_id=ctx_ids["user"],
                    provider=event.provider, model=event.model, operation=event.operation,
                    prompt_tokens=event.usage.prompt_tokens, completion_tokens=event.usage.completion_tokens,
                    estimated=event.usage.estimated, latency_ms=event.latency_ms, success=event.success,
                    error_code=event.error_code,
                )
            )  # fmt: skip
            await session.commit()

    return record


@dataclass
class Retrieved:
    chunks: list[RetrievedChunk]
    rerank_status: str
    retrieval_ms: int


async def retrieve_chunks(scope: RetrievalScope, analysis: Any, deps: ChatDeps, warnings: list[str]) -> Retrieved:
    """Embed -> hybrid search -> rerank. Shared by chat and the offline evaluation harness so the
    harness measures exactly the retrieval that production runs."""
    settings = deps.settings
    started = time.monotonic()
    queries = [analysis.standalone_query, *analysis.sub_queries][:4]
    vectors = await _embed_queries(deps.embedder, queries)
    if vectors is None:
        warnings.append("semantic_search_unavailable")
    async with SessionFactory() as session:
        candidates = await hybrid_search(
            session, scope, queries=queries, embeddings=vectors, candidates=settings.retrieval_candidates,
            rrf_k=settings.rrf_k, limit=max(settings.retrieval_top_k * 3, 12),
        )  # fmt: skip
    retrieval_ms = int((time.monotonic() - started) * 1000)
    chunks, rerank_status = await rerank(deps.reranker, analysis.standalone_query, candidates)
    if rerank_status == "unavailable":
        warnings.append("reranker_unavailable")
    return Retrieved(chunks, rerank_status, retrieval_ms)


async def run_chat(
    ctx: WorkspaceContext,
    conversation_id: uuid.UUID,
    question: str,
    document_ids: list[uuid.UUID] | None,
    deps: ChatDeps,
) -> AsyncIterator[dict[str, Any]]:
    # Capture plain values now; the request-scoped ORM objects must not be touched after the response starts.
    ids = {"org": ctx.organization_id, "ws": ctx.workspace.id, "user": ctx.user.id}
    ip = ctx.ip
    scope = scope_for(ctx, document_ids)
    settings = deps.settings
    t0 = time.monotonic()
    timings: dict[str, int] = {}
    warnings: list[str] = []
    meta: dict[str, Any] = {"warnings": warnings}
    recorder = usage_recorder(ids)

    async with SessionFactory() as session:
        prior = (
            (
                await session.execute(
                    select(Message)
                    .where(Message.conversation_id == conversation_id)
                    .order_by(Message.created_at.desc(), Message.id.desc())
                    .limit(settings.history_messages)
                )
            )
            .scalars()
            .all()
        )
        history = [ChatMessage(m.role.value, m.content[:1500]) for m in reversed(prior)]
        session.add(
            Message(conversation_id=conversation_id, organization_id=ids["org"], workspace_id=ids["ws"],
                    role=MessageRole.USER, content=question)
        )  # fmt: skip
        await session.commit()
    yield {"type": "start", "conversation_id": str(conversation_id)}

    async def finish(text: str, citations: list[Citation], *, stream_text: bool = True):  # type: ignore[no-untyped-def]
        timings["total_ms"] = int((time.monotonic() - t0) * 1000)
        meta["timings"] = timings
        async with SessionFactory() as session:
            msg = Message(
                conversation_id=conversation_id, organization_id=ids["org"], workspace_id=ids["ws"],
                role=MessageRole.ASSISTANT, content=text, citations=[c.to_dict() for c in citations], meta=meta,
            )  # fmt: skip
            session.add(msg)
            convo = await session.get(Conversation, conversation_id)
            if convo is not None:
                convo.updated_at = func.now()
            await session.flush()
            message_id = msg.id
            await session.commit()
        record_run("chat.query", meta, duration_ms=timings["total_ms"])
        await audit_service.record(
            "chat.query", "success", actor_id=ids["user"], organization_id=ids["org"], resource_type="conversation",
            resource_id=conversation_id, ip_address=ip,
            details={k: meta.get(k) for k in ("category", "grounded", "degraded", "sources", "model")},
        )  # fmt: skip
        events: list[dict[str, Any]] = []
        if stream_text:
            events.append({"type": "token", "text": text})
        events.append(
            {"type": "done", "message_id": str(message_id), "answer": text,
             "citations": [c.to_dict() for c in citations], "meta": meta}
        )  # fmt: skip
        return events

    # 1. understand
    started = time.monotonic()
    result = await analyze_query(deps.llm, question, history, recorder=recorder)
    analysis = result.analysis
    timings["analysis_ms"] = int((time.monotonic() - started) * 1000)
    meta.update(category=analysis.category.value, analysis_source=result.source, grounded=False, degraded=False)

    if not analysis.needs_retrieval:
        for ev in await finish(prompts.SMALL_TALK_MESSAGE, []):
            yield ev
        return

    # 2. anything to search?
    async with SessionFactory() as session:
        doc_filter = [Document.organization_id == ids["org"], Document.workspace_id == ids["ws"],
                      Document.status == DocumentStatus.INDEXED]  # fmt: skip
        if document_ids is not None:
            doc_filter.append(Document.id.in_(document_ids))
        indexed = (await session.execute(select(func.count()).select_from(Document).where(*doc_filter))).scalar_one()
    if indexed == 0:
        meta["sources"] = 0
        for ev in await finish(prompts.NO_DOCUMENTS_MESSAGE, []):
            yield ev
        return

    # 3. retrieve
    yield {"type": "status", "stage": "retrieving"}
    retrieved = await retrieve_chunks(scope, analysis, deps, warnings)
    timings["retrieval_ms"] = retrieved.retrieval_ms
    meta["rerank"] = retrieved.rerank_status
    chunks = retrieved.chunks

    if not has_evidence(chunks, settings.min_similarity):
        meta["sources"] = 0
        for ev in await finish(prompts.NO_EVIDENCE_MESSAGE, []):
            yield ev
        return

    # 4. context
    built = build_context(
        chunks, top_k=settings.retrieval_top_k, per_document=settings.max_chunks_per_document,
        token_budget=settings.context_token_budget,
    )  # fmt: skip
    meta.update(sources=len(built.sources), context_tokens=built.tokens, grounded=True)
    if injection := suspicious(built.sources):
        warnings.append("suspicious_passages_flagged")
        meta["injection_categories"] = injection

    # 5. generate (or degrade)
    if deps.llm is None:
        meta["degraded"] = True
        warnings.append("llm_not_configured")
        text, cites = _degraded_answer(built)
        for ev in await finish(text, cites):
            yield ev
        return

    yield {"type": "status", "stage": "generating"}
    messages = prompts.build_answer_messages(analysis.standalone_query, built.text, history, analysis.category.value)
    parts: list[str] = []
    started = time.monotonic()
    try:
        async for chunk in deps.llm.stream(
            messages, operation="chat_answer", tier="strong", max_tokens=settings.llm_max_output_tokens,
            recorder=recorder,
        ):  # fmt: skip
            if chunk.delta:
                parts.append(chunk.delta)
                yield {"type": "token", "text": chunk.delta}
    except LLMError as exc:
        if not parts:  # nothing shown yet: degrade to passages instead of failing the question
            meta["degraded"] = True
            warnings.append(f"llm_unavailable:{exc.code}")
            text, cites = _degraded_answer(built)
            for ev in await finish(text, cites, stream_text=False):
                yield ev
            return
        meta.update(interrupted=True, error=exc.code)
        warnings.append("answer_interrupted")
    timings["generation_ms"] = int((time.monotonic() - started) * 1000)

    raw, output_flags = sanitize_output("".join(parts), source_text(built.sources))
    if output_flags:
        warnings.append("unsafe_output_removed")
        meta["output_flags"] = output_flags
    cites, invalid = extract_citations(raw, built.sources)
    answer = strip_invalid_markers(raw, invalid)
    if invalid:
        warnings.append("invalid_citations_removed")
    if not cites:
        warnings.append("no_citations")
        meta["grounded"] = False  # an answer that cites nothing is not verifiably grounded
    for ev in await finish(answer, cites, stream_text=False):
        yield ev


__all__ = ["ChatDeps", "Retrieved", "RetrievedChunk", "retrieve_chunks", "run_chat", "search"]
