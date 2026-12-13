"""Workflow execution: start, run in the background, pause for approval, resume, recover.

State of record
- LangGraph checkpoints (Postgres) hold the graph state; thread_id == execution id.
- `workflow_executions` holds the tenant-scoped status users see.

Concurrency
- Approval and retry flip status with a compare-and-set UPDATE, so a double click or two admins
  cannot resume the same run twice.
- `recover_stale` resumes runs left 'running' by a crashed process once they have been idle for
  `workflow_stale_seconds`. A live run heartbeats (bumps `updated_at`) every third of that period, so
  the idle threshold acts as a lease: another replica only claims a run whose owner stopped
  heartbeating, and claiming is a compare-and-set UPDATE.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.errors import GraphRecursionError
from langgraph.types import Command
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.research_brief import WORKFLOW_TYPE, WorkflowAbort, build_graph
from app.api.deps import WorkspaceContext
from app.core.config import Settings
from app.core.database import SessionFactory
from app.core.errors import Conflict, NotFound
from app.models import Briefing, ExecutionStatus, WorkflowExecution
from app.security.permissions import Permission, has_permission
from app.services import audit_service
from app.services.chat_service import ChatDeps

logger = logging.getLogger("aera.workflows")

_live: dict[uuid.UUID, asyncio.Task[None]] = {}
_checkpointer_ready = False


def checkpoint_dsn(settings: Settings) -> str:
    """libpq DSN for LangGraph's psycopg checkpointer, derived from the SQLAlchemy asyncpg URL.

    asyncpg spells the TLS setting `ssl`; libpq (psycopg) only knows `sslmode`, and rejects `ssl`.
    """
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(settings.database_url.replace("postgresql+asyncpg://", "postgresql://", 1))
    query: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "ssl":
            key, value = "sslmode", {"true": "require", "false": "disable"}.get(value.lower(), value)
        query.append((key, value))
    return urlunsplit(parts._replace(query=urlencode(query)))


@asynccontextmanager
async def open_graph(deps: ChatDeps) -> AsyncIterator[Any]:
    """A compiled graph bound to a short-lived Postgres checkpointer connection."""
    global _checkpointer_ready
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

    async with AsyncPostgresSaver.from_conn_string(checkpoint_dsn(deps.settings)) as saver:
        if not _checkpointer_ready:
            await saver.setup()  # idempotent: creates LangGraph's checkpoint tables if missing
            _checkpointer_ready = True
        yield build_graph(deps, saver)


# ---------------------------------------------------------------- running


async def _update(execution_id: uuid.UUID, **values: Any) -> None:
    async with SessionFactory() as session:
        await session.execute(update(WorkflowExecution).where(WorkflowExecution.id == execution_id).values(**values))
        await session.commit()


async def _fail(execution_id: uuid.UUID, code: str, message: str, *, resumable: bool) -> None:
    await _update(
        execution_id, status=ExecutionStatus.FAILED, error_code=code, error_message=message[:500],
        result={"resumable": resumable}, pending_approval=None,
    )  # fmt: skip
    async with SessionFactory() as session:
        row = await session.get(WorkflowExecution, execution_id)
        org, user = (row.organization_id, row.user_id) if row else (None, None)
    await audit_service.record(
        "workflow.run", "failure", actor_id=user, organization_id=org, resource_type="workflow_execution",
        resource_id=execution_id, details={"code": code, "resumable": resumable},
    )  # fmt: skip


async def run_execution(execution_id: uuid.UUID, deps: ChatDeps, *, mode: str, command: Command | None = None) -> None:
    """mode: 'start' (new input), 'resume' (continue from checkpoint) or 'decision' (approval reply)."""
    config = {
        "configurable": {"thread_id": str(execution_id)},
        "recursion_limit": deps.settings.workflow_recursion_limit,
    }
    try:
        async with SessionFactory() as session:
            row = await session.get(WorkflowExecution, execution_id)
            if row is None:
                return
            goal = row.input["goal"]
            org_id, user_id = row.organization_id, row.user_id
        payload: Any
        if mode == "start":
            payload = {"execution_id": str(execution_id), "goal": goal, "draft_attempts": 0}
        elif mode == "decision":
            payload = command
        else:
            payload = None
        async with open_graph(deps) as graph:
            await graph.ainvoke(payload, config)
            snap = await graph.aget_state(config)
        interrupts = [i for t in snap.tasks for i in t.interrupts]
        if interrupts:
            await _update(execution_id, status=ExecutionStatus.AWAITING_APPROVAL, pending_approval=interrupts[0].value)
            await audit_service.record(
                "workflow.awaiting_approval", "success", actor_id=user_id, organization_id=org_id,
                resource_type="workflow_execution", resource_id=execution_id,
            )  # fmt: skip
            return
        values = snap.values
        error = values.get("error")
        if error:
            await _fail(execution_id, error["code"], error["message"], resumable=False)
            return
        outcome = values.get("outcome", "unknown")
        status = ExecutionStatus.REJECTED if outcome == "rejected" else ExecutionStatus.COMPLETED
        await _update(
            execution_id, status=status, pending_approval=None, error_code=None, error_message=None,
            result={"outcome": outcome, "briefing_id": values.get("briefing_id"),
                    "evidence_passages": len(values.get("evidence", [])),
                    "draft_attempts": values.get("draft_attempts", 0),
                    "rejected_tool_calls": values.get("rejected_calls", 0)},
        )  # fmt: skip
        await audit_service.record(
            "workflow.run", "success", actor_id=user_id, organization_id=org_id,
            resource_type="workflow_execution", resource_id=execution_id, details={"outcome": outcome},
        )  # fmt: skip
    except WorkflowAbort as exc:
        await _fail(execution_id, exc.code, exc.message, resumable=True)
    except GraphRecursionError:
        await _fail(
            execution_id,
            "step_limit_exceeded",
            "The workflow exceeded its step limit and was stopped.",
            resumable=False,
        )
    except asyncio.CancelledError:
        raise  # shutdown: leave 'running'; recover_stale resumes from the checkpoint
    except Exception:
        logger.exception("Workflow %s crashed", execution_id)
        await _fail(
            execution_id, "internal_error", "The workflow stopped unexpectedly. You can retry it.", resumable=True
        )


async def _heartbeat(execution_id: uuid.UUID, interval: float) -> None:
    """Keep a live run's `updated_at` fresh so other replicas do not mistake it for a crashed one."""
    while True:
        await asyncio.sleep(interval)
        try:
            async with SessionFactory() as session:
                await session.execute(
                    update(WorkflowExecution)
                    .where(WorkflowExecution.id == execution_id, WorkflowExecution.status == ExecutionStatus.RUNNING)
                    .values(updated_at=func.now())
                )
                await session.commit()
        except Exception:
            logger.exception("Workflow heartbeat failed for %s", execution_id)


def launch(execution_id: uuid.UUID, deps: ChatDeps, *, mode: str, command: Command | None = None) -> asyncio.Task[None]:
    task = asyncio.create_task(run_execution(execution_id, deps, mode=mode, command=command))
    heartbeat = asyncio.create_task(_heartbeat(execution_id, max(deps.settings.workflow_stale_seconds / 3, 1.0)))
    _live[execution_id] = task

    def _done(_t: asyncio.Task[None]) -> None:
        _live.pop(execution_id, None)
        heartbeat.cancel()

    task.add_done_callback(_done)
    return task


async def wait_for(execution_id: uuid.UUID) -> None:
    """Await a live run (used by tests and graceful shutdown)."""
    task = _live.get(execution_id)
    if task is not None:
        await asyncio.shield(task)


async def recover_stale(deps: ChatDeps) -> int:
    cutoff = datetime.now(UTC) - timedelta(seconds=deps.settings.workflow_stale_seconds)
    async with SessionFactory() as session:
        ids = (
            (
                await session.execute(
                    select(WorkflowExecution.id).where(
                        WorkflowExecution.status == ExecutionStatus.RUNNING, WorkflowExecution.updated_at < cutoff
                    )
                )
            )
            .scalars()
            .all()
        )
    resumed = 0
    for eid in ids:
        if eid in _live:
            continue
        async with SessionFactory() as session:  # claim: bump updated_at so another process skips it
            claimed = (
                await session.execute(
                    update(WorkflowExecution)
                    .where(WorkflowExecution.id == eid, WorkflowExecution.status == ExecutionStatus.RUNNING,
                           WorkflowExecution.updated_at < cutoff)
                    .values(resume_count=WorkflowExecution.resume_count + 1, updated_at=func.now())
                    .returning(WorkflowExecution.id)
                )
            ).first()  # fmt: skip
            await session.commit()
        if claimed:
            logger.warning("Resuming stale workflow %s from checkpoint", eid)
            launch(eid, deps, mode="resume")
            resumed += 1
    return resumed


# ---------------------------------------------------------------- API-facing operations


def _visible(ctx: WorkspaceContext) -> list:
    """Approvers see every run in the workspace; everyone else sees only their own."""
    conds = [WorkflowExecution.workspace_id == ctx.workspace.id]
    if not has_permission(ctx.role, Permission.APPROVE_ACTIONS):
        conds.append(WorkflowExecution.user_id == ctx.user.id)
    return conds


async def start(session: AsyncSession, ctx: WorkspaceContext, goal: str, deps: ChatDeps) -> WorkflowExecution:
    row = WorkflowExecution(
        organization_id=ctx.organization_id, workspace_id=ctx.workspace.id, user_id=ctx.user.id,
        workflow_type=WORKFLOW_TYPE, input={"goal": goal}, status=ExecutionStatus.RUNNING,
    )  # fmt: skip
    session.add(row)
    await session.commit()
    await session.refresh(row)
    await audit_service.record(
        "workflow.start", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="workflow_execution", resource_id=row.id, ip_address=ctx.ip,
        details={"type": WORKFLOW_TYPE, "goal_chars": len(goal)},
    )  # fmt: skip
    launch(row.id, deps, mode="start")
    return row


async def get(session: AsyncSession, ctx: WorkspaceContext, execution_id: uuid.UUID) -> WorkflowExecution:
    row = (
        await session.execute(select(WorkflowExecution).where(WorkflowExecution.id == execution_id, *_visible(ctx)))
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Workflow run not found")
    return row


async def list_executions(
    session: AsyncSession, ctx: WorkspaceContext, *, status: ExecutionStatus | None, limit: int, offset: int
) -> tuple[list[WorkflowExecution], int]:
    conds = _visible(ctx)
    if status is not None:
        conds.append(WorkflowExecution.status == status)
    total = (await session.execute(select(func.count()).select_from(WorkflowExecution).where(*conds))).scalar_one()
    rows = (
        (
            await session.execute(
                select(WorkflowExecution).where(*conds).order_by(WorkflowExecution.created_at.desc())
                .limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )  # fmt: skip
    return list(rows), total


async def _transition(session: AsyncSession, execution_id: uuid.UUID, expected: ExecutionStatus, **values: Any) -> bool:
    res = await session.execute(
        update(WorkflowExecution)
        .where(WorkflowExecution.id == execution_id, WorkflowExecution.status == expected)
        .values(status=ExecutionStatus.RUNNING, **values)
        .returning(WorkflowExecution.id)
    )
    claimed = res.first() is not None
    await session.commit()
    return claimed


async def decide(
    session: AsyncSession,
    ctx: WorkspaceContext,
    execution_id: uuid.UUID,
    approve: bool,
    note: str | None,
    deps: ChatDeps,
) -> None:
    await get(session, ctx, execution_id)  # 404 if not visible in this workspace
    claimed = await _transition(
        session, execution_id, ExecutionStatus.AWAITING_APPROVAL, decided_by=ctx.user.id,
        decided_at=datetime.now(UTC), decision_note=note, pending_approval=None,
    )  # fmt: skip
    if not claimed:
        raise Conflict("This run is not waiting for approval")
    await audit_service.record(
        "workflow.decision", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="workflow_execution", resource_id=execution_id, ip_address=ctx.ip,
        details={"approved": approve},
    )  # fmt: skip
    resume: Command[Any] = Command(resume={"approved": approve, "note": note, "approver_id": str(ctx.user.id)})
    launch(execution_id, deps, mode="decision", command=resume)


async def retry(session: AsyncSession, ctx: WorkspaceContext, execution_id: uuid.UUID, deps: ChatDeps) -> None:
    row = await get(session, ctx, execution_id)
    if row.status != ExecutionStatus.FAILED or not (row.result or {}).get("resumable"):
        raise Conflict("This run cannot be resumed; start a new run instead")
    claimed = await _transition(
        session, execution_id, ExecutionStatus.FAILED, error_code=None, error_message=None, result=None,
        resume_count=WorkflowExecution.resume_count + 1,
    )  # fmt: skip
    if not claimed:
        raise Conflict("This run is already being resumed")
    await audit_service.record(
        "workflow.retry", "success", actor_id=ctx.user.id, organization_id=ctx.organization_id,
        resource_type="workflow_execution", resource_id=execution_id, ip_address=ctx.ip,
    )  # fmt: skip
    launch(execution_id, deps, mode="resume")


async def list_briefings(session: AsyncSession, ctx: WorkspaceContext, limit: int, offset: int):  # type: ignore[no-untyped-def]
    cond = Briefing.workspace_id == ctx.workspace.id
    total = (await session.execute(select(func.count()).select_from(Briefing).where(cond))).scalar_one()
    rows = (
        (
            await session.execute(
                select(Briefing).where(cond).order_by(Briefing.created_at.desc()).limit(limit).offset(offset)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def get_briefing(session: AsyncSession, ctx: WorkspaceContext, briefing_id: uuid.UUID) -> Briefing:
    row = (
        await session.execute(
            select(Briefing).where(Briefing.id == briefing_id, Briefing.workspace_id == ctx.workspace.id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("Briefing not found")
    return row
