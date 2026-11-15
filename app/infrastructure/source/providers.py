"""Source providers: a local checkout (tests, experiments, later the patch workspace) and the
GitHub Contents API at a fixed commit (pipeline in phase 3)."""

from __future__ import annotations

from pathlib import Path

from app.core.file_policy import SensitivePathError, UnsafePathError, ensure_readable_repo_path
from app.domain.source import (
    SourceBinaryError,
    SourceForbiddenError,
    SourceNotFoundError,
    SourceTooLargeError,
)
from app.infrastructure.github.client import GitHubClient
from app.infrastructure.github.errors import (
    GitHubDownloadTooLargeError,
    GitHubNotFoundError,
    GitHubResponseError,
    UnsafeRequestError,
)

DEFAULT_MAX_FILE_BYTES = 200_000


def _checked_path(path: str) -> str:
    try:
        return ensure_readable_repo_path(path)
    except SensitivePathError as exc:
        raise SourceForbiddenError(f"sensitive file: {path!r}") from exc
    except UnsafePathError as exc:
        raise SourceForbiddenError(f"unsafe path {path!r}: {exc}") from exc


def decode_source(data: bytes, path: str) -> str:
    if b"\x00" in data[:8192]:
        raise SourceBinaryError(f"{path} is binary")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SourceBinaryError(f"{path} is not valid UTF-8") from exc
    return text.removeprefix("﻿").replace("\r\n", "\n")


class LocalRepositorySource:
    """Reads from a directory. Symlinks anywhere on the path are refused, and the resolved
    path must stay inside the repository root (covers Windows junctions as well)."""

    def __init__(self, root: str | Path, *, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES) -> None:
        self.root = Path(root).resolve(strict=True)
        self._max = max_file_bytes

    def read_text(self, path: str) -> str:
        relative = _checked_path(path)
        current = self.root
        for part in relative.split("/"):
            current = current / part
            if current.is_symlink():
                raise SourceForbiddenError(f"symlinks are not followed: {relative}")
        if not current.exists():
            raise SourceNotFoundError(relative)
        resolved = current.resolve()
        if not resolved.is_relative_to(self.root):
            raise SourceForbiddenError(f"path escapes the repository: {relative}")
        if not resolved.is_file():
            raise SourceNotFoundError(f"{relative} is not a regular file")
        size = resolved.stat().st_size
        if size > self._max:
            raise SourceTooLargeError(f"{relative} is {size} bytes (limit {self._max})")
        return decode_source(resolved.read_bytes(), relative)


class GitHubContentSource:
    """Reads files at an exact commit through the Contents API (no clone needed)."""

    def __init__(
        self, client: GitHubClient, ref: str, *, max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    ) -> None:
        self._client = client
        self._ref = ref
        self._max = max_file_bytes

    def read_text(self, path: str) -> str:
        relative = _checked_path(path)
        try:
            content = self._client.get_file_content(relative, ref=self._ref)
        except GitHubNotFoundError as exc:
            raise SourceNotFoundError(relative) from exc
        except GitHubDownloadTooLargeError as exc:
            raise SourceTooLargeError(str(exc)) from exc
        except UnsafeRequestError as exc:
            raise SourceForbiddenError(str(exc)) from exc
        except GitHubResponseError as exc:
            # Directories, symlinks, submodules, binary or non-UTF-8 files.
            raise SourceBinaryError(f"{relative}: {exc.message}") from exc
        if content.size > self._max or len(content.content) > self._max:
            raise SourceTooLargeError(f"{relative} exceeds {self._max} bytes")
        return content.content.replace("\r\n", "\n")
