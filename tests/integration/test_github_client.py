from __future__ import annotations

import base64
import json
from collections.abc import Iterator

import httpx
import pytest
import respx
from pydantic import SecretStr

from app.core.config import Settings
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import (
    GitHubAuthError,
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubConnectionError,
    GitHubDownloadTooLargeError,
    GitHubGoneError,
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubResponseError,
    GitHubServerError,
    GitHubTimeoutError,
    UnsafeRequestError,
)
from app.infrastructure.github.factory import build_github_client
from tests.helpers import API, REPO, SHA, TOKEN, github_log_zip, jobs_json, workflow_run_json

RUN_URL = f"{API}/repos/{REPO}/actions/runs/42"
LOGS_URL = f"{RUN_URL}/logs"
BLOB_URL = "https://results.blob.example.net/logs.zip?sig=abc"


class Sleeper:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


@pytest.fixture
def sleeper() -> Sleeper:
    return Sleeper()


@pytest.fixture
def client(sleeper: Sleeper) -> Iterator[GitHubClient]:
    with GitHubClient(
        repository=REPO,
        token=TOKEN,
        base_url=API,
        max_retries=3,
        backoff_seconds=1.0,
        max_rate_limit_wait=60,
        max_download_bytes=10_000,
        sleep=sleeper,
        clock=lambda: 1_000.0,
    ) as c:
        yield c


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


# ------------------------------------------------------------------ construction
def test_requires_valid_repository_and_token() -> None:
    with pytest.raises(GitHubConfigurationError):
        GitHubClient(repository="bad", token=TOKEN)
    with pytest.raises(GitHubConfigurationError):
        GitHubClient(repository=REPO, token="")


def test_factory_validates_settings(settings: Settings) -> None:
    with pytest.raises(GitHubConfigurationError, match="GITHUB_TOKEN"):
        build_github_client(settings)
    with pytest.raises(GitHubConfigurationError, match="GITHUB_REPOSITORY"):
        build_github_client(settings.model_copy(update={"github_token": SecretStr(TOKEN)}))

    client = build_github_client(
        settings.model_copy(update={"github_token": SecretStr(TOKEN), "github_repository": REPO})
    )
    assert client.repository == REPO
    client.close()


# ------------------------------------------------------------------ success paths
def test_get_workflow_run_sends_auth_and_version_headers(
    client: GitHubClient, mock: respx.MockRouter
) -> None:
    route = mock.get(RUN_URL).respond(200, json=workflow_run_json(extra_field="ignored"))
    run = client.get_workflow_run(42)
    assert run.id == 42
    assert run.is_failed
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert request.headers["User-Agent"].startswith("self-healing-patch-agent/")


def test_get_repository(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{API}/repos/{REPO}").respond(
        200, json={"full_name": REPO, "default_branch": "main", "private": True}
    )
    repo = client.get_repository()
    assert repo.default_branch == "main"
    assert repo.private


def test_list_run_jobs_paginates(client: GitHubClient, mock: respx.MockRouter) -> None:
    page1 = {"total_count": 101, "jobs": [{"id": i, "name": f"j{i}"} for i in range(100)]}
    page2 = {"total_count": 101, "jobs": [{"id": 100, "name": "j100", "conclusion": "failure"}]}
    route = mock.get(f"{RUN_URL}/jobs").mock(
        side_effect=[httpx.Response(200, json=page1), httpx.Response(200, json=page2)]
    )
    jobs = client.list_run_jobs(42)
    assert len(jobs) == 101
    assert jobs[-1].is_failed
    params = [dict(c.request.url.params) for c in route.calls]
    assert params[0] == {"filter": "latest", "per_page": "100", "page": "1"}
    assert params[1]["page"] == "2"


def test_list_run_jobs_single_page(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.get(f"{RUN_URL}/jobs").respond(200, json=jobs_json())
    [job] = client.list_run_jobs(42)
    assert [s.number for s in job.failed_steps] == [3]
    assert route.call_count == 1


def test_download_logs_follows_redirect_without_credentials(
    client: GitHubClient, mock: respx.MockRouter
) -> None:
    archive = github_log_zip()
    mock.get(LOGS_URL).respond(302, headers={"Location": BLOB_URL})
    blob = mock.get(BLOB_URL).respond(200, content=archive)
    assert client.download_run_logs(42) == archive
    blob_request = blob.calls.last.request
    assert "Authorization" not in blob_request.headers  # token never leaves api.github.com


def test_download_job_logs(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{API}/repos/{REPO}/actions/jobs/7/logs").respond(302, headers={"Location": BLOB_URL})
    mock.get(BLOB_URL).respond(200, content=b"line \xff")
    assert client.download_job_logs(7).startswith("line ")


def test_download_direct_200(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(200, content=b"zipdata")
    assert client.download_run_logs(42) == b"zipdata"


def test_get_file_content(client: GitHubClient, mock: respx.MockRouter) -> None:
    content = "print('merhaba')\n"
    route = mock.get(f"{API}/repos/{REPO}/contents/src/app%20dir/main.py").respond(
        200,
        json={
            "type": "file",
            "encoding": "base64",
            "size": len(content),
            "sha": "b" * 40,
            "content": base64.b64encode(content.encode()).decode(),
        },
    )
    result = client.get_file_content("src/app dir/main.py", ref="main")
    assert result.content == content
    assert route.calls.last.request.url.params["ref"] == "main"


def test_get_and_create_branch(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{API}/repos/{REPO}/branches/main").respond(
        200, json={"name": "main", "commit": {"sha": SHA}, "protected": True}
    )
    branch = client.get_branch("main")
    assert branch.sha == SHA
    assert branch.protected

    route = mock.post(f"{API}/repos/{REPO}/git/refs").respond(
        201, json={"ref": "refs/heads/self-healing/fix-42", "object": {"sha": SHA}}
    )
    created = client.create_branch("self-healing/fix-42", SHA)
    assert created.name == "self-healing/fix-42"
    assert json.loads(route.calls.last.request.content) == {
        "ref": "refs/heads/self-healing/fix-42",
        "sha": SHA,
    }


# ------------------------------------------------------------------ error classification
@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, {"message": "Bad credentials"}, GitHubAuthError),
        (403, {"message": "Resource not accessible by integration"}, GitHubPermissionError),
        (404, {"message": "Not Found"}, GitHubNotFoundError),
        (410, {"message": "Gone"}, GitHubGoneError),
        (422, {"message": "Validation Failed"}, GitHubConflictError),
        (400, {"message": "Bad request"}, GitHubResponseError),
    ],
)
def test_non_retryable_errors(
    client: GitHubClient,
    mock: respx.MockRouter,
    sleeper: Sleeper,
    status: int,
    body: dict[str, str],
    error: type[Exception],
) -> None:
    route = mock.get(RUN_URL).respond(status, json=body)
    with pytest.raises(error) as excinfo:
        client.get_workflow_run(42)
    assert route.call_count == 1  # never retried
    assert sleeper.calls == []
    assert str(status) in str(excinfo.value)


def test_error_message_is_redacted(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(RUN_URL).respond(401, json={"message": f"bad token {TOKEN}"})
    with pytest.raises(GitHubAuthError) as excinfo:
        client.get_workflow_run(42)
    assert TOKEN not in str(excinfo.value)


def test_server_errors_retried_with_exponential_backoff(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    route = mock.get(RUN_URL).mock(
        side_effect=[
            httpx.Response(502),
            httpx.Response(503, text="unavailable"),
            httpx.Response(500, json={"message": "oops"}),
            httpx.Response(200, json=workflow_run_json()),
        ]
    )
    assert client.get_workflow_run(42).id == 42
    assert route.call_count == 4
    assert sleeper.calls == [1.0, 2.0, 4.0]


def test_server_errors_exhaust_retries(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    route = mock.get(RUN_URL).respond(500)
    with pytest.raises(GitHubServerError):
        client.get_workflow_run(42)
    assert route.call_count == 4  # 1 + max_retries
    assert len(sleeper.calls) == 3


def test_timeout_retried_then_raised(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    route = mock.get(RUN_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(GitHubTimeoutError) as excinfo:
        client.get_workflow_run(42)
    assert route.call_count == 4
    assert isinstance(excinfo.value.__cause__, httpx.ReadTimeout)


def test_timeout_then_success(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(RUN_URL).mock(
        side_effect=[httpx.ConnectTimeout("x"), httpx.Response(200, json=workflow_run_json())]
    )
    assert client.get_workflow_run(42).id == 42


def test_connection_error_retried(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.get(RUN_URL).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(GitHubConnectionError):
        client.get_workflow_run(42)
    assert route.call_count == 4


def test_rate_limit_429_retry_after(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    mock.get(RUN_URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json=workflow_run_json()),
        ]
    )
    assert client.get_workflow_run(42).id == 42
    assert sleeper.calls == [7.0]


def test_primary_rate_limit_403_waits_until_reset(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    mock.get(RUN_URL).mock(
        side_effect=[
            httpx.Response(
                403,
                json={"message": "API rate limit exceeded"},
                headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1030"},
            ),
            httpx.Response(200, json=workflow_run_json()),
        ]
    )
    assert client.get_workflow_run(42).id == 42
    assert sleeper.calls == [30.0]  # reset (1030) - clock (1000)


def test_secondary_rate_limit_message_without_headers(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    mock.get(RUN_URL).mock(
        side_effect=[
            httpx.Response(403, json={"message": "You have exceeded a secondary rate limit"}),
            httpx.Response(200, json=workflow_run_json()),
        ]
    )
    assert client.get_workflow_run(42).id == 42
    assert sleeper.calls == [1.0]  # backoff when no wait is specified


def test_rate_limit_wait_too_long_fails_fast(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    route = mock.get(RUN_URL).respond(
        403,
        json={"message": "API rate limit exceeded"},
        headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "5000"},
    )
    with pytest.raises(GitHubRateLimitError) as excinfo:
        client.get_workflow_run(42)
    assert route.call_count == 1
    assert sleeper.calls == []
    assert excinfo.value.retry_after == 4000.0


def test_post_not_retried_on_server_error(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    """A non-idempotent request may have been applied; resending could duplicate it."""
    route = mock.post(f"{API}/repos/{REPO}/git/refs").respond(502)
    with pytest.raises(GitHubServerError):
        client.create_branch("self-healing/fix-1", SHA)
    assert route.call_count == 1
    assert sleeper.calls == []


def test_post_not_retried_on_read_timeout(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.post(f"{API}/repos/{REPO}/git/refs").mock(side_effect=httpx.ReadTimeout("x"))
    with pytest.raises(GitHubTimeoutError):
        client.create_branch("self-healing/fix-1", SHA)
    assert route.call_count == 1


def test_post_retried_on_rate_limit(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.post(f"{API}/repos/{REPO}/git/refs").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(201, json={"object": {"sha": SHA}}),
        ]
    )
    client.create_branch("self-healing/fix-1", SHA)
    assert route.call_count == 2


def test_branch_already_exists(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.post(f"{API}/repos/{REPO}/git/refs").respond(
        422, json={"message": "Reference already exists"}
    )
    with pytest.raises(GitHubConflictError, match="already exists"):
        client.create_branch("self-healing/fix-1", SHA)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>not json</html>"),
        httpx.Response(200, json={"id": "not-an-int"}),
        httpx.Response(200, json=[1, 2, 3]),
    ],
)
def test_invalid_response_bodies(
    client: GitHubClient, mock: respx.MockRouter, response: httpx.Response
) -> None:
    mock.get(RUN_URL).mock(return_value=response)
    with pytest.raises(GitHubResponseError):
        client.get_workflow_run(42)


def test_jobs_response_without_list(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{RUN_URL}/jobs").respond(200, json={"total_count": 1})
    with pytest.raises(GitHubResponseError, match="jobs"):
        client.list_run_jobs(42)


# ------------------------------------------------------------------ download safety
def test_download_rejects_non_https_redirect(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(302, headers={"Location": "http://evil.example/logs.zip"})
    with pytest.raises(UnsafeRequestError, match="HTTPS"):
        client.download_run_logs(42)


def test_download_rejects_credentials_in_redirect(
    client: GitHubClient, mock: respx.MockRouter
) -> None:
    mock.get(LOGS_URL).respond(302, headers={"Location": "https://u:p@evil.example/x"})
    with pytest.raises(UnsafeRequestError, match="credentials"):
        client.download_run_logs(42)


def test_download_redirect_without_location(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(302)
    with pytest.raises(GitHubResponseError, match="Location"):
        client.download_run_logs(42)


def test_download_declared_size_limit(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(302, headers={"Location": BLOB_URL})
    mock.get(BLOB_URL).respond(200, content=b"x" * 20_000)
    with pytest.raises(GitHubDownloadTooLargeError):
        client.download_run_logs(42)


def test_download_streamed_size_limit_without_content_length(
    client: GitHubClient, mock: respx.MockRouter
) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(30):
            yield b"x" * 1000

    mock.get(LOGS_URL).respond(302, headers={"Location": BLOB_URL})
    mock.get(BLOB_URL).mock(return_value=httpx.Response(200, content=chunks()))
    with pytest.raises(GitHubDownloadTooLargeError):
        client.download_run_logs(42)


def test_direct_download_size_limit(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(200, content=b"x" * 20_000)
    with pytest.raises(GitHubDownloadTooLargeError):
        client.download_run_logs(42)


def test_expired_logs_410(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(410, json={"message": "Gone"})
    with pytest.raises(GitHubGoneError):
        client.download_run_logs(42)


def test_blob_server_error_retried(
    client: GitHubClient, mock: respx.MockRouter, sleeper: Sleeper
) -> None:
    mock.get(LOGS_URL).respond(302, headers={"Location": BLOB_URL})
    mock.get(BLOB_URL).mock(
        side_effect=[httpx.Response(503, text="busy"), httpx.Response(200, content=b"zip")]
    )
    assert client.download_run_logs(42) == b"zip"
    assert sleeper.calls == [1.0]


def test_blob_forbidden(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(LOGS_URL).respond(302, headers={"Location": BLOB_URL})
    mock.get(BLOB_URL).respond(403, text="AuthenticationFailed")
    with pytest.raises(GitHubPermissionError):
        client.download_run_logs(42)


# ------------------------------------------------------------------ local request guards
@pytest.mark.parametrize(
    "path",
    ["../secret", "a/../../b", "/etc/passwd", "C:/x", "a\\b", "", "a//b", ".git/config", "a\x00"],
)
def test_file_path_guard(client: GitHubClient, mock: respx.MockRouter, path: str) -> None:
    with pytest.raises(UnsafeRequestError):
        client.get_file_content(path, ref="main")
    assert len(mock.calls) == 0  # nothing sent


def test_file_ref_guard(client: GitHubClient) -> None:
    with pytest.raises(UnsafeRequestError, match="ref"):
        client.get_file_content("a.py", ref="../main")


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({"type": "dir"}, GitHubResponseError),
        (
            {"type": "file", "size": 5_000_000, "encoding": "base64", "content": ""},
            GitHubDownloadTooLargeError,
        ),
        ({"type": "file", "size": 3, "encoding": "none", "content": ""}, GitHubResponseError),
        (
            {
                "type": "file",
                "size": 3,
                "encoding": "base64",
                "content": base64.b64encode(b"\xff\xfe\x00").decode(),
            },
            GitHubResponseError,
        ),
        (
            {
                "type": "file",
                "size": 3,
                "encoding": "base64",
                "content": base64.b64encode(b"a\x00b").decode(),
            },
            GitHubResponseError,
        ),
    ],
)
def test_file_content_rejections(
    client: GitHubClient, mock: respx.MockRouter, payload: dict[str, object], error: type[Exception]
) -> None:
    mock.get(f"{API}/repos/{REPO}/contents/a.py").respond(200, json={"sha": "c" * 40, **payload})
    with pytest.raises(error):
        client.get_file_content("a.py", ref="main")


@pytest.mark.parametrize("name", ["main", "master", "feature/x", "self-healing/../main"])
def test_create_branch_only_repair_branches(
    client: GitHubClient, mock: respx.MockRouter, name: str
) -> None:
    with pytest.raises(UnsafeRequestError):
        client.create_branch(name, SHA)
    assert len(mock.calls) == 0


def test_create_branch_requires_full_sha(client: GitHubClient) -> None:
    with pytest.raises(UnsafeRequestError, match="SHA"):
        client.create_branch("self-healing/fix-1", "abc123")


def test_get_branch_rejects_unsafe_name(client: GitHubClient) -> None:
    with pytest.raises(UnsafeRequestError):
        client.get_branch("../../etc")


def test_client_exposes_no_merge_or_delete_operations() -> None:
    forbidden = ("merge", "delete", "force", "update_ref", "push")
    public = [n for n in dir(GitHubClient) if not n.startswith("_")]
    assert not [n for n in public if any(f in n for f in forbidden)]
