"""Phase 4: patch_records; PatchFormat search_replace renamed to block_replacement.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

ENUM = sa.String(32)


def upgrade() -> None:
    op.create_table(
        "patch_records",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "run_id", sa.String(32), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("attempt_id", sa.String(32), sa.ForeignKey("attempts.id", ondelete="SET NULL")),
        sa.Column(
            "analysis_record_id",
            sa.String(32),
            sa.ForeignKey("analysis_records.id", ondelete="SET NULL"),
        ),
        sa.Column("experiment_id", sa.String(100)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("patch_format", ENUM, nullable=False),
        sa.Column("outcome", ENUM, nullable=False),
        sa.Column("rejection_code", sa.String(100)),
        sa.Column("rejection_detail", sa.Text()),
        sa.Column("provider", sa.String(50)),
        sa.Column("model", sa.String(200)),
        sa.Column("model_config_json", sa.JSON()),
        sa.Column("prompt_version", sa.String(64)),
        sa.Column("prompt_sha256", sa.String(64)),
        sa.Column("input_sha256", sa.String(64)),
        sa.Column("base_commit_sha", sa.String(40)),
        sa.Column("branch_name", sa.String(255)),
        sa.Column("result_commit_sha", sa.String(40)),
        sa.Column("schema_valid", sa.Boolean(), nullable=False),
        sa.Column("security_valid", sa.Boolean()),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("declined", sa.Boolean(), nullable=False),
        sa.Column("json_attempts", sa.Integer(), nullable=False),
        sa.Column("llm_calls", sa.Integer(), nullable=False),
        sa.Column("llm_latency_ms", sa.Integer()),
        sa.Column("input_tokens", sa.Integer()),
        sa.Column("output_tokens", sa.Integer()),
        sa.Column("token_source", sa.String(20), nullable=False),
        sa.Column("estimated_input_tokens", sa.Integer()),
        sa.Column("generation_ms", sa.Integer()),
        sa.Column("validation_ms", sa.Integer()),
        sa.Column("workspace_ms", sa.Integer()),
        sa.Column("apply_ms", sa.Integer()),
        sa.Column("total_ms", sa.Integer()),
        sa.Column("files_shown", sa.Integer(), nullable=False),
        sa.Column("files_changed", sa.Integer()),
        sa.Column("lines_added", sa.Integer()),
        sa.Column("lines_removed", sa.Integer()),
        sa.Column("patch_bytes", sa.Integer()),
        sa.Column("patch_sha256", sa.String(64)),
        sa.Column("proposal", sa.JSON()),
    )
    op.create_index("ix_patch_records_run_id", "patch_records", ["run_id"])
    op.create_index("ix_patch_experiment", "patch_records", ["experiment_id"])
    op.create_index("ix_patch_created_at", "patch_records", ["created_at"])
    op.execute(
        "UPDATE attempts SET patch_format = 'block_replacement' "
        "WHERE patch_format = 'search_replace'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE attempts SET patch_format = 'search_replace' "
        "WHERE patch_format = 'block_replacement'"
    )
    op.drop_table("patch_records")
