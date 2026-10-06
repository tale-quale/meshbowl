"""keywords and news_keywords

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-06
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIM = 1024


def upgrade() -> None:
    # The subjects of an item, written by the canon run (ADR-125, ADR-128). No row is
    # written here: an item gets keywords when its post is canonicalized again. The rows
    # of the axes `domain` and `industry` are not touched; ADR-131 deletes them later.
    op.create_table(
        "keywords",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("text", sa.String(length=64), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=96), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("text"),
    )
    op.create_table(
        "news_keywords",
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.Column("keyword_id", sa.BigInteger(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["news_id"], ["news.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["keyword_id"], ["keywords.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("news_id", "keyword_id"),
    )
    op.create_index("ix_news_keywords_keyword", "news_keywords", ["keyword_id"])


def downgrade() -> None:
    op.drop_index("ix_news_keywords_keyword", table_name="news_keywords")
    op.drop_table("news_keywords")
    op.drop_table("keywords")
