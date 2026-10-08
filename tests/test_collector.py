"""Collector against a real database.

Each test runs inside a transaction that is rolled back, so the suite needs the
compose stack up but leaves nothing behind. Postgres is not optional here on
purpose: the upsert is a ``ON CONFLICT`` statement and the identity rules are
unique constraints, neither of which an in-memory stand-in would actually test.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from meshbowl.cli import _print_sweep, build_parser, cmd_sweep
from meshbowl.db.models import Channel, ChannelAlias, ChannelGap, FetchLog, Post, PostMetric
from meshbowl.pipeline.collector import (
    GAP_ABANDONED,
    GAP_STALLED_LIMIT,
    ChannelResult,
    Collector,
    SeedChannel,
    SweepReport,
    content_sha256,
    find_erid,
    load_seed_channels,
    resolve_channel,
    seed_channels,
    upsert_posts,
)
from meshbowl.sources.throttle import (
    BreakerStore,
    CircuitBreaker,
    MemoryBreakerStore,
    ScrapeLimits,
    ThrottleSignal,
    TokenBucket,
)
from meshbowl.sources.tme_web import (
    PARSER_VERSION,
    TmeWebAdapter,
    make_client,
    parse_channel_page,
)
from tests.conftest import TME_FIXTURES, load_fixture

NOW = datetime(2026, 9, 24, 20, 0, tzinfo=UTC)


def page(username: str, **kwargs):
    return parse_channel_page(
        load_fixture(username),
        requested_username=username,
        url=f"https://t.me/s/{username}",
        fetched_at=NOW,
        **kwargs,
    )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def adapter_over(
    handler,
    *,
    limits: ScrapeLimits | None = None,
    clock: FakeClock | None = None,
    store: BreakerStore | None = None,
) -> TmeWebAdapter:
    """The fake adapter. ``clock`` and ``store`` are given when a test has to move
    the time or open the breaker from outside, as a second process would."""
    clock = clock or FakeClock()
    limits = limits or ScrapeLimits()
    return TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(handler)),
        limits=limits,
        bucket=TokenBucket(limits.sweep_per_s, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(
            store or MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW
        ),
        now=lambda: NOW,
        monotonic=clock,
    )


def serve_fixtures(request: httpx.Request) -> httpx.Response:
    username = request.url.path.removeprefix("/s/")
    return httpx.Response(200, text=load_fixture(username))


async def count(session: AsyncSession, model, *where) -> int:
    statement = select(func.count()).select_from(model)
    if where:
        statement = statement.where(*where)
    return (await session.execute(statement)).scalar_one()


# --------------------------------------------------------------------------------- seed


def test_the_seed_file_holds_fourteen_channels_and_two_alias_pairs() -> None:
    seeds = load_seed_channels()
    with_aliases = {seed.username: seed.aliases for seed in seeds if seed.aliases}

    assert len(seeds) == 14
    assert with_aliases == {"remedia": ("zadrot",), "kod_ru": ("d_code",)}
    assert all(seed.username == seed.username.lower() for seed in seeds)
    assert "ipumpbrain" in {seed.username for seed in seeds}  # iPumpBrain, lowercased


async def test_seeding_creates_the_corpus_and_is_idempotent(session: AsyncSession) -> None:
    first = await seed_channels(session)
    second = await seed_channels(session)

    assert (first.channels_created, first.aliases_created) == (14, 2)
    assert (second.channels_created, second.aliases_created) == (0, 0)
    assert second.channels_existing == 14
    assert await count(session, Channel) == 14
    assert await count(session, ChannelAlias) == 2


async def test_seeding_reaches_a_channel_through_its_alias(session: AsyncSession) -> None:
    await seed_channels(session, [SeedChannel(username="remedia", aliases=("zadrot",))])
    again = await seed_channels(session, [SeedChannel(username="zadrot")])

    assert again.channels_created == 0
    assert await count(session, Channel) == 1


# ----------------------------------------------------------------------------- identity


async def test_an_alias_page_does_not_create_a_second_channel(session: AsyncSession) -> None:
    """The regression: ingesting both names duplicates every post (ADR-022)."""
    direct = await resolve_channel(session, page("remedia"))
    via_alias = await resolve_channel(session, page("zadrot"))

    assert via_alias.id == direct.id
    assert via_alias.username == "remedia"
    assert await count(session, Channel) == 1
    aliases = (await session.execute(select(ChannelAlias.username))).scalars().all()
    assert list(aliases) == ["zadrot"]


async def test_a_channel_seeded_under_its_alias_is_renamed_not_duplicated(
    session: AsyncSession,
) -> None:
    """``zadrot`` and ``d_code`` are in the seed file as if they were channels."""
    await seed_channels(session, [SeedChannel(username="zadrot", title="Рестарт")])

    channel = await resolve_channel(session, page("zadrot"))

    assert channel.username == "remedia"
    assert await count(session, Channel) == 1
    assert await count(session, ChannelAlias, ChannelAlias.username == "zadrot") == 1


async def test_both_alias_pairs_collapse_to_one_channel_each(session: AsyncSession) -> None:
    await seed_channels(session)
    for username in ("zadrot", "remedia", "d_code", "kod_ru"):
        await resolve_channel(session, page(username))

    names = set((await session.execute(select(Channel.username))).scalars().all())

    assert await count(session, Channel) == 14
    assert {"remedia", "kod_ru"} <= names
    assert not {"zadrot", "d_code"} & names


async def test_resolution_takes_title_and_subscribers_from_the_page(
    session: AsyncSession,
) -> None:
    channel = await resolve_channel(session, page("exploitex"))

    assert channel.title == "Эксплойт"
    assert channel.subscribers == 2_050_000
    assert channel.subscribers_is_rounded is True
    assert channel.first_seen_at is not None


# -------------------------------------------------------------------------------- posts


async def test_posts_are_stored_with_everything_the_parser_found(
    session: AsyncSession,
) -> None:
    parsed = page("cyberpolice_rus")
    channel = await resolve_channel(session, parsed)

    report = await upsert_posts(session, channel, parsed.posts, now=NOW)

    assert (report.seen, report.inserted, report.updated) == (10, 10, 0)
    stored = (
        (
            await session.execute(
                select(Post).where(Post.channel_id == channel.id).order_by(Post.msg_id)
            )
        )
        .scalars()
        .all()
    )
    assert [post.msg_id for post in stored] == [post.msg_id for post in parsed.posts]
    assert all(post.source_adapter == "tme_web" for post in stored)
    assert all(post.parser_version == PARSER_VERSION for post in stored)
    assert all(post.text_len == len(post.text or "") for post in stored)
    assert all(post.first_seen_at == NOW for post in stored)

    forward = next(post for post in stored if post.is_forward)
    assert forward.fwd_from_username is not None
    assert forward.fwd_from_msg_id is not None


async def test_jsonb_columns_hold_containers_postgres_can_query(
    session: AsyncSession,
) -> None:
    """A post with no links and no media must still store an array and an object.

    SQLAlchemy writes a Python ``None`` into JSONB as the JSON scalar ``null``,
    which is not SQL NULL: ``links IS NULL`` matches nothing and
    ``jsonb_array_length`` raises on those rows. This asserts the queries work.
    """
    parsed = page("yandex")
    channel = await resolve_channel(session, parsed)
    bare = replace(parsed.posts[0], links=[], media_kinds={}, has_media=False)

    await upsert_posts(session, channel, [bare], now=NOW)

    lengths = await session.execute(
        select(func.jsonb_array_length(Post.links)).where(Post.channel_id == channel.id)
    )
    assert list(lengths.scalars().all()) == [0]
    stored = (await session.execute(select(Post))).scalar_one()
    assert stored.links == []
    assert stored.media_kinds == {}
    assert await count(session, Post, Post.links.is_(None)) == 0


async def test_a_second_sweep_updates_instead_of_duplicating(session: AsyncSession) -> None:
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)

    again = await upsert_posts(session, channel, parsed.posts, now=NOW)

    assert (again.inserted, again.updated) == (0, 9)
    assert await count(session, Post) == 9


async def test_first_seen_at_survives_a_later_sweep(session: AsyncSession) -> None:
    """It records when the crawler saw the post, not when it last looked."""
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)

    later = datetime(2026, 9, 25, 8, 0, tzinfo=UTC)
    await upsert_posts(session, channel, parsed.posts, now=later)

    seen = set((await session.execute(select(Post.first_seen_at))).scalars().all())
    assert seen == {NOW}


async def test_an_edited_post_is_overwritten(session: AsyncSession) -> None:
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)
    original = parsed.posts[0]

    await upsert_posts(session, channel, [replace(original, text="переписали")], now=NOW)

    stored = (
        await session.execute(
            select(Post).where(Post.channel_id == channel.id, Post.msg_id == original.msg_id)
        )
    ).scalar_one()
    assert stored.text == "переписали"
    assert stored.text_len == len("переписали")


# -------------------------------------------------------------------------- ads


# Every paid post in the 16 fixtures, and the token it carries. The two
# `whackdoor` entries are the interesting pair: 31679 holds one token in its body
# and a different one in a link, and the body wins (ADR-049).
FIXTURE_ERIDS = {
    ("concertzaal", 18839): "awjbXmhZfK1Ks9BJAQJKBAU8DD1W1x18iSPyXkSCyfa",
    ("exploitex", 36862): "2Vtzqvp6JMa",
    ("neuraldvig", 11640): "2VfnxwrSvaY",
    ("neuraldvig", 11647): "2SDnjee7Ho1",
    ("remedia", 23407): "2Vtzqvm8Knt",
    ("whackdoor", 31679): "2Vtzquze2Ng",
    ("whackdoor", 31688): "2VtzquZvQkb",
}


def test_every_ad_in_the_fixtures_is_flagged_and_no_other_post_is() -> None:
    """``zadrot`` carries the same post as ``remedia/23407`` and must agree: an ad
    is a property of the post, not of the username it was fetched under."""
    found = {}
    scanned = 0
    for username in TME_FIXTURES:
        for post in page(username).posts:
            scanned += 1
            token = find_erid(post)
            if token is not None:
                found[(post.canonical_username, post.msg_id)] = token

    assert scanned == 214
    assert found == FIXTURE_ERIDS


async def test_the_collector_stores_is_ad_and_the_token(session: AsyncSession) -> None:
    parsed = page("whackdoor")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)

    flagged = {
        (row.msg_id, row.erid)
        for row in (
            await session.execute(select(Post).where(Post.is_ad, Post.channel_id == channel.id))
        )
        .scalars()
        .all()
    }
    assert flagged == {(31679, "2Vtzquze2Ng"), (31688, "2VtzquZvQkb")}
    assert await count(session, Post) == 13


# ------------------------------------------------------------------- content changes


async def stored_post(session: AsyncSession, channel: Channel, msg_id: int) -> Post:
    """Read the row as the database holds it.

    ``populate_existing`` is the point: ``upsert_posts`` writes through a Core
    statement, which leaves the identity map untouched. Without it these tests
    would assert against the object they just edited in memory.
    """
    return (
        await session.execute(
            select(Post)
            .where(Post.channel_id == channel.id, Post.msg_id == msg_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()


def test_a_changed_view_count_alone_leaves_the_content_hash_alone() -> None:
    """Views belong to ``post_metrics`` and move constantly (ADR-048). A hash that
    followed them would re-queue every post on every sweep."""
    post = page("provod").posts[0]

    busier = replace(post, views=post.views + 9000 if post.views else 9000)

    assert content_sha256(busier) == content_sha256(post)


def test_the_alias_pairs_hash_their_shared_posts_identically() -> None:
    """``remedia``/``zadrot`` and ``kod_ru``/``d_code`` are the only case where the
    same posts were fetched twice, so they are the one natural experiment available
    for a hash that must ignore per-fetch noise."""
    equal = shared = 0
    for left, right in (("remedia", "zadrot"), ("kod_ru", "d_code")):
        by_id = [{post.msg_id: post for post in page(name).posts} for name in (left, right)]
        for msg_id in set(by_id[0]) & set(by_id[1]):
            shared += 1
            equal += content_sha256(by_id[0][msg_id]) == content_sha256(by_id[1][msg_id])

    assert (equal, shared) == (35, 35)


async def test_unchanged_content_keeps_its_canonicalization(session: AsyncSession) -> None:
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)
    post = parsed.posts[0]
    (await stored_post(session, channel, post.msg_id)).canonicalized_at = NOW
    await session.flush()

    await upsert_posts(session, channel, parsed.posts, now=NOW)

    assert (await stored_post(session, channel, post.msg_id)).canonicalized_at == NOW


async def test_changed_text_re_queues_the_post_for_canonicalization(
    session: AsyncSession,
) -> None:
    """Otherwise the row keeps fresh text and a stale ``canonicalized_at``, and the
    news items derived from the old text stay in the database looking current."""
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)
    post = parsed.posts[0]
    (await stored_post(session, channel, post.msg_id)).canonicalized_at = NOW
    await session.flush()

    await upsert_posts(session, channel, [replace(post, text="переписали")], now=NOW)

    row = await stored_post(session, channel, post.msg_id)
    assert row.canonicalized_at is None
    assert row.content_sha256 == content_sha256(replace(post, text="переписали"))


async def test_a_null_stored_hash_is_filled_without_re_queueing(session: AsyncSession) -> None:
    """A row written before ADR-048 says nothing about whether it changed, so a
    backfill must not re-canonicalize the whole corpus."""
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)
    post = parsed.posts[0]
    row = await stored_post(session, channel, post.msg_id)
    row.canonicalized_at, row.content_sha256 = NOW, None
    await session.flush()

    await upsert_posts(session, channel, parsed.posts, now=NOW)

    row = await stored_post(session, channel, post.msg_id)
    assert row.canonicalized_at == NOW
    assert row.content_sha256 == content_sha256(post)


async def test_the_same_message_id_cannot_belong_to_one_channel_twice(
    session: AsyncSession,
) -> None:
    parsed = page("provod")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(
                Post(
                    channel_id=channel.id,
                    msg_id=parsed.posts[0].msg_id,
                    url="https://t.me/provod/1",
                    published_at=NOW,
                    first_seen_at=NOW,
                )
            )
            await session.flush()

    assert await count(session, Post) == 9


# ---------------------------------------------------------------------------- the sweep


async def test_a_sweep_stores_posts_and_logs_every_fetch(session: AsyncSession) -> None:
    await seed_channels(session)
    adapter = adapter_over(serve_fixtures)

    async with adapter:
        report = await Collector(adapter, session).sweep()

    assert len(report.channels) == 14
    assert report.failed == []
    assert report.pages == 14
    assert report.inserted == await count(session, Post)
    assert await count(session, FetchLog) == 14
    assert all(row.posts_parsed > 0 for row in (await session.execute(select(FetchLog))).scalars())


async def test_a_sweep_of_the_whole_corpus_stores_every_post_once(
    session: AsyncSession,
) -> None:
    """The 16 supplied usernames are 14 channels, and a sweep fetches channels.

    The fixtures hold 214 widgets, 35 of which are the ``zadrot`` and ``d_code``
    pages re-serving posts that belong to ``remedia`` and ``kod_ru``. A sweep never
    asks for an alias, so the corpus is 179 distinct posts — and it stays 179 when
    the sweep runs again.
    """
    await seed_channels(session)
    adapter = adapter_over(serve_fixtures)

    async with adapter:
        first = await Collector(adapter, session).sweep()
        second = await Collector(adapter, session).sweep()

    assert first.inserted == 179
    assert second.inserted == 0
    assert second.updated == 179
    assert await count(session, Post) == 179
    assert await count(session, Channel) == 14


async def test_a_sweep_visits_a_channel_by_its_canonical_name(session: AsyncSession) -> None:
    """After the first contact, the alias is history: it is not fetched again."""
    requested: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path.removeprefix("/s/"))
        return serve_fixtures(request)

    await seed_channels(session, [SeedChannel(username="zadrot", aliases=())])
    adapter = adapter_over(record)
    async with adapter:
        await Collector(adapter, session).sweep()
        await Collector(adapter, session).sweep()

    assert requested == ["zadrot", "remedia"]


async def test_a_blocked_fetch_is_logged_and_the_rest_of_the_sweep_stops(
    session: AsyncSession,
) -> None:
    def blocked(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="slow down")

    await seed_channels(session)
    adapter = adapter_over(blocked)
    async with adapter:
        report = await Collector(adapter, session).sweep()

    first, *rest = report.channels
    assert first.throttle_signals == [ThrottleSignal.RATE_LIMITED]
    assert all(result.skipped is not None and "circuit_open" in result.skipped for result in rest)
    assert await count(session, Post) == 0
    logged = (await session.execute(select(FetchLog))).scalars().all()
    assert [(row.status_code, row.throttle_signal) for row in logged] == [
        (429, ThrottleSignal.RATE_LIMITED)
    ]


async def test_a_transport_error_still_leaves_a_fetch_log_row(session: AsyncSession) -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    await seed_channels(session, [SeedChannel(username="provod")])
    adapter = adapter_over(explode)
    async with adapter:
        report = await Collector(adapter, session).sweep()

    assert report.failed
    row = (await session.execute(select(FetchLog))).scalar_one()
    assert row.status_code is None
    assert row.posts_parsed == 0
    assert row.error is not None and "ConnectError" in row.error


async def test_three_silent_fetches_open_the_breaker_and_only_the_third_is_flagged(
    session: AsyncSession,
) -> None:
    """A row carrying a throttle signal must still mean the breaker opened, so the
    two tolerated failures are logged fully but without one (ADR-050)."""

    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    await seed_channels(session, [SeedChannel(username="provod")])
    adapter = adapter_over(explode)
    async with adapter:
        collector = Collector(adapter, session)
        for _ in range(3):
            assert (await collector.collect_channel("provod")).error is not None

        # The host is now in backoff, so the next sweep does not even reach it.
        fourth = await collector.collect_channel("provod")

    assert fourth.skipped is not None and fourth.skipped.startswith("circuit_open:")

    rows = (await session.execute(select(FetchLog).order_by(FetchLog.id))).scalars().all()
    assert len(rows) == 3  # the skipped fetch never happened, so it logs nothing
    assert [row.status_code for row in rows] == [None, None, None]
    assert all("ConnectError" in (row.error or "") for row in rows)
    assert [row.throttle_signal for row in rows] == [
        None,
        None,
        ThrottleSignal.NO_RESPONSE,
    ]


async def test_paging_back_stops_once_the_ids_are_already_stored(
    session: AsyncSession,
) -> None:
    """One page covers a 30-minute sweep (ADR-030); extra pages are for a first
    contact, and must not walk the whole history on every later sweep."""
    served: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        served.append(str(request.url))
        return serve_fixtures(request)

    parsed = page("exploitex")
    channel = await resolve_channel(session, parsed)
    await upsert_posts(session, channel, parsed.posts, now=NOW)

    adapter = adapter_over(record)
    async with adapter:
        result = await Collector(adapter, session, max_pages=5).collect_channel("exploitex")

    assert result.pages == 1  # the cursor already points into stored history
    assert (result.inserted, result.updated) == (0, 7)
    assert served == ["https://t.me/s/exploitex"]


async def test_a_first_contact_pages_back_until_the_cursor_stops_moving(
    session: AsyncSession,
) -> None:
    """With nothing stored there is no floor, so the budget and the repeated-page
    signal are what bound the walk."""
    served: list[str] = []

    def record(request: httpx.Request) -> httpx.Response:
        served.append(str(request.url))
        return serve_fixtures(request)

    await seed_channels(session, [SeedChannel(username="exploitex")])
    adapter = adapter_over(record)
    async with adapter:
        result = await Collector(adapter, session, max_pages=5).collect_channel("exploitex")

    # The fixture answers every cursor with the same page, which is exactly the
    # soft-block shape of ADR-029: the walk stops rather than looping.
    assert result.pages == 2
    assert result.throttle_signals == [ThrottleSignal.REPEATED_PAGE]
    assert served == ["https://t.me/s/exploitex", "https://t.me/s/exploitex?before=36858"]
    assert result.inserted == 7


# ------------------------------------------------------------------------ the sweep gap
#
# The numbered tests of docs/epics/sweep-gap.md, in its order. The fake channel holds
# plain message ids and serves five to a page, so every cursor below can be worked out
# by hand: with ids 1 to 20 the pages are 16-20, 11-15, 6-10 and 1-5.

HOST = "t.me"

#: One healthy fetch makes the baseline and one slow fetch opens the breaker. Slowness
#: is the only throttle signal a page can carry while it still holds posts and was
#: asked for without a cursor.
QUICK_TO_CALL_SLOW = ScrapeLimits(median_min_samples=1, slow_consecutive=1)


def render_page(
    username: str, msg_ids: list[int], published: Mapping[int, datetime] | None = None
) -> str:
    """A page of bare posts. Each is published at ``NOW``, the moment the fake adapter
    fetches it, unless ``published`` says otherwise."""
    published = published or {}
    widgets = "".join(
        f'<div class="tgme_widget_message" data-post="{username}/{msg_id}">'
        f'<div class="tgme_widget_message_text js-message_text">post {msg_id}</div>'
        f'<a class="tgme_widget_message_date" href="https://t.me/{username}/{msg_id}">'
        f'<time datetime="{published.get(msg_id, NOW).isoformat()}"></time></a>'
        f"</div>"
        for msg_id in msg_ids
    )
    return f'<html><body><main class="tgme_channel_history">{widgets}</main></body></html>'


class FakeChannel:
    """A synthetic channel that pages backwards like ``t.me/s`` and misbehaves on request.

    It owns the clock and the breaker store its adapters are built over. Each sweep
    gets an adapter of its own, as each ``sweep`` command does, while an open breaker
    and the request budget outlive it, as they do in Redis.
    """

    def __init__(self, username: str = "gapped", *, page_size: int = 5) -> None:
        self.username = username
        self.page_size = page_size
        self.ids: set[int] = set()
        #: When a post was published, for the ones that are not as new as the fetch.
        #: A post that is not named here is 0 seconds old and so gets no sample.
        self.published: dict[int, datetime] = {}
        self.clock = FakeClock()
        self.store = MemoryBreakerStore(clock=self.clock)
        #: The cursor of every request, in order. Tests clear it after their setup.
        self.asked: list[int | None] = []
        self.served = 0
        self._script: dict[int, Answer] = {}

    def post(self, first: int, last: int, *, age: timedelta | None = None) -> None:
        self.ids.update(range(first, last + 1))
        if age is not None:
            self.published.update(dict.fromkeys(range(first, last + 1), NOW - age))

    def delete(self, first: int, last: int) -> None:
        self.ids.difference_update(range(first, last + 1))

    def on_request(self, nth: int, answer: Answer) -> None:
        """Answer the ``nth`` request from now with ``answer`` instead of a page."""
        self._script[self.served + nth] = answer

    def page(self, before: int | None) -> httpx.Response:
        ids = sorted(msg_id for msg_id in self.ids if before is None or msg_id < before)
        return httpx.Response(
            200, text=render_page(self.username, ids[-self.page_size :], self.published)
        )

    def __call__(self, request: httpx.Request) -> httpx.Response | Awaitable[httpx.Response]:
        raw = request.url.params.get("before")
        before = None if raw is None else int(raw)
        self.asked.append(before)
        self.served += 1
        answer = self._script.pop(self.served, None)
        return self.page(before) if answer is None else answer(self, request, before)

    def breaker(self) -> CircuitBreaker:
        """The shared breaker, as another process holds it."""
        return CircuitBreaker(self.store, clock=self.clock, now=lambda: NOW)

    def an_hour_later(self) -> None:
        """Longer than any backoff, so a breaker a test opened is closed again."""
        self.clock.now += 3600.0


Answer = Callable[
    [FakeChannel, httpx.Request, int | None], httpx.Response | Awaitable[httpx.Response]
]


def rate_limited(channel: FakeChannel, request: httpx.Request, before: int | None):
    return httpx.Response(429, text="slow down")


def no_route(channel: FakeChannel, request: httpx.Request, before: int | None):
    raise httpx.ConnectError("no route", request=request)


def empty_page(channel: FakeChannel, request: httpx.Request, before: int | None):
    return httpx.Response(200, text=render_page(channel.username, []))


def newest_page_again(channel: FakeChannel, request: httpx.Request, before: int | None):
    """The soft-block shape of ADR-029: the cursor is ignored."""
    return channel.page(None)


def slow_page(channel: FakeChannel, request: httpx.Request, before: int | None):
    channel.clock.now += 1.0
    return channel.page(before)


async def page_while_the_breaker_opens(
    channel: FakeChannel, request: httpx.Request, before: int | None
):
    """A healthy page, and another process trips the breaker while it is on its way."""
    await channel.breaker().trip(HOST, ThrottleSignal.RATE_LIMITED)
    return channel.page(before)


def adapter_for(channel: FakeChannel, limits: ScrapeLimits | None = None) -> TmeWebAdapter:
    return adapter_over(channel, limits=limits, clock=channel.clock, store=channel.store)


async def sweep(
    session: AsyncSession,
    channel: FakeChannel,
    *,
    pages: int = 1,
    limits: ScrapeLimits | None = None,
    adapter: TmeWebAdapter | None = None,
) -> ChannelResult:
    """One sweep of the fake channel. ``adapter`` is given by a test that needs two
    sweeps to share one, and that test closes it."""
    if adapter is not None:
        return await Collector(adapter, session, max_pages=pages).collect_channel(channel.username)
    async with adapter_for(channel, limits) as own:
        return await Collector(own, session, max_pages=pages).collect_channel(channel.username)


async def gaps(session: AsyncSession) -> list[tuple[int, int, int]]:
    """Every gap as (cursor, floor, stalled), newest first."""
    rows = await session.execute(
        select(ChannelGap.before_msg_id, ChannelGap.floor_msg_id, ChannelGap.stalled).order_by(
            ChannelGap.before_msg_id.desc()
        )
    )
    return [tuple(row) for row in rows]


async def stored_ids(session: AsyncSession) -> list[int]:
    return list((await session.execute(select(Post.msg_id).order_by(Post.msg_id))).scalars())


def gap_events(logs: list[dict]) -> list[tuple]:
    """Every gap event as (event, level, channel, cursor, floor)."""
    return [
        (entry["event"], entry["log_level"], entry["channel"], entry["cursor"], entry["floor"])
        for entry in logs
        if entry["event"].startswith("sweep_gap_")
    ]


async def channel_with_stored_posts(session: AsyncSession) -> FakeChannel:
    """Ids 1 to 5 on the channel and in the database, so 5 is the highest stored id."""
    channel = FakeChannel()
    channel.post(1, 5)
    await sweep(session, channel)
    channel.asked.clear()
    return channel


async def channel_with_a_gap(session: AsyncSession, newest: int = 20) -> FakeChannel:
    """Ids 1 to ``newest`` on the channel and one cut sweep behind it.

    That sweep stored the newest page and opened the gap, and its pass 2 took one page
    of it. With 20 ids the gap is left at cursor 11 over floor 5.
    """
    channel = await channel_with_stored_posts(session)
    channel.post(6, newest)
    await sweep(session, channel)
    channel.asked.clear()
    return channel


#: The three stops that are not an answer of the source, and what each leaves in the result.
STOPS = {
    "open_breaker": "circuit_open",
    "spent_budget": "budget_exhausted",
    "failed_fetch": "ConnectError",
}


async def stop_request(channel: FakeChannel, how: str, nth: int) -> ScrapeLimits | None:
    """Arrange that the ``nth`` request from now gets no answer, in one of the three ways.

    Returns the limits the sweep has to run under, when the way needs any.
    """
    if how == "failed_fetch":
        channel.on_request(nth, no_route)
    elif how == "spent_budget":
        # Every request so far was charged to the same store.
        return ScrapeLimits(daily_requests=channel.served + nth - 1)
    elif nth == 1:
        await channel.breaker().trip(HOST, ThrottleSignal.RATE_LIMITED)
    else:
        channel.on_request(nth - 1, page_while_the_breaker_opens)
    return None


def how_it_stopped(result: ChannelResult) -> str:
    return result.skipped or result.error or ""


# -- opening a gap (tests 1 to 8)


async def test_a_sweep_cut_by_the_page_limit_opens_a_gap(session: AsyncSession) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)

    with capture_logs() as logs:
        result = await sweep(session, channel)

    # The one allowed page was 16-20, so the cursor is 16 and the floor is the 5 stored
    # before the sweep. Pass 2 then took one page of it.
    assert result.ok
    assert result.gaps_opened == 1
    assert gap_events(logs) == [("sweep_gap_opened", "info", "gapped", 16, 5)]
    assert await gaps(session) == [(11, 5, 0)]


async def test_a_throttle_signal_on_the_second_page_opens_a_gap(session: AsyncSession) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)
    channel.on_request(2, rate_limited)

    result = await sweep(session, channel, pages=3)

    assert result.throttle_signals == [ThrottleSignal.RATE_LIMITED]
    assert channel.asked == [None, 16]
    assert await gaps(session) == [(16, 5, 0)]


async def test_a_throttled_first_page_above_the_stored_posts_opens_a_gap(
    session: AsyncSession,
) -> None:
    channel = FakeChannel()
    channel.post(1, 5)
    async with adapter_for(channel, QUICK_TO_CALL_SLOW) as adapter:
        await sweep(session, channel, adapter=adapter)
        channel.post(6, 20)
        channel.on_request(1, slow_page)

        result = await sweep(session, channel, pages=3, adapter=adapter)

    # The signal ends the pass by itself: no second request was tried and refused.
    assert result.throttle_signals == [ThrottleSignal.SLOW_RESPONSE]
    assert result.ok
    assert result.pages == 1
    assert await gaps(session) == [(16, 5, 0)]


@pytest.mark.parametrize("how", STOPS)
async def test_a_stop_before_the_second_page_opens_a_gap_at_the_cursor_asked_for(
    session: AsyncSession, how: str
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)
    limits = await stop_request(channel, how, 2)

    result = await sweep(session, channel, pages=3, limits=limits)

    assert STOPS[how] in how_it_stopped(result)
    assert result.pages == 1
    assert await gaps(session) == [(16, 5, 0)]


@pytest.mark.parametrize("how", STOPS)
async def test_a_stop_before_the_first_page_opens_nothing_and_changes_no_gap(
    session: AsyncSession, how: str
) -> None:
    channel = await channel_with_a_gap(session)
    channel.post(21, 30)
    limits = await stop_request(channel, how, 1)

    result = await sweep(session, channel, pages=3, limits=limits)

    assert STOPS[how] in how_it_stopped(result)
    assert result.pages == 0
    assert result.gaps_opened == 0
    assert await gaps(session) == [(11, 5, 0)]
    # No page named the channel in this sweep, and its gap is reported all the same.
    assert result.gaps_open == 1


async def test_a_throttled_first_page_that_reaches_the_stored_posts_opens_nothing(
    session: AsyncSession,
) -> None:
    channel = FakeChannel()
    channel.post(1, 5)
    async with adapter_for(channel, QUICK_TO_CALL_SLOW) as adapter:
        await sweep(session, channel, adapter=adapter)
        channel.post(6, 8)
        channel.on_request(1, slow_page)

        result = await sweep(session, channel, pages=3, adapter=adapter)

    # The page was 4-8: it already goes below the 5 that was stored.
    assert result.throttle_signals == [ThrottleSignal.SLOW_RESPONSE]
    assert result.ok
    assert result.inserted == 3
    assert await gaps(session) == []


async def test_a_first_contact_cut_by_the_page_limit_opens_nothing(session: AsyncSession) -> None:
    channel = FakeChannel()
    channel.post(1, 20)

    result = await sweep(session, channel)

    assert (result.pages, result.inserted) == (1, 5)
    assert result.gaps_opened == 0
    assert await gaps(session) == []


async def test_reaching_the_stored_posts_on_the_last_allowed_page_is_finished(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 12)

    result = await sweep(session, channel, pages=2)

    # Pages 8-12 and 3-7: the second is the last one allowed, and it goes below 5.
    assert channel.asked == [None, 8]
    assert result.gaps_opened == 0
    assert await gaps(session) == []


async def test_a_page_whose_lowest_id_is_the_highest_stored_id_finishes_pass_one(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 9)

    result = await sweep(session, channel, pages=3)

    # The page was 5-9. Two more pages were allowed and none was asked for.
    assert channel.asked == [None]
    assert result.gaps_opened == 0
    assert await gaps(session) == []


async def test_pass_one_finishes_below_the_highest_stored_id_when_that_post_is_gone(
    session: AsyncSession,
) -> None:
    """ "At or below", not "contains": a deleted post is never served again."""
    channel = await channel_with_stored_posts(session)
    channel.delete(5, 5)
    channel.post(6, 12)

    result = await sweep(session, channel, pages=3)

    # Pages 8-12 and 2, 3, 4, 6, 7. No page holds id 5, and the walk still stops.
    assert channel.asked == [None, 8]
    assert result.gaps_opened == 0
    assert await gaps(session) == []


# -- closing a gap (tests 9 to 16)


async def test_after_a_finished_pass_one_the_gap_cursor_moves_by_one_page(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session, newest=30)
    assert await gaps(session) == [(21, 5, 0)]

    result = await sweep(session, channel)

    assert channel.asked == [None, 21]
    assert (result.gaps_opened, result.gaps_closed) == (0, 0)
    assert await gaps(session) == [(16, 5, 0)]


async def test_a_gap_closes_on_the_page_that_goes_at_or_below_its_floor(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session)

    above = await sweep(session, channel)
    after_above = await gaps(session)
    below = await sweep(session, channel)

    # Page 6-10 lands exactly above the floor of 5, so the row stays for one more page.
    assert above.gaps_closed == 0
    assert after_above == [(6, 5, 0)]
    assert below.gaps_closed == 1
    assert await gaps(session) == []
    assert await stored_ids(session) == list(range(1, 21))


async def test_a_page_whose_lowest_id_is_the_floor_closes_the_gap(session: AsyncSession) -> None:
    channel = await channel_with_a_gap(session)
    channel.delete(6, 6)

    result = await sweep(session, channel)

    # The page under cursor 11 is now 5, 7, 8, 9, 10: it reaches the floor exactly.
    assert channel.asked == [None, 11]
    assert result.gaps_closed == 1
    assert await gaps(session) == []


async def test_pass_two_runs_after_a_cut_and_starts_on_the_gap_just_opened(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)

    result = await sweep(session, channel)

    assert channel.asked == [None, 16]
    assert result.pages == 2
    assert await gaps(session) == [(11, 5, 0)]


async def test_pass_two_does_not_run_after_a_stop_by_the_source(session: AsyncSession) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)
    channel.on_request(2, no_route)

    result = await sweep(session, channel, pages=2)

    # One failed fetch leaves the breaker closed, so a third request would have been
    # answered. It was not made, and the gap stands where pass 1 left it.
    assert "ConnectError" in how_it_stopped(result)
    assert channel.asked == [None, 16]
    assert await gaps(session) == [(16, 5, 0)]


async def test_two_pages_are_allowed_in_each_pass(session: AsyncSession) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 40)

    result = await sweep(session, channel, pages=2)

    assert channel.asked == [None, 36, 31, 26]
    assert result.pages == 4
    assert await gaps(session) == [(21, 5, 0)]


async def test_the_newest_gap_is_taken_first_and_the_next_one_when_it_closes(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session)
    channel.post(21, 35)
    await sweep(session, channel)
    assert await gaps(session) == [(26, 20, 0), (11, 5, 0)]
    channel.asked.clear()

    result = await sweep(session, channel, pages=3)

    # Two pages close the gap over 20, and the third goes to the gap over 5.
    assert channel.asked == [None, 26, 21, 11]
    assert (result.gaps_closed, result.gaps_open) == (1, 1)
    assert await gaps(session) == [(6, 5, 0)]


async def test_a_second_cut_makes_a_second_row_and_the_first_keeps_its_cursor(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session)
    channel.post(21, 35)

    result = await sweep(session, channel)

    assert channel.asked == [None, 31]
    assert (result.gaps_opened, result.gaps_open) == (1, 2)
    assert await gaps(session) == [(26, 20, 0), (11, 5, 0)]


@pytest.mark.parametrize("how", STOPS)
async def test_a_stop_in_pass_two_leaves_the_cursor_and_the_stalled_count(
    session: AsyncSession, how: str
) -> None:
    """None of the three says anything about the gap (ADR-109)."""
    channel = await channel_with_a_gap(session)
    (await session.execute(select(ChannelGap))).scalar_one().stalled = 1
    await session.flush()
    limits = await stop_request(channel, how, 2)

    result = await sweep(session, channel, limits=limits)

    assert STOPS[how] in how_it_stopped(result)
    assert result.pages == 1
    assert await gaps(session) == [(11, 5, 1)]


async def test_a_throttled_page_with_posts_in_pass_two_keeps_its_progress_and_ends_the_pass(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session, newest=40)
    assert await gaps(session) == [(31, 5, 0)]
    channel.on_request(2, slow_page)

    result = await sweep(session, channel, pages=3, limits=QUICK_TO_CALL_SLOW)

    # Two more pages were allowed, and neither was asked for or refused.
    assert result.throttle_signals == [ThrottleSignal.SLOW_RESPONSE]
    assert result.ok
    assert channel.asked == [None, 31]
    assert await gaps(session) == [(26, 5, 0)]


# -- a gap that cannot close (tests 17 to 19)


async def test_an_empty_page_in_pass_two_raises_stalled_and_progress_sets_it_back(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session)
    channel.on_request(2, empty_page)

    stalled = await sweep(session, channel)
    after_the_stall = await gaps(session)
    channel.an_hour_later()  # the empty page opened the breaker
    await sweep(session, channel)

    assert stalled.throttle_signals == [ThrottleSignal.EMPTY_PAGE]
    assert stalled.ok
    assert after_the_stall == [(11, 5, 1)]
    assert await gaps(session) == [(6, 5, 0)]


async def test_a_page_whose_posts_are_not_below_the_cursor_is_no_progress(
    session: AsyncSession,
) -> None:
    channel = await channel_with_a_gap(session)
    channel.on_request(2, newest_page_again)

    await sweep(session, channel)

    # The answer was 16-20 again. The cursor never moves up.
    assert channel.asked == [None, 11]
    assert await gaps(session) == [(11, 5, 1)]


async def test_the_third_stalled_sweep_in_a_row_abandons_the_gap(session: AsyncSession) -> None:
    channel = await channel_with_a_gap(session)
    channel.delete(1, 10)  # the channel deleted everything under the gap

    results, rows = [], []
    with capture_logs() as logs:
        for _ in range(3):
            results.append(await sweep(session, channel))
            rows.append(await gaps(session))
            channel.an_hour_later()

    assert rows == [[(11, 5, 1)], [(11, 5, 2)], []]
    assert [result.error for result in results] == [None, None, GAP_ABANDONED]
    assert [result.gaps_abandoned for result in results] == [0, 0, 1]
    assert gap_events(logs) == [("sweep_gap_abandoned", "warning", "gapped", 11, 5)]


# -- end to end (tests 20 and 21)


async def test_repeated_one_page_sweeps_store_every_post_and_leave_no_gap(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 40)

    open_after = [(await sweep(session, channel)).gaps_open for _ in range(7)]

    # Seven pages lie under the newest one, and each sweep takes one of them.
    assert open_after == [1, 1, 1, 1, 1, 1, 0]
    assert await stored_ids(session) == list(range(1, 41))
    assert await gaps(session) == []


async def test_a_channel_that_outruns_the_page_limit_for_a_while_is_stored_whole(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)

    busy = []
    for newest in (18, 31, 44):  # thirteen new posts before each sweep: more than two pages
        channel.post(max(channel.ids) + 1, newest)
        busy.append((await sweep(session, channel)).gaps_open)
    quiet = [(await sweep(session, channel)).gaps_open for _ in range(3)]

    assert busy == [1, 2, 3]
    assert quiet == [2, 1, 0]
    assert await stored_ids(session) == list(range(1, 45))
    assert await gaps(session) == []


# -- what the operator sees (tests 22 and 23)


def scope_over(session: AsyncSession) -> Callable[[], object]:
    """`session_scope` over the test session: a savepoint that rolls back on an error."""

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        async with session.begin_nested():
            yield session

    return scope


def sweep_command_over(
    monkeypatch: pytest.MonkeyPatch, session: AsyncSession, channel: FakeChannel
) -> None:
    """Point `cmd_sweep` at the test session and at a fresh fake adapter per run."""
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr(
        "meshbowl.cli.build_adapter", lambda limits, backfill=False: adapter_for(channel)
    )


def channel_line(out: str) -> str:
    """The sweep line of the fake channel. Log lines share stdout with it in a test."""
    return next(line for line in out.splitlines() if line.startswith("gapped: "))


def test_the_sweep_lines_show_an_open_a_closed_and_an_abandoned_gap(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The three lines of the design, character for character."""
    opened = datetime(2026, 10, 5, 9, 30, tzinfo=UTC)
    report = SweepReport(
        started_at=NOW,
        finished_at=NOW,
        channels=[
            ChannelResult(
                requested="whackdoor",
                canonical="whackdoor",
                pages=2,
                posts_seen=31,
                inserted=31,
                samples=29,
                gaps_opened=1,
                gaps_open=1,
                oldest_gap_opened_at=opened,
            ),
            ChannelResult(
                requested="yandex",
                canonical="yandex",
                pages=2,
                posts_seen=16,
                inserted=8,
                updated=8,
                samples=3,
                gaps_closed=1,
            ),
            ChannelResult(
                requested="provod",
                canonical="provod",
                pages=2,
                posts_seen=12,
                inserted=12,
                samples=12,
                gaps_abandoned=1,
                error=GAP_ABANDONED,
            ),
        ],
    )

    _print_sweep(report)

    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == [
        "whackdoor: 2 page(s), 31 posts, +31 new, ~0 updated, +29 samples  "
        "[ok, 1 gap open since 2026-10-05]",
        "yandex: 2 page(s), 16 posts, +8 new, ~8 updated, +3 samples  [ok, gap closed]",
        "provod: 2 page(s), 12 posts, +12 new, ~0 updated, +12 samples  [gap_abandoned]",
    ]
    assert lines[-1] == (
        "3 channels, 6 pages, +51 new posts, ~8 updated, +44 samples, "
        "1 failed, 1 with an open gap, 0s"
    )


def test_the_sweep_line_names_no_alias_for_a_channel_that_no_page_named(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A channel stopped before its first page has no canonical name (ADR-121)."""
    report = SweepReport(
        started_at=NOW,
        finished_at=NOW,
        channels=[ChannelResult(requested="provod", error="fetch_failed")],
    )

    _print_sweep(report)

    line = capsys.readouterr().out.splitlines()[0]
    assert line.startswith("provod: 0 page(s)")
    assert "(as" not in line


def test_the_sweep_line_names_the_alias_when_a_page_named_the_channel_differently(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = SweepReport(
        started_at=NOW,
        finished_at=NOW,
        channels=[ChannelResult(requested="old_name", canonical="new_name", pages=1)],
    )

    _print_sweep(report)

    line = capsys.readouterr().out.splitlines()[0]
    assert line.startswith("new_name (as old_name): 1 page(s)")


async def test_the_sweep_command_exits_0_with_an_open_gap_and_says_when_it_closed(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 15)
    sweep_command_over(monkeypatch, session, channel)

    first = await cmd_sweep([channel.username], 1, False)
    first_out = capsys.readouterr().out
    opened = (await session.execute(select(ChannelGap.opened_at))).scalar_one()
    second = await cmd_sweep([channel.username], 1, False)
    second_out = capsys.readouterr().out

    since = opened.astimezone(UTC).date().isoformat()
    assert (first, second) == (0, 0)
    assert channel_line(first_out) == (
        "gapped: 2 page(s), 10 posts, +10 new, ~0 updated, +0 samples  "
        f"[ok, 1 gap open since {since}]"
    )
    assert "0 failed, 1 with an open gap" in first_out
    assert channel_line(second_out) == (
        "gapped: 2 page(s), 10 posts, +0 new, ~10 updated, +0 samples  [ok, gap closed]"
    )
    assert "0 failed, 0 with an open gap" in second_out


async def test_the_sweep_command_exits_1_when_a_gap_is_abandoned(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    channel = await channel_with_a_gap(session)
    channel.delete(1, 10)
    sweep_command_over(monkeypatch, session, channel)

    codes, outputs = [], []
    for _ in range(3):
        codes.append(await cmd_sweep([channel.username], 1, False))
        outputs.append(capsys.readouterr().out)
        channel.an_hour_later()

    assert codes == [0, 0, 1]
    assert "[empty_page, 1 gap open since " in outputs[0]
    assert channel_line(outputs[2]) == (
        "gapped: 2 page(s), 5 posts, +0 new, ~5 updated, +0 samples  [gap_abandoned]"
    )
    assert "1 failed, 0 with an open gap" in outputs[2]


async def test_opening_and_closing_a_gap_are_logged_with_channel_cursor_and_floor(
    session: AsyncSession,
) -> None:
    """The third event, the abandon, is asserted where the gap is abandoned."""
    channel = await channel_with_stored_posts(session)
    channel.post(6, 15)

    with capture_logs() as logs:
        await sweep(session, channel)
        await sweep(session, channel)

    # Opened at the cursor pass 1 stopped on; closed from the cursor pass 2 had reached.
    assert gap_events(logs) == [
        ("sweep_gap_opened", "info", "gapped", 11, 5),
        ("sweep_gap_closed", "info", "gapped", 6, 5),
    ]


def test_the_pages_help_says_the_limit_is_for_each_pass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["sweep", "--help"])

    assert "each pass" in " ".join(capsys.readouterr().out.split())


async def test_a_gap_cursor_must_be_above_its_floor(session: AsyncSession) -> None:
    """The check of ADR-107. That the migration declares it too is the job of
    ``test_migrations_match_models``, which is test 23 of the design."""
    channel = await resolve_channel(session, page("provod"))

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(
                ChannelGap(
                    channel_id=channel.id,
                    before_msg_id=5,
                    floor_msg_id=5,
                    stalled=0,
                    opened_at=NOW,
                )
            )
            await session.flush()

    assert await count(session, ChannelGap) == 0


# -- one commit per channel (ADR-118)


def not_a_fetch_error(channel: FakeChannel, request: httpx.Request, before: int | None):
    """An exception the collector does not handle: neither a failed fetch nor a stop."""
    raise RuntimeError("not a fetch error")


async def test_an_exception_in_one_channel_keeps_the_channels_before_it(
    committing_session: AsyncSession,
) -> None:
    session = committing_session
    channels = {name: FakeChannel(name) for name in ("first", "second", "third")}
    for channel in channels.values():
        channel.post(1, 10)
    # The second channel stores a page and its `fetch_log` row before it fails.
    channels["second"].on_request(2, not_a_fetch_error)

    def route(request: httpx.Request) -> httpx.Response | Awaitable[httpx.Response]:
        return channels[request.url.path.removeprefix("/s/")](request)

    await seed_channels(session, [SeedChannel(username=name) for name in channels])
    await session.commit()

    async with adapter_over(route) as adapter:
        with pytest.raises(RuntimeError, match="not a fetch error"):
            await Collector(adapter, session, max_pages=2).sweep()
    # What `session_scope` does when the command dies: only the open channel is lost.
    await session.rollback()

    async def stored(model: type[Post] | type[FetchLog]) -> dict[str, int]:
        rows = await session.execute(
            select(Channel.username, func.count())
            .join(model, model.channel_id == Channel.id)
            .group_by(Channel.username)
        )
        return {username: number for username, number in rows}

    assert await stored(Post) == {"first": 10}
    assert await stored(FetchLog) == {"first": 2}
    assert await count(session, FetchLog) == 2
    assert channels["second"].asked == [None, 6]
    assert channels["third"].asked == []


# -- an HTTP error status is a failed fetch (ADR-119)


def server_error(channel: FakeChannel, request: httpx.Request, before: int | None):
    """An HTTP error status that carries no throttle signal, unlike a 429 or a 403."""
    return httpx.Response(500, text="internal server error")


async def http_error_rows(session: AsyncSession) -> list[tuple[int | None, str | None]]:
    """Every `fetch_log` row of an HTTP 500, as (status, throttle signal)."""
    rows = await session.execute(
        select(FetchLog.status_code, FetchLog.throttle_signal).where(FetchLog.error == "HTTP 500")
    )
    return [tuple(row) for row in rows]


async def test_an_http_error_on_the_first_page_is_a_failed_fetch_and_opens_nothing(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)
    channel.on_request(1, server_error)

    result = await sweep(session, channel, pages=3)

    assert result.error == "HTTP 500"
    assert result.pages == 0
    # Pass 1 was stopped by the source, so pass 2 made no request after it.
    assert channel.asked == [None]
    assert await http_error_rows(session) == [(500, None)]
    assert await gaps(session) == []


async def test_an_http_error_on_the_second_page_opens_a_gap_at_the_last_good_cursor(
    session: AsyncSession,
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 20)
    channel.on_request(2, server_error)

    result = await sweep(session, channel, pages=3)

    assert result.error == "HTTP 500"
    assert result.pages == 1
    assert channel.asked == [None, 16]
    assert await http_error_rows(session) == [(500, None)]
    assert await gaps(session) == [(16, 5, 0)]


async def test_three_http_errors_in_pass_two_leave_the_gap_and_its_stalled_count(
    session: AsyncSession,
) -> None:
    """Three empty pages in a row abandon a gap (ADR-109). Three HTTP errors do not."""
    channel = await channel_with_a_gap(session)

    errors = []
    for _ in range(GAP_STALLED_LIMIT):
        channel.on_request(2, server_error)
        errors.append((await sweep(session, channel)).error)

    assert errors == ["HTTP 500"] * GAP_STALLED_LIMIT
    # Each sweep finished pass 1 on its first page and then asked for the gap.
    assert channel.asked == [None, 11] * GAP_STALLED_LIMIT
    assert await gaps(session) == [(11, 5, 0)]


async def test_the_sweep_command_exits_1_after_an_http_error(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    channel = await channel_with_stored_posts(session)
    channel.on_request(1, server_error)
    sweep_command_over(monkeypatch, session, channel)

    code = await cmd_sweep([channel.username], 1, False)
    out = capsys.readouterr().out

    assert code == 1
    # No page named the channel, so its line does not start the way `channel_line` expects.
    line = next(line for line in out.splitlines() if "page(s)" in line)
    assert line.endswith(": 0 page(s), 0 posts, +0 new, ~0 updated, +0 samples  [HTTP 500]")
    assert "1 failed, 0 with an open gap" in out


# ------------------------------------------------------------- post metrics (ADR-155)
#
# The rows of "Testing" in docs/epics/post-metrics.md that belong to the sweep. The fake
# adapter fetches every page at ``NOW``, so the age of a post is ``NOW`` minus the time
# its page shows.


async def stored_samples(session: AsyncSession) -> list[tuple[int, str, int]]:
    """Every sample as (msg_id, bucket, age in seconds), by message id."""
    rows = await session.execute(
        select(Post.msg_id, PostMetric.age_bucket, PostMetric.age_seconds)
        .join(PostMetric, PostMetric.post_id == Post.id)
        .order_by(Post.msg_id, PostMetric.age_seconds)
    )
    return [tuple(row) for row in rows]


async def test_a_sweep_writes_a_sample_for_each_post_an_hour_old_or_more(
    session: AsyncSession,
) -> None:
    channel = FakeChannel()
    channel.post(1, 1, age=timedelta(hours=80))
    channel.post(2, 2, age=timedelta(hours=30))
    channel.post(3, 3, age=timedelta(hours=7))
    channel.post(4, 4, age=timedelta(hours=1))
    channel.post(5, 5, age=timedelta(minutes=59, seconds=59))

    result = await sweep(session, channel)

    assert await stored_samples(session) == [
        (1, "72h", 288_000),
        (2, "24h", 108_000),
        (3, "6h", 25_200),
        (4, "1h", 3_600),
    ]
    # The fake adapter stamps the page with ``NOW``, and that is the capture time.
    captured = (await session.execute(select(PostMetric.captured_at))).scalars().all()
    assert captured == [NOW] * 4
    assert result.samples == 4
    assert (result.posts_seen, result.inserted) == (5, 5)


async def test_a_sweep_of_a_real_page_stores_its_views_and_reactions(
    session: AsyncSession,
) -> None:
    parsed = page("exploitex")
    await seed_channels(session, [SeedChannel(username="exploitex")])
    adapter = adapter_over(serve_fixtures)

    async with adapter:
        report = await Collector(adapter, session).sweep()

    # Every post of the page is between 4 and 10 hours old at ``NOW``.
    assert report.samples == len(parsed.posts) == 7
    rows = (
        await session.execute(
            select(Post.msg_id, PostMetric)
            .join(PostMetric, PostMetric.post_id == Post.id)
            .order_by(Post.msg_id)
        )
    ).all()
    assert [msg_id for msg_id, _ in rows] == [post.msg_id for post in parsed.posts]
    for (_, row), post in zip(rows, parsed.posts, strict=True):
        assert row.captured_at == parsed.fetched_at == NOW
        assert row.age_seconds == (NOW - post.published_at) // timedelta(seconds=1)
        assert (row.views, row.views_is_rounded) == (post.views, post.views_is_rounded)
        assert row.reactions == [
            {"emoji": reaction.emoji, "count": reaction.count, "is_rounded": reaction.is_rounded}
            for reaction in post.reactions
        ]
        assert row.reactions_total == sum(reaction.count for reaction in post.reactions)
    assert {row.age_bucket for _, row in rows} == {"1h", "6h"}
    assert all(row.views is not None and row.reactions for _, row in rows)


async def test_a_page_of_pass_two_writes_samples_too(session: AsyncSession) -> None:
    channel = await channel_with_stored_posts(session)
    channel.post(6, 15, age=timedelta(hours=2))

    result = await sweep(session, channel)

    # Pass 1 took the page 11-15 and was cut by the page limit, so pass 2 took 6-10.
    assert channel.asked == [None, 11]
    assert await stored_samples(session) == [(msg_id, "1h", 7_200) for msg_id in range(6, 16)]
    assert result.samples == 10


async def test_the_samples_of_a_result_are_the_rows_that_were_really_inserted(
    session: AsyncSession,
) -> None:
    """A second sweep in the same bucket sees the same posts and inserts nothing."""
    channel = FakeChannel()
    channel.post(1, 5, age=timedelta(hours=7))
    async with adapter_for(channel) as adapter:
        collector = Collector(adapter, session)
        first = await collector.sweep([channel.username])
        second = await collector.sweep([channel.username])

    assert (first.samples, second.samples) == (5, 0)
    assert (second.inserted, second.updated) == (0, 5)
    assert first.channels[0].samples == await count(session, PostMetric) == 5


async def test_a_page_fetched_under_an_alias_gives_its_samples_to_the_canonical_channel(
    session: AsyncSession,
) -> None:
    adapter = adapter_over(serve_fixtures)
    async with adapter:
        result = await Collector(adapter, session).collect_channel("zadrot")

    assert result.canonical == "remedia"
    owners = await session.execute(
        select(Channel.username)
        .join(Post, Post.channel_id == Channel.id)
        .join(PostMetric, PostMetric.post_id == Post.id)
        .distinct()
    )
    assert owners.scalars().all() == ["remedia"]
    assert result.samples == await count(session, PostMetric) > 0


async def test_a_collector_takes_the_valence_table_it_is_given(session: AsyncSession) -> None:
    parsed = page("exploitex")
    first = parsed.posts[0]
    emoji = first.reactions[0].emoji

    adapter = adapter_over(serve_fixtures)
    async with adapter:
        await Collector(adapter, session, valence={emoji: 2.0}).collect_channel("exploitex")

    weighted = await session.execute(
        select(PostMetric.reactions_weighted)
        .join(Post, Post.id == PostMetric.post_id)
        .where(Post.msg_id == first.msg_id)
    )
    assert weighted.scalar_one() == 2.0 * first.reactions[0].count


def never_called(*args: object, **kwargs: object) -> object:
    raise AssertionError("the command went on after a valence table that does not pass")


async def test_the_sweep_command_stops_on_a_valence_table_that_does_not_pass(
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One line, exit 1, no request and no write."""
    ranking = tmp_path / "ranking.yaml"
    ranking.write_text('reaction_valence:\n  "👍": much\n', encoding="utf-8")
    channel = FakeChannel()
    channel.post(1, 5, age=timedelta(hours=2))
    sweep_command_over(monkeypatch, session, channel)
    monkeypatch.setattr("meshbowl.pipeline.metrics.RANKING_CONFIG", ranking)

    code = await cmd_sweep([channel.username], 1, False)
    lines = capsys.readouterr().out.splitlines()

    assert code == 1
    assert len(lines) == 1
    assert str(ranking) in lines[0] and "reaction_valence" in lines[0]
    assert channel.asked == []
    assert await count(session, Post) == await count(session, FetchLog) == 0
    assert await count(session, PostMetric) == 0

    # Not even the adapter and the session are built.
    monkeypatch.setattr("meshbowl.cli.build_adapter", never_called)
    monkeypatch.setattr("meshbowl.cli.session_scope", never_called)
    assert await cmd_sweep([channel.username], 1, False) == 1


async def test_the_sweep_command_says_how_many_samples_it_inserted(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    channel = FakeChannel()
    channel.post(1, 4, age=timedelta(hours=2))
    channel.post(5, 5)
    sweep_command_over(monkeypatch, session, channel)

    first = await cmd_sweep([channel.username], 1, False)
    first_out = capsys.readouterr().out
    second = await cmd_sweep([channel.username], 1, False)
    second_out = capsys.readouterr().out

    assert (first, second) == (0, 0)
    assert channel_line(first_out) == (
        "gapped: 1 page(s), 5 posts, +5 new, ~0 updated, +4 samples  [ok]"
    )
    assert "+5 new posts, ~0 updated, +4 samples, 0 failed" in first_out
    assert channel_line(second_out) == (
        "gapped: 1 page(s), 5 posts, +0 new, ~5 updated, +0 samples  [ok]"
    )
    assert "+0 new posts, ~5 updated, +0 samples, 0 failed" in second_out
