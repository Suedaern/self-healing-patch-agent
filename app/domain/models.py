"""Persistence-agnostic domain models.

Services and API layers work with these Pydantic models; SQLAlchemy ORM classes stay inside
``app.infrastructure.database`` and are mapped by the repositories.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import (
    AnalysisOutcome,
    AttemptOutcome,
    DeliveryOutcome,
    ErrorType,
    PatchFormat,
    PatchOutcome,
    PullRequestState,
    RepairOutcomeKind,
    RunStatus,
    TrialStatus,
)
from app.domain.testing import RepairVerdict, TestKind, TestRunStatus


class _Domain(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


class NewRun(BaseModel):
    """Data required to register a repair run (typically derived from a webhook event)."""

    model_config = ConfigDict(frozen=True)

    repository: str = Field(min_length=3, max_length=200)
    workflow_run_id: int = Field(ge=1)
    workflow_run_attempt: int = Field(default=1, ge=1)
    workflow_name: str | None = Field(default=None, max_length=200)
    head_branch: str | None = Field(default=None, max_length=255)
    head_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{7,64}$")
    delivery_id: str | None = Field(default=None, max_length=100)
    max_attempts: int = Field(default=3, ge=1, le=10)
    llm_provider: str | None = None
    llm_model: str | None = None
    retry_of: str | None = None
    retry_root: str | None = None  # first run of the retry chain
    retry_number: int = Field(default=0, ge=0, le=100)  # 0 = original, n = n-th API retry


class Run(_Domain):
    id: str
    repository: str
    workflow_run_id: int
    workflow_run_attempt: int
    workflow_name: str | None
    head_branch: str | None
    head_sha: str | None
    delivery_id: str | None
    status: RunStatus
    error_type: ErrorType | None
    error_analysis: str | None
    failure_reason: str | None
    attempts_count: int
    max_attempts: int
    llm_provider: str | None
    llm_model: str | None
    branch_name: str | None
    pr_url: str | None
    retry_of: str | None
    retry_root: str | None = None
    retry_number: int = 0
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RunUpdate(BaseModel):
    """Descriptive fields a run may receive alongside a status transition.

    Lifecycle fields (status, attempts_count, timestamps) are managed by ``RunService`` and
    deliberately not part of this model.
    """

    model_config = ConfigDict(frozen=True)

    error_type: ErrorType | None = None
    error_analysis: str | None = None
    failure_reason: str | None = None
    branch_name: str | None = Field(default=None, max_length=255)
    pr_url: str | None = Field(default=None, max_length=500)


class NewAttempt(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    number: int = Field(ge=1)
    patch_format: PatchFormat


class Attempt(_Domain):
    id: str
    run_id: str
    number: int
    patch_format: PatchFormat
    outcome: AttemptOutcome
    patch: str | None
    patch_sha256: str | None
    changed_files: list[str] | None
    proposal: dict[str, Any] | None
    validation_errors: list[str] | None
    test_result: dict[str, Any] | None
    error_message: str | None
    llm_latency_ms: int | None
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None


class AttemptUpdate(BaseModel):
    """Fields an attempt may receive as the repair loop progresses (all optional)."""

    model_config = ConfigDict(frozen=True)

    outcome: AttemptOutcome | None = None
    patch: str | None = None
    patch_sha256: str | None = None
    changed_files: list[str] | None = None
    proposal: dict[str, Any] | None = None
    validation_errors: list[str] | None = None
    test_result: dict[str, Any] | None = None
    error_message: str | None = None
    llm_latency_ms: int | None = Field(default=None, ge=0)


class StatusTransition(_Domain):
    id: int
    run_id: str
    from_status: RunStatus | None
    to_status: RunStatus
    reason: str | None
    created_at: datetime


class WebhookDelivery(_Domain):
    delivery_id: str
    event: str
    action: str | None
    outcome: DeliveryOutcome
    reason: str | None
    run_id: str | None
    received_at: datetime


class AnalysisRecord(BaseModel):
    """Measurement record of one analysis step (see docs/architecture.md, metrics)."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    run_id: str
    attempt_id: str | None = None
    experiment_id: str | None = None
    created_at: datetime

    outcome: AnalysisOutcome
    error_code: str | None = None
    error_detail: str | None = None

    provider: str | None = None
    model: str | None = None
    model_config_json: dict[str, Any] | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    input_sha256: str | None = None

    classifier_category: ErrorType
    classifier_ambiguous: bool = False
    model_category: ErrorType | None = None
    final_category: ErrorType | None = None
    findings_count: int = 0

    schema_valid: bool = False
    json_attempts: int = 0
    is_supported: bool | None = None
    requires_human_review: bool | None = None
    confidence: float | None = None
    warnings: list[str] | None = None

    llm_calls: int = 0
    llm_latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_source: str = "unavailable"
    estimated_input_tokens: int | None = None

    classification_ms: int | None = None
    context_build_ms: int | None = None
    total_analysis_ms: int | None = None
    context_files: int = 0
    context_snippets: int = 0
    context_chars: int = 0
    context_estimated_tokens: int = 0
    context_omitted: int = 0
    log_excerpt_chars: int = 0

    result: dict[str, Any] | None = None


class PatchRecord(BaseModel):
    """Measurement record of one patch step (see docs/architecture.md, patch metrics)."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    run_id: str
    attempt_id: str | None = None
    analysis_record_id: str | None = None
    experiment_id: str | None = None
    created_at: datetime

    patch_format: PatchFormat
    attempt_number: int | None = None
    feedback_chars: int = 0
    outcome: PatchOutcome
    rejection_code: str | None = None
    rejection_detail: str | None = None

    provider: str | None = None
    model: str | None = None
    model_config_json: dict[str, Any] | None = None
    prompt_version: str | None = None
    prompt_sha256: str | None = None
    input_sha256: str | None = None

    base_commit_sha: str | None = None
    branch_name: str | None = None
    result_commit_sha: str | None = None

    schema_valid: bool = False
    security_valid: bool | None = None
    applied: bool = False
    declined: bool = False
    json_attempts: int = 0

    llm_calls: int = 0
    llm_latency_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    token_source: str = "unavailable"
    estimated_input_tokens: int | None = None

    generation_ms: int | None = None
    validation_ms: int | None = None
    workspace_ms: int | None = None
    apply_ms: int | None = None
    total_ms: int | None = None

    files_shown: int = 0
    files_changed: int | None = None
    lines_added: int | None = None
    lines_removed: int | None = None
    patch_bytes: int | None = None
    patch_sha256: str | None = None

    proposal: dict[str, Any] | None = None


class TestRecord(BaseModel):
    """Measurement record of one test execution (baseline or patched)."""

    __test__ = False
    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    run_id: str
    attempt_id: str | None = None
    attempt_number: int | None = None
    patch_record_id: str | None = None
    baseline_record_id: str | None = None
    experiment_id: str | None = None
    created_at: datetime

    kind: TestKind
    status: TestRunStatus
    verdict: RepairVerdict | None = None
    source_ref: str | None = None

    exit_code: int | None = None
    timed_out: bool = False
    collected: int = 0
    total: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    xfailed: int = 0
    xpassed: int = 0
    duration_ms: int | None = None
    install_status: str | None = None
    install_duration_ms: int | None = None
    install_exit_code: int | None = None
    infra_error_code: str | None = None
    infra_error_detail: str | None = None

    runner: str | None = None
    image: str | None = None
    image_id: str | None = None
    image_digest: str | None = None
    python_version: str | None = None
    pytest_version: str | None = None
    install_network: str | None = None
    dependencies_sha256: str | None = None
    dependencies: list[str] | None = None
    limits: dict[str, Any] | None = None
    peak_memory_bytes: int | None = None
    max_cpu_percent: float | None = None
    # cgroup v2 counters read inside the test container at the end of the pytest session.
    cgroup_memory_peak_bytes: int | None = None
    cgroup_cpu_usage_usec: int | None = None

    failure_categories: dict[str, int] | None = None
    failed_tests: list[dict[str, Any]] | None = None
    comparison: dict[str, Any] | None = None
    output_tail: str | None = None


class RepairOutcome(BaseModel):
    """Run-level repair summary (one per run that entered the repair loop)."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    run_id: str
    experiment_id: str | None = None
    created_at: datetime

    outcome: RepairOutcomeKind
    error_category: ErrorType | None = None
    provider: str | None = None
    model: str | None = None
    patch_format: PatchFormat | None = None
    analysis_prompt_version: str | None = None
    patch_prompt_version: str | None = None
    patch_prompt_sha256: str | None = None

    max_attempts: int
    attempts_used: int = 0
    attempts_to_success: int | None = None
    baseline_status: str | None = None
    baseline_reproduced: bool | None = None

    total_repair_ms: int | None = None
    loop_ms: int | None = None
    total_test_ms: int | None = None
    total_llm_calls: int = 0
    total_llm_latency_ms: int | None = None
    total_input_tokens: int | None = None
    total_output_tokens: int | None = None
    token_source: str = "unavailable"

    final_patch_sha256: str | None = None
    verified_commit_sha: str | None = None
    failure_reason: str | None = None
    infra_error_code: str | None = None
    attempt_summaries: list[dict[str, Any]] | None = None
    # FAZ 8C-1A: verification policy under which the outcome was decided (None = rows written
    # before the field existed, implicit policy ``verify-v1``) and, for VERIFIED outcomes, the
    # evidence that was checked (record ids, commits, patch hash).
    verification_policy: str | None = None
    verification_evidence: dict[str, Any] | None = None


class PullRequestOperation(BaseModel):
    """Persistent GitHub publication state of one verified run (branch push + pull request).

    It is the idempotency record for the PR stage: the stage resumes from ``state`` and always
    re-reads GitHub before writing, so a crash or a lost response never causes a second push
    or a duplicate pull request.
    """

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    run_id: str
    experiment_id: str | None = None
    repository: str
    state: PullRequestState
    branch_name: str
    base_branch: str | None = None
    base_commit_sha: str | None = None  # failing commit the repair started from
    base_branch_sha: str | None = None  # default branch head when the PR was prepared
    base_behind_by: int | None = None  # commits the default branch advanced since base
    verified_commit_sha: str
    pr_number: int | None = None
    pr_url: str | None = None
    pr_draft: bool | None = None
    pr_state: str | None = None
    model: str | None = None
    executions: int = 0
    github_api_calls: int = 0
    github_errors: int = 0
    github_retries: int = 0
    push_ms: int | None = None
    pr_ms: int | None = None
    failure_code: str | None = None
    failure_detail: str | None = None
    run_cancelled: bool = False
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    branch_pushed_at: datetime | None = None
    pr_created_at: datetime | None = None


class ExperimentRun(BaseModel):
    """One execution of an experiment configuration (resumable)."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    name: str
    config: dict[str, Any]
    config_sha256: str
    benchmark_name: str
    benchmark_version: str
    benchmark_sha256: str
    git_commit: str | None = None
    git_dirty: bool | None = None
    environment: dict[str, Any] | None = None
    status: str = "running"  # running / completed / interrupted
    trials_planned: int = 0
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None = None


class BenchmarkTrial(BaseModel):
    """One planned trial; links the experiment matrix to the pipeline run that executed it."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    experiment_run_id: str
    case_id: str
    category: str
    supported: bool
    model_key: str
    provider: str
    model: str
    model_digest: str | None = None
    feedback: str
    max_attempts: int
    patch_format: PatchFormat
    repetition: int
    seed: int | None = None
    temperature: float | None = None
    status: TrialStatus = TrialStatus.PENDING
    skip_reason: str | None = None
    error: str | None = None
    run_id: str | None = None
    run_status: str | None = None
    outcome: str | None = None
    failure_reason: str | None = None
    attempts_used: int | None = None
    executions: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    llm_memory_bytes: int | None = None
    llm_vram_bytes: int | None = None
    gpu_memory_used_bytes: int | None = None
    gpu_status: str | None = None
    # Per-call LLM measurements of the trial (llm_recording.CallLog.summary); None for oracle.
    llm_metrics: dict[str, Any] | None = None
    # 0-based position in the planned execution order (None for experiments before FAZ 7C-0).
    planned_position: int | None = None


class PatchAttemptDiagnostic(BaseModel):
    """Diagnostic copy of one patch attempt. Observability only: never fed back to the model.

    Texts are redacted (``redact_secrets``) and size-limited before they are stored; hashes are
    computed over the original texts so identical outputs stay recognisable.
    """

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    patch_record_id: str
    run_id: str
    experiment_id: str | None = None
    attempt_number: int | None = None
    created_at: datetime
    diagnostics_version: str
    outcome: str
    rejection_code: str | None = None
    raw_output: str | None = None
    raw_output_sha256: str | None = None
    raw_output_chars: int | None = None
    raw_output_truncated: bool = False
    raw_outputs_count: int = 0
    parsed_output: dict[str, Any] | None = None
    parsed_output_sha256: str | None = None
    parsed_output_truncated: bool = False
    patch_sha256: str | None = None
    base_file_sha256: dict[str, str] | None = None
    model_feedback_kind: str = "none"  # none / test_feedback / neutral_notice
    model_feedback_version: str | None = None
    model_feedback_text: str | None = None
    model_feedback_sha256: str | None = None
    model_feedback_chars: int = 0
    secrets_redacted: bool = False


class TrialExecution(BaseModel):
    """One execution of a benchmark trial: the actual order next to the planned position."""

    model_config = ConfigDict(from_attributes=True, frozen=True)

    id: str
    experiment_run_id: str
    trial_id: str
    sequence: int
    planned_position: int | None = None
    session: int
    status: str
    run_id: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
