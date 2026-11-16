"""FAZ 7B preparation: per-call LLM measurements on benchmark trials.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-16
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Native ADD COLUMN (nullable, no rebuild): existing trials keep every value; old trials
    # simply have no LLM measurements (NULL), which reports show as unavailable.
    op.add_column("benchmark_trials", sa.Column("llm_metrics", sa.JSON()))


def downgrade() -> None:
    op.drop_column("benchmark_trials", "llm_metrics")
