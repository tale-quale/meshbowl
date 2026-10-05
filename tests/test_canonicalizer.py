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
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from meshbowl.llm.base import canonical_json, parse_answer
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


def values(*rows: tuple[int, str, str, str]) -> tuple[VocabularyValue, ...]:
    return tuple(
        VocabularyValue(id=id_, slug=slug, label_ru=label_ru, label_en=label_en)
        for id_, slug, label_ru, label_en in rows
    )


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
                (11, "ai", "ИИ", "AI"),
                (12, "software", "ПО и разработка", "Software and development"),
                (13, "robotics", "Робототехника", "Robotics"),
                (14, "crypto", "Крипто и блокчейн", "Crypto and blockchain"),
                (15, "other", "Другое", "Other"),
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
            values=values(
                (21, "media", "Медиа и развлечения", "Media and entertainment"),
                (22, "finance", "Финансы", "Finance"),
            ),
        ),
        VocabularyAxis(
            id=3,
            key="event_type",
            label_ru="Тип события",
            is_required=True,
            values=values(
                (31, "release", "Релиз или запуск", "Release or launch"),
                (32, "update", "Обновление", "Update"),
                (33, "other", "Другое", "Other"),
            ),
        ),
        VocabularyAxis(
            id=4,
            key="geo",
            label_ru="География",
            is_required=True,
            values=values(
                (41, "ru", "Россия", "Russia"),
                (42, "global", "Без привязки к стране", "No specific country"),
            ),
        ),
    )
)


def item(**overrides: Any) -> dict[str, Any]:
    """One answer item with every required field filled, so a test names only its point."""
    base: dict[str, Any] = {
        "canonical_sentence": "Сбер представил ИИ-агента ГигаАгента.",
        "fragment": "Яндекс обновил Алису",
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
    """Prompt caching pays for the ~600-token prefix once instead of 1,836 times.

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

    assert "- ai: AI" in request.system
    assert "- robotics: Robotics" in request.system
    assert "2026-09-21" in request.user
    assert "https://sber.ru/gigaagent" in request.user
    assert "exploitex" not in request.system
    assert "exploitex" not in request.user


def test_the_system_prompt_contains_no_cyrillic() -> None:
    """Every instruction is English; only the post keeps its language (ADR-073)."""
    system = build_prompt(VOCABULARY, POST).system

    assert re.search("[\u0400-\u04ff]", system) is None


def test_rule_3_names_russian_and_the_system_prompt_still_contains_no_cyrillic() -> None:
    """The rule names the language in English words, so the prompt stays English (ADR-111)."""
    system = build_prompt(VOCABULARY, POST).system

    # The rules are wrapped, so the sentence is read with the line breaks folded.
    rules = canon.normalize_whitespace(system)
    assert (
        "3. canonical_sentence: one sentence in the language of the post. "
        "Never translate: a Russian post gets a Russian sentence. "
        "Facts only: who did what, what changed. "
        "No emoji, no hashtags, no calls to subscribe, no judgements and no channel name. "
        "4. fragment: required."
    ) in rules
    assert re.search("[\u0400-\u04ff]", system) is None


def test_the_system_prompt_ends_with_the_schema_text_and_the_request_keeps_the_schema() -> None:
    """`strict` allows an empty `domain`; only the text copy stopped it (ADR-074)."""
    request = build_prompt(VOCABULARY, POST)
    schema_text = canonical_json(canon.NEWS_SCHEMA)

    assert request.system.endswith(f"\n\nResponse schema:\n{schema_text}")
    assert "\n" not in schema_text
    assert request.system.count("Response schema:") == 1
    assert request.schema is canon.NEWS_SCHEMA


def test_an_axis_header_is_built_from_the_key_and_the_flags() -> None:
    system = build_prompt(VOCABULARY, POST).system

    assert "domain: required, 1 to 3 values:" in system
    assert "industry: optional, 0 to 2 values:" in system
    assert "event_type: required, exactly one value:" in system


def test_a_value_renders_with_its_english_label_and_a_null_one_as_its_slug() -> None:
    """An admin may promote a value before anybody writes its English label."""
    vocabulary = VocabularySnapshot(
        axes=(
            VocabularyAxis(
                id=3,
                key="event_type",
                label_ru="Тип события",
                is_required=True,
                values=(
                    VocabularyValue(
                        id=31,
                        slug="incident",
                        label_ru="Инцидент, утечка, сбой",
                        label_en="Incident, leak, outage",
                    ),
                    VocabularyValue(id=32, slug="lawsuit", label_ru="Судебный иск"),
                ),
            ),
        )
    )

    lines = build_prompt(vocabulary, POST).system.splitlines()

    assert "- incident: Incident, leak, outage" in lines
    assert "- lawsuit" in lines


def test_the_user_part_has_english_headers_and_the_post_text_byte_for_byte() -> None:
    post = CanonPost(
        id=3,
        permalink="https://t.me/exploitex/101",
        published_at=datetime(2026, 9, 23, 8, 0, tzinfo=UTC),
        text="  Первая строка — «цитата»\u200b\n\n\tвторая строка…  ",
        links=("https://example.com/a?b=1", "https://t.me/exploitex"),
    )

    user = build_prompt(VOCABULARY, post).user

    assert user == (
        "Published: 2026-09-23\n\n"
        "Links:\n- https://example.com/a?b=1\n- https://t.me/exploitex\n\n"
        f"Post text:\n{post.text}"
    )
    assert user.encode("utf-8").endswith(post.text.encode("utf-8"))


# ------------------------------------------------------------ channel identity (ADR-078)

OWN_USERNAMES = ("remedia", "zadrot")


def promoted(*links: str, text: str = "Сбер показал ГигаАгента.\n\n👍 Бэкдор") -> CanonPost:
    """A post of `remedia`, which also answers to the alias `zadrot`."""
    return CanonPost(
        id=4,
        permalink="https://t.me/remedia/500",
        published_at=datetime(2026, 9, 23, 8, 0, tzinfo=UTC),
        text=text,
        links=links,
        own_usernames=OWN_USERNAMES,
    )


@pytest.mark.parametrize(
    "link",
    [
        pytest.param("https://t.me/remedia", id="own root"),
        pytest.param("https://t.me/remedia/", id="own root, trailing slash"),
        pytest.param("https://t.me/remedia/499", id="own post"),
        pytest.param("https://t.me/remedia/499?single", id="own post, with a query"),
        pytest.param("https://t.me/s/remedia", id="/s/ form, root"),
        pytest.param("https://t.me/s/remedia/499", id="/s/ form, post"),
        pytest.param("https://t.me/zadrot", id="an alias"),
        pytest.param("https://t.me/zadrot/12", id="an alias, post"),
        pytest.param("https://t.me/ReMedia", id="different letter case"),
        pytest.param("https://T.ME/REMEDIA/499", id="upper-case host and name"),
        pytest.param("http://t.me/remedia", id="http"),
        pytest.param("https://www.t.me/remedia", id="www."),
        pytest.param("https://telegram.me/remedia", id="telegram.me"),
        pytest.param("http://www.telegram.me/s/zadrot/12", id="telegram.me, every variant"),
        pytest.param("https://t.me/+AbCdEf123456", id="+ invite"),
        pytest.param("https://t.me/joinchat/AAAAAEabcdef", id="joinchat"),
        pytest.param("https://telegram.me/joinchat/AAAAAEabcdef", id="joinchat, telegram.me"),
        pytest.param("https://t.me/boost/remedia", id="own boost"),
        pytest.param("https://t.me/boost/somebody_else", id="another channel's boost"),
    ],
)
def test_a_promotion_link_is_absent_from_the_user_part(link: str) -> None:
    user = build_prompt(VOCABULARY, promoted("https://sber.ru/gigaagent", link)).user

    assert link not in user
    assert "Links:\n- https://sber.ru/gigaagent\n\n" in user


def test_other_channels_and_external_links_stay_in_their_stored_order() -> None:
    """A link to another channel can be the source of the news, so it is not promotion."""
    post = promoted(
        "https://t.me/remedia",
        "https://t.me/neuroset_vidit/7",
        "https://t.me/+AbCdEf123456",
        "https://sber.ru/gigaagent",
        "https://t.me/s/exploitex",
        "https://t.me/boost/remedia",
        "https://example.com/t.me/remedia",
        "https://t.me/remedia_news",
    )

    user = build_prompt(VOCABULARY, post).user

    assert (
        "Links:\n"
        "- https://t.me/neuroset_vidit/7\n"
        "- https://sber.ru/gigaagent\n"
        "- https://t.me/s/exploitex\n"
        "- https://example.com/t.me/remedia\n"
        "- https://t.me/remedia_news\n\n"
    ) in user


def test_a_post_whose_links_are_all_dropped_has_no_links_header() -> None:
    post = promoted(
        "https://t.me/remedia", "https://t.me/+AbCdEf123456", "https://t.me/boost/remedia"
    )

    user = build_prompt(VOCABULARY, post).user

    assert "Links:" not in user
    assert user == f"Published: 2026-09-23\n\nPost text:\n{post.text}"


def test_the_filter_leaves_the_post_text_and_the_stored_links_alone() -> None:
    """Only the prompt changes: the text keeps its signature and its own link."""
    text = "  Сбер показал ГигаАгента — https://t.me/remedia​\n\n👍 Бэкдор @remedia  "
    post = promoted("https://t.me/remedia", "https://sber.ru/gigaagent", text=text)

    user = build_prompt(VOCABULARY, post).user

    assert user.encode("utf-8").endswith(f"Post text:\n{text}".encode())
    assert post.links == ("https://t.me/remedia", "https://sber.ru/gigaagent")


def test_the_own_usernames_never_reach_the_prompt() -> None:
    request = build_prompt(VOCABULARY, promoted("https://t.me/zadrot", text="Просто текст."))

    assert "remedia" not in request.system + request.user
    assert "zadrot" not in request.system + request.user


def test_the_system_prompt_carries_rule_9_after_rule_8_and_keeps_the_first_eight() -> None:
    system = build_prompt(VOCABULARY, POST).system

    assert re.search("[Ѐ-ӿ]", system) is None
    rule_8 = system.index("\n8. confidence: from 0 to 1")
    rule_9 = system.index("\n9. A subscribe footer or a channel signature is not part of the news.")
    assert rule_8 < rule_9 < system.index("\nAnswer with JSON only")
    assert "Do not name the\n   publishing channel as the actor" in system
    assert "in the first person about its own organisation, name that organisation." in system
    assert "\n10. " not in system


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
    """A hallucinated sentence with a hallucinated quote hides better than one without.

    The item itself survives: one bad quote must not cost the sentence or its facets.
    """
    parsed = parse_items(
        answer(
            item(
                canonical_sentence="Сбер представил ИИ-агента ГигаАгента.",
                fragment="Сбер закрыл ГигаАгента навсегда",
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert entry.fragment is None
    assert parsed.counters.fragment_mismatches == 1
    assert entry.canonical_sentence == "Сбер представил ИИ-агента ГигаАгента."
    assert slugs(entry, "domain") == ["ai"]
    assert (entry.event_type, entry.geo) == ("release", "ru")


def test_a_quote_spanning_a_line_break_still_matches() -> None:
    """Reflowing a newline into a space is not a hallucination, so it is not counted."""
    parsed = parse_items(answer(item(fragment="ИИ-агента. Яндекс обновил Алису")), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.fragment == "ИИ-агента. Яндекс обновил Алису"
    assert parsed.counters.fragment_mismatches == 0


TYPOGRAPHY_POST = CanonPost(
    id=2,
    permalink="https://t.me/exploitex/101",
    published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
    # An em dash, guillemets and an emoji-modifier selector after the rocket: the three
    # things a model copying faithfully re-types differently (ADR-071).
    text=(
        "Сбер показал ГигаАгента \u2014 агента \u00abнового поколения\u00bb "
        "\U0001f680\ufe0f уже сегодня"
    ),
)


def test_a_quote_with_typography_swapped_is_accepted_and_stored_as_written() -> None:
    """A swapped dash, swapped quotes and a dropped U+FE0F are typography, not fabrication."""
    quote = 'ГигаАгента - агента "нового поколения" \U0001f680 уже'
    parsed = parse_items(answer(item(fragment=quote)), VOCABULARY, TYPOGRAPHY_POST)

    (entry,) = parsed.items
    assert parsed.counters.fragment_mismatches == 0
    # The model's own text, not the normalized form and not the post's span.
    assert entry.fragment == quote


def test_normalize_for_match_folds_dashes_quotes_and_invisibles() -> None:
    text = (
        "a\u2014b\u2013c\u2012d\u2212e \u00abf\u00bb \u201cg\u201d \u201eh\u201f "
        "i\u200bj\u200ck\u200dl\ufeffm\ufe0en\ufe0f"
    )
    assert canon.normalize_for_match(text) == 'a-b-c-d-e "f" "g" "h" ijklmn'


def test_a_genuine_quote_longer_than_two_hundred_characters_is_kept_whole() -> None:
    """The prompt asks for 200 characters; a longer verbatim quote is still evidence."""
    sentence = "Сбер показал ГигаАгента, автономного ИИ-агента для бизнеса и частных клиентов. "
    long_post = CanonPost(
        id=3,
        permalink="https://t.me/exploitex/102",
        published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
        text=sentence * 4,
    )
    quote = (sentence * 3).strip()
    assert len(quote) > canon.MAX_FRAGMENT_CHARS

    parsed = parse_items(answer(item(fragment=quote)), VOCABULARY, long_post)

    (entry,) = parsed.items
    assert entry.fragment == quote
    assert parsed.counters.fragment_mismatches == 0


def test_an_answer_with_no_fragment_fails_the_schema() -> None:
    """The quote is required, so a model can no longer omit it (ADR-071)."""
    no_fragment = item()
    del no_fragment["fragment"]

    checked = parse_answer(json.dumps(answer(no_fragment), ensure_ascii=False), canon.NEWS_SCHEMA)

    assert checked.error is not None
    assert "fragment" in checked.error


def test_a_null_or_empty_fragment_fails_the_schema() -> None:
    for fragment in (None, ""):
        checked = parse_answer(
            json.dumps(answer(item(fragment=fragment)), ensure_ascii=False), canon.NEWS_SCHEMA
        )
        assert checked.error is not None


def test_a_missing_quote_that_reaches_the_parser_counts_as_a_mismatch() -> None:
    """Only an answer cached under an older schema can get here without a quote.

    Counting it keeps `fragment IS NULL` meaning one thing, and verified = items minus mismatches.
    """
    parsed = parse_items(answer(item(fragment=None)), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.fragment is None
    assert parsed.counters.fragment_mismatches == 1


# ------------------------------------------------------------- the language (ADR-110)

ENGLISH_SENTENCE = "Sber presented the GigaAgent AI agent."


def test_a_sentence_with_no_cyrillic_letter_for_a_russian_post_is_counted_and_kept() -> None:
    """Only the counter moves: the sentence is stored as the model wrote it."""
    parsed = parse_items(answer(item(canonical_sentence=ENGLISH_SENTENCE)), VOCABULARY, POST)

    (entry,) = parsed.items
    assert parsed.counters.sentences_not_russian == 1
    assert entry.canonical_sentence == ENGLISH_SENTENCE
    assert entry.lang == "ru"
    # The quote is checked on its own: this one is in the post.
    assert entry.fragment == "Яндекс обновил Алису"
    assert parsed.counters.fragment_mismatches == 0


def test_a_russian_sentence_around_latin_names_passes() -> None:
    """More Latin than Cyrillic letters, and still Russian: one Cyrillic letter is enough."""
    parsed = parse_items(
        answer(item(canonical_sentence="Игра SLAM TANK вышла в Steam Early Access.")),
        VOCABULARY,
        POST,
    )

    assert parsed.counters.sentences_not_russian == 0


@pytest.mark.parametrize("sentence", ["Ёж released.", "Released ё."])
def test_the_letter_yo_counts_as_cyrillic(sentence: str) -> None:
    """Both forms of the letter sit outside the range from А to я, so the check names them."""
    parsed = parse_items(answer(item(canonical_sentence=sentence)), VOCABULARY, POST)

    assert parsed.counters.sentences_not_russian == 0


def test_a_post_with_no_cyrillic_letter_is_not_checked() -> None:
    """An English sentence is the right answer for a post with no Russian in it."""
    english_post = CanonPost(
        id=4,
        permalink="https://t.me/exploitex/103",
        published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
        text="Sber showed GigaAgent, an autonomous AI agent.",
    )
    parsed = parse_items(
        answer(item(canonical_sentence=ENGLISH_SENTENCE, fragment="Sber showed GigaAgent")),
        VOCABULARY,
        english_post,
    )

    assert parsed.counters == canon.CanonCounters()


def test_a_russian_post_with_more_latin_than_cyrillic_letters_is_checked() -> None:
    """The test is one Cyrillic letter in the post, not a majority of them."""
    latin_heavy = CanonPost(
        id=5,
        permalink="https://t.me/exploitex/104",
        published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
        text="Игра SLAM TANK is out now in Steam Early Access",
    )
    parsed = parse_items(
        answer(item(canonical_sentence="SLAM TANK is out in Steam.", fragment="SLAM TANK")),
        VOCABULARY,
        latin_heavy,
    )

    assert parsed.counters.sentences_not_russian == 1


def test_each_translated_sentence_of_an_answer_is_counted() -> None:
    parsed = parse_items(
        answer(
            item(canonical_sentence=ENGLISH_SENTENCE),
            item(canonical_sentence="Яндекс обновил Алису."),
            item(canonical_sentence="Yandex updated Alice."),
        ),
        VOCABULARY,
        POST,
    )

    assert len(parsed.items) == 3
    assert parsed.counters.sentences_not_russian == 2


def test_merging_counters_adds_the_translated_sentences() -> None:
    total = canon.CanonCounters(sentences_not_russian=1)
    total.merge(canon.CanonCounters(sentences_not_russian=2, fragment_mismatches=1))

    assert (total.sentences_not_russian, total.fragment_mismatches) == (3, 1)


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
