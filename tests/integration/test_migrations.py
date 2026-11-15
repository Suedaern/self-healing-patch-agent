from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.infrastructure.database.engine import Database
from app.infrastructure.database.migrator import (
    current_revision,
    detect_legacy_revision,
    downgrade_database,
    head_revision,
    upgrade_database,
)
from app.infrastructure.database.orm import Base
from app.main import create_app

APP_TABLES = {
    "runs",
    "attempts",
    "run_status_transitions",
    "webhook_deliveries",
    "analysis_records",
    "patch_records",
    "test_records",
    "repair_outcomes",
    "pull_request_operations",
    "experiment_runs",
    "benchmark_trials",
}
T0 = "2026-01-01 00:00:00.000000"


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    database = Database(f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    yield database
    database.dispose()


def _tables(db: Database) -> set[str]:
    return set(sa.inspect(db.engine).get_table_names())


def _indexes(db: Database, table: str) -> set[str | None]:
    return {i["name"] for i in sa.inspect(db.engine).get_indexes(table)}


def _schema_diff(db: Database) -> list[object]:
    with db.engine.connect() as connection:
        return list(
            compare_metadata(
                MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata
            )
        )


def _make_legacy(db: Database, revision: str) -> None:
    """Simulate a database created before Alembic: schema of ``revision`` without version table."""
    upgrade_database(db.engine, revision)
    with db.engine.begin() as connection:
        connection.execute(sa.text("DROP TABLE alembic_version"))


def _insert_run(db: Database, run_id: str, *, error_type: str | None = None) -> None:
    with db.engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO runs (id, repository, workflow_run_id, workflow_run_attempt, status, "
                "error_type, attempts_count, max_attempts, created_at, updated_at) VALUES "
                "(:id, 'octo/demo', 1, 1, 'FAILED', :et, 1, 3, :t, :t)"
            ),
            {"id": run_id, "et": error_type, "t": T0},
        )
        connection.execute(
            sa.text(
                "INSERT INTO attempts (id, run_id, number, patch_format, outcome, started_at) "
                "VALUES (:aid, :rid, 1, 'search_replace', 'ERROR', :t)"
            ),
            {"aid": f"a-{run_id}", "rid": run_id, "t": T0},
        )


# ------------------------------------------------------------------ fresh database
def test_empty_database_upgrades_to_head_matching_models(db: Database) -> None:
    assert detect_legacy_revision(db.engine) is None
    assert upgrade_database(db.engine) == head_revision() == "0007"
    assert _tables(db) >= APP_TABLES
    assert _schema_diff(db) == []  # migrations and ORM models describe the same schema


def test_upgrade_is_idempotent(db: Database) -> None:
    upgrade_database(db.engine)
    assert upgrade_database(db.engine) == "0007"


def test_downgrade_to_base_and_back(db: Database) -> None:
    upgrade_database(db.engine)
    assert downgrade_database(db.engine, "base") is None
    assert not (APP_TABLES & _tables(db))
    assert upgrade_database(db.engine) == "0007"
    assert _schema_diff(db) == []


def test_step_by_step_downgrade_reverses_data_migrations(db: Database) -> None:
    upgrade_database(db.engine, "0003")
    _insert_run(db, "r1", error_type="PYTEST_ASSERTION_FAILURE")
    upgrade_database(db.engine)
    with db.engine.connect() as connection:
        assert (
            connection.execute(sa.text("SELECT patch_format FROM attempts")).scalar()
            == "block_replacement"
        )
    downgrade_database(db.engine, "0003")
    assert "patch_records" not in _tables(db)
    with db.engine.connect() as connection:
        assert (
            connection.execute(sa.text("SELECT patch_format FROM attempts")).scalar()
            == "search_replace"
        )
    downgrade_database(db.engine, "0002")
    with db.engine.connect() as connection:
        assert connection.execute(sa.text("SELECT error_type FROM runs")).scalar() == "TEST_FAILURE"


# ------------------------------------------------------------------ legacy (create_all) databases
def test_phase1_legacy_database_upgraded_without_data_loss(db: Database) -> None:
    _make_legacy(db, "0001")
    _insert_run(db, "legacy-run", error_type="TEST_FAILURE")
    assert detect_legacy_revision(db.engine) == "0001"

    assert upgrade_database(db.engine) == "0007"

    with db.engine.connect() as connection:
        row = connection.execute(sa.text("SELECT id, error_type FROM runs")).one()
        attempt_format = connection.execute(sa.text("SELECT patch_format FROM attempts")).scalar()
    assert row == ("legacy-run", "PYTEST_ASSERTION_FAILURE")  # data kept and converted
    assert attempt_format == "block_replacement"
    indexes = _indexes(db, "runs")
    assert "uq_runs_workflow_run_original" in indexes
    assert "ix_runs_repo_workflow_run" not in indexes
    assert _schema_diff(db) == []


def test_phase2_create_all_database_with_stale_index_is_repaired(db: Database) -> None:
    """Phase-2 app on a phase-1 DB: create_all added webhook_deliveries but never changed the
    runs index. Detection must not trust the table alone."""
    _make_legacy(db, "0001")
    # Exactly what create_all did: create the missing table, leave existing tables alone.
    Base.metadata.tables["webhook_deliveries"].create(db.engine)
    with db.engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO webhook_deliveries VALUES ('d1', 'workflow_run', 'completed', "
                "'IGNORED', NULL, NULL, :t)"
            ),
            {"t": T0},
        )
    assert detect_legacy_revision(db.engine) == "0001"
    upgrade_database(db.engine)
    assert "uq_runs_workflow_run_original" in _indexes(db, "runs")
    with db.engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM webhook_deliveries")).scalar() == 1
    assert _schema_diff(db) == []


def test_phase3_legacy_database_detected(db: Database) -> None:
    _make_legacy(db, "0003")
    assert detect_legacy_revision(db.engine) == "0003"
    upgrade_database(db.engine)
    assert current_revision(db.engine) == "0007"
    assert "patch_records" in _tables(db)


def test_create_all_database_matches_head(db: Database) -> None:
    """A database created by today's models (as the test fixtures do) is schema-identical."""
    Base.metadata.create_all(db.engine)
    upgrade_database(db.engine)  # stamped as 0007 (all tables present), nothing to do
    assert current_revision(db.engine) == "0007"
    assert _schema_diff(db) == []


def test_app_startup_migrates_legacy_database_and_keeps_rows(
    tmp_path: Path, settings: Settings
) -> None:
    db_url = f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    legacy = Database(db_url)
    _make_legacy(legacy, "0002")
    _insert_run(legacy, "keep-me")
    legacy.dispose()

    app = create_app(settings.model_copy(update={"database_url": db_url}))
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200
        run = app.state.run_service.get_run("keep-me")
    assert run.id == "keep-me"
    check = Database(db_url)
    assert current_revision(check.engine) == "0007"
    check.dispose()


def test_migrate_script(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from scripts.migrate import main

    url = f"sqlite:///{(tmp_path / 's.db').as_posix()}"
    assert main(["head"]) == 0
    assert main(["upgrade", "--database-url", url]) == 0
    assert main(["current", "--database-url", url]) == 0
    assert main(["downgrade", "0003", "--database-url", url]) == 0
    out = capsys.readouterr().out.split()
    assert out == ["0007", "0007", "0007", "0003"]
    with pytest.raises(SystemExit):
        main(["downgrade", "--database-url", url])


def test_phase6_migration_keeps_child_rows_and_marks_existing_retries(db: Database) -> None:
    """0006 must not rebuild ``runs`` (SQLite cascade would delete attempts)."""
    upgrade_database(db.engine, "0005")
    _insert_run(db, "orig")
    with db.engine.begin() as connection:
        connection.execute(
            sa.text(
                "INSERT INTO runs (id, repository, workflow_run_id, workflow_run_attempt, status, "
                "attempts_count, max_attempts, retry_of, created_at, updated_at) VALUES "
                "('retry1', 'octo/demo', 1, 1, 'FAILED', 0, 3, 'orig', :t, :t)"
            ),
            {"t": T0},
        )
    upgrade_database(db.engine)
    with db.engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM attempts")).scalar() == 1
        rows = dict(connection.execute(sa.text("SELECT id, retry_number FROM runs")).tuples().all())
        root = connection.execute(
            sa.text("SELECT retry_root FROM runs WHERE id = 'retry1'")
        ).scalar()
    assert rows == {"orig": 0, "retry1": 1}
    assert root == "orig"
    downgrade_database(db.engine, "0005")
    with db.engine.connect() as connection:
        assert connection.execute(sa.text("SELECT count(*) FROM attempts")).scalar() == 1
    assert "pull_request_operations" not in _tables(db)
