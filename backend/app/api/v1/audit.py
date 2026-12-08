from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.core.errors import Forbidden
from app.models import AuditLog, OrganizationMember, Role
from app.schemas.audit import AuditEntry
from app.schemas.common import Page
from app.security.permissions import Permission

router = APIRouter(prefix="/workspaces/{workspace_id}/audit", tags=["audit"])


@router.get("", response_model=Page[AuditEntry])
async def list_audit(
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_ANALYTICS))],
    session: SessionDep,
    action: Annotated[str | None, Query(max_length=100)] = None,
    outcome: Annotated[str | None, Query(pattern="^(success|denied|failure)$")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Organization-wide audit trail, newest first. The trail is not split per workspace, so this is
    limited to organization owners/admins (a workspace admin alone is not enough)."""
    org_role = (
        await session.execute(
            select(OrganizationMember.role).where(
                OrganizationMember.organization_id == ctx.organization_id, OrganizationMember.user_id == ctx.user.id
            )
        )
    ).scalar_one_or_none()
    if org_role not in (Role.OWNER, Role.ADMIN):
        raise Forbidden("Only organization owners and admins can view the audit trail")
    conds = [AuditLog.organization_id == ctx.organization_id]
    if action:
        conds.append(AuditLog.action == action)
    if outcome:
        conds.append(AuditLog.outcome == outcome)
    total = (await session.execute(select(func.count()).select_from(AuditLog).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(AuditLog)
                .where(*conds)
                .order_by(AuditLog.created_at.desc(), AuditLog.id)
                .limit(limit)
                .offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return Page(items=[AuditEntry.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)
