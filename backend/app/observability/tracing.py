"""Opt-in LangSmith tracing that records metadata only.

AERA handles confidential documents, so traces never carry questions, answers, passages, prompts
or document names. Three layers enforce that:
1. `safe_metadata` is an allowlist: only known scalar fields (category, counts, timings, warning
   codes) are ever attached to a run.
2. The client is built with hide_inputs/hide_outputs that discard everything, so nothing
   passed by mistake (or captured by auto-instrumentation) leaves the process.
3. When tracing is enabled, LANGSMITH_HIDE_INPUTS/OUTPUTS are forced to "true" in the process
   environment, which covers LangGraph/LangChain's own auto-tracing of workflow state.

Disabled (the default) means no client is created and every function here is a no-op.
Failures to reach LangSmith are logged and never affect a request.
"""

import logging
import os
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from app.core.config import Settings, get_settings

logger = logging.getLogger("aera.tracing")

_SCALAR_KEYS = frozenset(
    {"category", "grounded", "degraded", "sources", "model", "rerank", "analysis_source", "context_tokens",
     "interrupted", "error", "outcome", "operation", "documents", "chunks", "questions"}
)  # fmt: skip
_LIST_KEYS = frozenset({"warnings", "injection_categories", "output_flags"})
_TIMING_KEYS = frozenset({"total_ms", "analysis_ms", "retrieval_ms", "generation_ms"})
_MAX_STR = 80


def tracing_enabled(settings: Settings) -> bool:
    return bool(settings.langsmith_tracing and settings.langsmith_api_key)


def _scalar(value: Any) -> bool | int | float | str | None:
    if isinstance(value, bool | int | float):
        return value
    if isinstance(value, str):
        return value[:_MAX_STR]
    return None


def safe_metadata(meta: dict[str, Any]) -> dict[str, Any]:
    """Allowlisted, scalar-only view of a run's metadata. Anything else is dropped."""
    out: dict[str, Any] = {}
    for key in _SCALAR_KEYS:
        if key in meta and (val := _scalar(meta[key])) is not None:
            out[key] = val
    for key in _LIST_KEYS:
        raw = meta.get(key)
        if isinstance(raw, list | tuple):
            out[key] = [str(v)[:_MAX_STR] for v in raw[:20] if isinstance(v, str | int)]
    timings = meta.get("timings")
    if isinstance(timings, dict):
        for key in _TIMING_KEYS:
            if isinstance(timings.get(key), int | float):
                out[key] = timings[key]
    return out


def configure(settings: Settings | None = None) -> bool:
    """Call once at startup. Returns whether tracing is active."""
    settings = settings or get_settings()
    if not tracing_enabled(settings):
        return False
    os.environ["LANGSMITH_HIDE_INPUTS"] = "true"
    os.environ["LANGSMITH_HIDE_OUTPUTS"] = "true"
    logger.info("LangSmith tracing enabled (metadata only; inputs and outputs are hidden)")
    return True


@lru_cache
def _client() -> Any:
    from langsmith import Client

    settings = get_settings()
    if settings.langsmith_api_key is None:  # callers check tracing_enabled first
        raise RuntimeError("LANGSMITH_API_KEY is not set")
    return Client(
        api_key=settings.langsmith_api_key.get_secret_value(),
        api_url=settings.langsmith_endpoint,
        hide_inputs=lambda _inputs: {},
        hide_outputs=lambda _outputs: {},
    )


def record_run(name: str, meta: dict[str, Any], *, duration_ms: float | None = None, run_type: str = "chain") -> bool:
    """Record one finished unit of work as a LangSmith run holding only safe metadata."""
    settings = get_settings()
    if not tracing_enabled(settings):
        return False
    try:
        end = datetime.now(UTC)
        start = end - timedelta(milliseconds=duration_ms or 0)
        _client().create_run(
            name=name,
            inputs={},
            outputs={},
            run_type=run_type,
            project_name=settings.langsmith_project,
            start_time=start,
            end_time=end,
            extra={"metadata": safe_metadata(meta)},
        )
    except Exception:  # noqa: BLE001 - observability must never break a request
        logger.warning("LangSmith run was not recorded", exc_info=True)
        return False
    return True
