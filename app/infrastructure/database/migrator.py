"""Schema migrations (Alembic), run programmatically at startup or via ``scripts/migrate.py``.

Upgrade strategy, without ever deleting a database:

* versioned database (``alembic_version`` present) -> ``upgrade head``;
* empty database -> ``upgrade head`` from scratch;
* legacy unversioned database created by ``create_all`` in phases 1-3 -> detect the newest
  phase whose schema is *fully* present, ``stamp`` that revision, then ``upgrade head``.
  Migrations 0002+ check for existing objects, so a phase-2 database whose ``runs`` index was
  never updated by ``create_all`` is still repaired correctly.
"""

from __future__ import annotations

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(alembic_config("sqlite://")).get_current_head()
    assert head is not None  # noqa: S101 - migrations ship with the package
    return head


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def detect_legacy_revision(engine: Engine) -> str | None:
    """Revision matching an unversioned ``create_all`` schema, or None for an empty DB."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if "alembic_version" in tables or "runs" not in tables:
        return None
    run_indexes = {i["name"] for i in inspector.get_indexes("runs")}
    revision = "0001"
    if "webhook_deliveries" in tables and "uq_runs_workflow_run_original" in run_indexes:
        revision = "0002"
        if "analysis_records" in tables:
            revision = "0003"
            if "patch_records" in tables:
                revision = "0004"
                patch_columns = {c["name"] for c in inspector.get_columns("patch_records")}
                if "test_records" in tables and "attempt_number" in patch_columns:
                    revision = "0005"
                    if "pull_request_operations" in tables:
                        revision = "0006"
                        if "benchmark_trials" in tables:
                            revision = "0007"
                            trial_columns = {
                                c["name"] for c in inspector.get_columns("benchmark_trials")
                            }
                            if "llm_metrics" in trial_columns:
                                revision = "0008"
                                if (
                                    "patch_attempt_diagnostics" in tables
                                    and "trial_executions" in tables
                                    and "planned_position" in trial_columns
                                ):
                                    revision = "0009"
                                    outcome_columns = {
                                        c["name"] for c in inspector.get_columns("repair_outcomes")
                                    }
                                    if "verification_policy" in outcome_columns:
                                        revision = "0010"
    return revision


def upgrade_database(engine: Engine, revision: str = "head") -> str | None:
    """Bring the schema to ``revision``; returns the resulting revision."""
    config = alembic_config(str(engine.url.render_as_string(hide_password=False)))
    legacy = detect_legacy_revision(engine)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        if legacy is not None:
            logger.warning(
                "unversioned legacy database detected; stamping before upgrade",
                extra={"stamp": legacy},
            )
            command.stamp(config, legacy)
        command.upgrade(config, revision)
    result = current_revision(engine)
    logger.info("database schema up to date", extra={"revision": result})
    return result


def downgrade_database(engine: Engine, revision: str) -> str | None:
    config = alembic_config(str(engine.url.render_as_string(hide_password=False)))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, revision)
    return current_revision(engine)
