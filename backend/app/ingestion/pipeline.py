"""Turns a stored document into searchable chunks: read -> extract -> chunk -> embed -> store."""

import asyncio
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, insert

from app.core.config import Settings
from app.core.database import SessionFactory
from app.core.storage import ObjectStorage
from app.ingestion.chunking import chunk_segments
from app.ingestion.extractors import PermanentIngestionError, extract
from app.models import Document, DocumentChunk, DocumentStatus
from app.rag.embeddings import Embedder, aembed_documents


async def process_document(
    document_id: uuid.UUID, *, storage: ObjectStorage, embedder: Embedder, settings: Settings
) -> int:
    """Index one document and return its chunk count. Safe to re-run: existing chunks are replaced
    in the same transaction that marks the document indexed, so a retry never duplicates chunks and
    a failure never leaves a half-indexed document marked as searchable."""
    async with SessionFactory() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            raise PermanentIngestionError("Document no longer exists")
        file_type, storage_key = doc.file_type, doc.storage_key
        org_id, ws_id, filename, version = doc.organization_id, doc.workspace_id, doc.filename, doc.version

    data = await storage.get(storage_key)
    segments, page_count = await asyncio.to_thread(extract, file_type, data, settings)
    drafts = chunk_segments(segments, chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)
    if not drafts:
        raise PermanentIngestionError("No searchable text was found in the document")
    vectors = await aembed_documents(embedder, [d.embedding_text for d in drafts])

    rows = [
        {
            "id": uuid.uuid4(),
            "document_id": document_id,
            "workspace_id": ws_id,
            "organization_id": org_id,
            "chunk_index": d.chunk_index,
            "page_number": d.page_number,
            "section_name": d.section_name,
            "source_filename": filename,
            "document_version": version,
            "content": d.content,
            "embedding": vec,
            "embedding_model": embedder.model_name,
        }
        for d, vec in zip(drafts, vectors, strict=True)
    ]
    async with SessionFactory() as session:
        await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        for start in range(0, len(rows), 500):
            await session.execute(insert(DocumentChunk), rows[start : start + 500])
        doc = await session.get(Document, document_id)
        if doc is None:
            raise PermanentIngestionError("Document was deleted during processing")
        doc.status = DocumentStatus.INDEXED
        doc.error = None
        doc.locked_at = None
        doc.page_count = page_count
        doc.chunk_count = len(rows)
        doc.indexed_at = datetime.now(UTC)
        await session.commit()
    return len(rows)
