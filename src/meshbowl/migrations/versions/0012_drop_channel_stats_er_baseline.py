"""drop channel_stats.er_median_30d and channel_stats.er_mad_30d

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-09
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # One pair per channel and day cannot hold a baseline per bucket, and the ranker
    # computes the baseline from `post_metrics` (ADR-162, ADR-163). The count is the
    # guard: a database with a value in one of the two columns keeps both and stays at
    # `0011`.
    filled = op.get_bind().scalar(
        sa.text(
            "SELECT count(*) FROM channel_stats"
            " WHERE er_median_30d IS NOT NULL OR er_mad_30d IS NOT NULL"
        )
    )
    if filled:
        raise CommandError(
            f"channel_stats has {filled} row(s) with a value in er_median_30d or er_mad_30d;"
            " nothing was dropped (ADR-163)"
        )
    op.drop_column("channel_stats", "er_median_30d")
    op.drop_column("channel_stats", "er_mad_30d")


def downgrade() -> None:
    # Both come back empty, in the order `0001` gave them.
    op.add_column("channel_stats", sa.Column("er_median_30d", sa.Float(), nullable=True))
    op.add_column("channel_stats", sa.Column("er_mad_30d", sa.Float(), nullable=True))
