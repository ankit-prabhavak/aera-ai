"""The agent tool allowlist.

Rules this module enforces for every tool call, whoever asked for it:
- Only names in REGISTRY exist. Anything else is denied and audited.
- Arguments are validated by the tool's Pydantic model; LLM-produced arguments are never trusted.
- Tenant scope (organization, workspace, user) comes from ToolContext, which is built from the stored
  execution row. It is never an argument, so a model cannot address another workspace.
- Tools with side effects declare `requires_approval`; they refuse to run unless a human approver is
  recorded on the context.
- Every call is audited (name, outcome, execution id; no arguments or document text).
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionFactory
from app.models import Briefing, Document, DocumentStatus
from app.rag.retrieval import RetrievalScope, hybrid_search
from app.services import audit_service
from app.services.chat_service import ChatDeps


class ToolError(Exception):
    code = "tool_error"


class ToolDenied(ToolError):
    code = "tool_denied"


class ToolArgsInvalid(ToolError):
    code = "tool_args_invalid"


@dataclass(frozen=True)
class ToolContext:
    execution_id: uuid.UUID
    organization_id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID | None
    deps: ChatDeps
    approved_by: uuid.UUID | None = None

    @property
    def scope(self) -> RetrievalScope:
        return RetrievalScope(self.organization_id, self.workspace_id)


# ---------------------------------------------------------------- argument models


class SearchArgs(BaseModel):
    model_config = {"extra": "forbid"}
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=8)


class NoArgs(BaseModel):
    model_config = {"extra": "forbid"}


class SaveBriefingArgs(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=50_000)
    citations: list[dict] = Field(default_factory=list, max_length=30)


# ---------------------------------------------------------------- handlers


async def _search_documents(args: SearchArgs, ctx: ToolContext) -> dict[str, Any]:
    s = ctx.deps.settings
    try:
        vectors: list[list[float]] | None = [await asyncio.to_thread(ctx.deps.embedder.embed_query, args.query)]
    except Exception:  # noqa: BLE001 - embedder down: lexical-only, like chat
        vectors = None
    async with SessionFactory() as session:
        chunks = await hybrid_search(
            session, ctx.scope, queries=[args.query], embeddings=vectors, candidates=s.retrieval_candidates,
            rrf_k=s.rrf_k, limit=args.limit,
        )  # fmt: skip
    return {
        "chunks": [
            {
                "chunk_id": str(c.chunk_id), "document_id": str(c.document_id), "document_name": c.document_name,
                "page_number": c.page_number, "section_name": c.section_name, "chunk_index": c.chunk_index,
                "content": c.content, "similarity": c.similarity, "score": c.fused_score,
                "matched_terms": c.matched_terms,
            }
            for c in chunks
        ]
    }  # fmt: skip


async def _list_documents(_args: NoArgs, ctx: ToolContext) -> dict[str, Any]:
    async with SessionFactory() as session:
        rows = (
            await session.execute(
                select(Document.id, Document.filename, Document.file_type, Document.page_count)
                .where(
                    Document.organization_id == ctx.organization_id,
                    Document.workspace_id == ctx.workspace_id,
                    Document.status == DocumentStatus.INDEXED,
                )
                .order_by(Document.filename)
                .limit(50)
            )
        ).all()
    docs = [{"id": str(r.id), "filename": r.filename, "file_type": r.file_type, "pages": r.page_count} for r in rows]
    return {"documents": docs}


async def _save_briefing(args: SaveBriefingArgs, ctx: ToolContext) -> dict[str, Any]:
    """Idempotent per execution: replaying the step after a crash returns the existing briefing."""
    async with SessionFactory() as session:
        session.add(
            Briefing(
                organization_id=ctx.organization_id, workspace_id=ctx.workspace_id, execution_id=ctx.execution_id,
                created_by=ctx.user_id, approved_by=ctx.approved_by, title=args.title, content=args.content,
                citations=args.citations,
            )
        )  # fmt: skip
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            existing = (
                await session.execute(select(Briefing.id).where(Briefing.execution_id == ctx.execution_id))
            ).scalar_one()
            return {"briefing_id": str(existing), "replayed": True}
        created = (
            await session.execute(select(Briefing.id).where(Briefing.execution_id == ctx.execution_id))
        ).scalar_one()
    return {"briefing_id": str(created), "replayed": False}


# ---------------------------------------------------------------- registry


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[Any, ToolContext], Awaitable[dict[str, Any]]]
    requires_approval: bool = False
    llm_callable: bool = True  # may the planner request it? Side-effect tools are fixed graph steps only.


REGISTRY: dict[str, ToolSpec] = {
    t.name: t
    for t in (
        ToolSpec("search_documents", "Search this workspace's documents for passages.", SearchArgs, _search_documents),
        ToolSpec("list_documents", "List this workspace's indexed documents.", NoArgs, _list_documents),
        ToolSpec(
            "save_briefing", "Save an approved briefing to the workspace.", SaveBriefingArgs, _save_briefing,
            requires_approval=True, llm_callable=False,
        ),
    )
}  # fmt: skip


async def call_tool(name: Any, raw_args: Any, ctx: ToolContext, *, from_llm: bool = False) -> dict[str, Any]:
    async def audit(outcome: str, reason: str | None = None) -> None:
        await audit_service.record(
            "agent.tool_call", outcome, actor_id=ctx.user_id, organization_id=ctx.organization_id,
            resource_type="workflow_execution", resource_id=ctx.execution_id,
            details={"tool": str(name)[:60], "reason": reason},
        )  # fmt: skip

    spec = REGISTRY.get(name) if isinstance(name, str) else None
    if spec is None:
        await audit("denied", "unknown_tool")
        raise ToolDenied("Tool is not on the allowlist")
    if from_llm and not spec.llm_callable:
        await audit("denied", "not_llm_callable")
        raise ToolDenied("Tool cannot be requested by the model")
    try:
        args = spec.args_model.model_validate(raw_args if raw_args is not None else {})
    except ValidationError as exc:
        await audit("denied", "invalid_args")
        raise ToolArgsInvalid("Tool arguments failed validation") from exc
    if spec.requires_approval and ctx.approved_by is None:
        await audit("denied", "approval_required")
        raise ToolDenied("This action requires human approval")
    try:
        result = await spec.handler(args, ctx)
    except Exception:
        await audit("failure")
        raise
    await audit("success")
    return result
