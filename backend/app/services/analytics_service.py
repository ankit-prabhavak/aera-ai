"""Workspace analytics computed from data AERA already records (messages, feedback, the model usage
ledger, documents, workflow executions). Every query is scoped to the caller's organization and
workspace in SQL. Nothing here stores or returns question or answer text."""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext
from app.core.config import Settings
from app.models import Document, Feedback, Message, MessageRole, ModelUsage, WorkflowExecution
from app.schemas.analytics import (
    AnalyticsOut,
    DailyPoint,
    DocumentStats,
    FeedbackStats,
    LatencyStats,
    QualityStats,
    UsageRow,
    UsageTotals,
)


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


async def build(session: AsyncSession, ctx: WorkspaceContext, days: int, settings: Settings) -> AnalyticsOut:
    now = datetime.now(UTC)
    since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    org, ws = ctx.organization_id, ctx.workspace.id

    msg_scope = [
        Message.organization_id == org,
        Message.workspace_id == ws,
        Message.role == MessageRole.ASSISTANT,
        Message.created_at >= since,
    ]
    meta = Message.meta
    day = sa.func.date_trunc("day", Message.created_at)
    daily_rows = (await session.execute(sa.select(day, sa.func.count()).where(*msg_scope).group_by(day))).all()
    by_day = {r[0].date(): r[1] for r in daily_rows}
    daily = [
        DailyPoint(date=(since + timedelta(days=i)).date(), queries=by_day.get((since + timedelta(days=i)).date(), 0))
        for i in range(days)
    ]

    grounded = meta["grounded"].astext == "true"
    degraded = meta["degraded"].astext == "true"
    no_evidence = sa.and_(meta.has_key("sources"), meta["sources"].astext == "0")  # noqa: W601 - JSONB operator
    total_ms = sa.cast(meta["timings"]["total_ms"].astext, sa.Numeric)
    q = (
        await session.execute(
            sa.select(
                sa.func.count(),
                sa.func.count().filter(grounded),
                sa.func.count().filter(degraded),
                sa.func.count().filter(no_evidence),
                sa.func.count(total_ms),
                sa.func.percentile_cont(0.5).within_group(total_ms),
                sa.func.percentile_cont(0.95).within_group(total_ms),
            ).where(*msg_scope)
        )
    ).one()
    answers, n_grounded, n_degraded, n_no_evidence, samples, p50, p95 = q
    quality = QualityStats(
        answers=answers, grounded=n_grounded, degraded=n_degraded, no_evidence=n_no_evidence,
        grounded_rate=_rate(n_grounded, answers), degraded_rate=_rate(n_degraded, answers),
        no_evidence_rate=_rate(n_no_evidence, answers),
    )  # fmt: skip
    latency = LatencyStats(
        samples=samples, p50_ms=float(p50) if p50 is not None else None, p95_ms=float(p95) if p95 is not None else None
    )

    cat = meta["category"].astext
    cat_rows = (
        await session.execute(
            sa.select(cat, sa.func.count()).where(*msg_scope, meta.has_key("category")).group_by(cat)  # noqa: W601
        )
    ).all()
    categories = {str(c): n for c, n in cat_rows if c}

    fb = (
        await session.execute(
            sa.select(sa.func.count().filter(Feedback.rating > 0), sa.func.count().filter(Feedback.rating < 0))
            .join(Message, Message.id == Feedback.message_id)
            .where(Message.organization_id == org, Message.workspace_id == ws, Feedback.created_at >= since)
        )
    ).one()
    feedback = FeedbackStats(up=fb[0], down=fb[1])

    use_scope = [ModelUsage.organization_id == org, ModelUsage.workspace_id == ws, ModelUsage.created_at >= since]
    usage_rows = (
        await session.execute(
            sa.select(
                ModelUsage.operation, ModelUsage.model, sa.func.count(),
                sa.func.count().filter(ModelUsage.success.is_(False)),
                sa.func.coalesce(sa.func.sum(ModelUsage.prompt_tokens), 0),
                sa.func.coalesce(sa.func.sum(ModelUsage.completion_tokens), 0),
                sa.func.avg(ModelUsage.latency_ms),
            )
            .where(*use_scope)
            .group_by(ModelUsage.operation, ModelUsage.model)
            .order_by(sa.func.sum(ModelUsage.prompt_tokens + ModelUsage.completion_tokens).desc())
        )
    ).all()  # fmt: skip
    usage = [
        UsageRow(
            operation=r[0], model=r[1], calls=r[2], failures=r[3], prompt_tokens=int(r[4]),
            completion_tokens=int(r[5]), avg_latency_ms=round(float(r[6]), 1) if r[6] is not None else None,
        )
        for r in usage_rows
    ]  # fmt: skip
    prompt_total = sum(u.prompt_tokens for u in usage)
    completion_total = sum(u.completion_tokens for u in usage)
    cost = None
    if settings.llm_cost_per_1k_prompt_tokens is not None and settings.llm_cost_per_1k_completion_tokens is not None:
        cost = round(
            prompt_total / 1000 * settings.llm_cost_per_1k_prompt_tokens
            + completion_total / 1000 * settings.llm_cost_per_1k_completion_tokens,
            4,
        )
    totals = UsageTotals(
        calls=sum(u.calls for u in usage), failures=sum(u.failures for u in usage),
        prompt_tokens=prompt_total, completion_tokens=completion_total, estimated_cost=cost,
    )  # fmt: skip

    doc_rows = (
        await session.execute(
            sa.select(Document.status, sa.func.count(), sa.func.coalesce(sa.func.sum(Document.size_bytes), 0))
            .where(Document.organization_id == org, Document.workspace_id == ws)
            .group_by(Document.status)
        )
    ).all()
    documents = DocumentStats(
        by_status={str(getattr(r[0], "value", r[0])): r[1] for r in doc_rows},
        total=sum(r[1] for r in doc_rows),
        total_size_bytes=int(sum(r[2] for r in doc_rows)),
    )

    wf_rows = (
        await session.execute(
            sa.select(WorkflowExecution.status, sa.func.count())
            .where(
                WorkflowExecution.organization_id == org,
                WorkflowExecution.workspace_id == ws,
                WorkflowExecution.created_at >= since,
            )
            .group_by(WorkflowExecution.status)
        )
    ).all()
    workflows = {str(getattr(r[0], "value", r[0])): r[1] for r in wf_rows}

    return AnalyticsOut(
        window_days=days, since=since, daily=daily, quality=quality, latency=latency, feedback=feedback,
        usage=usage, usage_totals=totals, documents=documents, workflows=workflows, categories=categories,
    )  # fmt: skip
