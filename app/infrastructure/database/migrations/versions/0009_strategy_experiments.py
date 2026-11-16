"""FAZ 7C-0: patch-attempt diagnostics, trial execution log, cgroup test resources.

* ``patch_attempt_diagnostics``: one row per patch attempt with the (redacted, size-limited)
  raw model output, the parsed proposal, hashes, the base file versions and the exact
  feedback / retry notice the model received. Observability only: nothing reads it back
  into the pipeline.
* ``trial_executions``: one row per execution of a benchmark trial (planned position, actual
  sequence, timestamps), so planned and actual order are both archived.
* ``test_records``: cgroup v2 counters read inside the test container (peak memory, CPU time).
* ``benchmark_trials``: ``feedback`` widened to 32 characters (strategy names such as
  ``retry_with_feedback``) and ``planned_position`` added. The table has no child tables, so
  the SQLite batch rebuild cannot cascade-delete anything; existing values are copied as-is.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "patch_attempt_diagnostics",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "patch_record_id",
            sa.String(32),
            sa.ForeignKey("patch_records.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("experiment_id", sa.String(100)),
        sa.Column("attempt_number", sa.Integer()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("diagnostics_version", sa.String(32), nullable=False),
        sa.Column("outcome", sa.String(32), nullable=False),
        sa.Column("rejection_code", sa.String(100)),
        sa.Column("raw_output", sa.Text()),
        sa.Column("raw_output_sha256", sa.String(64)),
        sa.Column("raw_output_chars", sa.Integer()),
        sa.Column("raw_output_truncated", sa.Boolean(), nullable=False),
        sa.Column("raw_outputs_count", sa.Integer(), nullable=False),
        sa.Column("parsed_output", sa.JSON()),
        sa.Column("parsed_output_sha256", sa.String(64)),
        sa.Column("parsed_output_truncated", sa.Boolean(), nullable=False),
        sa.Column("patch_sha256", sa.String(64)),
        sa.Column("base_file_sha256", sa.JSON()),
        sa.Column("model_feedback_kind", sa.String(32), nullable=False),
        sa.Column("model_feedback_version", sa.String(64)),
        sa.Column("model_feedback_text", sa.Text()),
        sa.Column("model_feedback_sha256", sa.String(64)),
        sa.Column("model_feedback_chars", sa.Integer(), nullable=False),
        sa.Column("secrets_redacted", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_patch_diag_run", "patch_attempt_diagnostics", ["run_id"])
    op.create_index("ix_patch_diag_experiment", "patch_attempt_diagnostics", ["experiment_id"])
    op.create_index("ix_patch_diag_record", "patch_attempt_diagnostics", ["patch_record_id"])
    op.create_table(
        "trial_executions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "experiment_run_id",
            sa.String(100),
            sa.ForeignKey("experiment_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("trial_id", sa.String(64), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("planned_position", sa.Integer()),
        sa.Column("session", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("run_id", sa.String(32)),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime()),
    )
    op.create_index("ix_trial_exec_experiment", "trial_executions", ["experiment_run_id"])
    op.add_column("test_records", sa.Column("cgroup_memory_peak_bytes", sa.Integer()))
    op.add_column("test_records", sa.Column("cgroup_cpu_usage_usec", sa.Integer()))
    with op.batch_alter_table("benchmark_trials") as batch:
        batch.alter_column(
            "feedback", existing_type=sa.String(16), type_=sa.String(32), existing_nullable=False
        )
        batch.add_column(sa.Column("planned_position", sa.Integer()))


def downgrade() -> None:
    with op.batch_alter_table("benchmark_trials") as batch:
        batch.drop_column("planned_position")
        batch.alter_column(
            "feedback", existing_type=sa.String(32), type_=sa.String(16), existing_nullable=False
        )
    with op.batch_alter_table("test_records") as batch:
        batch.drop_column("cgroup_cpu_usage_usec")
        batch.drop_column("cgroup_memory_peak_bytes")
    op.drop_table("trial_executions")
    op.drop_table("patch_attempt_diagnostics")
