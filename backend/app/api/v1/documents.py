import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status

from app.api.deps import SessionDep, WorkspaceContext, require_permission
from app.api.limits import limit
from app.core.config import Settings, get_settings
from app.core.storage import ObjectStorage, get_storage
from app.models import DocumentStatus
from app.schemas.common import Page
from app.schemas.document import DocumentOut
from app.security.permissions import Permission
from app.services import document_service

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])

StorageDep = Annotated[ObjectStorage, Depends(get_storage)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.post(
    "", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(limit("upload"))]
)
async def upload_document(
    file: Annotated[UploadFile, File()],
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.UPLOAD_DOCUMENTS))],
    session: SessionDep,
    storage: StorageDep,
    settings: SettingsDep,
):
    """Stores the file and queues it for indexing. 202: indexing happens asynchronously;
    poll the document's `status` (uploaded -> processing -> indexed | failed)."""
    doc = await document_service.upload_document(session, ctx, file, storage, settings)
    return DocumentOut.model_validate(doc)


@router.get("", response_model=Page[DocumentOut])
async def list_documents(
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_DOCUMENTS))],
    session: SessionDep,
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    file_type: Annotated[str | None, Query(max_length=10)] = None,
    q: Annotated[str | None, Query(max_length=200, description="Filename contains")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return await document_service.list_documents(
        session, ctx, status=status_filter, file_type=file_type, q=q, limit=limit, offset=offset
    )


@router.get("/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.VIEW_DOCUMENTS))],
    session: SessionDep,
):
    doc = await document_service.get_document(session, ctx, document_id)
    await document_service.record_access(ctx, doc)
    return DocumentOut.model_validate(doc)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.DELETE_DOCUMENTS))],
    session: SessionDep,
    storage: StorageDep,
):
    await document_service.delete_document(session, ctx, document_id, storage)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{document_id}/retry", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
async def retry_document(
    document_id: uuid.UUID,
    ctx: Annotated[WorkspaceContext, Depends(require_permission(Permission.UPLOAD_DOCUMENTS))],
    session: SessionDep,
):
    doc = await document_service.retry_document(session, ctx, document_id)
    return DocumentOut.model_validate(doc)
