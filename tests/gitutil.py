"""Create real git repositories for tests, independent of the developer's git config."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest

GIT = shutil.which("git")
requires_git = pytest.mark.skipif(GIT is None, reason="git executable not available")


def git(repo: Path, *args: str) -> str:
    assert GIT is not None
    env = {
        **{
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP")
        },
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "HOME": str(repo),
    }
    completed = subprocess.run(  # noqa: S603 - test helper, fixed executable
        [GIT, "-c", "core.autocrlf=false", "-c", "init.defaultBranch=main", *args],
        cwd=repo,
        env=env,
        capture_output=True,
        check=True,
    )
    return completed.stdout.decode("utf-8", errors="replace").strip()


def make_git_repo(root: Path, files: Mapping[str, str | bytes]) -> tuple[Path, str]:
    """Create a repository with one commit on ``main``; returns (path, commit sha)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_bytes(content.encode("utf-8"))
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root, git(root, "rev-parse", "HEAD")


def add_index_entry(repo: Path, mode: str, path: str, content: bytes | None = None) -> str:
    """Add a special entry (symlink 120000 / gitlink 160000) without filesystem support."""
    if mode == "160000":
        object_id = "1" * 40
    else:
        blob = repo / ".tmp-blob"
        blob.write_bytes(content or b"target")
        object_id = git(repo, "hash-object", "-w", str(blob))
        blob.unlink()
    git(repo, "update-index", "--add", "--cacheinfo", f"{mode},{object_id},{path}")
    git(repo, "commit", "-q", "-m", f"add {path}")
    return git(repo, "rev-parse", "HEAD")
