"""LangSmith tracing is metadata-only and a strict no-op when disabled. The network call itself can't
be exercised offline, so these tests pin what would be sent and when."""

import os
from datetime import datetime

import pytest

from app.core.config import Settings, get_settings
from app.observability import tracing

SECRET_TEXT = "Employees accrue 22 days of leave; CEO salary is 2 million"


class FakeClient:
    def __init__(self) -> None:
        self.runs: list[dict] = []

    def create_run(self, **kw) -> None:
        self.runs.append(kw)


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key-not-real")
    get_settings.cache_clear()
    fake = FakeClient()
    monkeypatch.setattr(tracing, "_client", lambda: fake)
    yield fake
    get_settings.cache_clear()


def test_safe_metadata_keeps_only_allowlisted_scalars():
    meta = {
        "category": "factual", "grounded": True, "sources": 3, "model": "m1",
        "timings": {"total_ms": 120, "retrieval_ms": 30, "secret_ms": 1},
        "warnings": ["no_citations", "x" * 500],
        "question": SECRET_TEXT, "answer": SECRET_TEXT, "citations": [{"excerpt": SECRET_TEXT}],
        "nested": {"a": SECRET_TEXT}, "model_extra": object(),
    }  # fmt: skip
    out = tracing.safe_metadata(meta)
    assert out["category"] == "factual" and out["total_ms"] == 120 and out["retrieval_ms"] == 30
    assert "secret_ms" not in out and "question" not in out and "citations" not in out and "nested" not in out
    assert all(len(w) <= 80 for w in out["warnings"])
    assert SECRET_TEXT not in str(out)


def test_disabled_by_default_is_a_noop(monkeypatch):
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    get_settings.cache_clear()
    called = []
    monkeypatch.setattr(tracing, "_client", lambda: called.append(1))
    assert tracing.record_run("chat.query", {"category": "factual"}) is False
    assert called == []  # no client is even constructed
    assert tracing.configure() is False
    get_settings.cache_clear()


def test_tracing_needs_both_flag_and_key(monkeypatch):
    base = {"database_url": "postgresql+asyncpg://u:p@h/d", "jwt_secret_key": "x" * 40}
    assert tracing.tracing_enabled(Settings(**base, langsmith_tracing=True)) is False
    assert tracing.tracing_enabled(Settings(**base, langsmith_api_key="k")) is False
    assert tracing.tracing_enabled(Settings(**base, langsmith_tracing=True, langsmith_api_key="k")) is True


def test_record_run_sends_metadata_only(enabled):
    meta = {"category": "factual", "grounded": True, "timings": {"total_ms": 250}, "question": SECRET_TEXT}
    assert tracing.record_run("chat.query", meta, duration_ms=250) is True
    (run,) = enabled.runs
    assert run["inputs"] == {} and run["outputs"] == {} and run["name"] == "chat.query"
    assert run["extra"]["metadata"]["total_ms"] == 250
    assert SECRET_TEXT not in str(run)
    assert isinstance(run["start_time"], datetime) and run["end_time"] > run["start_time"]


def test_configure_forces_hidden_inputs_and_outputs(enabled, monkeypatch):
    monkeypatch.setenv("LANGSMITH_HIDE_INPUTS", "false")
    monkeypatch.setenv("LANGSMITH_HIDE_OUTPUTS", "false")  # registered so the test's env changes are undone
    assert tracing.configure() is True
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == "true" and os.environ["LANGSMITH_HIDE_OUTPUTS"] == "true"


def test_a_failing_langsmith_never_breaks_the_caller(enabled, monkeypatch):
    def boom(**_kw):
        raise ConnectionError("langsmith down")

    monkeypatch.setattr(enabled, "create_run", boom)
    assert tracing.record_run("chat.query", {"category": "factual"}) is False


def test_client_is_built_with_hiding_callbacks(enabled, monkeypatch):
    """_client() must construct the LangSmith client with callbacks that discard inputs and outputs.
    A recorder stands in for the SDK class so no network thread is started."""
    import langsmith

    captured: dict = {}

    class RecordingClient:
        def __init__(self, **kw) -> None:
            captured.update(kw)

    monkeypatch.undo()
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGSMITH_API_KEY", "ls-test-key-not-real")
    monkeypatch.setattr(langsmith, "Client", RecordingClient)
    get_settings.cache_clear()
    tracing._client.cache_clear()
    try:
        tracing._client()
    finally:
        tracing._client.cache_clear()
    assert captured["hide_inputs"]({"q": SECRET_TEXT}) == {}
    assert captured["hide_outputs"]({"a": SECRET_TEXT}) == {}
    assert captured["api_key"] == "ls-test-key-not-real"
