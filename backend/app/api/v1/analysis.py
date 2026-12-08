import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.api.limits import limit
from app.api.v1.chat import DepsDep
from app.schemas.analysis import (
    AnalysisListItem,
    AnalysisOut,
    CompareRequest,
    ExtractRequest,
    ReportRequest,
    SummarizeRequest,
)  # fmt: skip
from app.schemas.common import Page
from app.security.permissions import Permission
from app.services import analysis_service as svc

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["analysis"])
Querier = Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))]


@router.post(
    "/analyses/summarize",
    response_model=AnalysisOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit("analysis", llm=True))],
)
async def summarize(body: SummarizeRequest, ctx: Querier, session: SessionDep, deps: DepsDep):
    return await svc.summarize(session, ctx, body.document_id, body.focus, deps)


@router.post(
    "/analyses/compare",
    response_model=AnalysisOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit("analysis", llm=True))],
)
async def compare(body: CompareRequest, ctx: Querier, session: SessionDep, deps: DepsDep):
    return await svc.compare(session, ctx, body.document_ids, body.focus, deps)


@router.post(
    "/analyses/extract",
    response_model=AnalysisOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit("analysis", llm=True))],
)
async def extract(body: ExtractRequest, ctx: Querier, session: SessionDep, deps: DepsDep):
    return await svc.extract(session, ctx, body.document_id, body.fields, deps)


@router.post("/reports", response_model=AnalysisOut, status_code=status.HTTP_201_CREATED)
async def create_report(body: ReportRequest, ctx: Querier, session: SessionDep):
    return await svc.create_report(session, ctx, body.title, body.analysis_ids)


@router.get("/analyses", response_model=Page[AnalysisListItem])
async def list_analyses(
    ctx: Querier,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await svc.list_runs(session, ctx, limit, offset)
    return Page(items=[AnalysisListItem.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/analyses/{analysis_id}", response_model=AnalysisOut)
async def get_analysis(analysis_id: uuid.UUID, ctx: Querier, session: SessionDep):
    return await svc.get(session, ctx, analysis_id)


@router.delete("/analyses/{analysis_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_analysis(analysis_id: uuid.UUID, ctx: Querier, session: SessionDep):
    await svc.delete(session, ctx, analysis_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/analyses/{analysis_id}/export")
async def export_analysis(
    analysis_id: uuid.UUID, ctx: Querier, session: SessionDep, format: Literal["md", "docx"] = "md"
):
    data, mime, filename = await svc.export(session, ctx, analysis_id, format)
    return Response(
        content=data, media_type=mime,
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Content-Type-Options": "nosniff"},
    )  # fmt: skip
