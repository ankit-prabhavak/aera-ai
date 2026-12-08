from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.models import AuditLog, RefreshToken
from tests.conftest import PASSWORD, auth, register


async def test_register_creates_org_workspace_and_owner_role(client):
    data = await register(client, "Alice@Example.com", org="Acme Corp")
    assert data["user"]["email"] == "alice@example.com"  # normalized
    assert data["tokens"]["token_type"] == "bearer"

    me = (await client.get("/api/v1/users/me", headers=auth(data["tokens"]))).json()
    assert me["organizations"][0]["name"] == "Acme Corp"
    assert me["organizations"][0]["role"] == "owner"

    ws = (await client.get("/api/v1/workspaces", headers=auth(data["tokens"]))).json()
    assert ws["total"] == 1 and ws["items"][0]["my_role"] == "owner"


async def test_register_duplicate_email_conflicts(client):
    await register(client, "dup@example.com")
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "DUP@example.com", "password": PASSWORD, "full_name": "X", "organization_name": "Other Org"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "conflict"


async def test_register_rejects_weak_password_without_echoing_it(client):
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "short", "full_name": "A", "organization_name": "Org"},
    )
    assert resp.status_code == 422
    assert "short" not in resp.text.replace("too short", "")  # submitted value is never echoed
    assert resp.json()["error"]["code"] == "validation_error"


async def test_passwords_are_stored_hashed(client):
    await register(client, "hash@example.com")
    async with SessionFactory() as s:
        stored = (await s.execute(text("SELECT password_hash FROM users"))).scalar_one()
    assert stored.startswith("$argon2") and PASSWORD not in stored


async def test_login_success_and_failures_are_generic(client):
    await register(client, "login@example.com")
    ok = await client.post("/api/v1/auth/login", json={"email": "login@example.com", "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["tokens"]["access_token"]

    wrong_pw = await client.post("/api/v1/auth/login", json={"email": "login@example.com", "password": "nope-nope-1"})
    no_user = await client.post("/api/v1/auth/login", json={"email": "ghost@example.com", "password": "nope-nope-1"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json()["error"]["message"] == no_user.json()["error"]["message"]


async def test_failed_login_is_audited_without_password(client):
    await register(client, "audit@example.com")
    await client.post("/api/v1/auth/login", json={"email": "audit@example.com", "password": "wrong-pass-123"})
    async with SessionFactory() as s:
        rows = (await s.execute(select(AuditLog).where(AuditLog.action == "auth.login"))).scalars().all()
    assert any(r.outcome == "failure" for r in rows)
    assert "wrong-pass-123" not in str([r.details for r in rows])


async def test_refresh_rotates_and_old_token_is_rejected(client):
    tokens = (await register(client, "rot@example.com"))["tokens"]
    r1 = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r1.status_code == 200
    new = r1.json()
    assert new["refresh_token"] != tokens["refresh_token"]

    replay = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert replay.status_code == 401


async def test_refresh_token_reuse_revokes_whole_family(client):
    tokens = (await register(client, "family@example.com"))["tokens"]
    new = (await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})).json()

    # Attacker replays the already-rotated token -> family revoked...
    await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    # ...so even the legitimately issued newer token no longer works.
    resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": new["refresh_token"]})
    assert resp.status_code == 401

    async with SessionFactory() as s:
        actions = (await s.execute(select(AuditLog.action))).scalars().all()
    assert "auth.refresh_reuse_detected" in actions


async def test_expired_refresh_token_rejected(client):
    tokens = (await register(client, "exp@example.com"))["tokens"]
    async with SessionFactory() as s:
        await s.execute(
            RefreshToken.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
        await s.commit()
    resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 401


async def test_logout_revokes_refresh_token(client):
    tokens = (await register(client, "out@example.com"))["tokens"]
    out = await client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert out.status_code == 204
    resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert resp.status_code == 401


# ---- JWT validation -------------------------------------------------------


async def test_protected_route_requires_token(client):
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


async def test_garbage_and_wrong_signature_tokens_rejected(client):
    for token in ("not-a-jwt", jwt.encode({"sub": "x"}, "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")):
        resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        assert resp.status_code == 401


async def test_expired_access_token_rejected(client):
    data = await register(client, "tok@example.com")
    settings = get_settings()
    expired = jwt.encode(
        {
            "sub": data["user"]["id"],
            "type": "access",
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert resp.status_code == 401


async def test_alg_none_token_rejected(client):
    data = await register(client, "none@example.com")
    forged = jwt.encode({"sub": data["user"]["id"], "type": "access"}, key=None, algorithm="none")
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {forged}"})
    assert resp.status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client):
    tokens = (await register(client, "swap@example.com"))["tokens"]
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert resp.status_code == 401


async def test_token_type_confusion_rejected(client):
    data = await register(client, "type@example.com")
    settings = get_settings()
    wrong_type = jwt.encode(
        {"sub": data["user"]["id"], "type": "refresh", "exp": datetime.now(UTC) + timedelta(minutes=5)},
        settings.jwt_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {wrong_type}"})
    assert resp.status_code == 401


# ---- Rate limiting --------------------------------------------------------


async def test_auth_rate_limit_enforced(client):
    from app.core.rate_limiter import rate_limiter

    rate_limiter.enabled = True
    try:
        statuses = [
            (await client.post("/api/v1/auth/login", json={"email": "x@example.com", "password": "whatever-123"})).status_code
            for _ in range(15)
        ]
    finally:
        rate_limiter.enabled = False
    assert 429 in statuses
    assert statuses[0] == 401  # limited only after the configured budget is spent


async def test_error_envelope_has_request_id(client):
    resp = await client.get("/api/v1/users/me")
    err = resp.json()["error"]
    assert err["request_id"] and resp.headers["x-request-id"] == err["request_id"]


# --- account lockout ---------------------------------------------------------------------------------------


async def _login(client, email, password):
    return await client.post("/api/v1/auth/login", json={"email": email, "password": password})


async def test_account_locks_after_repeated_failures_even_for_the_right_password(client):
    await register(client, "lock@lock-corp.com")
    for _ in range(5):
        assert (await _login(client, "lock@lock-corp.com", "wrong-password-123")).status_code == 401
    locked = await _login(client, "lock@lock-corp.com", PASSWORD)
    unknown = await _login(client, "nobody@lock-corp.com", "wrong-password-123")
    assert locked.status_code == 401
    strip = lambda r: {k: v for k, v in r.json()["error"].items() if k != "request_id"}  # noqa: E731
    assert strip(locked) == strip(unknown)  # indistinguishable from an unknown account


async def test_lock_expires_and_success_resets_the_counter(client):
    from sqlalchemy import update

    from app.models import User

    await register(client, "reset@lock-corp.com")
    for _ in range(4):
        await _login(client, "reset@lock-corp.com", "wrong-password-123")
    assert (await _login(client, "reset@lock-corp.com", PASSWORD)).status_code == 200  # 4 < threshold
    for _ in range(4):  # counter was reset, so four more failures still do not lock
        await _login(client, "reset@lock-corp.com", "wrong-password-123")
    assert (await _login(client, "reset@lock-corp.com", PASSWORD)).status_code == 200

    for _ in range(5):
        await _login(client, "reset@lock-corp.com", "wrong-password-123")
    assert (await _login(client, "reset@lock-corp.com", PASSWORD)).status_code == 401
    async with SessionFactory() as s:  # time passes
        await s.execute(update(User).values(locked_until=datetime.now(UTC) - timedelta(seconds=1)))
        await s.commit()
    assert (await _login(client, "reset@lock-corp.com", PASSWORD)).status_code == 200


async def test_lockout_is_per_account_and_audited(client):
    await register(client, "a@lock-corp.com")
    await register(client, "b@lock-corp.com")
    for _ in range(5):
        await _login(client, "a@lock-corp.com", "wrong-password-123")
    assert (await _login(client, "b@lock-corp.com", PASSWORD)).status_code == 200
    await _login(client, "a@lock-corp.com", PASSWORD)  # rejected while locked
    async with SessionFactory() as s:
        outcomes = [r.outcome for r in (await s.execute(select(AuditLog).where(AuditLog.action == "auth.login"))).scalars()]
    assert "lockout_started" in outcomes and "locked" in outcomes
