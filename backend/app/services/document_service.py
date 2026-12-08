"""Document management. Every query is scoped by the verified WorkspaceContext."""

import hashlib
import logging
import uuid
from datetime import UTC, datetime

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WorkspaceContext
from app.core.config import Settings
from app.core.errors import Conflict, NotFound, StorageQuotaExceeded
from app.core.storage import ObjectStorage, StorageError
from app.ingestion.validation import validate_upload
from app.models import Document, DocumentStatus
from app.schemas.common import Page
from app.schemas.document import DocumentOut
from app.services import audit_service

logger = logging.getLogger("aera.documents")

_CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "md": "text/markdown",
    "csv": "text/csv",
}


class StorageUnavailable(Conflict):
    status_code = 503
    code = "storage_unavailable"


async def upload_document(
    session: AsyncSession, ctx: WorkspaceContext, file: UploadFile, storage: ObjectStorage, settings: Settings
) -> Document:
    # Read at most limit+1 bytes so an oversized upload is detected without loading all of it.
    data = await file.read(settings.max_upload_bytes + 1)
    try:
        validated = validate_upload(
            filename=file.filename,
            declared_mime=file.content_type,
            data=data,
            max_bytes=settings.max_upload_bytes,
            max_docx_uncompressed=settings.max_docx_uncompressed_bytes,
        )
    except Exception as exc:
        await audit_service.record(
            "document.upload",
            "denied",
            actor_id=ctx.user.id,
            organization_id=ctx.organization_id,
            resource_type="workspace",
            resource_id=ctx.workspace.id,
            ip_address=ctx.ip,
            details={"reason": str(exc)},
        )
        raise

    if settings.workspace_storage_limit_bytes:
        used = (
            await session.execute(
                select(func.coalesce(func.sum(Document.size_bytes), 0)).where(Document.workspace_id == ctx.workspace.id)
            )
        ).scalar_one()
        if used + validated.size_bytes > settings.workspace_storage_limit_bytes:
            await audit_service.record(
                "document.upload", "denied", actor_id=ctx.user.id, organization_id=ctx.organization_id,
                resource_type="workspace", resource_id=ctx.workspace.id, ip_address=ctx.ip,
                details={"reason": "storage_quota_exceeded"},
            )  # fmt: skip
            raise StorageQuotaExceeded("This workspace has reached its storage limit. Delete documents to free space.")

    # Plain values captured up front: session.rollback() expires every loaded ORM object, and
    # touching an expired attribute in async code raises MissingGreenlet.
    doc_id = uuid.uuid4()
    org_id, ws_id, user_id = ctx.organization_id, ctx.workspace.id, ctx.user.id
    sha256 = hashlib.sha256(data).hexdigest()
    storage_key = f"{org_id}/{ws_id}/{doc_id}/original"  # server-generated: filename never reaches storage
    doc = Document(
        id=doc_id,
        organization_id=org_id,
        workspace_id=ws_id,
        uploaded_by=user_id,
        filename=validated.filename,
        file_type=validated.file_type,
        size_bytes=validated.size_bytes,
        sha256=sha256,
        storage_key=storage_key,
        status=DocumentStatus.UPLOADED,
    )
    session.add(doc)
    try:
        await session.flush()  # surfaces a duplicate hash before any bytes are written
    except IntegrityError as exc:
        await session.rollback()
        existing = (
            await session.execute(
                select(Document.id, Document.filename).where(
                    Document.workspace_id == ws_id, Document.sha256 == sha256
                )
            )
        ).first()
        detail = {"existing_document_id": str(existing[0]), "existing_filename": existing[1]} if existing else None
        raise Conflict("This file has already been uploaded to this workspace", details=detail) from exc

    try:
        await storage.put(storage_key, data, _CONTENT_TYPES[validated.file_type])
        await session.commit()
    except StorageError as exc:
        await session.rollback()
        logger.error("Object storage write failed for workspace %s", ws_id)
        raise StorageUnavailable("File storage is temporarily unavailable. Please try again.") from exc
    except Exception:
        await session.rollback()
        try:  # the object may have been written before the DB commit failed
            await storage.delete(storage_key)
        except StorageError:
            logger.error("Orphaned object %s could not be removed", storage_key)
        raise

    await audit_service.record(
        "document.upload",
        "success",
        actor_id=user_id,
        organization_id=org_id,
        resource_type="document",
        resource_id=doc_id,
        ip_address=ctx.ip,
        details={"file_type": validated.file_type, "size_bytes": validated.size_bytes},
    )
    return doc


async def list_documents(
    session: AsyncSession,
    ctx: WorkspaceContext,
    *,
    status: DocumentStatus | None,
    file_type: str | None,
    q: str | None,
    limit: int,
    offset: int,
) -> Page[DocumentOut]:
    conditions = [Document.workspace_id == ctx.workspace.id, Document.organization_id == ctx.organization_id]
    if status:
        conditions.append(Document.status == status)
    if file_type:
        conditions.append(Document.file_type == file_type.lower())
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        conditions.append(Document.filename.ilike(f"%{escaped}%", escape="\\"))
    total = (await session.execute(select(func.count()).select_from(Document).where(*conditions))).scalar_one()
    query = select(Document).where(*conditions).order_by(Document.created_at.desc()).limit(limit).offset(offset)
    rows = (await session.execute(query)).scalars().all()
    return Page(items=[DocumentOut.model_validate(r) for r in rows], total=total, limit=limit, offset=offset)


async def get_document(session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID) -> Document:
    doc = (
        await session.execute(
            select(Document).where(
                Document.id == document_id,
                Document.workspace_id == ctx.workspace.id,
                Document.organization_id == ctx.organization_id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFound("Document not found")
    return doc


async def record_access(ctx: WorkspaceContext, doc: Document) -> None:
    await audit_service.record(
        "document.access",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="document",
        resource_id=doc.id,
        ip_address=ctx.ip,
    )


async def delete_document(
    session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID, storage: ObjectStorage
) -> None:
    doc = await get_document(session, ctx, document_id)
    key = doc.storage_key
    await session.delete(doc)  # chunks are removed by ON DELETE CASCADE
    await session.commit()
    try:
        await storage.delete(key)
    except StorageError:
        # The row is gone so the document is already inaccessible; flag the leftover object.
        logger.error("Object %s could not be deleted after document removal", key)
    await audit_service.record(
        "document.delete",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="document",
        resource_id=document_id,
        ip_address=ctx.ip,
    )


async def retry_document(session: AsyncSession, ctx: WorkspaceContext, document_id: uuid.UUID) -> Document:
    doc = await get_document(session, ctx, document_id)
    if doc.status != DocumentStatus.FAILED:
        raise Conflict(f"Only failed documents can be retried (status is '{doc.status.value}')")
    doc.status = DocumentStatus.UPLOADED
    doc.attempts = 0
    doc.error = None
    doc.locked_at = None
    doc.next_attempt_at = datetime.now(UTC)
    await session.commit()
    await audit_service.record(
        "document.retry",
        "success",
        actor_id=ctx.user.id,
        organization_id=ctx.organization_id,
        resource_type="document",
        resource_id=document_id,
        ip_address=ctx.ip,
    )
    return doc
