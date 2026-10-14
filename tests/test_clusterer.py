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
import re
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

import meshbowl.pipeline.clusterer as clusterer_module
from meshbowl.cli import (
    _print_cluster_build,
    build_parser,
    cmd_cluster_build,
    cmd_cluster_label,
    cmd_cluster_sample,
    cmd_cluster_study,
)
from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.base import Base
from meshbowl.db.models import Channel, ChannelAlias, Cluster, ClusterNews, LLMCall, News, Post
from meshbowl.llm.base import DECISION_SCHEMA, LLMRequest, LLMResult, LLMUsage
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.routing import CHAT, DECISIONS, Routing, StageRouting
from meshbowl.pipeline.canonicalizer import content_sha256
from meshbowl.pipeline.clusterer import (
    ANSWERS,
    ARBITER_SCHEMA,
    CANDIDATE_STAGES,
    FALLBACK,
    LABELS,
    MIDDLE,
    NEVER_PROPOSED,
    REASON_ORDER,
    ROUND1_QUOTAS,
    RULE_FOUND_HALF,
    RULE_MEASURED,
    RULE_T_HIGH,
    RULE_UNSURE,
    SET_ALL,
    SET_LINK,
    SET_UNDER,
    SHARE_CACHED,
    SHARE_LABELS,
    STOP_NO,
    STOP_NO_ANSWER,
    STOP_ONE_POST,
    STOP_WEAKEST,
    STORY_STAGES,
    BuildRefused,
    BuildValues,
    CandidateScore,
    ClusterBuild,
    ClusteringConfig,
    ClusterItem,
    ClusterPost,
    ClusterReport,
    ClusterRow,
    GoldFileInvalid,
    Joined,
    Judged,
    LinkKey,
    Pair,
    PairKey,
    RoughValues,
    SampleExists,
    SampleRefused,
    SetScore,
    Signal,
    Space,
    Stability,
    StageCalls,
    Study,
    StudyLine,
    Tally,
    append_gold,
    arbiter_items,
    arbiter_request,
    band_lines,
    band_name,
    band_of,
    clean_link,
    cluster_rows,
    corpus_pairs,
    cosine_matrix,
    counted_links,
    cut_lines,
    draw_round1,
    draw_round2,
    fate,
    find_pairs,
    find_signals,
    gap_lines,
    gold_path,
    in_band_table,
    join_pairs,
    label_order,
    label_pairs,
    labelled_pairs,
    last_answers,
    link_key,
    merged_pairs,
    mix_answers,
    mix_lines,
    plan_pairs,
    points_to_telegram,
    propose_candidate,
    propose_t_high,
    propose_t_low,
    read_arbiter,
    read_corpus,
    read_gold,
    read_probability,
    read_samples,
    render_pair,
    resolve_values,
    rough_values,
    round1_bands,
    round1_refusal,
    round1_stratum,
    round2_stratum,
    sample_line,
    sample_order,
    sample_path,
    sample_round1,
    sample_round2,
    score_answers,
    set_totals,
    stability,
    story_lines,
    story_request,
    stratum_lines,
    strongest_first,
    tally,
    wilson,
    write_sample,
)
from meshbowl.pipeline.embedder import EmbedderConfig
from tests.conftest import FAKE_USAGE, FakeAnswer, FakeProvider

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
    owner_group: str | None = None,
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
        owner_group=owner_group,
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

    # The owner's values (ADR-191), and the two-model arbiter with no cut (ADR-190).
    assert config == replace(
        SETTINGS,
        t_high=0.85,
        t_low=0.60,
        measured_on=LABEL,
        arbiter_stage="dedup_arbiter",
        middle_stage="dedup_arbiter_middle",
    )
    assert config.arbiter_cut is None
    assert (config.middle_low, config.middle_high) == (0.2, 0.8)
    assert config.max_gap == timedelta(days=10)
    assert config.auto_gap == timedelta(hours=72)


def test_the_four_values_of_the_owner_are_read_when_they_are_set(tmp_path: Path) -> None:
    path = tmp_path / "clustering.yaml"
    path.write_text(
        "max_gap_days: 7\nauto_gap_hours: 48\nlink_max_posts_per_channel: 3\n"
        "max_unanswered_share: 0.05\nt_high: 0.9\nt_low: 0.65\n"
        "measured_on: some/model@abc\narbiter_stage: dedup_arbiter\narbiter_cut: 0.7\n"
        "middle_stage: dedup_arbiter_middle\nmiddle_low: 0.3\nmiddle_high: 0.7\n"
        "sample:\n  floor: 0.6\n",
        encoding="utf-8",
    )

    config = ClusteringConfig.load(path)

    assert (config.t_high, config.t_low) == (0.9, 0.65)
    assert (config.measured_on, config.arbiter_stage) == ("some/model@abc", "dedup_arbiter")
    assert (config.max_gap_days, config.sample_floor) == (7, 0.6)
    assert config.arbiter_cut == 0.7
    assert (config.middle_stage, config.middle_low, config.middle_high) == (
        "dedup_arbiter_middle",
        0.3,
        0.7,
    )


@pytest.mark.parametrize("cut", ["0", "1", "1.5"])
def test_a_cut_that_is_not_above_0_and_under_1_fails_at_load(tmp_path: Path, cut: str) -> None:
    committed = clusterer_module.CLUSTERING_CONFIG.read_text(encoding="utf-8")
    path = tmp_path / "clustering.yaml"
    path.write_text(committed.replace("arbiter_cut: null", f"arbiter_cut: {cut}"), encoding="utf-8")

    with pytest.raises(ValueError, match="not above 0 and under 1"):
        ClusteringConfig.load(path)


@pytest.mark.parametrize("middle_stage", ["null", "dedup_arbiter_middle"])
@pytest.mark.parametrize(
    ("low", "high"), [("0.8", "0.2"), ("0.5", "0.5"), ("0", "0.8"), ("0.2", "1"), ("-0.1", "0.8")]
)
def test_a_zone_that_is_not_inside_0_and_1_in_order_fails_at_every_load(
    tmp_path: Path, middle_stage: str, low: str, high: str
) -> None:
    committed = clusterer_module.CLUSTERING_CONFIG.read_text(encoding="utf-8")
    changed = (
        committed.replace("middle_stage: null", f"middle_stage: {middle_stage}")
        .replace("middle_low: 0.2", f"middle_low: {low}")
        .replace("middle_high: 0.8", f"middle_high: {high}")
    )
    path = tmp_path / "clustering.yaml"
    path.write_text(changed, encoding="utf-8")

    with pytest.raises(ValueError, match=r"is not 0 < low < high < 1"):
        ClusteringConfig.load(path)


@pytest.mark.parametrize(
    "missing",
    [
        "max_gap_days",
        "t_high",
        "arbiter_stage",
        "arbiter_cut",
        "middle_stage",
        "middle_low",
        "middle_high",
        "sample",
    ],
)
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
        "arbiter_cut": "arbiter_cut: null",
        "middle_stage": "middle_stage: null",
        "middle_low": "middle_low: 0.2",
        "middle_high": "middle_high: 0.8",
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


def item(
    item_id: int,
    post_id: int,
    *,
    idx: int = 0,
    text: str | None = None,
    fragment: str | None = None,
    names: Sequence[str] = (),
) -> ClusterItem:
    sentence = text or f"Событие номер {item_id} произошло."
    return ClusterItem(
        id=item_id,
        post_id=post_id,
        idx=idx,
        content_sha256=sha(f"{sentence}|{post_id}"),
        sentence=sentence,
        fragment=fragment,
        names=tuple(names),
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
    gap: timedelta = timedelta(hours=1),
) -> Pair:
    """A pair with the similarity given by hand, for the rules that read nothing else."""
    first, second = sorted((sha(f"{name}/1"), sha(f"{name}/2")))
    return Pair(
        a=ClusterItem(id=1, post_id=1, idx=0, content_sha256=first, sentence="Первое."),
        b=ClusterItem(id=2, post_id=2, idx=0, content_sha256=second, sentence="Второе."),
        similarity=similarity,
        one_channel=one_channel,
        gap=gap,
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
    """A line of the gold file for a sample line, or a new answer for a line of the gold file."""
    kept = {
        name: value
        for name, value in line.items()
        if name not in ("a", "b", "label", "labelled_at")
    }
    return {"a": line["a"], "b": line["b"], "label": label, **kept, "labelled_at": at}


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


async def test_round_2_with_no_sample_of_round_1_is_refused_with_one_line(
    stored: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    run_commands_over(stored, monkeypatch, tmp_path)
    before = await table_counts(stored)

    assert await cmd_cluster_sample(None, 2) == 1

    assert capsys.readouterr().out.splitlines() == [
        "round 1 has no sample yet: run `cluster sample --round 1` first"
    ]
    assert list(tmp_path.iterdir()) == []
    assert await table_counts(stored) == before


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


# ===================================================================== `cluster build`
#
# From here on: the table "What happens to a pair", the arbiter prompt, the joining, the
# written rows and the command. The thresholds of these tests are 0.85 and 0.60, and the
# arbiter is a fake that answers a pair by its two sentences.

T_HIGH, T_LOW = 0.85, 0.60
#: A chat arbiter for the tests of one model: `dedup_arbiter` is Jev since ADR-191.
ARBITER_STAGE = "arbiter_probe_deepseek41"
ARBITER = Routing.load().stage(ARBITER_STAGE)
DAY = 24.0


def shaped(
    count: int, sims: Mapping[tuple[int, int], float], *, base: int = 0
) -> list[list[float]]:
    """``count`` unit vectors with the similarities given by hand, and 0 for every other pair.

    They take the axes from ``base`` on. The numbers must be able to hold at once: three
    vectors cannot be at 0.9, 0.9 and 0.1 to each other, and the factoring then raises.
    """
    gram = np.eye(count)
    for (first, second), value in sims.items():
        gram[first, second] = gram[second, first] = value
    vectors = np.zeros((count, EMBEDDING_DIM))
    vectors[:, base : base + count] = np.linalg.cholesky(gram)
    rows: list[list[float]] = vectors.tolist()
    return rows


def space_for(
    posts: Sequence[ClusterPost],
    items: Sequence[ClusterItem],
    vectors: Sequence[Sequence[float]],
) -> Space:
    counts: dict[int, int] = {}
    for entry in items:
        counts[entry.post_id] = counts.get(entry.post_id, 0) + 1
    return Space(
        items,
        cosine_matrix(np.asarray(vectors, dtype=np.float64)),
        {entry.id: entry for entry in posts},
        find_signals(posts, counts, NAMES, SETTINGS),
    )


Said = Mapping[tuple[int, int], bool | None]


class Joining:
    """One run of the joining over a hand-made space, with the arbiter played by a table.

    ``said`` gives the answer for two item ids: ``True``, ``False``, or ``None`` for a
    call that failed. Every other pair gets ``default``.
    """

    def __init__(self, space: Space, said: Said | None = None, *, default: bool | None = True):
        self.space = space
        self._said = {frozenset(pair): verdict for pair, verdict in (said or {}).items()}
        self._default = default
        self.plan = plan_pairs(space.pairs(SETTINGS, floor=T_LOW), T_HIGH, T_LOW, SETTINGS)
        self.answers: dict[tuple[int, int], bool | None] = {
            space.spot(pair): self.verdict(pair) for pair in self.plan.to_arbiter
        }
        #: The weakest pairs the joining asked about, as two item ids each.
        self.asked: list[set[int]] = []
        self.joined: Joined | None = None

    def verdict(self, pair: Pair) -> bool | None:
        return self._said.get(frozenset((pair.a.id, pair.b.id)), self._default)

    async def _ask(self, pair: Pair) -> bool | None:
        self.asked.append({pair.a.id, pair.b.id})
        return self.verdict(pair)

    async def run(self) -> Joining:
        self.joined = await join_pairs(
            self.space, self.plan, self.answers, SETTINGS, T_LOW, self._ask
        )
        return self

    @property
    def clusters(self) -> set[frozenset[int]]:
        """The clusters as sets of item ids."""
        assert self.joined is not None
        return {
            frozenset(self.space.items[place].id for place in cluster)
            for cluster in self.joined.clusters
        }

    @property
    def stops(self) -> list[tuple[str, set[int]]]:
        """Each stopped join: its reason, and the two item ids of the pair."""
        assert self.joined is not None
        return [(stop.reason, {stop.pair.a.id, stop.pair.b.id}) for stop in self.joined.stopped]

    def rows(self) -> list[ClusterRow]:
        assert self.joined is not None
        merges = merged_pairs(self.space, self.plan, self.answers)
        return cluster_rows(self.space, self.joined.clusters, merges)


def groups(*clusters: Sequence[int]) -> set[frozenset[int]]:
    return {frozenset(cluster) for cluster in clusters}


# ------------------------------------------------------------- what happens to a pair


def fated(
    similarity: float,
    *,
    hours: float = 1.0,
    one_channel: bool = False,
    link: str | None = None,
    forward: bool = False,
) -> str | None:
    pair = made_pair(
        similarity, one_channel=one_channel, link=link, forward=forward, gap=timedelta(hours=hours)
    )
    return fate(pair, T_HIGH, T_LOW, SETTINGS)


def test_a_forward_merges_at_any_similarity_and_comes_first() -> None:
    assert fated(0.30, forward=True) == "forward"
    assert fated(0.95, forward=True) == "forward"
    assert fated(0.30, forward=True, link="exact_link") == "forward"
    assert fated(0.30, forward=True, hours=9 * DAY, one_channel=True) == "forward"


def test_a_close_pair_at_t_high_or_more_merges_by_its_vector() -> None:
    assert fated(0.85) == "vector"
    assert fated(0.99, hours=72) == "vector"
    # A link changes nothing there: the second line comes before the third.
    assert fated(0.90, link="github") == "vector"
    assert fated(0.8499) == "arbiter"


def test_a_shared_link_never_merges_alone_and_sends_the_pair_to_the_arbiter() -> None:
    assert fated(0.70, link="exact_link") == "exact_link"
    assert fated(0.84, link="arxiv") == "arxiv"
    # Also under t_low.
    assert fated(0.44, link="github") == "github"
    assert fated(-0.10, link="exact_link") == "exact_link"


def test_a_far_pair_and_a_pair_of_one_channel_at_t_high_go_to_the_arbiter() -> None:
    assert fated(0.97, hours=72.01) == "arbiter"
    assert fated(0.97, hours=9 * DAY) == "arbiter"
    assert fated(0.94, one_channel=True) == "arbiter"
    # With a link the reason is the link, as the third line comes before the fourth.
    assert fated(0.97, hours=175, link="exact_link") == "exact_link"
    assert fated(0.94, one_channel=True, link="github") == "github"


def test_a_pair_at_t_low_or_more_goes_to_the_arbiter_and_one_under_it_is_left() -> None:
    assert fated(0.60) == "arbiter"
    assert fated(0.72) == "arbiter"
    assert fated(0.5999) is None
    assert fated(0.5999, one_channel=True) is None
    assert fated(0.10, hours=9 * DAY) is None


def test_the_plan_sorts_the_pairs_into_the_lines_of_the_table() -> None:
    pairs = [
        made_pair(0.30, forward=True, name="f"),
        made_pair(0.91, name="v1"),
        made_pair(0.88, name="v2"),
        made_pair(0.44, link="exact_link", name="l1"),
        made_pair(0.70, link="github", name="l2"),
        made_pair(0.70, name="a1"),
        made_pair(0.94, one_channel=True, name="a2"),
        made_pair(0.62, name="a3"),
        made_pair(0.59, name="nothing"),
    ]
    random.Random(5).shuffle(pairs)

    plan = plan_pairs(pairs, T_HIGH, T_LOW, SETTINGS)

    assert [pair.similarity for pair in plan.forward] == [0.30]
    assert [pair.similarity for pair in plan.vector] == [0.91, 0.88]
    assert [pair.similarity for pair in plan.link] == [0.70, 0.44]
    assert [pair.similarity for pair in plan.arbiter] == [0.94, 0.70, 0.62]
    # At 0.60 or more: all but the forward at 0.30, the link at 0.44 and the pair at 0.59.
    assert plan.at_t_low == 6
    # The fixed order of asking: by similarity, highest first, then by the two hashes.
    asked = plan.to_arbiter
    assert [pair.similarity for pair in asked] == [0.94, 0.70, 0.70, 0.62, 0.44]
    tied = [pair for pair in asked if pair.similarity == 0.70]
    assert [pair.key for pair in tied] == sorted(pair.key for pair in tied)
    assert strongest_first(asked[0]) == (-0.94, asked[0].key)


# --------------------------------------------------------------------- the arbiter prompt


def test_the_arbiter_reads_the_earlier_post_as_item_1() -> None:
    posts = {1: post(1, ALPHA, hours=1.1), 2: post(2, BETA, hours=0)}
    late = item(
        1, 1, text="Вышла модель.", fragment="Модель\n  уже   вышла", names=("OpenAI", "Sol")
    )
    early = item(2, 2, text="Модель заметили в облаке.")
    a, b = sorted((late, early), key=lambda entry: entry.content_sha256)
    pair = Pair(a=a, b=b, similarity=0.72, one_channel=False, gap=timedelta(hours=1.1))

    request = arbiter_request(pair, posts, ARBITER)

    assert arbiter_items(pair, posts) == (early, late)
    assert request.user == (
        "Item 1, published 2026-09-20 12:00 UTC:\n"
        "Модель заметили в облаке.\n"
        "Names: none\n"
        "\n"
        "Item 2, published 2026-09-20 13:06 UTC:\n"
        "Вышла модель.\n"
        "Quote: Модель уже вышла\n"
        "Names: OpenAI, Sol"
    )
    assert request.stage == ARBITER_STAGE
    assert request.schema == ARBITER_SCHEMA
    assert request.max_output_tokens is None


def test_on_a_tie_item_1_is_the_item_with_the_smaller_hash_so_a_pair_has_one_prompt() -> None:
    posts = {1: post(1, ALPHA), 2: post(2, BETA)}
    first, second = item(1, 1), item(2, 2)
    a, b = sorted((first, second), key=lambda entry: entry.content_sha256)
    pair = Pair(a=a, b=b, similarity=0.9, one_channel=False, gap=timedelta(0))

    assert arbiter_items(pair, posts) == (a, b)
    assert arbiter_request(pair, posts, ARBITER).user.splitlines()[1] == a.sentence


def test_the_arbiter_prompt_holds_no_cyrillic_letter_and_is_the_text_of_the_design() -> None:
    posts = {1: post(1, ALPHA), 2: post(2, BETA)}
    pair = Pair(
        a=ClusterItem(id=1, post_id=1, idx=0, content_sha256="a", sentence="First."),
        b=ClusterItem(id=2, post_id=2, idx=0, content_sha256="b", sentence="Second."),
        similarity=0.9,
        one_channel=False,
        gap=timedelta(0),
    )

    request = arbiter_request(pair, posts, ARBITER)

    for part in (request.system, request.user):
        assert not any("Ѐ" <= char <= "ӿ" for char in part)
    assert request.system.startswith("The input is two news items from Telegram channels.")
    assert request.system.endswith('Answer in "same" with true or false.')
    assert "one thing that happened once" in request.system
    assert "a leak and the release" in request.system
    assert "When the items do not give enough to decide,\nanswer false." in request.system
    # The instruction is the wording of the epic, line for line.
    epic = (Path(__file__).resolve().parents[1] / "docs" / "epics" / "clustering.md").read_text(
        encoding="utf-8"
    )
    assert request.system in epic


@pytest.mark.parametrize(
    ("content", "answer"),
    [
        ('{"same": true}', True),
        ('{"same": false}', False),
        ('{"same": "yes"}', None),
        ('{"same": true, "why": "x"}', None),
        ("{}", None),
        ("", None),
        ("true", None),
    ],
)
def test_an_answer_of_the_arbiter_is_yes_no_or_nothing(content: str, answer: bool | None) -> None:
    assert read_arbiter(content, ARBITER) is answer


# ------------------------------------------------------------------------------ joining


def three(
    sims: Mapping[tuple[int, int], float], *, hours: Sequence[float] = (0.0, 1.0, 2.0)
) -> Space:
    """Items 1, 2 and 3 of three channels, one post each."""
    posts = [
        post(1, ALPHA, hours=hours[0]),
        post(2, BETA, hours=hours[1]),
        post(3, GAMMA, hours=hours[2]),
    ]
    return space_for(posts, [item(1, 1), item(2, 2), item(3, 3)], shaped(3, sims))


async def test_every_item_is_in_exactly_one_cluster() -> None:
    posts = [post(number, 1 + number % 3, hours=number) for number in range(1, 9)]
    items = [item(number, number) for number in range(1, 9)]
    vectors = shaped(8, {(0, 1): 0.92, (2, 3): 0.72, (4, 5): 0.50})

    joining = await Joining(space_for(posts, items, vectors)).run()

    assert joining.clusters == groups([1, 2], [3, 4], [5], [6], [7], [8])
    assert joining.joined is not None
    places = [place for cluster in joining.joined.clusters for place in cluster]
    assert sorted(places) == list(range(8))
    assert joining.asked == []
    assert joining.stops == []


async def test_a_forward_a_vector_pair_and_a_yes_of_the_arbiter_each_join() -> None:
    posts = [
        post(1, ALPHA, msg_id=50),
        post(2, BETA, hours=1, forward=("alfa", 50)),
        post(3, ALPHA, hours=2),
        post(4, GAMMA, hours=3),
        post(5, BETA, hours=4),
        post(6, GAMMA, hours=5),
        post(7, ALPHA, hours=6),
        post(8, GAMMA, hours=7),
    ]
    items = [item(number, number) for number in range(1, 9)]
    vectors = shaped(8, {(0, 1): 0.30, (2, 3): 0.90, (4, 5): 0.70, (6, 7): 0.70})

    joining = await Joining(space_for(posts, items, vectors), {(7, 8): False}).run()

    assert joining.clusters == groups([1, 2], [3, 4], [5, 6], [7], [8])
    assert [len(part) for part in (joining.plan.forward, joining.plan.vector)] == [1, 1]
    assert len(joining.plan.arbiter) == 2


async def test_the_order_of_the_rows_does_not_change_the_clusters() -> None:
    sims = {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.70, (6, 7): 0.61}
    sims |= {(3, 4): 0.88, (4, 5): 0.66, (3, 5): 0.50}
    posts = [post(number, 1 + number % 3, hours=number) for number in range(1, 9)]
    items = [item(number, number) for number in range(1, 9)]
    vectors = shaped(8, sims)
    said = {(2, 3): True, (1, 3): False, (5, 6): True, (7, 8): True}
    rows = list(zip(items, vectors, strict=True))
    random.Random(3).shuffle(rows)

    straight = await Joining(space_for(posts, items, vectors), said).run()
    shuffled = await Joining(
        space_for(posts[::-1], [row[0] for row in rows], [row[1] for row in rows]), said
    ).run()

    # Items 4 and 6 are at 0.50, the weakest pair of their join, and the arbiter is asked.
    assert straight.clusters == groups([1, 2], [3], [4, 5, 6], [7, 8])
    assert straight.asked == [{4, 6}]
    assert straight.stops == [(STOP_NO, {2, 3})]
    assert shuffled.clusters == straight.clusters
    assert shuffled.stops == straight.stops
    assert shuffled.asked == straight.asked


async def test_two_items_of_one_post_never_share_a_cluster() -> None:
    posts = [post(1, ALPHA), post(3, BETA, hours=1)]
    items = [item(1, 1, idx=0), item(2, 1, idx=1), item(3, 3)]
    vectors = shaped(3, {(0, 2): 0.92, (1, 2): 0.90, (0, 1): 0.70})

    joining = await Joining(space_for(posts, items, vectors)).run()

    # Both pairs merge by their vectors. The stronger one joins, and the other would put
    # the two items of post 1 into one cluster.
    assert len(joining.plan.vector) == 2
    assert joining.clusters == groups([1, 3], [2])
    assert joining.stops == [(STOP_ONE_POST, {2, 3})]
    assert joining.joined is not None
    assert joining.joined.stopped[0].because is None


async def test_two_items_of_one_post_never_share_a_cluster_through_a_third_item() -> None:
    posts = [post(1, ALPHA), post(3, BETA, hours=1), post(4, GAMMA, hours=2)]
    items = [item(1, 1, idx=0), item(2, 1, idx=1), item(3, 3), item(4, 4)]
    vectors = shaped(
        4, {(0, 2): 0.92, (1, 3): 0.92, (2, 3): 0.70, (0, 3): 0.50, (1, 2): 0.50, (0, 1): 0.30}
    )

    joining = await Joining(space_for(posts, items, vectors)).run()

    # Item 1 joins item 3, item 2 joins item 4, and the "yes" for 3 and 4 is stopped.
    assert joining.clusters == groups([1, 3], [2, 4])
    assert joining.stops == [(STOP_ONE_POST, {3, 4})]
    assert joining.asked == []


async def test_two_items_of_one_post_never_share_a_cluster_through_a_forward() -> None:
    posts = [
        post(1, ALPHA, msg_id=50),
        post(2, GAMMA, hours=1, forward=("alpha", 50)),
        post(3, BETA, hours=2),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3, idx=0), item(4, 3, idx=1)]
    vectors = shaped(
        4, {(0, 1): 0.30, (2, 0): 0.90, (3, 1): 0.90, (2, 3): 0.20, (2, 1): 0.25, (3, 0): 0.25}
    )

    joining = await Joining(space_for(posts, items, vectors)).run()

    # The forward ties items 1 and 2. Item 3 joins them through item 1, and item 4, of
    # the same post as item 3, is then kept out.
    assert len(joining.plan.forward) == 1
    assert joining.clusters == groups([1, 2, 3], [4]) or joining.clusters == groups([1, 2, 4], [3])
    assert [reason for reason, _pair in joining.stops] == [STOP_ONE_POST]


async def test_a_no_stops_a_join_that_the_arbiter_made() -> None:
    space = three({(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.70})

    joining = await Joining(space, {(1, 3): False, (2, 3): True}).run()

    # Items 1 and 2 merge by their vectors. The "yes" for 2 and 3 would join item 3 to a
    # cluster that holds item 1, and the arbiter said "no" for 1 and 3.
    assert joining.clusters == groups([1, 2], [3])
    assert joining.stops == [(STOP_NO, {2, 3})]
    assert joining.joined is not None
    because = joining.joined.stopped[0].because
    assert because is not None
    assert {because.a.id, because.b.id} == {1, 3}
    assert joining.asked == []


async def test_a_no_does_not_stop_a_vector_join() -> None:
    space = three({(0, 1): 0.90, (1, 2): 0.90, (0, 2): 0.70})

    joining = await Joining(space, {(1, 3): False}).run()

    # A strong join is never stopped by an answer, so a cluster can hold a pair with a "no".
    assert joining.clusters == groups([1, 2, 3])
    assert joining.stops == []


async def test_a_no_does_not_stop_a_forward_join() -> None:
    posts = [
        post(1, ALPHA, msg_id=50),
        post(2, BETA, hours=1, forward=("alpha", 50)),
        post(3, GAMMA, hours=2),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 1): 0.65, (0, 2): 0.90, (1, 2): 0.70})

    joining = await Joining(space_for(posts, items, vectors), {(2, 3): False}).run()

    assert joining.clusters == groups([1, 2, 3])
    assert joining.stops == []


@pytest.mark.parametrize(
    ("verdict", "clusters", "stops"),
    [
        (True, groups([1, 2, 3]), []),
        (False, groups([1, 2], [3]), [(STOP_WEAKEST, {2, 3})]),
        (None, groups([1, 2], [3]), [(STOP_NO_ANSWER, {2, 3})]),
    ],
)
async def test_the_weakest_pair_under_t_low_is_asked_and_only_a_yes_lets_the_join_through(
    verdict: bool | None, clusters: set[frozenset[int]], stops: list[tuple[str, set[int]]]
) -> None:
    space = three({(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})

    joining = await Joining(space, {(1, 3): verdict}).run()

    # Items 1 and 3 are at 0.45: under t_low, so the table never sent them to the arbiter.
    assert len(joining.plan.to_arbiter) == 1
    assert joining.asked == [{1, 3}]
    assert joining.clusters == clusters
    assert joining.stops == stops
    assert joining.joined is not None
    assert [{pair.a.id, pair.b.id} for pair in joining.joined.asked] == [{1, 3}]
    if stops:
        because = joining.joined.stopped[0].because
        assert because is not None
        assert {because.a.id, because.b.id} == {1, 3}
    # The answer is an answer like any other, and it is no pair that merges.
    assert joining.answers[joining.space.spot(joining.joined.asked[0])] is verdict
    merges = merged_pairs(joining.space, joining.plan, joining.answers)
    assert {1, 3} not in [{merge.pair.a.id, merge.pair.b.id} for merge in merges]


@pytest.mark.parametrize(("verdict", "second_stop"), [(False, STOP_NO), (None, STOP_NO_ANSWER)])
async def test_the_weakest_pair_is_asked_once(verdict: bool | None, second_stop: str) -> None:
    posts = [post(1, ALPHA), post(2, BETA, hours=1), post(3, GAMMA, hours=2), post(4, GAMMA)]
    items = [item(number, number) for number in range(1, 5)]
    vectors = shaped(
        4, {(0, 1): 0.90, (0, 3): 0.90, (1, 3): 0.90, (1, 2): 0.72, (3, 2): 0.70, (0, 2): 0.55}
    )

    joining = await Joining(space_for(posts, items, vectors), {(1, 3): verdict}).run()

    # Items 1, 2 and 4 merge by their vectors. Two "yes" answers would join item 3, and
    # both meet the same weakest pair, 1 and 3 at 0.55.
    assert joining.clusters == groups([1, 2, 4], [3])
    assert joining.asked == [{1, 3}]
    first_stop = STOP_WEAKEST if verdict is False else STOP_NO_ANSWER
    assert joining.stops == [(first_stop, {2, 3}), (second_stop, {3, 4})]


async def test_a_weakest_pair_at_t_low_or_more_is_not_asked_again() -> None:
    space = three({(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.70})

    joining = await Joining(space).run()

    assert joining.clusters == groups([1, 2, 3])
    assert joining.asked == []


async def test_a_weakest_pair_with_a_yes_for_its_link_is_not_asked_again() -> None:
    posts = [post(1, ALPHA, links=[PAGE]), post(2, BETA, hours=1), post(3, GAMMA, links=[PAGE])]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})

    joining = await Joining(space_for(posts, items, vectors)).run()

    assert [pair.signal.link for pair in joining.plan.link] == ["exact_link"]
    assert joining.clusters == groups([1, 2, 3])
    assert joining.asked == []


async def test_a_pair_over_the_largest_gap_is_not_the_weakest_pair() -> None:
    sims = {(0, 1): 0.75, (1, 2): 0.75, (0, 2): 0.30}

    far = await Joining(three(sims, hours=(0.0, 6 * DAY, 12 * DAY))).run()
    near = await Joining(three(sims, hours=(0.0, 4 * DAY, 9 * DAY)), {(1, 3): False}).run()

    # Posts 1 and 3 are 12 days apart: no pair, so nothing is asked about them.
    assert far.clusters == groups([1, 2, 3])
    assert far.asked == []
    # At 9 days they are a pair, the weakest one, and its "no" stops the second join.
    assert near.asked == [{1, 3}]
    assert len(near.clusters) == 2
    assert [reason for reason, _pair in near.stops] == [STOP_WEAKEST]


@pytest.mark.parametrize(
    ("with_1", "with_2", "clusters"),
    [(0.80, 0.75, groups([1, 3], [2])), (0.75, 0.80, groups([2, 3], [1]))],
)
async def test_the_stronger_yes_joins_first(
    with_1: float, with_2: float, clusters: set[frozenset[int]]
) -> None:
    space = three({(0, 1): 0.70, (0, 2): with_1, (1, 2): with_2})

    joining = await Joining(space, {(1, 2): False}).run()

    # Item 3 has a "yes" with both, and the arbiter said "no" for items 1 and 2. The
    # pair with the higher similarity joins, and the other join meets the "no".
    assert joining.clusters == clusters
    assert [reason for reason, _pair in joining.stops] == [STOP_NO]


async def test_a_link_with_a_no_gives_no_reason_inside_a_cluster_the_vectors_made() -> None:
    posts = [
        post(1, ALPHA, links=[PAGE]),
        post(2, BETA, hours=1),
        post(3, GAMMA, hours=2, links=[PAGE]),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.90, (0, 2): 0.70})

    joining = await Joining(space_for(posts, items, vectors), {(1, 3): False}).run()
    (row,) = joining.rows()

    # The arbiter refused the linked pair, and the two vector pairs made the cluster all
    # the same. The link is no reason for item 3: its pair did not merge.
    by_id = {member.item.id: member for member in row.members}
    assert joining.clusters == groups([1, 2, 3])
    assert (by_id[3].reason, by_id[3].similarity) == ("vector", pytest.approx(0.90))


async def test_a_failed_call_merges_nothing_and_stops_no_join() -> None:
    posts = [post(number, 1 + number % 3, hours=number) for number in range(1, 6)]
    items = [item(number, number) for number in range(1, 6)]
    vectors = shaped(5, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.70, (3, 4): 0.80})

    joining = await Joining(
        space_for(posts, items, vectors), {(1, 3): None, (4, 5): None, (2, 3): True}
    ).run()

    # The pair 4 and 5 has no answer and does not merge. The pair 1 and 3 has none
    # either, and it does not stand in the way of the "yes" for 2 and 3.
    assert joining.clusters == groups([1, 2, 3], [4], [5])
    assert joining.stops == []
    assert joining.asked == []


# -------------------------------------------------------------------------- the rows


async def test_the_item_of_the_attributed_post_is_the_seed() -> None:
    space = three({(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.70}, hours=(5.0, 3.0, 4.0))

    (row,) = (await Joining(space).run()).rows()

    by_id = {member.item.id: member for member in row.members}
    assert (row.size, row.independent_channels) == (3, 3)
    # Post 2 is the earliest.
    assert row.attributed_post_id == 2
    assert row.first_published_at == T0 + timedelta(hours=3)
    assert row.members[0].item.id == 2
    assert (by_id[2].reason, by_id[2].similarity) == ("seed", None)
    # Item 1: a vector pair with 2 at 0.90, and a "yes" with 3 at 0.70.
    assert (by_id[1].reason, by_id[1].similarity) == ("vector", pytest.approx(0.90))
    # Item 3: two "yes" answers, and the stronger one is stored.
    assert (by_id[3].reason, by_id[3].similarity) == ("arbiter", pytest.approx(0.75))


async def test_an_item_takes_the_reason_that_comes_first_in_the_order_of_kinds() -> None:
    posts = [
        post(1, ALPHA, links=[PAGE]),
        post(2, BETA, hours=2),
        post(3, GAMMA, hours=1, links=[PAGE]),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 2): 0.62, (1, 2): 0.90, (0, 1): 0.70})

    (row,) = (await Joining(space_for(posts, items, vectors)).run()).rows()

    by_id = {member.item.id: member for member in row.members}
    assert REASON_ORDER == ("forward", "arxiv", "github", "exact_link", "vector", "arbiter")
    # Item 3 shares a link with the seed at 0.62 and merges by its vector with item 2 at
    # 0.90. The signal is recorded, with the similarity of that pair.
    assert (by_id[3].reason, by_id[3].similarity) == ("exact_link", pytest.approx(0.62))
    # Item 2: the vector pair comes before the "yes" with item 1.
    assert (by_id[2].reason, by_id[2].similarity) == ("vector", pytest.approx(0.90))
    assert by_id[1].reason == "seed"


async def test_a_forward_is_the_first_reason_and_its_channel_is_not_independent() -> None:
    posts = [
        post(1, ALPHA, hours=2, msg_id=50, links=[REPO]),
        post(2, BETA, hours=1, forward=("alpha", 50), links=[REPO]),
    ]
    items = [item(1, 1), item(2, 2)]

    (row,) = (await Joining(space_for(posts, items, shaped(2, {(0, 1): 0.95}))).run()).rows()

    by_id = {member.item.id: member for member in row.members}
    # The forward was seen first, and the origin is the earliest post that is no forward.
    assert row.attributed_post_id == 1
    assert row.first_published_at == T0 + timedelta(hours=1)
    assert row.independent_channels == 1
    assert (by_id[2].reason, by_id[2].similarity) == ("forward", pytest.approx(0.95))


async def test_channels_of_one_owner_group_count_once() -> None:
    posts = [
        post(1, ALPHA, owner_group="holding"),
        post(2, BETA, hours=1, owner_group="holding"),
        post(3, GAMMA, hours=2),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.90, (0, 2): 0.90})

    (row,) = (await Joining(space_for(posts, items, vectors)).run()).rows()

    assert (row.size, row.independent_channels) == (3, 2)


async def test_a_cluster_of_forwards_only_has_no_independent_channel() -> None:
    posts = [
        post(1, BETA, hours=3, forward=("elsewhere", 7)),
        post(2, ALPHA, hours=3, forward=("elsewhere", 7)),
        post(3, GAMMA, hours=4, forward=("elsewhere", 7)),
    ]
    items = [item(1, 1), item(2, 2), item(3, 3)]

    (row,) = (await Joining(space_for(posts, items, shaped(3, {}))).run()).rows()

    assert (row.size, row.independent_channels) == (3, 0)
    # The earliest post, and on a tie the one of the lowest channel id.
    assert row.attributed_post_id == 2
    assert [member.reason for member in row.members] == ["seed", "forward", "forward"]


async def test_on_a_tie_the_attributed_post_is_that_of_the_lowest_channel_id() -> None:
    posts = [post(1, GAMMA, hours=1), post(2, ALPHA, hours=1), post(3, BETA, hours=1)]
    items = [item(1, 1), item(2, 2), item(3, 3)]
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.90, (0, 2): 0.90})

    (row,) = (await Joining(space_for(posts, items, vectors)).run()).rows()

    assert row.attributed_post_id == 2


async def test_a_cluster_of_one_item_has_its_item_as_the_seed_and_the_rows_go_by_time() -> None:
    posts = [post(1, ALPHA, hours=9), post(2, BETA, hours=1), post(3, GAMMA, hours=5)]
    items = [item(1, 1), item(2, 2), item(3, 3)]

    rows = (await Joining(space_for(posts, items, shaped(3, {}))).run()).rows()

    assert [row.attributed_post_id for row in rows] == [2, 3, 1]
    assert all(row.size == 1 and row.independent_channels == 1 for row in rows)
    assert [[member.reason for member in row.members] for row in rows] == [["seed"]] * 3


# ------------------------------------------------------------------------- the values


def owners(**values: Any) -> ClusteringConfig:
    """The settings with the values the owner sets after the study."""
    return replace(SETTINGS, **values)


def test_a_flag_replaces_the_value_of_the_file_for_one_run() -> None:
    config = owners(t_high=0.9, t_low=0.7, measured_on=LABEL, arbiter_stage="dedup_arbiter")

    assert resolve_values(config, LABEL) == BuildValues(0.9, 0.7, "dedup_arbiter")
    assert resolve_values(config, LABEL, t_high=0.95) == BuildValues(0.95, 0.7, "dedup_arbiter")
    assert resolve_values(config, LABEL, t_low=0.5, arbiter_stage="group_namer") == BuildValues(
        0.9, 0.5, "group_namer"
    )
    assert resolve_values(
        SETTINGS, LABEL, t_high=0.85, t_low=0.6, arbiter_stage="group_namer"
    ) == BuildValues(0.85, 0.6, "group_namer")


@pytest.mark.parametrize(
    "flags", [{}, {"t_high": 0.9}, {"t_low": 0.6}, {"arbiter_stage": "dedup_arbiter"}]
)
def test_a_build_with_no_thresholds_is_refused(flags: dict[str, Any]) -> None:
    with pytest.raises(BuildRefused) as refused:
        resolve_values(SETTINGS, LABEL, **flags)

    assert str(refused.value) == (
        "the thresholds are not set: put t_high and t_low into configs/clustering.yaml, "
        "or pass --t-high and --t-low"
    )


def test_a_build_with_no_arbiter_is_refused() -> None:
    with pytest.raises(BuildRefused) as refused:
        resolve_values(SETTINGS, LABEL, t_high=0.9, t_low=0.6)

    assert str(refused.value) == (
        "no arbiter is set: put arbiter_stage into configs/clustering.yaml, or pass --arbiter-stage"
    )


def test_thresholds_measured_on_another_embedder_are_refused_when_both_come_from_the_file() -> None:
    config = owners(t_high=0.9, t_low=0.7, measured_on="old/model@000", arbiter_stage="x")

    with pytest.raises(BuildRefused) as refused:
        resolve_values(config, LABEL)

    assert str(refused.value) == (
        "the thresholds of configs/clustering.yaml were measured on old/model@000, "
        f"and the embedder is {LABEL}"
    )
    # With one threshold as a flag the label of the file is not checked.
    assert resolve_values(config, LABEL, t_high=0.92).t_high == 0.92
    assert resolve_values(config, LABEL, t_low=0.6).t_low == 0.6
    with pytest.raises(BuildRefused, match="were measured on no embedder"):
        resolve_values(replace(config, measured_on=None), LABEL)


def test_a_t_low_above_t_high_is_refused() -> None:
    with pytest.raises(BuildRefused, match=r"t_low 0\.9 is above t_high 0\.8"):
        resolve_values(SETTINGS, LABEL, t_high=0.8, t_low=0.9, arbiter_stage="x")


# ------------------------------------------------------------------- the build, stored


class Arbiter(FakeProvider):
    """A fake arbiter that answers a pair by its two sentences.

    ``said`` maps two sentences to ``True``, ``False``, or ``None`` for a call that fails.
    Every other pair gets ``default``.
    """

    def __init__(
        self,
        said: Mapping[tuple[str, str], bool | None] | None = None,
        *,
        default: bool | None = True,
        usage: LLMUsage | None = None,
    ) -> None:
        super().__init__()
        self._said = {frozenset(pair): verdict for pair, verdict in (said or {}).items()}
        self._default = default
        self._usage = usage

    @staticmethod
    def sentences(request: LLMRequest) -> frozenset[str]:
        return frozenset(block.splitlines()[1] for block in request.user.split("\n\n"))

    @property
    def asked(self) -> list[frozenset[str]]:
        return [self.sentences(request) for request in self.requests]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        verdict = self._said.get(self.sentences(request), self._default)
        if verdict is None:
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        answer = FakeAnswer(content=json.dumps({"same": verdict}))
        if self._usage is not None:
            answer.usage = self._usage
        return self.result_for(request, answer)


RELEASE = ("Компания выпустила модель.", "Вышла новая модель компании.", "Модель уже доступна.")
STATEMENT = ("Министр объявил о сборе.", "Сбор вырастет, сказал министр.")
DATES = ("Игра выйдет 3 октября.", "Игра выйдет 26 сентября.")
ORIGIN = ("Сервис открыл доступ.", "Доступ к сервису открыт.")
DIGEST = ("Первая новость подборки.", "Вторая новость подборки.", "Вышла библиотека.")
ALONE = "Ничего похожего."

#: What the arbiter says about the two dates. Every other pair gets a "yes".
SAID = {DATES: False}


@pytest_asyncio.fixture
async def happenings(committing_session: AsyncSession) -> AsyncSession:
    """Three channels, twelve posts and thirteen items. Each story has axes of its own.

    - a release: alpha and beta at 0.92 two hours apart, and gamma a day later at 0.70
      and 0.66 to them;
    - a statement told by two channels that share a link, at 0.62;
    - a date and its change in one channel, at 0.94 and 84 hours apart;
    - a forward and its origin, found through an alias, at 0.30;
    - a post of beta with two items, both near one post of gamma: 0.90 and 0.88;
    - one item that is near nothing.

    alpha and beta have one owner group.
    """
    session = committing_session
    alpha = await add_channel(session, "alpha", "alfa")
    beta = await add_channel(session, "beta")
    gamma = await add_channel(session, "gamma")
    alpha.owner_group = beta.owner_group = "holding"

    release = shaped(3, {(0, 1): 0.92, (0, 2): 0.70, (1, 2): 0.66}, base=0)
    await add_post(session, alpha, 1, (RELEASE[0], release[0]))
    await add_post(session, beta, 1, (RELEASE[1], release[1]), hours=2)
    await add_post(session, gamma, 1, (RELEASE[2], release[2]), hours=30)

    statement = shaped(2, {(0, 1): 0.62}, base=10)
    await add_post(session, alpha, 2, (STATEMENT[0], statement[0]), links=[PAGE])
    await add_post(session, gamma, 2, (STATEMENT[1], statement[1]), hours=20, links=[PAGE])

    dates = shaped(2, {(0, 1): 0.94}, base=20)
    await add_post(session, beta, 3, (DATES[0], dates[0]), hours=1)
    await add_post(session, beta, 4, (DATES[1], dates[1]), hours=85)

    origin = shaped(2, {(0, 1): 0.30}, base=30)
    await add_post(session, alpha, 50, (ORIGIN[0], origin[0]), hours=3)
    await add_post(session, gamma, 5, (ORIGIN[1], origin[1]), hours=4, forward=("Alfa", 50))

    digest = shaped(3, {(0, 2): 0.90, (1, 2): 0.88, (0, 1): 0.62}, base=40)
    await add_post(session, beta, 6, (DIGEST[0], digest[0]), (DIGEST[1], digest[1]), hours=5)
    await add_post(session, gamma, 7, (DIGEST[2], digest[2]), hours=6)

    await add_post(session, alpha, 9, (ALONE, point({50: 1.0})), hours=7)
    await session.commit()
    return session


def cluster_build(
    session: AsyncSession,
    provider: FakeProvider | CachedProvider | None = None,
    *,
    config: ClusteringConfig = SETTINGS,
    t_high: float | None = T_HIGH,
    t_low: float | None = T_LOW,
    arbiter_stage: str | None = ARBITER_STAGE,
    max_usd: Decimal | None = None,
    concurrency: int = 8,
) -> ClusterBuild:
    return ClusterBuild(
        session,
        provider,
        config,
        LABEL,
        routing=Routing.load(),
        t_high=t_high,
        t_low=t_low,
        arbiter_stage=arbiter_stage,
        max_usd=max_usd,
        now=NOW,
        concurrency=concurrency,
    )


async def stored_clusters(session: AsyncSession) -> dict[frozenset[str], dict[str, Any]]:
    """Every stored cluster by the sentences of its items, with its columns and its rows."""
    members: dict[int, dict[str, tuple[str, float | None]]] = {}
    for cluster_id, sentence, reason, similarity in await session.execute(
        select(
            ClusterNews.cluster_id,
            News.canonical_sentence,
            ClusterNews.join_reason,
            ClusterNews.similarity,
        ).join(News, News.id == ClusterNews.news_id)
    ):
        shown = None if similarity is None else round(similarity, 2)
        members.setdefault(cluster_id, {})[sentence] = (reason, shown)
    clusters = {}
    for cluster, url in await session.execute(
        select(Cluster, Post.url).join(Post, Post.id == Cluster.attributed_post_id)
    ):
        clusters[frozenset(members[cluster.id])] = {
            "size": cluster.size,
            "channels": cluster.independent_channels,
            "attributed": url.removeprefix("https://t.me/"),
            "first": cluster.first_published_at,
            "policy": cluster.attribution_policy,
            "score": (cluster.score, cluster.score_config_sha256, cluster.scored_at),
            "created": cluster.created_at,
            "members": members[cluster.id],
        }
    return clusters


EXPECTED_CLUSTERS = {
    frozenset(RELEASE),
    frozenset(STATEMENT),
    frozenset({DATES[0]}),
    frozenset({DATES[1]}),
    frozenset(ORIGIN),
    frozenset({DIGEST[0], DIGEST[2]}),
    frozenset({DIGEST[1]}),
    frozenset({ALONE}),
}


async def test_a_build_writes_the_clusters_and_every_item_is_in_exactly_one(
    happenings: AsyncSession,
) -> None:
    arbiter = Arbiter(SAID)

    report = await cluster_build(happenings, arbiter).run()

    clusters = await stored_clusters(happenings)
    assert set(clusters) == EXPECTED_CLUSTERS
    in_clusters = (
        (await happenings.execute(select(ClusterNews.news_id).order_by(ClusterNews.news_id)))
        .scalars()
        .all()
    )
    all_items = (await happenings.execute(select(News.id).order_by(News.id))).scalars().all()
    assert in_clusters == all_items
    assert len(all_items) == 13

    assert (report.items, report.pairs) == (13, 7)
    assert (report.forward, report.vector) == (1, 3)
    assert (report.arbiter_yes, report.arbiter_sent) == (2, 3)
    assert (report.link_yes, report.link_sent) == (1, 1)
    assert (report.failed, report.not_asked, report.weakest_sent) == (0, 0, 0)
    assert report.stopped == {STOP_ONE_POST: 1}
    assert (report.clusters, report.clusters_of_many, report.largest) == (8, 4, 3)
    assert report.clusters_of_many_channels == 3
    assert (report.calls, report.from_cache) == (4, 0)
    assert report.written is True
    assert report.ok is True
    # The fixed order of asking: by similarity, highest first.
    assert arbiter.asked == [
        frozenset(DATES),
        frozenset({RELEASE[0], RELEASE[2]}),
        frozenset({RELEASE[1], RELEASE[2]}),
        frozenset(STATEMENT),
    ]


async def test_the_rows_of_a_build_hold_the_columns_of_the_design(
    happenings: AsyncSession,
) -> None:
    await cluster_build(happenings, Arbiter(SAID)).run()

    clusters = await stored_clusters(happenings)
    release = clusters[frozenset(RELEASE)]
    assert (release["size"], release["attributed"]) == (3, "alpha/1")
    # Three channels reported it, and alpha and beta have one owner group.
    assert release["channels"] == 2
    assert release["first"] == T0
    assert release["members"] == {
        RELEASE[0]: ("seed", None),
        RELEASE[1]: ("vector", 0.92),
        RELEASE[2]: ("arbiter", 0.70),
    }
    assert clusters[frozenset(STATEMENT)]["members"] == {
        STATEMENT[0]: ("seed", None),
        STATEMENT[1]: ("exact_link", 0.62),
    }
    forwarded = clusters[frozenset(ORIGIN)]
    assert (forwarded["attributed"], forwarded["channels"]) == ("alpha/50", 1)
    assert forwarded["members"][ORIGIN[1]] == ("forward", 0.30)
    digest = clusters[frozenset({DIGEST[0], DIGEST[2]})]
    assert (digest["attributed"], digest["channels"]) == ("beta/6", 2)
    assert digest["members"] == {DIGEST[0]: ("seed", None), DIGEST[2]: ("vector", 0.90)}
    assert clusters[frozenset({DIGEST[1]})]["attributed"] == "beta/6"
    for cluster in clusters.values():
        assert cluster["policy"] == "first_published"
        assert cluster["score"] == (None, None, None)
        assert cluster["created"] == NOW
        assert cluster["size"] == len(cluster["members"])


async def test_every_call_of_the_arbiter_is_logged_against_item_1_of_its_pair(
    happenings: AsyncSession,
) -> None:
    await cluster_build(happenings, Arbiter(SAID)).run()

    calls = (
        await happenings.execute(
            select(LLMCall.stage, LLMCall.ref_table, News.canonical_sentence, LLMCall.status)
            .join(News, News.id == LLMCall.ref_id)
            .order_by(LLMCall.id)
        )
    ).all()
    # Item 1 is the item of the earlier post.
    assert [tuple(call) for call in calls] == [
        (ARBITER_STAGE, "news", DATES[0], "ok"),
        (ARBITER_STAGE, "news", RELEASE[0], "ok"),
        (ARBITER_STAGE, "news", RELEASE[1], "ok"),
        (ARBITER_STAGE, "news", STATEMENT[0], "ok"),
    ]


async def test_a_second_build_writes_the_same_clusters_and_asks_no_model(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    arbiter = Arbiter(SAID)
    cached = CachedProvider(arbiter, routing=Routing.load(), root=tmp_path)
    first = await cluster_build(happenings, cached).run()
    before = await stored_clusters(happenings)
    first_ids = set((await happenings.execute(select(Cluster.id))).scalars().all())

    second = await cluster_build(happenings, cached).run()

    after = await stored_clusters(happenings)
    assert arbiter.calls == 4
    assert (first.calls, first.from_cache) == (4, 0)
    assert (second.calls, second.from_cache, second.cost_usd) == (0, 4, Decimal(0))
    assert {key: value["members"] for key, value in after.items()} == {
        key: value["members"] for key, value in before.items()
    }
    assert set(after) == EXPECTED_CLUSTERS
    # Every build starts from nothing: the rows are new, and so are their numbers.
    second_ids = set((await happenings.execute(select(Cluster.id))).scalars().all())
    assert len(second_ids) == 8
    assert not first_ids & second_ids
    assert second.ok is True


async def test_a_build_changes_no_item(happenings: AsyncSession) -> None:
    before = await table_counts(happenings)

    await cluster_build(happenings, Arbiter(SAID)).run()

    after = await table_counts(happenings)
    changed = {name for name in after if after[name] != before[name]}
    assert changed == {"clusters", "cluster_news", "llm_calls"}
    assert (after["clusters"], after["cluster_news"], after["llm_calls"]) == (8, 13, 4)


async def test_a_no_of_the_arbiter_keeps_two_items_apart(happenings: AsyncSession) -> None:
    said = {DATES: False, (RELEASE[0], RELEASE[2]): False}

    report = await cluster_build(happenings, Arbiter(said)).run()

    clusters = await stored_clusters(happenings)
    # The "yes" for the two later reports would join the third item to a cluster that
    # holds the first, and the arbiter said "no" for those two.
    assert frozenset(RELEASE[:2]) in clusters
    assert frozenset({RELEASE[2]}) in clusters
    assert report.stopped == {STOP_ONE_POST: 1, STOP_NO: 1}
    assert (report.arbiter_yes, report.arbiter_sent) == (1, 3)
    assert report.clusters == 9


async def test_the_build_keeps_what_it_decided_for_the_owners_file(
    happenings: AsyncSession,
) -> None:
    build = cluster_build(happenings, Arbiter(SAID))
    assert build.outcome is None

    report = await build.run()

    outcome = build.outcome
    assert outcome is not None
    assert len(outcome.rows) == report.clusters == len(outcome.joined.clusters)
    assert [stop.reason for stop in outcome.joined.stopped] == [STOP_ONE_POST]
    assert sorted(outcome.answers.values()) == [False, True, True, True]
    assert len(outcome.plan.to_arbiter) == 4


# ------------------------------------------------------------------------------ answers


async def many_pairs(session: AsyncSession, count: int) -> list[tuple[str, str]]:
    """``count`` pairs of two channels at 0.70, each on axes of its own."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    pairs = []
    for number in range(count):
        first, second = f"Событие {number} началось.", f"Началось событие {number}."
        left, right = twins(2 * number, 0.70)
        await add_post(session, alpha, number + 1, (first, left), hours=number)
        await add_post(session, beta, number + 1, (second, right), hours=number + 1)
        pairs.append((first, second))
    await session.commit()
    return pairs


async def test_a_failed_call_is_counted_and_its_pair_does_not_merge(
    happenings: AsyncSession,
) -> None:
    arbiter = Arbiter({DATES: False, STATEMENT: None})

    report = await cluster_build(happenings, arbiter).run()

    # 1 of 4 pairs has no answer: over the 2% of the settings, so nothing is written.
    assert (report.failed, report.not_asked, report.sent) == (1, 0, 4)
    assert report.too_many_unanswered is True
    assert report.written is False
    assert report.ok is False
    assert (report.link_yes, report.link_sent) == (0, 1)
    assert report.clusters == 9
    assert await stored_clusters(happenings) == {}
    failed = (
        await happenings.execute(
            select(LLMCall.status, LLMCall.error).where(LLMCall.status != "ok")
        )
    ).all()
    assert [tuple(row) for row in failed] == [("error", "502")]


async def test_over_the_share_nothing_is_written_and_the_old_rows_stay(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    await cluster_build(happenings, Arbiter(SAID)).run()
    before = await stored_clusters(happenings)
    ids = (await happenings.execute(select(Cluster.id).order_by(Cluster.id))).scalars().all()
    failing = Arbiter({DATES: False, (RELEASE[1], RELEASE[2]): None})
    cached = CachedProvider(failing, routing=Routing.load(), root=tmp_path)

    report = await cluster_build(happenings, cached).run()

    assert (report.failed, report.written, report.ok) == (1, False, False)
    assert await stored_clusters(happenings) == before
    assert (
        await happenings.execute(select(Cluster.id).order_by(Cluster.id))
    ).scalars().all() == ids

    # A failed call is not cached: the next build asks that pair again, and only that one.
    asked_before = failing.calls
    again = await cluster_build(happenings, cached).run()
    assert failing.calls == asked_before + 1
    assert failing.asked[-1] == frozenset({RELEASE[1], RELEASE[2]})
    assert (again.from_cache, again.calls, again.failed) == (3, 1, 1)


async def test_at_the_share_or_under_it_the_rows_are_written_and_the_build_is_not_ok(
    committing_session: AsyncSession,
) -> None:
    pairs = await many_pairs(committing_session, 50)

    report = await cluster_build(committing_session, Arbiter({pairs[7]: None})).run()

    # 1 of 50 is 2%: not over the limit.
    assert (report.sent, report.failed) == (50, 1)
    assert report.too_many_unanswered is False
    assert report.written is True
    assert report.ok is False
    clusters = await stored_clusters(committing_session)
    assert len(clusters) == 51
    assert frozenset({pairs[7][0]}) in clusters
    assert frozenset({pairs[7][1]}) in clusters
    assert frozenset(pairs[8]) in clusters


async def test_two_failed_calls_of_fifty_are_over_the_share(
    committing_session: AsyncSession,
) -> None:
    pairs = await many_pairs(committing_session, 50)

    report = await cluster_build(
        committing_session, Arbiter({pairs[7]: None, pairs[30]: None})
    ).run()

    assert (report.sent, report.failed) == (50, 2)
    assert (report.too_many_unanswered, report.written, report.ok) == (True, False, False)
    assert await stored_clusters(committing_session) == {}


async def test_the_ceiling_leaves_the_same_pairs_unasked_on_two_runs(
    committing_session: AsyncSession,
) -> None:
    await many_pairs(committing_session, 20)
    # One call costs $0.000224 on the price row of the stage, so the sixth one is over.
    ceiling = Decimal("0.0012")

    runs = []
    for _ in range(2):
        arbiter = Arbiter()
        build = cluster_build(committing_session, arbiter, max_usd=ceiling, concurrency=4)
        runs.append((await build.run(), arbiter.asked))

    (first, first_asked), (second, second_asked) = runs
    # The pairs go in chunks of four. The second chunk passes the ceiling, and no third
    # chunk starts.
    assert len(first_asked) == 8
    assert first_asked == second_asked
    assert (first.calls, first.not_asked, first.failed) == (8, 12, 0)
    assert first.budget_exceeded is True
    assert (first.arbiter_yes, first.arbiter_sent) == (8, 20)
    assert (second.calls, second.not_asked) == (8, 12)
    assert first.written is False
    assert await stored_clusters(committing_session) == {}


async def test_at_the_ceiling_a_weakest_pair_is_not_asked_and_the_join_is_stopped(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    gamma = await add_channel(committing_session, "gamma")
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})
    await add_post(committing_session, alpha, 1, ("Первое сообщение.", vectors[0]))
    await add_post(committing_session, beta, 1, ("Второе сообщение.", vectors[1]), hours=1)
    await add_post(committing_session, gamma, 1, ("Третье сообщение.", vectors[2]), hours=2)
    await committing_session.commit()
    arbiter = Arbiter()

    report = await cluster_build(committing_session, arbiter, max_usd=Decimal("0.0001")).run()

    # The one call of the table spends the ceiling. The weakest pair is then sent to the
    # arbiter and not asked.
    assert arbiter.calls == 1
    assert (report.arbiter_yes, report.arbiter_sent, report.weakest_sent) == (1, 1, 1)
    assert (report.failed, report.not_asked, report.sent) == (0, 1, 2)
    assert report.stopped == {STOP_NO_ANSWER: 1}
    assert report.written is False


async def test_the_weakest_pair_is_asked_through_the_provider_and_logged(
    committing_session: AsyncSession,
) -> None:
    alpha = await add_channel(committing_session, "alpha")
    beta = await add_channel(committing_session, "beta")
    gamma = await add_channel(committing_session, "gamma")
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})
    await add_post(committing_session, alpha, 1, ("Первое сообщение.", vectors[0]))
    await add_post(committing_session, beta, 1, ("Второе сообщение.", vectors[1]), hours=1)
    await add_post(committing_session, gamma, 1, ("Третье сообщение.", vectors[2]), hours=2)
    await committing_session.commit()
    arbiter = Arbiter({("Первое сообщение.", "Третье сообщение."): False})

    report = await cluster_build(committing_session, arbiter).run()

    assert arbiter.asked == [
        frozenset({"Второе сообщение.", "Третье сообщение."}),
        frozenset({"Первое сообщение.", "Третье сообщение."}),
    ]
    assert (report.arbiter_yes, report.arbiter_sent, report.weakest_sent) == (1, 1, 1)
    assert (report.calls, report.sent, report.no_answer) == (2, 2, 0)
    assert report.stopped == {STOP_WEAKEST: 1}
    assert (report.written, report.ok) == (True, True)
    clusters = await stored_clusters(committing_session)
    assert set(clusters) == {
        frozenset({"Первое сообщение.", "Второе сообщение."}),
        frozenset({"Третье сообщение."}),
    }
    logged = (
        await committing_session.execute(select(func.count()).select_from(LLMCall))
    ).scalar_one()
    assert logged == 2


def test_the_share_of_pairs_with_no_answer_is_counted_over_every_pair_that_was_sent() -> None:
    def report(**counts: int) -> ClusterReport:
        return ClusterReport(
            label=LABEL,
            stage=ARBITER_STAGE,
            t_high=T_HIGH,
            t_low=T_LOW,
            max_gap_days=10,
            max_unanswered_share=0.02,
            **counts,
        )

    assert report().too_many_unanswered is False
    assert report(arbiter_sent=100, failed=2).too_many_unanswered is False
    assert report(arbiter_sent=100, failed=3).too_many_unanswered is True
    assert report(arbiter_sent=90, link_sent=5, weakest_sent=5, not_asked=2).no_answer == 2
    assert report(arbiter_sent=90, link_sent=5, weakest_sent=5, not_asked=2).sent == 100
    assert report(arbiter_sent=90, link_sent=5, weakest_sent=4, failed=1, not_asked=1).sent == 99
    assert (
        report(
            arbiter_sent=90, link_sent=5, weakest_sent=4, failed=1, not_asked=1
        ).too_many_unanswered
        is True
    )


# ----------------------------------------------------------------------------- refusals


async def test_an_item_with_no_vector_stops_the_build_at_its_start(
    happenings: AsyncSession,
) -> None:
    channel = (
        await happenings.execute(select(Channel).where(Channel.username == "alpha"))
    ).scalar_one()
    await add_post(
        happenings, channel, 99, ("Вектор другой модели.", point({60: 1.0})), label="old/model@000"
    )
    await happenings.commit()
    arbiter = Arbiter()

    with pytest.raises(BuildRefused) as refused:
        await cluster_build(happenings, arbiter).run()

    assert str(refused.value) == f"1 item(s) have no vector under {LABEL}: run `embed run` first"
    assert arbiter.calls == 0
    assert await stored_clusters(happenings) == {}


async def test_the_refusals_come_in_the_order_of_the_design(happenings: AsyncSession) -> None:
    arbiter = Arbiter()

    async def refusal(**flags: Any) -> str:
        with pytest.raises(BuildRefused) as refused:
            await cluster_build(happenings, arbiter, **flags).run()
        return str(refused.value)

    assert (await refusal(t_high=None, t_low=None, arbiter_stage=None)).startswith(
        "the thresholds are not set"
    )
    assert (await refusal(arbiter_stage=None)).startswith("no arbiter is set")
    measured = replace(
        SETTINGS, t_high=0.9, t_low=0.7, measured_on="old/model@000", arbiter_stage=ARBITER_STAGE
    )
    assert (await refusal(config=measured, t_high=None, t_low=None)).startswith(
        "the thresholds of configs/clustering.yaml were measured on old/model@000"
    )
    assert await refusal(arbiter_stage="no_such_stage") == (
        "no stage 'no_such_stage' in configs/models.yaml"
    )
    assert arbiter.calls == 0
    assert await stored_clusters(happenings) == {}


@pytest.mark.parametrize("column", ["window_start", "window_end"])
async def test_a_schema_that_still_has_a_window_column_is_refused(
    happenings: AsyncSession, column: str
) -> None:
    # A scratch schema keeps the shape of the day it was made. The column is added here
    # inside the transaction of the test, which is rolled back.
    await happenings.execute(text(f"ALTER TABLE clusters ADD COLUMN {column} timestamptz"))
    arbiter = Arbiter()

    with pytest.raises(BuildRefused) as refused:
        await cluster_build(happenings, arbiter).run()
    with pytest.raises(BuildRefused):
        await cluster_build(happenings).run(dry_run=True)

    assert str(refused.value) == (
        f'"public".clusters still has the column {column}: '
        'see docs/epics/clustering.md, "The two window columns"'
    )
    assert arbiter.calls == 0


# ------------------------------------------------------------------------------ dry run


async def test_a_dry_run_counts_and_prices_the_pairs_and_asks_and_writes_nothing(
    happenings: AsyncSession,
) -> None:
    before = await table_counts(happenings)
    build = cluster_build(happenings, None)

    report = await build.run(dry_run=True)

    assert report.dry_run is True
    assert (report.items, report.pairs, report.forward, report.vector) == (13, 7, 1, 3)
    assert (report.arbiter_sent, report.link_sent) == (3, 1)
    assert (report.calls, report.written, report.ok) == (0, False, True)
    # No call of the stage is logged, so the price table gives the estimate: four
    # prompts by their characters, and ten output tokens each.
    assert report.measured_calls == 0
    assert report.thinks is False
    routing = Routing.load()
    model = routing.stage(ARBITER_STAGE).model
    system = arbiter_request(made_pair(0.9), {1: post(1), 2: post(2, BETA)}, ARBITER).system
    assert Decimal("0.00005") < report.estimate_usd < Decimal("0.0005")
    assert report.estimate_usd > 4 * routing.price(
        model, LLMUsage(input_tokens=int(len(system) / 2.4), output_tokens=10)
    )
    assert report.per_call_usd == report.estimate_usd / 4
    assert build.outcome is None
    assert await table_counts(happenings) == before


async def test_a_dry_run_takes_the_cost_of_a_call_from_the_logged_calls_of_the_stage(
    happenings: AsyncSession,
) -> None:
    def call(stage: str, cost: str, *, from_cache: bool = False, status: str = "ok") -> LLMCall:
        return LLMCall(
            stage=stage,
            model="some/model",
            cost_usd=cost,
            from_cache=from_cache,
            status=status,
            created_at=NOW,
        )

    happenings.add_all(
        [
            call(ARBITER_STAGE, "0.0020"),
            call(ARBITER_STAGE, "0.0030"),
            # Not counted: a cache hit, a failed call, and a call of another stage.
            call(ARBITER_STAGE, "0", from_cache=True),
            call(ARBITER_STAGE, "0.0500", status="error"),
            call("group_judge", "0.0900"),
        ]
    )
    await happenings.flush()

    report = await cluster_build(happenings, None).run(dry_run=True)

    assert report.measured_calls == 2
    assert report.per_call_usd == Decimal("0.0025")
    assert report.estimate_usd == Decimal("0.0100")


async def test_a_dry_run_says_when_the_stage_thinks(happenings: AsyncSession) -> None:
    report = await cluster_build(happenings, None, arbiter_stage="group_judge").run(dry_run=True)

    assert (report.stage, report.thinks, report.measured_calls) == ("group_judge", True, 0)


async def test_a_build_that_is_no_dry_run_needs_a_provider(happenings: AsyncSession) -> None:
    with pytest.raises(RuntimeError, match="needs a provider"):
        await cluster_build(happenings, None).run()


# -------------------------------------------------------------------- the build command


class _Transport:
    async def aclose(self) -> None:
        return None


def run_build_over(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    arbiter: FakeProvider,
    config: ClusteringConfig = SETTINGS,
) -> None:
    """Point `cmd_cluster_build` at the test session, at a fake arbiter, and at ``config``
    in place of `configs/clustering.yaml`. The committed file holds the two-model arbiter
    (ADR-191), and a build of one model needs a file without a middle stage (ADR-190)."""

    def load(cls: type[ClusteringConfig], path: Path | None = None) -> ClusteringConfig:
        return config

    monkeypatch.setattr(ClusteringConfig, "load", classmethod(load))

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (arbiter, _Transport())
    )


async def test_the_build_command_prints_the_report_and_exits_zero(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_build_over(happenings, monkeypatch, Arbiter(SAID))

    assert await cmd_cluster_build(None, T_HIGH, T_LOW, ARBITER_STAGE, False, None) == 0

    lines = capsys.readouterr().out.splitlines()
    # A join that was stopped goes to the log, with its reason and the two sentences.
    (logged,) = lines[:-8]
    assert "cluster_join_stopped" in logged
    assert "reason='one post'" in logged
    assert "similarity=0.88" in logged
    # The time of the build is the last line, and it changes from run to run.
    assert re.fullmatch(r"time: \d+\.\ds", lines[-1])
    assert lines[-8:-1] == [
        "items: 13 with a vector; pairs within 10 days: 7 at 0.60 or more",
        "merges: 1 forward, 3 vector, 2 of 3 by the arbiter, 1 of 1 by a link",
        "no answer: 0 failed, 0 not asked",
        'joins stopped: 1 for one post, 0 for a "no", 0 for the weakest pair, 0 for no answer',
        "clusters: 8, 4 with 2 or more items, largest 3, 3 with 2 or more channels",
        "model calls: 4 for $0.0009, 0 from the cache",
        # The bill equals the table cost, so no pair is named (ADR-146).
        "billed $0.0009",
    ]
    assert len(await stored_clusters(happenings)) == 8


async def test_the_build_command_says_when_nothing_was_written_and_exits_one(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_build_over(happenings, monkeypatch, Arbiter({DATES: False, STATEMENT: None}))

    assert await cmd_cluster_build(None, T_HIGH, T_LOW, ARBITER_STAGE, False, None) == 1

    # The log lines of the failed call and of the stopped join come first.
    report = [line for line in capsys.readouterr().out.splitlines() if "cluster_" not in line]
    lines = report[-9:]
    assert lines[1] == "merges: 1 forward, 3 vector, 2 of 3 by the arbiter, 0 of 1 by a link"
    assert lines[2] == "no answer: 1 failed, 0 not asked"
    assert lines[-1] == (
        "nothing was written: 1 of 4 pairs have no answer (25.0%), and the limit is 2%"
    )
    assert await stored_clusters(happenings) == {}


async def test_the_build_command_with_no_values_is_refused_with_one_line(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    arbiter = Arbiter()
    run_build_over(happenings, monkeypatch, arbiter)

    # Settings with no threshold.
    assert await cmd_cluster_build(None, None, None, None, False, None) == 1

    assert capsys.readouterr().out.splitlines() == [
        "the thresholds are not set: put t_high and t_low into configs/clustering.yaml, "
        "or pass --t-high and --t-low"
    ]
    assert arbiter.calls == 0


async def test_the_dry_run_command_builds_no_provider_and_prints_the_estimate(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_build_over(happenings, monkeypatch, Arbiter())

    def no_provider(routing: Routing, concurrency: int) -> None:
        raise AssertionError("a dry run must not build a provider")

    monkeypatch.setattr("meshbowl.cli.build_llm_provider", no_provider)

    assert await cmd_cluster_build(None, T_HIGH, T_LOW, "group_judge", True, None) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[:3] == [
        "items: 13 with a vector; pairs within 10 days: 7 at 0.60 or more",
        "merges: 1 forward, 3 vector",
        "to the arbiter: 4 pairs, 3 by similarity and 1 by a link",
    ]
    assert lines[3].startswith("estimated cost: $0.0")
    assert lines[3].endswith(", from the price table: no paid call of group_judge is in llm_calls")
    assert lines[4:] == [
        "group_judge thinks, and its thinking tokens are not in this estimate",
        "the calls of the weakest-pair check come on top",
    ]
    assert await stored_clusters(happenings) == {}


class DecisionArbiter(Arbiter):
    """A fake decision arbiter: 0.7 for a "yes" of ``said``, 0.3 for a "no"."""

    async def complete(self, request: LLMRequest) -> LLMResult:
        assert request.schema == DECISION_SCHEMA
        self.requests.append(request)
        verdict = self._said.get(self.sentences(request), self._default)
        if verdict is None:
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        return self.result_for(
            request, FakeAnswer(content=json.dumps({"noul": 0.7 if verdict else 0.3}))
        )


DECISION_STAGE = "arbiter_probe_jev113"


async def test_a_build_with_a_decision_arbiter_writes_the_clusters_and_replays_free(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    arbiter = DecisionArbiter(SAID)
    cached = CachedProvider(arbiter, routing=Routing.load(), root=tmp_path / "cache")

    # The committed file holds no cut (ADR-190), so this one does.
    config = replace(SETTINGS, arbiter_cut=0.5)

    first = await cluster_build(
        happenings, cached, config=config, arbiter_stage=DECISION_STAGE
    ).run()
    clusters = await stored_clusters(happenings)
    second = await cluster_build(
        happenings, cached, config=config, arbiter_stage=DECISION_STAGE
    ).run()

    # The cut of the file, 0.5: the same answers, so the same clusters as a chat arbiter.
    assert first.cut == second.cut == 0.5
    assert set(clusters) == EXPECTED_CLUSTERS
    assert (first.arbiter_yes, first.link_yes, first.calls) == (2, 1, 4)
    # The second build asks no model and writes the same clusters.
    assert arbiter.calls == 4
    assert (second.calls, second.from_cache) == (0, 4)
    assert set(await stored_clusters(happenings)) == EXPECTED_CLUSTERS


async def test_another_cut_on_the_same_cache_asks_no_model(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    arbiter = DecisionArbiter(SAID)
    cached = CachedProvider(arbiter, routing=Routing.load(), root=tmp_path / "cache")
    await ClusterBuild(
        happenings,
        cached,
        SETTINGS,
        LABEL,
        t_high=T_HIGH,
        t_low=T_LOW,
        arbiter_stage=DECISION_STAGE,
        arbiter_cut=0.5,
        now=NOW,
    ).run()

    report = await ClusterBuild(
        happenings,
        cached,
        SETTINGS,
        LABEL,
        t_high=T_HIGH,
        t_low=T_LOW,
        arbiter_stage=DECISION_STAGE,
        arbiter_cut=0.8,
        now=NOW,
    ).run()

    # Every answer is 0.7 or 0.3, so at 0.8 each is a "no".
    assert report.cut == 0.8
    assert (report.arbiter_yes, report.link_yes) == (0, 0)
    assert (arbiter.calls, report.calls) == (4, 0)


async def test_an_arbiter_cut_with_a_chat_arbiter_is_refused_at_the_start(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    arbiter = Arbiter(SAID)
    run_build_over(happenings, monkeypatch, arbiter)

    assert await cmd_cluster_build(None, T_HIGH, T_LOW, ARBITER_STAGE, False, None, 0.5) == 1

    assert capsys.readouterr().out.splitlines() == [
        f"--arbiter-cut is read only for a decision model, and {ARBITER_STAGE} calls a chat model"
    ]
    assert arbiter.calls == 0
    assert await stored_clusters(happenings) == {}


@pytest.mark.parametrize("cut", [0.0, 1.0, 1.5])
async def test_a_cut_outside_0_and_1_is_refused(happenings: AsyncSession, cut: float) -> None:
    arbiter = DecisionArbiter(SAID)
    build = ClusterBuild(
        happenings,
        arbiter,
        SETTINGS,
        LABEL,
        t_high=T_HIGH,
        t_low=T_LOW,
        arbiter_stage=DECISION_STAGE,
        arbiter_cut=cut,
    )

    with pytest.raises(BuildRefused, match="not above 0 and under 1"):
        await build.run()
    assert arbiter.calls == 0


async def test_the_report_of_a_build_with_a_decision_arbiter_names_the_cut(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_build_over(happenings, monkeypatch, DecisionArbiter(SAID))

    assert await cmd_cluster_build(None, T_HIGH, T_LOW, DECISION_STAGE, False, None, 0.6) == 0

    lines = capsys.readouterr().out.splitlines()
    assert (
        "merges: 1 forward, 3 vector, 2 of 3 by the arbiter at the cut 0.60, 1 of 1 by a link"
        in lines
    )


def test_the_report_lines_of_a_build_read_as_the_design_shows_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = ClusterReport(
        label=LABEL,
        stage=ARBITER_STAGE,
        t_high=0.85,
        t_low=0.5,
        max_gap_days=10,
        max_unanswered_share=0.02,
        items=1566,
        pairs=3120,
        forward=20,
        vector=338,
        arbiter_sent=770,
        arbiter_yes=212,
        link_sent=98,
        link_yes=31,
        weakest_sent=12,
        failed=31,
        stopped={STOP_ONE_POST: 3, STOP_NO: 5, STOP_WEAKEST: 4},
        clusters=1104,
        clusters_of_many=231,
        largest=9,
        clusters_of_many_channels=180,
        calls=880,
        cost_usd=Decimal("0.0421"),
    )

    _print_cluster_build(report)

    assert capsys.readouterr().out.splitlines() == [
        "items: 1566 with a vector; pairs within 10 days: 3120 at 0.50 or more",
        "merges: 20 forward, 338 vector, 212 of 770 by the arbiter, 31 of 98 by a link",
        "no answer: 31 failed, 0 not asked",
        'joins stopped: 3 for one post, 5 for a "no", 4 for the weakest pair, 0 for no answer',
        "clusters: 1104, 231 with 2 or more items, largest 9, 180 with 2 or more channels",
        "model calls: 880 for $0.0421, 0 from the cache",
        "billed $0.0000",
        "time: 0.0s",
        "nothing was written: 31 of 880 pairs have no answer (3.5%), and the limit is 2%",
    ]


def test_a_dry_run_with_measured_calls_prints_the_mean_it_used(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = ClusterReport(
        label=LABEL,
        stage="arbiter_probe_gemini38",
        t_high=0.85,
        t_low=0.7,
        max_gap_days=10,
        max_unanswered_share=0.02,
        dry_run=True,
        items=1566,
        pairs=1100,
        forward=9,
        vector=338,
        arbiter_sent=770,
        link_sent=98,
        estimate_usd=Decimal("2.2568"),
        per_call_usd=Decimal("0.0026"),
        measured_calls=219,
        thinks=True,
    )

    _print_cluster_build(report)

    assert capsys.readouterr().out.splitlines() == [
        "items: 1566 with a vector; pairs within 10 days: 1100 at 0.70 or more",
        "merges: 9 forward, 338 vector",
        "to the arbiter: 868 pairs, 770 by similarity and 98 by a link",
        "estimated cost: $2.2568, at $0.002600 a call: "
        "the mean of 219 paid calls of arbiter_probe_gemini38 in llm_calls",
        "the calls of the weakest-pair check come on top",
    ]


def test_the_parser_takes_the_options_of_cluster_build() -> None:
    parser = build_parser()

    bare = parser.parse_args(["cluster", "build"])
    assert (bare.schema, bare.t_high, bare.t_low, bare.arbiter_stage) == (None, None, None, None)
    assert (bare.dry_run, bare.max_usd) == (False, None)
    full = parser.parse_args(
        [
            "cluster",
            "build",
            "--schema",
            "canon_v6",
            "--t-high",
            "0.9",
            "--t-low",
            "0.65",
            "--arbiter-stage",
            "dedup_arbiter",
            "--dry-run",
            "--max-usd",
            "3.5",
        ]
    )
    assert (full.cluster_command, full.schema) == ("build", "canon_v6")
    assert (full.t_high, full.t_low, full.arbiter_stage) == (0.9, 0.65, "dedup_arbiter")
    assert (full.dry_run, full.max_usd) == (True, Decimal("3.5"))


async def test_one_decision_model_with_no_cut_anywhere_is_refused(
    happenings: AsyncSession,
) -> None:
    arbiter = DecisionArbiter(SAID)

    # The committed file holds no cut, and no flag gives one (ADR-190).
    with pytest.raises(BuildRefused) as refused:
        await cluster_build(happenings, arbiter, arbiter_stage=DECISION_STAGE).run()

    assert str(refused.value) == (
        f"{DECISION_STAGE} calls a decision model and no cut is set: put arbiter_cut into "
        "configs/clustering.yaml, or pass --arbiter-cut or --middle-stage"
    )
    assert arbiter.calls == 0


# ------------------------------------------------------------------ the two-model arbiter
#
# docs/epics/two-model-arbiter.md, "Testing" (ADR-186 to ADR-190). The decision model
# and the chat model are one fake provider, which tells them apart by the schema.

FIRST_STAGE = "arbiter_probe_jev113"
SECOND_STAGE = "arbiter_probe_qwen38_thinking"
#: A chat answer that the output cap cut off.
CUT_OFF = "cut off"


class TwoModels(FakeProvider):
    """A fake decision model and a fake chat model.

    ``probability`` maps two sentences to the probability of the decision model, or to
    ``None`` for a failed call; every other pair gets ``default``. ``said`` maps two
    sentences to the answer of the chat model: ``True``, ``False``, ``None`` for a failed
    call, or :data:`CUT_OFF`; every other pair gets a "yes".
    """

    def __init__(
        self,
        probability: Mapping[tuple[str, str], float | None] | None = None,
        said: Mapping[tuple[str, str], bool | str | None] | None = None,
        *,
        default: float = 0.9,
    ) -> None:
        super().__init__()
        self._probability = {frozenset(pair): value for pair, value in (probability or {}).items()}
        self._said = {frozenset(pair): verdict for pair, verdict in (said or {}).items()}
        self._default = default

    def asked(self, stage: str | None = None) -> list[frozenset[str]]:
        return [
            Arbiter.sentences(request)
            for request in self.requests
            if stage is None or request.stage == stage
        ]

    @property
    def order(self) -> list[tuple[str, frozenset[str]]]:
        return [(request.stage, Arbiter.sentences(request)) for request in self.requests]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        pair = Arbiter.sentences(request)
        if request.schema == DECISION_SCHEMA:
            value = self._probability.get(pair, self._default)
            if value is None:
                return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
            return self.result_for(request, FakeAnswer(content=json.dumps({"noul": value})))
        verdict = self._said.get(pair, True)
        if verdict is None:
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        if verdict == CUT_OFF:
            cut_off = FakeAnswer(
                content='{"same": tr', status="error", error="response hit the 6000-token cap"
            )
            return self.result_for(request, cut_off)
        return self.result_for(request, FakeAnswer(content=json.dumps({"same": verdict})))


#: The first answers of the happenings: the dates "no", the first two release pairs in the
#: middle and over it, and the call about the statement fails.
PROBABILITY: dict[tuple[str, str], float | None] = {
    DATES: 0.1,
    (RELEASE[0], RELEASE[2]): 0.5,
    (RELEASE[1], RELEASE[2]): 0.85,
    STATEMENT: None,
}


def two_models(
    session: AsyncSession,
    provider: FakeProvider | CachedProvider | None = None,
    *,
    config: ClusteringConfig = SETTINGS,
    t_low: float | None = T_LOW,
    arbiter_stage: str | None = FIRST_STAGE,
    arbiter_cut: float | None = None,
    middle_stage: str | None = SECOND_STAGE,
    middle_low: float | None = None,
    middle_high: float | None = None,
    max_usd: Decimal | None = None,
    concurrency: int = 8,
    cache_root: Path | None = None,
    gold_file: Path | None = None,
) -> ClusterBuild:
    return ClusterBuild(
        session,
        provider,
        config,
        LABEL,
        routing=Routing.load(),
        t_high=T_HIGH,
        t_low=t_low,
        arbiter_stage=arbiter_stage,
        arbiter_cut=arbiter_cut,
        middle_stage=middle_stage,
        middle_low=middle_low,
        middle_high=middle_high,
        max_usd=max_usd,
        now=NOW,
        concurrency=concurrency,
        cache_root=cache_root,
        gold_file=gold_file,
    )


def answer_of(build: ClusterBuild, sentences: tuple[str, str]) -> bool | None:
    """The answer the last run of ``build`` holds for the pair of two sentences."""
    outcome = build.outcome
    assert outcome is not None
    wanted = frozenset(sentences)
    for spot, answer in outcome.answers.items():
        pair = outcome.space.pair(spot)
        if frozenset({pair.a.sentence, pair.b.sentence}) == wanted:
            return answer
    raise AssertionError(f"no answer for {sentences}")


def call_cost(stage: str) -> Decimal:
    """What one call of the fakes costs on the price row of ``stage``."""
    routing = Routing.load()
    return routing.price(routing.stage(stage).model, FAKE_USAGE)


async def test_two_models_answer_by_the_zone_and_write_the_clusters(
    happenings: AsyncSession,
) -> None:
    provider = TwoModels(PROBABILITY)
    build = two_models(happenings, provider)

    report = await build.run()

    assert set(await stored_clusters(happenings)) == EXPECTED_CLUSTERS
    # Every first call, in the fixed order of the build, then the second calls in the
    # same order: the pair in the middle, and the pair whose first call failed.
    assert provider.order == [
        (FIRST_STAGE, frozenset(DATES)),
        (FIRST_STAGE, frozenset({RELEASE[0], RELEASE[2]})),
        (FIRST_STAGE, frozenset({RELEASE[1], RELEASE[2]})),
        (FIRST_STAGE, frozenset(STATEMENT)),
        (SECOND_STAGE, frozenset({RELEASE[0], RELEASE[2]})),
        (SECOND_STAGE, frozenset(STATEMENT)),
    ]
    assert (report.middle_stage, report.middle_low, report.middle_high, report.cut) == (
        SECOND_STAGE,
        0.2,
        0.8,
        None,
    )
    assert (report.arbiter_yes, report.arbiter_sent, report.link_yes, report.link_sent) == (
        2,
        3,
        1,
        1,
    )
    assert (report.middle, report.fallback) == (1, 1)
    assert (report.failed, report.not_asked, report.second_failed, report.second_not_asked) == (
        0,
        0,
        0,
        0,
    )
    assert (report.written, report.ok) == (True, True)
    assert report.calls == 6
    assert {stage: calls.calls for stage, calls in report.stages.items()} == {
        FIRST_STAGE: 4,
        SECOND_STAGE: 2,
    }
    assert report.stages[FIRST_STAGE].cost_usd == 4 * call_cost(FIRST_STAGE)
    assert report.stages[SECOND_STAGE].cost_usd == 2 * call_cost(SECOND_STAGE)
    assert report.seconds > 0
    assert report.seconds >= report.first_seconds + report.second_seconds
    # Each call is a row of its own stage.
    stages = (await happenings.execute(select(LLMCall.stage).order_by(LLMCall.id))).scalars().all()
    assert stages == [FIRST_STAGE] * 4 + [SECOND_STAGE] * 2

    # What the owner's file needs: the probability of each first answer, and why the
    # second model answered a pair.
    outcome = build.outcome
    assert outcome is not None
    by_sentences = {
        frozenset({outcome.space.pair(spot).a.sentence, outcome.space.pair(spot).b.sentence}): (
            value
        )
        for spot, value in outcome.probabilities.items()
    }
    assert by_sentences == {
        frozenset(DATES): 0.1,
        frozenset({RELEASE[0], RELEASE[2]}): 0.5,
        frozenset({RELEASE[1], RELEASE[2]}): 0.85,
    }
    second = {
        frozenset({outcome.space.pair(spot).a.sentence, outcome.space.pair(spot).b.sentence}): why
        for spot, why in outcome.second.items()
    }
    assert second == {
        frozenset({RELEASE[0], RELEASE[2]}): MIDDLE,
        frozenset(STATEMENT): FALLBACK,
    }


@pytest.mark.parametrize(
    ("probability", "answer", "asks_second"),
    [
        (0.8, True, False),
        (0.95, True, False),
        (0.2, False, False),
        (0.05, False, False),
        (0.79, False, True),
        (0.21, False, True),
        (0.5, False, True),
    ],
)
async def test_the_high_number_is_a_yes_the_low_a_no_and_only_the_middle_asks_the_chat_model(
    happenings: AsyncSession, probability: float, answer: bool, asks_second: bool
) -> None:
    pair = (RELEASE[0], RELEASE[2])
    # The chat model says "no", so a "yes" can only come from the first model.
    provider = TwoModels({**PROBABILITY, STATEMENT: 0.9, pair: probability}, {pair: False})
    build = two_models(happenings, provider)

    report = await build.run()

    assert answer_of(build, pair) is answer
    assert (frozenset(pair) in provider.asked(SECOND_STAGE)) is asks_second
    assert report.middle == int(asks_second)


@pytest.mark.parametrize("said", [False, True])
async def test_a_failed_first_call_asks_the_chat_model(
    happenings: AsyncSession, said: bool
) -> None:
    provider = TwoModels(PROBABILITY, {STATEMENT: said})
    build = two_models(happenings, provider)

    report = await build.run()

    assert answer_of(build, STATEMENT) is said
    assert (report.fallback, report.link_yes) == (1, int(said))
    assert (report.failed, report.second_failed) == (0, 0)


@pytest.mark.parametrize("verdict", [None, CUT_OFF])
async def test_a_failed_or_cut_off_chat_answer_is_no_answer(
    happenings: AsyncSession, verdict: str | None
) -> None:
    pair = (RELEASE[0], RELEASE[2])
    provider = TwoModels({**PROBABILITY, STATEMENT: 0.9}, {pair: verdict})
    build = two_models(happenings, provider)

    report = await build.run()

    assert answer_of(build, pair) is None
    assert (report.failed, report.not_asked, report.second_failed, report.second_not_asked) == (
        0,
        0,
        1,
        0,
    )
    # 1 of 4 pairs with no answer is over the 2% of the settings (ADR-173).
    assert (report.no_answer, report.written, report.ok) == (1, False, False)
    assert await stored_clusters(happenings) == {}


async def three_posts(session: AsyncSession) -> tuple[str, str, str]:
    """Three posts of three channels: 0.90 for the first two, 0.75 for the last two, and
    0.45 for the first and the last, the weakest pair under ``t_low``."""
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    gamma = await add_channel(session, "gamma")
    vectors = shaped(3, {(0, 1): 0.90, (1, 2): 0.75, (0, 2): 0.45})
    sentences = ("Первое сообщение.", "Второе сообщение.", "Третье сообщение.")
    await add_post(session, alpha, 1, (sentences[0], vectors[0]))
    await add_post(session, beta, 1, (sentences[1], vectors[1]), hours=1)
    await add_post(session, gamma, 1, (sentences[2], vectors[2]), hours=2)
    await session.commit()
    return sentences


async def test_a_weakest_pair_asks_the_first_model_then_the_second(
    committing_session: AsyncSession,
) -> None:
    first, second, third = await three_posts(committing_session)
    provider = TwoModels({(second, third): 0.5, (first, third): 0.5}, {(first, third): False})

    report = await two_models(committing_session, provider).run()

    # Both steps of the table come before the weakest pair, which is asked one at a time.
    assert provider.order == [
        (FIRST_STAGE, frozenset({second, third})),
        (SECOND_STAGE, frozenset({second, third})),
        (FIRST_STAGE, frozenset({first, third})),
        (SECOND_STAGE, frozenset({first, third})),
    ]
    assert (report.weakest_sent, report.middle, report.fallback) == (1, 2, 0)
    assert report.stopped == {STOP_WEAKEST: 1}
    assert (report.written, report.ok) == (True, True)


async def test_a_weakest_pair_asks_no_second_model_outside_the_middle(
    committing_session: AsyncSession,
) -> None:
    first, second, third = await three_posts(committing_session)
    provider = TwoModels({(first, third): 0.9})

    report = await two_models(committing_session, provider).run()

    assert provider.asked(SECOND_STAGE) == []
    assert report.stopped == {}
    assert set(await stored_clusters(committing_session)) == {frozenset({first, second, third})}


async def test_the_ceiling_between_the_two_calls_of_a_weakest_pair_leaves_it_with_no_answer(
    committing_session: AsyncSession,
) -> None:
    first, second, third = await three_posts(committing_session)
    provider = TwoModels({(first, third): 0.5})
    # The call of the table fits under it. The first call of the weakest pair starts,
    # because the ceiling is not reached before it, and spends it.
    ceiling = call_cost(FIRST_STAGE) * Decimal("1.5")

    report = await two_models(committing_session, provider, max_usd=ceiling).run()

    assert provider.order == [
        (FIRST_STAGE, frozenset({second, third})),
        (FIRST_STAGE, frozenset({first, third})),
    ]
    assert report.budget_exceeded is True
    assert (report.middle, report.second_not_asked, report.not_asked) == (1, 1, 0)
    assert report.stopped == {STOP_NO_ANSWER: 1}
    assert report.written is False


@pytest.mark.parametrize(
    ("ceiling", "first_asked", "second_asked"),
    [
        # The second chunk of first calls passes it: 12 pairs get no first call, and the
        # 8 in the middle no second call.
        (lambda first, second: first * 6, 8, 0),
        # Every first call fits; the first chunk of second calls passes it.
        (lambda first, second: first * 20 + second * 2, 20, 4),
    ],
)
async def test_the_ceiling_leaves_pairs_with_no_answer_at_either_step(
    committing_session: AsyncSession,
    ceiling: Callable[[Decimal, Decimal], Decimal],
    first_asked: int,
    second_asked: int,
) -> None:
    await many_pairs(committing_session, 20)
    provider = TwoModels(default=0.5)
    limit = ceiling(call_cost(FIRST_STAGE), call_cost(SECOND_STAGE))

    report = await two_models(committing_session, provider, max_usd=limit, concurrency=4).run()

    assert len(provider.asked(FIRST_STAGE)) == first_asked
    assert len(provider.asked(SECOND_STAGE)) == second_asked
    assert report.not_asked == 20 - first_asked
    assert report.middle == first_asked
    assert report.second_not_asked == first_asked - second_asked
    assert report.no_answer == 20 - second_asked
    assert (report.budget_exceeded, report.written) == (True, False)


async def test_a_second_build_in_two_models_asks_no_model(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    provider = TwoModels({**PROBABILITY, STATEMENT: 0.9})
    cached = CachedProvider(provider, routing=Routing.load(), root=tmp_path / "cache")
    await two_models(happenings, cached).run()
    before = await stored_clusters(happenings)

    second = await two_models(happenings, cached).run()

    assert provider.calls == 5
    assert (second.calls, second.from_cache, second.cost_usd) == (0, 5, Decimal(0))
    assert {stage: calls.from_cache for stage, calls in second.stages.items()} == {
        FIRST_STAGE: 4,
        SECOND_STAGE: 1,
    }
    after = await stored_clusters(happenings)
    assert {key: value["members"] for key, value in after.items()} == {
        key: value["members"] for key, value in before.items()
    }


async def test_a_build_after_a_failed_call_asks_that_call_again(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    provider = TwoModels(PROBABILITY)
    cached = CachedProvider(provider, routing=Routing.load(), root=tmp_path / "cache")
    await two_models(happenings, cached).run()
    asked = provider.calls

    again = await two_models(happenings, cached).run()

    # The failed first call is not cached, so it is asked again; its fallback answer is.
    assert provider.order[asked:] == [(FIRST_STAGE, frozenset(STATEMENT))]
    assert (again.calls, again.from_cache, again.fallback) == (1, 5, 1)


async def test_a_wider_zone_asks_only_the_chat_model_and_only_about_the_new_middle_pairs(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    provider = TwoModels({**PROBABILITY, STATEMENT: 0.9, (RELEASE[1], RELEASE[2]): 0.75})
    cached = CachedProvider(provider, routing=Routing.load(), root=tmp_path / "cache")
    narrow = await two_models(happenings, cached, middle_low=0.3, middle_high=0.7).run()
    asked = provider.calls

    wide = await two_models(happenings, cached).run()

    assert narrow.middle == 1
    assert provider.order[asked:] == [(SECOND_STAGE, frozenset({RELEASE[1], RELEASE[2]}))]
    assert (wide.middle, wide.calls, wide.from_cache) == (2, 1, 5)


async def test_the_middle_stage_and_its_zone_can_come_from_the_file(
    happenings: AsyncSession,
) -> None:
    config = replace(SETTINGS, middle_stage=SECOND_STAGE, middle_low=0.3, middle_high=0.7)
    provider = TwoModels(PROBABILITY)

    report = await two_models(happenings, provider, config=config, middle_stage=None).run()

    assert (report.middle_stage, report.middle_low, report.middle_high) == (
        SECOND_STAGE,
        0.3,
        0.7,
    )
    assert (report.middle, report.fallback) == (1, 1)


@pytest.mark.parametrize(
    ("flags", "refusal"),
    [
        (
            {"arbiter_stage": ARBITER_STAGE},
            "with a middle stage the arbiter must call a decision model, and "
            f"{ARBITER_STAGE} calls a chat model",
        ),
        (
            {"middle_stage": "arbiter_probe_msdecision1"},
            "the middle stage must call a chat model, and arbiter_probe_msdecision1 calls a "
            "decision model",
        ),
        (
            {"middle_stage": "no_such_stage"},
            "no stage 'no_such_stage' in configs/models.yaml",
        ),
        (
            {"arbiter_cut": 0.5},
            "--arbiter-cut is not read with a middle stage, where the zone decides",
        ),
        (
            {"config": replace(SETTINGS, arbiter_cut=0.5)},
            "arbiter_cut of configs/clustering.yaml is not read with a middle stage, where "
            "the zone decides: set it to null",
        ),
        (
            {"middle_stage": None, "middle_low": 0.3},
            "--middle-low is read only with a middle stage: put middle_stage into "
            "configs/clustering.yaml, or pass --middle-stage",
        ),
        (
            {"middle_stage": None, "middle_low": 0.3, "middle_high": 0.7},
            "--middle-low and --middle-high are read only with a middle stage: put "
            "middle_stage into configs/clustering.yaml, or pass --middle-stage",
        ),
        (
            {"middle_high": 0.1},
            "the middle zone 0.2 to 0.1 is not 0 < low < high < 1",
        ),
        (
            {"middle_low": 0.0},
            "the middle zone 0 to 0.8 is not 0 < low < high < 1",
        ),
        (
            {"middle_low": 0.5, "middle_high": 1.0},
            "the middle zone 0.5 to 1 is not 0 < low < high < 1",
        ),
    ],
)
async def test_the_settings_of_two_models_are_refused_at_the_start(
    happenings: AsyncSession, flags: dict[str, Any], refusal: str
) -> None:
    provider = TwoModels(PROBABILITY)

    with pytest.raises(BuildRefused) as refused:
        await two_models(happenings, provider, **flags).run()
    with pytest.raises(BuildRefused):
        await two_models(happenings, None, **flags).run(dry_run=True)

    assert str(refused.value) == refusal
    assert provider.calls == 0
    assert await stored_clusters(happenings) == {}


async def test_the_dry_run_takes_the_middle_share_from_cached_first_answers(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    provider = TwoModels(PROBABILITY)
    await two_models(happenings, CachedProvider(provider, routing=Routing.load(), root=cache)).run()

    report = await two_models(happenings, None, cache_root=cache).run(dry_run=True)

    # From 0.60 to 0.85 the build sends three pairs. Two have a cached first answer, 0.5
    # and 0.85; the third failed, and a failed call is not cached.
    assert (report.share, report.share_source, report.share_pairs) == (0.5, SHARE_CACHED, 2)
    assert (report.measured_calls, report.second_measured_calls) == (3, 2)
    assert report.per_call_usd == call_cost(FIRST_STAGE)
    assert report.second_per_call_usd == call_cost(SECOND_STAGE)
    assert report.second_estimate_usd == 4 * call_cost(SECOND_STAGE) * Decimal("0.5")
    assert report.estimate_usd == 4 * call_cost(FIRST_STAGE) + report.second_estimate_usd
    assert (report.thinks, report.second_thinks) == (False, True)
    assert provider.calls == 6


async def test_the_dry_run_takes_the_middle_share_from_the_labels_when_no_pair_has_one(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    cache = tmp_path / "cache"
    # From 0.25 the forward pair at 0.30 is in the range. It is labelled, and it merges
    # by its forward, so the build never asks about it: only the labels can price it.
    space = Space.of(await read_corpus(happenings, LABEL), SETTINGS)
    (origin,) = [pair for pair in space.pairs(SETTINGS, floor=0.25) if pair.signal.forward]
    request = arbiter_request(origin, space.posts, Routing.load().stage(FIRST_STAGE))
    cached = CachedProvider(TwoModels(default=0.4), routing=Routing.load(), root=cache)
    await cached.complete(request)
    gold = tmp_path / "pairs.jsonl"
    a, b = origin.key
    gold.write_text(json.dumps({"a": a, "b": b, "label": "same"}) + "\n", encoding="utf-8")

    report = await two_models(happenings, None, t_low=0.25, cache_root=cache, gold_file=gold).run(
        dry_run=True
    )

    assert (report.share, report.share_source, report.share_pairs) == (1.0, SHARE_LABELS, 1)
    assert report.second_estimate_usd is not None
    assert report.second_estimate_usd > 0


async def test_the_dry_run_prices_no_second_model_when_the_share_is_not_known(
    happenings: AsyncSession, tmp_path: Path
) -> None:
    report = await two_models(
        happenings, None, cache_root=tmp_path / "cache", gold_file=tmp_path / "none.jsonl"
    ).run(dry_run=True)

    assert (report.share, report.share_source, report.share_pairs) == (None, None, 0)
    assert report.second_estimate_usd is None
    assert report.per_call_usd == report.estimate_usd / 4


def test_the_report_lines_of_two_models_read_as_the_design_shows_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = ClusterReport(
        label=LABEL,
        stage=FIRST_STAGE,
        t_high=0.85,
        t_low=0.6,
        max_gap_days=10,
        max_unanswered_share=0.02,
        middle_stage=SECOND_STAGE,
        middle_low=0.2,
        middle_high=0.8,
        items=1566,
        pairs=3120,
        forward=20,
        vector=338,
        arbiter_sent=1567,
        arbiter_yes=556,
        link_sent=98,
        link_yes=31,
        weakest_sent=21,
        middle=190,
        fallback=3,
        not_asked=2,
        second_failed=4,
        second_not_asked=1,
        stopped={STOP_ONE_POST: 3},
        clusters=1104,
        clusters_of_many=231,
        largest=9,
        clusters_of_many_channels=180,
        calls=1879,
        cost_usd=Decimal("0.7000"),
        stages={
            FIRST_STAGE: StageCalls(1686, 0, Decimal("0.0700")),
            SECOND_STAGE: StageCalls(193, 0, Decimal("0.6300")),
        },
        written=True,
        seconds=1325.4,
        first_seconds=125.0,
        second_seconds=1190.2,
    )

    _print_cluster_build(report)

    assert capsys.readouterr().out.splitlines() == [
        "items: 1566 with a vector; pairs within 10 days: 3120 at 0.60 or more",
        "merges: 20 forward, 338 vector, 556 of 1567 by the arbiter (zone 0.20 to 0.80; "
        "second model: 190 in the middle, 3 after a failed first call), 31 of 98 by a link",
        "no answer: 0 failed, 2 not asked at the first model; 4 failed, 1 not asked at the second",
        'joins stopped: 3 for one post, 0 for a "no", 0 for the weakest pair, 0 for no answer',
        "clusters: 1104, 231 with 2 or more items, largest 9, 180 with 2 or more channels",
        "model calls: 1879 for $0.7000, 0 from the cache",
        f"  {FIRST_STAGE}: 1686 for $0.0700, 0 from the cache",
        f"  {SECOND_STAGE}: 193 for $0.6300, 0 from the cache",
        "billed $0.0000",
        "time: 22m 05s; asking the first model 2m 05s, the second 19m 50s",
    ]


def test_the_dry_run_lines_of_two_models_say_where_the_share_comes_from(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = ClusterReport(
        label=LABEL,
        stage=FIRST_STAGE,
        t_high=0.85,
        t_low=0.6,
        max_gap_days=10,
        max_unanswered_share=0.02,
        dry_run=True,
        middle_stage=SECOND_STAGE,
        middle_low=0.2,
        middle_high=0.8,
        items=1566,
        pairs=3120,
        forward=20,
        vector=338,
        arbiter_sent=1567,
        link_sent=98,
        estimate_usd=Decimal("0.6460"),
        per_call_usd=Decimal("0.000040"),
        measured_calls=1612,
        second_estimate_usd=Decimal("0.5794"),
        second_per_call_usd=Decimal("0.001940"),
        second_measured_calls=0,
        second_thinks=True,
        share=0.18,
        share_source=SHARE_CACHED,
        share_pairs=1201,
    )

    _print_cluster_build(report)
    labelled = replace(report, share_source=SHARE_LABELS, share_pairs=39)
    _print_cluster_build(labelled)
    unknown = replace(
        report, share=None, share_source=None, share_pairs=0, second_estimate_usd=None
    )
    _print_cluster_build(unknown)

    lines = capsys.readouterr().out.splitlines()
    assert lines[:8] == [
        "items: 1566 with a vector; pairs within 10 days: 3120 at 0.60 or more",
        "merges: 20 forward, 338 vector",
        "to the arbiter: 1665 pairs, 1567 by similarity and 98 by a link",
        f"first model: $0.0666 for 1665 calls, at $0.000040 a call: the mean of 1612 paid "
        f"calls of {FIRST_STAGE} in llm_calls",
        "middle share: 18.0% in the zone 0.20 to 0.80, of the 1201 pairs of the build from "
        "0.60 to 0.85 with a cached first answer",
        f"second model: $0.5794 for 18.0% of the 1665 pairs, from the price table: no paid "
        f"call of {SECOND_STAGE} is in llm_calls",
        f"{SECOND_STAGE} thinks, and its thinking tokens are not in this estimate",
        "estimated cost: $0.6460",
    ]
    assert lines[8] == "the calls of the weakest-pair check and of the fallback come on top"
    assert lines[13] == (
        "middle share: 18.0% in the zone 0.20 to 0.80, of the 39 labelled pairs from 0.60 to "
        "0.85 with a cached first answer: no pair of the build in that range has one"
    )
    assert lines[22] == (
        "middle share: not known: no pair from 0.60 to 0.85 has a cached first answer, of the "
        "build or labelled"
    )
    assert lines[23] == (
        "second model: not priced, as the share is not known; from the price table: no paid "
        f"call of {SECOND_STAGE} is in llm_calls"
    )


async def test_the_build_command_takes_the_middle_flags(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_build_over(happenings, monkeypatch, TwoModels(PROBABILITY))

    code = await cmd_cluster_build(
        None, T_HIGH, T_LOW, FIRST_STAGE, False, None, None, SECOND_STAGE, 0.3, 0.7
    )

    assert code == 0
    lines = [line for line in capsys.readouterr().out.splitlines() if "cluster_" not in line]
    assert lines[1] == (
        "merges: 1 forward, 3 vector, 2 of 3 by the arbiter (zone 0.30 to 0.70; second model: "
        "1 in the middle, 1 after a failed first call), 1 of 1 by a link"
    )
    assert lines[2] == (
        "no answer: 0 failed, 0 not asked at the first model; 0 failed, 0 not asked at the second"
    )
    assert re.fullmatch(
        r"time: \d+\.\ds; asking the first model \d+\.\ds, the second \d+\.\ds", lines[-1]
    )


async def test_the_build_command_with_the_committed_settings_asks_the_two_models_of_the_owner(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    provider = TwoModels(PROBABILITY)
    run_build_over(happenings, monkeypatch, provider, ClusteringConfig.load())

    # No flag: the values, the arbiter and the zone come from the file (ADR-191).
    assert await cmd_cluster_build(None, None, None, None, False, None) == 0

    lines = [line for line in capsys.readouterr().out.splitlines() if "cluster_" not in line]
    assert lines[1] == (
        "merges: 1 forward, 3 vector, 2 of 3 by the arbiter (zone 0.20 to 0.80; second model: "
        "1 in the middle, 1 after a failed first call), 1 of 1 by a link"
    )
    assert {request.stage for request in provider.requests} == {
        "dedup_arbiter",
        "dedup_arbiter_middle",
    }
    assert set(await stored_clusters(happenings)) == EXPECTED_CLUSTERS


async def test_the_build_command_refuses_a_zone_flag_with_no_middle_stage(
    happenings: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    arbiter = Arbiter(SAID)
    run_build_over(happenings, monkeypatch, arbiter)

    code = await cmd_cluster_build(
        None, T_HIGH, T_LOW, ARBITER_STAGE, False, None, None, None, None, 0.7
    )

    assert code == 1
    assert capsys.readouterr().out.splitlines() == [
        "--middle-high is read only with a middle stage: put middle_stage into "
        "configs/clustering.yaml, or pass --middle-stage"
    ]
    assert arbiter.calls == 0


def test_the_parser_takes_the_middle_flags_of_cluster_build() -> None:
    parser = build_parser()

    bare = parser.parse_args(["cluster", "build"])
    assert (bare.middle_stage, bare.middle_low, bare.middle_high) == (None, None, None)
    full = parser.parse_args(
        [
            "cluster",
            "build",
            "--middle-stage",
            SECOND_STAGE,
            "--middle-low",
            "0.2",
            "--middle-high",
            "0.8",
        ]
    )
    assert (full.middle_stage, full.middle_low, full.middle_high) == (SECOND_STAGE, 0.2, 0.8)


# =========================================================== round 2 and `cluster study`
#
# From here on: the interval of a rate, the two rough values of round 1, the sample of
# round 2, the proposals of the study, the comparison of the candidates and the command.
# The labels are made by hand, and the candidates are a fake that knows the labels.


def judged(
    similarity: float,
    label: str,
    stratum: str = "high",
    round_number: int = 2,
    *,
    name: str | None = None,
    **facts: Any,
) -> Judged:
    """One label on a hand-made pair."""
    pair = made_pair(similarity, name=name or f"{stratum}-{similarity}-{label}", **facts)
    return Judged(pair=pair, label=label, round=round_number, stratum=stratum)


def labels_at(similarity: float, counts: Mapping[str, int], **facts: Any) -> list[Judged]:
    """Some labels at one similarity: ``{"same": 19, "story": 1}``."""
    return [
        judged(similarity, label, name=f"{similarity}-{label}-{number}", **facts)
        for label, count in counts.items()
        for number in range(count)
    ]


# ------------------------------------------------------------------------------- rates


def test_the_interval_of_a_rate_is_the_wilson_interval() -> None:
    low, high = wilson(57, 60)

    # The example of the design: 60 labels and 3 errors.
    assert (round(low, 2), round(high, 2)) == (0.86, 0.98)
    assert wilson(0, 0) == (0.0, 1.0)
    assert wilson(0, 10)[0] == 0.0
    assert wilson(10, 10)[1] == pytest.approx(1.0)
    assert 0.0 < wilson(10, 10)[0] < 0.75
    # Fewer labels give a wider interval for the same rate.
    narrow, wide = wilson(190, 200), wilson(19, 20)
    assert wide[0] < narrow[0] < narrow[1] < wide[1]


def test_a_rate_is_printed_with_its_labels_and_its_interval() -> None:
    assert tally(["same"] * 57 + ["story"] * 2 + ["different"]).shown() == (
        "57 of 60, 0.95 (0.86 to 0.98)"
    )
    assert Tally().shown() == "no label"


def test_unsure_is_left_out_of_a_same_rate() -> None:
    counted = tally(["same", "same", "story", "unsure", "unsure", "different"])

    assert (counted.labelled, counted.judged, counted.unsure) == (6, 4, 2)
    assert counted.rate == 0.5
    assert counted.shown().startswith("2 of 4, 0.50")
    assert tally(["unsure"]).rate is None
    assert tally(["unsure"]).shown() == "no label"


# ---------------------------------------------------------------- c_high and c_low


def bands(spec: Mapping[float, tuple[int, int, int]]) -> dict[float, Tally]:
    """Bands by their lower edge: the ``same``, the other and the ``unsure`` labels."""
    return {
        edge: Tally(same=same, different=other, unsure=unsure)
        for edge, (same, other, unsure) in spec.items()
    }


#: Nine bands that give 0.85 and 0.65: clean from 0.85 up, and no pair up to 0.65.
PLAIN = {
    0.55: (0, 4, 0),
    0.60: (1, 5, 0),
    0.65: (4, 6, 0),
    0.70: (6, 6, 0),
    0.75: (9, 5, 0),
    0.80: (12, 4, 0),
    0.85: (15, 1, 0),
    0.90: (12, 0, 0),
    0.95: (10, 0, 0),
}


def test_the_two_rough_values_come_from_the_bands_of_round_1() -> None:
    rough = rough_values(bands(PLAIN), 0.55)

    assert (rough.c_high, rough.c_low, rough.high_at_limit) == (0.85, 0.65, False)


def test_one_label_that_is_not_same_is_allowed_above_c_high_and_two_are_not() -> None:
    one = rough_values(bands(PLAIN | {0.80: (15, 1, 0)}), 0.55)
    two = rough_values(bands(PLAIN | {0.85: (14, 2, 0)}), 0.55)

    assert one.c_high == 0.80
    assert (two.c_high, two.high_at_limit) == (0.90, False)


def test_one_label_same_is_allowed_under_c_low_and_two_are_not() -> None:
    one = rough_values(bands(PLAIN | {0.65: (1, 9, 0)}), 0.55)
    two = rough_values(bands(PLAIN | {0.60: (2, 4, 0)}), 0.55)

    assert one.c_low == 0.70
    assert two.c_low == 0.60


def test_a_band_with_unsure_only_fails_both_rules() -> None:
    high = rough_values(bands(PLAIN | {0.85: (0, 0, 16)}), 0.55)
    low = rough_values(bands(PLAIN | {0.60: (0, 0, 6)}), 0.55)
    missing = rough_values(bands({edge: PLAIN[edge] for edge in PLAIN if edge != 0.60}), 0.55)

    assert high.c_high == 0.90
    assert low.c_low == 0.60
    assert missing.c_low == 0.60
    # An unsure label beside others is only left out.
    assert rough_values(bands(PLAIN | {0.85: (15, 1, 9)}), 0.55).c_high == 0.85


def test_c_high_is_never_above_090_and_the_values_say_when_that_is_the_limit() -> None:
    top_fails = rough_values(bands(PLAIN | {0.95: (8, 2, 0)}), 0.55)
    next_fails = rough_values(bands(PLAIN | {0.90: (10, 2, 0)}), 0.55)

    assert (top_fails.c_high, top_fails.high_at_limit) == (0.90, True)
    assert (next_fails.c_high, next_fails.high_at_limit) == (0.90, True)


def test_with_no_band_under_it_c_low_is_the_floor() -> None:
    rough = rough_values(bands(PLAIN | {0.55: (2, 2, 0)}), 0.55)

    assert rough.c_low == 0.55


def test_c_low_is_never_above_c_high_less_010() -> None:
    clean = {edge: (0, 6, 0) for edge in (0.55, 0.60, 0.65, 0.70, 0.75, 0.80)}
    rough = rough_values(bands(PLAIN | clean), 0.55)

    # Every band under 0.85 passes the rule of c_low, which would give 0.85.
    assert (rough.c_high, rough.c_low) == (0.85, 0.75)


def test_the_bands_of_round_1_are_read_from_the_stratum_of_each_label() -> None:
    entries = [
        judged(0.86, "same", "band_0.85", 1),
        judged(0.87, "story", "band_0.85", 1),
        judged(0.62, "different", "band_0.60", 1),
        # Not a band of round 1: the two other strata, and round 2.
        judged(0.62, "same", "link", 1),
        judged(0.91, "same", "same_channel", 1),
        judged(0.88, "different", "high", 2),
    ]

    found = round1_bands(entries)

    assert set(found) == {0.85, 0.60}
    assert (found[0.85].same, found[0.85].story, found[0.60].different) == (1, 1, 1)


# --------------------------------------------------------------------------- round 2

ROUGH = RoughValues(c_high=0.85, c_low=0.65, high_at_limit=False)


@pytest.mark.parametrize(
    ("pair", "stratum"),
    [
        (made_pair(0.85), "high"),
        (made_pair(0.9499), "high"),
        (made_pair(0.90, link="exact_link"), "high"),
        # From c_high + 0.10 on, and under c_high, a close pair is not in `high`.
        (made_pair(0.95), None),
        (made_pair(0.8499), None),
        # `high` holds close pairs only.
        (made_pair(0.90, gap=timedelta(hours=73)), None),
        (made_pair(0.90, one_channel=True), None),
        (made_pair(0.6499), "low_upper"),
        (made_pair(0.60), "low_upper"),
        (made_pair(0.5999), "low_lower"),
        (made_pair(0.55), "low_lower"),
        (made_pair(0.5499), None),
        (made_pair(0.65), None),
        # The two low strata: two channels and no link signal, at any gap.
        (made_pair(0.62, link="github"), None),
        (made_pair(0.62, one_channel=True), None),
        (made_pair(0.62, gap=timedelta(days=9)), "low_upper"),
    ],
)
def test_a_pair_of_round_2_is_in_the_stratum_that_fits(pair: Pair, stratum: str | None) -> None:
    assert round2_stratum(pair, ROUGH, SETTINGS) == stratum


def test_with_c_high_at_090_the_stratum_high_ends_at_one() -> None:
    rough = RoughValues(c_high=0.90, c_low=0.60, high_at_limit=True)

    assert round2_stratum(made_pair(1.0), rough, SETTINGS) == "high"
    assert round2_stratum(made_pair(0.97), rough, SETTINGS) == "high"
    # The low strata may reach under the floor of round 1.
    assert round2_stratum(made_pair(0.52), rough, SETTINGS) == "low_lower"


def test_round_2_asks_for_100_pairs_and_takes_them_by_its_own_sha256() -> None:
    pairs = crowd(6000, seed=9)

    drawn = {stratum.stratum: stratum for stratum in draw_round2(pairs, ROUGH, SETTINGS)}

    assert [(name, len(found.taken)) for name, found in drawn.items()] == [
        ("high", 60),
        ("low_upper", 20),
        ("low_lower", 20),
    ]
    high = [pair for pair in pairs if round2_stratum(pair, ROUGH, SETTINGS) == "high"]
    assert (
        list(drawn["high"].taken)
        == sorted(high, key=lambda pair: sample_order("round2", pair.key))[:60]
    )
    assert drawn["high"].exist == len(high)
    shuffled = pairs[:]
    random.Random(2).shuffle(shuffled)
    assert draw_round2(shuffled, ROUGH, SETTINGS) == draw_round2(pairs, ROUGH, SETTINGS)


def test_a_labelled_pair_is_not_drawn_again() -> None:
    pairs = crowd(6000, seed=9)
    first = draw_round2(pairs, ROUGH, SETTINGS)
    labelled = {pair.key for stratum in first for pair in stratum.taken}

    second = draw_round2(pairs, ROUGH, SETTINGS, labelled)

    again = {pair.key for stratum in second for pair in stratum.taken}
    assert len(labelled) == 100
    assert not labelled & again
    assert [stratum.exist for stratum in second] == [
        stratum.exist - len(stratum.taken) for stratum in first
    ]


def test_a_short_stratum_of_round_2_gives_all_it_has() -> None:
    pairs = [made_pair(0.88, name=f"h{number}") for number in range(7)]

    drawn = {stratum.stratum: stratum for stratum in draw_round2(pairs, ROUGH, SETTINGS)}

    assert (drawn["high"].exist, len(drawn["high"].taken), drawn["high"].quota) == (7, 7, 60)
    assert drawn["low_upper"].taken == ()


def test_round_2_waits_for_every_label_of_round_1() -> None:
    lines = [sample(number) for number in range(10)]
    gold = [answer(line, "same") for line in lines[:7]]

    assert round1_refusal([], gold) == (
        "round 1 has no sample yet: run `cluster sample --round 1` first"
    )
    assert round1_refusal(lines, gold) == (
        "3 pair(s) of round 1 have no label yet: run `cluster label` first"
    )
    assert round1_refusal(lines, [answer(line, "different") for line in lines]) is None
    # A label of a pair that is in no sample of round 1 opens nothing and closes nothing.
    assert round1_refusal(lines[:7], [*gold, answer(sample(99), "unsure")]) is None


def test_round_2_stops_when_over_a_fifth_of_the_labels_of_round_1_are_unsure() -> None:
    lines = [sample(number) for number in range(10)]

    def labelled(unsure: int) -> list[dict[str, Any]]:
        return [
            answer(line, "unsure" if number < unsure else "same")
            for number, line in enumerate(lines)
        ]

    assert round1_refusal(lines, labelled(2)) is None
    assert round1_refusal(lines, labelled(3)) == (
        "3 of the 10 labels of round 1 are unsure (30.0%), and the limit is 20%"
    )
    # The last line of a pair wins here too.
    assert round1_refusal(lines, [*labelled(3), answer(lines[0], "same")]) is None


# ------------------------------------------------------------------------ the proposals


def test_the_proposal_for_t_high_is_c_high_when_all_high_labels_reach_the_rate() -> None:
    high = [*labels_at(0.87, {"same": 30}), *labels_at(0.92, {"same": 27, "story": 3})]

    proposal = propose_t_high(high, 0.85)

    # 57 of 60 is 0.95.
    assert proposal.value == 0.85
    assert (proposal.behind.same, proposal.behind.judged) == (57, 60)
    assert proposal.behind == proposal.every


def test_the_proposal_is_005_higher_when_only_the_upper_half_reaches_the_rate() -> None:
    high = [
        *labels_at(0.87, {"same": 22, "different": 8}),
        *labels_at(0.90, {"same": 10}),
        *labels_at(0.93, {"same": 19, "story": 1}),
    ]

    proposal = propose_t_high(high, 0.85)

    assert proposal.value == 0.90
    assert (proposal.behind.same, proposal.behind.judged) == (29, 30)
    assert (proposal.every.same, proposal.every.judged) == (51, 60)


def test_there_is_no_proposal_when_neither_set_reaches_the_rate() -> None:
    high = [*labels_at(0.87, {"same": 25, "story": 5}), *labels_at(0.92, {"same": 27, "story": 3})]

    proposal = propose_t_high(high, 0.85)

    assert proposal.value is None
    assert (proposal.every.judged, proposal.upper.judged) == (60, 30)
    assert propose_t_high([], 0.85).value is None


def test_only_the_labels_of_the_stratum_high_count_for_t_high() -> None:
    high = labels_at(0.88, {"same": 20})
    round1 = [
        judged(0.88, "different", "band_0.85", 1, name=f"old-{number}") for number in range(12)
    ]
    low = [judged(0.62, "different", "low_upper", 2, name=f"low-{number}") for number in range(9)]

    proposal = propose_t_high([*round1, *high, *low], 0.85)

    assert proposal.value == 0.85
    assert (proposal.every.same, proposal.every.judged) == (20, 20)
    # An unsure label is left out of the rate.
    with_unsure = propose_t_high([*high, *labels_at(0.9, {"unsure": 6})], 0.85)
    assert (with_unsure.value, with_unsure.every.unsure) == (0.85, 6)


def band_line(edge: float, same: int, other: int) -> StudyLine:
    return StudyLine(band_name(edge), 100, Tally(same=same, different=other), edge)


def test_the_proposal_for_t_low_is_the_upper_edge_of_the_highest_clean_band() -> None:
    lines = [
        band_line(0.45, 0, 3),
        band_line(0.50, 0, 4),
        # No label: passed over.
        band_line(0.55, 0, 0),
        band_line(0.60, 1, 9),
        band_line(0.65, 3, 7),
        band_line(0.70, 0, 12),
    ]

    # 1 of 10 is 0.10, which passes. 3 of 10 does not, and the clean band above it does
    # not count: every labelled band under the edge has to pass.
    assert propose_t_low(lines) == (0.65, False)
    assert propose_t_low(lines[:2]) == (0.55, False)


def test_with_a_same_label_at_the_bottom_the_proposal_is_the_fallback() -> None:
    lines = [band_line(0.45, 0, 0), band_line(0.50, 2, 2), band_line(0.55, 0, 6)]

    assert propose_t_low(lines) == (0.50, True)
    assert propose_t_low([band_line(0.45, 0, 0)]) == (None, False)
    assert propose_t_low([]) == (None, False)


# ------------------------------------------------------------------------- the tables


def test_a_band_under_070_of_the_study_counts_pairs_with_no_link_only() -> None:
    assert in_band_table(made_pair(0.62)) is True
    assert in_band_table(made_pair(0.62, link="exact_link")) is False
    assert in_band_table(made_pair(0.72, link="exact_link")) is True
    assert in_band_table(made_pair(0.92, one_channel=True)) is False


def test_the_band_table_counts_the_pairs_that_exist_and_their_labels() -> None:
    pairs = [
        *(made_pair(0.47, name=f"a{number}") for number in range(5)),
        *(made_pair(0.62, name=f"b{number}") for number in range(4)),
        made_pair(0.62, link="github", name="linked"),
        made_pair(0.97, one_channel=True, name="one"),
        made_pair(1.0, name="top"),
        made_pair(0.44, name="under"),
    ]
    entries = [
        judged(0.62, "same", "band_0.60", 1),
        judged(0.62, "unsure", "band_0.60", 1),
        judged(0.62, "different", "link", 1, link="github"),
        judged(1.0, "story", "band_0.95", 1),
    ]

    lines = {line.name: line for line in band_lines(pairs, entries)}

    assert list(lines) == [band_name(0.45 + 0.05 * step) for step in range(11)]
    assert (lines["band_0.45"].exist, lines["band_0.45"].labels.labelled) == (5, 0)
    assert (lines["band_0.60"].exist, lines["band_0.60"].edge) == (4, 0.60)
    assert (lines["band_0.60"].labels.same, lines["band_0.60"].labels.unsure) == (1, 1)
    assert (lines["band_0.95"].exist, lines["band_0.95"].labels.story) == (1, 1)
    assert sum(line.exist for line in lines.values()) == 10


def test_the_gap_lines_and_the_two_strata_have_lines_of_their_own() -> None:
    pairs = [
        made_pair(0.80, name="g1", gap=timedelta(hours=24)),
        made_pair(0.80, name="g2", gap=timedelta(hours=25)),
        made_pair(0.80, name="g3", gap=timedelta(hours=72)),
        made_pair(0.80, name="g4", gap=timedelta(hours=73)),
        made_pair(0.40, name="l1", link="exact_link"),
        made_pair(0.69, name="l2", link="github"),
        made_pair(0.80, name="s1", one_channel=True),
        made_pair(0.69, name="s2", one_channel=True),
    ]
    entries = [
        judged(0.80, "same", "band_0.80", 1, gap=timedelta(hours=80)),
        judged(0.40, "story", "link", 1, link="exact_link"),
        judged(0.91, "different", "same_channel", 1, one_channel=True),
    ]

    gaps = {line.name: line for line in gap_lines(pairs, entries)}
    strata = {line.name: line for line in stratum_lines(pairs, entries)}

    assert [(name, line.exist) for name, line in gaps.items()] == [
        ("up to 24 hours", 1),
        ("24 to 72 hours", 2),
        ("over 72 hours", 1),
    ]
    assert gaps["over 72 hours"].labels.same == 1
    assert [(name, line.exist) for name, line in strata.items()] == [
        ("link", 2),
        ("same_channel", 1),
    ]
    assert (strata["link"].labels.story, strata["same_channel"].labels.different) == (1, 1)


# ---------------------------------------------------------------------- the candidates


def scored(
    stage: str,
    *,
    wrong: int = 0,
    found: int = 8,
    same: int = 10,
    billed: str = "0.001",
    failed: int = 0,
    not_asked: int = 0,
) -> CandidateScore:
    """A candidate with the numbers of the set under the proposed `t_high` given by hand."""
    return CandidateScore(
        stage=stage,
        model="some/model",
        pairs=100,
        failed=failed,
        not_asked=not_asked,
        calls=100,
        billed_usd=Decimal(billed) * 100,
        never_proposed=NEVER_PROPOSED.get(stage),
        sets={
            SET_ALL: SetScore(),
            SET_UNDER: SetScore(yes=found + wrong, wrong_story=wrong, same=same, found=found),
            SET_LINK: SetScore(),
        },
    )


QWEN, DEEPSEEK, GEMINI, JEV, MSD, QWEN38, QWEN38T = CANDIDATE_STAGES
STORY_JEV, STORY_MSD = STORY_STAGES[JEV], STORY_STAGES[MSD]


def test_the_candidates_are_asked_in_the_order_of_the_design() -> None:
    assert CANDIDATE_STAGES == (
        "arbiter_probe_qwen37",
        "arbiter_probe_deepseek41",
        "arbiter_probe_gemini38",
        "arbiter_probe_jev113",
        "arbiter_probe_msdecision1",
        "arbiter_probe_qwen38",
        "arbiter_probe_qwen38_thinking",
    )
    # Neither the router's stage nor a story stage is a candidate.
    assert "arbiter_probe_jev" not in CANDIDATE_STAGES
    assert not set(STORY_STAGES.values()) & set(CANDIDATE_STAGES)
    routing = Routing.load()
    assert [routing.stage(stage).api for stage in CANDIDATE_STAGES] == [
        CHAT,
        CHAT,
        CHAT,
        DECISIONS,
        DECISIONS,
        CHAT,
        CHAT,
    ]


def test_the_router_has_left_the_settings() -> None:
    routing = Routing.load()

    assert "arbiter_probe_jev" not in routing.stages
    assert "typesafe/jev-router" not in routing.prices


def test_a_candidate_is_scored_by_counts_on_the_three_sets() -> None:
    entries = [
        judged(0.92, "same", "high", 2, name="p1"),
        judged(0.80, "same", "band_0.80", 1, name="p2"),
        judged(0.78, "story", "band_0.75", 1, name="p3"),
        judged(0.72, "different", "band_0.70", 1, name="p4"),
        judged(0.60, "same", "link", 1, name="p5", link="exact_link"),
        judged(0.58, "different", "link", 1, name="p6", link="exact_link"),
        judged(0.81, "unsure", "band_0.80", 1, name="p7"),
        judged(0.77, "same", "band_0.75", 1, name="p8"),
    ]
    said = [True, True, True, False, False, True, True, None]
    answers = {entry.pair.key: reply for entry, reply in zip(entries, said, strict=True)}

    scores = score_answers(entries, answers, 0.85)

    # The unsure pair and the pair with no answer are left out of every count.
    everything = scores[SET_ALL]
    assert (everything.yes, everything.wrong_story, everything.wrong_different) == (4, 1, 1)
    assert (everything.same, everything.found, everything.wrong) == (3, 2, 2)
    under = scores[SET_UNDER]
    assert (under.yes, under.wrong_story, under.wrong_different) == (3, 1, 1)
    assert (under.same, under.found) == (2, 1)
    link = scores[SET_LINK]
    assert (link.yes, link.wrong_different, link.same, link.found) == (1, 1, 1, 0)


def test_the_proposal_is_the_candidate_with_the_fewest_wrong_merges() -> None:
    candidates = [scored(QWEN, wrong=3, found=10), scored(DEEPSEEK, wrong=1, found=6)]

    assert propose_candidate(candidates) == DEEPSEEK


def test_on_a_tie_the_candidate_that_found_more_wins_and_then_the_cheaper_one() -> None:
    more = [scored(QWEN, wrong=2, found=7), scored(DEEPSEEK, wrong=2, found=9)]
    cheaper = [
        scored(QWEN, wrong=2, found=9, billed="0.003"),
        scored(GEMINI, wrong=2, found=9, billed="0.001"),
        scored(DEEPSEEK, wrong=2, found=9, billed="0.002"),
    ]

    assert propose_candidate(more) == DEEPSEEK
    assert propose_candidate(cheaper) == GEMINI


def test_a_candidate_that_found_less_than_half_is_not_proposed() -> None:
    candidates = [scored(QWEN, wrong=0, found=4, same=10), scored(DEEPSEEK, wrong=5, found=5)]

    assert candidates[0].found_half is False
    assert candidates[1].found_half is True
    assert propose_candidate(candidates) == DEEPSEEK
    assert propose_candidate(candidates[:1]) is None


def test_a_candidate_that_is_not_measured_is_not_proposed() -> None:
    failing = scored(QWEN, wrong=0, failed=11)
    stopped = scored(GEMINI, wrong=0, not_asked=1)
    fine = scored(DEEPSEEK, wrong=4, failed=10)

    # Over 10% of the calls failed, or the ceiling stopped it before its last pair.
    assert (failing.measured, stopped.measured, fine.measured) == (False, False, True)
    assert propose_candidate([failing, stopped, fine]) == DEEPSEEK
    assert propose_candidate([failing, stopped]) is None


def test_jev_can_be_the_proposal_and_microsoft_decision_1_cannot() -> None:
    qwen = scored(QWEN, wrong=6, found=5)
    jev = scored(JEV, wrong=0, found=10)
    microsoft = scored(MSD, wrong=0, found=10)

    assert microsoft.never_proposed == NEVER_PROPOSED[MSD]
    assert propose_candidate([qwen, jev]) == JEV
    assert propose_candidate([qwen, microsoft]) == QWEN
    assert propose_candidate([microsoft]) is None


def test_the_cost_of_a_call_is_the_billed_one_then_the_logged_one() -> None:
    assert scored(QWEN, billed="0.0026").billed_per_call == Decimal("0.0026")
    cached = CandidateScore(stage=QWEN, model="m", pairs=10, from_cache=10)

    assert cached.billed_per_call is None
    cached.logged_per_call = Decimal("0.0003")
    assert cached.billed_per_call == Decimal("0.0003")


def test_a_cost_that_is_not_known_loses_a_tie() -> None:
    known = scored(DEEPSEEK, wrong=2, found=9, billed="0.9")
    unknown = scored(QWEN, wrong=2, found=9)
    unknown.calls, unknown.billed_usd = 0, Decimal(0)

    assert unknown.billed_per_call is None
    assert propose_candidate([unknown, known]) == DEEPSEEK
    assert propose_candidate([known, unknown]) == DEEPSEEK


def test_the_candidate_stages_have_the_settings_of_the_design() -> None:
    routing = Routing.load()
    namer, judge = routing.stage("group_namer"), routing.stage("group_judge")
    qwen, deepseek, gemini = (routing.stage(stage) for stage in (QWEN, DEEPSEEK, GEMINI))

    assert (qwen.model, qwen.provider_order) == ("qwen/qwen3.7-flash", ("Alibaba",))
    assert replace(qwen, stage="group_namer") == namer
    assert (deepseek.model, deepseek.provider_order) == (
        "deepseek/deepseek-v4.1-flash",
        ("DeepInfra",),
    )
    assert (
        replace(deepseek, stage="group_namer", model=namer.model, provider_order=("Alibaba",))
        == namer
    )
    assert replace(gemini, stage="group_judge") == judge
    # Qwen3.8 Flash: the settings of the Qwen3.7 stage, and with thinking those of the judge.
    assert replace(routing.stage(QWEN38), stage=QWEN, model=qwen.model) == qwen
    thinking = routing.stage(QWEN38T)
    assert (thinking.model, thinking.provider_order) == ("qwen/qwen3.8-flash", ("Alibaba",))
    assert (
        replace(
            thinking, stage="group_judge", model=judge.model, provider_order=("google-ai-studio",)
        )
        == judge
    )
    for stage, model, provider in (
        (JEV, "typesafe/jev-1.13", "TypeSafe"),
        (MSD, "microsoft/microsoft-decision-1", "Azure"),
    ):
        found = routing.stage(stage)
        assert found == StageRouting(
            stage=stage, model=model, provider_order=(provider,), total_timeout_s=60, api=DECISIONS
        )
        # The story stage is a copy under its own name.
        assert routing.stage(STORY_STAGES[stage]) == replace(found, stage=STORY_STAGES[stage])
        price = routing.prices[model]
        assert (price.input_per_mtok, price.output_per_mtok) == (Decimal("0.042"), Decimal(0))
    # The owner's arbiter (ADR-191): the settings of Jev and of Qwen3.8 thinking, key for
    # key, under the names of the build, so the cache answers them.
    assert routing.stage("dedup_arbiter") == replace(routing.stage(JEV), stage="dedup_arbiter")
    assert routing.stage("dedup_arbiter_middle") == replace(thinking, stage="dedup_arbiter_middle")


# ------------------------------------------------------------- the decision candidates


def two_items() -> tuple[dict[int, ClusterPost], Pair]:
    posts = {1: post(1, ALPHA), 2: post(2, BETA)}
    pair = Pair(
        a=ClusterItem(id=1, post_id=1, idx=0, content_sha256="a", sentence="Первое."),
        b=ClusterItem(id=2, post_id=2, idx=0, content_sha256="b", sentence="Второе."),
        similarity=0.9,
        one_channel=False,
        gap=timedelta(0),
    )
    return posts, pair


def test_a_decision_stage_gets_the_decision_instruction_and_a_chat_stage_the_chat_one() -> None:
    posts, pair = two_items()
    routing = Routing.load()

    chat = arbiter_request(pair, posts, routing.stage(QWEN))
    decision = arbiter_request(pair, posts, routing.stage(JEV))

    assert (chat.stage, chat.schema, chat.system) == (
        QWEN,
        ARBITER_SCHEMA,
        arbiter_request(pair, posts, ARBITER).system,
    )
    assert (decision.stage, decision.schema, decision.user) == (JEV, DECISION_SCHEMA, chat.user)
    # The two instructions differ in their last two sentences only.
    chat_end = 'answer false. Answer in "same" with true or false.'
    decision_end = "the answer is no. Do both items report the same happening?"
    assert chat.system.endswith(chat_end)
    assert decision.system.endswith(decision_end)
    assert chat.system.removesuffix(chat_end) == decision.system.removesuffix(decision_end)
    assert arbiter_request(pair, posts, routing.stage(JEV), repeat=1) == replace(decision, repeat=1)


def test_the_story_question_has_its_own_instruction_and_stage() -> None:
    posts, pair = two_items()
    routing = Routing.load()

    story = story_request(pair, posts, routing.stage(STORY_JEV))

    assert (story.stage, story.schema) == (STORY_JEV, DECISION_SCHEMA)
    assert story.user == arbiter_request(pair, posts, routing.stage(JEV)).user
    assert story.system.endswith("Do both items belong to the same story?")


def test_the_decision_and_story_instructions_are_the_english_text_of_the_epic() -> None:
    posts, pair = two_items()
    routing = Routing.load()
    epic = (
        Path(__file__).resolve().parents[1] / "docs" / "epics" / "arbiter-candidates.md"
    ).read_text(encoding="utf-8")

    for request in (
        arbiter_request(pair, posts, routing.stage(JEV)),
        story_request(pair, posts, routing.stage(STORY_MSD)),
    ):
        assert not any("Ѐ" <= char <= "ӿ" for char in request.system)
        assert request.system in epic


@pytest.mark.parametrize(
    ("content", "answer"),
    [
        ('{"noul": 0.5}', True),
        ('{"noul": 0.4999}', False),
        ('{"noul": 1}', True),
        ('{"noul": 0}', False),
        ('{"noul": 1.5}', None),
        ('{"same": true}', None),
        ("", None),
    ],
)
def test_a_probability_at_the_cut_is_a_yes_and_one_under_it_a_no(
    content: str, answer: bool | None
) -> None:
    assert read_arbiter(content, Routing.load().stage(JEV)) is answer


def test_the_cut_of_a_decision_answer_can_be_given() -> None:
    jev = Routing.load().stage(JEV)

    assert read_arbiter('{"noul": 0.6}', jev, cut=0.7) is False
    assert read_arbiter('{"noul": 0.7}', jev, cut=0.7) is True
    assert read_probability('{"noul": 0.6}') == 0.6


def table_labels() -> list[Judged]:
    """Six labels: five are asked, four of them under 0.85, one in the stratum link."""
    return [
        judged(0.90, "same", name="t1"),
        judged(0.80, "same", "band_0.80", 1, name="t2"),
        judged(0.75, "story", "band_0.75", 1, name="t3"),
        judged(0.70, "different", "band_0.70", 1, name="t4"),
        judged(0.60, "same", "link", 1, name="t5", link="github"),
        judged(0.65, "unsure", "band_0.65", 1, name="t6"),
    ]


def by_name(entries: Sequence[Judged], values: Sequence[Any]) -> dict[PairKey, Any]:
    """The values of the first labels of ``table_labels``, in its order."""
    return {entry.pair.key: value for entry, value in zip(entries, values, strict=False)}


def test_the_totals_of_the_sets_count_the_labels_that_are_asked() -> None:
    totals = set_totals(table_labels(), 0.85)

    assert totals[SET_ALL] == Tally(same=3, story=1, different=1)
    assert totals[SET_UNDER] == Tally(same=2, story=1, different=1)
    assert totals[SET_LINK] == Tally(same=1)


def test_the_table_of_cuts_counts_each_cut_on_two_sets() -> None:
    entries = table_labels()
    probabilities = by_name(entries, [0.95, 0.65, 0.55, 0.85, 0.75, 0.99])

    lines = cut_lines(entries, probabilities, 0.85)

    assert [line.cut for line in lines] == [0.5, 0.6, 0.7, 0.8, 0.9]
    low = lines[0]
    assert (low.under.yes, low.under.wrong_story, low.under.wrong_different) == (4, 1, 1)
    assert (low.under.found, low.under.same) == (2, 2)
    assert (low.every.yes, low.every.found, low.every.same) == (5, 3, 3)
    at = lines[3]
    assert (at.under.yes, at.under.wrong_different, at.under.found) == (1, 1, 0)
    assert (at.every.yes, at.every.found) == (2, 1)
    assert (lines[4].under.yes, lines[4].every.yes) == (0, 1)


def test_the_line_of_stability_counts_the_pairs_that_change_side() -> None:
    first = {("a", "b"): 0.52, ("c", "d"): 0.90, ("e", "f"): 0.10, ("g", "h"): 0.70}
    second = {("a", "b"): 0.48, ("c", "d"): 0.80, ("e", "f"): 0.10}

    found = stability(first, second)

    # The pair with one answer is left out; the first changes side at 0.5.
    assert (found.pairs, found.changed) == (3, 1)
    assert found.largest == pytest.approx(0.10)
    assert found.mean == pytest.approx((0.04 + 0.10) / 3)
    assert stability({}, {}) == Stability(pairs=0, changed=0, largest=0.0, mean=0.0)


def test_the_mix_takes_the_decision_outside_the_middle_and_the_chat_answer_inside() -> None:
    entries = table_labels()
    t1, t2, t3, t4, _t5, _t6 = (entry.pair.key for entry in entries)
    # At the high number a yes, at the low one a no; the decision call of t5 failed.
    probabilities = {t1: 0.7, t2: 0.5, t3: 0.3, t4: 0.6}
    chat = {t1: False, t2: True, t3: True, t4: None}

    answers, middle, left_out = mix_answers(entries, probabilities, chat, 0.3, 0.7)

    # t4 is in the middle with a failed chat call: left out, like t5.
    assert answers == {t1: True, t2: True, t3: False, t4: None}
    assert (middle, left_out) == (2, 2)
    # A pair outside the middle is kept when its chat call failed.
    kept, _middle, left = mix_answers(
        entries, probabilities, {t1: None, t2: True, t3: None, t4: True}, 0.3, 0.7
    )
    assert (kept[t1], kept[t3], left) == (True, False, 1)


def test_the_mix_lines_count_on_two_sets_with_a_rough_cost() -> None:
    entries = table_labels()
    decision = CandidateScore(
        stage=JEV,
        model="m",
        calls=10,
        billed_usd=Decimal("0.001"),
        api=DECISIONS,
        probabilities=by_name(entries, [0.95, 0.5, 0.25, 0.15, 0.85]),
    )
    chat = CandidateScore(
        stage=DEEPSEEK,
        model="m",
        calls=10,
        billed_usd=Decimal("0.02"),
        answers=by_name(entries, [True, True, False, False, True]),
    )

    lines = mix_lines(entries, decision, chat, 0.85, 0.60, 100)

    assert [(line.low, line.high, line.middle, line.left_out) for line in lines] == [
        (0.3, 0.7, 1, 0),
        (0.2, 0.8, 2, 0),
        (0.1, 0.9, 4, 0),
    ]
    # 100 decision calls at $0.0001, and the share in the middle of the four labels from
    # 0.60 to 0.85 times 100 chat calls at $0.002.
    assert [line.rough_usd for line in lines] == [
        Decimal("0.06"),
        Decimal("0.11"),
        Decimal("0.21"),
    ]
    widest = lines[2]
    assert (widest.under.yes, widest.under.wrong_story, widest.under.found) == (2, 0, 2)
    assert (widest.every.yes, widest.every.found) == (3, 3)
    assert all(
        line.rough_usd is None for line in mix_lines(entries, decision, chat, 0.85, 0.6, None)
    )
    unknown = CandidateScore(stage=DEEPSEEK, model="m", answers=chat.answers)
    assert all(
        line.rough_usd is None for line in mix_lines(entries, decision, unknown, 0.85, 0.6, 100)
    )


def test_the_story_table_counts_same_and_story_as_right_and_different_as_wrong() -> None:
    entries = table_labels()
    t1, t2, t3, t4, _t5, t6 = (entry.pair.key for entry in entries)
    probabilities = {t1: 0.9, t2: 0.4, t3: 0.8, t4: 0.6, t6: 0.99}

    lines = story_lines(entries, probabilities, failed=1)

    assert [line.cut for line in lines] == [0.5, 0.6, 0.7, 0.8, 0.9]
    low = lines[0]
    assert (low.yes, low.wrong, low.different) == (3, 1, 1)
    assert (low.found_story, low.story, low.found_same, low.same, low.failed) == (1, 1, 1, 2, 1)
    assert (lines[2].yes, lines[2].wrong, lines[2].found_story) == (2, 0, 1)
    assert (lines[4].yes, lines[4].found_same) == (1, 1)


# -------------------------------------------------------------------- the study, stored

#: Round 1: three pairs in each band, one hundredth above its lower edge.
ROUND1_SIMS = tuple(round(0.56 + 0.05 * step, 2) for step in range(9))
#: Round 2: five pairs at each of the two `high` values, two at each of the two low ones.
ROUND2_SIMS = {0.88: ("high", 5), 0.93: ("high", 5), 0.73: ("low_upper", 2), 0.68: ("low_lower", 2)}


def labels_of_round1(similarity: float) -> tuple[str, str, str]:
    """The three labels of one band: clean from 0.85, mixed under it, no pair under 0.75."""
    if similarity >= 0.85:
        return ("same", "same", "same")
    if similarity >= 0.80:
        return ("same", "story", "story")
    if similarity >= 0.75:
        return ("same", "different", "different")
    return ("different", "different", "different")


async def labelled_corpus(
    session: AsyncSession, root: Path, *, rounds: Sequence[int] = (1, 2), unsure: int = 0
) -> dict[str, str]:
    """41 pairs of two channels with their sample files and their labels.

    Returns the label of each pair by its two sentences joined with ``|``. The first
    ``unsure`` pairs of round 1 get the label ``unsure`` instead of their own.
    """
    alpha = await add_channel(session, "alpha")
    beta = await add_channel(session, "beta")
    plan: list[tuple[float, int, str, str]] = []
    for similarity in ROUND1_SIMS:
        stratum = band_name(band_of(similarity))
        plan.extend((similarity, 1, stratum, label) for label in labels_of_round1(similarity))
    for similarity, (stratum, count) in ROUND2_SIMS.items():
        label = "same" if stratum == "high" else "different"
        plan.extend((similarity, 2, stratum, label) for _ in range(count))

    truth: dict[str, str] = {}
    facts: dict[str, tuple[int, str, str]] = {}
    for number, (similarity, round_number, stratum, label) in enumerate(plan):
        first, second = f"Сообщение {number} вышло.", f"Вышло сообщение {number}."
        left, right = twins(2 * number, similarity)
        await add_post(session, alpha, number + 1, (first, left), hours=number)
        await add_post(session, beta, number + 1, (second, right), hours=number + 1)
        if round_number == 1 and number < unsure:
            label = "unsure"
        truth[f"{first}|{second}"] = truth[f"{second}|{first}"] = label
        facts[first] = facts[second] = (round_number, stratum, label)
    await session.commit()

    corpus = await read_corpus(session, LABEL)
    by_round: dict[int, list[dict[str, Any]]] = {1: [], 2: []}
    for pair in corpus_pairs(corpus, SETTINGS, floor=0.5):
        round_number, stratum, label = facts[pair.a.sentence]
        line = sample_line(
            pair, corpus.posts, round_number=round_number, stratum=stratum, embedding_model=LABEL
        )
        by_round[round_number].append(line | {"label": label})
    for round_number in rounds:
        lines = by_round[round_number]
        write_sample(
            sample_path(round_number, root),
            [{name: value for name, value in line.items() if name != "label"} for line in lines],
        )
        for line in lines:
            append_gold(gold_path(root), answer(line, line["label"]))
    return truth


def study(
    session: AsyncSession,
    root: Path,
    provider: FakeProvider | CachedProvider | None = None,
    *,
    max_usd: Decimal | None = None,
) -> Study:
    return Study(
        session,
        provider,
        SETTINGS,
        LABEL,
        routing=Routing.load(),
        arbiters=provider is not None,
        max_usd=max_usd,
        gold_file=gold_path(root),
    )


async def test_after_round_1_alone_the_study_ends_with_the_two_rough_values(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,))
    before = await table_counts(committing_session)

    report = await study(committing_session, tmp_path).run()

    assert (report.labels, report.gone) == (27, 0)
    assert report.rounds[1].labelled == 27
    # Clean from 0.85 up. Under it no band has two `same`, so c_low meets its limit.
    assert report.rough == RoughValues(c_high=0.85, c_low=0.75, high_at_limit=False)
    assert report.high is None
    assert (report.low, report.candidates) == ([], [])
    assert report.rules == [(RULE_UNSURE, False)]
    assert report.ok is True
    lines = {line.name: line for line in report.bands}
    assert (lines["band_0.80"].exist, lines["band_0.80"].labels.same) == (3, 1)
    assert lines["band_0.80"].labels.story == 2
    # The fourteen pairs of round 2 exist in the schema and carry no label yet.
    assert (lines["band_0.85"].exist, lines["band_0.85"].labels.labelled) == (8, 3)
    assert lines["band_0.45"].exist == 0
    assert sum(line.exist for line in report.gaps) == 41
    assert await table_counts(committing_session) == before


async def test_a_label_whose_item_is_gone_is_counted_and_left_out_of_the_study(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,))
    append_gold(gold_path(tmp_path), answer(sample(99, stratum="band_0.95"), "different"))
    # The similarity of a line is not trusted: this one says 0.11 for a pair at 0.96.
    top = max(read_gold(gold_path(tmp_path))[:27], key=lambda line: line["similarity"])
    append_gold(gold_path(tmp_path), answer(top | {"similarity": 0.11}, "same"))

    report = await study(committing_session, tmp_path).run()

    assert (report.labels, report.gone) == (27, 1)
    lines = {line.name: line for line in report.bands}
    assert lines["band_0.95"].labels.same == 3
    assert report.rough is not None
    assert report.rough.c_high == 0.85


async def test_the_study_proposes_the_two_thresholds_after_round_2(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path)

    report = await study(committing_session, tmp_path).run()

    assert (report.labels, report.rounds[1].labelled, report.rounds[2].labelled) == (41, 27, 14)
    assert report.high is not None
    assert report.high.value == 0.85
    assert (report.high.behind.same, report.high.behind.judged) == (10, 10)
    # Both rounds, close pairs from 0.85 to 0.95: three and three of round 1, ten of round 2.
    assert (report.high_both_rounds.same, report.high_both_rounds.judged) == (16, 16)
    assert [line.name for line in report.high_bands] == ["band_0.85", "band_0.90", "band_0.95"]
    assert [line.labels.judged for line in report.high_bands] == [8, 8, 3]
    # The bands up to 0.75 hold no `same`, and the band of 0.75 holds 1 of 3.
    assert (report.t_low, report.t_low_is_fallback) == (0.75, False)
    assert [low.value for low in report.low] == [0.50, 0.55, 0.60, 0.65, 0.70, 0.75]
    assert [low.band.name for low in report.low if low.band] == [
        "band_0.45",
        "band_0.50",
        "band_0.55",
        "band_0.60",
        "band_0.65",
        "band_0.70",
    ]
    # Under 0.85: three pairs in each of six bands, and the four low pairs of round 2.
    assert [low.to_arbiter for low in report.low] == [22, 22, 19, 16, 11, 6]
    assert report.rules == [(RULE_UNSURE, False), (RULE_T_HIGH, False)]
    assert report.candidates == []
    assert report.ok is True


async def test_the_arbiter_count_of_a_t_low_line_is_that_of_a_dry_run(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path)
    report = await study(committing_session, tmp_path).run()
    assert report.high is not None and report.high.value is not None

    for low in report.low:
        dry = await cluster_build(
            committing_session, None, t_high=report.high.value, t_low=low.value
        ).run(dry_run=True)
        assert low.to_arbiter == dry.arbiter_sent + dry.link_sent


async def test_too_many_unsure_labels_fire_a_stop_rule(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, unsure=6)

    report = await study(committing_session, tmp_path, Judges()).run()

    # 6 of the 27 labels of round 1 are unsure: over a fifth.
    assert report.rounds[1].unsure == 6
    assert (RULE_UNSURE, True) in report.rules
    assert report.ok is False
    # No candidate is asked once a rule has fired.
    assert report.candidates == []


async def test_no_proposal_for_t_high_fires_a_stop_rule_and_asks_no_candidate(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path)
    for line in read_gold(gold_path(tmp_path)):
        if line["stratum"] == "high" and line["similarity"] > 0.9:
            append_gold(gold_path(tmp_path), answer(line, "story"))
    judges = Judges()

    report = await study(committing_session, tmp_path, judges).run()

    # All ten: 5 of 10. The upper five: 0 of 5.
    assert report.high is not None
    assert report.high.value is None
    assert (report.high.every.same, report.high.upper.same) == (5, 0)
    assert report.rules == [(RULE_UNSURE, False), (RULE_T_HIGH, True)]
    assert (report.ok, report.low, report.candidates) == (False, [], [])
    assert judges.calls == 0


class Judges(FakeProvider):
    """The seven candidates and the two story stages. Each answers a pair by its true label.

    ``ways`` gives a stage its way: ``right`` says "yes" to `same` only, ``eager`` also to
    `story`, ``never`` says "no" to all, and ``broken`` fails every call. A decision stage
    says "yes" with the probability 0.9 and "no" with 0.1, and 0.8 and 0.2 on the second
    pass. ``repeats`` gives a stage another way for its second pass.

    ``names`` gives a stage the models that answer for it, taken in turn, one per call.
    ``None`` in the list is an answer that names no model.
    """

    def __init__(
        self,
        truth: Mapping[str, str] | None = None,
        ways: Mapping[str, str] | None = None,
        names: Mapping[str, Sequence[str | None]] | None = None,
        repeats: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__()
        self._truth = dict(truth or {})
        self._ways = {
            QWEN: "eager",
            DEEPSEEK: "right",
            GEMINI: "never",
            JEV: "right",
            MSD: "right",
            QWEN38: "never",
            QWEN38T: "never",
            STORY_JEV: "eager",
            STORY_MSD: "eager",
        } | dict(ways or {})
        self._names = dict(names or {})
        self._repeats = dict(repeats or {})

    def asked_of(self, stage: str, repeat: int = 0) -> int:
        return sum(request.stage == stage and request.repeat == repeat for request in self.requests)

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        way = self._ways[request.stage]
        if request.repeat:
            way = self._repeats.get(request.stage, way)
        if way == "broken":
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        first, second = (block.splitlines()[1] for block in request.user.split("\n\n"))
        label = self._truth[f"{first}|{second}"]
        said = {"right": label == "same", "eager": label in ("same", "story"), "never": False}[way]
        if request.schema == DECISION_SCHEMA:
            high, low = (0.8, 0.2) if request.repeat else (0.9, 0.1)
            content = json.dumps({"noul": high if said else low})
        else:
            content = json.dumps({"same": said})
        turn = self._names.get(request.stage) or [None]
        named = turn[(self.asked_of(request.stage, request.repeat) - 1) % len(turn)]
        return self.result_for(request, FakeAnswer(content=content, answered_model=named))


def test_the_models_that_answered_are_shown_by_count_and_then_by_name() -> None:
    def shown(answered: Mapping[str, int], unnamed: int = 0) -> str:
        return CandidateScore(
            stage=JEV, model="typesafe/jev-1.13", answered=dict(answered), unnamed=unnamed
        ).models_shown

    assert shown({"y/beta": 87, "x/alpha": 130}) == "x/alpha (130), y/beta (87)"
    assert (
        shown({"y/beta": 5, "x/alpha": 5, "z/gamma": 9}) == "z/gamma (9), x/alpha (5), y/beta (5)"
    )
    assert shown({"x/alpha": 130}, 2) == "x/alpha (130); 2 answers name none"
    assert shown({"x/alpha": 130}, 1) == "x/alpha (130); 1 answer names none"
    assert shown({}, 41) == "none named; 41 answers name none"


async def test_the_study_names_the_models_that_answered_for_each_decision_candidate(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    names = {
        JEV: ["x/alpha", "x/alpha", "y/beta", None],
        MSD: ["microsoft/microsoft-decision-1-20261009"],
        QWEN: ["qwen/qwen3.7-flash-dated"],
        DEEPSEEK: ["broken/never-counted"],
    }
    judges = Judges(truth, {DEEPSEEK: "broken", GEMINI: "right"}, names)
    run_commands_over(committing_session, monkeypatch, tmp_path)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (judges, _Transport())
    )

    assert await cmd_cluster_study(None, True, None) == 0

    lines = capsys.readouterr().out.splitlines()
    # 41 answers of Jev, the four names in turn: 11 and 10 of the first, 10 and 10.
    assert "  models that answered: x/alpha (21), y/beta (10); 10 answers name none" in lines
    assert "  models that answered: microsoft/microsoft-decision-1-20261009 (41)" in lines
    # One such line under each decision candidate, and none under a chat candidate.
    assert sum("models that answered" in line for line in lines) == 2
    start = next(number for number, line in enumerate(lines) if line.startswith(f"{JEV} ("))
    assert lines[start].startswith(f"{JEV} (typesafe/jev-1.13): 41 pair(s), 0 failed")
    assert lines[start + 4].startswith("  models that answered: x/alpha")
    start = next(number for number, line in enumerate(lines) if line.startswith(f"{MSD} ("))
    assert lines[start + 5] == f"  never the proposal: {NEVER_PROPOSED[MSD]}"


async def test_a_candidate_counts_the_models_of_its_answers_and_not_of_a_failed_call(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    names = {QWEN: ["qwen/dated"], DEEPSEEK: ["never/counted"], JEV: ["x/alpha", None]}
    judges = Judges(truth, {DEEPSEEK: "broken", GEMINI: "right"}, names)
    cached = CachedProvider(judges, routing=Routing.load(), root=tmp_path / "cache")

    first = await study(committing_session, tmp_path, cached).run()
    second = await study(committing_session, tmp_path, cached).run()

    for report in (first, second):
        by_stage = {candidate.stage: candidate for candidate in report.candidates}
        assert (by_stage[QWEN].answered, by_stage[QWEN].unnamed) == ({"qwen/dated": 41}, 0)
        assert (by_stage[DEEPSEEK].answered, by_stage[DEEPSEEK].unnamed) == ({}, 0)
        assert (by_stage[GEMINI].answered, by_stage[GEMINI].unnamed) == ({}, 41)
        # A second study reads the names from the cache.
        assert (by_stage[JEV].answered, by_stage[JEV].unnamed) == ({"x/alpha": 21}, 20)
    assert all(candidate.from_cache == 41 for candidate in second.candidates[2:])


async def test_each_candidate_answers_every_labelled_pair_and_one_is_proposed(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth)

    report = await study(committing_session, tmp_path, judges).run()

    assert [candidate.stage for candidate in report.candidates] == list(CANDIDATE_STAGES)
    assert [judges.asked_of(stage) for stage in CANDIDATE_STAGES] == [41] * 7
    by_stage = {candidate.stage: candidate for candidate in report.candidates}
    assert all(candidate.measured for candidate in report.candidates)
    # Under 0.85 the labels hold 2 `same`, 2 `story` and 18 `different`.
    eager, right, never = (by_stage[stage].sets[SET_UNDER] for stage in (QWEN, DEEPSEEK, GEMINI))
    assert (eager.yes, eager.wrong_story, eager.wrong_different, eager.found, eager.same) == (
        4,
        2,
        0,
        2,
        2,
    )
    assert (right.yes, right.wrong, right.found, right.same) == (2, 0, 2, 2)
    assert (never.yes, never.found, never.same) == (0, 0, 2)
    everything = by_stage[DEEPSEEK].sets[SET_ALL]
    assert (everything.yes, everything.found, everything.same, everything.wrong) == (21, 21, 21, 0)
    # A decision candidate is counted at 0.5: Jev answers as DeepSeek does.
    assert by_stage[JEV].sets == by_stage[DEEPSEEK].sets
    assert len(by_stage[JEV].probabilities) == 41
    assert by_stage[QWEN].probabilities == {}
    # Jev and DeepSeek tie on the wrong merges and the found pairs, and Jev's call is
    # cheaper. Microsoft-Decision-1 ties too, and is never the proposal.
    assert by_stage[JEV].billed_per_call == Decimal("0.000042")
    assert report.candidate == JEV
    assert report.second_model == DEEPSEEK
    assert report.rules == [
        (RULE_UNSURE, False),
        (RULE_T_HIGH, False),
        (RULE_MEASURED, False),
        (RULE_FOUND_HALF, False),
    ]
    assert report.ok is True
    # Every call has its row, against item 1 of its pair: the decision stages twice.
    logged = (
        await committing_session.execute(
            select(LLMCall.stage, func.count())
            .where(LLMCall.ref_table == "news")
            .group_by(LLMCall.stage)
        )
    ).all()
    assert dict(tuple(row) for row in logged) == dict.fromkeys(CANDIDATE_STAGES, 41) | {
        JEV: 82,
        MSD: 82,
        STORY_JEV: 41,
        STORY_MSD: 41,
    }
    assert (
        await committing_session.execute(select(func.count()).select_from(Cluster))
    ).scalar_one() == 0


async def test_the_decision_candidates_get_their_tables(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)

    report = await study(committing_session, tmp_path, Judges(truth)).run()

    # 41 labels: 21 same, 2 story, 18 different; under 0.85 two of each but different.
    assert report.totals[SET_ALL] == Tally(same=21, story=2, different=18)
    assert report.totals[SET_UNDER] == Tally(same=2, story=2, different=18)
    assert list(report.stability) == list(report.cuts) == [JEV, MSD]
    # 0.9 and 0.8, or 0.1 and 0.2: no pair changes side, and each differs by 0.1.
    found = report.stability[JEV]
    assert (found.pairs, found.changed) == (41, 0)
    assert found.largest == pytest.approx(0.1)
    assert [line.every.yes for line in report.cuts[JEV]] == [21, 21, 21, 21, 21]
    assert [mix.middle for mix in report.mixes[JEV]] == [0, 0, 0]
    # Every pair is outside the middle, so a build pays the decision calls only.
    assert report.to_arbiter == 6
    assert report.mixes[JEV][0].rough_usd == 6 * Decimal("0.000042")
    # The story question is eager: same and story are a yes.
    story = report.stories[MSD][0]
    assert (story.yes, story.wrong, story.found_story, story.found_same) == (23, 0, 2, 21)


async def test_with_no_chat_candidate_to_propose_there_is_no_mix(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth, {QWEN: "never", DEEPSEEK: "never"})

    report = await study(committing_session, tmp_path, judges).run()

    assert report.candidate == JEV
    assert report.second_model is None
    assert report.mixes == {}
    assert list(report.cuts) == [JEV, MSD]


async def test_the_first_pass_comes_first_then_the_second_pass_then_the_story_question(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth)

    await study(committing_session, tmp_path, judges).run()

    asked = [(request.stage, request.repeat) for request in judges.requests]
    expected = [(stage, 0) for stage in CANDIDATE_STAGES for _pair in range(41)]
    expected += [(JEV, 1)] * 41 + [(MSD, 1)] * 41 + [(STORY_JEV, 0)] * 41 + [(STORY_MSD, 0)] * 41
    assert asked == expected


async def test_a_ceiling_cuts_the_story_question_first_and_then_the_second_pass(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth)
    # A call costs $0.000056 for Qwen3.7, $0.000224 for DeepSeek, $0.0015 for Gemini,
    # $0.000042 for each decision model and $0.000244 for each Qwen3.8 stage here. The
    # first pass is 41 calls of each, $0.096432; the first chunk of the second pass of Jev
    # passes the ceiling.
    ceiling = Decimal("0.0966")

    report = await study(committing_session, tmp_path, judges, max_usd=ceiling).run()

    by_stage = {candidate.stage: candidate for candidate in report.candidates}
    assert all(candidate.measured for candidate in report.candidates)
    assert (judges.asked_of(JEV, 1), by_stage[JEV].second_not_asked) == (8, 33)
    assert (judges.asked_of(MSD, 1), by_stage[MSD].second_not_asked) == (0, 41)
    assert (judges.asked_of(STORY_JEV), by_stage[JEV].story_not_asked) == (0, 41)
    assert by_stage[MSD].story_not_asked == 41
    assert report.stability[JEV].pairs == 8
    assert report.budget_exceeded is True
    assert report.candidate == JEV
    assert report.ok is True


async def test_a_decision_candidate_that_is_not_measured_gets_no_second_pass_and_no_story(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth, {MSD: "broken"})

    report = await study(committing_session, tmp_path, judges).run()

    by_stage = {candidate.stage: candidate for candidate in report.candidates}
    assert (by_stage[MSD].failed, by_stage[MSD].measured) == (41, False)
    assert (judges.asked_of(MSD, 1), judges.asked_of(STORY_MSD)) == (0, 0)
    assert list(report.stability) == list(report.stories) == [JEV]
    assert (judges.asked_of(JEV, 1), judges.asked_of(STORY_JEV)) == (41, 41)


async def test_a_failed_second_or_story_call_does_not_make_a_candidate_not_measured(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth, {STORY_JEV: "broken"}, repeats={JEV: "broken"})

    report = await study(committing_session, tmp_path, judges).run()

    jev = next(candidate for candidate in report.candidates if candidate.stage == JEV)
    assert (jev.measured, jev.failed, jev.second_failed, jev.story_failed) == (True, 0, 41, 41)
    assert report.stability[JEV].pairs == 0
    assert report.stories[JEV][0].failed == 41
    assert report.candidate == JEV


async def test_the_candidates_get_the_prompt_of_the_build_in_the_order_of_the_build(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth)

    await study(committing_session, tmp_path, judges).run()

    first = [request for request in judges.requests if request.stage == QWEN]
    last = [request for request in judges.requests if request.stage == QWEN38T]
    decided = [request for request in judges.requests if request.stage == JEV]
    assert [request.user for request in first] == [request.user for request in last]
    assert [request.user for request in first] == [request.user for request in decided[:41]]
    assert first[0].system == last[0].system
    assert first[0].schema == ARBITER_SCHEMA
    assert decided[0].schema == DECISION_SCHEMA
    # Item 1 is the item of the earlier post: the post of alpha in every pair here.
    assert all(request.user.splitlines()[1].startswith("Сообщение") for request in first)


async def test_a_pair_labelled_unsure_is_not_put_to_a_candidate(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path, unsure=3)
    judges = Judges(truth)

    report = await study(committing_session, tmp_path, judges).run()

    # 3 of the 27 labels of round 1 are unsure: under a fifth, so the study goes on.
    assert report.rounds[1].unsure == 3
    assert [judges.asked_of(stage) for stage in CANDIDATE_STAGES] == [38] * 7
    assert judges.asked_of(STORY_JEV) == 38
    assert all(candidate.pairs == 38 for candidate in report.candidates)
    assert report.ok is True


async def test_a_second_study_asks_no_model_and_reads_the_billed_cost_from_llm_calls(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth)
    cached = CachedProvider(judges, routing=Routing.load(), root=tmp_path / "cache")
    first = await study(committing_session, tmp_path, cached).run()

    second = await study(committing_session, tmp_path, cached).run()

    # Seven first passes, and two second passes and two story questions.
    assert judges.calls == 11 * 41
    assert second.candidate == first.candidate == JEV
    assert second.cost_usd == Decimal(0)
    assert all(candidate.from_cache == 41 for candidate in second.candidates)
    assert all(candidate.calls == 0 for candidate in second.candidates)
    # The mean bill of the paid rows of each stage, the second pass of Jev included.
    assert [candidate.billed_per_call for candidate in second.candidates] == [
        candidate.billed_per_call for candidate in first.candidates
    ]
    assert second.stability[JEV] == first.stability[JEV]


async def test_every_candidate_not_measured_fires_two_stop_rules(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth, dict.fromkeys(CANDIDATE_STAGES, "broken"))

    report = await study(committing_session, tmp_path, judges).run()

    assert not any(candidate.measured for candidate in report.candidates)
    assert report.candidate is None
    assert (RULE_MEASURED, True) in report.rules
    assert (RULE_FOUND_HALF, True) in report.rules
    assert report.ok is False
    # No decision candidate is measured, so nothing more is asked.
    assert judges.calls == 7 * 41


async def test_no_candidate_that_found_half_fires_a_stop_rule(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    judges = Judges(truth, {QWEN: "never", DEEPSEEK: "never", JEV: "never", MSD: "never"})

    report = await study(committing_session, tmp_path, judges).run()

    assert report.candidate is None
    assert (RULE_MEASURED, False) in report.rules
    assert (RULE_FOUND_HALF, True) in report.rules
    assert report.ok is False


async def test_a_study_with_arbiters_needs_a_provider(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path)
    build = Study(
        committing_session, None, SETTINGS, LABEL, arbiters=True, gold_file=gold_path(tmp_path)
    )

    with pytest.raises(RuntimeError, match="needs a provider"):
        await build.run()


# ------------------------------------------------------------------- round 2, stored


async def test_the_sample_of_round_2_is_drawn_where_round_1_points(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,))
    before = await table_counts(committing_session)

    report = await sample_round2(committing_session, SETTINGS, LABEL, root=tmp_path)

    assert report.rough == RoughValues(c_high=0.85, c_low=0.75, high_at_limit=False)
    taken = {stratum.stratum: (len(stratum.taken), stratum.exist) for stratum in report.drawn}
    # `high`, 0.85 to 0.95: the ten pairs of round 2. The six of round 1 carry a label.
    # The low strata: 0.70 to 0.75 and 0.65 to 0.70, two fresh pairs each.
    assert taken == {"high": (10, 10), "low_upper": (2, 2), "low_lower": (2, 2)}
    lines = _read_sample(sample_path(2, tmp_path))
    assert len(lines) == 14
    assert {line["round"] for line in lines} == {2}
    assert sorted({line["similarity"] for line in lines}) == [0.68, 0.73, 0.88, 0.93]
    labelled = {(line["a"], line["b"]) for line in read_gold(gold_path(tmp_path))}
    assert not labelled & {(line["a"], line["b"]) for line in lines}
    assert await table_counts(committing_session) == before

    with pytest.raises(SampleExists):
        await sample_round2(committing_session, SETTINGS, LABEL, root=tmp_path)


def _read_sample(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


async def test_round_2_is_refused_with_an_open_pair_of_round_1_and_writes_nothing(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,))
    kept = gold_path(tmp_path).read_text(encoding="utf-8").splitlines(keepends=True)
    gold_path(tmp_path).write_text("".join(kept[:-2]), encoding="utf-8")

    with pytest.raises(SampleRefused) as refused:
        await sample_round2(committing_session, SETTINGS, LABEL, root=tmp_path)

    assert str(refused.value) == "2 pair(s) of round 1 have no label yet: run `cluster label` first"
    assert not sample_path(2, tmp_path).exists()


async def test_round_2_is_refused_with_too_many_unsure_and_writes_nothing(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,), unsure=6)

    with pytest.raises(SampleRefused) as refused:
        await sample_round2(committing_session, SETTINGS, LABEL, root=tmp_path)

    assert str(refused.value) == (
        "6 of the 27 labels of round 1 are unsure (22.2%), and the limit is 20%"
    )
    assert not sample_path(2, tmp_path).exists()


# ------------------------------------------------------------------ the two commands


async def test_the_sample_command_of_round_2_prints_the_rough_values_and_the_strata(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,))
    run_commands_over(committing_session, monkeypatch, tmp_path)

    assert await cmd_cluster_sample(None, 2) == 0

    assert capsys.readouterr().out.splitlines() == [
        f"82 item(s) with a vector under {LABEL}, 0 without",
        "c_high 0.85, c_low 0.75",
        "high: 10 of 10, short of 60",
        "low_upper: 2 of 2, short of 20",
        "low_lower: 2 of 2, short of 20",
        "",
        f"14 pair(s) -> {tmp_path / 'pairs_round2.sample.jsonl'}",
    ]


async def test_the_study_command_prints_the_tables_and_exits_zero(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    truth = await labelled_corpus(committing_session, tmp_path)
    run_commands_over(committing_session, monkeypatch, tmp_path)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider",
        lambda routing, concurrency: (Judges(truth), _Transport()),
    )

    assert await cmd_cluster_study(None, True, None) == 0

    output = capsys.readouterr().out
    lines = output.splitlines()
    assert lines[0] == (
        f"labels: 41 pair(s) under {LABEL}; round 1: 27 with 0 unsure, round 2: 14 with 0 unsure"
    )
    counts = "band_0.80           3        3     1      2          0       0  "
    assert f"{counts}1 of 3, 0.33 (0.06 to 0.79)" in lines
    assert "band_0.45           0        0     0      0          0       0  no label" in lines
    assert "a band under 0.70 counts pairs with no link signal only" in lines
    assert "c_high 0.85, c_low 0.75" in lines
    assert (
        "t_high: the proposal is 0.85. High labels behind it: 10 of 10, 1.00 (0.72 to 1.00), "
        "0 not same"
    ) in lines
    assert "t_low: the proposal is 0.75" in lines
    assert "the calls of the weakest-pair check are not in these numbers" in lines
    assert (
        "  under the proposed t_high: 4 yes, wrong merges 2 story and 0 different; "
        "found 2 of 2 same"
    ) in lines
    assert f"proposal among the candidates: {JEV}" in lines
    # The sets with their totals, above the table of the candidates.
    assert "  all labelled pairs: 41 pair(s): 21 same, 2 story, 18 different" in lines
    assert (
        "a decision candidate is counted at the cut 0.5 here, so the proposal is not the best"
        in lines
    )
    assert (
        f"{JEV} (typesafe/jev-1.13): 41 pair(s), 0 failed, 0 not asked, $0.000042 a call as billed"
        in lines
    )
    # The three tables for information, and the story table.
    assert (
        f"  {JEV}: 41 pair(s) with two answers, 0 change side at 0.5, largest difference 0.1000, "
        "mean 0.1000; 0 failed, 0 not asked"
    ) in lines
    assert "the table of cuts, for information; it names no best cut" in lines
    assert f"second model: {DEEPSEEK}, which answers the pairs in the middle" in lines
    assert (
        "    middle 0.30 to 0.70: 0 labelled pair(s) in the middle, 0 left out, rough cost of a "
        "build $0.0003"
    ) in lines
    assert (
        "    0.50: 23 yes; wrong 0 of 18 different; found 2 of 2 story and 21 of 21 same" in lines
    )
    assert "  ok     at most 20% of the labels of a round are unsure" in lines
    assert "FAILED" not in output
    assert "confirmed" not in output


async def test_the_study_command_exits_one_when_a_stop_rule_fires_and_builds_no_provider(
    committing_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    await labelled_corpus(committing_session, tmp_path, rounds=(1,), unsure=6)
    run_commands_over(committing_session, monkeypatch, tmp_path)

    def no_provider(routing: Routing, concurrency: int) -> None:
        raise AssertionError("a study without --arbiters must not build a provider")

    monkeypatch.setattr("meshbowl.cli.build_llm_provider", no_provider)

    assert await cmd_cluster_study(None, False, None) == 1

    lines = capsys.readouterr().out.splitlines()
    assert "  FAILED at most 20% of the labels of a round are unsure" in lines
    assert lines[-1] == "a stop rule fired: stop and report, do not tune"


def test_the_parser_takes_the_options_of_cluster_study() -> None:
    parser = build_parser()

    bare = parser.parse_args(["cluster", "study"])
    assert (bare.cluster_command, bare.schema, bare.arbiters, bare.max_usd) == (
        "study",
        None,
        False,
        None,
    )
    full = parser.parse_args(
        ["cluster", "study", "--schema", "canon_v6", "--arbiters", "--max-usd", "1.5"]
    )
    assert (full.schema, full.arbiters, full.max_usd) == ("canon_v6", True, Decimal("1.5"))
