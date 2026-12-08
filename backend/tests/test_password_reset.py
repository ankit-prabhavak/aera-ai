"""Password reset and the email layer. The Resend HTTP call is exercised against httpx's mock transport:
no network is used, so these tests pin the exact request shape rather than prove delivery."""

import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.database import SessionFactory
from app.email.sender import (
    DisabledSender,
    EmailError,
    EmailMessage,
    ResendSender,
    build_sender,
    get_email_sender,
    send_safely,
)
from app.main import app
from app.models import AuditLog, PasswordResetToken
from tests.conftest import PASSWORD, register

REQ = "/api/v1/auth/password-reset/request"
CONFIRM = "/api/v1/auth/password-reset/confirm"
NEW_PASSWORD = "brand-new-passw0rd"


class Outbox:
    enabled = True

    def __init__(self) -> None:
        self.messages: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.messages.append(message)

    @property
    def resets(self) -> list[EmailMessage]:
        """Password-reset emails only (registration also sends a verification email)."""
        return [m for m in self.messages if "reset-password" in m.text]

    def token(self) -> str:
        msg = next(m for m in reversed(self.messages) if "reset-password" in m.text)
        return re.search(r"token=([\w-]+)", msg.text).group(1)


@pytest.fixture
def outbox():
    box = Outbox()
    app.dependency_overrides[get_email_sender] = lambda: box
    yield box
    app.dependency_overrides.pop(get_email_sender, None)


async def login(client, email, password):
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def test_full_reset_flow_changes_password_and_signs_out_everywhere(client, outbox):
    data = await register(client, "reset@reset-corp.com")
    refresh = data["tokens"]["refresh_token"]
    assert (await client.post(REQ, json={"email": "reset@reset-corp.com"})).status_code == 202
    assert len(outbox.resets) == 1 and outbox.resets[0].to == "reset@reset-corp.com"
    assert "/reset-password?token=" in outbox.resets[0].text

    assert (await client.post(CONFIRM, json={"token": outbox.token(), "new_password": NEW_PASSWORD})).status_code == 204
    assert (await login(client, "reset@reset-corp.com", PASSWORD)).status_code == 401
    assert (await login(client, "reset@reset-corp.com", NEW_PASSWORD)).status_code == 200
    # the old session's refresh token no longer works
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh})).status_code == 401
    async with SessionFactory() as s:
        actions = {r.action for r in (await s.execute(select(AuditLog))).scalars()}
    assert {"auth.password_reset_requested", "auth.password_reset"} <= actions


async def test_token_is_single_use_and_stored_hashed(client, outbox):
    await register(client, "once@reset-corp.com")
    await client.post(REQ, json={"email": "once@reset-corp.com"})
    token = outbox.token()
    async with SessionFactory() as s:
        stored = (await s.execute(select(PasswordResetToken))).scalar_one()
    assert token not in stored.token_hash and len(stored.token_hash) == 64
    assert (await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})).status_code == 204
    again = await client.post(CONFIRM, json={"token": token, "new_password": "another-passw0rd1"})
    assert again.status_code == 400


async def test_expired_and_unknown_tokens_are_rejected(client, outbox):
    await register(client, "exp@reset-corp.com")
    await client.post(REQ, json={"email": "exp@reset-corp.com"})
    token = outbox.token()
    async with SessionFactory() as s:
        await s.execute(update(PasswordResetToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert (await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})).status_code == 400
    assert (await client.post(CONFIRM, json={"token": "x" * 43, "new_password": NEW_PASSWORD})).status_code == 400
    assert (await login(client, "exp@reset-corp.com", PASSWORD)).status_code == 200  # unchanged


async def test_request_never_reveals_whether_the_email_exists(client, outbox):
    await register(client, "known@reset-corp.com")
    known = await client.post(REQ, json={"email": "known@reset-corp.com"})
    unknown = await client.post(REQ, json={"email": "ghost@reset-corp.com"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
    assert [m.to for m in outbox.resets] == ["known@reset-corp.com"]


async def test_cooldown_prevents_inbox_flooding_and_only_newest_link_works(client, outbox):
    await register(client, "flood@reset-corp.com")
    for _ in range(3):
        await client.post(REQ, json={"email": "flood@reset-corp.com"})
    assert len(outbox.resets) == 1  # cooldown suppressed the repeats
    first = outbox.token()
    async with SessionFactory() as s:  # age the token past the cooldown, then request again
        await s.execute(update(PasswordResetToken).values(created_at=datetime.now(UTC) - timedelta(minutes=5)))
        await s.commit()
    await client.post(REQ, json={"email": "flood@reset-corp.com"})
    assert len(outbox.resets) == 2
    assert (await client.post(CONFIRM, json={"token": first, "new_password": NEW_PASSWORD})).status_code == 400
    assert (await client.post(CONFIRM, json={"token": outbox.token(), "new_password": NEW_PASSWORD})).status_code == 204


async def test_reset_clears_a_lockout(client, outbox):
    await register(client, "locked@reset-corp.com")
    for _ in range(5):
        await login(client, "locked@reset-corp.com", "wrong-password-123")
    await client.post(REQ, json={"email": "locked@reset-corp.com"})
    await client.post(CONFIRM, json={"token": outbox.token(), "new_password": NEW_PASSWORD})
    assert (await login(client, "locked@reset-corp.com", NEW_PASSWORD)).status_code == 200


async def test_weak_new_password_is_rejected_without_burning_the_token(client, outbox):
    await register(client, "weak@reset-corp.com")
    await client.post(REQ, json={"email": "weak@reset-corp.com"})
    token = outbox.token()
    assert (await client.post(CONFIRM, json={"token": token, "new_password": "short"})).status_code == 422
    assert (await client.post(CONFIRM, json={"token": token, "new_password": "onlyletterspassword"})).status_code == 422
    assert (await client.post(CONFIRM, json={"token": token, "new_password": NEW_PASSWORD})).status_code == 204


async def test_disabled_email_sends_nothing_and_stores_no_token(client):
    app.dependency_overrides[get_email_sender] = lambda: DisabledSender()
    try:
        await register(client, "off@reset-corp.com")
        assert (await client.post(REQ, json={"email": "off@reset-corp.com"})).status_code == 202
    finally:
        app.dependency_overrides.pop(get_email_sender, None)
    async with SessionFactory() as s:
        assert (await s.execute(select(PasswordResetToken))).first() is None


# --- the Resend sender --------------------------------------------------------------------------------------


MSG = EmailMessage("to@example.com", "Subject", "plain", "<p>html</p>")


async def test_resend_sender_posts_the_expected_request():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = (
            str(request.url),
            request.headers["authorization"],
            json.loads(request.content),
        )
        return httpx.Response(200, json={"id": "abc"})

    sender = ResendSender("re_key", "AERA <no-reply@x.com>", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    await sender.send(MSG)
    assert seen["url"] == "https://api.resend.com/emails" and seen["auth"] == "Bearer re_key"
    assert seen["body"] == {"from": "AERA <no-reply@x.com>", "to": ["to@example.com"], "subject": "Subject",
                            "text": "plain", "html": "<p>html</p>"}  # fmt: skip


async def test_resend_errors_become_emailerror_without_leaking_content():
    sender = ResendSender(
        "re_key",
        "a@x.com",
        httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(422, json={"message": "to@example.com invalid"}))
        ),
    )
    with pytest.raises(EmailError) as exc:
        await sender.send(MSG)
    assert "422" in str(exc.value) and "to@example.com" not in str(exc.value)
    assert await send_safely(sender, MSG) is False  # swallowed for background use


async def test_resend_network_failure_is_an_emailerror():
    def boom(request):
        raise httpx.ConnectError("down")

    sender = ResendSender("k", "a@x.com", httpx.AsyncClient(transport=httpx.MockTransport(boom)))
    with pytest.raises(EmailError):
        await sender.send(MSG)


def test_build_sender_selects_backend_and_requires_credentials():
    base = {"database_url": "postgresql+asyncpg://u:p@h/d", "jwt_secret_key": "x" * 40}
    assert isinstance(build_sender(Settings(**base)), DisabledSender)
    with pytest.raises(EmailError):
        build_sender(Settings(**base, email_backend="resend"))
    ok = build_sender(Settings(**base, email_backend="resend", resend_api_key="k", email_from="A <a@x.com>"))
    assert isinstance(ok, ResendSender)


def test_templates_escape_html():
    from app.email import templates

    msg = templates.invitation("t@x.com", "https://a.b/?x=1&y=2", "<b>Eve</b>", "Acme <script>", "member", 7)
    assert "<script>" not in msg.html and "&lt;script&gt;" in msg.html and "<b>Eve</b>" not in msg.html
