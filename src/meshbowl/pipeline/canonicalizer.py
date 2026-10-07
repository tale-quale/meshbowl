"""A post becomes news items. The stage, with no database in it.

Design in ``docs/epics/canonicalizer.md``; the decisions are ADR-003, ADR-014,
ADR-016, ADR-018 to ADR-021, ADR-063, ADR-064, ADR-073, ADR-078 and ADR-110. Keywords are
designed in ``docs/epics/keywords-and-groups.md`` (ADR-125 to ADR-128). The provider,
cache and cost accounting this runs on live in ``meshbowl.llm``.

This module imports nothing from :mod:`meshbowl.db`. It is pure functions over a
vocabulary snapshot and one post: build a prompt, then check what came back. The
persistence that follows lives beside it, so the part worth testing against fixtures
needs no Postgres to test.

Three rules shape everything here, and each one exists because the quiet failure is
worse than the loud one.

**No post is dropped for lack of a facet.** An unknown value becomes the axis
fallback plus a queued proposal (ADR-064). Much of this corpus is not tech news, and
dropping it would lose it permanently. An item's subjects are free keywords, so no
subject needs a place in a list (ADR-125).

**The fragment is checked, not trusted.** The model returns a quote; code verifies it
appears in the post. The whole point of the field is to make a hallucinated sentence
visible, and a hallucinated sentence with a hallucinated source quote hides better
than one without.

**The channel name is never in the prompt.** It invites the model to write channel
branding into a sentence that is supposed to be neutral.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from meshbowl.llm.base import LLMRequest, canonical_json

STAGE = "canonicalizer"
"""The key under ``stages:`` in ``configs/models.yaml`` this stage routes through."""

RETRY_STAGE = "canonicalizer_retry"
"""The stage of the second try: the same prompt, sent once more for a post whose first
answer holds a quote the post does not contain (ADR-094) or a translated sentence (ADR-110)."""

LANG = "ru"

#: The letters that make a text Russian for the language check (ADR-110).
_CYRILLIC = re.compile("[А-Яа-яЁё]")

EVENT_TYPE = "event_type"
GEO = "geo"

#: The two axes, in prompt order, each with one value per item. ``domain`` and
#: ``industry`` left the prompt for keywords (ADR-125, ADR-127), and migration ``0008``
#: deleted their rows (ADR-131). ``ck_facets_key`` allows these two keys only.
AXIS_KEYS = (EVENT_TYPE, GEO)

#: What an unknown value becomes, per axis. ``None`` drops the value, which only an
#: optional axis can afford (ADR-064).
AXIS_FALLBACK: Mapping[str, str | None] = {
    EVENT_TYPE: "other",
    GEO: "global",
}

MAX_FRAGMENT_CHARS = 200
"""What the prompt asks for. Requested, not enforced: a longer verbatim quote is kept."""

#: ``news_facets.confidence`` and ``news_entities.confidence`` both default to this.
#: Used where there is no confidence to keep, never to overwrite one the model gave.
DEFAULT_CONFIDENCE = 1.0

ENTITY_KINDS = ("company", "product", "person", "other")
ENTITY_ROLES = ("subject", "mentioned")
DEFAULT_ENTITY_KIND = "other"
DEFAULT_ENTITY_ROLE = "mentioned"

#: ``tag_candidates.proposed_slug`` is ``String(96)``.
MAX_SLUG_CHARS = 96

#: Stripped from the end of an entity name, after NFKC and casefold. Leading
#: punctuation stays: ``.NET`` is a product name, a trailing full stop is not.
_TRAILING_PUNCTUATION = " \t.,;:!?\"'`()[]{}<>*_-\u2026\u00ab\u00bb\u2013\u2014"
# The tail is escaped on purpose: an ellipsis, both guillemets and both long
# dashes are easier to trust as code points than as glyphs in a punctuation table.

#: Stripped from both ends of a keyword: the entity table plus the curly double quotes.
#: ``+`` and ``#`` are in neither, so ``c++`` and ``c#`` keep their ends (ADR-128).
_KEYWORD_EDGE_PUNCTUATION = _TRAILING_PUNCTUATION + "\u201c\u201d\u201e\u201f"

#: ``keywords.text`` is ``String(64)``. A longer keyword is dropped and counted.
MAX_KEYWORD_CHARS = 64

MAX_KEYWORDS_PER_ITEM = 15
"""A guard against a broken answer, not a rule: the prompt names no such limit (ADR-128)."""

#: A keyword equal to a name of one of these kinds is dropped. Not ``other``: the model
#: files short words for a whole field there, and those are subjects (ADR-128).
_NAME_KINDS = ("company", "product", "person")

#: A word of a keyword: a run of letters, so a hyphen, a digit or a space ends it (ADR-143).
_WORD = re.compile(r"[^\W\d_]+")

#: The look-alike pairs of ADR-143, Latin and Russian in the same order. The Russian side
#: is escaped on purpose: these are the glyphs no reader can tell from the Latin ones.
_LOOK_ALIKE_LATIN = "aceopxy"
_LOOK_ALIKE_RUSSIAN = "асеорху"
#: Look-alike letters are swapped in both directions. ``s`` and ``l`` only sound like
#: their Russian letters, U+0441 and U+043B, so they go to Russian and never back.
_TO_RUSSIAN = str.maketrans(_LOOK_ALIKE_LATIN + "sl", _LOOK_ALIKE_RUSSIAN + "сл")
_TO_LATIN = str.maketrans(_LOOK_ALIKE_RUSSIAN, _LOOK_ALIKE_LATIN)


# ------------------------------------------------------------------------------ schema


def _facet_value_schema() -> dict[str, Any]:
    """One ``{slug, confidence}`` pair.

    Confidence sits on the value and not on the axis because ``news_facets.confidence``
    is per ``(news, facet_value)``: a post tagged ``ai`` at 0.95 and ``robotics`` at
    0.6 is exactly the case a narrow topic needs to be able to reject (ADR-019).
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["slug", "confidence"],
        "properties": {
            "slug": {"type": "string", "minLength": 1},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        },
    }


NEWS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "canonical_sentence",
                    "fragment",
                    EVENT_TYPE,
                    GEO,
                    "entities",
                    "keywords",
                ],
                "properties": {
                    "canonical_sentence": {"type": "string", "minLength": 1},
                    # Required and never null (ADR-071). No ``maxLength``: a verbatim quote
                    # past 200 characters is a valid answer, not a failed call.
                    "fragment": {"type": "string", "minLength": 1},
                    EVENT_TYPE: _facet_value_schema(),
                    GEO: _facet_value_schema(),
                    "entities": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["name", "kind", "role"],
                            "properties": {
                                "name": {"type": "string"},
                                "kind": {"type": "string", "enum": list(ENTITY_KINDS)},
                                "role": {"type": "string", "enum": list(ENTITY_ROLES)},
                            },
                        },
                    },
                    # No ``maxItems``, ``minItems`` or ``minLength``: an answer that breaks
                    # the schema is rejected whole and the post is lost, so the limits live
                    # in ``parse_items`` (ADR-127, ADR-128).
                    "keywords": {"type": "array", "items": {"type": "string"}},
                    "proposed_tags": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["axis", "slug"],
                            "properties": {
                                "axis": {"type": "string", "enum": list(AXIS_KEYS)},
                                "slug": {"type": "string"},
                                "label_ru": {"type": ["string", "null"]},
                                "justification_ru": {"type": ["string", "null"]},
                            },
                        },
                    },
                },
            },
        }
    },
}
"""The structured output this stage asks for.

``items`` may be empty: some posts really are not news. A post with no text gets no
call at all, so an empty answer is the model's judgement and not a missing one.

``entities`` and ``keywords`` are both required: with ``keywords`` required and
``entities`` optional, 0 of 425 trial items carried a name (ADR-127). An item with no
name writes ``[]``.
"""


# -------------------------------------------------------------------------- vocabulary


@dataclass(frozen=True, slots=True)
class VocabularyValue:
    """One active value on an axis, with the ``facet_values`` id that writes it."""

    id: int
    slug: str
    label_ru: str
    #: What the prompt shows beside the slug. ``None`` renders the slug alone (ADR-073).
    label_en: str | None = None


@dataclass(frozen=True, slots=True)
class VocabularyAxis:
    """One axis as the database holds it, not as ``configs/facets.yaml`` seeds it.

    The canonicalizer reads the vocabulary from the database so a value an admin
    promotes takes effect without a code change — the whole point of ADR-020. Only
    active values belong here: a deactivated one has to miss the lookup, so that
    naming it produces the axis fallback and a proposal rather than a silent write.
    """

    id: int
    key: str
    label_ru: str
    is_multi: bool = False
    is_required: bool = False
    max_values: int | None = None
    values: tuple[VocabularyValue, ...] = ()
    #: ``alias -> slug``, from ``tag_aliases``. Applied before the slug lookup.
    aliases: Mapping[str, str] = field(default_factory=dict)

    def resolve(self, slug: str) -> VocabularyValue | None:
        """The active value ``slug`` names, after the alias pass, or ``None``.

        Matching folds case. Every slug in the vocabulary is lowercase ascii by
        convention, so folding cannot collide two values, and it stops ``AI`` missing
        ``ai`` for nothing.
        """
        key = slug.strip().casefold()
        return self._by_slug().get(self._alias_map().get(key, key))

    def _by_slug(self) -> dict[str, VocabularyValue]:
        return {value.slug.casefold(): value for value in self.values}

    def _alias_map(self) -> dict[str, str]:
        return {alias.strip().casefold(): slug.casefold() for alias, slug in self.aliases.items()}

    @property
    def fallback(self) -> VocabularyValue | None:
        """The value an unknown slug becomes, or ``None`` if it is dropped instead."""
        slug = AXIS_FALLBACK.get(self.key)
        return None if slug is None else self._by_slug().get(slug)

    @property
    def limit(self) -> int:
        """How many values may survive. One for a single-valued axis."""
        if not self.is_multi:
            return 1
        return self.max_values if self.max_values else len(self.values)


@dataclass(frozen=True, slots=True)
class VocabularySnapshot:
    """The whole live vocabulary, read once per run.

    Once per run and not per post, because the ``system`` prompt has to be
    byte-identical for every call or the provider's prompt cache never engages. A
    vocabulary change between runs changes every cache key, which is correct: ADR-037
    wants a prompt change to show its price before it runs.
    """

    axes: tuple[VocabularyAxis, ...] = ()

    def axis(self, key: str) -> VocabularyAxis | None:
        for axis in self.axes:
            if axis.key == key:
                return axis
        return None

    @property
    def is_empty(self) -> bool:
        """True when no axis has a single active value.

        A run against an empty vocabulary would propose all 16 values, so the command
        refuses to start and names ``facets seed``.
        """
        return not any(axis.values for axis in self.axes)


# -------------------------------------------------------------------------------- post


@dataclass(frozen=True, slots=True)
class CanonPost:
    """The part of a ``posts`` row this stage reads.

    A dataclass rather than the ORM row, so the stage stays testable without Postgres
    and the prompt cannot grow a field nobody meant to send. The channel name is
    absent on purpose; ``own_usernames`` is never sent, it only filters ``links``.
    """

    id: int
    permalink: str
    published_at: datetime
    text: str = ""
    links: tuple[str, ...] = ()
    #: The canonical username and every alias from ``channel_aliases`` (ADR-078).
    own_usernames: tuple[str, ...] = ()

    @property
    def has_text(self) -> bool:
        """False for the 3 posts in the frozen corpus that are media only."""
        return bool(self.text.strip())


# ------------------------------------------------------------------------------- items


@dataclass(frozen=True, slots=True)
class ItemFacet:
    """One accepted facet assignment. ``slug`` is resolved; ``value_id`` writes it."""

    axis: str
    slug: str
    value_id: int
    confidence: float


@dataclass(frozen=True, slots=True)
class ItemEntity:
    """One named thing, normalized. No LLM entity resolution in phase 3.

    ``Сбер`` and ``Сбербанк`` stay two entities. Deciding they are one is real work
    with real failure modes, and nothing in phases 3 to 6 needs it — ``entities.aliases``
    waits for its own decision.
    """

    name: str
    name_normalized: str
    kind: str
    role: str


@dataclass(frozen=True, slots=True)
class NewsItem:
    """One thing that happened, stated once, neutrally."""

    idx: int
    canonical_sentence: str
    content_sha256: str
    fragment: str | None = None
    lang: str = LANG
    event_type: str | None = None
    geo: str | None = None
    facets: tuple[ItemFacet, ...] = ()
    entities: tuple[ItemEntity, ...] = ()
    #: In the normal form, in the order the model wrote them, after the drops (ADR-128).
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class TagProposal:
    """A value the model wanted and was not allowed to use.

    ``item_indexes`` is the evidence: one ``tag_candidate_items`` row per item that
    proposed it. Counts are recomputed from those rows after a run, never incremented,
    or a replay would inflate the threshold ADR-020 promotes against.
    """

    axis: str
    facet_id: int
    slug: str
    label_ru: str | None = None
    justification_ru: str | None = None
    item_indexes: tuple[int, ...] = ()


@dataclass(slots=True)
class CanonCounters:
    """What a post's answer cost in silently discarded parts.

    Every one of these is something the model got wrong that code absorbed. They are
    reported per run, because absorbing them quietly is how a prompt regression hides.
    """

    fragment_mismatches: int = 0
    #: Sentences with no Cyrillic letter for a post that has one (ADR-110).
    sentences_not_russian: int = 0
    dropped_entities: int = 0
    dropped_items: int = 0
    dropped_proposals: int = 0
    #: Keywords dropped, one counter per rule, in the order the rules run (ADR-128).
    keywords_empty: int = 0
    keywords_too_long: int = 0
    #: A word still in two scripts after the repair (ADR-143).
    keywords_mixed: int = 0
    keywords_repeated: int = 0
    keywords_named: int = 0
    keywords_over_cap: int = 0
    #: Keywords whose text the repair of mixed words changed, kept or not. Not a drop.
    keywords_repaired: int = 0
    #: Items kept with no keyword left.
    items_without_keywords: int = 0
    #: Items whose keywords hold no Cyrillic letter, for a post that has one (ADR-128).
    items_latin_keywords: int = 0

    def merge(self, other: CanonCounters) -> None:
        self.fragment_mismatches += other.fragment_mismatches
        self.sentences_not_russian += other.sentences_not_russian
        self.dropped_entities += other.dropped_entities
        self.dropped_items += other.dropped_items
        self.dropped_proposals += other.dropped_proposals
        self.keywords_empty += other.keywords_empty
        self.keywords_too_long += other.keywords_too_long
        self.keywords_mixed += other.keywords_mixed
        self.keywords_repeated += other.keywords_repeated
        self.keywords_named += other.keywords_named
        self.keywords_over_cap += other.keywords_over_cap
        self.keywords_repaired += other.keywords_repaired
        self.items_without_keywords += other.items_without_keywords
        self.items_latin_keywords += other.items_latin_keywords


@dataclass(frozen=True, slots=True)
class ParsedPost:
    """One post's answer, checked: the items to write and the proposals to queue."""

    items: tuple[NewsItem, ...] = ()
    proposals: tuple[TagProposal, ...] = ()
    counters: CanonCounters = field(default_factory=CanonCounters)


# ------------------------------------------------------------------------------ prompt

_INSTRUCTIONS = """\
You are a news desk editor. The input is one post from a Telegram channel.
Your task is to split it into separate news items and describe each one neutrally.

Rules:

1. One news item is one event. If the post contains several events (for example, a
   "5 news of the day" digest), return several items. Usually there is one item.
2. If the post contains no news - it is an ad, a stream announcement, a poll, a meme
   or an opinion without an event - return an empty items array.
3. canonical_sentence: one sentence in the language of the post. Never translate: a
   Russian post gets a Russian sentence. Facts only: who did what, what changed. No
   emoji, no hashtags, no calls to subscribe, no judgements and no channel name.
4. fragment: required. One contiguous span of the post text, at most 200 characters,
   that shows where the news item came from. Copy it character for character. Never
   join separate parts with "..." or "…". Never invent a quote.
5. Choose facets only from the vocabulary below, by slug.
6. If the vocabulary lacks the value you need, still choose the nearest allowed one
   and add the missing one to proposed_tags: your own slug in Latin letters, plus
   label_ru and a short justification_ru, both written in Russian. Never leave a
   required facet empty.
7. entities: the companies, products and people in the news item. subject is who the
   news item is about; mentioned is anyone named in passing. Write names exactly as
   they appear in the text.
8. confidence: from 0 to 1, your confidence in that specific value.
9. A subscribe footer or a channel signature is not part of the news. Do not name the
   publishing channel as the actor because it published the post. When the post speaks
   in the first person about its own organisation, name that organisation.
10. keywords: the subjects this news item is about, as Russian words in Cyrillic
    letters, lowercase, in dictionary form. Each keyword is one to three words long.
    Start with the wide area, the way a news site names its sections, then name the
    narrower subjects. List every subject the item really has: usually five or more.
    Never add a keyword only to reach a number; a short item may have fewer. Never
    leave out a subject because the list is already long. A keyword is a subject, never
    what happened: words like "release", "update", "research" or "announcement" are not
    keywords. Never a name of a company, a product or a person: every name goes to
    entities and not here. Keep Latin letters only for a term that has no Russian form.

Answer with JSON only, no explanations and no markdown.\
"""
# Every instruction is English; only the post keeps its language (ADR-073). Rule 3 names
# Russian all the same: a wording that names no language left 10 of 25 trial posts
# translated (ADR-111). Rule 10 is the wording that was tried, word for word (ADR-126).


def _render_axis(axis: VocabularyAxis) -> str:
    """One axis: a header built from its key and flags, then ``- slug: label_en``."""
    need = "required" if axis.is_required else "optional"
    if axis.is_multi:
        span = f"{1 if axis.is_required else 0} to {axis.limit} values"
    else:
        span = "exactly one value" if axis.is_required else "at most one value"
    lines = [f"{axis.key}: {need}, {span}:"]
    # A value without an English label is shown as its slug alone rather than failing
    # the run: an admin may promote one before anybody writes the label.
    lines.extend(
        f"- {value.slug}: {value.label_en}" if value.label_en else f"- {value.slug}"
        for value in axis.values
    )
    return "\n".join(lines)


def build_system_prompt(vocabulary: VocabularySnapshot) -> str:
    """The static part: the rules, the live vocabulary, then the schema text.

    Byte-identical for every post in a run, which is what lets the provider serve it
    from its own prompt cache. The schema also travels as ``response_format`` with
    ``strict``, and is repeated here anyway: without the text the model returned an
    empty array for a required axis on 11 of 15 fixture items, which the schema of that
    day allowed (ADR-074).
    """
    axes = "\n\n".join(_render_axis(axis) for axis in vocabulary.axes)
    schema = canonical_json(NEWS_SCHEMA)
    return f"{_INSTRUCTIONS}\n\nFacet vocabulary:\n\n{axes}\n\nResponse schema:\n{schema}"


_TELEGRAM_HOSTS = ("t.me", "telegram.me")
_INVITE_SEGMENT = "joinchat"
_BOOST_SEGMENT = "boost"


def is_promotion_link(link: str, own_usernames: Sequence[str]) -> bool:
    """True for a link that only promotes the channel that published the post (ADR-078).

    Three kinds: a link to the post's own channel, root or post, under any of its
    usernames; an invite link, whoever it belongs to, since it carries no readable name;
    a boost link. A link to another Telegram channel is not one: it can be the source.
    """
    try:
        parts = urlsplit(link.strip())
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    host = (parts.hostname or "").removeprefix("www.")
    if host not in _TELEGRAM_HOSTS:
        return False
    segments = [segment for segment in parts.path.split("/") if segment]
    if segments and segments[0] == "s":  # the web preview form, ``t.me/s/<username>``
        segments = segments[1:]
    if not segments:
        return False
    first = segments[0].casefold()
    if first.startswith("+") or first in (_INVITE_SEGMENT, _BOOST_SEGMENT):
        return True
    return first in {username.casefold() for username in own_usernames}


def build_user_prompt(post: CanonPost) -> str:
    """The variable part: the post, its date and its links.

    The date is here so «вчера» and «на следующей неделе» resolve to something. The
    links are here because a product name often appears only in a URL. Only the three
    headers are English; the text goes out exactly as stored, and the links go out as
    stored minus the channel's own promotion (ADR-078).
    """
    parts = [f"Published: {post.published_at.date().isoformat()}"]
    links = [link for link in post.links if not is_promotion_link(link, post.own_usernames)]
    if links:
        parts.append("Links:\n" + "\n".join(f"- {link}" for link in links))
    parts.append(f"Post text:\n{post.text}")
    return "\n\n".join(parts)


def build_prompt(vocabulary: VocabularySnapshot, post: CanonPost) -> LLMRequest:
    """One post, ready to send."""
    return LLMRequest(
        stage=STAGE,
        system=build_system_prompt(vocabulary),
        user=build_user_prompt(post),
        schema=NEWS_SCHEMA,
    )


# ------------------------------------------------------------------------- normalizing


def normalize_whitespace(text: str) -> str:
    """Collapse every run of whitespace to one space and trim the ends."""
    return " ".join(text.split())


#: Zero-width and emoji-modifier characters: invisible, and re-typed differently by a
#: model copying a span. Half the producing posts carry one (ADR-071).
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\ufe0e\ufe0f"))
#: The dash family to ``-`` and the quote family to ``"``: em, en, figure dash, minus;
#: guillemets and the curly double quotes.
_TYPOGRAPHY = str.maketrans(
    {
        **dict.fromkeys("\u2014\u2013\u2012\u2212", "-"),
        **dict.fromkeys("\u00ab\u00bb\u201c\u201d\u201e\u201f", '"'),
    }
)
# Both tables are escaped for the same reason as the punctuation table above: these
# are easier to trust as code points than as glyphs, and half of them are invisible.


def normalize_for_match(text: str) -> str:
    """NFKC, invisibles stripped, dashes and quotes folded, whitespace collapsed.

    For comparison only, never for storage. Applied to both sides of the fragment check
    so a model that swapped one dash is not recorded as fabricating (ADR-071).
    """
    text = unicodedata.normalize("NFKC", text).translate(_INVISIBLE).translate(_TYPOGRAPHY)
    return normalize_whitespace(text)


def normalize_entity_name(name: str) -> str:
    """NFKC, casefold, collapse whitespace, strip trailing punctuation.

    Deterministic and dumb on purpose. It merges ``OpenAI`` with ``openai`` and
    ``Сбер,`` with ``Сбер``, and nothing beyond that.
    """
    text = unicodedata.normalize("NFKC", name).casefold()
    return normalize_whitespace(text).rstrip(_TRAILING_PUNCTUATION)


def normalize_keyword(keyword: str) -> str:
    """The normal form of a keyword, which is the text ``keywords`` is keyed on (ADR-128).

    NFKC, casefold, ``ё`` to ``е``, one space between words, a ``#`` in front removed,
    then the edge punctuation stripped from both ends, then the repair of mixed words
    (ADR-143). It merges two spellings of one word and nothing beyond that. No dictionary
    form is computed: a phrase reduced word by word stops agreeing.
    """
    return _WORD.sub(_repair_word, _unrepaired_keyword(keyword))


def _unrepaired_keyword(keyword: str) -> str:
    """The normal form without its last part, so a caller can see what the repair changed."""
    text = unicodedata.normalize("NFKC", keyword).casefold().replace("ё", "е")
    return normalize_whitespace(text).removeprefix("#").strip(_KEYWORD_EDGE_PUNCTUATION)


def _script_counts(word: str) -> tuple[int, int]:
    """The Latin letters ``a`` to ``z`` and the Russian letters U+0430 to U+044F of a word.

    The word is already casefolded, with ``ё`` turned to ``е``. A letter of any other
    script counts for neither side.
    """
    latin = sum("a" <= char <= "z" for char in word)
    russian = sum("а" <= char <= "я" for char in word)
    return latin, russian


def _repair_word(match: re.Match[str]) -> str:
    """One word of a keyword, with the script that has fewer letters giving way (ADR-143).

    Each letter of the smaller script that the table holds is swapped, and a letter the
    table does not hold stays, so the word can stay mixed. With equal counts nothing is
    swapped: there is no telling which script the model meant.
    """
    word = match.group()
    latin, russian = _script_counts(word)
    if not latin or not russian or latin == russian:
        return word
    return word.translate(_TO_RUSSIAN if latin < russian else _TO_LATIN)


def _has_mixed_word(keyword: str) -> bool:
    """True when a word of a keyword in its normal form holds letters of both scripts."""
    for word in _WORD.findall(keyword):
        latin, russian = _script_counts(word)
        if latin and russian:
            return True
    return False


def normalize_proposed_slug(slug: str) -> str:
    """Lowercase, ascii, separators collapsed — a key, not a label.

    The vocabulary's convention is an english slug with ``label_ru`` beside it, and a
    proposal becomes a ``tag_candidates`` key, so it follows the same rule. A slug with
    no ascii left in it cannot be keyed, so the proposal is dropped and counted; the
    item it came from is still kept with the axis fallback, which is the part ADR-064
    is about.
    """
    folded = unicodedata.normalize("NFKD", slug).encode("ascii", "ignore").decode("ascii")
    kept = "".join(char if (char.isalnum() or char == "-") else "_" for char in folded.lower())
    return "_".join(part for part in kept.split("_") if part)[:MAX_SLUG_CHARS]


def content_sha256(canonical_sentence: str, permalink: str) -> str:
    """The stable key for a news item: its sentence plus the post it came from.

    ADR-038 keys gold labels to this because row ids are renumbered on every
    re-import, and this layer gets re-imported every time a prompt changes. It is a
    name, not a change detector.
    """
    payload = canonical_json({"canonical_sentence": canonical_sentence, "permalink": permalink})
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- parsing


@dataclass(frozen=True, slots=True)
class _Claim:
    """One ``{slug, confidence}`` pair as the model wrote it, before the gate."""

    slug: str
    confidence: float


@dataclass(slots=True)
class _Proposals:
    """Proposals collected across a post's items, deduplicated on ``(axis, slug)``."""

    vocabulary: VocabularySnapshot
    counters: CanonCounters
    _order: list[tuple[str, str]] = field(default_factory=list)
    _rows: dict[tuple[str, str], TagProposal] = field(default_factory=dict)

    def add(
        self,
        axis_key: str,
        raw_slug: str,
        idx: int,
        *,
        label_ru: str | None = None,
        justification_ru: str | None = None,
    ) -> None:
        axis = self.vocabulary.axis(axis_key)
        slug = normalize_proposed_slug(raw_slug)
        if axis is None or not slug:
            self.counters.dropped_proposals += 1
            return
        if axis.resolve(slug) is not None:
            # The model proposed something the vocabulary already has. Redundant, not
            # evidence: queueing it would ask an admin to promote a live value.
            return
        key = (axis_key, slug)
        existing = self._rows.get(key)
        if existing is None:
            self._order.append(key)
            self._rows[key] = TagProposal(
                axis=axis_key,
                facet_id=axis.id,
                slug=slug,
                label_ru=_clean_optional(label_ru),
                justification_ru=_clean_optional(justification_ru),
                item_indexes=(idx,),
            )
            return
        seen = existing.item_indexes
        self._rows[key] = TagProposal(
            axis=existing.axis,
            facet_id=existing.facet_id,
            slug=existing.slug,
            # The first non-empty label and justification win, so an axis miss with no
            # label of its own still gets one from the ``proposed_tags`` entry beside it.
            label_ru=existing.label_ru or _clean_optional(label_ru),
            justification_ru=existing.justification_ru or _clean_optional(justification_ru),
            item_indexes=seen if idx in seen else (*seen, idx),
        )

    def frozen(self) -> tuple[TagProposal, ...]:
        return tuple(self._rows[key] for key in self._order)


def parse_items(raw: Any, vocabulary: VocabularySnapshot, post: CanonPost) -> ParsedPost:
    """Check one answer and turn it into rows nobody has to trust.

    The order is fixed: normalize the slug through ``tag_aliases``, look it up in the
    active values, and only then apply the axis fallback. Aliases run first because a
    dangling one maps a perfectly good answer onto nothing.
    """
    counters = CanonCounters()
    proposals = _Proposals(vocabulary=vocabulary, counters=counters)
    items: list[NewsItem] = []
    post_text = normalize_for_match(post.text)
    post_is_russian = _CYRILLIC.search(post.text) is not None

    for entry in _as_sequence(_as_mapping(raw).get("items")):
        item = _as_mapping(entry)
        sentence = normalize_whitespace(_as_text(item.get("canonical_sentence")))
        if not sentence:
            counters.dropped_items += 1
            continue
        idx = len(items)
        _check_language(sentence, post_is_russian, counters)
        facets = _parse_facets(item, vocabulary, idx, proposals)
        for proposal in _as_sequence(item.get("proposed_tags")):
            row = _as_mapping(proposal)
            proposals.add(
                _as_text(row.get("axis")),
                _as_text(row.get("slug")),
                idx,
                label_ru=_as_optional_text(row.get("label_ru")),
                justification_ru=_as_optional_text(row.get("justification_ru")),
            )
        entities = _parse_entities(item.get("entities"), counters)
        keywords = _parse_keywords(item.get("keywords"), entities, counters)
        _check_keywords(keywords, post_is_russian, counters)
        items.append(
            NewsItem(
                idx=idx,
                canonical_sentence=sentence,
                content_sha256=content_sha256(sentence, post.permalink),
                fragment=_verify_fragment(item.get("fragment"), post_text, counters),
                lang=LANG,
                event_type=_single_slug(facets, EVENT_TYPE),
                geo=_single_slug(facets, GEO),
                facets=facets,
                entities=entities,
                keywords=keywords,
            )
        )

    return ParsedPost(items=tuple(items), proposals=proposals.frozen(), counters=counters)


def _parse_facets(
    item: Mapping[str, Any],
    vocabulary: VocabularySnapshot,
    idx: int,
    proposals: _Proposals,
) -> tuple[ItemFacet, ...]:
    """Every axis for one item, gated and trimmed."""
    facets: list[ItemFacet] = []
    for key in AXIS_KEYS:
        axis = vocabulary.axis(key)
        if axis is None:
            continue
        claims = _claims_for(item.get(key))
        facets.extend(_gate_axis(axis, claims, idx, proposals))
    return tuple(facets)


def _gate_axis(
    axis: VocabularyAxis,
    claims: Sequence[_Claim],
    idx: int,
    proposals: _Proposals,
) -> list[ItemFacet]:
    """Resolve, propose what misses, deduplicate, then keep the highest confidences."""
    resolved: dict[int, ItemFacet] = {}
    order: list[int] = []
    for claim in claims:
        value = axis.resolve(claim.slug)
        if value is None:
            proposals.add(axis.key, claim.slug, idx)
            value = axis.fallback
            if value is None:  # an optional axis simply loses the value
                continue
        facet = ItemFacet(
            axis=axis.key, slug=value.slug, value_id=value.id, confidence=claim.confidence
        )
        seen = resolved.get(value.id)
        if seen is None:
            order.append(value.id)
            resolved[value.id] = facet
        elif facet.confidence > seen.confidence:
            resolved[value.id] = facet
    if not resolved and axis.is_required:
        # Nothing usable came back for an axis that must have a value. The fallback is
        # the same answer an unknown slug gets; there is no confidence to keep.
        fallback = axis.fallback
        if fallback is not None:
            return [
                ItemFacet(
                    axis=axis.key,
                    slug=fallback.slug,
                    value_id=fallback.id,
                    confidence=DEFAULT_CONFIDENCE,
                )
            ]
    kept = sorted((resolved[value_id] for value_id in order), key=lambda facet: -facet.confidence)
    return kept[: axis.limit]


def _claims_for(raw: Any) -> list[_Claim]:
    """What the model claimed for one axis: both axes of ``NEWS_SCHEMA`` hold one object."""
    entries = [raw] if isinstance(raw, Mapping) else ()
    claims: list[_Claim] = []
    for entry in entries:
        row = _as_mapping(entry)
        slug = _as_text(row.get("slug")).strip()
        if slug:
            claims.append(_Claim(slug=slug, confidence=_as_confidence(row.get("confidence"))))
    return claims


def _single_slug(facets: Sequence[ItemFacet], axis_key: str) -> str | None:
    """The denormalized ``news.event_type`` / ``news.geo`` column for cheap filtering."""
    for facet in facets:
        if facet.axis == axis_key:
            return facet.slug
    return None


def _verify_fragment(raw: Any, post_text: str, counters: CanonCounters) -> str | None:
    """Keep the quote only if the post actually contains it.

    ``post_text`` is already through :func:`normalize_for_match`, and the quote goes
    through it here: reflowed whitespace or a swapped dash is typography, not a
    hallucination. Anything else is, and it leaves ``fragment`` null and increments a
    counter rather than raising — one bad quote must not cost the other items in the
    same answer.

    The quote is required, so a missing or blank one counts as a mismatch too. That
    keeps ``fragment IS NULL`` meaning one thing, and verified = items minus mismatches.
    The model's own text is stored, not the normalized form and not the post's span.
    """
    text = _as_text(raw)
    quote = normalize_for_match(text)
    if not quote or quote not in post_text:
        counters.fragment_mismatches += 1
        return None
    return text


def _check_language(sentence: str, post_is_russian: bool, counters: CanonCounters) -> None:
    """Count a sentence the model translated: no Cyrillic letter, for a post that has one.

    A post with no Russian in it at all is left alone: an English sentence is the right
    answer there. The test is deliberately not "more Cyrillic than Latin letters": a
    Russian post full of links and product names would then go unchecked (ADR-110).

    Only the counter moves. The sentence is stored as the model wrote it, and a sentence
    that is half English passes.
    """
    if post_is_russian and _CYRILLIC.search(sentence) is None:
        counters.sentences_not_russian += 1


def _parse_entities(raw: Any, counters: CanonCounters) -> tuple[ItemEntity, ...]:
    """Normalize, then deduplicate on ``(kind, name_normalized)``, first spelling wins."""
    entities: list[ItemEntity] = []
    seen: set[tuple[str, str]] = set()
    for entry in _as_sequence(raw):
        row = _as_mapping(entry)
        display = normalize_whitespace(_as_text(row.get("name")))
        normalized = normalize_entity_name(_as_text(row.get("name")))
        if not display or not normalized:
            counters.dropped_entities += 1
            continue
        kind = _one_of(_as_text(row.get("kind")), ENTITY_KINDS, DEFAULT_ENTITY_KIND)
        key = (kind, normalized)
        if key in seen:
            continue
        seen.add(key)
        entities.append(
            ItemEntity(
                name=display,
                name_normalized=normalized,
                kind=kind,
                role=_one_of(_as_text(row.get("role")), ENTITY_ROLES, DEFAULT_ENTITY_ROLE),
            )
        )
    return tuple(entities)


def _parse_keywords(
    raw: Any, entities: Sequence[ItemEntity], counters: CanonCounters
) -> tuple[str, ...]:
    """The keywords of one item, limited here because the schema limits nothing (ADR-128).

    Six steps in a fixed order, and every drop has its own counter: the normal form; an
    empty keyword and one over ``MAX_KEYWORD_CHARS`` go; one that still holds a word in
    two scripts goes (ADR-143); a repeat goes, the first place wins; a keyword equal to a
    company, a product or a person of the same item goes; the first
    ``MAX_KEYWORDS_PER_ITEM`` stay. An item with no keyword left is kept and counted.

    A keyword is counted as repaired when the repair changed its text, whatever a later
    step does with it.
    """
    kept: list[str] = []
    seen: set[str] = set()
    for entry in _as_sequence(raw):
        written = _unrepaired_keyword(_as_text(entry))
        keyword = _WORD.sub(_repair_word, written)
        if keyword != written:
            counters.keywords_repaired += 1
        if not keyword:
            counters.keywords_empty += 1
        elif len(keyword) > MAX_KEYWORD_CHARS:
            counters.keywords_too_long += 1
        elif _has_mixed_word(keyword):
            counters.keywords_mixed += 1
        elif keyword in seen:
            counters.keywords_repeated += 1
        else:
            seen.add(keyword)
            kept.append(keyword)
    # Both sides are compared in the normal form of a keyword, not of an entity name.
    names = {normalize_keyword(entity.name) for entity in entities if entity.kind in _NAME_KINDS}
    unnamed = [keyword for keyword in kept if keyword not in names]
    counters.keywords_named += len(kept) - len(unnamed)
    counters.keywords_over_cap += max(0, len(unnamed) - MAX_KEYWORDS_PER_ITEM)
    if not unnamed:
        counters.items_without_keywords += 1
    return tuple(unnamed[:MAX_KEYWORDS_PER_ITEM])


def _check_keywords(
    keywords: Sequence[str], post_is_russian: bool, counters: CanonCounters
) -> None:
    """Count an item whose keywords are all Latin: the twin of the sentence check (ADR-128).

    An item fails when it has at least one keyword, none of them holds a Cyrillic letter
    and the post holds one. An item with no keyword does not fail, and one Russian
    keyword among Latin terms is enough to pass.

    Only the counter moves. The keywords are stored as they are.
    """
    if not keywords or not post_is_russian:
        return
    if not any(_CYRILLIC.search(keyword) for keyword in keywords):
        counters.items_latin_keywords += 1


# ---------------------------------------------------------------------------- coercion
# The payload is schema-validated before it gets here, but ``parse_items`` is also
# called directly by tests and by a replay of an answer an older schema cached, so
# every read goes through one of these instead of trusting a shape.


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_sequence(value: Any) -> Iterable[Any]:
    return value if isinstance(value, list) else ()


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_optional_text(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _as_confidence(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return DEFAULT_CONFIDENCE
    return min(1.0, max(0.0, float(value)))


def _one_of(value: str, allowed: Sequence[str], default: str) -> str:
    folded = value.strip().casefold()
    return folded if folded in allowed else default


def _clean_optional(value: str | None) -> str | None:
    if value is None:
        return None
    text = normalize_whitespace(value)
    return text or None
