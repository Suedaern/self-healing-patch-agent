"""Ports the pipeline depends on. Infrastructure adapters implement these protocols."""

from __future__ import annotations

from typing import Protocol

from app.domain.ci import (
    CompareResult,
    GitHubCallStats,
    PullRequestInfo,
    RepositoryInfo,
    WorkflowJob,
    WorkflowRunInfo,
)


class CIGateway(Protocol):
    """Read access to the CI provider needed by the validation and log-ingestion stages."""

    def get_workflow_run(self, run_id: int) -> WorkflowRunInfo: ...

    def list_run_jobs(self, run_id: int) -> list[WorkflowJob]: ...

    def download_run_logs(self, run_id: int) -> bytes: ...

    def close(self) -> None: ...


class PullRequestGateway(Protocol):
    """Write access needed by the PR stage. Deliberately minimal: there is no way to merge,
    close, delete, force-update or modify an existing ref through this interface."""

    @property
    def stats(self) -> GitHubCallStats: ...

    def get_repository(self) -> RepositoryInfo: ...

    def get_branch_sha(self, name: str) -> str | None: ...

    def compare_commits(self, base: str, head: str) -> CompareResult: ...

    def find_pull_request(self, head_branch: str, base_branch: str) -> PullRequestInfo | None: ...

    def create_pull_request(
        self, *, title: str, body: str, head_branch: str, base_branch: str, draft: bool
    ) -> PullRequestInfo: ...

    def close(self) -> None: ...


class BranchPublisher(Protocol):
    """Pushes one exact commit to a new ``self-healing/*`` branch (never force, never delete)."""

    def push(self, workspace_path: str, commit_sha: str, branch: str) -> None: ...
