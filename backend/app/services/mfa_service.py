"""TOTP multi-factor authentication: enrolment, the second login step, recovery codes and disabling.

Security properties: secrets are encrypted at rest; a time step can be used once (replay guard enforced by an atomic
UPDATE); recovery codes are random, stored as SHA-256 and single-use; wrong second-factor codes count toward the same
account lockout as wrong passwords; the challenge token is short-lived and is not an access token.
"""

import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security, totp
from app.core.errors import BadRequest, Conflict, Unauthorized
from app.models import MfaRecoveryCode, Organization, OrganizationMember, User
from app.schemas.auth import TokenPair
from app.services import audit_service
from app.services.auth_service import _issue_tokens, _register_failure

RECOVERY_CODE_COUNT = 10


def _new_recovery_code() -> str:
    raw = secrets.token_hex(5)
    return f"{raw[:5]}-{raw[5:]}"


def _normalise_recovery(code: str) -> str:
    return code.strip().lower().replace(" ", "")


async def begin_setup(session: AsyncSession, user: User) -> tuple[str, str]:
    if user.mfa_enabled_at is not None:
        raise Conflict("Two-factor authentication is already enabled")
    secret = totp.generate_secret()
    user.mfa_secret_enc = totp.encrypt_secret(secret)  # pending until a code is confirmed
    user.mfa_last_step = None
    email = user.email
    await session.commit()
    return secret, totp.provisioning_uri(secret, email)


async def enable(session: AsyncSession, user: User, code: str, ip: str | None) -> list[str]:
    if user.mfa_enabled_at is not None:
        raise Conflict("Two-factor authentication is already enabled")
    secret = totp.decrypt_secret(user.mfa_secret_enc) if user.mfa_secret_enc else None
    if secret is None:
        raise BadRequest("Start setup first")
    step = totp.match_step(secret, code)
    if step is None:
        await audit_service.record("auth.mfa_enable", "failure", actor_id=user.id, ip_address=ip)
        raise BadRequest("That code is not correct")
    user_id = user.id
    user.mfa_enabled_at = datetime.now(UTC)
    user.mfa_last_step = step
    await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    session.add_all(MfaRecoveryCode(user_id=user_id, code_hash=security.hash_token(c)) for c in codes)
    await session.commit()
    await audit_service.record("auth.mfa_enable", "success", actor_id=user_id, ip_address=ip)
    return codes


async def _consume_second_factor(session: AsyncSession, user: User, code: str) -> bool:
    """True if `code` is a valid TOTP for an unused step, or an unused recovery code. Consumption is atomic."""
    secret = totp.decrypt_secret(user.mfa_secret_enc) if user.mfa_secret_enc else None
    if secret is None:
        return False
    step = totp.match_step(secret, code)
    if step is not None:
        claimed = await session.execute(
            update(User)
            .where(User.id == user.id, (User.mfa_last_step.is_(None)) | (User.mfa_last_step < step))
            .values(mfa_last_step=step)
        )
        return claimed.rowcount == 1  # type: ignore[attr-defined,no-any-return]
    recovery = await session.execute(
        update(MfaRecoveryCode)
        .where(
            MfaRecoveryCode.user_id == user.id,
            MfaRecoveryCode.code_hash == security.hash_token(_normalise_recovery(code)),
            MfaRecoveryCode.used_at.is_(None),
        )
        .values(used_at=datetime.now(UTC))
    )
    return recovery.rowcount == 1  # type: ignore[attr-defined,no-any-return]


async def verify_login(session: AsyncSession, mfa_token: str, code: str, ip: str | None) -> tuple[User, TokenPair]:
    user_id = security.decode_mfa_token(mfa_token)
    user = await session.get(User, user_id)
    now = datetime.now(UTC)
    if user is None or not user.is_active or user.mfa_enabled_at is None:
        raise Unauthorized("Invalid or expired code request")
    if user.locked_until is not None and user.locked_until > now:
        await audit_service.record("auth.mfa_login", "locked", actor_id=user_id, ip_address=ip)
        raise Unauthorized("Invalid code")
    if not await _consume_second_factor(session, user, code):
        await session.rollback()
        outcome = "lockout_started" if await _register_failure(session, user_id, now) else "failure"
        await audit_service.record("auth.mfa_login", outcome, actor_id=user_id, ip_address=ip)
        raise Unauthorized("Invalid code")
    user.failed_login_count = 0
    user.locked_until = None
    tokens = await _issue_tokens(session, user_id, uuid.uuid4())
    await session.commit()
    await audit_service.record("auth.mfa_login", "success", actor_id=user_id, ip_address=ip)
    return user, tokens


async def disable(session: AsyncSession, user: User, password: str, code: str, ip: str | None) -> None:
    if user.mfa_enabled_at is None:
        raise BadRequest("Two-factor authentication is not enabled")
    user_id = user.id
    required_by = (
        await session.execute(
            select(Organization.name)
            .join(OrganizationMember, OrganizationMember.organization_id == Organization.id)
            .where(OrganizationMember.user_id == user_id, Organization.require_mfa.is_(True))
            .limit(1)
        )
    ).scalar_one_or_none()
    if required_by is not None:
        raise Conflict(f"{required_by} requires two-factor authentication, so it cannot be turned off")
    if not security.verify_password(user.password_hash, password) or not await _consume_second_factor(
        session, user, code
    ):
        await session.rollback()
        await audit_service.record("auth.mfa_disable", "failure", actor_id=user_id, ip_address=ip)
        raise Unauthorized("Password or code is incorrect")
    user.mfa_secret_enc = None
    user.mfa_enabled_at = None
    user.mfa_last_step = None
    await session.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    await session.commit()
    await audit_service.record("auth.mfa_disable", "success", actor_id=user_id, ip_address=ip)


async def remaining_recovery_codes(session: AsyncSession, user_id: uuid.UUID) -> int:
    rows = await session.execute(
        select(MfaRecoveryCode.id).where(MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None))
    )
    return len(rows.all())


