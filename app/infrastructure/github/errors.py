"""Typed GitHub API errors. The pipeline maps these to run failure reasons."""

from __future__ import annotations

from typing import ClassVar


class GitHubError(Exception):
    code: ClassVar[str] = "github_error"
    retryable: ClassVar[bool] = False

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


class GitHubConfigurationError(GitHubError):
    code = "github_not_configured"


class GitHubAuthError(GitHubError):
    code = "github_unauthorized"


class GitHubPermissionError(GitHubError):
    code = "github_forbidden"


class GitHubNotFoundError(GitHubError):
    code = "github_not_found"


class GitHubGoneError(GitHubNotFoundError):
    """E.g. workflow logs that expired after the retention period."""

    code = "github_gone"


class GitHubConflictError(GitHubError):
    """422 / 409 — e.g. the branch reference already exists."""

    code = "github_conflict"


class GitHubRateLimitError(GitHubError):
    code = "github_rate_limited"
    retryable = True


class GitHubServerError(GitHubError):
    code = "github_server_error"
    retryable = True


class GitHubTimeoutError(GitHubError):
    code = "github_timeout"
    retryable = True


class GitHubConnectionError(GitHubError):
    code = "github_connection_error"
    retryable = True


class GitHubResponseError(GitHubError):
    """Unexpected status or a body that does not match the expected schema."""

    code = "github_invalid_response"


class GitHubDownloadTooLargeError(GitHubError):
    code = "github_download_too_large"


class UnsafeRequestError(GitHubError):
    """Refused locally before any request was sent (bad path, forbidden branch, ...)."""

    code = "github_unsafe_request"
