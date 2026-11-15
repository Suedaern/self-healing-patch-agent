"""Operator actions on runs: retry (new linked run) and cancel. Both are idempotent.

Retry is NOT the repair loop: the loop makes up to ``max_attempts`` LLM patch attempts inside
ONE run. An API retry creates a NEW run (``retry_of`` -> previous run, ``retry_root`` -> first
run, ``retry_number`` = position in the chain) that starts again from the failing commit; the
previous run and all its analysis/patch/test records stay unchanged. A run can be retried once
(unique index): repeated or concurrent requests return the same new run. Retry the newest run
of a chain to continue it.

Cancel moves any non-terminal run (including ``VERIFIED`` before its PR is confirmed) to
``CANCELLED``. Running stages notice it at their next checkpoint: the Docker runner kills its
container, the patch/PR stages stop before their next write. Already-created GitHub objects
are never closed or deleted. Cancelling a cancelled run returns it unchanged.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.exceptions import ConflictError, QueueFullError
from app.domain import state_machine
from app.domain.enums import RunStatus
from app.domain.models import NewRun, Run
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import RunRepository
from app.services.run_service import RunService
from app.services.stage_support import finish
from app.workers.queue import JobQueue, RepairJob

logger = logging.getLogger(__name__)

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


@dataclass(frozen=True, slots=True)
class RetryResult:
    run: Run
    created: bool  # False: an earlier identical request already created it


@dataclass(frozen=True, slots=True)
class CancelResult:
    run: Run
    changed: bool  # False: the run was already cancelled


class RunActions:
    def __init__(
        self,
        *,
        settings: Settings,
        database: Database,
        run_service: RunService,
        job_queue: JobQueue,
    ) -> None:
        self._settings = settings
        self._db = database
        self._runs = run_service
        self._queue = job_queue

    # ------------------------------------------------------------------ retry
    def retry(self, run_id: str) -> RetryResult:
        source = self._runs.get_run(run_id)
        existing = self._existing_retry(run_id)
        if existing is not None:
            return RetryResult(existing, created=False)
        if not state_machine.is_retryable(source.status):
            allowed = ", ".join(sorted(s.value for s in state_machine.RETRYABLE_STATUSES))
            raise ConflictError(
                f"run in status {source.status.value} cannot be retried (retryable: {allowed})"
            )
        number = source.retry_number + 1
        if number > self._settings.max_run_retries:
            raise ConflictError(
                f"retry limit reached ({self._settings.max_run_retries} retries per chain)"
            )
        self._validate_source(source)
        new = NewRun(
            repository=source.repository,
            workflow_run_id=source.workflow_run_id,
            workflow_run_attempt=source.workflow_run_attempt,
            workflow_name=source.workflow_name,
            head_branch=source.head_branch,
            head_sha=source.head_sha,
            max_attempts=self._settings.max_repair_attempts,
            llm_provider=self._settings.llm_provider.value,
            llm_model=self._settings.llm_model or None,
            retry_of=source.id,
            retry_root=source.retry_root or source.id,
            retry_number=number,
        )
        try:
            run = self._runs.register_run(new)
        except IntegrityError:
            # Lost the race against an identical concurrent request: return its run.
            existing = self._existing_retry(run_id)
            if existing is None:
                raise
            return RetryResult(existing, created=False)
        try:
            self._queue.enqueue(RepairJob(run.id))
        except QueueFullError:
            finish(self._runs, run.id, RunStatus.FAILED, "queue_full: retry could not be queued")
            raise
        logger.info(
            "run retried",
            extra={"run_id": run.id, "retry_of": source.id, "retry_number": number},
        )
        return RetryResult(run, created=True)

    def _existing_retry(self, run_id: str) -> Run | None:
        with self._db.session() as session:
            return RunRepository(session).get_retry_of(run_id)

    def _validate_source(self, source: Run) -> None:
        """The new run must target the same allowlisted repository, workflow and commit.

        The pipeline's VALIDATING stage re-checks the workflow run on GitHub (still failed,
        same head commit, not re-run) before any analysis starts.
        """
        configured = self._settings.github_repository
        if configured and source.repository.lower() != configured.lower():
            raise ConflictError("run repository is not the configured repository")
        if not source.head_sha or not _SHA_RE.fullmatch(source.head_sha):
            raise ConflictError("run has no valid head commit to retry")
        allowed = self._settings.github_allowed_workflows
        if allowed and source.workflow_name not in allowed:
            raise ConflictError("workflow is not in GITHUB_ALLOWED_WORKFLOWS")

    # ------------------------------------------------------------------ cancel
    def cancel(self, run_id: str, *, reason: str = "cancelled by operator") -> CancelResult:
        run = self._runs.get_run(run_id)
        if run.status is RunStatus.CANCELLED:
            return CancelResult(run, changed=False)
        if not state_machine.is_cancellable(run.status):
            raise ConflictError(
                f"run in status {run.status.value} cannot be cancelled"
                + (" (the pull request stays open on GitHub)" if run.pr_url else "")
            )
        try:
            updated = self._runs.cancel(run_id, reason=reason)
        except ConflictError:
            # Raced with a stage that finished the run (or another cancel): re-evaluate.
            current = self._runs.get_run(run_id)
            if current.status is RunStatus.CANCELLED:
                return CancelResult(current, changed=False)
            raise
        logger.info("run cancelled", extra={"run_id": run_id, "from_status": run.status.value})
        return CancelResult(updated, changed=True)
