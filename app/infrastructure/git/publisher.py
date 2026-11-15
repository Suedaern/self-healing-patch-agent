"""Publishes a verified repair commit as a new ``self-healing/*`` branch.

The ONLY remote write the git layer can perform. Guarantees enforced here (and tested):

* the refspec is ``<full-sha>:refs/heads/self-healing/<run-id>``: exactly the verified commit,
  only to the run's own repair branch; never the default branch, never ``+`` (force), never
  ``--force``/``--delete``/``--mirror``/``--tags``;
* before pushing, the workspace must be on that branch, HEAD must equal the commit and the
  working tree must be clean (a workspace changed after testing is refused);
* credentials travel only as an HTTP header in the environment (scoped to the GitHub host),
  never in the URL, argv, ``.git/config`` or commit metadata.

A non-fast-forward rejection means the remote branch already exists with other content; it
is reported, never overwritten.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import ClassVar

from app.domain.branches import is_repair_branch, is_safe_branch_name
from app.infrastructure.git.runner import GitCommandError, GitError, GitRunner, GitTimeoutError

_SHA_RE = re.compile(r"[0-9a-f]{40}")
_FORBIDDEN_BRANCHES = frozenset({"main", "master", "HEAD"})


class GitPushError(GitError):
    code: ClassVar[str] = "git_push_failed"
    transient: ClassVar[bool] = False


class PushRefusedError(GitPushError):
    """Refused locally before contacting the remote (policy / workspace state)."""

    code = "push_refused"


class PushRejectedError(GitPushError):
    """Remote rejected the update (branch exists with other content, protected ref)."""

    code = "push_rejected"


class PushAuthError(GitPushError):
    code = "push_unauthorized"


class PushTransientError(GitPushError):
    code = "push_transient_error"
    transient = True


AuthEnvProvider = Callable[[], Mapping[str, str] | None]


class GitBranchPublisher:
    def __init__(
        self,
        *,
        runner_factory: Callable[[], GitRunner],
        url: str,
        auth_env: AuthEnvProvider = lambda: None,
        default_branch_guard: Callable[[], str | None] = lambda: None,
    ) -> None:
        self._runner_factory = runner_factory
        self._url = url
        self._auth_env = auth_env
        self._default_branch = default_branch_guard

    def push(self, workspace_path: str, commit_sha: str, branch: str) -> None:
        if not _SHA_RE.fullmatch(commit_sha):
            raise PushRefusedError("commit must be a full 40-character SHA")
        if (
            not is_repair_branch(branch)
            or not is_safe_branch_name(branch)
            or branch in _FORBIDDEN_BRANCHES
            or branch == self._default_branch()
        ):
            raise PushRefusedError(f"refusing to push to {branch!r}: not a repair branch")
        runner = self._runner_factory()
        path = Path(workspace_path)

        def git(args: list[str]) -> str:
            return runner.run(args, cwd=path).text.strip()

        try:
            current = git(["symbolic-ref", "--quiet", "--short", "HEAD"])
            head = git(["rev-parse", "HEAD"])
            dirty = git(["status", "--porcelain", "--untracked-files=all"])
        except GitError as exc:
            raise PushRefusedError(f"workspace unusable: {exc.message}") from exc
        if current != branch:
            raise PushRefusedError(f"workspace is on {current!r}, expected {branch!r}")
        if head != commit_sha:
            raise PushRefusedError("workspace HEAD differs from the verified commit")
        if dirty:
            raise PushRefusedError("workspace has uncommitted changes after testing")

        refspec = f"{commit_sha}:refs/heads/{branch}"  # no leading "+": never a force update
        try:
            runner.run(
                ["push", "--porcelain", "--no-verify", "--no-follow-tags", self._url, refspec],
                cwd=path,
                env_extra=self._auth_env(),
            )
        except GitTimeoutError as exc:
            raise PushTransientError(f"git push timed out: {exc.message}") from exc
        except GitCommandError as exc:
            raise _classify(exc) from exc


def _classify(exc: GitCommandError) -> GitPushError:
    text = exc.stderr.lower()
    if any(
        marker in text
        for marker in (
            "[rejected]",
            "[remote rejected]",
            "updates were rejected",
            "non-fast-forward",
            "fetch first",
            "protected branch",
            "gh006",
        )
    ):
        return PushRejectedError(f"remote rejected the push: {exc.stderr.strip()[:300]}")
    if any(
        marker in text
        for marker in (
            "authentication failed",
            "permission to",
            "403",
            "401",
            "could not read username",
            "access denied",
        )
    ):
        return PushAuthError(f"push not authorized: {exc.stderr.strip()[:300]}")
    if any(
        marker in text
        for marker in (
            "could not resolve host",
            "connection",
            "timed out",
            "502",
            "503",
            "504",
            "unable to access",
            "early eof",
            "the remote end hung up",
        )
    ):
        return PushTransientError(f"push failed (network): {exc.stderr.strip()[:300]}")
    return GitPushError(f"git push failed: {exc.stderr.strip()[:300]}")
