"""Run lifecycle service: registration, status transitions, attempts and crash recovery.

All status changes go through ``transition``, which enforces the state machine, applies an
optimistic-concurrency check and writes an audit record in the same transaction.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.exceptions import ConcurrentModificationError, ConflictError, NotFoundError
from app.domain import state_machine
from app.domain.enums import AttemptOutcome, PatchFormat, RunStatus
from app.domain.models import (
    Attempt,
    AttemptUpdate,
    NewAttempt,
    NewRun,
    Run,
    RunUpdate,
    StatusTransition,
)
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import (
    AttemptRepository,
    PatchRecordRepository,
    RepairOutcomeRepository,
    RunRepository,
    TestRecordRepository,
)
from app.services.verification import check_outcome_evidence

logger = logging.getLogger(__name__)

Clock = Callable[[], datetime]
IdFactory = Callable[[], str]

INTERRUPTED_REASON = "interrupted: service restarted while the run was in progress"


def utc_now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class RunService:
    def __init__(
        self,
        database: Database,
        *,
        clock: Clock = utc_now,
        id_factory: IdFactory = new_id,
    ) -> None:
        self._db = database
        self._clock = clock
        self._new_id = id_factory

    # ------------------------------------------------------------------ runs
    def register_run(self, new: NewRun) -> Run:
        with self._db.session() as session:
            return self.register_run_in_session(session, new)

    def register_run_in_session(self, session: Session, new: NewRun) -> Run:
        """Create a run inside a caller-owned transaction (e.g. together with the webhook
        delivery record, so both are committed or rolled back atomically)."""
        now = self._clock()
        run_id = self._new_id()
        runs = RunRepository(session)
        run = runs.add(new, run_id=run_id, now=now)
        runs.add_transition(
            run_id, from_status=None, to_status=RunStatus.RECEIVED, reason=None, now=now
        )
        logger.info(
            "run registered",
            extra={
                "run_id": run.id,
                "repository": run.repository,
                "workflow_run_id": run.workflow_run_id,
            },
        )
        return run

    def get_run(self, run_id: str) -> Run:
        with self._db.session() as session:
            run = RunRepository(session).get(run_id)
        if run is None:
            raise NotFoundError(f"run {run_id} not found")
        return run

    def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: RunStatus | None = None,
        repository: str | None = None,
    ) -> tuple[list[Run], int]:
        with self._db.session() as session:
            runs = RunRepository(session)
            items = runs.list_runs(limit=limit, offset=offset, status=status, repository=repository)
            total = runs.count(status=status, repository=repository)
        return items, total

    def list_transitions(self, run_id: str) -> list[StatusTransition]:
        self.get_run(run_id)
        with self._db.session() as session:
            return RunRepository(session).list_transitions(run_id)

    def transition(
        self,
        run_id: str,
        target: RunStatus,
        *,
        reason: str | None = None,
        changes: RunUpdate | None = None,
    ) -> Run:
        """Move a run to ``target``; raises on illegal or concurrent transitions."""
        now = self._clock()
        with self._db.session() as session:
            runs = RunRepository(session)
            current = runs.get(run_id)
            if current is None:
                raise NotFoundError(f"run {run_id} not found")
            state_machine.ensure_transition(current.status, target)

            started_at = (
                now if current.started_at is None and target is not RunStatus.RECEIVED else None
            )
            settled = state_machine.is_terminal(target) or state_machine.is_settled(target)
            finished_at = now if settled else None
            if (
                target in (RunStatus.FAILED, RunStatus.CANCELLED, RunStatus.UNSUPPORTED)
                and reason
                and (changes is None or changes.failure_reason is None)
            ):
                base = changes.model_dump(exclude_unset=True) if changes else {}
                base["failure_reason"] = reason
                changes = RunUpdate(**base)

            if not runs.compare_and_set_status(
                run_id,
                expected=current.status,
                new=target,
                now=now,
                changes=changes,
                started_at=started_at,
                finished_at=finished_at,
            ):
                raise ConcurrentModificationError(
                    f"run {run_id} changed concurrently while moving {current.status} -> {target}"
                )
            runs.add_transition(
                run_id, from_status=current.status, to_status=target, reason=reason, now=now
            )
            updated = runs.get(run_id)
        assert updated is not None  # noqa: S101 - row was just updated in this transaction
        logger.info(
            "run status changed",
            extra={
                "run_id": run_id,
                "from_status": current.status.value,
                "to_status": target.value,
                "reason": reason,
            },
        )
        return updated

    def annotate(self, run_id: str, changes: RunUpdate) -> Run:
        """Record descriptive fields (diagnosis, branch, ...) without a status change."""
        with self._db.session() as session:
            runs = RunRepository(session)
            if not runs.update_details(run_id, changes, now=self._clock()):
                raise NotFoundError(f"run {run_id} not found")
            updated = runs.get(run_id)
        assert updated is not None  # noqa: S101 - updated in this transaction
        return updated

    def cancel(self, run_id: str, *, reason: str = "cancelled by user") -> Run:
        run = self.get_run(run_id)
        if not state_machine.is_cancellable(run.status):
            raise ConflictError(f"run {run_id} in status {run.status} cannot be cancelled")
        return self.transition(run_id, RunStatus.CANCELLED, reason=reason)

    def is_cancelled(self, run_id: str) -> bool:
        """Cheap check the repair loop calls between steps to honour cancellation."""
        return self.get_run(run_id).status is RunStatus.CANCELLED

    # ------------------------------------------------------------------ attempts
    def start_attempt(self, run_id: str, *, patch_format: PatchFormat) -> Attempt:
        """Reserve the next attempt number; refuses once ``max_attempts`` is reached."""
        now = self._clock()
        with self._db.session() as session:
            runs = RunRepository(session)
            run = runs.get(run_id)
            if run is None:
                raise NotFoundError(f"run {run_id} not found")
            if state_machine.is_terminal(run.status):
                raise ConflictError(f"run {run_id} is already finished ({run.status})")
            if run.attempts_count >= run.max_attempts:
                raise ConflictError(
                    f"run {run_id} exhausted its attempt budget ({run.max_attempts})"
                )
            if not runs.increment_attempts(run_id, expected_count=run.attempts_count, now=now):
                raise ConcurrentModificationError(f"attempt counter of run {run_id} changed")
            attempt = AttemptRepository(session).add(
                NewAttempt(run_id=run_id, number=run.attempts_count + 1, patch_format=patch_format),
                attempt_id=self._new_id(),
                now=now,
            )
        logger.info("attempt started", extra={"run_id": run_id, "attempt_number": attempt.number})
        return attempt

    def update_attempt(self, attempt_id: str, changes: AttemptUpdate) -> Attempt:
        with self._db.session() as session:
            attempt = AttemptRepository(session).update(attempt_id, changes)
        if attempt is None:
            raise NotFoundError(f"attempt {attempt_id} not found")
        return attempt

    def finish_attempt(self, attempt_id: str, changes: AttemptUpdate) -> Attempt:
        if changes.outcome is None or changes.outcome is AttemptOutcome.PENDING:
            raise ValueError("finishing an attempt requires a final outcome")
        with self._db.session() as session:
            attempt = AttemptRepository(session).update(
                attempt_id, changes, finished_at=self._clock()
            )
        if attempt is None:
            raise NotFoundError(f"attempt {attempt_id} not found")
        logger.info(
            "attempt finished",
            extra={
                "run_id": attempt.run_id,
                "attempt_number": attempt.number,
                "outcome": attempt.outcome.value,
                "duration_ms": attempt.duration_ms,
            },
        )
        return attempt

    def list_attempts(self, run_id: str) -> list[Attempt]:
        self.get_run(run_id)
        with self._db.session() as session:
            return AttemptRepository(session).list_for_run(run_id)

    def tried_patch_hashes(self, run_id: str) -> set[str]:
        with self._db.session() as session:
            return AttemptRepository(session).patch_hashes_for_run(run_id)

    # ------------------------------------------------------------------ recovery
    def recover_interrupted_runs(self) -> int:
        """Fail runs left non-terminal by a previous process (called once at startup).

        The in-process queue does not survive restarts, so such runs would otherwise stay
        stuck forever. They can be re-triggered explicitly through the retry endpoint.
        """
        now = self._clock()
        # VERIFIED runs are settled: their PR publication is reconciled instead (see
        # PullRequestStage); failing them would discard a verified repair.
        non_terminal = [
            s
            for s in RunStatus
            if not state_machine.is_terminal(s) and not state_machine.is_settled(s)
        ]
        with self._db.session() as session:
            runs = RunRepository(session)
            attempts = AttemptRepository(session)
            run_ids = runs.list_ids_by_status(non_terminal)
            for attempt_id in attempts.list_pending_ids(run_ids):
                attempts.update(
                    attempt_id,
                    AttemptUpdate(outcome=AttemptOutcome.ERROR, error_message=INTERRUPTED_REASON),
                    finished_at=now,
                )
        recovered = 0
        for run_id in run_ids:
            try:
                self.transition(run_id, RunStatus.FAILED, reason=INTERRUPTED_REASON)
                recovered += 1
            except (ConcurrentModificationError, ConflictError):
                logger.warning("could not recover run", extra={"run_id": run_id})
        recovered += self._fail_unproven_verified_runs()
        if recovered:
            logger.warning("recovered interrupted runs", extra={"count": recovered})
        return recovered

    def _fail_unproven_verified_runs(self) -> int:
        """Fail-closed restore (FAZ 8C-1A): a VERIFIED run is kept only if its stored evidence
        still proves the repair (e.g. a crash between the status change and the outcome write
        leaves a VERIFIED run without outcome). Such runs are never published."""
        with self._db.session() as session:
            verified = RunRepository(session).list_ids_by_status([RunStatus.VERIFIED])
        failed = 0
        for run_id in verified:
            with self._db.session() as session:
                run = RunRepository(session).get(run_id)
                outcome = RepairOutcomeRepository(session).get_for_run(run_id)
                patches = PatchRecordRepository(session).list_records(run_id=run_id)
                tests = TestRecordRepository(session).list_records(run_id=run_id)
            if run is None:
                continue
            check = check_outcome_evidence(run, outcome, patches, tests)
            if check.ok:
                continue
            try:
                self.transition(
                    run_id,
                    RunStatus.FAILED,
                    reason=f"verification_evidence_missing: {check.code}: {check.detail}"[:900],
                )
                failed += 1
            except (ConcurrentModificationError, ConflictError):
                logger.warning("could not fail unproven verified run", extra={"run_id": run_id})
        return failed
