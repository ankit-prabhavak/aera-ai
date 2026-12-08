"""Authentication and authorization dependencies.

Every workspace-scoped route depends on `require_permission(...)`, which resolves a
WorkspaceContext. Services receive the context, never a bare workspace id, so a query
cannot be issued without a verified tenant scope.
"""

import hmac
import ipaddress
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session
from app.core.errors import Forbidden, MfaRequired, NotFound, Unauthorized
from app.core.security import decode_access_token
from app.models import Organization, Role, User, Workspace, WorkspaceMember
from app.security.permissions import Permission, has_permission
from app.services import audit_service

_bearer = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


def client_ip(request: Request) -> str | None:
    """The caller's IP. X-Forwarded-For is honoured only for the configured number of trusted proxies, counted
    from the right (each proxy appends the address it saw), so entries a client prepends are never used."""
    peer = request.client.host if request.client else None
    settings = get_settings()
    secret = settings.bff_shared_secret
    claimed = request.headers.get("x-client-ip")
    supplied = request.headers.get("x-bff-secret")
    if secret and claimed and supplied and hmac.compare_digest(supplied, secret.get_secret_value()):
        try:
            return str(ipaddress.ip_address(claimed.strip()))  # vouched for by our own frontend server
        except ValueError:
            pass
    hops = settings.trusted_proxy_count
    if hops == 0:
        return peer
    parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if len(parts) < hops:
        return peer  # header missing or shorter than the proxy chain: do not guess
    candidate = parts[-hops]
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return peer


async def get_current_user(
    session: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if credentials is None:
        raise Unauthorized("Not authenticated")
    user_id = decode_access_token(credentials.credentials)
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Invalid or expired token")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


@dataclass(frozen=True)
class WorkspaceContext:
    user: User
    workspace: Workspace
    role: Role
    ip: str | None
    require_mfa: bool = False

    @property
    def organization_id(self) -> uuid.UUID:
        return self.workspace.organization_id


async def get_workspace_context(
    workspace_id: uuid.UUID, user: CurrentUser, session: SessionDep, request: Request
) -> WorkspaceContext:
    row = (
        await session.execute(
            select(Workspace, WorkspaceMember.role, Organization.require_mfa)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .join(Organization, Organization.id == Workspace.organization_id)
            .where(Workspace.id == workspace_id, WorkspaceMember.user_id == user.id)
        )
    ).one_or_none()
    if row is None:
        # Non-members get 404, never 403, so workspace existence is not disclosed.
        await audit_service.record(
            "workspace.access",
            "denied",
            actor_id=user.id,
            resource_type="workspace",
            resource_id=workspace_id,
            ip_address=client_ip(request),
        )
        raise NotFound("Workspace not found")
    workspace, role, require_mfa = row
    if require_mfa and user.mfa_enabled_at is None:
        # Checked here, the single entry point to every workspace-scoped route, so no route can forget it.
        await audit_service.record(
            "workspace.access",
            "denied",
            actor_id=user.id,
            organization_id=workspace.organization_id,
            resource_type="workspace",
            resource_id=workspace_id,
            ip_address=client_ip(request),
            details={"reason": "mfa_required"},
        )
        raise MfaRequired("This organization requires two-factor authentication. Enable it in your account settings.")
    return WorkspaceContext(user=user, workspace=workspace, role=role, ip=client_ip(request), require_mfa=require_mfa)


def require_permission(
    permission: Permission,
) -> Callable[..., Coroutine[Any, Any, WorkspaceContext]]:
    async def dependency(ctx: Annotated[WorkspaceContext, Depends(get_workspace_context)]) -> WorkspaceContext:
        if not has_permission(ctx.role, permission):
            await audit_service.record(
                "authorization.denied",
                "denied",
                actor_id=ctx.user.id,
                organization_id=ctx.organization_id,
                resource_type="workspace",
                resource_id=ctx.workspace.id,
                ip_address=ctx.ip,
                details={"permission": permission.value, "role": ctx.role.value},
            )
            raise Forbidden("You do not have permission to perform this action")
        return ctx

    return dependency
