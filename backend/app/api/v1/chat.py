import json
import uuid
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.api.limits import limit
from app.core.config import Settings, get_settings
from app.llm.factory import get_llm
from app.llm.router import LLMRouter
from app.rag.embeddings import Embedder, get_embedder
from app.rag.rerank import Reranker, build_reranker
from app.schemas.chat import (
    ChatRequest,
    ConversationDetail,
    ConversationOut,
    FeedbackIn,
    MessageOut,
    SearchRequest,
    SearchResponse,
)
from app.schemas.common import Page
from app.security.permissions import Permission
from app.services import chat_service
from app.services.chat_service import ChatDeps

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["assistant"])


@lru_cache
def _reranker(model: str | None) -> Reranker | None:
    return build_reranker(model)


def get_reranker(settings: Annotated[Settings, Depends(get_settings)]) -> Reranker | None:
    return _reranker(settings.reranker_model)


def get_chat_deps(
    settings: Annotated[Settings, Depends(get_settings)],
    llm: Annotated[LLMRouter | None, Depends(get_llm)],
    embedder: Annotated[Embedder, Depends(get_embedder)],
    reranker: Annotated[Reranker | None, Depends(get_reranker)],
) -> ChatDeps:
    return ChatDeps(llm=llm, embedder=embedder, reranker=reranker, settings=settings)


DepsDep = Annotated[ChatDeps, Depends(get_chat_deps)]


def _sse(event: dict) -> bytes:
    return f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n".encode()


@router.post("/chat", dependencies=[Depends(limit("chat", llm=True))])
async def chat(
    body: ChatRequest,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))],
    session: SessionDep,
    deps: DepsDep,
):
    """Streams the answer as Server-Sent Events: start, status*, token*, done (carries the final
    verified answer and citations; clients should replace streamed text with `done.answer`)."""
    conversation_id = await chat_service.start_conversation(session, ctx, body.conversation_id, body.question)
    await session.commit()  # the conversation must exist before the stream (which uses its own sessions) begins

    async def events() -> AsyncIterator[bytes]:
        try:
            async for event in chat_service.run_chat(ctx, conversation_id, body.question, body.document_ids, deps):
                yield _sse(event)
        except Exception:  # noqa: BLE001 - after headers are sent the only channel is an error event
            import logging

            logging.getLogger("aera.chat").exception("Chat stream failed")
            yield _sse({"type": "error", "code": "internal_error", "message": "Something went wrong answering that."})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/search", response_model=SearchResponse, dependencies=[Depends(limit("search"))])
async def search(
    body: SearchRequest,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.SEARCH))],
    deps: DepsDep,
):
    return await chat_service.search(ctx, body.query, body.document_ids, body.limit, deps)


@router.get("/conversations", response_model=Page[ConversationOut])
async def list_conversations(
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))],
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await chat_service.list_conversations(session, ctx, limit, offset)
    return Page(items=[ConversationOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(
    conversation_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))],
    session: SessionDep,
):
    convo = await chat_service.get_conversation(session, ctx, conversation_id)
    messages = await chat_service.conversation_messages(session, convo)
    return ConversationDetail(
        **ConversationOut.model_validate(convo).model_dump(),
        messages=[MessageOut.model_validate(m) for m in messages],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))],
    session: SessionDep,
):
    await chat_service.delete_conversation(session, ctx, conversation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def message_feedback(
    message_id: uuid.UUID,
    body: FeedbackIn,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))],
    session: SessionDep,
):
    await chat_service.submit_feedback(session, ctx, message_id, body.rating, body.comment)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
