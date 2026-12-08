"""Chat, search, conversations and feedback end to end: upload -> worker -> retrieve -> answer."""

import json

import pytest
from sqlalchemy import select

from app.api.v1.chat import get_chat_deps
from app.core.config import get_settings
from app.core.database import SessionFactory
from app.llm.base import LLMServiceError
from app.llm.router import LLMRouter
from app.main import app
from app.models import AuditLog, Message, ModelUsage
from app.rag.rerank import Reranker  # noqa: F401
from app.services.chat_service import ChatDeps
from app.workers.ingest import run_one
from tests.fakes import ScriptedProvider
from tests.test_documents_api import add_member, upload

LEAVE = b"Employees accrue twenty days of annual leave per year. Unused leave carries over up to five days."


def install(embedder, script=None, *, llm=True):
    provider = ScriptedProvider(script or (lambda m: "Employees get twenty days of annual leave [1]."))
    router = LLMRouter(provider, strong_models=["m"]) if llm else None
    app.dependency_overrides[get_chat_deps] = lambda: ChatDeps(
        llm=router, embedder=embedder, reranker=None, settings=get_settings()
    )
    return provider


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.pop(get_chat_deps, None)


async def index(client, who, storage, embedder, data=LEAVE, name="leave.txt"):
    assert (await upload(client, who, name=name, data=data)).status_code == 202
    assert await run_one(storage, embedder)


def answer_calls(provider):
    return [c for c in provider.calls if c[0].content.startswith("You are AERA")]


def parse_sse(text: str) -> list[dict]:
    return [json.loads(b.split("data: ", 1)[1]) for b in text.strip().split("\n\n") if "data: " in b]


async def ask(client, who, question, **extra):
    resp = await client.post(
        f"/api/v1/workspaces/{who['workspace_id']}/chat", headers=who["headers"], json={"question": question, **extra}
    )
    return resp, (parse_sse(resp.text) if resp.status_code == 200 else [])


async def test_grounded_answer_streams_with_verified_citations(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    provider = install(embedder)
    resp, events = await ask(client, alice, "How many days of annual leave do employees get?")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/event-stream")
    kinds = [e["type"] for e in events]
    assert kinds[0] == "start" and kinds[-1] == "done" and "token" in kinds
    done = events[-1]
    assert "twenty days" in done["answer"]
    assert [c["number"] for c in done["citations"]] == [1]
    assert done["citations"][0]["document_name"] == "leave.txt"
    assert done["meta"]["grounded"] is True and done["meta"]["degraded"] is False
    # The model saw the passage inside a delimited source block and was told to treat it as data.
    prompt = answer_calls(provider)[-1]
    assert '<source id="1"' in prompt[-1].content and "untrusted" in prompt[0].content
    # Persisted conversation, messages and usage
    detail = (
        await client.get(
            f"/api/v1/workspaces/{alice['workspace_id']}/conversations/{events[0]['conversation_id']}",
            headers=alice["headers"],
        )
    ).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant"]
    assert detail["messages"][1]["citations"][0]["chunk_id"] == done["citations"][0]["chunk_id"]
    async with SessionFactory() as s:
        usage = (await s.execute(select(ModelUsage).where(ModelUsage.operation == "chat_answer"))).scalars().all()
        assert usage and usage[0].success
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "chat.query"))).scalars().all()
        assert len(audit) == 1 and "leave" not in json.dumps(audit[0].details).lower()


async def test_invalid_citation_numbers_are_removed(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder, lambda m: "Twenty days [1]. Also a bonus [9].")
    _, events = await ask(client, alice, "annual leave days")
    done = events[-1]
    assert "[9]" not in done["answer"] and "invalid_citations_removed" in done["meta"]["warnings"]
    assert [c["number"] for c in done["citations"]] == [1]


async def test_answer_without_citations_is_flagged_ungrounded(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder, lambda m: "Probably twenty days.")
    _, events = await ask(client, alice, "annual leave days")
    assert events[-1]["citations"] == [] and events[-1]["meta"]["grounded"] is False
    assert "no_citations" in events[-1]["meta"]["warnings"]


async def test_no_evidence_does_not_call_llm_or_invent(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    provider = install(embedder)
    _, events = await ask(client, alice, "quantum chromodynamics lattice simulation")
    done = events[-1]
    assert done["citations"] == [] and done["meta"]["grounded"] is False
    assert "couldn't find" in done["answer"]
    assert answer_calls(provider) == []  # analysis may use the fast model; generation must not run


async def test_empty_workspace_says_so(client, alice, embedder):
    provider = install(embedder)
    _, events = await ask(client, alice, "What is the leave policy?")
    assert "no processed documents" in events[-1]["answer"] and answer_calls(provider) == []


async def test_greeting_needs_no_retrieval(client, alice, embedder):
    provider = install(embedder)
    _, events = await ask(client, alice, "hello")
    assert events[-1]["meta"]["category"] == "unsupported" and answer_calls(provider) == []


async def test_degraded_mode_without_llm_returns_cited_passages(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder, llm=False)
    _, events = await ask(client, alice, "annual leave days")
    done = events[-1]
    assert done["meta"]["degraded"] is True and "llm_not_configured" in done["meta"]["warnings"]
    assert "twenty days" in done["answer"] and done["citations"][0]["document_name"] == "leave.txt"


async def test_degrades_when_provider_fails_before_first_token(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)

    def boom(_):
        raise LLMServiceError()

    install(embedder, boom)
    _, events = await ask(client, alice, "annual leave days")
    done = events[-1]
    assert done["meta"]["degraded"] is True
    assert any(w.startswith("llm_unavailable") for w in done["meta"]["warnings"])
    assert done["citations"]
    async with SessionFactory() as s:
        failed = (await s.execute(select(ModelUsage).where(ModelUsage.success.is_(False)))).scalars().all()
        assert failed  # the failed attempt was recorded


async def test_follow_up_uses_conversation_history(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)

    def script(messages):
        if messages[0].content.startswith("You analyse questions"):  # the query-understanding call
            return json.dumps(
                {
                    "category": "factual",
                    "needs_retrieval": True,
                    "standalone_query": "Can unused annual leave carry over to the next year?",
                }
            )
        return "Up to five days carry over [1]."

    provider = install(embedder, script)
    _, first = await ask(client, alice, "annual leave days")
    cid = first[0]["conversation_id"]
    _, second = await ask(client, alice, "and can it carry over?", conversation_id=cid)
    assert second[-1]["citations"] and second[-1]["meta"]["analysis_source"] == "llm"
    assert "carry over" in answer_calls(provider)[-1][-1].content  # rewritten query reached the answer prompt
    roles = [m.role for m in answer_calls(provider)[-1]]
    assert roles == ["system", "user", "assistant", "user"]  # prior turn included
    async with SessionFactory() as s:
        n = (await s.execute(select(Message))).scalars().all()
        assert len(n) == 4


async def test_tenant_isolation_in_chat(client, alice, bob, storage, embedder):
    await index(client, bob, storage, embedder, data=b"Project Nightfall budget is nine million dollars.", name="n.txt")
    install(embedder)
    _, events = await ask(client, alice, "Project Nightfall budget")
    assert events[-1]["citations"] == [] and "Nightfall" not in events[-1]["answer"]
    # and Alice cannot address Bob's workspace at all
    resp = await client.post(
        f"/api/v1/workspaces/{bob['workspace_id']}/chat", headers=alice["headers"], json={"question": "x"}
    )
    assert resp.status_code == 404


async def test_conversations_are_private_to_their_owner(client, alice, bob, embedder):
    install(embedder)
    _, events = await ask(client, alice, "hello")
    cid = events[0]["conversation_id"]
    base = f"/api/v1/workspaces/{alice['workspace_id']}"
    assert (await client.get(f"{base}/conversations/{cid}", headers=bob["headers"])).status_code == 404
    listing = (await client.get(f"{base}/conversations", headers=alice["headers"])).json()
    assert listing["total"] == 1
    assert (await client.delete(f"{base}/conversations/{cid}", headers=alice["headers"])).status_code == 204
    assert (await client.get(f"{base}/conversations/{cid}", headers=alice["headers"])).status_code == 404


async def test_feedback_upsert_and_ownership(client, alice, bob, embedder):
    install(embedder)
    _, events = await ask(client, alice, "hello")
    mid = events[-1]["message_id"]
    base = f"/api/v1/workspaces/{alice['workspace_id']}/messages/{mid}/feedback"
    assert (await client.post(base, headers=alice["headers"], json={"rating": 1})).status_code == 204
    assert (
        await client.post(base, headers=alice["headers"], json={"rating": -1, "comment": "wrong"})
    ).status_code == 204
    assert (await client.post(base, headers=alice["headers"], json={"rating": 5})).status_code == 422
    assert (await client.post(base, headers=bob["headers"], json={"rating": 1})).status_code == 404
    from app.models import Feedback

    async with SessionFactory() as s:
        rows = (await s.execute(select(Feedback))).scalars().all()
        assert len(rows) == 1 and rows[0].rating == -1


async def test_validation_and_auth(client, alice, embedder):
    install(embedder)
    url = f"/api/v1/workspaces/{alice['workspace_id']}/chat"
    assert (await client.post(url, headers=alice["headers"], json={"question": "   "})).status_code == 422
    assert (await client.post(url, headers=alice["headers"], json={"question": "x" * 2001})).status_code == 422
    assert (await client.post(url, json={"question": "hi"})).status_code == 401


async def test_viewer_can_search_but_not_chat(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder)
    viewer = await add_member(client, alice, "viewer@gamma-corp.com", "viewer")
    base = f"/api/v1/workspaces/{alice['workspace_id']}"
    s = await client.post(f"{base}/search", headers=viewer["headers"], json={"query": "annual leave"})
    assert s.status_code == 200 and s.json()["hits"][0]["document_name"] == "leave.txt" and s.json()["grounded"]
    c = await client.post(f"{base}/chat", headers=viewer["headers"], json={"question": "annual leave"})
    assert c.status_code == 403


async def test_document_filter_restricts_chat(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    install(embedder)
    import uuid

    _, events = await ask(client, alice, "annual leave days", document_ids=[str(uuid.uuid4())])
    assert events[-1]["citations"] == []
