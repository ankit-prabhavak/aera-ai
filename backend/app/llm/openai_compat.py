"""Client for OpenAI-compatible chat APIs (OpenRouter, Groq, Gemini's compat endpoint, vLLM...).

Reliability behaviour:
- timeouts, transport errors, HTTP 429 and 5xx are retried with exponential backoff + jitter,
  honouring Retry-After (capped); auth failures and malformed requests are not retried
- unknown/removed models raise ModelUnavailable so the router can fall back
- error messages never include API keys, prompts or provider response bodies
"""

import asyncio
import json
import logging
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from app.llm.base import (
    ChatMessage,
    LLMAuthError,
    LLMBadResponse,
    LLMRateLimited,
    LLMResult,
    LLMServiceError,
    LLMTimeout,
    ModelInfo,
    ModelUnavailable,
    StreamChunk,
    Usage,
    estimate_tokens,
)

logger = logging.getLogger("aera.llm")

_MAX_RETRY_AFTER = 30.0


class OpenAICompatProvider:
    def __init__(
        self,
        *,
        name: str,
        base_url: str,
        api_key: str,
        timeout: float = 60.0,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        extra_headers: dict[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.name = name
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._sleep = sleep
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            **(extra_headers or {}),
        }
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10.0))

    # ---- helpers ---------------------------------------------------------------

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), _MAX_RETRY_AFTER)
            except ValueError:
                pass
        return float(self._backoff_base * (2**attempt) * (0.75 + random.random() * 0.5))  # noqa: S311 - jitter only

    @staticmethod
    def _error_text(response: httpx.Response) -> str:
        try:
            body = response.json()
            err = body.get("error", body) if isinstance(body, dict) else body
            return str(err.get("message", err) if isinstance(err, dict) else err).lower()
        except ValueError:
            return response.text[:200].lower()

    def _classify(self, status: int, text: str, json_mode: bool) -> type[Exception] | None:
        """Map a non-success status to an exception class, or None if the call should be retried."""
        if status in (401, 403):
            return LLMAuthError
        if status == 404 or (status in (400, 422) and "model" in text and not json_mode):
            return ModelUnavailable
        if status == 429 or status >= 500 or status == 408:
            return None
        return LLMBadResponse

    def _payload(self, messages: list[ChatMessage], model: str, max_tokens: int, temperature: float) -> dict[str, Any]:
        return {
            "model": model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

    @staticmethod
    def _usage(body: dict[str, Any], prompt_text: str, output_text: str) -> Usage:
        raw = body.get("usage") or {}
        if "prompt_tokens" in raw and "completion_tokens" in raw:
            return Usage(int(raw["prompt_tokens"]), int(raw["completion_tokens"]))
        return Usage(estimate_tokens(prompt_text), estimate_tokens(output_text), estimated=True)

    # ---- completion -------------------------------------------------------------

    async def complete(
        self, messages: list[ChatMessage], *, model: str, max_tokens: int, temperature: float, json_mode: bool = False
    ) -> LLMResult:
        payload = self._payload(messages, model, max_tokens, temperature)
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        started = time.monotonic()
        last: Exception | None = None
        for attempt in range(self._max_retries + 1):
            retry_after: str | None = None
            try:
                response = await self._client.post(
                    f"{self._base_url}/chat/completions", json=payload, headers=self._headers
                )
            except httpx.TimeoutException as exc:
                last = LLMTimeout()
                logger.warning("LLM timeout provider=%s model=%s attempt=%d", self.name, model, attempt + 1)
                del exc
            except httpx.TransportError:
                last = LLMServiceError()
                logger.warning("LLM transport error provider=%s model=%s attempt=%d", self.name, model, attempt + 1)
            else:
                if response.status_code == 200:
                    result = self._parse(response, model, messages, started)
                    if result is not None:
                        return result
                    last = LLMServiceError()  # 200 carrying an embedded error: treat as transient
                else:
                    text = self._error_text(response)
                    if json_mode and response.status_code == 400 and "response_format" in text:
                        payload.pop("response_format", None)  # model lacks JSON mode: retry without it
                        json_mode = False
                        continue
                    exc_class = self._classify(response.status_code, text, json_mode)
                    if exc_class is not None:
                        raise exc_class()
                    retry_after = response.headers.get("retry-after")
                    last = LLMRateLimited() if response.status_code == 429 else LLMServiceError()
                    logger.warning(
                        "LLM retryable status=%s provider=%s model=%s attempt=%d",
                        response.status_code,
                        self.name,
                        model,
                        attempt + 1,
                    )
            if attempt < self._max_retries:
                await self._sleep(self._delay(attempt, retry_after))
        assert last is not None  # loop ran at least once  # noqa: S101
        raise last

    def _parse(
        self, response: httpx.Response, model: str, messages: list[ChatMessage], started: float
    ) -> LLMResult | None:
        try:
            body = response.json()
        except ValueError as exc:
            raise LLMBadResponse() from exc
        if not isinstance(body, dict):
            raise LLMBadResponse()
        if "error" in body and not body.get("choices"):
            code = str((body["error"] or {}).get("code", "")) if isinstance(body["error"], dict) else ""
            text = str(body["error"]).lower()
            if code in ("401", "403"):
                raise LLMAuthError()
            if code == "404" or "no endpoints found" in text or "model" in text and "not" in text:
                raise ModelUnavailable()
            return None  # e.g. upstream 429/5xx reported inside a 200: retry
        try:
            text_out = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMBadResponse() from exc
        if not isinstance(text_out, str) or not text_out.strip():
            raise LLMBadResponse()
        prompt_text = "\n".join(m.content for m in messages)
        return LLMResult(
            text=text_out,
            usage=self._usage(body, prompt_text, text_out),
            model=str(body.get("model") or model),
            provider=self.name,
            latency_ms=int((time.monotonic() - started) * 1000),
        )

    # ---- streaming ----------------------------------------------------------------

    async def stream(
        self, messages: list[ChatMessage], *, model: str, max_tokens: int, temperature: float
    ) -> AsyncIterator[StreamChunk]:
        """Yields text deltas. Opening the stream is retried like a normal call; once tokens have
        been yielded a failure cannot be retried (the caller already holds partial output)."""
        payload = self._payload(messages, model, max_tokens, temperature)
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        prompt_text = "\n".join(m.content for m in messages)
        last: Exception | None = None
        for attempt in range(self._max_retries + 1):
            retry_after: str | None = None
            try:
                async with self._client.stream(
                    "POST", f"{self._base_url}/chat/completions", json=payload, headers=self._headers
                ) as response:
                    if response.status_code != 200:
                        await response.aread()
                        text = self._error_text(response)
                        exc_class = self._classify(response.status_code, text, False)
                        if exc_class is not None:
                            raise exc_class()
                        retry_after = response.headers.get("retry-after")
                        last = LLMRateLimited() if response.status_code == 429 else LLMServiceError()
                    else:
                        produced = ""
                        usage: Usage | None = None
                        try:
                            async for line in response.aiter_lines():
                                if not line.startswith("data:"):
                                    continue  # SSE comments / keep-alives
                                data = line[5:].strip()
                                if data == "[DONE]":
                                    break
                                try:
                                    event = json.loads(data)
                                except ValueError:
                                    continue
                                if isinstance(event, dict) and event.get("error") and not event.get("choices"):
                                    raise LLMServiceError()
                                if event.get("usage"):
                                    usage = self._usage(event, prompt_text, produced)
                                for choice in event.get("choices") or []:
                                    delta = (choice.get("delta") or {}).get("content")
                                    if delta:
                                        produced += delta
                                        yield StreamChunk(delta=delta)
                        except httpx.TimeoutException as exc:
                            raise LLMTimeout() from exc
                        except httpx.TransportError as exc:
                            raise LLMServiceError() from exc
                        if not produced:
                            raise LLMBadResponse()
                        yield StreamChunk(
                            usage=usage or Usage(estimate_tokens(prompt_text), estimate_tokens(produced), True)
                        )
                        return
            except httpx.TimeoutException:
                last = LLMTimeout()
            except httpx.TransportError:
                last = LLMServiceError()
            if attempt < self._max_retries:
                await self._sleep(self._delay(attempt, retry_after))
        assert last is not None  # noqa: S101
        raise last

    # ---- discovery ------------------------------------------------------------------

    async def list_models(self) -> list[ModelInfo]:
        try:
            response = await self._client.get(f"{self._base_url}/models", headers=self._headers)
        except httpx.HTTPError as exc:
            raise LLMServiceError() from exc
        if response.status_code in (401, 403):
            raise LLMAuthError()
        if response.status_code != 200:
            raise LLMServiceError()
        models: list[ModelInfo] = []
        for item in response.json().get("data", []):
            pricing = item.get("pricing")
            free = None
            if isinstance(pricing, dict) and "prompt" in pricing and "completion" in pricing:
                free = str(pricing["prompt"]) in ("0", "0.0") and str(pricing["completion"]) in ("0", "0.0")
            models.append(ModelInfo(id=str(item.get("id")), free=free))
        return models
