import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class User(UUIDMixin, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(sa.String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(sa.String(255))
    full_name: Mapped[str] = mapped_column(sa.String(200))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=sa.true())
    # Account lockout after repeated failed logins (see auth_service.login).
    failed_login_count: Mapped[int] = mapped_column(default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
    # Set when the user proves control of the address (verification link, password reset, accepted invitation).
    email_verified_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
    # TOTP: the secret is Fernet-encrypted; it is "pending" until mfa_enabled_at is set by a verified code.
    mfa_secret_enc: Mapped[str | None] = mapped_column(sa.Text, default=None)
    mfa_enabled_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
    mfa_last_step: Mapped[int | None] = mapped_column(sa.BigInteger, default=None)  # replay guard


class RefreshToken(UUIDMixin, TimestampMixin, Base):
    """Opaque refresh token (only its SHA-256 is stored).

    Tokens rotate on every use and share a family_id. Presenting an already-revoked
    token means it was stolen or replayed, so the whole family is revoked.
    """

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, index=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)


class PasswordResetToken(UUIDMixin, TimestampMixin, Base):
    """Single-use password reset token (only its SHA-256 is stored)."""

    __tablename__ = "password_reset_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)


class EmailVerificationToken(UUIDMixin, TimestampMixin, Base):
    """Single-use email verification token (only its SHA-256 is stored)."""

    __tablename__ = "email_verification_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)


class MfaRecoveryCode(UUIDMixin, TimestampMixin, Base):
    """One-time recovery code (only its SHA-256 is stored)."""

    __tablename__ = "mfa_recovery_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
    used_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=None)
