from __future__ import annotations

import base64
from collections.abc import Iterator

import pytest
import respx

from app.domain.source import (
    SourceBinaryError,
    SourceForbiddenError,
    SourceNotFoundError,
    SourceTooLargeError,
)
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import GitHubAuthError
from app.infrastructure.source.providers import GitHubContentSource
from tests.helpers import API, REPO, SHA, TOKEN

CONTENTS = f"{API}/repos/{REPO}/contents"


@pytest.fixture
def source() -> Iterator[GitHubContentSource]:
    with GitHubClient(repository=REPO, token=TOKEN, base_url=API, max_retries=0) as client:
        yield GitHubContentSource(client, SHA, max_file_bytes=1000)


@pytest.fixture
def mock() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_mocked=True, assert_all_called=False) as router:
        yield router


def _file(text: str, **extra: object) -> dict[str, object]:
    data = text.encode()
    return {
        "type": "file",
        "encoding": "base64",
        "size": len(data),
        "sha": "e" * 40,
        "content": base64.b64encode(data).decode(),
        **extra,
    }


def test_reads_file_at_commit(source: GitHubContentSource, mock: respx.MockRouter) -> None:
    route = mock.get(f"{CONTENTS}/src/calc.py").respond(200, json=_file("x = 1\r\n"))
    assert source.read_text("src/calc.py") == "x = 1\n"
    assert route.calls.last.request.url.params["ref"] == SHA


def test_not_found(source: GitHubContentSource, mock: respx.MockRouter) -> None:
    mock.get(f"{CONTENTS}/nope.py").respond(404, json={"message": "Not Found"})
    with pytest.raises(SourceNotFoundError):
        source.read_text("nope.py")


def test_directory_or_symlink_is_not_text(
    source: GitHubContentSource, mock: respx.MockRouter
) -> None:
    mock.get(f"{CONTENTS}/src").respond(200, json=[{"type": "file"}])
    mock.get(f"{CONTENTS}/link.py").respond(200, json={"type": "symlink", "target": "/etc"})
    with pytest.raises(SourceBinaryError):
        source.read_text("src")
    with pytest.raises(SourceBinaryError):
        source.read_text("link.py")


def test_too_large(source: GitHubContentSource, mock: respx.MockRouter) -> None:
    mock.get(f"{CONTENTS}/big.py").respond(200, json=_file("x" * 2000))
    mock.get(f"{CONTENTS}/huge.py").respond(
        200, json={"type": "file", "size": 5_000_000, "encoding": "base64", "content": ""}
    )
    with pytest.raises(SourceTooLargeError):
        source.read_text("big.py")
    with pytest.raises(SourceTooLargeError):
        source.read_text("huge.py")


@pytest.mark.parametrize("path", ["../x.py", ".env", "a/.git/config", "/etc/passwd"])
def test_forbidden_paths_never_requested(
    source: GitHubContentSource, mock: respx.MockRouter, path: str
) -> None:
    with pytest.raises(SourceForbiddenError):
        source.read_text(path)
    assert len(mock.calls) == 0


def test_infrastructure_errors_propagate(
    source: GitHubContentSource, mock: respx.MockRouter
) -> None:
    """Auth / rate-limit problems are not "missing files": they must fail the run."""
    mock.get(f"{CONTENTS}/a.py").respond(401, json={"message": "Bad credentials"})
    with pytest.raises(GitHubAuthError):
        source.read_text("a.py")
