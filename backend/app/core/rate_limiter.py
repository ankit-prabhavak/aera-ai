"""Rate limiting shared across API instances.

Backends (RATE_LIMIT_BACKEND):
- "postgres" (default): a sliding-window counter in an UNLOGGED table, one atomic upsert per check, so every
  replica sees the same counts and no extra infrastructure is needed. Cost: one small write per limited request.
- "memory": in-process, exact sliding window. Correct only for a single instance (tests and local use).

The postgres backend estimates the window as `current + previous * (1 - elapsed/window)`, the standard
sliding-window-counter approximation (never lets more than the limit through in a rolling window by more than a
small margin, without storing every hit). Rejected requests are counted too, so a client that keeps hammering stays
blocked. If the database check itself fails the request is allowed and the error is logged: rate limiting is a
defence in depth and must not turn a database blip into an outage of its own.
"""

import logging
import random
import re
import time
from collections import deque

from sqlalchemy import text

from app.core.database import SessionFactory

logger = logging.getLogger("aera.ratelimit")

_UNITS = {"second": 1, "minute": 60, "hour": 3600}
_SPEC = re.compile(r"^\s*(\d+)\s*/\s*(second|minute|hour)s?\s*$")

_HIT_SQL = text(
    """
    WITH t AS (
        SELECT floor(extract(epoch FROM clock_timestamp()) / :w)::bigint * :w AS ws,
               extract(epoch FROM clock_timestamp()) AS now
    ),
    cur AS (
        INSERT INTO rate_limit_counters (key, window_start, count)
        SELECT :k, ws, 1 FROM t
        ON CONFLICT (key, window_start) DO UPDATE SET count = rate_limit_counters.count + 1
        RETURNING count, window_start
    )
    SELECT cur.count,
           COALESCE((SELECT p.count FROM rate_limit_counters p
                     WHERE p.key = :k AND p.window_start = cur.window_start - :w), 0),
           (SELECT now FROM t) - cur.window_start
    FROM cur
    """
)
_CLEANUP_SQL = text("DELETE FROM rate_limit_counters WHERE window_start < extract(epoch FROM now()) - 7200")


def parse_rate(spec: str) -> tuple[int, int]:
    """'10/minute' -> (10, 60). Raises ValueError for anything else."""
    m = _SPEC.match(spec)
    if not m:
        raise ValueError(f"Invalid rate limit {spec!r}; expected like '10/minute'")
    return int(m.group(1)), _UNITS[m.group(2)]


class RateLimiter:
    def __init__(self) -> None:
        self.enabled = True
        self.backend = "postgres"
        self._hits: dict[str, deque[float]] = {}

    async def reset(self) -> None:
        self._hits.clear()
        async with SessionFactory() as session:
            await session.execute(text("TRUNCATE rate_limit_counters"))
            await session.commit()

    async def hit(self, key: str, limit: int, window: int = 60) -> float | None:
        """Record a request. Returns None if allowed, else the seconds to wait before retrying."""
        if not self.enabled:
            return None
        if self.backend == "memory":
            return self._hit_memory(key, limit, window)
        try:
            return await self._hit_postgres(key, limit, window)
        except Exception:
            logger.exception("Rate limit check failed; allowing the request")
            return None

    def _hit_memory(self, key: str, limit: int, window: int, now: float | None = None) -> float | None:
        now = time.monotonic() if now is None else now
        q = self._hits.setdefault(key, deque())
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            return max(q[0] + window - now, 0.001)
        q.append(now)
        if len(self._hits) > 20_000:  # bound memory: drop idle keys
            for k in [k for k, d in self._hits.items() if not d or d[-1] <= now - window]:
                del self._hits[k]
        return None

    async def _hit_postgres(self, key: str, limit: int, window: int) -> float | None:
        async with SessionFactory() as session:
            row = (await session.execute(_HIT_SQL, {"k": key[:200], "w": window})).one()
            if random.random() < 0.005:  # noqa: S311 - not security sensitive: samples cleanup runs
                await session.execute(_CLEANUP_SQL)
            await session.commit()
        current, previous, elapsed = int(row[0]), int(row[1]), float(row[2])
        estimated = current + previous * max(1.0 - elapsed / window, 0.0)
        if estimated > limit:
            return max(window - elapsed, 1.0)
        return None


rate_limiter = RateLimiter()
