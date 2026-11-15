from __future__ import annotations

import threading
from collections.abc import Callable

import pytest

from app.core.exceptions import (
    ConcurrentModificationError,
    ConflictError,
    InvalidStateTransition,
    NotFoundError,
)
from app.domain.enums import AttemptOutcome, ErrorType, PatchFormat, RunStatus
from app.domain.models import AttemptUpdate, NewRun, RunUpdate
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import RunRepository
from app.services.run_service import INTERRUPTED_REASON, RunService

S = RunStatus
SR = PatchFormat.BLOCK_REPLACEMENT


def test_register_run_records_initial_transition(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    assert run.status is S.RECEIVED
    assert run.started_at is None
    [t] = run_service.list_transitions(run.id)
    assert (t.from_status, t.to_status) == (None, S.RECEIVED)


def test_full_successful_lifecycle(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    for status in (S.VALIDATING, S.FETCHING_CONTEXT, S.ANALYZING):
        run = run_service.transition(run.id, status)
    assert run.started_at is not None
    started = run.started_at

    attempt = run_service.start_attempt(run.id, patch_format=SR)
    run = run_service.transition(
        run.id,
        S.PATCH_GENERATED,
        changes=RunUpdate(error_type=ErrorType.SYNTAX_ERROR, error_analysis="missing colon"),
    )
    run = run_service.transition(run.id, S.PATCH_APPLIED)
    run = run_service.transition(run.id, S.TESTING)
    run_service.finish_attempt(attempt.id, AttemptUpdate(outcome=AttemptOutcome.TESTS_PASSED))
    run = run_service.transition(run.id, S.VERIFIED)
    verified_at = run.finished_at
    assert verified_at is not None  # settled: VERIFIED records when the repair was confirmed
    run = run_service.transition(
        run.id,
        S.PR_CREATED,
        changes=RunUpdate(
            pr_url="https://github.com/octo/demo/pull/1", branch_name="self-healing/fix-1"
        ),
    )

    assert run.status is S.PR_CREATED
    assert run.started_at == started
    assert run.finished_at is not None
    assert run.finished_at > started
    assert run.error_type is ErrorType.SYNTAX_ERROR
    assert run.pr_url == "https://github.com/octo/demo/pull/1"
    assert run.attempts_count == 1
    statuses = [t.to_status for t in run_service.list_transitions(run.id)]
    assert statuses == [
        S.RECEIVED,
        S.VALIDATING,
        S.FETCHING_CONTEXT,
        S.ANALYZING,
        S.PATCH_GENERATED,
        S.PATCH_APPLIED,
        S.TESTING,
        S.VERIFIED,
        S.PR_CREATED,
    ]


def test_invalid_transition_rejected_and_not_recorded(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    with pytest.raises(InvalidStateTransition):
        run_service.transition(run.id, S.PR_CREATED)
    assert run_service.get_run(run.id).status is S.RECEIVED
    assert len(run_service.list_transitions(run.id)) == 1


def test_terminal_reason_stored_as_failure_reason(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    run_service.transition(run.id, S.VALIDATING)
    run = run_service.transition(
        run.id,
        S.UNSUPPORTED,
        reason="workflow not in allowlist",
        changes=RunUpdate(error_type=ErrorType.UNKNOWN),
    )
    assert run.failure_reason == "workflow not in allowlist"
    assert run.error_type is ErrorType.UNKNOWN
    assert run.finished_at is not None
    assert run_service.list_transitions(run.id)[-1].reason == "workflow not in allowlist"


def test_explicit_failure_reason_not_overridden(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    run = run_service.transition(
        run.id, S.FAILED, reason="short", changes=RunUpdate(failure_reason="detailed")
    )
    assert run.failure_reason == "detailed"


def test_cancel(run_service: RunService, make_new_run: Callable[..., NewRun]) -> None:
    run = run_service.register_run(make_new_run())
    run_service.transition(run.id, S.VALIDATING)
    cancelled = run_service.cancel(run.id)
    assert cancelled.status is S.CANCELLED
    assert cancelled.failure_reason == "cancelled by user"
    assert run_service.is_cancelled(run.id)
    with pytest.raises(ConflictError):
        run_service.cancel(run.id)


def test_unknown_run_raises_not_found(run_service: RunService) -> None:
    with pytest.raises(NotFoundError):
        run_service.get_run("missing")
    with pytest.raises(NotFoundError):
        run_service.transition("missing", S.VALIDATING)
    with pytest.raises(NotFoundError):
        run_service.list_attempts("missing")
    with pytest.raises(NotFoundError):
        run_service.start_attempt("missing", patch_format=SR)
    with pytest.raises(NotFoundError):
        run_service.update_attempt("missing", AttemptUpdate())
    with pytest.raises(NotFoundError):
        run_service.finish_attempt("missing", AttemptUpdate(outcome=AttemptOutcome.ERROR))


def test_attempt_budget_enforced(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run(max_attempts=3))
    numbers = [run_service.start_attempt(run.id, patch_format=SR).number for _ in range(3)]
    assert numbers == [1, 2, 3]
    with pytest.raises(ConflictError, match="budget"):
        run_service.start_attempt(run.id, patch_format=SR)
    assert run_service.get_run(run.id).attempts_count == 3
    assert [a.number for a in run_service.list_attempts(run.id)] == [1, 2, 3]


def test_no_attempts_on_finished_run(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    run_service.transition(run.id, S.FAILED, reason="x")
    with pytest.raises(ConflictError, match="finished"):
        run_service.start_attempt(run.id, patch_format=SR)


def test_attempt_update_finish_and_patch_hashes(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    attempt = run_service.start_attempt(run.id, patch_format=PatchFormat.UNIFIED_DIFF)
    run_service.update_attempt(attempt.id, AttemptUpdate(patch="diff", patch_sha256="a" * 64))
    with pytest.raises(ValueError, match="final outcome"):
        run_service.finish_attempt(attempt.id, AttemptUpdate(outcome=AttemptOutcome.PENDING))
    done = run_service.finish_attempt(
        attempt.id, AttemptUpdate(outcome=AttemptOutcome.PATCH_REJECTED, validation_errors=["x"])
    )
    assert done.outcome is AttemptOutcome.PATCH_REJECTED
    assert done.patch == "diff"
    assert done.duration_ms is not None
    assert done.duration_ms > 0
    assert run_service.tried_patch_hashes(run.id) == {"a" * 64}


def test_list_runs_with_total(run_service: RunService, make_new_run: Callable[..., NewRun]) -> None:
    for _ in range(3):
        run_service.register_run(make_new_run())
    items, total = run_service.list_runs(limit=2)
    assert total == 3
    assert len(items) == 2


def test_recover_interrupted_runs(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    active = run_service.register_run(make_new_run())
    run_service.transition(active.id, S.VALIDATING)
    attempt = run_service.start_attempt(active.id, patch_format=SR)
    queued = run_service.register_run(make_new_run())
    done = run_service.register_run(make_new_run())
    run_service.transition(done.id, S.FAILED, reason="earlier")

    assert run_service.recover_interrupted_runs() == 2

    for run_id in (active.id, queued.id):
        run = run_service.get_run(run_id)
        assert run.status is S.FAILED
        assert run.failure_reason == INTERRUPTED_REASON
    assert run_service.get_run(done.id).failure_reason == "earlier"
    [recovered_attempt] = run_service.list_attempts(active.id)
    assert recovered_attempt.id == attempt.id
    assert recovered_attempt.outcome is AttemptOutcome.ERROR
    assert run_service.recover_interrupted_runs() == 0


def test_concurrent_modification_detected(
    run_service: RunService,
    make_new_run: Callable[..., NewRun],
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulates another writer changing the status between read and conditional update."""
    run = run_service.register_run(make_new_run())
    original = RunRepository.compare_and_set_status

    def sneaky(self: RunRepository, run_id: str, **kwargs: object) -> bool:
        with database.session() as other:
            original(
                RunRepository(other),
                run_id,
                expected=S.RECEIVED,
                new=S.CANCELLED,
                now=kwargs["now"],  # type: ignore[arg-type]
            )
        return original(self, run_id, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(RunRepository, "compare_and_set_status", sneaky)
    with pytest.raises(ConcurrentModificationError):
        run_service.transition(run.id, S.VALIDATING)
    monkeypatch.undo()
    assert run_service.get_run(run.id).status is S.CANCELLED


def test_parallel_attempt_reservation_never_exceeds_budget(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run(max_attempts=3))
    errors: list[Exception] = []

    def worker() -> None:
        try:
            run_service.start_attempt(run.id, patch_format=SR)
        except (ConflictError, ConcurrentModificationError) as exc:
            errors.append(exc)
        except Exception as exc:  # e.g. sqlite "database is locked" / IntegrityError
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    attempts = run_service.list_attempts(run.id)
    assert len(attempts) <= 3
    assert len({a.number for a in attempts}) == len(attempts)
    assert run_service.get_run(run.id).attempts_count == len(attempts)


def test_annotate_updates_details_without_status_change(
    run_service: RunService, make_new_run: Callable[..., NewRun]
) -> None:
    run = run_service.register_run(make_new_run())
    run_service.transition(run.id, S.VALIDATING)
    annotated = run_service.annotate(
        run.id, RunUpdate(error_type=ErrorType.NAME_ERROR, error_analysis="undefined name")
    )
    assert annotated.status is S.VALIDATING
    assert annotated.error_type is ErrorType.NAME_ERROR
    assert annotated.error_analysis == "undefined name"
    assert len(run_service.list_transitions(run.id)) == 2  # no transition recorded
    with pytest.raises(NotFoundError):
        run_service.annotate("missing", RunUpdate(error_analysis="x"))
