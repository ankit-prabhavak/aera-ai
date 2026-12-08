"""Application errors and the single error envelope returned to clients.

Envelope: {"error": {"code": str, "message": str, "request_id": str | None, "details": ...}}
"""

from typing import Any


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(self, message: str, *, details: Any | None = None, headers: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details
        self.headers = headers


class BadRequest(AppError):
    status_code = 400
    code = "bad_request"


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"


class MfaRequired(Forbidden):
    """The organization requires two-factor authentication and this account has not enrolled."""

    code = "mfa_required"


class NotFound(AppError):
    status_code = 404
    code = "not_found"


class Conflict(AppError):
    status_code = 409
    code = "conflict"


class ServiceUnavailable(AppError):
    status_code = 503
    code = "service_unavailable"


class TooManyRequests(AppError):
    status_code = 429
    code = "rate_limited"


class QuotaExceeded(TooManyRequests):
    code = "quota_exceeded"


class StorageQuotaExceeded(AppError):
    status_code = 413
    code = "storage_quota_exceeded"
