"""Workspace + membership behaviour and role-based access control."""

from tests.conftest import auth, register


async def _add(client, owner, email, role):
    return await client.post(
        f"/api/v1/workspaces/{owner['workspace_id']}/members",
        headers=owner["headers"],
        json={"email": email, "role": role},
    )


async def _user(client, email):
    data = await register(client, email, org=f"{email}-org")
    return {"data": data, "headers": auth(data["tokens"]), "user_id": data["user"]["id"]}


async def test_owner_can_create_workspace(client, alice):
    resp = await client.post("/api/v1/workspaces", headers=alice["headers"], json={"name": "Engineering Docs"})
    assert resp.status_code == 201
    assert resp.json()["my_role"] == "owner"
    listing = (await client.get("/api/v1/workspaces", headers=alice["headers"])).json()
    assert listing["total"] == 2


async def test_owner_adds_member_who_then_sees_workspace(client, alice):
    carol = await _user(client, "carol@x-corp.com")
    resp = await _add(client, alice, "carol@x-corp.com", "member")
    assert resp.status_code == 201 and resp.json()["role"] == "member"

    listing = (await client.get("/api/v1/workspaces", headers=carol["headers"])).json()
    assert alice["workspace_id"] in [w["id"] for w in listing["items"]]


async def test_adding_unknown_email_404_and_duplicate_409(client, alice):
    assert (await _add(client, alice, "nobody@x-corp.com", "member")).status_code == 404
    await _user(client, "dave@x-corp.com")
    assert (await _add(client, alice, "dave@x-corp.com", "member")).status_code == 201
    assert (await _add(client, alice, "dave@x-corp.com", "member")).status_code == 409


async def test_member_and_viewer_cannot_manage_members(client, alice):
    for role in ("member", "viewer"):
        u = await _user(client, f"{role}@x-corp.com")
        await _add(client, alice, f"{role}@x-corp.com", role)
        resp = await client.post(
            f"/api/v1/workspaces/{alice['workspace_id']}/members",
            headers=u["headers"],
            json={"email": "alice@alpha-corp.com", "role": "viewer"},
        )
        assert resp.status_code == 403, role


async def test_member_can_view_workspace_and_member_list(client, alice):
    u = await _user(client, "reader@x-corp.com")
    await _add(client, alice, "reader@x-corp.com", "viewer")
    ws = await client.get(f"/api/v1/workspaces/{alice['workspace_id']}", headers=u["headers"])
    assert ws.status_code == 200 and ws.json()["my_role"] == "viewer"
    members = await client.get(f"/api/v1/workspaces/{alice['workspace_id']}/members", headers=u["headers"])
    assert members.status_code == 200 and members.json()["total"] == 2


async def test_admin_cannot_grant_owner_or_touch_owner(client, alice):
    admin = await _user(client, "admin@x-corp.com")
    await _add(client, alice, "admin@x-corp.com", "admin")
    target = await _user(client, "target@x-corp.com")

    grant = await client.post(
        f"/api/v1/workspaces/{alice['workspace_id']}/members",
        headers=admin["headers"],
        json={"email": "target@x-corp.com", "role": "owner"},
    )
    assert grant.status_code == 403

    demote = await client.patch(
        f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}",
        headers=admin["headers"],
        json={"role": "viewer"},
    )
    assert demote.status_code == 403

    remove = await client.delete(
        f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}", headers=admin["headers"]
    )
    assert remove.status_code == 403
    assert target  # silence unused


async def test_admin_can_manage_non_owner_members(client, alice):
    admin = await _user(client, "admin2@x-corp.com")
    await _add(client, alice, "admin2@x-corp.com", "admin")
    await _user(client, "m@x-corp.com")
    assert (
        await client.post(
            f"/api/v1/workspaces/{alice['workspace_id']}/members",
            headers=admin["headers"],
            json={"email": "m@x-corp.com", "role": "member"},
        )
    ).status_code == 201


async def test_last_owner_cannot_be_demoted_or_removed(client, alice):
    base = f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}"
    assert (await client.patch(base, headers=alice["headers"], json={"role": "admin"})).status_code == 409
    assert (await client.delete(base, headers=alice["headers"])).status_code == 409


async def test_owner_can_transfer_ownership_then_step_down(client, alice):
    u = await _user(client, "heir@x-corp.com")
    await _add(client, alice, "heir@x-corp.com", "owner")
    base = f"/api/v1/workspaces/{alice['workspace_id']}/members/{alice['user_id']}"
    assert (await client.patch(base, headers=alice["headers"], json={"role": "admin"})).status_code == 200
    assert u


async def test_role_removal_revokes_access_immediately(client, alice):
    u = await _user(client, "temp@x-corp.com")
    await _add(client, alice, "temp@x-corp.com", "member")
    assert (await client.get(f"/api/v1/workspaces/{alice['workspace_id']}", headers=u["headers"])).status_code == 200
    await client.delete(f"/api/v1/workspaces/{alice['workspace_id']}/members/{u['user_id']}", headers=alice["headers"])
    assert (await client.get(f"/api/v1/workspaces/{alice['workspace_id']}", headers=u["headers"])).status_code == 404


async def test_workspace_creation_requires_org_admin(client, alice):
    u = await _user(client, "plain@x-corp.com")
    await _add(client, alice, "plain@x-corp.com", "member")  # becomes member of Alpha org too
    me = (await client.get("/api/v1/users/me", headers=u["headers"])).json()
    alpha = next(o for o in me["organizations"] if o["name"] == "Alpha Inc")
    resp = await client.post(
        "/api/v1/workspaces",
        headers=u["headers"],
        json={"name": "Sneaky Workspace", "organization_id": alpha["organization_id"]},
    )
    assert resp.status_code == 403


async def test_multi_org_user_must_specify_org(client, alice):
    u = await _user(client, "multi@x-corp.com")
    await _add(client, alice, "multi@x-corp.com", "member")
    resp = await client.post("/api/v1/workspaces", headers=u["headers"], json={"name": "Ambiguous One"})
    assert resp.status_code == 400


async def test_pagination_limits(client, alice):
    for i in range(3):
        await client.post("/api/v1/workspaces", headers=alice["headers"], json={"name": f"Space {i}"})
    page = (await client.get("/api/v1/workspaces?limit=2&offset=0", headers=alice["headers"])).json()
    assert len(page["items"]) == 2 and page["total"] == 4
    assert (await client.get("/api/v1/workspaces?limit=1000", headers=alice["headers"])).status_code == 422
