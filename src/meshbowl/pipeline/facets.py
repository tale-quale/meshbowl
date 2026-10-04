"""The facet vocabulary: ``configs/facets.yaml`` in, three tables out.

The canonicalizer reads the vocabulary from the *database*, never from the file
(ADR-018, ADR-020). That is the whole point of seeding it: an admin can promote a
tag candidate into a real value, and the next run picks it up without a code
change. The file is the seed list, exactly as ``configs/channels.yaml`` is for
channels.

Two rules follow from that, and both are about not undoing an admin's work.

**Seeding never deletes.** A value in the database that the file does not mention
is not stale — it is a promotion the file has not caught up with. The same holds
for an alias. Removing a line from the file removes nothing from the database.

**Seeding writes only what the file owns.** Labels, the axis flags and the alias
target come from the file, so a re-seed overwrites them. ``is_active`` and
``centroid`` do not: deactivating a value is an admin decision, and a centroid is
computed from embeddings (ADR-021). A re-seed leaves both alone.

A dangling alias — one naming a slug the file does not define — is rejected at
load, not at write. It would otherwise swallow a facet assignment silently: the
canonicalizer normalizes through ``tag_aliases`` before it looks a slug up, so an
alias pointing nowhere would map a perfectly good answer onto nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Facet, FacetValue, TagAlias

FACETS_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "facets.yaml"


# ------------------------------------------------------------------------------ config


@dataclass(frozen=True, slots=True)
class FacetValueSpec:
    """One allowed value on an axis."""

    slug: str
    label_ru: str
    #: What the model sees in the prompt; ``label_ru`` is what people see (ADR-073).
    label_en: str | None = None
    description_ru: str | None = None


@dataclass(frozen=True, slots=True)
class FacetSpec:
    """One classification axis, with its values and the aliases that map onto them."""

    key: str
    label_ru: str
    is_multi: bool = False
    is_required: bool = False
    max_values: int | None = None
    values: tuple[FacetValueSpec, ...] = ()
    #: ``(alias, slug)`` pairs. Every slug is one this axis defines; ``load`` checks.
    aliases: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """Everything in ``configs/facets.yaml``."""

    version: int = 1
    lang: str = "ru"
    facets: tuple[FacetSpec, ...] = ()

    @classmethod
    def load(cls, path: Path | None = None) -> Vocabulary:
        raw = yaml.safe_load((path or FACETS_CONFIG).read_text(encoding="utf-8"))
        by_axis = raw.get("aliases") or {}
        specs: list[FacetSpec] = []
        for entry in raw.get("facets") or ():
            key = str(entry["key"])
            values = tuple(
                FacetValueSpec(
                    slug=str(value["slug"]),
                    label_ru=str(value["label_ru"]),
                    label_en=_optional_text(value.get("label_en")),
                    description_ru=_optional_text(value.get("description_ru")),
                )
                for value in entry.get("values") or ()
            )
            max_values = entry.get("max_values")
            specs.append(
                FacetSpec(
                    key=key,
                    label_ru=str(entry["label_ru"]),
                    is_multi=bool(entry.get("is_multi", False)),
                    is_required=bool(entry.get("is_required", False)),
                    max_values=None if max_values is None else int(max_values),
                    values=values,
                    aliases=_aliases_for(key, by_axis.get(key) or {}, values),
                )
            )
        unknown = sorted(set(by_axis) - {spec.key for spec in specs})
        if unknown:
            raise ValueError("aliases given for undefined axes: " + ", ".join(unknown))
        return cls(
            version=int(raw.get("version", 1)),
            lang=str(raw.get("lang", "ru")),
            facets=tuple(specs),
        )

    def axis(self, key: str) -> FacetSpec:
        for spec in self.facets:
            if spec.key == key:
                return spec
        raise KeyError(key)


def _optional_text(value: object) -> str | None:
    return None if value is None else str(value)


def _aliases_for(
    key: str, raw: dict[object, object], values: tuple[FacetValueSpec, ...]
) -> tuple[tuple[str, str], ...]:
    """Validate one axis's alias map and freeze it into pairs."""
    slugs = {value.slug for value in values}
    pairs: list[tuple[str, str]] = []
    for alias, target in raw.items():
        slug = str(target)
        if slug not in slugs:
            raise ValueError(
                f"alias {str(alias)!r} on axis {key!r} points at {slug!r}, "
                f"which {key} does not define"
            )
        pairs.append((str(alias), slug))
    return tuple(pairs)


# ------------------------------------------------------------------------------- seed


@dataclass(frozen=True, slots=True)
class AxisSeeded:
    """What one axis holds in the database once seeding is done."""

    key: str
    values: int
    aliases: int


@dataclass(slots=True)
class FacetSeedReport:
    axes: list[AxisSeeded] = field(default_factory=list)


async def seed_facets(
    session: AsyncSession, vocabulary: Vocabulary | None = None
) -> FacetSeedReport:
    """Upsert the vocabulary into ``facets``, ``facet_values`` and ``tag_aliases``.

    Idempotent, and idempotent in the strict sense: a second run over an unchanged
    file writes no row at all, because every upsert is guarded on the row actually
    differing. The counts reported are read back from the database, so they include
    values an admin added and the file does not know about.
    """
    vocab = Vocabulary.load() if vocabulary is None else vocabulary
    report = FacetSeedReport()
    for spec in vocab.facets:
        facet_id = await _upsert_facet(session, spec)
        await _upsert_values(session, facet_id, spec.values)
        await _upsert_aliases(session, facet_id, spec.aliases)
        report.axes.append(
            AxisSeeded(
                key=spec.key,
                values=await _count(session, FacetValue, facet_id),
                aliases=await _count(session, TagAlias, facet_id),
            )
        )
    await session.flush()
    return report


async def _upsert_facet(session: AsyncSession, spec: FacetSpec) -> int:
    """Write the axis row and return its id, whether or not anything changed."""
    statement = insert(Facet).values(
        key=spec.key,
        label_ru=spec.label_ru,
        is_multi=spec.is_multi,
        is_required=spec.is_required,
        max_values=spec.max_values,
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[Facet.key],
            set_={
                "label_ru": statement.excluded.label_ru,
                "is_multi": statement.excluded.is_multi,
                "is_required": statement.excluded.is_required,
                "max_values": statement.excluded.max_values,
            },
            where=or_(
                Facet.label_ru.is_distinct_from(statement.excluded.label_ru),
                Facet.is_multi.is_distinct_from(statement.excluded.is_multi),
                Facet.is_required.is_distinct_from(statement.excluded.is_required),
                Facet.max_values.is_distinct_from(statement.excluded.max_values),
            ),
        )
    )
    # The guard makes the statement return nothing once the row is already right,
    # so the id is read back rather than taken from RETURNING.
    return (await session.execute(select(Facet.id).where(Facet.key == spec.key))).scalar_one()


async def _upsert_values(
    session: AsyncSession, facet_id: int, values: tuple[FacetValueSpec, ...]
) -> None:
    if not values:
        return
    statement = insert(FacetValue).values(
        [
            {
                "facet_id": facet_id,
                "slug": value.slug,
                "label_ru": value.label_ru,
                "label_en": value.label_en,
                "description_ru": value.description_ru,
            }
            for value in values
        ]
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[FacetValue.facet_id, FacetValue.slug],
            set_={
                "label_ru": statement.excluded.label_ru,
                "label_en": statement.excluded.label_en,
                "description_ru": statement.excluded.description_ru,
                # ON CONFLICT does not exercise ``Column.onupdate``, so the
                # timestamp has to be set here or a relabelled value would keep
                # claiming it was last touched at seed time.
                "updated_at": func.now(),
            },
            where=or_(
                FacetValue.label_ru.is_distinct_from(statement.excluded.label_ru),
                FacetValue.label_en.is_distinct_from(statement.excluded.label_en),
                FacetValue.description_ru.is_distinct_from(statement.excluded.description_ru),
            ),
        )
    )


async def _upsert_aliases(
    session: AsyncSession, facet_id: int, aliases: tuple[tuple[str, str], ...]
) -> None:
    """Point each alias at the value it names, which is already in the table."""
    if not aliases:
        return
    value_ids = {
        slug: value_id
        for slug, value_id in (
            await session.execute(
                select(FacetValue.slug, FacetValue.id).where(FacetValue.facet_id == facet_id)
            )
        ).all()
    }
    statement = insert(TagAlias).values(
        [
            {"facet_id": facet_id, "alias": alias, "facet_value_id": value_ids[slug]}
            for alias, slug in aliases
        ]
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[TagAlias.facet_id, TagAlias.alias],
            set_={"facet_value_id": statement.excluded.facet_value_id},
            where=TagAlias.facet_value_id.is_distinct_from(statement.excluded.facet_value_id),
        )
    )


async def _count(
    session: AsyncSession, table: type[FacetValue] | type[TagAlias], facet_id: int
) -> int:
    total = await session.execute(
        select(func.count()).select_from(table).where(table.facet_id == facet_id)
    )
    return total.scalar_one()
