"""Stories and events: `cluster add` and `cluster build` as a replay (ADR-192 to ADR-197).

Design in ``docs/epics/stories-and-events.md``, "Testing". Every test stores a few posts
with vectors made by hand and runs over them with a fake arbiter, which answers a pair by
its two sentences. No test calls a model. The story question, the monthly check and their
two prompts are not built yet, so they are not tested here: with ``story_stage`` empty each
new event is its own story.

Index scans are off in every test (:func:`exact_search`). The HNSW index is approximate,
and vectors made by hand at exactly 0 to each other are its worst case: with it, one run of
three missed an event at a distance of 0.06. The tests check the rules of the search, so
they read it exactly; one test checks that the search can use the index.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.cli import _print_cluster_run, build_parser, cmd_cluster_recheck, cmd_cluster_run
from meshbowl.db.models import Cluster, ClusterFailure, ClusterNews, LLMCall, News, Post, Story
from meshbowl.llm.base import DECISION_SCHEMA, LLMRequest, LLMResult
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.routing import Routing
from meshbowl.pipeline.clusterer import (
    BRIDGE_QUESTION,
    EVENT_QUESTION,
    GUARD_QUESTION,
    MIDDLE,
    STOP_CEILING,
    STOP_FAILED,
    BuildRefused,
    ClusteringConfig,
    ClusterReport,
    ClusterRun,
    Marked,
    nearest_events,
    search_statement,
)
from tests.conftest import FakeAnswer, FakeProvider
from tests.test_clusterer import (
    LABEL,
    NOW,
    PAGE,
    SETTINGS,
    T0,
    _Transport,
    add_channel,
    add_post,
    point,
    shaped,
    table_counts,
)

ARBITER_STAGE = "arbiter_probe_deepseek41"
FIRST_STAGE = "arbiter_probe_jev113"
SECOND_STAGE = "arbiter_probe_qwen38_thinking"
#: A chat stage of the story question.
STORY_STAGE = "story_judge_deepseek41_1017"
DAY = 24.0

#: The owner's thresholds with a chat arbiter of one model.
CONFIG = replace(SETTINGS, t_high=0.85, t_low=0.60, measured_on=LABEL, arbiter_stage=ARBITER_STAGE)
#: The same with the two-model arbiter (ADR-186).
TWO_MODELS = replace(CONFIG, arbiter_stage=FIRST_STAGE, middle_stage=SECOND_STAGE)


def sentences_of(request: LLMRequest) -> frozenset[str]:
    return frozenset(block.splitlines()[1] for block in request.user.split("\n\n"))


class Arbiter(FakeProvider):
    """A fake chat arbiter: ``said`` maps two sentences to ``True``, ``False``, or ``None``
    for a call that fails. Every other pair gets ``default``."""

    def __init__(
        self,
        said: Mapping[tuple[str, str], bool | None] | None = None,
        *,
        default: bool | None = True,
    ) -> None:
        super().__init__()
        self._said = {frozenset(pair): verdict for pair, verdict in (said or {}).items()}
        self._default = default

    @property
    def asked(self) -> list[frozenset[str]]:
        return [sentences_of(request) for request in self.requests]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        verdict = self._said.get(sentences_of(request), self._default)
        if verdict is None:
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        return self.result_for(request, FakeAnswer(content=json.dumps({"same": verdict})))


class TwoModels(FakeProvider):
    """A fake decision model and a fake chat model, told apart by the schema."""

    def __init__(
        self,
        probability: Mapping[tuple[str, str], float],
        said: Mapping[tuple[str, str], bool] | None = None,
    ) -> None:
        super().__init__()
        self._probability = {frozenset(pair): value for pair, value in probability.items()}
        self._said = {frozenset(pair): verdict for pair, verdict in (said or {}).items()}

    @property
    def order(self) -> list[tuple[str, frozenset[str]]]:
        return [(request.stage, sentences_of(request)) for request in self.requests]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        pair = sentences_of(request)
        if request.schema == DECISION_SCHEMA:
            value = self._probability.get(pair, 0.9)
            return self.result_for(request, FakeAnswer(content=json.dumps({"noul": value})))
        verdict = self._said.get(pair, True)
        return self.result_for(request, FakeAnswer(content=json.dumps({"same": verdict})))


def cluster_run(
    session: AsyncSession,
    provider: FakeProvider | CachedProvider | None = None,
    *,
    config: ClusteringConfig = CONFIG,
    **options: Any,
) -> ClusterRun:
    return ClusterRun(session, provider, config, LABEL, routing=Routing.load(), now=NOW, **options)


async def events_of(session: AsyncSession) -> set[frozenset[str]]:
    """Every stored event as the sentences of its items."""
    found: dict[int, set[str]] = {}
    for event_id, sentence in await session.execute(
        select(ClusterNews.cluster_id, News.canonical_sentence).join(
            News, News.id == ClusterNews.news_id
        )
    ):
        found.setdefault(event_id, set()).add(sentence)
    return {frozenset(sentences) for sentences in found.values()}


async def stories_of(session: AsyncSession) -> set[frozenset[frozenset[str]]]:
    """Every stored story as its events, each as the sentences of its items."""
    events: dict[int, set[str]] = {}
    story_of: dict[int, int] = {}
    for event_id, story_id, sentence in await session.execute(
        select(Cluster.id, Cluster.story_id, News.canonical_sentence)
        .join(ClusterNews, ClusterNews.cluster_id == Cluster.id)
        .join(News, News.id == ClusterNews.news_id)
    ):
        events.setdefault(event_id, set()).add(sentence)
        story_of[event_id] = story_id
    stories: dict[int, set[frozenset[str]]] = {}
    for event_id, sentences in events.items():
        stories.setdefault(story_of[event_id], set()).add(frozenset(sentences))
    return {frozenset(story) for story in stories.values()}


async def reasons_of(session: AsyncSession) -> dict[str, tuple[str, float | None]]:
    """The ``join_reason`` and the similarity of every item, by its sentence."""
    return {
        sentence: (reason, None if similarity is None else round(similarity, 2))
        for sentence, reason, similarity in await session.execute(
            select(News.canonical_sentence, ClusterNews.join_reason, ClusterNews.similarity).join(
                ClusterNews, ClusterNews.news_id == News.id
            )
        )
    }


def asked(*pairs: tuple[str, str]) -> list[frozenset[str]]:
    return [frozenset(pair) for pair in pairs]


# ------------------------------------------------------------------- the happenings

RELEASE = ("Компания выпустила модель.", "Вышла новая модель компании.", "Модель уже доступна.")
STATEMENT = ("Министр объявил о сборе.", "Сбор вырастет, сказал министр.")
DATES = ("Игра выйдет 3 октября.", "Игра выйдет 26 сентября.")
ORIGIN = ("Сервис открыл доступ.", "Доступ к сервису открыт.")
DIGEST = ("Первая новость подборки.", "Вторая новость подборки.", "Вышла библиотека.")
ALONE = "Ничего похожего."

#: The arbiter says "no" about the two dates; every other pair gets a "yes".
SAID = {DATES: False}

EXPECTED = {
    frozenset(RELEASE),
    frozenset(STATEMENT),
    frozenset({DATES[0]}),
    frozenset({DATES[1]}),
    frozenset(ORIGIN),
    frozenset({DIGEST[0], DIGEST[2]}),
    frozenset({DIGEST[1]}),
    frozenset({ALONE}),
}


async def store_happenings(session: AsyncSession, *, reverse: bool = False) -> None:
    """Three channels, twelve posts and thirteen items. Each happening has axes of its own.

    - a release: alpha and beta at 0.92 two hours apart, and gamma a day later at 0.70
      and 0.66 to them;
    - a statement told by two channels that share a link, at 0.62;
    - a date and its change in one channel, at 0.94 and 84 hours apart;
    - a forward and its origin, found through an alias, at 0.30;
    - a post of beta with two items, both near one post of gamma: 0.90 and 0.88;
    - one item that is near nothing.

    ``reverse`` stores the posts in the other order, so their row ids are the other way.
    """
    alpha = await add_channel(session, "alpha", "alfa")
    beta = await add_channel(session, "beta")
    gamma = await add_channel(session, "gamma")
    alpha.owner_group = beta.owner_group = "holding"

    release = shaped(3, {(0, 1): 0.92, (0, 2): 0.70, (1, 2): 0.66}, base=0)
    statement = shaped(2, {(0, 1): 0.62}, base=10)
    dates = shaped(2, {(0, 1): 0.94}, base=20)
    origin = shaped(2, {(0, 1): 0.30}, base=30)
    digest = shaped(3, {(0, 2): 0.90, (1, 2): 0.88, (0, 1): 0.62}, base=40)
    posts: list[tuple[Any, ...]] = [
        (alpha, 1, [(RELEASE[0], release[0])], {}),
        (beta, 1, [(RELEASE[1], release[1])], {"hours": 2}),
        (gamma, 1, [(RELEASE[2], release[2])], {"hours": 30}),
        (alpha, 2, [(STATEMENT[0], statement[0])], {"links": [PAGE]}),
        (gamma, 2, [(STATEMENT[1], statement[1])], {"hours": 20, "links": [PAGE]}),
        (beta, 3, [(DATES[0], dates[0])], {"hours": 1}),
        (beta, 4, [(DATES[1], dates[1])], {"hours": 85}),
        (alpha, 50, [(ORIGIN[0], origin[0])], {"hours": 3}),
        (gamma, 5, [(ORIGIN[1], origin[1])], {"hours": 4, "forward": ("Alfa", 50)}),
        (beta, 6, [(DIGEST[0], digest[0]), (DIGEST[1], digest[1])], {"hours": 5}),
        (gamma, 7, [(DIGEST[2], digest[2])], {"hours": 6}),
        (alpha, 9, [(ALONE, point({50: 1.0}))], {"hours": 7}),
    ]
    for channel, msg_id, items, options in reversed(posts) if reverse else posts:
        await add_post(session, channel, msg_id, *items, **options)
    await session.commit()


@pytest_asyncio.fixture(autouse=True)
async def exact_search(committing_session: AsyncSession) -> None:
    """Every search of the test is exact: no index scan, until the transaction ends."""
    await committing_session.execute(text("SET enable_indexscan = off"))


@pytest_asyncio.fixture
async def happenings(committing_session: AsyncSession) -> AsyncSession:
    await store_happenings(committing_session)
    return committing_session


# ----------------------------------------------------------- what a new item goes through


async def test_a_replay_settles_every_item_into_the_events_of_the_design(
    happenings: AsyncSession,
) -> None:
    arbiter = Arbiter(SAID)

    report = await cluster_run(happenings, arbiter, ask_ahead=False).replay()

    assert await events_of(happenings) == EXPECTED
    assert await reasons_of(happenings) == {
        RELEASE[0]: ("seed", None),
        RELEASE[1]: ("vector", 0.92),
        RELEASE[2]: ("arbiter", 0.70),
        STATEMENT[0]: ("seed", None),
        STATEMENT[1]: ("exact_link", 0.62),
        DATES[0]: ("seed", None),
        DATES[1]: ("seed", None),
        ORIGIN[0]: ("seed", None),
        ORIGIN[1]: ("forward", 0.30),
        DIGEST[0]: ("seed", None),
        DIGEST[1]: ("seed", None),
        DIGEST[2]: ("vector", 0.90),
        ALONE: ("seed", None),
    }
    # Items in the order of their post time: each pair asked once, earliest item first.
    assert arbiter.asked == asked(STATEMENT, (RELEASE[0], RELEASE[2]), DATES)
    assert (report.items, report.settled, report.stopped_at) == (13, 13, None)
    assert (report.free, report.forward, report.arbiter, report.link) == (2, 1, 2, 1)
    assert (report.new_stories, report.new_events_in_story, report.guard_stopped) == (8, 0, 0)
    assert report.with_candidate == 3
    assert (report.replay, report.written, report.ok) == (True, True, True)
    assert report.kind_calls == {EVENT_QUESTION: 3}


async def test_every_item_is_in_one_event_and_every_event_in_one_story(
    happenings: AsyncSession,
) -> None:
    await cluster_run(happenings, Arbiter(SAID)).replay()

    in_events = (await happenings.execute(select(ClusterNews.news_id))).scalars().all()
    items = (await happenings.execute(select(News.id))).scalars().all()
    assert sorted(in_events) == sorted(items)
    # With the story question off, each event is its own story.
    assert await stories_of(happenings) == {frozenset({event}) for event in EXPECTED}
    stories = (await happenings.execute(select(Story))).scalars().all()
    assert len(stories) == 8
    assert all(story.closed_at is None and not story.rechecked for story in stories)


async def test_the_rows_of_an_event_follow_its_items(happenings: AsyncSession) -> None:
    await cluster_run(happenings, Arbiter(SAID)).replay()

    rows = {
        frozenset(sentences): row
        for sentences, row in [
            (
                (
                    await happenings.execute(
                        select(News.canonical_sentence)
                        .join(ClusterNews, ClusterNews.news_id == News.id)
                        .where(ClusterNews.cluster_id == event.id)
                    )
                )
                .scalars()
                .all(),
                event,
            )
            for event in (await happenings.execute(select(Cluster))).scalars().all()
        ]
    }
    release = rows[frozenset(RELEASE)]
    url = (
        await happenings.execute(select(Post.url).where(Post.id == release.attributed_post_id))
    ).scalar_one()
    assert (release.size, url, release.first_published_at) == (3, "https://t.me/alpha/1", T0)
    # alpha and beta have one owner group.
    assert release.independent_channels == 2
    forwarded = rows[frozenset(ORIGIN)]
    assert forwarded.independent_channels == 1
    for event in rows.values():
        assert (event.open, event.attribution_policy, event.score) == (
            True,
            "first_published",
            None,
        )
        assert event.created_at == NOW

    # The centroid is the mean of the unit vectors of the items, of length 1.
    vectors = [
        np.asarray(vector, dtype=np.float64)
        for vector in (
            await happenings.execute(
                select(News.embedding).where(News.canonical_sentence.in_(RELEASE))
            )
        ).scalars()
    ]
    mean = np.mean([vector / np.linalg.norm(vector) for vector in vectors], axis=0)
    assert np.allclose(np.asarray(release.centroid), mean / np.linalg.norm(mean), atol=1e-6)
    stories = {
        story.id: story for story in (await happenings.execute(select(Story))).scalars().all()
    }
    story = stories[release.story_id]
    assert (story.first_published_at, story.last_published_at) == (
        T0,
        T0 + timedelta(hours=30),
    )


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_same_items_in_another_row_order_give_the_same_events(
    committing_session: AsyncSession, reverse: bool
) -> None:
    await store_happenings(committing_session, reverse=reverse)

    await cluster_run(committing_session, Arbiter(SAID)).replay()

    assert await events_of(committing_session) == EXPECTED


@pytest.mark.parametrize(("chunk_items", "unused"), [(1, 0), (4, 0), (32, 1)])
async def test_settling_with_asking_ahead_equals_settling_one_at_a_time(
    happenings: AsyncSession, chunk_items: int, unused: int
) -> None:
    one_at_a_time = Arbiter(SAID)
    await cluster_run(happenings, one_at_a_time, ask_ahead=False).replay()
    alone = await reasons_of(happenings)

    ahead = Arbiter(SAID)
    report = await cluster_run(happenings, ahead, chunk_items=chunk_items).replay()

    assert await reasons_of(happenings) == alone
    assert await events_of(happenings) == EXPECTED
    # Asking ahead may ask a question no item needed, and changes nothing else. In one
    # chunk the third report of the release is asked ahead against both earlier reports.
    assert set(one_at_a_time.asked) <= set(ahead.asked)
    assert report.ahead_unused == len(set(ahead.asked) - set(one_at_a_time.asked)) == unused


# --------------------------------------------------------------------------- the steps

LEFT, RIGHT, PARTNER, SEED, NEW = "Слева.", "Справа.", "Партнёр.", "Начало.", "Новое."
#: LEFT and RIGHT start more than ``bridge_hours`` apart, so NEW bridges nothing (ADR-199).
APART = (0.0, 30.0, 31.0)


async def two_events_and_an_item(
    session: AsyncSession,
    sims: Mapping[tuple[int, int], float],
    *,
    hours: Sequence[float] = (0.0, 1.0, 2.0),
    channels: Sequence[int] = (0, 1, 2),
    forward: bool = False,
) -> None:
    """Three posts: LEFT, RIGHT, then NEW. ``sims`` uses 0, 1 and 2 for them. With
    ``forward`` the post of NEW forwards the post of LEFT."""
    names = [await add_channel(session, name) for name in ("alpha", "beta", "gamma")]
    vectors = shaped(3, sims)
    for place, sentence in enumerate((LEFT, RIGHT, NEW)):
        await add_post(
            session,
            names[channels[place]],
            10 + place,
            (sentence, vectors[place]),
            hours=hours[place],
            forward=("alpha", 10) if forward and sentence == NEW else None,
        )
    await session.commit()


async def test_a_close_pair_of_two_channels_joins_free_and_asks_nothing(
    committing_session: AsyncSession,
) -> None:
    await two_events_and_an_item(committing_session, {(0, 2): 0.92, (0, 1): 0.1})
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter).replay()

    assert await events_of(committing_session) == {frozenset({LEFT, NEW}), frozenset({RIGHT})}
    assert (await reasons_of(committing_session))[NEW] == ("vector", 0.92)
    assert arbiter.calls == 0
    assert report.free == 1


@pytest.mark.parametrize(
    ("hours", "channels"),
    [((0.0, 1.0, 2.0), (0, 1, 0)), ((0.0, 1.0, 73.0), (0, 1, 2))],
    ids=["one channel", "over 72 hours"],
)
@pytest.mark.parametrize("verdict", [True, False])
async def test_a_close_pair_of_one_channel_or_over_72_hours_goes_to_the_arbiter(
    committing_session: AsyncSession,
    hours: tuple[float, ...],
    channels: tuple[int, ...],
    verdict: bool,
) -> None:
    await two_events_and_an_item(
        committing_session, {(0, 2): 0.92, (0, 1): 0.1}, hours=hours, channels=channels
    )
    arbiter = Arbiter({(LEFT, NEW): verdict})

    await cluster_run(committing_session, arbiter).replay()

    assert arbiter.asked == asked((LEFT, NEW))
    joined = frozenset({LEFT, NEW}) in await events_of(committing_session)
    assert joined is verdict


async def test_free_joins_come_before_arbiter_joins_over_all_candidates(
    committing_session: AsyncSession,
) -> None:
    # LEFT is of the item's channel and closer; RIGHT is of another channel and close.
    await two_events_and_an_item(
        committing_session,
        {(0, 2): 0.95, (1, 2): 0.88, (0, 1): 0.70},
        hours=APART,
        channels=(0, 1, 0),
    )
    arbiter = Arbiter({(LEFT, RIGHT): False})

    report = await cluster_run(committing_session, arbiter).replay()

    assert await events_of(committing_session) == {frozenset({LEFT}), frozenset({RIGHT, NEW})}
    assert arbiter.asked == asked((LEFT, RIGHT))
    assert (report.free, report.arbiter) == (1, 0)


@pytest.mark.parametrize(
    ("said", "joined", "questions"),
    [
        ({}, frozenset({LEFT, NEW}), [(LEFT, NEW)]),
        ({(LEFT, NEW): False}, frozenset({RIGHT, NEW}), [(LEFT, NEW), (RIGHT, NEW)]),
    ],
)
async def test_the_candidates_are_asked_closest_first_and_the_first_yes_wins(
    committing_session: AsyncSession,
    said: dict[tuple[str, str], bool],
    joined: frozenset[str],
    questions: list[tuple[str, str]],
) -> None:
    await two_events_and_an_item(
        committing_session, {(0, 2): 0.80, (1, 2): 0.70, (0, 1): 0.2}, hours=APART
    )
    arbiter = Arbiter(said)

    await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert joined in await events_of(committing_session)
    assert arbiter.asked == asked(*questions)


async def test_a_link_sends_an_event_to_the_arbiter_at_any_similarity(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    gamma = await add_channel(committing_session, "gamma")
    far = shaped(2, {(0, 1): 0.10})
    await add_post(committing_session, alpha, 1, (LEFT, far[0]), links=[PAGE])
    await add_post(committing_session, gamma, 1, (NEW, far[1]), hours=5, links=[PAGE])
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter).replay()

    assert arbiter.asked == asked((LEFT, NEW))
    assert (await reasons_of(committing_session))[NEW] == ("exact_link", 0.10)
    assert (report.arbiter, report.link) == (1, 1)


async def three_steps(session: AsyncSession, sims: Mapping[tuple[int, int], float]) -> None:
    """SEED, then PARTNER of another channel, then NEW of a third. 0, 1, 2 in ``sims``."""
    channels = [await add_channel(session, name) for name in ("alpha", "beta", "gamma")]
    vectors = shaped(3, sims)
    for place, sentence in enumerate((SEED, PARTNER, NEW)):
        await add_post(session, channels[place], 1, (sentence, vectors[place]), hours=place)
    await session.commit()


@pytest.mark.parametrize(("guard", "joined"), [(True, True), (False, False)])
async def test_the_chain_guard_asks_the_seed_of_an_arbiter_join(
    committing_session: AsyncSession, guard: bool, joined: bool
) -> None:
    # PARTNER joins SEED free; NEW is close to PARTNER only.
    await three_steps(committing_session, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})
    arbiter = Arbiter({(SEED, NEW): guard})

    report = await cluster_run(committing_session, arbiter).replay()

    assert arbiter.asked == asked((PARTNER, NEW), (SEED, NEW))
    assert (frozenset({SEED, PARTNER, NEW}) in await events_of(committing_session)) is joined
    assert report.guard_stopped == int(not joined)
    assert report.kind_calls == {EVENT_QUESTION: 1, GUARD_QUESTION: 1}


async def test_the_chain_guard_does_not_check_a_free_join(
    committing_session: AsyncSession,
) -> None:
    # PARTNER joins SEED by the arbiter; NEW joins PARTNER free, far from SEED.
    await three_steps(committing_session, {(0, 1): 0.65, (1, 2): 0.90, (0, 2): 0.45})
    arbiter = Arbiter()

    await cluster_run(committing_session, arbiter).replay()

    assert arbiter.asked == asked((SEED, PARTNER))
    assert frozenset({SEED, PARTNER, NEW}) in await events_of(committing_session)


async def test_a_failed_guard_stops_the_run_at_the_item(committing_session: AsyncSession) -> None:
    await three_steps(committing_session, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})

    report = await cluster_run(committing_session, Arbiter({(SEED, NEW): None})).replay()

    assert report.stopped_at is not None
    assert report.stopped_at.reason == STOP_FAILED
    assert await events_of(committing_session) == {frozenset({SEED, PARTNER})}


async def test_two_items_of_one_post_never_share_an_event(happenings: AsyncSession) -> None:
    await cluster_run(happenings, Arbiter(SAID)).replay()

    events = await events_of(happenings)
    assert not any({DIGEST[0], DIGEST[1]} <= event for event in events)
    # The item of gamma joins the closer of the two events, free.
    assert frozenset({DIGEST[0], DIGEST[2]}) in events


async def test_a_forward_joins_its_origin_at_any_similarity_and_asks_nothing(
    happenings: AsyncSession,
) -> None:
    arbiter = Arbiter(SAID)

    await cluster_run(happenings, arbiter).replay()

    assert (await reasons_of(happenings))[ORIGIN[1]] == ("forward", 0.30)
    assert frozenset(ORIGIN) not in arbiter.asked


async def test_an_item_near_nothing_is_a_new_event_in_a_new_story(
    happenings: AsyncSession,
) -> None:
    await cluster_run(happenings, Arbiter(SAID)).replay()

    assert frozenset({frozenset({ALONE})}) in await stories_of(happenings)


# ------------------------------------------------------------------- the bridge merge
#
# stories-and-events.md, "Two young events that one item bridges become one" (ADR-199).

#: LEFT and RIGHT are under t_low to each other, so each starts an event; NEW takes both.
BRIDGED = {(0, 1): 0.55, (0, 2): 0.80, (1, 2): 0.75}
MID, FAR = "Посередине.", "Далеко."


async def sequence_value(session: AsyncSession, table: str) -> int:
    """The last id the sequence of ``table`` gave."""
    name = (
        await session.execute(text(f"SELECT pg_get_serial_sequence('{table}', 'id')"))
    ).scalar_one()
    value: int = (await session.execute(text(f"SELECT last_value FROM {name}"))).scalar_one()
    return value


@pytest.mark.parametrize(
    ("sims", "forward", "reason", "kinds", "channels"),
    [
        (BRIDGED, False, ("arbiter", 0.80), {EVENT_QUESTION: 1, BRIDGE_QUESTION: 2}, 3),
        ({**BRIDGED, (0, 2): 0.90}, False, ("vector", 0.90), {BRIDGE_QUESTION: 2}, 3),
        # A forward is not an independent channel (ADR-013).
        (BRIDGED, True, ("forward", 0.80), {BRIDGE_QUESTION: 2}, 2),
    ],
    ids=["after an arbiter join", "after a free join", "after a forward"],
)
async def test_an_item_that_two_young_events_take_merges_them(
    committing_session: AsyncSession,
    sims: dict[tuple[int, int], float],
    forward: bool,
    reason: tuple[str, float],
    kinds: dict[str, int],
    channels: int,
) -> None:
    await two_events_and_an_item(committing_session, sims, forward=forward)
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert await events_of(committing_session) == {frozenset({LEFT, RIGHT, NEW})}
    # The bridge question, then the guard on the two seeds, which are under t_low.
    assert arbiter.asked[-2:] == asked((RIGHT, NEW), (LEFT, RIGHT))
    # The items of the event that moved keep their join_reason.
    assert await reasons_of(committing_session) == {
        LEFT: ("seed", None),
        RIGHT: ("seed", None),
        NEW: reason,
    }
    assert (report.bridge_questions, report.bridge_merged, report.bridge_guard_stopped) == (
        1,
        1,
        0,
    )
    assert report.kind_calls == kinds
    assert report.new_stories == 2
    event = (await committing_session.execute(select(Cluster))).scalar_one()
    story = (await committing_session.execute(select(Story))).scalar_one()
    assert (event.story_id, event.size, event.independent_channels) == (story.id, 3, channels)
    assert (story.first_published_at, story.last_published_at) == (T0, T0 + timedelta(hours=2))
    vectors = [
        np.asarray(vector, dtype=np.float64)
        for vector in (await committing_session.execute(select(News.embedding))).scalars()
    ]
    mean = np.mean([vector / np.linalg.norm(vector) for vector in vectors], axis=0)
    assert np.allclose(np.asarray(event.centroid), mean / np.linalg.norm(mean), atol=1e-6)


async def test_the_later_event_moves_into_the_earlier_one_with_its_story(
    committing_session: AsyncSession,
) -> None:
    # NEW is closer to RIGHT: it joins the later event, and that event moves.
    await two_events_and_an_item(committing_session, {(0, 1): 0.55, (0, 2): 0.75, (1, 2): 0.80})
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert arbiter.asked == asked((RIGHT, NEW), (LEFT, NEW), (LEFT, RIGHT))
    assert await events_of(committing_session) == {frozenset({LEFT, RIGHT, NEW})}
    assert report.bridge_merged == 1
    # LEFT's event and story were made first, so they have the smaller of the two numbers.
    event = (await committing_session.execute(select(Cluster))).scalar_one()
    story = (await committing_session.execute(select(Story))).scalar_one()
    assert event.id == await sequence_value(committing_session, "clusters") - 1
    assert story.id == await sequence_value(committing_session, "stories") - 1
    assert (event.story_id, event.first_published_at) == (story.id, T0)


@pytest.mark.parametrize(
    ("sims", "hours", "merged"),
    [
        (BRIDGED, (0.0, 24.0, 25.0), True),
        (BRIDGED, (0.0, 25.0, 26.0), False),
        ({**BRIDGED, (1, 2): 0.58}, (0.0, 1.0, 2.0), False),
    ],
    ids=["seeds 24 hours apart", "seeds 25 hours apart", "partner under t_low"],
)
async def test_only_young_events_with_a_partner_at_t_low_are_bridged(
    committing_session: AsyncSession,
    sims: dict[tuple[int, int], float],
    hours: tuple[float, ...],
    merged: bool,
) -> None:
    await two_events_and_an_item(committing_session, sims, hours=hours)
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    together = frozenset({LEFT, RIGHT, NEW}) in await events_of(committing_session)
    assert together is merged
    assert report.bridge_questions == int(merged)
    assert (frozenset({RIGHT, NEW}) in arbiter.asked) is merged


@pytest.mark.parametrize(
    ("sims", "said", "questions", "stopped"),
    [
        (BRIDGED, {(RIGHT, NEW): False}, [(LEFT, NEW), (RIGHT, NEW)], 0),
        (BRIDGED, {(LEFT, RIGHT): False}, [(LEFT, NEW), (RIGHT, NEW), (LEFT, RIGHT)], 1),
    ],
    ids=["a no", "a yes whose seeds fail the guard"],
)
async def test_a_no_and_a_yes_whose_seeds_fail_the_guard_merge_nothing(
    committing_session: AsyncSession,
    sims: dict[tuple[int, int], float],
    said: dict[tuple[str, str], bool],
    questions: list[tuple[str, str]],
    stopped: int,
) -> None:
    await two_events_and_an_item(committing_session, sims)
    arbiter = Arbiter(said)

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert await events_of(committing_session) == {frozenset({LEFT, NEW}), frozenset({RIGHT})}
    assert arbiter.asked == asked(*questions)
    assert (report.bridge_merged, report.bridge_guard_stopped) == (0, stopped)
    assert len((await committing_session.execute(select(Story))).scalars().all()) == 2


async def test_seeds_at_t_low_or_more_are_not_guarded(committing_session: AsyncSession) -> None:
    # The arbiter said "no" to LEFT and RIGHT; the bridge reads the item, not the seeds.
    await two_events_and_an_item(committing_session, {**BRIDGED, (0, 1): 0.62})
    arbiter = Arbiter({(LEFT, RIGHT): False})

    await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert arbiter.asked == asked((LEFT, RIGHT), (LEFT, NEW), (RIGHT, NEW))
    assert await events_of(committing_session) == {frozenset({LEFT, RIGHT, NEW})}


async def test_a_bridge_never_puts_two_items_of_one_post_into_one_event(
    committing_session: AsyncSession,
) -> None:
    # The post of RIGHT has a second item, MID, which joins LEFT free.
    alpha, beta, gamma = [await add_channel(committing_session, name) for name in ("a", "b", "c")]
    vectors = shaped(
        4, {(0, 1): 0.90, (0, 2): 0.55, (0, 3): 0.80, (1, 2): 0.30, (1, 3): 0.75, (2, 3): 0.75}
    )
    await add_post(committing_session, alpha, 1, (LEFT, vectors[0]))
    await add_post(committing_session, beta, 1, (MID, vectors[1]), (RIGHT, vectors[2]), hours=1)
    await add_post(committing_session, gamma, 1, (NEW, vectors[3]), hours=2)
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert await events_of(committing_session) == {
        frozenset({LEFT, MID, NEW}),
        frozenset({RIGHT}),
    }
    assert arbiter.asked == asked((LEFT, NEW))
    assert report.bridge_questions == 0


async def four_young_events(session: AsyncSession, hours: Sequence[float]) -> None:
    """LEFT, MID and FAR start three events, under t_low to each other; NEW takes all
    three: MID at 0.80, LEFT at 0.75, FAR at 0.70. ``hours`` gives the four post times."""
    channels = [await add_channel(session, name) for name in ("a", "b", "c", "d")]
    vectors = shaped(
        4, {(0, 1): 0.5, (0, 2): 0.5, (1, 2): 0.5, (0, 3): 0.75, (1, 3): 0.80, (2, 3): 0.70}
    )
    for place, sentence in enumerate((LEFT, MID, FAR, NEW)):
        await add_post(session, channels[place], 1, (sentence, vectors[place]), hours=hours[place])
    await session.commit()


async def test_several_events_merge_highest_similarity_first(
    committing_session: AsyncSession,
) -> None:
    await four_young_events(committing_session, (0.0, 1.0, 2.0, 3.0))
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert await events_of(committing_session) == {frozenset({LEFT, MID, FAR, NEW})}
    # After the first merge the seed of the event is LEFT, so FAR's guard asks LEFT.
    assert arbiter.asked == asked((MID, NEW), (LEFT, NEW), (LEFT, MID), (FAR, NEW), (FAR, LEFT))
    assert (report.bridge_questions, report.bridge_merged) == (2, 2)
    assert len((await committing_session.execute(select(Story))).scalars().all()) == 1


async def test_each_event_is_checked_against_the_event_after_the_merges_before(
    committing_session: AsyncSession,
) -> None:
    # MID's seed is 20 hours from LEFT's and from FAR's; once LEFT merges in, the seed of
    # the event is LEFT, 40 hours from FAR.
    await four_young_events(committing_session, (0.0, 20.0, 40.0, 41.0))
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert await events_of(committing_session) == {
        frozenset({LEFT, MID, NEW}),
        frozenset({FAR}),
    }
    assert arbiter.asked == asked((MID, NEW), (LEFT, NEW), (LEFT, MID))
    assert (report.bridge_questions, report.bridge_merged) == (1, 1)


@pytest.mark.parametrize("missing", [(RIGHT, NEW), (LEFT, RIGHT)], ids=["question", "guard"])
async def test_a_bridge_with_no_answer_stops_the_run_at_the_item(
    committing_session: AsyncSession, missing: tuple[str, str]
) -> None:
    await two_events_and_an_item(committing_session, BRIDGED)

    report = await cluster_run(committing_session, Arbiter({missing: None})).replay()

    assert report.stopped_at is not None
    assert report.stopped_at.reason == STOP_FAILED
    # NEW is not written: the next run starts from it.
    assert await events_of(committing_session) == {frozenset({LEFT}), frozenset({RIGHT})}
    assert await failure_rows(committing_session) == [(NEW, 1, "502")]


@pytest.mark.parametrize("chunk_items", [1, 2, 32])
async def test_bridging_with_asking_ahead_equals_bridging_one_at_a_time(
    committing_session: AsyncSession, chunk_items: int
) -> None:
    await four_young_events(committing_session, (0.0, 20.0, 40.0, 41.0))
    said = {(LEFT, NEW): False}
    one_at_a_time = Arbiter(said)
    await cluster_run(committing_session, one_at_a_time, ask_ahead=False).replay()
    alone = (await stories_of(committing_session), await reasons_of(committing_session))

    ahead = Arbiter(said)
    await cluster_run(committing_session, ahead, chunk_items=chunk_items).replay()

    assert (await stories_of(committing_session), await reasons_of(committing_session)) == alone
    assert set(one_at_a_time.asked) <= set(ahead.asked)


async def test_a_second_replay_writes_the_same_bridged_events_and_asks_no_model(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await four_young_events(committing_session, (0.0, 1.0, 2.0, 3.0))
    arbiter = Arbiter()
    cached = CachedProvider(arbiter, routing=Routing.load(), root=tmp_path)
    first = await cluster_run(committing_session, cached).replay()
    before = (await stories_of(committing_session), await reasons_of(committing_session))
    calls = arbiter.calls

    second = await cluster_run(committing_session, cached).replay()

    assert first.bridge_merged == second.bridge_merged == 2
    assert (await stories_of(committing_session), await reasons_of(committing_session)) == before
    assert arbiter.calls == calls
    assert (second.calls, second.cost_usd) == (0, Decimal(0))


async def test_a_dry_run_counts_the_bridge_questions_in_its_estimate(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await two_events_and_an_item(committing_session, BRIDGED)
    # Only the event question is in the cache: the bridge and its guard are new calls.
    cached = CachedProvider(
        Arbiter({(RIGHT, NEW): None, (LEFT, RIGHT): None}), routing=Routing.load(), root=tmp_path
    )
    await cluster_run(committing_session, cached, ask_ahead=False).replay()
    before = await table_counts(committing_session)

    report = await cluster_run(
        committing_session, None, cache_root=tmp_path, ask_ahead=False
    ).replay(dry_run=True)

    assert await table_counts(committing_session) == before
    assert report.questions == {EVENT_QUESTION: 1, BRIDGE_QUESTION: 1}
    assert (report.cached_first, report.new_first) == (1, 1)
    assert report.bridge_questions == 1
    assert report.estimate_usd == report.per_call_usd * 1


# ------------------------------------------------------------------------ the search


async def store_events(
    session: AsyncSession, stories: Sequence[Sequence[float]]
) -> tuple[list[list[int]], list[float]]:
    """One story per entry, with one event per similarity to the query vector given.

    Returns the event ids of each story, and the query vector.
    """
    query = point({0: 1.0})
    ids: list[list[int]] = []
    for similarities in stories:
        story = Story(first_published_at=T0, last_published_at=T0, rechecked=False)
        session.add(story)
        await session.flush()
        events = []
        for similarity in similarities:
            rest = float(np.sqrt(1 - similarity * similarity))
            event = Cluster(
                story_id=story.id,
                centroid=point({0: similarity, 1 + len(ids): rest}),
                open=True,
                first_published_at=T0,
                size=1,
                independent_channels=1,
                attribution_policy="first_published",
                created_at=NOW,
            )
            session.add(event)
            await session.flush()
            events.append(event.id)
        ids.append(events)
    return ids, query


async def test_the_search_covers_different_stories_not_events(
    committing_session: AsyncSession,
) -> None:
    # The first story has six events, all nearer than any other story.
    ids, query = await store_events(
        committing_session,
        [[0.99, 0.98, 0.97, 0.96, 0.95, 0.94], [0.90], [0.80], [0.70], [0.60], [0.50]],
    )

    found = await nearest_events(committing_session, np.asarray(query), 5)

    assert found == [*ids[0], *ids[1], *ids[2], *ids[3], *ids[4]]
    assert await nearest_events(committing_session, np.asarray(query), 2) == [*ids[0], *ids[1]]


async def test_a_closed_event_is_not_searched(committing_session: AsyncSession) -> None:
    ids, query = await store_events(committing_session, [[0.99], [0.90]])
    await committing_session.execute(
        Cluster.__table__.update().where(Cluster.id == ids[0][0]).values(open=False)
    )

    assert await nearest_events(committing_session, np.asarray(query), 5) == ids[1]


async def test_the_search_is_served_by_the_partial_index(
    committing_session: AsyncSession,
) -> None:
    _ids, query = await store_events(committing_session, [[0.99], [0.90]])
    await committing_session.execute(text("SET LOCAL enable_indexscan = on"))
    await committing_session.execute(text("SET LOCAL enable_seqscan = off"))

    statement = search_statement(query, 20).compile(
        dialect=committing_session.get_bind().dialect, compile_kwargs={"literal_binds": True}
    )
    plan = await committing_session.execute(text(f"EXPLAIN {statement}"))

    assert "Index Scan using ix_clusters_centroid_open" in "\n".join(row[0] for row in plan)


# ---------------------------------------------------------------------- stories in time


async def test_a_story_closes_by_post_time_and_its_event_is_not_searched(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    vectors = shaped(3, {(0, 2): 0.95})
    await add_post(committing_session, alpha, 1, (LEFT, vectors[0]))
    # 90 days and one hour later: more than `story_close_days` after LEFT.
    await add_post(committing_session, beta, 1, (RIGHT, vectors[1]), hours=90 * DAY + 1)
    await add_post(committing_session, beta, 2, (NEW, vectors[2]), hours=90 * DAY + 2)
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter, ask_ahead=False).replay()

    assert report.closed == 1
    assert await events_of(committing_session) == {
        frozenset({LEFT}),
        frozenset({RIGHT}),
        frozenset({NEW}),
    }
    assert arbiter.calls == 0
    closed = (
        await committing_session.execute(
            select(Story.closed_at, Cluster.open)
            .join(Cluster, Cluster.story_id == Story.id)
            .join(ClusterNews, ClusterNews.cluster_id == Cluster.id)
            .join(News, News.id == ClusterNews.news_id)
            .where(News.canonical_sentence == LEFT)
        )
    ).one()
    assert tuple(closed) == (T0 + timedelta(hours=90 * DAY + 1), False)


async def test_a_story_exactly_story_close_days_quiet_stays_open(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    vectors = shaped(2, {(0, 1): 0.70})
    await add_post(committing_session, alpha, 1, (LEFT, vectors[0]))
    await add_post(committing_session, beta, 1, (NEW, vectors[1]), hours=90 * DAY)
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter).replay()

    # No limit by days inside an event: the arbiter sees the dates (ADR-195).
    assert report.closed == 0
    assert arbiter.asked == asked((LEFT, NEW))
    assert frozenset({LEFT, NEW}) in await events_of(committing_session)


async def test_a_live_run_in_order_and_a_replay_agree(committing_session: AsyncSession) -> None:
    session = committing_session
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(4, {(0, 1): 0.92, (1, 2): 0.70, (0, 2): 0.66})
    batches = [
        [(alpha, 1, LEFT, vectors[0], 0.0), (beta, 1, RIGHT, vectors[1], 2.0)],
        [(alpha, 2, NEW, vectors[2], 30.0)],
        [(beta, 2, SEED, vectors[3], 95 * DAY)],
    ]
    arbiter = Arbiter()
    for batch in batches:
        for channel, msg_id, sentence, vector, hours in batch:
            await add_post(session, channel, msg_id, (sentence, vector), hours=hours)
        await session.commit()
        report = await cluster_run(session, arbiter).add()
        assert report.replay is False
    live = (await stories_of(session), await reasons_of(session))

    replayed = await cluster_run(session, arbiter).replay()

    assert (await stories_of(session), await reasons_of(session)) == live
    assert replayed.closed == 1


# ---------------------------------------------------------------------------- late items


async def settled_then_late(session: AsyncSession, late_hours: float) -> Arbiter:
    """LEFT, settled by a first run, and NEW, stored after it and ``late_hours`` older."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(2, {(0, 1): 0.95})
    await add_post(session, alpha, 1, (LEFT, vectors[0]), hours=100.0)
    await session.commit()
    arbiter = Arbiter()
    await cluster_run(session, arbiter).add()
    await add_post(session, beta, 1, (NEW, vectors[1]), hours=100.0 - late_hours)
    await session.commit()
    return arbiter


async def test_an_item_up_to_late_hours_older_is_settled_where_it_arrives(
    committing_session: AsyncSession,
) -> None:
    arbiter = await settled_then_late(committing_session, 24.0)
    before = (await committing_session.execute(select(Cluster.id))).scalars().all()

    report = await cluster_run(committing_session, arbiter).add()

    assert (report.replay, report.replay_reason, report.items) == (False, None, 1)
    assert await events_of(committing_session) == {frozenset({LEFT, NEW})}
    # `cluster add` adds and never renumbers.
    assert (await committing_session.execute(select(Cluster.id))).scalars().all() == before
    # The late item is the first by post time, so it is the seed now, and the story's first
    # post time follows it.
    first = (await committing_session.execute(select(Story.first_published_at))).scalar_one()
    assert first == T0 + timedelta(hours=76)


async def test_an_item_more_than_late_hours_older_turns_the_run_into_a_replay(
    committing_session: AsyncSession,
) -> None:
    arbiter = await settled_then_late(committing_session, 25.0)
    before = (await committing_session.execute(select(Cluster.id))).scalars().all()

    report = await cluster_run(committing_session, arbiter).add()

    assert (report.replay, report.items, report.settled) == (True, 2, 2)
    assert report.replay_reason == (
        "1 item(s) are more than 24 hours older than the newest settled item, of "
        "2026-09-24T16:00:00Z; the oldest is of 2026-09-23T15:00:00Z"
    )
    # The old item is settled first, so it is the seed, and the event is new.
    assert (await reasons_of(committing_session))[NEW] == ("seed", None)
    assert not set((await committing_session.execute(select(Cluster.id))).scalars()) & set(before)


async def test_an_old_channels_backfill_meets_the_stories_of_its_own_time(
    committing_session: AsyncSession,
) -> None:
    session = committing_session
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    old = await add_channel(session, "old")
    vectors = shaped(3, {(0, 2): 0.95})
    await add_post(session, alpha, 1, (LEFT, vectors[0]))
    await add_post(session, beta, 1, (RIGHT, vectors[1]), hours=100 * DAY)
    await session.commit()
    await cluster_run(session, Arbiter()).add()
    # A new channel brings a post of the first day: LEFT's story is closed by now.
    await add_post(session, old, 1, (NEW, vectors[2]), hours=10.0)
    await session.commit()

    report = await cluster_run(session, Arbiter()).add()

    assert report.replay is True
    assert frozenset({LEFT, NEW}) in await events_of(session)


# ---------------------------------------------------------------------------- no answer


async def stop_fixture(session: AsyncSession) -> None:
    """SEED; then NEW near it in the arbiter range; then LEFT, near nothing."""
    channels = [await add_channel(session, name) for name in ("alpha", "beta", "gamma")]
    vectors = shaped(3, {(0, 1): 0.70})
    await add_post(session, channels[0], 1, (SEED, vectors[0]))
    await add_post(session, channels[1], 1, (NEW, vectors[1]), hours=1)
    await add_post(session, channels[2], 1, (LEFT, vectors[2]), hours=2)
    await session.commit()


async def failure_rows(session: AsyncSession) -> list[tuple[str, int, str | None]]:
    return [
        tuple(row)
        for row in await session.execute(
            select(News.canonical_sentence, ClusterFailure.failed_runs, ClusterFailure.last_error)
            .join(News, News.id == ClusterFailure.news_id)
            .order_by(News.canonical_sentence)
        )
    ]


async def test_the_run_stops_at_an_item_with_no_answer_and_the_next_run_starts_there(
    committing_session: AsyncSession,
) -> None:
    session = committing_session
    await stop_fixture(session)

    report = await cluster_run(session, Arbiter({(SEED, NEW): None})).add()

    assert report.stopped_at is not None
    assert (report.stopped_at.reason, report.stopped_at.error) == (STOP_FAILED, "502")
    assert (report.items, report.settled, report.left, report.ok) == (3, 1, 2, False)
    # What came before is written.
    assert await events_of(session) == {frozenset({SEED})}
    assert await failure_rows(session) == [(NEW, 1, "502")]

    again = await cluster_run(session, Arbiter()).add()

    assert (again.items, again.settled, again.stopped_at, again.ok) == (2, 2, None, True)
    assert await events_of(session) == {frozenset({SEED, NEW}), frozenset({LEFT})}
    assert await failure_rows(session) == []


async def test_after_three_failed_runs_the_item_is_its_own_story_with_a_mark(
    committing_session: AsyncSession,
) -> None:
    session = committing_session
    await stop_fixture(session)
    failing = Arbiter({(SEED, NEW): None})

    for _run in range(2):
        report = await cluster_run(session, failing).add()
        assert report.stopped_at is not None
    third = await cluster_run(session, failing).add()

    assert (third.stopped_at, third.newly_marked, third.settled) == (None, 1, 2)
    assert await events_of(session) == {
        frozenset({SEED}),
        frozenset({NEW}),
        frozenset({LEFT}),
    }
    new_id = (
        await session.execute(select(News.id).where(News.canonical_sentence == NEW))
    ).scalar_one()
    assert third.marked == [Marked(new_id, 3, "502")]
    assert await failure_rows(session) == [(NEW, 3, "502")]

    # A replay asks it again; with an answer it joins, and the mark goes.
    replayed = await cluster_run(session, Arbiter()).replay()
    assert (replayed.marked, replayed.newly_marked) == ([], 0)
    assert frozenset({SEED, NEW}) in await events_of(session)


async def test_the_ceiling_stops_the_run_and_counts_as_no_failure(
    committing_session: AsyncSession,
) -> None:
    session = committing_session
    await three_steps(session, {(0, 1): 0.70, (1, 2): 0.70, (0, 2): 0.70})
    arbiter = Arbiter()

    report = await cluster_run(session, arbiter, max_usd=Decimal(0), ask_ahead=False).add()

    # The first call spends the ceiling; the next item's question is not asked.
    assert arbiter.asked == asked((SEED, PARTNER))
    assert report.stopped_at is not None
    stopped = report.stopped_at
    assert (stopped.published_at, stopped.reason, stopped.error) == (
        T0 + timedelta(hours=2),
        STOP_CEILING,
        None,
    )
    assert report.budget_exceeded is True
    assert await failure_rows(session) == []
    assert await events_of(session) == {frozenset({SEED, PARTNER})}


async def test_a_failed_question_asked_ahead_and_not_needed_stops_nothing(
    committing_session: AsyncSession,
) -> None:
    await two_events_and_an_item(
        committing_session, {(0, 2): 0.80, (1, 2): 0.70, (0, 1): 0.2}, hours=APART
    )
    arbiter = Arbiter({(RIGHT, NEW): None})

    report = await cluster_run(committing_session, arbiter).replay()

    assert frozenset({LEFT, NEW}) in await events_of(committing_session)
    assert frozenset({RIGHT, NEW}) in arbiter.asked
    assert (report.stopped_at, report.ahead_unused, report.ok) == (None, 1, True)
    assert await failure_rows(committing_session) == []


# ------------------------------------------------------------------------ asking ahead


async def test_a_burst_on_one_happening_asks_at_most_search_width_ahead_per_item(
    committing_session: AsyncSession,
) -> None:
    count = 20
    channels = [await add_channel(committing_session, f"c{number}") for number in range(count)]
    gram = {(first, second): 0.70 for first in range(count) for second in range(first + 1, count)}
    vectors = shaped(count, gram)
    for place in range(count):
        await add_post(
            committing_session, channels[place], 1, (f"Шаг {place}.", vectors[place]), hours=place
        )
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_run(committing_session, arbiter).replay()

    assert len(await events_of(committing_session)) == 1
    assert report.ahead <= CONFIG.search_width * count
    # Linear in the items, not k(k-1)/2 = 190.
    assert arbiter.calls <= (CONFIG.search_width + 1) * count < count * (count - 1) // 2


# ----------------------------------------------------------------------------- replay


async def test_a_second_replay_writes_the_same_events_and_asks_no_model(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    arbiter = Arbiter(SAID)
    cached = CachedProvider(arbiter, routing=Routing.load(), root=tmp_path)
    first = await cluster_run(happenings, cached).replay()
    before = (await stories_of(happenings), await reasons_of(happenings))
    first_ids = set((await happenings.execute(select(Cluster.id))).scalars())
    calls = arbiter.calls

    second = await cluster_run(happenings, cached).replay()

    assert (await stories_of(happenings), await reasons_of(happenings)) == before
    assert arbiter.calls == calls
    assert (second.calls, second.cost_usd) == (0, Decimal(0))
    assert second.from_cache == first.calls + first.from_cache
    # A replay makes new numbers.
    assert not set((await happenings.execute(select(Cluster.id))).scalars()) & first_ids


async def test_an_add_with_nothing_new_settles_nothing(happenings: AsyncSession) -> None:
    await cluster_run(happenings, Arbiter(SAID)).add()
    before = await table_counts(happenings)
    arbiter = Arbiter(SAID)

    report = await cluster_run(happenings, arbiter).add()

    assert (report.items, report.settled, report.replay) == (0, 0, False)
    assert arbiter.calls == 0
    assert await table_counts(happenings) == before


async def test_a_run_changes_no_item(happenings: AsyncSession) -> None:
    before = await table_counts(happenings)

    await cluster_run(happenings, Arbiter(SAID)).replay()

    after = await table_counts(happenings)
    changed = {name for name in after if after[name] != before[name]}
    assert changed == {"stories", "clusters", "cluster_news", "llm_calls"}


async def test_every_call_is_logged_against_item_1_of_its_pair(happenings: AsyncSession) -> None:
    await cluster_run(happenings, Arbiter(SAID), ask_ahead=False).replay()

    calls = (
        await happenings.execute(
            select(LLMCall.stage, News.canonical_sentence)
            .join(News, News.id == LLMCall.ref_id)
            .order_by(LLMCall.id)
        )
    ).all()
    assert [tuple(call) for call in calls] == [
        (ARBITER_STAGE, STATEMENT[0]),
        (ARBITER_STAGE, RELEASE[0]),
        (ARBITER_STAGE, DATES[0]),
    ]


# -------------------------------------------------------------------------- two models


async def test_two_models_answer_by_the_zone(happenings: AsyncSession) -> None:
    provider = TwoModels(
        {(RELEASE[0], RELEASE[2]): 0.5, DATES: 0.1, STATEMENT: 0.9},
        {(RELEASE[0], RELEASE[2]): True},
    )

    report = await cluster_run(happenings, provider, config=TWO_MODELS, ask_ahead=False).replay()

    assert await events_of(happenings) == EXPECTED
    assert provider.order == [
        (FIRST_STAGE, frozenset(STATEMENT)),
        (FIRST_STAGE, frozenset({RELEASE[0], RELEASE[2]})),
        (SECOND_STAGE, frozenset({RELEASE[0], RELEASE[2]})),
        (FIRST_STAGE, frozenset(DATES)),
    ]
    assert (report.middle, report.fallback, report.middle_stage) == (1, 0, SECOND_STAGE)
    assert report.middle_low == 0.2
    assert {stage: calls.calls for stage, calls in report.stages.items()} == {
        FIRST_STAGE: 3,
        SECOND_STAGE: 1,
    }
    assert MIDDLE == "middle"


# --------------------------------------------------------------------------- refusals


async def test_an_item_with_no_vector_stops_the_run_at_its_start(
    happenings: AsyncSession,
) -> None:
    beta = (
        (await happenings.execute(select(Post.channel_id).where(Post.url.like("%/beta/%"))))
        .scalars()
        .first()
    )
    assert beta is not None
    stored = Post(
        channel_id=beta,
        msg_id=99,
        url="https://t.me/beta/99",
        published_at=T0,
        first_seen_at=NOW,
        links=[],
        is_forward=False,
    )
    happenings.add(stored)
    await happenings.flush()
    happenings.add(
        News(
            post_id=stored.id,
            idx=0,
            canonical_sentence="Без вектора.",
            content_sha256="x",
            created_at=NOW,
        )
    )
    await happenings.flush()

    with pytest.raises(BuildRefused, match=r"1 item\(s\) have no vector under"):
        await cluster_run(happenings, Arbiter()).replay()


@pytest.mark.parametrize(
    ("change", "line"),
    [
        ({"story_stage": STORY_STAGE}, "story_floor is empty: set both after the story study"),
        ({"merge_stage": STORY_STAGE}, "the monthly check asks the story question"),
        (
            {"story_stage": STORY_STAGE, "story_floor": 0.5, "merge_stage": ARBITER_STAGE},
            "merge_stage of configs/clustering.yaml is arbiter_probe_deepseek41",
        ),
        ({"story_stage": "story_judge", "story_floor": 0.5}, "no stage 'story_judge'"),
        ({"t_high": None}, "the thresholds are not set"),
        ({"middle_stage": SECOND_STAGE}, "the arbiter must call a decision model"),
        ({"arbiter_stage": FIRST_STAGE}, "no cut is set"),
    ],
)
async def test_the_settings_that_cannot_run_are_refused_at_the_start(
    happenings: AsyncSession, change: dict[str, Any], line: str
) -> None:
    arbiter = Arbiter()

    with pytest.raises(BuildRefused, match=line):
        await cluster_run(happenings, arbiter, config=replace(CONFIG, **change)).replay()

    assert arbiter.calls == 0
    assert await events_of(happenings) == set()


async def test_a_schema_that_still_has_a_window_column_is_refused(
    happenings: AsyncSession,
) -> None:
    await happenings.execute(text("ALTER TABLE clusters ADD COLUMN window_start timestamptz"))

    with pytest.raises(BuildRefused, match="still has the column window_start"):
        await cluster_run(happenings, Arbiter()).replay()


# --------------------------------------------------------------------------- dry run


async def test_a_dry_run_asks_and_writes_nothing_and_prices_what_the_cache_lacks(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    before = await table_counts(happenings)

    report = await cluster_run(happenings, None, cache_root=tmp_path).replay(dry_run=True)

    assert await table_counts(happenings) == before
    assert (report.dry_run, report.written, report.ok) == (True, False, True)
    assert report.items == 13
    assert report.cached_first == 0
    assert report.new_first == sum(report.questions.values()) > 0
    assert report.estimate_usd > 0
    assert report.estimate_usd == report.per_call_usd * report.new_first

    # With every answer in the cache the same dry run costs nothing.
    cached = CachedProvider(Arbiter(SAID), routing=Routing.load(), root=tmp_path)
    await cluster_run(happenings, cached).replay()
    counts = await table_counts(happenings)

    again = await cluster_run(happenings, None, cache_root=tmp_path).replay(dry_run=True)

    assert (again.new_first, again.estimate_usd) == (0, Decimal(0))
    assert again.cached_first > 0
    assert await table_counts(happenings) == counts


# --------------------------------------------------------------------------- the commands


def run_commands_over(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeProvider,
    config: ClusteringConfig = CONFIG,
) -> None:
    """Point the commands at the test session, at a fake provider, and at ``config`` in
    place of `configs/clustering.yaml`."""

    def load(cls: type[ClusteringConfig], path: Path | None = None) -> ClusteringConfig:
        return config

    monkeypatch.setattr(ClusteringConfig, "load", classmethod(load))

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (provider, _Transport())
    )


@pytest.mark.parametrize("replay", [False, True])
async def test_the_run_command_prints_the_report_and_exits_zero(
    happenings: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    replay: bool,
) -> None:
    run_commands_over(happenings, monkeypatch, Arbiter(SAID))

    code = await cmd_cluster_run(None, replay=replay, dry_run=False, max_usd=None)

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == "items: 13 settled, 0 without a vector; stopped at none"
    assert lines[1] == (
        "events: 2 joined free (vector), 1 by forward, 2 by the arbiter (1 through a link), "
        "0 stopped by the guard"
    )
    assert lines[2] == "bridges: 0 questions, 0 events merged, 0 stopped by the guard"
    assert lines[3] == "stories: 0 new events in an existing story, 8 new stories; 0 stories closed"
    assert lines[4] == "monthly check: off, merge_stage is empty"
    assert lines[5].startswith("model calls: ")
    assert lines[-1] == "items with a mark: none"
    assert await events_of(happenings) == EXPECTED


async def test_a_stopped_run_exits_one_and_names_the_item(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await stop_fixture(committing_session)
    run_commands_over(committing_session, monkeypatch, Arbiter({(SEED, NEW): None}))

    code = await cmd_cluster_run(None, replay=False, dry_run=False, max_usd=None)

    # The log line of the failed call comes first.
    first = next(
        line for line in capsys.readouterr().out.splitlines() if line.startswith("items: ")
    )
    assert code == 1
    assert first.startswith("items: 1 settled, 0 without a vector; stopped at news ")
    assert first.endswith(
        "of 2026-09-20 13:00 UTC, a needed call has no answer (502); "
        "2 item(s) left for the next run"
    )


async def test_the_dry_run_command_builds_no_provider(
    happenings: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_commands_over(happenings, monkeypatch, Arbiter())

    def no_provider(routing: Routing, concurrency: int) -> None:
        raise AssertionError("a dry run builds no provider")

    monkeypatch.setattr("meshbowl.cli.build_llm_provider", no_provider)

    code = await cmd_cluster_run(None, replay=True, dry_run=True, max_usd=None)

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == (
        "items: 13 to settle, 3 with a candidate in the arbiter range; nothing was asked or written"
    )
    assert any(line.startswith("estimated cost: $") for line in lines)
    assert lines[-1].startswith('an answer the cache does not hold was taken as "no"')
    assert await events_of(happenings) == set()


def test_a_dry_run_with_no_price_says_not_priced(capsys: pytest.CaptureFixture[str]) -> None:
    """ADR-217: no paid call in llm_calls and $0 a call from the table is no estimate."""
    report = ClusterReport(
        label="build",
        stage="dedup_arbiter",
        t_high=0.85,
        t_low=0.60,
        dry_run=True,
        new_first=4,
        per_call_usd=Decimal("0.00004"),
        measured_calls=10,
        story_stage="story_question",
        story_new=3,
    )

    _print_cluster_run(report)

    lines = capsys.readouterr().out.splitlines()
    (first,) = [line for line in lines if line.startswith("first model:")]
    (story,) = [line for line in lines if line.startswith("story and merge questions:")]
    assert "for $0.0002, at $0.000040 a call" in first
    assert story.endswith(
        "3 calls to make, not priced: no paid call of story_question is in llm_calls, "
        "and the price table gives $0 a call"
    )
    assert "$0.0000" not in story
    assert "estimated cost: $0.0000, without story_question" in lines


async def test_a_scratch_schema_with_no_stories_table_is_refused_with_one_line(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await committing_session.execute(text("CREATE SCHEMA old_canon"))
    await committing_session.execute(text("CREATE TABLE old_canon.posts (id bigint)"))
    run_commands_over(committing_session, monkeypatch, Arbiter())

    code = await cmd_cluster_run("old_canon", replay=True, dry_run=False, max_usd=None)

    assert code == 1
    assert capsys.readouterr().out.splitlines() == [
        '"old_canon" has no table stories: run the DDL of migration 0014 in it by hand: '
        'docs/epics/stories-and-events.md, "The data"'
    ]


async def test_recheck_refuses_with_one_line_while_the_check_is_off(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ClusteringConfig, "load", classmethod(lambda cls, path=None: CONFIG))

    assert await cmd_cluster_recheck(None, "2026-09", None) == 1

    out = capsys.readouterr().out.splitlines()
    assert out == [
        "the monthly check is off: merge_stage of configs/clustering.yaml is empty (ADR-195)"
    ]


def test_the_parser_takes_the_three_commands_and_their_options() -> None:
    parser = build_parser()

    added = parser.parse_args(["cluster", "add", "--schema", "canon_v6", "--max-usd", "2"])
    assert (added.cluster_command, added.schema, added.max_usd, added.dry_run) == (
        "add",
        "canon_v6",
        Decimal(2),
        False,
    )
    built = parser.parse_args(["cluster", "build", "--dry-run"])
    assert (built.cluster_command, built.schema, built.dry_run) == ("build", None, True)
    rechecked = parser.parse_args(["cluster", "recheck", "--month", "2026-10"])
    assert (rechecked.cluster_command, rechecked.month) == ("recheck", "2026-10")
    for wrong in (
        ["cluster", "recheck"],
        ["cluster", "recheck", "--month", "2026-13"],
        ["cluster", "build", "--t-high", "0.9"],
    ):
        with pytest.raises(SystemExit):
            parser.parse_args(wrong)


def test_the_report_lines_of_two_models_and_a_mark_read_as_the_design_shows_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = ClusterReport(
        label=LABEL,
        stage=FIRST_STAGE,
        t_high=0.85,
        t_low=0.60,
        middle_stage=SECOND_STAGE,
        middle_low=0.2,
        middle_high=0.8,
        items=214,
        settled=214,
        free=31,
        forward=2,
        arbiter=58,
        link=4,
        guard_stopped=3,
        bridge_questions=9,
        bridge_merged=2,
        bridge_guard_stopped=1,
        new_stories=109,
        closed=4,
        middle=16,
        kind_calls={EVENT_QUESTION: 96, GUARD_QUESTION: 3, BRIDGE_QUESTION: 10},
        calls=109,
        cost_usd=Decimal("0.0193"),
        ahead_unused=12,
        written=True,
        seconds=130.0,
        marked=[Marked(17, 3, "502")],
        replay_reason="1 item(s) are more than 24 hours older",
    )

    _print_cluster_run(report)

    lines = capsys.readouterr().out.splitlines()
    assert lines[:7] == [
        "items: 214 settled, 0 without a vector; stopped at none",
        "the run turned into a replay: 1 item(s) are more than 24 hours older",
        "events: 31 joined free (vector), 2 by forward, 58 by the arbiter (4 through a link; "
        "zone 0.20 to 0.80; second model: 16 in the middle, 0 after a failed first call), "
        "3 stopped by the guard",
        "bridges: 9 questions, 2 events merged, 1 stopped by the guard",
        "stories: 0 new events in an existing story, 109 new stories; 4 stories closed",
        "monthly check: off, merge_stage is empty",
        "model calls: 109 for $0.0193, 0 from the cache (event 96, guard 3, bridge 10, "
        "story 0, merge 0); "
        "12 asked ahead and not needed",
    ]
    assert lines[-2:] == [
        "items with a mark: 1, each its own story",
        "  news 17: failed in 3 runs, last: 502",
    ]
    assert ClusterReport(label=LABEL, stage="x", t_high=0.85, t_low=0.6).ok is False
