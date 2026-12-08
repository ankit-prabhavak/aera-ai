"""Ingestion worker: a database-backed job queue.

Documents in status 'uploaded' whose next_attempt_at has passed are claimed with
`FOR UPDATE SKIP LOCKED`, so any number of workers (or API processes) can run concurrently
without double-processing, and jobs survive restarts. This avoids a separate broker (Redis)
while the load fits one Postgres. Run standalone with `python -m app.workers.ingest`, or
inside the API process with RUN_INGESTION_WORKER=true.

Failure policy:
- PermanentIngestionError (corrupt, encrypted, no text): mark failed immediately, no retry.
- Anything else is treated as transient: retry with exponential backoff up to the attempt
  limit, then mark failed. Failures are never swallowed: status, error and attempts are stored
  and an audit record is written.
- A worker that dies mid-job leaves status 'processing'; after the lock timeout the job is
  reclaimed (or failed if its attempts are exhausted).
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.core.config import Settings, get_settings
from app.core.database import SessionFactory
from app.core.storage import ObjectStorage, StorageError
from app.ingestion.extractors import PermanentIngestionError
from app.ingestion.pipeline import process_document
from app.models import Document, DocumentStatus
from app.rag.embeddings import Embedder, EmbeddingError
from app.services import audit_service

logger = logging.getLogger("aera.worker")

# Exceptions whose messages we wrote ourselves and that are safe to show users.
_SAFE_MESSAGE_ERRORS = (PermanentIngestionError, StorageError, EmbeddingError)


async def _fail_exhausted_stuck(settings: Settings) -> None:
    cutoff = datetime.now(UTC) - timedelta(seconds=settings.ingestion_lock_timeout_seconds)
    async with SessionFactory() as session:
        await session.execute(
            update(Document)
            .where(
                Document.status == DocumentStatus.PROCESSING,
                Document.locked_at < cutoff,
                Document.attempts >= settings.ingestion_max_attempts,
            )
            .values(status=DocumentStatus.FAILED, locked_at=None, error="Processing timed out repeatedly")
        )
        await session.commit()


async def claim_next(settings: Settings) -> uuid.UUID | None:
    now = datetime.now(UTC)
    stale = now - timedelta(seconds=settings.ingestion_lock_timeout_seconds)
    async with SessionFactory() as session:
        row = (
            await session.execute(
                select(Document.id)
                .where(
                    (
                        (Document.status == DocumentStatus.UPLOADED) & (Document.next_attempt_at <= now)
                    )
                    | (
                        (Document.status == DocumentStatus.PROCESSING)
                        & (Document.locked_at < stale)
                        & (Document.attempts < settings.ingestion_max_attempts)
                    )
                )
                .order_by(Document.next_attempt_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        await session.execute(
            update(Document)
            .where(Document.id == row)
            .values(status=DocumentStatus.PROCESSING, locked_at=now, attempts=Document.attempts + 1)
        )
        await session.commit()
        return row


async def _record_failure(document_id: uuid.UUID, exc: Exception, settings: Settings) -> None:
    permanent = isinstance(exc, PermanentIngestionError)
    message = str(exc) if isinstance(exc, _SAFE_MESSAGE_ERRORS) else "Unexpected processing error"
    async with SessionFactory() as session:
        doc = await session.get(Document, document_id)
        if doc is None:
            return
        exhausted = doc.attempts >= settings.ingestion_max_attempts
        doc.locked_at = None
        if permanent or exhausted:
            doc.status = DocumentStatus.FAILED
            doc.error = message
        else:
            delay = settings.ingestion_backoff_seconds * (2 ** (doc.attempts - 1))
            doc.status = DocumentStatus.UPLOADED  # back in the queue
            doc.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
            doc.error = f"Attempt {doc.attempts} of {settings.ingestion_max_attempts} failed: {message}"
        final = doc.status == DocumentStatus.FAILED
        org_id, attempts = doc.organization_id, doc.attempts
        await session.commit()
    if final:
        await audit_service.record(
            "document.ingestion_failed",
            "failure",
            organization_id=org_id,
            resource_type="document",
            resource_id=document_id,
            details={"reason": message, "attempts": attempts, "permanent": permanent},
        )


async def run_one(storage: ObjectStorage, embedder: Embedder, settings: Settings | None = None) -> bool:
    """Claim and process a single job. Returns False when the queue is empty."""
    settings = settings or get_settings()
    await _fail_exhausted_stuck(settings)
    document_id = await claim_next(settings)
    if document_id is None:
        return False
    try:
        chunks = await process_document(document_id, storage=storage, embedder=embedder, settings=settings)
    except Exception as exc:  # noqa: BLE001 - every failure must be recorded, never dropped
        if isinstance(exc, _SAFE_MESSAGE_ERRORS):
            logger.warning("Ingestion failed for %s: %s", document_id, exc)
        else:
            logger.exception("Unexpected ingestion error for %s", document_id)
        await _record_failure(document_id, exc, settings)
        return True
    async with SessionFactory() as session:
        doc = await session.get(Document, document_id)
        org_id = doc.organization_id if doc else None
    await audit_service.record(
        "document.indexed",
        "success",
        organization_id=org_id,
        resource_type="document",
        resource_id=document_id,
        details={"chunks": chunks},
    )
    return True


async def worker_loop(storage: ObjectStorage, embedder: Embedder, stop: asyncio.Event) -> None:
    settings = get_settings()
    logger.info("Ingestion worker started")
    while not stop.is_set():
        try:
            worked = await run_one(storage, embedder, settings)
        except Exception:  # noqa: BLE001 - keep the loop alive across DB blips
            logger.exception("Worker iteration failed")
            worked = False
        if not worked:
            try:
                await asyncio.wait_for(stop.wait(), timeout=settings.ingestion_poll_seconds)
            except TimeoutError:
                pass
    logger.info("Ingestion worker stopped")


def main() -> None:  # pragma: no cover - process entrypoint
    from app.core.storage import get_storage
    from app.rag.embeddings import get_embedder

    logging.basicConfig(level=logging.INFO)
    asyncio.run(worker_loop(get_storage(), get_embedder(), asyncio.Event()))


if __name__ == "__main__":  # pragma: no cover
    main()
