"""The facet vocabulary: loading ``configs/facets.yaml`` and seeding it.

Two things are being tested, and they fail differently. Loading is pure and its
one hard rule is that a dangling alias must not pass silently. Seeding is a
database write whose one hard rule is that running it again changes nothing —
including nothing an admin added by hand.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Facet, FacetValue, TagAlias
from meshbowl.pipeline.facets import Vocabulary, seed_facets

#: The two axes ADR-125 left of the four of ADR-018. A third one is a vocabulary
#: decision, not a config edit.
AXES = ("event_type", "geo")


# ------------------------------------------------------------------------------ config


def test_config_gives_the_two_axes_and_event_type_has_other() -> None:
    vocabulary = Vocabulary.load()

    assert tuple(spec.key for spec in vocabulary.facets) == AXES
    event_type = vocabulary.axis("event_type")
    assert len(event_type.values) == 11
    # The escape hatch the axis has had from the start (ADR-064).
    assert "other" in {value.slug for value in event_type.values}
    assert len(vocabulary.axis("geo").values) == 5


def test_axis_flags_are_read_from_the_file() -> None:
    vocabulary = Vocabulary.load()

    for key in AXES:
        axis = vocabulary.axis(key)
        assert (axis.is_multi, axis.is_required, axis.max_values) == (False, True, None)


def test_the_flags_of_an_axis_with_several_values_are_read_too(tmp_path: Path) -> None:
    """No axis of the config has them now, and the loader still reads what a file says."""
    path = tmp_path / "facets.yaml"
    path.write_text(
        "facets:\n"
        "  - key: geo\n"
        '    label_ru: "География"\n'
        "    is_multi: true\n"
        "    is_required: false\n"
        "    max_values: 2\n"
        "    values:\n"
        '      - {slug: ru, label_ru: "Россия"}\n',
        encoding="utf-8",
    )

    geo = Vocabulary.load(path).axis("geo")

    assert (geo.is_multi, geo.is_required, geo.max_values) == (True, False, 2)


def test_aliases_land_on_the_axis_that_defines_them() -> None:
    vocabulary = Vocabulary.load()

    assert dict(vocabulary.axis("event_type").aliases)["запуск"] == "release"
    assert vocabulary.axis("geo").aliases == ()


def test_an_alias_naming_an_undefined_slug_raises_and_names_the_alias(tmp_path: Path) -> None:
    """A dangling alias would normalize a good answer onto nothing (ADR-020)."""
    path = tmp_path / "facets.yaml"
    path.write_text(
        "version: 1\n"
        "lang: ru\n"
        "facets:\n"
        "  - key: event_type\n"
        '    label_ru: "Тип события"\n'
        "    is_required: true\n"
        "    values:\n"
        '      - {slug: release, label_ru: "Релиз или запуск"}\n'
        "aliases:\n"
        "  event_type:\n"
        '    "запуск": launch\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError) as caught:
        Vocabulary.load(path)

    message = str(caught.value)
    assert "запуск" in message
    assert "launch" in message


def test_aliases_for_an_undefined_axis_raise(tmp_path: Path) -> None:
    path = tmp_path / "facets.yaml"
    path.write_text(
        "facets:\n"
        "  - key: event_type\n"
        '    label_ru: "Тип события"\n'
        "    values:\n"
        '      - {slug: release, label_ru: "Релиз или запуск"}\n'
        "aliases:\n"
        "  mood:\n"
        '    "весёлое": release\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="mood"):
        Vocabulary.load(path)


# ------------------------------------------------------------------------------- seed


async def _counts(session: AsyncSession) -> tuple[int, int, int]:
    totals = []
    for table in (Facet, FacetValue, TagAlias):
        result = await session.execute(select(func.count()).select_from(table))
        totals.append(result.scalar_one())
    return totals[0], totals[1], totals[2]


async def _snapshot(session: AsyncSession) -> list[tuple[object, ...]]:
    """Every row of the three tables, ids and timestamps included.

    The criterion is that a second seed leaves the tables *identical*, not merely
    the same size. A bumped ``updated_at`` on all 16 values would pass a count
    check and still mean every row was rewritten.
    """
    rows: list[tuple[object, ...]] = []
    for statement in (
        select(Facet.id, Facet.key, Facet.label_ru, Facet.is_multi, Facet.is_required),
        select(
            FacetValue.id,
            FacetValue.facet_id,
            FacetValue.slug,
            FacetValue.label_ru,
            FacetValue.label_en,
            FacetValue.is_active,
            FacetValue.updated_at,
        ),
        select(TagAlias.id, TagAlias.facet_id, TagAlias.alias, TagAlias.facet_value_id),
    ):
        rows.extend(
            sorted((tuple(row) for row in (await session.execute(statement)).all()), key=str)
        )
    return rows


async def test_seeding_writes_the_axes_with_their_flags(session: AsyncSession) -> None:
    report = await seed_facets(session)

    assert [axis.key for axis in report.axes] == list(AXES)
    assert dict((axis.key, axis.values) for axis in report.axes) == {"event_type": 11, "geo": 5}

    rows = {row.key: row for row in (await session.execute(select(Facet))).scalars().all()}
    assert sorted(rows) == sorted(AXES)
    for key in AXES:
        assert (rows[key].is_multi, rows[key].is_required, rows[key].max_values) == (
            False,
            True,
            None,
        )


async def test_the_event_type_other_value_reaches_the_database(session: AsyncSession) -> None:
    await seed_facets(session)

    slug = await session.execute(
        select(FacetValue.slug)
        .join(Facet, Facet.id == FacetValue.facet_id)
        .where(Facet.key == "event_type", FacetValue.slug == "other")
    )
    assert slug.scalar_one() == "other"


async def test_seeding_leaves_the_rows_of_an_old_axis_alone(session: AsyncSession) -> None:
    """Seeding never deletes, so `domain` stays in a database until ADR-131 removes it."""
    now = datetime.now(UTC)
    domain = Facet(key="domain", label_ru="Область", is_multi=True, is_required=True, max_values=3)
    session.add(domain)
    await session.flush()
    session.add(
        FacetValue(facet_id=domain.id, slug="ai", label_ru="ИИ", created_at=now, updated_at=now)
    )
    await session.flush()

    report = await seed_facets(session)

    assert [axis.key for axis in report.axes] == list(AXES)
    kept = await session.execute(
        select(Facet.is_multi, Facet.max_values, FacetValue.slug)
        .join(FacetValue, FacetValue.facet_id == Facet.id)
        .where(Facet.key == "domain")
    )
    assert [tuple(row) for row in kept.all()] == [(True, 3, "ai")]


async def test_an_alias_points_at_the_value_it_names(session: AsyncSession) -> None:
    await seed_facets(session)

    target = await session.execute(
        select(FacetValue.slug)
        .join(TagAlias, TagAlias.facet_value_id == FacetValue.id)
        .join(Facet, Facet.id == TagAlias.facet_id)
        .where(Facet.key == "event_type", TagAlias.alias == "запуск")
    )
    assert target.scalar_one() == "release"


async def test_seeding_twice_leaves_the_three_tables_identical(session: AsyncSession) -> None:
    await seed_facets(session)
    counts = await _counts(session)
    rows = await _snapshot(session)

    await seed_facets(session)

    assert await _counts(session) == counts
    assert await _snapshot(session) == rows
    # Identical is not enough on its own: identical and null would pass it too.
    labels = (await session.execute(select(FacetValue.label_en))).scalars().all()
    assert len(labels) == 16
    assert all(labels)


def test_every_value_in_the_config_has_an_english_label() -> None:
    """`label_en` is what the model sees; a missing one degrades to a bare slug."""
    vocabulary = Vocabulary.load()

    values = [value for spec in vocabulary.facets for value in spec.values]
    assert len(values) == 16
    assert all(value.label_en for value in values)
    by_slug = {value.slug: value.label_en for value in vocabulary.axis("event_type").values}
    assert by_slug["incident"] == "Incident, leak, outage"
    assert by_slug["m_and_a"] == "Deal or acquisition"


async def test_a_reseed_overwrites_label_en_and_leaves_an_admin_value_null(
    session: AsyncSession,
) -> None:
    """The file owns `label_en` like `label_ru`; a value it does not know stays null."""
    await seed_facets(session)
    axis_id = (
        await session.execute(select(Facet.id).where(Facet.key == "event_type"))
    ).scalar_one()
    row = (
        await session.execute(
            select(FacetValue).where(FacetValue.facet_id == axis_id, FacetValue.slug == "release")
        )
    ).scalar_one()
    row.label_en = "something else"
    session.add(
        FacetValue(
            facet_id=axis_id,
            slug="lawsuit",
            label_ru="Судебный иск",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await session.flush()

    await seed_facets(session)
    await session.refresh(row)

    assert row.label_en == "Release or launch"
    added = await session.execute(
        select(FacetValue.label_en).where(
            FacetValue.facet_id == axis_id, FacetValue.slug == "lawsuit"
        )
    )
    assert added.scalar_one() is None


async def test_a_value_added_by_hand_survives_a_reseed(session: AsyncSession) -> None:
    """An admin promotion the file does not know about is not stale (ADR-020)."""
    await seed_facets(session)
    axis_id = (
        await session.execute(select(Facet.id).where(Facet.key == "event_type"))
    ).scalar_one()
    session.add(
        FacetValue(
            facet_id=axis_id,
            slug="lawsuit",
            label_ru="Судебный иск",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
    )
    await session.flush()

    report = await seed_facets(session)

    survivor = await session.execute(
        select(FacetValue.slug).where(FacetValue.facet_id == axis_id, FacetValue.slug == "lawsuit")
    )
    assert survivor.scalar_one() == "lawsuit"
    # The reported count is read back from the database, so it sees the extra value.
    assert dict((axis.key, axis.values) for axis in report.axes)["event_type"] == 12


async def test_a_relabelled_value_is_updated_in_place(session: AsyncSession) -> None:
    await seed_facets(session)
    axis_id = (
        await session.execute(select(Facet.id).where(Facet.key == "event_type"))
    ).scalar_one()
    row = (
        await session.execute(
            select(FacetValue).where(FacetValue.facet_id == axis_id, FacetValue.slug == "release")
        )
    ).scalar_one()
    row.label_ru = "нечто иное"
    row.is_active = False
    await session.flush()

    await seed_facets(session)
    await session.refresh(row)

    assert row.label_ru == "Релиз или запуск"
    # ``is_active`` is an admin decision, so the re-seed must not resurrect the value.
    assert row.is_active is False
