"""Workspace analytics: correct aggregates, tenant scoping, permissions, and no content leakage."""

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.models import Message, ModelUsage
from tests.test_chat_api import _cleanup, ask, index, install  # noqa: F401 - _cleanup is an autouse fixture
from tests.test_documents_api import add_member

URL = "/api/v1/workspaces/{ws}/analytics"


async def get(client, who, **params):
    return await client.get(URL.format(ws=who["workspace_id"]), headers=who["headers"], params=params)


async def test_aggregates_reflect_real_activity(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder)
    _, grounded = await ask(client, alice, "How many days of annual leave do employees get?")
    _, none = await ask(client, alice, "zebra quantum submarine?")  # nothing matches -> no-evidence answer
    message_id = grounded[-1]["message_id"]
    fb = await client.post(
        f"/api/v1/workspaces/{alice['workspace_id']}/messages/{message_id}/feedback",
        headers=alice["headers"],
        json={"rating": 1},
    )
    assert fb.status_code == 204

    body = (await get(client, alice, days=7)).json()
    assert body["window_days"] == 7 and len(body["daily"]) == 7
    assert sum(p["queries"] for p in body["daily"]) == 2 and body["daily"][-1]["queries"] == 2
    q = body["quality"]
    assert q["answers"] == 2 and q["grounded"] == 1 and q["no_evidence"] == 1 and q["degraded"] == 0
    assert q["grounded_rate"] == 0.5 and q["no_evidence_rate"] == 0.5
    assert body["latency"]["samples"] == 2 and body["latency"]["p95_ms"] >= body["latency"]["p50_ms"] >= 0
    assert body["feedback"] == {"up": 1, "down": 0}
    assert body["documents"]["by_status"] == {"indexed": 1} and body["documents"]["total"] == 1
    assert body["usage_totals"]["estimated_cost"] is None  # no prices configured -> never invented
    assert none[-1]["type"] == "done"
    async with SessionFactory() as s:
        assert (await s.execute(select(ModelUsage))).scalars().first() is not None
    ops = {u["operation"] for u in body["usage"]}
    assert "chat_answer" in ops
    assert body["usage_totals"]["calls"] == sum(u["calls"] for u in body["usage"]) > 0
    assert sum(body["categories"].values()) == 2


async def test_cost_only_when_prices_are_configured(client, alice, storage, embedder, monkeypatch):
    await index(client, alice, storage, embedder)
    install(embedder)
    await ask(client, alice, "How many days of annual leave do employees get?")
    base = get_settings()
    priced = base.model_copy(update={"llm_cost_per_1k_prompt_tokens": 1.0, "llm_cost_per_1k_completion_tokens": 2.0})
    from app.main import app

    app.dependency_overrides[get_settings] = lambda: priced
    try:
        body = (await get(client, alice)).json()
    finally:
        app.dependency_overrides.pop(get_settings, None)
    t = body["usage_totals"]
    expected = round(t["prompt_tokens"] / 1000 * 1.0 + t["completion_tokens"] / 1000 * 2.0, 4)
    assert t["estimated_cost"] == expected and expected > 0


async def test_empty_workspace_returns_zeroes_and_null_rates(client, alice):
    body = (await get(client, alice)).json()
    assert body["quality"]["answers"] == 0 and body["quality"]["grounded_rate"] is None
    assert body["latency"] == {"samples": 0, "p50_ms": None, "p95_ms": None}
    assert body["usage"] == [] and body["documents"]["total"] == 0 and len(body["daily"]) == 30


async def test_no_question_or_answer_text_in_response(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder)
    await ask(client, alice, "How many days of annual leave do employees get?")
    text = (await get(client, alice)).text
    assert "annual leave" not in text and "twenty days" not in text and "leave.txt" not in text


async def test_other_tenants_activity_is_invisible(client, alice, bob, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder)
    await ask(client, alice, "How many days of annual leave do employees get?")
    assert (await get(client, bob)).json()["quality"]["answers"] == 0
    # and Bob cannot read Alice's workspace analytics at all (non-members see 404)
    resp = await client.get(URL.format(ws=alice["workspace_id"]), headers=bob["headers"])
    assert resp.status_code == 404


async def test_members_and_viewers_cannot_view_analytics(client, alice):
    member = await add_member(client, alice, "member@analytics-corp.com", "member")
    viewer = await add_member(client, alice, "viewer@analytics-corp.com", "viewer")
    for who in (member, viewer):
        resp = await client.get(URL.format(ws=alice["workspace_id"]), headers=who["headers"])
        assert resp.status_code == 403
    admin = await add_member(client, alice, "admin@analytics-corp.com", "admin")
    assert (await client.get(URL.format(ws=alice["workspace_id"]), headers=admin["headers"])).status_code == 200


@pytest.mark.parametrize("days", [0, 91, "x"])
async def test_days_is_validated(client, alice, days):
    assert (await get(client, alice, days=days)).status_code == 422


async def test_old_messages_fall_outside_the_window(client, alice, storage, embedder):
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    await index(client, alice, storage, embedder)
    install(embedder)
    await ask(client, alice, "How many days of annual leave do employees get?")
    async with SessionFactory() as s:
        await s.execute(update(Message).values(created_at=datetime.now(UTC) - timedelta(days=45)))
        await s.commit()
    assert (await get(client, alice, days=30)).json()["quality"]["answers"] == 0
    assert (await get(client, alice, days=90)).json()["quality"]["answers"] == 1
