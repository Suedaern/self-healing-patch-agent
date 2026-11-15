"""GitHub credentials: a static token (fine-grained PAT) or a GitHub App installation token.

GitHub App (recommended): the app's private key signs a short-lived JWT (RS256, 9 minutes),
which is exchanged for an installation access token (1 hour) restricted to ONE repository and
to the minimum permissions the agent needs. Tokens are cached until shortly before expiry and
registered with the log redactor. They are never written to URLs, git config, commit metadata
or test containers.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Protocol

import httpx

from app import __version__
from app.core.http import shared_ssl_context
from app.core.security import redact_secrets, register_secrets
from app.infrastructure.github.errors import (
    GitHubAuthError,
    GitHubConfigurationError,
    GitHubConnectionError,
    GitHubError,
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubServerError,
    GitHubTimeoutError,
)

# Minimum installation permissions: read workflow runs/logs, push repair branches, open PRs.
APP_PERMISSIONS: Mapping[str, str] = {
    "actions": "read",
    "contents": "write",
    "pull_requests": "write",
    "metadata": "read",
}
_REFRESH_MARGIN_SECONDS = 300


class TokenProvider(Protocol):
    def token(self) -> str: ...


class StaticTokenProvider:
    def __init__(self, token: str) -> None:
        if not token:
            raise GitHubConfigurationError("GitHub token is not configured")
        self._token = token

    def token(self) -> str:
        return self._token


class GitHubAppTokenProvider:
    def __init__(
        self,
        *,
        app_id: str,
        installation_id: int,
        private_key: str,
        repository: str,
        api_url: str = "https://api.github.com",
        permissions: Mapping[str, str] = APP_PERMISSIONS,
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not app_id or not installation_id or not private_key or "/" not in repository:
            raise GitHubConfigurationError("GitHub App id, installation id, key and repo needed")
        self._app_id = app_id
        self._installation_id = int(installation_id)
        self._key = private_key
        self._repo_name = repository.split("/", 1)[1]
        self._api = api_url.rstrip("/")
        self._permissions = dict(permissions)
        self._timeout = timeout
        self._transport = transport
        self._clock = clock
        self._lock = threading.Lock()
        self._cached: tuple[str, float] | None = None

    def app_jwt(self) -> str:
        try:
            import jwt  # PyJWT[crypto]: optional dependency ("github-app" extra)
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise GitHubConfigurationError(
                "GitHub App authentication requires the 'github-app' extra (PyJWT[crypto])"
            ) from exc
        now = int(self._clock())
        payload = {"iat": now - 60, "exp": now + 540, "iss": self._app_id}
        try:
            return str(jwt.encode(payload, self._key, algorithm="RS256"))
        except (ValueError, TypeError, jwt.PyJWTError) as exc:
            raise GitHubConfigurationError("GitHub App private key is invalid") from exc

    def token(self) -> str:
        with self._lock:
            now = self._clock()
            if self._cached and self._cached[1] - _REFRESH_MARGIN_SECONDS > now:
                return self._cached[0]
            token, expires = self._exchange()
            register_secrets([token])
            self._cached = (token, expires)
            return token

    def _exchange(self) -> tuple[str, float]:
        url = f"{self._api}/app/installations/{self._installation_id}/access_tokens"
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.app_jwt()}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"self-healing-patch-agent/{__version__}",
        }
        body = {"repositories": [self._repo_name], "permissions": self._permissions}
        try:
            with httpx.Client(
                timeout=self._timeout, transport=self._transport, verify=shared_ssl_context()
            ) as client:
                response = client.post(url, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise GitHubTimeoutError("installation token request timed out") from exc
        except httpx.TransportError as exc:
            raise GitHubConnectionError(f"installation token request failed: {exc}") from exc
        if response.status_code != 201:
            raise _error(response)
        try:
            data = response.json()
            token = data["token"]
            expires = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise GitHubAuthError("unexpected installation token response") from exc
        if not isinstance(token, str) or not token:
            raise GitHubAuthError("installation token response has no token")
        return token, expires.timestamp()


def _error(response: httpx.Response) -> GitHubError:
    status = response.status_code
    try:
        message = str(response.json().get("message", ""))
    except ValueError:
        message = response.reason_phrase
    text = f"installation token request failed ({status}): {redact_secrets(message)[:200]}"
    if status == 401:
        return GitHubAuthError(text, status_code=status)
    if status == 403:
        return GitHubPermissionError(text, status_code=status)
    if status == 404:
        return GitHubNotFoundError(text, status_code=status)
    if status >= 500:
        return GitHubServerError(text, status_code=status)
    return GitHubAuthError(text, status_code=status)
