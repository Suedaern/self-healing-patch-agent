"""Webhook event filtering, idempotency and run registration.

Called only after the HMAC signature was verified. Every authenticated delivery is recorded
in ``webhook_deliveries`` (primary key = ``X-GitHub-Delivery``) so a replay is detected even
for deliveries that were ignored. Heavy work (GitHub API, logs) is *not* done here: accepted
events become a ``RECEIVED`` run plus a queued ``RepairJob``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.exceptions import QueueFullError
from app.domain.branches import is_repair_branch
from app.domain.ci import WorkflowRunInfo
from app.domain.enums import DeliveryOutcome, RunStatus
from app.domain.models import NewRun
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import RunRepository, WebhookDeliveryRepository
from app.services.run_service import RunService, utc_now
from app.workers.queue import JobQueue, RepairJob

logger = logging.getLogger(__name__)

WebhookStatus = Literal["accepted", "ignored", "duplicate", "invalid", "pong"]


class _RepositoryRef(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    full_name: str


class WorkflowRunEventPayload(BaseModel):
    """The subset of the ``workflow_run`` webhook payload the agent relies on."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    action: str
    workflow_run: WorkflowRunInfo
    repository: _RepositoryRef


@dataclass(frozen=True, slots=True)
class WebhookResult:
    status: WebhookStatus
    delivery_id: str
    reason: str | None = None
    run_id: str | None = None


def _status_for(outcome: DeliveryOutcome, reason: str | None) -> WebhookStatus:
    if outcome is DeliveryOutcome.ACCEPTED:
        return "accepted"
    if outcome is DeliveryOutcome.DUPLICATE:
        return "duplicate"
    if outcome is DeliveryOutcome.INVALID:
        return "invalid"
    return "pong" if reason == "ping" else "ignored"


@dataclass(frozen=True, slots=True)
class _Decision:
    outcome: DeliveryOutcome
    reason: str | None


class WebhookService:
    def __init__(
        self,
        *,
        settings: Settings,
        database: Database,
        run_service: RunService,
        job_queue: JobQueue,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._settings = settings
        self._db = database
        self._runs = run_service
        self._queue = job_queue
        self._clock = clock

    # ------------------------------------------------------------------ public
    def handle(self, *, event: str, delivery_id: str, body: bytes) -> WebhookResult:
        payload, action, invalid_reason = self._parse(event, body)
        decision = self._decide(event, payload, invalid_reason)

        try:
            result = self._record(event, delivery_id, action, payload, decision)
        except IntegrityError:
            # Lost a race against a concurrent identical delivery / same workflow run.
            logger.info("duplicate webhook detected on insert", extra={"delivery_id": delivery_id})
            return WebhookResult("duplicate", delivery_id, reason="duplicate_delivery")

        if result.status == "accepted" and result.run_id:
            self._enqueue(delivery_id, result.run_id)
        logger.info(
            "webhook processed",
            extra={
                "delivery_id": delivery_id,
                "event": event,
                "action": action,
                "result": result.status,
                "reason": result.reason,
                "run_id": result.run_id,
            },
        )
        return result

    # ------------------------------------------------------------------ steps
    @staticmethod
    def _parse(
        event: str, body: bytes
    ) -> tuple[WorkflowRunEventPayload | None, str | None, str | None]:
        if event != "workflow_run":
            return None, None, None
        try:
            data = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, None, "body is not valid JSON"
        action = data.get("action") if isinstance(data, dict) else None
        try:
            payload = WorkflowRunEventPayload.model_validate(data)
        except ValidationError as exc:
            fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
            return (
                None,
                action if isinstance(action, str) else None,
                ("payload missing or invalid fields: " + ", ".join(fields[:5])),
            )
        return payload, payload.action, None

    def _decide(
        self,
        event: str,
        payload: WorkflowRunEventPayload | None,
        invalid_reason: str | None,
    ) -> _Decision:
        ignored = DeliveryOutcome.IGNORED
        if event == "ping":
            return _Decision(ignored, "ping")
        if event != "workflow_run":
            return _Decision(ignored, "unsupported_event")
        if invalid_reason is not None or payload is None:
            return _Decision(DeliveryOutcome.INVALID, invalid_reason or "invalid payload")
        run = payload.workflow_run
        if payload.action != "completed":
            return _Decision(ignored, "action_not_completed")
        if run.conclusion != "failure":
            return _Decision(ignored, "conclusion_not_failure")
        configured = self._settings.github_repository
        if not configured:
            return _Decision(ignored, "repository_not_configured")
        if payload.repository.full_name.lower() != configured.lower():
            return _Decision(ignored, "repository_not_allowed")
        allowed = self._settings.github_allowed_workflows
        if allowed and run.name not in allowed:
            return _Decision(ignored, "workflow_not_allowed")
        if is_repair_branch(run.head_branch):
            # Loop guard: never react to failures of the agent's own branches.
            return _Decision(ignored, "self_healing_branch")
        return _Decision(DeliveryOutcome.ACCEPTED, None)

    def _record(
        self,
        event: str,
        delivery_id: str,
        action: str | None,
        payload: WorkflowRunEventPayload | None,
        decision: _Decision,
    ) -> WebhookResult:
        with self._db.session() as session:
            deliveries = WebhookDeliveryRepository(session)
            if deliveries.get(delivery_id) is not None:
                return WebhookResult("duplicate", delivery_id, reason="duplicate_delivery")

            outcome, reason, run_id = decision.outcome, decision.reason, None
            if outcome is DeliveryOutcome.ACCEPTED:
                assert payload is not None  # noqa: S101 - guaranteed by _decide
                existing = [
                    r
                    for r in RunRepository(session).find_by_workflow_run(
                        payload.repository.full_name,
                        payload.workflow_run.id,
                        payload.workflow_run.run_attempt,
                    )
                    if r.retry_of is None
                ]
                if existing:
                    outcome, reason, run_id = (
                        DeliveryOutcome.DUPLICATE,
                        "workflow_run_already_registered",
                        existing[0].id,
                    )
                else:
                    run_id = self._runs.register_run_in_session(
                        session, self._new_run(delivery_id, payload)
                    ).id

            deliveries.add(
                delivery_id=delivery_id,
                event=event,
                action=action,
                outcome=outcome,
                reason=reason,
                now=self._clock(),
                run_id=run_id,
            )
        return WebhookResult(
            _status_for(outcome, reason), delivery_id, reason=reason, run_id=run_id
        )

    def _new_run(self, delivery_id: str, payload: WorkflowRunEventPayload) -> NewRun:
        run = payload.workflow_run
        return NewRun(
            repository=payload.repository.full_name,
            workflow_run_id=run.id,
            workflow_run_attempt=run.run_attempt,
            workflow_name=run.name,
            head_branch=run.head_branch,
            head_sha=run.head_sha,
            delivery_id=delivery_id,
            max_attempts=self._settings.max_repair_attempts,
            llm_provider=self._settings.llm_provider.value,
            llm_model=self._settings.llm_model or None,
        )

    def _enqueue(self, delivery_id: str, run_id: str) -> None:
        try:
            self._queue.enqueue(RepairJob(run_id=run_id))
        except QueueFullError as exc:
            reason = f"queue_full: {exc.detail}" if exc.detail else "queue_full"
            self._runs.transition(run_id, RunStatus.FAILED, reason=reason)
            with self._db.session() as session:
                WebhookDeliveryRepository(session).set_outcome(
                    delivery_id, outcome=DeliveryOutcome.FAILED, reason=reason, run_id=run_id
                )
            raise
