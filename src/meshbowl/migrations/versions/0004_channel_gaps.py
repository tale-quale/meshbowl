"""channel_gaps

Revision ID: 0004
Revises: 0003
Create Date: 2026-10-05
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # One row per gap, never merged (ADR-107). No row is written here: the fetch
    # history of `public` shows no cut sweep before this change (ADR-106).
    op.create_table(
        "channel_gaps",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("before_msg_id", sa.BigInteger(), nullable=False),
        sa.Column("floor_msg_id", sa.BigInteger(), nullable=False),
        sa.Column("stalled", sa.Integer(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            "before_msg_id > floor_msg_id", name="ck_channel_gaps_cursor_above_floor"
        ),
    )
    op.create_index("ix_channel_gaps_channel", "channel_gaps", ["channel_id"])


def downgrade() -> None:
    op.drop_index("ix_channel_gaps_channel", table_name="channel_gaps")
    op.drop_table("channel_gaps")
