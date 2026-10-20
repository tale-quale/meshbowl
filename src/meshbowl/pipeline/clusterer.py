"""Clustering: pairs, signals, the samples, the labels, the study, and events and stories.

Design in ``docs/epics/clustering.md``, "Signals", "Step 1 — labels" and the study; the
decisions are ADR-164 to ADR-174. This module holds what ``cluster sample``,
``cluster label``, ``cluster study``, ``cluster add`` and ``cluster build`` need. The arbiter
candidates of the study, and the decision models among them, are in
``docs/epics/arbiter-candidates.md`` (ADR-178 to ADR-183). Events and stories, which
``cluster add`` grows and ``cluster build`` replays, are in
``docs/epics/stories-and-events.md`` (ADR-192 to ADR-197).

Six rules govern it.

**A pair is two items of two different posts at most ``max_gap_days`` apart** for the
sample, the labels and the study. Events and stories have no such window: a new item is
compared with the items of the nearest open events (ADR-193, ADR-195).

**A signal belongs to a pair of posts, and only when each post has exactly one item.** A
link or a forward is a fact about the post, and nothing says which of its items it is
about.

**The same schema gives the same sample.** Inside a stratum the pairs are put in the order
of a sha256 and the first ones are taken, so no row id and no row order decides.

**Items are settled in a fixed order.** The post time, then the content hash: the same
items, the same settings and the same model answers give the same events. ``cluster add``
adds and never renumbers; a replay makes new numbers and deletes the scores of the ranker
(ADR-193).

**A wrong merge costs more than a wrong split.** A shared link never merges alone, only a
close pair joins by its similarity alone, and a chain guard checks an arbiter join against
the event's seed (ADR-167, ADR-169, ADR-193).

**The functions that compute take rows and return rows.** The sample and the study read
the database in :func:`read_corpus`; :class:`ClusterRun` reads and writes events and
stories and asks the model. ``cluster sample`` calls no model and writes no table, and
``cluster label`` reads no database at all: a sample line holds all it shows.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from itertools import batched
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
import numpy.typing as npt
import structlog
import yaml
from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, and_, bindparam, delete, func, insert, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import (
    Channel,
    Cluster,
    ClusterFailure,
    ClusterNews,
    Entity,
    LLMCall,
    News,
    NewsEntity,
    Post,
    Story,
)
from meshbowl.llm.base import (
    DECISION_SCHEMA,
    DEFAULT_CONCURRENCY,
    BilledCheck,
    LLMProvider,
    LLMRequest,
    LLMResult,
    LLMUsage,
    parse_answer,
)
from meshbowl.llm.cache import stored_answer
from meshbowl.llm.log import record_calls
from meshbowl.llm.routing import (
    CHAT,
    DECISIONS,
    BudgetExceeded,
    CostBudget,
    Routing,
    StageRouting,
)
from meshbowl.pipeline.canon import CHARS_PER_TOKEN, own_usernames_by_channel
from meshbowl.pipeline.canonicalizer import is_promotion_link

log = structlog.get_logger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]

CLUSTERING_CONFIG = _REPO_ROOT / "configs" / "clustering.yaml"

#: Where the sample files and the gold file live. Read at call time, so a test can move it.
GOLD_ROOT = _REPO_ROOT / "eval" / "gold"
GOLD_FILE_NAME = "pairs.jsonl"

Vectors = npt.NDArray[np.float64]

#: Two post ids, the smaller first.
PostPair = tuple[int, int]
#: Two content hashes, the smaller first. The key of a pair in every file (ADR-038).
PairKey = tuple[str, str]

LINK_KINDS = ("arxiv", "github", "exact_link")
"""The three kinds of a link signal, in the order in which the first that fits wins."""

TELEGRAM_HOSTS = ("t.me", "telegram.me")

LABELS = ("same", "story", "different", "unsure")
#: The round of labels under the guide of a story (ADR-194).
STORY_ROUND = 3
#: The second round under that guide, drawn from `canon_v7` (ADR-202).
ROUND4 = 4
#: The rounds whose lines the story study reads; the event study reads the others.
STORY_ROUNDS = (STORY_ROUND, ROUND4)
#: The letter the owner types, and the label it writes.
ANSWERS = {"y": "same", "s": "story", "n": "different", "u": "unsure"}

BAND_WIDTH = 0.05
#: The lower edge of every band, from -1.00 to 0.95.
BAND_EDGES = tuple(round(step * BAND_WIDTH, 2) for step in range(-20, 20))

#: Under this similarity a linked pair of two channels is in the stratum ``link``.
LINK_STRATUM_UNDER = 0.70
#: From this similarity a pair of one channel is in the stratum ``same_channel``.
SAME_CHANNEL_FROM = 0.70

#: Round 1: each stratum and its number of pairs, in the order a pair is tried against.
ROUND1_QUOTAS: tuple[tuple[str, int], ...] = (
    ("link", 10),
    ("same_channel", 10),
    ("band_0.55", 4),
    ("band_0.60", 6),
    ("band_0.65", 10),
    ("band_0.70", 12),
    ("band_0.75", 14),
    ("band_0.80", 16),
    ("band_0.85", 16),
    ("band_0.90", 12),
    ("band_0.95", 10),
)


# ------------------------------------------------------------------------------ config


def checked_cut(value: float, name: str) -> float:
    """A cut of a decision arbiter, which must be above 0 and under 1 (ADR-182)."""
    if not 0 < value < 1:
        raise ValueError(f"{name} {value:g} is not above 0 and under 1")
    return value


def checked_zone(low: float, high: float) -> tuple[float, float]:
    """The middle zone of the two-model arbiter: ``0 < low < high < 1`` (ADR-190)."""
    if not 0 < low < high < 1:
        raise ValueError(f"the middle zone {low:g} to {high:g} is not 0 < low < high < 1")
    return low, high


@dataclass(frozen=True, slots=True)
class ClusteringConfig:
    """Everything in ``configs/clustering.yaml``."""

    #: Two posts further apart are never compared (ADR-015).
    max_gap_days: int
    #: Only a pair inside it merges by similarity alone (ADR-169).
    auto_gap_hours: int
    #: A link on more posts of one channel is a footer, and does not count for them.
    link_max_posts_per_channel: int
    #: The share of pairs with no answer over which the pairwise build wrote nothing
    #: (ADR-173). No command reads it since ADR-193: a run stops at an item with no answer.
    max_unanswered_share: float
    #: The four values the owner sets after the study (ADR-172). Empty until then.
    t_high: float | None
    t_low: float | None
    measured_on: str | None
    arbiter_stage: str | None
    #: The lower edge of the lowest band of round 1.
    sample_floor: float
    #: The probability from which a decision arbiter's answer is a "yes" (ADR-182). Read
    #: only for one decision arbiter with no middle stage, and refused with one (ADR-190).
    arbiter_cut: float | None = None
    #: The chat stage that answers the pairs of the middle zone (ADR-186). With it set the
    #: arbiter is two models.
    middle_stage: str | None = None
    #: The middle zone: a first probability strictly between the two goes to the middle
    #: stage (ADR-187). Checked at every load, also with no middle stage.
    middle_low: float = 0.2
    middle_high: float = 0.8
    #: Stories and events (ADR-192 to ADR-197). The nearest open events a new item looks
    #: at, counted as different stories.
    search_width: int = 5
    #: A story with no new item for this long, by post time, closes (ADR-195).
    story_close_days: int = 90
    #: The story question: its floor and its stage, set by the owner after the story study
    #: (ADR-194). Empty: each new event is its own story.
    story_floor: float | None = None
    story_stage: str | None = None
    #: The stage of the monthly check. Empty: the check is off (ADR-195).
    merge_stage: str | None = None
    #: An item older than the newest settled item by more turns a run into a replay.
    late_hours: int = 24
    #: After so many failed runs an item becomes its own story, with a mark (ADR-197).
    failed_runs_limit: int = 3
    #: Two events whose seeds are at most this far apart can be bridged by an item that
    #: both take (ADR-199).
    bridge_hours: int = 24

    @classmethod
    def load(cls, path: Path | None = None) -> ClusteringConfig:
        raw = yaml.safe_load((path or CLUSTERING_CONFIG).read_text(encoding="utf-8"))

        def optional[T](key: str, kind: Callable[[Any], T]) -> T | None:
            value = raw[key]
            return None if value is None else kind(value)

        def cut(value: Any) -> float:
            return checked_cut(float(value), "arbiter_cut")

        try:
            config = cls(
                max_gap_days=int(raw["max_gap_days"]),
                auto_gap_hours=int(raw["auto_gap_hours"]),
                link_max_posts_per_channel=int(raw["link_max_posts_per_channel"]),
                max_unanswered_share=float(raw["max_unanswered_share"]),
                t_high=optional("t_high", float),
                t_low=optional("t_low", float),
                measured_on=optional("measured_on", str),
                arbiter_stage=optional("arbiter_stage", str),
                sample_floor=float(raw["sample"]["floor"]),
                arbiter_cut=optional("arbiter_cut", cut),
                middle_stage=optional("middle_stage", str),
                middle_low=float(raw["middle_low"]),
                middle_high=float(raw["middle_high"]),
                search_width=int(raw["search_width"]),
                story_close_days=int(raw["story_close_days"]),
                story_floor=optional("story_floor", float),
                story_stage=optional("story_stage", str),
                merge_stage=optional("merge_stage", str),
                late_hours=int(raw["late_hours"]),
                failed_runs_limit=int(raw["failed_runs_limit"]),
                bridge_hours=int(raw["bridge_hours"]),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"configs/clustering.yaml lacks a setting: {exc}") from exc
        checked_zone(config.middle_low, config.middle_high)
        return config

    @property
    def max_gap(self) -> timedelta:
        return timedelta(days=self.max_gap_days)

    @property
    def auto_gap(self) -> timedelta:
        return timedelta(hours=self.auto_gap_hours)

    @property
    def story_close(self) -> timedelta:
        return timedelta(days=self.story_close_days)

    @property
    def late(self) -> timedelta:
        return timedelta(hours=self.late_hours)

    @property
    def bridge(self) -> timedelta:
        return timedelta(hours=self.bridge_hours)


# ------------------------------------------------------------------------------- rows


@dataclass(frozen=True, slots=True)
class ClusterPost:
    """What clustering reads of one post."""

    id: int
    channel_id: int
    #: The canonical username of the channel.
    channel: str
    msg_id: int
    url: str
    published_at: datetime
    links: tuple[str, ...] = ()
    is_forward: bool = False
    fwd_from_username: str | None = None
    fwd_from_msg_id: int | None = None
    #: Channels with one owner group are one channel for a cluster (ADR-013).
    owner_group: str | None = None


@dataclass(frozen=True, slots=True)
class ClusterItem:
    """One news item. Its vector is the row of the same position in the array beside it."""

    id: int
    post_id: int
    idx: int
    content_sha256: str
    sentence: str
    #: The quote from the post, and the names of ``news_entities`` in the order of their
    #: normalized name. Only the arbiter reads them.
    fragment: str | None = None
    names: tuple[str, ...] = ()


# ------------------------------------------------------------------------------ links


@dataclass(frozen=True, slots=True, order=True)
class LinkKey:
    """What two links must share to be one link: a kind, and the key inside that kind."""

    kind: str
    key: str


# ``/abs/<id>`` and ``/pdf/<id>`` are one paper, and a version like ``v2`` is dropped.
_ARXIV_PATH = re.compile(r"/(?:abs|pdf)/(?P<id>.+?)(?:v\d+)?(?:\.pdf)?/?")


def _split(link: str) -> tuple[str, str, str, str] | None:
    """Scheme, host with its port, path and query of a link, or nothing when it cannot be read."""
    try:
        parts = urlsplit(link.strip())
    except ValueError:
        return None
    return parts.scheme, parts.netloc, parts.path, parts.query


def clean_link(link: str) -> str:
    """A link as two posts must share it to carry the signal ``exact_link``.

    Scheme and host in lower case, ``http`` as ``https``, a leading ``www.`` dropped, the
    fragment dropped, query parameters that start with ``utm_`` dropped, a slash at the
    end dropped. The path and the other parameters stay as written: they can be case
    sensitive.
    """
    split = _split(link)
    if split is None:
        return link.strip()
    scheme, netloc, path, query = split
    scheme = scheme.lower()
    if scheme == "http":
        scheme = "https"
    user, at, host = netloc.rpartition("@")
    netloc = f"{user}{at}{host.lower().removeprefix('www.')}"
    kept = "&".join(
        parameter
        for parameter in query.split("&")
        if parameter and not parameter.partition("=")[0].startswith("utm_")
    )
    if netloc:
        cleaned = f"{scheme}://{netloc}{path}" if scheme else f"//{netloc}{path}"
    else:
        cleaned = f"{scheme}:{path}" if scheme else path
    if kept:
        cleaned = f"{cleaned}?{kept}"
    return cleaned.removesuffix("/")


def link_key(link: str) -> LinkKey:
    """The kind of a link and its key: the first of the three kinds that fits.

    A GitHub link with no repository part is not of the kind ``github``, and an arXiv
    link that names no paper is not of the kind ``arxiv``. Both are cleaned as any other
    link.
    """
    cleaned = clean_link(link)
    split = _split(cleaned)
    if split is not None:
        _scheme, netloc, path, _query = split
        host = netloc.rpartition("@")[2].partition(":")[0]
        if host == "arxiv.org":
            paper = _ARXIV_PATH.fullmatch(path)
            if paper is not None:
                return LinkKey("arxiv", paper["id"].lower())
        if host == "github.com":
            segments = [segment for segment in path.split("/") if segment]
            if len(segments) >= 2:
                repository = f"{segments[0]}/{segments[1].removesuffix('.git')}"
                return LinkKey("github", repository.lower())
    return LinkKey("exact_link", cleaned)


def points_to_telegram(link: str) -> bool:
    """True for a link to ``t.me`` or ``telegram.me``.

    A link with no scheme and no host is one too. The parser stores a hashtag as
    ``?q=%23tag``, which is relative to the page it was read from, and that page is
    ``t.me/s/<channel>``. Two channels that use one hashtag do not share a page.
    """
    split = _split(link)
    if split is None:
        return False
    scheme, netloc, _path, _query = split
    if not scheme and not netloc:
        return True
    host = netloc.rpartition("@")[2].partition(":")[0].lower().removeprefix("www.")
    return host in TELEGRAM_HOSTS


def counted_links(
    posts: Iterable[ClusterPost],
    own_usernames: Mapping[int, Sequence[str]],
    settings: ClusteringConfig,
) -> dict[int, frozenset[LinkKey]]:
    """The links that count for each post, by post id.

    A link does not count for a post when it points to Telegram, when it is the channel's
    own promotion (ADR-078), or when it is a footer: it sits on more than
    ``link_max_posts_per_channel`` posts of the same channel that were published at most
    ``max_gap_days`` before or after this post. The post itself is one of those posts. A
    footer of one channel still counts for the posts of another channel.
    """
    keys: dict[int, set[LinkKey]] = {}
    carriers: dict[tuple[int, LinkKey], list[datetime]] = {}
    by_id: dict[int, ClusterPost] = {}
    for post in posts:
        by_id[post.id] = post
        own = own_usernames.get(post.channel_id, ())
        found = {
            link_key(link)
            for link in post.links
            if not points_to_telegram(link) and not is_promotion_link(link, own)
        }
        keys[post.id] = found
        for key in found:
            carriers.setdefault((post.channel_id, key), []).append(post.published_at)

    counted: dict[int, frozenset[LinkKey]] = {}
    for post_id, found in keys.items():
        post = by_id[post_id]
        counted[post_id] = frozenset(
            key
            for key in found
            if sum(
                abs(moment - post.published_at) <= settings.max_gap
                for moment in carriers[(post.channel_id, key)]
            )
            <= settings.link_max_posts_per_channel
        )
    return counted


# ---------------------------------------------------------------------------- signals


@dataclass(frozen=True, slots=True)
class Signal:
    """What ties two posts outside their vectors. Both facts are kept: a pair can have both."""

    forward: bool = False
    #: The first of ``arxiv``, ``github`` and ``exact_link`` that the two posts share.
    link: str | None = None

    @property
    def reason(self) -> str | None:
        """The signal of the pair as a build names it: a forward comes before a link."""
        return "forward" if self.forward else self.link


NO_SIGNAL = Signal()


def _post_pair(first: int, second: int) -> PostPair:
    return (first, second) if first < second else (second, first)


def find_signals(
    posts: Sequence[ClusterPost],
    item_counts: Mapping[int, int],
    own_usernames: Mapping[int, Sequence[str]],
    settings: ClusteringConfig,
) -> dict[PostPair, Signal]:
    """The signal of every pair of posts that has one.

    ``posts`` is every post of the schema, also a post with no item: a footer is counted
    over all of them. ``item_counts`` gives the items of a post, and ``own_usernames``
    every name a channel answers to, by channel id.

    - ``forward``: one post is a forward and the other is its stored origin, or both are
      forwards of the same origin channel and message. The origin channel is found
      through the names of ``own_usernames``, so an alias names the same channel.
    - a link: both posts share a link that counts for each of them.

    A signal holds only when both posts have exactly one item, and only when the posts
    are at most ``max_gap_days`` apart.
    """
    single = [post for post in posts if item_counts.get(post.id, 0) == 1]
    by_id = {post.id: post for post in single}

    def tied(groups: Iterable[Sequence[int]]) -> set[PostPair]:
        pairs: set[PostPair] = set()
        for group in groups:
            members = sorted(set(group))
            for place, first in enumerate(members):
                for second in members[place + 1 :]:
                    gap = abs(by_id[first].published_at - by_id[second].published_at)
                    if gap <= settings.max_gap:
                        pairs.add((first, second))
        return pairs

    channel_of = {
        name.casefold(): channel_id for channel_id, names in own_usernames.items() for name in names
    }
    origins: dict[tuple[int | str, int], list[int]] = {}
    for post in single:
        if post.is_forward and post.fwd_from_username and post.fwd_from_msg_id is not None:
            name = post.fwd_from_username.casefold()
            origin = (channel_of.get(name, name), post.fwd_from_msg_id)
            origins.setdefault(origin, []).append(post.id)
    for post in single:
        stored = (post.channel_id, post.msg_id)
        if stored in origins:
            origins[stored].append(post.id)
    forwards = tied(origins.values())

    counted = counted_links(posts, own_usernames, settings)
    carriers: dict[LinkKey, list[int]] = {}
    for post in single:
        for key in counted[post.id]:
            carriers.setdefault(key, []).append(post.id)
    links: dict[PostPair, str] = {}
    for kind in LINK_KINDS:
        shared = tied(group for key, group in carriers.items() if key.kind == kind)
        for pair in shared:
            links.setdefault(pair, kind)

    return {
        pair: Signal(forward=pair in forwards, link=links.get(pair))
        for pair in forwards | links.keys()
    }


# ------------------------------------------------------------------------------ pairs


@dataclass(frozen=True, slots=True)
class Pair:
    """Two items of two different posts at most ``max_gap_days`` apart."""

    #: The item with the smaller content hash.
    a: ClusterItem
    b: ClusterItem
    similarity: float
    #: True when both posts are of one channel.
    one_channel: bool
    #: The time between the two posts.
    gap: timedelta
    signal: Signal = NO_SIGNAL

    @property
    def key(self) -> PairKey:
        return (self.a.content_sha256, self.b.content_sha256)


def cosine_matrix(vectors: Vectors) -> Vectors:
    """The cosine similarity of every row with every row."""
    if len(vectors) == 0:
        return np.zeros((0, 0), dtype=np.float64)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    unit = vectors / norms
    result: Vectors = unit @ unit.T
    return result


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MICROSECOND = timedelta(microseconds=1)


def find_pairs(
    items: Sequence[ClusterItem],
    similarity: Vectors,
    posts: Mapping[int, ClusterPost],
    signals: Mapping[PostPair, Signal],
    settings: ClusteringConfig,
    *,
    floor: float,
) -> list[Pair]:
    """Every pair at ``floor`` or more, and every pair with a signal at any similarity.

    ``similarity`` is :func:`cosine_matrix` over the vectors of ``items``, in their order.
    The pairs come back in the order of their two content hashes, so the order of the
    rows decides nothing.
    """
    count = len(items)
    if count < 2:
        return []
    post_ids = np.array([item.post_id for item in items], dtype=np.int64)
    moments = np.array(
        [(posts[item.post_id].published_at - _EPOCH) // _MICROSECOND for item in items],
        dtype=np.int64,
    )
    wanted = (
        np.triu(np.ones((count, count), dtype=np.bool_), k=1)
        & (post_ids[:, None] != post_ids[None, :])
        & (np.abs(moments[:, None] - moments[None, :]) <= settings.max_gap // _MICROSECOND)
        & (similarity >= floor)
    )
    found = {(int(first), int(second)) for first, second in zip(*np.nonzero(wanted), strict=True)}

    # A signal is between two posts of one item each, so it names one pair of items.
    places: dict[int, list[int]] = {}
    for place, item in enumerate(items):
        places.setdefault(item.post_id, []).append(place)
    for first_post, second_post in signals:
        left, right = places.get(first_post, []), places.get(second_post, [])
        if len(left) == 1 and len(right) == 1:
            found.add((min(left[0], right[0]), max(left[0], right[0])))

    pairs = [pair_at(items, similarity, posts, signals, first, second) for first, second in found]
    pairs.sort(key=lambda pair: pair.key)
    return pairs


def pair_at(
    items: Sequence[ClusterItem],
    similarity: Vectors,
    posts: Mapping[int, ClusterPost],
    signals: Mapping[PostPair, Signal],
    first: int,
    second: int,
) -> Pair:
    """The pair of the items at two positions. The caller knows that they are a pair."""
    a, b = sorted((items[first], items[second]), key=lambda item: (item.content_sha256, item.id))
    post_a, post_b = posts[a.post_id], posts[b.post_id]
    return Pair(
        a=a,
        b=b,
        similarity=float(similarity[first, second]),
        one_channel=post_a.channel_id == post_b.channel_id,
        gap=abs(post_a.published_at - post_b.published_at),
        signal=signals.get(_post_pair(post_a.id, post_b.id), NO_SIGNAL),
    )


# ----------------------------------------------------------------------------- sampling


def band_of(similarity: float) -> float:
    """The lower edge of the band of a similarity.

    A band holds its lower edge and not its upper one: 0.85 exactly is in the band of
    0.85. The top band, 0.95, holds 1.00.
    """
    return BAND_EDGES[max(bisect_right(BAND_EDGES, similarity) - 1, 0)]


def band_name(edge: float) -> str:
    return f"band_{edge:.2f}"


def round1_stratum(pair: Pair, floor: float) -> str | None:
    """The stratum of round 1 that takes a pair: the first that fits, or none.

    So a band under 0.70 holds only pairs with no link signal, and a band at 0.70 or more
    holds linked pairs too. A pair of two channels under ``floor`` with no link, and a
    pair of one channel under 0.70, are in no stratum.
    """
    if pair.one_channel:
        return "same_channel" if pair.similarity >= SAME_CHANNEL_FROM else None
    if pair.signal.link is not None and pair.similarity < LINK_STRATUM_UNDER:
        return "link"
    if pair.similarity < floor:
        return None
    return band_name(band_of(pair.similarity))


def sample_order(round_name: str, key: PairKey) -> str:
    """What the pairs of a stratum are sorted by: the round name and the two hashes."""
    return hashlib.sha256(f"{round_name}|{key[0]}|{key[1]}".encode()).hexdigest()


def round_name(round_number: int) -> str:
    return f"round{round_number}"


@dataclass(frozen=True, slots=True)
class Drawn:
    """One stratum of a sample: the pairs that exist, and those that were taken."""

    stratum: str
    quota: int
    exist: int
    taken: tuple[Pair, ...]


def draw_round1(pairs: Iterable[Pair], floor: float) -> list[Drawn]:
    """The sample of round 1, one entry per stratum in the order of the design.

    A stratum with fewer pairs than its number gives all it has.
    """
    strata: dict[str, list[Pair]] = {name: [] for name, _quota in ROUND1_QUOTAS}
    for pair in pairs:
        stratum = round1_stratum(pair, floor)
        if stratum in strata:
            strata[stratum].append(pair)
    name = round_name(1)
    return [
        Drawn(
            stratum=stratum,
            quota=quota,
            exist=len(strata[stratum]),
            taken=tuple(
                sorted(strata[stratum], key=lambda pair: sample_order(name, pair.key))[:quota]
            ),
        )
        for stratum, quota in ROUND1_QUOTAS
    ]


# -------------------------------------------------------------------------- the files


class SampleExists(RuntimeError):
    """A sample file is never overwritten: the labels in the gold file were drawn from it."""

    def __init__(self, path: Path) -> None:
        super().__init__(f"{path} exists, and a sample file is never overwritten")


class GoldFileInvalid(ValueError):
    """A line of a sample file or of the gold file that cannot be read."""

    def __init__(self, path: Path, line: int, reason: str) -> None:
        super().__init__(f"{path}, line {line}: {reason}")


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sample_line(
    pair: Pair,
    posts: Mapping[int, ClusterPost],
    *,
    round_number: int,
    stratum: str,
    embedding_model: str,
    post_items: Mapping[int, Sequence[ClusterItem]] | None = None,
) -> dict[str, Any]:
    """One line of a sample file: all that ``cluster label`` shows, and what the study reads.

    ``similarity`` is what the sampler saw. The study computes it again from the schema.
    With ``post_items``, the items of each post, a side also holds the sentences of the
    other items of its post in item order, which ``cluster label`` shows as not compared
    (ADR-206); an item alone in its post has none.
    """
    line: dict[str, Any] = {
        "a": pair.a.content_sha256,
        "b": pair.b.content_sha256,
        "round": round_number,
        "stratum": stratum,
        "similarity": round(pair.similarity, 4),
        "embedding_model": embedding_model,
    }
    for side, item in (("a", pair.a), ("b", pair.b)):
        post = posts[item.post_id]
        line[f"{side}_channel"] = post.channel
        line[f"{side}_published_at"] = _stamp(post.published_at)
        line[f"{side}_url"] = post.url
        line[f"{side}_idx"] = item.idx
        line[f"{side}_sentence"] = item.sentence
        if post_items is not None:
            line[f"{side}_others"] = [
                other.sentence
                for other in sorted(post_items.get(item.post_id, ()), key=lambda other: other.idx)
                if other.id != item.id
            ]
    return line


def items_by_post(items: Iterable[ClusterItem]) -> dict[int, list[ClusterItem]]:
    """The items of each post, by post id: what :func:`sample_line` shows beside a side."""
    found: dict[int, list[ClusterItem]] = {}
    for item in items:
        found.setdefault(item.post_id, []).append(item)
    return found


def _dump(line: Mapping[str, Any]) -> str:
    return json.dumps(line, ensure_ascii=False)


def sample_path(round_number: int, root: Path | None = None) -> Path:
    return (root or GOLD_ROOT) / f"pairs_{round_name(round_number)}.sample.jsonl"


def gold_path(root: Path | None = None) -> Path:
    return (root or GOLD_ROOT) / GOLD_FILE_NAME


def write_sample(path: Path, lines: Sequence[Mapping[str, Any]]) -> None:
    """Write a sample file that does not exist yet. An existing one is left as it is."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{_dump(line)}\n" for line in lines)
    except FileExistsError:
        raise SampleExists(path) from None


def _read_lines(path: Path, *, labelled: bool) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not raw.strip():
            continue
        try:
            line = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GoldFileInvalid(path, number, f"not JSON ({exc.msg})") from None
        if not isinstance(line, dict):
            raise GoldFileInvalid(path, number, "not a JSON object")
        a, b = line.get("a"), line.get("b")
        if not isinstance(a, str) or not isinstance(b, str):
            raise GoldFileInvalid(path, number, "`a` and `b` must be two content hashes")
        if a > b:
            raise GoldFileInvalid(path, number, "`a` must be the smaller of the two hashes")
        if labelled and line.get("label") not in LABELS:
            raise GoldFileInvalid(path, number, f"`label` must be one of {', '.join(LABELS)}")
        lines.append(line)
    return lines


def read_samples(root: Path | None = None) -> list[dict[str, Any]]:
    """The lines of every sample file that exists, in the order of the file names."""
    found: list[dict[str, Any]] = []
    for path in sorted((root or GOLD_ROOT).glob("pairs_round*.sample.jsonl")):
        found.extend(_read_lines(path, labelled=False))
    return found


def read_gold(path: Path | None = None) -> list[dict[str, Any]]:
    """Every answer of the gold file, in the order it was given. Empty with no file."""
    path = path or gold_path()
    return _read_lines(path, labelled=True) if path.exists() else []


def append_gold(path: Path, line: Mapping[str, Any]) -> None:
    """Add one answer to the gold file, and have it on disk before the next question."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{_dump(line)}\n")
        handle.flush()
        os.fsync(handle.fileno())


def pair_key(line: Mapping[str, Any]) -> PairKey:
    return (str(line["a"]), str(line["b"]))


def round_of(line: Mapping[str, Any]) -> int:
    return int(line.get("round", 0))


def last_answers(
    gold: Iterable[Mapping[str, Any]], *, story: bool = False
) -> dict[PairKey, Mapping[str, Any]]:
    """The answer that stands for each pair: the last line of a pair wins.

    The event study reads the lines of rounds 1 and 2. Rounds 3 and 4 ask under the guide
    of a story (ADR-194, ADR-202), so their lines are read with ``story`` only, and a pair
    of an earlier round keeps its earlier line for the event study.
    """
    return {pair_key(line): line for line in gold if (round_of(line) in STORY_ROUNDS) is story}


@dataclass(frozen=True, slots=True)
class LabelledPair:
    """A label whose two items are in the schema, with the similarity the schema gives."""

    key: PairKey
    label: str
    similarity: float
    line: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Labelled:
    pairs: tuple[LabelledPair, ...]
    #: Labels with an item that is not in the schema. They are counted and left out.
    gone: int


def labelled_pairs(
    gold: Iterable[Mapping[str, Any]], items: Sequence[ClusterItem], similarity: Vectors
) -> Labelled:
    """The labels of the gold file as one schema sees them.

    ``items`` are the items of the schema that have a vector, and ``similarity`` is
    :func:`cosine_matrix` over them. The similarity of a line is never read: a label is
    tied to two items, and the number is computed from the vectors they have now.
    """
    places: dict[str, int] = {}
    for place, item in enumerate(items):
        places.setdefault(item.content_sha256, place)
    found: list[LabelledPair] = []
    gone = 0
    for key, line in last_answers(gold).items():
        first, second = places.get(key[0]), places.get(key[1])
        if first is None or second is None:
            gone += 1
            continue
        found.append(
            LabelledPair(
                key=key,
                label=str(line["label"]),
                similarity=float(similarity[first, second]),
                line=line,
            )
        )
    return Labelled(pairs=tuple(found), gone=gone)


#: The Yandex list (ADR-205, ADR-208): the `story` pairs of round 4 about the attacks on
#: the data centres of Yandex, which the story study prints its found rates without.
STORY_LIST_FILE_NAME = "story_yandex_attacks.jsonl"
STORY_LIST_WORDS = re.compile("Яндекс|дата-центр|Рунет")


def story_list(gold: Iterable[Mapping[str, Any]]) -> list[PairKey]:
    """The round-4 pairs whose last answer is `story` and whose two sentences match.

    In the order of the gold file. The words are :data:`STORY_LIST_WORDS`.
    """
    return [
        key
        for key, line in last_answers(gold, story=True).items()
        if round_of(line) == ROUND4
        and line["label"] == "story"
        and all(STORY_LIST_WORDS.search(str(line[f"{side}_sentence"])) for side in ("a", "b"))
    ]


def story_list_path(root: Path | None = None) -> Path:
    return (root or GOLD_ROOT) / STORY_LIST_FILE_NAME


# -------------------------------------------------------------------------- labelling


def label_order(key: PairKey) -> str:
    """What ``cluster label`` sorts the pairs by, so the strata are mixed."""
    return hashlib.sha256(f"{key[0]}|{key[1]}".encode()).hexdigest()


_KEYS_LINES = (
    "[y] same happening   [s] same story, another happening   [n] different\n"
    "[u] cannot tell      [b] back one pair                   [q] stop"
)

_STORY_KEYS_LINES = (
    "[y] the same happening   [s] the same story, another event   [n] another story\n"
    "[u] cannot tell          [b] back one pair                   [q] stop"
)

#: The guide of a story round: the rule of ADR-215 in the general words of
#: `stories-and-events.md`, "The rule, in general words", with the series rule and the two
#: sentences only (ADR-206). Its examples name no real entity. It is shown once, before the
#: first pair of each story round.
STORY_GUIDE = """\
This round asks about stories. A story is one subject and everything that develops from
it. The subject is one specific thing: one object, one occurrence, one decision or one
situation. Its story holds its plans, rumours and announcements, what happens to it, what
changes in it, what follows from it, and how others judge it or decide about it. The
subject decides, not who acts. Another story is another instance of the same kind
(another version, edition or occurrence planned on its own), a new action of an acting
entity on its own subject, even as a reply, or a subject that only shares an entity, a
place or a field. Happenings of the same kind aimed at the same target, with their
effects, are one story, an event per happening. A later time alone never makes another
story. Judge the two sentences only. The other news of the post do not count.

  "A phone is announced", "the phone has battery problems", "critics rate the phone":
      one story, three events; "the next model of the phone is announced": another story
  "Company A cuts its prices", "company B cuts its own prices in reply": two stories
  "A concert is confirmed", "it is gone from the site", "it is cancelled": one story,
      three events; another concert is another story
  "An attack on a company's site", "another attack on it", "its service is down": one
      story, an event per attack"""


def _shown_time(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _shown_others(line: Mapping[str, Any], side: str) -> str:
    """The other items of a side's post, marked as not compared. Empty for an old line."""
    return "".join(f"\n     not compared: {other}" for other in line.get(f"{side}_others", ()))


def render_pair(line: Mapping[str, Any], place: int, total: int) -> str:
    """One pair as the owner sees it. The similarity and the stratum are never shown.

    Under each sentence come the other items of its post, when the sample line holds them.
    """
    sides = "\n\n".join(
        f"  {number}  {line[f'{side}_channel']} · {_shown_time(line[f'{side}_published_at'])}"
        f" · {line[f'{side}_url']}\n"
        f"     {line[f'{side}_sentence']}{_shown_others(line, side)}"
        for number, side in ((1, "a"), (2, "b"))
    )
    keys = _STORY_KEYS_LINES if round_of(line) in STORY_ROUNDS else _KEYS_LINES
    return f"round {round_of(line)} · pair {place} of {total}\n\n{sides}\n\n{keys}"


@dataclass(frozen=True, slots=True)
class RoundCount:
    """One round that was open when ``cluster label`` started, as the session left it."""

    round: int
    #: The pairs of the round's sample.
    total: int
    #: The pairs of the round with a line of that round in the gold file.
    labelled: int

    @property
    def left(self) -> int:
        return self.total - self.labelled


@dataclass(frozen=True, slots=True)
class LabelReport:
    """What one start of ``cluster label`` did."""

    #: The rounds that were open at the start, earliest first. Empty: every round is labelled.
    rounds: tuple[RoundCount, ...]
    #: The answers written by this start. A pair answered again counts again.
    answered: int


def label_pairs(
    samples: Sequence[Mapping[str, Any]],
    gold_file: Path,
    *,
    ask: Callable[[str], str],
    show: Callable[[str], None],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> LabelReport:
    """Show each pair of the open rounds that has no label yet, and write each answer at once.

    ``ask`` is ``input`` and ``show`` is ``print``, and a test replaces both. A round is
    open while its sample holds a pair with no line of that round in the gold file. The
    open rounds come earliest first, in one session. Inside a round the pairs come in the
    order of :func:`label_order`, and a pair is numbered by its place among all pairs of
    its round, labelled ones too (ADR-204). ``b`` goes one pair back inside the round, also
    onto a pair an earlier start answered; its new answer is a new line, and the last line
    of a pair wins. ``q``, or an input that is closed, stops: every answer is in the file
    already.

    A pair is open per round: a pair of round 1 or 2 that round 3 shows again gets a new
    line with ``round: 3``, and its earlier line stays (ADR-194). The guide of a story is
    shown once, before the first pair of round 3, and once before the first pair of
    round 4 (ADR-202).
    """
    by_key = {(pair_key(line), round_of(line)): line for line in samples}
    rounds: dict[int, list[tuple[PairKey, int]]] = {}
    for key in sorted(by_key, key=lambda key: (key[1], label_order(key[0]))):
        rounds.setdefault(key[1], []).append(key)
    labelled = {(pair_key(line), round_of(line)) for line in read_gold(gold_file)} & set(by_key)
    open_rounds = [
        number for number, order in rounds.items() if any(key not in labelled for key in order)
    ]
    answered = 0

    def next_open(order: Sequence[tuple[PairKey, int]], start: int) -> int | None:
        return next(
            (place for place in range(start, len(order)) if order[place] not in labelled), None
        )

    def ask_round(order: Sequence[tuple[PairKey, int]]) -> bool:
        """Ask the open pairs of one round. False when the owner stopped."""
        nonlocal answered
        place = next_open(order, 0)
        while place is not None:
            key = order[place]
            show(render_pair(by_key[key], place + 1, len(order)))
            answer = _answer(ask)
            while answer not in (*ANSWERS, "b", "q"):
                answer = _answer(ask)
            if answer == "q":
                return False
            if answer == "b":
                if place == 0:
                    show("this is the first pair")
                else:
                    place -= 1
                continue
            sample = by_key[key]
            append_gold(
                gold_file,
                {
                    "a": key[0][0],
                    "b": key[0][1],
                    "label": ANSWERS[answer],
                    **{name: value for name, value in sample.items() if name not in ("a", "b")},
                    "labelled_at": _stamp(now()),
                },
            )
            labelled.add(key)
            answered += 1
            place = next_open(order, place + 1)
        return True

    for number in open_rounds:
        if number in STORY_ROUNDS:
            show(STORY_GUIDE)
        if not ask_round(rounds[number]):
            break
    counts = tuple(
        RoundCount(
            round=number,
            total=len(rounds[number]),
            labelled=sum(key in labelled for key in rounds[number]),
        )
        for number in open_rounds
    )
    return LabelReport(rounds=counts, answered=answered)


def _answer(ask: Callable[[str], str]) -> str:
    """One answer in lower case. A closed input or Ctrl+C reads as ``q``."""
    try:
        return ask("> ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return "q"


# ------------------------------------------------------------------------ the database


@dataclass(frozen=True, slots=True)
class Corpus:
    """What clustering reads of one schema."""

    #: Every post, also a post with no item.
    posts: Mapping[int, ClusterPost]
    #: The items with a vector under the label, in the order of their content hash.
    items: tuple[ClusterItem, ...]
    #: One row per item of ``items``.
    vectors: Vectors
    #: Per post: its items, with or without a vector.
    item_counts: Mapping[int, int]
    #: Every name a channel answers to, by channel id.
    own_usernames: Mapping[int, tuple[str, ...]]
    #: Items with no vector under the label. They are in no pair.
    without_vector: int


async def read_posts(
    session: AsyncSession,
) -> tuple[dict[int, ClusterPost], dict[int, int], dict[int, tuple[str, ...]]]:
    """Every post of the schema, the items of each post, and every name of each channel."""
    posts = {
        row.id: ClusterPost(
            id=row.id,
            channel_id=row.channel_id,
            channel=row.username,
            msg_id=row.msg_id,
            url=row.url,
            published_at=row.published_at,
            links=tuple(row.links or ()),
            is_forward=row.is_forward,
            fwd_from_username=row.fwd_from_username,
            fwd_from_msg_id=row.fwd_from_msg_id,
            owner_group=row.owner_group,
        )
        for row in await session.execute(
            select(
                Post.id,
                Post.channel_id,
                Channel.username,
                Post.msg_id,
                Post.url,
                Post.published_at,
                Post.links,
                Post.is_forward,
                Post.fwd_from_username,
                Post.fwd_from_msg_id,
                Channel.owner_group,
            ).join(Channel, Channel.id == Post.channel_id)
        )
    }
    item_counts = dict(
        (await session.execute(select(News.post_id, func.count()).group_by(News.post_id)))
        .tuples()
        .all()
    )
    return posts, item_counts, await own_usernames_by_channel(session)


async def read_corpus(session: AsyncSession, label: str) -> Corpus:
    """Read the posts, the items and the vectors of the schema the session points at."""
    posts, item_counts, own_usernames = await read_posts(session)
    rows = (
        await session.execute(
            select(
                News.id,
                News.post_id,
                News.idx,
                News.content_sha256,
                News.canonical_sentence,
                News.fragment,
                News.embedding,
            )
            .where(News.embedding.is_not(None), News.embedding_model == label)
            .order_by(News.content_sha256, News.id)
        )
    ).all()
    names: dict[int, list[str]] = {}
    for news_id, name in await session.execute(
        select(NewsEntity.news_id, Entity.name)
        .join(Entity, Entity.id == NewsEntity.entity_id)
        .order_by(NewsEntity.news_id, Entity.name_normalized, Entity.kind)
    ):
        if name not in names.setdefault(news_id, []):
            names[news_id].append(name)
    vectors = np.zeros((len(rows), EMBEDDING_DIM), dtype=np.float64)
    for place, row in enumerate(rows):
        vectors[place] = np.asarray(row.embedding, dtype=np.float64)
    return Corpus(
        posts=posts,
        items=tuple(
            ClusterItem(
                id=row.id,
                post_id=row.post_id,
                idx=row.idx,
                content_sha256=row.content_sha256,
                sentence=row.canonical_sentence,
                fragment=row.fragment,
                names=tuple(names.get(row.id, ())),
            )
            for row in rows
        ),
        vectors=vectors,
        item_counts=item_counts,
        own_usernames=own_usernames,
        without_vector=sum(item_counts.values()) - len(rows),
    )


def corpus_pairs(corpus: Corpus, settings: ClusteringConfig, *, floor: float) -> list[Pair]:
    """The pairs of a schema at ``floor`` or more, and those with a signal."""
    signals = find_signals(
        list(corpus.posts.values()), corpus.item_counts, corpus.own_usernames, settings
    )
    return find_pairs(
        corpus.items,
        cosine_matrix(corpus.vectors),
        corpus.posts,
        signals,
        settings,
        floor=floor,
    )


@dataclass(frozen=True, slots=True)
class SampleReport:
    """What ``cluster sample`` did."""

    label: str
    items: int
    without_vector: int
    drawn: tuple[Drawn, ...]
    path: Path
    #: False when no pair was found: then no file was written.
    written: bool
    #: Round 2 only: the two rough values, and the labels whose item is not in the schema.
    rough: RoughValues | None = None
    gone: int = 0

    @property
    def pairs(self) -> int:
        return sum(len(stratum.taken) for stratum in self.drawn)


async def sample_round1(
    session: AsyncSession, settings: ClusteringConfig, label: str, *, root: Path | None = None
) -> SampleReport:
    """Draw the sample of round 1 from the schema, and write its file.

    Raises :class:`SampleExists` before the database is read when the file is there. A
    schema that gives no pair writes no file: an empty file would stand in the way of the
    real one.
    """
    path = sample_path(1, root)
    if path.exists():
        raise SampleExists(path)
    corpus = await read_corpus(session, label)
    drawn = draw_round1(
        corpus_pairs(corpus, settings, floor=settings.sample_floor), settings.sample_floor
    )
    post_items = items_by_post(corpus.items)
    lines = [
        sample_line(
            pair,
            corpus.posts,
            round_number=1,
            stratum=stratum.stratum,
            embedding_model=label,
            post_items=post_items,
        )
        for stratum in drawn
        for pair in stratum.taken
    ]
    if lines:
        write_sample(path, lines)
    return SampleReport(
        label=label,
        items=len(corpus.items),
        without_vector=corpus.without_vector,
        drawn=tuple(drawn),
        path=path,
        written=bool(lines),
    )


# --------------------------------------------------------------------------- the build

#: Two item positions, the smaller first.
Spot = tuple[int, int]

#: The output tokens of one answer, for an estimate with no measured call behind it.
ARBITER_OUTPUT_TOKENS = 10

_ARBITER_INSTRUCTIONS = """\
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items report the same happening: one thing that happened once. Two items
that give different details of that one thing are the same happening. A late report of
that thing is the same happening. Two items are not the same happening when one of them
reports an earlier or a later step of the story: a leak and the release, the date of an
event and the event itself, a plan and its cancellation, a release and a reaction to it,
a fact and its correction. Two items about the same company, product or person are not
the same happening for that reason alone. When the items do not give enough to decide,
answer false. Answer in "same" with true or false.\
"""
# The wording of the epic, word for word, written once and not fitted to the labels.

_DECISION_INSTRUCTIONS = """\
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items report the same happening: one thing that happened once. Two items
that give different details of that one thing are the same happening. A late report of
that thing is the same happening. Two items are not the same happening when one of them
reports an earlier or a later step of the story: a leak and the release, the date of an
event and the event itself, a plan and its cancellation, a release and a reaction to it,
a fact and its correction. Two items about the same company, product or person are not
the same happening for that reason alone. When the items do not give enough to decide,
the answer is no. Do both items report the same happening?\
"""
# The instruction of a decision model (``arbiter-candidates.md``): the chat instruction
# with its last two sentences replaced, and nothing else changed. Written once.

_STORY_INSTRUCTIONS = """\
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items belong to the same story: one chain of happenings that follow each
other, such as a leak and the release, the date of an event and the event itself, a plan
and its cancellation, a release and a reaction to it, a fact and its correction. Two items
that report the same happening belong to the same story. Two items about the same company,
product or person do not belong to the same story for that reason alone. When the items do
not give enough to decide, the answer is no. Do both items belong to the same story?\
"""
# The question "the same story?" for the decision models (ADR-181), word for word.

_STORY_PROMPT_BODY = """\
The input is a story and a new news item. A story is a set of news items about one
subject, in time order. Decide whether the new item belongs to this story.

The subject of a story is one specific thing: one object, one occurrence, one decision
or one situation. The story holds that subject and everything that develops from it:
plans, rumours and announcements of it, what happens to it, what changes in it, what
follows from it, and how others judge it or decide about it. It does not matter who
acts, and it does not matter how much time has passed.

The new item belongs to the story when its subject is the same.

The new item is another story when its subject is another one:
- another instance of the same kind: another version, another edition, another
  occurrence that is planned on its own;
- a new action of an acting entity on its own subject, even when it replies to this
  story: when entity B answers entity A by changing something of its own, that change
  is a story of B's subject;
- a subject that only shares an acting entity, a place or a field with this story.
  Sharing them is not enough.

Happenings of the same kind aimed at the same target, such as repeated attacks,
failures or actions against it, are not separate instances: they are one story,
together with their effects, and each happening is its own event in it.

Judge only the sentences given. The other news of their posts do not count."""

STORY_PROMPT = (
    _STORY_PROMPT_BODY
    + """ When the
input does not give enough to decide, answer false. Answer in "same_story" with true
or false."""
)
# The story prompt of step 4 (ADR-209, ADR-213 to ADR-215), word for word as in
# `stories-and-events.md`, "The story prompt". Written once and not fitted to the labels.

STORY_DECISION_PROMPT = (
    _STORY_PROMPT_BODY
    + " When the input does not give enough to decide, the answer is no. Does the new item"
    " belong to this story?"
)
# The same for a decision model: its last two sentences replaced, as the arbiter's are.

STORY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["same_story"],
    "properties": {"same_story": {"type": "boolean"}},
}

#: The probability from which a decision answer is a "yes" in the study (ADR-180).
STUDY_CUT = 0.5

ARBITER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["same"],
    "properties": {"same": {"type": "boolean"}},
}


class BuildRefused(RuntimeError):
    """A build that stops at its start. The message is the one line the command prints."""


class Space:
    """The items of a schema with all that a pair of them needs."""

    def __init__(
        self,
        items: Sequence[ClusterItem],
        similarity: Vectors,
        posts: Mapping[int, ClusterPost],
        signals: Mapping[PostPair, Signal],
    ) -> None:
        self.items = tuple(items)
        self.similarity = similarity
        self.posts = posts
        self.signals = signals
        self._places = {item.id: place for place, item in enumerate(self.items)}

    @classmethod
    def of(cls, corpus: Corpus, settings: ClusteringConfig) -> Space:
        signals = find_signals(
            list(corpus.posts.values()), corpus.item_counts, corpus.own_usernames, settings
        )
        return cls(corpus.items, cosine_matrix(corpus.vectors), corpus.posts, signals)

    def pairs(self, settings: ClusteringConfig, *, floor: float) -> list[Pair]:
        """The pairs at ``floor`` or more, and those with a signal."""
        return find_pairs(
            self.items, self.similarity, self.posts, self.signals, settings, floor=floor
        )

    def spot(self, pair: Pair) -> Spot:
        first, second = self._places[pair.a.id], self._places[pair.b.id]
        return (first, second) if first < second else (second, first)

    def pair(self, spot: Spot) -> Pair:
        return pair_at(self.items, self.similarity, self.posts, self.signals, *spot)


def is_close(pair: Pair, settings: ClusteringConfig) -> bool:
    """A close pair: two channels, and posts at most ``auto_gap_hours`` apart (ADR-169)."""
    return not pair.one_channel and pair.gap <= settings.auto_gap


def fate(pair: Pair, t_high: float, t_low: float, settings: ClusteringConfig) -> str | None:
    """What happens to a pair: the first line of the table that fits.

    ``forward`` and ``vector`` merge. A link kind and ``arbiter`` send the pair to the
    arbiter. ``None`` is a pair that nothing happens to. A link never merges alone
    (ADR-167), and only a close pair merges by its similarity alone (ADR-169): a far
    pair and a pair of one channel at ``t_high`` or more go to the arbiter.
    """
    if pair.signal.forward:
        return "forward"
    if is_close(pair, settings) and pair.similarity >= t_high:
        return "vector"
    if pair.signal.link is not None:
        return pair.signal.link
    if pair.similarity >= t_low:
        return "arbiter"
    return None


def strongest_first(pair: Pair) -> tuple[float, PairKey]:
    """The fixed order of asking and of joining: by similarity, highest first, then by
    the two content hashes."""
    return (-pair.similarity, pair.key)


@dataclass(frozen=True, slots=True)
class Plan:
    """The pairs of a build by the line of the table that takes them."""

    forward: tuple[Pair, ...]
    vector: tuple[Pair, ...]
    #: The third line: a link signal sends the pair to the arbiter, also under ``t_low``.
    link: tuple[Pair, ...]
    #: The fourth line: the pair is at ``t_low`` or more.
    arbiter: tuple[Pair, ...]
    #: The pairs at ``t_low`` or more, whatever happens to them.
    at_t_low: int

    @property
    def to_arbiter(self) -> tuple[Pair, ...]:
        """The pairs the table sends to the arbiter, in the order they are asked in."""
        return tuple(sorted((*self.link, *self.arbiter), key=strongest_first))


def plan_pairs(
    pairs: Iterable[Pair], t_high: float, t_low: float, settings: ClusteringConfig
) -> Plan:
    by_fate: dict[str, list[Pair]] = {"forward": [], "vector": [], "link": [], "arbiter": []}
    at_t_low = 0
    for pair in pairs:
        if pair.similarity >= t_low:
            at_t_low += 1
        line = fate(pair, t_high, t_low, settings)
        if line is not None:
            by_fate["link" if line in LINK_KINDS else line].append(pair)
    return Plan(
        forward=tuple(sorted(by_fate["forward"], key=strongest_first)),
        vector=tuple(sorted(by_fate["vector"], key=strongest_first)),
        link=tuple(sorted(by_fate["link"], key=strongest_first)),
        arbiter=tuple(sorted(by_fate["arbiter"], key=strongest_first)),
        at_t_low=at_t_low,
    )


# ------------------------------------------------------------------------- the arbiter


def arbiter_items(pair: Pair, posts: Mapping[int, ClusterPost]) -> tuple[ClusterItem, ClusterItem]:
    """The two items in the order the arbiter reads them.

    Item 1 is the item of the earlier post, and on a tie the item with the smaller
    content hash. So a pair has one prompt, and the cache holds one answer for it.
    """
    first, second = sorted(
        (pair.a, pair.b),
        key=lambda item: (posts[item.post_id].published_at, item.content_sha256),
    )
    return first, second


def _arbiter_block(number: int, item: ClusterItem, post: ClusterPost) -> str:
    published = post.published_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    lines = [f"Item {number}, published {published}:", item.sentence]
    quote = " ".join((item.fragment or "").split())
    if quote:
        lines.append(f"Quote: {quote}")
    lines.append(f"Names: {', '.join(item.names) if item.names else 'none'}")
    return "\n".join(lines)


def _arbiter_user(pair: Pair, posts: Mapping[int, ClusterPost]) -> str:
    first, second = arbiter_items(pair, posts)
    return "\n\n".join(
        _arbiter_block(number, item, posts[item.post_id])
        for number, item in ((1, first), (2, second))
    )


def arbiter_request(
    pair: Pair, posts: Mapping[int, ClusterPost], stage: StageRouting, *, repeat: int = 0
) -> LLMRequest:
    """The call for one pair: the instruction, then the two items.

    An item with no name has the line ``Names: none``, and an item with no quote has no
    ``Quote:`` line. A quote is put on one line. A chat stage gets the chat instruction,
    and a decision stage the decision instruction with the schema of a probability.
    ``repeat`` asks for a further answer to the same request (ADR-183).
    """
    decides = stage.api == DECISIONS
    return LLMRequest(
        stage=stage.stage,
        system=_DECISION_INSTRUCTIONS if decides else _ARBITER_INSTRUCTIONS,
        user=_arbiter_user(pair, posts),
        schema=DECISION_SCHEMA if decides else ARBITER_SCHEMA,
        repeat=repeat,
    )


def story_request(pair: Pair, posts: Mapping[int, ClusterPost], stage: StageRouting) -> LLMRequest:
    """The question "the same story?" about one pair, for a decision stage (ADR-181)."""
    return LLMRequest(
        stage=stage.stage,
        system=_STORY_INSTRUCTIONS,
        user=_arbiter_user(pair, posts),
        schema=DECISION_SCHEMA,
    )


@dataclass(frozen=True, slots=True)
class StoryAsk:
    """One story question (step 4, and the monthly check): a new item against a story.

    The story is shown by its seed and, when it has more than one event, by the item of
    its nearest event that is closest to the new item. The key is the three items.
    """

    item: ClusterItem
    seed: ClusterItem
    nearest: ClusterItem | None
    #: The story asked about, and the similarity of its closest item to the new item.
    story_id: int = 0
    similarity: float = 0.0

    @property
    def key(self) -> tuple[str, str, str]:
        nearest = "" if self.nearest is None else self.nearest.content_sha256
        return (self.item.content_sha256, self.seed.content_sha256, nearest)


def _story_block(title: str, item: ClusterItem, post: ClusterPost) -> str:
    published = post.published_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    names = ", ".join(item.names) if item.names else "none"
    return f"{title}, published {published}:\n{item.sentence}\nNames: {names}"


def story_user(ask: StoryAsk, posts: Mapping[int, ClusterPost]) -> str:
    """The input of the story question: the seed, the nearest event, the new item. No quote:
    the sentences decide (ADR-206, ADR-211). A story of one event has no second block."""
    blocks = [_story_block("Story, first event", ask.seed, posts[ask.seed.post_id])]
    if ask.nearest is not None:
        blocks.append(_story_block("Story, nearest event", ask.nearest, posts[ask.nearest.post_id]))
    blocks.append(_story_block("New item", ask.item, posts[ask.item.post_id]))
    return "\n\n".join(blocks)


def story_question_request(
    ask: StoryAsk, posts: Mapping[int, ClusterPost], stage: StageRouting
) -> LLMRequest:
    """The story question for one stage: the story prompt for a chat model, and its
    decision form with the schema of a probability for a decision model."""
    decides = stage.api == DECISIONS
    return LLMRequest(
        stage=stage.stage,
        system=STORY_DECISION_PROMPT if decides else STORY_PROMPT,
        user=story_user(ask, posts),
        schema=DECISION_SCHEMA if decides else STORY_SCHEMA,
    )


def read_story(content: str, stage: StageRouting, cut: float = STUDY_CUT) -> bool | None:
    """``True`` for "yes", ``False`` for "no", and nothing for an answer off the schema."""
    if stage.api == DECISIONS:
        probability = read_probability(content)
        return None if probability is None else probability >= cut
    parsed = parse_answer(content, STORY_SCHEMA)
    return bool(parsed.payload["same_story"]) if parsed.ok else None


def read_probability(content: str) -> float | None:
    """The probability of a decision answer, or nothing for an answer off the schema."""
    parsed = parse_answer(content, DECISION_SCHEMA)
    return float(parsed.payload["noul"]) if parsed.ok else None


def read_arbiter(content: str, stage: StageRouting, cut: float = STUDY_CUT) -> bool | None:
    """``True`` for "yes", ``False`` for "no", and nothing for an answer off the schema.

    A chat answer says it in ``same``. A decision answer is a "yes" when its probability
    is at the cut or over it.
    """
    if stage.api == DECISIONS:
        probability = read_probability(content)
        return None if probability is None else probability >= cut
    parsed = parse_answer(content, ARBITER_SCHEMA)
    return bool(parsed.payload["same"]) if parsed.ok else None


# ---------------------------------------------------------------------- the two models

#: Why the middle stage was asked about a pair (ADR-186): its first probability was in the
#: middle zone, or its first call failed.
MIDDLE = "middle"
FALLBACK = "fallback"


@dataclass(slots=True)
class StageCalls:
    """The calls of one stage in a run, as ``llm_calls`` holds them."""

    calls: int = 0
    from_cache: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))


@dataclass(frozen=True, slots=True)
class Middle:
    """The second model of the two-model arbiter, and its zone (ADR-186, ADR-187)."""

    stage: str
    low: float
    high: float

    def answer(self, probability: float) -> bool | None:
        """ "Yes" at the high number or over it, "no" at the low number or under it, and
        nothing in between, where the middle stage answers."""
        if probability >= self.high:
            return True
        if probability <= self.low:
            return False
        return None


@dataclass(frozen=True, slots=True)
class BuildValues:
    """The two thresholds and the arbiter of one run, read as one set."""

    t_high: float
    t_low: float
    arbiter_stage: str
    #: The cut of one decision arbiter. Nothing for a chat arbiter and for two models.
    cut: float | None = None
    #: The second model and its zone. Nothing with one model.
    middle: Middle | None = None


def resolve_values(config: ClusteringConfig, label: str) -> BuildValues:
    """The values of a run, from ``configs/clustering.yaml``.

    Raises :class:`BuildRefused` when a value is missing. A threshold is a number about
    one kind of vector, so the label of the file is checked against the embedder.
    """
    high, low, stage = config.t_high, config.t_low, config.arbiter_stage
    if high is None or low is None:
        raise BuildRefused(
            "the thresholds are not set: put t_high and t_low into configs/clustering.yaml"
        )
    if not stage:
        raise BuildRefused("no arbiter is set: put arbiter_stage into configs/clustering.yaml")
    if config.measured_on != label:
        raise BuildRefused(
            f"the thresholds of configs/clustering.yaml were measured on "
            f"{config.measured_on or 'no embedder'}, and the embedder is {label}"
        )
    if low > high:
        raise BuildRefused(f"t_low {low:g} is above t_high {high:g}")
    return BuildValues(t_high=high, t_low=low, arbiter_stage=stage)


# ------------------------------------------------------------------ stories and events
#
# docs/epics/stories-and-events.md, "What a new item goes through" (ADR-192 to ADR-197).

#: The items a run takes at a time. It works out the questions they could need, asks them
#: together, then settles the items one by one ("Asking in parallel").
CHUNK_ITEMS = 32

#: Why a question was asked, as the report counts its calls.
EVENT_QUESTION = "event"
GUARD_QUESTION = "guard"
#: The bridge merge asks the event question and, for its guard, seed against seed (ADR-199).
BRIDGE_QUESTION = "bridge"
#: The story question of step 4 (ADR-194), and the same question in the monthly check
#: (ADR-209).
STORY_QUESTION = "story"
MERGE_QUESTION = "merge"
QUESTION_KINDS = (EVENT_QUESTION, GUARD_QUESTION, BRIDGE_QUESTION, STORY_QUESTION, MERGE_QUESTION)

#: Why a run stopped at an item.
STOP_FAILED = "a needed call has no answer"
STOP_CEILING = "the dollar ceiling for this run is spent"


@dataclass(frozen=True, slots=True)
class Answer:
    """The answer of the arbiter about one pair: "yes", "no", or nothing.

    Nothing comes with the error of the call that failed, or with no error when the dollar
    ceiling left the pair unasked. A dry run gives "no" for a pair whose answer is not in
    the cache, and marks it ``new``.
    """

    value: bool | None
    error: str | None = None
    new: bool = False

    @property
    def unasked(self) -> bool:
        return self.value is None and self.error is None


@dataclass(slots=True)
class Event:
    """One open event as a run holds it: its items and the sum of their vectors."""

    id: int
    story_id: int
    members: list[ClusterItem]
    #: The sum of the unit vectors of the items: the centroid is it, normalized.
    total: Vectors
    post_ids: set[int]

    def seed(self, posts: Mapping[int, ClusterPost]) -> ClusterItem:
        """The first item by post time, and on a tie the one with the smaller hash."""
        return min(
            self.members,
            key=lambda item: (posts[item.post_id].published_at, item.content_sha256, item.id),
        )


@dataclass(frozen=True, slots=True)
class Candidate:
    """A candidate event of a new item.

    ``pair`` is the item with its partner, the closest item of the event. ``asked`` is the
    pair the arbiter would answer: the partner at ``t_low`` or more, else the closest item
    of a post that shares a link with the item's post, else nothing.
    """

    event: Event
    pair: Pair
    free: bool
    asked: Pair | None


@dataclass(frozen=True, slots=True)
class StopPoint:
    """The item a run stopped at, and why. The next run starts from it."""

    news_id: int
    published_at: datetime
    reason: str
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Marked:
    """An item whose needed call failed in too many runs: it is its own story (ADR-197)."""

    news_id: int
    failed_runs: int
    last_error: str | None


@dataclass(slots=True)
class MonthlyCheck:
    """One monthly check: the stories of the month it looked at, the merges and the
    merged stories that are open after their merge (ADR-195)."""

    month: str
    looked_at: int = 0
    merged: int = 0
    reopened: int = 0


@dataclass(slots=True)
class ClusterReport:
    """What one run of ``cluster add`` or ``cluster build`` did, in the numbers of its lines."""

    label: str
    stage: str
    t_high: float
    t_low: float
    dry_run: bool = False
    #: The cut of one decision arbiter (ADR-182). Nothing for a chat arbiter and for two
    #: models, where the zone decides (ADR-190).
    cut: float | None = None
    #: The chat stage of the middle and its zone (ADR-186). Nothing with one model.
    middle_stage: str | None = None
    middle_low: float | None = None
    middle_high: float | None = None
    #: True for ``cluster build``, and for ``cluster add`` when it turned into a replay.
    replay: bool = False
    #: Why ``cluster add`` turned into a replay. Nothing when it did not.
    replay_reason: str | None = None
    #: The items the run took, the items it settled, and the items with no vector.
    items: int = 0
    settled: int = 0
    without_vector: int = 0
    stopped_at: StopPoint | None = None
    #: How the items were settled.
    forward: int = 0
    free: int = 0
    #: Joins by the arbiter, and among them those whose partner shares a link.
    arbiter: int = 0
    link: int = 0
    guard_stopped: int = 0
    #: The bridge merge (ADR-199): the event questions it put, the events it merged into
    #: another, and the "yes" answers its guard on the two seeds stopped.
    bridge_questions: int = 0
    bridge_merged: int = 0
    bridge_guard_stopped: int = 0
    #: Items with a candidate in the arbiter range.
    with_candidate: int = 0
    #: The story question (step 4): its stage and floor, nothing while it is off.
    story_stage: str | None = None
    story_floor: float | None = None
    new_events_in_story: int = 0
    new_stories: int = 0
    closed: int = 0
    #: Items that became their own story in this run after too many failed runs, and every
    #: item of the schema that carries a mark.
    newly_marked: int = 0
    marked: list[Marked] = field(default_factory=list)
    #: The pairs each kind of question asked of the arbiter, and the calls they took.
    questions: dict[str, int] = field(default_factory=dict)
    kind_calls: dict[str, int] = field(default_factory=dict)
    #: The questions asked ahead, and those of them no item needed.
    ahead: int = 0
    ahead_unused: int = 0
    #: The pairs the middle stage was asked about: in the middle, or after a failed first
    #: call.
    middle: int = 0
    fallback: int = 0
    #: Pairs with no answer at the first model: the call failed, or the ceiling was reached
    #: before it. With two models a failed first call goes to the middle stage instead.
    failed: int = 0
    not_asked: int = 0
    #: Pairs with no answer at the middle stage, in the same two ways.
    second_failed: int = 0
    second_not_asked: int = 0
    #: Calls that reached the model, and answers that came from the cache.
    calls: int = 0
    from_cache: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    stages: dict[str, StageCalls] = field(default_factory=dict)
    #: The table cost of the charged calls against what OpenRouter billed (ADR-146).
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False
    written: bool = False
    #: Why ``cluster recheck`` stopped before the end of its month. Nothing when it did not.
    check_stopped: str | None = None
    #: The time of the run, and the time spent asking each model, in seconds.
    seconds: float = 0.0
    first_seconds: float = 0.0
    second_seconds: float = 0.0
    # A dry run only.
    #: First and second calls whose answer the cache does not hold, and the first answers
    #: it does hold.
    new_first: int = 0
    new_second: int = 0
    cached_first: int = 0
    #: Every model together.
    estimate_usd: Decimal = field(default_factory=lambda: Decimal(0))
    per_call_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The paid calls of the stage in ``llm_calls`` the cost of one call is the mean of.
    #: With 0 it comes from the price table.
    measured_calls: int = 0
    thinks: bool = False
    #: Two models: the middle stage in the same numbers. Its estimate is nothing when the
    #: share of the middle is not known.
    second_estimate_usd: Decimal | None = None
    second_per_call_usd: Decimal = field(default_factory=lambda: Decimal(0))
    second_measured_calls: int = 0
    second_thinks: bool = False
    #: The share of the cached first answers in the middle, and the answers it rests on.
    share: float | None = None
    share_answers: int = 0
    #: The story and merge questions of a dry run: answers in the cache, calls to make,
    #: and their price.
    story_cached: int = 0
    story_new: int = 0
    story_per_call_usd: Decimal = field(default_factory=lambda: Decimal(0))
    story_measured_calls: int = 0
    story_thinks: bool = False
    story_estimate_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The monthly check is on, and the checks of the run, one per month, in order (ADR-195).
    checking: bool = False
    checks: list[MonthlyCheck] = field(default_factory=list)

    @property
    def left(self) -> int:
        """The items the run did not settle: the next run starts with them."""
        return self.items - self.settled

    @property
    def ok(self) -> bool:
        """False when the run stopped at an item."""
        return self.dry_run or (
            self.written and self.stopped_at is None and self.check_stopped is None
        )


def search_statement(vector: Sequence[float], limit: int) -> Any:
    """The nearest open events by the cosine of their centroid: the search of step 2.

    ``WHERE open`` is the predicate of the partial HNSW index, so the index can serve it.
    """
    distance = Cluster.centroid.op("<=>", return_type=Float)(
        bindparam("vector", list(vector), type_=Vector(EMBEDDING_DIM))
    )
    return (
        select(Cluster.id, Cluster.story_id, distance.label("distance"))
        .where(Cluster.open)
        .order_by(distance)
        .limit(limit)
    )


async def nearest_events(session: AsyncSession, vector: Vectors, width: int) -> list[int]:
    """The ids of the nearest open events, nearest first, until they cover ``width``
    different stories (ADR-193, ADR-197 objection 8).

    Every event of a story already covered is taken, so one story with many events takes
    one place, not many. Fewer stories than ``width`` give every open event.
    """
    limit = 4 * width
    while True:
        rows = (await session.execute(search_statement(vector.tolist(), limit))).all()
        taken: list[int] = []
        stories: set[int] = set()
        for row in sorted(rows, key=lambda row: (row.distance, row.id)):
            if row.story_id not in stories:
                if len(stories) == width:
                    return taken
                stories.add(row.story_id)
            taken.append(row.id)
        if len(rows) < limit:
            return taken
        limit *= 4


async def stories_refusal(session: AsyncSession, schema: str | None = None) -> str | None:
    """The line that refuses a schema with posts and no table ``stories``, or nothing.

    Alembic migrates ``public``; a scratch schema gets the DDL of migration ``0014`` by
    hand, once (ADR-174, ADR-192).
    """
    name = schema or (await session.execute(text("SELECT current_schema()"))).scalar_one()
    found = set(
        (
            await session.execute(
                text(
                    "SELECT table_name FROM information_schema.tables"
                    " WHERE table_schema = :schema AND table_name IN ('posts', 'stories')"
                ),
                {"schema": name},
            )
        ).scalars()
    )
    if "posts" not in found or "stories" in found:
        return None
    statement = (
        "`uv run alembic upgrade head`"
        if name == "public"
        else 'the DDL of migration 0014 in it by hand: docs/epics/stories-and-events.md, "The data"'
    )
    return f'"{name}" has no table stories: run {statement}'


def older_statement(
    vector: Sequence[float],
    *,
    story_id: int,
    first: datetime,
    before: datetime,
    label: str,
    limit: int,
) -> Any:
    """The items of stories older than story ``story_id``, which started at ``first``,
    published before ``before``, nearest to ``vector`` first: the search of the monthly
    check (ADR-212). An older story started before ``first``, or at that time with a
    smaller id; closed or open.

    ``+ 0`` is an expression the HNSW index of ``news`` cannot serve: the check reads closed
    stories once a month by an exact scan ("The data").
    """
    distance = (
        News.embedding.op("<=>", return_type=Float)(
            bindparam("vector", list(vector), type_=Vector(EMBEDDING_DIM))
        )
        + 0
    )
    older = or_(
        Story.first_published_at < first,
        and_(Story.first_published_at == first, Story.id < story_id),
    )
    return (
        select(Cluster.story_id, distance.label("distance"))
        .select_from(News)
        .join(Post, Post.id == News.post_id)
        .join(ClusterNews, ClusterNews.news_id == News.id)
        .join(Cluster, Cluster.id == ClusterNews.cluster_id)
        .join(Story, Story.id == Cluster.story_id)
        .where(older, Post.published_at < before, News.embedding_model == label)
        .order_by(distance, News.id)
        .limit(limit)
    )


def month_start(moment: datetime) -> datetime:
    """The first moment of the calendar month of ``moment``, UTC."""
    found = moment.astimezone(UTC)
    return datetime(found.year, found.month, 1, tzinfo=UTC)


def next_month(month: datetime) -> datetime:
    """The first moment of the month after ``month``, which starts a month."""
    if month.month == 12:
        return datetime(month.year + 1, 1, 1, tzinfo=UTC)
    return datetime(month.year, month.month + 1, 1, tzinfo=UTC)


def _unit(vector: Any) -> Vectors:
    found = np.asarray(vector, dtype=np.float64)
    norm = float(np.linalg.norm(found))
    result: Vectors = found / norm if norm else found
    return result


class ClusterRun:
    """Settles items into events and stories: ``cluster add``, and ``cluster build`` as a
    replay (ADR-193).

    Items are taken in a fixed order: the post time, then the content hash. Each item
    joins an event of an open story, or becomes the seed of a new event in a new story.
    The story question is off while ``story_stage`` is empty, so each new event is its own
    story; the monthly check is off while ``merge_stage`` is empty.

    The work and the calls are written in one transaction, which a real run commits at its
    end, also when it stops at an item. A dry run asks no model: it settles the items in a
    savepoint with the answers the cache holds, takes "no" for every other answer, and
    rolls the savepoint back.
    """

    def __init__(
        self,
        session: AsyncSession,
        provider: LLMProvider | None,
        config: ClusteringConfig,
        embedder_label: str,
        *,
        routing: Routing | None = None,
        max_usd: Decimal | None = None,
        now: datetime | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        cache_root: Path | None = None,
        ask_ahead: bool = True,
        chunk_items: int = CHUNK_ITEMS,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config
        self._label = embedder_label
        self._routing = routing or Routing.load()
        self._max_usd = max_usd
        self._now = now
        self._concurrency = max(1, concurrency)
        self._cache_root = cache_root
        self._ask_ahead = ask_ahead
        self._chunk_items = max(1, chunk_items)

    # ------------------------------------------------------------------ the two commands

    async def add(self, *, dry_run: bool = False) -> ClusterReport:
        """Settle the items that are in no event."""
        return await self._run(replay=False, dry_run=dry_run)

    async def replay(self, *, dry_run: bool = False) -> ClusterReport:
        """Delete every story, event and ``cluster_news`` row, and settle every item."""
        return await self._run(replay=True, dry_run=dry_run)

    async def recheck(self, month: datetime) -> ClusterReport:
        """The monthly check of one month by hand: every story that started in it, also one
        a check has looked at (ADR-195). Its point is the newest settled post time."""
        return await self._run(replay=False, dry_run=False, recheck=month_start(month))

    async def _run(
        self, *, replay: bool, dry_run: bool, recheck: datetime | None = None
    ) -> ClusterReport:
        started = time.perf_counter()
        values = await self._values()
        middle = values.middle
        self._values_of_run = values
        self._dry = dry_run
        self._budget = CostBudget.from_routing(self._routing, self._max_usd)
        self._report = report = ClusterReport(
            label=self._label,
            stage=values.arbiter_stage,
            t_high=values.t_high,
            t_low=values.t_low,
            dry_run=dry_run,
            cut=values.cut,
            middle_stage=None if middle is None else middle.stage,
            middle_low=None if middle is None else middle.low,
            middle_high=None if middle is None else middle.high,
            story_stage=None if self._story_stage is None else self._story_stage.stage,
            story_floor=None if self._story_stage is None else self._config.story_floor,
            checking=self._checking,
        )
        self._answers: dict[PairKey, Answer] = {}
        self._story_answers: dict[tuple[str, str, str], Answer] = {}
        self._used_stories: set[tuple[str, str, str]] = set()
        self._ahead_stories: set[tuple[str, str, str]] = set()
        self._ahead: set[PairKey] = set()
        self._used: set[PairKey] = set()
        self._events: dict[int, Event] = {}
        self._events_of_story: dict[int, list[int]] = {}
        self._event_of: dict[int, int] = {}
        self._new_requests: dict[str, list[LLMRequest]] = {}
        self._probabilities: list[float] = []
        await self._read_posts()

        savepoint = await self._session.begin_nested() if dry_run else None
        try:
            if recheck is None:
                await self._settle_all(replay)
            else:
                await self._recheck(recheck)
        finally:
            if savepoint is not None:
                await savepoint.rollback()
        if dry_run:
            await self._estimate()
        else:
            await self._session.commit()
            report.written = True
        report.ahead_unused = len(self._ahead - self._used) + len(
            self._ahead_stories - self._used_stories
        )
        report.seconds = time.perf_counter() - started
        return report

    def _moment(self) -> datetime:
        return self._now or datetime.now(UTC)

    # ------------------------------------------------------------------------ refusals

    async def _values(self) -> BuildValues:
        """The refusals of the start, or the values.

        The items with no vector, the values of :func:`resolve_values`, the arbiter stage,
        the middle stage and its zone (ADR-190), the cut (ADR-182); then the story stage and
        its floor, the merge stage, and the shape of the schema.
        """
        with_vector = (
            await self._session.execute(
                select(func.count()).where(
                    News.embedding.is_not(None), News.embedding_model == self._label
                )
            )
        ).scalar_one()
        every = (await self._session.execute(select(func.count()).select_from(News))).scalar_one()
        if every - with_vector:
            raise BuildRefused(
                f"{every - with_vector} item(s) have no vector under {self._label}: "
                "run `embed run` first"
            )
        values = resolve_values(self._config, self._label)
        stage = self._stage(values.arbiter_stage)
        middle = self._middle(stage)
        cut = self._cut(stage, middle)
        self._story_stage = self._story_stage_of()
        column = (
            await self._session.execute(
                text(
                    "SELECT table_schema, column_name FROM information_schema.columns"
                    " WHERE table_schema = current_schema() AND table_name = 'clusters'"
                    " AND column_name IN ('window_start', 'window_end')"
                    " ORDER BY column_name DESC"
                )
            )
        ).first()
        if column is not None:
            raise BuildRefused(
                f'"{column[0]}".clusters still has the column {column[1]}: '
                'see docs/epics/clustering.md, "The two window columns"'
            )
        refused = await stories_refusal(self._session)
        if refused is not None:
            raise BuildRefused(refused)
        return replace(values, cut=cut, middle=middle)

    def _story_stage_of(self) -> StageRouting | None:
        """The stage of the story question, or nothing while it is off (ADR-194, ADR-209).

        A set stage needs its floor. The monthly check can only ask the story question, so
        a set ``merge_stage`` must name the same stage.
        """
        name, merge = self._config.story_stage, self._config.merge_stage
        if merge is not None and merge != name:
            raise BuildRefused(
                f"merge_stage of configs/clustering.yaml is {merge}, and the monthly check asks "
                f"the story question: set it to the story_stage, {name or 'which is empty'}"
            )
        if name is None:
            return None
        if self._config.story_floor is None:
            raise BuildRefused(
                f"story_stage of configs/clustering.yaml is {name}, and story_floor is empty: "
                "set both after the story study"
            )
        return self._stage(name)

    @property
    def _checking(self) -> bool:
        """The monthly check is on (ADR-195): ``merge_stage`` is set, to the story stage."""
        return self._config.merge_stage is not None

    def _stage(self, name: str) -> StageRouting:
        try:
            return self._routing.stage(name)
        except KeyError as exc:
            raise BuildRefused(str(exc.args[0])) from None

    def _middle(self, stage: StageRouting) -> Middle | None:
        """The middle stage and its zone (ADR-186, ADR-190). With a middle stage the
        arbiter must be a decision model and the middle stage a chat model."""
        name = self._config.middle_stage
        if name is None:
            return None
        low, high = self._config.middle_low, self._config.middle_high
        try:
            checked_zone(low, high)
        except ValueError as exc:
            raise BuildRefused(str(exc)) from None
        second = self._stage(name)
        if stage.api != DECISIONS:
            raise BuildRefused(
                f"with a middle stage the arbiter must call a decision model, and {stage.stage} "
                "calls a chat model"
            )
        if second.api != CHAT:
            raise BuildRefused(
                f"the middle stage must call a chat model, and {second.stage} calls a "
                "decision model"
            )
        return Middle(stage=second.stage, low=low, high=high)

    def _cut(self, stage: StageRouting, middle: Middle | None) -> float | None:
        """The cut of one decision arbiter (ADR-182). With a middle stage the zone decides,
        so a cut is refused; one decision model needs one (ADR-190)."""
        cut = self._config.arbiter_cut
        if middle is not None:
            if cut is not None:
                raise BuildRefused(
                    "arbiter_cut of configs/clustering.yaml is not read with a middle stage, "
                    "where the zone decides: set it to null"
                )
            return None
        if stage.api != DECISIONS:
            return None
        if cut is None:
            raise BuildRefused(
                f"{stage.stage} calls a decision model and no cut is set: put arbiter_cut "
                "or middle_stage into configs/clustering.yaml"
            )
        try:
            return checked_cut(cut, "arbiter_cut")
        except ValueError as exc:
            raise BuildRefused(str(exc)) from None

    # ------------------------------------------------------------------------- reading

    async def _read_posts(self) -> None:
        """Every post, the signals between them, and the items of each post."""
        posts, item_counts, own = await read_posts(self._session)
        self._posts = posts
        signals = find_signals(list(posts.values()), item_counts, own, self._config)
        self._signals = signals
        self._forwards: dict[int, list[int]] = {}
        self._links: dict[int, list[int]] = {}
        for (first, second), signal in signals.items():
            if signal.forward:
                self._forwards.setdefault(first, []).append(second)
                self._forwards.setdefault(second, []).append(first)
            if signal.link is not None:
                self._links.setdefault(first, []).append(second)
                self._links.setdefault(second, []).append(first)
        self._items_of_post: dict[int, list[int]] = {}
        for news_id, post_id in await self._session.execute(select(News.id, News.post_id)):
            self._items_of_post.setdefault(post_id, []).append(news_id)

    async def _read_items(self, *conditions: Any) -> list[ClusterItem]:
        """The items with a vector under the label that meet ``conditions``, in the order of
        settling. Their unit vectors go to ``self._vectors``."""
        where = (News.embedding.is_not(None), News.embedding_model == self._label, *conditions)
        rows = (
            await self._session.execute(
                select(
                    News.id,
                    News.post_id,
                    News.idx,
                    News.content_sha256,
                    News.canonical_sentence,
                    News.fragment,
                    News.embedding,
                )
                .join(Post, Post.id == News.post_id)
                .where(*where)
                .order_by(Post.published_at, News.content_sha256, News.id)
            )
        ).all()
        names: dict[int, list[str]] = {}
        for news_id, name in await self._session.execute(
            select(NewsEntity.news_id, Entity.name)
            .join(Entity, Entity.id == NewsEntity.entity_id)
            .join(News, News.id == NewsEntity.news_id)
            .where(*where)
            .order_by(NewsEntity.news_id, Entity.name_normalized, Entity.kind)
        ):
            if name not in names.setdefault(news_id, []):
                names[news_id].append(name)
        items = []
        for row in rows:
            self._vectors[row.id] = _unit(row.embedding)
            items.append(
                ClusterItem(
                    id=row.id,
                    post_id=row.post_id,
                    idx=row.idx,
                    content_sha256=row.content_sha256,
                    sentence=row.canonical_sentence,
                    fragment=row.fragment,
                    names=tuple(names.get(row.id, ())),
                )
            )
        return items

    async def _load_events(self, event_ids: Iterable[int]) -> None:
        """Read the open events of an earlier run that the run does not hold yet."""
        wanted = sorted(set(event_ids) - self._events.keys())
        if not wanted:
            return
        stories = dict(
            (
                await self._session.execute(
                    select(Cluster.id, Cluster.story_id).where(Cluster.id.in_(wanted), Cluster.open)
                )
            )
            .tuples()
            .all()
        )
        if not stories:
            return
        members: dict[int, list[int]] = {}
        for event_id, news_id in await self._session.execute(
            select(ClusterNews.cluster_id, ClusterNews.news_id).where(
                ClusterNews.cluster_id.in_(list(stories))
            )
        ):
            members.setdefault(event_id, []).append(news_id)
        found = {
            item.id: item
            for item in await self._read_items(
                News.id.in_([news_id for ids in members.values() for news_id in ids])
            )
        }
        for event_id, story_id in sorted(stories.items()):
            items = [found[news_id] for news_id in sorted(members.get(event_id, []))]
            self._hold(
                Event(
                    id=event_id,
                    story_id=story_id,
                    members=items,
                    total=np.sum([self._vectors[item.id] for item in items], axis=0),
                    post_ids={item.post_id for item in items},
                )
            )

    def _hold(self, event: Event) -> None:
        self._events[event.id] = event
        self._events_of_story.setdefault(event.story_id, []).append(event.id)
        for item in event.members:
            self._event_of[item.id] = event.id

    async def _events_of_items(self, news_ids: Sequence[int]) -> list[Event]:
        """The open events that hold these items, in the order of the items."""
        missing = [news_id for news_id in news_ids if news_id not in self._event_of]
        if missing and not self._replaying:
            found = (
                await self._session.execute(
                    select(ClusterNews.news_id, ClusterNews.cluster_id)
                    .join(Cluster, Cluster.id == ClusterNews.cluster_id)
                    .where(ClusterNews.news_id.in_(missing), Cluster.open)
                )
            ).all()
            await self._load_events(event_id for _news_id, event_id in found)
        events: list[Event] = []
        for news_id in news_ids:
            event = self._events.get(self._event_of.get(news_id, -1))
            if event is not None and event not in events:
                events.append(event)
        return events

    # ------------------------------------------------------------------------ settling

    async def _settle_all(self, replay: bool) -> None:
        report = self._report
        self._vectors: dict[int, Vectors] = {}
        await self._session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        unsettled = ~select(ClusterNews.news_id).where(ClusterNews.news_id == News.id).exists()
        items: list[ClusterItem] = []
        newest: datetime | None = None
        if not replay:
            items = await self._read_items(unsettled)
            newest = (
                await self._session.execute(
                    select(func.max(Post.published_at))
                    .join(News, News.post_id == Post.id)
                    .join(ClusterNews, ClusterNews.news_id == News.id)
                )
            ).scalar_one()
            late = [
                item
                for item in items
                if newest is not None and self._time(item) < newest - self._config.late
            ]
            if late:
                replay = True
                report.replay_reason = (
                    f"{len(late)} item(s) are more than {self._config.late_hours} hours older "
                    f"than the newest settled item, of {_stamp(newest)}; the oldest is of "
                    f"{_stamp(self._time(late[0]))}"
                )
        report.replay = self._replaying = replay
        self._month = None if replay or newest is None else month_start(newest)
        if replay:
            await self._session.execute(delete(ClusterNews))
            await self._session.execute(delete(Cluster))
            await self._session.execute(delete(Story))
            self._vectors = {}
            items = await self._read_items()
        report.items = len(items)
        self._failures = dict(
            (
                await self._session.execute(
                    select(ClusterFailure.news_id, ClusterFailure.failed_runs)
                )
            )
            .tuples()
            .all()
        )
        self._oldest_open = await self._oldest_open_story()

        for chunk in batched(items, self._chunk_items):
            if self._ask_ahead:
                await self._ask_ahead_of(chunk)
            for item in chunk:
                stop = None
                if self._checking:
                    missing = await self._checks_before(item)
                    if missing is not None:
                        stop = await self._check_stop(item, missing)
                if stop is None:
                    stop = await self._settle(item)
                if stop is not None:
                    report.stopped_at = stop
                    break
                report.settled += 1
            if report.stopped_at is not None:
                break
        report.marked = [
            Marked(news_id, failed_runs, last_error)
            for news_id, failed_runs, last_error in await self._session.execute(
                select(
                    ClusterFailure.news_id, ClusterFailure.failed_runs, ClusterFailure.last_error
                )
                .where(ClusterFailure.failed_runs >= self._config.failed_runs_limit)
                .order_by(ClusterFailure.news_id)
            )
        ]

    def _time(self, item: ClusterItem) -> datetime:
        return self._posts[item.post_id].published_at

    async def _recheck(self, month: datetime) -> None:
        """``cluster recheck``: the check of ``month``, at the newest settled post time."""
        if not self._checking:
            raise BuildRefused(
                "the monthly check is off: merge_stage of configs/clustering.yaml is empty "
                "(ADR-195)"
            )
        self._vectors = {}
        self._replaying = False
        self._failures = {}
        self._oldest_open = await self._oldest_open_story()
        point = (
            await self._session.execute(
                select(func.max(Post.published_at))
                .join(News, News.post_id == Post.id)
                .join(ClusterNews, ClusterNews.news_id == News.id)
            )
        ).scalar_one()
        if point is None or point < next_month(month):
            raise BuildRefused(
                f"{month:%Y-%m} is not a whole month yet: the newest settled item is of "
                f"{'none' if point is None else _stamp(point)}"
            )
        missing = await self._monthly_check(month, point, recheck=True)
        if missing is not None:
            self._report.check_stopped = STOP_CEILING if missing.unasked else STOP_FAILED

    async def _check_stop(self, item: ClusterItem, missing: Answer) -> StopPoint:
        """A question of the monthly check has no answer: the run stops before ``item``.
        It counts no failed run for the item, whose own checks were not asked."""
        reason = STOP_CEILING if missing.unasked else STOP_FAILED
        return StopPoint(item.id, self._time(item), reason, missing.error)

    async def _settle(self, item: ClusterItem) -> StopPoint | None:
        """Settle one item, or say why the run stops at it (steps 1 to 5)."""
        report = self._report
        values = self._values_of_run
        await self._close_stories(self._time(item))

        forward = await self._forward_target(item)
        if forward is not None:
            event, similarity = forward
            bridged = await self._bridges(item, event, await self._candidates(item))
            if isinstance(bridged, Answer):
                return await self._no_answer(item, bridged)
            await self._join(event, item, "forward", similarity, bridged)
            report.forward += 1
            await self._settled(item)
            return None

        events = await self._search_all(item)
        candidates = self._candidates_of(item, events)
        free = [candidate for candidate in candidates if candidate.free]
        if free:
            best = min(free, key=_closest)
            bridged = await self._bridges(item, best.event, candidates)
            if isinstance(bridged, Answer):
                return await self._no_answer(item, bridged)
            await self._join(best.event, item, "vector", best.pair.similarity, bridged)
            report.free += 1
            await self._settled(item)
            return None

        asking = sorted(
            (candidate for candidate in candidates if candidate.asked is not None),
            key=lambda candidate: _closest(candidate, asked=True),
        )
        if asking:
            report.with_candidate += 1
        for candidate in asking:
            pair = candidate.asked
            assert pair is not None
            answer = await self._answer(pair, EVENT_QUESTION)
            if answer.value is None:
                return await self._no_answer(item, answer)
            if not answer.value:
                continue
            seed = candidate.event.seed(self._posts)
            partner = pair.b if pair.a.id == item.id else pair.a
            if seed.id != partner.id:
                guarded = self._pair(item, seed)
                if guarded.similarity < values.t_low:
                    guard = await self._answer(guarded, GUARD_QUESTION)
                    if guard.value is None:
                        return await self._no_answer(item, guard)
                    if not guard.value:
                        report.guard_stopped += 1
                        continue
            bridged = await self._bridges(item, candidate.event, candidates)
            if isinstance(bridged, Answer):
                return await self._no_answer(item, bridged)
            await self._join(
                candidate.event, item, pair.signal.link or "arbiter", pair.similarity, bridged
            )
            report.arbiter += 1
            report.link += pair.signal.link is not None
            await self._settled(item)
            return None

        story = await self._story_step(item, events)
        if isinstance(story, Answer):
            return await self._no_answer(item, story)
        if story is None:
            await self._new_story(item)
        else:
            await self._new_event(item, story)
            report.new_events_in_story += 1
        await self._settled(item)
        return None

    async def _settled(self, item: ClusterItem) -> None:
        """The item is settled with its answers: its mark of failed runs goes."""
        if self._failures.pop(item.id, None) is not None:
            await self._session.execute(
                delete(ClusterFailure).where(ClusterFailure.news_id == item.id)
            )

    async def _no_answer(self, item: ClusterItem, answer: Answer) -> StopPoint | None:
        """A check the item needs has no answer (ADR-193, ADR-197).

        The dollar ceiling stops the run and counts as no failure. A failed call counts one
        failed run for the item and stops the run; at the limit of failed runs the item
        becomes the seed of a new event in a new story instead, keeps its row as its mark,
        and the run goes on.
        """
        moment = self._time(item)
        if answer.unasked:
            return StopPoint(item.id, moment, STOP_CEILING)
        runs = self._failures.get(item.id, 0) + 1
        self._failures[item.id] = runs
        await self._session.execute(
            pg_insert(ClusterFailure)
            .values(
                news_id=item.id,
                failed_runs=runs,
                last_error=answer.error,
                updated_at=self._moment(),
            )
            .on_conflict_do_update(
                index_elements=[ClusterFailure.news_id],
                set_={
                    "failed_runs": runs,
                    "last_error": answer.error,
                    "updated_at": self._moment(),
                },
            )
        )
        if runs < self._config.failed_runs_limit:
            return StopPoint(item.id, moment, STOP_FAILED, answer.error)
        log.warning("cluster_item_marked", news_id=item.id, failed_runs=runs, error=answer.error)
        await self._new_story(item)
        self._report.newly_marked += 1
        return None

    async def _forward_target(self, item: ClusterItem) -> tuple[Event, float] | None:
        """Step 1: the event of the stored post this item's post forwards, or that forwards
        the same message. The earliest such post wins; the one-post rule still holds."""
        partners = sorted(
            self._forwards.get(item.post_id, ()),
            key=lambda post_id: (self._posts[post_id].published_at, post_id),
        )
        for post_id in partners:
            news_ids = self._items_of_post.get(post_id, [])
            for event in await self._events_of_items(news_ids):
                if item.post_id in event.post_ids:
                    continue
                other = next(member for member in event.members if member.post_id == post_id)
                return event, self._pair(item, other).similarity
        return None

    async def _search(self, vector: Vectors) -> list[Event]:
        """Step 2: the nearest open events until they cover ``search_width`` stories."""
        taken = await nearest_events(self._session, vector, self._config.search_width)
        await self._load_events(taken)
        return [self._events[event_id] for event_id in taken if event_id in self._events]

    async def _candidates(self, item: ClusterItem) -> list[Candidate]:
        """Steps 2 and 3: the candidate events of the item, each with its partner."""
        return self._candidates_of(item, await self._search_all(item))

    async def _search_all(self, item: ClusterItem) -> list[Event]:
        """The events of the search, then the events that hold the item of a post that
        shares a link signal with the item's post, at any similarity (ADR-167)."""
        events = await self._search(self._vectors[item.id])
        linked = [
            news_id
            for post_id in self._links.get(item.post_id, ())
            for news_id in self._items_of_post.get(post_id, [])
        ]
        for event in await self._events_of_items(linked):
            if event not in events:
                events.append(event)
        return events

    def _candidates_of(self, item: ClusterItem, events: Sequence[Event]) -> list[Candidate]:
        """The candidate events among ``events``, each with its partner. An event that
        holds an item of the same post is skipped."""
        t_high, t_low = self._values_of_run.t_high, self._values_of_run.t_low
        candidates = []
        for event in events:
            if item.post_id in event.post_ids:
                continue
            pairs = sorted(
                (self._pair(item, member) for member in event.members),
                key=lambda pair: (-pair.similarity, _other(pair, item).content_sha256),
            )
            pair = pairs[0]
            asked: Pair | None = pair
            if pair.similarity < t_low and pair.signal.link is None:
                asked = next((found for found in pairs if found.signal.link is not None), None)
            candidates.append(
                Candidate(
                    event=event,
                    pair=pair,
                    free=is_close(pair, self._config) and pair.similarity >= t_high,
                    asked=asked,
                )
            )
        return candidates

    async def _bridges(
        self, item: ClusterItem, event: Event, candidates: Sequence[Candidate]
    ) -> list[Event] | Answer:
        """The bridge merge (ADR-199): the other events of the item's search that merge
        with ``event`` once the item joins it, in the order they merge, or the answer that
        is missing.

        Worked out before anything is written, so an item with no answer leaves no row. The
        candidates are taken by the similarity of their closest item, highest first. One
        passes when that item is at ``t_low`` or more, its seed is at most ``bridge_hours``
        from the seed of the event as it is after the merges before, the merge puts no two
        items of one post into one event, the arbiter says "yes" about the item and that
        closest item, and, when the two seeds are under ``t_low`` to each other, "yes" about
        the two seeds too.
        """
        report = self._report
        t_low = self._values_of_run.t_low
        seed = min((*event.members, item), key=self._seed_order)
        post_ids = event.post_ids | {item.post_id}
        merging: list[Event] = []
        for candidate in sorted(candidates, key=_closest):
            other = candidate.event
            if other is event or candidate.pair.similarity < t_low or other.post_ids & post_ids:
                continue
            other_seed = other.seed(self._posts)
            if abs(self._time(other_seed) - self._time(seed)) > self._config.bridge:
                continue
            report.bridge_questions += 1
            answer = await self._answer(candidate.pair, BRIDGE_QUESTION)
            if answer.value is None:
                return answer
            if not answer.value:
                continue
            seeds = self._pair(seed, other_seed)
            if seeds.similarity < t_low:
                guard = await self._answer(seeds, BRIDGE_QUESTION)
                if guard.value is None:
                    return guard
                if not guard.value:
                    report.bridge_guard_stopped += 1
                    continue
            merging.append(other)
            seed = min(seed, other_seed, key=self._seed_order)
            post_ids |= other.post_ids
        return merging

    async def _story_step(self, item: ClusterItem, events: Sequence[Event]) -> int | Answer | None:
        """Step 4, the story question (ADR-194): the story the item opens a new event in,
        nothing for a new story, or the answer that is missing.

        Off while ``story_stage`` is empty. Each story of the search, also one whose event
        the event question said "no" to, is asked when its closest item is at
        ``story_floor`` or more, in the order of that similarity; the first "yes" wins.
        """
        if self._story_stage is None:
            return None
        for ask in await self._story_asks(item, events):
            answer = await self._story_answer(ask, STORY_QUESTION)
            if answer.value is None:
                return answer
            if answer.value:
                return ask.story_id
        return None

    async def _story_asks(self, item: ClusterItem, events: Sequence[Event]) -> list[StoryAsk]:
        """The story questions of step 4 for the stories of ``events``, closest first."""
        floor = self._config.story_floor
        assert floor is not None
        story_ids = list(dict.fromkeys(event.story_id for event in events))
        await self._load_stories(story_ids)
        asks: list[StoryAsk] = []
        for story_id in story_ids:
            members = [
                (member, event_id)
                for event_id in self._events_of_story.get(story_id, [])
                for member in self._events[event_id].members
                if member.id != item.id
            ]
            ask = self._story_ask(item, story_id, members)
            if ask is not None and ask.similarity >= floor:
                asks.append(ask)
        return sorted(asks, key=lambda ask: (-ask.similarity, ask.key, ask.story_id))

    def _story_ask(
        self, item: ClusterItem, story_id: int, members: Sequence[tuple[ClusterItem, int]]
    ) -> StoryAsk | None:
        """The story question of ``item`` about one story, shown by ``members``, each item
        with its event; nothing for a story with no item to show.

        The story is shown by its seed and by its item closest to ``item``, with that
        item's event as the nearest event. A story of one event, or whose closest item is
        its seed, shows the seed only.
        """
        if not members:
            return None
        seed = min((member for member, _event in members), key=self._seed_order)
        closest, _event = min(
            members,
            key=lambda found: (
                -self._similarity(item, found[0]),
                found[0].content_sha256,
                found[0].id,
            ),
        )
        shown_events = {event for _member, event in members}
        nearest = None if len(shown_events) == 1 or closest.id == seed.id else closest
        return StoryAsk(
            item=item,
            seed=seed,
            nearest=nearest,
            story_id=story_id,
            similarity=self._similarity(item, closest),
        )

    def _similarity(self, item: ClusterItem, other: ClusterItem) -> float:
        return float(self._vectors[item.id] @ self._vectors[other.id])

    async def _load_stories(self, story_ids: Sequence[int]) -> None:
        """Hold every open event of these stories, so a story is seen whole."""
        if not story_ids or self._replaying:
            return
        found = (
            (
                await self._session.execute(
                    select(Cluster.id).where(Cluster.story_id.in_(story_ids), Cluster.open)
                )
            )
            .scalars()
            .all()
        )
        await self._load_events(found)

    async def _story_answer(self, ask: StoryAsk, kind: str) -> Answer:
        """The answer of the story stage about one story question: asked ahead, asked
        before in this run, or asked now."""
        if ask.key not in self._story_answers:
            self._story_answers.update(await self._ask_stories([ask], kind))
        self._used_stories.add(ask.key)
        return self._story_answers[ask.key]

    async def _ask_stories(
        self, asks: Sequence[StoryAsk], kind: str
    ) -> dict[tuple[str, str, str], Answer]:
        """The answers of the story stage, asked in chunks in the order given. Each call is
        logged against the new item and charged; at the dollar ceiling no chunk starts, and
        a question it leaves has no answer and no error."""
        stage = self._story_stage
        assert stage is not None
        report = self._report
        report.questions[kind] = report.questions.get(kind, 0) + len(asks)
        if self._dry:
            return {ask.key: self._dry_story_answer(ask, stage) for ask in asks}
        if self._provider is None:
            raise RuntimeError("a run that is not a dry run needs a provider")
        answers: dict[tuple[str, str, str], Answer] = {}
        started = time.perf_counter()
        for chunk in batched(asks, self._concurrency):
            if report.budget_exceeded:
                for ask in chunk:
                    report.not_asked += 1
                    answers[ask.key] = Answer(None)
                continue
            results = await self._provider.complete_many(
                [story_question_request(ask, self._posts, stage) for ask in chunk]
            )
            for ask, result in zip(chunk, results, strict=True):
                await record_calls(self._session, [result], "news", ask.item.id)
                self._charge(result)
                report.kind_calls[kind] = report.kind_calls.get(kind, 0) + 1
                value = read_story(result.content, stage) if result.ok else None
                if value is None:
                    report.failed += 1
                    log.warning(
                        "cluster_story_failed",
                        stage=stage.stage,
                        news_id=ask.item.id,
                        error=result.error,
                    )
                    answers[ask.key] = Answer(
                        None, error=result.error or "an answer off the schema"
                    )
                else:
                    answers[ask.key] = Answer(value)
        report.first_seconds += time.perf_counter() - started
        return answers

    def _dry_story_answer(self, ask: StoryAsk, stage: StageRouting) -> Answer:
        """The answer the cache holds, or "no", marked new, for one it does not hold."""
        request = story_question_request(ask, self._posts, stage)
        content = stored_answer(self._routing, request, self._cache_root)
        if content is None:
            self._report.story_new += 1
            self._new_requests.setdefault(stage.stage, []).append(request)
            return Answer(False, new=True)
        self._report.story_cached += 1
        return Answer(bool(read_story(content, stage)))

    # ------------------------------------------------------------------ the monthly check

    async def _checks_before(self, item: ClusterItem) -> Answer | None:
        """Run the monthly check of each whole month the run has passed when it reaches
        ``item`` (ADR-195): the months by post time, UTC, from the month of the last item
        settled up to the one before the item's. The missing answer, or nothing."""
        month = month_start(self._time(item))
        if self._month is not None and self._month < month:
            current = self._month
            while current < month:
                missing = await self._monthly_check(current, self._time(item), recheck=False)
                if missing is not None:
                    return missing
                current = next_month(current)
        self._month = month
        return None

    async def _monthly_check(
        self, month: datetime, point: datetime, *, recheck: bool
    ) -> Answer | None:
        """The monthly check of one month at the run's ``point``, a post time (ADR-195,
        ADR-209, ADR-212).

        Every story that started in the month, and that no check has looked at unless
        ``recheck``, is asked the story question against at most ``search_width`` older
        stories, closed or open, the closest first by item against item at ``story_floor``
        or more. The first "yes" moves its events into the older story. A story is marked
        ``rechecked`` once every question about it has its answer.
        """
        check = MonthlyCheck(month=f"{month:%Y-%m}")
        self._report.checks.append(check)
        where = [Story.first_published_at >= month, Story.first_published_at < next_month(month)]
        if not recheck:
            where.append(Story.rechecked.is_(False))
        stories = (
            await self._session.execute(
                select(Story.id, Story.first_published_at)
                .where(*where)
                .order_by(Story.first_published_at, Story.id)
            )
        ).all()
        for story_id, first in stories:
            asks = await self._merge_asks(story_id, first)
            merged = False
            for ask in asks:
                answer = await self._story_answer(ask, MERGE_QUESTION)
                if answer.value is None:
                    return answer
                if answer.value:
                    check.reopened += await self._merge_into(ask.story_id, story_id, point)
                    check.merged += 1
                    merged = True
                    break
            if not merged:
                await self._session.execute(
                    update(Story).where(Story.id == story_id).values(rechecked=True)
                )
            check.looked_at += 1
        return None

    async def _members(self, story_id: int) -> list[tuple[ClusterItem, int]]:
        """Every item of a story, open or closed, with its event, read from the database."""
        event_of: dict[int, int] = dict(
            (
                await self._session.execute(
                    select(ClusterNews.news_id, ClusterNews.cluster_id)
                    .join(Cluster, Cluster.id == ClusterNews.cluster_id)
                    .where(Cluster.story_id == story_id)
                )
            )
            .tuples()
            .all()
        )
        items = await self._read_items(News.id.in_(list(event_of)))
        return [(item, event_of[item.id]) for item in items]

    async def _merge_asks(self, story_id: int, first: datetime) -> list[StoryAsk]:
        """The questions of the check about one new story: per older story, its closest
        pair of an item of the new story and an earlier item of the older story, at
        ``story_floor`` or more; at most ``search_width`` older stories, closest first."""
        floor = self._config.story_floor
        assert floor is not None
        width = self._config.search_width
        best: dict[int, tuple[float, str, ClusterItem]] = {}
        for item, _event in await self._members(story_id):
            for older, similarity in await self._older_near(item, story_id, first, width):
                found = best.get(older)
                order = (similarity, item.content_sha256)
                if found is None or order > (found[0], found[1]):
                    best[older] = (similarity, item.content_sha256, item)
        chosen = sorted(
            (
                (similarity, older, item)
                for older, (similarity, _hash, item) in best.items()
                if similarity >= floor
            ),
            key=lambda found: (-found[0], found[1]),
        )[:width]
        asks: list[StoryAsk] = []
        for _similarity, older, item in chosen:
            members = [
                (member, event_id)
                for member, event_id in await self._members(older)
                if self._time(member) < self._time(item)
            ]
            ask = self._story_ask(item, older, members)
            if ask is not None:
                asks.append(ask)
        return asks

    async def _older_near(
        self, item: ClusterItem, story_id: int, first: datetime, width: int
    ) -> list[tuple[int, float]]:
        """The older stories nearest to ``item``, each with the similarity of its closest
        item published before ``item``, until they cover ``width`` stories. An older story
        started before ``first``, or at that time with a smaller id. An exact scan."""
        limit = 4 * width
        while True:
            rows = (
                await self._session.execute(
                    older_statement(
                        self._vectors[item.id].tolist(),
                        story_id=story_id,
                        first=first,
                        before=self._time(item),
                        label=self._label,
                        limit=limit,
                    )
                )
            ).all()
            found: dict[int, float] = {}
            for row in rows:
                if row.story_id not in found:
                    found[row.story_id] = 1.0 - float(row.distance)
            if len(found) >= width or len(rows) < limit:
                return list(found.items())[:width]
            limit *= 4

    async def _merge_into(self, kept: int, gone: int, point: datetime) -> int:
        """The events of the new story ``gone`` move into the older story ``kept``, which
        takes the later last post time. It is open when that time is within
        ``story_close_days`` of ``point``, and closed otherwise. Returns 1 when a closed
        story reopened."""
        was_closed = (
            await self._session.execute(select(Story.closed_at).where(Story.id == kept))
        ).scalar_one() is not None
        await self._merge_stories(kept, gone)
        last = (
            await self._session.execute(select(Story.last_published_at).where(Story.id == kept))
        ).scalar_one()
        is_open = last >= point - self._config.story_close
        await self._session.execute(
            update(Story)
            .where(Story.id == kept)
            .values(closed_at=None if is_open else func.coalesce(Story.closed_at, point))
        )
        await self._session.execute(
            update(Cluster).where(Cluster.story_id == kept).values(open=is_open)
        )
        if is_open:
            await self._load_events(
                (await self._session.execute(select(Cluster.id).where(Cluster.story_id == kept)))
                .scalars()
                .all()
            )
        else:
            for event_id in self._events_of_story.pop(kept, []):
                event = self._events.pop(event_id)
                for member in event.members:
                    self._event_of.pop(member.id, None)
        self._oldest_open = await self._oldest_open_story()
        return int(was_closed and is_open)

    def _seed_order(self, item: ClusterItem) -> tuple[datetime, str, int]:
        """The order in which the first item of an event is its seed, as in :meth:`Event.seed`."""
        return (self._time(item), item.content_sha256, item.id)

    def _pair(self, item: ClusterItem, other: ClusterItem) -> Pair:
        """The two items as a pair: the pair the arbiter was tested on (ADR-193)."""
        a, b = sorted((item, other), key=lambda found: (found.content_sha256, found.id))
        post_a, post_b = self._posts[a.post_id], self._posts[b.post_id]
        return Pair(
            a=a,
            b=b,
            similarity=float(self._vectors[a.id] @ self._vectors[b.id]),
            one_channel=post_a.channel_id == post_b.channel_id,
            gap=abs(post_a.published_at - post_b.published_at),
            signal=self._signals.get(_post_pair(post_a.id, post_b.id), NO_SIGNAL),
        )

    # ------------------------------------------------------------------------- writing

    async def _new_story(self, item: ClusterItem) -> None:
        """Step 5: the item is the seed of a new event in a new story."""
        moment = self._time(item)
        story_id = (
            await self._session.execute(
                insert(Story)
                .values(
                    first_published_at=moment,
                    last_published_at=moment,
                    closed_at=None,
                    rechecked=False,
                )
                .returning(Story.id)
            )
        ).scalar_one()
        await self._open_event(item, story_id)
        if self._oldest_open is None or moment < self._oldest_open:
            self._oldest_open = moment
        self._report.new_stories += 1

    async def _new_event(self, item: ClusterItem, story_id: int) -> None:
        """Step 4 said "yes": the item is the seed of a new event in that story."""
        await self._open_event(item, story_id)
        moment = self._time(item)
        await self._session.execute(
            update(Story)
            .where(Story.id == story_id)
            .values(
                first_published_at=func.least(Story.first_published_at, moment),
                last_published_at=func.greatest(Story.last_published_at, moment),
            )
        )

    async def _open_event(self, item: ClusterItem, story_id: int) -> None:
        """A new event with the item as its seed, in ``story_id``."""
        vector = self._vectors[item.id]
        event = Event(
            id=0,
            story_id=story_id,
            members=[item],
            total=vector.copy(),
            post_ids={item.post_id},
        )
        event.id = (
            await self._session.execute(
                insert(Cluster)
                .values(
                    story_id=story_id,
                    open=True,
                    attribution_policy="first_published",
                    created_at=self._moment(),
                    **self._event_columns(event),
                )
                .returning(Cluster.id)
            )
        ).scalar_one()
        await self._session.execute(
            insert(ClusterNews).values(
                cluster_id=event.id, news_id=item.id, similarity=None, join_reason="seed"
            )
        )
        self._hold(event)

    async def _join(
        self,
        event: Event,
        item: ClusterItem,
        reason: str,
        similarity: float,
        bridged: Sequence[Event] = (),
    ) -> None:
        """The item joins the event: its centroid and its story's times follow. Then the
        events of the bridge merge merge with it, one after another (ADR-199)."""
        event.members.append(item)
        event.total = event.total + self._vectors[item.id]
        event.post_ids.add(item.post_id)
        self._event_of[item.id] = event.id
        await self._session.execute(
            insert(ClusterNews).values(
                cluster_id=event.id, news_id=item.id, similarity=similarity, join_reason=reason
            )
        )
        await self._session.execute(
            update(Cluster).where(Cluster.id == event.id).values(**self._event_columns(event))
        )
        moment = self._time(item)
        await self._session.execute(
            update(Story)
            .where(Story.id == event.story_id)
            .values(
                first_published_at=func.least(Story.first_published_at, moment),
                last_published_at=func.greatest(Story.last_published_at, moment),
            )
        )
        for other in bridged:
            event = await self._merge(event, other)

    async def _merge(self, event: Event, other: Event) -> Event:
        """Merge two events, and return the one that stays (ADR-199).

        The later event, by its seed's post time and then its id, moves into the earlier
        one: its items keep their ``join_reason``, the centroid is computed again, and its
        row is deleted. When the two are in two stories, the later event's story moves along.
        """
        earlier, later = sorted(
            (event, other), key=lambda found: (self._time(found.seed(self._posts)), found.id)
        )
        earlier.members.extend(later.members)
        earlier.total = earlier.total + later.total
        earlier.post_ids |= later.post_ids
        for member in later.members:
            self._event_of[member.id] = earlier.id
        del self._events[later.id]
        self._events_of_story[later.story_id].remove(later.id)
        await self._session.execute(
            update(ClusterNews)
            .where(ClusterNews.cluster_id == later.id)
            .values(cluster_id=earlier.id)
        )
        await self._session.execute(delete(Cluster).where(Cluster.id == later.id))
        await self._session.execute(
            update(Cluster).where(Cluster.id == earlier.id).values(**self._event_columns(earlier))
        )
        if later.story_id != earlier.story_id:
            await self._merge_stories(earlier.story_id, later.story_id)
        self._report.bridge_merged += 1
        return earlier

    async def _merge_stories(self, kept: int, gone: int) -> None:
        """The events of story ``gone`` move into story ``kept``, which takes the earlier
        first and the later last post time; the row of ``gone`` is deleted."""
        moved = self._events_of_story.pop(gone, [])
        for event_id in moved:
            self._events[event_id].story_id = kept
        self._events_of_story.setdefault(kept, []).extend(moved)
        await self._session.execute(
            update(Cluster).where(Cluster.story_id == gone).values(story_id=kept)
        )
        first, last = (
            await self._session.execute(
                select(Story.first_published_at, Story.last_published_at).where(Story.id == gone)
            )
        ).one()
        await self._session.execute(
            update(Story)
            .where(Story.id == kept)
            .values(
                first_published_at=func.least(Story.first_published_at, first),
                last_published_at=func.greatest(Story.last_published_at, last),
            )
        )
        await self._session.execute(delete(Story).where(Story.id == gone))

    def _event_columns(self, event: Event) -> dict[str, Any]:
        """The columns of an event that follow its items (ADR-011, ADR-013)."""
        posts = [self._posts[member.post_id] for member in event.members]
        own = [post for post in posts if not post.is_forward]
        attributed = min(
            own or posts, key=lambda post: (post.published_at, post.channel_id, post.msg_id)
        )
        return {
            "first_published_at": min(post.published_at for post in posts),
            "size": len(event.members),
            "independent_channels": len({post.owner_group or post.channel_id for post in own}),
            "attributed_post_id": attributed.id,
            "centroid": _unit(event.total).tolist(),
        }

    async def _oldest_open_story(self) -> datetime | None:
        oldest: datetime | None = (
            await self._session.execute(
                select(func.min(Story.last_published_at)).where(Story.closed_at.is_(None))
            )
        ).scalar_one()
        return oldest

    async def _close_stories(self, moment: datetime) -> None:
        """Close the open stories with no item for ``story_close_days`` before ``moment``,
        a post time (ADR-195). Their events leave the search."""
        limit = moment - self._config.story_close
        if self._oldest_open is None or self._oldest_open >= limit:
            return
        closed = (
            (
                await self._session.execute(
                    update(Story)
                    .where(Story.closed_at.is_(None), Story.last_published_at < limit)
                    .values(closed_at=moment)
                    .returning(Story.id)
                )
            )
            .scalars()
            .all()
        )
        if closed:
            await self._session.execute(
                update(Cluster).where(Cluster.story_id.in_(closed)).values(open=False)
            )
            for story_id in closed:
                for event_id in self._events_of_story.pop(story_id, []):
                    event = self._events.pop(event_id)
                    for member in event.members:
                        self._event_of.pop(member.id, None)
            self._report.closed += len(closed)
        self._oldest_open = await self._oldest_open_story()

    # ------------------------------------------------------------------------- asking

    async def _ask_ahead_of(self, chunk: Sequence[ClusterItem]) -> None:
        """Ask together the questions the items of a chunk could need (ADR-193).

        Worked out against the events that exist and the earlier items of the chunk, at
        most ``search_width`` per item, the closest first. An item that would join by a
        forward or free asks nothing ahead. Settling does not depend on this: it reads the
        same answers it would ask for, so the result equals settling one at a time.
        """
        values = self._values_of_run
        wanted: dict[PairKey, Pair] = {}
        pending: list[tuple[ClusterItem, list[Event], list[Candidate]]] = []
        for place, item in enumerate(chunk):
            if await self._forward_target(item) is not None:
                continue
            events = await self._search_all(item)
            candidates = self._candidates_of(item, events)
            if any(candidate.free for candidate in candidates):
                continue
            found = [candidate.asked for candidate in candidates if candidate.asked is not None]
            free = False
            for earlier in chunk[:place]:
                if earlier.post_id == item.post_id:
                    continue
                pair = self._pair(item, earlier)
                if is_close(pair, self._config) and pair.similarity >= values.t_high:
                    free = True
                    break
                if pair.similarity >= values.t_low or pair.signal.link is not None:
                    found.append(pair)
            if free:
                continue
            pending.append((item, events, candidates))
            for pair in sorted(found, key=strongest_first)[: self._config.search_width]:
                if pair.key not in self._answers:
                    wanted.setdefault(pair.key, pair)
        if wanted:
            answers = await self._ask_pairs(list(wanted.values()), EVENT_QUESTION)
            self._answers.update(answers)
            self._ahead.update(answers)
            self._report.ahead += len(answers)
        if self._story_stage is not None:
            await self._ask_stories_ahead(pending)

    async def _ask_stories_ahead(
        self, pending: Sequence[tuple[ClusterItem, list[Event], list[Candidate]]]
    ) -> None:
        """Ask together the story questions of the items of a chunk whose event questions,
        asked ahead, all said "no": at most ``search_width`` per item, the closest first.
        Worked out against the stories that exist at the start of the chunk."""
        wanted: dict[tuple[str, str, str], StoryAsk] = {}
        for item, events, candidates in pending:
            said = [
                self._answers.get(candidate.asked.key)
                for candidate in candidates
                if candidate.asked is not None
            ]
            if any(answer is None or answer.value is not False for answer in said):
                continue
            asks = await self._story_asks(item, events)
            for ask in asks[: self._config.search_width]:
                if ask.key not in self._story_answers:
                    wanted.setdefault(ask.key, ask)
        if not wanted:
            return
        answers = await self._ask_stories(list(wanted.values()), STORY_QUESTION)
        self._story_answers.update(answers)
        self._ahead_stories.update(answers)
        self._report.ahead += len(answers)

    async def _answer(self, pair: Pair, kind: str) -> Answer:
        """The answer about one pair: asked ahead, asked before in this run, or asked now."""
        if pair.key not in self._answers:
            self._answers.update(await self._ask_pairs([pair], kind))
        self._used.add(pair.key)
        return self._answers[pair.key]

    async def _ask_pairs(self, pairs: Sequence[Pair], kind: str) -> dict[PairKey, Answer]:
        """The answers of the arbiter about ``pairs``, asked in the order given.

        With one model each pair has the answer of its call. With two, every first call
        comes first; then the middle stage is asked about the pairs in the middle and
        those whose first call failed, in the same order (ADR-186). A pair the ceiling
        leaves unasked at either step has no answer, and no error.
        """
        report = self._report
        report.questions[kind] = report.questions.get(kind, 0) + len(pairs)
        values = self._values_of_run
        first = self._routing.stage(values.arbiter_stage)
        if self._dry:
            return {pair.key: self._dry_answer(pair) for pair in pairs}

        started = time.perf_counter()
        results = await self._ask_stage(pairs, first, kind)
        report.first_seconds += time.perf_counter() - started
        answers: dict[PairKey, Answer] = {}
        second: list[tuple[Pair, str]] = []
        for pair in pairs:
            result = results.get(pair.key)
            if result is None:
                report.not_asked += 1
                answers[pair.key] = Answer(None)
                continue
            if values.middle is None:
                answers[pair.key] = self._read(pair, result, first, cut=values.cut)
                continue
            probability = read_probability(result.content) if result.ok else None
            if probability is None:
                self._failed(pair, result, first)
                second.append((pair, FALLBACK))
                continue
            said = values.middle.answer(probability)
            if said is None:
                second.append((pair, MIDDLE))
            else:
                answers[pair.key] = Answer(said)
        if values.middle is None or not second:
            return answers

        started = time.perf_counter()
        middle = self._routing.stage(values.middle.stage)
        results = await self._ask_stage([pair for pair, _why in second], middle, kind)
        report.second_seconds += time.perf_counter() - started
        for pair, why in second:
            if why == MIDDLE:
                report.middle += 1
            else:
                report.fallback += 1
            result = results.get(pair.key)
            if result is None:
                report.second_not_asked += 1
                answers[pair.key] = Answer(None)
                continue
            answers[pair.key] = self._read(pair, result, middle, second=True)
        return answers

    async def _ask_stage(
        self, pairs: Sequence[Pair], stage: StageRouting, kind: str
    ) -> dict[PairKey, LLMResult]:
        """Ask ``stage`` about each pair, in chunks, in the order given.

        Each call is logged against item 1 of its pair and charged. At the dollar ceiling
        no further chunk starts, and a pair it leaves has no result.
        """
        if self._provider is None:
            raise RuntimeError("a run that is not a dry run needs a provider")
        report = self._report
        results: dict[PairKey, LLMResult] = {}
        for chunk in batched(pairs, self._concurrency):
            if report.budget_exceeded:
                continue
            answered = await self._provider.complete_many(
                [arbiter_request(pair, self._posts, stage) for pair in chunk]
            )
            for pair, result in zip(chunk, answered, strict=True):
                first, _second = arbiter_items(pair, self._posts)
                await record_calls(self._session, [result], "news", first.id)
                self._charge(result)
                report.kind_calls[kind] = report.kind_calls.get(kind, 0) + 1
                results[pair.key] = result
        return results

    def _charge(self, result: LLMResult) -> None:
        """Count one call against the dollar ceiling and in the report."""
        report = self._report
        try:
            self._budget.charge(result.cost_usd)
        except BudgetExceeded as exc:
            report.budget_exceeded = True
            log.warning("cluster_budget_exceeded", spent=str(exc.spent), budget=str(exc.budget))
        report.cost_usd = self._budget.spent
        report.billed.add(result)
        stage = report.stages.setdefault(result.stage, StageCalls())
        stage.cost_usd += result.cost_usd
        if result.from_cache:
            report.from_cache += 1
            stage.from_cache += 1
        else:
            report.calls += 1
            stage.calls += 1

    def _read(
        self,
        pair: Pair,
        result: LLMResult,
        stage: StageRouting,
        *,
        cut: float | None = None,
        second: bool = False,
    ) -> Answer:
        """The answer of a call that decides alone: the one model, or the middle stage.

        A failed call, or an answer cut off or off the schema, is no answer (ADR-190,
        objection 4), counted at the step of the call.
        """
        value = read_arbiter(result.content, stage, STUDY_CUT if cut is None else cut)
        if result.ok and value is not None:
            return Answer(value)
        if second:
            self._report.second_failed += 1
        else:
            self._report.failed += 1
        self._failed(pair, result, stage)
        return Answer(None, error=result.error or "an answer off the schema")

    def _failed(self, pair: Pair, result: LLMResult, stage: StageRouting) -> None:
        first, _second = arbiter_items(pair, self._posts)
        log.warning(
            "cluster_arbiter_failed", stage=stage.stage, news_id=first.id, error=result.error
        )

    # ------------------------------------------------------------------------ dry run

    def _dry_answer(self, pair: Pair) -> Answer:
        """The answer the cache holds, or "no", marked new, for an answer it does not hold."""
        report = self._report
        values = self._values_of_run
        first = self._routing.stage(values.arbiter_stage)
        request = arbiter_request(pair, self._posts, first)
        content = stored_answer(self._routing, request, self._cache_root)
        if content is None:
            report.new_first += 1
            self._new_requests.setdefault(first.stage, []).append(request)
            return Answer(False, new=True)
        report.cached_first += 1
        if values.middle is None:
            value = read_arbiter(content, first, STUDY_CUT if values.cut is None else values.cut)
            return Answer(bool(value))
        probability = read_probability(content)
        said = None if probability is None else values.middle.answer(probability)
        if probability is not None:
            self._probabilities.append(probability)
        if said is not None:
            return Answer(said)
        middle = self._routing.stage(values.middle.stage)
        request = arbiter_request(pair, self._posts, middle)
        content = stored_answer(self._routing, request, self._cache_root)
        if content is None:
            report.new_second += 1
            self._new_requests.setdefault(middle.stage, []).append(request)
            return Answer(False, new=True)
        return Answer(bool(read_arbiter(content, middle)))

    async def _estimate(self) -> None:
        """Price the calls whose answer the cache does not hold, calling nothing.

        The cost of one call is the mean table cost of the paid calls of the stage in
        ``llm_calls``, when there are any: that number holds the thinking tokens of a stage
        that thinks. With no such call the prompts are priced from the table, with
        :data:`ARBITER_OUTPUT_TOKENS` for the answer. With two models the first answers the
        cache does not hold reach the middle at the share of the cached first answers in
        the middle. The story and merge questions the cache does not hold are priced the
        same way, from their own stage.
        """
        report = self._report
        values = self._values_of_run
        first = self._routing.stage(values.arbiter_stage)
        report.thinks = bool(first.reasoning)
        report.per_call_usd, report.measured_calls = await self._per_call(first)
        report.estimate_usd = report.per_call_usd * report.new_first
        story = self._story_stage
        if story is not None:
            report.story_thinks = bool(story.reasoning)
            report.story_per_call_usd, report.story_measured_calls = await self._per_call(story)
            report.story_estimate_usd = report.story_per_call_usd * report.story_new
            report.estimate_usd += report.story_estimate_usd
        if values.middle is None:
            return
        middle = self._routing.stage(values.middle.stage)
        report.second_thinks = bool(middle.reasoning)
        report.second_per_call_usd, report.second_measured_calls = await self._per_call(middle)
        report.share_answers = len(self._probabilities)
        if not self._probabilities and report.new_first:
            return
        report.share = (
            sum(values.middle.answer(found) is None for found in self._probabilities)
            / len(self._probabilities)
            if self._probabilities
            else 0.0
        )
        expected = Decimal(report.new_second) + Decimal(str(report.share)) * report.new_first
        report.second_estimate_usd = report.second_per_call_usd * expected
        report.estimate_usd += report.second_estimate_usd

    async def _per_call(self, stage: StageRouting) -> tuple[Decimal, int]:
        """The cost of one call of ``stage``, and the paid calls of ``llm_calls`` it rests
        on: 0 for the price table."""
        measured, mean = (
            await self._session.execute(
                select(func.count(), func.avg(LLMCall.cost_usd)).where(
                    LLMCall.stage == stage.stage,
                    LLMCall.from_cache.is_(False),
                    LLMCall.status == "ok",
                )
            )
        ).one()
        if measured:
            return Decimal(str(mean)), int(measured)
        requests = self._new_requests.get(stage.stage, [])
        total = Decimal(0)
        for request in requests:
            usage = LLMUsage(
                input_tokens=int((len(request.system) + len(request.user)) / CHARS_PER_TOKEN),
                output_tokens=ARBITER_OUTPUT_TOKENS,
            )
            total += self._routing.price(stage.model, usage)
        return (total / len(requests) if requests else Decimal(0)), 0


def _other(pair: Pair, item: ClusterItem) -> ClusterItem:
    return pair.b if pair.a.id == item.id else pair.a


def _closest(candidate: Candidate, *, asked: bool = False) -> tuple[float, str, int]:
    """The order of candidates: by the similarity of the partner, highest first, then by
    the partner's content hash and the event."""
    pair = candidate.asked if asked else candidate.pair
    assert pair is not None
    item = pair.a if pair.a.post_id in candidate.event.post_ids else pair.b
    return (-pair.similarity, item.content_sha256, candidate.event.id)


# ---------------------------------------------------------------- rates and rough values

#: The z of a 95% interval.
_Z95 = 1.959963984540054

#: The first band of the band table of the study.
BAND_TABLE_FROM = 0.45
#: Over this share of ``unsure`` labels in a round the work stops.
UNSURE_LIMIT = 0.20
#: The same rate the labels behind ``t_high`` must reach.
T_HIGH_RATE = 0.95
#: The same rate a band may have and still lie under ``t_low``.
T_LOW_RATE = 0.10
#: ``c_high`` is never above this.
C_HIGH_MAX = 0.90
#: The values the table for ``t_low`` has a line for.
T_LOW_VALUES = (0.50, 0.55, 0.60, 0.65, 0.70, 0.75)

#: Round 2: each stratum and its number of pairs.
ROUND2_QUOTAS: tuple[tuple[str, int], ...] = (("high", 60), ("low_upper", 20), ("low_lower", 20))

#: The seven candidates, in the order they are asked in (``arbiter-candidates.md``). The
#: two decision models come before the two Qwen3.8 stages, so a ceiling cannot cut them.
CANDIDATE_STAGES = (
    "arbiter_probe_qwen37",
    "arbiter_probe_deepseek41",
    "arbiter_probe_gemini38",
    "arbiter_probe_jev113",
    "arbiter_probe_msdecision1",
    "arbiter_probe_qwen38",
    "arbiter_probe_qwen38_thinking",
)
#: Its weights change under one name, which ADR-033 cannot pin (ADR-179).
NEVER_PROPOSED = {"arbiter_probe_msdecision1": "its weights change under one name (ADR-179)"}
#: The stage that asks a decision candidate "the same story?" (ADR-181).
STORY_STAGES = {
    "arbiter_probe_jev113": "story_probe_jev113",
    "arbiter_probe_msdecision1": "story_probe_msdecision1",
}
#: A candidate with a larger share of failed calls is not measured.
NOT_MEASURED_SHARE = 0.10
#: The cuts of the table of cuts and of the story table (ADR-180, ADR-181).
CUTS = (0.5, 0.6, 0.7, 0.8, 0.9)
#: The middle zones of the table of the two-model mode (ADR-180).
MIDDLE_ZONES = ((0.3, 0.7), (0.2, 0.8), (0.1, 0.9))


def wilson(successes: int, total: int) -> tuple[float, float]:
    """The 95% Wilson interval of a rate. With 57 of 60 it is 0.86 to 0.98."""
    if total <= 0:
        return (0.0, 1.0)
    rate = successes / total
    spread = _Z95 * _Z95 / total
    centre = (rate + spread / 2) / (1 + spread)
    half = _Z95 * ((rate * (1 - rate) / total + spread / (4 * total)) ** 0.5) / (1 + spread)
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(slots=True)
class Tally:
    """The labels of a set of pairs, by label."""

    same: int = 0
    story: int = 0
    different: int = 0
    unsure: int = 0

    def add(self, label: str) -> None:
        setattr(self, label, getattr(self, label) + 1)

    @property
    def labelled(self) -> int:
        return self.same + self.story + self.different + self.unsure

    @property
    def judged(self) -> int:
        """The labels other than ``unsure``: what a same rate is counted over."""
        return self.same + self.story + self.different

    @property
    def rate(self) -> float | None:
        return self.same / self.judged if self.judged else None

    def shown(self) -> str:
        """A rate is never printed alone: ``57 of 60, 0.95 (0.86 to 0.98)``."""
        if not self.judged:
            return "no label"
        low, high = wilson(self.same, self.judged)
        rate = self.same / self.judged
        return f"{self.same} of {self.judged}, {rate:.2f} ({low:.2f} to {high:.2f})"


def tally(labels: Iterable[str]) -> Tally:
    counted = Tally()
    for label in labels:
        counted.add(label)
    return counted


@dataclass(frozen=True, slots=True)
class Judged:
    """A label of the gold file with the pair the schema has for it now."""

    pair: Pair
    label: str
    round: int
    stratum: str


def judged_pairs(gold: Iterable[Mapping[str, Any]], space: Space) -> tuple[list[Judged], int]:
    """The labels as one schema sees them, and how many were left out.

    A label whose item is not in the schema is counted and left out. The similarity,
    the gap and the signal of a pair come from the schema, never from the line.
    """
    places: dict[str, int] = {}
    for place, item in enumerate(space.items):
        places.setdefault(item.content_sha256, place)
    found: list[Judged] = []
    gone = 0
    for key, line in last_answers(gold).items():
        first, second = places.get(key[0]), places.get(key[1])
        if first is None or second is None or first == second:
            gone += 1
            continue
        spot = (first, second) if first < second else (second, first)
        found.append(
            Judged(
                pair=space.pair(spot),
                label=str(line["label"]),
                round=int(line.get("round", 0)),
                stratum=str(line.get("stratum", "")),
            )
        )
    return found, gone


@dataclass(frozen=True, slots=True)
class RoughValues:
    """The two rough values round 1 gives, which say where round 2 is drawn."""

    c_high: float
    c_low: float
    #: True when ``band_0.90`` or ``band_0.95`` failed: 0.90 is then the limit, not a finding.
    high_at_limit: bool


def round1_bands(judged: Iterable[Judged]) -> dict[float, Tally]:
    """The labels of the band strata of round 1, by the lower edge of the stratum."""
    bands: dict[float, Tally] = {}
    for entry in judged:
        if entry.round == 1 and entry.stratum.startswith("band_"):
            bands.setdefault(float(entry.stratum.removeprefix("band_")), Tally()).add(entry.label)
    return bands


def rough_values(bands: Mapping[float, Tally], floor: float) -> RoughValues:
    """``c_high`` and ``c_low`` from the band strata of round 1.

    A label ``unsure`` is left out of both, and a band with no other label fails both
    rules.

    - ``c_high``: the lower edge of the lowest band such that this band and every band
      above it has at most one label that is not ``same``. Never above 0.90.
    - ``c_low``: the upper edge of the highest band such that this band and every band
      under it has at most one label ``same``. With no such band it is ``floor``. Never
      above ``c_high`` - 0.10.
    """
    edges = [round(floor + BAND_WIDTH * step, 2) for step in range(40)]
    edges = [edge for edge in edges if edge < 1.0]

    def passes(edge: float, *, high: bool) -> bool:
        band = bands.get(edge)
        if band is None or not band.judged:
            return False
        return (band.judged - band.same if high else band.same) <= 1

    found: float | None = None
    for edge in reversed(edges):
        if not passes(edge, high=True):
            break
        found = edge
    at_limit = found is None or found > C_HIGH_MAX
    c_high = C_HIGH_MAX if found is None or found > C_HIGH_MAX else found

    c_low = floor
    for edge in edges:
        if not passes(edge, high=False):
            break
        c_low = round(edge + BAND_WIDTH, 2)
    return RoughValues(
        c_high=c_high, c_low=min(c_low, round(c_high - 0.10, 2)), high_at_limit=at_limit
    )


def round2_stratum(pair: Pair, rough: RoughValues, settings: ClusteringConfig) -> str | None:
    """The stratum of round 2 that takes a pair, or none.

    ``high`` holds close pairs only, from ``c_high`` to ``c_high`` + 0.10, and with
    ``c_high`` at 0.90 it ends at 1.00. The two ``low`` strata hold pairs of two channels
    with no link signal, and may reach under the floor of round 1.
    """
    similarity = pair.similarity
    top = round(rough.c_high + 0.10, 2)
    if is_close(pair, settings) and similarity >= rough.c_high and (similarity < top or top >= 1):
        return "high"
    if pair.one_channel or pair.signal.link is not None:
        return None
    middle, bottom = round(rough.c_low - 0.05, 2), round(rough.c_low - 0.10, 2)
    if middle <= similarity < rough.c_low:
        return "low_upper"
    if bottom <= similarity < middle:
        return "low_lower"
    return None


def draw_round2(
    pairs: Iterable[Pair],
    rough: RoughValues,
    settings: ClusteringConfig,
    labelled: Iterable[PairKey] = (),
) -> list[Drawn]:
    """The sample of round 2. A pair that carries a label already is left out."""
    taken_before = set(labelled)
    strata: dict[str, list[Pair]] = {name: [] for name, _quota in ROUND2_QUOTAS}
    for pair in pairs:
        stratum = round2_stratum(pair, rough, settings)
        if stratum is not None and pair.key not in taken_before:
            strata[stratum].append(pair)
    name = round_name(2)
    return [
        Drawn(
            stratum=stratum,
            quota=quota,
            exist=len(strata[stratum]),
            taken=tuple(
                sorted(strata[stratum], key=lambda pair: sample_order(name, pair.key))[:quota]
            ),
        )
        for stratum, quota in ROUND2_QUOTAS
    ]


class SampleRefused(RuntimeError):
    """A sample of round 2 that cannot be drawn yet. The message is the line to print."""


def round1_refusal(
    samples: Sequence[Mapping[str, Any]], gold: Iterable[Mapping[str, Any]]
) -> str | None:
    """Why round 2 cannot be drawn yet, or nothing.

    ``samples`` are the lines of the sample file of round 1. Round 2 waits for a label on
    every pair of it, and stops when more than 20% of those labels are ``unsure``.
    """
    if not samples:
        return "round 1 has no sample yet: run `cluster sample --round 1` first"
    answers = last_answers(gold)
    labels = [str(answers[key]["label"]) for key in map(pair_key, samples) if key in answers]
    left = len(samples) - len(labels)
    if left:
        return f"{left} pair(s) of round 1 have no label yet: run `cluster label` first"
    unsure = labels.count("unsure")
    if unsure > UNSURE_LIMIT * len(labels):
        return (
            f"{unsure} of the {len(labels)} labels of round 1 are unsure "
            f"({unsure / len(labels):.1%}), and the limit is {UNSURE_LIMIT:.0%}"
        )
    return None


async def sample_round2(
    session: AsyncSession, settings: ClusteringConfig, label: str, *, root: Path | None = None
) -> SampleReport:
    """Draw the sample of round 2 from the schema and the labels of round 1.

    Raises :class:`SampleExists` when the file is there, and :class:`SampleRefused` when
    round 1 is not labelled yet or has too many ``unsure``. Nothing is written then.
    """
    path = sample_path(2, root)
    if path.exists():
        raise SampleExists(path)
    first = sample_path(1, root)
    samples = _read_lines(first, labelled=False) if first.exists() else []
    gold = read_gold(gold_path(root))
    refusal = round1_refusal(samples, gold)
    if refusal is not None:
        raise SampleRefused(refusal)

    corpus = await read_corpus(session, label)
    space = Space.of(corpus, settings)
    judged, gone = judged_pairs(gold, space)
    rough = rough_values(round1_bands(judged), settings.sample_floor)
    drawn = draw_round2(
        space.pairs(settings, floor=round(rough.c_low - 0.10, 2)),
        rough,
        settings,
        last_answers(gold),
    )
    post_items = items_by_post(corpus.items)
    lines = [
        sample_line(
            pair,
            corpus.posts,
            round_number=2,
            stratum=stratum.stratum,
            embedding_model=label,
            post_items=post_items,
        )
        for stratum in drawn
        for pair in stratum.taken
    ]
    if lines:
        write_sample(path, lines)
    return SampleReport(
        label=label,
        items=len(corpus.items),
        without_vector=corpus.without_vector,
        drawn=tuple(drawn),
        path=path,
        written=bool(lines),
        rough=rough,
        gone=gone,
    )


# --------------------------------------------------------------------------- round 3

#: Round 3 (ADR-194, ``stories-and-events.md``, "The labels of round 3"): pairs of two
#: channels from 0.40 up to 0.70 with no label, and the pairs labelled ``different`` again.
ROUND3_FROM = 0.40
ROUND3_UNDER = 0.70
ROUND3_QUOTA = 100
ROUND3_BAND = "story_band"
ROUND3_AGAIN = "different_again"


def draw_round3(
    pairs: Iterable[Pair], labelled: Iterable[PairKey], different: Sequence[Pair]
) -> list[Drawn]:
    """The sample of round 3: one stratum by the sha256 order of the round, as rounds 1
    and 2, and every pair labelled ``different`` before, in the same order.

    A pair with a label of any round is not drawn into the first stratum.
    """
    taken_before = set(labelled)
    band = [
        pair
        for pair in pairs
        if not pair.one_channel
        and ROUND3_FROM <= pair.similarity < ROUND3_UNDER
        and pair.key not in taken_before
    ]
    name = round_name(STORY_ROUND)

    def ordered(found: Iterable[Pair]) -> list[Pair]:
        return sorted(found, key=lambda pair: sample_order(name, pair.key))

    return [
        Drawn(ROUND3_BAND, ROUND3_QUOTA, len(band), tuple(ordered(band)[:ROUND3_QUOTA])),
        Drawn(ROUND3_AGAIN, len(different), len(different), tuple(ordered(different))),
    ]


async def sample_round3(
    session: AsyncSession, settings: ClusteringConfig, label: str, *, root: Path | None = None
) -> SampleReport:
    """Draw the sample of round 3 from the schema and the gold file, and write its file.

    Raises :class:`SampleExists` before the database is read when the file is there. The
    pairs labelled ``different`` are the last answers of rounds 1 and 2; a label whose item
    is not in the schema is counted and left out.
    """
    path = sample_path(STORY_ROUND, root)
    if path.exists():
        raise SampleExists(path)
    gold = read_gold(gold_path(root))
    corpus = await read_corpus(session, label)
    space = Space.of(corpus, settings)
    judged, gone = judged_pairs(gold, space)
    drawn = draw_round3(
        space.pairs(settings, floor=ROUND3_FROM),
        {pair_key(line) for line in gold},
        [entry.pair for entry in judged if entry.label == "different"],
    )
    post_items = items_by_post(corpus.items)
    lines = [
        sample_line(
            pair,
            corpus.posts,
            round_number=STORY_ROUND,
            stratum=stratum.stratum,
            embedding_model=label,
            post_items=post_items,
        )
        for stratum in drawn
        for pair in stratum.taken
    ]
    if lines:
        write_sample(path, lines)
    return SampleReport(
        label=label,
        items=len(corpus.items),
        without_vector=corpus.without_vector,
        drawn=tuple(drawn),
        path=path,
        written=bool(lines),
        gone=gone,
    )


# --------------------------------------------------------------------------- round 4

#: Round 4 (ADR-202, ``second-snapshot.md``, "Round 4 of labels"): pairs of two channels
#: from 0.40 up to 0.70 with no label, whose two items are in two different events, drawn
#: per band of 0.05 up to its quota.
ROUND4_FROM = 0.40
ROUND4_UNDER = 0.70
ROUND4_QUOTAS = {0.40: 10, 0.45: 10, 0.50: 45, 0.55: 45, 0.60: 45, 0.65: 45}


def draw_round4(
    pairs: Iterable[Pair],
    labelled: Iterable[PairKey],
    event_of: Mapping[int, int],
    max_gap: timedelta,
) -> list[Drawn]:
    """The sample of round 4: one stratum per band, each in the sha256 order of the round.

    A pair is drawn when its two posts are of two channels at most ``max_gap`` apart, it
    has no label of any round, and ``event_of`` puts its two items in two different
    events. An item with no event is in no pair. A band with fewer pairs than its quota
    gives what it has, and no other band takes its place.
    """
    taken_before = set(labelled)
    bands: dict[float, list[Pair]] = {edge: [] for edge in ROUND4_QUOTAS}
    for pair in pairs:
        if (
            pair.one_channel
            or pair.gap > max_gap
            or not ROUND4_FROM <= pair.similarity < ROUND4_UNDER
            or pair.key in taken_before
        ):
            continue
        first, second = event_of.get(pair.a.id), event_of.get(pair.b.id)
        if first is None or second is None or first == second:
            continue
        bands[band_of(pair.similarity)].append(pair)
    name = round_name(ROUND4)
    drawn = []
    for edge, quota in ROUND4_QUOTAS.items():
        ordered = sorted(bands[edge], key=lambda pair: sample_order(name, pair.key))
        drawn.append(Drawn(band_name(edge), quota, len(ordered), tuple(ordered[:quota])))
    return drawn


async def read_events(session: AsyncSession) -> dict[int, int]:
    """The event of each item that has one, by item id."""
    rows = await session.execute(select(ClusterNews.news_id, ClusterNews.cluster_id))
    return dict(rows.tuples().all())


async def sample_round4(
    session: AsyncSession, settings: ClusteringConfig, label: str, *, root: Path | None = None
) -> SampleReport:
    """Draw the sample of round 4 from the schema, its events and the gold file.

    Raises :class:`SampleExists` before the database is read when the file is there.
    """
    path = sample_path(ROUND4, root)
    if path.exists():
        raise SampleExists(path)
    gold = read_gold(gold_path(root))
    corpus = await read_corpus(session, label)
    space = Space.of(corpus, settings)
    drawn = draw_round4(
        space.pairs(settings, floor=ROUND4_FROM),
        {pair_key(line) for line in gold},
        await read_events(session),
        settings.max_gap,
    )
    post_items = items_by_post(corpus.items)
    lines = [
        sample_line(
            pair,
            corpus.posts,
            round_number=ROUND4,
            stratum=stratum.stratum,
            embedding_model=label,
            post_items=post_items,
        )
        for stratum in drawn
        for pair in stratum.taken
    ]
    if lines:
        write_sample(path, lines)
    return SampleReport(
        label=label,
        items=len(corpus.items),
        without_vector=corpus.without_vector,
        drawn=tuple(drawn),
        path=path,
        written=bool(lines),
    )


# --------------------------------------------------------------------------- the study


@dataclass(frozen=True, slots=True)
class StudyLine:
    """One line of a table of the study: a set of pairs, and the labels in it."""

    name: str
    #: The pairs of the schema in the set.
    exist: int
    labels: Tally
    #: The lower edge, for a line that is a band.
    edge: float | None = None


def in_band_table(pair: Pair) -> bool:
    """A pair the band table counts: two channels, and under 0.70 no link signal.

    The same sets as the sample of round 1, so a band says the same thing in both.
    """
    return not pair.one_channel and (
        pair.similarity >= LINK_STRATUM_UNDER or pair.signal.link is None
    )


def _lines(
    names: Sequence[tuple[str, float | None]],
    pairs: Iterable[Pair],
    judged: Iterable[Judged],
    of: Callable[[Pair], str | None],
) -> list[StudyLine]:
    exist = dict.fromkeys((name for name, _edge in names), 0)
    labels = {name: Tally() for name, _edge in names}
    for pair in pairs:
        name = of(pair)
        if name in exist:
            exist[name] += 1
    for entry in judged:
        name = of(entry.pair)
        if name in labels:
            labels[name].add(entry.label)
    return [StudyLine(name, exist[name], labels[name], edge) for name, edge in names]


def band_lines(pairs: Sequence[Pair], judged: Sequence[Judged]) -> list[StudyLine]:
    """One line per band from 0.45 to 1.00, for pairs of two channels."""
    edges = [edge for edge in BAND_EDGES if edge >= BAND_TABLE_FROM]

    def of(pair: Pair) -> str | None:
        if not in_band_table(pair) or pair.similarity < BAND_TABLE_FROM:
            return None
        return band_name(band_of(pair.similarity))

    return _lines([(band_name(edge), edge) for edge in edges], pairs, judged, of)


GAP_NAMES = ("up to 24 hours", "24 to 72 hours", "over 72 hours")


def gap_lines(pairs: Sequence[Pair], judged: Sequence[Judged]) -> list[StudyLine]:
    """The pairs of the band table once more, by the gap between the two posts."""

    def of(pair: Pair) -> str | None:
        if not in_band_table(pair) or pair.similarity < BAND_TABLE_FROM:
            return None
        if pair.gap <= timedelta(hours=24):
            return GAP_NAMES[0]
        return GAP_NAMES[1] if pair.gap <= timedelta(hours=72) else GAP_NAMES[2]

    return _lines([(name, None) for name in GAP_NAMES], pairs, judged, of)


def stratum_lines(pairs: Sequence[Pair], judged: Sequence[Judged]) -> list[StudyLine]:
    """The strata ``link`` and ``same_channel``, as round 1 defines them."""

    def of(pair: Pair) -> str | None:
        if pair.one_channel:
            return "same_channel" if pair.similarity >= SAME_CHANNEL_FROM else None
        linked = pair.signal.link is not None and pair.similarity < LINK_STRATUM_UNDER
        return "link" if linked else None

    return _lines([("link", None), ("same_channel", None)], pairs, judged, of)


@dataclass(frozen=True, slots=True)
class HighProposal:
    """The proposal for ``t_high``, with the labels behind it."""

    #: Nothing when no set of ``high`` labels reaches the rate: a stop rule then fires.
    value: float | None
    #: The labels the proposal rests on. With no proposal: every ``high`` label.
    behind: Tally
    #: Every label of the stratum ``high``, and those at ``c_high`` + 0.05 or more.
    every: Tally
    upper: Tally


def propose_t_high(judged: Iterable[Judged], c_high: float) -> HighProposal:
    """The proposal for ``t_high``, from the labels of the stratum ``high`` only.

    They are fresh: round 1 chose where they were drawn, and no label of round 1 is
    counted in. When the same rate of all of them is 0.95 or more, the proposal is
    ``c_high``. If not, and the rate of those at ``c_high`` + 0.05 or more is 0.95 or
    more, it is ``c_high`` + 0.05. If not, there is none.
    """
    high = [entry for entry in judged if entry.stratum == "high"]
    step = round(c_high + 0.05, 2)
    every = tally(entry.label for entry in high)
    upper = tally(entry.label for entry in high if entry.pair.similarity >= step)
    if every.rate is not None and every.rate >= T_HIGH_RATE:
        return HighProposal(c_high, every, every, upper)
    if upper.rate is not None and upper.rate >= T_HIGH_RATE:
        return HighProposal(step, upper, every, upper)
    return HighProposal(None, every, every, upper)


def propose_t_low(bands: Sequence[StudyLine]) -> tuple[float | None, bool]:
    """The proposal for ``t_low``, and whether it is the fallback.

    The upper edge of the highest band such that this band, and every labelled band
    under it, has a same rate of 0.10 or less. A band with no label is passed over. With
    no such band the proposal is the lower edge of the lowest labelled band, and the
    second value is true: real pairs exist at the bottom of what was labelled. With no
    labelled band at all there is no proposal.
    """
    labelled = [line for line in bands if line.labels.judged and line.edge is not None]
    if not labelled:
        return None, False
    value: float | None = None
    for line in labelled:
        rate, edge = line.labels.rate, line.edge
        if rate is None or edge is None or rate > T_LOW_RATE:
            break
        value = round(edge + BAND_WIDTH, 2)
    if value is None:
        return labelled[0].edge, True
    return value, False


@dataclass(slots=True)
class SetScore:
    """What a candidate did on one set of labelled pairs. Counts, never rates."""

    #: Its "yes" answers, and the wrong merges among them by the label of the pair.
    yes: int = 0
    wrong_story: int = 0
    wrong_different: int = 0
    #: The pairs labelled ``same`` it answered, and how many of them it said "yes" to.
    same: int = 0
    found: int = 0

    @property
    def wrong(self) -> int:
        return self.wrong_story + self.wrong_different


SET_ALL, SET_UNDER, SET_LINK = "all labelled pairs", "under the proposed t_high", "stratum link"


def score_answers(
    judged: Iterable[Judged], answers: Mapping[PairKey, bool | None], t_high: float
) -> dict[str, SetScore]:
    """The counts of one candidate on the three sets of the design.

    A pair with no answer, and a pair labelled ``unsure``, is left out of every count.
    """
    scores = {name: SetScore() for name in (SET_ALL, SET_UNDER, SET_LINK)}
    for entry in judged:
        answer = answers.get(entry.pair.key)
        if answer is None or entry.label == "unsure":
            continue
        sets = [SET_ALL]
        if entry.pair.similarity < t_high:
            sets.append(SET_UNDER)
        if entry.stratum == "link":
            sets.append(SET_LINK)
        for name in sets:
            score = scores[name]
            score.yes += answer
            score.same += entry.label == "same"
            score.found += answer and entry.label == "same"
            score.wrong_story += answer and entry.label == "story"
            score.wrong_different += answer and entry.label == "different"
    return scores


def set_totals(judged: Iterable[Judged], t_high: float) -> dict[str, Tally]:
    """The labelled pairs of each set by label, so a count can be read against its total.

    A pair labelled ``unsure`` is asked of no candidate and is left out.
    """
    totals = {name: Tally() for name in (SET_ALL, SET_UNDER, SET_LINK)}
    for entry in judged:
        if entry.label == "unsure":
            continue
        totals[SET_ALL].add(entry.label)
        if entry.pair.similarity < t_high:
            totals[SET_UNDER].add(entry.label)
        if entry.stratum == "link":
            totals[SET_LINK].add(entry.label)
    return totals


@dataclass(slots=True)
class CandidateScore:
    """One candidate of the study.

    Every count, the sets and the billed cost of a call are those of the first question.
    A decision candidate also keeps its probabilities: those of the first question, of
    the second pass and of the story question.
    """

    stage: str
    model: str
    #: The pairs it was to answer, and those that got no answer.
    pairs: int = 0
    failed: int = 0
    not_asked: int = 0
    #: Calls that reached the model, and answers that came from the cache.
    calls: int = 0
    from_cache: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    billed_usd: Decimal = field(default_factory=lambda: Decimal(0))
    sets: dict[str, SetScore] = field(default_factory=dict)
    #: The models that answered, each with the number of its answers, and the answers
    #: that name none (ADR-177). A failed call is in neither.
    answered: dict[str, int] = field(default_factory=dict)
    unnamed: int = 0
    api: str = CHAT
    #: Why it is never the proposal, or nothing.
    never_proposed: str | None = None
    #: The mean bill of the paid rows of its stage in ``llm_calls``, for a candidate with
    #: no paid call in this run. Nothing when there is no such row.
    logged_per_call: Decimal | None = None
    #: The answer of the first question per pair, "yes" at the cut 0.5 for a decision
    #: candidate. A failed call is a pair with nothing.
    answers: dict[PairKey, bool | None] = field(default_factory=dict)
    probabilities: dict[PairKey, float] = field(default_factory=dict)
    #: The second pass of the same question, and its failed and unasked pairs.
    second: dict[PairKey, float] = field(default_factory=dict)
    second_failed: int = 0
    second_not_asked: int = 0
    #: The story question, and its failed and unasked pairs.
    story: dict[PairKey, float] = field(default_factory=dict)
    story_failed: int = 0
    story_not_asked: int = 0

    @property
    def models_shown(self) -> str:
        """``model-a (130), model-b (87); 2 answers name none``: the largest count first."""
        names = sorted(self.answered.items(), key=lambda found: (-found[1], found[0]))
        shown = ", ".join(f"{name} ({count})" for name, count in names) or "none named"
        if self.unnamed:
            noun = "answer names" if self.unnamed == 1 else "answers name"
            shown += f"; {self.unnamed} {noun} none"
        return shown

    @property
    def measured(self) -> bool:
        """False when the ceiling stopped it, or when over 10% of its calls failed."""
        asked = self.pairs - self.not_asked
        return not self.not_asked and self.failed <= NOT_MEASURED_SHARE * asked

    @property
    def billed_per_call(self) -> Decimal | None:
        """The cost of one call as billed: the paid calls of this run for the first
        question, else the mean bill of its stage in ``llm_calls``, else not known."""
        return self.billed_usd / self.calls if self.calls else self.logged_per_call

    @property
    def found_half(self) -> bool:
        """It found at least half of the pairs labelled ``same`` under the proposed ``t_high``."""
        under = self.sets[SET_UNDER]
        return 2 * under.found >= under.same


def propose_candidate(candidates: Sequence[CandidateScore]) -> str | None:
    """The proposal among the candidates, or nothing.

    Among those that are measured, may be proposed, and found at least half of the pairs
    labelled ``same`` under the proposed ``t_high``: the one with the fewest wrong merges
    there, as a count. On a tie the one that found more, then the one with the lower
    billed cost of a call; a cost that is not known counts as the dearest.
    """
    able = [
        candidate
        for candidate in candidates
        if candidate.never_proposed is None and candidate.measured and candidate.found_half
    ]
    if not able:
        return None

    def order(candidate: CandidateScore) -> tuple[int, int, bool, Decimal]:
        per_call = candidate.billed_per_call
        return (
            candidate.sets[SET_UNDER].wrong,
            -candidate.sets[SET_UNDER].found,
            per_call is None,
            per_call or Decimal(0),
        )

    return min(able, key=order).stage


@dataclass(frozen=True, slots=True)
class Stability:
    """The second answer of a decision candidate against its first (ADR-180)."""

    #: The pairs with two answers, and how many of them change side at the cut 0.5.
    pairs: int
    changed: int
    #: The largest and the mean difference between the two probabilities.
    largest: float
    mean: float


def stability(first: Mapping[PairKey, float], second: Mapping[PairKey, float]) -> Stability:
    """The line of stability. A pair that lacks one of its two answers is left out."""
    both = [(first[key], second[key]) for key in first if key in second]
    differences = [abs(one - two) for one, two in both]
    return Stability(
        pairs=len(both),
        changed=sum((one >= STUDY_CUT) != (two >= STUDY_CUT) for one, two in both),
        largest=max(differences, default=0.0),
        mean=sum(differences) / len(differences) if differences else 0.0,
    )


@dataclass(frozen=True, slots=True)
class CutLine:
    """A decision candidate at one cut, on two sets. For information: no best cut."""

    cut: float
    under: SetScore
    every: SetScore


def cut_lines(
    judged: Iterable[Judged], probabilities: Mapping[PairKey, float], t_high: float
) -> list[CutLine]:
    """One line per cut from 0.5 to 0.9. A pair with no probability is left out."""
    entries = list(judged)
    lines: list[CutLine] = []
    for cut in CUTS:
        answers = {key: probability >= cut for key, probability in probabilities.items()}
        scores = score_answers(entries, answers, t_high)
        lines.append(CutLine(cut, scores[SET_UNDER], scores[SET_ALL]))
    return lines


@dataclass(frozen=True, slots=True)
class MixLine:
    """The two-model mode at one middle zone. For information: the mix is never proposed."""

    low: float
    high: float
    #: The labelled pairs whose probability is in the middle.
    middle: int
    #: Pairs with a failed decision call, or in the middle with a failed chat call.
    left_out: int
    under: SetScore
    every: SetScore
    #: The rough cost of a build, or nothing when a number behind it is not known.
    rough_usd: Decimal | None


def mix_answers(
    judged: Iterable[Judged],
    probabilities: Mapping[PairKey, float],
    chat: Mapping[PairKey, bool | None],
    low: float,
    high: float,
) -> tuple[dict[PairKey, bool | None], int, int]:
    """The answers of the mix, the labelled pairs in the middle, and those left out.

    "Yes" at the high number or over it, "no" at the low number or under it, and the
    answer of the chat model in between.
    """
    answers: dict[PairKey, bool | None] = {}
    middle = left_out = 0
    for entry in judged:
        if entry.label == "unsure":
            continue
        key = entry.pair.key
        probability = probabilities.get(key)
        if probability is None:
            left_out += 1
            continue
        if probability >= high:
            answers[key] = True
        elif probability <= low:
            answers[key] = False
        else:
            middle += 1
            answers[key] = chat.get(key)
            left_out += answers[key] is None
    return answers, middle, left_out


def middle_share(
    judged: Iterable[Judged],
    probabilities: Mapping[PairKey, float],
    low: float,
    high: float,
    t_low: float,
    t_high: float,
) -> float | None:
    """The share in the middle of the labelled pairs from ``t_low`` up to ``t_high``.

    Counted on the pairs with a probability. Nothing when there is no such pair.
    """
    inside = [
        probabilities[entry.pair.key]
        for entry in judged
        if entry.label != "unsure"
        and t_low <= entry.pair.similarity < t_high
        and entry.pair.key in probabilities
    ]
    if not inside:
        return None
    return sum(low < probability < high for probability in inside) / len(inside)


def mix_lines(
    judged: Sequence[Judged],
    decision: CandidateScore,
    chat: CandidateScore,
    t_high: float,
    t_low: float | None,
    to_arbiter: int | None,
) -> list[MixLine]:
    """One line per middle zone, with the rough cost of a build.

    The rough cost is the pairs a build sends to the arbiter at the proposed values
    times the billed cost of a decision call, plus that number times the share in the
    middle times the billed cost of a chat call. No call is made for this table.
    """
    lines: list[MixLine] = []
    for low, high in MIDDLE_ZONES:
        answers, middle, left_out = mix_answers(
            judged, decision.probabilities, chat.answers, low, high
        )
        scores = score_answers(judged, answers, t_high)
        share = (
            None
            if t_low is None
            else middle_share(judged, decision.probabilities, low, high, t_low, t_high)
        )
        per_decision, per_chat = decision.billed_per_call, chat.billed_per_call
        rough: Decimal | None = None
        if None not in (share, per_decision, per_chat, to_arbiter):
            assert share is not None and per_decision is not None and per_chat is not None
            assert to_arbiter is not None
            rough = to_arbiter * per_decision + to_arbiter * Decimal(str(share)) * per_chat
        lines.append(
            MixLine(low, high, middle, left_out, scores[SET_UNDER], scores[SET_ALL], rough)
        )
    return lines


@dataclass(frozen=True, slots=True)
class StoryLine:
    """The question "the same story?" at one cut, on all labelled pairs (ADR-181).

    A "yes" is right on ``same`` and ``story``, and wrong on ``different``.
    """

    cut: float
    yes: int
    #: The wrong "yes" answers among the pairs labelled ``different``, and their number.
    wrong: int
    different: int
    #: The pairs labelled ``story`` and ``same`` it said "yes" to, and their numbers.
    found_story: int
    story: int
    found_same: int
    same: int
    failed: int


def story_lines(
    judged: Iterable[Judged], probabilities: Mapping[PairKey, float], failed: int
) -> list[StoryLine]:
    """One line per cut from 0.5 to 0.9. A pair with no answer is left out."""
    answered = [
        (entry.label, probabilities[entry.pair.key])
        for entry in judged
        if entry.label != "unsure" and entry.pair.key in probabilities
    ]
    totals = tally(label for label, _probability in answered)
    lines: list[StoryLine] = []
    for cut in CUTS:
        said = [label for label, probability in answered if probability >= cut]
        lines.append(
            StoryLine(
                cut=cut,
                yes=len(said),
                wrong=said.count("different"),
                different=totals.different,
                found_story=said.count("story"),
                story=totals.story,
                found_same=said.count("same"),
                same=totals.same,
                failed=failed,
            )
        )
    return lines


@dataclass(frozen=True, slots=True)
class LowLine:
    """One line of the table for ``t_low``."""

    value: float
    #: The band just under the value.
    band: StudyLine | None
    #: The pairs the table of the build sends to the arbiter with this value.
    to_arbiter: int


@dataclass(slots=True)
class StudyReport:
    """What ``cluster study`` found. It writes no cluster and changes no setting."""

    label: str
    labels: int = 0
    gone: int = 0
    #: The labels of each round.
    rounds: dict[int, Tally] = field(default_factory=dict)
    bands: list[StudyLine] = field(default_factory=list)
    gaps: list[StudyLine] = field(default_factory=list)
    strata: list[StudyLine] = field(default_factory=list)
    rough: RoughValues | None = None
    #: Everything below is empty after round 1 alone: the report ends with the two values.
    high: HighProposal | None = None
    #: Close pairs of both rounds in the range the proposal rests on, for information.
    high_both_rounds: Tally = field(default_factory=Tally)
    #: The bands from the proposal up, counted on close pairs of both rounds.
    high_bands: list[StudyLine] = field(default_factory=list)
    low: list[LowLine] = field(default_factory=list)
    t_low: float | None = None
    t_low_is_fallback: bool = False
    candidates: list[CandidateScore] = field(default_factory=list)
    candidate: str | None = None
    #: The labelled pairs of each set of the candidate tables, by label.
    totals: dict[str, Tally] = field(default_factory=dict)
    #: The pairs a build sends to the arbiter at the two proposed values.
    to_arbiter: int | None = None
    #: The tables of the decision candidates that are measured, by stage (ADR-180,
    #: ADR-181). The second model of the mix is the proposal among the chat candidates.
    stability: dict[str, Stability] = field(default_factory=dict)
    cuts: dict[str, list[CutLine]] = field(default_factory=dict)
    second_model: str | None = None
    mixes: dict[str, list[MixLine]] = field(default_factory=dict)
    stories: dict[str, list[StoryLine]] = field(default_factory=dict)
    #: Each stop rule that was checked, and whether it fired.
    rules: list[tuple[str, bool]] = field(default_factory=list)
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False

    @property
    def ok(self) -> bool:
        """False when a stop rule fired: stop and report, do not tune."""
        return not any(fired for _rule, fired in self.rules)


RULE_UNSURE = "at most 20% of the labels of a round are unsure"
RULE_T_HIGH = "there is a proposal for t_high"
RULE_FOUND_HALF = "a candidate found half of the pairs labelled same under the proposed t_high"
RULE_MEASURED = "a candidate is measured"


class Study:
    """Runs one study: read the labels and the schema, compute, and ask when told to.

    With ``arbiters`` each candidate answers every labelled pair that is not ``unsure``,
    once, with the prompt of the build. Each decision candidate that is measured then
    answers the same question once more, and the question "the same story?" (ADR-180,
    ADR-181). The calls go through the provider the command wraps in the cache, get an
    ``llm_calls`` row each, and count against one dollar ceiling, which cuts the work from
    its end. No candidate is asked when a stop rule has fired before: there is then no
    ``t_high`` to compare them under.
    """

    def __init__(
        self,
        session: AsyncSession,
        provider: LLMProvider | None,
        config: ClusteringConfig,
        embedder_label: str,
        *,
        routing: Routing | None = None,
        arbiters: bool = False,
        max_usd: Decimal | None = None,
        gold_file: Path | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config
        self._label = embedder_label
        self._routing = routing or Routing.load()
        self._arbiters = arbiters
        self._budget = CostBudget.from_routing(self._routing, max_usd)
        self._gold_file = gold_file
        self._concurrency = max(1, concurrency)

    async def run(self) -> StudyReport:
        gold = read_gold(self._gold_file or gold_path())
        corpus = await read_corpus(self._session, self._label)
        space = Space.of(corpus, self._config)
        judged, gone = judged_pairs(gold, space)
        pairs = space.pairs(self._config, floor=BAND_TABLE_FROM)

        report = StudyReport(label=self._label, labels=len(judged), gone=gone)
        for entry in judged:
            report.rounds.setdefault(entry.round, Tally()).add(entry.label)
        report.bands = band_lines(pairs, judged)
        report.gaps = gap_lines(pairs, judged)
        report.strata = stratum_lines(pairs, judged)
        report.rough = rough_values(round1_bands(judged), self._config.sample_floor)
        too_unsure = any(
            found.unsure > UNSURE_LIMIT * found.labelled for found in report.rounds.values()
        )
        report.rules.append((RULE_UNSURE, too_unsure))
        if not any(entry.stratum == "high" for entry in judged):
            # After round 1 alone the report ends here, with the two rough values.
            return report

        report.high = propose_t_high(judged, report.rough.c_high)
        report.rules.append((RULE_T_HIGH, report.high.value is None))
        report.t_low, report.t_low_is_fallback = propose_t_low(report.bands)
        if report.high.value is None:
            return report
        t_high = report.high.value
        self._beside_the_proposal(report, judged, t_high)
        for value in T_LOW_VALUES:
            plan = plan_pairs(space.pairs(self._config, floor=value), t_high, value, self._config)
            under = round(value - BAND_WIDTH, 2)
            band = next((line for line in report.bands if line.edge == under), None)
            report.low.append(LowLine(value, band, len(plan.to_arbiter)))
        if report.t_low is not None:
            plan = plan_pairs(
                space.pairs(self._config, floor=report.t_low), t_high, report.t_low, self._config
            )
            report.to_arbiter = len(plan.to_arbiter)

        if self._arbiters and report.ok:
            await self._ask_candidates(space, judged, t_high, report)
        return report

    def _beside_the_proposal(
        self, report: StudyReport, judged: Sequence[Judged], t_high: float
    ) -> None:
        """For information: close pairs of both rounds from the proposal up."""
        assert report.rough is not None
        top = round(report.rough.c_high + 0.10, 2)
        close = [entry for entry in judged if is_close(entry.pair, self._config)]
        report.high_both_rounds = tally(
            entry.label
            for entry in close
            if entry.pair.similarity >= t_high and (entry.pair.similarity < top or top >= 1)
        )
        for edge in (edge for edge in BAND_EDGES if edge >= t_high):
            found = tally(entry.label for entry in close if band_of(entry.pair.similarity) == edge)
            report.high_bands.append(StudyLine(band_name(edge), 0, found, edge))

    async def _ask_candidates(
        self, space: Space, judged: Sequence[Judged], t_high: float, report: StudyReport
    ) -> None:
        """Ask in the order of the design, so a ceiling cuts from the end (ADR-180,
        ADR-181): the first question for the seven candidates, then the second pass of
        each decision candidate, then its story question. A decision candidate that is
        not measured gets neither."""
        asked = sorted(
            (entry.pair for entry in judged if entry.label != "unsure"), key=strongest_first
        )
        for stage_name in CANDIDATE_STAGES:
            stage = self._routing.stage(stage_name)
            candidate = CandidateScore(
                stage=stage.stage,
                model=stage.model,
                pairs=len(asked),
                api=stage.api,
                never_proposed=NEVER_PROPOSED.get(stage.stage),
            )
            requests = [arbiter_request(pair, space.posts, stage) for pair in asked]
            results, candidate.not_asked = await self._ask(space, asked, requests, report)
            for key, result in results.items():
                self._first_answer(candidate, stage, key, result)
            candidate.sets = score_answers(judged, candidate.answers, t_high)
            if not candidate.calls:
                candidate.logged_per_call = await self._logged_per_call(stage.stage)
            report.candidates.append(candidate)

        deciding = [
            found for found in report.candidates if found.api == DECISIONS and found.measured
        ]
        for candidate in deciding:
            stage = self._routing.stage(candidate.stage)
            requests = [arbiter_request(pair, space.posts, stage, repeat=1) for pair in asked]
            results, candidate.second_not_asked = await self._ask(space, asked, requests, report)
            for key, result in results.items():
                probability = read_probability(result.content) if result.ok else None
                if probability is None:
                    candidate.second_failed += 1
                else:
                    candidate.second[key] = probability
        for candidate in deciding:
            stage = self._routing.stage(STORY_STAGES[candidate.stage])
            requests = [story_request(pair, space.posts, stage) for pair in asked]
            results, candidate.story_not_asked = await self._ask(space, asked, requests, report)
            for key, result in results.items():
                probability = read_probability(result.content) if result.ok else None
                if probability is None:
                    candidate.story_failed += 1
                else:
                    candidate.story[key] = probability

        measured = [found for found in report.candidates if found.measured]
        report.rules.append((RULE_MEASURED, not measured))
        report.rules.append((RULE_FOUND_HALF, not any(found.found_half for found in measured)))
        report.candidate = propose_candidate(report.candidates)
        self._tables(judged, t_high, report)

    def _tables(self, judged: Sequence[Judged], t_high: float, report: StudyReport) -> None:
        """The totals of the sets and the tables of the decision candidates. No call."""
        report.totals = set_totals(judged, t_high)
        chats = [found for found in report.candidates if found.api == CHAT]
        report.second_model = propose_candidate(chats)
        second = next((found for found in chats if found.stage == report.second_model), None)
        for candidate in report.candidates:
            if candidate.api != DECISIONS or not candidate.measured:
                continue
            report.stability[candidate.stage] = stability(candidate.probabilities, candidate.second)
            report.cuts[candidate.stage] = cut_lines(judged, candidate.probabilities, t_high)
            if second is not None:
                report.mixes[candidate.stage] = mix_lines(
                    judged, candidate, second, t_high, report.t_low, report.to_arbiter
                )
            report.stories[candidate.stage] = story_lines(
                judged, candidate.story, candidate.story_failed
            )

    async def _ask(
        self,
        space: Space,
        pairs: Sequence[Pair],
        requests: Sequence[LLMRequest],
        report: StudyReport,
    ) -> tuple[dict[PairKey, LLMResult], int]:
        """Ask one request per pair, in chunks; log and charge each call.

        Returns the result of each pair that was asked, and the number of pairs the
        ceiling left unasked.
        """
        if self._provider is None:
            raise RuntimeError("a study with --arbiters needs a provider")
        results: dict[PairKey, LLMResult] = {}
        not_asked = 0
        for chunk in batched(zip(pairs, requests, strict=True), self._concurrency):
            if report.budget_exceeded:
                not_asked += len(chunk)
                continue
            answered = await self._provider.complete_many([request for _pair, request in chunk])
            for (pair, _request), result in zip(chunk, answered, strict=True):
                await self._account(space, pair, result, report)
                results[pair.key] = result
            await self._session.commit()
        return results, not_asked

    async def _account(
        self, space: Space, pair: Pair, result: LLMResult, report: StudyReport
    ) -> None:
        """Log one call against item 1 of its pair, and charge it."""
        first, _second = arbiter_items(pair, space.posts)
        await record_calls(self._session, [result], "news", first.id)
        try:
            self._budget.charge(result.cost_usd)
        except BudgetExceeded as exc:
            report.budget_exceeded = True
            log.warning("study_budget_exceeded", spent=str(exc.spent), budget=str(exc.budget))
        report.cost_usd = self._budget.spent
        report.billed.add(result)

    @staticmethod
    def _first_answer(
        candidate: CandidateScore, stage: StageRouting, key: PairKey, result: LLMResult
    ) -> None:
        """Count one answer of the first question for its candidate."""
        candidate.cost_usd += result.cost_usd
        if result.from_cache:
            candidate.from_cache += 1
        else:
            candidate.calls += 1
            candidate.billed_usd += result.billed_usd or Decimal(0)
        answer = read_arbiter(result.content, stage) if result.ok else None
        candidate.answers[key] = answer
        if answer is None:
            candidate.failed += 1
            return
        if stage.api == DECISIONS:
            probability = read_probability(result.content)
            assert probability is not None
            candidate.probabilities[key] = probability
        if result.answered_model:
            name = result.answered_model
            candidate.answered[name] = candidate.answered.get(name, 0) + 1
        else:
            candidate.unnamed += 1

    async def _logged_per_call(self, stage: str) -> Decimal | None:
        """The mean bill of the paid rows of a stage in ``llm_calls`` of the schema."""
        mean = (
            await self._session.execute(
                select(func.avg(LLMCall.billed_usd)).where(
                    LLMCall.stage == stage,
                    LLMCall.from_cache.is_(False),
                    LLMCall.status == "ok",
                    LLMCall.billed_usd.is_not(None),
                )
            )
        ).scalar_one()
        return None if mean is None else Decimal(str(mean))


# ------------------------------------------------------------------- the story study
#
# docs/epics/stories-and-events.md, "The story study" (ADR-194, ADR-202, ADR-203, ADR-207,
# ADR-208). It writes no cluster and changes no setting.

#: The candidates of the story question: Jev 1.13 and the chat models of the arbiter
#: study, one stage each in ``configs/models.yaml``. The decision model comes first and the
#: two stages that think last, so a ceiling cuts the dearest ones.
STORY_CANDIDATES = (
    "story_judge_jev113",
    "story_judge_qwen37",
    "story_judge_deepseek41",
    "story_judge_qwen38",
    "story_judge_gemini38",
    "story_judge_qwen38_thinking",
)
#: The values of ``story_floor`` the study compares (ADR-194).
STORY_FLOORS = (0.40, 0.45, 0.50, 0.55, 0.60)
#: A month at full scale: about 1.1 million items ("Cost and time at scale").
MONTH_ITEMS = 1_100_000
_MONTH_SECONDS = 30 * 24 * 3600


@dataclass(slots=True)
class Found:
    """A rate with its count: ``hits`` of ``total``."""

    hits: int = 0
    total: int = 0

    def add(self, hit: bool) -> None:
        self.total += 1
        self.hits += hit

    def shown(self) -> str:
        """``3 of 10, 0.30 (0.11 to 0.60)``, or ``no label``."""
        if not self.total:
            return "no label"
        low, high = wilson(self.hits, self.total)
        return (
            f"{self.hits} of {self.total}, {self.hits / self.total:.2f} ({low:.2f} to {high:.2f})"
        )


@dataclass(slots=True)
class StoryScore:
    """What a candidate said about the labels of one set. A "yes" is right on ``same`` and
    ``story``, and wrong on ``different``."""

    wrong: Found = field(default_factory=Found)
    found_story: Found = field(default_factory=Found)
    found_same: Found = field(default_factory=Found)
    #: The ``story`` labels without the pairs of the Yandex list (ADR-207, ADR-208).
    found_story_unlisted: Found = field(default_factory=Found)


@dataclass(frozen=True, slots=True)
class StoryLabel:
    """A label of rounds 3 and 4 as the schema sees it, with its story question."""

    key: PairKey
    label: str
    round: int
    similarity: float
    ask: StoryAsk
    listed: bool

    @property
    def band(self) -> float:
        return band_of(self.similarity)


@dataclass(slots=True)
class StoryCandidate:
    """One candidate of the story question and its answers."""

    stage: str
    model: str
    api: str
    asked: int = 0
    failed: int = 0
    not_asked: int = 0
    calls: int = 0
    from_cache: int = 0
    #: The table cost and the time of the paid calls.
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    latency_ms: int = 0
    #: From the paid rows of the stage in ``llm_calls`` when this run paid no call.
    logged_per_call: Decimal | None = None
    logged_seconds: float | None = None
    answers: dict[PairKey, bool] = field(default_factory=dict)
    rounds: dict[int, StoryScore] = field(default_factory=dict)
    bands: dict[tuple[int, float], StoryScore] = field(default_factory=dict)

    @property
    def per_call_usd(self) -> Decimal | None:
        if self.calls:
            return self.cost_usd / self.calls
        return self.logged_per_call

    @property
    def seconds_per_call(self) -> float | None:
        if self.calls:
            return self.latency_ms / 1000 / self.calls
        return self.logged_seconds


@dataclass(frozen=True, slots=True)
class FloorLine:
    """One value of ``story_floor``: the ``story`` labels under it, which step 4 never asks,
    and the story questions a replay of the schema would ask at most."""

    floor: float
    #: Per round: the ``story`` labels under the floor, and all ``story`` labels.
    lost: Mapping[int, int]
    story: Mapping[int, int]
    questions: int
    items: int

    @property
    def per_item(self) -> float:
        return self.questions / self.items if self.items else 0.0

    @property
    def month_calls(self) -> int:
        """The story questions of a month at full scale, at this rate per item."""
        return round(self.per_item * MONTH_ITEMS)


@dataclass(slots=True)
class StoryStudyReport:
    """What ``cluster study --stories`` found."""

    label: str
    #: The labels of rounds 3 and 4, by round; the labels whose items are not in the schema.
    rounds: dict[int, Tally] = field(default_factory=dict)
    gone: int = 0
    #: The pairs of the Yandex list, and those whose last answer is no longer ``story``.
    listed: int = 0
    listed_not_story: int = 0
    floors: list[FloorLine] = field(default_factory=list)
    candidates: list[StoryCandidate] = field(default_factory=list)
    concurrency: int = DEFAULT_CONCURRENCY
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False


def read_story_list(path: Path) -> set[PairKey]:
    """The pairs of the Yandex list (ADR-208): one line per pair, ``a`` and ``b``."""
    if not path.exists():
        return set()
    lines = (text for text in path.read_text(encoding="utf-8").splitlines() if text.strip())
    return {(str(line["a"]), str(line["b"])) for line in map(json.loads, lines)}


def story_ask_of(
    first: ClusterItem,
    second: ClusterItem,
    posts: Mapping[int, ClusterPost],
    seed_of: Mapping[int, ClusterItem],
) -> StoryAsk:
    """The story question of a labelled pair in the real input shape of step 4.

    The later item is the new item, and the earlier stands for the story: shown alone, or
    as the nearest event after its event's seed when the build put it in an event with an
    earlier item.
    """
    earlier, later = sorted(
        (first, second), key=lambda item: (posts[item.post_id].published_at, item.content_sha256)
    )
    seed = seed_of.get(earlier.id, earlier)
    if seed.id in (earlier.id, later.id):
        return StoryAsk(item=later, seed=earlier, nearest=None)
    return StoryAsk(item=later, seed=seed, nearest=earlier)


def story_questions(
    items: Sequence[ClusterItem],
    similarity: Vectors,
    posts: Mapping[int, ClusterPost],
    event_of: Mapping[int, int],
    seeds: Iterable[int],
    floor: float,
    width: int,
) -> int:
    """The story questions a replay would ask at most at ``floor``: per item that started a
    story in the build, the events with an item published before it, the ``width`` closest
    by that item, counted when it is at the floor or more.

    An estimate from the stored build: a "yes" of step 4 would leave fewer new stories, and
    the search reads centroids, not the closest item.
    """
    times = np.array([posts[item.post_id].published_at.timestamp() for item in items])
    events = np.array([event_of.get(item.id, -1) for item in items])
    place_of = {item.id: place for place, item in enumerate(items)}
    asked = 0
    for news_id in seeds:
        place = place_of.get(news_id)
        if place is None:
            continue
        before = (times < times[place]) & (events >= 0)
        if not before.any():
            continue
        best: dict[int, float] = {}
        found = zip(events[before].tolist(), similarity[place, before].tolist(), strict=True)
        for event, value in found:
            if value > best.get(event, -2.0):
                best[event] = value
        closest = sorted(best.values(), reverse=True)[:width]
        asked += sum(value >= floor for value in closest)
    return asked


class StoryStudy:
    """``cluster study --stories``: the labels of rounds 3 and 4 against the story question.

    It reads the gold file, the Yandex list and the schema with its build. With
    ``arbiters`` each candidate answers the story question of every labelled pair that is
    not ``unsure``, once; each call has its ``llm_calls`` row and counts against one dollar
    ceiling. It proposes nothing: the owner sets ``story_stage`` and ``story_floor``.
    """

    def __init__(
        self,
        session: AsyncSession,
        provider: LLMProvider | None,
        config: ClusteringConfig,
        embedder_label: str,
        *,
        routing: Routing | None = None,
        arbiters: bool = False,
        max_usd: Decimal | None = None,
        gold_file: Path | None = None,
        list_file: Path | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config
        self._label = embedder_label
        self._routing = routing or Routing.load()
        self._arbiters = arbiters
        self._budget = CostBudget.from_routing(self._routing, max_usd)
        self._gold_file = gold_file
        self._list_file = list_file
        self._concurrency = max(1, concurrency)

    async def run(self) -> StoryStudyReport:
        gold = read_gold(self._gold_file or gold_path())
        listed = read_story_list(self._list_file or story_list_path())
        corpus = await read_corpus(self._session, self._label)
        similarity = cosine_matrix(corpus.vectors)
        place_of = {item.content_sha256: place for place, item in enumerate(corpus.items)}
        event_of, seed_of, seeds = await self._build(corpus)
        report = StoryStudyReport(label=self._label, concurrency=self._concurrency)

        answers = last_answers(gold, story=True)
        report.listed = len(listed)
        report.listed_not_story = sum(
            1 for key in listed if key not in answers or answers[key]["label"] != "story"
        )
        labels: list[StoryLabel] = []
        for key, line in answers.items():
            first, second = place_of.get(key[0]), place_of.get(key[1])
            if first is None or second is None:
                report.gone += 1
                continue
            label = str(line["label"])
            report.rounds.setdefault(round_of(line), Tally()).add(label)
            ask = story_ask_of(corpus.items[first], corpus.items[second], corpus.posts, seed_of)
            labels.append(
                StoryLabel(
                    key=key,
                    label=label,
                    round=round_of(line),
                    similarity=float(similarity[first, second]),
                    ask=ask,
                    listed=key in listed and label == "story",
                )
            )
        story = [entry for entry in labels if entry.label == "story"]
        for floor in STORY_FLOORS:
            report.floors.append(
                FloorLine(
                    floor=floor,
                    lost={
                        number: sum(
                            entry.round == number and entry.similarity < floor for entry in story
                        )
                        for number in STORY_ROUNDS
                    },
                    story={
                        number: sum(entry.round == number for entry in story)
                        for number in STORY_ROUNDS
                    },
                    questions=story_questions(
                        corpus.items,
                        similarity,
                        corpus.posts,
                        event_of,
                        seeds,
                        floor,
                        self._config.search_width,
                    ),
                    items=len(corpus.items),
                )
            )
        if self._arbiters:
            await self._ask_candidates(labels, corpus.posts, report)
        return report

    async def _build(
        self, corpus: Corpus
    ) -> tuple[dict[int, int], dict[int, ClusterItem], list[int]]:
        """The stored build: the event of each item, the seed of each item's event, and the
        items that started a story."""
        rows = (
            await self._session.execute(
                select(ClusterNews.news_id, ClusterNews.cluster_id, ClusterNews.join_reason)
            )
        ).all()
        event_of = {row.news_id: row.cluster_id for row in rows}
        by_id = {item.id: item for item in corpus.items}
        members: dict[int, list[ClusterItem]] = {}
        for row in rows:
            if row.news_id in by_id:
                members.setdefault(row.cluster_id, []).append(by_id[row.news_id])
        seed_of: dict[int, ClusterItem] = {}
        for found in members.values():
            seed = min(
                found,
                key=lambda item: (
                    corpus.posts[item.post_id].published_at,
                    item.content_sha256,
                    item.id,
                ),
            )
            for item in found:
                seed_of[item.id] = seed
        seeds = sorted(row.news_id for row in rows if row.join_reason == "seed")
        return event_of, seed_of, seeds

    async def _ask_candidates(
        self,
        labels: Sequence[StoryLabel],
        posts: Mapping[int, ClusterPost],
        report: StoryStudyReport,
    ) -> None:
        """Ask every candidate about every label that is not ``unsure``, in the order of
        :data:`STORY_CANDIDATES`, so a ceiling cuts from the end."""
        if self._provider is None:
            raise RuntimeError("a study with --arbiters needs a provider")
        asked = sorted(
            (entry for entry in labels if entry.label != "unsure"), key=lambda entry: entry.key
        )
        for stage_name in STORY_CANDIDATES:
            stage = self._routing.stage(stage_name)
            candidate = StoryCandidate(stage=stage.stage, model=stage.model, api=stage.api)
            report.candidates.append(candidate)
            for chunk in batched(asked, self._concurrency):
                if report.budget_exceeded:
                    candidate.not_asked += len(chunk)
                    continue
                results = await self._provider.complete_many(
                    [story_question_request(entry.ask, posts, stage) for entry in chunk]
                )
                for entry, result in zip(chunk, results, strict=True):
                    await record_calls(self._session, [result], "news", entry.ask.item.id)
                    self._charge(result, report)
                    candidate.asked += 1
                    if result.from_cache:
                        candidate.from_cache += 1
                    else:
                        candidate.calls += 1
                        candidate.cost_usd += result.cost_usd
                        candidate.latency_ms += result.latency_ms
                    value = read_story(result.content, stage) if result.ok else None
                    if value is None:
                        candidate.failed += 1
                    else:
                        candidate.answers[entry.key] = value
                await self._session.commit()
            if not candidate.calls:
                candidate.logged_per_call, candidate.logged_seconds = await self._logged(
                    stage.stage
                )
            score_story(candidate, labels)

    def _charge(self, result: LLMResult, report: StoryStudyReport) -> None:
        try:
            self._budget.charge(result.cost_usd)
        except BudgetExceeded as exc:
            report.budget_exceeded = True
            log.warning("study_budget_exceeded", spent=str(exc.spent), budget=str(exc.budget))
        report.cost_usd = self._budget.spent
        report.billed.add(result)

    async def _logged(self, stage: str) -> tuple[Decimal | None, float | None]:
        """The mean table cost and time of the paid rows of a stage in ``llm_calls``."""
        cost, latency = (
            await self._session.execute(
                select(func.avg(LLMCall.cost_usd), func.avg(LLMCall.latency_ms)).where(
                    LLMCall.stage == stage,
                    LLMCall.from_cache.is_(False),
                    LLMCall.status == "ok",
                )
            )
        ).one()
        return (
            None if cost is None else Decimal(str(cost)),
            None if latency is None else float(latency) / 1000,
        )


def score_story(candidate: StoryCandidate, labels: Iterable[StoryLabel]) -> None:
    """Count the answers of a candidate per round and per band of each round. A pair with
    no answer, and an ``unsure`` label, are left out."""
    for entry in labels:
        said = candidate.answers.get(entry.key)
        if said is None or entry.label == "unsure":
            continue
        for score in (
            candidate.rounds.setdefault(entry.round, StoryScore()),
            candidate.bands.setdefault((entry.round, entry.band), StoryScore()),
        ):
            if entry.label == "different":
                score.wrong.add(said)
            elif entry.label == "same":
                score.found_same.add(said)
            else:
                score.found_story.add(said)
                if not entry.listed:
                    score.found_story_unlisted.add(said)


def month_of_questions(
    candidate: StoryCandidate, line: FloorLine, concurrency: int
) -> tuple[Decimal | None, float | None]:
    """The cost of a month of story questions at full scale, at the rate per item of
    ``line``, and the share of a month they take with ``concurrency`` calls in flight."""
    per_call, seconds = candidate.per_call_usd, candidate.seconds_per_call
    cost = None if per_call is None else per_call * line.month_calls
    share = None if seconds is None else line.month_calls * seconds / concurrency / _MONTH_SECONDS
    return cost, share
