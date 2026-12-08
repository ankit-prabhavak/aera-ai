import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.api.limits import limit
from app.api.v1.chat import DepsDep
from app.models import ExecutionStatus
from app.schemas.common import Page
from app.schemas.workflow import BriefingOut, Decision, ExecutionOut, StartWorkflow
from app.security.permissions import Permission
from app.services import workflow_service

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["workflows"])

Querier = Annotated[WorkspaceContext, Depends(require_permission(Permission.QUERY))]
Approver = Annotated[WorkspaceContext, Depends(require_permission(Permission.APPROVE_ACTIONS))]
Viewer = Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_DOCUMENTS))]


@router.post(
    "/workflows",
    response_model=ExecutionOut,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit("workflow", llm=True))],
)
async def start_workflow(body: StartWorkflow, ctx: Querier, session: SessionDep, deps: DepsDep):
    """Starts the run in the background. Poll GET /workflows/{id}; it pauses at `awaiting_approval`."""
    return ExecutionOut.model_validate(await workflow_service.start(session, ctx, body.goal, deps))


@router.get("/workflows", response_model=Page[ExecutionOut])
async def list_workflows(
    ctx: Querier,
    session: SessionDep,
    status_filter: Annotated[ExecutionStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await workflow_service.list_executions(session, ctx, status=status_filter, limit=limit, offset=offset)
    return Page(items=[ExecutionOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/workflows/{execution_id}", response_model=ExecutionOut)
async def get_workflow(execution_id: uuid.UUID, ctx: Querier, session: SessionDep):
    return ExecutionOut.model_validate(await workflow_service.get(session, ctx, execution_id))


@router.post("/workflows/{execution_id}/decision", status_code=status.HTTP_202_ACCEPTED)
async def decide_workflow(execution_id: uuid.UUID, body: Decision, ctx: Approver, session: SessionDep, deps: DepsDep):
    await workflow_service.decide(session, ctx, execution_id, body.approve, body.note, deps)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.post("/workflows/{execution_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_workflow(execution_id: uuid.UUID, ctx: Querier, session: SessionDep, deps: DepsDep):
    await workflow_service.retry(session, ctx, execution_id, deps)
    return Response(status_code=status.HTTP_202_ACCEPTED)


@router.get("/briefings", response_model=Page[BriefingOut])
async def list_briefings(
    ctx: Viewer,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    rows, total = await workflow_service.list_briefings(session, ctx, limit, offset)
    return Page(items=[BriefingOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/briefings/{briefing_id}", response_model=BriefingOut)
async def get_briefing(briefing_id: uuid.UUID, ctx: Viewer, session: SessionDep):
    return BriefingOut.model_validate(await workflow_service.get_briefing(session, ctx, briefing_id))
