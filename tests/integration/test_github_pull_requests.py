"""GitHub client PR endpoints and GitHub App authentication against a mocked API (respx)."""

from __future__ import annotations

import ast
import inspect
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr

from app.core.config import Settings
from app.core.security import redact_secrets
from app.infrastructure.github import client as client_module
from app.infrastructure.github.auth import (
    APP_PERMISSIONS,
    GitHubAppTokenProvider,
    StaticTokenProvider,
)
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import (
    GitHubAuthError,
    GitHubConfigurationError,
    GitHubConflictError,
    GitHubNotFoundError,
    GitHubPermissionError,
    GitHubRateLimitError,
    GitHubServerError,
    GitHubTimeoutError,
    UnsafeRequestError,
)
from app.infrastructure.github.factory import build_github_client, build_token_provider
from tests.helpers import API, REPO, SHA, TOKEN

BRANCH = "self-healing/" + "a1" * 16
PULLS = f"{API}/repos/{REPO}/pulls"


def _pull(number: int = 7, **overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "number": number,
        "html_url": f"https://github.com/{REPO}/pull/{number}",
        "state": "open",
        "draft": True,
        "merged_at": None,
        "head": {"ref": BRANCH, "sha": SHA, "repo": {"full_name": REPO}},
        "base": {"ref": "main"},
    }
    data.update(overrides)
    return data


@pytest.fixture
def client() -> Iterator[GitHubClient]:
    with GitHubClient(
        repository=REPO, token=TOKEN, base_url=API, sleep=lambda _s: None, max_retries=2
    ) as c:
        yield c


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


# ------------------------------------------------------------------ create
def test_create_pull_request_payload(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.post(PULLS).respond(201, json=_pull())
    info = client.create_pull_request(
        title="[self-healing] fix", body="body", head_branch=BRANCH, base_branch="main", draft=True
    )
    assert info.number == 7
    assert info.draft
    assert info.head_sha == SHA
    sent = json.loads(route.calls[0].request.content)
    assert sent == {
        "title": "[self-healing] fix",
        "body": "body",
        "head": BRANCH,
        "base": "main",
        "draft": True,
        "maintainer_can_modify": False,
    }
    assert client.stats.calls == 1


def test_create_is_never_retried_on_timeout(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.post(PULLS).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(GitHubTimeoutError):
        client.create_pull_request(
            title="[self-healing] x", body="b", head_branch=BRANCH, base_branch="main", draft=True
        )
    assert route.call_count == 1  # a non-idempotent write may have happened: never resent


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, GitHubAuthError),
        (403, GitHubPermissionError),
        (404, GitHubNotFoundError),
        (409, GitHubConflictError),
        (422, GitHubConflictError),
        (429, GitHubRateLimitError),
        (500, GitHubServerError),
        (503, GitHubServerError),
    ],
)
def test_create_error_mapping(
    status: int, error: type[Exception], client: GitHubClient, mock: respx.MockRouter
) -> None:
    headers = {"retry-after": "9999"} if status == 429 else {}
    route = mock.post(PULLS).respond(status, json={"message": "nope"}, headers=headers)
    with pytest.raises(error):
        client.create_pull_request(
            title="[self-healing] x", body="b", head_branch=BRANCH, base_branch="main", draft=False
        )
    assert route.call_count == 1  # POST: no automatic retry even for 5xx
    assert client.stats.errors == 1


@pytest.mark.parametrize(
    ("head", "base", "title"),
    [
        ("main", "main", "[self-healing] x"),  # head must be a repair branch
        ("feature/x", "main", "[self-healing] x"),
        (BRANCH, "self-healing/other", "[self-healing] x"),  # base cannot be a repair branch
        (BRANCH, "main..evil", "[self-healing] x"),
        (BRANCH, "main", "two\nlines"),
        (BRANCH, "main", ""),
    ],
)
def test_create_validates_refs_and_title(
    head: str, base: str, title: str, client: GitHubClient, mock: respx.MockRouter
) -> None:
    route = mock.post(PULLS).respond(201, json=_pull())
    with pytest.raises(UnsafeRequestError):
        client.create_pull_request(
            title=title, body="b", head_branch=head, base_branch=base, draft=True
        )
    assert route.call_count == 0


def test_create_rejects_huge_body(client: GitHubClient) -> None:
    with pytest.raises(UnsafeRequestError):
        client.create_pull_request(
            title="[self-healing] x",
            body="x" * 70_000,
            head_branch=BRANCH,
            base_branch="main",
            draft=True,
        )


# ------------------------------------------------------------------ lookup
def test_find_pull_request_queries_head_and_ignores_forks(
    client: GitHubClient, mock: respx.MockRouter
) -> None:
    fork = _pull(1, head={"ref": BRANCH, "sha": SHA, "repo": {"full_name": "evil/demo"}})
    route = mock.get(PULLS).respond(200, json=[fork, _pull(2, merged_at="2026-01-01T00:00:00Z")])
    info = client.find_pull_request(BRANCH, "main")
    assert info is not None
    assert info.number == 2
    assert info.merged
    params = route.calls[0].request.url.params
    assert params["head"] == f"octo:{BRANCH}"
    assert params["base"] == "main"
    assert params["state"] == "all"


def test_find_pull_request_none(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(PULLS).respond(200, json=[])
    assert client.find_pull_request(BRANCH, "main") is None


def test_lookups_are_retried(client: GitHubClient, mock: respx.MockRouter) -> None:
    route = mock.get(PULLS).mock(
        side_effect=[httpx.Response(502), httpx.Response(200, json=[_pull()])]
    )
    assert client.find_pull_request(BRANCH, "main") is not None
    assert route.call_count == 2
    assert client.stats.retries == 1


def test_branch_sha_and_compare(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{API}/repos/{REPO}/branches/main").respond(
        200, json={"name": "main", "commit": {"sha": SHA}}
    )
    mock.get(f"{API}/repos/{REPO}/branches/{BRANCH.replace('/', '%2F')}").respond(404)
    compare = mock.get(f"{API}/repos/{REPO}/compare/{SHA}...{'b' * 40}").respond(
        200, json={"status": "behind", "ahead_by": 0, "behind_by": 3}
    )
    assert client.get_branch_sha("main") == SHA
    assert client.get_branch_sha(BRANCH) is None
    result = client.compare_commits(SHA, "b" * 40)
    assert (result.status, result.behind_by) == ("behind", 3)
    assert compare.called
    with pytest.raises(UnsafeRequestError):
        client.compare_commits("main...evil", SHA)


def test_repository_permissions_parsed(client: GitHubClient, mock: respx.MockRouter) -> None:
    mock.get(f"{API}/repos/{REPO}").respond(
        200,
        json={"full_name": REPO, "default_branch": "main", "permissions": {"push": True}},
    )
    repo = client.get_repository()
    assert repo.permissions == {"push": True}
    assert not repo.archived


def test_client_has_no_merge_close_delete_or_force_capability() -> None:
    """Static guarantee: the client never calls merge/close/delete endpoints or force-updates."""
    source = inspect.getsource(client_module)
    for forbidden in ("/merge", '"force"', '"closed"', "/git/refs/heads"):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    methods_used = {
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", "") == "_request"
        and node.args
        and isinstance(node.args[0], ast.Constant)
    }
    assert methods_used == {"GET", "POST"}  # no PUT/PATCH/DELETE request is ever issued
    methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert not {m for m in methods if any(w in m for w in ("merge", "delete", "close_pull"))}


# ------------------------------------------------------------------ GitHub App auth
@pytest.fixture(scope="module")
def rsa_key() -> tuple[str, Any]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return pem, key.public_key()


TOKENS = f"{API}/app/installations/99/access_tokens"


def _provider(pem: str, clock: list[float]) -> GitHubAppTokenProvider:
    return GitHubAppTokenProvider(
        app_id="12345",
        installation_id=99,
        private_key=pem,
        repository=REPO,
        api_url=API,
        clock=lambda: clock[0],
    )


def test_app_token_exchange_is_scoped_and_cached(
    rsa_key: tuple[str, Any], mock: respx.MockRouter
) -> None:
    pem, public = rsa_key
    installation_token = "ghs_" + "I" * 36
    route = mock.post(TOKENS).respond(
        201, json={"token": installation_token, "expires_at": "2030-01-01T01:00:00Z"}
    )
    clock = [1_893_456_000.0]  # 2030-01-01T00:00:00Z
    provider = _provider(pem, clock)
    assert provider.token() == installation_token
    assert provider.token() == installation_token
    assert route.call_count == 1  # cached
    request = route.calls[0].request
    body = json.loads(request.content)
    assert body == {"repositories": ["demo"], "permissions": dict(APP_PERMISSIONS)}
    assert "administration" not in body["permissions"]  # least privilege
    claims = jwt.decode(
        request.headers["Authorization"].removeprefix("Bearer "),
        public,
        algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False},
    )
    assert claims["iss"] == "12345"
    assert claims["exp"] - claims["iat"] <= 600
    assert installation_token not in redact_secrets(f"push with {installation_token}")

    clock[0] += 3_400  # within 5 minutes of expiry: refreshed
    provider.token()
    assert route.call_count == 2


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, GitHubAuthError),
        (403, GitHubPermissionError),
        (404, GitHubNotFoundError),
        (500, GitHubServerError),
    ],
)
def test_app_token_errors(
    status: int, error: type[Exception], rsa_key: tuple[str, Any], mock: respx.MockRouter
) -> None:
    mock.post(TOKENS).respond(status, json={"message": "no"})
    with pytest.raises(error):
        _provider(rsa_key[0], [1_893_456_000.0]).token()


def test_app_token_timeout(rsa_key: tuple[str, Any], mock: respx.MockRouter) -> None:
    mock.post(TOKENS).mock(side_effect=httpx.ConnectTimeout("x"))
    with pytest.raises(GitHubTimeoutError):
        _provider(rsa_key[0], [1_893_456_000.0]).token()


def test_app_invalid_key() -> None:
    with pytest.raises(GitHubConfigurationError):
        GitHubAppTokenProvider(
            app_id="1", installation_id=1, private_key="not a key", repository=REPO
        ).app_jwt()
    with pytest.raises(GitHubConfigurationError):
        GitHubAppTokenProvider(app_id="", installation_id=1, private_key="k", repository=REPO)


def test_factory_app_mode_reads_key_file(
    settings: Settings, rsa_key: tuple[str, Any], tmp_path: Path, mock: respx.MockRouter
) -> None:
    key_file = tmp_path / "app.pem"
    key_file.write_bytes(rsa_key[0].encode())
    app_settings = settings.model_copy(
        update={
            "github_auth_mode": "app",
            "github_app_id": "12345",
            "github_app_installation_id": 99,
            "github_app_private_key_path": str(key_file),
            "github_repository": REPO,
        }
    )
    provider = build_token_provider(app_settings)
    assert isinstance(provider, GitHubAppTokenProvider)
    mock.post(TOKENS).respond(
        201, json={"token": "ghs_" + "J" * 36, "expires_at": "2099-01-01T00:00:00Z"}
    )
    client = build_github_client(app_settings)
    assert client.repository == REPO
    client.close()
    missing = app_settings.model_copy(update={"github_app_private_key_path": str(tmp_path / "x")})
    with pytest.raises(GitHubConfigurationError):
        build_token_provider(missing)


def test_static_provider(settings: Settings) -> None:
    assert StaticTokenProvider(TOKEN).token() == TOKEN
    with pytest.raises(GitHubConfigurationError):
        StaticTokenProvider("")
    token_settings = settings.model_copy(update={"github_token": SecretStr(TOKEN)})
    assert isinstance(build_token_provider(token_settings), StaticTokenProvider)
