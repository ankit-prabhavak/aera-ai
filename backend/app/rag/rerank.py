"""Optional cross-encoder reranking of the fused candidates.

A cross-encoder reads (query, passage) together and is more accurate than the bi-encoder used for
retrieval, but too slow to run over everything, so it only reorders the short fused list. If it
is not configured or cannot load, retrieval continues in fused order and the status says so.
"""

import asyncio
import logging
import threading
from typing import Protocol

from app.rag.retrieval import RetrievedChunk

logger = logging.getLogger("aera.rag")


class Reranker(Protocol):
    name: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):  # type: ignore[no-untyped-def]
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import CrossEncoder

                    self._model = CrossEncoder(self.name)
        return self._model

    def score(self, query: str, passages: list[str]) -> list[float]:
        scores = self._load().predict([(query, p) for p in passages], show_progress_bar=False)
        return [float(s) for s in scores]


async def rerank(
    reranker: Reranker | None, query: str, chunks: list[RetrievedChunk]
) -> tuple[list[RetrievedChunk], str]:
    """Returns (chunks, status) where status is 'applied', 'disabled' or 'unavailable'."""
    if reranker is None:
        return chunks, "disabled"
    if len(chunks) < 2:
        return chunks, "applied"
    try:
        scores = await asyncio.to_thread(reranker.score, query, [c.content for c in chunks])
    except Exception:  # noqa: BLE001 - missing dependency, offline model hub, OOM: degrade, don't fail the question
        logger.warning("Reranker unavailable; keeping fused order", exc_info=True)
        return chunks, "unavailable"
    for chunk, score in zip(chunks, scores, strict=True):
        chunk.rerank_score = score
    return sorted(chunks, key=lambda c: c.rerank_score or 0.0, reverse=True), "applied"


def build_reranker(model_name: str | None) -> Reranker | None:
    return CrossEncoderReranker(model_name) if model_name else None
