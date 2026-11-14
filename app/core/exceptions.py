"""Application exception hierarchy.

Every ``AppError`` carries a stable machine-readable ``code``, an HTTP status and a
*public* message that is safe to return to API clients. Internal details belong in logs.
"""

from __future__ import annotations

from typing import ClassVar


class AppError(Exception):
    code: ClassVar[str] = "internal_error"
    http_status: ClassVar[int] = 500
    public_message: ClassVar[str] = "An internal error occurred."

    def __init__(self, detail: str | None = None) -> None:
        # ``detail`` is for logs only; it is never sent to clients.
        super().__init__(detail or self.public_message)
        self.detail = detail


class NotFoundError(AppError):
    code = "not_found"
    http_status = 404
    public_message = "The requested resource was not found."


class ConflictError(AppError):
    code = "conflict"
    http_status = 409
    public_message = "The request conflicts with the current state of the resource."


class InvalidStateTransition(ConflictError):  # noqa: N818 - domain name
    code = "invalid_state_transition"
    public_message = "The requested state transition is not allowed."


class ConcurrentModificationError(ConflictError):
    code = "concurrent_modification"
    public_message = "The resource was modified concurrently. Retry the request."


class AuthenticationError(AppError):
    code = "unauthorized"
    http_status = 401
    public_message = "Authentication required."


class ServiceUnavailableError(AppError):
    code = "service_unavailable"
    http_status = 503
    public_message = "The service is temporarily unavailable."


class QueueFullError(ServiceUnavailableError):
    code = "queue_full"
    public_message = "The job queue is full. Retry later."
