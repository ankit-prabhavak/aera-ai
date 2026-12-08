"""The shared (Postgres) rate limiter: correctness, sharing across instances, failure mode, and wiring."""

import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.rate_limiter import RateLimiter, parse_rate
from app.main import app


def make(backend="postgres") -> RateLimiter:
    lim = RateLimiter()
    lim.backend = backend
    return lim


@pytest.mark.parametrize(
    ("spec", "expected"),
    [("10/minute", (10, 60)), ("5/second", (5, 1)), ("100/hour", (100, 3600)), (" 3 / minutes ", (3, 60))],
)
def test_parse_rate(spec, expected):
    assert parse_rate(spec) == expected


@pytest.mark.parametrize("bad", ["", "10", "ten/minute", "10/day", "-1/minute"])
def test_parse_rate_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_rate(bad)


async def test_allows_up_to_the_limit_then_blocks_with_retry_after():
    lim = make()
    results = [await lim.hit("k1", 3, 60) for _ in range(5)]
    assert results[:3] == [None, None, None]
    assert all(r is not None and 0 < r <= 60 for r in results[3:])


async def test_keys_are_independent():
    lim = make()
    for _ in range(3):
        await lim.hit("a", 3, 60)
    assert await lim.hit("a", 3, 60) is not None
    assert await lim.hit("b", 3, 60) is None


async def test_two_instances_share_the_same_counts():
    """The point of the shared store: replicas do not each get their own budget."""
    one, two = make(), make()
    assert await one.hit("shared", 2, 60) is None
    assert await two.hit("shared", 2, 60) is None
    assert await one.hit("shared", 2, 60) is not None
    assert await two.hit("shared", 2, 60) is not None


async def test_previous_window_counts_toward_the_estimate():
    """Uses a one-day window and a huge previous count so the weighted estimate exceeds the limit wherever in the
    window the test happens to run (the weight 1 - elapsed/window only vanishes in the window's last instant)."""
    lim = make()
    insert = text(
        "INSERT INTO rate_limit_counters (key, window_start, count) "
        "VALUES (:k, floor(extract(epoch FROM clock_timestamp()) / 86400)::bigint * 86400 - :back, 1000000)"
    )
    async with SessionFactory() as s:
        await s.execute(insert, {"k": "prev", "back": 86400})
        await s.execute(insert, {"k": "old", "back": 864000})
        await s.commit()
    assert await lim.hit("prev", 5, 86400) is not None  # last window's traffic still weighs in
    assert await lim.hit("old", 5, 86400) is None  # ten windows back is irrelevant


async def test_disabled_never_blocks_or_writes():
    lim = make()
    lim.enabled = False
    assert all([await lim.hit("off", 1, 60) is None for _ in range(5)])
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM rate_limit_counters"))).scalar_one() == 0


async def test_database_failure_allows_the_request_and_does_not_raise(monkeypatch):
    lim = make()

    async def boom(*a, **k):
        raise ConnectionError("db down")

    monkeypatch.setattr(lim, "_hit_postgres", boom)
    assert await lim.hit("x", 1, 60) is None


async def test_memory_backend_does_not_touch_the_database():
    lim = make("memory")
    assert [await lim.hit("m", 2, 60) for _ in range(3)][2] is not None
    async with SessionFactory() as s:
        assert (await s.execute(text("SELECT count(*) FROM rate_limit_counters"))).scalar_one() == 0


async def test_reset_clears_counts():
    lim = make()
    for _ in range(3):
        await lim.hit("r", 2, 60)
    assert await lim.hit("r", 2, 60) is not None
    await lim.reset()
    assert await lim.hit("r", 2, 60) is None


async def test_cleanup_removes_expired_windows(monkeypatch):
    lim = make()
    async with SessionFactory() as s:
        await s.execute(text("INSERT INTO rate_limit_counters VALUES ('stale', 1000, 5)"))
        await s.commit()
    monkeypatch.setattr("app.core.rate_limiter.random.random", lambda: 0.0)  # force the cleanup branch
    await lim.hit("fresh", 5, 60)
    async with SessionFactory() as s:
        keys = {r[0] for r in (await s.execute(text("SELECT key FROM rate_limit_counters"))).all()}
    assert keys == {"fresh"}


# --- wiring ---------------------------------------------------------------------------------------------------


async def test_auth_routes_are_limited_per_ip_and_route_and_return_retry_after(client):
    from app.core.rate_limiter import rate_limiter

    rate_limiter.enabled = True
    overridden = get_settings().model_copy(update={"auth_rate_limit": "3/minute"})
    app.dependency_overrides[get_settings] = lambda: overridden
    try:
        body = {"email": "x@example.com", "password": "whatever-123"}
        codes = [(await client.post("/api/v1/auth/login", json=body)).status_code for _ in range(5)]
        limited = await client.post("/api/v1/auth/login", json=body)
        other_route = await client.post("/api/v1/auth/refresh", json={"refresh_token": "x" * 40})
    finally:
        app.dependency_overrides.pop(get_settings, None)
        rate_limiter.enabled = False
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
    assert limited.json()["error"]["code"] == "rate_limited"
    assert int(limited.headers["Retry-After"]) >= 1
    assert other_route.status_code == 401  # separate budget per route
