"""Phase 3: analysis_records; ErrorType TEST_FAILURE renamed to PYTEST_ASSERTION_FAILURE.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-15
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

ENUM = sa.String(32)


def upgrade() -> None:
    if "analysis_records" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "analysis_records",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column(
                "run_id",
                sa.String(32),
                sa.ForeignKey("runs.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "attempt_id", sa.String(32), sa.ForeignKey("attempts.id", ondelete="SET NULL")
            ),
            sa.Column("experiment_id", sa.String(100)),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("outcome", ENUM, nullable=False),
            sa.Column("error_code", sa.String(100)),
            sa.Column("error_detail", sa.Text()),
            sa.Column("provider", sa.String(50)),
            sa.Column("model", sa.String(200)),
            sa.Column("model_config_json", sa.JSON()),
            sa.Column("prompt_version", sa.String(64)),
            sa.Column("prompt_sha256", sa.String(64)),
            sa.Column("input_sha256", sa.String(64)),
            sa.Column("classifier_category", ENUM, nullable=False),
            sa.Column("classifier_ambiguous", sa.Boolean(), nullable=False),
            sa.Column("model_category", ENUM),
            sa.Column("final_category", ENUM),
            sa.Column("findings_count", sa.Integer(), nullable=False),
            sa.Column("schema_valid", sa.Boolean(), nullable=False),
            sa.Column("json_attempts", sa.Integer(), nullable=False),
            sa.Column("is_supported", sa.Boolean()),
            sa.Column("requires_human_review", sa.Boolean()),
            sa.Column("confidence", sa.Float()),
            sa.Column("warnings", sa.JSON()),
            sa.Column("llm_calls", sa.Integer(), nullable=False),
            sa.Column("llm_latency_ms", sa.Integer()),
            sa.Column("input_tokens", sa.Integer()),
            sa.Column("output_tokens", sa.Integer()),
            sa.Column("token_source", sa.String(20), nullable=False),
            sa.Column("estimated_input_tokens", sa.Integer()),
            sa.Column("classification_ms", sa.Integer()),
            sa.Column("context_build_ms", sa.Integer()),
            sa.Column("total_analysis_ms", sa.Integer()),
            sa.Column("context_files", sa.Integer(), nullable=False),
            sa.Column("context_snippets", sa.Integer(), nullable=False),
            sa.Column("context_chars", sa.Integer(), nullable=False),
            sa.Column("context_estimated_tokens", sa.Integer(), nullable=False),
            sa.Column("context_omitted", sa.Integer(), nullable=False),
            sa.Column("log_excerpt_chars", sa.Integer(), nullable=False),
            sa.Column("result", sa.JSON()),
        )
        op.create_index("ix_analysis_records_run_id", "analysis_records", ["run_id"])
        op.create_index("ix_analysis_experiment", "analysis_records", ["experiment_id"])
        op.create_index("ix_analysis_created_at", "analysis_records", ["created_at"])
    op.execute(
        "UPDATE runs SET error_type = 'PYTEST_ASSERTION_FAILURE' WHERE error_type = 'TEST_FAILURE'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE runs SET error_type = 'TEST_FAILURE' WHERE error_type = 'PYTEST_ASSERTION_FAILURE'"
    )
    op.drop_table("analysis_records")
