"""stories, the story, centroid and state of an event, and cluster_failures

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from alembic.util import CommandError
from pgvector.sqlalchemy import Vector

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The width of a vector, written here and not imported: a migration keeps its own day.
_DIM = 1024


def upgrade() -> None:
    # The three new columns of `clusters` are required, and nothing can fill them for a
    # row a build of before wrote: it has no story and no centroid. The count is the
    # guard, as in `0013`: a database with a cluster stays at `0013` (ADR-192, ADR-193).
    rows = op.get_bind().scalar(sa.text("SELECT count(*) FROM clusters"))
    if rows:
        raise CommandError(
            f"clusters has {rows} row(s); the stories were not added (ADR-192): "
            "run `cluster build` again after the upgrade"
        )
    op.create_table(
        "stories",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("first_published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rechecked", sa.Boolean(), nullable=False),
    )
    op.add_column(
        "clusters",
        sa.Column("story_id", sa.BigInteger(), sa.ForeignKey("stories.id"), nullable=False),
    )
    op.add_column("clusters", sa.Column("centroid", Vector(_DIM), nullable=False))
    op.add_column("clusters", sa.Column("open", sa.Boolean(), nullable=False))
    op.create_index("ix_clusters_story", "clusters", ["story_id"])
    # The search of a new item: open events only, so it stays the size of about 90 days.
    op.execute(
        "CREATE INDEX ix_clusters_centroid_open ON clusters"
        " USING hnsw (centroid vector_cosine_ops) WHERE open"
    )
    op.create_table(
        "cluster_failures",
        sa.Column(
            "news_id",
            sa.BigInteger(),
            sa.ForeignKey("news.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("failed_runs", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cluster_failures")
    op.drop_index("ix_clusters_centroid_open", table_name="clusters")
    op.drop_index("ix_clusters_story", table_name="clusters")
    op.drop_column("clusters", "open")
    op.drop_column("clusters", "centroid")
    op.drop_column("clusters", "story_id")
    op.drop_table("stories")
