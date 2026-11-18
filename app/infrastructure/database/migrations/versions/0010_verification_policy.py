"""FAZ 8C-1A: verification policy and evidence on repair outcomes.

* ``repair_outcomes.verification_policy``: policy under which the outcome was decided
  (``fail-closed-v1``). Existing rows stay NULL = implicit ``verify-v1``; nothing is
  re-evaluated or rewritten.
* ``repair_outcomes.verification_evidence``: for VERIFIED outcomes, the checked evidence
  (baseline / patched test record ids, base and verified commit, patch record and hash).

Both columns are nullable additions; no data is copied or changed.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("repair_outcomes", sa.Column("verification_policy", sa.String(32)))
    op.add_column("repair_outcomes", sa.Column("verification_evidence", sa.JSON()))


def downgrade() -> None:
    with op.batch_alter_table("repair_outcomes") as batch:
        batch.drop_column("verification_evidence")
        batch.drop_column("verification_policy")
