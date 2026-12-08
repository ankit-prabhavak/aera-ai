"""Audit trail writer.

Writes use their own short transaction so a denied or failed request still leaves a
record even though the request's own transaction is rolled back. Audit failures are
logged but never mask the original response.
"""

import logging
import uuid
from typing import Any

from app.core.database import SessionFactory
from app.models.audit import AuditLog

logger = logging.getLogger("aera.audit")

_SENSITIVE_KEYS = ("password", "token", "secret", "authorization", "api_key", "apikey", "cookie")


def redact(details: dict[str, Any] | None) -> dict[str, Any]:
    """Drop any key that looks like a credential. Applied recursively."""
    if not details:
        return {}
    clean: dict[str, Any] = {}
    for key, value in details.items():
        if any(marker in key.lower() for marker in _SENSITIVE_KEYS):
            clean[key] = "[redacted]"
        elif isinstance(value, dict):
            clean[key] = redact(value)
        else:
            clean[key] = value
    return clean


async def record(
    action: str,
    outcome: str,
    *,
    actor_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: uuid.UUID | str | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    try:
        async with SessionFactory() as session:
            session.add(
                AuditLog(
                    actor_id=actor_id,
                    organization_id=organization_id,
                    action=action,
                    outcome=outcome,
                    resource_type=resource_type,
                    resource_id=str(resource_id) if resource_id else None,
                    ip_address=ip_address,
                    details=redact(details),
                )
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - audit must not break the request path
        logger.exception("Failed to write audit log for action=%s", action)
