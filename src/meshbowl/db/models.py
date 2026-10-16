"""Database schema.

Conventions
-----------
* Enum-like columns are ``text`` with a CHECK constraint, not native PG enums:
  adding a value is then an ordinary migration, not a type rewrite.
* Telegram usernames are case-insensitive; they are stored lowercased and compared
  as plain text, so no ``citext`` extension is needed.
* Rows the eval harness labels carry a content-derived id (``content_sha256``) so
  hand-written gold labels survive a corpus re-import that renumbers primary keys.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.base import Base, TimestampMixin

CHANNEL_ROLES = ("news", "corporate", "forwarder", "community", "mixed")
FACET_KEYS = ("event_type", "geo")
AGE_BUCKETS = ("1h", "6h", "24h", "72h")
PERIODS = ("day", "week")


def _in_list(column: str, values: tuple[str, ...]) -> str:
    joined = ", ".join(f"'{v}'" for v in values)
    return f"{column} IN ({joined})"


# --------------------------------------------------------------------------- sources


class Channel(Base, TimestampMixin):
    """A Telegram channel.

    Identity is the *canonical* username, which Telegram reveals via the
    ``data-post`` attribute: fetching ``/s/zadrot`` returns posts labelled
    ``remedia/...``. Alternate usernames live in ``channel_aliases`` (ADR-022).
    """

    __tablename__ = "channels"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(8), nullable=False, default="ru")

    subscribers: Mapped[int | None] = mapped_column(Integer)
    subscribers_is_rounded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Classification (ADR-023). Affects ranking weights only, never ingestion.
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="mixed")
    role_source: Mapped[str] = mapped_column(String(8), nullable=False, default="auto")
    role_confidence: Mapped[float | None] = mapped_column(Float)
    role_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    profile_ru: Mapped[str | None] = mapped_column(Text)
    self_entity_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("entities.id", ondelete="SET NULL")
    )

    # Channels run by the same people are not independent evidence of importance.
    owner_group: Mapped[str | None] = mapped_column(String(64))

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    crawl_priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    aliases: Mapped[list[ChannelAlias]] = relationship(back_populates="channel")

    __table_args__ = (
        CheckConstraint(_in_list("role", CHANNEL_ROLES), name="ck_channels_role"),
        CheckConstraint("role_source IN ('auto', 'manual')", name="ck_channels_role_source"),
        Index("ix_channels_active", "is_active"),
    )


class ChannelAlias(Base):
    """An alternate username pointing at the same channel (zadrot -> remedia)."""

    __tablename__ = "channel_aliases"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    channel: Mapped[Channel] = relationship(back_populates="aliases")


class ChannelGap(Base):
    """Posts a sweep left unrequested between two stored ranges (ADR-106).

    One row is one gap, and a channel can hold several: a second cut while a gap is
    open makes a second row and leaves the first alone (ADR-107). Message ids cannot
    show a gap afterwards — an album takes several and a deleted post leaves a hole
    (ADR-031) — so the gap is written down when it is made.
    """

    __tablename__ = "channel_gaps"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    # The cursor: the next request for this gap is ``?before=<this>``.
    before_msg_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # The highest message id that was stored under the gap when it opened.
    floor_msg_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # Sweeps in a row that asked for this gap and got no progress (ADR-109).
    stalled: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint("before_msg_id > floor_msg_id", name="ck_channel_gaps_cursor_above_floor"),
        Index("ix_channel_gaps_channel", "channel_id"),
    )


class ChannelStat(Base):
    """One row per channel per day.

    Serves two consumers: the evidence counters for the channel classifier, and ops
    monitoring.

    The ER baseline is not here: the ranker computes it from ``post_metrics`` inside
    the sample cut-off of each ranking (ADR-162).
    """

    __tablename__ = "channel_stats"

    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)

    posts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    forwards: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    media_only_posts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ad_posts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    news_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    empty_canonicalizations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    self_mention_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    subscribers: Mapped[int | None] = mapped_column(Integer)
    median_views: Mapped[int | None] = mapped_column(Integer)


class Post(Base):
    """A raw Telegram post. One post yields zero or more ``news`` rows."""

    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False
    )
    msg_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)

    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    text: Mapped[str | None] = mapped_column(Text)
    text_len: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    has_media: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    media_kinds: Mapped[dict[str, int] | None] = mapped_column(JSONB)

    # Forwards carry the origin channel *and* message id, which makes both the
    # attribution rule (ADR-011) and hard dedup (ADR-015) exact rather than inferred.
    is_forward: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fwd_from_username: Mapped[str | None] = mapped_column(String(64))
    fwd_from_msg_id: Mapped[int | None] = mapped_column(BigInteger)

    # Russian law requires an `erid` token on paid posts, so ad detection is a regex.
    is_ad: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    erid: Mapped[str | None] = mapped_column(String(64))

    links: Mapped[list[str] | None] = mapped_column(JSONB)
    source_adapter: Mapped[str] = mapped_column(String(32), nullable=False, default="tme_web")
    raw_html_sha256: Mapped[str | None] = mapped_column(String(64))
    # sha256 over the parsed fields the canonicalizer reads. Unlike
    # ``raw_html_sha256`` it ignores views and reactions, so it moves only when the
    # content moves — which is what re-queues an edited post (ADR-048).
    content_sha256: Mapped[str | None] = mapped_column(String(64))
    parser_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    canonicalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("channel_id", "msg_id", name="uq_posts_channel_msg"),
        Index("ix_posts_published_at", "published_at"),
        Index("ix_posts_pending_canonicalization", "canonicalized_at"),
    )


class PostMetric(Base):
    """Engagement sampled at a fixed post age.

    ``age_seconds`` records the *actual* age at capture: cron jitter means a "+24h"
    sample is never exactly 24h old, and the ranker needs to know how far off it
    was (ADR-008).
    """

    __tablename__ = "post_metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("posts.id", ondelete="CASCADE"), nullable=False
    )
    age_bucket: Mapped[str] = mapped_column(String(8), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    age_seconds: Mapped[int] = mapped_column(Integer, nullable=False)

    views: Mapped[int | None] = mapped_column(Integer)
    views_is_rounded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # A list of ``{"emoji", "count", "is_rounded"}`` in page order, the shape of
    # ``posts.jsonl``, so the ADR-010 rounding flag stays with each count (ADR-157).
    # An empty list for a post without reactions.
    reactions: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    reactions_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reactions_weighted: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    __table_args__ = (
        UniqueConstraint("post_id", "age_bucket", name="uq_post_metrics_post_age"),
        CheckConstraint(_in_list("age_bucket", AGE_BUCKETS), name="ck_post_metrics_bucket"),
    )


# --------------------------------------------------------------------------- facets


class Facet(Base):
    """A classification axis: event_type, geo."""

    __tablename__ = "facets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    label_ru: Mapped[str] = mapped_column(Text, nullable=False)
    is_multi: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    max_values: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (CheckConstraint(_in_list("key", FACET_KEYS), name="ck_facets_key"),)


class FacetValue(Base, TimestampMixin):
    """One allowed value on an axis. Slugs are English (stable keys); the model is
    shown ``label_en`` and people are shown ``label_ru`` (ADR-018, ADR-073)."""

    __tablename__ = "facet_values"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facet_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facets.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(48), nullable=False)
    label_ru: Mapped[str] = mapped_column(Text, nullable=False)
    # Null for a value an admin added without one; the prompt then shows the slug alone.
    label_en: Mapped[str | None] = mapped_column(Text)
    description_ru: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Centroid of member items, for the near-duplicate check run before a tag
    # candidate is promoted (ADR-021).
    centroid: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))

    __table_args__ = (UniqueConstraint("facet_id", "slug", name="uq_facet_values_slug"),)


class TagAlias(Base):
    """Model output is normalized through this table before it is written."""

    __tablename__ = "tag_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    facet_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facets.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(96), nullable=False)
    facet_value_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facet_values.id", ondelete="CASCADE"), nullable=False
    )

    __table_args__ = (UniqueConstraint("facet_id", "alias", name="uq_tag_aliases_alias"),)


class TagCandidate(Base, TimestampMixin):
    """A value the canonicalizer proposed but was not allowed to use.

    Promoted only by an admin decision, never automatically (ADR-020).
    """

    __tablename__ = "tag_candidates"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    facet_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facets.id", ondelete="CASCADE"), nullable=False
    )
    proposed_slug: Mapped[str] = mapped_column(String(96), nullable=False)
    proposed_label_ru: Mapped[str | None] = mapped_column(Text)
    justification_ru: Mapped[str | None] = mapped_column(Text)

    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    channel_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    nearest_value_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("facet_values.id", ondelete="SET NULL")
    )
    nearest_similarity: Mapped[float | None] = mapped_column(Float)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[int | None] = mapped_column(BigInteger)

    __table_args__ = (
        UniqueConstraint("facet_id", "proposed_slug", name="uq_tag_candidates_slug"),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'merged', 'rejected')",
            name="ck_tag_candidates_status",
        ),
    )


class TagCandidateItem(Base):
    """Evidence behind a candidate.

    Needed for the ">=5 items from >=3 channels" promotion rule, and as the seed
    set for backfill once the candidate is accepted.
    """

    __tablename__ = "tag_candidate_items"

    candidate_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tag_candidates.id", ondelete="CASCADE"), primary_key=True
    )
    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )


# --------------------------------------------------------------------------- content


class News(Base):
    """The unit of the system. A post yields zero or more of these."""

    __tablename__ = "news"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    post_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("posts.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)

    canonical_sentence: Mapped[str] = mapped_column(Text, nullable=False)
    fragment: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(8), nullable=False, default="ru")

    # Single-valued facets are denormalized here for cheap filtering; the
    # authoritative assignment for every facet lives in news_facets.
    event_type: Mapped[str | None] = mapped_column(String(48))
    geo: Mapped[str | None] = mapped_column(String(48))

    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(96))
    embedded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Stable key for gold labels: survives a corpus re-import that renumbers ids.
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        UniqueConstraint("post_id", "idx", name="uq_news_post_idx"),
        Index("ix_news_content_sha256", "content_sha256"),
        Index("ix_news_event_type", "event_type"),
        # Migration 0001 creates this one as raw SQL; it is declared here so the
        # models stay the authoritative schema and `create_all` scratch databases
        # get it too (ADR-056).
        Index(
            "ix_news_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class NewsFacet(Base):
    """Facet assignment with a confidence, so narrow digests can demand high
    confidence while broad ones stay generous (ADR-019)."""

    __tablename__ = "news_facets"

    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    facet_value_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("facet_values.id", ondelete="CASCADE"), primary_key=True
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="llm")

    __table_args__ = (
        CheckConstraint("source IN ('llm', 'backfill', 'manual')", name="ck_news_facets_source"),
    )


class Entity(Base, TimestampMixin):
    """Companies, products and people. A table, not tags."""

    __tablename__ = "entities"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_normalized: Mapped[str] = mapped_column(Text, nullable=False)
    aliases: Mapped[list[str] | None] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint("kind", "name_normalized", name="uq_entities_kind_name"),
        CheckConstraint(
            "kind IN ('company', 'product', 'person', 'other')", name="ck_entities_kind"
        ),
    )


class NewsEntity(Base):
    __tablename__ = "news_entities"

    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="mentioned")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)

    __table_args__ = (
        CheckConstraint("role IN ('subject', 'mentioned')", name="ck_news_entities_role"),
    )


class Keyword(Base):
    """One subject, as the main model wrote it and code normalized it (ADR-125, ADR-128).

    Nobody keeps this list by hand. A row is written by the canon run and stays until a
    ``keywords build`` finds that no item uses it. The vector is kept under its label, as
    ``news`` keeps its own (ADR-101).
    """

    __tablename__ = "keywords"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    text: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    embedding_model: Mapped[str | None] = mapped_column(String(96))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class NewsKeyword(Base):
    """A keyword of one item. ``idx`` is its place in the item: the wide area comes first."""

    __tablename__ = "news_keywords"

    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    keyword_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("keywords.id", ondelete="CASCADE"), primary_key=True
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)

    __table_args__ = (Index("ix_news_keywords_keyword", "keyword_id"),)


class KeywordParent(Base):
    """At least two groups that share one section of a news site (ADR-134).

    Computed by ``keywords build`` and checked by a model, never written by hand. One
    level: a parent has no parent. Every build replaces every row, so an id is new at
    every build, as with a group. ``item_count`` counts the items that carry a keyword
    of any group of the parent; ``group_count`` counts its groups after the merge of
    ADR-136.
    """

    __tablename__ = "keyword_parents"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    label_ru: Mapped[str] = mapped_column(Text, nullable=False)
    group_count: Mapped[int] = mapped_column(Integer, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KeywordGroup(Base):
    """A set of keywords near in meaning. Computed by ``keywords build``, never by hand.

    Every build replaces every row, so an id is new at every build and nothing may hold
    one: a phase 6 topic is tied to keywords (ADR-129). ``label_ru`` is null while the
    naming call of the group has failed; the next build asks again. ``parent_id`` is null
    for a group with no parent, which is most of them.
    """

    __tablename__ = "keyword_groups"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    label_ru: Mapped[str | None] = mapped_column(Text)
    keyword_count: Mapped[int] = mapped_column(Integer, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("keyword_parents.id", ondelete="SET NULL")
    )


class KeywordGroupMember(Base):
    """The group of a keyword. The key is the keyword, so a keyword is in one group or none.

    ``from_head`` is false for a keyword that joined the group's centre after the head was
    clustered. Nothing is stored per item: an item's groups are read by a join through
    this table, so an old item follows every build with no paid call (ADR-125).
    """

    __tablename__ = "keyword_group_members"

    keyword_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("keywords.id", ondelete="CASCADE"), primary_key=True
    )
    group_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("keyword_groups.id", ondelete="CASCADE"), nullable=False
    )
    from_head: Mapped[bool] = mapped_column(Boolean, nullable=False)


# --------------------------------------------------------------------------- clustering


class Story(Base):
    """One subject and its direct steps: one or more events (ADR-192, ADR-194).

    Open while ``closed_at`` is null. A story closes when a run reaches an item more than
    ``story_close_days`` after ``last_published_at``, by post time, so a replay closes the
    same stories at the same points (ADR-195). ``rechecked`` stays false until the monthly
    check has looked at the story.
    """

    __tablename__ = "stories"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    first_published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rechecked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Cluster(Base):
    """One event: the items that report one happening (ADR-164, ADR-192).

    Computed by ``cluster add`` and ``cluster build``, never by hand. ``cluster add`` adds
    and never renumbers; ``cluster build`` is a replay and replaces every row, so an id is
    new after it, and the three score columns are empty: the ranker writes them. A row has
    no window (ADR-174).

    ``centroid`` is the mean of the vectors of the items, normalized to length 1, and
    ``open`` follows the story. The partial HNSW index holds open events only: it is the
    search of a new item (ADR-193).
    """

    __tablename__ = "clusters"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    story_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("stories.id"), nullable=False)
    centroid: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    open: Mapped[bool] = mapped_column(Boolean, nullable=False)

    first_published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    independent_channels: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    # Attribution is stored rather than recomputed at render time, so a policy
    # change can be replayed against history (ADR-011).
    attributed_post_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("posts.id", ondelete="SET NULL")
    )
    attribution_policy: Mapped[str] = mapped_column(
        String(24), nullable=False, default="first_published"
    )

    score: Mapped[float | None] = mapped_column(Float)
    score_config_sha256: Mapped[str | None] = mapped_column(String(64))
    scored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        Index("ix_clusters_first_published", "first_published_at"),
        Index("ix_clusters_story", "story_id"),
        Index(
            "ix_clusters_centroid_open",
            "centroid",
            postgresql_using="hnsw",
            postgresql_ops={"centroid": "vector_cosine_ops"},
            postgresql_where=text("open"),
        ),
    )


class ClusterNews(Base):
    """Membership, with the reason recorded. ``join_reason`` is what lets the eval
    harness attribute a bad merge to the signal that caused it."""

    __tablename__ = "cluster_news"

    cluster_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("clusters.id", ondelete="CASCADE"), primary_key=True
    )
    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    similarity: Mapped[float | None] = mapped_column(Float)
    join_reason: Mapped[str] = mapped_column(String(16), nullable=False)

    __table_args__ = (
        CheckConstraint(
            "join_reason IN ('seed', 'forward', 'exact_link', 'arxiv', 'github', "
            "'vector', 'arbiter', 'manual')",
            name="ck_cluster_news_reason",
        ),
    )


class ClusterFailure(Base):
    """An item whose needed check had no answer in a run (ADR-193, ADR-197).

    ``failed_runs`` counts the runs, one after another, that stopped at it. At the limit
    the item becomes the seed of a new event in a new story, and the row stays as its
    mark. The row is deleted when the item is settled with its answers.
    """

    __tablename__ = "cluster_failures"

    news_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("news.id", ondelete="CASCADE"), primary_key=True
    )
    failed_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# --------------------------------------------------------------------------- output


class Topic(Base, TimestampMixin):
    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    title_ru: Mapped[str] = mapped_column(Text, nullable=False)
    description_ru: Mapped[str | None] = mapped_column(Text)
    lang: Mapped[str] = mapped_column(String(8), nullable=False, default="ru")
    # e.g. {"event_type": ["release"], "geo": ["ru"]} -- the filter path of query
    # resolution. The vector path always runs alongside it (ADR-024). The subject of a
    # topic is not an axis any more: phase 6 ties it to keywords (ADR-129, ADR-137).
    facet_filter: Mapped[dict[str, list[str]] | None] = mapped_column(JSONB)
    min_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class ChannelTopic(Base):
    __tablename__ = "channel_topics"

    channel_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
    topic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    is_priority: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class Digest(Base):
    __tablename__ = "digests"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    topic_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="CASCADE"), nullable=False
    )
    period: Mapped[str] = mapped_column(String(8), nullable=False)
    window_mode: Mapped[str] = mapped_column(String(8), nullable=False, default="rolling")
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    # Shape is phase 6's call: the editor that produces it does not exist yet.
    skeleton: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    rendered_text: Mapped[str | None] = mapped_column(Text)
    rendered_chars: Mapped[int | None] = mapped_column(Integer)

    model_editor: Mapped[str | None] = mapped_column(String(96))
    model_renderer: Mapped[str | None] = mapped_column(String(96))
    config_sha256: Mapped[str | None] = mapped_column(String(64))
    # Shape is phase 6's call: the validator that produces it does not exist yet.
    validator_report: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("topic_id", "period", "window_mode", "period_end", name="uq_digests_slot"),
        CheckConstraint(_in_list("period", PERIODS), name="ck_digests_period"),
        CheckConstraint("window_mode IN ('rolling', 'calendar')", name="ck_digests_window_mode"),
        CheckConstraint(
            "status IN ('pending', 'skeleton', 'rendered', 'validated', 'published', 'failed')",
            name="ck_digests_status",
        ),
    )


class DigestItem(Base):
    __tablename__ = "digest_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    digest_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("digests.id", ondelete="CASCADE"), nullable=False
    )
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    cluster_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("clusters.id", ondelete="SET NULL")
    )
    headline_ru: Mapped[str | None] = mapped_column(Text)
    body_ru: Mapped[str | None] = mapped_column(Text)
    rank_score: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (UniqueConstraint("digest_id", "idx", name="uq_digest_items_idx"),)


class DigestItemSource(Base):
    """The link whitelist.

    The renderer emits ``[1]``, ``[2]``; code substitutes these URLs. The renderer
    never writes a URL itself (ADR-006).
    """

    __tablename__ = "digest_item_sources"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    digest_item_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("digest_items.id", ondelete="CASCADE"), nullable=False
    )
    marker: Mapped[int] = mapped_column(Integer, nullable=False)
    post_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("posts.id", ondelete="SET NULL")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    is_attributed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        UniqueConstraint("digest_item_id", "marker", name="uq_digest_item_sources_marker"),
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tg_user_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False)
    lang: Mapped[str] = mapped_column(String(8), nullable=False, default="ru")
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TopicDemand(Base):
    """Every query and how well it matched. The topic catalogue grows from this
    table rather than from guesses (ADR-025)."""

    __tablename__ = "topic_demand"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    raw_query: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_query: Mapped[str | None] = mapped_column(Text)
    matched_topic_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("topics.id", ondelete="SET NULL")
    )
    confidence: Mapped[float | None] = mapped_column(Float)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# --------------------------------------------------------------------------- ops


class LLMCall(Base):
    """Every LLM call, so that in a month we can say which stage ate the budget."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(96), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(48))

    prompt_sha256: Mapped[str | None] = mapped_column(String(64))
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cached_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(12, 8))
    #: What OpenRouter billed, beside the table cost above (ADR-146). Null on an answer
    #: with no bill, and on every row from before migration ``0010``.
    billed_usd: Mapped[float | None] = mapped_column(Numeric(12, 8))
    #: How many attempts the tokens and the two costs above are summed over (ADR-150).
    #: 0 on a cache hit, and null on every row from before migration ``0011``.
    paid_attempts: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")
    error: Mapped[str | None] = mapped_column(Text)
    from_cache: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    ref_table: Mapped[str | None] = mapped_column(String(32))
    ref_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_llm_calls_stage_created", "stage", "created_at"),)


class FetchLog(Base):
    """Every HTTP fetch.

    Throttle detection reads this table: a 200 that parses to zero posts is the
    soft-block signal that is easy to miss (ADR-029).
    """

    __tablename__ = "fetch_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("channels.id", ondelete="SET NULL")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int | None] = mapped_column(Integer)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    posts_parsed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    parser_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    throttle_signal: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (Index("ix_fetch_log_created", "created_at"),)
