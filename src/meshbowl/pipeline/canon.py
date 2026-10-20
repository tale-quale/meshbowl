"""Canonicalization against a database: read posts, call the model, write news.

Design in ``docs/epics/canonicalizer.md``, sections "Commands", "Re-running" and
"Errors and edge cases"; the decisions are ADR-020, ADR-038, ADR-063, ADR-066,
ADR-094, ADR-110 and ADR-128. The
stage itself — the prompt, the gate, the fallbacks — is :mod:`meshbowl.pipeline.canonicalizer`,
which touches no database at all. This module is the half that does.

Four rules govern the writes, and each one is here because a replay has to be safe.

**One transaction per post.** Not per run. A ``--channel`` run must not wipe the other
thirteen channels, and a run killed at minute eleven of twelve has to leave what it
finished. The delete cascades to ``news_facets``, ``news_entities``, ``news_keywords``
and ``tag_candidate_items``, so no orphan survives it. Row ids are renumbered, which is
expected: ADR-038 keyed gold labels to ``content_sha256`` for exactly this reason.

**Counts are recomputed, never incremented.** ``tag_candidates.item_count`` and
``channel_count`` are recalculated from ``tag_candidate_items`` after the run. ADR-020
promotes a candidate at five items from three channels, and that threshold is worthless
if a replay walks the numbers upward.

**A decided candidate is history.** A ``pending`` row left with no items is deleted, so
fixing a prompt also clears what the old one proposed. An ``accepted``, ``merged`` or
``rejected`` row is never deleted and never has its status touched.

**One bad post costs one post.** A call that fails after its retries writes its
``llm_calls`` error row, leaves that post's existing ``news`` rows alone, and the run
continues. 1,800 posts must not be lost to one of them.

Scope is "posts with no ``news`` rows", not ``posts.canonicalized_at``. That is
deliberate: a post the model legitimately returned zero items for has no rows, so it is
re-examined on the next run. With an unchanged prompt the cache answers it for nothing;
with a changed prompt it should be re-examined, which is the whole point of ADR-037.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from itertools import islice
from pathlib import Path

import structlog
from sqlalchemy import Select, case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import (
    Channel,
    ChannelAlias,
    Entity,
    Facet,
    FacetValue,
    Keyword,
    News,
    NewsEntity,
    NewsFacet,
    NewsKeyword,
    Post,
    TagAlias,
    TagCandidate,
    TagCandidateItem,
)
from meshbowl.llm.base import (
    DEFAULT_CONCURRENCY,
    BilledCheck,
    LLMProvider,
    LLMRequest,
    LLMResult,
    LLMUsage,
    parse_answer,
)
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.log import record_calls
from meshbowl.llm.routing import BudgetExceeded, CostBudget, Routing
from meshbowl.pipeline.canonicalizer import (
    AXIS_KEYS,
    NEWS_SCHEMA,
    RETRY_STAGE,
    STAGE,
    CanonCounters,
    CanonPost,
    NewsItem,
    ParsedPost,
    TagProposal,
    VocabularyAxis,
    VocabularySnapshot,
    VocabularyValue,
    build_prompt,
    parse_items,
)

log = structlog.get_logger(__name__)

EXPORT_ROOT = Path(__file__).resolve().parents[3] / "eval" / "exports"
"""Git-ignored (ADR-063). The file scales with the channel count, and git history
cannot be pruned afterwards."""

DEFAULT_EXPORT_NAME = "news.jsonl"

SEED_COMMAND = "meshbowl facets seed"

#: Characters per token for this corpus, from the measurement in the epic: 780,315
#: characters of post text came to roughly 325,000 tokens. Used only by ``--dry-run``.
CHARS_PER_TOKEN = 2.4

#: Output tokens a post is assumed to produce, for ``--dry-run`` only. Measured, not
#: derived (ADR-079): the mean ``output_tokens`` of the 1,824 non-replayed, successful
#: canonicalizer calls in ``canon_v6.llm_calls`` is 269.9, rounded to the nearest 10.
#: Measured 2026-10-06, on the prompt with keywords and two axes (ADR-127). The number
#: is the one ``canon_v3`` gave on 2026-10-03, 267.7 rounded.
ESTIMATED_OUTPUT_TOKENS_PER_POST = 270

SKIP_NO_TEXT = "no_text"
SKIP_BAD_ANSWER = "bad_answer"
SKIP_CALL_FAILED = "call_failed"


class VocabularyNotSeeded(RuntimeError):
    """``facet_values`` is empty, so every value the model picks would be a proposal."""

    def __init__(self) -> None:
        super().__init__(f"the facet vocabulary is empty; run `{SEED_COMMAND}` first")


# -------------------------------------------------------------------------- vocabulary


async def load_vocabulary(session: AsyncSession) -> VocabularySnapshot:
    """Read the live vocabulary: active values only, plus every alias.

    Axes come back in ``AXIS_KEYS`` order rather than in ``facets.id`` order, so the
    prompt does not depend on which database seeded first. An axis that is not in
    ``AXIS_KEYS`` is not read. Values keep their id order, which is the order
    ``configs/facets.yaml`` lists them in — that is how ``other`` ends up last, where it
    reads as the escape hatch it is.

    Inactive values are left out on purpose. Naming a deactivated value has to miss the
    lookup, so it produces the axis fallback and a proposal instead of a silent write.
    """
    axes = (
        await session.execute(
            select(
                Facet.id,
                Facet.key,
                Facet.label_ru,
                Facet.is_multi,
                Facet.is_required,
                Facet.max_values,
            )
        )
    ).all()
    values = (
        await session.execute(
            select(
                FacetValue.facet_id,
                FacetValue.id,
                FacetValue.slug,
                FacetValue.label_ru,
                FacetValue.label_en,
            )
            .where(FacetValue.is_active.is_(True))
            .order_by(FacetValue.id)
        )
    ).all()
    aliases = (
        await session.execute(
            select(TagAlias.facet_id, TagAlias.alias, FacetValue.slug).join(
                FacetValue, FacetValue.id == TagAlias.facet_value_id
            )
        )
    ).all()

    by_facet: dict[int, list[VocabularyValue]] = {}
    for facet_id, value_id, slug, label_ru, label_en in values:
        by_facet.setdefault(facet_id, []).append(
            VocabularyValue(id=value_id, slug=slug, label_ru=label_ru, label_en=label_en)
        )
    alias_map: dict[int, dict[str, str]] = {}
    for facet_id, alias, slug in aliases:
        alias_map.setdefault(facet_id, {})[alias] = slug

    rows = {key: row for row in axes for key in [row[1]]}
    return VocabularySnapshot(
        axes=tuple(
            VocabularyAxis(
                id=rows[key][0],
                key=key,
                label_ru=rows[key][2],
                is_multi=rows[key][3],
                is_required=rows[key][4],
                max_values=rows[key][5],
                values=tuple(by_facet.get(rows[key][0], ())),
                aliases=dict(sorted(alias_map.get(rows[key][0], {}).items())),
            )
            for key in AXIS_KEYS
            if key in rows
        )
    )


# ------------------------------------------------------------------------------- scope


def _scope_query(channels: Sequence[str] | None, refresh: bool) -> Select[tuple[Post, str]]:
    """Posts to canonicalize, in a stable order so a run is reproducible."""
    query = (
        select(Post, Channel.username)
        .join(Channel, Channel.id == Post.channel_id)
        .order_by(Channel.username, Post.msg_id)
    )
    if channels:
        query = query.where(Channel.username.in_(list(channels)))
    if not refresh:
        query = query.where(~select(News.id).where(News.post_id == Post.id).exists())
    return query


async def posts_in_scope(
    session: AsyncSession,
    channels: Sequence[str] | None = None,
    *,
    limit: int | None = None,
    refresh: bool = False,
) -> list[CanonPost]:
    """The posts a run would work on, as the stage wants them."""
    query = _scope_query(channels, refresh)
    if limit is not None:
        query = query.limit(limit)
    rows = (await session.execute(query)).all()
    own = await own_usernames_by_channel(session)
    return [
        CanonPost(
            id=post.id,
            permalink=post.url,
            published_at=post.published_at,
            text=post.text or "",
            links=tuple(post.links or ()),
            own_usernames=own.get(post.channel_id, ()),
        )
        for post, _username in rows
    ]


async def own_usernames_by_channel(session: AsyncSession) -> dict[int, tuple[str, ...]]:
    """Every name a channel answers to: the canonical username, then its aliases, sorted.

    The stage drops a post's links to its own channel from the prompt (ADR-078), and
    ``t.me/zadrot`` is as much ``remedia``'s own link as ``t.me/remedia`` is (ADR-022).
    """
    names: dict[int, list[str]] = {
        channel_id: [username]
        for channel_id, username in (await session.execute(select(Channel.id, Channel.username)))
    }
    aliases = await session.execute(
        select(ChannelAlias.channel_id, ChannelAlias.username).order_by(ChannelAlias.username)
    )
    for channel_id, alias in aliases:
        names.setdefault(channel_id, []).append(alias)
    return {channel_id: tuple(usernames) for channel_id, usernames in names.items()}


# ------------------------------------------------------------------------------- write


async def replace_news(
    session: AsyncSession, post: CanonPost, parsed: ParsedPost, *, now: datetime
) -> list[int]:
    """Delete this post's ``news`` and write the parsed items in its place.

    The caller owns the transaction boundary. Returns the new row ids in item order.
    """
    await session.execute(delete(News).where(News.post_id == post.id))
    news_ids = [await _insert_item(session, post, item, now=now) for item in parsed.items]
    await _write_entities(session, parsed.items, news_ids, now=now)
    await _write_keywords(session, parsed.items, news_ids, now=now)
    await _write_proposals(session, parsed.proposals, news_ids, now=now)
    await session.execute(update(Post).where(Post.id == post.id).values(canonicalized_at=now))
    return news_ids


async def _insert_item(
    session: AsyncSession, post: CanonPost, item: NewsItem, *, now: datetime
) -> int:
    row = News(
        post_id=post.id,
        idx=item.idx,
        canonical_sentence=item.canonical_sentence,
        fragment=item.fragment,
        lang=item.lang,
        event_type=item.event_type,
        geo=item.geo,
        content_sha256=item.content_sha256,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    if item.facets:
        session.add_all(
            [
                NewsFacet(
                    news_id=row.id,
                    facet_value_id=facet.value_id,
                    confidence=facet.confidence,
                    source="llm",
                )
                for facet in item.facets
            ]
        )
        await session.flush()
    return row.id


async def _write_entities(
    session: AsyncSession,
    items: Sequence[NewsItem],
    news_ids: Sequence[int],
    *,
    now: datetime,
) -> None:
    """Upsert every entity of the post, then link each item to its own.

    One insert and one select for the whole post rather than a round trip per name:
    a digest post naming twelve companies is otherwise twenty-four queries.
    """
    wanted: dict[tuple[str, str], str] = {}
    for item in items:
        for entity in item.entities:
            key = (entity.kind, entity.name_normalized)
            wanted[key] = min(wanted.get(key, entity.name), entity.name)
    if not wanted:
        return

    statement = insert(Entity).values(
        [
            {"kind": kind, "name": name, "name_normalized": normalized, "created_at": now}
            for (kind, normalized), name in wanted.items()
        ]
    )
    # The display name is the spelling that sorts first in code-point order, so it
    # does not depend on which post is written first (ADR-076). Only ``name`` is set:
    # an existing row may carry aliases a later decision added (ADR: entities.aliases).
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[Entity.kind, Entity.name_normalized],
            set_={
                "name": func.least(Entity.name.collate("C"), statement.excluded.name.collate("C"))
            },
        )
    )
    found = (
        await session.execute(
            select(Entity.kind, Entity.name_normalized, Entity.id).where(
                Entity.name_normalized.in_([normalized for _kind, normalized in wanted])
            )
        )
    ).all()
    ids = {(kind, normalized): entity_id for kind, normalized, entity_id in found}

    links = [
        NewsEntity(
            news_id=news_id,
            entity_id=ids[(entity.kind, entity.name_normalized)],
            role=entity.role,
        )
        for item, news_id in zip(items, news_ids, strict=True)
        for entity in item.entities
        if (entity.kind, entity.name_normalized) in ids
    ]
    if links:
        session.add_all(links)
        await session.flush()


async def _write_keywords(
    session: AsyncSession,
    items: Sequence[NewsItem],
    news_ids: Sequence[int],
    *,
    now: datetime,
) -> None:
    """Insert the keywords of the post that are new, then link each item to its own.

    One insert and one select for the whole post, as for entities. A keyword row holds
    its text and nothing a later post could change, so a conflict writes nothing: a
    vector that ``keywords build`` stored stays (ADR-129). ``idx`` is the place of the
    keyword in its item, which the export keeps.
    """
    wanted = sorted({keyword for item in items for keyword in item.keywords})
    if not wanted:
        return

    await session.execute(
        insert(Keyword)
        .values([{"text": keyword, "created_at": now} for keyword in wanted])
        .on_conflict_do_nothing(index_elements=[Keyword.text])
    )
    found = (
        await session.execute(select(Keyword.text, Keyword.id).where(Keyword.text.in_(wanted)))
    ).all()
    ids = {keyword: keyword_id for keyword, keyword_id in found}

    session.add_all(
        [
            NewsKeyword(news_id=news_id, keyword_id=ids[keyword], idx=idx)
            for item, news_id in zip(items, news_ids, strict=True)
            for idx, keyword in enumerate(item.keywords)
        ]
    )
    await session.flush()


async def _write_proposals(
    session: AsyncSession,
    proposals: Sequence[TagProposal],
    news_ids: Sequence[int],
    *,
    now: datetime,
) -> None:
    """Upsert each candidate, then record which items proposed it.

    ``status`` and ``first_seen_at`` are never overwritten. While a candidate is
    ``pending`` its label and justification are each the text that sorts first in
    code-point order, so they do not depend on which post is written first (ADR-077).
    Once an admin has decided, both are frozen: what they read is history.
    """
    if not proposals:
        return
    statement = insert(TagCandidate).values(
        [
            {
                "facet_id": proposal.facet_id,
                "proposed_slug": proposal.slug,
                "proposed_label_ru": proposal.label_ru,
                "justification_ru": proposal.justification_ru,
                "first_seen_at": now,
                "last_seen_at": now,
                "created_at": now,
                "updated_at": now,
            }
            for proposal in proposals
        ]
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[TagCandidate.facet_id, TagCandidate.proposed_slug],
            set_={
                "last_seen_at": statement.excluded.last_seen_at,
                "updated_at": statement.excluded.updated_at,
                "proposed_label_ru": case(
                    (
                        TagCandidate.status == "pending",
                        func.least(
                            TagCandidate.proposed_label_ru.collate("C"),
                            statement.excluded.proposed_label_ru.collate("C"),
                        ),
                    ),
                    else_=TagCandidate.proposed_label_ru,
                ),
                "justification_ru": case(
                    (
                        TagCandidate.status == "pending",
                        func.least(
                            TagCandidate.justification_ru.collate("C"),
                            statement.excluded.justification_ru.collate("C"),
                        ),
                    ),
                    else_=TagCandidate.justification_ru,
                ),
            },
        )
    )
    keys = [(proposal.facet_id, proposal.slug) for proposal in proposals]
    rows = (
        await session.execute(
            select(TagCandidate.facet_id, TagCandidate.proposed_slug, TagCandidate.id).where(
                TagCandidate.proposed_slug.in_([slug for _facet_id, slug in keys])
            )
        )
    ).all()
    ids = {(facet_id, slug): candidate_id for facet_id, slug, candidate_id in rows}

    evidence = [
        {"candidate_id": ids[(proposal.facet_id, proposal.slug)], "news_id": news_ids[idx]}
        for proposal in proposals
        for idx in proposal.item_indexes
        if (proposal.facet_id, proposal.slug) in ids and idx < len(news_ids)
    ]
    if evidence:
        # A post can propose the same value from two items; the pair is the primary key.
        await session.execute(insert(TagCandidateItem).values(evidence).on_conflict_do_nothing())


async def recompute_candidate_counts(session: AsyncSession) -> int:
    """Recalculate every candidate's counts from its evidence. Returns rows deleted.

    Recomputed rather than incremented, so a replay of the same posts leaves the
    numbers where they were (ADR-020). Runs once after a run, not per post: the
    ``--channel`` case still has to leave the other channels' evidence counted.
    """
    orphaned = (
        ~select(TagCandidateItem.candidate_id)
        .where(TagCandidateItem.candidate_id == TagCandidate.id)
        .exists()
    )

    # A pending row nobody proposes any more is gone: fixing a prompt should also
    # clear what the old prompt asked for. A decided row stays, counts zeroed.
    doomed = (
        await session.execute(
            select(func.count())
            .select_from(TagCandidate)
            .where(TagCandidate.status == "pending", orphaned)
        )
    ).scalar_one()
    await session.execute(delete(TagCandidate).where(TagCandidate.status == "pending", orphaned))

    counted = (
        select(
            TagCandidateItem.candidate_id.label("candidate_id"),
            func.count().label("item_count"),
            func.count(func.distinct(Post.channel_id)).label("channel_count"),
        )
        .join(News, News.id == TagCandidateItem.news_id)
        .join(Post, Post.id == News.post_id)
        .group_by(TagCandidateItem.candidate_id)
        .subquery()
    )
    await session.execute(
        update(TagCandidate)
        .where(TagCandidate.id == counted.c.candidate_id)
        .values(item_count=counted.c.item_count, channel_count=counted.c.channel_count)
    )
    await session.execute(
        update(TagCandidate).where(orphaned).values(item_count=0, channel_count=0)
    )
    await session.flush()
    return doomed


# ------------------------------------------------------------------------------ report


@dataclass(slots=True)
class CanonReport:
    """What one run did, in the numbers phase 3 is judged on."""

    posts: int = 0
    called: int = 0
    cache_hits: int = 0
    items: int = 0
    #: Keywords stored with those items, after the drops of ``parse_items`` (ADR-128).
    keywords: int = 0
    failures: int = 0
    #: Posts whose first answer held an unverified quote (ADR-094), a translated sentence
    #: (ADR-110) or an item with Latin keywords only (ADR-128), and got a second call. One
    #: post is one, whatever the reason.
    second_tries: int = 0
    #: Those of them whose first answer held a translated sentence.
    second_tries_for_language: int = 0
    #: Those of them whose first answer held an item with Latin keywords only.
    second_tries_for_keywords: int = 0
    #: Second answers written in place of the first.
    second_accepted: int = 0
    #: Second calls that failed (ADR-124). Such a post is written with its first answer.
    #: A second answer that was rejected or lost is not one of them.
    second_calls_failed: int = 0
    #: Posts whose first call failed, or whose answer was rejected, while they hold
    #: items of an earlier run (ADR-120). Only ``--refresh`` puts such a post in scope.
    old_items_kept: int = 0
    candidates_removed: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    counters: CanonCounters = field(default_factory=CanonCounters)
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The table cost of the charged calls against what OpenRouter billed (ADR-146).
    billed: BilledCheck = field(default_factory=BilledCheck)
    estimated_cost_usd: Decimal | None = None
    budget_exceeded: bool = False
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    @property
    def canonicalized(self) -> int:
        """Posts that produced a decision, whether or not it produced items."""
        return self.posts - sum(self.skipped.values())

    @property
    def items_per_post(self) -> float:
        """Above roughly 2.5 means the model is splitting one event into several."""
        return self.items / self.canonicalized if self.canonicalized else 0.0

    @property
    def keywords_per_item(self) -> float:
        """Keywords as stored. Rule 10 asks for "usually five or more" (ADR-126)."""
        return self.keywords / self.items if self.items else 0.0

    @property
    def fragment_verified_share(self) -> float:
        """Items whose quote the post really contains (ADR-071).

        No counter of its own: the quote is required, so every item either verified or
        counted a mismatch, and verified is simply items minus mismatches.
        """
        if not self.items:
            return 0.0
        return (self.items - self.counters.fragment_mismatches) / self.items

    @property
    def duration_s(self) -> float:
        end = self.finished_at or datetime.now(UTC)
        return (end - self.started_at).total_seconds()

    @property
    def ok(self) -> bool:
        return not self.budget_exceeded


@dataclass(frozen=True, slots=True)
class SchemaTotals:
    """What the whole schema holds, whatever the last pass touched (ADR-090).

    A pass over 13 retried posts reports those 13 posts. These are the numbers the
    schema is judged on, and they used to be found only by SQL.
    """

    items: int = 0
    verified_items: int = 0
    keywords: int = 0

    @property
    def verified_share(self) -> float:
        """The meaning ``CanonReport.fragment_verified_share`` has, over every item."""
        return self.verified_items / self.items if self.items else 0.0

    @property
    def keywords_per_item(self) -> float:
        """The meaning ``CanonReport.keywords_per_item`` has, over every item."""
        return self.keywords / self.items if self.items else 0.0


async def schema_totals(session: AsyncSession) -> SchemaTotals:
    """Count every ``news`` row of the schema the session points at.

    Verified is a non-null ``fragment``: a quote that failed the check is stored as
    null (ADR-071). Keywords are the rows of ``news_keywords``, so an item written before
    keywords existed counts as an item with none.
    """
    items, verified = (
        await session.execute(select(func.count(News.id), func.count(News.fragment)))
    ).one()
    keywords = (await session.execute(select(func.count()).select_from(NewsKeyword))).scalar_one()
    return SchemaTotals(items=items, verified_items=verified, keywords=keywords)


# --------------------------------------------------------------------------------- run


@dataclass(frozen=True, slots=True)
class _OpenCall:
    """One call in the window, paired with its post.

    ``first`` is set on a second call only: the first answer, held in memory until the
    second call is absorbed, and written if the second answer does not win (ADR-094).
    """

    started: int
    post: CanonPost
    first: ParsedPost | None = None


class Canonicalize:
    """Runs the canonicalizer over the posts already in a database.

    The model calls run in a sliding window: at most ``concurrency`` are open, and a
    finished call is replaced at once, so a slow call holds back nothing but its own
    slot (ADR-076). The writes happen one post at a time, in the order the calls
    finish, on the one session. The window bounds both the requests in flight and the
    answers held in memory. Nothing about determinism rests on the finish order: the
    export sorts its own output, the cache is keyed per post, and an entity's display
    name follows a rule that ignores which post is written first.

    A post whose first answer holds a quote the post does not contain, a translated
    sentence or an item with Latin keywords only gets one second call, on ``RETRY_STAGE``,
    in the slot its first call just left. The post is written once, after that call is
    absorbed, with the answer that won (ADR-094, ADR-110, ADR-128).
    """

    def __init__(
        self,
        provider: LLMProvider,
        session: AsyncSession,
        *,
        routing: Routing | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        max_usd: Decimal | None = None,
        now: datetime | None = None,
    ) -> None:
        self._provider = provider
        self._session = session
        self._routing = routing or Routing.load()
        self._concurrency = max(1, concurrency)
        self._budget = CostBudget.from_routing(self._routing, max_usd)
        self._now = now

    def _moment(self) -> datetime:
        return self._now or datetime.now(UTC)

    async def run(
        self,
        channels: Sequence[str] | None = None,
        *,
        limit: int | None = None,
        refresh: bool = False,
        dry_run: bool = False,
    ) -> CanonReport:
        vocabulary = await load_vocabulary(self._session)
        if vocabulary.is_empty:
            raise VocabularyNotSeeded

        posts = await posts_in_scope(self._session, channels, limit=limit, refresh=refresh)
        report = CanonReport(posts=len(posts), started_at=self._moment())

        callable_posts = []
        for post in posts:
            if post.has_text:
                callable_posts.append(post)
            else:
                report.skip(SKIP_NO_TEXT)

        if dry_run:
            report.estimated_cost_usd = self._estimate(vocabulary, callable_posts, report)
            report.finished_at = self._moment()
            return report

        await self._run_window(callable_posts, vocabulary, report)

        report.candidates_removed = await recompute_candidate_counts(self._session)
        await self._session.commit()
        report.finished_at = self._moment()
        return report

    async def _run_window(
        self,
        posts: Sequence[CanonPost],
        vocabulary: VocabularySnapshot,
        report: CanonReport,
    ) -> None:
        """Keep up to ``concurrency`` calls open until every post is absorbed."""
        waiting = iter(enumerate(posts))
        open_calls: dict[asyncio.Task[LLMResult], _OpenCall] = {}
        try:
            while True:
                # A prompt is built when its call starts, not for the whole corpus.
                for started, post in islice(waiting, self._concurrency - len(open_calls)):
                    request = build_prompt(vocabulary, post)
                    task = asyncio.create_task(self._provider.complete(request))
                    open_calls[task] = _OpenCall(started, post)
                if not open_calls:
                    return

                done, _pending = await asyncio.wait(open_calls, return_when=asyncio.FIRST_COMPLETED)
                # Calls that finish together are absorbed in the order they started.
                finished = sorted(
                    ((open_calls.pop(task), task) for task in done),
                    key=lambda pair: pair[0].started,
                )
                for position, (call, task) in enumerate(finished):
                    if call.first is not None:
                        within_budget = await self._absorb_second(
                            call.post, call.first, task.result(), vocabulary, report
                        )
                    else:
                        within_budget, held = await self._absorb(
                            call.post, task.result(), vocabulary, report
                        )
                        if held is not None:
                            # The second call takes the slot its first call just left,
                            # so the window stays within ``concurrency``.
                            request = replace(
                                build_prompt(vocabulary, call.post), stage=RETRY_STAGE
                            )
                            second = asyncio.create_task(self._provider.complete(request))
                            open_calls[second] = _OpenCall(call.started, call.post, held)
                            report.second_tries += 1
                            if held.counters.sentences_not_russian:
                                report.second_tries_for_language += 1
                            if held.counters.items_latin_keywords:
                                report.second_tries_for_keywords += 1
                    if not within_budget:
                        unabsorbed = [later for later, _task in finished[position + 1 :]]
                        await self._discard(open_calls, unabsorbed, report)
                        return
        finally:
            # Only an exception leaves calls open here. They are cancelled and then
            # awaited, so nothing is torn down under a task that is still unwinding.
            for task in open_calls:
                task.cancel()
            await asyncio.gather(*open_calls, return_exceptions=True)

    async def _discard(
        self,
        open_calls: dict[asyncio.Task[LLMResult], _OpenCall],
        unabsorbed: Sequence[_OpenCall],
        report: CanonReport,
    ) -> None:
        """At the ceiling: await the open calls and drop their answers.

        Awaited rather than cancelled, so the cache keeps each paid answer and the next
        run gets it free. Nothing is logged to ``llm_calls``, written or charged — with
        one exception: a post waiting on its second call gets its first answer written,
        because that answer was logged and charged when its call was absorbed (ADR-094).
        """
        dropped = [*unabsorbed, *open_calls.values()]
        if open_calls:
            log.info("canon_budget_awaiting_open_calls", open_calls=len(open_calls))
            await asyncio.gather(*open_calls)
            open_calls.clear()
        for call in sorted(dropped, key=lambda call: call.started):
            if call.first is not None:
                await self._write(call.post, call.first, report)

    async def _account(self, post: CanonPost, result: LLMResult, report: CanonReport) -> bool:
        """Log and charge one call. False when the budget says stop."""
        await record_calls(self._session, [result], "posts", post.id)

        # Every absorbed call is charged, ahead of the failure checks: a failed or
        # rejected call was paid for too (ADR-087). This post is still finished by the
        # caller, so what was paid for is written before the run stops.
        within_budget = True
        try:
            self._budget.charge(result.cost_usd)
        except BudgetExceeded as exc:
            report.budget_exceeded = True
            log.warning("canon_budget_exceeded", spent=str(exc.spent), budget=str(exc.budget))
            within_budget = False
        report.cost_usd = self._budget.spent
        report.billed.add(result)

        if result.from_cache:
            report.cache_hits += 1
        else:
            report.called += 1
        return within_budget

    async def _write(self, post: CanonPost, parsed: ParsedPost, report: CanonReport) -> None:
        """Write one post's answer, commit, and count what was written."""
        await replace_news(self._session, post, parsed, now=self._moment())
        await self._session.commit()

        report.items += len(parsed.items)
        report.keywords += sum(len(item.keywords) for item in parsed.items)
        report.counters.merge(parsed.counters)

    async def _absorb(
        self,
        post: CanonPost,
        result: LLMResult,
        vocabulary: VocabularySnapshot,
        report: CanonReport,
    ) -> tuple[bool, ParsedPost | None]:
        """Log, charge and write one post's first call.

        Returns whether the budget allows another call, and the parsed answer when the
        post is owed a second try: it is then held, not written. At the ceiling no
        second call starts, so the answer is written and nothing is held.
        """
        within_budget = await self._account(post, result, report)

        if not result.ok:
            # The post keeps whatever it already had: a transport failure is not
            # evidence that the old answer was wrong.
            report.failures += 1
            report.skip(SKIP_CALL_FAILED)
            log.warning("canon_call_failed", post_id=post.id, error=result.error)
            await self._count_old_items(post, report)
            await self._session.commit()
            return within_budget, None

        answer = parse_answer(result.content, NEWS_SCHEMA)
        if not answer.ok:
            report.failures += 1
            report.skip(SKIP_BAD_ANSWER)
            log.warning("canon_answer_rejected", post_id=post.id, error=answer.error)
            await self._count_old_items(post, report)
            await self._session.commit()
            return within_budget, None

        parsed = parse_items(answer.payload, vocabulary, post)
        if _owed_second_try(parsed) and within_budget:
            await self._session.commit()
            return True, parsed
        await self._write(post, parsed, report)
        return within_budget, None

    async def _count_old_items(self, post: CanonPost, report: CanonReport) -> None:
        """Count a post that got no first answer and still holds items of an earlier run.

        The old items stay, as before. The count and the log line are how the operator
        learns that the schema is not all from this run (ADR-120).
        """
        held = await self._session.execute(select(News.id).where(News.post_id == post.id).limit(1))
        if held.first() is not None:
            report.old_items_kept += 1
            log.warning("canon_old_items_kept", post_id=post.id)

    async def _absorb_second(
        self,
        post: CanonPost,
        first: ParsedPost,
        result: LLMResult,
        vocabulary: VocabularySnapshot,
        report: CanonReport,
    ) -> bool:
        """Log and charge a second call, then write the answer that won.

        The second answer wins only when its call succeeded, it parsed, it has at least
        one item, every quote verified, no sentence is translated and no item has Latin
        keywords only. Otherwise the first answer is written exactly as it would have been
        without a second try. False when the budget says stop.
        """
        within_budget = await self._account(post, result, report)
        if not result.ok:
            report.second_calls_failed += 1
        second = self._accepted(post, result, vocabulary)
        if second is None:
            await self._write(post, first, report)
        else:
            report.second_accepted += 1
            await self._write(post, second, report)
        return within_budget

    def _accepted(
        self, post: CanonPost, result: LLMResult, vocabulary: VocabularySnapshot
    ) -> ParsedPost | None:
        """The second answer if it may replace the first, else ``None``.

        It may when it has at least one item and none of the defects that start a second
        call: the keyword check of ADR-128 is one of them, so a second answer with Latin
        keywords only does not win.
        """
        if not result.ok:
            log.warning("canon_second_call_failed", post_id=post.id, error=result.error)
            return None
        answer = parse_answer(result.content, NEWS_SCHEMA)
        if not answer.ok:
            log.warning("canon_second_answer_rejected", post_id=post.id, error=answer.error)
            return None
        parsed = parse_items(answer.payload, vocabulary, post)
        if not parsed.items or _owed_second_try(parsed):
            return None
        return parsed

    def _estimate(
        self, vocabulary: VocabularySnapshot, posts: Sequence[CanonPost], report: CanonReport
    ) -> Decimal:
        """Price the first calls the cache cannot answer, calling nothing (ADR-217).

        The prompts are built for real — that is free — so the input side is measured
        rather than guessed. Only the output side is an assumption. A post whose answer
        the cache holds costs nothing and counts in ``report.cache_hits``; the others
        count in ``report.called``, the calls the run would make.
        """
        stage = self._routing.stage(STAGE)
        cache = self._provider if isinstance(self._provider, CachedProvider) else None
        total = Decimal(0)
        for post in posts:
            request = build_prompt(vocabulary, post)
            if cache is not None and cache.holds(request):
                report.cache_hits += 1
                continue
            report.called += 1
            usage = _estimated_usage(request)
            total += self._routing.price(stage.model, usage)
        return total


def _owed_second_try(parsed: ParsedPost) -> bool:
    """True when an answer holds one of the three defects a second call can repair.

    An unverified quote (ADR-094), a translated sentence (ADR-110), or an item whose
    keywords are Latin only on a Russian post (ADR-128). Three reasons on one post are
    still one call.

    The one test for both ends of the second try: such a first answer starts the second
    call, and such a second answer does not replace the first.
    """
    counters = parsed.counters
    return bool(
        counters.fragment_mismatches
        or counters.sentences_not_russian
        or counters.items_latin_keywords
    )


def _estimated_usage(request: LLMRequest) -> LLMUsage:
    characters = len(request.system) + len(request.user)
    return LLMUsage(
        input_tokens=int(characters / CHARS_PER_TOKEN),
        output_tokens=ESTIMATED_OUTPUT_TOKENS_PER_POST,
    )


# ------------------------------------------------------------------------------ export


async def export_news(session: AsyncSession) -> bytes:
    """The news layer as JSONL: for the same rows, always the same bytes.

    Sorted by canonical username, then message id, then item index, with sorted keys,
    no separator whitespace and ``ensure_ascii=False`` — the rules ``posts.jsonl``
    already follows, because without them "identical twice" is untestable.

    Row ids and timestamps are left out: no run can reproduce them. The post permalink
    goes in instead, which is the thing a reader actually wants.
    """
    rows = (
        await session.execute(
            select(News, Post.url, Post.msg_id, Channel.username)
            .join(Post, Post.id == News.post_id)
            .join(Channel, Channel.id == Post.channel_id)
            .order_by(Channel.username, Post.msg_id, News.idx)
        )
    ).all()
    if not rows:
        return b""

    news_ids = [news.id for news, _url, _msg_id, _username in rows]
    facets = await facets_by_news(session, news_ids)
    entities = await entities_by_news(session, news_ids)
    keywords = await keywords_by_news(session, news_ids)

    lines = [
        _json_line(
            {
                "channel": username,
                "msg_id": msg_id,
                "permalink": url,
                "idx": news.idx,
                "canonical_sentence": news.canonical_sentence,
                "fragment": news.fragment,
                "lang": news.lang,
                "event_type": news.event_type,
                "geo": news.geo,
                "content_sha256": news.content_sha256,
                "facets": facets.get(news.id, []),
                "entities": entities.get(news.id, []),
                "keywords": keywords.get(news.id, []),
            }
        )
        for news, url, msg_id, username in rows
    ]
    return "".join(f"{line}\n" for line in lines).encode("utf-8")


def _json_line(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


async def facets_by_news(
    session: AsyncSession, news_ids: Sequence[int]
) -> dict[int, list[dict[str, object]]]:
    """Facets per item, sorted by axis then slug.

    Sorted rather than left in row order: Postgres makes no promise about the order it
    returns rows in, and the export has to be byte-stable across runs.
    """
    rows = (
        await session.execute(
            select(NewsFacet.news_id, Facet.key, FacetValue.slug, NewsFacet.confidence)
            .join(FacetValue, FacetValue.id == NewsFacet.facet_value_id)
            .join(Facet, Facet.id == FacetValue.facet_id)
            .where(NewsFacet.news_id.in_(list(news_ids)))
            .order_by(NewsFacet.news_id, Facet.key, FacetValue.slug)
        )
    ).all()
    out: dict[int, list[dict[str, object]]] = {}
    for news_id, axis, slug, confidence in rows:
        out.setdefault(news_id, []).append({"axis": axis, "slug": slug, "confidence": confidence})
    return out


async def entities_by_news(
    session: AsyncSession, news_ids: Sequence[int]
) -> dict[int, list[dict[str, object]]]:
    """Entities per item, sorted by kind then normalized name."""
    rows = (
        await session.execute(
            select(
                NewsEntity.news_id,
                Entity.kind,
                Entity.name,
                Entity.name_normalized,
                NewsEntity.role,
            )
            .join(Entity, Entity.id == NewsEntity.entity_id)
            .where(NewsEntity.news_id.in_(list(news_ids)))
            .order_by(NewsEntity.news_id, Entity.kind, Entity.name_normalized)
        )
    ).all()
    out: dict[int, list[dict[str, object]]] = {}
    for news_id, kind, name, normalized, role in rows:
        out.setdefault(news_id, []).append(
            {"kind": kind, "name": name, "name_normalized": normalized, "role": role}
        )
    return out


async def keywords_by_news(session: AsyncSession, news_ids: Sequence[int]) -> dict[int, list[str]]:
    """Keywords per item, in the stored order: the order the model wrote them in.

    Not sorted by text like facets and entities. The place is a fact of the answer, the
    wide area comes first (ADR-126), and ``idx`` makes the order stable.
    """
    rows = (
        await session.execute(
            select(NewsKeyword.news_id, Keyword.text)
            .join(Keyword, Keyword.id == NewsKeyword.keyword_id)
            .where(NewsKeyword.news_id.in_(list(news_ids)))
            .order_by(NewsKeyword.news_id, NewsKeyword.idx)
        )
    ).all()
    out: dict[int, list[str]] = {}
    for news_id, keyword in rows:
        out.setdefault(news_id, []).append(keyword)
    return out


def write_export(payload: bytes, path: Path | None = None) -> Path:
    """Write the export, defaulting to ``eval/exports/news.jsonl``."""
    target = path or (EXPORT_ROOT / DEFAULT_EXPORT_NAME)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target
