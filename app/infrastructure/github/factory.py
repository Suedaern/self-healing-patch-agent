"""Builds a ``GitHubClient`` from application settings."""

from __future__ import annotations

from collections.abc import Callable

import httpx

from app.core.config import Settings
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import GitHubConfigurationError

GitHubClientFactory = Callable[[], GitHubClient]


def build_github_client(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> GitHubClient:
    token = settings.github_token.get_secret_value() if settings.github_token else ""
    if not token:
        raise GitHubConfigurationError("GITHUB_TOKEN is not configured")
    if not settings.github_repository:
        raise GitHubConfigurationError("GITHUB_REPOSITORY is not configured")
    return GitHubClient(
        repository=settings.github_repository,
        token=token,
        base_url=settings.github_api_url,
        timeout=settings.github_timeout_seconds,
        max_retries=settings.github_max_retries,
        backoff_seconds=settings.github_retry_backoff_seconds,
        max_rate_limit_wait=settings.github_max_rate_limit_wait_seconds,
        max_download_bytes=settings.log_archive_max_bytes,
        transport=transport,
    )
