"""Model selection and fallback on top of a provider.

Tiers: "fast" (small model for classification, cheap) and "strong" (generation, analysis).
If a model is unavailable, rate limited or erroring, the next candidate is tried. Only auth
errors stop the chain immediately (every model would fail the same way). Every attempt is
reported through `recorder` so token use, latency and failures are all visible.
"""

import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Literal, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.base import (
    ChatMessage,
    LLMAuthError,
    LLMBadResponse,
    LLMError,
    LLMNotConfigured,
    LLMProvider,
    LLMResult,
    StreamChunk,
    Usage,
    UsageEvent,
)

logger = logging.getLogger("aera.llm")

Tier = Literal["fast", "strong"]
Recorder = Callable[[UsageEvent], Awaitable[None]]
T = TypeVar("T", bound=BaseModel)


class LLMRouter:
    def __init__(
        self, provider: LLMProvider, *, strong_models: list[str], fast_models: list[str] | None = None
    ) -> None:
        if not strong_models:
            raise LLMNotConfigured()
        self.provider = provider
        self._strong = list(dict.fromkeys(strong_models))
        self._fast = list(dict.fromkeys([*(fast_models or []), *self._strong]))

    def candidates(self, tier: Tier) -> list[str]:
        return list(self._fast if tier == "fast" else self._strong)

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        operation: str,
        tier: Tier = "strong",
        max_tokens: int = 1024,
        temperature: float = 0.1,
        json_mode: bool = False,
        recorder: Recorder | None = None,
    ) -> LLMResult:
        last: LLMError | None = None
        for model in self.candidates(tier):
            try:
                result = await self.provider.complete(
                    messages, model=model, max_tokens=max_tokens, temperature=temperature, json_mode=json_mode
                )
            except LLMError as exc:
                last = exc
                await self._record(
                    recorder, UsageEvent(self.provider.name, model, operation, success=False, error_code=exc.code)
                )
                if isinstance(exc, LLMAuthError):
                    raise
                logger.warning("Model %s failed (%s); trying next candidate", model, exc.code)
                continue
            await self._record(
                recorder,
                UsageEvent(self.provider.name, result.model, operation, result.usage, result.latency_ms),
            )
            return result
        assert last is not None  # candidates() is never empty  # noqa: S101
        raise last

    async def complete_json(
        self,
        messages: list[ChatMessage],
        schema: type[T],
        *,
        operation: str,
        tier: Tier = "fast",
        max_tokens: int = 512,
        recorder: Recorder | None = None,
    ) -> T:
        result = await self.complete(
            messages,
            operation=operation,
            tier=tier,
            max_tokens=max_tokens,
            temperature=0.0,
            json_mode=True,
            recorder=recorder,
        )
        try:
            return schema.model_validate(json.loads(_extract_json(result.text)))
        except (ValueError, ValidationError) as exc:
            raise LLMBadResponse() from exc

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        operation: str,
        tier: Tier = "strong",
        max_tokens: int = 1024,
        temperature: float = 0.1,
        recorder: Recorder | None = None,
    ) -> AsyncIterator[StreamChunk]:
        """Falls back across models only until the first token is produced."""
        import time

        last: LLMError | None = None
        for model in self.candidates(tier):
            started = time.monotonic()
            produced = False
            usage: Usage | None = None
            try:
                async for chunk in self.provider.stream(
                    messages, model=model, max_tokens=max_tokens, temperature=temperature
                ):
                    if chunk.usage is not None:
                        usage = chunk.usage
                        continue
                    produced = True
                    yield chunk
            except LLMError as exc:
                last = exc
                await self._record(
                    recorder, UsageEvent(self.provider.name, model, operation, success=False, error_code=exc.code)
                )
                if produced or isinstance(exc, LLMAuthError):
                    raise
                continue
            await self._record(
                recorder,
                UsageEvent(
                    self.provider.name, model, operation, usage or Usage(), int((time.monotonic() - started) * 1000)
                ),
            )
            yield StreamChunk(usage=usage)
            return
        assert last is not None  # noqa: S101
        raise last

    @staticmethod
    async def _record(recorder: Recorder | None, event: UsageEvent) -> None:
        if recorder is None:
            return
        try:
            await recorder(event)
        except Exception:  # noqa: BLE001 - accounting must never break an answer
            logger.exception("Failed to record model usage")


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _extract_json(text: str) -> str:
    """Models often wrap JSON in code fences or add prose; take the outermost object."""
    cleaned = _FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found")
    return cleaned[start : end + 1]
