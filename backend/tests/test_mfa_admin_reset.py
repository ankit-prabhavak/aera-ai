"""Owner-only MFA reset: role, self, tenant-isolation and multi-organization guards, plus its side effects."""

from sqlalchemy import delete, select

from app.core import totp
from app.core.database import SessionFactory
from app.models import AuditLog, MfaRecoveryCode, OrganizationMember, RefreshToken
from tests.conftest import PASSWORD, auth, register
from tests.test_documents_api import add_member


async def enrol_mfa(client, headers) -> str:
    secret = (await client.post("/api/v1/auth/mfa/setup", headers=headers)).json()["secret"]
    step = totp.current_step()
    resp = await client.post("/api/v1/auth/mfa/enable", headers=headers, json={"code": totp.totp(secret, step)})
    assert resp.status_code == 200
    return secret


async def single_org_member(client, owner, email, role="member"):
    """A member whose only organization is the owner's (their own signup org is removed)."""
    member = await add_member(client, owner, email, role)
    org_id = (await client.get("/api/v1/users/me", headers=owner["headers"])).json()["organizations"][0][
        "organization_id"
    ]
    async with SessionFactory() as s:
        await s.execute(
            delete(OrganizationMember).where(
                OrganizationMember.user_id == member["user_id"], OrganizationMember.organization_id != org_id
            )
        )
        await s.commit()
    return member


def reset_url(who, user_id):
    return f"/api/v1/workspaces/{who['workspace_id']}/members/{user_id}/mfa-reset"


async def test_owner_resets_a_members_mfa_and_their_sessions_are_revoked(client, alice):
    bob = await single_org_member(client, alice, "bob@reset-mfa.com")
    await enrol_mfa(client, bob["headers"])
    members = (await client.get(f"/api/v1/workspaces/{alice['workspace_id']}/members", headers=alice["headers"])).json()
    assert {m["email"]: m["mfa_enabled"] for m in members["items"]}["bob@reset-mfa.com"] is True

    resp = await client.post(reset_url(alice, bob["user_id"]), headers=alice["headers"])
    assert resp.status_code == 204

    async with SessionFactory() as s:
        assert (
            await s.execute(select(MfaRecoveryCode).where(MfaRecoveryCode.user_id == bob["user_id"]))
        ).first() is None
        live = (
            await s.execute(
                select(RefreshToken).where(RefreshToken.user_id == bob["user_id"], RefreshToken.revoked_at.is_(None))
            )
        ).first()
        audit = (await s.execute(select(AuditLog).where(AuditLog.action == "member.mfa_reset"))).scalars().all()
    assert live is None and len(audit) == 1
    me = await client.post("/api/v1/auth/login", json={"email": "bob@reset-mfa.com", "password": PASSWORD})
    assert me.json()["mfa_required"] is False and me.json()["tokens"]["access_token"]


async def test_mfa_status_is_visible_to_owners_only(client, alice):
    bob = await single_org_member(client, alice, "bob2@reset-mfa.com", "admin")
    await enrol_mfa(client, bob["headers"])
    url = f"/api/v1/workspaces/{alice['workspace_id']}/members"
    seen_by_admin = (await client.get(url, headers=bob["headers"])).json()["items"]
    assert all(m["mfa_enabled"] is None for m in seen_by_admin)


async def test_admins_cannot_reset(client, alice):
    admin = await single_org_member(client, alice, "admin@reset-mfa.com", "admin")
    target = await single_org_member(client, alice, "target@reset-mfa.com")
    await enrol_mfa(client, target["headers"])
    assert (await client.post(reset_url(alice, target["user_id"]), headers=admin["headers"])).status_code == 403


async def test_cannot_reset_yourself_or_a_member_without_mfa(client, alice):
    assert (await client.post(reset_url(alice, alice["user_id"]), headers=alice["headers"])).status_code == 400
    plain = await single_org_member(client, alice, "plain@reset-mfa.com")
    assert (await client.post(reset_url(alice, plain["user_id"]), headers=alice["headers"])).status_code == 409


async def test_refuses_when_the_account_belongs_to_other_organizations(client, alice):
    shared = await add_member(client, alice, "shared@reset-mfa.com", "member")  # keeps its own signup org
    await enrol_mfa(client, shared["headers"])
    resp = await client.post(reset_url(alice, shared["user_id"]), headers=alice["headers"])
    assert resp.status_code == 409
    me = await client.get("/api/v1/users/me", headers=shared["headers"])
    assert me.json()["mfa_enabled"] is True


async def test_cannot_reset_someone_outside_the_workspace(client, alice):
    stranger = await register(client, "stranger@reset-mfa.com", org="Other Org")
    headers = auth(stranger["tokens"])
    await enrol_mfa(client, headers)
    resp = await client.post(reset_url(alice, stranger["user"]["id"]), headers=alice["headers"])
    assert resp.status_code == 404
    assert (await client.get("/api/v1/users/me", headers=headers)).json()["mfa_enabled"] is True
