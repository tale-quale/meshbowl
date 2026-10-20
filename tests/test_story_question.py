"""The story question of step 4, the monthly check and the story study (ADR-194,
ADR-195, ADR-209, ADR-212 to ADR-215).

Design in ``docs/epics/stories-and-events.md``, "The story question", "The story prompt",
"Stories over time", "The question of the monthly check" and "Testing". Every test uses
vectors made by hand and a fake judge, which answers the event question by its two
sentences and the story question by the story's seed and the new item. No test calls a
model.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.cli import _print_cluster_run, _print_story_study
from meshbowl.db.models import Cluster, LLMCall, News, Story
from meshbowl.llm.base import LLMRequest, LLMResult
from meshbowl.llm.routing import Routing
from meshbowl.pipeline.clusterer import (
    MERGE_QUESTION,
    STOP_FAILED,
    STORY_CANDIDATES,
    STORY_DECISION_PROMPT,
    STORY_FLOORS,
    STORY_PROMPT,
    STORY_QUESTION,
    STORY_SCHEMA,
    BuildRefused,
    StoryAsk,
    StoryStudy,
    older_statement,
    story_question_request,
    story_user,
)
from tests.conftest import FakeAnswer, FakeProvider
from tests.test_clusterer import (
    BETA,
    LABEL,
    REAL_NAMES,
    T0,
    add_channel,
    add_post,
    item,
    point,
    post,
    shaped,
)
from tests.test_stories import CONFIG, DAY, STORY_STAGE, cluster_run, sentences_of, stories_of

EPIC = Path(__file__).resolve().parents[1] / "docs" / "epics" / "stories-and-events.md"


@pytest_asyncio.fixture(autouse=True)
async def exact_search(committing_session: AsyncSession) -> None:
    """Every search of the test is exact, as in ``test_stories.py``: the HNSW index is
    approximate, and vectors made by hand at 0 to each other are its worst case."""
    await committing_session.execute(text("SET enable_indexscan = off"))


#: The story question on, with a floor of 0.40; the monthly check off.
STORIES = replace(CONFIG, story_stage=STORY_STAGE, story_floor=0.40)
#: The same with the monthly check on.
CHECKED = replace(STORIES, merge_stage=STORY_STAGE)

#: The first item of October: ``T0`` is 2026-09-20 12:00 UTC.
OCTOBER = 11 * DAY


def blocks_of(request: LLMRequest) -> list[tuple[str, str]]:
    """The blocks of a story question: its title and its sentence."""
    found = []
    for block in request.user.split("\n\n"):
        lines = block.splitlines()
        found.append((lines[0].split(",")[0] + "," + lines[0].split(",")[1], lines[1]))
    return found


class Judge(FakeProvider):
    """A fake arbiter and a fake story judge, told apart by the schema.

    ``events`` maps two sentences to the arbiter's verdict, default "no". ``stories`` maps
    the story's seed and the new item to the judge's verdict, ``None`` for a failed call;
    default "no".
    """

    def __init__(
        self,
        *,
        events: Mapping[tuple[str, str], bool] | None = None,
        stories: Mapping[tuple[str, str], bool | None] | None = None,
    ) -> None:
        super().__init__()
        self._events = {frozenset(pair): verdict for pair, verdict in (events or {}).items()}
        self._stories = dict(stories or {})

    @property
    def story_requests(self) -> list[LLMRequest]:
        return [
            request
            for request in self.requests
            if request.schema == STORY_SCHEMA or request.system == STORY_DECISION_PROMPT
        ]

    @property
    def asked_stories(self) -> list[tuple[str, str]]:
        """Each story question as the story's seed and the new item."""
        return [
            (
                request.user.split("\n\n")[0].splitlines()[1],
                request.user.split("\n\n")[-1].splitlines()[1],
            )
            for request in self.story_requests
        ]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        if request.system == STORY_DECISION_PROMPT:
            parts = request.user.split("\n\n")
            key = (parts[0].splitlines()[1], parts[-1].splitlines()[1])
            value = 0.9 if self._stories.get(key, False) else 0.1
            return self.result_for(request, FakeAnswer(content=json.dumps({"noul": value})))
        if request.schema == STORY_SCHEMA:
            parts = request.user.split("\n\n")
            key = (parts[0].splitlines()[1], parts[-1].splitlines()[1])
            verdict = self._stories.get(key, False)
            if verdict is None:
                return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
            return self.result_for(request, FakeAnswer(content=json.dumps({"same_story": verdict})))
        verdict = self._events.get(sentences_of(request), False)
        return self.result_for(request, FakeAnswer(content=json.dumps({"same": verdict})))


A, B, C, N = "Первое событие.", "Второе событие.", "Третье событие.", "Новая новость."
A2, B2 = "Ещё о первом событии.", "Ещё о втором событии."
FAR = "Октябрьская новость ни о чём."


# ------------------------------------------------------------------------ the prompt


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_the_story_prompt_is_the_one_of_the_epic_word_for_word() -> None:
    epic = EPIC.read_text(encoding="utf-8")
    start = epic.index("The instruction of a chat model, written once")
    block = epic[
        epic.index("```\n", start) + 4 : epic.index("\n```", epic.index("```\n", start) + 4)
    ]

    assert block == STORY_PROMPT
    replaced = _flat(STORY_PROMPT).replace(
        'When the input does not give enough to decide, answer false. Answer in "same_story" '
        "with true or false.",
        "When the input does not give enough to decide, the answer is no. Does the new item "
        "belong to this story?",
    )
    assert replaced == _flat(STORY_DECISION_PROMPT)


@pytest.mark.parametrize("prompt", [STORY_PROMPT, STORY_DECISION_PROMPT])
def test_the_story_prompt_holds_no_cyrillic_letter_and_no_real_name(prompt: str) -> None:
    assert not re.search("[а-яё]", prompt, re.IGNORECASE)
    for name in REAL_NAMES:
        assert name not in prompt


def test_the_input_shows_the_seed_the_nearest_event_and_the_new_item_with_no_quote() -> None:
    posts = {
        1: post(1, hours=0),
        2: post(2, BETA, hours=26),
        3: post(3, BETA, hours=50.5),
    }
    seed = item(1, 1, text="Seed sentence.", names=("Acme", "Bolt"), fragment="a quote")
    nearest = item(2, 2, text="Nearest sentence.")
    new = item(3, 3, text="New sentence.", names=("Acme",))
    stage = Routing.load().stage(STORY_STAGE)

    request = story_question_request(StoryAsk(item=new, seed=seed, nearest=nearest), posts, stage)

    assert request.system == STORY_PROMPT
    assert request.schema == STORY_SCHEMA
    assert request.user == (
        "Story, first event, published 2026-09-20 12:00 UTC:\n"
        "Seed sentence.\n"
        "Names: Acme, Bolt\n\n"
        "Story, nearest event, published 2026-09-21 14:00 UTC:\n"
        "Nearest sentence.\n"
        "Names: none\n\n"
        "New item, published 2026-09-22 14:30 UTC:\n"
        "New sentence.\n"
        "Names: Acme"
    )
    # A story of one event has no second block.
    alone = story_user(StoryAsk(item=new, seed=seed, nearest=None), posts)
    assert [block.splitlines()[0] for block in alone.split("\n\n")] == [
        "Story, first event, published 2026-09-20 12:00 UTC:",
        "New item, published 2026-09-22 14:30 UTC:",
    ]
    decided = story_question_request(
        StoryAsk(item=new, seed=seed, nearest=None),
        posts,
        Routing.load().stage("story_judge_jev113"),
    )
    assert decided.system == STORY_DECISION_PROMPT


# -------------------------------------------------------------------------- step 4


async def two_items(session: AsyncSession, similarity: float) -> None:
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(2, {(0, 1): similarity})
    await add_post(session, alpha, 1, (A, vectors[0]))
    await add_post(session, beta, 1, (N, vectors[1]), hours=DAY)
    await session.commit()


async def test_an_item_no_event_takes_opens_an_event_in_the_story_that_says_yes(
    committing_session: AsyncSession,
) -> None:
    await two_items(committing_session, 0.50)
    judge = Judge(stories={(A, N): True})

    report = await cluster_run(committing_session, judge, config=STORIES).replay()

    assert judge.asked_stories == [(A, N)]
    assert await stories_of(committing_session) == {frozenset({frozenset({A}), frozenset({N})})}
    assert (report.new_stories, report.new_events_in_story) == (1, 1)
    assert report.kind_calls == {STORY_QUESTION: 1}
    # The call is logged against the new item.
    logged = (
        (
            await committing_session.execute(
                select(News.canonical_sentence).join(LLMCall, LLMCall.ref_id == News.id)
            )
        )
        .scalars()
        .all()
    )
    assert logged == [N]
    story = (await committing_session.execute(select(Story))).scalar_one()
    assert (story.first_published_at, story.last_published_at) == (T0, T0 + timedelta(hours=DAY))


async def test_a_no_makes_a_new_story(committing_session: AsyncSession) -> None:
    await two_items(committing_session, 0.50)
    judge = Judge()

    report = await cluster_run(committing_session, judge, config=STORIES).replay()

    assert judge.asked_stories == [(A, N)]
    assert await stories_of(committing_session) == {
        frozenset({frozenset({A})}),
        frozenset({frozenset({N})}),
    }
    assert report.new_stories == 2


async def test_a_story_under_the_floor_is_not_asked(committing_session: AsyncSession) -> None:
    await two_items(committing_session, 0.39)
    judge = Judge(stories={(A, N): True})

    await cluster_run(committing_session, judge, config=STORIES).replay()

    assert judge.calls == 0
    assert len(await stories_of(committing_session)) == 2


async def test_with_story_stage_empty_no_story_question_is_asked(
    committing_session: AsyncSession,
) -> None:
    await two_items(committing_session, 0.50)
    judge = Judge(stories={(A, N): True})

    report = await cluster_run(committing_session, judge).replay()

    assert judge.calls == 0
    assert report.new_stories == 2


async def three_stories(session: AsyncSession) -> None:
    """A and C are two stories; N is at 0.55 to A and 0.45 to C, under ``t_low``."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(3, {(0, 2): 0.55, (1, 2): 0.45})
    await add_post(session, alpha, 1, (A, vectors[0]))
    await add_post(session, alpha, 2, (C, vectors[1]), hours=1)
    await add_post(session, beta, 1, (N, vectors[2]), hours=DAY)
    await session.commit()


@pytest.mark.parametrize(
    ("said", "asked", "joined"),
    [
        ({(A, N): True, (C, N): True}, [(A, N)], A),
        ({(A, N): False, (C, N): True}, [(A, N), (C, N)], C),
    ],
)
async def test_the_stories_are_asked_closest_first_and_the_first_yes_wins(
    committing_session: AsyncSession,
    said: dict[tuple[str, str], bool],
    asked: list[tuple[str, str]],
    joined: str,
) -> None:
    await three_stories(committing_session)
    judge = Judge(stories=said)

    await cluster_run(committing_session, judge, config=STORIES).replay()

    assert judge.asked_stories == asked
    other = C if joined == A else A
    assert await stories_of(committing_session) == {
        frozenset({frozenset({joined}), frozenset({N})}),
        frozenset({frozenset({other})}),
    }


async def test_a_story_whose_event_said_no_is_still_asked(committing_session: AsyncSession) -> None:
    await two_items(committing_session, 0.70)
    judge = Judge(stories={(A, N): True})

    report = await cluster_run(committing_session, judge, config=STORIES).replay()

    assert [request.schema == STORY_SCHEMA for request in judge.requests] == [False, True]
    assert report.new_events_in_story == 1
    assert await stories_of(committing_session) == {frozenset({frozenset({A}), frozenset({N})})}


async def test_a_story_of_two_events_shows_its_nearest_event(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    vectors = shaped(3, {(0, 1): 0.45, (1, 2): 0.55, (0, 2): 0.42})
    await add_post(committing_session, alpha, 1, (A, vectors[0]))
    await add_post(committing_session, beta, 1, (B, vectors[1]), hours=DAY)
    await add_post(committing_session, alpha, 2, (N, vectors[2]), hours=2 * DAY)
    await committing_session.commit()
    judge = Judge(stories={(A, B): True})

    await cluster_run(committing_session, judge, config=STORIES).replay()

    last = judge.story_requests[-1]
    assert [block.splitlines()[1] for block in last.user.split("\n\n")] == [A, B, N]
    assert last.user.split("\n\n")[1].startswith("Story, nearest event, published")


async def test_a_missing_story_answer_stops_the_run_at_the_item(
    committing_session: AsyncSession,
) -> None:
    await two_items(committing_session, 0.50)
    judge = Judge(stories={(A, N): None})

    report = await cluster_run(committing_session, judge, config=STORIES).replay()

    assert report.stopped_at is not None
    assert report.stopped_at.reason == STOP_FAILED
    assert report.settled == 1
    assert await stories_of(committing_session) == {frozenset({frozenset({A})})}


async def test_story_questions_asked_ahead_equal_settling_one_at_a_time(
    committing_session: AsyncSession,
) -> None:
    await three_stories(committing_session)
    said = {(A, N): False, (C, N): True}

    alone = await cluster_run(
        committing_session, Judge(stories=said), config=STORIES, ask_ahead=False
    ).replay()
    one_at_a_time = await stories_of(committing_session)
    judge = Judge(stories=said)
    ahead = await cluster_run(committing_session, judge, config=STORIES, chunk_items=1).replay()

    assert await stories_of(committing_session) == one_at_a_time
    assert alone.ahead == 0
    assert ahead.ahead == 2
    assert ahead.ahead_unused == 0


# ------------------------------------------------------------------ the monthly check


async def a_later_item_near_an_older_story(session: AsyncSession) -> None:
    """A starts a story; B starts another, far from A; B2 joins B's event by the arbiter
    and is at 0.45 to A. FAR is the first item of October."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(3, {(1, 2): 0.70, (0, 2): 0.45})
    await add_post(session, alpha, 1, (A, vectors[0]))
    await add_post(session, alpha, 2, (B, vectors[1]), hours=5 * DAY)
    await add_post(session, beta, 1, (B2, vectors[2]), hours=5 * DAY + 2)
    await add_post(session, beta, 2, (FAR, point({90: 1.0})), hours=OCTOBER)
    await session.commit()


async def test_the_monthly_check_merges_a_new_story_into_an_older_one(
    committing_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    await a_later_item_near_an_older_story(committing_session)
    judge = Judge(events={(B, B2): True}, stories={(A, B2): True})

    report = await cluster_run(committing_session, judge, config=CHECKED).replay()

    # Step 4 never looked: B2 joined B's event. The check asks with B2, the item of the
    # new story closest to A's story.
    assert judge.asked_stories == [(A, B2)]
    assert report.kind_calls == {"event": 1, MERGE_QUESTION: 1}
    assert await stories_of(committing_session) == {
        frozenset({frozenset({A}), frozenset({B, B2})}),
        frozenset({frozenset({FAR})}),
    }
    assert [
        (check.month, check.looked_at, check.merged, check.reopened) for check in report.checks
    ] == [("2026-09", 2, 1, 0)]
    kept = (
        await committing_session.execute(select(Story).where(Story.first_published_at == T0))
    ).scalar_one()
    assert kept.last_published_at == T0 + timedelta(hours=5 * DAY + 2)
    assert kept.rechecked
    _print_cluster_run(report)
    assert "monthly check 2026-09: 2 stories looked at, 1 merges, 0 reopened" in (
        capsys.readouterr().out.splitlines()
    )


async def test_with_merge_stage_empty_the_check_does_not_run(
    committing_session: AsyncSession, capsys: pytest.CaptureFixture[str]
) -> None:
    await a_later_item_near_an_older_story(committing_session)
    judge = Judge(events={(B, B2): True}, stories={(A, B2): True})

    report = await cluster_run(committing_session, judge, config=STORIES).replay()

    assert judge.story_requests == []
    assert report.checks == []
    assert len(await stories_of(committing_session)) == 3
    _print_cluster_run(report)
    assert "monthly check: off, merge_stage is empty" in capsys.readouterr().out.splitlines()


async def test_a_no_in_the_check_marks_the_story_rechecked_and_merges_nothing(
    committing_session: AsyncSession,
) -> None:
    await a_later_item_near_an_older_story(committing_session)
    judge = Judge(events={(B, B2): True})

    report = await cluster_run(committing_session, judge, config=CHECKED).replay()

    assert report.checks[0].merged == 0
    stories = (await committing_session.execute(select(Story))).scalars().all()
    september = [story for story in stories if story.first_published_at.month == 9]
    assert len(september) == 2
    assert all(story.rechecked for story in september)


async def test_a_question_step_4_asked_costs_nothing_in_the_check(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    vectors = shaped(2, {(0, 1): 0.45})
    await add_post(committing_session, alpha, 1, (A, vectors[0]))
    await add_post(committing_session, beta, 1, (B, vectors[1]), hours=DAY)
    await add_post(committing_session, beta, 2, (FAR, point({90: 1.0})), hours=OCTOBER)
    await committing_session.commit()
    judge = Judge()

    report = await cluster_run(committing_session, judge, config=CHECKED).replay()

    # Step 4 asked A's story about B; the check asks the same question and pays nothing.
    assert judge.asked_stories == [(A, B)]
    assert report.checks[0].looked_at == 2
    assert MERGE_QUESTION not in report.kind_calls


async def test_the_check_asks_at_most_search_width_older_stories_closest_first(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    older = [f"Старая история {number}." for number in range(7)]
    weights = [0.30, 0.29, 0.28, 0.27, 0.26, 0.255, 0.252]
    for number, sentence in enumerate(older):
        await add_post(
            committing_session,
            alpha,
            number + 1,
            (sentence, point({2 * number: 1.0})),
            hours=number,
        )
    b_vector = point({40: 1.0})
    rest = 1.0 - 0.62**2 - sum(weight**2 for weight in weights)
    parts = {2 * number: weight for number, weight in enumerate(weights)}
    b2_vector = point({**parts, 40: 0.62, 42: rest**0.5})
    await add_post(committing_session, alpha, 20, (B, b_vector), hours=DAY)
    await add_post(committing_session, beta, 1, (B2, b2_vector), hours=DAY + 1)
    await add_post(committing_session, beta, 2, (FAR, point({90: 1.0})), hours=OCTOBER)
    await committing_session.commit()
    judge = Judge(events={(B, B2): True})
    config = replace(CHECKED, story_floor=0.25)

    await cluster_run(committing_session, judge, config=config).replay()

    assert judge.asked_stories == [(sentence, B2) for sentence in older[:5]]


async def test_the_older_story_is_shown_only_by_items_published_before_the_new_item(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    # A and A2 one event; B and B2 one event; B2 is at 0.30 to A and 0.50 to A2.
    vectors = shaped(
        4,
        {(0, 1): 0.90, (2, 3): 0.60, (0, 3): 0.30, (1, 3): 0.50, (0, 2): 0.0, (1, 2): 0.0},
    )
    await add_post(committing_session, alpha, 1, (A, vectors[0]))
    await add_post(committing_session, alpha, 2, (B, vectors[2]), hours=DAY)
    await add_post(committing_session, beta, 1, (B2, vectors[3]), hours=DAY + 2)
    await add_post(committing_session, beta, 2, (A2, vectors[1]), hours=DAY + 6)
    await add_post(committing_session, beta, 3, (FAR, point({90: 1.0})), hours=OCTOBER)
    await committing_session.commit()
    judge = Judge(events={(B, B2): True})
    config = replace(CHECKED, story_floor=0.25)

    await cluster_run(committing_session, judge, config=config).replay()

    assert judge.asked_stories == [(A, B2)]
    assert [line.splitlines()[1] for line in judge.story_requests[0].user.split("\n\n")] == [A, B2]


async def a_closed_older_story(session: AsyncSession) -> None:
    """A in June closes when B arrives in late September, 105 days later; B is at 0.50
    to A. FAR is the first item of October."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(2, {(0, 1): 0.50})
    await add_post(session, alpha, 1, (A, vectors[0]), hours=-100 * DAY)
    await add_post(session, beta, 1, (B, vectors[1]), hours=5 * DAY)
    await add_post(session, beta, 2, (FAR, point({90: 1.0})), hours=OCTOBER)
    await session.commit()


async def test_a_merge_into_a_closed_story_reopens_it_within_story_close_days(
    committing_session: AsyncSession,
) -> None:
    await a_closed_older_story(committing_session)
    judge = Judge(stories={(A, B): True})

    report = await cluster_run(committing_session, judge, config=CHECKED).replay()

    # A's story was closed, so step 4 never saw it: only the check asked.
    assert judge.asked_stories == [(A, B)]
    assert report.closed == 1
    september = next(check for check in report.checks if check.month == "2026-09")
    assert (september.merged, september.reopened) == (1, 1)
    story = (
        await committing_session.execute(select(Story).where(Story.first_published_at < T0))
    ).scalar_one()
    assert story.closed_at is None
    assert story.last_published_at == T0 + timedelta(hours=5 * DAY)
    opened = (
        (await committing_session.execute(select(Cluster.open).where(Cluster.story_id == story.id)))
        .scalars()
        .all()
    )
    assert opened == [True, True]
    # The months from June are checked one by one.
    assert [check.month for check in report.checks] == ["2026-06", "2026-07", "2026-08", "2026-09"]


async def test_recheck_runs_one_month_by_hand_and_a_late_merge_stays_closed(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    vectors = shaped(2, {(0, 1): 0.50})
    # A in June closes; B in July is not near enough for step 4 to see A's story, which is
    # closed; a far item in late October closes B's story too.
    await add_post(committing_session, alpha, 1, (A, vectors[0]), hours=-100 * DAY)
    await add_post(committing_session, beta, 1, (B, vectors[1]), hours=-60 * DAY)
    await add_post(committing_session, beta, 2, (FAR, point({90: 1.0})), hours=40 * DAY)
    await committing_session.commit()
    await cluster_run(committing_session, Judge(), config=STORIES).replay()
    judge = Judge(stories={(A, B): True})

    july = datetime(2026, 7, 1, tzinfo=UTC)
    report = await cluster_run(committing_session, judge, config=CHECKED).recheck(july)

    assert judge.asked_stories == [(A, B)]
    assert [(check.month, check.merged, check.reopened) for check in report.checks] == [
        ("2026-07", 1, 0)
    ]
    story = (
        await committing_session.execute(
            select(Story).where(Story.first_published_at < T0 - timedelta(days=90))
        )
    ).scalar_one()
    assert story.closed_at is not None
    assert story.last_published_at == T0 - timedelta(days=60)


async def test_recheck_refuses_a_month_that_is_not_whole(committing_session: AsyncSession) -> None:
    await two_items(committing_session, 0.50)
    await cluster_run(committing_session, Judge(), config=STORIES).replay()

    with pytest.raises(BuildRefused, match="2026-09 is not a whole month yet"):
        await cluster_run(committing_session, Judge(), config=CHECKED).recheck(T0)


async def test_a_dry_run_prices_the_story_questions_the_cache_lacks(
    committing_session: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    await two_items(committing_session, 0.50)

    report = await cluster_run(
        committing_session, None, config=STORIES, cache_root=tmp_path
    ).replay(dry_run=True)

    assert (report.story_cached, report.story_new) == (0, 1)
    assert report.story_estimate_usd > Decimal(0)
    assert report.estimate_usd == report.story_estimate_usd
    _print_cluster_run(report)
    out = capsys.readouterr().out.splitlines()
    assert any(
        line.startswith("story and merge questions: 0 answers in the cache, 1 calls to make")
        for line in out
    )


# ------------------------------------------------------------------- the story study

C2 = "Пятая новость."


async def a_built_schema(session: AsyncSession) -> dict[str, str]:
    """A and A2 one event; N at 0.52 to A2 and 0.42 to A; C and C2 at 0.47. Built with the
    story question off. Returns the content hash of each sentence."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    vectors = shaped(5, {(0, 1): 0.90, (0, 2): 0.42, (1, 2): 0.52, (3, 4): 0.47})
    await add_post(session, alpha, 1, (A, vectors[0]))
    await add_post(session, beta, 1, (A2, vectors[1]), hours=2)
    await add_post(session, alpha, 2, (C, vectors[3]), hours=3)
    await add_post(session, alpha, 3, (N, vectors[2]), hours=DAY)
    await add_post(session, beta, 2, (C2, vectors[4]), hours=2 * DAY)
    await session.commit()
    await cluster_run(session, Judge()).replay()
    return dict(
        (await session.execute(select(News.canonical_sentence, News.content_sha256))).tuples().all()
    )


def gold_line(hashes: Mapping[str, str], first: str, second: str, label: str, number: int) -> str:
    a, b = sorted((hashes[first], hashes[second]))
    return json.dumps({"a": a, "b": b, "label": label, "round": number})


async def test_the_story_study_scores_each_candidate_per_round_and_band(
    committing_session: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hashes = await a_built_schema(committing_session)
    gold = tmp_path / "pairs.jsonl"
    gold.write_text(
        "\n".join(
            [
                gold_line(hashes, A2, N, "story", 4),
                gold_line(hashes, C, C2, "different", 4),
                gold_line(hashes, A, N, "story", 3),
                gold_line(hashes, A, C, "unsure", 3),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    listed = tmp_path / "story_yandex_attacks.jsonl"
    a, b = sorted((hashes[A2], hashes[N]))
    gone_a, gone_b = sorted((hashes[A], hashes[C2]))
    listed.write_text(
        json.dumps({"a": a, "b": b}) + "\n" + json.dumps({"a": gone_a, "b": gone_b}) + "\n",
        encoding="utf-8",
    )
    judge = Judge(stories={(A, N): True, (C, C2): True})

    report = await StoryStudy(
        committing_session,
        judge,
        STORIES,
        LABEL,
        routing=Routing.load(),
        arbiters=True,
        gold_file=gold,
        list_file=listed,
    ).run()

    assert (report.listed, report.listed_not_story) == (2, 1)
    assert {number: tally.labelled for number, tally in report.rounds.items()} == {3: 2, 4: 2}
    # The A2 and N pair is asked in the shape of step 4: A2's event has the earlier seed A.
    shapes = {
        tuple(block.splitlines()[1] for block in request.user.split("\n\n"))
        for request in judge.story_requests
    }
    assert shapes == {(A, A2, N), (A, N), (C, C2)}
    assert [candidate.stage for candidate in report.candidates] == list(STORY_CANDIDATES)
    for candidate in report.candidates:
        assert (candidate.asked, candidate.failed) == (3, 0)
        four, three = candidate.rounds[4], candidate.rounds[3]
        assert (four.found_story.hits, four.found_story.total) == (1, 1)
        assert four.found_story_unlisted.total == 0
        assert (four.wrong.hits, four.wrong.total) == (1, 1)
        assert (three.found_story.hits, three.found_story.total) == (1, 1)
        assert three.found_story_unlisted.total == 1
        assert sorted(candidate.bands) == [(3, 0.40), (4, 0.45), (4, 0.50)]
    floors = {line.floor: line for line in report.floors}
    assert [floors[value].lost for value in STORY_FLOORS] == [
        {3: 0, 4: 0},
        {3: 1, 4: 0},
        {3: 1, 4: 0},
        {3: 1, 4: 1},
        {3: 1, 4: 1},
    ]
    # N started a story near A's event, and C2 near C's: two questions at 0.45 or less.
    assert [floors[value].questions for value in STORY_FLOORS] == [2, 2, 1, 0, 0]
    logged = (
        (
            await committing_session.execute(
                select(News.canonical_sentence)
                .join(LLMCall, LLMCall.ref_id == News.id)
                .where(LLMCall.stage == STORY_CANDIDATES[0])
            )
        )
        .scalars()
        .all()
    )
    assert sorted(logged) == sorted([N, N, C2])

    _print_story_study(report)
    out = capsys.readouterr().out.splitlines()
    assert "Yandex list: 2 pairs, 1 of them no longer story" in out
    assert any(line.startswith("  round 4: wrong yes 1 of 1, 1.00 (0.21 to 1.00)") for line in out)
    assert any(
        line.startswith("  0.55: lost round 3 1 of 1, round 4 1 of 1; 0 questions") for line in out
    )


async def test_the_story_study_without_arbiters_asks_no_model(
    committing_session: AsyncSession, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    hashes = await a_built_schema(committing_session)
    gold = tmp_path / "pairs.jsonl"
    gold.write_text(gold_line(hashes, A2, N, "story", 4) + "\n", encoding="utf-8")

    report = await StoryStudy(
        committing_session, None, STORIES, LABEL, gold_file=gold, list_file=tmp_path / "none"
    ).run()

    assert report.candidates == []
    assert len(report.floors) == len(STORY_FLOORS)
    _print_story_study(report)
    assert "no candidate was asked: add --arbiters" in capsys.readouterr().out.splitlines()


async def test_the_search_of_the_check_never_uses_the_hnsw_index_of_news(
    committing_session: AsyncSession,
) -> None:
    await two_items(committing_session, 0.50)
    await cluster_run(committing_session, Judge()).replay()
    await committing_session.execute(text("SET LOCAL enable_indexscan = on"))
    await committing_session.execute(text("SET LOCAL enable_seqscan = off"))

    statement = older_statement(
        point({0: 1.0}), story_id=1, first=T0, before=T0, label=LABEL, limit=20
    ).compile(dialect=committing_session.get_bind().dialect, compile_kwargs={"literal_binds": True})
    plan = "\n".join(
        row[0] for row in await committing_session.execute(text(f"EXPLAIN {statement}"))
    )

    assert "ix_news_embedding_hnsw" not in plan
