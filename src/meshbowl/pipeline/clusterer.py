"""Clustering, step 1: pairs, signals, the sample of round 1 and the labels.

Design in ``docs/epics/clustering.md``, "Signals" and "Step 1 — labels"; the decisions are
ADR-164 to ADR-167. This module holds what ``cluster sample`` and ``cluster label`` need.
The build, the study and round 2 are not here yet.

Four rules govern this part.

**A pair is two items of two different posts at most ``max_gap_days`` apart.** Nothing
else is ever compared, sampled or labelled.

**A signal belongs to a pair of posts, and only when each post has exactly one item.** A
link or a forward is a fact about the post, and nothing says which of its items it is
about.

**The same schema gives the same sample.** Inside a stratum the pairs are put in the order
of a sha256 and the first ones are taken, so no row id and no row order decides.

**The functions that compute take rows and return rows.** The database is read in
:func:`read_corpus` and nowhere else, and ``cluster label`` reads no database at all: a
sample line holds all it shows. No model is called and no table is written.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
import numpy.typing as npt
import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import Channel, News, Post
from meshbowl.pipeline.canon import own_usernames_by_channel
from meshbowl.pipeline.canonicalizer import is_promotion_link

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

    @classmethod
    def load(cls, path: Path | None = None) -> ClusteringConfig:
        raw = yaml.safe_load((path or CLUSTERING_CONFIG).read_text(encoding="utf-8"))

        def optional[T](key: str, kind: Callable[[Any], T]) -> T | None:
            value = raw[key]
            return None if value is None else kind(value)

        try:
            return cls(
                max_gap_days=int(raw["max_gap_days"]),
                auto_gap_hours=int(raw["auto_gap_hours"]),
                link_max_posts_per_channel=int(raw["link_max_posts_per_channel"]),
                max_unanswered_share=float(raw["max_unanswered_share"]),
                t_high=optional("t_high", float),
                t_low=optional("t_low", float),
                measured_on=optional("measured_on", str),
                arbiter_stage=optional("arbiter_stage", str),
                sample_floor=float(raw["sample"]["floor"]),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"configs/clustering.yaml lacks a setting: {exc}") from exc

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


@dataclass(frozen=True, slots=True)
class ClusterItem:
    """One news item. Its vector is the row of the same position in the array beside it."""

    id: int
    post_id: int
    idx: int
    content_sha256: str
    sentence: str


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

    pairs = []
    for first, second in found:
        a, b = sorted(
            (items[first], items[second]), key=lambda item: (item.content_sha256, item.id)
        )
        post_a, post_b = posts[a.post_id], posts[b.post_id]
        pairs.append(
            Pair(
                a=a,
                b=b,
                similarity=float(similarity[first, second]),
                one_channel=post_a.channel_id == post_b.channel_id,
                gap=abs(post_a.published_at - post_b.published_at),
                signal=signals.get(_post_pair(post_a.id, post_b.id), NO_SIGNAL),
            )
        )
    pairs.sort(key=lambda pair: pair.key)
    return pairs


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
    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not text.strip():
            continue
        try:
            line = json.loads(text)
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
                News.embedding,
            )
            .where(News.embedding.is_not(None), News.embedding_model == label)
            .order_by(News.content_sha256, News.id)
        )
    ).all()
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
