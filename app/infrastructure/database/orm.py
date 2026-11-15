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
    RunStatus,
)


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
