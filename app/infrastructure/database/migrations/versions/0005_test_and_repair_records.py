"""Phase 5: test_records, repair_outcomes; attempt number and feedback size on patch_records.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

ENUM = sa.String(32)


def upgrade() -> None:
    # SQLite supports ADD COLUMN natively; NOT NULL columns need a server default.
    with op.batch_alter_table("patch_records") as batch:
        batch.add_column(sa.Column("attempt_number", sa.Integer()))
        batch.add_column(
            sa.Column("feedback_chars", sa.Integer(), nullable=False, server_default="0")
        )
    with op.batch_alter_table("patch_records") as batch:
        batch.alter_column("feedback_chars", server_default=None)

    op.create_table(
        "test_records",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("attempt_id", sa.String(32), sa.ForeignKey("attempts.id", ondelete="SET NULL")),
        sa.Column("attempt_number", sa.Integer()),
        sa.Column(
            "patch_record_id",
            sa.String(32),
            sa.ForeignKey("patch_records.id", ondelete="SET NULL"),
        ),
        sa.Column("baseline_record_id", sa.String(32)),
        sa.Column("experiment_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("kind", ENUM, nullable=False),
        sa.Column("status", ENUM, nullable=False),
        sa.Column("verdict", ENUM),
        sa.Column("source_ref", sa.String(64)),
        sa.Column("exit_code", sa.Integer()),
        sa.Column("timed_out", sa.Boolean(), nullable=False),
        sa.Column("collected", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("passed", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("skipped", sa.Integer(), nullable=False),
        sa.Column("xfailed", sa.Integer(), nullable=False),
        sa.Column("xpassed", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("install_status", sa.String(20)),
        sa.Column("install_duration_ms", sa.Integer()),
        sa.Column("install_exit_code", sa.Integer()),
        sa.Column("infra_error_code", sa.String(100)),
        sa.Column("infra_error_detail", sa.Text()),
        sa.Column("runner", sa.String(50)),
        sa.Column("image", sa.String(300)),
        sa.Column("image_id", sa.String(100)),
        sa.Column("image_digest", sa.String(300)),
        sa.Column("python_version", sa.String(50)),
        sa.Column("pytest_version", sa.String(50)),
        sa.Column("install_network", sa.String(100)),
        sa.Column("dependencies_sha256", sa.String(64)),
        sa.Column("dependencies", sa.JSON()),
        sa.Column("limits", sa.JSON()),
        sa.Column("peak_memory_bytes", sa.Integer()),
        sa.Column("max_cpu_percent", sa.Float()),
        sa.Column("failure_categories", sa.JSON()),
        sa.Column("failed_tests", sa.JSON()),
        sa.Column("comparison", sa.JSON()),
        sa.Column("output_tail", sa.Text()),
    )
    op.create_index("ix_test_records_run_id", "test_records", ["run_id"])
    op.create_index("ix_test_experiment", "test_records", ["experiment_id"])
    op.create_index("ix_test_created_at", "test_records", ["created_at"])

    op.create_table(
        "repair_outcomes",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id",
            sa.String(32),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("experiment_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("outcome", ENUM, nullable=False),
        sa.Column("error_category", ENUM),
        sa.Column("provider", sa.String(50)),
        sa.Column("model", sa.String(200)),
        sa.Column("patch_format", ENUM),
        sa.Column("analysis_prompt_version", sa.String(64)),
        sa.Column("patch_prompt_version", sa.String(64)),
        sa.Column("patch_prompt_sha256", sa.String(64)),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("attempts_used", sa.Integer(), nullable=False),
        sa.Column("attempts_to_success", sa.Integer()),
        sa.Column("baseline_status", sa.String(32)),
        sa.Column("baseline_reproduced", sa.Boolean()),
        sa.Column("total_repair_ms", sa.Integer()),
        sa.Column("loop_ms", sa.Integer()),
        sa.Column("total_test_ms", sa.Integer()),
        sa.Column("total_llm_calls", sa.Integer(), nullable=False),
        sa.Column("total_llm_latency_ms", sa.Integer()),
        sa.Column("total_input_tokens", sa.Integer()),
        sa.Column("total_output_tokens", sa.Integer()),
        sa.Column("token_source", sa.String(20), nullable=False),
        sa.Column("final_patch_sha256", sa.String(64)),
        sa.Column("verified_commit_sha", sa.String(40)),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("infra_error_code", sa.String(100)),
        sa.Column("attempt_summaries", sa.JSON()),
    )
    op.create_index("ix_repair_experiment", "repair_outcomes", ["experiment_id"])


def downgrade() -> None:
    op.drop_table("repair_outcomes")
    op.drop_table("test_records")
    with op.batch_alter_table("patch_records") as batch:
        batch.drop_column("feedback_chars")
        batch.drop_column("attempt_number")
