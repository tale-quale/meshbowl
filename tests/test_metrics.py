"""Post metrics: the bucket rule, the valence table and the writer (ADR-155 to ADR-157).

The numbered rows of "Testing" in ``docs/epics/post-metrics.md``, in its order. The writer
tests run against the real database for the reason the collector tests do: the first
sample stays by an ``ON CONFLICT`` statement, which an in-memory stand-in would not test.

The callers are tested where they live: the sweep in ``tests/test_collector.py`` and the
load in ``tests/test_corpus.py``. No test here uses the network or calls a model.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import AGE_BUCKETS, Channel, Post, PostMetric
from meshbowl.pipeline.collector import upsert_posts
from meshbowl.pipeline.metrics import (
    MARKS,
    RANKING_CONFIG,
    ValenceTableInvalid,
    bucket_for,
    load_reaction_valence,
    weighted_sum,
    write_samples,
)
from meshbowl.sources.base import RawPost, Reaction

NOW = datetime(2026, 10, 7, 12, 0, tzinfo=UTC)

HOUR = 3_600
DAY = 24 * HOUR

VALENCE = {"👍": 1.0, "😁": 0.5, "👎": -1.0}

#: A known emoji, a rounded count, a premium emoji the table does not hold, and a paid one.
REACTIONS = [
    Reaction("👍", 40),
    Reaction("😁", 1_200, is_rounded=True),
    Reaction("custom:5210952531676504517", 7),
    Reaction("stars", 3),
]


# ---------------------------------------------------------------------------- the bucket


@pytest.mark.parametrize(
    ("age_seconds", "bucket"),
    [
        (3_599, None),
        (3_600, "1h"),
        (21_599, "1h"),
        (21_600, "6h"),
        (86_399, "6h"),
        (86_400, "24h"),
        (259_199, "24h"),
        (259_200, "72h"),
        (30 * DAY, "72h"),
        (0, None),
        (-5, None),
    ],
)
def test_a_sample_goes_to_the_highest_mark_the_age_has_reached(
    age_seconds: int, bucket: str | None
) -> None:
    assert bucket_for(age_seconds) == bucket


def test_the_marks_are_the_four_buckets_the_table_allows() -> None:
    """The check constraint of ``post_metrics`` and the writer name the same four."""
    assert sorted(bucket for _, bucket in MARKS) == sorted(AGE_BUCKETS)
    assert [mark for mark, _ in MARKS] == [72 * HOUR, 24 * HOUR, 6 * HOUR, HOUR]


# ----------------------------------------------------------------------- the weighted sum


def test_a_known_emoji_weighs_its_valence() -> None:
    assert weighted_sum([Reaction("👍", 40), Reaction("😁", 10)], VALENCE) == 45.0


def test_an_emoji_that_is_not_in_the_table_weighs_nothing() -> None:
    assert weighted_sum([Reaction("🗿", 500), Reaction("stars", 3)], VALENCE) == 0.0


def test_a_negative_weight_can_take_the_sum_below_zero() -> None:
    assert weighted_sum([Reaction("👍", 2), Reaction("👎", 9)], VALENCE) == -7.0


def test_no_reactions_weigh_nothing() -> None:
    assert weighted_sum([], VALENCE) == 0.0


# ----------------------------------------------------------------------- the valence table


def test_the_valence_table_of_the_committed_ranking_config_loads() -> None:
    valence = load_reaction_valence()

    assert valence["👍"] == 1.0
    assert valence["🤔"] == 0.3
    assert valence["💩"] == -1.0
    assert len(valence) == 13
    assert all(isinstance(weight, float) for weight in valence.values())


def test_an_integer_weight_is_a_number(tmp_path: Path) -> None:
    path = tmp_path / "ranking.yaml"
    path.write_text('reaction_valence:\n  "👍": 1\n  "👎": -1\n', encoding="utf-8")

    assert load_reaction_valence(path) == {"👍": 1.0, "👎": -1.0}


@pytest.mark.parametrize(
    "content",
    [
        "version: 1\n",
        "reaction_valence: [1, 2]\n",
        "reaction_valence: 5\n",
        "reaction_valence:\n",
        'reaction_valence:\n  "👍": much\n',
        'reaction_valence:\n  "👍": true\n',
        'reaction_valence:\n  "👍":\n',
        'reaction_valence:\n  "👍": .nan\n',
        "reaction_valence:\n  5: 1.0\n",
        "just a string\n",
        "reaction_valence: [unclosed\n",
        None,
    ],
    ids=[
        "no key",
        "a list",
        "a number",
        "empty",
        "a word for a weight",
        "a boolean for a weight",
        "no weight",
        "nan for a weight",
        "a number for an emoji",
        "not a mapping at all",
        "not yaml",
        "no file",
    ],
)
def test_a_valence_table_that_does_not_pass_raises_one_error_that_names_the_file(
    content: str | None, tmp_path: Path
) -> None:
    path = tmp_path / "ranking.yaml"
    if content is not None:
        path.write_text(content, encoding="utf-8")

    with pytest.raises(ValenceTableInvalid) as raised:
        load_reaction_valence(path)

    assert str(path) in str(raised.value)
    assert "\n" not in str(raised.value)


def test_the_table_is_read_from_the_path_the_module_holds_at_call_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What lets a command test point ``sweep`` and ``corpus load`` at a bad file."""
    path = tmp_path / "ranking.yaml"
    path.write_text('reaction_valence:\n  "🔥": 2.5\n', encoding="utf-8")
    monkeypatch.setattr("meshbowl.pipeline.metrics.RANKING_CONFIG", path)

    assert load_reaction_valence() == {"🔥": 2.5}
    assert RANKING_CONFIG.name == "ranking.yaml"


# ------------------------------------------------------------------------------ the writer


def a_post(msg_id: int = 1, *, age: timedelta, **fields: object) -> RawPost:
    """A post that is ``age`` old at ``NOW``."""
    values: dict[str, object] = {
        "views": 74_100,
        "views_is_rounded": True,
        "reactions": list(REACTIONS),
    }
    values.update(fields)
    return RawPost(
        canonical_username="metered",
        msg_id=msg_id,
        url=f"https://t.me/metered/{msg_id}",
        published_at=NOW - age,
        text=f"post {msg_id}",
        **values,  # type: ignore[arg-type]
    )


async def store(session: AsyncSession, *posts: RawPost) -> Channel:
    """The channel and its posts, as ``upsert_posts`` leaves them before the writer runs."""
    channel = Channel(username="metered", lang="ru", first_seen_at=NOW)
    session.add(channel)
    await session.flush()
    await upsert_posts(session, channel, posts, now=NOW)
    return channel


async def samples(session: AsyncSession) -> list[PostMetric]:
    rows = await session.execute(
        select(PostMetric)
        .join(Post, Post.id == PostMetric.post_id)
        .order_by(Post.msg_id, PostMetric.age_seconds)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars())


async def test_a_sample_holds_what_the_page_showed_for_the_post(session: AsyncSession) -> None:
    post = a_post(age=timedelta(hours=7, seconds=30, milliseconds=900))
    channel = await store(session, post)

    inserted = await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    assert inserted == 1
    (row,) = await samples(session)
    stored = (await session.execute(select(Post))).scalar_one()
    assert row.post_id == stored.id
    assert row.age_bucket == "6h"
    assert row.captured_at == NOW
    # Whole seconds, rounded down.
    assert row.age_seconds == 7 * HOUR + 30
    assert (row.views, row.views_is_rounded) == (74_100, True)
    # Page order, and the rounding flag stays with its count (ADR-010).
    assert row.reactions == [
        {"emoji": "👍", "count": 40, "is_rounded": False},
        {"emoji": "😁", "count": 1_200, "is_rounded": True},
        {"emoji": "custom:5210952531676504517", "count": 7, "is_rounded": False},
        {"emoji": "stars", "count": 3, "is_rounded": False},
    ]
    assert row.reactions_total == 1_250
    assert row.reactions_weighted == 40 * 1.0 + 1_200 * 0.5


async def test_a_later_sample_of_the_same_bucket_is_not_written(session: AsyncSession) -> None:
    post = a_post(age=timedelta(hours=7))
    channel = await store(session, post)
    await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    grown = a_post(
        age=timedelta(hours=7),
        views=99_000,
        reactions=[Reaction("👍", 900)],
    )
    inserted = await write_samples(
        session, channel.id, [grown], captured_at=NOW + timedelta(hours=3), valence={"👍": 5.0}
    )

    assert inserted == 0
    (row,) = await samples(session)
    assert (row.captured_at, row.age_seconds) == (NOW, 7 * HOUR)
    assert (row.views, row.reactions_total, row.reactions_weighted) == (74_100, 1_250, 640.0)
    assert len(row.reactions or []) == 4


async def test_a_sample_in_the_next_bucket_adds_a_second_row(session: AsyncSession) -> None:
    post = a_post(age=timedelta(hours=5, minutes=59))
    channel = await store(session, post)
    first = await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    later = NOW + timedelta(hours=19, minutes=1)
    second = await write_samples(session, channel.id, [post], captured_at=later, valence=VALENCE)

    # Seen at 5 h 59 min and next at 25 h: `6h` stays empty.
    assert (first, second) == (1, 1)
    rows = await samples(session)
    assert [(row.age_bucket, row.age_seconds) for row in rows] == [
        ("1h", 5 * HOUR + 59 * 60),
        ("24h", 25 * HOUR),
    ]
    assert [row.captured_at for row in rows] == [NOW, later]


async def test_a_late_sample_takes_the_bucket_of_its_age_and_keeps_the_real_age(
    session: AsyncSession,
) -> None:
    """First seen at 20 hours: a `6h` row, and `age_seconds` says how late it is."""
    post = a_post(age=timedelta(hours=20))
    channel = await store(session, post)

    await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    (row,) = await samples(session)
    assert (row.age_bucket, row.age_seconds) == ("6h", 72_000)


async def test_a_post_under_one_hour_gets_no_row(session: AsyncSession) -> None:
    young = a_post(1, age=timedelta(minutes=59, seconds=59))
    ahead = a_post(2, age=timedelta(minutes=-10))
    old_enough = a_post(3, age=timedelta(hours=1))
    channel = await store(session, young, ahead, old_enough)

    inserted = await write_samples(
        session, channel.id, [young, ahead, old_enough], captured_at=NOW, valence=VALENCE
    )

    assert inserted == 1
    (row,) = await samples(session)
    assert (row.age_bucket, row.age_seconds) == ("1h", HOUR)


async def test_a_page_of_young_posts_writes_nothing(session: AsyncSession) -> None:
    young = a_post(age=timedelta(minutes=5))
    channel = await store(session, young)

    assert await write_samples(session, channel.id, [], captured_at=NOW, valence=VALENCE) == 0
    assert await write_samples(session, channel.id, [young], captured_at=NOW, valence=VALENCE) == 0
    assert await samples(session) == []


async def test_a_post_without_views_gets_a_row_with_views_null(session: AsyncSession) -> None:
    post = a_post(age=timedelta(days=2), views=None, views_is_rounded=False)
    channel = await store(session, post)

    await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    (row,) = await samples(session)
    assert row.views is None
    assert row.views_is_rounded is False
    # Its reactions are real, so the row is still worth writing.
    assert row.reactions_total == 1_250
    unseen = await session.execute(
        select(func.count()).select_from(PostMetric).where(PostMetric.views.is_(None))
    )
    assert unseen.scalar_one() == 1


async def test_a_post_without_reactions_stores_an_array_postgres_can_query(
    session: AsyncSession,
) -> None:
    """An empty list, never the JSON scalar ``null``, which is not SQL NULL."""
    post = a_post(age=timedelta(days=4), reactions=[])
    channel = await store(session, post)

    await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    (row,) = await samples(session)
    assert row.reactions == []
    assert (row.reactions_total, row.reactions_weighted) == (0, 0.0)
    kinds = await session.execute(
        select(
            func.jsonb_typeof(PostMetric.reactions),
            func.jsonb_array_length(PostMetric.reactions),
            PostMetric.reactions.is_(None),
        )
    )
    assert kinds.one() == ("array", 0, False)


async def test_a_negative_weighted_sum_is_stored_as_it_is(session: AsyncSession) -> None:
    post = a_post(age=timedelta(hours=2), reactions=[Reaction("👎", 30), Reaction("👍", 4)])
    channel = await store(session, post)

    await write_samples(session, channel.id, [post], captured_at=NOW, valence=VALENCE)

    (row,) = await samples(session)
    assert (row.reactions_total, row.reactions_weighted) == (34, -26.0)


async def test_samples_go_to_the_posts_of_the_channel_they_were_written_for(
    session: AsyncSession,
) -> None:
    """Two channels hold the same message id; a sample must not land on the other one."""
    post = a_post(7, age=timedelta(hours=2))
    channel = await store(session, post)
    other = Channel(username="another", lang="ru", first_seen_at=NOW)
    session.add(other)
    await session.flush()
    await upsert_posts(session, other, [post], now=NOW)

    await write_samples(session, other.id, [post], captured_at=NOW, valence=VALENCE)

    owner = await session.execute(
        select(Post.channel_id).join(PostMetric, PostMetric.post_id == Post.id)
    )
    assert owner.scalars().all() == [other.id]
    assert channel.id != other.id
