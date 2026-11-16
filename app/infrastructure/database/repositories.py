"""Repository layer: the only code that translates between ORM records and domain models.

Repositories operate on a caller-provided ``Session`` and never commit; the unit of work
(``Database.session()``) owns transaction boundaries.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.domain.enums import AttemptOutcome, DeliveryOutcome, PullRequestState, RunStatus
from app.domain.models import (
    AnalysisRecord,
    Attempt,
    AttemptUpdate,
    BenchmarkTrial,
    ExperimentRun,
    NewAttempt,
    NewRun,
    PatchAttemptDiagnostic,
    PatchRecord,
    PullRequestOperation,
    RepairOutcome,
    Run,
    RunUpdate,
    StatusTransition,
    TestRecord,
    TrialExecution,
    WebhookDelivery,
)
from app.infrastructure.database.orm import (
    AnalysisRecordRow,
    AttemptRecord,
    BenchmarkTrialRow,
    ExperimentRunRow,
    PatchAttemptDiagnosticRow,
    PatchRecordRow,
    PullRequestOperationRow,
    RepairOutcomeRow,
    RunRecord,
    StatusTransitionRecord,
    TestRecordRow,
    TrialExecutionRow,
    WebhookDeliveryRecord,
)


class RunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, new: NewRun, *, run_id: str, now: datetime) -> Run:
        record = RunRecord(
            id=run_id,
            status=RunStatus.RECEIVED,
            attempts_count=0,
            created_at=now,
            updated_at=now,
            **new.model_dump(),
        )
        self._session.add(record)
        self._session.flush()
        return Run.model_validate(record)

    def get(self, run_id: str) -> Run | None:
        record = self._session.get(RunRecord, run_id)
        return Run.model_validate(record) if record else None

    def get_retry_of(self, run_id: str) -> Run | None:
        """The run created by retrying ``run_id`` (at most one: unique index)."""
        record = self._session.scalar(select(RunRecord).where(RunRecord.retry_of == run_id))
        return Run.model_validate(record) if record else None

    def list_all(self) -> list[Run]:
        stmt = select(RunRecord).order_by(RunRecord.created_at, RunRecord.id)
        return [Run.model_validate(r) for r in self._session.scalars(stmt)]

    def get_by_delivery_id(self, delivery_id: str) -> Run | None:
        record = self._session.scalar(select(RunRecord).where(RunRecord.delivery_id == delivery_id))
        return Run.model_validate(record) if record else None

    def find_by_workflow_run(
        self, repository: str, workflow_run_id: int, workflow_run_attempt: int
    ) -> list[Run]:
        stmt = (
            select(RunRecord)
            .where(
                RunRecord.repository == repository,
                RunRecord.workflow_run_id == workflow_run_id,
                RunRecord.workflow_run_attempt == workflow_run_attempt,
            )
            .order_by(RunRecord.created_at)
        )
        return [Run.model_validate(r) for r in self._session.scalars(stmt)]

    def list_runs(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: RunStatus | None = None,
        repository: str | None = None,
    ) -> list[Run]:
        stmt = select(RunRecord).order_by(RunRecord.created_at.desc(), RunRecord.id)
        if status is not None:
            stmt = stmt.where(RunRecord.status == status)
        if repository is not None:
            stmt = stmt.where(RunRecord.repository == repository)
        stmt = stmt.limit(limit).offset(offset)
        return [Run.model_validate(r) for r in self._session.scalars(stmt)]

    def count(self, *, status: RunStatus | None = None, repository: str | None = None) -> int:
        stmt = select(func.count()).select_from(RunRecord)
        if status is not None:
            stmt = stmt.where(RunRecord.status == status)
        if repository is not None:
            stmt = stmt.where(RunRecord.repository == repository)
        return int(self._session.scalar(stmt) or 0)

    def list_ids_by_status(self, statuses: Collection[RunStatus]) -> list[str]:
        stmt = select(RunRecord.id).where(RunRecord.status.in_(list(statuses)))
        return list(self._session.scalars(stmt))

    def compare_and_set_status(
        self,
        run_id: str,
        *,
        expected: RunStatus,
        new: RunStatus,
        now: datetime,
        changes: RunUpdate | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> bool:
        """Atomically move ``expected -> new``. Returns False if the status changed meanwhile.

        A conditional UPDATE gives optimistic concurrency control without row locks, which
        SQLite does not support.
        """
        values: dict[str, object] = {"status": new, "updated_at": now}
        if changes is not None:
            values.update(changes.model_dump(exclude_unset=True))
        if started_at is not None:
            values["started_at"] = started_at
        if finished_at is not None:
            values["finished_at"] = finished_at
        result = self._session.execute(
            update(RunRecord)
            .where(RunRecord.id == run_id, RunRecord.status == expected)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()
        return bool(getattr(result, "rowcount", 0) == 1)

    def update_details(self, run_id: str, changes: RunUpdate, *, now: datetime) -> bool:
        """Update descriptive fields only (never status / lifecycle fields)."""
        values: dict[str, object] = {**changes.model_dump(exclude_unset=True), "updated_at": now}
        result = self._session.execute(
            update(RunRecord)
            .where(RunRecord.id == run_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()
        return bool(getattr(result, "rowcount", 0) == 1)

    def increment_attempts(self, run_id: str, *, expected_count: int, now: datetime) -> bool:
        result = self._session.execute(
            update(RunRecord)
            .where(RunRecord.id == run_id, RunRecord.attempts_count == expected_count)
            .values(attempts_count=expected_count + 1, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()
        return bool(getattr(result, "rowcount", 0) == 1)

    def add_transition(
        self,
        run_id: str,
        *,
        from_status: RunStatus | None,
        to_status: RunStatus,
        reason: str | None,
        now: datetime,
    ) -> StatusTransition:
        record = StatusTransitionRecord(
            run_id=run_id,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            created_at=now,
        )
        self._session.add(record)
        self._session.flush()
        return StatusTransition.model_validate(record)

    def list_transitions(self, run_id: str) -> list[StatusTransition]:
        stmt = (
            select(StatusTransitionRecord)
            .where(StatusTransitionRecord.run_id == run_id)
            .order_by(StatusTransitionRecord.id)
        )
        return [StatusTransition.model_validate(r) for r in self._session.scalars(stmt)]


class AttemptRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, new: NewAttempt, *, attempt_id: str, now: datetime) -> Attempt:
        record = AttemptRecord(
            id=attempt_id,
            outcome=AttemptOutcome.PENDING,
            started_at=now,
            **new.model_dump(),
        )
        self._session.add(record)
        self._session.flush()
        return Attempt.model_validate(record)

    def get(self, attempt_id: str) -> Attempt | None:
        record = self._session.get(AttemptRecord, attempt_id)
        return Attempt.model_validate(record) if record else None

    def list_for_run(self, run_id: str) -> list[Attempt]:
        stmt = (
            select(AttemptRecord)
            .where(AttemptRecord.run_id == run_id)
            .order_by(AttemptRecord.number)
        )
        return [Attempt.model_validate(r) for r in self._session.scalars(stmt)]

    def update(
        self, attempt_id: str, changes: AttemptUpdate, *, finished_at: datetime | None = None
    ) -> Attempt | None:
        record = self._session.get(AttemptRecord, attempt_id)
        if record is None:
            return None
        for key, value in changes.model_dump(exclude_unset=True).items():
            setattr(record, key, value)
        if finished_at is not None:
            record.finished_at = finished_at
            record.duration_ms = max(
                0, int((finished_at - record.started_at).total_seconds() * 1000)
            )
        self._session.flush()
        return Attempt.model_validate(record)

    def list_pending_ids(self, run_ids: Collection[str]) -> list[str]:
        if not run_ids:
            return []
        stmt = select(AttemptRecord.id).where(
            AttemptRecord.run_id.in_(list(run_ids)),
            AttemptRecord.outcome == AttemptOutcome.PENDING,
        )
        return list(self._session.scalars(stmt))

    def patch_hashes_for_run(self, run_id: str) -> set[str]:
        stmt = select(AttemptRecord.patch_sha256).where(
            AttemptRecord.run_id == run_id, AttemptRecord.patch_sha256.is_not(None)
        )
        return {h for h in self._session.scalars(stmt) if h}


class WebhookDeliveryRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        *,
        delivery_id: str,
        event: str,
        action: str | None,
        outcome: DeliveryOutcome,
        reason: str | None,
        now: datetime,
        run_id: str | None = None,
    ) -> WebhookDelivery:
        """Insert a delivery; raises ``IntegrityError`` on flush if the id already exists."""
        record = WebhookDeliveryRecord(
            delivery_id=delivery_id,
            event=event,
            action=action,
            outcome=outcome,
            reason=reason,
            run_id=run_id,
            received_at=now,
        )
        self._session.add(record)
        self._session.flush()
        return WebhookDelivery.model_validate(record)

    def get(self, delivery_id: str) -> WebhookDelivery | None:
        record = self._session.get(WebhookDeliveryRecord, delivery_id)
        return WebhookDelivery.model_validate(record) if record else None

    def set_outcome(
        self,
        delivery_id: str,
        *,
        outcome: DeliveryOutcome,
        reason: str | None = None,
        run_id: str | None = None,
    ) -> None:
        record = self._session.get(WebhookDeliveryRecord, delivery_id)
        if record is None:
            return
        record.outcome = outcome
        record.reason = reason
        if run_id is not None:
            record.run_id = run_id
        self._session.flush()


class AnalysisRecordRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: AnalysisRecord) -> AnalysisRecord:
        row = AnalysisRecordRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return AnalysisRecord.model_validate(row)

    def list_records(
        self, *, run_id: str | None = None, experiment_id: str | None = None
    ) -> list[AnalysisRecord]:
        stmt = select(AnalysisRecordRow).order_by(
            AnalysisRecordRow.created_at, AnalysisRecordRow.id
        )
        if run_id is not None:
            stmt = stmt.where(AnalysisRecordRow.run_id == run_id)
        if experiment_id is not None:
            stmt = stmt.where(AnalysisRecordRow.experiment_id == experiment_id)
        return [AnalysisRecord.model_validate(r) for r in self._session.scalars(stmt)]


class PatchRecordRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: PatchRecord) -> PatchRecord:
        row = PatchRecordRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return PatchRecord.model_validate(row)

    def list_records(
        self, *, run_id: str | None = None, experiment_id: str | None = None
    ) -> list[PatchRecord]:
        stmt = select(PatchRecordRow).order_by(PatchRecordRow.created_at, PatchRecordRow.id)
        if run_id is not None:
            stmt = stmt.where(PatchRecordRow.run_id == run_id)
        if experiment_id is not None:
            stmt = stmt.where(PatchRecordRow.experiment_id == experiment_id)
        return [PatchRecord.model_validate(r) for r in self._session.scalars(stmt)]


class TestRecordRepository:
    __test__ = False

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: TestRecord) -> TestRecord:
        row = TestRecordRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return TestRecord.model_validate(row)

    def list_records(
        self, *, run_id: str | None = None, experiment_id: str | None = None
    ) -> list[TestRecord]:
        stmt = select(TestRecordRow).order_by(TestRecordRow.created_at, TestRecordRow.id)
        if run_id is not None:
            stmt = stmt.where(TestRecordRow.run_id == run_id)
        if experiment_id is not None:
            stmt = stmt.where(TestRecordRow.experiment_id == experiment_id)
        return [TestRecord.model_validate(r) for r in self._session.scalars(stmt)]


class RepairOutcomeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: RepairOutcome) -> RepairOutcome:
        row = RepairOutcomeRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return RepairOutcome.model_validate(row)

    def get_for_run(self, run_id: str) -> RepairOutcome | None:
        row = self._session.scalar(
            select(RepairOutcomeRow).where(RepairOutcomeRow.run_id == run_id)
        )
        return RepairOutcome.model_validate(row) if row else None

    def list_records(self, *, experiment_id: str | None = None) -> list[RepairOutcome]:
        stmt = select(RepairOutcomeRow).order_by(RepairOutcomeRow.created_at, RepairOutcomeRow.id)
        if experiment_id is not None:
            stmt = stmt.where(RepairOutcomeRow.experiment_id == experiment_id)
        return [RepairOutcome.model_validate(r) for r in self._session.scalars(stmt)]


class PullRequestOperationRepository:
    """Lease-guarded access to ``pull_request_operations``.

    Only the lease holder may change an operation; a lease is claimed with a conditional UPDATE
    (works on SQLite without row locks), so two workers never publish the same run at once.
    """

    FINAL = (PullRequestState.PR_CREATED, PullRequestState.FAILED, PullRequestState.CANCELLED)

    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: PullRequestOperation) -> PullRequestOperation:
        row = PullRequestOperationRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return PullRequestOperation.model_validate(row)

    def get_for_run(self, run_id: str) -> PullRequestOperation | None:
        row = self._session.scalar(
            select(PullRequestOperationRow).where(PullRequestOperationRow.run_id == run_id)
        )
        return PullRequestOperation.model_validate(row) if row else None

    def claim(self, run_id: str, *, owner: str, now: datetime, until: datetime) -> bool:
        """Take the lease if the operation is unfinished and not leased by a live worker."""
        result = self._session.execute(
            update(PullRequestOperationRow)
            .where(
                PullRequestOperationRow.run_id == run_id,
                PullRequestOperationRow.state.not_in(self.FINAL),
                (PullRequestOperationRow.lease_owner.is_(None))
                | (PullRequestOperationRow.lease_expires_at < now)
                | (PullRequestOperationRow.lease_owner == owner),
            )
            .values(
                lease_owner=owner,
                lease_expires_at=until,
                executions=PullRequestOperationRow.executions + 1,
                updated_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()
        return bool(getattr(result, "rowcount", 0) == 1)

    def update(self, run_id: str, *, owner: str, now: datetime, **values: object) -> bool:
        """Change fields while holding the lease; False if the lease was lost."""
        result = self._session.execute(
            update(PullRequestOperationRow)
            .where(
                PullRequestOperationRow.run_id == run_id,
                PullRequestOperationRow.lease_owner == owner,
            )
            .values(**values, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()
        return bool(getattr(result, "rowcount", 0) == 1)

    def list_records(self, *, experiment_id: str | None = None) -> list[PullRequestOperation]:
        stmt = select(PullRequestOperationRow).order_by(
            PullRequestOperationRow.created_at, PullRequestOperationRow.id
        )
        if experiment_id is not None:
            stmt = stmt.where(PullRequestOperationRow.experiment_id == experiment_id)
        return [PullRequestOperation.model_validate(r) for r in self._session.scalars(stmt)]


class ExperimentRunRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: ExperimentRun) -> ExperimentRun:
        row = ExperimentRunRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return ExperimentRun.model_validate(row)

    def get(self, experiment_run_id: str) -> ExperimentRun | None:
        row = self._session.get(ExperimentRunRow, experiment_run_id)
        return ExperimentRun.model_validate(row) if row else None

    def update(self, experiment_run_id: str, **values: object) -> None:
        self._session.execute(
            update(ExperimentRunRow)
            .where(ExperimentRunRow.id == experiment_run_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()


class BenchmarkTrialRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_missing(self, trials: list[BenchmarkTrial]) -> int:
        """Insert planned trials that are not recorded yet; existing ones keep their state."""
        existing = set(
            self._session.scalars(
                select(BenchmarkTrialRow.id).where(BenchmarkTrialRow.id.in_([t.id for t in trials]))
            )
        )
        new = [BenchmarkTrialRow(**t.model_dump()) for t in trials if t.id not in existing]
        self._session.add_all(new)
        self._session.flush()
        return len(new)

    def get(self, trial_id: str) -> BenchmarkTrial | None:
        row = self._session.get(BenchmarkTrialRow, trial_id)
        return BenchmarkTrial.model_validate(row) if row else None

    def update(self, trial_id: str, **values: object) -> None:
        self._session.execute(
            update(BenchmarkTrialRow)
            .where(BenchmarkTrialRow.id == trial_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()

    def list_for_experiment(self, experiment_run_id: str) -> list[BenchmarkTrial]:
        stmt = (
            select(BenchmarkTrialRow)
            .where(BenchmarkTrialRow.experiment_run_id == experiment_run_id)
            .order_by(
                BenchmarkTrialRow.model_key,
                BenchmarkTrialRow.feedback,
                BenchmarkTrialRow.patch_format,
                BenchmarkTrialRow.repetition,
                BenchmarkTrialRow.case_id,
            )
        )
        return [BenchmarkTrial.model_validate(r) for r in self._session.scalars(stmt)]


class PatchAttemptDiagnosticRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: PatchAttemptDiagnostic) -> PatchAttemptDiagnostic:
        row = PatchAttemptDiagnosticRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return PatchAttemptDiagnostic.model_validate(row)

    def list_records(
        self, *, experiment_id: str | None = None, run_id: str | None = None
    ) -> list[PatchAttemptDiagnostic]:
        stmt = select(PatchAttemptDiagnosticRow).order_by(
            PatchAttemptDiagnosticRow.created_at, PatchAttemptDiagnosticRow.id
        )
        if experiment_id is not None:
            stmt = stmt.where(PatchAttemptDiagnosticRow.experiment_id == experiment_id)
        if run_id is not None:
            stmt = stmt.where(PatchAttemptDiagnosticRow.run_id == run_id)
        return [PatchAttemptDiagnostic.model_validate(r) for r in self._session.scalars(stmt)]


class TrialExecutionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, record: TrialExecution) -> TrialExecution:
        row = TrialExecutionRow(**record.model_dump())
        self._session.add(row)
        self._session.flush()
        return TrialExecution.model_validate(row)

    def next_sequence(self, experiment_run_id: str) -> int:
        current = self._session.scalar(
            select(func.max(TrialExecutionRow.sequence)).where(
                TrialExecutionRow.experiment_run_id == experiment_run_id
            )
        )
        return int(current or 0) + 1

    def finish(self, execution_id: str, **values: object) -> None:
        self._session.execute(
            update(TrialExecutionRow)
            .where(TrialExecutionRow.id == execution_id)
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        self._session.expire_all()

    def list_for_experiment(self, experiment_run_id: str) -> list[TrialExecution]:
        stmt = (
            select(TrialExecutionRow)
            .where(TrialExecutionRow.experiment_run_id == experiment_run_id)
            .order_by(TrialExecutionRow.sequence)
        )
        return [TrialExecution.model_validate(r) for r in self._session.scalars(stmt)]
