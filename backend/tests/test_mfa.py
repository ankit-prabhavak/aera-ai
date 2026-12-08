"""TOTP MFA: RFC vectors, enrolment, two-step login, replay and recovery-code safety, lockout and disabling."""

import base64

import pytest
from sqlalchemy import select

from app.core import totp
from app.core.database import SessionFactory
from app.models import AuditLog, MfaRecoveryCode, User
from tests.conftest import PASSWORD, auth, register

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("moment", "expected"),
    [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_matches_rfc_6238_vectors(moment, expected):
    assert totp.totp(RFC_SECRET, totp.current_step(moment)) == expected
    assert totp.match_step(RFC_SECRET, expected, now=moment) == totp.current_step(moment)


def test_drift_window_is_one_step_and_junk_is_rejected():
    now = 1_700_000_000
    step = totp.current_step(now)
    assert totp.match_step(RFC_SECRET, totp.totp(RFC_SECRET, step - 1), now) == step - 1
    assert totp.match_step(RFC_SECRET, totp.totp(RFC_SECRET, step + 2), now) is None
    for junk in ("", "12345", "abcdef", "1234567"):
        assert totp.match_step(RFC_SECRET, junk, now) is None


def test_secret_encryption_round_trips_and_rejects_tampering():
    token = totp.encrypt_secret("ABCDEF")
    assert "ABCDEF" not in token and totp.decrypt_secret(token) == "ABCDEF"
    assert totp.decrypt_secret(token[:-4] + "AAAA") is None


def code_for(secret: str, offset: int = 0) -> str:
    return totp.totp(secret, totp.current_step() + offset)


async def enrol(client, email="mfa@mfa-corp.com"):
    data = await register(client, email)
    headers = auth(data["tokens"])
    setup = (await client.post("/api/v1/auth/mfa/setup", headers=headers)).json()
    secret = setup["secret"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/") and secret in setup["otpauth_uri"]
    resp = await client.post("/api/v1/auth/mfa/enable", headers=headers, json={"code": code_for(secret)})
    assert resp.status_code == 200, resp.text
    return {"email": email, "headers": headers, "secret": secret, "recovery": resp.json()["recovery_codes"]}


async def login(client, email):
    return await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})


async def test_enrolment_stores_encrypted_secret_and_hashed_recovery_codes(client):
    who = await enrol(client)
    assert len(who["recovery"]) == 10 and len(set(who["recovery"])) == 10
    async with SessionFactory() as s:
        user = (await s.execute(select(User).where(User.email == who["email"]))).scalar_one()
        hashes = (await s.execute(select(MfaRecoveryCode.code_hash))).scalars().all()
    assert user.mfa_enabled_at is not None and who["secret"] not in user.mfa_secret_enc
    assert not set(who["recovery"]) & set(hashes)
    me = await client.get("/api/v1/users/me", headers=who["headers"])
    assert me.json()["mfa_enabled"] is True


async def test_enable_needs_a_correct_code_and_pending_setup(client):
    data = await register(client, "e1@mfa-corp.com")
    headers = auth(data["tokens"])
    assert (await client.post("/api/v1/auth/mfa/enable", headers=headers, json={"code": "123456"})).status_code == 400
    await client.post("/api/v1/auth/mfa/setup", headers=headers)
    assert (await client.post("/api/v1/auth/mfa/enable", headers=headers, json={"code": "000000"})).status_code == 400
    me = await client.get("/api/v1/users/me", headers=headers)
    assert me.json()["mfa_enabled"] is False


async def test_login_is_two_step_and_issues_no_tokens_after_the_password(client):
    who = await enrol(client)
    first = await login(client, who["email"])
    body = first.json()
    assert first.status_code == 200 and body["mfa_required"] is True and body["tokens"] is None and body["user"] is None
    # the challenge is not an access token
    assert (
        await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {body['mfa_token']}"})
    ).status_code == 401

    # the step used while enrolling is spent, so wait for the next one
    code = code_for(who["secret"], 1)
    done = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": body["mfa_token"], "code": code})
    assert done.status_code == 200 and done.json()["tokens"]["access_token"]


async def test_a_code_cannot_be_replayed(client):
    who = await enrol(client)
    code = code_for(who["secret"], 1)
    for expected in (200, 401):
        challenge = (await login(client, who["email"])).json()["mfa_token"]
        resp = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": code})
        assert resp.status_code == expected


async def test_recovery_codes_work_once_only(client):
    who = await enrol(client)
    code = who["recovery"][0]
    challenge = (await login(client, who["email"])).json()["mfa_token"]
    ok = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": code.upper()})
    assert ok.status_code == 200
    challenge = (await login(client, who["email"])).json()["mfa_token"]
    again = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": code})
    assert again.status_code == 401


async def test_wrong_codes_lock_the_account_like_wrong_passwords(client):
    who = await enrol(client)
    challenge = (await login(client, who["email"])).json()["mfa_token"]
    for _ in range(5):
        r = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": "000000"})
        assert r.status_code == 401
    good = code_for(who["secret"], 1)
    locked = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": good})
    assert locked.status_code == 401  # even a correct code is refused while locked
    assert (await login(client, who["email"])).status_code == 401


async def test_expired_or_forged_challenge_is_rejected(client):
    who = await enrol(client)
    for token in ("x" * 40, who["headers"]["Authorization"].split()[1]):  # garbage, and a real *access* token
        r = await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": token, "code": "123456"})
        assert r.status_code == 401


async def test_disable_requires_password_and_a_code(client):
    who = await enrol(client)
    url = "/api/v1/auth/mfa/disable"
    bad_pw = await client.post(
        url, headers=who["headers"], json={"password": "wrong-password1", "code": who["recovery"][0]}
    )
    assert bad_pw.status_code == 401
    ok = await client.post(url, headers=who["headers"], json={"password": PASSWORD, "code": who["recovery"][1]})
    assert ok.status_code == 204
    plain = await login(client, who["email"])
    assert plain.json()["tokens"]["access_token"] and plain.json()["mfa_required"] is False
    async with SessionFactory() as s:
        assert (await s.execute(select(MfaRecoveryCode))).first() is None


async def test_unauthenticated_mfa_management_is_refused(client):
    for path in ("setup", "enable", "disable"):
        assert (await client.post(f"/api/v1/auth/mfa/{path}", json={})).status_code in (401, 422)


async def test_audit_trail_has_no_codes_or_secrets(client):
    who = await enrol(client)
    challenge = (await login(client, who["email"])).json()["mfa_token"]
    await client.post("/api/v1/auth/mfa/verify", json={"mfa_token": challenge, "code": "000000"})
    async with SessionFactory() as s:
        rows = (await s.execute(select(AuditLog))).scalars().all()
        blob = str([vars(r) for r in rows])
    assert who["secret"] not in blob and who["recovery"][0] not in blob and "mfa_login" in blob
