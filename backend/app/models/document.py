import uuid
from datetime import datetime
from enum import StrEnum

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin

EMBEDDING_DIM = 384  # fixed by the column type; see config.embedding_dim and migration 0002


class DocumentStatus(StrEnum):
    UPLOADED = "uploaded"  # stored, waiting for (or being retried by) the worker
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class Document(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "documents"
    __table_args__ = (
        # Duplicate prevention: the same bytes cannot be ingested twice into one workspace.
        sa.UniqueConstraint("workspace_id", "sha256", name="uq_documents_workspace_sha256"),
        sa.Index("ix_documents_queue", "status", "next_attempt_at"),
        sa.Index("ix_documents_workspace_status", "workspace_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("organizations.id", ondelete="CASCADE"), index=True
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("workspaces.id", ondelete="CASCADE"))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(sa.String(255))
    file_type: Mapped[str] = mapped_column(sa.String(10))  # pdf | docx | txt | md | csv (detected, not claimed)
    size_bytes: Mapped[int] = mapped_column(sa.BigInteger)
    sha256: Mapped[str] = mapped_column(sa.String(64))
    storage_key: Mapped[str] = mapped_column(sa.String(500))
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    status: Mapped[DocumentStatus] = mapped_column(
        sa.Enum(
            DocumentStatus,
            native_enum=False,
            length=20,
            create_constraint=True,
            name="document_status",
            values_callable=lambda e: [m.value for m in e],
        ),
        default=DocumentStatus.UPLOADED,
    )
    error: Mapped[str | None] = mapped_column(sa.Text, default=None)
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    locked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
    page_count: Mapped[int | None] = mapped_column(default=None)
    chunk_count: Mapped[int] = mapped_column(default=0, server_default="0")
    indexed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)


class DocumentChunk(UUIDMixin, TimestampMixin, Base):
    """One retrievable passage. organization_id and workspace_id are denormalized onto the
    chunk so every vector or full-text query can filter by tenant without a join."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunks_document_index"),
        sa.Index("ix_document_chunks_workspace", "workspace_id"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("workspaces.id", ondelete="CASCADE"))
    organization_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("organizations.id", ondelete="CASCADE"))
    chunk_index: Mapped[int]
    page_number: Mapped[int | None] = mapped_column(default=None)
    section_name: Mapped[str | None] = mapped_column(sa.String(500), default=None)
    source_filename: Mapped[str] = mapped_column(sa.String(255))
    document_version: Mapped[int] = mapped_column(default=1)
    content: Mapped[str] = mapped_column(sa.Text)
    # Written by Postgres from `content`; never set from Python.
    tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        sa.Computed("to_tsvector('english', content)", persisted=True),
        nullable=True,
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str] = mapped_column(sa.String(200))
