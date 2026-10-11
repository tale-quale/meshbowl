"""drop clusters.window_start and clusters.window_end

Revision ID: 0013
Revises: 0012
Create Date: 2026-10-11
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Both columns are required, and nothing can fill them: `cluster build` makes the
    # clusters of a whole schema and has no window (ADR-174). The count is the guard: a
    # database with a cluster keeps both columns and stays at `0012`.
    rows = op.get_bind().scalar(sa.text("SELECT count(*) FROM clusters"))
    if rows:
        raise CommandError(
            f"clusters has {rows} row(s); window_start and window_end were not dropped (ADR-174)"
        )
    op.drop_column("clusters", "window_start")
    op.drop_column("clusters", "window_end")


def downgrade() -> None:
    # Both come back empty, in the order `0001` gave them. Nullable: a row a build wrote
    # has no window to put there.
    op.add_column("clusters", sa.Column("window_start", sa.DateTime(timezone=True), nullable=True))
    op.add_column("clusters", sa.Column("window_end", sa.DateTime(timezone=True), nullable=True))
