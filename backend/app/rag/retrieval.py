"""Hybrid retrieval: semantic (pgvector cosine) + lexical (Postgres full-text), fused with
Reciprocal Rank Fusion.

RRF scores each chunk by sum(1 / (k + rank)) over the ranked lists it appears in. It needs no
score calibration between cosine similarity and ts_rank (which live on unrelated scales), is
robust to either retriever missing a chunk, and k=60 is the standard damping constant.

Tenant isolation: every query is built from a RetrievalScope and always filters by
organization_id AND workspace_id in SQL, before ranking. There is no code path that retrieves
without a scope.
"""

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DocumentChunk

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    "a an and are as at be by do does for from has have how i in is it its of on or that the their there this to was "
    "were what when where which who why will with you your can could should would about into than then them "
    "these those "
    "any all each per get got".split()
)


@dataclass(frozen=True)
class RetrievalScope:
    """The only way to address document data. Built from an authorised WorkspaceContext."""

    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    document_ids: frozenset[uuid.UUID] | None = None  # optional narrowing, intersected with the workspace in SQL


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_name: str
    page_number: int | None
    section_name: str | None
    chunk_index: int
    content: str
    similarity: float | None = None  # cosine similarity (1 = identical); None if only found lexically
    lexical_score: float | None = None
    fused_score: float = 0.0
    rerank_score: float | None = None
    matched_terms: int = 0
    ranks: dict[str, int] = field(default_factory=dict)


def keywords(text: str) -> list[str]:
    seen: dict[str, None] = {}
    for token in _WORD.findall(text.lower()):
        if len(token) >= 3 and token not in _STOPWORDS:
            seen.setdefault(token)
    return list(seen)


def _filters(scope: RetrievalScope) -> list:
    conditions = [
        DocumentChunk.organization_id == scope.organization_id,
        DocumentChunk.workspace_id == scope.workspace_id,
    ]
    if scope.document_ids is not None:
        conditions.append(DocumentChunk.document_id.in_(scope.document_ids))
    return conditions


_COLUMNS = (
    DocumentChunk.id,
    DocumentChunk.document_id,
    DocumentChunk.source_filename,
    DocumentChunk.page_number,
    DocumentChunk.section_name,
    DocumentChunk.chunk_index,
    DocumentChunk.content,
)


def _to_chunk(row, *, similarity: float | None = None, lexical: float | None = None) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.id,
        document_id=row.document_id,
        document_name=row.source_filename,
        page_number=row.page_number,
        section_name=row.section_name,
        chunk_index=row.chunk_index,
        content=row.content,
        similarity=similarity,
        lexical_score=lexical,
    )


async def vector_search(
    session: AsyncSession, scope: RetrievalScope, embedding: list[float], limit: int
) -> list[RetrievedChunk]:
    distance = DocumentChunk.embedding.cosine_distance(embedding)
    stmt: Select = (
        select(*_COLUMNS, (1 - distance).label("similarity")).where(*_filters(scope)).order_by(distance).limit(limit)
    )
    return [_to_chunk(r, similarity=float(r.similarity)) for r in (await session.execute(stmt)).all()]


async def lexical_search(session: AsyncSession, scope: RetrievalScope, query: str, limit: int) -> list[RetrievedChunk]:
    """OR-of-keywords full-text match ranked by ts_rank_cd. A natural-language question rarely has
    every word in one passage, so Postgres's default AND semantics would match nothing."""
    terms = keywords(query)[:32]
    if not terms:
        return []
    tsquery = func.to_tsquery("english", " | ".join(terms))  # terms are [a-z0-9]+ only: no query syntax
    rank = func.ts_rank_cd(DocumentChunk.tsv, tsquery)
    stmt = (
        select(*_COLUMNS, rank.label("rank"))
        .where(*_filters(scope), DocumentChunk.tsv.op("@@")(tsquery))
        .order_by(rank.desc())
        .limit(limit)
    )
    return [_to_chunk(r, lexical=float(r.rank)) for r in (await session.execute(stmt)).all()]


def reciprocal_rank_fusion(ranked_lists: dict[str, list[RetrievedChunk]], k: int = 60) -> list[RetrievedChunk]:
    merged: dict[uuid.UUID, RetrievedChunk] = {}
    for source, items in ranked_lists.items():
        for rank, item in enumerate(items, start=1):
            current = merged.setdefault(item.chunk_id, item)
            if current is not item:  # same chunk from another retriever: combine signals
                current.similarity = current.similarity if current.similarity is not None else item.similarity
                current.lexical_score = (
                    current.lexical_score if current.lexical_score is not None else item.lexical_score
                )
            current.fused_score += 1.0 / (k + rank)
            current.ranks[source] = min(rank, current.ranks.get(source, rank))
    return sorted(merged.values(), key=lambda c: c.fused_score, reverse=True)


async def hybrid_search(
    session: AsyncSession,
    scope: RetrievalScope,
    *,
    queries: list[str],
    embeddings: list[list[float]] | None,
    candidates: int,
    rrf_k: int,
    limit: int,
) -> list[RetrievedChunk]:
    """Run vector + lexical retrieval for each query variant and fuse every list in one RRF pass."""
    lists: dict[str, list[RetrievedChunk]] = {}
    for i, text in enumerate(queries):
        if embeddings is not None:  # None = embedder unavailable: lexical-only
            lists[f"vector:{i}"] = await vector_search(session, scope, embeddings[i], candidates)
        lists[f"lexical:{i}"] = await lexical_search(session, scope, text, candidates)
    fused = reciprocal_rank_fusion(lists, rrf_k)[:limit]
    terms = set(keywords(" ".join(queries)))
    for chunk in fused:
        chunk.matched_terms = len(terms & set(_WORD.findall(chunk.content.lower())))
    return fused


def has_evidence(chunks: list[RetrievedChunk], min_similarity: float) -> bool:
    """Is there anything relevant enough to answer from? True if a chunk is semantically close
    enough, or shares at least two distinct keywords with the question. Thresholds are
    heuristics to be tuned with the Phase 7 evaluation set."""
    return any((c.similarity or 0.0) >= min_similarity or c.matched_terms >= 2 for c in chunks)
