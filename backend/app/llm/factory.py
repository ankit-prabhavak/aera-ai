from functools import lru_cache

from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.llm.openai_compat import OpenAICompatProvider
from app.llm.router import LLMRouter

# Presets for OpenAI-compatible endpoints. Models are never preset: they come from config.
_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}


def _api_key(settings: Settings) -> SecretStr | None:
    return {
        "openrouter": settings.openrouter_api_key,
        "groq": settings.groq_api_key,
        "gemini": settings.gemini_api_key,
        "custom": settings.custom_llm_api_key,
    }[settings.llm_provider]


def build_provider(settings: Settings) -> OpenAICompatProvider | None:
    key = _api_key(settings)
    base_url = settings.llm_base_url or _BASE_URLS.get(settings.llm_provider)
    if key is None or not key.get_secret_value() or not base_url:
        return None
    headers = {"X-Title": "AERA"} if settings.llm_provider == "openrouter" else {}
    return OpenAICompatProvider(
        name=settings.llm_provider,
        base_url=base_url,
        api_key=key.get_secret_value(),
        timeout=settings.llm_timeout_seconds,
        max_retries=settings.llm_max_retries,
        backoff_base=settings.llm_backoff_base_seconds,
        extra_headers=headers,
    )


def build_router(settings: Settings) -> LLMRouter | None:
    """None means the assistant runs in degraded (retrieval-only) mode."""
    provider = build_provider(settings)
    if provider is None or not settings.llm_model:
        return None
    return LLMRouter(
        provider,
        strong_models=[settings.llm_model, *settings.llm_fallback_models],
        fast_models=[settings.llm_fast_model] if settings.llm_fast_model else None,
    )


@lru_cache
def get_llm() -> LLMRouter | None:
    return build_router(get_settings())
