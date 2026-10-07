"""keyword_parents and keyword_groups.parent_id

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The parents `keywords build` computes above the groups (ADR-134). No row is written
    # here: every build replaces every row, and a group has no parent until the next one.
    op.create_table(
        "keyword_parents",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("label_ru", sa.Text(), nullable=False),
        sa.Column("group_count", sa.Integer(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.add_column("keyword_groups", sa.Column("parent_id", sa.BigInteger(), nullable=True))
    op.create_foreign_key(
        "keyword_groups_parent_id_fkey",
        "keyword_groups",
        "keyword_parents",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("keyword_groups_parent_id_fkey", "keyword_groups", type_="foreignkey")
    op.drop_column("keyword_groups", "parent_id")
    op.drop_table("keyword_parents")
