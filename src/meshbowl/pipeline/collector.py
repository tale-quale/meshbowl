"""Collector: sweep a channel, upsert its posts, log every fetch.

Three jobs, and the order they happen in is the interesting part.

**Identity before storage.** A page is fetched by the *requested* username but
belongs to the *canonical* one, and only the page can say which (ADR-022). So the
channel row is resolved from the parsed page, never from the seed config or the
request: ``/s/zadrot`` and ``/s/remedia`` both land on one ``channels`` row, and
the requested name is filed in ``channel_aliases``.

**Upsert, not insert.** A 30-minute sweep re-reads posts it has already stored
(ADR-030), and a post can be edited between sweeps. The unique key is
``(channel_id, msg_id)``; ``first_seen_at`` is written once and never touched
again, because it is evidence about when *we* saw the post and a later sweep is
not new evidence.

**Every fetch is logged, including the ones that failed.** Throttle detection
reads ``fetch_log`` (ADR-029), so a fetch that leaves no row is a fetch that can
neither be diagnosed nor counted — which is why a transport error still produces a
row before the exception propagates.

Views and reactions are not columns of ``posts`` (ADR-048). Every stored page hands
them to ``write_samples`` of ``pipeline/metrics.py``, which keeps them in
``post_metrics`` (ADR-155).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import structlog
import yaml
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Channel, ChannelAlias, ChannelGap, FetchLog, Post
from meshbowl.pipeline.metrics import load_reaction_valence, write_samples
from meshbowl.sources.base import ChannelPage, FetchOutcome, RawPost
from meshbowl.sources.throttle import BudgetExhausted, CircuitOpen
from meshbowl.sources.tme_web import (
    ADAPTER_NAME,
    PARSER_VERSION,
    FetchFailed,
    TmeWebAdapter,
    normalize_username,
)

CHANNELS_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "channels.yaml"

log = structlog.get_logger(__name__)


# ------------------------------------------------------------------------------- seed


@dataclass(frozen=True, slots=True)
class SeedChannel:
    """One entry from ``configs/channels.yaml``."""

    username: str
    title: str | None = None
    lang: str = "ru"
    aliases: tuple[str, ...] = ()


def load_seed_channels(path: Path | None = None) -> tuple[SeedChannel, ...]:
    raw = yaml.safe_load((path or CHANNELS_CONFIG).read_text(encoding="utf-8"))
    lang = str(raw.get("lang", "ru"))
    return tuple(
        SeedChannel(
            username=normalize_username(entry["username"]),
            title=entry.get("title"),
            lang=lang,
            aliases=tuple(normalize_username(alias) for alias in entry.get("aliases", ())),
        )
        for entry in raw.get("channels", ())
    )


@dataclass(slots=True)
class SeedReport:
    channels_created: int = 0
    channels_existing: int = 0
    aliases_created: int = 0

    @property
    def channels(self) -> int:
        return self.channels_created + self.channels_existing


async def seed_channels(
    session: AsyncSession, seeds: Sequence[SeedChannel] | None = None
) -> SeedReport:
    """Create the corpus rows the first sweep needs, idempotently.

    The seed file is a starting list, not a source of truth: it supplies the
    usernames to fetch and nothing the crawl can determine for itself. Titles and
    subscriber counts are overwritten by the first page that carries them.
    """
    seeds = list(load_seed_channels() if seeds is None else seeds)
    report = SeedReport()
    for seed in seeds:
        channel = await _channel_by_any_name(session, seed.username)
        if channel is None:
            channel = Channel(
                username=seed.username,
                title=seed.title,
                lang=seed.lang,
                first_seen_at=datetime.now(UTC),
            )
            session.add(channel)
            await session.flush()
            report.channels_created += 1
        else:
            report.channels_existing += 1
        for alias in seed.aliases:
            if await _add_alias(session, channel, alias):
                report.aliases_created += 1
    await session.flush()
    return report


# --------------------------------------------------------------------------- identity


async def _channel_by_any_name(session: AsyncSession, username: str) -> Channel | None:
    """Look a channel up by its canonical username or by any known alias."""
    name = normalize_username(username)
    channel = (
        await session.execute(select(Channel).where(Channel.username == name))
    ).scalar_one_or_none()
    if channel is not None:
        return channel
    alias = (
        await session.execute(select(ChannelAlias).where(ChannelAlias.username == name))
    ).scalar_one_or_none()
    if alias is None:
        return None
    return (
        await session.execute(select(Channel).where(Channel.id == alias.channel_id))
    ).scalar_one_or_none()


async def _add_alias(session: AsyncSession, channel: Channel, username: str) -> bool:
    """Record an alternate username. Returns whether a row was created."""
    name = normalize_username(username)
    if name == channel.username:
        return False
    existing = (
        await session.execute(select(ChannelAlias).where(ChannelAlias.username == name))
    ).scalar_one_or_none()
    if existing is not None:
        return False
    session.add(ChannelAlias(channel_id=channel.id, username=name, created_at=datetime.now(UTC)))
    await session.flush()
    return True


class AliasClash(ValueError):
    """An alias the seed file gives to one channel is already another channel's name."""

    def __init__(self, alias: str, channel: str, holder: str) -> None:
        super().__init__(
            f"alias {alias!r}: the seed file gives it to {channel!r}, but {holder!r} holds it"
        )
        self.alias = alias
        self.channel = channel
        self.holder = holder


async def file_alias(session: AsyncSession, channel: Channel, username: str) -> bool:
    """File an alias, or raise when another channel holds the name (ADR-093).

    ``_add_alias`` leaves a taken name alone and says nothing, which is right for a
    sweep and wrong for ``corpus load``: a skipped alias changes the prompts of that
    channel's posts with no trace. Two ways a name is held: it is the username of
    another channel row, or it is filed as an alias of a different channel. An alias
    already filed under ``channel`` is left alone.
    """
    name = normalize_username(username)
    if name == channel.username:
        return False
    other = (
        await session.execute(select(Channel).where(Channel.username == name))
    ).scalar_one_or_none()
    if other is not None:
        raise AliasClash(name, channel.username, other.username)
    existing = (
        await session.execute(select(ChannelAlias).where(ChannelAlias.username == name))
    ).scalar_one_or_none()
    if existing is not None and existing.channel_id != channel.id:
        holder = (
            await session.execute(select(Channel.username).where(Channel.id == existing.channel_id))
        ).scalar_one()
        raise AliasClash(name, channel.username, holder)
    return await _add_alias(session, channel, name)


async def resolve_channel(session: AsyncSession, page: ChannelPage) -> Channel:
    """Find or create the channel this page actually belongs to (ADR-022).

    A page fetched under an alias must not create a second channel row: that would
    duplicate every post and double the channel's weight in cross-channel
    coverage. If the alias was seeded as a channel of its own — as ``zadrot`` and
    ``d_code`` are in the seed file — the row is renamed to the canonical username
    and the seeded name becomes an alias.
    """
    canonical = page.canonical_username
    channel = await _channel_by_any_name(session, canonical)
    if channel is None and page.is_alias:
        channel = await _channel_by_any_name(session, page.requested_username)
        if channel is not None:
            log.info(
                "channel_renamed_to_canonical",
                seeded_as=channel.username,
                canonical=canonical,
            )
            channel.username = canonical
    if channel is None:
        channel = Channel(
            username=canonical,
            title=page.title,
            first_seen_at=datetime.now(UTC),
        )
        session.add(channel)
        await session.flush()

    if page.title:
        channel.title = page.title
    if page.subscribers is not None:
        channel.subscribers = page.subscribers
        channel.subscribers_is_rounded = page.subscribers_is_rounded
    if page.is_alias:
        await _add_alias(session, channel, page.requested_username)
    await session.flush()
    return channel


# ------------------------------------------------------------------------------ posts


@dataclass(slots=True)
class UpsertReport:
    seen: int = 0
    inserted: int = 0
    updated: int = 0


# Russian law requires an ``erid`` token on a paid post, so ad detection is a
# regex rather than a judgement (ADR-014). The token appears as ``erid:`` in body
# text and as ``erid=`` in a link query string; 4 of the 8 in the seed fixtures
# appear only in a link, so both are scanned (ADR-049).
_ERID_RE = re.compile(r"erid\s*[:=]\s*([A-Za-z0-9_-]{6,64})", re.IGNORECASE)


def find_erid(post: RawPost) -> str | None:
    """The first ``erid`` token in the body text, else in a link. ``None`` if none.

    Text wins over links because a post carrying both states its own token in the
    body and merely passes a different one through to the advertiser's landing page.
    """
    for haystack in (post.text or "", *post.links):
        match = _ERID_RE.search(haystack)
        if match is not None:
            return match.group(1)
    return None


def content_sha256(post: RawPost) -> str:
    """Hash the parsed fields the canonicalizer reads (ADR-048).

    Views and reactions are excluded on purpose: they move constantly and belong
    to ``post_metrics``, where ``write_samples`` puts them (ADR-155). Serialization
    is sorted and separator-fixed, so the same content always produces the same
    digest.
    """
    payload = json.dumps(
        {
            "text": post.text,
            "links": post.links,
            "media_kinds": post.media_kinds,
            "is_forward": post.is_forward,
            "fwd_from_username": post.fwd_from_username,
            "fwd_from_msg_id": post.fwd_from_msg_id,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _post_values(channel_id: int, post: RawPost, first_seen_at: datetime) -> dict[str, object]:
    erid = find_erid(post)
    return {
        "channel_id": channel_id,
        "msg_id": post.msg_id,
        "url": post.url,
        "published_at": post.published_at,
        "edited_at": post.edited_at,
        "first_seen_at": first_seen_at,
        "text": post.text,
        "text_len": post.text_len,
        "has_media": post.has_media,
        # Empty containers, never ``None``: SQLAlchemy writes a Python ``None``
        # into a JSONB column as the JSON scalar ``null``, which is not SQL NULL —
        # ``links IS NULL`` would then match nothing and ``jsonb_array_length``
        # would fail on those rows. The parser always knows what it found, so an
        # empty array is also the truer statement.
        "media_kinds": post.media_kinds,
        "is_forward": post.is_forward,
        "fwd_from_username": post.fwd_from_username,
        "fwd_from_msg_id": post.fwd_from_msg_id,
        "links": post.links,
        # Recomputed on every sweep, so a post still on the page picks up a pattern
        # change without a backfill (ADR-049).
        "is_ad": erid is not None,
        "erid": erid,
        "source_adapter": ADAPTER_NAME,
        "raw_html_sha256": post.raw_sha256,
        "content_sha256": content_sha256(post),
        "parser_version": PARSER_VERSION,
    }


async def upsert_posts(
    session: AsyncSession,
    channel: Channel,
    posts: Iterable[RawPost],
    *,
    now: datetime | None = None,
) -> UpsertReport:
    """Store a page of posts, updating the ones already there.

    ``first_seen_at`` is deliberately excluded from the update: it records when the
    crawler first saw the post, and re-reading it on the next sweep does not change
    that. Nothing else in the row is protected, because a post can genuinely be
    edited between sweeps.
    """
    rows = [_post_values(channel.id, post, now or datetime.now(UTC)) for post in posts]
    report = UpsertReport(seen=len(rows))
    if not rows:
        return report

    # The stored content hash rides along with the known-ids query rather than
    # costing a second round trip (ADR-048).
    known = {
        msg_id: stored
        for msg_id, stored in (
            await session.execute(
                select(Post.msg_id, Post.content_sha256).where(
                    Post.channel_id == channel.id,
                    Post.msg_id.in_([row["msg_id"] for row in rows]),
                )
            )
        ).all()
    }

    def changed(row: dict[str, object]) -> bool:
        """Did this post's content move since we stored it?

        A NULL stored hash is a row written before ADR-048. It is filled in below,
        but it says nothing about whether the content changed, so it must not
        re-queue the post and re-canonicalize the whole corpus.
        """
        stored = known.get(cast(int, row["msg_id"]))
        return stored is not None and stored != row["content_sha256"]

    groups = [
        ([row for row in rows if not changed(row)], False),
        ([row for row in rows if changed(row)], True),
    ]
    protected = {"channel_id", "msg_id", "first_seen_at"}
    for group, requeue in groups:
        if not group:
            continue
        statement = insert(Post).values(group)
        updates: dict[str, object] = {
            column: statement.excluded[column] for column in group[0] if column not in protected
        }
        if requeue:
            # Fresh text with a stale ``canonicalized_at`` would leave news items
            # derived from the old text sitting in the database looking current.
            updates["canonicalized_at"] = None
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[Post.channel_id, Post.msg_id], set_=updates
            )
        )

    report.updated = len(known)
    report.inserted = len(rows) - len(known)
    return report


async def log_fetch(
    session: AsyncSession,
    outcome: FetchOutcome,
    *,
    channel_id: int | None = None,
    now: datetime | None = None,
) -> None:
    session.add(
        FetchLog(
            channel_id=channel_id,
            url=outcome.url,
            status_code=outcome.status_code,
            bytes=outcome.bytes,
            duration_ms=outcome.duration_ms,
            posts_parsed=outcome.posts_parsed,
            parser_version=PARSER_VERSION,
            throttle_signal=outcome.throttle_signal,
            error=outcome.error,
            created_at=now or datetime.now(UTC),
        )
    )
    await session.flush()


async def highest_stored_msg_id(session: AsyncSession, channel_id: int) -> int | None:
    return (
        await session.execute(select(func.max(Post.msg_id)).where(Post.channel_id == channel_id))
    ).scalar_one()


# --------------------------------------------------------------------------- collector


GAP_STALLED_LIMIT = 3
"""Sweeps in a row without progress before a gap is abandoned (ADR-109)."""

GAP_ABANDONED = "gap_abandoned"


@dataclass(slots=True)
class ChannelResult:
    """What one channel's collection did, whether or not it got that far."""

    requested: str
    canonical: str | None = None
    pages: int = 0
    posts_seen: int = 0
    inserted: int = 0
    updated: int = 0
    #: The ``post_metrics`` rows this sweep really inserted, not the ones it tried (ADR-155).
    samples: int = 0
    throttle_signals: list[str] = field(default_factory=list)
    skipped: str | None = None
    error: str | None = None
    # What this sweep did to the channel's gaps, and what is left (ADR-106).
    gaps_opened: int = 0
    gaps_closed: int = 0
    gaps_abandoned: int = 0
    gaps_open: int = 0
    oldest_gap_opened_at: datetime | None = None

    @property
    def ok(self) -> bool:
        return self.skipped is None and self.error is None


@dataclass(slots=True)
class SweepReport:
    started_at: datetime
    finished_at: datetime | None = None
    channels: list[ChannelResult] = field(default_factory=list)

    @property
    def inserted(self) -> int:
        return sum(result.inserted for result in self.channels)

    @property
    def updated(self) -> int:
        return sum(result.updated for result in self.channels)

    @property
    def samples(self) -> int:
        return sum(result.samples for result in self.channels)

    @property
    def pages(self) -> int:
        return sum(result.pages for result in self.channels)

    @property
    def failed(self) -> list[ChannelResult]:
        return [result for result in self.channels if not result.ok]

    @property
    def with_open_gap(self) -> list[ChannelResult]:
        """An open gap is a normal state, not a failure, so it is counted apart."""
        return [result for result in self.channels if result.gaps_open]


async def newest_gap(session: AsyncSession, channel_id: int) -> ChannelGap | None:
    """The gap with the highest cursor: the one that joins the newest posts (ADR-108)."""
    return (
        await session.execute(
            select(ChannelGap)
            .where(ChannelGap.channel_id == channel_id)
            .order_by(ChannelGap.before_msg_id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


class Collector:
    """Drives the adapter over a list of usernames and stores what comes back.

    ``valence`` is the table ``write_samples`` weighs reactions with. Without one it is
    read from ``configs/ranking.yaml`` here, which is before the first request, so a bad
    table never fails the transaction of a page (ADR-155).
    """

    def __init__(
        self,
        adapter: TmeWebAdapter,
        session: AsyncSession,
        *,
        max_pages: int = 1,
        valence: Mapping[str, float] | None = None,
    ) -> None:
        self._adapter = adapter
        self._session = session
        self.max_pages = max_pages
        self._valence = load_reaction_valence() if valence is None else valence

    async def collect_channel(
        self, username: str, *, max_pages: int | None = None
    ) -> ChannelResult:
        """Collect a channel in two passes, storing as it goes (ADR-106).

        **Pass 1, new posts.** From the newest page backwards, until a page goes at
        or below the highest message id stored before this sweep. At a 30-minute
        cadence one page covers every channel in the corpus (ADR-030). A pass that
        stops before that point — the page limit, a throttle signal, an open breaker,
        a spent budget, a failed fetch — leaves posts unrequested under the ones it
        stored, and the next sweep would stop on its first page and never ask for
        them. So the stop is written down as a ``channel_gaps`` row.

        **Pass 2, the saved gaps.** Pages back from the cursor of the newest gap
        until a page goes at or below that gap's floor, then takes the next gap. It
        does not run when the source stopped pass 1: after that no further request
        is made for the channel in this sweep (ADR-108).

        ``max_pages`` bounds each pass separately, so the default of 1 is at most one
        page of new posts and one page of gaps.
        """
        budget = self.max_pages if max_pages is None else max_pages
        result = ChannelResult(requested=normalize_username(username))

        channel, stopped_by_source = await self._collect_new_posts(result, budget)
        if channel is not None and not stopped_by_source:
            await self._close_gaps(result, channel, budget)
        await self._count_open_gaps(result, channel)
        return result

    async def _fetch(
        self, result: ChannelResult, before: int | None, channel: Channel | None
    ) -> ChannelPage | None:
        """One page, or ``None`` when no request may go out, none was answered, or
        the answer was an HTTP error status.

        ``result`` then says which of the four it was. A failed fetch still leaves
        its ``fetch_log`` row.
        """
        try:
            page = await self._adapter.fetch_page(result.requested, before)
        except CircuitOpen as exc:
            result.skipped = f"circuit_open:{exc.retry_after_s:.0f}s"
            return None
        except BudgetExhausted as exc:
            result.skipped = f"budget_exhausted:{exc.spent}"
            return None
        except FetchFailed as exc:
            failed = exc.outcome
        else:
            if page.outcome.status_code == 200 or page.outcome.throttle_signal:
                return page
            # An HTTP error status without a throttle signal, so not a 429 or a 403:
            # a 404 or a 500 does not prove throttling, and it says nothing about a
            # gap either. It is a failed fetch, not a page (ADR-119).
            failed = page.outcome
        await log_fetch(
            self._session,
            failed,
            channel_id=channel.id if channel is not None else None,
        )
        result.error = failed.error
        return None

    async def _store(self, result: ChannelResult, channel: Channel, page: ChannelPage) -> None:
        """Store and log one page, the same way in both passes.

        The samples are written in the transaction of their page, so the views and
        reactions of a channel commit together with its posts (ADR-155).
        """
        stored = await upsert_posts(self._session, channel, page.posts)
        result.pages += 1
        result.posts_seen += stored.seen
        result.inserted += stored.inserted
        result.updated += stored.updated
        result.samples += await write_samples(
            self._session,
            channel.id,
            page.posts,
            captured_at=page.fetched_at,
            valence=self._valence,
        )
        await log_fetch(self._session, page.outcome, channel_id=channel.id)
        if page.outcome.throttle_signal:
            result.throttle_signals.append(page.outcome.throttle_signal)

    async def _collect_new_posts(
        self, result: ChannelResult, budget: int
    ) -> tuple[Channel | None, bool]:
        """Pass 1. Returns the channel, once a page named it, and whether the source
        stopped the pass.

        The pass ends in one of three ways: finished, cut by the page limit, or
        stopped by the source. Only the first leaves nothing unrequested.
        """
        # Also the last good cursor: the ``next_before`` of the last page that held
        # posts, and nothing at all while no page has.
        before: int | None = None
        channel: Channel | None = None
        highest_known: int | None = None
        finished = stopped_by_source = False

        for _ in range(budget):
            page = await self._fetch(result, before, channel)
            if page is None:
                stopped_by_source = True
                break
            if channel is None:
                channel = await resolve_channel(self._session, page)
                result.canonical = channel.username
                highest_known = await highest_stored_msg_id(self._session, channel.id)

            await self._store(result, channel, page)
            cursor = page.next_before
            if cursor is not None:
                before = cursor
            # A page without posts gives no cursor to go on from, and it always
            # carries a throttle signal: a 200 without posts, a 429 and a 403 all
            # do. An HTTP error status without one never gets here: ``_fetch``
            # handles it as a failed fetch (ADR-119).
            if page.outcome.throttle_signal or cursor is None:
                stopped_by_source = True
                break
            # "At or below", not "contains": the post with that id may be deleted.
            if highest_known is not None and cursor <= highest_known:
                finished = True
                break

        # A first contact opens nothing: there is nothing stored under it to join.
        # Rows that already exist are never changed by a new cut (ADR-107).
        if (
            channel is not None
            and highest_known is not None
            and not finished
            and before is not None
            and before > highest_known
        ):
            self._session.add(
                ChannelGap(
                    channel_id=channel.id,
                    before_msg_id=before,
                    floor_msg_id=highest_known,
                    stalled=0,
                    opened_at=datetime.now(UTC),
                )
            )
            await self._session.flush()
            result.gaps_opened += 1
            log.info(
                "sweep_gap_opened", channel=channel.username, cursor=before, floor=highest_known
            )
        return channel, stopped_by_source

    async def _close_gaps(self, result: ChannelResult, channel: Channel, budget: int) -> None:
        """Pass 2. Page back through the saved gaps, newest first (ADR-108)."""
        for _ in range(budget):
            gap = await newest_gap(self._session, channel.id)
            if gap is None:
                return
            cursor, floor = gap.before_msg_id, gap.floor_msg_id
            page = await self._fetch(result, cursor, channel)
            if page is None:
                # An open breaker, a spent budget or a failed fetch says nothing
                # about the gap, so ``stalled`` stays as it was (ADR-109).
                return
            await self._store(result, channel, page)

            reached = page.next_before
            if reached is None or reached >= cursor:
                # No progress. The cursor never moves up.
                gap.stalled += 1
                if gap.stalled >= GAP_STALLED_LIMIT:
                    await self._session.delete(gap)
                    result.gaps_abandoned += 1
                    result.error = GAP_ABANDONED
                    log.warning(
                        "sweep_gap_abandoned", channel=channel.username, cursor=cursor, floor=floor
                    )
                await self._session.flush()
                return
            if reached <= floor:
                await self._session.delete(gap)
                result.gaps_closed += 1
                log.info("sweep_gap_closed", channel=channel.username, cursor=cursor, floor=floor)
            else:
                gap.before_msg_id = reached
                gap.stalled = 0
            await self._session.flush()
            if page.outcome.throttle_signal:
                return

    async def _count_open_gaps(self, result: ChannelResult, channel: Channel | None) -> None:
        """What is left for the operator's line: how many gaps, and since when."""
        if channel is None:
            # Stopped before the first page. Its gaps are still there to report.
            channel = await _channel_by_any_name(self._session, result.requested)
            if channel is None:
                return
        result.gaps_open, result.oldest_gap_opened_at = (
            await self._session.execute(
                select(func.count(), func.min(ChannelGap.opened_at)).where(
                    ChannelGap.channel_id == channel.id
                )
            )
        ).one()

    async def sweep(
        self, usernames: Sequence[str] | None = None, *, max_pages: int | None = None
    ) -> SweepReport:
        """Collect every active channel, one at a time, at the configured rate.

        The session is committed after each channel, so an exception loses only the
        channel it happened in (ADR-118). It is not caught: it still stops the sweep.
        """
        report = SweepReport(started_at=datetime.now(UTC))
        names = list(usernames) if usernames is not None else await self._active_usernames()
        for name in names:
            result = await self.collect_channel(name, max_pages=max_pages)
            # ``collect_channel`` does not commit, so the posts, the ``fetch_log`` rows
            # and the gap rows of one channel still commit together.
            await self._session.commit()
            report.channels.append(result)
            log.info(
                "channel_collected",
                requested=result.requested,
                canonical=result.canonical,
                pages=result.pages,
                inserted=result.inserted,
                updated=result.updated,
                skipped=result.skipped,
                error=result.error,
            )
        report.finished_at = datetime.now(UTC)
        return report

    async def _active_usernames(self) -> list[str]:
        rows = await self._session.execute(
            select(Channel.username).where(Channel.is_active).order_by(Channel.username)
        )
        return list(rows.scalars().all())
