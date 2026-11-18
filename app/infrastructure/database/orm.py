"""SQLAlchemy ORM table definitions. Nothing outside ``infrastructure.database`` imports these."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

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


class UTCDateTime(TypeDecorator[datetime]):
    """Stores timezone-aware datetimes as naive UTC and restores ``tzinfo`` on load.

    SQLite has no timezone support; this keeps behaviour identical on PostgreSQL.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetimes are not allowed; use timezone-aware UTC values")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC)


def _enum(enum_cls: type[Any], name: str) -> Enum:
    # Store values as strings (portable, readable in SQLite) instead of native DB enums.
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        validate_strings=True,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


class Base(DeclarativeBase):
    pass


class RunRecord(Base):
    __tablename__ = "runs"
    __table_args__ = (
        # One original (non-retry) run per workflow run attempt: concurrent deliveries for the
        # same failure cannot both create a run. Retries (retry_of set) are exempt.
        Index(
            "uq_runs_workflow_run_original",
            "repository",
            "workflow_run_id",
            "workflow_run_attempt",
            unique=True,
            sqlite_where=text("retry_of IS NULL"),
            postgresql_where=text("retry_of IS NULL"),
        ),
        Index("ix_runs_status", "status"),
        Index("ix_runs_created_at", "created_at"),
        # A run can be retried once (linear retry chain): concurrent or repeated retry
        # requests for the same run resolve to the same new run.
        Index(
            "uq_runs_retry_of",
            "retry_of",
            unique=True,
            sqlite_where=text("retry_of IS NOT NULL"),
            postgresql_where=text("retry_of IS NOT NULL"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    repository: Mapped[str] = mapped_column(String(200))
    workflow_run_id: Mapped[int] = mapped_column(Integer)
    workflow_run_attempt: Mapped[int] = mapped_column(Integer, default=1)
    workflow_name: Mapped[str | None] = mapped_column(String(200))
    head_branch: Mapped[str | None] = mapped_column(String(255))
    head_sha: Mapped[str | None] = mapped_column(String(64))
    # GitHub's X-GitHub-Delivery header; unique to reject replayed deliveries.
    delivery_id: Mapped[str | None] = mapped_column(String(100), unique=True)

    status: Mapped[RunStatus] = mapped_column(_enum(RunStatus, "run_status"))
    error_type: Mapped[ErrorType | None] = mapped_column(_enum(ErrorType, "error_type"))
    error_analysis: Mapped[str | None] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)

    attempts_count: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer)
    llm_provider: Mapped[str | None] = mapped_column(String(50))
    llm_model: Mapped[str | None] = mapped_column(String(200))

    branch_name: Mapped[str | None] = mapped_column(String(255))
    pr_url: Mapped[str | None] = mapped_column(String(500))
    retry_of: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    retry_root: Mapped[str | None] = mapped_column(String(32))
    retry_number: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime())
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    attempts: Mapped[list[AttemptRecord]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AttemptRecord.number"
    )


class AttemptRecord(Base):
    __tablename__ = "attempts"
    __table_args__ = (UniqueConstraint("run_id", "number", name="uq_attempts_run_number"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    patch_format: Mapped[PatchFormat] = mapped_column(_enum(PatchFormat, "patch_format"))
    outcome: Mapped[AttemptOutcome] = mapped_column(_enum(AttemptOutcome, "attempt_outcome"))

    patch: Mapped[str | None] = mapped_column(Text)
    patch_sha256: Mapped[str | None] = mapped_column(String(64))
    changed_files: Mapped[list[str] | None] = mapped_column(JSON)
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    validation_errors: Mapped[list[str] | None] = mapped_column(JSON)
    test_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error_message: Mapped[str | None] = mapped_column(Text)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer)

    started_at: Mapped[datetime] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    run: Mapped[RunRecord] = relationship(back_populates="attempts")


class StatusTransitionRecord(Base):
    """Append-only audit log of every status change of a run."""

    __tablename__ = "run_status_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[RunStatus | None] = mapped_column(_enum(RunStatus, "run_status"))
    to_status: Mapped[RunStatus] = mapped_column(_enum(RunStatus, "run_status"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())


class WebhookDeliveryRecord(Base):
    """Every *authenticated* webhook delivery. The primary key makes delivery ids
    idempotent: a replayed ``X-GitHub-Delivery`` cannot be processed twice."""

    __tablename__ = "webhook_deliveries"

    delivery_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    event: Mapped[str] = mapped_column(String(100))
    action: Mapped[str | None] = mapped_column(String(100))
    outcome: Mapped[DeliveryOutcome] = mapped_column(_enum(DeliveryOutcome, "delivery_outcome"))
    reason: Mapped[str | None] = mapped_column(String(500))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    received_at: Mapped[datetime] = mapped_column(UTCDateTime())


class AnalysisRecordRow(Base):
    """One analysis step (classification + context + LLM). Flat columns for CSV export;
    the full structured result is kept as JSON. All outcomes are recorded, not only successes."""

    __tablename__ = "analysis_records"
    __table_args__ = (
        Index("ix_analysis_experiment", "experiment_id"),
        Index("ix_analysis_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id", ondelete="SET NULL"))
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())

    outcome: Mapped[AnalysisOutcome] = mapped_column(_enum(AnalysisOutcome, "analysis_outcome"))
    error_code: Mapped[str | None] = mapped_column(String(100))
    error_detail: Mapped[str | None] = mapped_column(Text)

    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(200))
    model_config_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    input_sha256: Mapped[str | None] = mapped_column(String(64))

    classifier_category: Mapped[ErrorType] = mapped_column(_enum(ErrorType, "error_type"))
    classifier_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False)
    model_category: Mapped[ErrorType | None] = mapped_column(_enum(ErrorType, "error_type"))
    final_category: Mapped[ErrorType | None] = mapped_column(_enum(ErrorType, "error_type"))
    findings_count: Mapped[int] = mapped_column(Integer, default=0)

    schema_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    json_attempts: Mapped[int] = mapped_column(Integer, default=0)
    is_supported: Mapped[bool | None] = mapped_column(Boolean)
    requires_human_review: Mapped[bool | None] = mapped_column(Boolean)
    confidence: Mapped[float | None] = mapped_column(Float)
    warnings: Mapped[list[str] | None] = mapped_column(JSON)

    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    token_source: Mapped[str] = mapped_column(String(20), default="unavailable")
    estimated_input_tokens: Mapped[int | None] = mapped_column(Integer)

    classification_ms: Mapped[int | None] = mapped_column(Integer)
    context_build_ms: Mapped[int | None] = mapped_column(Integer)
    total_analysis_ms: Mapped[int | None] = mapped_column(Integer)
    context_files: Mapped[int] = mapped_column(Integer, default=0)
    context_snippets: Mapped[int] = mapped_column(Integer, default=0)
    context_chars: Mapped[int] = mapped_column(Integer, default=0)
    context_estimated_tokens: Mapped[int] = mapped_column(Integer, default=0)
    context_omitted: Mapped[int] = mapped_column(Integer, default=0)
    log_excerpt_chars: Mapped[int] = mapped_column(Integer, default=0)

    result: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PatchRecordRow(Base):
    """One patch step (generation, validation, application). Flat columns for CSV export;
    all outcomes are recorded, not only applied patches."""

    __tablename__ = "patch_records"
    __table_args__ = (
        Index("ix_patch_experiment", "experiment_id"),
        Index("ix_patch_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id", ondelete="SET NULL"))
    analysis_record_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_records.id", ondelete="SET NULL")
    )
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())

    patch_format: Mapped[PatchFormat] = mapped_column(_enum(PatchFormat, "patch_format"))
    attempt_number: Mapped[int | None] = mapped_column(Integer)
    feedback_chars: Mapped[int] = mapped_column(Integer, default=0)
    outcome: Mapped[PatchOutcome] = mapped_column(_enum(PatchOutcome, "patch_outcome"))
    rejection_code: Mapped[str | None] = mapped_column(String(100))
    rejection_detail: Mapped[str | None] = mapped_column(Text)

    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(200))
    model_config_json: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    input_sha256: Mapped[str | None] = mapped_column(String(64))

    base_commit_sha: Mapped[str | None] = mapped_column(String(40))
    branch_name: Mapped[str | None] = mapped_column(String(255))
    result_commit_sha: Mapped[str | None] = mapped_column(String(40))

    schema_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    security_valid: Mapped[bool | None] = mapped_column(Boolean)
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    declined: Mapped[bool] = mapped_column(Boolean, default=False)
    json_attempts: Mapped[int] = mapped_column(Integer, default=0)

    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    llm_latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    token_source: Mapped[str] = mapped_column(String(20), default="unavailable")
    estimated_input_tokens: Mapped[int | None] = mapped_column(Integer)

    generation_ms: Mapped[int | None] = mapped_column(Integer)
    validation_ms: Mapped[int | None] = mapped_column(Integer)
    workspace_ms: Mapped[int | None] = mapped_column(Integer)
    apply_ms: Mapped[int | None] = mapped_column(Integer)
    total_ms: Mapped[int | None] = mapped_column(Integer)

    files_shown: Mapped[int] = mapped_column(Integer, default=0)
    files_changed: Mapped[int | None] = mapped_column(Integer)
    lines_added: Mapped[int | None] = mapped_column(Integer)
    lines_removed: Mapped[int | None] = mapped_column(Integer)
    patch_bytes: Mapped[int | None] = mapped_column(Integer)
    patch_sha256: Mapped[str | None] = mapped_column(String(64))

    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class TestRecordRow(Base):
    """One test execution (baseline or patched attempt) with environment and comparison."""

    __test__ = False
    __tablename__ = "test_records"
    __table_args__ = (
        Index("ix_test_experiment", "experiment_id"),
        Index("ix_test_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    attempt_id: Mapped[str | None] = mapped_column(ForeignKey("attempts.id", ondelete="SET NULL"))
    attempt_number: Mapped[int | None] = mapped_column(Integer)
    patch_record_id: Mapped[str | None] = mapped_column(
        ForeignKey("patch_records.id", ondelete="SET NULL")
    )
    baseline_record_id: Mapped[str | None] = mapped_column(String(32))
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())

    kind: Mapped[TestKind] = mapped_column(_enum(TestKind, "test_kind"))
    status: Mapped[TestRunStatus] = mapped_column(_enum(TestRunStatus, "test_run_status"))
    verdict: Mapped[RepairVerdict | None] = mapped_column(_enum(RepairVerdict, "repair_verdict"))
    source_ref: Mapped[str | None] = mapped_column(String(64))

    exit_code: Mapped[int | None] = mapped_column(Integer)
    timed_out: Mapped[bool] = mapped_column(Boolean, default=False)
    collected: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    xfailed: Mapped[int] = mapped_column(Integer, default=0)
    xpassed: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    install_status: Mapped[str | None] = mapped_column(String(20))
    install_duration_ms: Mapped[int | None] = mapped_column(Integer)
    install_exit_code: Mapped[int | None] = mapped_column(Integer)
    infra_error_code: Mapped[str | None] = mapped_column(String(100))
    infra_error_detail: Mapped[str | None] = mapped_column(Text)

    runner: Mapped[str | None] = mapped_column(String(50))
    image: Mapped[str | None] = mapped_column(String(300))
    image_id: Mapped[str | None] = mapped_column(String(100))
    image_digest: Mapped[str | None] = mapped_column(String(300))
    python_version: Mapped[str | None] = mapped_column(String(50))
    pytest_version: Mapped[str | None] = mapped_column(String(50))
    install_network: Mapped[str | None] = mapped_column(String(100))
    dependencies_sha256: Mapped[str | None] = mapped_column(String(64))
    dependencies: Mapped[list[str] | None] = mapped_column(JSON)
    limits: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    peak_memory_bytes: Mapped[int | None] = mapped_column(Integer)
    max_cpu_percent: Mapped[float | None] = mapped_column(Float)
    cgroup_memory_peak_bytes: Mapped[int | None] = mapped_column(Integer)
    cgroup_cpu_usage_usec: Mapped[int | None] = mapped_column(Integer)

    failure_categories: Mapped[dict[str, int] | None] = mapped_column(JSON)
    failed_tests: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    comparison: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    output_tail: Mapped[str | None] = mapped_column(Text)


class RepairOutcomeRow(Base):
    """Run-level repair summary (basis of the Repair Success Rate)."""

    __tablename__ = "repair_outcomes"
    __table_args__ = (Index("ix_repair_experiment", "experiment_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), unique=True)
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())

    outcome: Mapped[RepairOutcomeKind] = mapped_column(_enum(RepairOutcomeKind, "repair_outcome"))
    error_category: Mapped[ErrorType | None] = mapped_column(_enum(ErrorType, "error_type"))
    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(200))
    patch_format: Mapped[PatchFormat | None] = mapped_column(_enum(PatchFormat, "patch_format"))
    analysis_prompt_version: Mapped[str | None] = mapped_column(String(64))
    patch_prompt_version: Mapped[str | None] = mapped_column(String(64))
    patch_prompt_sha256: Mapped[str | None] = mapped_column(String(64))

    max_attempts: Mapped[int] = mapped_column(Integer)
    attempts_used: Mapped[int] = mapped_column(Integer, default=0)
    attempts_to_success: Mapped[int | None] = mapped_column(Integer)
    baseline_status: Mapped[str | None] = mapped_column(String(32))
    baseline_reproduced: Mapped[bool | None] = mapped_column(Boolean)

    total_repair_ms: Mapped[int | None] = mapped_column(Integer)
    loop_ms: Mapped[int | None] = mapped_column(Integer)
    total_test_ms: Mapped[int | None] = mapped_column(Integer)
    total_llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    total_llm_latency_ms: Mapped[int | None] = mapped_column(Integer)
    total_input_tokens: Mapped[int | None] = mapped_column(Integer)
    total_output_tokens: Mapped[int | None] = mapped_column(Integer)
    token_source: Mapped[str] = mapped_column(String(20), default="unavailable")

    final_patch_sha256: Mapped[str | None] = mapped_column(String(64))
    verified_commit_sha: Mapped[str | None] = mapped_column(String(40))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    infra_error_code: Mapped[str | None] = mapped_column(String(100))
    attempt_summaries: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    verification_policy: Mapped[str | None] = mapped_column(String(32))  # FAZ 8C-1A (0010)
    verification_evidence: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class PullRequestOperationRow(Base):
    """GitHub publication state of a verified run (idempotency + reconciliation record)."""

    __tablename__ = "pull_request_operations"
    __table_args__ = (
        Index("ix_pr_ops_state", "state"),
        Index("ix_pr_ops_experiment", "experiment_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), unique=True)
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    repository: Mapped[str] = mapped_column(String(200))
    state: Mapped[PullRequestState] = mapped_column(_enum(PullRequestState, "pr_state"))
    branch_name: Mapped[str] = mapped_column(String(255))
    base_branch: Mapped[str | None] = mapped_column(String(255))
    base_commit_sha: Mapped[str | None] = mapped_column(String(64))
    base_branch_sha: Mapped[str | None] = mapped_column(String(64))
    base_behind_by: Mapped[int | None] = mapped_column(Integer)
    verified_commit_sha: Mapped[str] = mapped_column(String(40))
    pr_number: Mapped[int | None] = mapped_column(Integer)
    pr_url: Mapped[str | None] = mapped_column(String(500))
    pr_draft: Mapped[bool | None] = mapped_column(Boolean)
    pr_state: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(200))
    executions: Mapped[int] = mapped_column(Integer, default=0)
    github_api_calls: Mapped[int] = mapped_column(Integer, default=0)
    github_errors: Mapped[int] = mapped_column(Integer, default=0)
    github_retries: Mapped[int] = mapped_column(Integer, default=0)
    push_ms: Mapped[int | None] = mapped_column(Integer)
    pr_ms: Mapped[int | None] = mapped_column(Integer)
    failure_code: Mapped[str | None] = mapped_column(String(100))
    failure_detail: Mapped[str | None] = mapped_column(Text)
    run_cancelled: Mapped[bool] = mapped_column(Boolean, default=False)
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime())
    branch_pushed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    pr_created_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class ExperimentRunRow(Base):
    __tablename__ = "experiment_runs"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    config_sha256: Mapped[str] = mapped_column(String(64))
    benchmark_name: Mapped[str] = mapped_column(String(100))
    benchmark_version: Mapped[str] = mapped_column(String(32))
    benchmark_sha256: Mapped[str] = mapped_column(String(64))
    git_commit: Mapped[str | None] = mapped_column(String(40))
    git_dirty: Mapped[bool | None] = mapped_column(Boolean)
    environment: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(20))
    trials_planned: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class BenchmarkTrialRow(Base):
    __tablename__ = "benchmark_trials"
    __table_args__ = (
        Index("ix_trials_experiment", "experiment_run_id"),
        Index("ix_trials_status", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    experiment_run_id: Mapped[str] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE")
    )
    case_id: Mapped[str] = mapped_column(String(64))
    category: Mapped[str] = mapped_column(String(32))
    supported: Mapped[bool] = mapped_column(Boolean)
    model_key: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(200))
    model_digest: Mapped[str | None] = mapped_column(String(100))
    feedback: Mapped[str] = mapped_column(String(32))
    max_attempts: Mapped[int] = mapped_column(Integer)
    patch_format: Mapped[PatchFormat] = mapped_column(_enum(PatchFormat, "patch_format"))
    repetition: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int | None] = mapped_column(Integer)
    temperature: Mapped[float | None] = mapped_column(Float)
    status: Mapped[TrialStatus] = mapped_column(_enum(TrialStatus, "trial_status"))
    skip_reason: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(Text)
    run_id: Mapped[str | None] = mapped_column(String(32))
    run_status: Mapped[str | None] = mapped_column(String(32))
    outcome: Mapped[str | None] = mapped_column(String(40))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    attempts_used: Mapped[int | None] = mapped_column(Integer)
    executions: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    llm_memory_bytes: Mapped[int | None] = mapped_column(Integer)
    llm_vram_bytes: Mapped[int | None] = mapped_column(Integer)
    gpu_memory_used_bytes: Mapped[int | None] = mapped_column(Integer)
    gpu_status: Mapped[str | None] = mapped_column(String(32))
    llm_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    planned_position: Mapped[int | None] = mapped_column(Integer)


class PatchAttemptDiagnosticRow(Base):
    """Diagnostic copy of one patch attempt (raw output, parsed proposal, feedback shown)."""

    __tablename__ = "patch_attempt_diagnostics"
    __table_args__ = (
        Index("ix_patch_diag_run", "run_id"),
        Index("ix_patch_diag_experiment", "experiment_id"),
        Index("ix_patch_diag_record", "patch_record_id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    patch_record_id: Mapped[str] = mapped_column(ForeignKey("patch_records.id", ondelete="CASCADE"))
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    experiment_id: Mapped[str | None] = mapped_column(String(100))
    attempt_number: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime())
    diagnostics_version: Mapped[str] = mapped_column(String(32))
    outcome: Mapped[str] = mapped_column(String(32))
    rejection_code: Mapped[str | None] = mapped_column(String(100))
    raw_output: Mapped[str | None] = mapped_column(Text)
    raw_output_sha256: Mapped[str | None] = mapped_column(String(64))
    raw_output_chars: Mapped[int | None] = mapped_column(Integer)
    raw_output_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_outputs_count: Mapped[int] = mapped_column(Integer, default=0)
    parsed_output: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    parsed_output_sha256: Mapped[str | None] = mapped_column(String(64))
    parsed_output_truncated: Mapped[bool] = mapped_column(Boolean, default=False)
    patch_sha256: Mapped[str | None] = mapped_column(String(64))
    base_file_sha256: Mapped[dict[str, str] | None] = mapped_column(JSON)
    model_feedback_kind: Mapped[str] = mapped_column(String(32))
    model_feedback_version: Mapped[str | None] = mapped_column(String(64))
    model_feedback_text: Mapped[str | None] = mapped_column(Text)
    model_feedback_sha256: Mapped[str | None] = mapped_column(String(64))
    model_feedback_chars: Mapped[int] = mapped_column(Integer, default=0)
    secrets_redacted: Mapped[bool] = mapped_column(Boolean, default=False)


class TrialExecutionRow(Base):
    """One execution of a benchmark trial (actual order; re-executions after a crash too)."""

    __tablename__ = "trial_executions"
    __table_args__ = (Index("ix_trial_exec_experiment", "experiment_run_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    experiment_run_id: Mapped[str] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE")
    )
    trial_id: Mapped[str] = mapped_column(String(64))
    sequence: Mapped[int] = mapped_column(Integer)
    planned_position: Mapped[int | None] = mapped_column(Integer)
    session: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    run_id: Mapped[str | None] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
