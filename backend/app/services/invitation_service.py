"""Email invitations to a workspace.

The emailed token is random, single-use, expires, and only its SHA-256 is stored. Accepting requires the
signed-in user's email to equal the invited address, so a forwarded link cannot be used by someone else.
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext
from app.core import security
from app.core.config import get_settings
from app.core.errors import BadRequest, Conflict, Forbidden, NotFound, ServiceUnavailable
from app.email import templates
from app.email.sender import EmailError, EmailSender
from app.models import (
    Invitation,
    Organization,
    OrganizationMember,
    Role,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.common import Page
from app.schemas.invitation import AcceptedInvitation, InvitationOut, InvitationPreview
from app.services import audit_service
from app.services.workspace_service import _assert_can_assign


def _pending(now: datetime):
    return (Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None), Invitation.expires_at > now)


async def create(
    session: AsyncSession, ctx: WorkspaceContext, sender: EmailSender, email: str, role: Role
) -> InvitationOut:
    if not sender.enabled:
        raise ServiceUnavailable("Email is not configured on this server, so invitations cannot be sent")
    _assert_can_assign(ctx, role)
    settings = get_settings()
    email = email.lower()
    now = datetime.now(UTC)

    already = (
        await session.execute(
            select(WorkspaceMember.id)
            .join(User, User.id == WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id == ctx.workspace.id, User.email == email)
        )
    ).first()
    if already:
        raise Conflict("That person is already a member of this workspace")

    # A new invitation replaces any pending one for the same address: only the newest link works.
    await session.execute(
        update(Invitation)
        .where(Invitation.workspace_id == ctx.workspace.id, Invitation.email == email, *_pending(now))
        .values(revoked_at=now)
    )
    raw = secrets.token_urlsafe(32)
    invitation = Invitation(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace.id,
        invited_by=ctx.user.id,
        email=email,
        role=role,
        token_hash=security.hash_token(raw),
        expires_at=now + timedelta(days=settings.invitation_days),
    )
    session.add(invitation)
    await session.commit()

    org = await session.get(Organization, ctx.organization_id)
    link = f"{settings.app_base_url.rstrip('/')}/invitations/accept?token={raw}"
    message = templates.invitation(
        email, link, ctx.user.full_name, org.name if org else "your team", role.value, settings.invitation_days
    )
    try:
        await sender.send(message)
    except EmailError as exc:
        # Do not leave a live link nobody received.
        await session.execute(update(Invitation).where(Invitation.id == invitation.id).values(revoked_at=now))
        await session.commit()
        await audit_service.record(
            "member.invite", "failure", actor_id=ctx.user.id, organization_id=ctx.organization_id, ip_address=ctx.ip
        )
        raise ServiceUnavailable("The invitation email could not be sent. Please try again shortly") from exc

    await audit_service.record(
        "member.invite",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="workspace",
        resource_id=ctx.workspace.id,
        ip_address=ctx.ip,
        details={"role": role.value},  # the invited address is personal data and stays out of the audit log
    )
    return InvitationOut.model_validate(invitation)


async def list_pending(session: AsyncSession, ctx: WorkspaceContext, limit: int, offset: int) -> Page[InvitationOut]:
    now = datetime.now(UTC)
    where = (
        Invitation.workspace_id == ctx.workspace.id,
        Invitation.organization_id == ctx.organization_id,
        *_pending(now),
    )
    total = (await session.execute(select(func.count()).select_from(Invitation).where(*where))).scalar_one()
    rows = (
        await session.execute(
            select(Invitation).where(*where).order_by(Invitation.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars()
    return Page(items=[InvitationOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


async def revoke(session: AsyncSession, ctx: WorkspaceContext, invitation_id: uuid.UUID) -> None:
    now = datetime.now(UTC)
    result = await session.execute(
        update(Invitation)
        .where(
            Invitation.id == invitation_id,
            Invitation.workspace_id == ctx.workspace.id,
            Invitation.organization_id == ctx.organization_id,
            *_pending(now),
        )
        .values(revoked_at=now)
    )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise NotFound("Invitation not found")
    await session.commit()
    await audit_service.record(
        "member.invite_revoke",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="invitation",
        resource_id=invitation_id,
        ip_address=ctx.ip,
    )


async def _by_token(session: AsyncSession, raw: str, *, lock: bool) -> Invitation:
    query = select(Invitation).where(Invitation.token_hash == security.hash_token(raw), *_pending(datetime.now(UTC)))
    if lock:
        query = query.with_for_update()
    invitation = (await session.execute(query)).scalar_one_or_none()
    if invitation is None:
        raise BadRequest("Invalid or expired invitation")
    return invitation


async def preview(session: AsyncSession, raw: str) -> InvitationPreview:
    inv = await _by_token(session, raw, lock=False)
    org = await session.get(Organization, inv.organization_id)
    workspace = await session.get(Workspace, inv.workspace_id)
    inviter = await session.get(User, inv.invited_by)
    if org is None or workspace is None or inviter is None:
        raise BadRequest("Invalid or expired invitation")
    return InvitationPreview(
        organization_name=org.name,
        workspace_name=workspace.name,
        inviter_name=inviter.full_name,
        email=inv.email,
        role=inv.role,
    )


async def accept(session: AsyncSession, user: User, raw: str, ip: str | None) -> AcceptedInvitation:
    inv = await _by_token(session, raw, lock=True)
    if inv.email != user.email.lower():
        await audit_service.record(
            "member.invite_accept", "denied", actor_id=user.id, organization_id=inv.organization_id, ip_address=ip
        )
        raise Forbidden("This invitation was sent to a different email address. Sign in with the invited address.")

    in_workspace = (
        await session.execute(
            select(WorkspaceMember.id).where(
                WorkspaceMember.workspace_id == inv.workspace_id, WorkspaceMember.user_id == user.id
            )
        )
    ).first()
    in_org = (
        await session.execute(
            select(OrganizationMember.id).where(
                OrganizationMember.organization_id == inv.organization_id, OrganizationMember.user_id == user.id
            )
        )
    ).first()
    if not in_org:
        session.add(OrganizationMember(organization_id=inv.organization_id, user_id=user.id, role=Role.MEMBER))
    if not in_workspace:
        session.add(WorkspaceMember(workspace_id=inv.workspace_id, user_id=user.id, role=inv.role))
    inv.accepted_at = datetime.now(UTC)
    if user.email_verified_at is None:
        user.email_verified_at = inv.accepted_at  # the invitation (matching address) was delivered to this inbox
    workspace_id = inv.workspace_id
    organization_id = inv.organization_id
    await session.commit()
    await audit_service.record(
        "member.invite_accept",
        "success",
        actor_id=user.id,
        organization_id=organization_id,
        resource_type="workspace",
        resource_id=workspace_id,
        ip_address=ip,
    )
    return AcceptedInvitation(workspace_id=workspace_id)
