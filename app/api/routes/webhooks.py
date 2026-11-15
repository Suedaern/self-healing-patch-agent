"""``POST /webhooks/github`` — authenticated entry point for GitHub events.

Order of checks (cheapest and least revealing first):
1. secret configured (fail closed, 503)
2. content type ``application/json`` (415)
3. body size limit, enforced while streaming (413)
4. HMAC-SHA256 signature over the raw body (401)
5. ``X-GitHub-Event`` / ``X-GitHub-Delivery`` headers (400)
Then the service filters, deduplicates, registers the run and queues it. The response is
returned immediately (202 for accepted events); no GitHub API call happens in the request.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request, Response, status
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import get_settings_dep, get_webhook_service
from app.api.schemas import ErrorResponse
from app.core.config import Settings
from app.core.exceptions import (
    BadRequestError,
    InvalidWebhookPayloadError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    UnsupportedMediaTypeError,
    WebhookSignatureError,
)
from app.core.security import verify_github_signature
from app.services.webhook_service import WebhookService

router = APIRouter(tags=["webhooks"])

_DELIVERY_RE = re.compile(r"^[A-Za-z0-9-]{1,100}$")
_EVENT_RE = re.compile(r"^[a-z_]{1,100}$")


class WebhookResponse(BaseModel):
    status: Literal["accepted", "ignored", "duplicate", "pong"]
    delivery_id: str
    run_id: str | None = None
    reason: str | None = None


async def _read_body_limited(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise PayloadTooLargeError(f"declared body size {declared} exceeds {limit}")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise PayloadTooLargeError(f"body exceeds {limit} bytes")
    return bytes(body)


@router.post(
    "/webhooks/github",
    response_model=WebhookResponse,
    response_model_exclude_none=True,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Receive GitHub webhook events",
    responses={
        200: {"model": WebhookResponse, "description": "Ignored, duplicate or ping"},
        400: {"model": ErrorResponse},
        401: {"model": ErrorResponse},
        413: {"model": ErrorResponse},
        415: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def github_webhook(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_dep)],
    service: Annotated[WebhookService, Depends(get_webhook_service)],
    x_github_event: Annotated[str | None, Header()] = None,
    x_github_delivery: Annotated[str | None, Header()] = None,
    x_hub_signature_256: Annotated[str | None, Header()] = None,
) -> WebhookResponse:
    secret = (
        settings.github_webhook_secret.get_secret_value() if settings.github_webhook_secret else ""
    )
    if not secret:
        raise ServiceUnavailableError("GITHUB_WEBHOOK_SECRET is not configured")

    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        raise UnsupportedMediaTypeError(f"content type {content_type!r}")

    body = await _read_body_limited(request, settings.webhook_max_body_bytes)
    if not verify_github_signature(secret, body, x_hub_signature_256):
        raise WebhookSignatureError("signature verification failed")

    if not x_github_event or not _EVENT_RE.fullmatch(x_github_event):
        raise BadRequestError("missing or malformed X-GitHub-Event header")
    if not x_github_delivery or not _DELIVERY_RE.fullmatch(x_github_delivery):
        raise BadRequestError("missing or malformed X-GitHub-Delivery header")

    result = await run_in_threadpool(
        service.handle, event=x_github_event, delivery_id=x_github_delivery, body=body
    )
    if result.status == "invalid":
        raise InvalidWebhookPayloadError(result.reason)
    if result.status != "accepted":
        response.status_code = status.HTTP_200_OK
    return WebhookResponse(
        status=result.status,
        delivery_id=result.delivery_id,
        run_id=result.run_id,
        reason=result.reason,
    )
