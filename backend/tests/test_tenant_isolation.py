"""Cross-tenant access must be impossible and must not leak existence."""

import uuid

from sqlalchemy import select

from app.core.database import SessionFactory
from app.models import AuditLog


async def test_other_tenant_workspace_is_404_not_403(client, alice, bob):
    for method, path, kwargs in [
        ("get", f"/api/v1/workspaces/{alice['workspace_id']}", {}),
        ("get", f"/api/v1/workspaces/{alice['workspace_id']}/members", {}),
        ("post", f"/api/v1/workspaces/{alice['workspace_id']}/members", {"json": {"email": "bob@beta-corp.com", "role": "owner"}}),
        ("patch", f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}", {"json": {"role": "viewer"}}),
        ("delete", f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}", {}),
    ]:
        resp = await getattr(client, method)(path, headers=bob["headers"], **kwargs)
        assert resp.status_code == 404, (method, path)


async def test_nonexistent_and_foreign_workspace_look_identical(client, alice, bob):
    foreign = await client.get(f"/api/v1/workspaces/{alice['workspace_id']}", headers=bob["headers"])
    missing = await client.get(f"/api/v1/workspaces/{uuid.uuid4()}", headers=bob["headers"])
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["message"] == missing.json()["error"]["message"]


async def test_workspace_listing_only_shows_own_tenant(client, alice, bob):
    a = (await client.get("/api/v1/workspaces", headers=alice["headers"])).json()
    b = (await client.get("/api/v1/workspaces", headers=bob["headers"])).json()
    assert {w["id"] for w in a["items"]}.isdisjoint({w["id"] for w in b["items"]})


async def test_cannot_create_workspace_inside_foreign_org(client, alice, bob):
    me_a = (await client.get("/api/v1/users/me", headers=alice["headers"])).json()
    resp = await client.post(
        "/api/v1/workspaces",
        headers=bob["headers"],
        json={"name": "Hijack", "organization_id": me_a["organizations"][0]["organization_id"]},
    )
    assert resp.status_code == 404


async def test_foreign_access_attempt_is_audited(client, alice, bob):
    await client.get(f"/api/v1/workspaces/{alice['workspace_id']}", headers=bob["headers"])
    async with SessionFactory() as s:
        rows = (await s.execute(select(AuditLog).where(AuditLog.outcome == "denied"))).scalars().all()
    assert any(r.action == "workspace.access" and str(r.actor_id) == bob["user_id"] for r in rows)


async def test_permission_denial_is_audited(client, alice):
    from tests.conftest import auth, register

    viewer = await register(client, "v@alpha-corp.com", org="V Org")
    await client.post(
        f"/api/v1/workspaces/{alice['workspace_id']}/members",
        headers=alice["headers"],
        json={"email": "v@alpha-corp.com", "role": "viewer"},
    )
    await client.post(
        f"/api/v1/workspaces/{alice['workspace_id']}/members",
        headers=auth(viewer["tokens"]),
        json={"email": "alice@alpha-corp.com", "role": "viewer"},
    )
    async with SessionFactory() as s:
        rows = (await s.execute(select(AuditLog).where(AuditLog.action == "authorization.denied"))).scalars().all()
    assert rows and rows[0].details["permission"] == "members:manage"
