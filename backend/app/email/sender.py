"""Transactional email. Resend is the production backend (HTTPS API, no SMTP).

Backends (EMAIL_BACKEND):
- "disabled" (default): nothing is sent. Features that need email (password reset, invitations) report
  that email is not configured instead of pretending to send.
- "resend": real delivery through https://api.resend.com (needs RESEND_API_KEY and EMAIL_FROM).
- "log": development only. Writes the message, including any link, to the application log so flows can be
  exercised without a provider. Refused when ENVIRONMENT=production because links are credentials.

Message bodies and recipients are never logged by the Resend backend; failures log the status code only.
"""

import logging
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings

logger = logging.getLogger("aera.email")
RESEND_URL = "https://api.resend.com/emails"


class EmailError(Exception):
    """The provider rejected or could not deliver a message."""


@dataclass(frozen=True)
class EmailMessage:
    to: str
    subject: str
    text: str
    html: str


class EmailSender(Protocol):
    enabled: bool

    async def send(self, message: EmailMessage) -> None: ...


class DisabledSender:
    enabled = False

    async def send(self, message: EmailMessage) -> None:
        logger.warning("Email is not configured (EMAIL_BACKEND=disabled); message not sent")


class LogSender:
    """Development only: prints the message so a developer can follow the link."""

    enabled = True

    async def send(self, message: EmailMessage) -> None:
        logger.warning("DEV EMAIL to=%s subject=%s\n%s", message.to, message.subject, message.text)


class ResendSender:
    enabled = True

    def __init__(self, api_key: str, sender: str, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._from = sender
        self._client = client

    async def send(self, message: EmailMessage) -> None:
        payload = {
            "from": self._from,
            "to": [message.to],
            "subject": message.subject,
            "text": message.text,
            "html": message.html,
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            if self._client is not None:
                resp = await self._client.post(RESEND_URL, json=payload, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.post(RESEND_URL, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise EmailError(f"Resend request failed: {type(exc).__name__}") from exc
        if resp.status_code >= 300:
            raise EmailError(f"Resend rejected the message (HTTP {resp.status_code})")


def build_sender(settings: Settings) -> EmailSender:
    if settings.email_backend == "resend":
        if settings.resend_api_key is None or not settings.email_from:
            raise EmailError("EMAIL_BACKEND=resend requires RESEND_API_KEY and EMAIL_FROM")
        return ResendSender(settings.resend_api_key.get_secret_value(), settings.email_from)
    if settings.email_backend == "log":
        return LogSender()
    return DisabledSender()


def get_email_sender() -> EmailSender:
    """FastAPI dependency (overridden in tests)."""
    return build_sender(get_settings())


async def send_safely(sender: EmailSender, message: EmailMessage) -> bool:
    """Send and swallow provider errors (logged without content). Used from background tasks, where a failure
    must not change the HTTP response (that would reveal whether an address exists)."""
    try:
        await sender.send(message)
    except EmailError as exc:
        logger.error("Email delivery failed: %s", exc)
        return False
    return True
