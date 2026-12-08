"""Registration, login, refresh-token rotation and logout."""

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import get_settings
from app.core.errors import BadRequest, Conflict, Unauthorized
from app.models import (
    EmailVerificationToken,
    Organization,
    OrganizationMember,
    PasswordResetToken,
    RefreshToken,
    Role,
    User,
    Workspace,
    WorkspaceMember,
)
from app.schemas.auth import LoginRequest, RegisterRequest, TokenPair
from app.services import audit_service


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "org"
    return f"{base}-{secrets.token_hex(3)}"


async def _issue_tokens(session: AsyncSession, user_id: uuid.UUID, family_id: uuid.UUID) -> TokenPair:
    settings = get_settings()
    raw, token_hash = security.generate_refresh_token()
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=token_hash,
            family_id=family_id,
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_ttl_days),
        )
    )
    return TokenPair(
        access_token=security.create_access_token(user_id),
        refresh_token=raw,
        expires_in=settings.access_token_ttl_minutes * 60,
    )


async def register(session: AsyncSession, data: RegisterRequest, ip: str | None) -> tuple[User, TokenPair]:
    email = data.email.lower()
    user = User(
        email=email,
        password_hash=security.hash_password(data.password),
        full_name=data.full_name.strip(),
    )
    org = Organization(name=data.organization_name.strip(), slug=_slugify(data.organization_name))
    session.add_all([user, org])
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        await audit_service.record("auth.register", "failure", ip_address=ip, details={"reason": "email_exists"})
        raise Conflict("An account with this email already exists") from exc

    workspace = Workspace(organization_id=org.id, name="Main Workspace", created_by=user.id)
    session.add(workspace)
    await session.flush()
    session.add_all(
        [
            OrganizationMember(organization_id=org.id, user_id=user.id, role=Role.OWNER),
            WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER),
        ]
    )
    tokens = await _issue_tokens(session, user.id, uuid.uuid4())
    await session.commit()
    await audit_service.record(
        "auth.register", "success", actor_id=user.id, organization_id=org.id, ip_address=ip
    )
    return user, tokens


async def _register_failure(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> bool:
    """Atomically count a failed login; lock the account when the threshold is reached. Returns True if
    this failure triggered a lock. A single UPDATE keeps concurrent guesses from slipping past the limit."""
    settings = get_settings()
    new_count = User.failed_login_count + 1
    locking = new_count >= settings.login_max_failures
    result = await session.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            failed_login_count=case((locking, 0), else_=new_count),
            locked_until=case(
                (locking, now + timedelta(minutes=settings.login_lockout_minutes)), else_=User.locked_until
            ),
        )
        .returning(User.failed_login_count)
    )
    await session.commit()
    return result.scalar_one() == 0


async def login(
    session: AsyncSession, data: LoginRequest, ip: str | None
) -> tuple[User, TokenPair | None, str | None]:
    """Returns (user, tokens, None), or (user, None, mfa_token) when the account needs its second factor."""
    email = data.email.lower()
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    now = datetime.now(UTC)

    # Always run one hash verification so timing does not reveal whether the email exists.
    password_ok = security.verify_password(user.password_hash if user else security.DUMMY_PASSWORD_HASH, data.password)
    locked = user is not None and user.locked_until is not None and user.locked_until > now
    if user is None or locked or not password_ok or not user.is_active:
        outcome = "failure"
        if user is not None and locked:
            # Rejected even with the correct password, and with the same response as any other failure, so
            # neither the lock state nor the password's correctness is revealed to a guesser.
            outcome = "locked"
        elif user is not None and user.is_active and not password_ok:
            if await _register_failure(session, user.id, now):
                outcome = "lockout_started"
        await audit_service.record(
            "auth.login",
            outcome,
            actor_id=user.id if user else None,
            ip_address=ip,
        )
        raise Unauthorized("Invalid email or password")

    if user.mfa_enabled_at is not None:
        # Password accepted; no session yet. The failure counter is cleared only after the second factor.
        await audit_service.record("auth.login", "mfa_required", actor_id=user.id, ip_address=ip)
        return user, None, security.create_mfa_token(user.id)

    if user.failed_login_count or user.locked_until:
        user.failed_login_count = 0
        user.locked_until = None
    tokens = await _issue_tokens(session, user.id, uuid.uuid4())
    await session.commit()
    await audit_service.record("auth.login", "success", actor_id=user.id, ip_address=ip)
    return user, tokens, None


async def refresh(session: AsyncSession, raw_token: str, ip: str | None) -> TokenPair:
    stored = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == security.hash_token(raw_token)))
    ).scalar_one_or_none()
    if stored is None:
        raise Unauthorized("Invalid refresh token")

    now = datetime.now(UTC)
    if stored.revoked_at is not None:
        # A rotated/revoked token was presented again: assume theft, kill the whole family.
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == stored.family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await session.commit()
        await audit_service.record(
            "auth.refresh_reuse_detected", "denied", actor_id=stored.user_id, ip_address=ip
        )
        raise Unauthorized("Invalid refresh token")
    if stored.expires_at <= now:
        raise Unauthorized("Refresh token expired")

    user = await session.get(User, stored.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("Invalid refresh token")

    stored.revoked_at = now
    tokens = await _issue_tokens(session, user.id, stored.family_id)
    await session.commit()
    return tokens


async def logout(session: AsyncSession, raw_token: str, ip: str | None) -> None:
    stored = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == security.hash_token(raw_token)))
    ).scalar_one_or_none()
    if stored is None:
        return  # idempotent: nothing to revoke
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == stored.family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    await session.commit()
    await audit_service.record("auth.logout", "success", actor_id=stored.user_id, ip_address=ip)


RESET_COOLDOWN = timedelta(seconds=60)


async def create_password_reset(session: AsyncSession, email: str, ip: str | None) -> tuple[User, str] | None:
    """Issue a reset token for an active account. Returns (user, raw_token) or None when nothing should be
    sent (unknown or inactive account, or a token was issued in the last minute). The caller responds
    identically in every case so the endpoint cannot be used to discover which emails have accounts."""
    settings = get_settings()
    user = (await session.execute(select(User).where(User.email == email.lower()))).scalar_one_or_none()
    if user is None or not user.is_active:
        return None
    now = datetime.now(UTC)
    recent = (
        await session.execute(
            select(PasswordResetToken.id).where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.created_at > now - RESET_COOLDOWN,
            )
        )
    ).first()
    if recent:  # cooldown: stops a third party from flooding someone's inbox
        return None
    await session.execute(  # only the newest link works
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = secrets.token_urlsafe(32)
    session.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=security.hash_token(raw),
            expires_at=now + timedelta(minutes=settings.password_reset_minutes),
        )
    )
    await session.commit()
    await audit_service.record("auth.password_reset_requested", "success", actor_id=user.id, ip_address=ip)
    return user, raw


async def confirm_password_reset(session: AsyncSession, raw_token: str, new_password: str, ip: str | None) -> None:
    now = datetime.now(UTC)
    token = (
        await session.execute(
            select(PasswordResetToken)
            .where(PasswordResetToken.token_hash == security.hash_token(raw_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at <= now:
        await audit_service.record("auth.password_reset", "failure", ip_address=ip)
        raise BadRequest("Invalid or expired reset link")
    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise BadRequest("Invalid or expired reset link")
    user_id = user.id
    user.password_hash = security.hash_password(new_password)
    user.failed_login_count = 0
    user.locked_until = None
    if user.email_verified_at is None:
        user.email_verified_at = now  # the reset link was delivered to this inbox
    await session.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    # Everyone holding an old session is signed out: the reset may be recovering a compromised account.
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    await session.commit()
    await audit_service.record("auth.password_reset", "success", actor_id=user_id, ip_address=ip)


VERIFY_COOLDOWN = timedelta(seconds=60)


async def create_email_verification(session: AsyncSession, user: User) -> str | None:
    """Issue a verification token, or None if the address is already verified or one was sent in the last
    minute. Only the newest link works."""
    if user.email_verified_at is not None:
        return None
    settings = get_settings()
    now = datetime.now(UTC)
    recent = (
        await session.execute(
            select(EmailVerificationToken.id).where(
                EmailVerificationToken.user_id == user.id,
                EmailVerificationToken.used_at.is_(None),
                EmailVerificationToken.created_at > now - VERIFY_COOLDOWN,
            )
        )
    ).first()
    if recent:
        return None
    user_id = user.id
    await session.execute(
        update(EmailVerificationToken)
        .where(EmailVerificationToken.user_id == user_id, EmailVerificationToken.used_at.is_(None))
        .values(used_at=now)
    )
    raw = secrets.token_urlsafe(32)
    session.add(
        EmailVerificationToken(
            user_id=user_id,
            token_hash=security.hash_token(raw),
            expires_at=now + timedelta(hours=settings.email_verification_hours),
        )
    )
    await session.commit()
    return raw


async def confirm_email_verification(session: AsyncSession, raw_token: str, ip: str | None) -> None:
    now = datetime.now(UTC)
    token = (
        await session.execute(
            select(EmailVerificationToken)
            .where(EmailVerificationToken.token_hash == security.hash_token(raw_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if token is None or token.used_at is not None or token.expires_at <= now:
        await audit_service.record("auth.email_verification", "failure", ip_address=ip)
        raise BadRequest("Invalid or expired verification link")
    user = await session.get(User, token.user_id)
    if user is None or not user.is_active:
        raise BadRequest("Invalid or expired verification link")
    user_id = user.id
    if user.email_verified_at is None:
        user.email_verified_at = now
    token.used_at = now
    await session.commit()
    await audit_service.record("auth.email_verification", "success", actor_id=user_id, ip_address=ip)
