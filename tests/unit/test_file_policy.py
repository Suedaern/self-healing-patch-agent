from __future__ import annotations

import pytest

from app.core.file_policy import (
    SensitivePathError,
    UnsafePathError,
    ensure_readable_repo_path,
    is_sensitive_path,
    normalize_repo_path,
)


@pytest.mark.parametrize("path", ["a.py", "src/pkg/mod.py", "tests/test_x.py", "a-b_c.d/e.txt"])
def test_valid_paths(path: str) -> None:
    assert normalize_repo_path(path) == path


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/etc/passwd",
        "C:/x.py",
        "c:x.py",
        "~/x.py",
        "../x.py",
        "a/../../x.py",
        "a\\b.py",
        "a//b.py",
        "a/./b.py",
        "./a.py",
        "a/",
        "a\x00b",
        "a\nb",
        "x" * 1025,
    ],
)
def test_unsafe_paths(path: str) -> None:
    with pytest.raises(UnsafePathError):
        normalize_repo_path(path)


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.production",
        "config/.env",
        "prod.env",
        "certs/server.pem",
        "keys/private.key",
        "id_rsa",
        "home/.ssh/config",
        ".git/config",
        "a/.git/HEAD",
        ".aws/credentials",
        "credentials.json",
        "gcp-credentials-prod.json",
        "secrets.yaml",
        ".npmrc",
        ".pypirc",
        ".netrc",
        "terraform.tfstate",
        "prod.tfvars",
        "store.p12",
        "app/.ENV",
    ],
)
def test_sensitive_paths(path: str) -> None:
    assert is_sensitive_path(path)
    with pytest.raises(SensitivePathError):
        ensure_readable_repo_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "src/env.py",
        "environment.py",
        "docs/keys.md",
        "src/secret_sauce.py",
        "tokens.py",
        ".github/workflows/ci.yml",
    ],
)
def test_ordinary_paths_not_sensitive(path: str) -> None:
    assert not is_sensitive_path(path)
    assert ensure_readable_repo_path(path) == path
