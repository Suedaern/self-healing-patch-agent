"""Synchronous GitHub REST client scoped to a single repository.

Responsibilities: authentication, timeouts, bounded retries with backoff, rate-limit
handling, error classification, safe redirects for log downloads and response validation.
It contains no pipeline logic. The pipeline runs in a worker thread, hence the sync client.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any, Self, TypeVar
from urllib.parse import quote, urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from app import __version__
from app.core.file_policy import UnsafePathError, ensure_readable_repo_path
from app.core.http import shared_ssl_context
from app.core.security import redact_secrets
from app.domain.branches import REPAIR_BRANCH_PREFIX, is_repair_branch, is_safe_branch_name
from app.domain.ci import (
    BranchInfo,
    CompareResult,
    FileContent,
    GitHubCallStats,
    PullRequestInfo,
    RepositoryInfo,
    WorkflowJob,
    WorkflowRunInfo,
)
from app.infrastructure.github.errors import (
    GitHubAuthError,
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubConnectionError,
    GitHubDownloadTooLargeError,
    GitHubError,
    GitHubGoneError,
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubResponseError,
    GitHubServerError,
    GitHubTimeoutError,
    UnsafeRequestError,
)

logger = logging.getLogger(__name__)

API_VERSION = "2022-11-28"
USER_AGENT = f"self-healing-patch-agent/{__version__}"
_REPOSITORY_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_IDEMPOTENT = frozenset({"GET", "HEAD", "PUT", "DELETE", "OPTIONS"})
_MAX_JOB_PAGES = 10
_MAX_FILE_BYTES = 1024 * 1024
_SHA_RE = re.compile(r"[0-9a-f]{40}")
MAX_PR_TITLE = 256
MAX_PR_BODY = 60_000

M = TypeVar("M", bound=BaseModel)


def _validate_repo_path(path: str) -> str:
    """Repository-relative file path; rejects traversal, absolute, odd and sensitive paths."""
    try:
        return ensure_readable_repo_path(path)
    except UnsafePathError as exc:
        raise UnsafeRequestError(f"unsafe repository path: {exc}") from exc


class GitHubClient:
    def __init__(
        self,
        *,
        repository: str,
        token: str,
        base_url: str = "https://api.github.com",
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        max_rate_limit_wait: float = 60.0,
        max_download_bytes: int = 50 * 1024 * 1024,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if not _REPOSITORY_RE.fullmatch(repository):
            raise GitHubConfigurationError(f"invalid repository name: {repository!r}")
        if not token:
            raise GitHubConfigurationError("GitHub token is not configured")
        self.repository = repository
        self.stats = GitHubCallStats()
        self._repo_path = "/repos/" + "/".join(quote(p, safe="") for p in repository.split("/"))
        self._max_retries = max_retries
        self._backoff = backoff_seconds
        self._max_backoff = max_backoff_seconds
        self._max_rate_limit_wait = max_rate_limit_wait
        self._max_download_bytes = max_download_bytes
        self._sleep = sleep
        self._clock = clock
        self._api_scheme = urlsplit(base_url).scheme
        timeouts = httpx.Timeout(timeout, connect=min(timeout, 10.0))
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {token}",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": USER_AGENT,
            },
            timeout=timeouts,
            follow_redirects=False,
            transport=transport,
            verify=shared_ssl_context(),
        )
        # Separate client WITHOUT credentials for pre-signed download URLs.
        self._download_client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeouts,
            follow_redirects=False,
            transport=transport,
            verify=shared_ssl_context(),
        )

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self._client.close()
        self._download_client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ public API
    def get_repository(self) -> RepositoryInfo:
        return self._get_model(self._repo_path, RepositoryInfo)

    def get_workflow_run(self, run_id: int) -> WorkflowRunInfo:
        return self._get_model(f"{self._repo_path}/actions/runs/{int(run_id)}", WorkflowRunInfo)

    def list_run_jobs(self, run_id: int) -> list[WorkflowJob]:
        """Jobs of the latest attempt of a run (paginated, bounded)."""
        jobs: list[WorkflowJob] = []
        for page in range(1, _MAX_JOB_PAGES + 1):
            data = self._get_json(
                f"{self._repo_path}/actions/runs/{int(run_id)}/jobs",
                params={"filter": "latest", "per_page": 100, "page": page},
            )
            raw_jobs = data.get("jobs") if isinstance(data, dict) else None
            if not isinstance(raw_jobs, list):
                raise GitHubResponseError("jobs response has no 'jobs' list")
            jobs.extend(self._parse(WorkflowJob, j) for j in raw_jobs)
            total = data.get("total_count")
            if len(raw_jobs) < 100 or (isinstance(total, int) and len(jobs) >= total):
                break
        return jobs

    def download_run_logs(self, run_id: int) -> bytes:
        """Download the run's log ZIP archive (size-limited, redirect handled safely)."""
        path = f"{self._repo_path}/actions/runs/{int(run_id)}/logs"
        return self._download(path)

    def download_job_logs(self, job_id: int) -> str:
        path = f"{self._repo_path}/actions/jobs/{int(job_id)}/logs"
        return self._download(path).decode("utf-8", errors="replace")

    def get_file_content(self, path: str, ref: str) -> FileContent:
        safe = _validate_repo_path(path)
        if not ref or len(ref) > 255 or not is_safe_branch_name(ref):
            raise UnsafeRequestError(f"unsafe ref: {ref!r}")
        data = self._get_json(
            f"{self._repo_path}/contents/{quote(safe, safe='/')}", params={"ref": ref}
        )
        if not isinstance(data, dict) or data.get("type") != "file":
            raise GitHubResponseError(f"{safe} is not a regular file")
        size = data.get("size")
        if not isinstance(size, int) or size > _MAX_FILE_BYTES:
            raise GitHubDownloadTooLargeError(f"{safe} exceeds {_MAX_FILE_BYTES} bytes")
        if data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
            raise GitHubResponseError(f"{safe}: unexpected content encoding")
        try:
            raw = base64.b64decode(data["content"], validate=False)
            text = raw.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise GitHubResponseError(f"{safe} is binary or not valid UTF-8") from exc
        if "\x00" in text:
            raise GitHubResponseError(f"{safe} looks like a binary file")
        return self._parse(
            FileContent, {"path": safe, "sha": data.get("sha"), "size": size, "content": text}
        )

    def get_branch(self, name: str) -> BranchInfo:
        if not is_safe_branch_name(name):
            raise UnsafeRequestError(f"unsafe branch name: {name!r}")
        data = self._get_json(f"{self._repo_path}/branches/{quote(name, safe='')}")
        commit = data.get("commit") if isinstance(data, dict) else None
        sha = commit.get("sha") if isinstance(commit, dict) else None
        return self._parse(
            BranchInfo,
            {"name": data.get("name"), "sha": sha, "protected": data.get("protected", False)},
        )

    def create_branch(self, name: str, from_sha: str) -> BranchInfo:
        """Create a *repair* branch. Only ``self-healing/*`` names can ever be created.

        The client deliberately offers no way to update, force-push, delete or merge refs.
        """
        if not is_repair_branch(name) or not is_safe_branch_name(name):
            raise UnsafeRequestError(f"only '{REPAIR_BRANCH_PREFIX}*' branches may be created")
        if not re.fullmatch(r"[0-9a-f]{40}", from_sha):
            raise UnsafeRequestError("from_sha must be a full 40-character commit SHA")
        response = self._request(
            "POST",
            f"{self._repo_path}/git/refs",
            json={"ref": f"refs/heads/{name}", "sha": from_sha},
            expected=(201,),
        )
        data = self._json(response)
        obj = data.get("object") if isinstance(data, dict) else None
        sha = obj.get("sha") if isinstance(obj, dict) else None
        logger.info("repair branch created", extra={"branch": name})
        return self._parse(BranchInfo, {"name": name, "sha": sha})

    def get_branch_sha(self, name: str) -> str | None:
        """Head commit of a branch, or None if it does not exist."""
        try:
            return self.get_branch(name).sha
        except GitHubNotFoundError:
            return None

    def compare_commits(self, base: str, head: str) -> CompareResult:
        for ref in (base, head):
            if not (_SHA_RE.fullmatch(ref) or is_safe_branch_name(ref)):
                raise UnsafeRequestError(f"unsafe ref: {ref!r}")
        data = self._get_json(
            f"{self._repo_path}/compare/{quote(base, safe='')}...{quote(head, safe='')}"
        )
        return self._parse(
            CompareResult,
            {
                "status": data.get("status") if isinstance(data, dict) else None,
                "ahead_by": data.get("ahead_by", 0) if isinstance(data, dict) else 0,
                "behind_by": data.get("behind_by", 0) if isinstance(data, dict) else 0,
            },
        )

    def find_pull_request(self, head_branch: str, base_branch: str) -> PullRequestInfo | None:
        """Existing PR (any state) from ``head_branch`` of THIS repository into ``base_branch``.

        Used before every creation and to reconcile lost responses: the stage never creates a
        PR without first checking that none exists.
        """
        self._check_pr_refs(head_branch, base_branch)
        owner = self.repository.split("/", 1)[0]
        data = self._get_json(
            f"{self._repo_path}/pulls",
            params={
                "head": f"{owner}:{head_branch}",
                "base": base_branch,
                "state": "all",
                "per_page": 10,
            },
        )
        if not isinstance(data, list):
            raise GitHubResponseError("pulls response is not a list")
        for item in data:
            info = self._pull_request(item)
            if info is not None and info.head_ref == head_branch and info.base_ref == base_branch:
                return info
        return None

    def create_pull_request(
        self, *, title: str, body: str, head_branch: str, base_branch: str, draft: bool
    ) -> PullRequestInfo:
        """Open a PR from a repair branch. There is intentionally no merge/close/update API."""
        self._check_pr_refs(head_branch, base_branch)
        if not title or len(title) > MAX_PR_TITLE or "\n" in title or "\r" in title:
            raise UnsafeRequestError("invalid pull request title")
        if len(body) > MAX_PR_BODY:
            raise UnsafeRequestError("pull request body too large")
        response = self._request(
            "POST",
            f"{self._repo_path}/pulls",
            json={
                "title": title,
                "body": body,
                "head": head_branch,
                "base": base_branch,
                "draft": draft,
                "maintainer_can_modify": False,
            },
            expected=(201,),
        )
        info = self._pull_request(self._json(response))
        if info is None:
            raise GitHubResponseError("unexpected pull request payload")
        logger.info("pull request created", extra={"number": info.number, "draft": info.draft})
        return info

    def _check_pr_refs(self, head_branch: str, base_branch: str) -> None:
        if not is_repair_branch(head_branch) or not is_safe_branch_name(head_branch):
            raise UnsafeRequestError(f"PR head must be a '{REPAIR_BRANCH_PREFIX}*' branch")
        if is_repair_branch(base_branch) or not is_safe_branch_name(base_branch):
            raise UnsafeRequestError(f"unsafe PR base branch: {base_branch!r}")

    def _pull_request(self, item: Any) -> PullRequestInfo | None:
        if not isinstance(item, dict):
            return None

        def obj(value: Any) -> dict[str, Any]:
            return value if isinstance(value, dict) else {}

        head, base = obj(item.get("head")), obj(item.get("base"))
        repo = obj(head.get("repo"))
        if repo.get("full_name") not in (None, self.repository):
            return None  # same branch name in a fork: never adopt
        return self._parse(
            PullRequestInfo,
            {
                "number": item.get("number"),
                "html_url": item.get("html_url"),
                "state": item.get("state"),
                "draft": bool(item.get("draft", False)),
                "merged": bool(item.get("merged_at")),
                "head_ref": head.get("ref"),
                "head_sha": head.get("sha"),
                "base_ref": base.get("ref"),
            },
        )

    # ------------------------------------------------------------------ internals
    def _get_model(self, path: str, model: type[M]) -> M:
        return self._parse(model, self._get_json(path))

    def _get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        return self._json(self._request("GET", path, params=params))

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubResponseError("response body is not valid JSON") from exc

    @staticmethod
    def _parse(model: type[M], data: Any) -> M:
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            raise GitHubResponseError(
                f"unexpected {model.__name__} payload ({exc.error_count()} errors)"
            ) from exc

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
        expected: tuple[int, ...] = (200,),
    ) -> httpx.Response:
        def send() -> httpx.Response:
            response = self._client.request(method, path, params=params, json=json)
            if response.status_code in expected:
                return response
            raise self._error_from_response(response)

        return self._with_retries(send, method=method, what=f"{method} {path}")

    def _with_retries(
        self, send: Callable[[], httpx.Response], *, method: str, what: str
    ) -> httpx.Response:
        idempotent = method.upper() in _IDEMPOTENT
        for attempt in range(self._max_retries + 1):
            self.stats.calls += 1
            try:
                return send()
            except httpx.TimeoutException as exc:
                error: GitHubError = GitHubTimeoutError(f"{what} timed out")
                cause: BaseException = exc
                # A non-idempotent request may have been processed; never resend it.
                retry = idempotent or isinstance(exc, httpx.ConnectTimeout)
            except httpx.TransportError as exc:
                error = GitHubConnectionError(f"{what} failed: {type(exc).__name__}")
                cause = exc
                retry = idempotent or isinstance(exc, httpx.ConnectError)
            except GitHubError as exc:
                error = exc
                cause = exc
                retry = exc.retryable and (idempotent or isinstance(exc, GitHubRateLimitError))

            self.stats.errors += 1
            if not retry or attempt >= self._max_retries:
                if error is cause:
                    raise error
                raise error from cause
            delay = self._retry_delay(error, attempt)
            if delay is None:
                raise error
            logger.warning(
                "github request failed, retrying",
                extra={
                    "request": what,
                    "error": error.code,
                    "attempt": attempt + 1,
                    "delay_s": delay,
                },
            )
            self.stats.retries += 1
            self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    def _retry_delay(self, error: GitHubError, attempt: int) -> float | None:
        if error.retry_after is not None:
            # Server-mandated wait; refuse to block a worker longer than configured.
            if error.retry_after > self._max_rate_limit_wait:
                return None
            return max(0.0, error.retry_after)
        return float(min(self._max_backoff, self._backoff * (2**attempt)))

    def _error_from_response(self, response: httpx.Response) -> GitHubError:
        status = response.status_code
        message = self._error_message(response)
        text = f"GitHub API {status}: {message}"
        if status == 401:
            return GitHubAuthError(text, status_code=status)
        if status in (403, 429):
            retry_after = self._rate_limit_wait(response)
            if status == 429 or retry_after is not None or "rate limit" in message.lower():
                return GitHubRateLimitError(text, status_code=status, retry_after=retry_after)
            return GitHubPermissionError(text, status_code=status)
        if status == 404:
            return GitHubNotFoundError(text, status_code=status)
        if status == 410:
            return GitHubGoneError(text, status_code=status)
        if status in (409, 422):
            return GitHubConflictError(text, status_code=status)
        if status >= 500:
            return GitHubServerError(text, status_code=status)
        return GitHubResponseError(text, status_code=status)

    def _rate_limit_wait(self, response: httpx.Response) -> float | None:
        retry_after = response.headers.get("retry-after")
        if retry_after is not None:
            try:
                return float(retry_after)
            except ValueError:
                return None
        if response.headers.get("x-ratelimit-remaining") == "0":
            reset = response.headers.get("x-ratelimit-reset")
            try:
                return max(0.0, float(reset) - self._clock()) if reset else None
            except ValueError:
                return None
        return None

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            body = None
        message = body.get("message") if isinstance(body, dict) else None
        if not isinstance(message, str):
            message = response.reason_phrase or "error"
        return redact_secrets(message)[:300]

    # ------------------------------------------------------------------ downloads
    def _download(self, api_path: str) -> bytes:
        """GitHub answers log requests with 302 to a pre-signed URL. The redirect target is
        fetched with a credential-free client so the token never leaves api.github.com."""
        response = self._request("GET", api_path, expected=(200, 302))
        if response.status_code == 200:
            return self._check_size(response.content)
        location = response.headers.get("location")
        if not location:
            raise GitHubResponseError("redirect without Location header")
        self._validate_download_url(location)

        def send() -> httpx.Response:
            with self._stream(location) as streamed:
                if streamed.status_code != 200:
                    streamed.read()  # error bodies are small; needed for the message
                    raise self._error_from_response(streamed)
                declared = streamed.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > self._max_download_bytes:
                    raise GitHubDownloadTooLargeError(
                        f"download declares {declared} bytes (limit {self._max_download_bytes})"
                    )
                buffer = bytearray()
                for chunk in streamed.iter_bytes():
                    buffer.extend(chunk)
                    if len(buffer) > self._max_download_bytes:
                        raise GitHubDownloadTooLargeError(
                            f"download exceeds {self._max_download_bytes} bytes"
                        )
                return httpx.Response(200, content=bytes(buffer))

        return self._with_retries(send, method="GET", what="GET <log download>").content

    @contextmanager
    def _stream(self, url: str) -> Iterator[httpx.Response]:
        with self._download_client.stream("GET", url) as response:
            yield response

    def _check_size(self, content: bytes) -> bytes:
        if len(content) > self._max_download_bytes:
            raise GitHubDownloadTooLargeError(f"download exceeds {self._max_download_bytes} bytes")
        return content

    def _validate_download_url(self, url: str) -> None:
        parts = urlsplit(url)
        allowed = {"https"} if self._api_scheme == "https" else {"https", "http"}
        if parts.scheme not in allowed or not parts.hostname:
            raise UnsafeRequestError("refusing to follow redirect to a non-HTTPS URL")
        if parts.username or parts.password:
            raise UnsafeRequestError("refusing redirect URL with embedded credentials")
