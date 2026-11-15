"""Security primitives: secret redaction, webhook signatures, constant-time comparison."""

from __future__ import annotations

import hmac
import re
import threading
from collections.abc import Iterable

REDACTED = "***REDACTED***"

# Ordered: more specific patterns first. Each pattern replaces the *whole match*, except
# patterns with a ``secret`` group, where only that group is replaced (keeps "password=").
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
        re.DOTALL,
    ),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),  # JWT
    re.compile(r"(?i)\b(?:bearer|token)\s+(?P<secret>[A-Za-z0-9._~+/=-]{16,})"),
    re.compile(r"(?i)(?:https?://)[^\s/:@]+:(?P<secret>[^\s/@]+)@"),  # basic auth in URL
    re.compile(
        r"(?i)\b[\w.-]*(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token)"
        r"[\w.-]*\s*[:=]\s*[\"']?(?P<secret>[^\s\"',;]{4,})"
    ),
)

_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

_known_secrets: set[str] = set()
_known_lock = threading.Lock()


def register_secrets(values: Iterable[str]) -> None:
    """Register concrete secret values (e.g. from settings) that must always be masked."""
    with _known_lock:
        for value in values:
            # Very short values would cause massive false-positive redaction.
            if value and len(value) >= 6:
                _known_secrets.add(value)


def clear_registered_secrets() -> None:
    with _known_lock:
        _known_secrets.clear()


def _replace(match: re.Match[str]) -> str:
    if "secret" in match.re.groupindex and match.group("secret") is not None:
        start, end = match.span("secret")
        offset = match.start()
        text = match.group(0)
        return text[: start - offset] + REDACTED + text[end - offset :]
    return REDACTED


def redact_secrets(text: str, *, mask_emails: bool = False) -> str:
    """Mask secrets in ``text``. Used for logs and for any content sent to an LLM."""
    if not text:
        return text
    with _known_lock:
        known = sorted(_known_secrets, key=len, reverse=True)
    for secret in known:
        text = text.replace(secret, REDACTED)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(_replace, text)
    if mask_emails:
        text = _EMAIL_PATTERN.sub("***EMAIL***", text)
    return text


SIGNATURE_PREFIX = "sha256="
_SIGNATURE_RE = re.compile(r"^sha256=[0-9a-f]{64}$")


def compute_github_signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, "sha256").hexdigest()
    return SIGNATURE_PREFIX + digest


def verify_github_signature(secret: str, body: bytes, signature_header: str | None) -> bool:
    """Verify ``X-Hub-Signature-256`` (HMAC-SHA256 over the raw request body).

    Malformed headers are rejected before computing anything; the final comparison is
    constant-time. An empty secret never verifies (fail closed).
    """
    if not secret or not signature_header:
        return False
    candidate = signature_header.strip().lower()
    if not _SIGNATURE_RE.fullmatch(candidate):
        return False
    return hmac.compare_digest(candidate, compute_github_signature(secret, body))


def constant_time_equals(provided: str | None, expected: str | None) -> bool:
    """Compare credentials without leaking timing information. ``None`` never matches."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
