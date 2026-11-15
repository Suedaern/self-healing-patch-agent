from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.domain.enums import AttemptOutcome, ErrorType, PatchFormat, RunStatus
from app.domain.models import AttemptUpdate, NewAttempt, NewRun, RunUpdate
from app.infrastructure.database.engine import Database
from app.infrastructure.database.repositories import AttemptRepository, RunRepository

NOW = datetime(2026, 3, 1, 9, 30, tzinfo=UTC)


def test_schema_created_with_expected_tables(database: Database) -> None:
    tables = set(inspect(database.engine).get_table_names())
    assert {"runs", "attempts", "run_status_transitions"} <= tables


def test_sqlite_pragmas_applied(database: Database) -> None:
    with database.engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"


def test_add_and_get_run_roundtrip(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    new = make_new_run(delivery_id="delivery-1")
    with database.session() as s:
        created = RunRepository(s).add(new, run_id="r1", now=NOW)
    with database.session() as s:
        loaded = RunRepository(s).get("r1")
    assert loaded == created
    assert loaded.status is RunStatus.RECEIVED
    assert loaded.created_at == NOW
    assert loaded.created_at.tzinfo is not None  # timezone survives SQLite
    assert loaded.attempts_count == 0


def test_get_missing_returns_none(database: Database) -> None:
    with database.session() as s:
        assert RunRepository(s).get("nope") is None
        assert RunRepository(s).get_by_delivery_id("nope") is None


def test_delivery_id_is_unique(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with database.session() as s:
        RunRepository(s).add(make_new_run(delivery_id="dup"), run_id="r1", now=NOW)
    with pytest.raises(IntegrityError), database.session() as s:
        RunRepository(s).add(make_new_run(delivery_id="dup"), run_id="r2", now=NOW)
    with database.session() as s:
        assert RunRepository(s).get_by_delivery_id("dup") is not None
        assert RunRepository(s).get("r2") is None  # rolled back


def test_naive_datetime_rejected(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with pytest.raises(Exception, match="naive"), database.session() as s:
        RunRepository(s).add(make_new_run(), run_id="r1", now=datetime(2026, 1, 1))  # noqa: DTZ001


def test_list_filters_and_count(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with database.session() as s:
        repo = RunRepository(s)
        for i in range(5):
            repo.add(
                make_new_run(repository="octo/a" if i % 2 else "octo/b"),
                run_id=f"r{i}",
                now=NOW + timedelta(minutes=i),
            )
        repo.compare_and_set_status(
            "r0", expected=RunStatus.RECEIVED, new=RunStatus.FAILED, now=NOW
        )
    with database.session() as s:
        repo = RunRepository(s)
        assert [r.id for r in repo.list_runs()] == ["r4", "r3", "r2", "r1", "r0"]
        assert [r.id for r in repo.list_runs(limit=2, offset=1)] == ["r3", "r2"]
        assert [r.id for r in repo.list_runs(repository="octo/a")] == ["r3", "r1"]
        assert [r.id for r in repo.list_runs(status=RunStatus.FAILED)] == ["r0"]
        assert repo.count() == 5
        assert repo.count(status=RunStatus.RECEIVED) == 4
        assert repo.count(repository="octo/b") == 3
        assert sorted(repo.list_ids_by_status([RunStatus.RECEIVED])) == ["r1", "r2", "r3", "r4"]


def test_find_by_workflow_run(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with database.session() as s:
        repo = RunRepository(s)
        repo.add(make_new_run(workflow_run_id=77), run_id="r1", now=NOW)
        repo.add(make_new_run(workflow_run_id=77, workflow_run_attempt=2), run_id="r2", now=NOW)
    with database.session() as s:
        found = RunRepository(s).find_by_workflow_run("octo/demo", 77, 1)
    assert [r.id for r in found] == ["r1"]


def test_compare_and_set_status(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    later = NOW + timedelta(seconds=5)
    with database.session() as s:
        repo = RunRepository(s)
        repo.add(make_new_run(), run_id="r1", now=NOW)
        ok = repo.compare_and_set_status(
            "r1",
            expected=RunStatus.RECEIVED,
            new=RunStatus.VALIDATING,
            now=later,
            changes=RunUpdate(error_type=ErrorType.SYNTAX_ERROR),
            started_at=later,
        )
        assert ok
        stale = repo.compare_and_set_status(
            "r1", expected=RunStatus.RECEIVED, new=RunStatus.FAILED, now=later
        )
        assert not stale
        run = repo.get("r1")
    assert run is not None
    assert run.status is RunStatus.VALIDATING
    assert run.error_type is ErrorType.SYNTAX_ERROR
    assert run.started_at == later
    assert run.updated_at == later
    assert run.error_analysis is None  # unset fields untouched


def test_transitions_audit_log(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with database.session() as s:
        repo = RunRepository(s)
        repo.add(make_new_run(), run_id="r1", now=NOW)
        repo.add_transition(
            "r1", from_status=None, to_status=RunStatus.RECEIVED, reason=None, now=NOW
        )
        repo.add_transition(
            "r1",
            from_status=RunStatus.RECEIVED,
            to_status=RunStatus.FAILED,
            reason="x",
            now=NOW,
        )
    with database.session() as s:
        transitions = RunRepository(s).list_transitions("r1")
    assert [(t.from_status, t.to_status) for t in transitions] == [
        (None, RunStatus.RECEIVED),
        (RunStatus.RECEIVED, RunStatus.FAILED),
    ]


def test_attempt_lifecycle(database: Database, make_new_run: Callable[..., NewRun]) -> None:
    with database.session() as s:
        RunRepository(s).add(make_new_run(), run_id="r1", now=NOW)
        attempts = AttemptRepository(s)
        a1 = attempts.add(
            NewAttempt(run_id="r1", number=1, patch_format=PatchFormat.BLOCK_REPLACEMENT),
            attempt_id="a1",
            now=NOW,
        )
        assert a1.outcome is AttemptOutcome.PENDING
        updated = attempts.update(
            "a1",
            AttemptUpdate(
                outcome=AttemptOutcome.TESTS_FAILED,
                patch="--- a/x\n+++ b/x\n",
                patch_sha256="f" * 64,
                changed_files=["x.py"],
                proposal={"root_cause": "typo"},
                test_result={"success": False, "failed_tests": ["t::a"]},
                llm_latency_ms=1200,
            ),
            finished_at=NOW + timedelta(seconds=2, milliseconds=500),
        )
        assert updated is not None
        assert updated.duration_ms == 2500
        assert attempts.update("missing", AttemptUpdate()) is None
    with database.session() as s:
        attempts = AttemptRepository(s)
        [loaded] = attempts.list_for_run("r1")
        assert loaded.changed_files == ["x.py"]
        assert loaded.test_result == {"success": False, "failed_tests": ["t::a"]}
        assert attempts.patch_hashes_for_run("r1") == {"f" * 64}
        assert attempts.get("a1") == loaded
        assert attempts.list_pending_ids(["r1"]) == []
        assert attempts.list_pending_ids([]) == []


def test_attempt_number_unique_per_run(
    database: Database, make_new_run: Callable[..., NewRun]
) -> None:
    with database.session() as s:
        RunRepository(s).add(make_new_run(), run_id="r1", now=NOW)
        AttemptRepository(s).add(
            NewAttempt(run_id="r1", number=1, patch_format=PatchFormat.BLOCK_REPLACEMENT),
            attempt_id="a1",
            now=NOW,
        )
    with pytest.raises(IntegrityError), database.session() as s:
        AttemptRepository(s).add(
            NewAttempt(run_id="r1", number=1, patch_format=PatchFormat.UNIFIED_DIFF),
            attempt_id="a2",
            now=NOW,
        )


def test_attempt_requires_existing_run(database: Database) -> None:
    with pytest.raises(IntegrityError), database.session() as s:
        AttemptRepository(s).add(
            NewAttempt(run_id="ghost", number=1, patch_format=PatchFormat.BLOCK_REPLACEMENT),
            attempt_id="a1",
            now=NOW,
        )


def test_ping_and_memory_database() -> None:
    db = Database("sqlite:///:memory:")
    assert db.ping()
    db.dispose()


def test_ping_failure_returns_false(tmp_path: object) -> None:
    db = Database("sqlite:///:memory:")
    db.engine.dispose()

    def broken() -> None:
        raise RuntimeError("down")

    db.engine.connect = broken  # type: ignore[assignment,method-assign]
    assert db.ping() is False
