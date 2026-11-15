"""Phase 1 schema: runs, attempts, run_status_transitions.

Revision ID: 0001
Revises:
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

ENUM = sa.String(32)  # enums are stored as validated strings (native_enum=False)


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("repository", sa.String(200), nullable=False),
        sa.Column("workflow_run_id", sa.Integer(), nullable=False),
        sa.Column("workflow_run_attempt", sa.Integer(), nullable=False),
        sa.Column("workflow_name", sa.String(200)),
        sa.Column("head_branch", sa.String(255)),
        sa.Column("head_sha", sa.String(64)),
        sa.Column("delivery_id", sa.String(100), unique=True),
        sa.Column("status", ENUM, nullable=False),
        sa.Column("error_type", ENUM),
        sa.Column("error_analysis", sa.Text()),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("attempts_count", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("llm_provider", sa.String(50)),
        sa.Column("llm_model", sa.String(200)),
        sa.Column("branch_name", sa.String(255)),
        sa.Column("pr_url", sa.String(500)),
        sa.Column("retry_of", sa.String(32), sa.ForeignKey("runs.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index(
        "ix_runs_repo_workflow_run",
        "runs",
        ["repository", "workflow_run_id", "workflow_run_attempt"],
    )
    op.create_index("ix_runs_status", "runs", ["status"])
    op.create_index("ix_runs_created_at", "runs", ["created_at"])

    op.create_table(
        "attempts",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("patch_format", ENUM, nullable=False),
        sa.Column("outcome", ENUM, nullable=False),
        sa.Column("patch", sa.Text()),
        sa.Column("patch_sha256", sa.String(64)),
        sa.Column("changed_files", sa.JSON()),
        sa.Column("proposal", sa.JSON()),
        sa.Column("validation_errors", sa.JSON()),
        sa.Column("test_result", sa.JSON()),
        sa.Column("error_message", sa.Text()),
        sa.Column("llm_latency_ms", sa.Integer()),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("duration_ms", sa.Integer()),
        sa.UniqueConstraint("run_id", "number", name="uq_attempts_run_number"),
    )
    op.create_index("ix_attempts_run_id", "attempts", ["run_id"])

    op.create_table(
        "run_status_transitions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("from_status", ENUM),
        sa.Column("to_status", ENUM, nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_run_status_transitions_run_id", "run_status_transitions", ["run_id"])


def downgrade() -> None:
    op.drop_table("run_status_transitions")
    op.drop_table("attempts")
    op.drop_table("runs")
