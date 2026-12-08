"""TEST-ONLY doubles. Nothing in `app/` imports this module.

HashingEmbedder is a deterministic bag-of-words embedder: texts sharing words get similar
vectors, so retrieval-order assertions are meaningful. It lets the pipeline, pgvector storage
and tenant filtering run for real without downloading a model. It says nothing about the
quality of the production Sentence Transformers model.
"""

import hashlib
import inspect
import math
import re

from app.rag.embeddings import EmbeddingError


class HashingEmbedder:
    model_name = "test-hashing-v1"
    dimension = 384

    def _vec(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            vec[int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class FlakyEmbedder(HashingEmbedder):
    """Fails the first `failures` calls with a transient error, then behaves normally."""

    def __init__(self, failures: int) -> None:
        self.remaining = failures
        self.calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        if self.remaining > 0:
            self.remaining -= 1
            raise EmbeddingError("embedding service unavailable")
        return super().embed_documents(texts)


class WrongDimensionEmbedder(HashingEmbedder):
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1] * 10 for _ in texts]


class FailingStorage:
    async def put(self, key: str, data: bytes, content_type: str) -> None:
        from app.core.storage import StorageError

        raise StorageError("boom")

    async def get(self, key: str) -> bytes:
        from app.core.storage import StorageError

        raise StorageError("boom")

    async def delete(self, key: str) -> None:
        return None


class ScriptedProvider:
    """TEST-ONLY LLM provider. `script` is called with the messages and returns the reply text;
    raise an LLMError subclass from it to simulate provider failure."""

    name = "scripted"

    def __init__(self, script) -> None:
        self.script = script
        self.calls: list[list] = []

    async def complete(self, messages, *, model, max_tokens, temperature, json_mode=False):
        from app.llm.base import LLMResult, Usage

        self.calls.append(messages)
        text = self.script(messages)
        if inspect.isawaitable(text):
            text = await text
        return LLMResult(text=text, usage=Usage(10, 5), model=model, provider=self.name, latency_ms=1)

    async def stream(self, messages, *, model, max_tokens, temperature):
        from app.llm.base import StreamChunk, Usage

        self.calls.append(messages)
        text = self.script(messages)
        for word in text.split(" "):
            yield StreamChunk(delta=word + " ")
        yield StreamChunk(usage=Usage(20, 8))

    async def list_models(self):
        return []
