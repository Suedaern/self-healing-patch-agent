"""Read-only access to repository sources (port + errors)."""

from __future__ import annotations

from typing import ClassVar, Protocol


class SourceAccessError(Exception):
    code: ClassVar[str] = "source_access_error"


class SourceNotFoundError(SourceAccessError):
    code = "not_found"


class SourceForbiddenError(SourceAccessError):
    """Unsafe path, sensitive file, symlink or path escaping the repository."""

    code = "forbidden"


class SourceTooLargeError(SourceAccessError):
    code = "too_large"


class SourceBinaryError(SourceAccessError):
    code = "binary_or_not_utf8"


class SourceProvider(Protocol):
    """Returns the UTF-8 text of a repository-relative file or raises ``SourceAccessError``.

    Implementations must enforce the repository path policy themselves; callers may pass
    paths taken from untrusted logs.
    """

    def read_text(self, path: str) -> str: ...
