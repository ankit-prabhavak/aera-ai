"""LLM token quotas, computed from the model_usage ledger (rolling 24 hours).

Counts estimated usage too, so a provider that omits token counts cannot bypass the limit. The check
runs before a request starts; one in-flight request can overshoot slightly, which is acceptable for a
cost guard (it is not a billing system)."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import QuotaExceeded
from app.models import ModelUsage


async def _used(session: AsyncSession, *conds) -> int:  # type: ignore[no-untyped-def]
    since = datetime.now(UTC) - timedelta(hours=24)
    total = (
        await session.execute(
            select(func.coalesce(func.sum(ModelUsage.prompt_tokens + ModelUsage.completion_tokens), 0)).where(
                ModelUsage.created_at >= since, *conds
            )
        )
    ).scalar_one()
    return int(total)


async def enforce_llm_quota(session: AsyncSession, user_id: uuid.UUID, org_id: uuid.UUID, settings: Settings) -> None:
    if settings.llm_daily_tokens_per_user and (
        await _used(session, ModelUsage.user_id == user_id) >= settings.llm_daily_tokens_per_user
    ):
        raise QuotaExceeded("You have reached your daily AI usage limit. It resets on a rolling 24-hour basis.")
    if settings.llm_daily_tokens_per_org and (
        await _used(session, ModelUsage.organization_id == org_id) >= settings.llm_daily_tokens_per_org
    ):
        raise QuotaExceeded("Your organization has reached its daily AI usage limit.")
