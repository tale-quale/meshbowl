"""`keywords build`: the groups of keywords, and the command around them.

Two kinds of test. The first kind gives arrays to the functions that compute and needs no
database: that is where the clustering rules live. The second kind runs a build against the
committed fixture snapshot, with `FakeEmbedder` for the vectors and `FakeProvider` for the
names. No test calls a real model, except the one at the bottom that carries the marker
`model` and runs only with `uv run pytest -m model` (ADR-104).

Every vector is set by hand, so each test chooses its similarities. An area is one axis of
the space, and a keyword of that area leans on its axis and on one axis of its own.

The clustering needs `scikit-learn`, which comes with the `embed` extra. Without it this
module is skipped, and the skip names the command that installs it.
"""

from __future__ import annotations

import hashlib
import math
import random
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
import pytest_asyncio
import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.cli import _print_keywords, _print_sweep_cuts, build_parser, cmd_keywords_build
from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.base import Base
from meshbowl.db.models import (
    Keyword,
    KeywordGroup,
    KeywordGroupMember,
    LLMCall,
    News,
    NewsKeyword,
    Post,
)
from meshbowl.llm.base import LLMRequest, LLMResult, LLMUsage
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.routing import Routing
from meshbowl.pipeline import keywords as kw
from meshbowl.pipeline.canonicalizer import MAX_KEYWORDS_PER_ITEM
from meshbowl.pipeline.corpus import CORPUS_ROOT, Snapshot, load_snapshot
from meshbowl.pipeline.embedder import (
    Embedder,
    EmbedderConfig,
    EmbedderUnavailable,
    SentenceTransformerEmbedder,
    unusable_reason,
)
from meshbowl.pipeline.keywords import (
    NO_GROUP,
    Build,
    BuildReport,
    Checks,
    CutLine,
    CutSweep,
    CutSweepReport,
    GroupSettings,
    ItemGroups,
    KeywordsConfig,
    Measures,
    best_cut,
    centred,
    cluster,
    group_points,
    groups_of_item,
    item_groups,
    measure,
    name_request,
    sweep_cuts,
)
from tests.conftest import FAKE_EMBEDDER_LABEL, FakeAnswer, FakeEmbedder, FakeProvider

pytest.importorskip(
    "sklearn", reason="the clustering needs the `embed` extra: uv sync --extra embed"
)

FIXTURE_SNAPSHOT = "fixture_2026-09-21_2026-09-24"

SETTINGS = GroupSettings(min_items=3, min_keywords=3, attach=0.40, cut=0.80)

INSTRUCTION = "Instruct: name the topic area\nQuery: "
EMBEDDER_CONFIG = EmbedderConfig(
    model="fake/embedder", revision="0123456789abcdef0123", batch_size=4
)

#: Bars the fixture groups pass. Each check test raises one of them.
EASY = Checks(min_items_with_group=0.6, max_main_group_share=0.5, min_groups=2)


def config(
    *, instruction: str = INSTRUCTION, cut: float = 0.80, checks: Checks = EASY
) -> KeywordsConfig:
    return KeywordsConfig(
        max_per_item=15,
        vector_instruction=instruction,
        groups=GroupSettings(min_items=3, min_keywords=3, attach=0.40, cut=cut),
        checks=checks,
    )


# ------------------------------------------------------------------------------ vectors


def axis(number: int) -> np.ndarray:
    vector = np.zeros(EMBEDDING_DIM)
    vector[number] = 1.0
    return vector


def leaning(area: int, own: int, weight: float = 0.9) -> list[float]:
    """A unit vector: `weight` of it on the axis of its area, the rest on an axis of its own."""
    vector = weight * axis(area) + math.sqrt(1.0 - weight * weight) * axis(own)
    return [float(number) for number in vector]


def rows(*vectors: Sequence[float]) -> np.ndarray:
    return np.asarray(vectors, dtype=np.float64)


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    return float(np.dot(np.asarray(left), np.asarray(right)))


# -------------------------------------------------------------------------- the centring


def test_centring_removes_the_mean_and_keeps_every_row_at_length_one() -> None:
    plain = rows(leaning(0, 10), leaning(0, 11), leaning(1, 12), leaning(1, 13))

    moved = centred(plain)

    assert np.allclose(np.linalg.norm(moved, axis=1), 1.0)
    # Two words of one area stay near, and two of different areas now point apart.
    assert cosine(plain[0], plain[2]) == pytest.approx(0.0)
    assert cosine(moved[0], moved[1]) > 0.5
    assert cosine(moved[0], moved[2]) < -0.5
    # The rows given are not changed.
    assert np.allclose(np.linalg.norm(plain, axis=1), 1.0)
    assert cosine(plain[0], plain[1]) == pytest.approx(0.81)


def test_plain_vectors_with_a_shared_part_are_far_nearer_than_centred_ones() -> None:
    """Why the mean is removed: a part every keyword shares makes unrelated words near."""
    shared = axis(500)
    plain = rows(*(np.asarray(leaning(area, 10 + area)) + shared for area in range(4)))
    plain /= np.linalg.norm(plain, axis=1, keepdims=True)

    moved = centred(plain)

    assert cosine(plain[0], plain[1]) == pytest.approx(0.5)
    assert cosine(moved[0], moved[1]) < 0.0


def test_a_row_on_the_mean_stays_the_zero_vector() -> None:
    moved = centred(rows(leaning(0, 10)))

    assert not np.isnan(moved).any()
    assert np.allclose(moved, 0.0)
    assert centred(np.zeros((0, EMBEDDING_DIM))).shape == (0, EMBEDDING_DIM)


# ------------------------------------------------------------------------ the grouping

#: Three keywords of one area, each on three items or more: a head that forms a group.
GAMES = (leaning(0, 10), leaning(0, 11), leaning(0, 12))
#: Two keywords of another area. Near each other, and one too few for a group.
MONEY = (leaning(1, 13), leaning(1, 14))


def test_head_keywords_with_near_vectors_form_a_group_and_a_cluster_of_two_forms_none() -> None:
    grouping = group_points(rows(*GAMES, *MONEY), [5, 4, 3, 3, 3], SETTINGS)

    assert grouping.groups == 1
    assert grouping.group_of == (0, 0, 0, NO_GROUP, NO_GROUP)
    assert grouping.in_head == (True, True, True, True, True)
    assert grouping.from_head == (True, True, True, False, False)
    assert (grouping.head, grouping.head_inside, grouping.joined) == (5, 3, 0)


def test_a_keyword_on_fewer_items_than_the_head_needs_forms_no_group() -> None:
    """The third keyword is on two items, so the head holds two of the area: no group."""
    grouping = group_points(rows(*GAMES), [5, 4, 2], SETTINGS)

    assert grouping.groups == 0
    assert grouping.in_head == (True, True, False)
    assert set(grouping.group_of) == {NO_GROUP}


def test_a_rare_keyword_near_a_centre_joins_it_and_a_far_one_stays_out() -> None:
    near = leaning(0, 20, weight=0.7)
    far = leaning(0, 21, weight=0.3)
    other = leaning(2, 22)

    grouping = group_points(rows(*GAMES, near, far, other), [5, 4, 3, 1, 1, 2], SETTINGS)

    assert grouping.group_of == (0, 0, 0, 0, NO_GROUP, NO_GROUP)
    # The one that joined did not form the group.
    assert grouping.from_head == (True, True, True, False, False, False)
    assert (grouping.head_inside, grouping.joined) == (3, 1)


def test_a_head_keyword_of_a_small_cluster_can_join_another_groups_centre() -> None:
    """In the head, alone in its cluster at this cut, and still near enough to join."""
    loose = leaning(0, 20, weight=0.5)
    points = rows(*GAMES, loose)
    tight = GroupSettings(min_items=3, min_keywords=3, attach=0.40, cut=0.30)

    grouping = group_points(points, [5, 4, 3, 3], tight)

    assert grouping.group_of == (0, 0, 0, 0)
    assert grouping.in_head == (True, True, True, True)
    assert grouping.from_head == (True, True, True, False)
    assert (grouping.head, grouping.head_inside, grouping.joined) == (4, 3, 1)


def test_the_order_of_the_keywords_does_not_change_the_groups() -> None:
    names = ["a1", "a2", "a3", "b1", "b2", "b3", "near", "far", "pair1", "pair2"]
    vectors = [
        *GAMES,
        leaning(3, 30),
        leaning(3, 31),
        leaning(3, 32),
        leaning(0, 20, weight=0.7),
        leaning(0, 21, weight=0.3),
        *MONEY,
    ]
    counts = [5, 4, 3, 6, 3, 3, 1, 1, 3, 3]

    def partition(order: Sequence[int]) -> set[frozenset[str]]:
        grouping = group_points(
            rows(*(vectors[position] for position in order)),
            [counts[position] for position in order],
            SETTINGS,
        )
        groups: dict[int, set[str]] = {}
        for position, number in zip(order, grouping.group_of, strict=True):
            if number != NO_GROUP:
                groups.setdefault(number, set()).add(names[position])
        return {frozenset(members) for members in groups.values()}

    straight = list(range(len(names)))
    expected = {frozenset({"a1", "a2", "a3", "near"}), frozenset({"b1", "b2", "b3"})}
    assert partition(straight) == expected
    rng = random.Random(7)
    for _ in range(5):
        shuffled = straight[:]
        rng.shuffle(shuffled)
        assert partition(shuffled) == expected


def test_groups_are_numbered_by_their_first_keyword_in_the_order_given() -> None:
    films = (leaning(3, 30), leaning(3, 31), leaning(3, 32))

    grouping = group_points(rows(films[0], *GAMES, *films[1:]), [3] * 6, SETTINGS)

    assert grouping.group_of == (0, 1, 1, 1, 0, 0)


def test_the_centre_of_a_group_is_weighted_by_item_count() -> None:
    """One keyword on 100 items pulls the centre to itself, and the rare keyword misses it."""
    wide = [float(number) for number in axis(0)]
    side = [float(number) for number in 0.6 * axis(0) + 0.8 * axis(1)]
    side_too = [float(number) for number in 0.6 * axis(0) + 0.79 * axis(1) + 0.1 * axis(2)]
    side_too = [number / math.sqrt(sum(n * n for n in side_too)) for number in side_too]
    rare = [float(number) for number in 0.3 * axis(0) + math.sqrt(1 - 0.09) * axis(1)]
    points = rows(wide, side, side_too, rare)

    even = group_points(points, [3, 3, 3, 1], SETTINGS)
    pulled = group_points(points, [100, 3, 3, 1], SETTINGS)

    assert even.group_of == (0, 0, 0, 0)
    assert pulled.group_of == (0, 0, 0, NO_GROUP)


def test_fewer_than_two_head_keywords_give_no_group() -> None:
    assert cluster(rows(leaning(0, 10)), 0.8) == [0]
    assert cluster(np.zeros((0, EMBEDDING_DIM)), 0.8) == []

    grouping = group_points(rows(*GAMES), [5, 1, 1], SETTINGS)

    assert (grouping.groups, grouping.head) == (0, 1)


def test_a_smaller_cut_splits_what_a_larger_cut_joins() -> None:
    """The cut is a cosine distance: two rows merge while they are nearer than it."""
    apart = rows(leaning(0, 10, weight=0.6), leaning(0, 11, weight=0.6), leaning(0, 12, weight=0.6))

    assert cosine(apart[0], apart[1]) == pytest.approx(0.36)
    assert len(set(cluster(apart, 0.80))) == 1
    assert len(set(cluster(apart, 0.50))) == 3


# -------------------------------------------------------------------- an item's groups


def test_the_groups_of_an_item_carry_the_two_counts_in_keyword_order() -> None:
    item = groups_of_item([7, None, 3, 7, NO_GROUP, 7])

    assert item.keywords == 6
    assert [(share.group, share.keywords) for share in item.groups] == [(7, 3), (3, 1)]
    assert item.main == 7


def test_on_a_tie_the_main_group_is_the_group_of_the_earlier_keyword() -> None:
    assert groups_of_item([3, 7, 7, 3]).main == 3
    assert groups_of_item([7, 3, 3, 7]).main == 7
    # Not the earlier group number, and not the later keyword.
    assert groups_of_item([None, 9, 2]).main == 9


def test_an_item_with_no_keyword_in_a_group_has_no_main_group() -> None:
    assert groups_of_item([None, None]) == ItemGroups(keywords=2)
    assert groups_of_item([None, None]).main is None
    assert groups_of_item([]) == ItemGroups(keywords=0)


# --------------------------------------------------------------------------- the checks

BARS = Checks(min_items_with_group=0.85, max_main_group_share=0.40, min_groups=8)


def items_with_main(*mains: int | None) -> list[ItemGroups]:
    return [groups_of_item([main]) for main in mains]


def test_the_measures_count_only_the_items_that_have_a_keyword() -> None:
    items = [*items_with_main(1, 1, 2, None), groups_of_item([]), groups_of_item([])]

    measures = measure(items, groups=2)

    assert measures == Measures(items=4, items_with_group=3, largest_main_group=2, groups=2)
    assert measures.with_group_share == pytest.approx(0.75)
    assert measures.main_group_share == pytest.approx(0.5)


def test_measures_of_nothing_are_zero_and_pass_no_check() -> None:
    measures = measure([], groups=0)

    assert (measures.with_group_share, measures.main_group_share) == (0.0, 0.0)
    assert not measures.enough_with_group(BARS)
    assert not measures.no_group_too_large(BARS)
    assert not measures.enough_groups(BARS)
    assert not measures.passes(BARS)


@pytest.mark.parametrize(
    ("measures", "with_group", "not_too_large", "groups"),
    [
        (
            Measures(items=100, items_with_group=85, largest_main_group=40, groups=8),
            True,
            True,
            True,
        ),
        (
            Measures(items=100, items_with_group=84, largest_main_group=40, groups=8),
            False,
            True,
            True,
        ),
        (
            Measures(items=100, items_with_group=85, largest_main_group=41, groups=8),
            True,
            False,
            True,
        ),
        (
            Measures(items=100, items_with_group=85, largest_main_group=40, groups=7),
            True,
            True,
            False,
        ),
    ],
    ids=["at every bar", "too few items with a group", "one group too large", "too few groups"],
)
def test_each_check_fails_where_it_should(
    measures: Measures, with_group: bool, not_too_large: bool, groups: bool
) -> None:
    assert measures.enough_with_group(BARS) is with_group
    assert measures.no_group_too_large(BARS) is not_too_large
    assert measures.enough_groups(BARS) is groups
    assert measures.passes(BARS) is (with_group and not_too_large and groups)


# ---------------------------------------------------------------------------- the sweep


def line(cut: float, groups: int) -> CutLine:
    grouping = kw.Grouping(group_of=(), in_head=(), from_head=(), groups=groups)
    return CutLine(cut=cut, grouping=grouping, measures=Measures(groups=groups))


def test_the_best_cut_has_the_most_groups_and_the_larger_cut_wins_a_tie() -> None:
    assert best_cut([line(0.5, 3), line(0.6, 9), line(0.7, 9), line(0.8, 4)]) == 0.7
    assert best_cut([line(0.5, 0), line(0.6, 0)]) is None
    assert best_cut([]) is None


def test_the_sweep_tries_ten_cuts_from_a_half_to_95_hundredths() -> None:
    assert kw.SWEEP_CUTS == (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)

    points = rows(*GAMES, *MONEY)
    lines = sweep_cuts(points, [5, 4, 3, 3, 3], [(0, 1), (2,), (3, 4)], SETTINGS)

    assert [entry.cut for entry in lines] == list(kw.SWEEP_CUTS)
    # The three keywords of one area are 0.19 apart, so every cut of the sweep joins them.
    assert {entry.grouping.groups for entry in lines} == {1}
    assert lines[0].measures == Measures(
        items=3, items_with_group=2, largest_main_group=2, groups=1
    )


# ---------------------------------------------------------------------------- the config


def test_the_committed_config_holds_the_settings_of_the_design() -> None:
    committed = KeywordsConfig.load()

    assert committed.groups.min_items == 3
    assert committed.groups.min_keywords == 3
    assert committed.groups.attach == 0.40
    assert 0.50 <= committed.groups.cut <= 0.95
    assert committed.checks == Checks(
        min_items_with_group=0.85, max_main_group_share=0.40, min_groups=8
    )
    assert committed.vector_instruction == (
        "Instruct: Given a topic keyword of a news item, "
        "retrieve keywords that name the same topic area\nQuery: "
    )


def test_the_cap_in_the_config_is_the_cap_of_the_canon_run() -> None:
    """One number in two places: the file names it, the stage applies it."""
    assert KeywordsConfig.load().max_per_item == MAX_KEYWORDS_PER_ITEM == 15


def test_the_label_is_the_embedders_label_and_a_hash_of_the_instruction() -> None:
    digest = hashlib.sha256(INSTRUCTION.encode("utf-8")).hexdigest()

    label = config().label(FAKE_EMBEDDER_LABEL)

    assert label == f"{FAKE_EMBEDDER_LABEL}|kw:{digest[:12]}"
    assert config(instruction=INSTRUCTION + "!").label(FAKE_EMBEDDER_LABEL) != label
    # `keywords.embedding_model` is `String(96)`, and the real label has to fit.
    real = KeywordsConfig.load().label(EmbedderConfig.load().label)
    assert len(real) <= 96


def test_a_config_that_lacks_a_setting_fails_at_load(tmp_path: Path) -> None:
    path = tmp_path / "keywords.yaml"
    path.write_text(
        yaml.safe_dump({"max_per_item": 15, "vector_instruction": "x"}), encoding="utf-8"
    )

    with pytest.raises(ValueError, match="groups"):
        KeywordsConfig.load(path)


def test_the_naming_stage_uses_the_canonicalizers_model_and_endpoint() -> None:
    routing = Routing.load()
    namer, canonicalizer = routing.stage(kw.STAGE), routing.stage("canonicalizer")

    assert (namer.model, namer.provider_order) == (
        canonicalizer.model,
        canonicalizer.provider_order,
    )
    assert (namer.temperature, namer.reasoning, namer.structured_outputs) == (0.0, False, True)
    assert (namer.max_output_tokens, namer.total_timeout_s) == (100, 60)


def test_the_naming_request_lists_the_keywords_one_per_line_under_english_instructions() -> None:
    request = name_request(["видеоигры", "игровые консоли"])

    assert request.stage == "group_namer"
    assert request.user == "видеоигры\nигровые консоли"
    assert request.schema == kw.NAME_SCHEMA
    assert "a Russian label of one to three words" in request.system
    assert all(ord(character) < 128 for character in request.system)


# ------------------------------------------------------------------- the database fixture

GAME_WORDS = ("видеоигры", "игровые консоли", "киберспорт")
FILM_WORDS = ("кино", "сериалы", "актеры")
MONEY_WORDS = ("налоги", "финансы")

#: What the fake embedder answers. Unused axes keep every keyword's own part apart.
VECTORS: dict[str, list[float]] = {
    "видеоигры": leaning(0, 10),
    "игровые консоли": leaning(0, 11),
    "киберспорт": leaning(0, 12),
    "кино": leaning(1, 13),
    "сериалы": leaning(1, 14),
    "актеры": leaning(1, 15),
    "налоги": leaning(2, 16),
    "финансы": leaning(2, 17),
    "шутеры": leaning(0, 18, weight=0.8),
    "погода": leaning(3, 19),
    "старое": leaning(4, 20),
}

#: The keywords of each item, one item per post. 14 items; the last has no keyword.
ITEMS: tuple[tuple[str, ...], ...] = (
    *([GAME_WORDS] * 4),
    *([FILM_WORDS] * 4),
    *([MONEY_WORDS] * 3),
    ("видеоигры", "шутеры"),
    ("кино", "видеоигры", "погода"),
    (),
)

NAMES = {"видеоигры": "Игры", "кино": "Кино и сериалы"}

NOW = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)


async def add_items(session: AsyncSession, items: Sequence[Sequence[str]]) -> list[int]:
    """One news item per post, with the keywords given. Returns the `news.id` values."""
    post_ids = (await session.execute(select(Post.id).order_by(Post.id))).scalars().all()
    wanted = sorted({word for item in items for word in item})
    known = dict(
        (await session.execute(select(Keyword.text, Keyword.id).where(Keyword.text.in_(wanted))))
        .tuples()
        .all()
    )
    fresh = [Keyword(text=word, created_at=NOW) for word in wanted if word not in known]
    session.add_all(fresh)
    news = [
        News(
            post_id=post_id,
            idx=0,
            canonical_sentence=f"Событие номер {number} произошло.",
            content_sha256=hashlib.sha256(f"{number}".encode()).hexdigest(),
            created_at=NOW,
        )
        for number, post_id in zip(range(len(items)), post_ids, strict=False)
    ]
    session.add_all(news)
    await session.flush()
    known.update({keyword.text: keyword.id for keyword in fresh})
    session.add_all(
        [
            NewsKeyword(news_id=row.id, keyword_id=known[word], idx=place)
            for row, item in zip(news, items, strict=True)
            for place, word in enumerate(item)
        ]
    )
    await session.commit()
    return [row.id for row in news]


@pytest_asyncio.fixture
async def stored(committing_session: AsyncSession) -> AsyncSession:
    """The fixture posts, `ITEMS` on them, and one keyword that no item uses."""
    await load_snapshot(committing_session, Snapshot(CORPUS_ROOT / FIXTURE_SNAPSHOT))
    await add_items(committing_session, ITEMS)
    committing_session.add(Keyword(text="старое", created_at=NOW))
    await committing_session.commit()
    return committing_session


class Loader:
    """The function a build is given. Counts how often it asked for the model."""

    def __init__(self, embedder: Embedder | None = None) -> None:
        self.embedder = embedder or FakeEmbedder(EMBEDDER_CONFIG.label, vectors=VECTORS)
        self.calls = 0

    def __call__(self) -> Embedder:
        self.calls += 1
        return self.embedder


class Namer(FakeProvider):
    """A fake that names a group by the first keyword it knows in the request."""

    def __init__(
        self,
        names: Mapping[str, str] = NAMES,
        *,
        failing: Sequence[str] = (),
        usage: LLMUsage | None = None,
    ) -> None:
        super().__init__()
        self._names = dict(names)
        self._failing = tuple(failing)
        self._usage = usage

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        words = request.user.splitlines()
        if any(word in self._failing for word in words):
            return self.result_for(request, FakeAnswer(content="", status="error", error="502"))
        name = next((self._names[word] for word in words if word in self._names), "Разное")
        answer = FakeAnswer(content=f'{{"label_ru": "{name}"}}')
        if self._usage is not None:
            answer.usage = self._usage
        return self.result_for(request, answer)


def build(
    session: AsyncSession,
    provider: FakeProvider | CachedProvider | None = None,
    load: Callable[[], Embedder] | None = None,
    *,
    settings: KeywordsConfig | None = None,
    max_usd: Decimal | None = None,
) -> Build:
    return Build(
        session,
        provider or Namer(),
        settings or config(),
        EMBEDDER_CONFIG,
        load or Loader(),
        routing=Routing.load(),
        max_usd=max_usd,
        now=NOW,
    )


async def groups_by_text(session: AsyncSession) -> dict[str | None, dict[str, bool]]:
    """Every group by its name: its keywords, each with its `from_head` flag."""
    found = await session.execute(
        select(KeywordGroup.label_ru, Keyword.text, KeywordGroupMember.from_head)
        .join(KeywordGroupMember, KeywordGroupMember.group_id == KeywordGroup.id)
        .join(Keyword, Keyword.id == KeywordGroupMember.keyword_id)
    )
    out: dict[str | None, dict[str, bool]] = {}
    for name, text, from_head in found.all():
        out.setdefault(name, {})[text] = from_head
    return out


async def table_counts(session: AsyncSession) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in Base.metadata.sorted_tables:
        counts[table.name] = (
            await session.execute(select(func.count()).select_from(table))
        ).scalar_one()
    return counts


EXPECTED_GROUPS = {
    "Игры": {"видеоигры": True, "игровые консоли": True, "киберспорт": True, "шутеры": False},
    "Кино и сериалы": {"кино": True, "сериалы": True, "актеры": True},
}


# ---------------------------------------------------------------------------- the build


async def test_a_build_writes_the_groups_their_members_and_their_names(
    stored: AsyncSession,
) -> None:
    report = await build(stored).run()

    assert await groups_by_text(stored) == EXPECTED_GROUPS
    sizes = await stored.execute(
        select(KeywordGroup.label_ru, KeywordGroup.keyword_count, KeywordGroup.item_count)
    )
    counts = {name: (keywords, items) for name, keywords, items in sizes.all()}
    # Six items carry a keyword of the games group, five one of the film group.
    assert counts == {"Игры": (4, 6), "Кино и сериалы": (3, 5)}
    assert (report.groups, report.head, report.head_inside, report.joined) == (2, 8, 6, 1)
    assert report.in_use == 10
    # 13 items have a keyword. 10 have a group; the three about money and taxes have none.
    assert report.measures == Measures(
        items=13, items_with_group=10, largest_main_group=5, groups=2
    )
    assert report.ok


async def test_a_keyword_that_no_item_uses_is_deleted(stored: AsyncSession) -> None:
    report = await build(stored).run()

    texts = (await stored.execute(select(Keyword.text))).scalars().all()
    assert report.deleted == 1
    assert "старое" not in texts
    assert len(texts) == report.in_use == 10


async def test_a_keyword_is_embedded_with_the_instruction_and_stored_as_the_model_gave_it(
    stored: AsyncSession,
) -> None:
    loader = Loader()
    report = await build(stored, load=loader).run()

    fake = loader.embedder
    assert isinstance(fake, FakeEmbedder)
    # Ten keywords in batches of four, in code-point order, each batch with the instruction.
    assert [len(batch) for batch in fake.batches] == [4, 4, 2]
    assert [word for batch in fake.batches for word in batch] == sorted(set(VECTORS) - {"старое"})
    assert fake.instructions == [INSTRUCTION] * 3
    assert (report.embedded, report.device) == (10, "cpu")

    label = config().label(EMBEDDER_CONFIG.label)
    rows_ = (
        await stored.execute(select(Keyword.text, Keyword.embedding, Keyword.embedding_model))
    ).all()
    assert {model for _text, _vector, model in rows_} == {label}
    for text, vector, _model in rows_:
        # The stored vector is not centred: it is the model's own, at length 1.
        assert unusable_reason([list(vector)], expected=1) is None
        assert np.allclose(np.asarray(vector), np.asarray(VECTORS[text]), atol=1e-6)


async def test_only_keywords_with_no_vector_under_the_label_are_embedded(
    stored: AsyncSession,
) -> None:
    label = config().label(EMBEDDER_CONFIG.label)
    kept = (await stored.execute(select(Keyword).where(Keyword.text == "кино"))).scalar_one()
    kept.embedding, kept.embedding_model = VECTORS["кино"], label
    other = (await stored.execute(select(Keyword).where(Keyword.text == "сериалы"))).scalar_one()
    other.embedding, other.embedding_model = VECTORS["кино"], "another/model@000000000000|kw:0"
    await stored.commit()

    loader = Loader()
    report = await build(stored, load=loader).run()

    fake = loader.embedder
    assert isinstance(fake, FakeEmbedder)
    asked = [word for batch in fake.batches for word in batch]
    assert "кино" not in asked
    assert "сериалы" in asked
    assert report.embedded == len(asked) == 9
    assert await groups_by_text(stored) == EXPECTED_GROUPS


async def test_a_second_build_gives_the_same_groups_and_asks_the_model_nothing(
    stored: AsyncSession, tmp_path: Path
) -> None:
    namer = Namer()
    provider = CachedProvider(namer, routing=Routing.load(), root=tmp_path, concurrency=4)
    loader = Loader()

    first = await build(stored, provider, loader).run()
    ids_before = set((await stored.execute(select(KeywordGroup.id))).scalars().all())
    second = await build(stored, provider, loader).run()
    ids_after = set((await stored.execute(select(KeywordGroup.id))).scalars().all())

    assert await groups_by_text(stored) == EXPECTED_GROUPS
    # Two names were asked for once. The second build read both from the cache.
    assert namer.calls == 2
    assert (first.calls, first.names_from_cache) == (2, 0)
    assert (second.calls, second.names_from_cache) == (0, 2)
    assert second.cost_usd == Decimal(0)
    # Nothing needed a vector, so no model was loaded again.
    assert (loader.calls, second.embedded, second.device) == (1, 0, None)
    assert second.measures == first.measures
    # Group numbers are new at every build.
    assert ids_before.isdisjoint(ids_after)
    assert len(ids_after) == 2


async def test_a_changed_instruction_embeds_every_keyword_again(stored: AsyncSession) -> None:
    await build(stored).run()
    changed = config(instruction=INSTRUCTION + "Now: ")
    loader = Loader()

    report = await build(stored, load=loader, settings=changed).run()

    fake = loader.embedder
    assert isinstance(fake, FakeEmbedder)
    assert report.embedded == 10
    assert sorted(word for batch in fake.batches for word in batch) == sorted(
        set(VECTORS) - {"старое"}
    )
    assert fake.instructions == [INSTRUCTION + "Now: "] * 3
    labels = set((await stored.execute(select(Keyword.embedding_model))).scalars().all())
    assert labels == {changed.label(EMBEDDER_CONFIG.label)}


async def test_a_name_is_asked_with_the_15_most_used_keywords_and_once_per_list(
    committing_session: AsyncSession, tmp_path: Path
) -> None:
    """17 keywords of one area. The two least used are not in the list the model reads.

    A second area stands beside it: with one area alone the mean is that area, and the
    centring leaves nothing to group by.
    """
    await load_snapshot(committing_session, Snapshot(CORPUS_ROOT / FIXTURE_SNAPSHOT))
    words = [f"тема {number:02d}" for number in range(17)]
    vectors = {word: leaning(0, 10 + number, weight=0.99) for number, word in enumerate(words)}
    vectors.update(
        {word: leaning(1, 40 + number, weight=0.99) for number, word in enumerate(FILM_WORDS)}
    )
    # Every keyword is on three items. Two are on more: `тема 16` on four, `тема 15` on five.
    items = [
        words,
        words,
        words,
        ["тема 15", "тема 16"],
        ["тема 15"],
        *([FILM_WORDS] * 3),
    ]
    await add_items(committing_session, items)
    namer = Namer({"тема 15": "Темы", "кино": "Кино"})
    provider = CachedProvider(namer, routing=Routing.load(), root=tmp_path, concurrency=4)
    loader = Loader(FakeEmbedder(EMBEDDER_CONFIG.label, vectors=vectors))

    await build(committing_session, provider, loader).run()
    await build(committing_session, provider, loader).run()

    # One call per group, and none in the second build: the two lists did not change.
    assert len(namer.requests) == 2
    (request,) = [asked for asked in namer.requests if "тема 15" in asked.user]
    # Most used first, then ties in code-point order.
    assert request.user.splitlines() == ["тема 15", "тема 16", *words[:13]]
    names = (await committing_session.execute(select(KeywordGroup.label_ru))).scalars().all()
    assert sorted(names) == ["Кино", "Темы"]
    sizes = (await committing_session.execute(select(KeywordGroup.keyword_count))).scalars().all()
    assert sorted(sizes) == [3, 17]


async def test_every_naming_call_is_logged_against_its_group(stored: AsyncSession) -> None:
    report = await build(stored).run()

    calls = (await stored.execute(select(LLMCall))).scalars().all()
    group_ids = set((await stored.execute(select(KeywordGroup.id))).scalars().all())
    assert len(calls) == report.calls == 2
    assert {call.stage for call in calls} == {"group_namer"}
    assert {call.ref_table for call in calls} == {"keyword_groups"}
    assert {call.ref_id for call in calls} == group_ids
    assert report.cost_usd == sum((Decimal(str(call.cost_usd)) for call in calls), Decimal(0))
    assert report.cost_usd > Decimal(0)


async def test_a_failed_naming_call_leaves_the_name_empty_and_the_next_build_asks_again(
    stored: AsyncSession, tmp_path: Path
) -> None:
    failing = Namer(failing=["кино"])
    root = tmp_path / "cache"
    report = await build(
        stored, CachedProvider(failing, routing=Routing.load(), root=root, concurrency=4)
    ).run()

    assert not report.ok
    assert (report.names_failed, report.calls) == (1, 2)
    groups = await groups_by_text(stored)
    # The groups are written, and the one whose call failed has no name.
    assert groups == {"Игры": EXPECTED_GROUPS["Игры"], None: EXPECTED_GROUPS["Кино и сериалы"]}

    healthy = Namer()
    again = await build(
        stored, CachedProvider(healthy, routing=Routing.load(), root=root, concurrency=4)
    ).run()

    # A failure is never cached: only the failed name is asked again.
    assert healthy.calls == 1
    assert (again.calls, again.names_from_cache, again.names_failed) == (1, 1, 0)
    assert again.ok
    assert await groups_by_text(stored) == EXPECTED_GROUPS


async def test_an_answer_with_an_empty_name_counts_as_a_failed_name(stored: AsyncSession) -> None:
    report = await build(stored, Namer({"кино": "  ", "видеоигры": "Игры"})).run()

    assert (report.names_failed, report.ok) == (1, False)
    assert None in await groups_by_text(stored)


async def test_two_groups_with_one_name_are_reported_and_left_as_they_are(
    stored: AsyncSession,
) -> None:
    report = await build(stored, Namer({"кино": "Культура", "видеоигры": "Культура"})).run()

    assert report.names_repeated == 1
    assert report.ok
    names = (await stored.execute(select(KeywordGroup.label_ru))).scalars().all()
    assert names == ["Культура", "Культура"]


@pytest.mark.parametrize(
    "bars",
    [
        Checks(min_items_with_group=0.80, max_main_group_share=0.5, min_groups=2),
        Checks(min_items_with_group=0.6, max_main_group_share=0.30, min_groups=2),
        Checks(min_items_with_group=0.6, max_main_group_share=0.5, min_groups=3),
    ],
    ids=["too few items with a group", "one group too large", "too few groups"],
)
async def test_a_failed_check_is_not_ok_and_the_groups_are_written(
    stored: AsyncSession, bars: Checks
) -> None:
    """10 of 13 items have a group, the largest main group holds 5, and there are 2 groups."""
    report = await build(stored, settings=config(checks=bars)).run()

    assert not report.ok
    assert not report.measures.passes(bars)
    assert await groups_by_text(stored) == EXPECTED_GROUPS
    assert report.names_failed == 0


async def test_a_database_with_one_head_keyword_gets_no_group_and_fails_the_checks(
    committing_session: AsyncSession,
) -> None:
    await load_snapshot(committing_session, Snapshot(CORPUS_ROOT / FIXTURE_SNAPSHOT))
    await add_items(committing_session, [["видеоигры"], ["видеоигры"], ["видеоигры", "шутеры"]])
    namer = Namer()

    report = await build(committing_session, namer).run()

    assert (report.groups, report.head, namer.calls) == (0, 1, 0)
    assert report.measures == Measures(items=3, items_with_group=0, largest_main_group=0, groups=0)
    assert not report.ok
    assert await groups_by_text(committing_session) == {}


async def test_a_build_replaces_the_groups_of_the_build_before(stored: AsyncSession) -> None:
    await build(stored).run()
    # The film keywords leave their items, so the next build finds one group.
    film_ids = select(Keyword.id).where(Keyword.text.in_(FILM_WORDS))
    for link in (
        (await stored.execute(select(NewsKeyword).where(NewsKeyword.keyword_id.in_(film_ids))))
        .scalars()
        .all()
    ):
        await stored.delete(link)
    await stored.commit()

    report = await build(stored).run()

    assert report.deleted == 3
    assert await groups_by_text(stored) == {"Игры": EXPECTED_GROUPS["Игры"]}
    members = (
        await stored.execute(select(func.count()).select_from(KeywordGroupMember))
    ).scalar_one()
    assert members == 4


async def test_at_the_dollar_ceiling_the_groups_stay_and_the_rest_get_no_name(
    stored: AsyncSession,
) -> None:
    expensive = Namer(usage=LLMUsage(input_tokens=50_000_000, output_tokens=1_000_000))

    report = await build(stored, expensive, max_usd=Decimal("1.00")).run()

    assert report.budget_exceeded
    assert not report.ok
    # The call that crossed the ceiling was paid for, so its name is kept. It is the film
    # group: «актеры» sorts first, so that group is asked about first.
    assert (expensive.calls, report.names_not_asked) == (1, 1)
    groups = await groups_by_text(stored)
    assert set(groups) == {"Кино и сериалы", None}
    assert {**groups["Кино и сериалы"], **groups[None]} == {
        **EXPECTED_GROUPS["Игры"],
        **EXPECTED_GROUPS["Кино и сериалы"],
    }


class BadVectors(FakeEmbedder):
    """Returns one vector that is too long, in its first batch."""

    def embed(self, texts: Sequence[str], instruction: str | None = None) -> list[list[float]]:
        vectors = super().embed(texts, instruction)
        vectors[0] = [number * 2 for number in vectors[0]]
        return vectors


async def test_an_unusable_vector_stops_the_build_before_any_group(stored: AsyncSession) -> None:
    namer = Namer()
    loader = Loader(BadVectors(EMBEDDER_CONFIG.label, vectors=VECTORS))

    report = await build(stored, namer, loader).run()

    assert report.bad_reason == "a vector has length 2.0000, not 1"
    assert not report.ok
    assert (report.embedded, report.groups, namer.calls) == (0, 0, 0)
    assert (await stored.execute(select(func.count(Keyword.embedding)))).scalar_one() == 0
    assert await groups_by_text(stored) == {}


async def test_an_embedder_on_another_label_is_refused(stored: AsyncSession) -> None:
    loader = Loader(FakeEmbedder("another/model@000000000000", vectors=VECTORS))

    with pytest.raises(ValueError, match="another/model"):
        await build(stored, load=loader).run()


# -------------------------------------------------------------------- the join per item


async def test_item_groups_returns_the_two_counts_and_the_main_group(
    stored: AsyncSession,
) -> None:
    await build(stored).run()
    group_of = dict(
        (await stored.execute(select(KeywordGroup.label_ru, KeywordGroup.id))).tuples().all()
    )
    games, films = group_of["Игры"], group_of["Кино и сериалы"]
    news_ids = (await stored.execute(select(News.id).order_by(News.id))).scalars().all()

    by_item = await item_groups(stored)

    # The last item has no keyword, so it is not in the result.
    assert sorted(by_item) == list(news_ids[:13])
    first = by_item[news_ids[0]]
    assert (first.keywords, [(share.group, share.keywords) for share in first.groups]) == (
        3,
        [(games, 3)],
    )
    assert first.main == games
    # Two keywords about money: two keywords, no group.
    assert by_item[news_ids[8]] == ItemGroups(keywords=2)
    assert by_item[news_ids[8]].main is None
    # «видеоигры», «шутеры»: the joined keyword counts for the group like a head one.
    assert [(share.group, share.keywords) for share in by_item[news_ids[11]].groups] == [(games, 2)]
    # «кино», «видеоигры», «погода»: one keyword in each group, so the earlier one decides.
    tie = by_item[news_ids[12]]
    assert tie.keywords == 3
    assert [(share.group, share.keywords) for share in tie.groups] == [(films, 1), (games, 1)]
    assert tie.main == films
    assert await item_groups(stored, [news_ids[12]]) == {news_ids[12]: tie}


async def test_an_item_follows_the_groups_with_no_write_to_the_item(stored: AsyncSession) -> None:
    """Nothing is stored per item: before a build an item has no group, after it it has one."""
    news_ids = (await stored.execute(select(News.id).order_by(News.id))).scalars().all()
    before = await item_groups(stored)
    stamp = (await stored.execute(select(func.max(News.created_at)))).scalar_one()

    await build(stored).run()
    after = await item_groups(stored)

    assert before[news_ids[0]] == ItemGroups(keywords=3)
    assert after[news_ids[0]].main is not None
    assert (await stored.execute(select(func.max(News.created_at)))).scalar_one() == stamp


# ---------------------------------------------------------------------------- the sweep


def sweep(session: AsyncSession, load: Callable[[], Embedder] | None = None) -> CutSweep:
    return CutSweep(session, config(), EMBEDDER_CONFIG, load or Loader())


async def test_a_sweep_writes_no_row_and_gives_one_line_per_cut(stored: AsyncSession) -> None:
    before = await table_counts(stored)
    loader = Loader()

    report = await sweep(stored, loader).run()

    assert await table_counts(stored) == before
    # The vectors it needed were made in memory and not stored.
    assert (await stored.execute(select(func.count(Keyword.embedding)))).scalar_one() == 0
    assert (report.in_use, report.embedded, report.device) == (10, 10, "cpu")
    assert [entry.cut for entry in report.lines] == list(kw.SWEEP_CUTS)
    # Every cut of the sweep finds the same two groups in this fixture, so the largest wins.
    assert {entry.grouping.groups for entry in report.lines} == {2}
    assert report.best == 0.95
    assert report.lines[0].measures == Measures(
        items=13, items_with_group=10, largest_main_group=5, groups=2
    )
    assert report.ok


async def test_a_sweep_after_a_build_loads_no_model(stored: AsyncSession) -> None:
    await build(stored).run()

    def never() -> Embedder:
        raise AssertionError("every keyword has its vector, so no model may be loaded")

    report = await sweep(stored, never).run()

    assert (report.embedded, report.device) == (0, None)
    assert len(report.lines) == 10


# -------------------------------------------------------------------------- the command


class _Transport:
    async def aclose(self) -> None:
        return None


def run_command_over(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeProvider | None = None,
    load: Callable[[EmbedderConfig], Embedder] | None = None,
    settings: KeywordsConfig | None = None,
) -> FakeProvider:
    """Point `cmd_keywords_build` at the test session, a fake embedder and a fake provider."""
    namer = provider or Namer()

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(
        "meshbowl.cli.load_embedder",
        load or (lambda embedder_config: FakeEmbedder(embedder_config.label, vectors=VECTORS)),
    )
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (namer, _Transport())
    )
    monkeypatch.setattr(
        "meshbowl.cli.KeywordsConfig.load", classmethod(lambda cls: settings or config())
    )
    return namer


REAL_LABEL = "Qwen/Qwen3-Embedding-0.6B@97b0c614be4d"
LOADING_LINE = f"loading {REAL_LABEL} (the first run downloads about 1.2 GB)"


async def test_the_command_prints_the_four_report_lines_and_exits_zero(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_command_over(stored, monkeypatch)

    assert await cmd_keywords_build(None, None, False) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == LOADING_LINE
    assert lines[1].startswith("keywords: 10 in use, 1 deleted, 10 embedded on cpu, ")
    assert lines[2:] == [
        "groups: 2 at cut 0.80, 6 of 8 head keywords inside, 1 more joined, 0 names used twice",
        "items: 13 with keywords; with a group 76.9% ok; largest main group 38.5% ok; 2 groups ok",
        "model calls: 2 for $0.0001, 0 names from the cache",
    ]


async def test_a_failed_check_is_printed_and_gives_exit_code_one(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The committed bars: 85% of items, 40% for one group, 8 groups. The fixture has 2."""
    run_command_over(stored, monkeypatch, settings=config(checks=BARS))

    assert await cmd_keywords_build(None, None, False) == 1

    lines = capsys.readouterr().out.splitlines()
    assert lines[3] == (
        "items: 13 with keywords; with a group 76.9% FAILED; "
        "largest main group 38.5% ok; 2 groups FAILED"
    )
    # The work done is committed all the same.
    assert await groups_by_text(stored) == EXPECTED_GROUPS


async def test_a_failed_name_is_printed_and_gives_exit_code_one(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_command_over(stored, monkeypatch, Namer(failing=["кино"]))

    assert await cmd_keywords_build(None, None, False) == 1

    lines = capsys.readouterr().out.splitlines()
    # One more line, directly after the `model calls` line.
    assert lines[-2:] == [
        "model calls: 2 for $0.0001, 0 names from the cache",
        "1 group has no name: its naming call failed",
    ]


async def test_the_ceiling_is_printed_and_gives_exit_code_one(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    expensive = Namer(usage=LLMUsage(input_tokens=50_000_000, output_tokens=1_000_000))
    run_command_over(stored, monkeypatch, expensive)

    assert await cmd_keywords_build(None, Decimal("1.00"), False) == 1

    lines = capsys.readouterr().out.splitlines()
    assert lines[-1] == (
        "stopped: the dollar ceiling for this run is spent — raise --max-usd to finish. "
        "1 group was not asked for a name"
    )


async def test_a_second_command_embeds_nothing_and_prints_no_loading_line(
    stored: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    namer = Namer()
    cached = CachedProvider(namer, routing=Routing.load(), root=tmp_path, concurrency=4)
    run_command_over(stored, monkeypatch)
    monkeypatch.setattr(
        "meshbowl.cli.build_llm_provider", lambda routing, concurrency: (cached, _Transport())
    )
    await cmd_keywords_build(None, None, False)
    capsys.readouterr()

    assert await cmd_keywords_build(None, None, False) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines == [
        "keywords: 10 in use, 0 deleted, 0 embedded",
        "groups: 2 at cut 0.80, 6 of 8 head keywords inside, 1 more joined, 0 names used twice",
        "items: 13 with keywords; with a group 76.9% ok; largest main group 38.5% ok; 2 groups ok",
        "model calls: 0 for $0.0000, 2 names from the cache",
    ]


async def test_a_missing_extra_is_one_line_and_exit_code_one(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def unavailable(embedder_config: EmbedderConfig) -> Embedder:
        raise EmbedderUnavailable

    run_command_over(stored, monkeypatch, load=unavailable)

    assert await cmd_keywords_build(None, None, False) == 1

    lines = capsys.readouterr().out.splitlines()
    assert lines == [LOADING_LINE, "the embedder needs the `embed` extra: uv sync --extra embed"]
    assert await groups_by_text(stored) == {}


async def test_the_sweep_command_prints_a_line_per_cut_marks_one_and_writes_nothing(
    stored: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    namer = run_command_over(stored, monkeypatch)
    before = await table_counts(stored)

    assert await cmd_keywords_build(None, None, True) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == LOADING_LINE
    assert lines[1].startswith(
        "keywords: 10 in use, 10 embedded on cpu for this sweep and not stored, "
    )
    assert len(lines) == 12
    assert lines[2] == (
        "cut 0.50: 2 groups, 6 of 8 head keywords inside, 1 more joined, "
        "items with a group 76.9%, largest main group 38.5%"
    )
    marked = [entry for entry in lines if entry.endswith("  <- most groups")]
    assert marked == [lines[11]]
    assert lines[11].startswith("cut 0.95: 2 groups, ")
    assert await table_counts(stored) == before
    assert namer.calls == 0


def test_the_report_lines_read_as_the_design_shows_them(capsys: pytest.CaptureFixture[str]) -> None:
    report = BuildReport(
        label=REAL_LABEL,
        cut=0.80,
        checks=BARS,
        in_use=3412,
        deleted=12,
        embedded=97,
        device="cpu",
        embed_duration_s=41.2,
        groups=31,
        head=517,
        head_inside=402,
        joined=688,
        measures=Measures(items=1560, items_with_group=1498, largest_main_group=268, groups=31),
        calls=4,
        names_from_cache=27,
        names_repeated=1,
        cost_usd=Decimal("0.0001"),
    )

    _print_keywords(report)

    assert capsys.readouterr().out.splitlines() == [
        "keywords: 3412 in use, 12 deleted, 97 embedded on cpu, 41s",
        "groups: 31 at cut 0.80, 402 of 517 head keywords inside, 688 more joined, "
        "1 name used twice",
        "items: 1560 with keywords; with a group 96.0% ok; largest main group 17.2% ok; "
        "31 groups ok",
        "model calls: 4 for $0.0001, 27 names from the cache",
    ]


def test_a_sweep_with_no_group_at_any_cut_marks_no_line(capsys: pytest.CaptureFixture[str]) -> None:
    report = CutSweepReport(label=REAL_LABEL, in_use=2, lines=[line(0.5, 0), line(0.55, 0)])

    _print_sweep_cuts(report)

    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "keywords: 2 in use, 0 embedded"
    assert not any("most groups" in entry for entry in lines)


def test_the_parser_takes_the_three_options_of_keywords_build() -> None:
    args = build_parser().parse_args(
        ["keywords", "build", "--schema", "canon_v6", "--max-usd", "0.05", "--sweep"]
    )

    assert (args.command, args.keywords_command) == ("keywords", "build")
    assert (args.schema, args.max_usd, args.sweep) == ("canon_v6", Decimal("0.05"), True)
    plain = build_parser().parse_args(["keywords", "build"])
    assert (plain.schema, plain.max_usd, plain.sweep) == (None, None, False)


def test_importing_the_command_does_not_import_scikit_learn() -> None:
    """In a fresh interpreter. The library is imported inside the function that clusters."""
    probe = (
        "import sys, meshbowl.cli, meshbowl.pipeline.keywords; "
        "sys.exit(int('sklearn' in sys.modules or 'torch' in sys.modules))"
    )

    assert subprocess.run([sys.executable, "-c", probe], check=False).returncode == 0


# ------------------------------------------------------------------------ the real model

#: Four areas, five keywords each: enough for the mean to be the mean of no one area.
AREAS = {
    "games": ("видеоигры", "игровые консоли", "киберспорт", "шутеры", "игровая индустрия"),
    "money": ("налоги", "финансы", "банки", "кредиты", "инфляция"),
    "films": ("кино", "сериалы", "актеры", "режиссеры", "кинопрокат"),
    "space": ("космос", "ракеты", "спутники", "астрономия", "орбитальные станции"),
}

AREA_MARGIN = 0.15


@pytest.mark.model
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_with_the_instruction_and_the_centring_one_area_is_nearer_than_two_areas() -> None:
    """What a fake cannot check (ADR-104). Runs with `uv run pytest -m model`.

    It loads the pinned revision from the local cache and never downloads.
    """
    embedder = SentenceTransformerEmbedder.load(EmbedderConfig.load(), local_files_only=True)
    words = [word for area in AREAS.values() for word in area]

    plain = embedder.embed(words, instruction=KeywordsConfig.load().vector_instruction)
    assert unusable_reason(plain, expected=len(words)) is None
    moved = centred(np.asarray(plain, dtype=np.float64))

    area_of = [name for name, area in AREAS.items() for _word in area]
    same = [
        cosine(moved[a], moved[b])
        for a in range(len(words))
        for b in range(a + 1, len(words))
        if area_of[a] == area_of[b]
    ]
    different = [
        cosine(moved[a], moved[b])
        for a in range(len(words))
        for b in range(a + 1, len(words))
        if area_of[a] != area_of[b]
    ]
    assert float(np.median(same)) - float(np.median(different)) >= AREA_MARGIN
    # «видеоигры» is nearer to «игровые консоли» than to «налоги».
    assert cosine(moved[0], moved[1]) > cosine(moved[0], moved[5])
    # And the instruction is read: the same word with no instruction is another vector.
    (bare,) = embedder.embed(["видеоигры"])
    assert cosine(bare, plain[0]) < 0.999
