"""FastAPI dependencies. Shared objects live on ``app.state`` (see ``app.main``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader

from app.core.config import Settings
from app.core.exceptions import AuthenticationError, ServiceUnavailableError
from app.core.security import constant_time_equals
from app.infrastructure.database.engine import Database
from app.services.run_service import RunService
from app.services.webhook_service import WebhookService
from app.workers.queue import JobQueue

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_database(request: Request) -> Database:
    database: Database = request.app.state.database
    return database


def get_run_service(request: Request) -> RunService:
    service: RunService = request.app.state.run_service
    return service


def get_webhook_service(request: Request) -> WebhookService:
    service: WebhookService = request.app.state.webhook_service
    return service


def get_job_queue(request: Request) -> JobQueue:
    queue: JobQueue = request.app.state.job_queue
    return queue


def require_admin_api_key(
    settings: Annotated[Settings, Depends(get_settings_dep)],
    api_key: Annotated[str | None, Depends(_api_key_header)],
) -> None:
    """Protects management endpoints. Fails closed when no ADMIN_API_KEY is configured."""
    expected = settings.admin_api_key.get_secret_value() if settings.admin_api_key else None
    if not expected:
        raise ServiceUnavailableError("ADMIN_API_KEY is not configured; management API disabled")
    if not constant_time_equals(api_key, expected):
        raise AuthenticationError("missing or invalid X-API-Key")
