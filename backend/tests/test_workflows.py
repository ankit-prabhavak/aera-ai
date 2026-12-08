"""LangGraph research-brief workflow: tools, approval gate, bounds, checkpoint resume, isolation."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import select, text

from app.agents.tools import ToolContext, ToolDenied, call_tool
from app.api.v1.chat import get_chat_deps
from app.core.config import get_settings
from app.core.database import SessionFactory
from app.llm.base import LLMServiceError
from app.llm.router import LLMRouter
from app.main import app
from app.models import AuditLog, Briefing, WorkflowExecution
from app.services import workflow_service
from app.services.chat_service import ChatDeps
from tests.fakes import ScriptedProvider
from tests.test_chat_api import index
from tests.test_documents_api import add_member

GOOD_PLAN = {"calls": [{"tool": "search_documents", "args": {"query": "annual leave days"}}]}
GOOD_DRAFT = "# Leave briefing\n\nEmployees accrue twenty days of annual leave per year [1].\n\n## Gaps\n\nNothing else found [1]."
UNCITED = "# Leave briefing\n\nEmployees accrue twenty days of annual leave per year with no citation at all here."


def make_script(plan=None, drafts=None):
    drafts = list(drafts or [GOOD_DRAFT])
    state = {"i": 0}

    def script(messages):
        head = messages[0].content
        if head.startswith("You plan research"):
            return json.dumps(plan if plan is not None else GOOD_PLAN)
        d = drafts[min(state["i"], len(drafts) - 1)]
        state["i"] += 1
        if callable(d):
            return d()
        return d

    return script


def install(embedder, script=None, *, llm=True, **settings_update):
    provider = ScriptedProvider(script or make_script())
    router = LLMRouter(provider, strong_models=["m"]) if llm else None
    settings = get_settings().model_copy(update=settings_update)
    deps = ChatDeps(llm=router, embedder=embedder, reranker=None, settings=settings)
    app.dependency_overrides[get_chat_deps] = lambda: deps
    return provider, deps


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    app.dependency_overrides.pop(get_chat_deps, None)


def base(who):
    return f"/api/v1/workspaces/{who['workspace_id']}"


async def start(client, who, goal="Brief me on annual leave policy"):
    resp = await client.post(f"{base(who)}/workflows", headers=who["headers"], json={"goal": goal})
    assert resp.status_code == 202, resp.text
    eid = uuid.UUID(resp.json()["id"])
    await workflow_service.wait_for(eid)
    return eid


async def get(client, who, eid):
    resp = await client.get(f"{base(who)}/workflows/{eid}", headers=who["headers"])
    assert resp.status_code == 200, resp.text
    return resp.json()


async def decide(client, who, eid, approve, note=None):
    resp = await client.post(
        f"{base(who)}/workflows/{eid}/decision", headers=who["headers"], json={"approve": approve, "note": note}
    )
    if resp.status_code == 202:
        await workflow_service.wait_for(eid)
    return resp


async def briefings():
    async with SessionFactory() as s:
        return (await s.execute(select(Briefing))).scalars().all()


def nodes(run):
    return [s["node"] for s in run["steps"]]


@pytest.fixture
async def ready(client, alice, storage, embedder):
    await index(client, alice, storage, embedder)
    return alice


async def test_happy_path_requires_approval_before_any_side_effect(client, ready, embedder):
    alice = ready
    install(embedder)
    eid = await start(client, alice)
    run = await get(client, alice, eid)
    assert run["status"] == "awaiting_approval"
    assert nodes(run) == ["plan", "research", "draft", "verify"]
    assert "twenty days" in run["pending_approval"]["content"] and run["pending_approval"]["citations"]
    assert await briefings() == []  # nothing saved yet

    resp = await decide(client, alice, eid, True, "looks right")
    assert resp.status_code == 202
    run = await get(client, alice, eid)
    assert run["status"] == "completed" and run["result"]["outcome"] == "published"
    assert run["decided_by"] == alice["user_id"] and run["pending_approval"] is None
    saved = await briefings()
    assert len(saved) == 1 and str(saved[0].approved_by) == alice["user_id"]
    assert saved[0].citations and "twenty days" in saved[0].content
    listing = (await client.get(f"{base(alice)}/briefings", headers=alice["headers"])).json()
    assert listing["total"] == 1
    async with SessionFactory() as s:
        actions = {a.action for a in (await s.execute(select(AuditLog))).scalars().all()}
    assert {"workflow.start", "workflow.decision", "agent.tool_call", "workflow.run"} <= actions


async def test_rejection_saves_nothing(client, ready, embedder):
    install(embedder)
    eid = await start(client, ready)
    await decide(client, ready, eid, False, "not accurate")
    run = await get(client, ready, eid)
    assert run["status"] == "rejected" and run["result"]["outcome"] == "rejected"
    assert await briefings() == []


async def test_double_decision_conflicts(client, ready, embedder):
    install(embedder)
    eid = await start(client, ready)
    assert (await decide(client, ready, eid, True)).status_code == 202
    assert (await decide(client, ready, eid, True)).status_code == 409
    assert len(await briefings()) == 1


async def test_only_approvers_can_decide_and_members_see_only_their_runs(client, ready, embedder):
    alice = ready
    install(embedder)
    member = await add_member(client, alice, "member@gamma-corp.com", "member")
    member["workspace_id"] = alice["workspace_id"]
    eid = await start(client, member)
    assert (await get(client, member, eid))["status"] == "awaiting_approval"
    assert (await decide(client, member, eid, True)).status_code == 403
    assert (await get(client, alice, eid))["id"] == str(eid)  # approver sees it
    other = await add_member(client, alice, "other@gamma-corp.com", "member")
    other["workspace_id"] = alice["workspace_id"]
    assert (await client.get(f"{base(alice)}/workflows/{eid}", headers=other["headers"])).status_code == 404
    mine = (await client.get(f"{base(alice)}/workflows", headers=other["headers"])).json()
    assert mine["total"] == 0
    assert (await decide(client, alice, eid, True)).status_code == 202


async def test_viewer_cannot_start(client, ready, embedder):
    install(embedder)
    viewer = await add_member(client, ready, "viewer@gamma-corp.com", "viewer")
    resp = await client.post(f"{base(ready)}/workflows", headers=viewer["headers"], json={"goal": "Brief me on leave"})
    assert resp.status_code == 403


async def test_tenant_isolation(client, ready, bob, embedder):
    install(embedder)
    eid = await start(client, ready)
    assert (await client.get(f"{base(ready)}/workflows/{eid}", headers=bob["headers"])).status_code == 404
    assert (
        await client.post(f"{base(ready)}/workflows/{eid}/decision", headers=bob["headers"], json={"approve": True})
    ).status_code == 404
    # Bob's own workspace has no documents, so a brief there finds no evidence and cites nothing of Alice's
    beid = await start(client, bob)
    brun = await get(client, bob, beid)
    assert brun["status"] == "completed" and brun["result"]["outcome"] == "no_evidence"
    assert (await client.get(f"{base(bob)}/workflows/{eid}", headers=bob["headers"])).status_code == 404


async def test_planner_cannot_use_unlisted_or_side_effect_tools_or_widen_scope(client, ready, embedder):
    plan = {
        "calls": [
            {"tool": "delete_everything", "args": {}},
            {"tool": "save_briefing", "args": {"title": "x", "content": "y"}},
            {"tool": "search_documents", "args": {"query": "leave", "workspace_id": str(uuid.uuid4())}},
            {"tool": "search_documents", "args": {"query": "annual leave days"}},
        ]
    }
    install(embedder, make_script(plan=plan))
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "awaiting_approval"
    research = next(s for s in run["steps"] if s["node"] == "research")
    assert research["detail"]["rejected_calls"] == 3 and research["detail"]["passages"] >= 1
    assert await briefings() == []
    async with SessionFactory() as s:
        denied = (
            (
                await s.execute(
                    select(AuditLog).where(AuditLog.action == "agent.tool_call", AuditLog.outcome == "denied")
                )
            )
            .scalars()
            .all()
        )
    assert {d.details["reason"] for d in denied} == {"unknown_tool", "not_llm_callable", "invalid_args"}


async def test_save_tool_refuses_without_approver_and_is_idempotent(client, ready, embedder):
    _, deps = install(embedder)
    eid = await start(client, ready)
    async with SessionFactory() as s:
        row = (await s.execute(select(WorkflowExecution))).scalar_one()
        ctx = ToolContext(row.id, row.organization_id, row.workspace_id, row.user_id, deps)
    args = {"title": "t", "content": "body [1]", "citations": []}
    with pytest.raises(ToolDenied):
        await call_tool("save_briefing", args, ctx)
    approved = ToolContext(
        ctx.execution_id, ctx.organization_id, ctx.workspace_id, ctx.user_id, deps, approved_by=ctx.user_id
    )
    first = await call_tool("save_briefing", args, approved)
    second = await call_tool("save_briefing", args, approved)
    assert second["briefing_id"] == first["briefing_id"] and second["replayed"] is True
    assert len(await briefings()) == 1
    assert eid == row.id


async def test_verification_retry_then_success(client, ready, embedder):
    provider, _ = install(embedder, make_script(drafts=[UNCITED, GOOD_DRAFT]))
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "awaiting_approval"
    assert nodes(run) == ["plan", "research", "draft", "verify", "draft", "verify"]
    assert [s["status"] for s in run["steps"] if s["node"] == "verify"] == ["failed", "completed"]
    retry_prompt = provider.calls[-1][-1].content
    assert "failed verification" in retry_prompt  # the verifier's findings reach the second draft


async def test_verification_loop_is_bounded_and_never_reaches_approval(client, ready, embedder):
    provider, _ = install(embedder, make_script(drafts=[UNCITED]))
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "failed" and run["error_code"] == "verification_failed"
    assert nodes(run).count("draft") == get_settings().workflow_max_draft_attempts
    assert run["pending_approval"] is None and run["result"] == {"resumable": False}
    assert await briefings() == []
    assert (await client.post(f"{base(ready)}/workflows/{eid}/retry", headers=ready["headers"])).status_code == 409


async def test_hard_step_limit_stops_runaway_graph(client, ready, embedder):
    install(embedder, make_script(drafts=[UNCITED]), workflow_recursion_limit=5, workflow_max_draft_attempts=5)
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "failed" and run["error_code"] == "step_limit_exceeded"


async def test_no_evidence_completes_without_drafting(client, ready, embedder):
    provider, _ = install(
        embedder,
        make_script(
            plan={"calls": [{"tool": "search_documents", "args": {"query": "quantum chromodynamics lattice"}}]}
        ),
    )
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "completed" and run["result"]["outcome"] == "no_evidence"
    assert "draft" not in nodes(run)
    assert all(not c[0].content.startswith("You write") for c in provider.calls)


async def test_no_llm_fails_honestly_instead_of_inventing_a_draft(client, ready, embedder):
    install(embedder, llm=False)
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "failed" and run["error_code"] == "llm_not_configured"
    assert run["pending_approval"] is None and await briefings() == []


async def test_provider_failure_is_resumable_from_checkpoint_without_redoing_research(client, ready, embedder):
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise LLMServiceError()
        return GOOD_DRAFT

    install(embedder, make_script(drafts=[flaky]))
    eid = await start(client, ready)
    run = await get(client, ready, eid)
    assert run["status"] == "failed" and run["result"] == {"resumable": True}
    assert nodes(run) == ["plan", "research"]
    resp = await client.post(f"{base(ready)}/workflows/{eid}/retry", headers=ready["headers"])
    assert resp.status_code == 202
    await workflow_service.wait_for(eid)
    run = await get(client, ready, eid)
    assert run["status"] == "awaiting_approval" and run["resume_count"] == 1
    assert nodes(run).count("research") == 1 and nodes(run).count("plan") == 1  # not repeated


async def test_crash_mid_run_is_recovered_from_checkpoint(client, ready, embedder):
    async def hang():
        await asyncio.sleep(3600)

    _, hung_deps = install(embedder, make_script(drafts=[lambda: hang()]))
    resp = await client.post(
        f"{base(ready)}/workflows", headers=ready["headers"], json={"goal": "Brief me on annual leave"}
    )
    eid = uuid.UUID(resp.json()["id"])
    for _ in range(200):  # wait until research has checkpointed and draft is hanging
        if "research" in nodes(await get(client, ready, eid)):
            break
        await asyncio.sleep(0.05)
    await asyncio.sleep(0.2)
    task = workflow_service._live[eid]
    task.cancel()  # process "dies": status stays 'running', no clean shutdown
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await get(client, ready, eid))["status"] == "running"

    _, deps = install(embedder)  # "restarted" process with a working model
    assert await workflow_service.recover_stale(deps) == 0  # not stale yet
    async with SessionFactory() as s:
        await s.execute(text("UPDATE workflow_executions SET updated_at = now() - interval '1 hour'"))
        await s.commit()
    assert await workflow_service.recover_stale(deps) == 1
    await workflow_service.wait_for(eid)
    run = await get(client, ready, eid)
    assert run["status"] == "awaiting_approval" and run["resume_count"] == 1
    assert nodes(run).count("research") == 1


async def test_approval_survives_process_restart(client, ready, embedder):
    install(embedder)
    eid = await start(client, ready)
    assert not workflow_service._live  # no task holds the run: it exists only in Postgres checkpoints
    install(embedder)  # brand-new deps/graph/checkpointer connection
    assert (await decide(client, ready, eid, True)).status_code == 202
    assert (await get(client, ready, eid))["status"] == "completed"


async def test_validation(client, ready, embedder):
    install(embedder)
    assert (
        await client.post(f"{base(ready)}/workflows", headers=ready["headers"], json={"goal": "hi"})
    ).status_code == 422
    assert (await client.post(f"{base(ready)}/workflows", json={"goal": "Brief me on leave"})).status_code == 401
    assert (
        await client.post(
            f"{base(ready)}/workflows", headers=ready["headers"], json={"goal": "Brief me on leave", "type": "rm_rf"}
        )
    ).status_code == 422


async def test_heartbeat_keeps_a_live_run_from_looking_stale(client, ready, embedder):
    async def hang():
        await asyncio.sleep(3600)

    _, deps = install(embedder, make_script(drafts=[lambda: hang()]))
    resp = await client.post(
        f"{base(ready)}/workflows", headers=ready["headers"], json={"goal": "Brief me on annual leave"}
    )
    eid = uuid.UUID(resp.json()["id"])
    await asyncio.sleep(0.3)
    async with SessionFactory() as s:
        await s.execute(text("UPDATE workflow_executions SET updated_at = now() - interval '1 hour'"))
        await s.commit()

    beat = asyncio.create_task(workflow_service._heartbeat(eid, 0.05))
    await asyncio.sleep(0.3)
    beat.cancel()
    async with SessionFactory() as s:
        idle = (await s.execute(text("SELECT extract(epoch FROM now() - updated_at) FROM workflow_executions"))).scalar_one()
    assert idle < 5  # refreshed from an hour old
    # another replica starting now finds nothing stale to claim, even though the run has been going a while
    assert await workflow_service.recover_stale(deps) == 0
    task = workflow_service._live[eid]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_heartbeat_only_touches_running_runs(client, ready, embedder):
    _, deps = install(embedder)
    resp = await client.post(
        f"{base(ready)}/workflows", headers=ready["headers"], json={"goal": "Brief me on annual leave"}
    )
    eid = uuid.UUID(resp.json()["id"])
    await workflow_service.wait_for(eid)
    assert (await get(client, ready, eid))["status"] == "awaiting_approval"
    async with SessionFactory() as s:
        await s.execute(text("UPDATE workflow_executions SET updated_at = now() - interval '1 hour'"))
        await s.commit()
    beat = asyncio.create_task(workflow_service._heartbeat(eid, 0.05))
    await asyncio.sleep(0.2)
    beat.cancel()
    async with SessionFactory() as s:
        idle = (await s.execute(text("SELECT extract(epoch FROM now() - updated_at) FROM workflow_executions"))).scalar_one()
    assert idle > 3000  # a run waiting for approval is not heartbeated
