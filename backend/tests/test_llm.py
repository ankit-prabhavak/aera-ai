"""LLM layer tests against a stub OpenAI-compatible server (httpx MockTransport).

These prove retry/backoff/fallback/streaming logic. They do NOT prove compatibility with any
live provider: the sandbox had no network access to OpenRouter, Groq or Gemini.
"""

import json

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import get_settings
from app.llm.base import (
    ChatMessage,
    LLMAuthError,
    LLMBadResponse,
    LLMRateLimited,
    LLMServiceError,
    LLMTimeout,
    ModelUnavailable,
    UsageEvent,
)
from app.llm.factory import build_router
from app.llm.openai_compat import OpenAICompatProvider
from app.llm.router import LLMRouter
from app.utils.cache import TTLCache

MSGS = [ChatMessage("user", "hello there")]
KEY = "sk-test-SECRET-key-123"


def ok_body(text="Hi!", model="m1", usage=True):
    body = {"model": model, "choices": [{"message": {"role": "assistant", "content": text}}]}
    if usage:
        body["usage"] = {"prompt_tokens": 11, "completion_tokens": 7}
    return body


class Stub:
    """Scripted responses, consumed one per request. Callables may raise to simulate transport errors."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item

    @property
    def calls(self):
        return len(self.requests)

    def json(self, i=-1):
        return json.loads(self.requests[i].content)


def jr(status, body=None, headers=None):
    return httpx.Response(status, json=body if body is not None else {"error": {"message": "x"}}, headers=headers)


def provider(stub, retries=3, sleeps=None):
    async def fake_sleep(s):
        if sleeps is not None:
            sleeps.append(s)

    return OpenAICompatProvider(
        name="test",
        base_url="https://llm.example/v1",
        api_key=KEY,
        max_retries=retries,
        backoff_base=1.0,
        client=httpx.AsyncClient(transport=httpx.MockTransport(stub)),
        sleep=fake_sleep,
    )


async def run(p, **kw):
    return await p.complete(MSGS, model="m1", max_tokens=50, temperature=0.0, **kw)


# ---- provider: completion --------------------------------------------------------


async def test_success_parses_text_usage_and_sends_auth():
    stub = Stub(jr(200, ok_body()))
    result = await run(provider(stub))
    assert result.text == "Hi!" and result.model == "m1" and result.provider == "test"
    assert (result.usage.prompt_tokens, result.usage.completion_tokens, result.usage.estimated) == (11, 7, False)
    assert stub.requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert stub.json()["messages"] == [{"role": "user", "content": "hello there"}]


async def test_missing_usage_is_estimated_and_flagged():
    result = await run(provider(Stub(jr(200, ok_body(usage=False)))))
    assert result.usage.estimated is True and result.usage.prompt_tokens >= 1


async def test_429_retries_with_retry_after_then_succeeds():
    sleeps: list[float] = []
    stub = Stub(jr(429, headers={"retry-after": "2"}), jr(200, ok_body()))
    result = await run(provider(stub, sleeps=sleeps))
    assert result.text == "Hi!" and stub.calls == 2 and sleeps == [2.0]


async def test_backoff_grows_exponentially_and_gives_up_as_rate_limited():
    sleeps: list[float] = []
    stub = Stub(jr(429))
    with pytest.raises(LLMRateLimited):
        await run(provider(stub, retries=3, sleeps=sleeps))
    assert stub.calls == 4 and len(sleeps) == 3
    assert 0.7 <= sleeps[0] <= 1.3 and 1.4 <= sleeps[1] <= 2.6 and 2.9 <= sleeps[2] <= 5.1  # ~1s, 2s, 4s with jitter


async def test_retry_after_is_capped():
    sleeps: list[float] = []
    with pytest.raises(LLMRateLimited):
        await run(provider(Stub(jr(429, headers={"retry-after": "9999"})), retries=1, sleeps=sleeps))
    assert sleeps == [30.0]


async def test_5xx_is_retried_then_reported_as_unavailable():
    stub = Stub(jr(503), jr(502), jr(200, ok_body()))
    assert (await run(provider(stub))).text == "Hi!" and stub.calls == 3
    with pytest.raises(LLMServiceError):
        await run(provider(Stub(jr(500)), retries=1))


async def test_timeouts_are_retried_then_raise_timeout():
    stub = Stub(httpx.ReadTimeout("slow"), jr(200, ok_body()))
    assert (await run(provider(stub))).text == "Hi!"
    with pytest.raises(LLMTimeout):
        await run(provider(Stub(httpx.ReadTimeout("slow")), retries=2))


async def test_transport_errors_become_service_errors():
    with pytest.raises(LLMServiceError):
        await run(provider(Stub(httpx.ConnectError("refused")), retries=1))


async def test_auth_failure_is_not_retried_and_never_leaks_the_key():
    stub = Stub(jr(401, {"error": {"message": f"bad key {KEY}"}}))
    with pytest.raises(LLMAuthError) as exc:
        await run(provider(stub))
    assert stub.calls == 1
    assert KEY not in str(exc.value) and KEY not in exc.value.user_message


async def test_unknown_model_raises_model_unavailable():
    with pytest.raises(ModelUnavailable):
        await run(provider(Stub(jr(404, {"error": {"message": "No endpoints found for m1"}}))))
    with pytest.raises(ModelUnavailable):
        await run(provider(Stub(jr(400, {"error": {"message": "The model `m1` does not exist"}}))))


async def test_error_embedded_in_a_200_is_treated_as_transient():
    stub = Stub(jr(200, {"error": {"code": 429, "message": "upstream rate limited"}}), jr(200, ok_body()))
    assert (await run(provider(stub))).text == "Hi!" and stub.calls == 2


async def test_embedded_model_error_in_a_200_raises_model_unavailable():
    with pytest.raises(ModelUnavailable):
        await run(provider(Stub(jr(200, {"error": {"code": 404, "message": "No endpoints found for m1"}}))))


@pytest.mark.parametrize("body", [{"choices": []}, {"choices": [{"message": {"content": "  "}}]}, {"nope": 1}, []])
async def test_malformed_or_empty_responses_are_bad_responses(body):
    with pytest.raises(LLMBadResponse):
        await run(provider(Stub(jr(200, body))))


async def test_json_mode_sends_response_format_and_falls_back_when_unsupported():
    stub = Stub(
        jr(400, {"error": {"message": "response_format is not supported by this model"}}), jr(200, ok_body("{}"))
    )
    result = await run(provider(stub), json_mode=True)
    assert result.text == "{}" and stub.calls == 2
    assert "response_format" in stub.json(0) and "response_format" not in stub.json(1)


# ---- provider: streaming -----------------------------------------------------------


def sse(*events, done=True, comment=True):
    lines = [": PROCESSING\n\n"] if comment else []
    for e in events:
        lines.append(f"data: {json.dumps(e)}\n\n")
    if done:
        lines.append("data: [DONE]\n\n")
    return httpx.Response(200, content="".join(lines).encode(), headers={"content-type": "text/event-stream"})


def delta(text):
    return {"choices": [{"delta": {"content": text}}]}


async def collect(p):
    return [c async for c in p.stream(MSGS, model="m1", max_tokens=50, temperature=0.0)]


async def test_stream_yields_deltas_then_usage():
    stub = Stub(sse(delta("Hel"), delta("lo"), {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}))
    chunks = await collect(provider(stub))
    assert "".join(c.delta for c in chunks) == "Hello"
    assert chunks[-1].usage and chunks[-1].usage.completion_tokens == 2 and not chunks[-1].usage.estimated
    assert stub.json()["stream"] is True and stub.json()["stream_options"] == {"include_usage": True}


async def test_stream_estimates_usage_when_absent():
    chunks = await collect(provider(Stub(sse(delta("some text here")))))
    assert chunks[-1].usage and chunks[-1].usage.estimated


async def test_stream_open_is_retried_but_auth_error_is_not():
    stub = Stub(jr(503), sse(delta("ok")))
    assert "".join(c.delta for c in await collect(provider(stub))) == "ok" and stub.calls == 2
    with pytest.raises(LLMAuthError):
        await collect(provider(Stub(jr(401))))


async def test_stream_with_no_tokens_is_a_bad_response():
    with pytest.raises(LLMBadResponse):
        await collect(provider(Stub(sse())))


async def test_list_models_detects_free_models():
    body = {
        "data": [
            {"id": "a/free:free", "pricing": {"prompt": "0", "completion": "0"}},
            {"id": "b/paid", "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
            {"id": "c/unknown"},
        ]
    }
    models = {m.id: m.free for m in await provider(Stub(jr(200, body))).list_models()}
    assert models == {"a/free:free": True, "b/paid": False, "c/unknown": None}


# ---- router -------------------------------------------------------------------------


def models_stub(by_model: dict[str, httpx.Response | Exception]):
    def handler(request: httpx.Request) -> httpx.Response:
        outcome = by_model[json.loads(request.content)["model"]]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return handler


def router(by_model, strong, fast=None, retries=0):
    return LLMRouter(provider(models_stub(by_model), retries=retries), strong_models=strong, fast_models=fast)


async def test_router_falls_back_when_a_model_is_unavailable_and_records_every_attempt():
    events: list[UsageEvent] = []

    async def recorder(e):
        events.append(e)

    r = router(
        {"dead": jr(404, {"error": {"message": "gone"}}), "live": jr(200, ok_body("from live", model="live"))},
        strong=["dead", "live"],
    )
    result = await r.complete(MSGS, operation="generation", recorder=recorder)
    assert result.text == "from live"
    assert [(e.model, e.success, e.error_code) for e in events] == [
        ("dead", False, "model_unavailable"),
        ("live", True, None),
    ]
    assert events[1].usage.prompt_tokens == 11 and events[1].operation == "generation"


async def test_router_falls_back_on_rate_limit_but_stops_on_auth_error():
    r = router({"a": jr(429), "b": jr(200, ok_body("b ok", model="b"))}, strong=["a", "b"])
    assert (await r.complete(MSGS, operation="x")).text == "b ok"
    r = router({"a": jr(401), "b": jr(200, ok_body())}, strong=["a", "b"])
    with pytest.raises(LLMAuthError):
        await r.complete(MSGS, operation="x")


async def test_router_raises_last_error_when_every_model_fails():
    r = router({"a": jr(429), "b": jr(503)}, strong=["a", "b"])
    with pytest.raises(LLMServiceError):
        await r.complete(MSGS, operation="x")


async def test_fast_tier_prefers_fast_model_then_strong_models():
    r = router(
        {"small": jr(200, ok_body(model="small")), "big": jr(200, ok_body(model="big"))}, strong=["big"], fast=["small"]
    )
    assert r.candidates("fast") == ["small", "big"] and r.candidates("strong") == ["big"]
    assert (await r.complete(MSGS, operation="x", tier="fast")).model == "small"


class Verdict(BaseModel):
    category: str
    needs_retrieval: bool


async def test_complete_json_handles_code_fences_and_prose():
    fenced = 'Sure!\n```json\n{"category": "factual", "needs_retrieval": true}\n```'
    r = router({"m": jr(200, ok_body(fenced))}, strong=["m"])
    assert await r.complete_json(MSGS, Verdict, operation="query_analysis") == Verdict(
        category="factual", needs_retrieval=True
    )


@pytest.mark.parametrize(
    "text", ["not json at all", '{"category": "factual"}', '{"category": 5, "needs_retrieval": "maybe"}']
)
async def test_complete_json_rejects_invalid_structured_output(text):
    r = router({"m": jr(200, ok_body(text))}, strong=["m"])
    with pytest.raises(LLMBadResponse):
        await r.complete_json(MSGS, Verdict, operation="query_analysis")


async def test_router_stream_falls_back_before_first_token_only():
    events: list[UsageEvent] = []

    async def recorder(e):
        events.append(e)

    r = router({"a": jr(503), "b": sse(delta("x"), delta("y"))}, strong=["a", "b"])
    out = [c async for c in r.stream(MSGS, operation="generation", recorder=recorder)]
    assert "".join(c.delta for c in out) == "xy"
    assert [(e.model, e.success) for e in events] == [("a", False), ("b", True)]


async def test_router_stream_does_not_restart_after_tokens_were_sent():
    class Dying:
        name = "t"

        async def stream(self, *a, **k):
            from app.llm.base import StreamChunk

            yield StreamChunk(delta="partial")
            raise LLMServiceError()

    r = LLMRouter(Dying(), strong_models=["a", "b"])  # type: ignore[arg-type]
    got = []
    with pytest.raises(LLMServiceError):
        async for c in r.stream(MSGS, operation="g"):
            got.append(c.delta)
    assert got == ["partial"]


async def test_recorder_failure_never_breaks_an_answer():
    async def broken(_e):
        raise RuntimeError("db down")

    r = router({"m": jr(200, ok_body())}, strong=["m"])
    assert (await r.complete(MSGS, operation="x", recorder=broken)).text == "Hi!"


# ---- factory / cache ---------------------------------------------------------------------


def test_router_is_none_without_key_or_model_so_the_app_degrades_cleanly():
    base = get_settings().model_copy(
        update={"llm_provider": "openrouter", "openrouter_api_key": None, "llm_model": None}
    )
    assert build_router(base) is None
    from pydantic import SecretStr

    assert build_router(base.model_copy(update={"openrouter_api_key": SecretStr("k")})) is None  # key but no model
    assert build_router(base.model_copy(update={"llm_model": "m"})) is None  # model but no key


def test_router_built_from_config_with_fallbacks_and_provider_presets():
    from pydantic import SecretStr

    s = get_settings().model_copy(
        update={
            "llm_provider": "groq",
            "groq_api_key": SecretStr("k"),
            "llm_model": "big",
            "llm_fast_model": "small",
            "llm_fallback_models": ["backup"],
        }
    )
    r = build_router(s)
    assert r is not None and r.provider.name == "groq"
    assert r.candidates("strong") == ["big", "backup"] and r.candidates("fast") == ["small", "big", "backup"]
    assert r.provider._base_url == "https://api.groq.com/openai/v1"  # type: ignore[attr-defined]


def test_settings_accept_the_specified_env_names(monkeypatch):
    from app.core.config import Settings

    monkeypatch.setenv("OPENROUTER_MODEL", "vendor/some-model")
    monkeypatch.setenv("LLM_FALLBACK_MODELS", "a/one, b/two")
    s = Settings()  # type: ignore[call-arg]
    assert s.llm_model == "vendor/some-model" and s.llm_fallback_models == ["a/one", "b/two"]


def test_ttl_cache_expiry_and_lru_eviction(monkeypatch):
    import app.utils.cache as cache_mod

    now = [1000.0]
    monkeypatch.setattr(cache_mod.time, "monotonic", lambda: now[0])
    c: TTLCache[int] = TTLCache(max_items=2, ttl_seconds=10)
    c.set("a", 1)
    c.set("b", 2)
    assert c.get("a") == 1
    c.set("c", 3)  # evicts least recently used: "b"
    assert c.get("b") is None and c.get("a") == 1 and c.get("c") == 3
    now[0] += 11
    assert c.get("a") is None and len(c) <= 2
