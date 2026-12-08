"""Summarize / compare / extract / report. Authorization is done by the route; every read here is
filtered by the workspace scope, and every result is private to the user who ran it."""

import asyncio
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis import compare as compare_tool
from app.analysis import extract as extract_tool
from app.analysis import summarize as summarize_tool
from app.analysis.common import (
    AnalysisOutcome,
    Coverage,
    count_chunks,
    load_chunks,
    load_document,
    number_sources,
)
from app.analysis.extract import FieldSpec
from app.analysis.render import blocks_for_run, to_docx, to_markdown
from app.api.deps import WorkspaceContext
from app.core.errors import BadRequest, NotFound, ServiceUnavailable
from app.models import AnalysisRun
from app.rag.context import ContextSource
from app.rag.retrieval import RetrievalScope, RetrievedChunk, has_evidence, hybrid_search
from app.services import audit_service
from app.services.chat_service import ChatDeps, _embed_queries, scope_for, usage_recorder

DEFAULT_COMPARE_FOCUS = "main subject, obligations, key figures, dates and conditions"


def _require_llm(deps: ChatDeps):  # type: ignore[no-untyped-def]
    if deps.llm is None:
        raise ServiceUnavailable(
            "No AI model is configured, so this analysis is unavailable.", details={"code": "llm_not_configured"}
        )
    return deps.llm


def _meta(outcome: AnalysisOutcome) -> dict:
    return {
        "warnings": outcome.warnings,
        "coverage": [
            {"document": c.document, "chunks_total": c.chunks_total, "chunks_used": c.chunks_used}
            for c in outcome.coverage
        ],
    }


async def _save(
    session: AsyncSession, ctx: WorkspaceContext, kind: str, title: str, inp: dict, outcome: AnalysisOutcome
) -> AnalysisRun:
    run = AnalysisRun(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace.id,
        user_id=ctx.user.id,
        kind=kind,
        title=title[:300],
        input=inp,
        output=outcome.output,
        citations=[c.to_dict() for c in outcome.citations],
        meta=_meta(outcome),
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)
    await audit_service.record(
        f"analysis.{kind}",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="analysis",
        resource_id=run.id,
        ip_address=ctx.ip,
        details={"warnings": outcome.warnings, "citations": len(outcome.citations)},
    )
    return run


def _recorder(ctx: WorkspaceContext):  # type: ignore[no-untyped-def]
    return usage_recorder({"org": ctx.organization_id, "ws": ctx.workspace.id, "user": ctx.user.id})


async def summarize(
    session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID, focus: str | None, deps: ChatDeps
) -> AnalysisRun:
    llm = _require_llm(deps)
    s = deps.settings
    scope = scope_for(ctx)
    recorder = _recorder(ctx)
    doc = await load_document(session, scope, document_id)
    filename = doc.filename
    chunks, coverage = await load_chunks(session, scope, doc, s.analysis_max_chunks)
    outcome = await summarize_tool.summarize(
        llm,
        chunks,
        coverage,
        focus=focus,
        batch_tokens=s.analysis_batch_tokens,
        max_tokens=s.llm_max_output_tokens,
        concurrency=s.analysis_concurrency,
        recorder=recorder,
    )
    return await _save(
        session, ctx, "summary", f"Summary: {filename}", {"document_id": str(document_id), "focus": focus}, outcome
    )


async def compare(
    session: AsyncSession, ctx: WorkspaceContext, document_ids: list[uuid.UUID], focus: str | None, deps: ChatDeps
) -> AnalysisRun:
    llm = _require_llm(deps)
    s = deps.settings
    recorder = _recorder(ctx)
    focus_text = focus or DEFAULT_COMPARE_FOCUS
    vectors = await _embed_queries(deps.embedder, [focus_text])
    per_document = []
    number = 1
    for doc_id in document_ids:
        scope = scope_for(ctx, [doc_id])
        doc = await load_document(session, scope, doc_id)
        found = await hybrid_search(
            session,
            scope,
            queries=[focus_text],
            embeddings=vectors,
            candidates=s.retrieval_candidates,
            rrf_k=s.rrf_k,
            limit=s.retrieval_top_k,
        )
        if not found:  # nothing matched the focus: fall back to the start of the document
            found, _ = await load_chunks(session, scope, doc, s.retrieval_top_k)
        found.sort(key=lambda c: c.chunk_index)  # reading order within each document
        sources = number_sources(found, start=number)
        number += len(sources)
        total = await count_chunks(session, scope, doc)
        per_document.append((doc.filename, sources, Coverage(doc.filename, total, len(found))))
    names = [n for n, _, _ in per_document]
    if len(set(names)) != len(names):  # two files with the same name would be indistinguishable to the model
        raise BadRequest("Selected documents must have different file names")
    outcome = await compare_tool.compare(
        llm, per_document, focus=focus_text, max_tokens=s.llm_max_output_tokens, recorder=recorder
    )
    return await _save(
        session,
        ctx,
        "comparison",
        "Comparison: " + " vs ".join(names),
        {"document_ids": [str(d) for d in document_ids], "focus": focus},
        outcome,
    )


async def extract(
    session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID, fields: list[FieldSpec], deps: ChatDeps
) -> AnalysisRun:
    llm = _require_llm(deps)
    s = deps.settings
    scope: RetrievalScope = scope_for(ctx, [document_id])
    recorder = _recorder(ctx)
    doc = await load_document(session, scope, document_id)
    filename = doc.filename
    total = await count_chunks(session, scope, doc)
    queries = [f"{f.name.replace('_', ' ')} {f.description}".strip() for f in fields]
    vectors = await _embed_queries(deps.embedder, queries)
    chosen: dict[uuid.UUID, RetrievedChunk] = {}
    for i, q in enumerate(queries):
        hits = await hybrid_search(
            session,
            scope,
            queries=[q],
            embeddings=[vectors[i]] if vectors else None,
            candidates=s.retrieval_candidates,
            rrf_k=s.rrf_k,
            limit=3,
        )
        for h in hits:
            if has_evidence([h], s.min_similarity):  # drop passages unrelated to this field
                chosen.setdefault(h.chunk_id, h)
    chunks = sorted(chosen.values(), key=lambda c: c.chunk_index)[:14]
    sources: list[ContextSource] = number_sources(chunks)
    coverage = Coverage(filename, total, len(chunks))
    if not sources:
        outcome = AnalysisOutcome(
            output={
                "document": filename,
                "fields": [
                    {
                        "name": f.name,
                        "type": f.type,
                        "status": "not_found",
                        "value": None,
                        "quote": None,
                        "source": None,
                    }
                    for f in fields
                ],
            },
            citations=[],
            warnings=[],
            coverage=[coverage],
        )
    else:
        outcome = await extract_tool.extract(
            llm, fields, sources, coverage, max_tokens=s.llm_max_output_tokens, recorder=recorder
        )
    return await _save(
        session,
        ctx,
        "extraction",
        f"Extraction: {filename}",
        {"document_id": str(document_id), "fields": [f.model_dump() for f in fields]},
        outcome,
    )


# ---------------------------------------------------------------- reports and access


async def get(session: AsyncSession, ctx: WorkspaceContext, analysis_id: uuid.UUID) -> AnalysisRun:
    run = (
        await session.execute(
            select(AnalysisRun).where(
                AnalysisRun.id == analysis_id,
                AnalysisRun.workspace_id == ctx.workspace.id,
                AnalysisRun.user_id == ctx.user.id,
            )
        )
    ).scalar_one_or_none()
    if run is None:
        raise NotFound("Analysis not found")
    return run


async def list_runs(session: AsyncSession, ctx: WorkspaceContext, limit: int, offset: int):  # type: ignore[no-untyped-def]
    cond = (AnalysisRun.workspace_id == ctx.workspace.id, AnalysisRun.user_id == ctx.user.id)
    total = (await session.execute(select(func.count()).select_from(AnalysisRun).where(*cond))).scalar_one()
    rows = (
        (
            await session.execute(
                select(AnalysisRun).where(*cond).order_by(AnalysisRun.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def delete(session: AsyncSession, ctx: WorkspaceContext, analysis_id: uuid.UUID) -> None:
    run = await get(session, ctx, analysis_id)
    await session.delete(run)
    await session.commit()
    await audit_service.record(
        "analysis.delete",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="analysis",
        resource_id=analysis_id,
        ip_address=ctx.ip,
    )


async def create_report(
    session: AsyncSession, ctx: WorkspaceContext, title: str, analysis_ids: list[uuid.UUID]
) -> AnalysisRun:
    """Snapshot the chosen analyses into one report. Deterministic: no model call, nothing new is asserted."""
    sections = []
    for aid in analysis_ids:
        run = await get(session, ctx, aid)
        if run.kind == "report":
            raise BadRequest("A report cannot contain another report")
        sections.append(
            {
                "analysis_id": str(run.id),
                "kind": run.kind,
                "title": run.title,
                "output": run.output,
                "citations": run.citations,
                "meta": run.meta,
            }
        )
    report = AnalysisRun(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace.id,
        user_id=ctx.user.id,
        kind="report",
        title=title,
        input={"analysis_ids": [str(a) for a in analysis_ids]},
        output={"sections": sections},
        citations=[],
        meta={"sections": len(sections)},
    )
    session.add(report)
    await session.commit()
    await session.refresh(report)
    await audit_service.record(
        "analysis.report",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="analysis",
        resource_id=report.id,
        ip_address=ctx.ip,
        details={"sections": len(sections)},
    )
    return report


async def export(
    session: AsyncSession, ctx: WorkspaceContext, analysis_id: uuid.UUID, fmt: str
) -> tuple[bytes, str, str]:
    run = await get(session, ctx, analysis_id)
    blocks = blocks_for_run(run)
    slug = "".join(ch if ch.isalnum() else "-" for ch in run.title.lower()).strip("-")[:60] or "analysis"
    if fmt == "docx":
        data = await asyncio.to_thread(to_docx, blocks)
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return data, mime, f"{slug}.docx"
    return to_markdown(blocks).encode(), "text/markdown; charset=utf-8", f"{slug}.md"
