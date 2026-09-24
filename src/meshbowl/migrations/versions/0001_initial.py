"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-09-24
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIM = 1024
NOW = sa.text("now()")


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # ------------------------------------------------------------------ entities
    op.create_table(
        "entities",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_normalized", sa.Text(), nullable=False),
        sa.Column("aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("kind", "name_normalized", name="uq_entities_kind_name"),
        sa.CheckConstraint(
            "kind IN ('company', 'product', 'person', 'other')", name="ck_entities_kind"
        ),
    )

    # ------------------------------------------------------------------ channels
    op.create_table(
        "channels",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("lang", sa.String(length=8), nullable=False),
        sa.Column("subscribers", sa.Integer(), nullable=True),
        sa.Column("subscribers_is_rounded", sa.Boolean(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("role_source", sa.String(length=8), nullable=False),
        sa.Column("role_confidence", sa.Float(), nullable=True),
        sa.Column("role_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("profile_ru", sa.Text(), nullable=True),
        sa.Column("self_entity_id", sa.BigInteger(), nullable=True),
        sa.Column("owner_group", sa.String(length=64), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("crawl_priority", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("backfilled_to_msg_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["self_entity_id"], ["entities.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
        sa.CheckConstraint(
            "role IN ('news', 'corporate', 'forwarder', 'community', 'mixed')",
            name="ck_channels_role",
        ),
        sa.CheckConstraint("role_source IN ('auto', 'manual')", name="ck_channels_role_source"),
    )
    op.create_index("ix_channels_active", "channels", ["is_active"])

    op.create_table(
        "channel_aliases",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username"),
    )

    op.create_table(
        "channel_stats",
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("posts", sa.Integer(), nullable=False),
        sa.Column("forwards", sa.Integer(), nullable=False),
        sa.Column("media_only_posts", sa.Integer(), nullable=False),
        sa.Column("ad_posts", sa.Integer(), nullable=False),
        sa.Column("news_items", sa.Integer(), nullable=False),
        sa.Column("empty_canonicalizations", sa.Integer(), nullable=False),
        sa.Column("self_mention_items", sa.Integer(), nullable=False),
        sa.Column("subscribers", sa.Integer(), nullable=True),
        sa.Column("median_views", sa.Integer(), nullable=True),
        sa.Column("er_median_30d", sa.Float(), nullable=True),
        sa.Column("er_mad_30d", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("channel_id", "day"),
    )

    # ------------------------------------------------------------------ posts
    op.create_table(
        "posts",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("msg_id", sa.BigInteger(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("text_len", sa.Integer(), nullable=False),
        sa.Column("has_media", sa.Boolean(), nullable=False),
        sa.Column("media_kinds", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_forward", sa.Boolean(), nullable=False),
        sa.Column("fwd_from_username", sa.String(length=64), nullable=True),
        sa.Column("fwd_from_msg_id", sa.BigInteger(), nullable=True),
        sa.Column("is_ad", sa.Boolean(), nullable=False),
        sa.Column("erid", sa.String(length=64), nullable=True),
        sa.Column("links", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("source_adapter", sa.String(length=32), nullable=False),
        sa.Column("raw_html_sha256", sa.String(length=64), nullable=True),
        sa.Column("parser_version", sa.Integer(), nullable=False),
        sa.Column("canonicalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("channel_id", "msg_id", name="uq_posts_channel_msg"),
    )
    op.create_index("ix_posts_published_at", "posts", ["published_at"])
    op.create_index("ix_posts_pending_canonicalization", "posts", ["canonicalized_at"])

    op.create_table(
        "post_metrics",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("age_bucket", sa.String(length=8), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("age_seconds", sa.Integer(), nullable=False),
        sa.Column("views", sa.Integer(), nullable=True),
        sa.Column("views_is_rounded", sa.Boolean(), nullable=False),
        sa.Column("reactions", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("reactions_total", sa.Integer(), nullable=False),
        sa.Column("reactions_weighted", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("post_id", "age_bucket", name="uq_post_metrics_post_age"),
        sa.CheckConstraint(
            "age_bucket IN ('1h', '6h', '24h', '72h')", name="ck_post_metrics_bucket"
        ),
    )

    # ------------------------------------------------------------------ facets
    op.create_table(
        "facets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=32), nullable=False),
        sa.Column("label_ru", sa.Text(), nullable=False),
        sa.Column("is_multi", sa.Boolean(), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False),
        sa.Column("max_values", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
        sa.CheckConstraint(
            "key IN ('domain', 'industry', 'event_type', 'geo')", name="ck_facets_key"
        ),
    )

    op.create_table(
        "facet_values",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("facet_id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=48), nullable=False),
        sa.Column("label_ru", sa.Text(), nullable=False),
        sa.Column("description_ru", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("centroid", Vector(EMBEDDING_DIM), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["facet_id"], ["facets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("facet_id", "slug", name="uq_facet_values_slug"),
    )

    op.create_table(
        "tag_aliases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("facet_id", sa.Integer(), nullable=False),
        sa.Column("alias", sa.String(length=96), nullable=False),
        sa.Column("facet_value_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["facet_id"], ["facets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facet_value_id"], ["facet_values.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("facet_id", "alias", name="uq_tag_aliases_alias"),
    )

    # ------------------------------------------------------------------ news
    op.create_table(
        "news",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("canonical_sentence", sa.Text(), nullable=False),
        sa.Column("fragment", sa.Text(), nullable=True),
        sa.Column("lang", sa.String(length=8), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=True),
        sa.Column("geo", sa.String(length=48), nullable=True),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=True),
        sa.Column("embedding_model", sa.String(length=96), nullable=True),
        sa.Column("embedded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("post_id", "idx", name="uq_news_post_idx"),
    )
    op.create_index("ix_news_content_sha256", "news", ["content_sha256"])
    op.create_index("ix_news_event_type", "news", ["event_type"])
    # Approximate-nearest-neighbour index for the clustering and query paths.
    op.execute(
        "CREATE INDEX ix_news_embedding_hnsw ON news USING hnsw (embedding vector_cosine_ops)"
    )

    op.create_table(
        "news_facets",
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.Column("facet_value_id", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["news_id"], ["news.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["facet_value_id"], ["facet_values.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("news_id", "facet_value_id"),
        sa.CheckConstraint("source IN ('llm', 'backfill', 'manual')", name="ck_news_facets_source"),
    )

    op.create_table(
        "news_entities",
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["news_id"], ["news.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["entity_id"], ["entities.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("news_id", "entity_id"),
        sa.CheckConstraint("role IN ('subject', 'mentioned')", name="ck_news_entities_role"),
    )

    # ------------------------------------------------------------------ tag growth
    op.create_table(
        "tag_candidates",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("facet_id", sa.Integer(), nullable=False),
        sa.Column("proposed_slug", sa.String(length=96), nullable=False),
        sa.Column("proposed_label_ru", sa.Text(), nullable=True),
        sa.Column("justification_ru", sa.Text(), nullable=True),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("channel_count", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("nearest_value_id", sa.Integer(), nullable=True),
        sa.Column("nearest_similarity", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["facet_id"], ["facets.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["nearest_value_id"], ["facet_values.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("facet_id", "proposed_slug", name="uq_tag_candidates_slug"),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'merged', 'rejected')",
            name="ck_tag_candidates_status",
        ),
    )

    op.create_table(
        "tag_candidate_items",
        sa.Column("candidate_id", sa.BigInteger(), nullable=False),
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["tag_candidates.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["news_id"], ["news.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("candidate_id", "news_id"),
    )

    # ------------------------------------------------------------------ clustering
    op.create_table(
        "clusters",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("independent_channels", sa.Integer(), nullable=False),
        sa.Column("attributed_post_id", sa.BigInteger(), nullable=True),
        sa.Column("attribution_policy", sa.String(length=24), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("score_config_sha256", sa.String(length=64), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["attributed_post_id"], ["posts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_clusters_first_published", "clusters", ["first_published_at"])

    op.create_table(
        "cluster_news",
        sa.Column("cluster_id", sa.BigInteger(), nullable=False),
        sa.Column("news_id", sa.BigInteger(), nullable=False),
        sa.Column("similarity", sa.Float(), nullable=True),
        sa.Column("join_reason", sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["news_id"], ["news.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("cluster_id", "news_id"),
        sa.CheckConstraint(
            "join_reason IN ('seed', 'forward', 'exact_link', 'arxiv', 'github', "
            "'vector', 'arbiter', 'manual')",
            name="ck_cluster_news_reason",
        ),
    )

    # ------------------------------------------------------------------ output
    op.create_table(
        "topics",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("title_ru", sa.Text(), nullable=False),
        sa.Column("description_ru", sa.Text(), nullable=True),
        sa.Column("lang", sa.String(length=8), nullable=False),
        sa.Column("facet_filter", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("min_confidence", sa.Float(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "channel_topics",
        sa.Column("channel_id", sa.BigInteger(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("is_priority", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("channel_id", "topic_id"),
    )

    op.create_table(
        "digests",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(length=8), nullable=False),
        sa.Column("window_mode", sa.String(length=8), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("skeleton", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("rendered_text", sa.Text(), nullable=True),
        sa.Column("rendered_chars", sa.Integer(), nullable=True),
        sa.Column("model_editor", sa.String(length=96), nullable=True),
        sa.Column("model_renderer", sa.String(length=96), nullable=True),
        sa.Column("config_sha256", sa.String(length=64), nullable=True),
        sa.Column("validator_report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "topic_id", "period", "window_mode", "period_end", name="uq_digests_slot"
        ),
        sa.CheckConstraint("period IN ('day', 'week')", name="ck_digests_period"),
        sa.CheckConstraint("window_mode IN ('rolling', 'calendar')", name="ck_digests_window_mode"),
        sa.CheckConstraint(
            "status IN ('pending', 'skeleton', 'rendered', 'validated', 'published', 'failed')",
            name="ck_digests_status",
        ),
    )

    op.create_table(
        "digest_items",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("digest_id", sa.BigInteger(), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("cluster_id", sa.BigInteger(), nullable=True),
        sa.Column("headline_ru", sa.Text(), nullable=True),
        sa.Column("body_ru", sa.Text(), nullable=True),
        sa.Column("rank_score", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(["digest_id"], ["digests.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("digest_id", "idx", name="uq_digest_items_idx"),
    )

    op.create_table(
        "digest_item_sources",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("digest_item_id", sa.BigInteger(), nullable=False),
        sa.Column("marker", sa.Integer(), nullable=False),
        sa.Column("post_id", sa.BigInteger(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("is_attributed", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(["digest_item_id"], ["digest_items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("digest_item_id", "marker", name="uq_digest_item_sources_marker"),
    )

    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("tg_user_id", sa.BigInteger(), nullable=False),
        sa.Column("lang", sa.String(length=8), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tg_user_id"),
    )

    op.create_table(
        "topic_demand",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("raw_query", sa.Text(), nullable=False),
        sa.Column("normalized_query", sa.Text(), nullable=True),
        sa.Column("matched_topic_id", sa.Integer(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("user_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["matched_topic_id"], ["topics.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )

    # ------------------------------------------------------------------ ops
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=96), nullable=False),
        sa.Column("provider", sa.String(length=48), nullable=True),
        sa.Column("prompt_sha256", sa.String(length=64), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cached_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=8), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("from_cache", sa.Boolean(), nullable=False),
        sa.Column("ref_table", sa.String(length=32), nullable=True),
        sa.Column("ref_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_llm_calls_stage_created", "llm_calls", ["stage", "created_at"])

    op.create_table(
        "fetch_log",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("channel_id", sa.BigInteger(), nullable=True),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=True),
        sa.Column("bytes", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("posts_parsed", sa.Integer(), nullable=False),
        sa.Column("parser_version", sa.Integer(), nullable=False),
        sa.Column("throttle_signal", sa.String(length=32), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["channel_id"], ["channels.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fetch_log_created", "fetch_log", ["created_at"])


def downgrade() -> None:
    for table in (
        "fetch_log",
        "llm_calls",
        "topic_demand",
        "users",
        "digest_item_sources",
        "digest_items",
        "digests",
        "channel_topics",
        "topics",
        "cluster_news",
        "clusters",
        "tag_candidate_items",
        "tag_candidates",
        "news_entities",
        "news_facets",
        "news",
        "tag_aliases",
        "facet_values",
        "facets",
        "post_metrics",
        "posts",
        "channel_stats",
        "channel_aliases",
        "channels",
        "entities",
    ):
        op.drop_table(table)
