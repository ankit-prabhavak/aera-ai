"""Organization-wide MFA requirement: enforcement at the workspace entry point, lockout prevention, recovery."""

from sqlalchemy import select

from app.core.database import SessionFactory
from app.models import AuditLog
from tests.conftest import PASSWORD, auth, register
from tests.test_documents_api import add_member as _add_member
from tests.test_mfa_admin_reset import enrol_mfa


async def add_member(client, owner, email, role="member"):
    return await _add_member(client, owner, email, role)


def policy_url(who):
    return f"/api/v1/workspaces/{who['workspace_id']}/security"


def ws_url(who, suffix=""):
    return f"/api/v1/workspaces/{who['workspace_id']}{suffix}"


async def turn_on(client, owner):
    await enrol_mfa(client, owner["headers"])
    resp = await client.patch(policy_url(owner), headers=owner["headers"], json={"require_mfa": True})
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_owner_must_have_mfa_before_requiring_it(client, alice):
    resp = await client.patch(policy_url(alice), headers=alice["headers"], json={"require_mfa": True})
    assert resp.status_code == 409
    assert (await client.get(ws_url(alice), headers=alice["headers"])).json()["require_mfa"] is False


async def test_enabling_reports_how_many_members_will_be_blocked(client, alice):
    await add_member(client, alice, "m1@org-mfa.com")
    await add_member(client, alice, "m2@org-mfa.com")
    body = await turn_on(client, alice)
    assert body == {"require_mfa": True, "members_without_mfa": 2}
    assert (await client.get(ws_url(alice), headers=alice["headers"])).json()["require_mfa"] is True


async def test_members_without_mfa_are_blocked_everywhere_in_the_org_but_can_still_enrol(client, alice):
    bob = await add_member(client, alice, "bob@org-mfa.com")
    await turn_on(client, alice)

    for suffix in ("", "/members", "/documents"):
        resp = await client.get(ws_url(alice, suffix), headers=bob["headers"])
        assert resp.status_code == 403, suffix
        assert resp.json()["error"]["code"] == "mfa_required"

    # the account and enrolment endpoints stay reachable, otherwise nobody could ever comply
    assert (await client.get("/api/v1/users/me", headers=bob["headers"])).status_code == 200
    await enrol_mfa(client, bob["headers"])
    assert (await client.get(ws_url(alice), headers=bob["headers"])).status_code == 200
    assert (await client.get(ws_url(alice, "/documents"), headers=bob["headers"])).status_code == 200


async def test_the_owner_with_mfa_is_never_locked_out(client, alice):
    await turn_on(client, alice)
    assert (await client.get(ws_url(alice, "/members"), headers=alice["headers"])).status_code == 200


async def test_outsiders_still_get_404_not_a_hint_about_the_policy(client, alice):
    await turn_on(client, alice)
    outsider = await register(client, "out@org-mfa.com", org="Elsewhere")
    resp = await client.get(ws_url(alice), headers=auth(outsider["tokens"]))
    assert resp.status_code == 404


async def test_turning_the_policy_off_restores_access_and_is_audited(client, alice):
    bob = await add_member(client, alice, "bob2@org-mfa.com")
    await turn_on(client, alice)
    off = await client.patch(policy_url(alice), headers=alice["headers"], json={"require_mfa": False})
    assert off.json() == {"require_mfa": False, "members_without_mfa": 0}
    assert (await client.get(ws_url(alice), headers=bob["headers"])).status_code == 200
    async with SessionFactory() as s:
        rows = (await s.execute(select(AuditLog).where(AuditLog.action == "organization.require_mfa"))).scalars().all()
    assert [r.outcome for r in rows] == ["enabled", "disabled"]


async def test_only_owners_can_change_the_policy(client, alice):
    admin = await add_member(client, alice, "adm@org-mfa.com", "admin")
    await enrol_mfa(client, admin["headers"])
    resp = await client.patch(policy_url(alice), headers=admin["headers"], json={"require_mfa": True})
    assert resp.status_code == 403
    member = await add_member(client, alice, "mem@org-mfa.com")
    resp = await client.patch(policy_url(alice), headers=member["headers"], json={"require_mfa": True})
    assert resp.status_code == 403


async def test_policy_only_blocks_the_organization_that_requires_it(client, alice):
    bob = await add_member(client, alice, "bob3@org-mfa.com")  # bob also owns his own signup organization
    await turn_on(client, alice)
    assert (await client.get(ws_url(alice), headers=bob["headers"])).status_code == 403
    own = (await client.get("/api/v1/workspaces", headers=bob["headers"])).json()["items"]
    mine = next(w for w in own if w["id"] != alice["workspace_id"])
    assert (await client.get(f"/api/v1/workspaces/{mine['id']}", headers=bob["headers"])).status_code == 200


async def test_mfa_cannot_be_turned_off_while_an_org_requires_it(client, alice):
    bob = await add_member(client, alice, "bob4@org-mfa.com")
    await turn_on(client, alice)
    await enrol_mfa(client, bob["headers"])
    secret_free = await client.post(
        "/api/v1/auth/mfa/disable", headers=bob["headers"], json={"password": PASSWORD, "code": "000000"}
    )
    assert secret_free.status_code == 409
    me = await client.get("/api/v1/users/me", headers=bob["headers"])
    assert me.json()["mfa_enabled"] is True
