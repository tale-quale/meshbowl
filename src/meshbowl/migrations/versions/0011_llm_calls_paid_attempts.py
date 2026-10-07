"""llm_calls.paid_attempts

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # How many attempts the tokens and the two costs of a row are summed over (ADR-150).
    # No row is rewritten: a call from before this revision holds null, because how many
    # attempts it had is not known.
    op.add_column("llm_calls", sa.Column("paid_attempts", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_calls", "paid_attempts")
