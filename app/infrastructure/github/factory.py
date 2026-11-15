"""Builds a ``GitHubClient`` from application settings."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import httpx

from app.core.config import Settings
from app.infrastructure.github.auth import (
    GitHubAppTokenProvider,
    StaticTokenProvider,
    TokenProvider,
)
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import GitHubConfigurationError

GitHubClientFactory = Callable[[], GitHubClient]


def build_token_provider(
    settings: Settings, *, transport: httpx.BaseTransport | None = None
) -> TokenProvider:
    if settings.github_auth_mode == "app":
        key = (
            settings.github_app_private_key.get_secret_value()
            if settings.github_app_private_key
            else ""
        )
        if not key and settings.github_app_private_key_path:
            try:
                key = Path(settings.github_app_private_key_path).read_text(encoding="utf-8")
            except OSError as exc:
                raise GitHubConfigurationError("cannot read GITHUB_APP_PRIVATE_KEY_PATH") from exc
        if settings.github_app_installation_id is None:
            raise GitHubConfigurationError("GITHUB_APP_INSTALLATION_ID is not configured")
        return GitHubAppTokenProvider(
            app_id=settings.github_app_id,
            installation_id=settings.github_app_installation_id,
            private_key=key,
            repository=settings.github_repository,
            api_url=settings.github_api_url,
            timeout=settings.github_timeout_seconds,
            transport=transport,
        )
    token = settings.github_token.get_secret_value() if settings.github_token else ""
    if not token:
        raise GitHubConfigurationError("GITHUB_TOKEN is not configured")
    return StaticTokenProvider(token)


def build_github_client(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    token_provider: TokenProvider | None = None,
) -> GitHubClient:
    provider = token_provider or build_token_provider(settings, transport=transport)
    if not settings.github_repository:
        raise GitHubConfigurationError("GITHUB_REPOSITORY is not configured")
    return GitHubClient(
        repository=settings.github_repository,
        token=provider.token(),
        base_url=settings.github_api_url,
        timeout=settings.github_timeout_seconds,
        max_retries=settings.github_max_retries,
        backoff_seconds=settings.github_retry_backoff_seconds,
        max_rate_limit_wait=settings.github_max_rate_limit_wait_seconds,
        max_download_bytes=settings.log_archive_max_bytes,
        transport=transport,
    )
