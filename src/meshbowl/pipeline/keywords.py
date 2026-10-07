"""``keywords build``: the groups of keywords, computed from nothing at every build.

Design in ``docs/epics/keywords-and-groups.md``, "Step 2 — groups" and "Step 4 — parents
and merged groups"; the decisions are ADR-125, ADR-129 and ADR-134 to ADR-136. The
keywords themselves are written by the canon run (:mod:`meshbowl.pipeline.canon`). This
module reads no post and changes no item.

Five rules govern a build.

**Every build starts from nothing.** There is no "what was built before": the same
keywords and the same settings give the same groups on one machine. A group that only
grew could swallow the rest, and the result would depend on its past. Group numbers are
new at every build, so nothing may hold one.

**Nothing is stored per item.** An item's groups are the groups of its keywords, read by
a join (:func:`item_groups`). So an old item follows every change of the groups with no
paid call.

**The stored vector is the model's own.** The mean is removed in memory only, at every
build, because the mean moves when a keyword joins. The label of a stored vector holds
the embedder's label and a hash of the instruction text, so anything that changes a
vector changes the label (ADR-101).

**The parts that compute take arrays and need no database.** :func:`centred`,
:func:`group_points`, :func:`groups_of_item` and :func:`measure` are pure, which is where
the clustering rules are tested. So are the three parts of the parents: :func:`propose`,
:func:`keep` and :func:`merge_same_names`.

**A parent is computed and then checked by a model.** The tree of the head is cut once
more, wider, and the groups that fall into one cluster are a proposal. The judge reads
each proposal twice, with the groups in opposite order, and a group stays only when
neither answer puts it outside. So the same keywords and the same settings give the same
groups only with the same model answers: a failed judge call means no parent, and with no
parent there is no merge.

``scikit-learn`` is imported inside :func:`cluster` and nowhere else. It comes with the
``embed`` extra, like the embedding model.
"""

from __future__ import annotations

import hashlib
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import structlog
import yaml
from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, cast, column, delete, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import (
    Keyword,
    KeywordGroup,
    KeywordGroupMember,
    KeywordParent,
    NewsKeyword,
)
from meshbowl.llm.base import BilledCheck, LLMProvider, LLMRequest, LLMResult, parse_answer
from meshbowl.llm.log import record_calls
from meshbowl.llm.routing import BudgetExceeded, CostBudget, Routing
from meshbowl.pipeline.embedder import (
    Embedder,
    EmbedderConfig,
    EmbedderUnavailable,
    unusable_reason,
)

log = structlog.get_logger(__name__)

KEYWORDS_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "keywords.yaml"

STAGE = "group_namer"
"""The key under ``stages:`` in ``configs/models.yaml`` that names a group."""

#: How many of a group's keywords the naming call reads: the most used ones. The cache
#: keys on that list, so a group whose list did not change keeps its name for free.
NAMED_KEYWORDS = 15

#: The cuts ``--sweep`` tries: 0.50 to 0.95 in steps of 0.05.
SWEEP_CUTS = tuple(round(0.50 + 0.05 * step, 2) for step in range(10))

NO_GROUP = -1

Vectors = npt.NDArray[np.float64]

_NAMER_INSTRUCTIONS = """\
The input is a list of topic keywords that belong together. Name the topic they share:
a Russian label of one to three words, as a section title of a news site would read. Do
not use a name of a company or a product.\
"""
# The wording of the epic, word for word. English, like every instruction (ADR-073).

NAME_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label_ru"],
    "properties": {"label_ru": {"type": "string"}},
}

JUDGE_STAGE = "group_judge"
"""The key under ``stages:`` in ``configs/models.yaml`` that checks a proposal."""

_JUDGE_INSTRUCTIONS = """\
The input is several groups of topic keywords from a news archive, numbered from 1. Each
group is a list of its most used keywords, most used first. A computation put these groups
together as sub-sections of one section of a news site. Check that. The test: a reader who
asks for a digest of the section expects the news of every group in it. A section as wide
as "technology", "society", "business", "culture" or "internet" is too wide: it is not a
common section. In "outside", give the numbers of the groups that do not belong to one such
section with the others. Give an empty list when all of them belong together. When the
groups share no such section, give all the numbers. In "label_ru", name the common section
of the groups that stay: a Russian label of one to three words, or an empty string when
none stay.\
"""
# The wording of the epic, word for word, as it was tried (ADR-135).

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outside", "label_ru"],
    "properties": {
        "outside": {"type": "array", "items": {"type": "integer"}},
        "label_ru": {"type": "string"},
    },
}


# ------------------------------------------------------------------------------ config


@dataclass(frozen=True, slots=True)
class GroupSettings:
    """The ``groups:`` block. Only ``cut`` is fitted; the other three are fixed (ADR-129)."""

    #: A keyword carried by at least this many items is in the head.
    min_items: int
    #: A cluster of at least this many head keywords is a group.
    min_keywords: int
    #: The least similarity to a group's centre at which another keyword joins it.
    attach: float
    #: The cosine distance at which the average-linkage tree of the head is cut.
    cut: float


@dataclass(frozen=True, slots=True)
class Checks:
    """The ``checks:`` block: the three bars every build is held to."""

    min_items_with_group: float
    max_main_group_share: float
    min_groups: int


@dataclass(frozen=True, slots=True)
class ParentSettings:
    """The ``parents:`` block (ADR-134). ``cut`` is fitted; ``judge_keywords`` is fixed."""

    #: The cosine distance at which the tree of the head is cut once more. Above
    #: ``groups.cut``, so a group falls whole into one of the wider clusters.
    cut: float
    #: How many of a group's keywords the judge reads: the most used ones.
    judge_keywords: int


@dataclass(frozen=True, slots=True)
class KeywordsConfig:
    """Everything in ``configs/keywords.yaml``."""

    #: The cap of the canon run. It lives in ``pipeline/canonicalizer.py`` as
    #: ``MAX_KEYWORDS_PER_ITEM``; a test holds the two numbers together.
    max_per_item: int
    #: The text the embedding model reads in front of a keyword.
    vector_instruction: str
    groups: GroupSettings
    checks: Checks
    parents: ParentSettings

    def __post_init__(self) -> None:
        # At the same cut a proposal could never hold two groups, and under it a group
        # would not fall whole into one wider cluster.
        if self.parents.cut <= self.groups.cut:
            raise ValueError(
                f"configs/keywords.yaml: parents.cut {self.parents.cut} "
                f"must be above groups.cut {self.groups.cut}"
            )

    @classmethod
    def load(cls, path: Path | None = None) -> KeywordsConfig:
        raw = yaml.safe_load((path or KEYWORDS_CONFIG).read_text(encoding="utf-8"))
        try:
            groups, checks, parents = raw["groups"], raw["checks"], raw["parents"]
            return cls(
                max_per_item=int(raw["max_per_item"]),
                vector_instruction=str(raw["vector_instruction"]),
                groups=GroupSettings(
                    min_items=int(groups["min_items"]),
                    min_keywords=int(groups["min_keywords"]),
                    attach=float(groups["attach"]),
                    cut=float(groups["cut"]),
                ),
                checks=Checks(
                    min_items_with_group=float(checks["min_items_with_group"]),
                    max_main_group_share=float(checks["max_main_group_share"]),
                    min_groups=int(checks["min_groups"]),
                ),
                parents=ParentSettings(
                    cut=float(parents["cut"]),
                    judge_keywords=int(parents["judge_keywords"]),
                ),
            )
        except (KeyError, TypeError) as exc:
            raise ValueError(f"configs/keywords.yaml lacks a setting: {exc}") from exc

    def label(self, embedder_label: str) -> str:
        """What ``keywords.embedding_model`` holds for a vector of this configuration.

        The embedder's label, then ``|kw:``, then the first 12 hex characters of the
        sha256 of the instruction text. A new instruction is a new label, so the next
        build embeds every keyword again.
        """
        digest = hashlib.sha256(self.vector_instruction.encode("utf-8")).hexdigest()
        return f"{embedder_label}|kw:{digest[:12]}"


# ------------------------------------------------------------------------------ groups


def centred(vectors: Vectors) -> Vectors:
    """Subtract the mean of all rows from each row, and scale each row back to length 1.

    Plain keyword vectors do not group: unrelated words already score 0.5, so the
    clusters jump from many tiny groups to one that touches half of the items. With the
    mean removed, unrelated words score about 0 (ADR-129). A row that sits exactly on the
    mean stays the zero vector and is near nothing.
    """
    if len(vectors) == 0:
        return vectors
    moved = vectors - vectors.mean(axis=0)
    norms = np.linalg.norm(moved, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    result: Vectors = moved / norms
    return result


def cluster(points: Vectors, cut: float) -> list[int]:
    """One cluster number per row: average linkage over cosine distance, cut at ``cut``.

    The one place ``scikit-learn`` is imported. Fewer than two rows cannot be clustered,
    so each row is then its own cluster.
    """
    if len(points) < 2:
        return list(range(len(points)))
    try:
        from sklearn.cluster import AgglomerativeClustering
    except ImportError as exc:
        raise EmbedderUnavailable from exc
    # ``Any`` on purpose, as for the embedding model: mypy reads this file the same with
    # and without the extra.
    model: Any = AgglomerativeClustering(
        n_clusters=None, metric="cosine", linkage="average", distance_threshold=cut
    )
    return [int(number) for number in model.fit_predict(points)]


@dataclass(frozen=True, slots=True)
class Grouping:
    """Which group each keyword is in. A position here is a position in the arrays given."""

    #: Per keyword: the number of its group, from 0, or ``NO_GROUP``.
    group_of: tuple[int, ...]
    #: Per keyword: true when at least ``min_items`` items carry it.
    in_head: tuple[bool, ...]
    #: Per keyword: true when it formed its group, false when it joined one or has none.
    from_head: tuple[bool, ...]
    groups: int

    @property
    def head(self) -> int:
        return sum(self.in_head)

    @property
    def head_inside(self) -> int:
        """Head keywords whose cluster became a group."""
        return sum(self.from_head)

    @property
    def joined(self) -> int:
        """Keywords that are in a group and did not form it.

        Mostly rare keywords. A head keyword whose own cluster was too small can join
        another group's centre too, and is then counted here.
        """
        return sum(
            1
            for number, formed in zip(self.group_of, self.from_head, strict=True)
            if number != NO_GROUP and not formed
        )


def group_points(points: Vectors, item_counts: Sequence[int], settings: GroupSettings) -> Grouping:
    """Steps 4 to 6 of a build, over vectors that are already centred.

    The head is clustered, and a cluster of at least ``min_keywords`` keywords is a
    group. The centre of a group is the mean of its head vectors, weighted by item count,
    at length 1. Every keyword that is in no group then joins the group with the nearest
    centre, when its similarity to that centre is at least ``attach``. The centres are
    fixed before any keyword joins, so the order of the keywords does not matter. A
    keyword is in one group or in none.

    Groups are numbered by their first keyword in the order given.
    """
    total = len(item_counts)
    in_head = [count >= settings.min_items for count in item_counts]
    head = [position for position in range(total) if in_head[position]]

    clusters: dict[int, list[int]] = {}
    for position, number in zip(head, cluster(points[head], settings.cut), strict=True):
        clusters.setdefault(number, []).append(position)
    formed = sorted(
        (members for members in clusters.values() if len(members) >= settings.min_keywords),
        key=lambda members: members[0],
    )

    group_of = [NO_GROUP] * total
    for number, members in enumerate(formed):
        for position in members:
            group_of[position] = number
    from_head = [number != NO_GROUP for number in group_of]

    rest = [position for position in range(total) if group_of[position] == NO_GROUP]
    if formed and rest:
        weights = np.asarray(item_counts, dtype=np.float64)
        centres = np.stack([_centre(points[members], weights[members]) for members in formed])
        similarity = points[rest] @ centres.T
        nearest = similarity.argmax(axis=1)
        for row, position in enumerate(rest):
            if similarity[row, nearest[row]] >= settings.attach:
                group_of[position] = int(nearest[row])

    return Grouping(
        group_of=tuple(group_of),
        in_head=tuple(in_head),
        from_head=tuple(from_head),
        groups=len(formed),
    )


def _centre(points: Vectors, weights: Vectors) -> Vectors:
    """The mean of the rows, weighted, at length 1."""
    mean: Vectors = (points * weights[:, None]).sum(axis=0)
    norm = float(np.linalg.norm(mean))
    return mean if norm == 0.0 else mean / norm


# ----------------------------------------------------------------------------- parents


def propose(points: Vectors, grouping: Grouping, cut: float) -> list[tuple[int, ...]]:
    """Step 9 of a build: the groups that fall into one cluster at the wider ``cut``.

    The head is clustered once more, over the same centred vectors. A group is placed by
    the keywords that formed it: they sit in one cluster of the first cut, and
    average-linkage clusters nest, so the group falls whole into one wider cluster. A
    keyword that joined a group places nothing. A wider cluster that holds at least two
    groups is a proposal.

    Each proposal lists its groups by number, and the proposals come in the order of
    their first group's number.
    """
    head = [position for position, inside in enumerate(grouping.in_head) if inside]
    wider_of: dict[int, int] = {}
    for position, wider in zip(head, cluster(points[head], cut), strict=True):
        if grouping.from_head[position]:
            wider_of.setdefault(grouping.group_of[position], wider)
    together: dict[int, list[int]] = {}
    for group in sorted(wider_of):
        together.setdefault(wider_of[group], []).append(group)
    return sorted(tuple(groups) for groups in together.values() if len(groups) >= 2)


def judge_orders(
    groups: Sequence[int], item_counts: Sequence[int]
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The two orders one proposal is asked in (step 10).

    Order 1 lists the groups by item count, largest first, ties by group number. Order 2
    is the reverse. ``item_counts`` is indexed by group number.
    """
    first = tuple(sorted(groups, key=lambda group: (-item_counts[group], group)))
    return first, first[::-1]


def judge_request(groups: Sequence[Sequence[str]]) -> LLMRequest:
    """The judge call for one proposal in one order: each group's most used keywords.

    The groups are numbered from 1 in the order given, with a blank line between them.
    No group name is in it: the judge reads the keywords alone.
    """
    blocks = (
        "\n".join([f"Group {number}:", *keywords])
        for number, keywords in enumerate(groups, start=1)
    )
    return LLMRequest(
        stage=JUDGE_STAGE,
        system=_JUDGE_INSTRUCTIONS,
        user="\n\n".join(blocks),
        schema=JUDGE_SCHEMA,
    )


@dataclass(frozen=True, slots=True)
class Judgement:
    """One answer of the judge, with its numbers turned back into group numbers."""

    #: The groups the answer puts outside the common section.
    outside: frozenset[int]
    #: The name of the common section, with one space between words. Blank when none.
    label: str


def read_judgement(content: str, order: Sequence[int]) -> Judgement | None:
    """The answer to a proposal that was asked in ``order``, or ``None`` when unusable.

    The judge numbers the groups from 1 as it read them, so number ``n`` is
    ``order[n - 1]``. A number that names no group is ignored.
    """
    answer = parse_answer(content, JUDGE_SCHEMA)
    if not answer.ok or not isinstance(answer.payload, dict):
        return None
    outside = frozenset(
        order[number - 1] for number in answer.payload["outside"] if 1 <= number <= len(order)
    )
    return Judgement(outside=outside, label=" ".join(str(answer.payload["label_ru"]).split()))


@dataclass(frozen=True, slots=True)
class Parent:
    """At least two groups under one name. Groups by number, in rising order."""

    label: str
    groups: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the two answers make of one proposal (step 11)."""

    #: ``None`` when fewer than two groups stay, or when both labels are blank.
    parent: Parent | None
    #: True when the two answers put different groups outside.
    differ: bool


def keep(groups: Sequence[int], first: Judgement, second: Judgement) -> Verdict:
    """Step 11: a group stays when neither answer lists it as outside.

    A proposal with at least two groups that stay is a parent. Its name is the label of
    answer 1, or of answer 2 when the first is blank. When both are blank the proposal
    gives no parent, and that is not a failure.
    """
    stay = tuple(
        group
        for group in sorted(groups)
        if group not in first.outside and group not in second.outside
    )
    label = first.label or second.label
    parent = Parent(label=label, groups=stay) if len(stay) >= 2 and label else None
    return Verdict(parent=parent, differ=first.outside != second.outside)


def same_name(name: str) -> str:
    """What two names are compared by: casefolded, with one space between words."""
    return " ".join(name.split()).casefold()


def merge_same_names(
    parents: Sequence[Parent], names: Sequence[str | None]
) -> tuple[list[Parent], dict[int, int]]:
    """Step 12: inside one parent, groups with the same name become one group.

    ``names`` is indexed by group number. Returns the parents that are left, and for
    each group that was merged away the group that took its place: the one with the
    lowest number among those of its name. A group with no name is never merged. A
    parent left with one group is not returned, so that group has no parent. Groups with
    one name under different parents, or under none, are left as they are.
    """
    into: dict[int, int] = {}
    left: list[Parent] = []
    for parent in parents:
        first_of: dict[str, int] = {}
        kept: list[int] = []
        for group in sorted(parent.groups):
            name = names[group]
            key = same_name(name) if name else ""
            if key and key in first_of:
                into[group] = first_of[key]
                continue
            if key:
                first_of[key] = group
            kept.append(group)
        if len(kept) >= 2:
            left.append(Parent(label=parent.label, groups=tuple(kept)))
    return left, into


def merged_grouping(grouping: Grouping, into: Mapping[int, int]) -> Grouping:
    """The grouping after the merge: a keyword of a merged group is in the group that
    took it. Group numbers keep their meaning, so the numbers merged away are unused."""
    return replace(
        grouping,
        group_of=tuple(into.get(number, number) for number in grouping.group_of),
        groups=grouping.groups - len(into),
    )


def shared_names(names: Iterable[str | None]) -> tuple[int, int]:
    """How many names have more than one carrier, and how many carriers have such a name."""
    counts = Counter(same_name(name) for name in names if name)
    shared = [count for count in counts.values() if count > 1]
    return len(shared), sum(shared)


# ----------------------------------------------------------------------- an item's groups


@dataclass(frozen=True, slots=True)
class GroupShare:
    """One group of an item, with how many of the item's keywords are in it."""

    group: int
    keywords: int


@dataclass(frozen=True, slots=True)
class ItemGroups:
    """The groups of one item, with the two counts a topic needs (ADR-129).

    ``share.keywords / keywords`` is the share of the item's keywords in a group. It
    takes the place the per-value confidence of ADR-019 had for subjects, and phase 6
    sets the bar a topic asks for.
    """

    #: How many keywords the item has.
    keywords: int
    #: In the order of the item's keywords: the group of the earliest keyword first.
    groups: tuple[GroupShare, ...] = ()

    @property
    def main(self) -> int | None:
        """The group with the most of the item's keywords; on a tie, the earlier one."""
        best: GroupShare | None = None
        for share in self.groups:
            if best is None or share.keywords > best.keywords:
                best = share
        return None if best is None else best.group


def groups_of_item(keyword_groups: Sequence[int | None]) -> ItemGroups:
    """The groups of one item, from the group of each of its keywords in stored order.

    ``None`` and ``NO_GROUP`` both stand for a keyword that is in no group.
    """
    counts: dict[int, int] = {}
    for group in keyword_groups:
        if group is not None and group != NO_GROUP:
            counts[group] = counts.get(group, 0) + 1
    # A dict keeps the order of first insertion, which is the order of the keywords.
    return ItemGroups(
        keywords=len(keyword_groups),
        groups=tuple(GroupShare(group=group, keywords=count) for group, count in counts.items()),
    )


@dataclass(frozen=True, slots=True)
class Measures:
    """The three numbers the checks read, counted over the items that have a keyword."""

    #: Items with at least one keyword.
    items: int = 0
    #: Those of them with at least one keyword in a group.
    items_with_group: int = 0
    #: Those of them whose main group is the most common main group.
    largest_main_group: int = 0
    groups: int = 0

    @property
    def with_group_share(self) -> float:
        return self.items_with_group / self.items if self.items else 0.0

    @property
    def main_group_share(self) -> float:
        return self.largest_main_group / self.items if self.items else 0.0

    def enough_with_group(self, checks: Checks) -> bool:
        return self.items > 0 and self.with_group_share >= checks.min_items_with_group

    def no_group_too_large(self, checks: Checks) -> bool:
        return self.items > 0 and self.main_group_share <= checks.max_main_group_share

    def enough_groups(self, checks: Checks) -> bool:
        return self.groups >= checks.min_groups

    def passes(self, checks: Checks) -> bool:
        return (
            self.enough_with_group(checks)
            and self.no_group_too_large(checks)
            and self.enough_groups(checks)
        )


def measure(items: Iterable[ItemGroups], groups: int) -> Measures:
    """Count the items with a group and the largest main group."""
    total = with_group = 0
    mains: Counter[int] = Counter()
    for item in items:
        if not item.keywords:
            continue
        total += 1
        main = item.main
        if main is not None:
            with_group += 1
            mains[main] += 1
    return Measures(
        items=total,
        items_with_group=with_group,
        largest_main_group=max(mains.values(), default=0),
        groups=groups,
    )


def _measure_grouping(grouping: Grouping, items: Iterable[Sequence[int]]) -> Measures:
    """``measure`` for a grouping that is still in memory: items as keyword positions."""
    return measure(
        (groups_of_item([grouping.group_of[position] for position in item]) for item in items),
        grouping.groups,
    )


# ------------------------------------------------------------------------------- sweep


@dataclass(frozen=True, slots=True)
class CutLine:
    """What one cut would give."""

    cut: float
    grouping: Grouping
    measures: Measures


def sweep_cuts(
    points: Vectors,
    item_counts: Sequence[int],
    items: Sequence[Sequence[int]],
    settings: GroupSettings,
    cuts: Sequence[float] = SWEEP_CUTS,
) -> list[CutLine]:
    """Group the same keywords once per cut, each time from nothing."""
    lines = []
    for cut in cuts:
        at_cut = GroupSettings(
            min_items=settings.min_items,
            min_keywords=settings.min_keywords,
            attach=settings.attach,
            cut=cut,
        )
        grouping = group_points(points, item_counts, at_cut)
        lines.append(
            CutLine(cut=cut, grouping=grouping, measures=_measure_grouping(grouping, items))
        )
    return lines


def best_cut(lines: Sequence[CutLine]) -> float | None:
    """The cut with the most groups; the larger cut on a tie. ``None`` when no cut gives one."""
    with_groups = [line for line in lines if line.grouping.groups]
    if not with_groups:
        return None
    return max(with_groups, key=lambda line: (line.grouping.groups, line.cut)).cut


# ------------------------------------------------------------------------- the database


@dataclass(frozen=True, slots=True)
class _InUse:
    """The keywords that at least one item carries, in code-point order of their text.

    The order is fixed here so that a group's number does not depend on row ids.
    """

    ids: tuple[int, ...]
    texts: tuple[str, ...]
    #: Per keyword: how many items carry it.
    item_counts: tuple[int, ...]
    #: Per item, by ``news.id``: the positions of its keywords, in stored order.
    items: Mapping[int, tuple[int, ...]]
    #: Positions whose stored vector is missing or carries another label.
    missing: tuple[int, ...]
    #: One row per keyword. A row of a missing vector is zeros until it is embedded.
    vectors: Vectors


async def _read_in_use(session: AsyncSession, label: str) -> _InUse:
    rows = (
        await session.execute(
            select(Keyword.id, Keyword.text, Keyword.embedding, Keyword.embedding_model).where(
                select(NewsKeyword.news_id).where(NewsKeyword.keyword_id == Keyword.id).exists()
            )
        )
    ).all()
    rows = sorted(rows, key=lambda row: row[1])
    position_of = {keyword_id: position for position, (keyword_id, *_rest) in enumerate(rows)}

    links = (
        await session.execute(
            select(NewsKeyword.news_id, NewsKeyword.keyword_id).order_by(
                NewsKeyword.news_id, NewsKeyword.idx
            )
        )
    ).all()
    items: dict[int, list[int]] = {}
    item_counts = [0] * len(rows)
    for news_id, keyword_id in links:
        position = position_of[keyword_id]
        items.setdefault(news_id, []).append(position)
        item_counts[position] += 1

    vectors = np.zeros((len(rows), EMBEDDING_DIM), dtype=np.float64)
    missing = []
    for position, (_id, _text, embedding, model) in enumerate(rows):
        if embedding is None or model != label:
            missing.append(position)
        else:
            vectors[position] = np.asarray(embedding, dtype=np.float64)
    return _InUse(
        ids=tuple(row[0] for row in rows),
        texts=tuple(row[1] for row in rows),
        item_counts=tuple(item_counts),
        items={news_id: tuple(positions) for news_id, positions in items.items()},
        missing=tuple(missing),
        vectors=vectors,
    )


@dataclass(slots=True)
class _Embedded:
    """What embedding the missing keywords did."""

    count: int = 0
    device: str | None = None
    duration_s: float = 0.0
    #: Why a batch of vectors could not be used, when one could not.
    bad_reason: str | None = None


class _Vectoriser:
    """Gives the keywords with no vector under the label theirs. Shared by build and sweep."""

    def __init__(
        self,
        session: AsyncSession,
        config: KeywordsConfig,
        embedder_config: EmbedderConfig,
        load: Callable[[], Embedder],
        clock: Callable[[], float],
    ) -> None:
        self._session = session
        self._config = config
        self._embedder_config = embedder_config
        self._load = load
        self._clock = clock

    @property
    def label(self) -> str:
        return self._config.label(self._embedder_config.label)

    async def embed_missing(self, in_use: _InUse, *, store: bool) -> _Embedded:
        """Embed every missing keyword into ``in_use.vectors``, in batches.

        The model is loaded only when something is missing, so a build with nothing to
        embed does not need the ``embed`` extra for this step. A batch with an unusable
        vector stops the work and nothing of that batch is used, as in ``embed run``.
        With ``store`` each batch is written and committed; a sweep stores nothing.
        """
        done = _Embedded()
        if not in_use.missing:
            return done
        embedder = self._load()
        if embedder.label != self._embedder_config.label:
            raise ValueError(
                f"the embedder is {embedder.label!r}, "
                f"and the config says {self._embedder_config.label!r}"
            )
        done.device = embedder.device
        started = self._clock()
        try:
            for batch in batched(in_use.missing, self._embedder_config.batch_size):
                vectors = embedder.embed(
                    [in_use.texts[position] for position in batch],
                    instruction=self._config.vector_instruction,
                )
                reason = unusable_reason(vectors, expected=len(batch))
                if reason is not None:
                    done.bad_reason = reason
                    break
                for position, vector in zip(batch, vectors, strict=True):
                    in_use.vectors[position] = np.asarray(vector, dtype=np.float64)
                if store:
                    await self._store([in_use.ids[position] for position in batch], vectors)
                done.count += len(batch)
        finally:
            done.duration_s = self._clock() - started
        return done

    async def _store(self, ids: Sequence[int], vectors: Sequence[Sequence[float]]) -> None:
        """One ``UPDATE`` by id for the batch, then a commit. The vector is not centred."""
        data = values(
            column("id", BigInteger), column("embedding", Vector(EMBEDDING_DIM)), name="data"
        ).data(
            [(keyword_id, list(vector)) for keyword_id, vector in zip(ids, vectors, strict=True)]
        )
        await self._session.execute(
            update(Keyword)
            .where(Keyword.id == data.c.id)
            .values(
                embedding=cast(data.c.embedding, Vector(EMBEDDING_DIM)),
                embedding_model=self.label,
            )
        )
        await self._session.commit()


async def item_groups(
    session: AsyncSession, news_ids: Sequence[int] | None = None
) -> dict[int, ItemGroups]:
    """For each item that has a keyword: its groups, read by a join (ADR-129).

    Nothing is stored per item, so this is the one way to ask. Keyed by ``news.id``. An
    item with no keyword is not in the result: it has no group until its post is
    canonicalized again.
    """
    query = (
        select(NewsKeyword.news_id, KeywordGroupMember.group_id)
        .outerjoin(KeywordGroupMember, KeywordGroupMember.keyword_id == NewsKeyword.keyword_id)
        .order_by(NewsKeyword.news_id, NewsKeyword.idx)
    )
    if news_ids is not None:
        query = query.where(NewsKeyword.news_id.in_(list(news_ids)))
    by_item: dict[int, list[int | None]] = {}
    for news_id, group_id in (await session.execute(query)).all():
        by_item.setdefault(news_id, []).append(group_id)
    return {news_id: groups_of_item(groups) for news_id, groups in by_item.items()}


# ------------------------------------------------------------------------------ report


@dataclass(slots=True)
class BuildReport:
    """What one build did, in the numbers of the four report lines."""

    label: str
    cut: float
    checks: Checks
    in_use: int = 0
    deleted: int = 0
    embedded: int = 0
    #: ``None`` when no keyword needed a vector: no model was loaded.
    device: str | None = None
    embed_duration_s: float = 0.0
    #: Seconds for the centring, the clustering, the joining and the write.
    group_duration_s: float = 0.0
    name_duration_s: float = 0.0
    #: Why a batch of vectors could not be used. The build stops there, with no groups.
    bad_reason: str | None = None
    groups: int = 0
    head: int = 0
    head_inside: int = 0
    joined: int = 0
    measures: Measures = field(default_factory=Measures)
    #: Naming calls that reached the model.
    calls: int = 0
    names_from_cache: int = 0
    #: Naming calls that failed, or answered with no usable name.
    names_failed: int = 0
    #: Groups that were not asked about, because the dollar ceiling was reached first.
    names_not_asked: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The table cost of the charged calls against what OpenRouter billed (ADR-146).
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False

    # The parents (ADR-134 to ADR-136). ``groups`` above counts the groups at the cut,
    # before the merge; ``measures`` is counted on the groups as written, after it.
    parents_cut: float = 0.0
    proposals: int = 0
    #: Parents written, and the groups in them: both after the merge.
    parents: int = 0
    parent_groups: int = 0
    #: Proposals whose two answers put different groups outside.
    answers_differ: int = 0
    #: Groups that became part of another group of the same name.
    merged_away: int = 0
    #: Names that more than one parent carries, and the parents that carry one.
    parent_names_shared: int = 0
    parents_sharing: int = 0
    #: Names that more than one group still carries, and the groups that carry one.
    group_names_shared: int = 0
    groups_sharing: int = 0
    #: Judge calls that reached the model, and those that failed or gave no usable answer.
    judge_calls: int = 0
    judge_calls_failed: int = 0
    #: Proposals with no verdict because a call failed, and because of the ceiling.
    proposals_failed: int = 0
    proposals_not_asked: int = 0
    judge_duration_s: float = 0.0

    @property
    def groups_left(self) -> int:
        """The groups as written, after the merge."""
        return self.groups - self.merged_away

    @property
    def ok(self) -> bool:
        """False when a check fails, a name or a judge call failed, the ceiling stopped
        the build or a vector was unusable. The work done is committed in every case."""
        return (
            self.bad_reason is None
            and self.measures.passes(self.checks)
            and not self.names_failed
            and not self.proposals_failed
            and not self.proposals_not_asked
            and not self.budget_exceeded
        )


@dataclass(slots=True)
class CutSweepReport:
    """What ``--sweep`` found. Nothing was written and no model was asked for a name."""

    label: str
    in_use: int = 0
    embedded: int = 0
    device: str | None = None
    embed_duration_s: float = 0.0
    bad_reason: str | None = None
    lines: list[CutLine] = field(default_factory=list)

    @property
    def best(self) -> float | None:
        return best_cut(self.lines)

    @property
    def ok(self) -> bool:
        return self.bad_reason is None


# --------------------------------------------------------------------------------- run


def name_request(keywords: Sequence[str]) -> LLMRequest:
    """The naming call for one group: its most used keywords, one per line."""
    return LLMRequest(
        stage=STAGE,
        system=_NAMER_INSTRUCTIONS,
        user="\n".join(keywords),
        schema=NAME_SCHEMA,
    )


def _members_of(grouping: Grouping) -> dict[int, list[int]]:
    """The positions of each group's keywords, by group number, in the order of the build."""
    members: dict[int, list[int]] = {}
    for position, number in enumerate(grouping.group_of):
        if number != NO_GROUP:
            members.setdefault(number, []).append(position)
    return members


def _items_of(in_use: _InUse, grouping: Grouping) -> dict[int, set[int]]:
    """The items that carry a keyword of each group, by group number."""
    items: dict[int, set[int]] = {}
    for news_id, positions in in_use.items.items():
        for position in positions:
            number = grouping.group_of[position]
            if number != NO_GROUP:
                items.setdefault(number, set()).add(news_id)
    return items


def _most_used(in_use: _InUse, positions: Sequence[int], limit: int) -> list[str]:
    """The ``limit`` most used keywords among ``positions``; ties in code-point order."""
    ranked = sorted(positions, key=lambda position: (-in_use.item_counts[position], position))
    return [in_use.texts[position] for position in ranked[:limit]]


class Build:
    """Runs one build: clean, embed, centre, head, cluster, join, write, name; then the
    parents: propose, judge, keep, merge, write; then check.

    The local model is loaded only when a keyword needs a vector. The naming calls and
    the judge calls go through the provider it is given, which the command wraps in the
    cache. So a group whose most used keywords did not change is named for free, and a
    proposal whose two prompts did not change is judged for free.

    Between the write of the groups and the write of the parents the database holds the
    new groups with no parent and no merge. Nothing may read the tables then.
    """

    def __init__(
        self,
        session: AsyncSession,
        provider: LLMProvider,
        config: KeywordsConfig,
        embedder_config: EmbedderConfig,
        load: Callable[[], Embedder],
        *,
        routing: Routing | None = None,
        max_usd: Decimal | None = None,
        now: datetime | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._provider = provider
        self._config = config
        self._budget = CostBudget.from_routing(routing or Routing.load(), max_usd)
        self._now = now
        self._clock = clock
        self._vectoriser = _Vectoriser(session, config, embedder_config, load, clock)

    def _moment(self) -> datetime:
        return self._now or datetime.now(UTC)

    async def run(self) -> BuildReport:
        report = BuildReport(
            label=self._vectoriser.label,
            cut=self._config.groups.cut,
            checks=self._config.checks,
            parents_cut=self._config.parents.cut,
        )
        report.deleted = await self._clean()

        in_use = await _read_in_use(self._session, report.label)
        report.in_use = len(in_use.ids)
        embedded = await self._vectoriser.embed_missing(in_use, store=True)
        report.embedded, report.device = embedded.count, embedded.device
        report.embed_duration_s = embedded.duration_s
        if embedded.bad_reason is not None:
            report.bad_reason = embedded.bad_reason
            return report

        started = self._clock()
        points = centred(in_use.vectors)
        grouping = group_points(points, in_use.item_counts, self._config.groups)
        members, items = _members_of(grouping), _items_of(in_use, grouping)
        group_ids = await self._write(in_use, grouping, members, items)
        report.groups, report.head = grouping.groups, grouping.head
        report.head_inside, report.joined = grouping.head_inside, grouping.joined
        report.group_duration_s = self._clock() - started

        started = self._clock()
        names = await self._name(in_use, members, group_ids, report)
        report.name_duration_s = self._clock() - started

        started = self._clock()
        proposals = propose(points, grouping, self._config.parents.cut)
        report.proposals = len(proposals)
        item_counts = [len(items.get(number, ())) for number in range(grouping.groups)]
        judged = await self._judge(in_use, members, item_counts, proposals, report)
        parents, into = merge_same_names(judged, names)
        merged = merged_grouping(grouping, into)
        await self._write_parents(in_use, merged, group_ids, parents, into)
        report.judge_duration_s = self._clock() - started

        report.parents = len(parents)
        report.parent_groups = sum(len(parent.groups) for parent in parents)
        report.merged_away = len(into)
        report.parent_names_shared, report.parents_sharing = shared_names(
            parent.label for parent in parents
        )
        report.group_names_shared, report.groups_sharing = shared_names(
            name for number, name in enumerate(names) if number not in into
        )
        # The checks are counted on the groups as written, after the merge.
        report.measures = _measure_grouping(merged, in_use.items.values())
        return report

    async def _clean(self) -> int:
        """Delete each keyword that no item uses. Its group row goes by cascade."""
        unused = ~(select(NewsKeyword.news_id).where(NewsKeyword.keyword_id == Keyword.id).exists())
        deleted = await self._session.execute(delete(Keyword).where(unused).returning(Keyword.id))
        count = len(deleted.scalars().all())
        await self._session.commit()
        return count

    async def _write(
        self,
        in_use: _InUse,
        grouping: Grouping,
        members: Mapping[int, Sequence[int]],
        items: Mapping[int, set[int]],
    ) -> list[int]:
        """Replace every row of the group tables in one transaction (step 7).

        The parents of the build before go here too, so a build that finds none leaves
        none. Returns the new ``keyword_groups.id`` of each group, by group number. The
        ids come from the sequence, so they are new at every build.
        """
        await self._session.execute(delete(KeywordGroupMember))
        await self._session.execute(delete(KeywordGroup))
        await self._session.execute(delete(KeywordParent))
        now = self._moment()
        rows = [
            KeywordGroup(
                keyword_count=len(members[number]),
                item_count=len(items.get(number, ())),
                created_at=now,
            )
            for number in range(grouping.groups)
        ]
        self._session.add_all(rows)
        await self._session.flush()
        self._session.add_all(
            [
                KeywordGroupMember(
                    keyword_id=in_use.ids[position],
                    group_id=rows[number].id,
                    from_head=grouping.from_head[position],
                )
                for number in range(grouping.groups)
                for position in members[number]
            ]
        )
        await self._session.commit()
        return [row.id for row in rows]

    def _charge(self, result: LLMResult, report: BuildReport) -> None:
        """Count one call of either stage against the dollar ceiling and in the report."""
        try:
            self._budget.charge(result.cost_usd)
        except BudgetExceeded as exc:
            report.budget_exceeded = True
            log.warning("keywords_budget_exceeded", spent=str(exc.spent), budget=str(exc.budget))
        report.cost_usd = self._budget.spent
        report.billed.add(result)
        if not result.from_cache:
            report.calls += 1

    async def _name(
        self,
        in_use: _InUse,
        members: Mapping[int, Sequence[int]],
        group_ids: Sequence[int],
        report: BuildReport,
    ) -> list[str | None]:
        """Ask the model for each group's name, one call at a time (step 8).

        Every call gets an ``llm_calls`` row and counts against the dollar ceiling. A
        failed call leaves the name empty: the build counts it, and the next build asks
        again, because a failure is never cached. At the ceiling no further call starts.
        Returns the name of each group, by group number, ``None`` where it has none.
        """
        names: list[str | None] = []
        for number, group_id in enumerate(group_ids):
            if report.budget_exceeded:
                report.names_not_asked += 1
                names.append(None)
                continue
            request = name_request(_most_used(in_use, members[number], NAMED_KEYWORDS))
            result = await self._provider.complete(request)
            await record_calls(self._session, [result], "keyword_groups", group_id)
            self._charge(result, report)

            name = _name_of(result.content) if result.ok else None
            names.append(name)
            if name is None:
                report.names_failed += 1
                log.warning("keywords_name_failed", group_id=group_id, error=result.error)
            else:
                if result.from_cache:
                    report.names_from_cache += 1
                await self._session.execute(
                    update(KeywordGroup).where(KeywordGroup.id == group_id).values(label_ru=name)
                )
            await self._session.commit()
        return names

    async def _judge(
        self,
        in_use: _InUse,
        members: Mapping[int, Sequence[int]],
        item_counts: Sequence[int],
        proposals: Sequence[tuple[int, ...]],
        report: BuildReport,
    ) -> list[Parent]:
        """Ask the judge about each proposal twice, and keep what both answers keep
        (steps 10 and 11).

        The two calls of one proposal start together, and the proposals go one at a
        time. Every call gets an ``llm_calls`` row with no ``ref_id``, because a rejected
        proposal has no row to point at, and counts against the dollar ceiling. At the
        ceiling no judge call starts. A proposal with a failed call, or one the ceiling
        left unasked, gives no parent: the build counts it, and the next build asks
        again.
        """
        limit = self._config.parents.judge_keywords
        parents: list[Parent] = []
        for groups in proposals:
            words = {group: _most_used(in_use, members[group], limit) for group in groups}
            first_words = [words[group][0] for group in groups]
            if report.budget_exceeded:
                report.proposals_not_asked += 1
                log.warning(
                    "keywords_proposal_not_judged", reason="the dollar ceiling", groups=first_words
                )
                continue
            orders = judge_orders(groups, item_counts)
            results = await self._provider.complete_many(
                [judge_request([words[group] for group in order]) for order in orders]
            )
            await record_calls(self._session, results, "keyword_parents")
            for result in results:
                self._charge(result, report)
                if not result.from_cache:
                    report.judge_calls += 1
            await self._session.commit()

            first, second = (
                read_judgement(result.content, order) if result.ok else None
                for result, order in zip(results, orders, strict=True)
            )
            if first is None or second is None:
                report.judge_calls_failed += (first is None) + (second is None)
                report.proposals_failed += 1
                log.warning(
                    "keywords_proposal_not_judged",
                    reason="a call failed",
                    groups=first_words,
                    errors=[result.error for result in results if not result.ok],
                )
                continue
            verdict = keep(groups, first, second)
            if verdict.differ:
                report.answers_differ += 1
            if verdict.parent is not None:
                parents.append(verdict.parent)
        return parents

    async def _write_parents(
        self,
        in_use: _InUse,
        merged: Grouping,
        group_ids: Sequence[int],
        parents: Sequence[Parent],
        into: Mapping[int, int],
    ) -> None:
        """Write the merge and the parents in one transaction (step 13).

        The members of a merged group move to the group that took it, the emptied rows
        go, and the two counts of that group are counted again. Then the parents are
        inserted and each of their groups gets its ``parent_id``.
        """
        if not parents and not into:
            return
        members, items = _members_of(merged), _items_of(in_use, merged)
        for source, target in into.items():
            await self._session.execute(
                update(KeywordGroupMember)
                .where(KeywordGroupMember.group_id == group_ids[source])
                .values(group_id=group_ids[target])
            )
        if into:
            await self._session.execute(
                delete(KeywordGroup).where(
                    KeywordGroup.id.in_([group_ids[source] for source in into])
                )
            )
        for target in sorted(set(into.values())):
            await self._session.execute(
                update(KeywordGroup)
                .where(KeywordGroup.id == group_ids[target])
                .values(keyword_count=len(members[target]), item_count=len(items.get(target, ())))
            )

        now = self._moment()
        rows = [
            KeywordParent(
                label_ru=parent.label,
                group_count=len(parent.groups),
                item_count=len(set().union(*(items.get(group, set()) for group in parent.groups))),
                created_at=now,
            )
            for parent in parents
        ]
        self._session.add_all(rows)
        await self._session.flush()
        for row, parent in zip(rows, parents, strict=True):
            await self._session.execute(
                update(KeywordGroup)
                .where(KeywordGroup.id.in_([group_ids[group] for group in parent.groups]))
                .values(parent_id=row.id)
            )
        await self._session.commit()


def _name_of(content: str) -> str | None:
    """The name in an answer, or ``None`` when the answer holds no usable one."""
    answer = parse_answer(content, NAME_SCHEMA)
    if not answer.ok or not isinstance(answer.payload, dict):
        return None
    name = " ".join(str(answer.payload.get("label_ru", "")).split())
    return name or None


class CutSweep:
    """Runs ``--sweep``: what each cut would give. It writes nothing and asks nothing.

    A keyword with no vector under the label is embedded in memory for this run only, so
    the sweep can come before the first build.
    """

    def __init__(
        self,
        session: AsyncSession,
        config: KeywordsConfig,
        embedder_config: EmbedderConfig,
        load: Callable[[], Embedder],
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._config = config
        self._vectoriser = _Vectoriser(session, config, embedder_config, load, clock)

    async def run(self) -> CutSweepReport:
        report = CutSweepReport(label=self._vectoriser.label)
        in_use = await _read_in_use(self._session, report.label)
        report.in_use = len(in_use.ids)
        embedded = await self._vectoriser.embed_missing(in_use, store=False)
        report.embedded, report.device = embedded.count, embedded.device
        report.embed_duration_s = embedded.duration_s
        if embedded.bad_reason is not None:
            report.bad_reason = embedded.bad_reason
            return report
        report.lines = sweep_cuts(
            centred(in_use.vectors),
            in_use.item_counts,
            list(in_use.items.values()),
            self._config.groups,
        )
        return report
