import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class AnalysisRun(UUIDMixin, TimestampMixin, Base):
    """A saved result of summarize / compare / extract, or a report composed from them.
    Private to the user who ran it within the workspace."""

    __tablename__ = "analysis_runs"
    __table_args__ = (sa.Index("ix_analysis_runs_owner", "workspace_id", "user_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("organizations.id", ondelete="CASCADE"))
    workspace_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(sa.String(20))  # summary | comparison | extraction | report
    title: Mapped[str] = mapped_column(sa.String(300))
    input: Mapped[dict] = mapped_column(JSONB)  # document ids, focus, field spec: no document text
    output: Mapped[dict] = mapped_column(JSONB)
    citations: Mapped[list] = mapped_column(JSONB, default=list, server_default=sa.text("'[]'::jsonb"))
    meta: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=sa.text("'{}'::jsonb"))
