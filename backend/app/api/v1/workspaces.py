import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, SessionDep, WorkspaceContext, client_ip, require_permission
from app.schemas.common import Page
from app.schemas.workspace import (
    MemberAdd,
    MemberOut,
    MemberUpdate,
    SecurityPolicyOut,
    SecurityPolicyUpdate,
    WorkspaceCreate,
    WorkspaceOut,
)
from app.security.permissions import Permission
from app.services import workspace_service

router = APIRouter(prefix="/workspaces", tags=["workspaces"])

Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


@router.get("", response_model=Page[WorkspaceOut])
async def list_workspaces(user: CurrentUser, session: SessionDep, limit: Limit = 20, offset: Offset = 0):
    return await workspace_service.list_workspaces(session, user, limit, offset)


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(body: WorkspaceCreate, user: CurrentUser, session: SessionDep, request: Request):
    return await workspace_service.create_workspace(session, user, body, client_ip(request))


@router.get("/{workspace_id}", response_model=WorkspaceOut)
async def get_workspace(ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_WORKSPACE))]):
    return workspace_service.workspace_out(ctx)


@router.get("/{workspace_id}/members", response_model=Page[MemberOut])
async def list_members(
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_MEMBERS))],
    session: SessionDep,
    limit: Limit = 50,
    offset: Offset = 0,
):
    return await workspace_service.list_members(session, ctx, limit, offset)


@router.post("/{workspace_id}/members", response_model=MemberOut, status_code=status.HTTP_201_CREATED)
async def add_member(
    body: MemberAdd,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))],
    session: SessionDep,
):
    return await workspace_service.add_member(session, ctx, body.email, body.role)


@router.patch("/{workspace_id}/members/{user_id}", response_model=MemberOut)
async def update_member(
    user_id: uuid.UUID,
    body: MemberUpdate,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))],
    session: SessionDep,
):
    return await workspace_service.update_member_role(session, ctx, user_id, body.role)


@router.delete("/{workspace_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    user_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))],
    session: SessionDep,
):
    await workspace_service.remove_member(session, ctx, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{workspace_id}/members/{user_id}/mfa-reset", status_code=status.HTTP_204_NO_CONTENT)
async def reset_member_mfa(
    user_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))],
    session: SessionDep,
):
    await workspace_service.reset_member_mfa(session, ctx, user_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{workspace_id}/security", response_model=SecurityPolicyOut)
async def set_security_policy(
    body: SecurityPolicyUpdate,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))],
    session: SessionDep,
):
    return await workspace_service.set_security_policy(session, ctx, body.require_mfa)
