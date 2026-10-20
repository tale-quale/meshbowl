"""`canon run` and `canon export` against the committed fixture snapshot.

No test calls a real model: every answer comes from `FakeProvider`, wrapped in the real
`CachedProvider` so the replay claims are tested against the production cache rather than
a stand-in for it.

These tests use `committing_session`, not `session`, because the run commits once per
post on purpose. That is the behaviour under test, not an accident of it.

The snapshot holds 19 posts across two channels, which is what makes the per-channel
tests possible: `--channel` has something to leave alone.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from meshbowl.cli import _print_canon, cmd_canon_run, prepare_schema
from meshbowl.config import Settings
from meshbowl.db.models import (
    Channel,
    ChannelAlias,
    Entity,
    Facet,
    FacetValue,
    Keyword,
    LLMCall,
    News,
    NewsKeyword,
    Post,
    TagCandidate,
)
from meshbowl.llm.base import LLMProvider, LLMRequest, LLMResult, LLMUsage
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.openrouter import OpenRouterProvider
from meshbowl.llm.routing import BudgetExceeded, CostBudget, Routing
from meshbowl.pipeline.canon import (
    SKIP_BAD_ANSWER,
    SKIP_CALL_FAILED,
    Canonicalize,
    CanonReport,
    VocabularyNotSeeded,
    export_news,
    load_vocabulary,
    posts_in_scope,
    schema_totals,
    write_export,
)
from meshbowl.pipeline.canonicalizer import RETRY_STAGE, STAGE, CanonCounters
from meshbowl.pipeline.corpus import CORPUS_ROOT, Snapshot, load_snapshot
from meshbowl.pipeline.facets import Vocabulary, seed_facets
from tests.conftest import FAKE_EMBEDDER_LABEL, FakeAnswer, FakeProvider, fake_vector

FIXTURE_SNAPSHOT = "fixture_2026-09-21_2026-09-24"
FIXTURE_POSTS = 19


# ------------------------------------------------------------------------------ answers


#: One canned answer serves all 19 posts, so its quote has to be in every one of them.
#: This letter is. A verified quote starts no second call (ADR-094), which keeps every
#: test that is not about the second try at one call per post.
QUOTE_IN_EVERY_POST = "о"
QUOTE_IN_NO_POST = "цитата, которой нет ни в одном посте"


def facet(slug: str, confidence: float = 0.9) -> dict[str, Any]:
    return {"slug": slug, "confidence": confidence}


#: What an item carries when its test is not about keywords: Russian, so the keyword
#: check of ADR-128 starts no second call.
KEYWORDS = ("технологии", "искусственный интеллект")


def news_item(
    sentence: str,
    *,
    event_type: str = "release",
    geo: str = "ru",
    entities: Sequence[dict[str, str]] = (),
    keywords: Sequence[str] = KEYWORDS,
    proposed: Sequence[dict[str, Any]] = (),
    fragment: str = QUOTE_IN_EVERY_POST,
) -> dict[str, Any]:
    """One item in the shape `NEWS_SCHEMA` demands, with the boring fields filled."""
    return {
        "canonical_sentence": sentence,
        "fragment": fragment,
        "event_type": facet(event_type),
        "geo": facet(geo),
        "entities": list(entities),
        "keywords": list(keywords),
        "proposed_tags": list(proposed),
    }


def answer(*items: dict[str, Any]) -> str:
    return json.dumps({"items": list(items)}, ensure_ascii=False)


TWO_ITEMS = answer(
    news_item(
        "Компания выпустила новую модель.",
        entities=[{"name": "OpenAI", "kind": "company", "role": "subject"}],
    ),
    news_item(
        "Регулятор ограничил использование моделей.",
        event_type="regulation",
        geo="eu",
        entities=[{"name": "Еврокомиссия", "kind": "company", "role": "subject"}],
    ),
)

#: The same two items with a quote no post contains: each is kept with a null fragment
#: and counted as a mismatch (ADR-071). The probe tests need exactly that.
TWO_UNVERIFIED = answer(
    news_item(
        "Компания выпустила новую модель.",
        entities=[{"name": "OpenAI", "kind": "company", "role": "subject"}],
        fragment=QUOTE_IN_NO_POST,
    ),
    news_item(
        "Регулятор ограничил использование моделей.",
        event_type="regulation",
        geo="eu",
        entities=[{"name": "Еврокомиссия", "kind": "company", "role": "subject"}],
        fragment=QUOTE_IN_NO_POST,
    ),
)

WITH_PROPOSAL = answer(
    news_item(
        "Телеканал вручил премию.",
        event_type="award",
        proposed=[
            {
                "axis": "event_type",
                "slug": "award",
                "label_ru": "Награда",
                "justification_ru": "Телевизионная премия",
            }
        ],
    )
)


# ----------------------------------------------------------------------------- fixtures


def fixture_snapshot() -> Snapshot:
    return Snapshot(CORPUS_ROOT / FIXTURE_SNAPSHOT)


@pytest_asyncio.fixture
async def loaded(committing_session: AsyncSession) -> AsyncSession:
    """The fixture snapshot in the database, with the vocabulary seeded beside it."""
    await load_snapshot(committing_session, fixture_snapshot())
    await seed_facets(committing_session, Vocabulary.load())
    await committing_session.flush()
    return committing_session


def canonicalizer(
    session: AsyncSession,
    provider: LLMProvider,
    *,
    max_usd: Decimal | None = None,
    concurrency: int = 4,
) -> Canonicalize:
    return Canonicalize(
        provider,
        session,
        routing=Routing.load(),
        concurrency=concurrency,
        max_usd=max_usd,
    )


def cached(fake: FakeProvider, root: Path) -> CachedProvider:
    """The real cache over a fake transport, so replay is tested, not simulated."""
    return CachedProvider(fake, routing=Routing.load(), root=root, concurrency=4)


async def news_ids_by_channel(session: AsyncSession) -> dict[str, list[int]]:
    rows = (
        await session.execute(
            select(Channel.username, News.id)
            .join(Post, Post.id == News.post_id)
            .join(Channel, Channel.id == Post.channel_id)
            .order_by(Channel.username, News.id)
        )
    ).all()
    out: dict[str, list[int]] = {}
    for username, news_id in rows:
        out.setdefault(username, []).append(news_id)
    return out


async def add_alias(session: AsyncSession, alias: str) -> tuple[int, str]:
    """Give the first channel one alias. Returns the channel's id and canonical username."""
    channel_id, username = (
        await session.execute(select(Channel.id, Channel.username).order_by(Channel.username))
    ).first() or (0, "")
    session.add(ChannelAlias(channel_id=channel_id, username=alias, created_at=datetime.now(UTC)))
    await session.flush()
    return channel_id, username


# ------------------------------------------------------------------------------ scope


async def test_a_post_in_scope_carries_its_channels_username_and_every_alias(
    loaded: AsyncSession,
) -> None:
    """The stage filters the prompt's links by these names and reads no database (ADR-078)."""
    channel_id, username = await add_alias(loaded, "an_alias")
    channel_of = dict((await loaded.execute(select(Post.id, Post.channel_id))).tuples().all())
    canonical = dict((await loaded.execute(select(Channel.id, Channel.username))).tuples().all())

    posts = await posts_in_scope(loaded)

    assert len(posts) == FIXTURE_POSTS
    for post in posts:
        owner = channel_of[post.id]
        expected = (username, "an_alias") if owner == channel_id else (canonical[owner],)
        assert post.own_usernames == expected


# ---------------------------------------------------------------------------- the run


async def test_a_run_writes_one_item_per_answer_item_for_every_post(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run()

    assert report.posts == FIXTURE_POSTS
    assert report.called == FIXTURE_POSTS
    assert report.cache_hits == 0
    assert report.items == FIXTURE_POSTS * 2
    assert report.items_per_post == pytest.approx(2.0)
    assert report.failures == 0
    assert report.skipped == {}
    assert report.ok

    stored = (await loaded.execute(select(News))).scalars().all()
    assert len(stored) == FIXTURE_POSTS * 2
    assert {row.event_type for row in stored} == {"release", "regulation"}
    assert {row.geo for row in stored} == {"ru", "eu"}
    # The canned quote is in every post, so every item keeps it (ADR-071).
    assert {row.fragment for row in stored} == {QUOTE_IN_EVERY_POST}
    assert report.counters.fragment_mismatches == 0
    assert report.fragment_verified_share == 1.0
    assert (report.second_tries, report.second_accepted) == (0, 0)


async def test_every_call_is_logged_against_its_post(loaded: AsyncSession, tmp_path: Path) -> None:
    """Without these rows "the second run costs nothing" is a claim nobody can check."""
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(fake, tmp_path)).run()

    rows = (await loaded.execute(select(LLMCall))).scalars().all()
    assert len(rows) == FIXTURE_POSTS
    assert {row.ref_table for row in rows} == {"posts"}
    assert all(row.from_cache is False for row in rows)
    assert all(row.stage == "canonicalizer" for row in rows)


async def test_a_post_already_canonicalized_is_out_of_scope_without_refresh(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    provider = cached(fake, tmp_path)
    await canonicalizer(loaded, provider).run()

    second = await canonicalizer(loaded, provider).run()
    assert second.posts == 0
    assert second.items == 0


async def test_a_refresh_replays_from_the_cache_and_never_reaches_the_provider(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """The phase 3 exit criterion: a second run is free and produces the same bytes."""
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    provider = cached(fake, tmp_path)

    first = await canonicalizer(loaded, provider).run()
    before = await export_news(loaded)
    calls_after_first = fake.calls

    second = await canonicalizer(loaded, provider).run(refresh=True)
    after = await export_news(loaded)

    assert first.called == FIXTURE_POSTS
    assert second.called == 0
    assert second.cache_hits == FIXTURE_POSTS
    assert fake.calls == calls_after_first
    assert second.cost_usd == Decimal(0)
    assert after == before
    # The keywords are in the bytes that were compared (ADR-128).
    assert '"keywords":["технологии","искусственный интеллект"]'.encode() in before


async def test_a_post_with_no_text_is_skipped_without_a_call(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """3 posts in the frozen corpus are media only. They cost nothing and write nothing."""
    post = (await loaded.execute(select(Post).order_by(Post.id).limit(1))).scalar_one()
    post.text = ""
    await loaded.flush()

    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run()

    assert report.skipped == {"no_text": 1}
    assert report.called == FIXTURE_POSTS - 1
    assert fake.calls == FIXTURE_POSTS - 1


async def test_a_dry_run_prices_the_work_and_calls_nothing(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run(dry_run=True)

    assert fake.calls == 0
    assert report.items == 0
    assert report.estimated_cost_usd is not None
    assert report.estimated_cost_usd > Decimal(0)
    assert (await loaded.execute(select(News))).scalars().all() == []


async def test_a_dry_run_prices_only_the_posts_the_cache_lacks(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """ADR-217: a post whose answer is on disk costs nothing and is counted as cached."""
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    cold = await canonicalizer(loaded, cached(fake, tmp_path)).run(dry_run=True)
    await canonicalizer(loaded, cached(fake, tmp_path)).run(limit=3)
    calls = fake.calls

    warm = await canonicalizer(loaded, cached(fake, tmp_path)).run(dry_run=True, refresh=True)

    assert fake.calls == calls
    assert (cold.cache_hits, cold.called) == (0, FIXTURE_POSTS)
    assert (warm.cache_hits, warm.called) == (3, FIXTURE_POSTS - 3)
    assert cold.estimated_cost_usd is not None
    assert warm.estimated_cost_usd is not None
    assert Decimal(0) < warm.estimated_cost_usd < cold.estimated_cost_usd


async def test_a_limit_stops_the_run_early(loaded: AsyncSession, tmp_path: Path) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run(limit=3)

    assert report.posts == 3
    assert report.items == 6


# -------------------------------------------------------------------- failures and cost


async def test_a_failed_call_skips_its_post_and_the_run_continues(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """1,800 posts must not be lost to one of them."""
    answers = [FakeAnswer(content="", status="error", error="502 from upstream")]
    answers += [FakeAnswer(content=TWO_ITEMS)]
    fake = FakeProvider(answers)
    report = await canonicalizer(loaded, cached(fake, tmp_path), concurrency=1).run()

    assert report.failures == 1
    assert report.skipped == {"call_failed": 1}
    assert report.items == (FIXTURE_POSTS - 1) * 2
    errors = (
        (await loaded.execute(select(LLMCall).where(LLMCall.status == "error"))).scalars().all()
    )
    assert len(errors) == 1


async def test_a_failed_refresh_leaves_the_existing_news_in_place(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """A transport failure is not evidence that the old answer was wrong."""
    good = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(good, tmp_path)).run()
    before = await export_news(loaded)

    broken = FakeProvider(FakeAnswer(content="", status="error", error="502"))
    report = await canonicalizer(loaded, cached(broken, tmp_path / "cold")).run(refresh=True)

    assert report.failures == FIXTURE_POSTS
    assert report.items == 0
    assert await export_news(loaded) == before


async def test_an_answer_that_fails_the_schema_is_rejected_not_written(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content='{"items": [{"canonical_sentence": 7}]}'))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run()

    assert report.skipped == {"bad_answer": FIXTURE_POSTS}
    assert report.items == 0
    assert (await loaded.execute(select(News))).scalars().all() == []


async def test_an_answer_with_no_fragment_is_skipped_and_counted_not_stored_with_a_null(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """The quote is required (ADR-071): omitting it fails the call, it is not a null."""
    no_fragment = news_item("Компания выпустила новую модель.")
    del no_fragment["fragment"]
    fake = FakeProvider(FakeAnswer(content=answer(no_fragment)))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run()

    assert report.skipped == {"bad_answer": FIXTURE_POSTS}
    assert report.items == 0
    assert (await loaded.execute(select(News))).scalars().all() == []


async def test_an_expensive_answer_trips_the_dollar_ceiling_and_stops_the_run(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """The ceiling bounds the damage from a prompt edit that makes the model verbose."""
    expensive = FakeAnswer(
        content=TWO_ITEMS, usage=LLMUsage(input_tokens=50_000_000, output_tokens=1_000_000)
    )
    fake = FakeProvider(expensive)
    report = await canonicalizer(
        loaded, cached(fake, tmp_path), max_usd=Decimal("1.00"), concurrency=1
    ).run()

    assert report.budget_exceeded
    assert not report.ok
    assert report.cost_usd > Decimal("1.00")
    # It stopped: the run did not walk all 19 posts at that price.
    assert report.called < FIXTURE_POSTS
    # And what it did finish stayed written.
    assert (await loaded.execute(select(News))).scalars().all() != []


#: Priced by the real routing at more than a dollar a call, so one call crosses $1.00.
EXPENSIVE_USAGE = LLMUsage(input_tokens=50_000_000, output_tokens=1_000_000)


async def test_a_failed_call_that_cost_money_is_charged(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """A response cut at the cap is billed and fails. The report has to say so (ADR-087)."""
    failed = FakeAnswer(content="", status="error", error="response hit the 4000-token cap")
    fake = FakeProvider(failed)
    report = await canonicalizer(loaded, cached(fake, tmp_path), concurrency=1).run(limit=2)

    price = fake.routing.price(fake.routing.stage("canonicalizer").model, failed.usage)
    assert price > Decimal(0)
    assert report.skipped == {"call_failed": 2}
    assert report.cost_usd == price * 2
    assert not report.budget_exceeded


async def test_a_rejected_answer_is_charged(loaded: AsyncSession, tmp_path: Path) -> None:
    rejected = FakeAnswer(content='{"items": [{"canonical_sentence": 7}]}')
    fake = FakeProvider(rejected)
    report = await canonicalizer(loaded, cached(fake, tmp_path), concurrency=1).run(limit=2)

    price = fake.routing.price(fake.routing.stage("canonicalizer").model, rejected.usage)
    assert price > Decimal(0)
    assert report.skipped == {"bad_answer": 2}
    assert report.cost_usd == price * 2


async def test_failed_calls_alone_can_cross_the_ceiling_and_stop_the_run(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """A run where every call fails must not spend without limit under `--max-usd`."""
    failed = FakeAnswer(content="", usage=EXPENSIVE_USAGE, status="error", error="502")
    fake = FakeProvider(failed)
    report = await canonicalizer(
        loaded, cached(fake, tmp_path), max_usd=Decimal("1.00"), concurrency=1
    ).run()

    assert report.budget_exceeded
    assert not report.ok
    assert report.cost_usd > Decimal("1.00")
    assert report.called == 1
    assert fake.calls == 1
    assert report.failures == 1
    assert (await loaded.execute(select(News))).scalars().all() == []


async def test_the_ceiling_sees_every_attempt_of_a_retried_call(loaded: AsyncSession) -> None:
    """One attempt costs $0.43, under the ceiling. The three of one call cross it (ADR-150).

    The real `OpenRouterProvider` over a mock transport, so the sum under test is the one
    the provider makes. No model is called.
    """
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "not json"}}],
                "provider": "Alibaba",
                # 10,000,000 * 0.03/1e6 + 1,000,000 * 0.13/1e6 = 0.30 + 0.13
                "usage": {
                    "prompt_tokens": 10_000_000,
                    "completion_tokens": 1_000_000,
                    "cost": 0.43,
                },
            },
        )

    async def no_sleep(seconds: float) -> None:
        return None

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://openrouter.test/api/v1"
    ) as client:
        provider = OpenRouterProvider(
            Settings(meshbowl_openrouter_api_key="test"),
            Routing.load(),
            client=client,
            sleep=no_sleep,
        )
        report = await canonicalizer(loaded, provider, max_usd=Decimal("1.00"), concurrency=1).run()

    assert attempts == 3
    assert report.budget_exceeded
    assert report.called == 1
    assert report.cost_usd == Decimal("1.29")
    assert report.billed.billed_usd == Decimal("1.29")
    row = (await loaded.execute(select(LLMCall))).scalar_one()
    assert (row.status, row.paid_attempts) == ("error", 3)
    assert (row.input_tokens, row.output_tokens) == (30_000_000, 3_000_000)
    assert (row.cost_usd, row.billed_usd) == (Decimal("1.29"), Decimal("1.29"))


async def test_a_cached_replay_cannot_trip_the_ceiling(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Cache hits cost zero, so a replay of an expensive run is still free."""
    expensive = FakeAnswer(
        content=TWO_ITEMS, usage=LLMUsage(input_tokens=20_000_000, output_tokens=100_000)
    )
    provider = cached(FakeProvider(expensive), tmp_path)
    await canonicalizer(loaded, provider, max_usd=Decimal("1000")).run()

    replay = await canonicalizer(loaded, provider, max_usd=Decimal("0.01")).run(refresh=True)
    assert replay.cost_usd == Decimal(0)
    assert not replay.budget_exceeded
    assert replay.ok


# ---------------------------------------------------------------------------- the window

#: Long enough that only a hang reaches it. The one clock in the window tests.
HANG_TIMEOUT_S = 30


class WindowProvider(FakeProvider):
    """A fake that holds a call open until the test releases it.

    Driven by events and counters, never by `sleep`: a call announces itself on
    `started`, waits on its own gate, and records that it finished. Calls are numbered
    in the order they start, which is the run's stable post order, so `answer_for` can
    give one post its own answer.
    """

    def __init__(
        self,
        answer_for: Callable[[int], FakeAnswer] | None = None,
        *,
        held: Callable[[int], bool] = lambda index: True,
    ) -> None:
        super().__init__()
        self._answer_for = answer_for or (lambda index: FakeAnswer(content=TWO_ITEMS))
        self._held = held
        self._gates: list[asyncio.Event] = []
        self.started: asyncio.Queue[int] = asyncio.Queue()
        self.open = 0
        self.max_open = 0
        self.finished: list[int] = []
        self.cancelled = 0

    async def complete(self, request: LLMRequest) -> LLMResult:
        index = len(self.requests)
        self.requests.append(request)
        gate = asyncio.Event()
        if not self._held(index):
            gate.set()
        self._gates.append(gate)
        self.open += 1
        self.max_open = max(self.max_open, self.open)
        self.started.put_nowait(index)
        try:
            await gate.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        finally:
            self.open -= 1
        self.finished.append(index)
        return self.result_for(request, self._answer_for(index))

    def release(self, index: int) -> None:
        self._gates[index].set()


async def driven(
    run: Coroutine[Any, Any, CanonReport], driver: Coroutine[Any, Any, None]
) -> CanonReport:
    """Run `canon run` beside the coroutine that releases its calls."""
    releasing = asyncio.create_task(driver)
    try:
        report = await run
        await releasing
        return report
    finally:
        releasing.cancel()
        await asyncio.gather(releasing, return_exceptions=True)


async def release_one_at_a_time(
    provider: WindowProvider, *, posts: int, concurrency: int, newest_first: bool = False
) -> None:
    """Wait for a full window, then release one call and wait for its replacement.

    A new call starting is the proof that the released one was absorbed, so the order
    of the releases is the order the posts are written in.
    """
    held = [await provider.started.get() for _ in range(concurrency)]
    unstarted = posts - concurrency
    while held:
        provider.release(held.pop(-1 if newest_first else 0))
        if unstarted:
            held.append(await provider.started.get())
            unstarted -= 1


def entity_item(name: str) -> dict[str, Any]:
    return news_item(
        "Компания выпустила новую модель.",
        entities=[{"name": name, "kind": "company", "role": "subject"}],
    )


async def posts_with_news(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(func.distinct(News.post_id))))).scalar_one()


async def test_a_slow_call_does_not_hold_back_the_calls_behind_it(
    loaded: AsyncSession,
) -> None:
    """Under groups the sixth call waits for the first, which waits for the sixth."""
    provider = WindowProvider(held=lambda index: index == 0)

    async def release_the_first_when_the_sixth_starts() -> None:
        while await provider.started.get() != 5:
            pass
        provider.release(0)

    async with asyncio.timeout(HANG_TIMEOUT_S):
        report = await driven(
            canonicalizer(loaded, provider, concurrency=2).run(limit=6),
            release_the_first_when_the_sixth_starts(),
        )

    assert report.called == 6
    assert provider.finished[-1] == 0
    assert await posts_with_news(loaded) == 6


async def test_the_window_never_holds_more_than_concurrency_open_calls(
    loaded: AsyncSession,
) -> None:
    provider = WindowProvider()
    report = await driven(
        canonicalizer(loaded, provider, concurrency=3).run(limit=8),
        release_one_at_a_time(provider, posts=8, concurrency=3),
    )

    assert provider.max_open == 3
    assert provider.calls == 8
    assert report.called == 8
    assert await posts_with_news(loaded) == 8


async def test_the_order_calls_finish_in_does_not_reach_the_export(
    committing_session: AsyncSession,
) -> None:
    """No cache between the run and the fake, so only the write order differs (ADR-076)."""
    spellings = {0: "Openai", 1: "OpenAI"}

    def answer_for(index: int) -> FakeAnswer:
        return FakeAnswer(content=answer(entity_item(spellings.get(index, "OpenAI"))))

    async def export_of_a_run(schema: str, *, newest_first: bool) -> tuple[bytes, list[int]]:
        await prepare_schema(committing_session, schema)
        await load_snapshot(committing_session, fixture_snapshot())
        await seed_facets(committing_session, Vocabulary.load())
        await committing_session.flush()
        provider = WindowProvider(answer_for)
        await driven(
            canonicalizer(committing_session, provider, concurrency=2).run(limit=6),
            release_one_at_a_time(provider, posts=6, concurrency=2, newest_first=newest_first),
        )
        return await export_news(committing_session), provider.finished

    oldest, oldest_order = await export_of_a_run("canon_window_oldest", newest_first=False)
    newest, newest_order = await export_of_a_run("canon_window_newest", newest_first=True)

    # The two posts that spell the entity differently were written in opposite orders.
    assert oldest_order == [0, 1, 2, 3, 4, 5]
    assert newest_order == [1, 2, 3, 4, 5, 0]
    assert len(oldest.splitlines()) == 6
    assert oldest == newest


@pytest.mark.parametrize(
    "answers",
    [
        [answer(entity_item("Openai")), answer(entity_item("OpenAI"))],
        [answer(entity_item("OpenAI")), answer(entity_item("Openai"))],
        [answer(entity_item("Openai"), entity_item("OpenAI"))],
    ],
    ids=["larger spelling first", "smaller spelling first", "both in one post"],
)
async def test_an_entitys_display_name_is_the_spelling_that_sorts_first(
    loaded: AsyncSession, answers: list[str]
) -> None:
    fake = FakeProvider([FakeAnswer(content=content) for content in answers])
    await canonicalizer(loaded, fake, concurrency=1).run(limit=len(answers))

    names = (
        (await loaded.execute(select(Entity.name).where(Entity.name_normalized == "openai")))
        .scalars()
        .all()
    )
    assert names == ["OpenAI"]


async def test_a_smaller_spelling_changes_the_name_and_nothing_else(
    loaded: AsyncSession,
) -> None:
    """An existing row may carry aliases a later decision added. They are not ours."""
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)
    stored = Entity(
        kind="company",
        name="openai",
        name_normalized="openai",
        aliases=["Open AI"],
        created_at=long_ago,
        updated_at=long_ago,
    )
    loaded.add(stored)
    await loaded.flush()

    fake = FakeProvider(FakeAnswer(content=answer(entity_item("OpenAI"))))
    await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    await loaded.refresh(stored)

    assert stored.name == "OpenAI"
    assert stored.aliases == ["Open AI"]
    assert stored.created_at == long_ago
    assert stored.updated_at == long_ago


async def test_at_the_ceiling_no_call_starts_and_the_open_ones_finish_unwritten(
    loaded: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The open calls are awaited, not cancelled: the cache keeps what was paid for."""
    expensive = FakeAnswer(
        content=TWO_ITEMS, usage=LLMUsage(input_tokens=50_000_000, output_tokens=1_000_000)
    )
    provider = WindowProvider(lambda index: expensive)
    crossed = asyncio.Event()
    charge = CostBudget.charge

    def watched_charge(budget: CostBudget, amount: Decimal) -> None:
        try:
            charge(budget, amount)
        except BudgetExceeded:
            crossed.set()
            raise

    monkeypatch.setattr(CostBudget, "charge", watched_charge)
    open_at_the_ceiling: list[int] = []

    async def release_the_rest_after_the_ceiling() -> None:
        for _ in range(3):
            await provider.started.get()
        provider.release(0)
        await crossed.wait()
        open_at_the_ceiling.append(provider.open)
        provider.release(1)
        provider.release(2)

    report = await driven(
        canonicalizer(loaded, provider, max_usd=Decimal("1.00"), concurrency=3).run(),
        release_the_rest_after_the_ceiling(),
    )

    assert report.budget_exceeded
    assert report.called == 1
    # 19 posts were in scope, and none started after the charge that crossed.
    assert provider.calls <= report.called + 3 - 1
    assert provider.calls == 3
    assert open_at_the_ceiling == [2]
    assert sorted(provider.finished) == [0, 1, 2]
    assert provider.cancelled == 0
    assert await posts_with_news(loaded) == 1
    assert len((await loaded.execute(select(LLMCall))).scalars().all()) == 1


async def test_a_failed_call_does_not_stop_the_window(loaded: AsyncSession) -> None:
    def answer_for(index: int) -> FakeAnswer:
        if index == 2:
            return FakeAnswer(content="", status="error", error="502 from upstream")
        return FakeAnswer(content=TWO_ITEMS)

    provider = WindowProvider(answer_for, held=lambda index: False)
    report = await canonicalizer(loaded, provider, concurrency=2).run(limit=6)

    assert report.called == 6
    assert report.failures == 1
    assert report.skipped == {"call_failed": 1}
    assert await posts_with_news(loaded) == 5


# ------------------------------------------------------------- the second try (ADR-094)

FIRST_SENTENCE = "Первый ответ про новую модель."
SECOND_SENTENCE = "Второй ответ про новую модель."

#: A first answer whose quote is in no post, which is the one thing that starts a second call.
UNVERIFIED_FIRST = answer(news_item(FIRST_SENTENCE, fragment=QUOTE_IN_NO_POST))
VERIFIED_SECOND = answer(news_item(SECOND_SENTENCE))


class StagedProvider(FakeProvider):
    """A fake that answers the first call and the second call of a post differently."""

    def __init__(self, first: FakeAnswer, second: FakeAnswer) -> None:
        super().__init__(first)
        self._second = second

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        staged = self._second if request.stage == RETRY_STAGE else self.answers[0]
        return self.result_for(request, staged)

    def stages(self) -> list[str]:
        return [request.stage for request in self.requests]


def price_of(fake: FakeProvider, stage: str, staged: FakeAnswer) -> Decimal:
    return fake.routing.price(fake.routing.stage(stage).model, staged.usage)


async def stored_items(session: AsyncSession) -> list[tuple[str, str | None]]:
    rows = await session.execute(
        select(News.canonical_sentence, News.fragment).order_by(News.post_id, News.idx)
    )
    return [tuple(row) for row in rows.all()]


async def calls_by_post(session: AsyncSession) -> dict[int | None, list[str]]:
    rows = await session.execute(
        select(LLMCall.ref_id, LLMCall.stage).order_by(LLMCall.ref_id, LLMCall.stage)
    )
    out: dict[int | None, list[str]] = {}
    for ref_id, stage in rows.all():
        out.setdefault(ref_id, []).append(stage)
    return out


async def test_an_unverified_quote_starts_one_second_call_and_its_verified_answer_is_written(
    loaded: AsyncSession,
) -> None:
    first, second = FakeAnswer(content=UNVERIFIED_FIRST), FakeAnswer(content=VERIFIED_SECOND)
    fake = StagedProvider(first, second)
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=3)

    # Exactly one second call per post, with the same prompt and only the stage replaced.
    assert fake.stages() == [STAGE, RETRY_STAGE] * 3
    for original, again in zip(fake.requests[0::2], fake.requests[1::2], strict=True):
        assert (again.system, again.user, again.schema) == (
            original.system,
            original.user,
            original.schema,
        )

    assert await stored_items(loaded) == [(SECOND_SENTENCE, QUOTE_IN_EVERY_POST)] * 3
    assert (report.second_tries, report.second_accepted) == (3, 3)
    assert report.called == 6
    # Items and counters come from the answer that was written.
    assert report.items == 3
    assert report.counters.fragment_mismatches == 0
    assert report.skipped == {}

    # Both calls are logged against the post and both are charged (ADR-087).
    by_post = await calls_by_post(loaded)
    assert len(by_post) == 3
    assert all(stages == [STAGE, RETRY_STAGE] for stages in by_post.values())
    assert {row.ref_table for row in (await loaded.execute(select(LLMCall))).scalars()} == {"posts"}
    paid = price_of(fake, STAGE, first) + price_of(fake, RETRY_STAGE, second)
    assert price_of(fake, RETRY_STAGE, second) > Decimal(0)
    assert report.cost_usd == paid * 3


@pytest.mark.parametrize(
    "second",
    [
        FakeAnswer(content=answer()),
        FakeAnswer(content=answer(news_item(SECOND_SENTENCE, fragment=QUOTE_IN_NO_POST))),
        FakeAnswer(content='{"items": [{"canonical_sentence": 7}]}'),
        FakeAnswer(content="", status="error", error="502 from upstream"),
    ],
    ids=["empty", "a mismatch", "rejected", "call failed"],
)
async def test_a_second_answer_that_does_not_win_leaves_the_first_answer_in_news(
    loaded: AsyncSession, second: FakeAnswer
) -> None:
    first = FakeAnswer(content=UNVERIFIED_FIRST)
    fake = StagedProvider(first, second)
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=2)

    # The first answer exactly as before: kept, with a null fragment, counted.
    assert await stored_items(loaded) == [(FIRST_SENTENCE, None)] * 2
    assert (report.second_tries, report.second_accepted) == (2, 0)
    assert report.items == 2
    assert report.counters.fragment_mismatches == 2
    # The post was canonicalized, so the lost second call skips nothing.
    assert report.skipped == {}
    # Never a third call.
    assert fake.stages() == [STAGE, RETRY_STAGE] * 2

    # The second call is logged and charged all the same (ADR-087).
    assert list((await calls_by_post(loaded)).values()) == [[STAGE, RETRY_STAGE]] * 2
    paid = price_of(fake, STAGE, first) + price_of(fake, RETRY_STAGE, second)
    assert report.cost_usd == paid * 2


@pytest.mark.parametrize(
    ("first", "skipped"),
    [
        (FakeAnswer(content=VERIFIED_SECOND), {}),
        (FakeAnswer(content=answer()), {}),
        (FakeAnswer(content='{"items": [{"canonical_sentence": 7}]}'), {SKIP_BAD_ANSWER: 2}),
        (FakeAnswer(content="", status="error", error="502"), {SKIP_CALL_FAILED: 2}),
    ],
    ids=["no mismatch", "empty", "rejected", "call failed"],
)
async def test_only_an_unverified_quote_starts_a_second_call(
    loaded: AsyncSession, first: FakeAnswer, skipped: dict[str, int]
) -> None:
    fake = StagedProvider(first, FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=2)

    assert fake.stages() == [STAGE] * 2
    assert (report.second_tries, report.second_accepted) == (0, 0)
    assert report.skipped == skipped
    assert list((await calls_by_post(loaded)).values()) == [[STAGE]] * 2


async def test_second_calls_take_slots_of_the_same_window(loaded: AsyncSession) -> None:
    """Every post gets a second call here, and the open calls still never pass the bound."""
    posts, concurrency = 6, 3
    provider = WindowProvider(lambda index: FakeAnswer(content=UNVERIFIED_FIRST))

    async def release_one_at_a_time_with_second_calls() -> None:
        held = [await provider.started.get() for _ in range(concurrency)]
        unstarted = posts - concurrency
        while held:
            released = held.pop(0)
            was_first = provider.requests[released].stage == STAGE
            provider.release(released)
            if was_first:
                # Its second call starts when it is absorbed, in the slot it left.
                held.append(await provider.started.get())
            elif unstarted:
                held.append(await provider.started.get())
                unstarted -= 1

    async with asyncio.timeout(HANG_TIMEOUT_S):
        report = await driven(
            canonicalizer(loaded, provider, concurrency=concurrency).run(limit=posts),
            release_one_at_a_time_with_second_calls(),
        )

    assert provider.max_open == concurrency
    assert provider.calls == posts * 2
    assert (report.second_tries, report.second_accepted) == (posts, 0)
    assert await posts_with_news(loaded) == posts


async def test_a_first_call_that_crosses_the_ceiling_starts_no_second_call(
    loaded: AsyncSession,
) -> None:
    expensive = FakeAnswer(content=UNVERIFIED_FIRST, usage=EXPENSIVE_USAGE)
    fake = StagedProvider(expensive, FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, max_usd=Decimal("1.00"), concurrency=1).run()

    assert report.budget_exceeded
    assert fake.stages() == [STAGE]
    assert (report.second_tries, report.second_accepted) == (0, 0)
    # Its first answer is written, null fragment included.
    assert await stored_items(loaded) == [(FIRST_SENTENCE, None)]
    assert report.counters.fragment_mismatches == 1


async def test_a_second_call_open_at_the_ceiling_is_dropped_and_the_first_answer_written(
    loaded: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Call 0 is post A, call 1 is post B, call 2 is the second call of post A."""
    cheap_first = FakeAnswer(content=UNVERIFIED_FIRST)
    expensive = FakeAnswer(content=VERIFIED_SECOND, usage=EXPENSIVE_USAGE)
    answers = {0: cheap_first, 1: expensive, 2: FakeAnswer(content=VERIFIED_SECOND)}
    provider = WindowProvider(lambda index: answers[index])
    crossed = asyncio.Event()
    charge = CostBudget.charge

    def watched_charge(budget: CostBudget, amount: Decimal) -> None:
        try:
            charge(budget, amount)
        except BudgetExceeded:
            crossed.set()
            raise

    monkeypatch.setattr(CostBudget, "charge", watched_charge)

    async def cross_the_ceiling_while_the_second_call_is_open() -> None:
        assert [await provider.started.get() for _ in range(2)] == [0, 1]
        provider.release(0)
        assert await provider.started.get() == 2
        provider.release(1)
        await crossed.wait()
        assert provider.open == 1
        provider.release(2)

    async with asyncio.timeout(HANG_TIMEOUT_S):
        report = await driven(
            canonicalizer(loaded, provider, max_usd=Decimal("1.00"), concurrency=2).run(),
            cross_the_ceiling_while_the_second_call_is_open(),
        )

    assert report.budget_exceeded
    assert [request.stage for request in provider.requests] == [STAGE, STAGE, RETRY_STAGE]
    # The second call ran to its end, so the cache keeps it. It was not cancelled.
    assert sorted(provider.finished) == [0, 1, 2]
    assert provider.cancelled == 0
    # Post A has its first answer, although the second answer would have won.
    assert sorted(await stored_items(loaded), key=str) == sorted(
        [(FIRST_SENTENCE, None), (SECOND_SENTENCE, QUOTE_IN_EVERY_POST)], key=str
    )
    assert (report.second_tries, report.second_accepted) == (1, 0)
    assert report.items == 2
    assert report.counters.fragment_mismatches == 1
    # The dropped answer is neither logged nor charged (ADR-076).
    assert list((await calls_by_post(loaded)).values()) == [[STAGE], [STAGE]]
    assert report.called == 2
    assert report.cost_usd == price_of(provider, STAGE, cheap_first) + price_of(
        provider, STAGE, expensive
    )


async def test_a_replay_with_second_calls_is_free_and_writes_the_same_bytes(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Both calls are cached, so the second run reaches no provider at all."""
    fake = StagedProvider(FakeAnswer(content=UNVERIFIED_FIRST), FakeAnswer(content=VERIFIED_SECOND))
    provider = cached(fake, tmp_path)

    first = await canonicalizer(loaded, provider).run()
    before = await export_news(loaded)
    calls_after_first = fake.calls

    second = await canonicalizer(loaded, provider).run(refresh=True)
    after = await export_news(loaded)

    assert (first.called, first.cache_hits) == (FIXTURE_POSTS * 2, 0)
    assert (second.called, second.cache_hits) == (0, FIXTURE_POSTS * 2)
    assert fake.calls == calls_after_first
    assert second.cost_usd == Decimal(0)
    assert (second.second_tries, second.second_accepted) == (FIXTURE_POSTS, FIXTURE_POSTS)
    assert before != b""
    assert after == before


# --------------------------------------------------------- the language check (ADR-110)

ENGLISH_SENTENCE = "The company released a new model."
ENGLISH_AGAIN = "A new model was released by the company."

#: A first answer whose quote verifies and whose sentence holds no Cyrillic letter.
TRANSLATED_FIRST = answer(news_item(ENGLISH_SENTENCE))


def second_try_counts(report: CanonReport) -> tuple[int, int, int, int]:
    """Posts tried again, those for language, answers accepted, sentences still not Russian."""
    return (
        report.second_tries,
        report.second_tries_for_language,
        report.second_accepted,
        report.counters.sentences_not_russian,
    )


async def rewrite_first_post(session: AsyncSession, new_text: str) -> None:
    """Give the one post a run with a limit of 1 reaches another text."""
    (post,) = await posts_in_scope(session, limit=1)
    await session.execute(update(Post).where(Post.id == post.id).values(text=new_text))
    await session.flush()


async def test_a_translated_sentence_starts_one_second_call_and_its_russian_answer_is_written(
    loaded: AsyncSession,
) -> None:
    fake = StagedProvider(FakeAnswer(content=TRANSLATED_FIRST), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=3)

    # The quote verified, so the sentence alone started the call. Exactly one per post.
    assert fake.stages() == [STAGE, RETRY_STAGE] * 3
    assert await stored_items(loaded) == [(SECOND_SENTENCE, QUOTE_IN_EVERY_POST)] * 3
    assert second_try_counts(report) == (3, 3, 3, 0)
    assert report.counters.fragment_mismatches == 0
    assert list((await calls_by_post(loaded)).values()) == [[STAGE, RETRY_STAGE]] * 3


async def test_a_second_answer_in_english_leaves_the_first_answer_and_is_counted(
    loaded: AsyncSession,
) -> None:
    fake = StagedProvider(
        FakeAnswer(content=TRANSLATED_FIRST), FakeAnswer(content=answer(news_item(ENGLISH_AGAIN)))
    )
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    # The first answer, with its sentence as the model wrote it.
    assert await stored_items(loaded) == [(ENGLISH_SENTENCE, QUOTE_IN_EVERY_POST)]
    assert second_try_counts(report) == (1, 1, 0, 1)
    # Never a third call.
    assert fake.stages() == [STAGE, RETRY_STAGE]


async def test_a_post_with_no_cyrillic_letter_starts_no_second_call_and_counts_nothing(
    loaded: AsyncSession,
) -> None:
    await rewrite_first_post(loaded, "OpenAI released a new model today.")
    first = answer(news_item(ENGLISH_SENTENCE, fragment="released a new model"))
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE]
    assert await stored_items(loaded) == [(ENGLISH_SENTENCE, "released a new model")]
    assert second_try_counts(report) == (0, 0, 0, 0)


async def test_a_russian_post_with_more_latin_than_cyrillic_letters_is_checked(
    loaded: AsyncSession,
) -> None:
    await rewrite_first_post(loaded, "Игра SLAM TANK is out now in Steam Early Access")
    first = answer(news_item("SLAM TANK is out in Steam.", fragment="SLAM TANK"))
    second = answer(news_item("Игра SLAM TANK вышла в Steam.", fragment="SLAM TANK"))
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=second))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE, RETRY_STAGE]
    assert await stored_items(loaded) == [("Игра SLAM TANK вышла в Steam.", "SLAM TANK")]
    assert second_try_counts(report) == (1, 1, 1, 0)


async def test_one_translated_sentence_among_three_items_counts_its_post_once(
    loaded: AsyncSession,
) -> None:
    first = answer(
        news_item("Первое событие."), news_item(ENGLISH_SENTENCE), news_item("Третье событие.")
    )
    # An empty second answer does not win, so the first one is what the report counts.
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=answer()))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE, RETRY_STAGE]
    assert second_try_counts(report) == (1, 1, 0, 1)
    assert report.items == 3


async def test_a_clean_second_answer_with_two_items_replaces_a_first_answer_with_one(
    loaded: AsyncSession,
) -> None:
    fake = StagedProvider(FakeAnswer(content=TRANSLATED_FIRST), FakeAnswer(content=TWO_ITEMS))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    # Both items of the second answer, and no row of the first.
    assert [sentence for sentence, _fragment in await stored_items(loaded)] == [
        "Компания выпустила новую модель.",
        "Регулятор ограничил использование моделей.",
    ]
    assert report.items == 2
    assert second_try_counts(report) == (1, 1, 1, 0)


async def test_a_bad_quote_and_a_translated_sentence_start_one_call_and_count_one_post(
    loaded: AsyncSession,
) -> None:
    first = answer(news_item(ENGLISH_SENTENCE, fragment=QUOTE_IN_NO_POST))
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    # Two reasons, one call: one post in the total and one among the language ones.
    assert fake.stages() == [STAGE, RETRY_STAGE]
    assert second_try_counts(report) == (1, 1, 1, 0)
    assert await stored_items(loaded) == [(SECOND_SENTENCE, QUOTE_IN_EVERY_POST)]


async def test_a_first_answer_with_a_bad_quote_stays_when_the_second_is_in_english(
    loaded: AsyncSession,
) -> None:
    """The second answer verifies, and still loses: its sentence is translated."""
    fake = StagedProvider(
        FakeAnswer(content=UNVERIFIED_FIRST), FakeAnswer(content=answer(news_item(ENGLISH_AGAIN)))
    )
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert await stored_items(loaded) == [(FIRST_SENTENCE, None)]
    # Tried again for the quote, not for language, and nothing written is translated.
    assert second_try_counts(report) == (1, 0, 0, 0)
    assert report.counters.fragment_mismatches == 1
    assert fake.stages() == [STAGE, RETRY_STAGE]


async def test_a_translated_first_answer_at_the_ceiling_is_written_and_counted(
    loaded: AsyncSession,
) -> None:
    """The ceiling case of ADR-094 is not changed: no second call, the first answer stays."""
    expensive = FakeAnswer(content=TRANSLATED_FIRST, usage=EXPENSIVE_USAGE)
    fake = StagedProvider(expensive, FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, max_usd=Decimal("1.00"), concurrency=1).run()

    assert report.budget_exceeded
    assert fake.stages() == [STAGE]
    assert await stored_items(loaded) == [(ENGLISH_SENTENCE, QUOTE_IN_EVERY_POST)]
    assert second_try_counts(report) == (0, 0, 0, 1)


# --------------------------------------------------------- the keyword check (ADR-128)

LATIN_KEYWORDS = ("sboi", "dostupnost", "internet")

#: A first answer whose quote verifies, whose sentence is Russian and whose keywords
#: hold no Cyrillic letter.
LATIN_FIRST = answer(news_item(FIRST_SENTENCE, keywords=LATIN_KEYWORDS))


def keyword_try_counts(report: CanonReport) -> tuple[int, int, int, int]:
    """Posts tried again, those for keywords, answers accepted, items left with Latin only."""
    return (
        report.second_tries,
        report.second_tries_for_keywords,
        report.second_accepted,
        report.counters.items_latin_keywords,
    )


async def stored_keywords(session: AsyncSession) -> list[list[str]]:
    """The keywords of every item that has one, by post and item, each in stored order."""
    rows = await session.execute(
        select(News.id, Keyword.text)
        .join(NewsKeyword, NewsKeyword.news_id == News.id)
        .join(Keyword, Keyword.id == NewsKeyword.keyword_id)
        .order_by(News.post_id, News.idx, NewsKeyword.idx)
    )
    out: dict[int, list[str]] = {}
    for news_id, keyword in rows.all():
        out.setdefault(news_id, []).append(keyword)
    return list(out.values())


async def test_latin_only_keywords_start_one_second_call_and_its_russian_answer_is_written(
    loaded: AsyncSession,
) -> None:
    fake = StagedProvider(FakeAnswer(content=LATIN_FIRST), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=3)

    # The quote verified and the sentence is Russian, so the keywords alone started the
    # call. Exactly one per post.
    assert fake.stages() == [STAGE, RETRY_STAGE] * 3
    assert await stored_items(loaded) == [(SECOND_SENTENCE, QUOTE_IN_EVERY_POST)] * 3
    assert await stored_keywords(loaded) == [list(KEYWORDS)] * 3
    assert keyword_try_counts(report) == (3, 3, 3, 0)
    # Not counted among the language ones, and nothing else was wrong.
    assert second_try_counts(report) == (3, 0, 3, 0)
    assert report.counters.fragment_mismatches == 0
    assert list((await calls_by_post(loaded)).values()) == [[STAGE, RETRY_STAGE]] * 3


async def test_a_second_answer_with_latin_only_keywords_does_not_win(
    loaded: AsyncSession,
) -> None:
    second = answer(news_item(SECOND_SENTENCE, keywords=("ai", "tech")))
    fake = StagedProvider(FakeAnswer(content=LATIN_FIRST), FakeAnswer(content=second))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    # The first answer as the model wrote it, Latin keywords included.
    assert await stored_items(loaded) == [(FIRST_SENTENCE, QUOTE_IN_EVERY_POST)]
    assert await stored_keywords(loaded) == [list(LATIN_KEYWORDS)]
    assert keyword_try_counts(report) == (1, 1, 0, 1)
    # Never a third call.
    assert fake.stages() == [STAGE, RETRY_STAGE]


async def test_latin_keywords_on_a_post_with_no_cyrillic_letter_start_no_second_call(
    loaded: AsyncSession,
) -> None:
    await rewrite_first_post(loaded, "OpenAI released a new model today.")
    first = answer(
        news_item(ENGLISH_SENTENCE, fragment="released a new model", keywords=LATIN_KEYWORDS)
    )
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE]
    assert await stored_keywords(loaded) == [list(LATIN_KEYWORDS)]
    assert keyword_try_counts(report) == (0, 0, 0, 0)


async def test_an_item_with_no_keyword_starts_no_second_call_and_is_counted(
    loaded: AsyncSession,
) -> None:
    first = answer(news_item(FIRST_SENTENCE, keywords=()))
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE]
    assert await stored_items(loaded) == [(FIRST_SENTENCE, QUOTE_IN_EVERY_POST)]
    assert await stored_keywords(loaded) == []
    assert report.counters.items_without_keywords == 1
    assert (report.items, report.keywords) == (1, 0)
    assert keyword_try_counts(report) == (0, 0, 0, 0)


async def test_a_mixed_keyword_starts_no_second_call_and_the_run_counts_it(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One keyword is repaired and one stays mixed, in every post of the run (ADR-143)."""
    written = ("технологии", "s" + "вязь", "и" + "i" + "-агенты")
    fake = StagedProvider(
        FakeAnswer(content=answer(news_item(FIRST_SENTENCE, keywords=written))),
        FakeAnswer(content=VERIFIED_SECOND),
    )
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert fake.stages() == [STAGE] * FIXTURE_POSTS
    assert await stored_keywords(loaded) == [["технологии", "связь"]] * FIXTURE_POSTS
    assert lines[2] == (
        f"keyword drops: 0 empty, 0 too long, {FIXTURE_POSTS} mixed, 0 repeated, 0 names, "
        f"0 over the cap; {FIXTURE_POSTS} repaired"
    )
    assert NO_SECOND_TRY_LINE in lines


async def test_three_reasons_on_one_post_still_start_one_call(loaded: AsyncSession) -> None:
    """A bad quote, a translated sentence and Latin keywords: one post, one second call."""
    first = answer(news_item(ENGLISH_SENTENCE, fragment=QUOTE_IN_NO_POST, keywords=LATIN_KEYWORDS))
    fake = StagedProvider(FakeAnswer(content=first), FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert fake.stages() == [STAGE, RETRY_STAGE]
    assert report.second_tries == 1
    assert (report.second_tries_for_language, report.second_tries_for_keywords) == (1, 1)
    assert report.second_accepted == 1
    assert await stored_items(loaded) == [(SECOND_SENTENCE, QUOTE_IN_EVERY_POST)]
    assert list((await calls_by_post(loaded)).values()) == [[STAGE, RETRY_STAGE]]


async def test_a_first_answer_with_a_bad_quote_stays_when_the_second_has_latin_keywords(
    loaded: AsyncSession,
) -> None:
    """The second answer verifies, and still loses: its keywords fail the check."""
    second = answer(news_item(SECOND_SENTENCE, keywords=LATIN_KEYWORDS))
    fake = StagedProvider(FakeAnswer(content=UNVERIFIED_FIRST), FakeAnswer(content=second))
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)

    assert await stored_items(loaded) == [(FIRST_SENTENCE, None)]
    assert await stored_keywords(loaded) == [list(KEYWORDS)]
    # Tried again for the quote, not for keywords, and nothing written has Latin keywords.
    assert keyword_try_counts(report) == (1, 0, 0, 0)
    assert report.counters.fragment_mismatches == 1


async def test_latin_keywords_at_the_ceiling_are_written_and_counted(
    loaded: AsyncSession,
) -> None:
    """The ceiling case of ADR-094 is not changed: no second call, the first answer stays."""
    expensive = FakeAnswer(content=LATIN_FIRST, usage=EXPENSIVE_USAGE)
    fake = StagedProvider(expensive, FakeAnswer(content=VERIFIED_SECOND))
    report = await canonicalizer(loaded, fake, max_usd=Decimal("1.00"), concurrency=1).run()

    assert report.budget_exceeded
    assert fake.stages() == [STAGE]
    assert await stored_keywords(loaded) == [list(LATIN_KEYWORDS)]
    assert keyword_try_counts(report) == (0, 0, 0, 1)


# ---------------------------------------------------------------------- the vocabulary


async def test_a_run_against_an_empty_vocabulary_refuses_and_names_the_seed_command(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    """A run with no vocabulary would propose all 16 values. The CLI turns this into exit 1."""
    await load_snapshot(committing_session, fixture_snapshot())
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))

    with pytest.raises(VocabularyNotSeeded) as raised:
        await canonicalizer(committing_session, cached(fake, tmp_path)).run()

    assert "facets seed" in str(raised.value)
    assert fake.calls == 0


async def test_the_vocabulary_snapshot_carries_the_axes_in_prompt_order(
    loaded: AsyncSession,
) -> None:
    """Order comes from AXIS_KEYS, not from facets.id, so the prompt is database-independent."""
    vocabulary = await load_vocabulary(loaded)

    assert [axis.key for axis in vocabulary.axes] == ["event_type", "geo"]
    event_type = vocabulary.axis("event_type")
    assert event_type is not None
    assert event_type.values[-1].slug == "other"
    # What the prompt shows beside the slug comes from the database too (ADR-073).
    first = event_type.values[0]
    assert (first.slug, first.label_en) == ("release", "Release or launch")
    assert event_type.resolve("запуск") is not None
    assert event_type.resolve("запуск") == event_type.resolve("release")


async def test_an_inactive_value_misses_the_lookup_and_becomes_a_proposal(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Deactivating a value is an admin decision, and a run has to honour it."""
    value = (
        await loaded.execute(select(FacetValue).where(FacetValue.slug == "benchmark"))
    ).scalar_one()
    value.is_active = False
    await loaded.flush()

    fake = FakeProvider(
        FakeAnswer(content=answer(news_item("Модель обошла другую.", event_type="benchmark")))
    )
    await canonicalizer(loaded, cached(fake, tmp_path)).run()

    candidates = (await loaded.execute(select(TagCandidate.proposed_slug))).scalars().all()
    assert "benchmark" in candidates


# ------------------------------------------------------------------- the tag candidates


async def test_running_twice_leaves_the_candidate_counts_where_they_were(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """ADR-020 promotes at five items from three channels. A replay must not inflate that."""
    provider = cached(FakeProvider(FakeAnswer(content=WITH_PROPOSAL)), tmp_path)
    await canonicalizer(loaded, provider).run()
    first = (
        await loaded.execute(
            select(TagCandidate.proposed_slug, TagCandidate.item_count, TagCandidate.channel_count)
        )
    ).all()

    await canonicalizer(loaded, provider).run(refresh=True)
    second = (
        await loaded.execute(
            select(TagCandidate.proposed_slug, TagCandidate.item_count, TagCandidate.channel_count)
        )
    ).all()

    assert first == [("award", FIXTURE_POSTS, 2)]
    assert second == first


async def test_a_proposal_that_disappears_removes_its_pending_candidate(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Fixing a prompt should also clear what the old prompt proposed."""
    await canonicalizer(
        loaded, cached(FakeProvider(FakeAnswer(content=WITH_PROPOSAL)), tmp_path / "a")
    ).run()
    assert (await loaded.execute(select(TagCandidate.proposed_slug))).scalars().all() == ["award"]

    report = await canonicalizer(
        loaded, cached(FakeProvider(FakeAnswer(content=TWO_ITEMS)), tmp_path / "b")
    ).run(refresh=True)

    assert (await loaded.execute(select(TagCandidate.proposed_slug))).scalars().all() == []
    assert report.candidates_removed == 1


async def test_a_decided_candidate_survives_a_re_run(loaded: AsyncSession, tmp_path: Path) -> None:
    """An admin's decision is history, and a run never deletes history."""
    await canonicalizer(
        loaded, cached(FakeProvider(FakeAnswer(content=WITH_PROPOSAL)), tmp_path / "a")
    ).run()
    candidate = (await loaded.execute(select(TagCandidate))).scalars().one()
    candidate.status = "rejected"
    await loaded.flush()

    await canonicalizer(
        loaded, cached(FakeProvider(FakeAnswer(content=TWO_ITEMS)), tmp_path / "b")
    ).run(refresh=True)

    survivor = (await loaded.execute(select(TagCandidate))).scalars().one()
    assert survivor.status == "rejected"
    # Its evidence is gone, so its counts are zero — but the row itself stays.
    assert (survivor.item_count, survivor.channel_count) == (0, 0)


def proposing_lawsuit(label: str | None, justification: str | None) -> str:
    """One post's answer: an unknown `event_type` value and the proposal that goes with it."""
    return answer(
        news_item(
            "Истец подал иск к компании.",
            event_type="lawsuit",
            proposed=[
                {
                    "axis": "event_type",
                    "slug": "lawsuit",
                    "label_ru": label,
                    "justification_ru": justification,
                }
            ],
        )
    )


async def lawsuit_text_after(session: AsyncSession, answers: list[str]) -> tuple[str | None, ...]:
    """Write one post per answer, in that order, and read the candidate's two texts."""
    fake = FakeProvider([FakeAnswer(content=content) for content in answers])
    await canonicalizer(session, fake, concurrency=1).run(limit=len(answers))
    row = (
        await session.execute(
            select(TagCandidate.proposed_label_ru, TagCandidate.justification_ru).where(
                TagCandidate.proposed_slug == "lawsuit"
            )
        )
    ).one()
    return tuple(row)


@pytest.mark.parametrize("reverse", [False, True], ids=["larger first", "smaller first"])
async def test_a_candidates_text_is_the_one_that_sorts_first(
    loaded: AsyncSession, reverse: bool
) -> None:
    """Posts are written in finish order, so "first seen" was not a rule (ADR-077)."""
    answers = [
        proposing_lawsuit("Суд", "Пост про суд"),
        proposing_lawsuit("Иск", "Истец подал иск"),
    ]

    text = await lawsuit_text_after(loaded, answers[::-1] if reverse else answers)

    assert text == ("Иск", "Истец подал иск")


@pytest.mark.parametrize("reverse", [False, True], ids=["a then b", "b then a"])
async def test_a_candidates_label_and_justification_are_picked_separately(
    loaded: AsyncSession, reverse: bool
) -> None:
    """The row's two texts can come from two different posts."""
    answers = [
        proposing_lawsuit("Иск", "Пост про суд"),
        proposing_lawsuit("Суд", "Истец подал иск"),
    ]

    text = await lawsuit_text_after(loaded, answers[::-1] if reverse else answers)

    assert text == ("Иск", "Истец подал иск")


@pytest.mark.parametrize("reverse", [False, True], ids=["empty first", "empty last"])
async def test_a_proposal_with_no_text_never_erases_text(
    loaded: AsyncSession, reverse: bool
) -> None:
    """`LEAST` skips nulls, so a missing label is not the smallest one."""
    answers = [proposing_lawsuit(None, None), proposing_lawsuit("Суд", "Пост про суд")]

    text = await lawsuit_text_after(loaded, answers[::-1] if reverse else answers)

    assert text == ("Суд", "Пост про суд")


async def test_a_decided_candidate_keeps_its_text(loaded: AsyncSession) -> None:
    """What the admin read when they decided is history, like the row itself."""
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)
    event_type_id = (
        await loaded.execute(select(Facet.id).where(Facet.key == "event_type"))
    ).scalar_one()
    stored = TagCandidate(
        facet_id=event_type_id,
        proposed_slug="lawsuit",
        proposed_label_ru="Суд",
        justification_ru="Пост про суд",
        status="rejected",
        first_seen_at=long_ago,
        last_seen_at=long_ago,
        created_at=long_ago,
        updated_at=long_ago,
    )
    loaded.add(stored)
    await loaded.flush()

    fake = FakeProvider(FakeAnswer(content=proposing_lawsuit("Иск", "Истец подал иск")))
    await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    await loaded.refresh(stored)

    assert stored.status == "rejected"
    assert (stored.proposed_label_ru, stored.justification_ru) == ("Суд", "Пост про суд")
    assert stored.first_seen_at == long_ago
    assert stored.last_seen_at > long_ago


# ------------------------------------------------------------------------- per channel


async def test_re_running_one_channel_leaves_the_other_channels_news_untouched(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """A --channel run must not wipe the thirteen channels it was not asked about."""
    provider = cached(FakeProvider(FakeAnswer(content=TWO_ITEMS)), tmp_path)
    await canonicalizer(loaded, provider).run()
    before = await news_ids_by_channel(loaded)
    assert sorted(before) == ["exploitex", "neuroset_vidit"]

    await canonicalizer(loaded, provider).run(["exploitex"], refresh=True)
    after = await news_ids_by_channel(loaded)

    assert after["neuroset_vidit"] == before["neuroset_vidit"]
    # Renumbered, as ADR-038 expects — the count is what has to hold.
    assert len(after["exploitex"]) == len(before["exploitex"])
    assert after["exploitex"] != before["exploitex"]


# ------------------------------------------------------------------------------ export


async def test_exporting_twice_gives_identical_bytes(loaded: AsyncSession, tmp_path: Path) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(fake, tmp_path)).run()

    assert await export_news(loaded) == await export_news(loaded)


async def test_the_export_sorts_by_channel_then_message_id_then_index(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(fake, tmp_path)).run()

    rows = [json.loads(line) for line in (await export_news(loaded)).decode("utf-8").splitlines()]
    keys = [(row["channel"], row["msg_id"], row["idx"]) for row in rows]

    assert len(keys) == FIXTURE_POSTS * 2
    assert keys == sorted(keys)
    assert {row["idx"] for row in rows} == {0, 1}
    assert len({row["channel"] for row in rows}) == 2


async def test_the_export_carries_the_permalink_and_omits_ids_and_timestamps(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Nothing a clock can change, because "identical twice" has to stay testable."""
    fake = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(fake, tmp_path)).run()

    first = json.loads((await export_news(loaded)).decode("utf-8").splitlines()[0])

    assert first["permalink"].startswith("https://t.me/")
    assert set(first) == {
        "channel",
        "msg_id",
        "permalink",
        "idx",
        "canonical_sentence",
        "fragment",
        "lang",
        "event_type",
        "geo",
        "content_sha256",
        "facets",
        "entities",
        "keywords",
    }
    assert first["keywords"] == list(KEYWORDS)
    assert first["facets"] == [
        {"axis": "event_type", "slug": "release", "confidence": pytest.approx(0.9)},
        {"axis": "geo", "slug": "ru", "confidence": pytest.approx(0.9)},
    ]
    assert first["entities"] == [
        {
            "kind": "company",
            "name": "OpenAI",
            "name_normalized": "openai",
            "role": "subject",
        }
    ]


async def test_an_export_with_no_news_is_empty_rather_than_an_error(
    loaded: AsyncSession,
) -> None:
    assert await export_news(loaded) == b""


def test_write_export_creates_the_directory_it_needs(tmp_path: Path) -> None:
    target = write_export(b"one\n", tmp_path / "nested" / "news.jsonl")

    assert target.read_bytes() == b"one\n"


# ----------------------------------------------- keywords in the tables (ADR-125, ADR-128)

FIRST_KEYWORDS = ["технологии", "языковые модели", "абрикосы"]
SECOND_KEYWORDS = ["телевидение", "технологии"]

#: Neither list is in alphabetical order, and both items carry «технологии».
SHARED_KEYWORD = answer(
    news_item("Компания выпустила новую модель.", keywords=FIRST_KEYWORDS),
    news_item("Телеканал вручил премию.", keywords=SECOND_KEYWORDS),
)


async def keyword_texts(session: AsyncSession) -> list[str]:
    return sorted((await session.execute(select(Keyword.text))).scalars().all())


async def keyword_links(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(NewsKeyword))).scalar_one()


async def test_a_run_writes_each_keyword_once_and_links_every_item_in_order(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=SHARED_KEYWORD))
    report = await canonicalizer(loaded, cached(fake, tmp_path)).run()

    # 19 posts and 38 items name four texts between them: four rows, none with a vector.
    assert await keyword_texts(loaded) == sorted({*FIRST_KEYWORDS, *SECOND_KEYWORDS})
    vectors = await loaded.execute(select(func.count(Keyword.embedding_model)))
    assert vectors.scalar_one() == 0
    assert await keyword_links(loaded) == FIXTURE_POSTS * 5
    assert await stored_keywords(loaded) == [FIRST_KEYWORDS, SECOND_KEYWORDS] * FIXTURE_POSTS
    places = await loaded.execute(
        select(NewsKeyword.idx)
        .join(Keyword, Keyword.id == NewsKeyword.keyword_id)
        .where(Keyword.text == "технологии")
        .distinct()
    )
    assert sorted(places.scalars().all()) == [0, 1]
    # The pass counts what it stored.
    assert (report.items, report.keywords) == (FIXTURE_POSTS * 2, FIXTURE_POSTS * 5)
    assert report.keywords_per_item == pytest.approx(2.5)
    assert report.counters == CanonCounters()


async def test_a_re_run_replaces_the_links_and_keeps_a_keyword_no_item_uses(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """The links go with the item. The keyword row stays until `keywords build` deletes it."""
    first = FakeProvider(FakeAnswer(content=SHARED_KEYWORD))
    await canonicalizer(loaded, cached(first, tmp_path / "a")).run()

    replaced = answer(news_item("Компания выпустила новую модель.", keywords=["космос"]))
    second = FakeProvider(FakeAnswer(content=replaced))
    await canonicalizer(loaded, cached(second, tmp_path / "b")).run(refresh=True)

    assert await stored_keywords(loaded) == [["космос"]] * FIXTURE_POSTS
    assert await keyword_links(loaded) == FIXTURE_POSTS
    orphans = await loaded.execute(
        select(func.count())
        .select_from(NewsKeyword)
        .where(NewsKeyword.news_id.not_in(select(News.id)))
    )
    assert orphans.scalar_one() == 0
    assert await keyword_texts(loaded) == sorted({*FIRST_KEYWORDS, *SECOND_KEYWORDS, "космос"})


async def test_deleting_an_item_deletes_its_keyword_links(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    fake = FakeProvider(FakeAnswer(content=SHARED_KEYWORD))
    await canonicalizer(loaded, cached(fake, tmp_path)).run(limit=1)
    assert await keyword_links(loaded) == 5

    await loaded.execute(delete(News).where(News.idx == 0))

    assert await stored_keywords(loaded) == [SECOND_KEYWORDS]
    assert await keyword_links(loaded) == 2


async def test_a_keyword_that_is_already_stored_keeps_its_row_and_its_vector(
    loaded: AsyncSession,
) -> None:
    """A run writes the text and nothing else, so a build's vector survives it (ADR-129)."""
    long_ago = datetime(2026, 1, 1, tzinfo=UTC)
    label = f"{FAKE_EMBEDDER_LABEL}|kw:0123456789ab"
    stored = Keyword(
        text="технологии",
        embedding=fake_vector("технологии"),
        embedding_model=label,
        created_at=long_ago,
    )
    loaded.add(stored)
    await loaded.flush()

    fake = FakeProvider(FakeAnswer(content=SHARED_KEYWORD))
    await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    await loaded.refresh(stored)

    assert (stored.embedding_model, stored.created_at) == (label, long_ago)
    assert stored.embedding is not None
    assert (await keyword_texts(loaded)).count("технологии") == 1
    linked = await loaded.execute(
        select(func.count()).select_from(NewsKeyword).where(NewsKeyword.keyword_id == stored.id)
    )
    assert linked.scalar_one() == 2


async def test_the_export_carries_the_keywords_in_the_stored_order(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """The order the model wrote them in, not the order of the text (ADR-126)."""
    answers = [
        FakeAnswer(content=SHARED_KEYWORD),
        FakeAnswer(content=answer(news_item("Компания выпустила новую модель.", keywords=()))),
    ]
    await canonicalizer(loaded, FakeProvider(answers), concurrency=1).run(limit=2)

    rows = [json.loads(line) for line in (await export_news(loaded)).decode("utf-8").splitlines()]

    assert [row["keywords"] for row in rows] == [FIRST_KEYWORDS, SECOND_KEYWORDS, []]
    assert sorted(FIRST_KEYWORDS) != FIRST_KEYWORDS
    assert await export_news(loaded) == await export_news(loaded)


# ------------------------------------------------- totals of the whole schema (ADR-090)

#: One item with three keywords and one with one: two per item over any number of posts.
THREE_AND_ONE = answer(
    news_item(
        "Компания выпустила новую модель.",
        keywords=("технологии", "искусственный интеллект", "языковые модели"),
    ),
    news_item("Телеканал вручил премию.", keywords=("телевидение",)),
)

NO_SECOND_TRY_LINE = (
    "second try: 0 posts (0 for language, 0 for keywords), 0 accepted; "
    "0 sentences still not Russian, 0 items left with Latin keywords only"
)


class _Transport:
    """What `cmd_canon_run` closes when it is done. Nothing to close here."""

    async def aclose(self) -> None:
        return None


def run_command_over(
    session: AsyncSession, provider: LLMProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Point `cmd_canon_run` at the test session and a fake provider."""

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (provider, _Transport())
    )


async def canon_run(
    capsys: pytest.CaptureFixture[str],
    *,
    channels: list[str] | None = None,
    refresh: bool = False,
    dry_run: bool = False,
) -> list[str]:
    """Run the command and return the lines it printed."""
    exit_code = await cmd_canon_run(None, channels, None, 4, None, refresh, dry_run)
    assert exit_code == 0
    return capsys.readouterr().out.splitlines()


def totals_line(lines: Sequence[str]) -> str:
    (line,) = [line for line in lines if line.startswith("schema total:")]
    return line


async def test_a_replayed_pass_prints_the_same_schema_totals_as_the_first(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProvider(FakeAnswer(content=THREE_AND_ONE))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    first = await canon_run(capsys)
    calls_after_first = fake.calls
    second = await canon_run(capsys, refresh=True)

    assert fake.calls == calls_after_first
    assert f"{FIXTURE_POSTS} cached" in second[0]
    assert totals_line(first) == "schema total: 38 items, 100.0% verified, 2.00 keywords per item"
    assert NO_SECOND_TRY_LINE in first
    assert totals_line(second) == totals_line(first)
    # The line is the schema, so it has to agree with a plain count over the tables.
    stored = (await loaded.execute(text("SELECT count(*), count(fragment) FROM news"))).one()
    keywords = await loaded.execute(text("SELECT count(*) FROM news_keywords"))
    assert (*stored, keywords.scalar_one()) == (38, 38, 76)


async def test_a_channel_run_prints_the_totals_of_every_channel(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProvider(FakeAnswer(content=THREE_AND_ONE))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)
    await canon_run(capsys)

    lines = await canon_run(capsys, channels=["exploitex"], refresh=True)

    # The pass is one channel of 7 posts and 14 items; the schema still holds both.
    assert lines[0].startswith("7 post(s): 0 called, 7 cached, 14 items")
    assert totals_line(lines) == "schema total: 38 items, 100.0% verified, 2.00 keywords per item"


async def test_a_dry_run_prints_no_schema_totals(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProvider(FakeAnswer(content=THREE_AND_ONE))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys, dry_run=True)

    assert not any(line.startswith("schema total:") for line in lines)


async def test_a_dry_run_prints_the_cached_posts_and_the_calls_it_would_make(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProvider(FakeAnswer(content=THREE_AND_ONE))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)
    await canon_run(capsys, channels=["exploitex"])

    lines = await canon_run(capsys, dry_run=True, refresh=True)

    assert lines[0].startswith(
        f"{FIXTURE_POSTS} post(s): 7 cached, {FIXTURE_POSTS - 7} would be called, estimated $"
    )


async def test_an_empty_schema_prints_zeros(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """No item at all: the shares are zero, not a division by zero."""
    fake = FakeProvider(FakeAnswer(content=answer()))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert totals_line(lines) == "schema total: 0 items, 0.0% verified, 0.00 keywords per item"
    assert lines[1].startswith("keywords: 0.00 per item, 0 items with none; ")


async def test_schema_totals_count_a_stored_quote_as_verified(
    loaded: AsyncSession, tmp_path: Path
) -> None:
    """Verified is a non-null `fragment`, the meaning `fragment_verified_share` has."""
    fake = FakeProvider(FakeAnswer(content=THREE_AND_ONE))
    await canonicalizer(loaded, cached(fake, tmp_path)).run()
    first = (await loaded.execute(select(News).order_by(News.id).limit(1))).scalar_one()
    first.fragment = None
    await loaded.flush()

    totals = await schema_totals(loaded)

    assert (totals.items, totals.verified_items, totals.keywords) == (38, 37, 76)
    assert totals.verified_share == pytest.approx(37 / 38)
    assert totals.keywords_per_item == pytest.approx(2.0)


async def test_the_pass_lines_print_the_second_tries_and_the_accepted_answers(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = StagedProvider(FakeAnswer(content=UNVERIFIED_FIRST), FakeAnswer(content=VERIFIED_SECOND))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert lines[0].startswith(f"{FIXTURE_POSTS} post(s): {FIXTURE_POSTS * 2} called, 0 cached")
    assert (
        f"second try: {FIXTURE_POSTS} posts (0 for language, 0 for keywords), "
        f"{FIXTURE_POSTS} accepted; "
        "0 sentences still not Russian, 0 items left with Latin keywords only"
    ) in lines
    assert totals_line(lines).startswith(f"schema total: {FIXTURE_POSTS} items, 100.0% verified")


async def test_the_pass_line_counts_the_posts_tried_again_for_language(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = StagedProvider(FakeAnswer(content=TRANSLATED_FIRST), FakeAnswer(content=VERIFIED_SECOND))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert (
        f"second try: {FIXTURE_POSTS} posts ({FIXTURE_POSTS} for language, 0 for keywords), "
        f"{FIXTURE_POSTS} accepted; "
        "0 sentences still not Russian, 0 items left with Latin keywords only"
    ) in lines


def test_the_pass_line_reads_as_the_design_writes_it(capsys: pytest.CaptureFixture[str]) -> None:
    """The line of the epic, word for word, with one sentence and one item in the singular."""
    report = CanonReport(
        second_tries=107,
        second_tries_for_language=3,
        second_tries_for_keywords=5,
        second_accepted=104,
        counters=CanonCounters(sentences_not_russian=1, items_latin_keywords=1),
    )

    _print_canon(report, dry_run=False)

    assert (
        "second try: 107 posts (3 for language, 5 for keywords), 104 accepted; "
        "1 sentence still not Russian, 1 item left with Latin keywords only"
        in capsys.readouterr().out.splitlines()
    )


def test_the_keywords_line_prints_the_mean_and_the_items_with_none(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The line that held `domain=other` (ADR-127). Its second half did not change."""
    report = CanonReport(
        items=215,
        keywords=1314,
        counters=CanonCounters(items_without_keywords=1, fragment_mismatches=2),
    )

    _print_canon(report, dry_run=False)

    lines = capsys.readouterr().out.splitlines()
    assert lines[1] == (
        "keywords: 6.11 per item, 1 item with none; "
        "fragment mismatches: 2 (99.1% verified); dropped entities: 0"
    )
    assert "domain" not in "\n".join(lines)


def test_the_drops_line_stands_after_the_keywords_line(capsys: pytest.CaptureFixture[str]) -> None:
    """One count per drop rule, in the order the rules run (ADR-139), then the repairs (ADR-143)."""
    report = CanonReport(
        counters=CanonCounters(
            keywords_empty=1,
            keywords_too_long=2,
            keywords_mixed=3,
            keywords_repeated=30,
            keywords_named=4,
            keywords_over_cap=5,
            keywords_repaired=21,
        )
    )

    _print_canon(report, dry_run=False)

    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("keywords: ")
    assert lines[2] == (
        "keyword drops: 1 empty, 2 too long, 3 mixed, 30 repeated, 4 names, 5 over the cap; "
        "21 repaired"
    )


def test_the_drops_line_is_printed_when_nothing_was_dropped(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_canon(CanonReport(), dry_run=False)

    assert (
        "keyword drops: 0 empty, 0 too long, 0 mixed, 0 repeated, 0 names, 0 over the cap; "
        "0 repaired" in capsys.readouterr().out.splitlines()
    )


def test_a_dry_run_prints_no_drops_line(capsys: pytest.CaptureFixture[str]) -> None:
    report = CanonReport(
        estimated_cost_usd=0.0125,
        counters=CanonCounters(keywords_empty=1, keywords_over_cap=5),
    )

    _print_canon(report, dry_run=True)

    assert "keyword drops" not in capsys.readouterr().out


async def test_the_pass_lines_print_the_keyword_numbers_of_the_run(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Every post is tried again for keywords, and no second answer wins."""
    second = answer(news_item(SECOND_SENTENCE, keywords=("ai",)))
    fake = StagedProvider(FakeAnswer(content=LATIN_FIRST), FakeAnswer(content=second))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert lines[1].startswith("keywords: 3.00 per item, 0 items with none; ")
    assert lines[3] == (
        f"second try: {FIXTURE_POSTS} posts (0 for language, {FIXTURE_POSTS} for keywords), "
        "0 accepted; 0 sentences still not Russian, "
        f"{FIXTURE_POSTS} items left with Latin keywords only"
    )
    assert totals_line(lines) == (
        f"schema total: {FIXTURE_POSTS} items, 100.0% verified, 3.00 keywords per item"
    )


async def test_the_pass_line_counts_the_items_with_no_keyword(
    loaded: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    one_bare = answer(news_item(FIRST_SENTENCE, keywords=()), news_item(SECOND_SENTENCE))
    fake = FakeProvider(FakeAnswer(content=one_bare))
    run_command_over(loaded, cached(fake, tmp_path), monkeypatch)

    lines = await canon_run(capsys)

    assert lines[1].startswith(f"keywords: 1.00 per item, {FIXTURE_POSTS} items with none; ")
    assert NO_SECOND_TRY_LINE in lines


# ------------------------------------------------- items of an earlier run (ADR-120)

FAILED_CALL = FakeAnswer(content="", status="error", error="502")
REJECTED_ANSWER = FakeAnswer(content='{"items": [{"canonical_sentence": 7}]}')

KEPT_LINE = "1 post keeps items of an earlier run"


def kept_events(logs: list[dict[str, Any]]) -> list[tuple[str, int]]:
    """Every `canon_old_items_kept` event as (level, post id)."""
    return [
        (entry["log_level"], entry["post_id"])
        for entry in logs
        if entry["event"] == "canon_old_items_kept"
    ]


@pytest.mark.parametrize(
    ("nothing", "skipped"),
    [(FAILED_CALL, SKIP_CALL_FAILED), (REJECTED_ANSWER, SKIP_BAD_ANSWER)],
    ids=["failed call", "rejected answer"],
)
async def test_a_refresh_that_gets_no_answer_counts_the_post_that_keeps_its_old_items(
    loaded: AsyncSession,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    nothing: FakeAnswer,
    skipped: str,
) -> None:
    good = FakeProvider(FakeAnswer(content=TWO_ITEMS))
    await canonicalizer(loaded, cached(good, tmp_path)).run()
    before = await export_news(loaded)
    (post,) = await posts_in_scope(loaded, limit=1, refresh=True)

    broken = cached(FakeProvider(nothing), tmp_path / "cold")
    with capture_logs() as logs:
        report = await canonicalizer(loaded, broken).run(limit=1, refresh=True)
    _print_canon(report, dry_run=False)

    assert report.skipped == {skipped: 1}
    assert report.old_items_kept == 1
    assert kept_events(logs) == [("warning", post.id)]
    assert await export_news(loaded) == before
    lines = capsys.readouterr().out.splitlines()
    # One more line, directly after the `second try` line.
    assert lines[4] == KEPT_LINE
    assert lines[3].startswith("second try: ")


async def test_a_failed_call_on_a_post_with_no_items_counts_nothing_and_prints_no_line(
    loaded: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = cached(FakeProvider(FAILED_CALL), tmp_path)
    with capture_logs() as logs:
        report = await canonicalizer(loaded, broken).run(limit=1)
    _print_canon(report, dry_run=False)

    assert report.skipped == {SKIP_CALL_FAILED: 1}
    assert report.old_items_kept == 0
    assert kept_events(logs) == []
    assert "earlier run" not in capsys.readouterr().out


def test_the_kept_line_is_in_the_plural_for_several_posts(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_canon(CanonReport(old_items_kept=3), dry_run=False)

    assert "3 posts keep items of an earlier run" in capsys.readouterr().out.splitlines()


# ------------------------------------------------- second calls that failed (ADR-124)


async def test_a_failed_second_call_is_counted_and_the_first_answer_is_written(
    loaded: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = StagedProvider(FakeAnswer(content=UNVERIFIED_FIRST), FAILED_CALL)
    with capture_logs() as logs:
        report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    _print_canon(report, dry_run=False)

    assert report.second_calls_failed == 1
    assert (report.second_tries, report.second_accepted) == (1, 0)
    # The post is written with its first answer and skips nothing, both as before.
    assert await stored_items(loaded) == [(FIRST_SENTENCE, None)]
    assert report.skipped == {}
    assert [entry["event"] for entry in logs].count("canon_second_call_failed") == 1
    lines = capsys.readouterr().out.splitlines()
    # One more line, directly after the `second try` line.
    assert lines[3].startswith("second try: 1 posts")
    assert lines[4] == "1 second call failed"


@pytest.mark.parametrize(
    "second",
    [
        FakeAnswer(content=answer()),
        FakeAnswer(content=answer(news_item(SECOND_SENTENCE, fragment=QUOTE_IN_NO_POST))),
        REJECTED_ANSWER,
    ],
    ids=["empty", "a mismatch", "rejected"],
)
async def test_a_second_answer_that_is_rejected_or_lost_is_not_a_failed_second_call(
    loaded: AsyncSession, capsys: pytest.CaptureFixture[str], second: FakeAnswer
) -> None:
    fake = StagedProvider(FakeAnswer(content=UNVERIFIED_FIRST), second)
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    _print_canon(report, dry_run=False)

    assert (report.second_tries, report.second_accepted) == (1, 0)
    assert report.second_calls_failed == 0
    assert "failed" not in capsys.readouterr().out


async def test_a_run_with_no_second_call_prints_no_failed_line(
    loaded: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = StagedProvider(FakeAnswer(content=VERIFIED_SECOND), FAILED_CALL)
    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    _print_canon(report, dry_run=False)

    assert (report.second_tries, report.second_calls_failed) == (0, 0)
    assert "failed" not in capsys.readouterr().out


def test_the_failed_line_is_in_the_plural_and_stands_before_the_kept_line(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _print_canon(CanonReport(second_calls_failed=17, old_items_kept=1), dry_run=False)

    lines = capsys.readouterr().out.splitlines()
    assert lines[3].startswith("second try: ")
    assert lines[4:6] == ["17 second calls failed", KEPT_LINE]


# ------------------------------------------------------------- the billed cost (ADR-146)


async def test_a_run_prints_the_billed_lines_after_its_cost_line(
    loaded: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    """The first call is billed half above its table cost. The second carries no bill."""
    first = FakeAnswer(
        content=UNVERIFIED_FIRST,
        usage=LLMUsage(input_tokens=1_000_000),
        billed_usd=Decimal("0.045"),
    )
    fake = StagedProvider(first, FakeAnswer(content=VERIFIED_SECOND, unbilled=True))

    report = await canonicalizer(loaded, fake, concurrency=1).run(limit=1)
    _print_canon(report, dry_run=False)

    lines = capsys.readouterr().out.splitlines()
    # The table cost of both calls: 0.03 for the first and 0.000224 for the second.
    assert lines[-4].startswith("cost $0.0302, ")
    assert lines[-3:] == [
        "billed $0.0450",
        "price row differs: qwen/qwen3.7-flash at DeepInfra, "
        "table $0.0300, billed $0.0450 (+50.0%)",
        "1 paid call(s) carried no billed cost",
    ]
    assert report.ok


async def test_a_replayed_run_bills_nothing_and_names_no_pair(
    loaded: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A hit was paid for in another run, so it is in no pair, whatever that run was billed."""
    dear = FakeAnswer(content=THREE_AND_ONE, billed_usd=Decimal("0.045"))
    await canonicalizer(loaded, cached(FakeProvider(dear), tmp_path)).run()

    report = await canonicalizer(loaded, cached(FakeProvider(dear), tmp_path)).run(refresh=True)
    _print_canon(report, dry_run=False)

    assert report.cache_hits == FIXTURE_POSTS
    lines = capsys.readouterr().out.splitlines()
    assert lines[-2].startswith("cost $0.0000, ")
    assert lines[-1] == "billed $0.0000"
