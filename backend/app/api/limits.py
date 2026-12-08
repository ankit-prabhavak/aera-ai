"""Route dependencies applying per-user rate limits and LLM quotas.

Usage: `@router.post(..., dependencies=[Depends(limit("chat", llm=True))])`.
Runs after authentication and workspace membership (both are dependencies of this one), so
anonymous traffic is never counted against a user and non-members get the usual 404."""

from collections.abc import Callable, Coroutine
from math import ceil
from typing import Annotated, Any

from fastapi import Depends, Request

from app.api.deps import SessionDep, WorkspaceContext, client_ip, get_workspace_context
from app.core.config import Settings, get_settings
from app.core.errors import TooManyRequests
from app.core.rate_limiter import parse_rate, rate_limiter
from app.services import audit_service
from app.services.quota import enforce_llm_quota

_SETTING = {
    "chat": "user_rate_limit_chat",
    "search": "user_rate_limit_search",
    "analysis": "user_rate_limit_analysis",
    "workflow": "user_rate_limit_workflow",
    "upload": "user_rate_limit_upload",
}


def limit(bucket: str, *, llm: bool = False) -> Callable[..., Coroutine[Any, Any, None]]:
    async def dependency(
        ctx: Annotated[WorkspaceContext, Depends(get_workspace_context)],
        session: SessionDep,
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> None:
        retry = await rate_limiter.hit(f"u:{ctx.user.id}:{bucket}", getattr(settings, _SETTING[bucket]))
        if retry is not None:
            await audit_service.record(
                "rate_limit.exceeded", "denied", actor_id=ctx.user.id, organization_id=ctx.organization_id,
                resource_type="workspace", resource_id=ctx.workspace.id, ip_address=ctx.ip, details={"bucket": bucket},
            )  # fmt: skip
            raise TooManyRequests(
                "Too many requests. Please slow down and try again shortly.",
                headers={"Retry-After": str(max(ceil(retry), 1))},
            )
        if llm:
            await enforce_llm_quota(session, ctx.user.id, ctx.organization_id, settings)

    return dependency


def ip_limit(scope: str) -> Callable[..., Coroutine[Any, Any, None]]:
    """Per-client-IP limit for unauthenticated routes (login, register, password reset, invitations).

    The rate comes from AUTH_RATE_LIMIT. Behind a proxy run uvicorn with --proxy-headers so the real client IP is
    used."""

    async def dependency(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> None:
        limit_count, window = parse_rate(settings.auth_rate_limit)
        retry = await rate_limiter.hit(f"ip:{client_ip(request) or 'unknown'}:{scope}", limit_count, window)
        if retry is not None:
            raise TooManyRequests(
                "Too many requests. Please try again later.", headers={"Retry-After": str(max(ceil(retry), 1))}
            )

    return dependency
