"""Phase 7A: experiment_runs and benchmark_trials (reproducible benchmark experiments).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

ENUM = sa.String(32)


def upgrade() -> None:
    op.create_table(
        "experiment_runs",
        sa.Column("id", sa.String(100), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("config_sha256", sa.String(64), nullable=False),
        sa.Column("benchmark_name", sa.String(100), nullable=False),
        sa.Column("benchmark_version", sa.String(32), nullable=False),
        sa.Column("benchmark_sha256", sa.String(64), nullable=False),
        sa.Column("git_commit", sa.String(40)),
        sa.Column("git_dirty", sa.Boolean()),
        sa.Column("environment", sa.JSON()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("trials_planned", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_table(
        "benchmark_trials",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "experiment_run_id",
            sa.String(100),
            sa.ForeignKey("experiment_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("case_id", sa.String(64), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("supported", sa.Boolean(), nullable=False),
        sa.Column("model_key", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(200), nullable=False),
        sa.Column("model_digest", sa.String(100)),
        sa.Column("feedback", sa.String(16), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("patch_format", ENUM, nullable=False),
        sa.Column("repetition", sa.Integer(), nullable=False),
        sa.Column("seed", sa.Integer()),
        sa.Column("temperature", sa.Float()),
        sa.Column("status", ENUM, nullable=False),
        sa.Column("skip_reason", sa.String(200)),
        sa.Column("error", sa.Text()),
        sa.Column("run_id", sa.String(32)),
        sa.Column("run_status", sa.String(32)),
        sa.Column("outcome", sa.String(40)),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("attempts_used", sa.Integer()),
        sa.Column("executions", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("llm_memory_bytes", sa.Integer()),
        sa.Column("llm_vram_bytes", sa.Integer()),
        sa.Column("gpu_memory_used_bytes", sa.Integer()),
        sa.Column("gpu_status", sa.String(32)),
    )
    op.create_index("ix_trials_experiment", "benchmark_trials", ["experiment_run_id"])
    op.create_index("ix_trials_status", "benchmark_trials", ["status"])


def downgrade() -> None:
    op.drop_table("benchmark_trials")
    op.drop_table("experiment_runs")
