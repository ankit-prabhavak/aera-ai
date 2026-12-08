from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.core.config import Settings, get_settings
from app.schemas.analytics import AnalyticsOut
from app.security.permissions import Permission
from app.services import analytics_service

router = APIRouter(prefix="/workspaces/{workspace_id}/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsOut)
async def workspace_analytics(
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_ANALYTICS))],
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
    days: Annotated[int, Query(ge=1, le=90)] = 30,
):
    """Usage, answer quality, latency, tokens, feedback, documents and workflow outcomes for this
    workspace. Aggregates only: no questions, answers or document text."""
    return await analytics_service.build(session, ctx, days, settings)
