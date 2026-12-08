"""Email invitations: token security, email matching, roles, tenant scoping, and failure handling."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.database import SessionFactory
from app.email.sender import DisabledSender, EmailError, EmailMessage, get_email_sender
from app.main import app
from app.models import AuditLog, Invitation
from tests.conftest import auth, register
from tests.test_documents_api import add_member


class Outbox:
    enabled = True

    def __init__(self, fail: bool = False) -> None:
        self.messages: list[EmailMessage] = []
        self.fail = fail

    async def send(self, message: EmailMessage) -> None:
        if self.fail:
            raise EmailError("Resend rejected the message (HTTP 500)")
        self.messages.append(message)

    def token(self) -> str:
        msg = next(m for m in reversed(self.messages) if "invitations/accept" in m.text)
        return re.search(r"token=([\w-]+)", msg.text).group(1)


@pytest.fixture
def outbox():
    box = Outbox()
    app.dependency_overrides[get_email_sender] = lambda: box
    yield box
    app.dependency_overrides.pop(get_email_sender, None)


def base(who):
    return f"/api/v1/workspaces/{who['workspace_id']}/invitations"


async def invite(client, who, email, role="member"):
    return await client.post(base(who), headers=who["headers"], json={"email": email, "role": role})


async def accept(client, headers, token):
    return await client.post("/api/v1/invitations/accept", headers=headers, json={"token": token})


async def test_invite_register_accept_grants_membership_with_the_role(client, alice, outbox):
    resp = await invite(client, alice, "New.Person@invitee-corp.com", "viewer")
    assert resp.status_code == 201 and resp.json()["email"] == "new.person@invitee-corp.com"
    assert outbox.messages[0].to == "new.person@invitee-corp.com" and "Alice" in outbox.messages[0].text

    invitee = await register(client, "new.person@invitee-corp.com", org="Invitee Org")
    headers = auth(invitee["tokens"])
    pre = await client.post("/api/v1/invitations/preview", json={"token": outbox.token()})
    assert pre.json()["organization_name"] == "Alpha Inc" and pre.json()["role"] == "viewer"

    got = await accept(client, headers, outbox.token())
    assert got.status_code == 200 and got.json()["workspace_id"] == alice["workspace_id"]
    members = (await client.get(f"/api/v1/workspaces/{alice['workspace_id']}/members", headers=alice["headers"])).json()
    assert {m["email"]: m["role"] for m in members["items"]}["new.person@invitee-corp.com"] == "viewer"
    # the invitation is spent
    assert (await accept(client, headers, outbox.token())).status_code == 400
    assert (await client.get(base(alice), headers=alice["headers"])).json()["total"] == 0


async def test_token_is_stored_hashed(client, alice, outbox):
    await invite(client, alice, "h@invitee-corp.com")
    async with SessionFactory() as s:
        stored = (await s.execute(select(Invitation))).scalar_one()
    assert outbox.token() not in stored.token_hash and len(stored.token_hash) == 64


async def test_only_the_invited_email_can_accept(client, alice, outbox):
    await invite(client, alice, "right@invitee-corp.com")
    other = await register(client, "wrong@invitee-corp.com")
    resp = await accept(client, auth(other["tokens"]), outbox.token())
    assert resp.status_code == 403
    still_pending = (await client.get(base(alice), headers=alice["headers"])).json()["total"]
    assert still_pending == 1  # a wrong-account attempt does not burn the invitation


async def test_accept_requires_authentication(client, alice, outbox):
    await invite(client, alice, "anon@invitee-corp.com")
    resp = await client.post("/api/v1/invitations/accept", json={"token": outbox.token()})
    assert resp.status_code == 401


async def test_expired_revoked_and_unknown_tokens_are_rejected(client, alice, outbox):
    await invite(client, alice, "exp@invitee-corp.com")
    expired = outbox.token()
    invitee = await register(client, "exp@invitee-corp.com")
    headers = auth(invitee["tokens"])
    async with SessionFactory() as s:
        await s.execute(update(Invitation).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert (await accept(client, headers, expired)).status_code == 400
    assert (await accept(client, headers, "x" * 43)).status_code == 400

    created = await invite(client, alice, "exp@invitee-corp.com")
    token = outbox.token()
    assert (await client.delete(f"{base(alice)}/{created.json()['id']}", headers=alice["headers"])).status_code == 204
    assert (await accept(client, headers, token)).status_code == 400


async def test_reinviting_replaces_the_previous_link(client, alice, outbox):
    await invite(client, alice, "twice@invitee-corp.com")
    first = outbox.token()
    await invite(client, alice, "twice@invitee-corp.com", "admin")
    invitee = await register(client, "twice@invitee-corp.com")
    headers = auth(invitee["tokens"])
    assert (await accept(client, headers, first)).status_code == 400
    assert (await accept(client, headers, outbox.token())).status_code == 200
    assert (await client.get(base(alice), headers=alice["headers"])).json()["total"] == 0


async def test_cannot_invite_existing_member_and_roles_are_gated(client, alice, outbox):
    await add_member(client, alice, "member@invitee-corp.com", "member")
    assert (await invite(client, alice, "member@invitee-corp.com")).status_code == 409
    admin = await add_member(client, alice, "admin@invitee-corp.com", "admin")
    admin_ctx = {"headers": admin["headers"], "workspace_id": alice["workspace_id"]}
    assert (
        await invite(client, admin_ctx, "o@invitee-corp.com", "owner")
    ).status_code == 403  # only owners grant owner
    assert (await invite(client, admin_ctx, "ok@invitee-corp.com", "member")).status_code == 201
    assert (await invite(client, alice, "boss@invitee-corp.com", "owner")).status_code == 201


async def test_members_and_other_tenants_cannot_manage_invitations(client, alice, bob, outbox):
    member = await add_member(client, alice, "plain@invitee-corp.com", "member")
    ctx = {"headers": member["headers"], "workspace_id": alice["workspace_id"]}
    assert (await invite(client, ctx, "x@invitee-corp.com")).status_code == 403
    assert (await client.get(base(ctx), headers=member["headers"])).status_code == 403
    created = await invite(client, alice, "t@invitee-corp.com")
    foreign = {"headers": bob["headers"], "workspace_id": alice["workspace_id"]}
    assert (await invite(client, foreign, "y@invitee-corp.com")).status_code == 404
    assert (await client.delete(f"{base(alice)}/{created.json()['id']}", headers=bob["headers"])).status_code == 404
    # Bob's own workspace cannot revoke Alice's invitation by id either
    own = f"/api/v1/workspaces/{bob['workspace_id']}/invitations/{created.json()['id']}"
    assert (await client.delete(own, headers=bob["headers"])).status_code == 404


async def test_email_not_configured_is_reported_honestly(client, alice):
    app.dependency_overrides[get_email_sender] = lambda: DisabledSender()
    try:
        resp = await invite(client, alice, "n@invitee-corp.com")
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
    assert resp.status_code == 503 and "not configured" in resp.json()["error"]["message"]
    async with SessionFactory() as s:
        assert (await s.execute(select(Invitation))).first() is None


async def test_send_failure_revokes_the_invitation(client, alice):
    app.dependency_overrides[get_email_sender] = lambda: Outbox(fail=True)
    try:
        resp = await invite(client, alice, "f@invitee-corp.com")
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
    assert resp.status_code == 503
    assert (await client.get(base(alice), headers=alice["headers"])).json()["total"] == 0


async def test_audit_trail_omits_the_invited_address(client, alice, outbox):
    await invite(client, alice, "audit@invitee-corp.com")
    invitee = await register(client, "audit@invitee-corp.com")
    await accept(client, auth(invitee["tokens"]), outbox.token())
    async with SessionFactory() as s:
        rows = list((await s.execute(select(AuditLog).where(AuditLog.action.like("member.invite%")))).scalars())
    assert {r.action for r in rows} == {"member.invite", "member.invite_accept"}
    assert "audit@invitee-corp.com" not in str([r.details for r in rows])


async def test_pending_list_hides_token_and_shows_only_pending(client, alice, outbox):
    await invite(client, alice, "p1@invitee-corp.com")
    body = (await client.get(base(alice), headers=alice["headers"])).json()
    assert body["total"] == 1 and set(body["items"][0]) == {"id", "email", "role", "expires_at", "created_at"}
