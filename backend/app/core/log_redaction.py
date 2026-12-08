"""Scrub secrets from every formatted log line, including exception tracebacks.

Provider SDK/HTTP errors can embed request URLs or headers (some providers accept keys in the URL),
so redaction is applied to the *final* formatted output of every handler rather than trusting call
sites. Patterns are conservative: they target well-known credential shapes and key=value pairs.
"""

import logging
import re

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1[REDACTED]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[REDACTED_JWT]"),
    (re.compile(r"\b(sk|gsk|rk|pk)[-_][A-Za-z0-9_-]{16,}"), "[REDACTED_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "[REDACTED_KEY]"),
    (
        re.compile(
            r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?key|token|authorization)(\"?\s*[:=]\s*\"?)([^\s\"'&,;]{3,})"
        ),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"(?i)([?&](?:key|api_key|token|access_token)=)[^&\s]+"), r"\1[REDACTED]"),
]


def redact_text(text: str) -> str:
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


_installed = False


def install_log_redaction() -> None:
    """Idempotently wrap logging.Formatter.format so every handler's output is redacted."""
    global _installed
    if _installed:
        return
    original = logging.Formatter.format

    def format(self: logging.Formatter, record: logging.LogRecord) -> str:  # noqa: A001
        return redact_text(original(self, record))

    logging.Formatter.format = format  # type: ignore[method-assign]
    _installed = True
