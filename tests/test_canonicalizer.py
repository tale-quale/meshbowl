"""The canonicalizer stage: a post in, checked news items out.

No database and no provider. Everything here is `build_prompt` and `parse_items` over
a hand-built vocabulary snapshot, which is the whole reason the stage was written as
pure functions: the gate, the fallbacks and the entity rules are where the bugs live,
and none of them need Postgres to show up.

The vocabulary below mirrors the shape of `configs/facets.yaml`, not its size. Four
known domains are deliberate — the trim rule needs more than three to have anything
to trim.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from meshbowl.pipeline import canonicalizer as canon
from meshbowl.pipeline.canonicalizer import (
    CanonPost,
    VocabularyAxis,
    VocabularySnapshot,
    VocabularyValue,
    build_prompt,
    parse_items,
)

POST = CanonPost(
    id=1,
    permalink="https://t.me/exploitex/100",
    published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
    text=(
        "Сбер показал ГигаАгента — автономного и универсального ИИ-агента.\n"
        "Яндекс обновил Алису и добавил новый голос."
    ),
    links=("https://sber.ru/gigaagent",),
)


def values(*pairs: tuple[int, str, str]) -> tuple[VocabularyValue, ...]:
    return tuple(VocabularyValue(id=id_, slug=slug, label_ru=label) for id_, slug, label in pairs)


VOCABULARY = VocabularySnapshot(
    axes=(
        VocabularyAxis(
            id=1,
            key="domain",
            label_ru="Область",
            is_multi=True,
            is_required=True,
            max_values=3,
            values=values(
                (11, "ai", "ИИ"),
                (12, "software", "ПО и разработка"),
                (13, "robotics", "Робототехника"),
                (14, "crypto", "Крипто и блокчейн"),
                (15, "other", "Другое"),
            ),
            aliases={"нейросети": "ai"},
        ),
        VocabularyAxis(
            id=2,
            key="industry",
            label_ru="Отрасль применения",
            is_multi=True,
            is_required=False,
            max_values=2,
            values=values((21, "media", "Медиа и развлечения"), (22, "finance", "Финансы")),
        ),
        VocabularyAxis(
            id=3,
            key="event_type",
            label_ru="Тип события",
            is_required=True,
            values=values(
                (31, "release", "Релиз или запуск"),
                (32, "update", "Обновление"),
                (33, "other", "Другое"),
            ),
        ),
        VocabularyAxis(
            id=4,
            key="geo",
            label_ru="География",
            is_required=True,
            values=values((41, "ru", "Россия"), (42, "global", "Без привязки к стране")),
        ),
    )
)


def item(**overrides: Any) -> dict[str, Any]:
    """One answer item with every required field filled, so a test names only its point."""
    base: dict[str, Any] = {
        "canonical_sentence": "Сбер представил ИИ-агента ГигаАгента.",
        "fragment": None,
        "domain": [{"slug": "ai", "confidence": 0.95}],
        "industry": [],
        "event_type": {"slug": "release", "confidence": 0.9},
        "geo": {"slug": "ru", "confidence": 0.95},
        "entities": [],
        "proposed_tags": [],
    }
    base.update(overrides)
    return base


def answer(*items: dict[str, Any]) -> dict[str, Any]:
    return {"items": list(items)}


def slugs(parsed_item: canon.NewsItem, axis: str) -> list[str]:
    return [facet.slug for facet in parsed_item.facets if facet.axis == axis]


# ------------------------------------------------------------------- the module's shape


def test_the_stage_imports_nothing_from_the_database_layer() -> None:
    """ADR-063's testability claim, pinned statically rather than trusted.

    The stage is worth testing against fixtures only as long as importing it does not
    drag in `meshbowl.db`. One import added in a hurry would undo that quietly, so the
    invariant is asserted on the source text instead of on a comment.
    """
    source = Path(canon.__file__).read_text(encoding="utf-8")
    imported: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    assert [name for name in imported if name.startswith("meshbowl.db")] == []


# ------------------------------------------------------------------------------ prompt


def test_the_system_prompt_is_byte_identical_for_two_different_posts() -> None:
    """Prompt caching pays for the ~1,200-token prefix once instead of 1,836 times.

    It only engages on an exact prefix match, so anything post-specific leaking into
    `system` silently triples the bill without failing anything else.
    """
    other = CanonPost(
        id=2,
        permalink="https://t.me/neuroset_vidit/7",
        published_at=datetime(2026, 9, 22, 9, 30, tzinfo=UTC),
        text="Другой пост про другое.",
    )
    first = build_prompt(VOCABULARY, POST)
    second = build_prompt(VOCABULARY, other)

    assert first.system == second.system
    assert first.user != second.user
    assert first.stage == canon.STAGE
    assert first.schema is canon.NEWS_SCHEMA


def test_the_prompt_carries_the_vocabulary_the_date_and_the_links_but_no_channel() -> None:
    """The channel name would invite channel branding into a neutral sentence."""
    request = build_prompt(VOCABULARY, POST)

    assert "ai — ИИ" in request.system
    assert "robotics — Робототехника" in request.system
    assert "2026-09-21" in request.user
    assert "https://sber.ru/gigaagent" in request.user
    assert "exploitex" not in request.system
    assert "exploitex" not in request.user


# ------------------------------------------------------------------------------- items


def test_a_two_item_answer_parses_to_two_items_with_facets_and_entities() -> None:
    """One post, two events. This is why the unit is an item and not a post (ADR-003)."""
    parsed = parse_items(
        answer(
            item(
                canonical_sentence="Сбер представил ИИ-агента ГигаАгента.",
                fragment="Сбер показал ГигаАгента",
                entities=[
                    {"name": "Сбер", "kind": "company", "role": "subject"},
                    {"name": "ГигаАгент", "kind": "product", "role": "subject"},
                ],
            ),
            item(
                canonical_sentence="Яндекс обновил голосовой ассистент Алису.",
                event_type={"slug": "update", "confidence": 0.8},
                entities=[{"name": "Яндекс", "kind": "company", "role": "subject"}],
            ),
        ),
        VOCABULARY,
        POST,
    )

    assert [entry.idx for entry in parsed.items] == [0, 1]
    first, second = parsed.items
    assert slugs(first, "domain") == ["ai"]
    assert (first.event_type, first.geo) == ("release", "ru")
    assert (second.event_type, second.geo) == ("update", "ru")
    assert [entity.name for entity in first.entities] == ["Сбер", "ГигаАгент"]
    assert [entity.kind for entity in first.entities] == ["company", "product"]
    assert first.fragment == "Сбер показал ГигаАгента"
    # The facet id, not just the slug: it is what writes `news_facets`.
    assert [facet.value_id for facet in first.facets] == [11, 31, 41]
    assert parsed.proposals == ()
    assert parsed.counters == canon.CanonCounters()


def test_two_items_from_one_post_get_different_content_hashes() -> None:
    """`content_sha256` keys gold labels (ADR-038), so two items must not collide."""
    parsed = parse_items(
        answer(
            item(canonical_sentence="Первое событие."),
            item(canonical_sentence="Второе событие."),
        ),
        VOCABULARY,
        POST,
    )

    first, second = parsed.items
    assert first.content_sha256 != second.content_sha256
    assert first.content_sha256 == canon.content_sha256("Первое событие.", POST.permalink)


def test_an_empty_items_array_is_accepted() -> None:
    """Some posts really are not news. An empty answer is a judgement, not a failure."""
    parsed = parse_items(answer(), VOCABULARY, POST)

    assert parsed.items == ()
    assert parsed.proposals == ()
    assert parsed.counters == canon.CanonCounters()


# --------------------------------------------------------------- the gate and proposals


def test_an_unknown_domain_becomes_other_plus_one_proposal() -> None:
    """ADR-064. The post is kept, marked and countable — never dropped for a facet."""
    parsed = parse_items(
        answer(item(domain=[{"slug": "entertainment", "confidence": 0.7}])),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["other"]
    # The model's own confidence survives the fallback: `other` at 0.7 is honest,
    # `other` at 1.0 would claim a certainty nobody has.
    assert [facet.confidence for facet in entry.facets if facet.axis == "domain"] == [0.7]
    (proposal,) = parsed.proposals
    assert (proposal.axis, proposal.slug, proposal.facet_id) == ("domain", "entertainment", 1)
    assert proposal.item_indexes == (0,)


def test_the_same_unknown_value_named_twice_is_one_proposal_with_two_items() -> None:
    """`tag_candidates` is keyed on `(facet_id, proposed_slug)`; the evidence is per item."""
    parsed = parse_items(
        answer(
            item(domain=[{"slug": "entertainment", "confidence": 0.7}]),
            item(domain=[{"slug": "entertainment", "confidence": 0.5}]),
        ),
        VOCABULARY,
        POST,
    )

    (proposal,) = parsed.proposals
    assert proposal.item_indexes == (0, 1)


def test_an_axis_miss_and_a_proposed_tag_for_it_collapse_into_one_proposal() -> None:
    """The model usually does both. Two rows would double-count the ADR-020 threshold."""
    parsed = parse_items(
        answer(
            item(
                domain=[{"slug": "entertainment", "confidence": 0.7}],
                proposed_tags=[
                    {
                        "axis": "domain",
                        "slug": "Entertainment",
                        "label_ru": "Развлечения",
                        "justification_ru": "Телевизионная премия",
                    }
                ],
            )
        ),
        VOCABULARY,
        POST,
    )

    (proposal,) = parsed.proposals
    assert (proposal.slug, proposal.label_ru) == ("entertainment", "Развлечения")
    assert proposal.justification_ru == "Телевизионная премия"


def test_an_alias_resolves_before_the_lookup_and_proposes_nothing() -> None:
    """Aliases run first (ADR-020), or every Russian synonym becomes a candidate."""
    parsed = parse_items(
        answer(item(domain=[{"slug": "нейросети", "confidence": 0.9}])),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["ai"]
    assert parsed.proposals == ()


def test_a_proposal_naming_a_value_the_vocabulary_already_has_is_not_queued() -> None:
    """Asking an admin to promote a live value is noise, not evidence."""
    parsed = parse_items(
        answer(item(proposed_tags=[{"axis": "domain", "slug": "ai", "label_ru": "ИИ"}])),
        VOCABULARY,
        POST,
    )

    assert parsed.proposals == ()


def test_a_proposed_slug_with_no_ascii_left_is_dropped_and_counted() -> None:
    """A slug is a `tag_candidates` key. The item still keeps its fallback value."""
    parsed = parse_items(
        answer(
            item(
                domain=[{"slug": "развлечения", "confidence": 0.6}],
                proposed_tags=[{"axis": "domain", "slug": "развлечения"}],
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["other"]
    assert parsed.proposals == ()
    assert parsed.counters.dropped_proposals == 2


# ---------------------------------------------------------------------- axis fallbacks


def test_an_unknown_geo_becomes_global() -> None:
    parsed = parse_items(answer(item(geo={"slug": "brazil", "confidence": 0.8})), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.geo == "global"
    assert slugs(entry, "geo") == ["global"]
    assert [proposal.slug for proposal in parsed.proposals] == ["brazil"]


def test_an_unknown_event_type_becomes_other() -> None:
    parsed = parse_items(
        answer(item(event_type={"slug": "rumour", "confidence": 0.4})), VOCABULARY, POST
    )

    (entry,) = parsed.items
    assert entry.event_type == "other"
    assert [proposal.slug for proposal in parsed.proposals] == ["rumour"]


def test_an_unknown_industry_is_dropped_because_the_axis_may_be_empty() -> None:
    """`industry` is the one axis with no fallback: most news has no industry at all."""
    parsed = parse_items(
        answer(item(industry=[{"slug": "logistics", "confidence": 0.5}])), VOCABULARY, POST
    )

    (entry,) = parsed.items
    assert slugs(entry, "industry") == []
    assert [proposal.slug for proposal in parsed.proposals] == ["logistics"]


def test_a_required_axis_the_model_left_empty_falls_back_too() -> None:
    """Required means required. An empty `domain` would write an item with no axis."""
    parsed = parse_items(answer(item(domain=[])), VOCABULARY, POST)

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["other"]
    assert [facet.confidence for facet in entry.facets if facet.axis == "domain"] == [1.0]
    assert parsed.proposals == ()


def test_four_domains_are_trimmed_to_the_three_highest_confidences() -> None:
    """Not an error — the trim is the rule (`max_values` = 3)."""
    parsed = parse_items(
        answer(
            item(
                domain=[
                    {"slug": "crypto", "confidence": 0.2},
                    {"slug": "ai", "confidence": 0.9},
                    {"slug": "software", "confidence": 0.4},
                    {"slug": "robotics", "confidence": 0.6},
                ]
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["ai", "robotics", "software"]


def test_two_unknown_domains_collapse_onto_one_other_and_keep_both_proposals() -> None:
    """`news_facets` is keyed on `(news, facet_value)`, so `other` cannot appear twice."""
    parsed = parse_items(
        answer(
            item(
                domain=[
                    {"slug": "entertainment", "confidence": 0.4},
                    {"slug": "sports", "confidence": 0.8},
                ]
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert slugs(entry, "domain") == ["other"]
    assert [facet.confidence for facet in entry.facets if facet.axis == "domain"] == [0.8]
    assert [proposal.slug for proposal in parsed.proposals] == ["entertainment", "sports"]


# ------------------------------------------------------------------------- the fragment


def test_a_quote_the_post_does_not_contain_leaves_the_fragment_null_and_counts_it() -> None:
    """A hallucinated sentence with a hallucinated quote hides better than one without."""
    parsed = parse_items(answer(item(fragment="Сбер закрыл ГигаАгента навсегда")), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.fragment is None
    assert parsed.counters.fragment_mismatches == 1


def test_a_quote_spanning_a_line_break_still_matches() -> None:
    """Reflowing a newline into a space is not a hallucination, so it is not counted."""
    parsed = parse_items(answer(item(fragment="ИИ-агента. Яндекс обновил Алису")), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.fragment == "ИИ-агента. Яндекс обновил Алису"
    assert parsed.counters.fragment_mismatches == 0


def test_a_missing_quote_is_not_a_mismatch() -> None:
    parsed = parse_items(answer(item(fragment=None)), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.fragment is None
    assert parsed.counters.fragment_mismatches == 0


# -------------------------------------------------------------------------- the entities


def test_an_entity_name_that_normalizes_to_empty_is_dropped_and_counted() -> None:
    parsed = parse_items(
        answer(
            item(
                entities=[
                    {"name": "  ...  ", "kind": "company", "role": "subject"},
                    {"name": "Сбер", "kind": "company", "role": "subject"},
                ]
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert [entity.name for entity in entry.entities] == ["Сбер"]
    assert parsed.counters.dropped_entities == 1


def test_entities_deduplicate_on_kind_and_normalized_name_keeping_the_first_spelling() -> None:
    parsed = parse_items(
        answer(
            item(
                entities=[
                    {"name": "OpenAI", "kind": "company", "role": "subject"},
                    {"name": "openai,", "kind": "company", "role": "mentioned"},
                    {"name": "OpenAI", "kind": "product", "role": "mentioned"},
                ]
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert [(entity.name, entity.kind, entity.role) for entity in entry.entities] == [
        ("OpenAI", "company", "subject"),
        ("OpenAI", "product", "mentioned"),
    ]
    assert entry.entities[0].name_normalized == "openai"


def test_sber_and_sberbank_stay_two_entities() -> None:
    """No LLM entity resolution in phase 3. `entities.aliases` waits for its decision."""
    parsed = parse_items(
        answer(
            item(
                entities=[
                    {"name": "Сбер", "kind": "company", "role": "subject"},
                    {"name": "Сбербанк", "kind": "company", "role": "mentioned"},
                ]
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert len(entry.entities) == 2


# ------------------------------------------------------------------------- the sentence


def test_an_item_with_a_blank_sentence_is_dropped_and_the_rest_are_renumbered() -> None:
    """`idx` is the export sort key and `news.canonical_sentence` is NOT NULL."""
    parsed = parse_items(
        answer(
            item(canonical_sentence="   "),
            item(canonical_sentence="Яндекс обновил Алису."),
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert (entry.idx, entry.canonical_sentence) == (0, "Яндекс обновил Алису.")
    assert parsed.counters.dropped_items == 1


def test_a_sentence_broken_across_lines_is_collapsed_to_one() -> None:
    parsed = parse_items(
        answer(item(canonical_sentence="Сбер представил\n  ГигаАгента.")), VOCABULARY, POST
    )

    (entry,) = parsed.items
    assert entry.canonical_sentence == "Сбер представил ГигаАгента."
