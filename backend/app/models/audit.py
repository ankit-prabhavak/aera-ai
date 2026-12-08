import uuid

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class AuditLog(UUIDMixin, TimestampMixin, Base):
    """Append-only security and activity trail.

    actor_id / organization_id are deliberately NOT foreign keys: the trail must
    survive deletion of the entities it describes. Metadata must never hold
    passwords, tokens, API keys or document bodies (enforced in audit_service).
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        sa.Index("ix_audit_logs_org_created", "organization_id", "created_at"),
        sa.Index("ix_audit_logs_actor_created", "actor_id", "created_at"),
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, default=None)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, default=None)
    action: Mapped[str] = mapped_column(sa.String(100))
    outcome: Mapped[str] = mapped_column(sa.String(20))  # success | denied | failure
    resource_type: Mapped[str | None] = mapped_column(sa.String(50), default=None)
    resource_id: Mapped[str | None] = mapped_column(sa.String(64), default=None)
    ip_address: Mapped[str | None] = mapped_column(sa.String(64), default=None)
    details: Mapped[dict] = mapped_column(JSONB, default=dict, server_default=sa.text("'{}'::jsonb"))
