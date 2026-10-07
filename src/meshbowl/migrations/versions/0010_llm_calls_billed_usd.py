"""llm_calls.billed_usd

Revision ID: 0010
Revises: 0009
Create Date: 2026-10-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # What OpenRouter billed for the call, beside the table cost in `cost_usd` (ADR-146).
    # No row is rewritten: a call from before this revision holds null.
    op.add_column("llm_calls", sa.Column("billed_usd", sa.Numeric(12, 8), nullable=True))


def downgrade() -> None:
    op.drop_column("llm_calls", "billed_usd")
