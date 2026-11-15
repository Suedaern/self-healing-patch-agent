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


class BadRequestError(AppError):
    code = "bad_request"
    http_status = 400
    public_message = "The request is malformed."


class InvalidWebhookPayloadError(BadRequestError):
    code = "invalid_payload"
    public_message = "The webhook payload is invalid."


class PayloadTooLargeError(AppError):
    code = "payload_too_large"
    http_status = 413
    public_message = "The request body is too large."


class UnsupportedMediaTypeError(AppError):
    code = "unsupported_media_type"
    http_status = 415
    public_message = "Unsupported content type; expected application/json."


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


class WebhookSignatureError(AuthenticationError):
    code = "invalid_signature"
    public_message = "Missing or invalid webhook signature."


class ServiceUnavailableError(AppError):
    code = "service_unavailable"
    http_status = 503
    public_message = "The service is temporarily unavailable."


class QueueFullError(ServiceUnavailableError):
    code = "queue_full"
    public_message = "The job queue is full. Retry later."
