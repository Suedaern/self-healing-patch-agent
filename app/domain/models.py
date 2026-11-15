"""Persistence-agnostic domain models.

Services and API layers work with these Pydantic models; SQLAlchemy ORM classes stay inside
``app.infrastructure.database`` and are mapped by the repositories.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import AttemptOutcome, DeliveryOutcome, ErrorType, PatchFormat, RunStatus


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
