"""Workspace and membership business logic. All access decisions use WorkspaceContext."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext
from app.core.config import get_settings
from app.core.errors import BadRequest, Conflict, Forbidden, NotFound
from app.models import (
    MfaRecoveryCode,
    Organization,
    OrganizationMember,
    RefreshToken,
    Role,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.common import Page
from app.schemas.workspace import MemberOut, SecurityPolicyOut, WorkspaceCreate, WorkspaceOut
from app.services import audit_service

_ORG_ADMIN_ROLES = {Role.OWNER, Role.ADMIN}


async def list_workspaces(session: AsyncSession, user: User, limit: int, offset: int) -> Page[WorkspaceOut]:
    base = (
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
    )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await session.execute(base.order_by(Workspace.created_at).limit(limit).offset(offset))).all()
    items = [
        WorkspaceOut(
            id=ws.id,
            organization_id=ws.organization_id,
            name=ws.name,
            description=ws.description,
            created_at=ws.created_at,
            my_role=role,
        )
        for ws, role in rows
    ]
    return Page(items=items, total=total, limit=limit, offset=offset)


async def create_workspace(
    session: AsyncSession, user: User, data: WorkspaceCreate, ip: str | None
) -> WorkspaceOut:
    memberships = (
        await session.execute(select(OrganizationMember).where(OrganizationMember.user_id == user.id))
    ).scalars().all()
    if data.organization_id is not None:
        membership = next((m for m in memberships if m.organization_id == data.organization_id), None)
        if membership is None:
            raise NotFound("Organization not found")
    elif len(memberships) == 1:
        membership = memberships[0]
    else:
        raise BadRequest("organization_id is required when you belong to multiple organizations")

    if membership.role not in _ORG_ADMIN_ROLES:
        await audit_service.record(
            "workspace.create",
            "denied",
            actor_id=user.id,
            organization_id=membership.organization_id,
            ip_address=ip,
        )
        raise Forbidden("Only organization owners and admins can create workspaces")

    workspace = Workspace(
        organization_id=membership.organization_id,
        name=data.name.strip(),
        description=data.description,
        created_by=user.id,
    )
    session.add(workspace)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER))
    await session.commit()
    await audit_service.record(
        "workspace.create",
        "success",
        actor_id=user.id,
        organization_id=workspace.organization_id,
        resource_type="workspace",
        resource_id=workspace.id,
        ip_address=ip,
    )
    return WorkspaceOut(
        id=workspace.id,
        organization_id=workspace.organization_id,
        name=workspace.name,
        description=workspace.description,
        created_at=workspace.created_at,
        my_role=Role.OWNER,
    )


def workspace_out(ctx: WorkspaceContext) -> WorkspaceOut:
    ws = ctx.workspace
    return WorkspaceOut(
        id=ws.id,
        organization_id=ws.organization_id,
        name=ws.name,
        description=ws.description,
        created_at=ws.created_at,
        my_role=ctx.role,
        require_mfa=ctx.require_mfa,
    )


async def list_members(session: AsyncSession, ctx: WorkspaceContext, limit: int, offset: int) -> Page[MemberOut]:
    base = (
        select(User, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == ctx.workspace.id)
    )
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (await session.execute(base.order_by(User.email).limit(limit).offset(offset))).all()
    reveal = ctx.role == Role.OWNER
    items = [
        MemberOut(
            user_id=u.id,
            email=u.email,
            full_name=u.full_name,
            role=r,
            mfa_enabled=(u.mfa_enabled_at is not None) if reveal else None,
        )
        for u, r in rows
    ]
    return Page(items=items, total=total, limit=limit, offset=offset)


def _assert_can_assign(ctx: WorkspaceContext, role: Role) -> None:
    if role == Role.OWNER and ctx.role != Role.OWNER:
        raise Forbidden("Only an owner can grant the owner role")


async def _get_member(session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID) -> WorkspaceMember:
    member = (
        await session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise NotFound("Member not found")
    return member


async def _owner_count(session: AsyncSession, ctx: WorkspaceContext) -> int:
    return (
        await session.execute(
            select(func.count())
            .select_from(WorkspaceMember)
            .where(WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.role == Role.OWNER)
        )
    ).scalar_one()


async def add_member(session: AsyncSession, ctx: WorkspaceContext, email: str, role: Role) -> MemberOut:
    _assert_can_assign(ctx, role)
    user = (await session.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
    if user is None or not user.is_active:
        raise NotFound("No registered user with that email")
    if get_settings().email_backend != "disabled" and user.email_verified_at is None:
        # An unverified account may belong to someone who merely registered with this address first.
        raise Conflict("That account's email is not verified yet. Send an invitation by email instead.")

    existing = (
        await session.execute(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == ctx.workspace.id, WorkspaceMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise Conflict("User is already a member of this workspace")

    in_org = (
        await session.execute(
            select(OrganizationMember).where(
                OrganizationMember.organization_id == ctx.organization_id, OrganizationMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if in_org is None:
        session.add(OrganizationMember(organization_id=ctx.organization_id, user_id=user.id, role=Role.MEMBER))
    session.add(WorkspaceMember(workspace_id=ctx.workspace.id, user_id=user.id, role=role))
    await session.commit()
    await audit_service.record(
        "member.add",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="workspace",
        resource_id=ctx.workspace.id,
        ip_address=ctx.ip,
        details={"target_user_id": str(user.id), "role": role.value},
    )
    return MemberOut(user_id=user.id, email=user.email, full_name=user.full_name, role=role)


async def update_member_role(
    session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID, role: Role
) -> MemberOut:
    member = await _get_member(session, ctx, user_id)
    if member.role == Role.OWNER and ctx.role != Role.OWNER:
        raise Forbidden("Only an owner can change an owner's role")
    _assert_can_assign(ctx, role)
    if member.role == Role.OWNER and role != Role.OWNER and await _owner_count(session, ctx) <= 1:
        raise Conflict("A workspace must keep at least one owner")

    previous = member.role
    member.role = role
    await session.commit()
    user = await session.get(User, user_id)
    if user is None:  # cannot happen while the FK holds; fail loudly rather than assert
        raise NotFound("Member not found")
    await audit_service.record(
        "member.role_change",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="workspace",
        resource_id=ctx.workspace.id,
        ip_address=ctx.ip,
        details={"target_user_id": str(user_id), "from": previous.value, "to": role.value},
    )
    return MemberOut(user_id=user.id, email=user.email, full_name=user.full_name, role=role)


async def remove_member(session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID) -> None:
    member = await _get_member(session, ctx, user_id)
    if member.role == Role.OWNER:
        if ctx.role != Role.OWNER:
            raise Forbidden("Only an owner can remove an owner")
        if await _owner_count(session, ctx) <= 1:
            raise Conflict("A workspace must keep at least one owner")
    await session.delete(member)
    await session.commit()
    await audit_service.record(
        "member.remove",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="workspace",
        resource_id=ctx.workspace.id,
        ip_address=ctx.ip,
        details={"target_user_id": str(user_id)},
    )


async def reset_member_mfa(session: AsyncSession, ctx: WorkspaceContext, user_id: uuid.UUID) -> None:
    """Owner-only recovery for a member who lost their authenticator and recovery codes.

    Accounts are global, so this is allowed only when every organization the member belongs to is this one;
    otherwise an owner here could weaken a second factor protecting the member's access elsewhere. The member's
    sessions are revoked and the reset is audited. Their password still protects the account.
    """
    if ctx.role != Role.OWNER:
        raise Forbidden("Only an owner can reset a member's two-factor authentication")
    if user_id == ctx.user.id:
        raise BadRequest("Turn off your own two-factor authentication from your account settings")
    await _get_member(session, ctx, user_id)  # must belong to this workspace (404 otherwise)
    user = await session.get(User, user_id)
    if user is None or user.mfa_enabled_at is None:
        raise Conflict("That member does not have two-factor authentication enabled")
    other_orgs = (
        await session.execute(
            select(func.count())
            .select_from(OrganizationMember)
            .where(OrganizationMember.user_id == user_id, OrganizationMember.organization_id != ctx.organization_id)
        )
    ).scalar_one()
    if other_orgs:
        raise Conflict("That account also belongs to other organizations, so it must recover with its own codes")

    now = datetime.now(UTC)
    user.mfa_secret_enc = None
    user.mfa_enabled_at = None
    user.mfa_last_step = None
    await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()
    await audit_service.record(
        "member.mfa_reset",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="workspace",
        resource_id=ctx.workspace.id,
        ip_address=ctx.ip,
        details={"target_user_id": str(user_id)},
    )


async def set_security_policy(
    session: AsyncSession, ctx: WorkspaceContext, require_mfa: bool
) -> SecurityPolicyOut:
    """Owner-only. Enforcing needs the owner's own MFA first, so the policy can never lock out its author."""
    if ctx.role != Role.OWNER:
        raise Forbidden("Only an owner can change the organization's security policy")
    if require_mfa and ctx.user.mfa_enabled_at is None:
        raise Conflict("Turn on your own two-factor authentication before requiring it for the organization")
    org = await session.get(Organization, ctx.organization_id)
    if org is None:  # pragma: no cover - the workspace exists, so its organization does
        raise NotFound("Organization not found")
    changed = org.require_mfa != require_mfa
    org.require_mfa = require_mfa
    await session.commit()
    if changed:
        await audit_service.record(
            "organization.require_mfa",
            "enabled" if require_mfa else "disabled",
            actor_id=ctx.user.id,
            organization_id=ctx.organization_id,
            resource_type="organization",
            resource_id=ctx.organization_id,
            ip_address=ctx.ip,
        )
    return SecurityPolicyOut(
        require_mfa=require_mfa,
        members_without_mfa=await count_members_without_mfa(session, ctx.organization_id) if require_mfa else 0,
    )


async def count_members_without_mfa(session: AsyncSession, organization_id: uuid.UUID) -> int:
    return (
        await session.execute(
            select(func.count())
            .select_from(OrganizationMember)
            .join(User, User.id == OrganizationMember.user_id)
            .where(OrganizationMember.organization_id == organization_id, User.mfa_enabled_at.is_(None))
        )
    ).scalar_one()
