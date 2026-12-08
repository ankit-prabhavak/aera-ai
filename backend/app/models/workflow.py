import uuid
from datetime import datetime
from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class ExecutionStatus(StrEnum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    COMPLETED = "completed"
    REJECTED = "rejected"
    FAILED = "failed"


class WorkflowExecution(UUIDMixin, TimestampMixin, Base):
    """One run of a LangGraph workflow. The graph's own state lives in the LangGraph checkpoint
    tables (thread_id == this row's id); this row is the tenant-scoped, queryable record."""

    __tablename__ = "workflow_executions"
    __table_args__ = (
        sa.Index("ix_workflow_executions_ws", "workspace_id", "created_at"),
        sa.Index("ix_workflow_executions_status", "status", "updated_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("organizations.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    workflow_type: Mapped[str] = mapped_column(sa.String(50))
    input: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[ExecutionStatus] = mapped_column(
        sa.Enum(
            ExecutionStatus,
            native_enum=False,
            length=30,
            create_constraint=True,
            name="execution_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        default=ExecutionStatus.RUNNING,
    )
    # [{"node", "status", "at", "detail"}] - progress trail shown to users; never holds document text.
    steps: Mapped[list] = mapped_column(JSONB, default=list, server_default=sa.text("'[]'::jsonb"))
    # What the approver must review (draft + citations); cleared once decided.
    pending_approval: Mapped[dict | None] = mapped_column(JSONB, default=None)
    result: Mapped[dict | None] = mapped_column(JSONB, default=None)
    error_code: Mapped[str | None] = mapped_column(sa.String(50), default=None)
    error_message: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    resume_count: Mapped[int] = mapped_column(default=0, server_default="0")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
    decision_note: Mapped[str | None] = mapped_column(sa.String(1000), default=None)


class Briefing(UUIDMixin, TimestampMixin, Base):
    """A saved, human-approved research briefing: the one side effect the research workflow has."""

    __tablename__ = "briefings"
    __table_args__ = (
        # One briefing per execution: a replayed publish step cannot create a duplicate.
        sa.UniqueConstraint("execution_id", name="uq_briefings_execution_id"),
        sa.Index("ix_briefings_ws", "workspace_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("organizations.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("workspaces.id", ondelete="CASCADE"))
    execution_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("workflow_executions.id", ondelete="SET NULL"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(sa.String(300))
    content: Mapped[str] = mapped_column(sa.Text)
    citations: Mapped[list] = mapped_column(JSONB, default=list, server_default=sa.text("'[]'::jsonb"))
