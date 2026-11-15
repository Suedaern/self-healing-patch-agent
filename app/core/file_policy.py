"""Repository path rules shared by every component that reads or (later) writes repo files.

* ``normalize_repo_path``: syntactic validation of a repository-relative POSIX path.
* ``is_sensitive_path``: files that must never be read into an LLM context or modified
  (secrets, keys, credentials, VCS internals).
"""

from __future__ import annotations

import fnmatch
import posixpath
import re

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
MAX_PATH_LENGTH = 1024


class UnsafePathError(ValueError):
    """The path is syntactically unsafe (traversal, absolute, control characters, ...)."""


class SensitivePathError(UnsafePathError):
    """The path points to a secret / credential / VCS-internal file."""


# Matched against the lower-cased file name.
_SENSITIVE_NAME_PATTERNS: tuple[str, ...] = (
    ".env",
    ".env.*",
    "*.env",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.jks",
    "*.keystore",
    "*.kdbx",
    "*.asc",
    "*.gpg",
    "id_rsa*",
    "id_dsa*",
    "id_ecdsa*",
    "id_ed25519*",
    ".netrc",
    "_netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".htpasswd",
    "credentials",
    "credentials.*",
    "*credentials*.json",
    "secrets",
    "secrets.*",
    "*.secrets",
    "service-account*.json",
    "terraform.tfstate*",
    "*.tfvars",
)
# Any path component with one of these names makes the whole path sensitive.
_SENSITIVE_DIRS = frozenset(
    {".git", ".ssh", ".aws", ".gnupg", ".azure", ".kube", ".docker", ".env", "secrets"}
)


def normalize_repo_path(path: str) -> str:
    """Return a clean repository-relative POSIX path or raise ``UnsafePathError``."""
    if not isinstance(path, str) or not path or len(path) > MAX_PATH_LENGTH:
        raise UnsafePathError("empty or overly long path")
    if any(ord(c) < 32 for c in path) or "\x7f" in path:
        raise UnsafePathError("control characters in path")
    if "\\" in path:
        raise UnsafePathError("backslashes are not allowed in repository paths")
    if path.startswith("/") or _DRIVE_RE.match(path) or path.startswith("~"):
        raise UnsafePathError("absolute paths are not allowed")
    parts = path.split("/")
    if any(p == ".." for p in parts):
        raise UnsafePathError("path traversal is not allowed")
    if any(p in ("", ".") for p in parts):
        raise UnsafePathError("empty or '.' path segments are not allowed")
    return posixpath.join(*parts)


def is_sensitive_path(path: str) -> bool:
    parts = [p.lower() for p in path.split("/") if p]
    if not parts:
        return False
    if any(p in _SENSITIVE_DIRS for p in parts[:-1]) or parts[-1] in _SENSITIVE_DIRS:
        return True
    name = parts[-1]
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in _SENSITIVE_NAME_PATTERNS)


def ensure_readable_repo_path(path: str) -> str:
    """Normalize ``path`` and refuse sensitive files. Used before any repository read."""
    normalized = normalize_repo_path(path)
    if is_sensitive_path(normalized):
        raise SensitivePathError("access to sensitive files is not allowed")
    return normalized
