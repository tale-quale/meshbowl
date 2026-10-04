"""facet_values.label_en

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-03
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Nullable on purpose: a value an admin adds without an English label is shown
    # to the model as its slug alone, rather than failing the run (ADR-073).
    op.add_column("facet_values", sa.Column("label_en", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("facet_values", "label_en")
