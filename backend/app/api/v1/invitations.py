import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, SessionDep, WorkspaceContext, client_ip, require_permission
from app.api.limits import ip_limit
from app.email.sender import EmailSender, get_email_sender
from app.schemas.common import Page
from app.schemas.invitation import (
    AcceptedInvitation,
    InvitationAccept,
    InvitationCreate,
    InvitationOut,
    InvitationPreview,
)
from app.security.permissions import Permission
from app.services import invitation_service

workspace_router = APIRouter(prefix="/workspaces/{workspace_id}/invitations", tags=["invitations"])
public_router = APIRouter(prefix="/invitations", tags=["invitations"])

Manage = Annotated[WorkspaceContext, Depends(require_permission(Permission.MANAGE_MEMBERS))]


@workspace_router.post("", response_model=InvitationOut, status_code=status.HTTP_201_CREATED)
async def create_invitation(
    body: InvitationCreate,
    ctx: Manage,
    session: SessionDep,
    sender: Annotated[EmailSender, Depends(get_email_sender)],
):
    return await invitation_service.create(session, ctx, sender, body.email, body.role)


@workspace_router.get("", response_model=Page[InvitationOut])
async def list_invitations(
    ctx: Manage,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await invitation_service.list_pending(session, ctx, limit, offset)


@workspace_router.delete("/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_invitation(invitation_id: uuid.UUID, ctx: Manage, session: SessionDep) -> Response:
    await invitation_service.revoke(session, ctx, invitation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@public_router.post(
    "/preview", response_model=InvitationPreview, dependencies=[Depends(ip_limit("invitation_preview"))]
)
async def preview_invitation(request: Request, body: InvitationAccept, session: SessionDep) -> InvitationPreview:
    """Lets the accept page show who invited you and to what, before you sign in. Needs the emailed token."""
    return await invitation_service.preview(session, body.token)


@public_router.post("/accept", response_model=AcceptedInvitation, dependencies=[Depends(ip_limit("invitation_accept"))])
async def accept_invitation(
    request: Request, body: InvitationAccept, user: CurrentUser, session: SessionDep
) -> AcceptedInvitation:
    return await invitation_service.accept(session, user, body.token, client_ip(request))
