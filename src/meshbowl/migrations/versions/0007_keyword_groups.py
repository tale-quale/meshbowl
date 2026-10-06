"""keyword_groups and keyword_group_members

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The groups `keywords build` computes (ADR-129). No row is written here: every
    # build replaces every row of both tables, and the first build writes the first.
    op.create_table(
        "keyword_groups",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("label_ru", sa.Text(), nullable=True),
        sa.Column("keyword_count", sa.Integer(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "keyword_group_members",
        sa.Column("keyword_id", sa.BigInteger(), nullable=False),
        sa.Column("group_id", sa.BigInteger(), nullable=False),
        sa.Column("from_head", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["keyword_id"], ["keywords.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["group_id"], ["keyword_groups.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("keyword_id"),
    )


def downgrade() -> None:
    op.drop_table("keyword_group_members")
    op.drop_table("keyword_groups")
