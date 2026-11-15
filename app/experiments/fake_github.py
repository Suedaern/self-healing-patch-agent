"""In-memory GitHub double for the PR stage (local experiments and the default test suite).

Implements ``PullRequestGateway`` and ``BranchPublisher``. Behaviour mirrors GitHub where it
matters for correctness: a second open PR for the same head/base is refused (422), draft PRs
can be unsupported, a push never overwrites a different remote commit. Faults can be injected
per method, either *before* the effect (request failed) or *after* it (the change happened but
the response was lost), which is how the reconciliation logic is exercised.

With ``remote_path`` the branches live in a real bare git repository: pushes are then done by
the real ``GitBranchPublisher`` and this class only reads the refs.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from app.domain.ci import CompareResult, GitHubCallStats, PullRequestInfo, RepositoryInfo
from app.infrastructure.git.publisher import PushRejectedError
from app.infrastructure.git.runner import GitRunner
from app.infrastructure.github.errors import GitHubConflictError


@dataclass(slots=True)
class _Fault:
    error: Exception
    after: bool
    times: int


@dataclass(slots=True)
class FakeGitHub:
    repository: str
    default_branch: str = "main"
    default_branch_sha: str | None = None
    remote_path: Path | None = None
    git: GitRunner | None = None
    permissions: dict[str, bool] | None = field(default_factory=lambda: {"push": True})
    archived: bool = False
    draft_supported: bool = True
    compare_status: str = "behind"
    behind_by: int = 0
    branches: dict[str, str] = field(default_factory=dict)
    pulls: list[PullRequestInfo] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    stats: GitHubCallStats = field(default_factory=GitHubCallStats)
    hooks: dict[str, Callable[[], None]] = field(default_factory=dict)
    _faults: dict[str, list[_Fault]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # ------------------------------------------------------------------ fault injection
    def fail(self, method: str, error: Exception, *, after: bool = False, times: int = 1) -> None:
        self._faults.setdefault(method, []).append(_Fault(error, after, times))

    def _enter(self, method: str) -> _Fault | None:
        self.calls.append(method)
        self.stats.calls += 1
        hook = self.hooks.get(method)
        if hook is not None:
            hook()
        queue = self._faults.get(method) or []
        if not queue:
            return None
        fault = queue[0]
        fault.times -= 1
        if fault.times <= 0:
            queue.pop(0)
        if not fault.after:
            self.stats.errors += 1
            raise fault.error
        return fault

    def _leave(self, fault: _Fault | None) -> None:
        if fault is not None:
            self.stats.errors += 1
            raise fault.error

    # ------------------------------------------------------------------ gateway
    def get_repository(self) -> RepositoryInfo:
        self._leave(self._enter("get_repository"))
        return RepositoryInfo(
            full_name=self.repository,
            default_branch=self.default_branch,
            archived=self.archived,
            permissions=self.permissions,
        )

    def get_branch_sha(self, name: str) -> str | None:
        fault = self._enter("get_branch_sha")
        self._leave(fault)
        if name == self.default_branch and self.default_branch_sha and self.remote_path is None:
            return self.default_branch_sha
        return self._ref(name)

    def compare_commits(self, base: str, head: str) -> CompareResult:
        self._leave(self._enter("compare_commits"))
        return CompareResult(status=self.compare_status, behind_by=self.behind_by)

    def find_pull_request(self, head_branch: str, base_branch: str) -> PullRequestInfo | None:
        self._leave(self._enter("find_pull_request"))
        with self._lock:
            return next(
                (p for p in self.pulls if p.head_ref == head_branch and p.base_ref == base_branch),
                None,
            )

    def create_pull_request(
        self, *, title: str, body: str, head_branch: str, base_branch: str, draft: bool
    ) -> PullRequestInfo:
        fault = self._enter("create_pull_request")
        with self._lock:
            if any(
                p.head_ref == head_branch and p.base_ref == base_branch and p.state == "open"
                for p in self.pulls
            ):
                raise GitHubConflictError(
                    "GitHub API 422: A pull request already exists", status_code=422
                )
            if draft and not self.draft_supported:
                raise GitHubConflictError(
                    "GitHub API 422: Draft pull requests are not supported in this repository.",
                    status_code=422,
                )
            head_sha = self._ref(head_branch)
            if head_sha is None:
                raise GitHubConflictError("GitHub API 422: head branch not found", status_code=422)
            number = len(self.pulls) + 1
            info = PullRequestInfo(
                number=number,
                html_url=f"https://github.example/{self.repository}/pull/{number}",
                state="open",
                draft=draft,
                head_ref=head_branch,
                head_sha=head_sha,
                base_ref=base_branch,
            )
            self.pulls.append(info)
            self.last_title = title
            self.last_body = body
        self._leave(fault)
        return info

    def close(self) -> None:
        self.stats = GitHubCallStats()  # per-execution counters (read by the stage before close)

    # ------------------------------------------------------------------ publisher
    def push(self, workspace_path: str, commit_sha: str, branch: str) -> None:
        fault = self._enter("push")
        with self._lock:
            existing = self.branches.get(branch)
            if existing is not None and existing != commit_sha:
                raise PushRejectedError("[rejected] non-fast-forward")
            self.branches[branch] = commit_sha
        self._leave(fault)

    # ------------------------------------------------------------------ helpers
    def _ref(self, name: str) -> str | None:
        if self.remote_path is None or self.git is None:
            return self.branches.get(name)
        result = self.git.run(
            ["rev-parse", "--verify", "--quiet", f"refs/heads/{name}"],
            cwd=self.remote_path,
            check=False,
        )
        return result.text.strip() or None if result.returncode == 0 else None

    last_title: str = ""
    last_body: str = ""
