"""The canonicalizer stage: a post in, checked news items out.

No database and no provider. Everything here is `build_prompt` and `parse_items` over
a hand-built vocabulary snapshot, which is the whole reason the stage was written as
pure functions: the gate, the fallbacks and the entity rules are where the bugs live,
and none of them need Postgres to show up.

The vocabulary below mirrors the shape of `configs/facets.yaml`, not its size: the two
axes that are left, `event_type` and `geo`. An item's subjects are keywords, and their
rules are tested at the end of this file (ADR-125 to ADR-128).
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
            id=3,
            key="event_type",
            label_ru="Тип события",
            is_required=True,
            values=values(
                (31, "release", "Релиз или запуск", "Release or launch"),
                (32, "update", "Обновление", "Update"),
                (33, "other", "Другое", "Other"),
            ),
            aliases={"запуск": "release"},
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
        "event_type": {"slug": "release", "confidence": 0.9},
        "geo": {"slug": "ru", "confidence": 0.95},
        "entities": [],
        "keywords": ["технологии", "искусственный интеллект"],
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

    assert "- release: Release or launch" in request.system
    assert "- ru: Russia" in request.system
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
    """`strict` allowed an empty array for an axis; only the text copy stopped it (ADR-074)."""
    request = build_prompt(VOCABULARY, POST)
    schema_text = canonical_json(canon.NEWS_SCHEMA)

    assert request.system.endswith(f"\n\nResponse schema:\n{schema_text}")
    assert "\n" not in schema_text
    assert request.system.count("Response schema:") == 1
    assert request.schema is canon.NEWS_SCHEMA


def test_an_axis_header_is_built_from_the_key_and_the_flags() -> None:
    system = build_prompt(VOCABULARY, POST).system

    assert "event_type: required, exactly one value:" in system
    assert "geo: required, exactly one value:" in system


def test_the_vocabulary_block_shows_the_two_axes_and_no_other() -> None:
    """`domain` and `industry` left the prompt in the change that brought keywords (ADR-127)."""
    system = build_prompt(VOCABULARY, POST).system

    block = system[system.index("Facet vocabulary:") : system.index("Response schema:")]
    headers = [line for line in block.splitlines() if line.endswith(":") and line[0] != "-"]
    assert headers == [
        "Facet vocabulary:",
        "event_type: required, exactly one value:",
        "geo: required, exactly one value:",
    ]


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


RULE_10 = (
    "10. keywords: the subjects this news item is about, as Russian words in Cyrillic "
    "letters, lowercase, in dictionary form. Each keyword is one to three words long. "
    "Start with the wide area, the way a news site names its sections, then name the "
    "narrower subjects. List every subject the item really has: usually five or more. "
    "Never add a keyword only to reach a number; a short item may have fewer. Never "
    "leave out a subject because the list is already long. A keyword is a subject, never "
    'what happened: words like "release", "update", "research" or "announcement" are not '
    "keywords. Never a name of a company, a product or a person: every name goes to "
    "entities and not here. Keep Latin letters only for a term that has no Russian form."
)
"""Rule 10 as `docs/epics/keywords-and-groups.md` writes it. Only the line breaks are free."""


def test_the_system_prompt_holds_rule_10_word_for_word_after_rule_9() -> None:
    """The wording is the one that was tried, so a changed word is a changed measurement."""
    system = build_prompt(VOCABULARY, POST).system

    # The rules are wrapped, so the rule is read with the line breaks folded.
    rules = canon.normalize_whitespace(system)
    assert f"name that organisation. {RULE_10} Answer with JSON only" in rules
    rule_9 = system.index("\n9. A subscribe footer")
    assert rule_9 < system.index("\n10. keywords:") < system.index("\nAnswer with JSON only")
    assert "\n11. " not in system


def test_the_system_prompt_with_rule_10_holds_no_cyrillic_and_names_no_old_axis() -> None:
    """The rule asks for Russian keywords in English words (ADR-073, ADR-126)."""
    system = build_prompt(VOCABULARY, POST).system

    assert re.search("[Ѐ-ӿ]", system) is None
    assert "domain" not in system
    assert "industry" not in system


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
    assert (first.event_type, first.geo) == ("release", "ru")
    assert (second.event_type, second.geo) == ("update", "ru")
    assert [entity.name for entity in first.entities] == ["Сбер", "ГигаАгент"]
    assert [entity.kind for entity in first.entities] == ["company", "product"]
    assert first.fragment == "Сбер показал ГигаАгента"
    # The facet id, not just the slug: it is what writes `news_facets`.
    assert [facet.value_id for facet in first.facets] == [31, 41]
    assert first.keywords == ("технологии", "искусственный интеллект")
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


def test_an_unknown_event_type_becomes_other_plus_one_proposal() -> None:
    """ADR-064. The post is kept, marked and countable — never dropped for a facet."""
    parsed = parse_items(
        answer(item(event_type={"slug": "rumour", "confidence": 0.7})),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert entry.event_type == "other"
    assert slugs(entry, "event_type") == ["other"]
    # The model's own confidence survives the fallback: `other` at 0.7 is honest,
    # `other` at 1.0 would claim a certainty nobody has.
    assert [facet.confidence for facet in entry.facets if facet.axis == "event_type"] == [0.7]
    (proposal,) = parsed.proposals
    assert (proposal.axis, proposal.slug, proposal.facet_id) == ("event_type", "rumour", 3)
    assert proposal.item_indexes == (0,)


def test_the_same_unknown_value_named_twice_is_one_proposal_with_two_items() -> None:
    """`tag_candidates` is keyed on `(facet_id, proposed_slug)`; the evidence is per item."""
    parsed = parse_items(
        answer(
            item(event_type={"slug": "rumour", "confidence": 0.7}),
            item(event_type={"slug": "rumour", "confidence": 0.5}),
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
                event_type={"slug": "rumour", "confidence": 0.7},
                proposed_tags=[
                    {
                        "axis": "event_type",
                        "slug": "Rumour",
                        "label_ru": "Слух",
                        "justification_ru": "Неподтверждённое сообщение",
                    }
                ],
            )
        ),
        VOCABULARY,
        POST,
    )

    (proposal,) = parsed.proposals
    assert (proposal.slug, proposal.label_ru) == ("rumour", "Слух")
    assert proposal.justification_ru == "Неподтверждённое сообщение"


def test_an_alias_resolves_before_the_lookup_and_proposes_nothing() -> None:
    """Aliases run first (ADR-020), or every Russian synonym becomes a candidate."""
    parsed = parse_items(
        answer(item(event_type={"slug": "запуск", "confidence": 0.9})),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert entry.event_type == "release"
    assert parsed.proposals == ()


def test_a_proposal_naming_a_value_the_vocabulary_already_has_is_not_queued() -> None:
    """Asking an admin to promote a live value is noise, not evidence."""
    parsed = parse_items(
        answer(
            item(proposed_tags=[{"axis": "event_type", "slug": "update", "label_ru": "Обновление"}])
        ),
        VOCABULARY,
        POST,
    )

    assert parsed.proposals == ()


def test_a_proposed_slug_with_no_ascii_left_is_dropped_and_counted() -> None:
    """A slug is a `tag_candidates` key. The item still keeps its fallback value."""
    parsed = parse_items(
        answer(
            item(
                event_type={"slug": "слух", "confidence": 0.6},
                proposed_tags=[{"axis": "event_type", "slug": "слух"}],
            )
        ),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert entry.event_type == "other"
    assert parsed.proposals == ()
    assert parsed.counters.dropped_proposals == 2


def test_a_proposal_for_an_axis_that_left_the_prompt_is_dropped_and_counted() -> None:
    """The schema rejects such an answer first; the parser does not queue it either."""
    parsed = parse_items(
        answer(item(proposed_tags=[{"axis": "domain", "slug": "entertainment"}])),
        VOCABULARY,
        POST,
    )

    assert len(parsed.items) == 1
    assert parsed.proposals == ()
    assert parsed.counters.dropped_proposals == 1


# ---------------------------------------------------------------------- axis fallbacks


def test_an_unknown_geo_becomes_global() -> None:
    parsed = parse_items(answer(item(geo={"slug": "brazil", "confidence": 0.8})), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.geo == "global"
    assert slugs(entry, "geo") == ["global"]
    assert [proposal.slug for proposal in parsed.proposals] == ["brazil"]


@pytest.mark.parametrize("claim", [None, {"slug": "  ", "confidence": 0.4}], ids=["null", "blank"])
def test_a_required_axis_the_model_left_empty_falls_back_too(claim: Any) -> None:
    """Required means required. An empty `event_type` would write an item with no axis."""
    parsed = parse_items(answer(item(event_type=claim)), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.event_type == "other"
    assert [facet.confidence for facet in entry.facets if facet.axis == "event_type"] == [1.0]
    assert parsed.proposals == ()


def test_an_array_on_an_axis_is_not_read_as_claims() -> None:
    """Both axes hold one object. The arrays of `domain` and `industry` left with them."""
    parsed = parse_items(
        answer(item(geo=[{"slug": "ru", "confidence": 0.9}])),
        VOCABULARY,
        POST,
    )

    (entry,) = parsed.items
    assert entry.geo == "global"
    assert [facet.confidence for facet in entry.facets if facet.axis == "geo"] == [1.0]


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
    assert entry.keywords == ("технологии", "искусственный интеллект")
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


# -------------------------------------------------- the keywords (ADR-126 to ADR-128)

#: The curly double quotes, by code point: the edge table of a keyword adds them.
LEFT_QUOTE, RIGHT_QUOTE = chr(0x201C), chr(0x201D)


def keywords_of(
    *keywords: Any, entities: tuple[dict[str, str], ...] = (), post: CanonPost = POST
) -> tuple[tuple[str, ...], canon.CanonCounters]:
    """The stored keywords of a one-item answer, and what the answer counted."""
    parsed = parse_items(
        answer(item(keywords=list(keywords), entities=list(entities))), VOCABULARY, post
    )
    (entry,) = parsed.items
    return entry.keywords, parsed.counters


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        pytest.param("C++", "c++", id="a plus at the end stays"),
        pytest.param(" C# ", "c#", id="a hash at the end stays"),
        pytest.param("#ИИ", "ии", id="a hash in front goes"),
        pytest.param("Искусственный \n  Интеллект", "искусственный интеллект", id="one space"),
        pytest.param("Ёлочные игрушки", "елочные игрушки", id="yo becomes ye"),
        pytest.param("«кино»", "кино", id="guillemets on both ends"),
        pytest.param(f"{LEFT_QUOTE}сериалы{RIGHT_QUOTE}.", "сериалы", id="curly quotes"),
        pytest.param("(смартфоны)!", "смартфоны", id="brackets and a mark"),
        pytest.param(chr(0xFF29) + chr(0xFF34), "it", id="NFKC, then casefold"),
        pytest.param("интернет-торговля", "интернет-торговля", id="a hyphen inside stays"),
    ],
)
def test_a_keyword_is_put_into_its_normal_form(written: str, stored: str) -> None:
    assert canon.normalize_keyword(written) == stored
    # The same text reaches the item.
    assert keywords_of(written)[0] == (stored,)


def test_keywords_keep_the_order_the_model_wrote_them_in() -> None:
    """The wide area comes first by rule 10, and the cap keeps the front of the list."""
    keywords, counters = keywords_of("технологии", "смартфоны", "мобильные процессоры")

    assert keywords == ("технологии", "смартфоны", "мобильные процессоры")
    assert counters == canon.CanonCounters()


def test_an_empty_keyword_is_dropped_and_counted() -> None:
    keywords, counters = keywords_of("технологии", "  ", "...", "#", 7)

    assert keywords == ("технологии",)
    assert counters.keywords_empty == 4


def test_a_keyword_over_64_characters_is_dropped_and_counted() -> None:
    fits, too_long = "я" * canon.MAX_KEYWORD_CHARS, "я" * (canon.MAX_KEYWORD_CHARS + 1)

    keywords, counters = keywords_of(too_long, fits)

    assert keywords == (fits,)
    assert counters.keywords_too_long == 1


def test_a_repeated_keyword_is_dropped_and_the_first_place_wins() -> None:
    keywords, counters = keywords_of("Игры", "технологии", "игры", "#ИГРЫ.")

    assert keywords == ("игры", "технологии")
    assert counters.keywords_repeated == 2


def test_a_keyword_equal_to_a_company_a_product_or_a_person_is_dropped_and_counted() -> None:
    """Both sides are compared in the normal form of a keyword, not of an entity name."""
    keywords, counters = keywords_of(
        "финансы",
        "сбер",
        "«ГигаАгент»",
        "илон маск",
        "елка",
        "банки",
        entities=(
            {"name": "Сбер", "kind": "company", "role": "subject"},
            {"name": "ГигаАгент", "kind": "product", "role": "subject"},
            {"name": "Илон  Маск", "kind": "person", "role": "mentioned"},
            {"name": "«Ёлка»", "kind": "company", "role": "mentioned"},
        ),
    )

    assert keywords == ("финансы", "банки")
    assert counters.keywords_named == 4
    assert counters.items_without_keywords == 0


def test_a_keyword_equal_to_a_name_of_kind_other_survives() -> None:
    """The model files words like «ИИ» under `other`, and they are subjects."""
    keywords, counters = keywords_of(
        "ии", "технологии", entities=({"name": "ИИ", "kind": "other", "role": "mentioned"},)
    )

    assert keywords == ("ии", "технологии")
    assert counters.keywords_named == 0


def test_the_cap_keeps_the_first_15_keywords_and_counts_the_rest() -> None:
    written = [f"тема {number}" for number in range(40)]

    keywords, counters = keywords_of(*written)

    assert keywords == tuple(written[: canon.MAX_KEYWORDS_PER_ITEM])
    assert len(keywords) == 15
    assert counters.keywords_over_cap == 25


def test_the_cap_counts_what_is_left_after_the_other_drops() -> None:
    """A name, a repeat and an empty keyword take no place under the cap."""
    written = ["сбер", "тема 0", "", *(f"тема {number}" for number in range(15))]

    keywords, counters = keywords_of(
        *written, entities=({"name": "Сбер", "kind": "company", "role": "subject"},)
    )

    assert keywords == tuple(f"тема {number}" for number in range(15))
    assert (counters.keywords_named, counters.keywords_repeated, counters.keywords_empty) == (
        1,
        1,
        1,
    )
    assert counters.keywords_over_cap == 0


@pytest.mark.parametrize(
    ("written", "named"),
    [((), 0), (("  ",), 0), (("сбер",), 1)],
    ids=["none written", "only an empty one", "only a name"],
)
def test_an_item_with_no_keyword_left_is_kept_and_counted(
    written: tuple[str, ...], named: int
) -> None:
    keywords, counters = keywords_of(
        *written, entities=({"name": "Сбер", "kind": "company", "role": "subject"},)
    )

    assert keywords == ()
    assert counters.items_without_keywords == 1
    assert counters.keywords_named == named
    # No keyword is not Latin keywords: such an item starts no second call.
    assert counters.items_latin_keywords == 0
    assert counters.dropped_items == 0


def test_an_item_without_the_keywords_field_is_kept_with_none() -> None:
    """Only a direct call reaches the parser like this: the schema requires the field."""
    bare = item()
    del bare["keywords"]

    parsed = parse_items(answer(bare), VOCABULARY, POST)

    (entry,) = parsed.items
    assert entry.keywords == ()
    assert parsed.counters.items_without_keywords == 1


def test_merging_counters_adds_every_keyword_counter() -> None:
    total = canon.CanonCounters(
        keywords_named=1, items_latin_keywords=1, keywords_mixed=1, keywords_repaired=1
    )
    total.merge(
        canon.CanonCounters(
            keywords_empty=1,
            keywords_too_long=2,
            keywords_mixed=8,
            keywords_repeated=3,
            keywords_named=4,
            keywords_over_cap=5,
            keywords_repaired=9,
            items_without_keywords=6,
            items_latin_keywords=7,
        )
    )

    assert total == canon.CanonCounters(
        keywords_empty=1,
        keywords_too_long=2,
        keywords_mixed=9,
        keywords_repeated=3,
        keywords_named=5,
        keywords_over_cap=5,
        keywords_repaired=10,
        items_without_keywords=6,
        items_latin_keywords=8,
    )


# ----------------------------------------------------------- mixed words (ADR-143)
# A mixed word is written as its parts, one script per literal, so the letter of the
# other script can be seen. The expected text is checked to hold one script per word.

TWO_SCRIPTS_SIDE_BY_SIDE = re.compile("[a-z][а-я]|[а-я][a-z]")


def repair_counts(counters: canon.CanonCounters) -> tuple[int, int]:
    """Keywords the repair changed, and keywords dropped as still mixed."""
    return counters.keywords_repaired, counters.keywords_mixed


@pytest.mark.parametrize(
    ("written", "stored"),
    [
        pytest.param("c" + "вязь", "связь", id="a Latin look-alike in a Russian word"),
        pytest.param("америк" + "a", "америка", id="at the end of the word"),
        pytest.param("россовы" + "e" + " фигуры", "россовые фигуры", id="the first of two words"),
        pytest.param("dr" + "а" + "m", "dram", id="a Russian look-alike in a Latin word"),
        pytest.param("s" + "вязь", "связь", id="s in a Russian word"),
        pytest.param("l" + "едяные пещеры", "ледяные пещеры", id="l in a Russian word"),
        pytest.param("S" + "УДЕБНАЯ практика", "судебная практика", id="after the casefold"),
        pytest.param("Ё" + "lka", "elka", id="after yo becomes ye"),
        pytest.param("«" + "a" + "эропорт».", "аэропорт", id="after the edges are stripped"),
    ],
)
def test_a_mixed_word_gives_up_the_script_with_fewer_letters(written: str, stored: str) -> None:
    assert TWO_SCRIPTS_SIDE_BY_SIDE.search(stored) is None
    assert canon.normalize_keyword(written) == stored

    keywords, counters = keywords_of(written)

    assert keywords == (stored,)
    assert repair_counts(counters) == (1, 0)


def test_s_and_l_are_never_written_for_a_russian_letter() -> None:
    """In a word that is mostly Latin, «с» looks like `c` and «л» looks like nothing."""
    assert canon.normalize_keyword("musi" + "с") == "music"

    stays_mixed = "ba" + "л" + "ance"
    keywords, counters = keywords_of(stays_mixed, "технологии")

    assert canon.normalize_keyword(stays_mixed) == stays_mixed
    assert keywords == ("технологии",)
    assert repair_counts(counters) == (0, 1)


def test_a_letter_outside_the_table_stays_and_the_keyword_is_dropped_and_counted() -> None:
    written = "кол" + "abor" + "ация"

    keywords, counters = keywords_of("технологии", written)

    # `a` and `o` are swapped, `b` and `r` have no pair.
    assert canon.normalize_keyword(written) == "кола" + "b" + "о" + "r" + "ация"
    assert keywords == ("технологии",)
    # Counted as repaired too: the repair changed its text before the drop.
    assert repair_counts(counters) == (1, 1)


@pytest.mark.parametrize(
    "written",
    ["и" + "i" + "-агенты", "ac" + "ро"],
    ids=["one letter of each script", "two of each, all in the table"],
)
def test_equal_counts_of_the_two_scripts_swap_nothing(written: str) -> None:
    keywords, counters = keywords_of(written, "технологии")

    assert canon.normalize_keyword(written) == written
    assert keywords == ("технологии",)
    assert repair_counts(counters) == (0, 1)


@pytest.mark.parametrize(
    "written", ["ai-агенты", "sim-карты", "3d-печать", "it и связь", "web3игры"]
)
def test_a_keyword_with_one_script_per_word_comes_out_unchanged(written: str) -> None:
    """A hyphen, a digit or a space ends a word, so nothing here is mixed."""
    keywords, counters = keywords_of(written)

    assert canon.normalize_keyword(written) == written
    assert keywords == (written,)
    assert counters == canon.CanonCounters()


def test_a_repaired_keyword_equal_to_an_earlier_one_is_counted_as_a_repeat() -> None:
    keywords, counters = keywords_of("связь", "технологии", "s" + "вязь", "c" + "вязь")

    assert keywords == ("связь", "технологии")
    assert counters.keywords_repeated == 2
    assert repair_counts(counters) == (2, 0)


def test_a_repaired_keyword_equal_to_a_name_of_the_item_is_dropped_as_a_name() -> None:
    keywords, counters = keywords_of(
        "транспорт",
        "a" + "эропорт",
        entities=({"name": "Аэропорт", "kind": "company", "role": "subject"},),
    )

    assert keywords == ("транспорт",)
    assert counters.keywords_named == 1
    assert repair_counts(counters) == (1, 0)


def test_the_repair_also_holds_for_the_name_a_keyword_is_compared_with() -> None:
    keywords, counters = keywords_of(
        "транспорт",
        "аэропорт",
        entities=({"name": "A" + "эропорт", "kind": "company", "role": "subject"},),
    )

    assert keywords == ("транспорт",)
    assert counters.keywords_named == 1
    # Only a keyword is counted as repaired, never a name.
    assert repair_counts(counters) == (0, 0)


def test_the_mixed_drop_stands_after_too_long_and_before_repeats() -> None:
    mixed = "и" + "i" + "-агенты"
    mixed_and_too_long = "и" + "i" + "я" * canon.MAX_KEYWORD_CHARS

    keywords, counters = keywords_of(mixed_and_too_long, mixed, mixed)

    assert keywords == ()
    assert counters.keywords_too_long == 1
    assert counters.keywords_mixed == 2
    assert counters.keywords_repeated == 0
    assert counters.items_without_keywords == 1
    # A dropped keyword is not a Latin keyword: the keyword check sees what is left.
    assert counters.items_latin_keywords == 0


# --------------------------------------------------------- the keyword check (ADR-128)

LATIN_KEYWORDS = ("sboi", "dostupnost", "internet")

ENGLISH_POST = CanonPost(
    id=6,
    permalink="https://t.me/exploitex/105",
    published_at=datetime(2026, 9, 21, 12, 0, tzinfo=UTC),
    text="Sber showed GigaAgent, an autonomous AI agent.",
)


def test_latin_only_keywords_on_a_russian_post_are_counted_and_kept() -> None:
    """Only the counter moves: the keywords are stored as the model wrote them."""
    keywords, counters = keywords_of(*LATIN_KEYWORDS)

    assert keywords == LATIN_KEYWORDS
    assert counters.items_latin_keywords == 1
    # The twin check on the sentence is its own counter.
    assert counters.sentences_not_russian == 0


def test_one_cyrillic_keyword_among_latin_terms_passes() -> None:
    """Rule 10 keeps Latin letters for a term that has no Russian form."""
    keywords, counters = keywords_of("api", "open source", "разработка")

    assert keywords == ("api", "open source", "разработка")
    assert counters.items_latin_keywords == 0


def test_latin_keywords_on_a_post_with_no_cyrillic_letter_are_not_checked() -> None:
    parsed = parse_items(
        answer(
            item(
                canonical_sentence="Sber presented the GigaAgent AI agent.",
                fragment="Sber showed GigaAgent",
                keywords=list(LATIN_KEYWORDS),
            )
        ),
        VOCABULARY,
        ENGLISH_POST,
    )

    assert parsed.counters == canon.CanonCounters()


def test_each_item_with_latin_only_keywords_is_counted() -> None:
    parsed = parse_items(
        answer(
            item(canonical_sentence="Первое событие.", keywords=list(LATIN_KEYWORDS)),
            item(canonical_sentence="Второе событие."),
            item(canonical_sentence="Третье событие.", keywords=["ai"]),
        ),
        VOCABULARY,
        POST,
    )

    assert len(parsed.items) == 3
    assert parsed.counters.items_latin_keywords == 2


# ------------------------------------------------- the schema and the keywords (ADR-127)


def checked(*items: dict[str, Any]) -> str | None:
    """The error `parse_answer` gives the answer, or `None` when the schema accepts it."""
    return parse_answer(json.dumps(answer(*items), ensure_ascii=False), canon.NEWS_SCHEMA).error


def test_the_default_answer_item_passes_the_schema() -> None:
    assert checked(item()) is None


@pytest.mark.parametrize("field", ["entities", "keywords"])
def test_the_schema_requires_entities_and_keywords(field: str) -> None:
    """With `keywords` required and `entities` optional, the names vanished (ADR-127)."""
    without = item()
    del without[field]

    error = checked(without)

    assert error is not None
    assert field in error
    required = canon.NEWS_SCHEMA["properties"]["items"]["items"]["required"]
    assert {"entities", "keywords"} <= set(required)


def test_the_schema_sets_no_limit_on_entities_and_keywords() -> None:
    """One keyword too many would lose a whole post, so the limits live in code."""
    properties = canon.NEWS_SCHEMA["properties"]["items"]["items"]["properties"]

    assert properties["keywords"] == {"type": "array", "items": {"type": "string"}}
    assert set(properties["entities"]) == {"type", "items"}
    # An item with no name and no keyword, 40 keywords, and an empty one all pass.
    assert checked(item(entities=[], keywords=[])) is None
    assert checked(item(keywords=[f"тема {number}" for number in range(40)])) is None
    assert checked(item(keywords=["", "я" * 200])) is None


@pytest.mark.parametrize("axis", ["domain", "industry"])
def test_the_schema_rejects_an_answer_that_names_an_old_axis(axis: str) -> None:
    error = checked(item(**{axis: [{"slug": "ai", "confidence": 0.9}]}))

    assert error is not None
    assert axis in error
    properties = canon.NEWS_SCHEMA["properties"]["items"]["items"]["properties"]
    assert axis not in properties


@pytest.mark.parametrize("axis", ["domain", "industry"])
def test_the_schema_rejects_a_proposal_for_an_old_axis(axis: str) -> None:
    assert checked(item(proposed_tags=[{"axis": axis, "slug": "entertainment"}])) is not None
    assert checked(item(proposed_tags=[{"axis": "geo", "slug": "brazil"}])) is None
