"""Collector against a real database.

Each test runs inside a transaction that is rolled back, so the suite needs the
compose stack up but leaves nothing behind. Postgres is not optional here on
purpose: the upsert is a ``ON CONFLICT`` statement and the identity rules are
unique constraints, neither of which an in-memory stand-in would actually test.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Channel, ChannelAlias, FetchLog, Post
from meshbowl.pipeline.collector import (
    Collector,
    SeedChannel,
    content_sha256,
    find_erid,
    load_seed_channels,
    resolve_channel,
    seed_channels,
    upsert_posts,
)
from meshbowl.sources.throttle import (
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


def adapter_over(handler) -> TmeWebAdapter:
    clock = FakeClock()
    limits = ScrapeLimits()
    return TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(handler)),
        limits=limits,
        bucket=TokenBucket(limits.sweep_per_s, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(
            MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW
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

    rows = (
        (await session.execute(select(FetchLog).order_by(FetchLog.id))).scalars().all()
    )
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
