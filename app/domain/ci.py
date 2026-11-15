"""CI-provider facing domain models (workflow runs, jobs, structured logs).

The fields mirror GitHub Actions closely, but nothing here depends on ``httpx`` or on the
GitHub client: the pipeline consumes these models through the ``CIGateway`` protocol.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

FAILED_CONCLUSIONS = frozenset({"failure", "timed_out"})


class _GitHubModel(BaseModel):
    # GitHub adds fields over time; unknown keys are ignored, never rejected.
    model_config = ConfigDict(extra="ignore", frozen=True)


class RepositoryInfo(_GitHubModel):
    full_name: str
    default_branch: str
    private: bool = False
    archived: bool = False
    # Present for user tokens (PAT); GitHub App installation tokens omit it.
    permissions: dict[str, bool] | None = None


class WorkflowRunInfo(_GitHubModel):
    id: int = Field(ge=1)
    name: str | None = None
    head_branch: str | None = None
    head_sha: str
    run_attempt: int = Field(default=1, ge=1)
    status: str | None = None
    conclusion: str | None = None
    event: str | None = None
    html_url: str | None = None

    @property
    def is_failed(self) -> bool:
        return self.status == "completed" and self.conclusion in FAILED_CONCLUSIONS


class JobStep(_GitHubModel):
    number: int
    name: str
    status: str | None = None
    conclusion: str | None = None


class WorkflowJob(_GitHubModel):
    id: int
    name: str
    status: str | None = None
    conclusion: str | None = None
    html_url: str | None = None
    steps: list[JobStep] = Field(default_factory=list)

    @property
    def is_failed(self) -> bool:
        return self.conclusion in FAILED_CONCLUSIONS

    @property
    def failed_steps(self) -> list[JobStep]:
        return [s for s in self.steps if s.conclusion in FAILED_CONCLUSIONS]


class BranchInfo(_GitHubModel):
    name: str
    sha: str
    protected: bool = False


class FileContent(_GitHubModel):
    path: str
    sha: str
    size: int
    content: str


# ------------------------------------------------------------------ structured logs
class StepLog(BaseModel):
    model_config = ConfigDict(frozen=True)

    number: int
    name: str
    content: str
    failed: bool = False


class JobLog(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    content: str = ""
    steps: list[StepLog] = Field(default_factory=list)
    failed: bool = False
    conclusion: str | None = None


class WorkflowLogs(BaseModel):
    """Output of the log-ingestion stage, consumed by the log analyzer (phase 3)."""

    model_config = ConfigDict(frozen=True)

    workflow_run_id: int
    jobs: list[JobLog]
    archive_bytes: int
    uncompressed_bytes: int
    matched_failed_jobs: bool = Field(
        description="False if no archive job could be matched to a failed API job; all jobs "
        "are then kept and flagged so analysis does not silently miss the failure."
    )

    @property
    def failed_jobs(self) -> list[JobLog]:
        return [j for j in self.jobs if j.failed]


# ------------------------------------------------------------------ pull requests
class PullRequestInfo(_GitHubModel):
    number: int = Field(ge=1)
    html_url: str
    state: str  # open / closed
    draft: bool = False
    merged: bool = False
    head_ref: str
    head_sha: str
    base_ref: str


class CompareResult(_GitHubModel):
    """``GET /compare/{base}...{head}``: ``behind``/``identical`` = head is an ancestor."""

    status: str
    ahead_by: int = 0
    behind_by: int = 0


class GitHubCallStats(BaseModel):
    """Per-client counters for the operational metrics (API calls, errors, retries)."""

    calls: int = 0
    errors: int = 0
    retries: int = 0
