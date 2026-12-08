import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.document import DocumentStatus


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workspace_id: uuid.UUID
    filename: str
    file_type: str
    size_bytes: int
    version: int
    status: DocumentStatus
    error: str | None
    attempts: int
    page_count: int | None
    chunk_count: int
    uploaded_by: uuid.UUID | None
    created_at: datetime
    indexed_at: datetime | None
