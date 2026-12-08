"""Embedding provider abstraction.

Documents and queries must be embedded by the same model. Every chunk stores the model
name that produced its vector, and `Embedder.dimension` is checked against the database
column width, so a mismatch fails loudly instead of silently degrading retrieval.
"""

import asyncio
import threading
from functools import lru_cache
from typing import Protocol

from app.core.config import Settings, get_settings


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    """Local Hugging Face model: indexing costs no API credits.

    The model loads lazily on first use (it is large) and encoding is CPU-bound and
    synchronous, so async callers use `aembed_documents`, which runs in a thread.
    BGE models are trained with an instruction prefix on the query side only.
    """

    _QUERY_PREFIX = "Represent this sentence for searching relevant passages: "

    def __init__(self, model_name: str, dimension: int, batch_size: int) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self._batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    def _load(self):  # type: ignore[no-untyped-def]
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        from sentence_transformers import SentenceTransformer
                    except ImportError as exc:
                        raise EmbeddingError(
                            "sentence-transformers is not installed. Run: pip install -r requirements-ml.txt"
                        ) from exc
                    try:
                        model = SentenceTransformer(self.model_name)
                    except Exception as exc:  # network, missing model, corrupt cache
                        raise EmbeddingError(f"Could not load embedding model '{self.model_name}'") from exc
                    actual = model.get_sentence_embedding_dimension()
                    if actual != self.dimension:
                        raise EmbeddingError(
                            f"Model '{self.model_name}' produces {actual}-dim vectors but "
                            f"EMBEDDING_DIM={self.dimension} (the database column width)"
                        )
                    self._model = model
        return self._model

    def _encode(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.encode(texts, batch_size=self._batch_size, normalize_embeddings=True, show_progress_bar=False)
        return [[float(x) for x in row] for row in vectors]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts) if texts else []

    def embed_query(self, text: str) -> list[float]:
        prefix = self._QUERY_PREFIX if "bge" in self.model_name.lower() else ""
        return self._encode([prefix + text])[0]


async def aembed_documents(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors = await asyncio.to_thread(embedder.embed_documents, texts)
    if len(vectors) != len(texts) or any(len(v) != embedder.dimension for v in vectors):
        raise EmbeddingError("Embedder returned vectors of unexpected count or dimension")
    return vectors


def build_embedder(settings: Settings) -> Embedder:
    return SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_dim, settings.embedding_batch_size)


@lru_cache
def get_embedder() -> Embedder:
    from app.models.document import EMBEDDING_DIM

    settings = get_settings()
    if settings.embedding_dim != EMBEDDING_DIM:
        raise EmbeddingError(
            f"EMBEDDING_DIM={settings.embedding_dim} does not match the database column vector({EMBEDDING_DIM}); "
            "add a migration and re-index to change dimensions"
        )
    return build_embedder(settings)
