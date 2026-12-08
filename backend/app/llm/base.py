"""Provider-independent LLM types. Business logic depends on these, never on a vendor SDK."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ChatMessage:
    role: str  # system | user | assistant
    content: str


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    estimated: bool = False  # True when the provider reported no usage and we approximated


@dataclass(frozen=True)
class LLMResult:
    text: str
    usage: Usage
    model: str
    provider: str
    latency_ms: int


@dataclass
class StreamChunk:
    delta: str = ""
    usage: Usage | None = None


@dataclass(frozen=True)
class ModelInfo:
    id: str
    free: bool | None  # None when the provider does not publish pricing


@dataclass
class UsageEvent:
    """Emitted for every attempt, successful or not, so analytics see failures and fallbacks."""

    provider: str
    model: str
    operation: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: int = 0
    success: bool = True
    error_code: str | None = None


class LLMError(Exception):
    code = "llm_error"
    # Safe to show to end users: never contains keys, prompts or provider response bodies.
    user_message = "The AI service returned an error."


class LLMNotConfigured(LLMError):
    code = "llm_not_configured"
    user_message = "No AI model is configured for this deployment."


class LLMAuthError(LLMError):
    code = "llm_auth_error"
    user_message = "The AI provider rejected the configured credentials."


class LLMRateLimited(LLMError):
    code = "llm_rate_limited"
    user_message = "The AI provider's rate limit or quota has been reached."


class ModelUnavailable(LLMError):
    code = "model_unavailable"
    user_message = "The configured AI model is currently unavailable."


class LLMTimeout(LLMError):
    code = "llm_timeout"
    user_message = "The AI provider timed out."


class LLMServiceError(LLMError):
    code = "llm_unavailable"
    user_message = "The AI provider is temporarily unavailable."


class LLMBadResponse(LLMError):
    code = "llm_bad_response"
    user_message = "The AI provider returned an unusable response."


class LLMProvider(Protocol):
    name: str

    async def complete(
        self, messages: list[ChatMessage], *, model: str, max_tokens: int, temperature: float, json_mode: bool = False
    ) -> LLMResult: ...

    def stream(
        self, messages: list[ChatMessage], *, model: str, max_tokens: int, temperature: float
    ) -> AsyncIterator[StreamChunk]: ...

    async def list_models(self) -> list[ModelInfo]: ...


def estimate_tokens(text: str) -> int:
    """Rough fallback (~4 characters per token) used only when the provider omits usage."""
    return max(1, len(text) // 4)
