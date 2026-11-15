"""Phase 6: pull_request_operations; retry chain columns on runs.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

ENUM = sa.String(32)


def upgrade() -> None:
    # Native ADD COLUMN, NOT batch mode: rebuilding ``runs`` on SQLite (foreign_keys=ON) would
    # cascade-delete attempts and all records that reference runs. The server default stays
    # (SQLite cannot drop it without a rebuild); the application always sets the value.
    op.add_column("runs", sa.Column("retry_root", sa.String(32)))
    op.add_column(
        "runs", sa.Column("retry_number", sa.Integer(), nullable=False, server_default="0")
    )
    # Existing retries (phase 1-5 data): root = the run they retried, number = 1.
    op.execute(
        "UPDATE runs SET retry_root = retry_of, retry_number = 1 "
        "WHERE retry_of IS NOT NULL AND retry_root IS NULL"
    )
    op.create_index(
        "uq_runs_retry_of",
        "runs",
        ["retry_of"],
        unique=True,
        sqlite_where=sa.text("retry_of IS NOT NULL"),
        postgresql_where=sa.text("retry_of IS NOT NULL"),
    )

    op.create_table(
        "pull_request_operations",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(32),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("experiment_id", sa.String(100)),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("state", ENUM, nullable=False),
        sa.Column("branch_name", sa.String(255), nullable=False),
        sa.Column("base_branch", sa.String(255)),
        sa.Column("base_commit_sha", sa.String(64)),
        sa.Column("base_branch_sha", sa.String(64)),
        sa.Column("base_behind_by", sa.Integer()),
        sa.Column("verified_commit_sha", sa.String(40), nullable=False),
        sa.Column("pr_number", sa.Integer()),
        sa.Column("pr_url", sa.String(500)),
        sa.Column("pr_draft", sa.Boolean()),
        sa.Column("pr_state", sa.String(32)),
        sa.Column("model", sa.String(200)),
        sa.Column("executions", sa.Integer(), nullable=False),
        sa.Column("github_api_calls", sa.Integer(), nullable=False),
        sa.Column("github_errors", sa.Integer(), nullable=False),
        sa.Column("github_retries", sa.Integer(), nullable=False),
        sa.Column("push_ms", sa.Integer()),
        sa.Column("pr_ms", sa.Integer()),
        sa.Column("failure_code", sa.String(100)),
        sa.Column("failure_detail", sa.Text()),
        sa.Column("run_cancelled", sa.Boolean(), nullable=False),
        sa.Column("lease_owner", sa.String(64)),
        sa.Column("lease_expires_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("branch_pushed_at", sa.DateTime()),
        sa.Column("pr_created_at", sa.DateTime()),
    )
    op.create_index("ix_pr_ops_state", "pull_request_operations", ["state"])
    op.create_index("ix_pr_ops_experiment", "pull_request_operations", ["experiment_id"])


def downgrade() -> None:
    op.drop_table("pull_request_operations")
    op.drop_index("uq_runs_retry_of", table_name="runs")
    # Native DROP COLUMN (SQLite >= 3.35) for the same reason as above: no table rebuild.
    op.drop_column("runs", "retry_number")
    op.drop_column("runs", "retry_root")
