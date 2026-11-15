"""Phase 2: webhook_deliveries table and one original run per workflow run attempt.

Written to be safe on databases created by ``create_all`` in phase 2: the table may already
exist while the index change was never applied (``create_all`` does not alter existing tables).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_UNIQUE = "uq_runs_workflow_run_original"
_OLD = "ix_runs_repo_workflow_run"
_COLUMNS = ["repository", "workflow_run_id", "workflow_run_attempt"]


def _indexes(table: str) -> set[str]:
    return {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table) if i["name"]}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "webhook_deliveries" not in inspector.get_table_names():
        op.create_table(
            "webhook_deliveries",
            sa.Column("delivery_id", sa.String(100), primary_key=True),
            sa.Column("event", sa.String(100), nullable=False),
            sa.Column("action", sa.String(100)),
            sa.Column("outcome", sa.String(32), nullable=False),
            sa.Column("reason", sa.String(500)),
            sa.Column("run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="SET NULL")),
            sa.Column("received_at", sa.DateTime(), nullable=False),
        )
    existing = _indexes("runs")
    if _OLD in existing:
        op.drop_index(_OLD, table_name="runs")
    if _UNIQUE not in existing:
        op.create_index(
            _UNIQUE,
            "runs",
            _COLUMNS,
            unique=True,
            sqlite_where=sa.text("retry_of IS NULL"),
            postgresql_where=sa.text("retry_of IS NULL"),
        )


def downgrade() -> None:
    op.drop_index(_UNIQUE, table_name="runs")
    op.create_index(_OLD, "runs", _COLUMNS)
    op.drop_table("webhook_deliveries")
