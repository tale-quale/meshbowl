"""Clustering: pairs, signals, the sample of round 1, the labels, and the build.

Design in ``docs/epics/clustering.md``, "Signals", "Step 1 — labels" and "Step 2 — the
build"; the decisions are ADR-164 to ADR-174. This module holds what ``cluster sample``,
``cluster label``, ``cluster build`` and ``cluster study`` need. The arbiter candidates
of the study, and the decision models among them, are in ``docs/epics/arbiter-candidates.md``
(ADR-178 to ADR-183).

Six rules govern it.

**A pair is two items of two different posts at most ``max_gap_days`` apart.** Nothing
else is ever compared, sampled, labelled or joined.

**A signal belongs to a pair of posts, and only when each post has exactly one item.** A
link or a forward is a fact about the post, and nothing says which of its items it is
about.

**The same schema gives the same sample.** Inside a stratum the pairs are put in the order
of a sha256 and the first ones are taken, so no row id and no row order decides.

**Every build starts from nothing.** The same items, the same settings and the same model
answers give the same clusters. Cluster numbers are new at every build, so nothing may
hold one, and a build deletes the scores of the ranker (ADR-168).

**A wrong merge costs more than a wrong split.** A shared link never merges alone, only a
close pair merges by its similarity alone, and an answer of the arbiter can stop only a
join that the arbiter made (ADR-167, ADR-169, ADR-170).

**The functions that compute take rows and return rows.** The database is read in
:func:`read_corpus` and written in :class:`ClusterBuild`, and the model is asked there
too. ``cluster sample`` calls no model and writes no table, and ``cluster label`` reads
no database at all: a sample line holds all it shows.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from bisect import bisect_right
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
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
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import (
    Channel,
    Cluster,
    ClusterNews,
    Entity,
    LLMCall,
    News,
    NewsEntity,
    Post,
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
    #: Over this share of pairs with no answer a build writes nothing (ADR-173).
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
) -> dict[str, Any]:
    """One line of a sample file: all that ``cluster label`` shows, and what the study reads.

    ``similarity`` is what the sampler saw. The study computes it again from the schema.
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
    return line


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


def last_answers(gold: Iterable[Mapping[str, Any]]) -> dict[PairKey, Mapping[str, Any]]:
    """The answer that stands for each pair: the last line of a pair wins."""
    return {pair_key(line): line for line in gold}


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


# -------------------------------------------------------------------------- labelling


def label_order(key: PairKey) -> str:
    """What ``cluster label`` sorts the pairs by, so the strata are mixed."""
    return hashlib.sha256(f"{key[0]}|{key[1]}".encode()).hexdigest()


_KEYS_LINES = (
    "[y] same happening   [s] same story, another happening   [n] different\n"
    "[u] cannot tell      [b] back one pair                   [q] stop"
)


def _shown_time(stamp: str) -> str:
    return datetime.fromisoformat(stamp).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def render_pair(line: Mapping[str, Any], place: int, total: int) -> str:
    """One pair as the owner sees it. The similarity and the stratum are never shown."""
    sides = "\n\n".join(
        f"  {number}  {line[f'{side}_channel']} · {_shown_time(line[f'{side}_published_at'])}"
        f" · {line[f'{side}_url']}\n"
        f"     {line[f'{side}_sentence']}"
        for number, side in ((1, "a"), (2, "b"))
    )
    return f"pair {place} of {total}\n\n{sides}\n\n{_KEYS_LINES}"


@dataclass(frozen=True, slots=True)
class LabelReport:
    """What one start of ``cluster label`` did."""

    #: The pairs of all sample files.
    total: int
    #: The answers written by this start. A pair answered again counts again.
    answered: int
    #: The pairs with a label when it ended.
    labelled: int


def label_pairs(
    samples: Sequence[Mapping[str, Any]],
    gold_file: Path,
    *,
    ask: Callable[[str], str],
    show: Callable[[str], None],
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> LabelReport:
    """Show each pair that has no label yet, and write each answer at once.

    ``ask`` is ``input`` and ``show`` is ``print``, and a test replaces both. The pairs
    come in the order of :func:`label_order`. ``b`` goes one pair back in that order; its
    new answer is a new line, and the last line of a pair wins. ``q``, or an input that
    is closed, stops: every answer is in the file already.
    """
    by_key = {pair_key(line): line for line in samples}
    order = sorted(by_key, key=label_order)
    total = len(order)
    labelled = {key for key in last_answers(read_gold(gold_file)) if key in by_key}
    answered = 0

    def next_open(start: int) -> int | None:
        return next((place for place in range(start, total) if order[place] not in labelled), None)

    place = next_open(0)
    while place is not None:
        key = order[place]
        show(render_pair(by_key[key], place + 1, total))
        answer = _answer(ask)
        while answer not in (*ANSWERS, "b", "q"):
            answer = _answer(ask)
        if answer == "q":
            break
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
                "a": key[0],
                "b": key[1],
                "label": ANSWERS[answer],
                **{name: value for name, value in sample.items() if name not in ("a", "b")},
                "labelled_at": _stamp(now()),
            },
        )
        labelled.add(key)
        answered += 1
        place = next_open(place + 1)
    return LabelReport(total=total, answered=answered, labelled=len(labelled))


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


async def read_corpus(session: AsyncSession, label: str) -> Corpus:
    """Read the posts, the items and the vectors of the schema the session points at."""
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
        own_usernames=await own_usernames_by_channel(session),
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
    lines = [
        sample_line(
            pair, corpus.posts, round_number=1, stratum=stratum.stratum, embedding_model=label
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

#: Two item positions, the smaller first. What a build keys an answer on.
Spot = tuple[int, int]

#: The kinds of a merged pair, in the order an item takes its ``join_reason`` from.
REASON_ORDER = ("forward", "arxiv", "github", "exact_link", "vector", "arbiter")

#: Why a join was stopped: the three checks, and the weakest pair that got no answer.
STOP_ONE_POST = "one post"
STOP_NO = "no"
STOP_WEAKEST = "weakest pair"
STOP_NO_ANSWER = "no answer"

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


# ----------------------------------------------------------------------------- joining


@dataclass(frozen=True, slots=True)
class Stopped:
    """A join that one of the checks stopped."""

    reason: str
    #: The pair whose join was stopped.
    pair: Pair
    #: The pair with the "no", or the weakest pair. Nothing for the check of one post.
    because: Pair | None = None


@dataclass(frozen=True, slots=True)
class Joined:
    """What the joining gave."""

    #: The positions of the items of each cluster. Every item is in exactly one.
    clusters: tuple[tuple[int, ...], ...]
    stopped: tuple[Stopped, ...]
    #: The weakest pairs the arbiter was asked about, in the order they were asked in.
    asked: tuple[Pair, ...]


async def join_pairs(
    space: Space,
    plan: Plan,
    answers: dict[Spot, bool | None],
    settings: ClusteringConfig,
    t_low: float,
    ask: Callable[[Pair], Awaitable[bool | None]],
) -> Joined:
    """Join the pairs that merge into clusters (ADR-170).

    Every item starts as its own cluster. The pairs are taken in this order: the
    ``forward`` pairs, the ``vector`` pairs, then the pairs the arbiter said "yes" to;
    inside each by :func:`strongest_first`. For a pair whose items are in two clusters
    three checks run, and the first that holds stops the join:

    1. one post: the joined cluster would hold two items of one post;
    2. a "no": the arbiter answered "no" for some pair across the two clusters;
    3. the weakest pair across the two clusters, when it is under ``t_low`` and has no
       "yes": the arbiter is asked now, and a "no" or no answer stops the join.

    Checks 2 and 3 run only for a pair the arbiter decided: a ``forward`` pair and a
    ``vector`` pair always join, unless check 1 holds.

    ``answers`` holds the answers of the pairs the table sent to the arbiter, by
    :meth:`Space.spot`; ``None`` is a pair with no answer. The answers ``ask`` gives for
    a weakest pair are added to it. A pair is asked once in a build: a weakest pair that
    was asked before and has no answer stops the join without a second call.
    """
    count = len(space.items)
    root = list(range(count))
    members: dict[int, list[int]] = {place: [place] for place in range(count)}
    post_ids: dict[int, set[int]] = {
        place: {item.post_id} for place, item in enumerate(space.items)
    }

    def find(place: int) -> int:
        while root[place] != place:
            root[place] = root[root[place]]
            place = root[place]
        return place

    def across(left: int, right: int) -> list[Spot]:
        return [
            (first, second) if first < second else (second, first)
            for first in members[left]
            for second in members[right]
        ]

    yes = [pair for pair in plan.to_arbiter if answers.get(space.spot(pair)) is True]
    order = [
        *((pair, False) for pair in sorted(plan.forward, key=strongest_first)),
        *((pair, False) for pair in sorted(plan.vector, key=strongest_first)),
        *((pair, True) for pair in sorted(yes, key=strongest_first)),
    ]
    stopped: list[Stopped] = []
    asked: list[Pair] = []
    for pair, decided in order:
        left, right = (find(place) for place in space.spot(pair))
        if left == right:
            continue
        if post_ids[left] & post_ids[right]:
            stopped.append(Stopped(STOP_ONE_POST, pair))
            continue
        if decided:
            spots = across(left, right)
            refused = [space.pair(spot) for spot in spots if answers.get(spot) is False]
            if refused:
                because = min(refused, key=lambda found: found.key)
                stopped.append(Stopped(STOP_NO, pair, because))
                continue
            # Two items further apart than the largest gap are not a pair.
            near = [found for found in map(space.pair, spots) if found.gap <= settings.max_gap]
            weakest = min(near, key=lambda found: (found.similarity, found.key))
            spot = space.spot(weakest)
            if weakest.similarity < t_low and answers.get(spot) is not True:
                if spot not in answers:
                    answers[spot] = await ask(weakest)
                    asked.append(weakest)
                if answers[spot] is not True:
                    reason = STOP_WEAKEST if answers[spot] is False else STOP_NO_ANSWER
                    stopped.append(Stopped(reason, pair, weakest))
                    continue
        keep, gone = (left, right) if left < right else (right, left)
        root[gone] = keep
        members[keep].extend(members.pop(gone))
        post_ids[keep] |= post_ids.pop(gone)
    return Joined(
        clusters=tuple(sorted(tuple(sorted(group)) for group in members.values())),
        stopped=tuple(stopped),
        asked=tuple(asked),
    )


# ---------------------------------------------------------------------------- the rows


@dataclass(frozen=True, slots=True)
class Merge:
    """A pair that merged, or that the arbiter said "yes" to, with the reason it gives."""

    pair: Pair
    reason: str


def merged_pairs(space: Space, plan: Plan, answers: Mapping[Spot, bool | None]) -> list[Merge]:
    """The pairs an item can take its ``join_reason`` from.

    The ``forward`` pairs, the ``vector`` pairs and the pairs of the table with a "yes".
    An answer the weakest-pair check asked for is not among them: it gives no reason.
    """
    merges = [Merge(pair, "forward") for pair in plan.forward]
    merges.extend(Merge(pair, "vector") for pair in plan.vector)
    merges.extend(
        Merge(pair, str(pair.signal.link))
        for pair in plan.link
        if answers.get(space.spot(pair)) is True
    )
    merges.extend(
        Merge(pair, "arbiter") for pair in plan.arbiter if answers.get(space.spot(pair)) is True
    )
    return merges


@dataclass(frozen=True, slots=True)
class Member:
    """One row of ``cluster_news``."""

    item: ClusterItem
    reason: str
    #: Nothing for the seed.
    similarity: float | None


@dataclass(frozen=True, slots=True)
class ClusterRow:
    """One row of ``clusters``, with its items. The seed comes first."""

    first_published_at: datetime
    size: int
    independent_channels: int
    attributed_post_id: int
    members: tuple[Member, ...]


def cluster_rows(
    space: Space, clusters: Sequence[Sequence[int]], merges: Sequence[Merge]
) -> list[ClusterRow]:
    """The rows a build writes, in the order of their first post.

    - The attributed post is the earliest post that is not a forward, and on a tie the
      one of the lowest ``channel_id`` (ADR-011). When every post is a forward it is the
      earliest post, with the same tie rule.
    - ``independent_channels`` counts the channels of the posts that are not forwards,
      and channels with one owner group once (ADR-013). It is 0 when every post is a
      forward.
    - The item of the attributed post is the seed. Every other item takes the merged
      pair it is part of, with another item of its cluster, whose kind comes first in
      :data:`REASON_ORDER`, and inside that kind the pair with the highest similarity.
    """
    cluster_of = {place: number for number, cluster in enumerate(clusters) for place in cluster}
    best: dict[int, tuple[tuple[int, float, PairKey], Merge]] = {}
    for merge in merges:
        spot = space.spot(merge.pair)
        if cluster_of[spot[0]] != cluster_of[spot[1]]:
            continue
        rank = (REASON_ORDER.index(merge.reason), -merge.pair.similarity, merge.pair.key)
        for place in spot:
            if place not in best or rank < best[place][0]:
                best[place] = (rank, merge)

    rows = []
    for cluster in clusters:
        posts = [space.posts[space.items[place].post_id] for place in cluster]
        own = [post for post in posts if not post.is_forward]
        attributed = min(
            own or posts, key=lambda post: (post.published_at, post.channel_id, post.msg_id)
        )
        members = []
        for place in cluster:
            item = space.items[place]
            if item.post_id == attributed.id:
                members.append(Member(item, "seed", None))
            else:
                merge = best[place][1]
                members.append(Member(item, merge.reason, merge.pair.similarity))
        members.sort(key=lambda member: (member.reason != "seed", member.item.content_sha256))
        rows.append(
            ClusterRow(
                first_published_at=min(post.published_at for post in posts),
                size=len(cluster),
                independent_channels=len({post.owner_group or post.channel_id for post in own}),
                attributed_post_id=attributed.id,
                members=tuple(members),
            )
        )
    rows.sort(key=lambda row: (row.first_published_at, row.members[0].item.content_sha256))
    return rows


# -------------------------------------------------------------------------- the report

#: Why the middle stage was asked about a pair (ADR-186): its first probability was in the
#: middle zone, or its first call failed.
MIDDLE = "middle"
FALLBACK = "fallback"

#: Where the dry run took the share of the middle from (ADR-190, objection 7).
SHARE_CACHED = "cached"
SHARE_LABELS = "labels"


@dataclass(slots=True)
class StageCalls:
    """The calls of one stage in a build, as ``llm_calls`` holds them."""

    calls: int = 0
    from_cache: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))


@dataclass(slots=True)
class ClusterReport:
    """What one build did, in the numbers of its report lines."""

    label: str
    stage: str
    t_high: float
    t_low: float
    max_gap_days: int
    max_unanswered_share: float
    dry_run: bool = False
    #: The cut of one decision arbiter (ADR-182). Nothing for a chat arbiter and for two
    #: models, where the zone decides (ADR-190).
    cut: float | None = None
    #: The chat stage of the middle and its zone (ADR-186). Nothing with one model.
    middle_stage: str | None = None
    middle_low: float | None = None
    middle_high: float | None = None
    items: int = 0
    #: The pairs at ``t_low`` or more.
    pairs: int = 0
    forward: int = 0
    vector: int = 0
    #: The pairs of the fourth line of the table, and the "yes" answers among them.
    arbiter_sent: int = 0
    arbiter_yes: int = 0
    #: The pairs of the third line, and the "yes" answers among them.
    link_sent: int = 0
    link_yes: int = 0
    #: The pairs the weakest-pair check sent to the arbiter.
    weakest_sent: int = 0
    #: The pairs the middle stage was asked about: in the middle, or after a failed first
    #: call. Pairs of the table and of the weakest-pair check alike.
    middle: int = 0
    fallback: int = 0
    #: Pairs with no answer at the first model: the call failed, or the ceiling was reached
    #: before it. With two models a failed first call goes to the middle stage instead.
    failed: int = 0
    not_asked: int = 0
    #: Pairs with no answer at the middle stage, in the same two ways.
    second_failed: int = 0
    second_not_asked: int = 0
    stopped: dict[str, int] = field(default_factory=dict)
    clusters: int = 0
    clusters_of_many: int = 0
    largest: int = 0
    clusters_of_many_channels: int = 0
    #: Calls that reached the model, and answers that came from the cache.
    calls: int = 0
    from_cache: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The same three numbers for each stage.
    stages: dict[str, StageCalls] = field(default_factory=dict)
    #: The table cost of the charged calls against what OpenRouter billed (ADR-146).
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False
    #: False for a dry run, and for a build with too many pairs without an answer.
    written: bool = False
    #: The time of the build, and the time spent asking each model, in seconds.
    seconds: float = 0.0
    first_seconds: float = 0.0
    second_seconds: float = 0.0
    # A dry run only.
    #: Every model together.
    estimate_usd: Decimal = field(default_factory=lambda: Decimal(0))
    per_call_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The calls of the stage in ``llm_calls`` the cost of one call is the mean of. With
    #: 0 the estimate comes from the price table.
    measured_calls: int = 0
    #: True when the stage thinks: the price table cannot estimate its thinking tokens.
    thinks: bool = False
    #: Two models: the middle stage in the same four numbers. Its estimate is nothing when
    #: the share of the middle is not known.
    second_estimate_usd: Decimal | None = None
    second_per_call_usd: Decimal = field(default_factory=lambda: Decimal(0))
    second_measured_calls: int = 0
    second_thinks: bool = False
    #: The share of the pairs from ``t_low`` up to ``t_high`` with a first probability in
    #: the middle, where it was taken from, and the pairs it rests on.
    share: float | None = None
    share_source: str | None = None
    share_pairs: int = 0

    @property
    def sent(self) -> int:
        """Every pair that was sent to the arbiter, by the table or by the weakest-pair check."""
        return self.arbiter_sent + self.link_sent + self.weakest_sent

    @property
    def no_answer(self) -> int:
        return self.failed + self.not_asked + self.second_failed + self.second_not_asked

    @property
    def too_many_unanswered(self) -> bool:
        """Over the share of the settings: such a build writes nothing (ADR-173)."""
        return self.no_answer > self.max_unanswered_share * self.sent + 1e-9

    @property
    def ok(self) -> bool:
        """False when a pair has no answer, also when the rows were written."""
        return self.dry_run or (self.written and not self.no_answer)


@dataclass(frozen=True, slots=True)
class BuildOutcome:
    """Everything a build decided, for whoever wants to look at its clusters."""

    space: Space
    plan: Plan
    answers: Mapping[Spot, bool | None]
    joined: Joined
    rows: tuple[ClusterRow, ...]
    #: Two models: the first probability of each pair that has one, and why the middle
    #: stage was asked about a pair. Empty with one model.
    probabilities: Mapping[Spot, float] = field(default_factory=dict)
    second: Mapping[Spot, str] = field(default_factory=dict)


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
    """The two thresholds and the arbiter of one build, read as one set."""

    t_high: float
    t_low: float
    arbiter_stage: str
    #: The cut of one decision arbiter. Nothing for a chat arbiter and for two models.
    cut: float | None = None
    #: The second model and its zone. Nothing with one model.
    middle: Middle | None = None


def resolve_values(
    config: ClusteringConfig,
    label: str,
    *,
    t_high: float | None = None,
    t_low: float | None = None,
    arbiter_stage: str | None = None,
) -> BuildValues:
    """The values of a build: a flag replaces the value of the file for one run.

    Raises :class:`BuildRefused` when a value is missing. A threshold is a number about
    one kind of vector, so the label of the file is checked against the embedder, but
    only when both thresholds come from the file.
    """
    high = config.t_high if t_high is None else t_high
    low = config.t_low if t_low is None else t_low
    if high is None or low is None:
        raise BuildRefused(
            "the thresholds are not set: put t_high and t_low into configs/clustering.yaml, "
            "or pass --t-high and --t-low"
        )
    stage = arbiter_stage or config.arbiter_stage
    if not stage:
        raise BuildRefused(
            "no arbiter is set: put arbiter_stage into configs/clustering.yaml, "
            "or pass --arbiter-stage"
        )
    if t_high is None and t_low is None and config.measured_on != label:
        raise BuildRefused(
            f"the thresholds of configs/clustering.yaml were measured on "
            f"{config.measured_on or 'no embedder'}, and the embedder is {label}"
        )
    if low > high:
        raise BuildRefused(f"t_low {low:g} is above t_high {high:g}")
    return BuildValues(t_high=high, t_low=low, arbiter_stage=stage)


# ------------------------------------------------------------------------------- run


class ClusterBuild:
    """Runs one build: read, refuse or plan, ask, join, write.

    Every build starts from nothing. The same items, the same settings and the same model
    answers give the same clusters. The arbiter is asked through the provider the command
    wraps in the cache, so a second build pays for nothing, and a failed call is asked
    again by the next build.

    The pairs of the table are asked first, in chunks, in a fixed order. At the dollar
    ceiling no further chunk starts, so the same pairs get an answer on every run. The
    calls of the weakest-pair check come during the joining, one at a time.

    With a middle stage the arbiter is two models (ADR-186). The first, a decision model,
    answers every pair. The middle stage, a chat model, answers the pairs whose
    probability is in the middle zone, and those whose first call failed. Every first
    call of the table comes before its second calls; a weakest pair asks the first model,
    then the second when needed, and the ceiling is checked before each call.

    A dry run needs no provider: it asks nothing and writes nothing. With two models it
    reads the cache under ``cache_root`` for first answers it already has, else the gold
    file, to price the middle.
    """

    def __init__(
        self,
        session: AsyncSession,
        provider: LLMProvider | None,
        config: ClusteringConfig,
        embedder_label: str,
        *,
        routing: Routing | None = None,
        t_high: float | None = None,
        t_low: float | None = None,
        arbiter_stage: str | None = None,
        arbiter_cut: float | None = None,
        middle_stage: str | None = None,
        middle_low: float | None = None,
        middle_high: float | None = None,
        max_usd: Decimal | None = None,
        now: datetime | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        cache_root: Path | None = None,
        gold_file: Path | None = None,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config
        self._label = embedder_label
        self._routing = routing or Routing.load()
        self._flags = (t_high, t_low, arbiter_stage)
        self._cut_flag = arbiter_cut
        self._middle_flags = (middle_stage, middle_low, middle_high)
        self._budget = CostBudget.from_routing(self._routing, max_usd)
        self._now = now
        self._concurrency = max(1, concurrency)
        self._cache_root = cache_root
        self._gold_file = gold_file
        self._probabilities: dict[Spot, float] = {}
        self._second: dict[Spot, str] = {}
        #: What the last run decided. Empty after a dry run and after a refusal.
        self.outcome: BuildOutcome | None = None

    def _moment(self) -> datetime:
        return self._now or datetime.now(UTC)

    async def run(self, *, dry_run: bool = False) -> ClusterReport:
        started = time.perf_counter()
        self.outcome = None
        self._probabilities, self._second = {}, {}
        corpus = await read_corpus(self._session, self._label)
        values = await self._values(corpus)
        space = Space.of(corpus, self._config)
        plan = plan_pairs(
            space.pairs(self._config, floor=values.t_low),
            values.t_high,
            values.t_low,
            self._config,
        )
        middle = values.middle
        report = ClusterReport(
            label=self._label,
            stage=values.arbiter_stage,
            cut=values.cut,
            middle_stage=None if middle is None else middle.stage,
            middle_low=None if middle is None else middle.low,
            middle_high=None if middle is None else middle.high,
            t_high=values.t_high,
            t_low=values.t_low,
            max_gap_days=self._config.max_gap_days,
            max_unanswered_share=self._config.max_unanswered_share,
            dry_run=dry_run,
            items=len(corpus.items),
            pairs=plan.at_t_low,
            forward=len(plan.forward),
            vector=len(plan.vector),
            arbiter_sent=len(plan.arbiter),
            link_sent=len(plan.link),
        )
        if dry_run:
            await self._estimate(space, plan, values, report)
            return report

        answers = await self._ask_pairs(space, plan.to_arbiter, values, report)
        report.arbiter_yes = sum(answers[space.spot(pair)] is True for pair in plan.arbiter)
        report.link_yes = sum(answers[space.spot(pair)] is True for pair in plan.link)

        async def ask(pair: Pair) -> bool | None:
            report.weakest_sent += 1
            return (await self._ask_pairs(space, [pair], values, report))[space.spot(pair)]

        joined = await join_pairs(space, plan, answers, self._config, values.t_low, ask)
        for stop in joined.stopped:
            report.stopped[stop.reason] = report.stopped.get(stop.reason, 0) + 1
            log.info(
                "cluster_join_stopped",
                reason=stop.reason,
                similarity=round(stop.pair.similarity, 4),
                a=stop.pair.a.sentence,
                b=stop.pair.b.sentence,
            )
        rows = cluster_rows(space, joined.clusters, merged_pairs(space, plan, answers))
        self.outcome = BuildOutcome(
            space=space,
            plan=plan,
            answers=answers,
            joined=joined,
            rows=tuple(rows),
            probabilities=dict(self._probabilities),
            second=dict(self._second),
        )
        report.clusters = len(rows)
        report.clusters_of_many = sum(row.size >= 2 for row in rows)
        report.largest = max((row.size for row in rows), default=0)
        report.clusters_of_many_channels = sum(row.independent_channels >= 2 for row in rows)
        if not report.too_many_unanswered:
            await self._write(rows)
            report.written = True
        report.seconds = time.perf_counter() - started
        return report

    async def _values(self, corpus: Corpus) -> BuildValues:
        """The refusals of the start, in the order of the design, or the values.

        After the values of :func:`resolve_values`: the arbiter stage must exist; then the
        middle stage and its zone (ADR-190); then the cut (ADR-182, ADR-190); then the
        shape of the schema."""
        if corpus.without_vector:
            raise BuildRefused(
                f"{corpus.without_vector} item(s) have no vector under {self._label}: "
                "run `embed run` first"
            )
        t_high, t_low, arbiter_stage = self._flags
        values = resolve_values(
            self._config, self._label, t_high=t_high, t_low=t_low, arbiter_stage=arbiter_stage
        )
        stage = self._stage(values.arbiter_stage)
        middle = self._middle(stage)
        cut = self._cut(stage, middle)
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
        return replace(values, cut=cut, middle=middle)

    def _stage(self, name: str) -> StageRouting:
        try:
            return self._routing.stage(name)
        except KeyError as exc:
            raise BuildRefused(str(exc.args[0])) from None

    def _middle(self, stage: StageRouting) -> Middle | None:
        """The middle stage and its zone: a flag, else the file (ADR-186, ADR-190).

        A zone flag with no middle stage is refused, and so is a zone outside
        ``0 < low < high < 1``. With a middle stage the arbiter must be a decision model
        and the middle stage a chat model."""
        name_flag, low_flag, high_flag = self._middle_flags
        name = name_flag or self._config.middle_stage
        if name is None:
            given = [
                flag
                for flag, value in (("--middle-low", low_flag), ("--middle-high", high_flag))
                if value is not None
            ]
            if given:
                raise BuildRefused(
                    f"{' and '.join(given)} {'is' if len(given) == 1 else 'are'} read only "
                    "with a middle stage: put middle_stage into configs/clustering.yaml, "
                    "or pass --middle-stage"
                )
            return None
        low = self._config.middle_low if low_flag is None else low_flag
        high = self._config.middle_high if high_flag is None else high_flag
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
        """The cut of one decision arbiter: the flag, else the file (ADR-182).

        Refused with a chat arbiter as a flag, and outside 0 to 1. With a middle stage the
        zone decides, so a cut from the flag or the file is refused; one decision model
        needs one (ADR-190)."""
        if middle is not None:
            if self._cut_flag is not None:
                raise BuildRefused(
                    "--arbiter-cut is not read with a middle stage, where the zone decides"
                )
            if self._config.arbiter_cut is not None:
                raise BuildRefused(
                    "arbiter_cut of configs/clustering.yaml is not read with a middle stage, "
                    "where the zone decides: set it to null"
                )
            return None
        if stage.api != DECISIONS:
            if self._cut_flag is not None:
                raise BuildRefused(
                    f"--arbiter-cut is read only for a decision model, and {stage.stage} "
                    "calls a chat model"
                )
            return None
        if self._cut_flag is not None:
            try:
                return checked_cut(self._cut_flag, "--arbiter-cut")
            except ValueError as exc:
                raise BuildRefused(str(exc)) from None
        if self._config.arbiter_cut is None:
            raise BuildRefused(
                f"{stage.stage} calls a decision model and no cut is set: put arbiter_cut "
                "into configs/clustering.yaml, or pass --arbiter-cut or --middle-stage"
            )
        return self._config.arbiter_cut

    def _charge(self, result: LLMResult, report: ClusterReport) -> None:
        """Count one call against the dollar ceiling and in the report."""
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

    async def _ask_stage(
        self, space: Space, pairs: Sequence[Pair], stage: StageRouting, report: ClusterReport
    ) -> dict[Spot, LLMResult]:
        """Ask ``stage`` about each pair, in chunks, in the order given.

        Each call is logged against item 1 of its pair and charged. At the dollar ceiling
        no further chunk starts, and a pair it leaves has no result.
        """
        if self._provider is None:
            raise RuntimeError("a build that is not a dry run needs a provider")
        results: dict[Spot, LLMResult] = {}
        for chunk in batched(pairs, self._concurrency):
            if report.budget_exceeded:
                continue
            answered = await self._provider.complete_many(
                [arbiter_request(pair, space.posts, stage) for pair in chunk]
            )
            for pair, result in zip(chunk, answered, strict=True):
                first, _second = arbiter_items(pair, space.posts)
                await record_calls(self._session, [result], "news", first.id)
                self._charge(result, report)
                results[space.spot(pair)] = result
            await self._session.commit()
        return results

    async def _ask_pairs(
        self, space: Space, pairs: Sequence[Pair], values: BuildValues, report: ClusterReport
    ) -> dict[Spot, bool | None]:
        """The answers of the arbiter about ``pairs``, asked in the order given.

        With one model each pair has the answer of its call. With two, every first call
        comes first; then the middle stage is asked about the pairs in the middle and
        those whose first call failed, in the same order (ADR-186). A pair the ceiling
        leaves unasked at either step has no answer.
        """
        started = time.perf_counter()
        first = self._routing.stage(values.arbiter_stage)
        results = await self._ask_stage(space, pairs, first, report)
        report.first_seconds += time.perf_counter() - started
        answers: dict[Spot, bool | None] = {}
        second: list[tuple[Pair, str]] = []
        for pair in pairs:
            spot = space.spot(pair)
            result = results.get(spot)
            if result is None:
                report.not_asked += 1
                answers[spot] = None
                continue
            answers[spot], why = self._first_answer(space, pair, result, values, report)
            if why is not None:
                second.append((pair, why))
        if values.middle is None or not second:
            return answers

        started = time.perf_counter()
        middle = self._routing.stage(values.middle.stage)
        results = await self._ask_stage(space, [pair for pair, _why in second], middle, report)
        report.second_seconds += time.perf_counter() - started
        for pair, why in second:
            spot = space.spot(pair)
            self._second[spot] = why
            if why == MIDDLE:
                report.middle += 1
            else:
                report.fallback += 1
            result = results.get(spot)
            if result is None:
                report.second_not_asked += 1
                answers[spot] = None
                continue
            answers[spot] = self._read(space, pair, result, middle, report, second=True)
        return answers

    def _first_answer(
        self,
        space: Space,
        pair: Pair,
        result: LLMResult,
        values: BuildValues,
        report: ClusterReport,
    ) -> tuple[bool | None, str | None]:
        """The answer of a first call, and why the middle stage must answer instead.

        With one model a failed call, or an answer off the schema, is no answer. With two
        it goes to the middle stage as a fallback, and so does a probability in the middle.
        """
        stage = self._routing.stage(values.arbiter_stage)
        if values.middle is None:
            return self._read(space, pair, result, stage, report, cut=values.cut), None
        probability = read_probability(result.content) if result.ok else None
        if probability is None:
            self._failed(space, pair, result, stage)
            return None, FALLBACK
        self._probabilities[space.spot(pair)] = probability
        answer = values.middle.answer(probability)
        return (None, MIDDLE) if answer is None else (answer, None)

    def _read(
        self,
        space: Space,
        pair: Pair,
        result: LLMResult,
        stage: StageRouting,
        report: ClusterReport,
        *,
        cut: float | None = None,
        second: bool = False,
    ) -> bool | None:
        """The answer of a call that decides alone: the one model, or the middle stage.

        A failed call, or an answer cut off or off the schema, is no answer (ADR-190,
        objection 4), counted at the step of the call.
        """
        cut = STUDY_CUT if cut is None else cut
        answer = read_arbiter(result.content, stage, cut) if result.ok else None
        if answer is None:
            if second:
                report.second_failed += 1
            else:
                report.failed += 1
            self._failed(space, pair, result, stage)
        return answer

    @staticmethod
    def _failed(space: Space, pair: Pair, result: LLMResult, stage: StageRouting) -> None:
        first, _second = arbiter_items(pair, space.posts)
        log.warning(
            "cluster_arbiter_failed", stage=stage.stage, news_id=first.id, error=result.error
        )

    async def _estimate(
        self, space: Space, plan: Plan, values: BuildValues, report: ClusterReport
    ) -> None:
        """Price the pairs the table sends to the arbiter, calling nothing.

        The cost of one call is the mean table cost of the paid calls of the stage in
        ``llm_calls``, when there are any: that number holds the thinking tokens of a
        stage that thinks. With no such call the prompts are built for real and priced
        from the table, with :data:`ARBITER_OUTPUT_TOKENS` for the answer.

        With two models the middle stage is priced the same way, for the share of the
        pairs that :meth:`_share` finds in the middle.
        """
        pairs = plan.to_arbiter
        stage = self._routing.stage(values.arbiter_stage)
        report.thinks = bool(stage.reasoning)
        report.estimate_usd, report.per_call_usd, report.measured_calls = await self._price(
            space, pairs, stage
        )
        if values.middle is None:
            return
        middle = self._routing.stage(values.middle.stage)
        report.second_thinks = bool(middle.reasoning)
        every, report.second_per_call_usd, report.second_measured_calls = await self._price(
            space, pairs, middle
        )
        report.share, report.share_source, report.share_pairs = self._share(
            space, pairs, values, stage
        )
        if report.share is not None:
            report.second_estimate_usd = every * Decimal(str(report.share))
            report.estimate_usd += report.second_estimate_usd

    async def _price(
        self, space: Space, pairs: Sequence[Pair], stage: StageRouting
    ) -> tuple[Decimal, Decimal, int]:
        """The cost of asking ``stage`` about every pair, the cost of one call, and the
        paid calls of ``llm_calls`` it rests on: 0 for the price table."""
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
            per_call = Decimal(str(mean))
            return per_call * len(pairs), per_call, int(measured)
        total = Decimal(0)
        for pair in pairs:
            request = arbiter_request(pair, space.posts, stage)
            usage = LLMUsage(
                input_tokens=int((len(request.system) + len(request.user)) / CHARS_PER_TOKEN),
                output_tokens=ARBITER_OUTPUT_TOKENS,
            )
            total += self._routing.price(stage.model, usage)
        return total, (total / len(pairs) if pairs else Decimal(0)), 0

    def _share(
        self, space: Space, pairs: Sequence[Pair], values: BuildValues, stage: StageRouting
    ) -> tuple[float | None, str | None, int]:
        """The share of the middle, where it comes from, and the pairs it rests on.

        The pairs from ``t_low`` up to ``t_high`` the table sends to the arbiter that have
        a first answer in the cache; with no such pair, the labelled pairs of that range
        that have one (ADR-190, objection 7). Nothing when neither has one. Reads the
        cache and calls nothing.
        """
        assert values.middle is not None
        middle = values.middle

        def cached(pair: Pair) -> float | None:
            request = arbiter_request(pair, space.posts, stage)
            content = stored_answer(self._routing, request, self._cache_root)
            return None if content is None else read_probability(content)

        def inside(pair: Pair) -> bool:
            return values.t_low <= pair.similarity < values.t_high

        found = [cached(pair) for pair in pairs if inside(pair)]
        probabilities = [probability for probability in found if probability is not None]
        if probabilities:
            in_middle = sum(middle.answer(probability) is None for probability in probabilities)
            return in_middle / len(probabilities), SHARE_CACHED, len(probabilities)

        judged, _gone = judged_pairs(read_gold(self._gold_file or gold_path()), space)
        labelled: dict[PairKey, float] = {}
        for entry in judged:
            if entry.label == "unsure" or not inside(entry.pair):
                continue
            probability = cached(entry.pair)
            if probability is not None:
                labelled[entry.pair.key] = probability
        share = middle_share(judged, labelled, middle.low, middle.high, values.t_low, values.t_high)
        if share is None:
            return None, None, 0
        return share, SHARE_LABELS, len(labelled)

    async def _write(self, rows: Sequence[ClusterRow]) -> None:
        """Replace every row of ``clusters`` and ``cluster_news`` in one transaction.

        The ids come from the sequence, so a cluster number is new at every build, and
        the scores of the ranker go with the old rows (ADR-168).
        """
        await self._session.execute(delete(ClusterNews))
        await self._session.execute(delete(Cluster))
        now = self._moment()
        stored = [
            Cluster(
                first_published_at=row.first_published_at,
                size=row.size,
                independent_channels=row.independent_channels,
                attributed_post_id=row.attributed_post_id,
                attribution_policy="first_published",
                created_at=now,
            )
            for row in rows
        ]
        self._session.add_all(stored)
        await self._session.flush()
        self._session.add_all(
            [
                ClusterNews(
                    cluster_id=cluster.id,
                    news_id=member.item.id,
                    similarity=member.similarity,
                    join_reason=member.reason,
                )
                for cluster, row in zip(stored, rows, strict=True)
                for member in row.members
            ]
        )
        await self._session.commit()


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
    lines = [
        sample_line(
            pair, corpus.posts, round_number=2, stratum=stratum.stratum, embedding_model=label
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
