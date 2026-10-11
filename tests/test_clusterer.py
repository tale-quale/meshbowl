"""Clustering, step 1: signals, the sample of round 1, `cluster label` and the gold file.

Three kinds of test. The first kind gives rows to the functions that compute and needs no
database: that is where the rules of a signal and of a stratum live. The second kind runs
the label session with its input and output replaced. The third kind stores a few posts
with vectors made by hand and runs the sample and the two commands over them.

No test loads a model and no test calls one: this part of clustering asks no model at all.
A vector here is a point on one or two axes of the space, so each test chooses its
similarities.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import meshbowl.pipeline.clusterer as clusterer_module
from meshbowl.cli import build_parser, cmd_cluster_label, cmd_cluster_sample
from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.base import Base
from meshbowl.db.models import Channel, ChannelAlias, News, Post
from meshbowl.pipeline.canonicalizer import content_sha256
from meshbowl.pipeline.clusterer import (
    ANSWERS,
    LABELS,
    ROUND1_QUOTAS,
    ClusteringConfig,
    ClusterItem,
    ClusterPost,
    GoldFileInvalid,
    LinkKey,
    Pair,
    SampleExists,
    Signal,
    append_gold,
    band_name,
    band_of,
    clean_link,
    corpus_pairs,
    cosine_matrix,
    counted_links,
    draw_round1,
    find_pairs,
    find_signals,
    gold_path,
    label_order,
    label_pairs,
    labelled_pairs,
    last_answers,
    link_key,
    points_to_telegram,
    read_corpus,
    read_gold,
    read_samples,
    render_pair,
    round1_stratum,
    sample_line,
    sample_order,
    sample_path,
    sample_round1,
    write_sample,
)
from meshbowl.pipeline.embedder import EmbedderConfig

SETTINGS = ClusteringConfig(
    max_gap_days=10,
    auto_gap_hours=72,
    link_max_posts_per_channel=2,
    max_unanswered_share=0.02,
    t_high=None,
    t_low=None,
    measured_on=None,
    arbiter_stage=None,
    sample_floor=0.55,
)

T0 = datetime(2026, 9, 20, 12, 0, tzinfo=UTC)
NOW = datetime(2026, 10, 11, 9, 14, 2, tzinfo=UTC)

#: Channel ids of the tests without a database, and every name each answers to.
ALPHA, BETA, GAMMA = 1, 2, 3
NAMES: dict[int, tuple[str, ...]] = {
    ALPHA: ("alpha", "alfa"),
    BETA: ("beta",),
    GAMMA: ("gamma",),
}

PAPER = "https://arxiv.org/abs/2609.01234"
REPO = "https://github.com/acme/rocket"
PAGE = "https://example.com/news/42"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def post(
    post_id: int,
    channel_id: int = ALPHA,
    *,
    hours: float = 0.0,
    links: Sequence[str] = (),
    forward: tuple[str | None, int | None] | None = None,
    msg_id: int | None = None,
) -> ClusterPost:
    channel = NAMES[channel_id][0]
    number = post_id if msg_id is None else msg_id
    return ClusterPost(
        id=post_id,
        channel_id=channel_id,
        channel=channel,
        msg_id=number,
        url=f"https://t.me/{channel}/{number}",
        published_at=T0 + timedelta(hours=hours),
        links=tuple(links),
        is_forward=forward is not None,
        fwd_from_username=forward[0] if forward else None,
        fwd_from_msg_id=forward[1] if forward else None,
    )


def signals_of(
    posts: Sequence[ClusterPost], item_counts: Mapping[int, int] | None = None
) -> dict[tuple[int, int], Signal]:
    """The signals of the posts, each with one item unless the test says otherwise."""
    counts = {entry.id: 1 for entry in posts} | dict(item_counts or {})
    return find_signals(posts, counts, NAMES, SETTINGS)


# ------------------------------------------------------------------------------ config


def test_the_committed_config_holds_the_settings_of_the_design() -> None:
    config = ClusteringConfig.load()

    assert config == SETTINGS
    assert config.max_gap == timedelta(days=10)
    assert config.auto_gap == timedelta(hours=72)


def test_the_four_values_of_the_owner_are_read_when_they_are_set(tmp_path: Path) -> None:
    path = tmp_path / "clustering.yaml"
    path.write_text(
        "max_gap_days: 7\nauto_gap_hours: 48\nlink_max_posts_per_channel: 3\n"
        "max_unanswered_share: 0.05\nt_high: 0.9\nt_low: 0.65\n"
        "measured_on: some/model@abc\narbiter_stage: dedup_arbiter\nsample:\n  floor: 0.6\n",
        encoding="utf-8",
    )

    config = ClusteringConfig.load(path)

    assert (config.t_high, config.t_low) == (0.9, 0.65)
    assert (config.measured_on, config.arbiter_stage) == ("some/model@abc", "dedup_arbiter")
    assert (config.max_gap_days, config.sample_floor) == (7, 0.6)


@pytest.mark.parametrize("missing", ["max_gap_days", "t_high", "arbiter_stage", "sample"])
def test_a_config_that_lacks_a_setting_fails_at_load(tmp_path: Path, missing: str) -> None:
    lines = {
        "max_gap_days": "max_gap_days: 10",
        "auto_gap_hours": "auto_gap_hours: 72",
        "link_max_posts_per_channel": "link_max_posts_per_channel: 2",
        "max_unanswered_share": "max_unanswered_share: 0.02",
        "t_high": "t_high: null",
        "t_low": "t_low: null",
        "measured_on": "measured_on: null",
        "arbiter_stage": "arbiter_stage: null",
        "sample": "sample:\n  floor: 0.55",
    }
    del lines[missing]
    path = tmp_path / "clustering.yaml"
    path.write_text("\n".join(lines.values()) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match=r"configs/clustering\.yaml lacks a setting"):
        ClusteringConfig.load(path)


# ------------------------------------------------------------------------------- links


@pytest.mark.parametrize(
    ("link", "cleaned"),
    [
        ("HTTPS://Example.COM/News/42", "https://example.com/News/42"),
        ("http://example.com/news/42", "https://example.com/news/42"),
        ("https://www.example.com/news/42", "https://example.com/news/42"),
        ("https://example.com/news/42#comments", "https://example.com/news/42"),
        (
            "https://example.com/news/42?utm_source=tg&id=7&utm_medium=post",
            "https://example.com/news/42?id=7",
        ),
        ("https://example.com/news/42?utm_source=tg", "https://example.com/news/42"),
        ("https://example.com/news/42/", "https://example.com/news/42"),
        ("https://example.com/", "https://example.com"),
        ("  https://example.com/news/42  ", "https://example.com/news/42"),
        # Everything at once.
        ("HTTP://WWW.Example.com/news/42/?utm_campaign=x#top", "https://example.com/news/42"),
        # What is left alone: the case of the path, and a parameter of another name.
        ("https://example.com/A?UTM=1&b=2", "https://example.com/A?UTM=1&b=2"),
        ("https://example.com:8443/a", "https://example.com:8443/a"),
    ],
)
def test_a_link_is_cleaned_as_the_design_says(link: str, cleaned: str) -> None:
    assert clean_link(link) == cleaned


@pytest.mark.parametrize(
    "link",
    [
        "https://arxiv.org/abs/2609.01234",
        "https://arxiv.org/pdf/2609.01234",
        "https://arxiv.org/abs/2609.01234v2",
        "https://arxiv.org/pdf/2609.01234v3.pdf",
        "http://www.arxiv.org/abs/2609.01234/",
    ],
)
def test_the_two_forms_of_an_arxiv_link_and_every_version_are_one_paper(link: str) -> None:
    assert link_key(link) == LinkKey("arxiv", "2609.01234")


@pytest.mark.parametrize(
    "link",
    [
        "https://github.com/acme/rocket",
        "https://github.com/Acme/Rocket/",
        "https://github.com/acme/rocket/releases/tag/v2",
        "https://github.com/acme/rocket.git",
        "http://www.github.com/acme/rocket?tab=readme-ov-file#install",
    ],
)
def test_every_link_into_a_repository_is_that_repository_in_lower_case(link: str) -> None:
    assert link_key(link) == LinkKey("github", "acme/rocket")


def test_a_github_link_with_no_repository_is_cleaned_as_any_other_link() -> None:
    assert link_key("https://github.com/Acme/") == LinkKey("exact_link", "https://github.com/Acme")
    assert link_key("https://github.com") == LinkKey("exact_link", "https://github.com")
    # Another host of GitHub names no repository of github.com.
    assert link_key("https://gist.github.com/acme/abc").kind == "exact_link"


def test_an_arxiv_link_that_names_no_paper_is_cleaned_as_any_other_link() -> None:
    assert link_key("https://arxiv.org/list/cs.AI/recent") == LinkKey(
        "exact_link", "https://arxiv.org/list/cs.AI/recent"
    )


def test_any_other_link_is_keyed_by_its_cleaned_form() -> None:
    assert link_key("http://www.example.com/news/42/?utm_source=tg") == LinkKey("exact_link", PAGE)


@pytest.mark.parametrize(
    ("link", "telegram"),
    [
        ("https://t.me/kod_ru/27650", True),
        ("https://telegram.me/kod_ru", True),
        ("http://www.T.me/s/kod_ru", True),
        # A hashtag as the parser stores it: relative to the page of the channel on t.me.
        ("?q=%23chatgpt", True),
        ("https://example.com/t.me", False),
        ("https://me.example.com/x", False),
        ("mailto:press@example.com", False),
    ],
)
def test_a_link_to_telegram_is_told_from_any_other(link: str, telegram: bool) -> None:
    assert points_to_telegram(link) is telegram


# ----------------------------------------------------------------------------- signals


@pytest.mark.parametrize(
    ("first", "second", "kind"),
    [
        (PAPER, "https://arxiv.org/pdf/2609.01234v2", "arxiv"),
        (REPO, "https://github.com/Acme/Rocket/issues/7", "github"),
        (PAGE, "http://www.example.com/news/42/?utm_source=tg#top", "exact_link"),
    ],
)
def test_two_posts_that_share_a_link_carry_the_signal_of_its_kind(
    first: str, second: str, kind: str
) -> None:
    posts = [post(1, ALPHA, links=[first]), post(2, BETA, hours=5, links=[second])]

    assert signals_of(posts) == {(1, 2): Signal(link=kind)}


def test_the_first_kind_that_fits_names_the_signal() -> None:
    both = [post(1, ALPHA, links=[PAGE, REPO, PAPER]), post(2, BETA, links=[PAPER, PAGE, REPO])]
    no_paper = [post(1, ALPHA, links=[PAGE, REPO]), post(2, BETA, links=[PAGE, REPO, PAPER])]

    assert signals_of(both) == {(1, 2): Signal(link="arxiv")}
    assert signals_of(no_paper) == {(1, 2): Signal(link="github")}


def test_two_posts_with_different_links_carry_no_signal() -> None:
    posts = [
        post(1, ALPHA, links=["https://github.com/acme/rocket"]),
        post(2, BETA, links=["https://github.com/acme/other", "https://example.com/news/43"]),
    ]

    assert signals_of(posts) == {}


def test_a_link_to_telegram_does_not_count() -> None:
    link = "https://t.me/somebody/100"
    posts = [post(1, ALPHA, links=[link]), post(2, BETA, links=[link])]

    assert signals_of(posts) == {}
    assert counted_links(posts, NAMES, SETTINGS) == {1: frozenset(), 2: frozenset()}


def test_a_hashtag_two_channels_use_is_no_shared_link() -> None:
    posts = [post(1, ALPHA, links=["?q=%23chatgpt"]), post(2, BETA, links=["?q=%23chatgpt"])]

    assert signals_of(posts) == {}


def test_a_promotion_link_does_not_count_for_the_channel_it_promotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Every promotion link is a Telegram link, so the first rule hides the second. With
    # the first rule off, the channel's own link, under its alias too, is still dropped,
    # and the same link counts for another channel.
    monkeypatch.setattr(clusterer_module, "points_to_telegram", lambda link: False)
    own = "https://t.me/alfa"
    posts = [post(1, ALPHA, links=[own]), post(2, BETA, links=[own]), post(3, GAMMA, links=[own])]

    counted = counted_links(posts, NAMES, SETTINGS)

    assert counted[1] == frozenset()
    assert counted[2] == counted[3] == frozenset({LinkKey("exact_link", own)})
    assert signals_of(posts) == {(2, 3): Signal(link="exact_link")}


def test_a_footer_link_does_not_count_for_its_channel_and_counts_for_another() -> None:
    posts = [
        post(1, ALPHA, hours=0, links=[PAGE]),
        post(2, ALPHA, hours=24, links=[PAGE]),
        post(3, ALPHA, hours=48, links=[PAGE]),
        post(4, BETA, hours=30, links=[PAGE]),
        post(5, GAMMA, hours=31, links=[PAGE]),
    ]

    # Three posts of one channel carry it: a footer there. The two other channels have it
    # once each, and it ties their posts.
    assert signals_of(posts) == {(4, 5): Signal(link="exact_link")}


def test_a_link_on_as_many_posts_of_a_channel_as_the_setting_allows_still_counts() -> None:
    posts = [
        post(1, ALPHA, hours=0, links=[PAGE]),
        post(2, ALPHA, hours=24, links=[PAGE]),
        post(3, BETA, hours=30, links=[PAGE]),
    ]

    assert set(signals_of(posts)) == {(1, 2), (1, 3), (2, 3)}


def test_a_footer_is_counted_inside_the_gap_around_each_post() -> None:
    day = 24
    posts = [
        post(1, ALPHA, hours=0, links=[PAGE]),
        post(2, ALPHA, hours=6 * day, links=[PAGE]),
        post(3, ALPHA, hours=12 * day, links=[PAGE]),
        post(4, BETA, hours=11 * day, links=[PAGE]),
    ]

    counted = counted_links(posts, NAMES, SETTINGS)

    # The middle post sees all three inside 10 days. Each outer post sees two.
    assert counted[2] == frozenset()
    assert counted[1] == counted[3] == frozenset({LinkKey("exact_link", PAGE)})
    # Post 1 is over 10 days from posts 3 and 4, so only one pair is left.
    assert signals_of(posts) == {(3, 4): Signal(link="exact_link")}


def test_a_post_with_no_item_still_counts_towards_a_footer() -> None:
    posts = [
        post(1, ALPHA, hours=0, links=[PAGE]),
        post(2, ALPHA, hours=1, links=[PAGE]),
        post(3, ALPHA, hours=2, links=[PAGE]),
        post(4, BETA, hours=3, links=[PAGE]),
    ]

    assert signals_of(posts, {2: 0, 3: 0}) == {}


@pytest.mark.parametrize("items", [0, 2, 5])
def test_a_post_with_another_number_of_items_than_one_gives_no_signal(items: int) -> None:
    linked = [post(1, ALPHA, links=[PAGE]), post(2, BETA, links=[PAGE])]
    forwarded = [post(1, ALPHA, msg_id=50), post(2, BETA, forward=("alpha", 50))]

    assert signals_of(linked, {2: items}) == {}
    assert signals_of(forwarded, {1: items}) == {}


def test_a_forward_and_its_stored_origin_carry_the_signal() -> None:
    posts = [post(1, ALPHA, msg_id=50), post(2, BETA, hours=3, forward=("alpha", 50))]

    assert signals_of(posts) == {(1, 2): Signal(forward=True)}


def test_the_origin_channel_is_found_through_an_alias_in_any_case() -> None:
    posts = [post(1, ALPHA, msg_id=50), post(2, BETA, hours=3, forward=("Alfa", 50))]

    assert signals_of(posts) == {(1, 2): Signal(forward=True)}


def test_two_forwards_of_one_message_carry_the_signal() -> None:
    unknown = [post(1, ALPHA, forward=("Elsewhere", 7)), post(2, BETA, forward=("elsewhere", 7))]
    # Two names of one stored channel are one origin, with or without its post stored.
    aliased = [post(1, BETA, forward=("alpha", 7)), post(2, GAMMA, forward=("alfa", 7))]

    assert signals_of(unknown) == {(1, 2): Signal(forward=True)}
    assert signals_of(aliased) == {(1, 2): Signal(forward=True)}


def test_the_origin_and_two_forwards_of_it_are_three_pairs() -> None:
    posts = [
        post(1, ALPHA, msg_id=50),
        post(2, BETA, hours=1, forward=("alpha", 50)),
        post(3, GAMMA, hours=2, forward=("alfa", 50)),
    ]

    assert set(signals_of(posts)) == {(1, 2), (1, 3), (2, 3)}


def test_forwards_of_another_message_or_with_no_message_id_carry_no_signal() -> None:
    other_message = [
        post(1, ALPHA, forward=("elsewhere", 7)),
        post(2, BETA, forward=("elsewhere", 8)),
    ]
    other_channel = [
        post(1, ALPHA, forward=("elsewhere", 7)),
        post(2, BETA, forward=("another", 7)),
    ]
    no_id = [
        post(1, ALPHA, forward=("elsewhere", None)),
        post(2, BETA, forward=("elsewhere", None)),
    ]
    no_name = [post(1, ALPHA, forward=(None, None)), post(2, BETA, forward=(None, None))]

    for posts in (other_message, other_channel, no_id, no_name):
        assert signals_of(posts) == {}


def test_two_posts_over_the_largest_gap_apart_carry_no_signal() -> None:
    edge = 10 * 24
    linked_at_the_edge = [post(1, ALPHA, links=[PAGE]), post(2, BETA, hours=edge, links=[PAGE])]
    linked_over_it = [post(1, ALPHA, links=[PAGE]), post(2, BETA, hours=edge + 1, links=[PAGE])]
    forward_over_it = [
        post(1, ALPHA, msg_id=50),
        post(2, BETA, hours=edge + 1, forward=("alpha", 50)),
    ]

    assert set(signals_of(linked_at_the_edge)) == {(1, 2)}
    assert signals_of(linked_over_it) == {}
    assert signals_of(forward_over_it) == {}


def test_a_pair_keeps_both_facts_and_a_forward_comes_first_as_the_reason() -> None:
    posts = [
        post(1, ALPHA, msg_id=50, links=[REPO]),
        post(2, BETA, hours=3, forward=("alpha", 50), links=[REPO]),
    ]

    signal = signals_of(posts)[(1, 2)]

    assert signal == Signal(forward=True, link="github")
    assert signal.reason == "forward"
    assert Signal(link="arxiv").reason == "arxiv"
    assert Signal().reason is None


# ------------------------------------------------------------------------------- pairs


def point(parts: Mapping[int, float]) -> list[float]:
    """A unit vector with the given weights on the given axes."""
    numbers = [0.0] * EMBEDDING_DIM
    for axis, weight in parts.items():
        numbers[axis] = weight
    norm = math.sqrt(sum(number * number for number in numbers))
    return [number / norm for number in numbers]


def twins(base: int, similarity: float) -> tuple[list[float], list[float]]:
    """Two vectors at ``similarity`` to each other, and at 0 to every other base.

    A base takes two axes, so two bases must be at least two apart.
    """
    return (
        point({base: 1.0}),
        point({base: similarity, base + 1: math.sqrt(1.0 - similarity * similarity)}),
    )


def item(item_id: int, post_id: int, *, idx: int = 0, text: str | None = None) -> ClusterItem:
    sentence = text or f"Событие номер {item_id} произошло."
    return ClusterItem(
        id=item_id,
        post_id=post_id,
        idx=idx,
        content_sha256=sha(f"{sentence}|{post_id}"),
        sentence=sentence,
    )


def pairs_of(
    items: Sequence[ClusterItem],
    vectors: Sequence[Sequence[float]],
    posts: Sequence[ClusterPost],
    *,
    item_counts: Mapping[int, int] | None = None,
    floor: float = 0.55,
) -> list[Pair]:
    counts: dict[int, int] = {}
    for entry in items:
        counts[entry.post_id] = counts.get(entry.post_id, 0) + 1
    signals = find_signals(posts, counts | dict(item_counts or {}), NAMES, SETTINGS)
    return find_pairs(
        items,
        cosine_matrix(np.asarray(vectors, dtype=np.float64)),
        {entry.id: entry for entry in posts},
        signals,
        SETTINGS,
        floor=floor,
    )


def test_two_items_of_two_posts_at_the_floor_or_more_are_a_pair() -> None:
    near, far = twins(0, 0.8), twins(2, 0.4)
    posts = [post(1, ALPHA), post(2, BETA, hours=5), post(3, ALPHA), post(4, GAMMA)]
    items = [item(1, 1), item(2, 2), item(3, 3), item(4, 4)]

    pairs = pairs_of(items, [*near, *far], posts)

    assert len(pairs) == 1
    (pair,) = pairs
    assert {pair.a.id, pair.b.id} == {1, 2}
    assert pair.similarity == pytest.approx(0.8)
    assert pair.one_channel is False
    assert pair.gap == timedelta(hours=5)
    assert pair.signal == Signal()


def test_the_first_item_of_a_pair_has_the_smaller_content_hash() -> None:
    posts = [post(number, ALPHA if number % 2 else BETA) for number in range(1, 9)]
    items = [item(number, number) for number in range(1, 9)]
    vectors = [vector for base in range(0, 8, 2) for vector in twins(base, 0.9)]

    pairs = pairs_of(items, vectors, posts)

    assert len(pairs) == 4
    for pair in pairs:
        assert pair.a.content_sha256 < pair.b.content_sha256
        assert pair.key == (pair.a.content_sha256, pair.b.content_sha256)
    assert [pair.key for pair in pairs] == sorted(pair.key for pair in pairs)


def test_two_items_of_one_post_are_no_pair() -> None:
    posts = [post(1, ALPHA)]
    items = [item(1, 1, idx=0), item(2, 1, idx=1)]

    assert pairs_of(items, list(twins(0, 0.99)), posts) == []


def test_two_items_over_the_largest_gap_apart_are_no_pair() -> None:
    edge = 10 * 24
    items = [item(1, 1), item(2, 2)]
    vectors = list(twins(0, 0.99))

    at_the_edge = pairs_of(items, vectors, [post(1, ALPHA), post(2, BETA, hours=edge)])
    over_it = pairs_of(items, vectors, [post(1, ALPHA), post(2, BETA, hours=edge + 0.01)])

    assert len(at_the_edge) == 1
    assert over_it == []


def test_two_posts_of_one_channel_are_a_pair_of_one_channel() -> None:
    posts = [post(1, ALPHA), post(2, ALPHA, hours=84)]

    (pair,) = pairs_of([item(1, 1), item(2, 2)], list(twins(0, 0.94)), posts)

    assert pair.one_channel is True
    assert pair.gap == timedelta(hours=84)


def test_a_pair_with_a_signal_is_found_at_any_similarity() -> None:
    posts = [
        post(1, ALPHA, links=[PAGE]),
        post(2, BETA, links=[PAGE]),
        post(3, ALPHA, msg_id=50),
        post(4, GAMMA, forward=("alpha", 50)),
        post(5, ALPHA),
        post(6, BETA),
    ]
    items = [item(number, number) for number in range(1, 7)]
    vectors = [*twins(0, 0.44), *twins(2, -0.1), *twins(4, 0.44)]

    pairs = pairs_of(items, vectors, posts)

    found = {frozenset((pair.a.id, pair.b.id)): pair for pair in pairs}
    assert set(found) == {frozenset((1, 2)), frozenset((3, 4))}
    assert found[frozenset((1, 2))].signal == Signal(link="exact_link")
    assert found[frozenset((1, 2))].similarity == pytest.approx(0.44)
    assert found[frozenset((3, 4))].signal == Signal(forward=True)


def test_items_of_a_post_with_two_items_are_paired_by_their_vectors_and_carry_no_signal() -> None:
    posts = [post(1, ALPHA, links=[PAGE]), post(2, BETA, links=[PAGE])]
    items = [item(1, 1, idx=0), item(2, 1, idx=1), item(3, 2)]
    left, right = twins(0, 0.8)

    pairs = pairs_of(items, [left, point({5: 1.0}), right], posts)

    assert [(pair.similarity, pair.signal) for pair in pairs] == [(pytest.approx(0.8), Signal())]


def test_the_order_of_the_rows_does_not_change_the_pairs() -> None:
    posts = [post(number, 1 + number % 3, hours=number) for number in range(1, 13)]
    items = [item(number, number) for number in range(1, 13)]
    vectors = [vector for base in range(0, 12, 2) for vector in twins(base, 0.6 + base / 40)]
    rows = list(zip(items, vectors, strict=True))
    random.Random(7).shuffle(rows)

    straight = pairs_of(items, vectors, posts)
    shuffled = pairs_of([row[0] for row in rows], [row[1] for row in rows], posts[::-1])

    assert len(straight) == 6
    assert [(pair.key, pair.a, pair.b) for pair in shuffled] == [
        (pair.key, pair.a, pair.b) for pair in straight
    ]
    assert [pair.similarity for pair in shuffled] == pytest.approx(
        [pair.similarity for pair in straight]
    )


def test_the_similarity_of_two_rows_does_not_depend_on_their_length() -> None:
    matrix = cosine_matrix(np.array([[3.0, 0.0], [1.0, 1.0], [0.0, 0.0]]))

    assert matrix[0, 1] == pytest.approx(math.sqrt(0.5))
    assert matrix[0, 0] == pytest.approx(1.0)
    # A row of zeros is near nothing.
    assert matrix[2].tolist() == [0.0, 0.0, 0.0]
    assert cosine_matrix(np.zeros((0, 4))).shape == (0, 0)


# ---------------------------------------------------------------------------- sampling


def made_pair(
    similarity: float,
    *,
    one_channel: bool = False,
    link: str | None = None,
    forward: bool = False,
    name: str = "pair",
) -> Pair:
    """A pair with the similarity given by hand, for the rules that read nothing else."""
    first, second = sorted((sha(f"{name}/1"), sha(f"{name}/2")))
    return Pair(
        a=ClusterItem(id=1, post_id=1, idx=0, content_sha256=first, sentence="Первое."),
        b=ClusterItem(id=2, post_id=2, idx=0, content_sha256=second, sentence="Второе."),
        similarity=similarity,
        one_channel=one_channel,
        gap=timedelta(hours=1),
        signal=Signal(forward=forward, link=link),
    )


@pytest.mark.parametrize(
    ("similarity", "edge"),
    [
        (0.55, 0.55),
        (0.5999999, 0.55),
        (0.60, 0.60),
        (0.8499999, 0.80),
        # A band holds its lower edge and not its upper one.
        (0.85, 0.85),
        (0.85 + 1e-12, 0.85),
        (0.95, 0.95),
        (0.9999, 0.95),
        # The top band holds 1.00, and a rounding step above it.
        (1.0, 0.95),
        (1.0000001, 0.95),
        (0.45, 0.45),
        (0.0, 0.0),
        (-0.01, -0.05),
        (-1.0, -1.0),
    ],
)
def test_a_band_holds_its_lower_edge_and_the_top_band_holds_one(
    similarity: float, edge: float
) -> None:
    assert band_of(similarity) == edge


def test_a_band_is_named_by_its_lower_edge() -> None:
    assert [band_name(edge) for edge in (0.55, 0.6, 0.95)] == [
        "band_0.55",
        "band_0.60",
        "band_0.95",
    ]
    assert [name for name, _quota in ROUND1_QUOTAS[2:]] == [
        band_name(0.55 + 0.05 * step) for step in range(9)
    ]


def test_round_1_asks_for_120_pairs() -> None:
    assert sum(quota for _name, quota in ROUND1_QUOTAS) == 120
    assert dict(ROUND1_QUOTAS)["link"] == dict(ROUND1_QUOTAS)["same_channel"] == 10


@pytest.mark.parametrize(
    ("pair", "stratum"),
    [
        # A linked pair of two channels under 0.70, also under 0.55.
        (made_pair(0.62, link="exact_link"), "link"),
        (made_pair(0.31, link="github"), "link"),
        (made_pair(0.6999, link="arxiv"), "link"),
        # From 0.70 a linked pair is in its band like any other.
        (made_pair(0.70, link="exact_link"), "band_0.70"),
        (made_pair(0.91, link="exact_link"), "band_0.90"),
        # One channel: from 0.70, with or without a link.
        (made_pair(0.70, one_channel=True), "same_channel"),
        (made_pair(0.97, one_channel=True, link="exact_link"), "same_channel"),
        (made_pair(0.69, one_channel=True), None),
        (made_pair(0.62, one_channel=True, link="exact_link"), None),
        # Two channels and no link: the band, from the floor.
        (made_pair(0.55), "band_0.55"),
        (made_pair(0.62), "band_0.60"),
        (made_pair(0.85), "band_0.85"),
        (made_pair(1.0), "band_0.95"),
        (made_pair(0.5499), None),
        # A forward is not a link signal.
        (made_pair(0.62, forward=True), "band_0.60"),
        (made_pair(0.40, forward=True), None),
    ],
)
def test_a_pair_is_in_the_first_stratum_that_fits(pair: Pair, stratum: str | None) -> None:
    assert round1_stratum(pair, 0.55) == stratum


def crowd(count: int = 600, seed: int = 3) -> list[Pair]:
    """Pairs of every kind, spread over every similarity from 0.30 to 1.00."""
    rng = random.Random(seed)
    return [
        made_pair(
            rng.uniform(0.30, 1.0),
            one_channel=rng.random() < 0.2,
            link=rng.choice([None, None, "exact_link", "github"]),
            name=f"crowd-{seed}-{number}",
        )
        for number in range(count)
    ]


def test_a_full_sample_takes_the_number_of_each_stratum() -> None:
    drawn = draw_round1(crowd(3000), 0.55)

    assert [(stratum.stratum, stratum.quota) for stratum in drawn] == list(ROUND1_QUOTAS)
    assert [len(stratum.taken) for stratum in drawn] == [quota for _name, quota in ROUND1_QUOTAS]
    assert sum(len(stratum.taken) for stratum in drawn) == 120
    for stratum in drawn:
        assert stratum.exist > stratum.quota
        assert all(round1_stratum(pair, 0.55) == stratum.stratum for pair in stratum.taken)


def test_a_band_under_070_holds_no_linked_pair() -> None:
    drawn = {stratum.stratum: stratum for stratum in draw_round1(crowd(3000), 0.55)}

    for name in ("band_0.55", "band_0.60", "band_0.65"):
        assert all(pair.signal.link is None for pair in drawn[name].taken)
    # A band at 0.70 or more holds linked pairs too.
    assert any(pair.signal.link for pair in drawn["band_0.70"].taken)
    assert all(pair.signal.link and pair.similarity < 0.70 for pair in drawn["link"].taken)
    assert all(pair.one_channel and pair.similarity >= 0.70 for pair in drawn["same_channel"].taken)


def test_inside_a_stratum_the_first_pairs_by_the_sha256_are_taken() -> None:
    pairs = crowd(3000)
    drawn = {stratum.stratum: stratum for stratum in draw_round1(pairs, 0.55)}

    band = [pair for pair in pairs if round1_stratum(pair, 0.55) == "band_0.80"]
    expected = sorted(band, key=lambda pair: sample_order("round1", pair.key))[:16]

    assert list(drawn["band_0.80"].taken) == expected
    assert drawn["band_0.80"].exist == len(band)


def test_the_order_inside_a_stratum_is_made_of_the_round_name_and_the_two_hashes() -> None:
    key = (sha("one"), sha("two"))

    assert sample_order("round1", key) == sha(f"round1|{key[0]}|{key[1]}")
    assert sample_order("round1", key) != sample_order("round2", key)


def test_the_same_input_gives_the_same_sample_in_any_order_of_the_rows() -> None:
    pairs = crowd(3000)
    shuffled = pairs[:]
    random.Random(11).shuffle(shuffled)

    assert draw_round1(pairs, 0.55) == draw_round1(pairs, 0.55)
    assert draw_round1(shuffled, 0.55) == draw_round1(pairs, 0.55)


def test_a_short_stratum_gives_all_it_has() -> None:
    pairs = [
        *(made_pair(0.96, name=f"top-{number}") for number in range(3)),
        *(made_pair(0.81, name=f"mid-{number}") for number in range(40)),
    ]

    drawn = {stratum.stratum: stratum for stratum in draw_round1(pairs, 0.55)}

    assert (drawn["band_0.95"].exist, len(drawn["band_0.95"].taken)) == (3, 3)
    assert (drawn["band_0.80"].exist, len(drawn["band_0.80"].taken)) == (40, 16)
    assert (drawn["link"].exist, drawn["link"].taken) == (0, ())


def test_a_higher_floor_leaves_the_bands_under_it_empty() -> None:
    drawn = {stratum.stratum: stratum for stratum in draw_round1(crowd(3000), 0.65)}

    assert drawn["band_0.55"].exist == drawn["band_0.60"].exist == 0
    assert drawn["band_0.65"].exist > 0


# ---------------------------------------------------------------------- the sample file


def test_a_sample_line_holds_the_fields_of_the_design_in_their_order() -> None:
    posts = {1: post(1, ALPHA, msg_id=27650, hours=2.0833334), 2: post(2, BETA, msg_id=36810)}
    first = ClusterItem(id=7, post_id=1, idx=2, content_sha256=sha("b"), sentence="Вышла модель.")
    second = ClusterItem(id=9, post_id=2, idx=0, content_sha256=sha("a"), sentence="Модель вышла.")
    a, b = sorted((first, second), key=lambda entry: entry.content_sha256)
    pair = Pair(a=a, b=b, similarity=0.831249, one_channel=False, gap=timedelta(hours=2))

    line = sample_line(
        pair, posts, round_number=1, stratum="band_0.80", embedding_model="some/model@abc"
    )

    assert list(line) == [
        "a",
        "b",
        "round",
        "stratum",
        "similarity",
        "embedding_model",
        "a_channel",
        "a_published_at",
        "a_url",
        "a_idx",
        "a_sentence",
        "b_channel",
        "b_published_at",
        "b_url",
        "b_idx",
        "b_sentence",
    ]
    assert line["a"] < line["b"]
    assert (line["round"], line["stratum"], line["similarity"]) == (1, "band_0.80", 0.8312)
    assert line["embedding_model"] == "some/model@abc"
    by_hash = {line["a"]: "a", line["b"]: "b"}
    side = by_hash[sha("b")]
    assert line[f"{side}_channel"] == "alpha"
    assert line[f"{side}_published_at"] == "2026-09-20T14:05:00Z"
    assert line[f"{side}_url"] == "https://t.me/alpha/27650"
    assert line[f"{side}_idx"] == 2
    assert line[f"{side}_sentence"] == "Вышла модель."
    assert "label" not in line
    assert "labelled_at" not in line


def sample(number: int, **changes: Any) -> dict[str, Any]:
    """One line of a sample file, with a similarity and a stratum that are easy to spot."""
    a, b = sorted((sha(f"sample-{number}/1"), sha(f"sample-{number}/2")))
    line = {
        "a": a,
        "b": b,
        "round": 1,
        "stratum": "band_0.80",
        "similarity": 0.8312,
        "embedding_model": "some/model@abc",
        "a_channel": "kod_ru",
        "a_published_at": "2026-09-22T14:05:00Z",
        "a_url": f"https://t.me/kod_ru/{27650 + number}",
        "a_idx": 0,
        "a_sentence": f"Компания выпустила модель номер {number}.",
        "b_channel": "exploitex",
        "b_published_at": "2026-09-22T15:10:00Z",
        "b_url": f"https://t.me/exploitex/{36810 + number}",
        "b_idx": 1,
        "b_sentence": f"Вышла модель номер {number}.",
    }
    return line | changes


def ordered(lines: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """The lines in the order `cluster label` shows them."""
    return sorted(lines, key=lambda line: label_order((line["a"], line["b"])))


def test_a_sample_file_is_written_once_and_never_overwritten(tmp_path: Path) -> None:
    path = sample_path(1, tmp_path / "gold")
    write_sample(path, [sample(1), sample(2)])
    before = path.read_bytes()

    with pytest.raises(SampleExists, match="never overwritten"):
        write_sample(path, [sample(3)])

    assert path.read_bytes() == before
    assert path.name == "pairs_round1.sample.jsonl"
    assert read_samples(tmp_path / "gold") == [sample(1), sample(2)]
    # One JSON object per line, Russian as written, and no carriage return.
    assert before.count(b"\n") == 2
    assert b"\r" not in before
    assert "Компания".encode() in before


def test_the_pairs_of_every_sample_file_are_read(tmp_path: Path) -> None:
    write_sample(sample_path(1, tmp_path), [sample(1), sample(2), sample(3)])
    write_sample(sample_path(2, tmp_path), [sample(4, round=2), sample(5, round=2)])
    gold_path(tmp_path).write_text("", encoding="utf-8")

    lines = read_samples(tmp_path)

    assert [line["round"] for line in lines] == [1, 1, 1, 2, 2]
    assert read_samples(tmp_path / "nothing here") == []


# ---------------------------------------------------------------------- the gold file


def answer(line: Mapping[str, Any], label: str, at: str = "2026-10-11T09:14:02Z") -> dict[str, Any]:
    return {
        "a": line["a"],
        "b": line["b"],
        "label": label,
        **{name: value for name, value in line.items() if name not in ("a", "b")},
        "labelled_at": at,
    }


def test_the_gold_file_is_read_in_the_order_it_was_written(tmp_path: Path) -> None:
    path = gold_path(tmp_path / "gold")
    assert read_gold(path) == []

    append_gold(path, answer(sample(1), "same"))
    append_gold(path, answer(sample(2), "story"))

    assert [line["label"] for line in read_gold(path)] == ["same", "story"]
    assert b"\r" not in path.read_bytes()


def test_the_last_line_of_a_pair_wins() -> None:
    first, second = sample(1), sample(2)
    gold = [answer(first, "same"), answer(second, "unsure"), answer(first, "different")]

    answers = last_answers(gold)

    assert answers[(first["a"], first["b"])]["label"] == "different"
    assert answers[(second["a"], second["b"])]["label"] == "unsure"
    assert len(answers) == 2


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("not json", "not JSON"),
        ("[1, 2]", "not a JSON object"),
        ('{"a": "1", "label": "same"}', "`a` and `b` must be two content hashes"),
        ('{"a": "2", "b": "1", "label": "same"}', "`a` must be the smaller of the two hashes"),
        ('{"a": "1", "b": "2", "label": "yes"}', "`label` must be one of"),
        ('{"a": "1", "b": "2"}', "`label` must be one of"),
    ],
)
def test_a_line_of_the_gold_file_that_cannot_be_read_is_named(
    tmp_path: Path, text: str, reason: str
) -> None:
    path = gold_path(tmp_path)
    path.write_text(f"{json.dumps(answer(sample(1), 'same'))}\n\n{text}\n", encoding="utf-8")

    with pytest.raises(GoldFileInvalid, match="line 3") as raised:
        read_gold(path)

    assert reason in str(raised.value)
    assert path.name in str(raised.value)


def test_a_label_is_matched_to_the_schema_and_its_similarity_comes_from_the_schema() -> None:
    items = [item(1, 1), item(2, 2), item(3, 3), item(4, 4)]
    similarity = cosine_matrix(np.asarray([*twins(0, 0.8), *twins(2, 0.6)]))
    here, there = sorted((items[0], items[1]), key=lambda entry: entry.content_sha256)
    also, more = sorted((items[2], items[3]), key=lambda entry: entry.content_sha256)
    kept = sample(1, a=here.content_sha256, b=there.content_sha256, similarity=0.1111)
    changed = sample(2, a=also.content_sha256, b=more.content_sha256)
    gone = sample(3)
    half_gone = sample(
        4, a=min(sha("x"), here.content_sha256), b=max(sha("x"), here.content_sha256)
    )
    gold = [
        answer(kept, "same"),
        answer(gone, "different"),
        answer(changed, "story"),
        answer(half_gone, "same"),
        answer(changed, "unsure"),
    ]

    labelled = labelled_pairs(gold, items, similarity)

    # A label whose item is not in the schema is counted and left out.
    assert labelled.gone == 2
    assert [(pair.key, pair.label) for pair in labelled.pairs] == [
        ((kept["a"], kept["b"]), "same"),
        ((changed["a"], changed["b"]), "unsure"),
    ]
    # The line said 0.1111 and 0.8312. The schema says 0.8 and 0.6.
    assert [pair.similarity for pair in labelled.pairs] == pytest.approx([0.8, 0.6])
    assert labelled.pairs[0].line["similarity"] == 0.1111


# -------------------------------------------------------------------- the label session


class Script:
    """Stands for the owner at the keyboard: one answer per question, then a closed input."""

    def __init__(self, answers: Sequence[str], before: Callable[[], None] | None = None) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []
        self._before = before

    def __call__(self, prompt: str) -> str:
        if self._before is not None:
            self._before()
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


def clock() -> datetime:
    return NOW


def session_over(
    lines: Sequence[Mapping[str, Any]], path: Path, answers: Sequence[str]
) -> tuple[clusterer_module.LabelReport, list[str], Script]:
    shown: list[str] = []
    script = Script(answers)
    report = label_pairs(lines, path, ask=script, show=shown.append, now=clock)
    return report, shown, script


def test_a_pair_is_shown_as_the_design_draws_it() -> None:
    assert render_pair(sample(0), 37, 120) == (
        "pair 37 of 120\n"
        "\n"
        "  1  kod_ru · 2026-09-22 14:05 UTC · https://t.me/kod_ru/27650\n"
        "     Компания выпустила модель номер 0.\n"
        "\n"
        "  2  exploitex · 2026-09-22 15:10 UTC · https://t.me/exploitex/36810\n"
        "     Вышла модель номер 0.\n"
        "\n"
        "[y] same happening   [s] same story, another happening   [n] different\n"
        "[u] cannot tell      [b] back one pair                   [q] stop"
    )


def test_the_four_letters_write_the_four_labels() -> None:
    assert ANSWERS == {"y": "same", "s": "story", "n": "different", "u": "unsure"}
    assert set(ANSWERS.values()) == set(LABELS)


def test_each_of_the_four_labels_is_written_at_once(tmp_path: Path) -> None:
    lines = [sample(number) for number in range(4)]
    path = gold_path(tmp_path)
    on_disk: list[int] = []
    script = Script(["y", "s", "n", "u"], before=lambda: on_disk.append(len(read_gold(path))))

    report = label_pairs(lines, path, ask=script, show=lambda text: None, now=clock)

    # Each answer is in the file before the next question is asked.
    assert on_disk == [0, 1, 2, 3]
    gold = read_gold(path)
    assert [line["label"] for line in gold] == ["same", "story", "different", "unsure"]
    assert [(line["a"], line["b"]) for line in gold] == [
        (line["a"], line["b"]) for line in ordered(lines)
    ]
    assert (report.total, report.answered, report.labelled) == (4, 4, 4)


def test_an_answer_is_a_line_of_the_gold_file_with_the_fields_of_the_design(tmp_path: Path) -> None:
    line = sample(1)
    path = gold_path(tmp_path)

    session_over([line], path, ["y"])

    (written,) = read_gold(path)
    assert list(written) == [
        "a",
        "b",
        "label",
        *[name for name in line if name not in ("a", "b")],
        "labelled_at",
    ]
    assert written == answer(line, "same", "2026-10-11T09:14:02Z")
    assert written["a"] < written["b"]


def test_a_wrong_letter_asks_again(tmp_path: Path) -> None:
    lines = [sample(1), sample(2)]
    path = gold_path(tmp_path)

    report, shown, script = session_over(lines, path, ["x", "", "yes", "да", " Y "])

    # Four wrong inputs, one answer, then the input closed on the second pair.
    assert script.prompts == ["> "] * 6
    assert [line["label"] for line in read_gold(path)] == ["same"]
    assert [text.splitlines()[0] for text in shown] == ["pair 1 of 2", "pair 2 of 2"]
    assert (report.answered, report.labelled) == (1, 1)


def test_b_shows_the_pair_before_again_and_its_last_line_wins(tmp_path: Path) -> None:
    lines = [sample(number) for number in range(3)]
    first, second, third = ordered(lines)
    path = gold_path(tmp_path)

    report, shown, _script = session_over(lines, path, ["y", "b", "n", "s", "q"])

    assert [text.splitlines()[0] for text in shown] == [
        "pair 1 of 3",
        "pair 2 of 3",
        "pair 1 of 3",
        "pair 2 of 3",
        "pair 3 of 3",
    ]
    gold = read_gold(path)
    assert [(line["a"], line["label"]) for line in gold] == [
        (first["a"], "same"),
        (first["a"], "different"),
        (second["a"], "story"),
    ]
    answers = last_answers(gold)
    assert answers[(first["a"], first["b"])]["label"] == "different"
    assert (third["a"], third["b"]) not in answers
    assert (report.answered, report.labelled) == (3, 2)


def test_after_two_steps_back_the_session_goes_on_with_the_next_pair_without_a_label(
    tmp_path: Path,
) -> None:
    lines = [sample(number) for number in range(4)]
    path = gold_path(tmp_path)

    report, shown, _script = session_over(lines, path, ["y", "y", "b", "b", "n", "q"])

    # Pair 2 keeps its label, so after the new answer for pair 1 comes pair 3.
    assert [text.splitlines()[0] for text in shown] == [
        "pair 1 of 4",
        "pair 2 of 4",
        "pair 3 of 4",
        "pair 2 of 4",
        "pair 1 of 4",
        "pair 3 of 4",
    ]
    assert [line["label"] for line in read_gold(path)] == ["same", "same", "different"]
    assert (report.answered, report.labelled) == (3, 2)


def test_b_on_the_first_pair_stays_on_it(tmp_path: Path) -> None:
    lines = [sample(1), sample(2)]
    path = gold_path(tmp_path)

    _report, shown, _script = session_over(lines, path, ["b", "y", "q"])

    assert [text.splitlines()[0] for text in shown] == [
        "pair 1 of 2",
        "this is the first pair",
        "pair 1 of 2",
        "pair 2 of 2",
    ]
    assert [line["label"] for line in read_gold(path)] == ["same"]


def test_b_reaches_a_pair_that_an_earlier_start_answered(tmp_path: Path) -> None:
    lines = [sample(number) for number in range(3)]
    first, _second, _third = ordered(lines)
    path = gold_path(tmp_path)
    session_over(lines, path, ["y", "q"])

    _report, shown, _script = session_over(lines, path, ["b", "u", "q"])

    assert [text.splitlines()[0] for text in shown] == ["pair 2 of 3", "pair 1 of 3", "pair 2 of 3"]
    assert last_answers(read_gold(path))[(first["a"], first["b"])]["label"] == "unsure"


def test_a_second_start_goes_on_with_the_first_pair_that_has_no_label(tmp_path: Path) -> None:
    lines = [sample(number) for number in range(5)]
    path = gold_path(tmp_path)
    first_report, _shown, _script = session_over(lines, path, ["y", "n", "q"])

    report, shown, _script = session_over(lines, path, ["s"])

    assert (first_report.answered, first_report.labelled) == (2, 2)
    # The input closed after one answer: nothing is lost, and nothing is asked twice.
    assert [text.splitlines()[0] for text in shown] == ["pair 3 of 5", "pair 4 of 5"]
    assert [line["label"] for line in read_gold(path)] == ["same", "different", "story"]
    assert (report.total, report.answered, report.labelled) == (5, 1, 3)


def test_with_every_pair_labelled_nothing_is_shown(tmp_path: Path) -> None:
    lines = [sample(1), sample(2)]
    path = gold_path(tmp_path)
    session_over(lines, path, ["y", "n"])

    report, shown, script = session_over(lines, path, ["y"])

    assert shown == []
    assert script.prompts == []
    assert (report.total, report.answered, report.labelled) == (2, 0, 2)


def test_the_similarity_and_the_stratum_are_never_shown(tmp_path: Path) -> None:
    lines = [
        sample(1, similarity=0.8312, stratum="band_0.80"),
        sample(2, similarity=0.6177, stratum="link"),
        sample(3, similarity=0.7431, stratum="same_channel"),
    ]

    _report, shown, script = session_over(
        lines, gold_path(tmp_path), ["y", "b", "x", "s", "n", "u"]
    )

    output = "\n".join([*shown, *script.prompts])
    for hidden in ("0.83", "0.61", "0.74", "band", "link", "same_channel", "similarity", "stratum"):
        assert hidden not in output
    assert "some/model@abc" not in output


def test_the_pairs_of_two_sample_files_are_counted_and_placed_together(tmp_path: Path) -> None:
    write_sample(sample_path(1, tmp_path), [sample(1), sample(2), sample(3)])
    write_sample(sample_path(2, tmp_path), [sample(4, round=2), sample(5, round=2)])
    lines = read_samples(tmp_path)

    report, shown, _script = session_over(lines, gold_path(tmp_path), ["y"] * 5)

    assert [text.splitlines()[0] for text in shown] == [
        f"pair {place} of 5" for place in range(1, 6)
    ]
    gold = read_gold(gold_path(tmp_path))
    # The order is that of the sha256 of the two hashes, so the two rounds are mixed.
    assert [(line["a"], line["b"]) for line in gold] == [
        (line["a"], line["b"]) for line in ordered(lines)
    ]
    assert sorted(line["round"] for line in gold) == [1, 1, 1, 2, 2]
    assert report.total == 5


def test_the_order_of_the_pairs_is_the_sha256_of_the_two_hashes() -> None:
    key = (sha("one"), sha("two"))

    assert label_order(key) == sha(f"{key[0]}|{key[1]}")


def test_a_label_of_a_pair_outside_the_sample_files_is_not_counted(tmp_path: Path) -> None:
    lines = [sample(1), sample(2)]
    path = gold_path(tmp_path)
    append_gold(path, answer(sample(99), "same"))

    report, shown, _script = session_over(lines, path, ["q"])

    assert shown[0].startswith("pair 1 of 2")
    assert (report.total, report.labelled) == (2, 0)


# ------------------------------------------------------------------------ the database

LABEL = EmbedderConfig.load().label


async def add_channel(session: AsyncSession, username: str, *aliases: str) -> Channel:
    channel = Channel(username=username)
    session.add(channel)
    await session.flush()
    session.add_all(
        [ChannelAlias(channel_id=channel.id, username=alias, created_at=NOW) for alias in aliases]
    )
    return channel


async def add_post(
    session: AsyncSession,
    channel: Channel,
    msg_id: int,
    *items: tuple[str, Sequence[float]],
    hours: float = 0.0,
    links: Sequence[str] = (),
    forward: tuple[str, int] | None = None,
    label: str = LABEL,
) -> Post:
    """One post with one news item per ``(sentence, vector)`` given."""
    stored = Post(
        channel_id=channel.id,
        msg_id=msg_id,
        url=f"https://t.me/{channel.username}/{msg_id}",
        published_at=T0 + timedelta(hours=hours),
        first_seen_at=NOW,
        links=list(links),
        is_forward=forward is not None,
        fwd_from_username=forward[0] if forward else None,
        fwd_from_msg_id=forward[1] if forward else None,
    )
    session.add(stored)
    await session.flush()
    session.add_all(
        [
            News(
                post_id=stored.id,
                idx=idx,
                canonical_sentence=sentence,
                content_sha256=content_sha256(sentence, stored.url),
                embedding=list(vector),
                embedding_model=label,
                embedded_at=NOW,
                created_at=NOW,
            )
            for idx, (sentence, vector) in enumerate(items)
        ]
    )
    await session.flush()
    return stored


@pytest_asyncio.fixture
async def stored(committing_session: AsyncSession) -> AsyncSession:
    """Three channels and nine posts. Each pair of the story below has axes of its own.

    - a release told by two channels, at 0.92;
    - a statement told by two channels that share a link, at 0.62;
    - a date and its change in one channel, at 0.82;
    - a forward and its origin, found through an alias, at 0.30;
    - a post with two items that shares a link with a post of another channel;
    - an item with a vector of another model, and a post with no item.
    """
    session = committing_session
    alpha = await add_channel(session, "alpha", "alfa")
    beta = await add_channel(session, "beta")
    gamma = await add_channel(session, "gamma")

    release = twins(0, 0.92)
    await add_post(session, alpha, 1, ("Компания выпустила модель.", release[0]))
    await add_post(session, beta, 1, ("Вышла новая модель компании.", release[1]), hours=2)

    statement = twins(2, 0.62)
    await add_post(session, alpha, 2, ("Министр объявил о сборе.", statement[0]), links=[PAGE])
    await add_post(
        session,
        gamma,
        2,
        ("Сбор вырастет, сказал министр.", statement[1]),
        hours=20,
        links=["http://www.example.com/news/42/?utm_source=tg"],
    )

    date = twins(4, 0.82)
    await add_post(session, beta, 3, ("Игра выйдет 3 октября.", date[0]), hours=1)
    await add_post(session, beta, 4, ("Игра выйдет 26 сентября.", date[1]), hours=85)

    origin = twins(6, 0.30)
    await add_post(session, alpha, 50, ("Сервис открыл доступ.", origin[0]), hours=3)
    await add_post(
        session, gamma, 5, ("Доступ к сервису открыт.", origin[1]), hours=4, forward=("Alfa", 50)
    )

    await add_post(
        session,
        beta,
        6,
        ("Первая новость подборки.", point({8: 1.0})),
        ("Вторая новость подборки.", point({9: 1.0})),
        hours=5,
        links=[REPO],
    )
    await add_post(session, gamma, 7, ("Вышла библиотека.", point({10: 1.0})), links=[REPO])

    await add_post(
        session, alpha, 8, ("Старый вектор.", release[0]), hours=6, label="another/model@000"
    )
    await add_post(session, alpha, 9, hours=7)
    await session.commit()
    return session


async def table_counts(session: AsyncSession) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        counts[table.name] = (
            await session.execute(select(func.count()).select_from(table))
        ).scalar_one()
    return counts


async def test_the_corpus_is_read_with_its_items_in_the_order_of_their_hashes(
    stored: AsyncSession,
) -> None:
    corpus = await read_corpus(stored, LABEL)

    assert len(corpus.posts) == 12
    assert len(corpus.items) == 11
    assert corpus.without_vector == 1
    assert corpus.vectors.shape == (11, EMBEDDING_DIM)
    hashes = [entry.content_sha256 for entry in corpus.items]
    assert hashes == sorted(hashes)
    assert sorted(corpus.item_counts.values()) == [1] * 10 + [2]
    assert sorted(corpus.own_usernames.values()) == [("alpha", "alfa"), ("beta",), ("gamma",)]
    two = next(entry for entry in corpus.posts.values() if corpus.item_counts.get(entry.id) == 2)
    assert (two.channel, two.links) == ("beta", (REPO,))
    forward = next(entry for entry in corpus.posts.values() if entry.is_forward)
    assert (forward.fwd_from_username, forward.fwd_from_msg_id) == ("Alfa", 50)


async def test_the_pairs_of_a_schema_carry_their_signals(stored: AsyncSession) -> None:
    corpus = await read_corpus(stored, LABEL)

    pairs = corpus_pairs(corpus, SETTINGS, floor=0.55)

    found = {
        frozenset((corpus.posts[pair.a.post_id].url, corpus.posts[pair.b.post_id].url)): pair
        for pair in pairs
    }

    def between(first: str, second: str) -> Pair:
        return found[frozenset((f"https://t.me/{first}", f"https://t.me/{second}"))]

    # The post with two items shares a link, and that gives no pair: no vector is near.
    assert len(found) == 4
    assert between("alpha/1", "beta/1").similarity == pytest.approx(0.92, abs=1e-6)
    assert between("alpha/1", "beta/1").signal == Signal()
    assert between("alpha/2", "gamma/2").signal == Signal(link="exact_link")
    assert between("alpha/2", "gamma/2").similarity == pytest.approx(0.62, abs=1e-6)
    assert between("beta/3", "beta/4").one_channel is True
    assert between("beta/3", "beta/4").gap == timedelta(hours=84)
    assert between("alpha/50", "gamma/5").signal == Signal(forward=True)
    assert between("alpha/50", "gamma/5").similarity == pytest.approx(0.30, abs=1e-6)


async def test_the_sample_of_round_1_is_written_from_the_schema(
    stored: AsyncSession, tmp_path: Path
) -> None:
    before = await table_counts(stored)

    report = await sample_round1(stored, SETTINGS, LABEL, root=tmp_path)

    taken = {stratum.stratum: (len(stratum.taken), stratum.exist) for stratum in report.drawn}
    assert {name: counts for name, counts in taken.items() if counts != (0, 0)} == {
        "link": (1, 1),
        "same_channel": (1, 1),
        "band_0.90": (1, 1),
    }
    assert (report.items, report.without_vector, report.pairs) == (11, 1, 3)
    assert report.written is True
    assert report.path == tmp_path / "pairs_round1.sample.jsonl"
    lines = read_samples(tmp_path)
    assert [line["stratum"] for line in lines] == ["link", "same_channel", "band_0.90"]
    assert [line["similarity"] for line in lines] == [0.62, 0.82, 0.92]
    assert all(line["embedding_model"] == LABEL and line["round"] == 1 for line in lines)
    link = lines[0]
    assert {link["a_url"], link["b_url"]} == {"https://t.me/alpha/2", "https://t.me/gamma/2"}
    assert {link["a_sentence"], link["b_sentence"]} == {
        "Министр объявил о сборе.",
        "Сбор вырастет, сказал министр.",
    }
    assert {link["a_published_at"], link["b_published_at"]} == {
        "2026-09-20T12:00:00Z",
        "2026-09-21T08:00:00Z",
    }
    # No table is written.
    assert await table_counts(stored) == before


async def test_a_second_sample_gives_the_same_file_and_an_existing_file_is_kept(
    stored: AsyncSession, tmp_path: Path
) -> None:
    await sample_round1(stored, SETTINGS, LABEL, root=tmp_path / "one")
    await sample_round1(stored, SETTINGS, LABEL, root=tmp_path / "two")
    first = sample_path(1, tmp_path / "one")

    assert first.read_bytes() == sample_path(1, tmp_path / "two").read_bytes()

    with pytest.raises(SampleExists):
        await sample_round1(stored, SETTINGS, LABEL, root=tmp_path / "one")
    assert first.read_bytes() == sample_path(1, tmp_path / "two").read_bytes()


async def test_a_schema_with_no_pair_writes_no_file(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    report = await sample_round1(committing_session, SETTINGS, LABEL, root=tmp_path)

    assert (report.items, report.pairs, report.written) == (0, 0, False)
    assert not sample_path(1, tmp_path).exists()


# -------------------------------------------------------------------------- the commands


def run_commands_over(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """Point the two commands at the test session and at a directory of the test."""

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(clusterer_module, "GOLD_ROOT", root)


async def test_the_sample_command_prints_each_stratum_and_writes_the_file(
    stored: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    run_commands_over(stored, monkeypatch, tmp_path)
    before = await table_counts(stored)

    assert await cmd_cluster_sample(None, 1) == 0

    assert capsys.readouterr().out.splitlines() == [
        f"11 item(s) with a vector under {LABEL}, 1 without",
        "link: 1 of 1, short of 10",
        "same_channel: 1 of 1, short of 10",
        "band_0.55: 0 of 0, short of 4",
        "band_0.60: 0 of 0, short of 6",
        "band_0.65: 0 of 0, short of 10",
        "band_0.70: 0 of 0, short of 12",
        "band_0.75: 0 of 0, short of 14",
        "band_0.80: 0 of 0, short of 16",
        "band_0.85: 0 of 0, short of 16",
        "band_0.90: 1 of 1, short of 12",
        "band_0.95: 0 of 0, short of 10",
        "",
        f"3 pair(s) -> {tmp_path / 'pairs_round1.sample.jsonl'}",
    ]
    assert len(read_samples(tmp_path)) == 3
    assert await table_counts(stored) == before


async def test_a_second_sample_command_refuses_with_one_line_and_keeps_the_file(
    stored: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    run_commands_over(stored, monkeypatch, tmp_path)
    await cmd_cluster_sample(None, 1)
    path = sample_path(1, tmp_path)
    before = path.read_bytes()
    capsys.readouterr()

    assert await cmd_cluster_sample(None, 1) == 1

    assert capsys.readouterr().out.splitlines() == [
        f"{path} exists, and a sample file is never overwritten"
    ]
    assert path.read_bytes() == before


async def test_round_2_is_refused_with_one_line_and_reads_nothing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def no_session() -> None:
        raise AssertionError("round 2 must not open a session")

    monkeypatch.setattr("meshbowl.cli.session_scope", no_session)
    monkeypatch.setattr(clusterer_module, "GOLD_ROOT", tmp_path)

    assert await cmd_cluster_sample("canon_v6", 2) == 1

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("round 2 is not built yet")
    assert list(tmp_path.iterdir()) == []


async def test_a_sample_command_over_no_pair_exits_one_and_writes_no_file(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    run_commands_over(committing_session, monkeypatch, tmp_path)

    assert await cmd_cluster_sample(None, 1) == 1

    assert capsys.readouterr().out.splitlines()[-1] == "no pair was found, and no file was written"
    assert list(tmp_path.iterdir()) == []


def typed(monkeypatch: pytest.MonkeyPatch, answers: Sequence[str]) -> Script:
    script = Script(answers)
    monkeypatch.setattr("builtins.input", script)
    return script


def test_the_label_command_asks_writes_and_says_what_is_left(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(clusterer_module, "GOLD_ROOT", tmp_path)
    lines = [sample(number) for number in range(3)]
    write_sample(sample_path(1, tmp_path), lines)
    typed(monkeypatch, ["y", "s", "q"])

    assert cmd_cluster_label() == 0

    output = capsys.readouterr().out
    assert output.count("pair 1 of 3") == output.count("pair 3 of 3") == 1
    assert "[y] same happening" in output
    assert output.splitlines()[-1] == "2 of 3 pairs have a label, 1 left"
    for hidden in ("0.83", "band_0.80"):
        assert hidden not in output
    gold = read_gold(gold_path(tmp_path))
    assert [line["label"] for line in gold] == ["same", "story"]
    assert all(line["labelled_at"].endswith("Z") for line in gold)

    typed(monkeypatch, ["n"])
    assert cmd_cluster_label() == 0
    assert capsys.readouterr().out.splitlines()[-1] == "3 of 3 pairs have a label, 0 left"


def test_the_label_command_with_no_sample_file_is_one_line_and_exit_code_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(clusterer_module, "GOLD_ROOT", tmp_path)
    typed(monkeypatch, ["y"])

    assert cmd_cluster_label() == 1

    assert capsys.readouterr().out.splitlines() == [
        "no sample file holds a pair: run `cluster sample --round 1` first"
    ]
    assert not gold_path(tmp_path).exists()


def test_the_label_command_names_a_broken_line_of_the_gold_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.setattr(clusterer_module, "GOLD_ROOT", tmp_path)
    write_sample(sample_path(1, tmp_path), [sample(1)])
    gold_path(tmp_path).write_text("{broken\n", encoding="utf-8")
    typed(monkeypatch, ["y"])

    assert cmd_cluster_label() == 1

    (line,) = capsys.readouterr().out.splitlines()
    assert "pairs.jsonl, line 1: not JSON" in line
    assert gold_path(tmp_path).read_text(encoding="utf-8") == "{broken\n"


def test_the_parser_takes_the_two_cluster_commands() -> None:
    parser = build_parser()

    sampled = parser.parse_args(["cluster", "sample", "--schema", "canon_v6", "--round", "1"])
    assert (sampled.command, sampled.cluster_command) == ("cluster", "sample")
    assert (sampled.schema, sampled.round_number) == ("canon_v6", 1)
    assert parser.parse_args(["cluster", "sample", "--round", "2"]).schema is None
    assert parser.parse_args(["cluster", "label"]).cluster_command == "label"
    for wrong in (["cluster", "sample"], ["cluster", "sample", "--round", "3"], ["cluster"]):
        with pytest.raises(SystemExit):
            parser.parse_args(wrong)
