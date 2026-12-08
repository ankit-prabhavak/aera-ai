"""Email verification: single-use hashed tokens, resend cooldown, implicit verification, and member squatting."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.email.sender import DisabledSender, EmailMessage, get_email_sender
from app.main import app
from app.models import EmailVerificationToken, User
from tests.conftest import PASSWORD, auth, register

CONFIRM = "/api/v1/auth/email-verification/confirm"
RESEND = "/api/v1/auth/email-verification/resend"


class Outbox:
    enabled = True

    def __init__(self) -> None:
        self.messages: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.messages.append(message)

    def token(self) -> str:
        msg = next(m for m in reversed(self.messages) if "verify-email" in m.text)
        return re.search(r"token=([\w-]+)", msg.text).group(1)


@pytest.fixture
def outbox():
    box = Outbox()
    app.dependency_overrides[get_email_sender] = lambda: box
    yield box
    app.dependency_overrides.pop(get_email_sender, None)


async def verified_at(email: str):
    async with SessionFactory() as s:
        return (await s.execute(select(User.email_verified_at).where(User.email == email))).scalar_one()


async def test_register_sends_verification_and_link_verifies_once(client, outbox):
    data = await register(client, "v1@verify-corp.com")
    assert data["user"]["email_verified"] is False
    assert len(outbox.messages) == 1 and outbox.messages[0].to == "v1@verify-corp.com"

    token = outbox.token()
    assert (await client.post(CONFIRM, json={"token": token})).status_code == 204
    assert await verified_at("v1@verify-corp.com") is not None
    me = await client.get("/api/v1/users/me", headers=auth(data["tokens"]))
    assert me.json()["email_verified"] is True

    reuse = await client.post(CONFIRM, json={"token": token})
    assert reuse.status_code == 400


async def test_garbage_and_expired_tokens_are_rejected(client, outbox):
    await register(client, "v2@verify-corp.com")
    assert (await client.post(CONFIRM, json={"token": "x" * 43})).status_code == 400
    async with SessionFactory() as s:
        await s.execute(update(EmailVerificationToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert (await client.post(CONFIRM, json={"token": outbox.token()})).status_code == 400
    assert await verified_at("v2@verify-corp.com") is None


async def test_tokens_are_stored_hashed(client, outbox):
    await register(client, "v3@verify-corp.com")
    raw = outbox.token()
    async with SessionFactory() as s:
        hashes = (await s.execute(select(EmailVerificationToken.token_hash))).scalars().all()
    assert raw not in hashes and all(len(h) == 64 for h in hashes)


async def test_resend_respects_cooldown_and_newest_link_wins(client, outbox):
    data = await register(client, "v4@verify-corp.com")
    headers = auth(data["tokens"])
    first = outbox.token()
    assert (await client.post(RESEND, headers=headers)).status_code == 202
    assert len(outbox.messages) == 1  # inside the cooldown: accepted, nothing sent

    async with SessionFactory() as s:
        await s.execute(update(EmailVerificationToken).values(created_at=datetime.now(UTC) - timedelta(minutes=5)))
        await s.commit()
    assert (await client.post(RESEND, headers=headers)).status_code == 202
    assert len(outbox.messages) == 2
    assert (await client.post(CONFIRM, json={"token": first})).status_code == 400
    assert (await client.post(CONFIRM, json={"token": outbox.token()})).status_code == 204


async def test_resend_requires_auth_and_configured_email(client, outbox):
    assert (await client.post(RESEND)).status_code == 401
    data = await register(client, "v5@verify-corp.com")
    app.dependency_overrides[get_email_sender] = lambda: DisabledSender()
    assert (await client.post(RESEND, headers=auth(data["tokens"]))).status_code == 503


async def test_resend_is_a_noop_once_verified(client, outbox):
    data = await register(client, "v6@verify-corp.com")
    await client.post(CONFIRM, json={"token": outbox.token()})
    assert (await client.post(RESEND, headers=auth(data["tokens"]))).status_code == 202
    assert len(outbox.messages) == 1


async def test_password_reset_also_verifies_the_address(client, outbox):
    await register(client, "v7@verify-corp.com")
    await client.post("/api/v1/auth/password-reset/request", json={"email": "v7@verify-corp.com"})
    msg = next(m for m in outbox.messages if "reset-password" in m.text)
    token = re.search(r"token=([\w-]+)", msg.text).group(1)
    resp = await client.post(
        "/api/v1/auth/password-reset/confirm", json={"token": token, "new_password": PASSWORD + "x1"}
    )
    assert resp.status_code == 204
    assert await verified_at("v7@verify-corp.com") is not None


async def test_features_endpoint_reports_email_availability(client, outbox):
    assert (await client.get("/api/v1/auth/features")).json() == {"email": True}
    app.dependency_overrides[get_email_sender] = lambda: DisabledSender()
    assert (await client.get("/api/v1/auth/features")).json() == {"email": False}


async def test_add_member_refuses_unverified_accounts_when_email_is_on(client, alice, monkeypatch):
    monkeypatch.setattr(get_settings(), "email_backend", "log")
    await register(client, "squat@verify-corp.com", org="Squat Org")
    url = f"/api/v1/workspaces/{alice['workspace_id']}/members"
    resp = await client.post(url, headers=alice["headers"], json={"email": "squat@verify-corp.com", "role": "member"})
    assert resp.status_code == 409

    async with SessionFactory() as s:
        await s.execute(
            update(User).where(User.email == "squat@verify-corp.com").values(email_verified_at=datetime.now(UTC))
        )
        await s.commit()
    resp = await client.post(url, headers=alice["headers"], json={"email": "squat@verify-corp.com", "role": "member"})
    assert resp.status_code == 201
