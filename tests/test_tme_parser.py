"""Parser regression suite over the 16 saved ``t.me/s`` pages.

The generic case runs once per supplied username and checks the parse against the
capture probe's own numbers. The named cases below it pin the four things the
parser is most likely to get wrong, each with the channel that actually exhibits
it in the seed corpus.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from meshbowl.sources.tme_web import (
    ParseError,
    parse_channel_page,
    parse_count,
)
from tests.conftest import TME_FIXTURES, load_fixture

FETCHED_AT = datetime(2026, 9, 24, 20, 0, tzinfo=UTC)


def parse(username: str, html: str | None = None, **kwargs):
    return parse_channel_page(
        html if html is not None else load_fixture(username),
        requested_username=username,
        url=f"https://t.me/s/{username}",
        fetched_at=FETCHED_AT,
        **kwargs,
    )


# --------------------------------------------------------------- one case per channel


@pytest.mark.parametrize("username", TME_FIXTURES)
def test_fixture_parses_against_probe_measurements(username: str, probe_meta: dict) -> None:
    expected = probe_meta[username]
    page = parse(username)

    assert page.outcome.posts_parsed == expected["posts"]
    assert len(page.posts) == expected["posts"]
    assert page.title == expected["title"]
    assert page.outcome.throttle_signal is None

    # Every post carries the four fields nothing downstream can work without.
    for post in page.posts:
        assert post.msg_id > 0
        assert post.url == f"https://t.me/{post.canonical_username}/{post.msg_id}"
        assert post.published_at.tzinfo is not None
        assert post.raw_sha256 is not None and len(post.raw_sha256) == 64

    assert sum(post.views is not None for post in page.posts) == expected["views_n"]
    assert sum(post.is_forward for post in page.posts) == expected["fwd"]
    assert sum(bool(post.reactions) for post in page.posts) == expected["reactions_blk"]
    assert sum(len(post.reactions) for post in page.posts) == expected["reaction_items"]
    assert min(post.published_at for post in page.posts).isoformat() == expected["first_dt"]
    assert max(post.published_at for post in page.posts).isoformat() == expected["last_dt"]
    assert (page.subscribers, page.subscribers_is_rounded) == parse_count(expected["subs"])


@pytest.mark.parametrize("username", TME_FIXTURES)
def test_next_before_matches_the_cursor_telegram_emits(username: str) -> None:
    """Page size is never assumed; the cursor is the lowest observed id (ADR-031).

    Telegram publishes the same cursor as ``<link rel="prev">``, which makes this a
    cross-check against the source rather than against our own arithmetic.
    """
    html = load_fixture(username)
    page = parse(username, html)
    telegram_cursor = re.search(r'<link rel="prev" href="[^"]*before=(\d+)"', html)

    assert telegram_cursor is not None
    assert page.next_before == int(telegram_cursor.group(1))
    assert page.next_before == min(post.msg_id for post in page.posts)


# --------------------------------------------------------------------- channel identity


@pytest.mark.parametrize(
    ("requested", "canonical"),
    [("zadrot", "remedia"), ("remedia", "remedia"), ("d_code", "kod_ru"), ("kod_ru", "kod_ru")],
)
def test_alias_pairs_resolve_to_one_channel(requested: str, canonical: str) -> None:
    """``/s/zadrot`` serves ``remedia`` posts; ingesting both names would double
    that channel's weight in cross-channel coverage (ADR-022)."""
    page = parse(requested)

    assert page.canonical_username == canonical
    assert page.requested_username == requested
    assert page.is_alias is (requested != canonical)
    assert {post.canonical_username for post in page.posts} == {canonical}


def test_alias_and_canonical_pages_describe_the_same_posts() -> None:
    """The regression this guards: two usernames, one channel, identical posts."""
    via_alias = parse("zadrot")
    direct = parse("remedia")

    assert [post.msg_id for post in via_alias.posts] == [post.msg_id for post in direct.posts]
    assert [post.url for post in via_alias.posts] == [post.url for post in direct.posts]
    assert [post.text for post in via_alias.posts] == [post.text for post in direct.posts]


def test_raw_sha256_is_stable_for_the_same_bytes() -> None:
    """The hash identifies the fetched fragment, so replay needs it deterministic.

    It is not a content hash: Telegram stamps a per-request token into every
    widget, so the same post fetched twice hashes differently.
    """
    first = parse("provod")
    second = parse("provod")

    assert [post.raw_sha256 for post in first.posts] == [post.raw_sha256 for post in second.posts]


def test_usernames_are_stored_lowercased() -> None:
    page = parse("iPumpBrain")

    assert page.canonical_username == "ipumpbrain"
    assert page.requested_username == "ipumpbrain"
    assert page.is_alias is False


# ------------------------------------------------------------------- page size and text


def test_album_heavy_page_yields_five_posts() -> None:
    """``technomotel`` puts ten-photo albums on one page: 5 widgets, 21 message ids."""
    page = parse("technomotel")

    assert len(page.posts) == 5
    assert max(post.msg_id for post in page.posts) - page.next_before == 20
    assert max(post.media_kinds.get("photo", 0) for post in page.posts) == 10


def test_text_blocks_outnumber_posts_without_inflating_the_count() -> None:
    """``exploitex`` shows 11 text nodes for 7 posts (ADR-032)."""
    html = load_fixture("exploitex")
    page = parse("exploitex", html)

    assert html.count("tgme_widget_message_text") == 11
    assert len(page.posts) == 7


def test_reply_quote_text_is_not_part_of_the_post() -> None:
    page = parse("exploitex")
    post = next(post for post in page.posts if post.msg_id == 36863)

    assert post.text is not None
    assert post.text.startswith("Ваш петух умрет через 140 дней")
    assert "Valve добавила" not in post.text  # the quoted post it replies to


def test_album_double_wrapped_text_is_not_duplicated() -> None:
    """Album posts nest an identical text div inside the text div."""
    page = parse("exploitex")
    post = next(post for post in page.posts if post.msg_id == 36858)

    assert post.text is not None
    assert post.text.count("Xiaomi вернула прозрачные смартфоны") == 1
    assert post.text.startswith("Xiaomi вернула прозрачные смартфоны —")


def test_line_breaks_survive_extraction() -> None:
    page = parse("exploitex")
    post = next(post for post in page.posts if post.msg_id == 36858)

    assert post.text is not None
    assert "\n\n" in post.text
    assert post.text_len == len(post.text)


# ------------------------------------------------------------------------- forwards


def test_forward_captures_origin_channel_and_message_id() -> None:
    """The origin message id is what makes hard dedup exact (ADR-015) and keeps a
    forwarder from being credited as the first publisher (ADR-011)."""
    page = parse("cyberpolice_rus")
    forwards = [post for post in page.posts if post.is_forward]

    assert len(forwards) == 4
    assert all(post.fwd_from_username is not None for post in forwards)
    assert all(post.fwd_from_msg_id is not None for post in forwards)
    assert ("lapshamedia", 8762) in [
        (post.fwd_from_username, post.fwd_from_msg_id) for post in forwards
    ]


def test_non_forwarded_posts_carry_no_origin() -> None:
    page = parse("exploitex")

    assert not any(post.is_forward for post in page.posts)
    assert all(post.fwd_from_username is None for post in page.posts)
    assert all(post.fwd_from_msg_id is None for post in page.posts)


# ------------------------------------------------------------------------- rounding


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("623", (623, False)),
        ("1", (1, False)),
        ("13K", (13_000, True)),
        ("65.3K", (65_300, True)),
        ("1.24K", (1_240, True)),
        ("2.05M", (2_050_000, True)),
        ("83.6K", (83_600, True)),
        ("2,05M", (2_050_000, True)),
        ("12\xa0345", (12_345, False)),
        ("", (None, False)),
        (None, (None, False)),
        ("views", (None, False)),
    ],
)
def test_parse_count(raw: str | None, expected: tuple[int | None, bool]) -> None:
    assert parse_count(raw) == expected


def test_views_are_always_flagged_rounded_when_suffixed() -> None:
    page = parse("exploitex")

    for post in page.posts:
        assert post.views is not None
        assert post.views_is_rounded is (post.views >= 1000)


def test_reaction_counts_are_exact_below_a_thousand_and_flagged_above() -> None:
    """Measured: 3 of the channel's 68 reaction counts are rounded (ADR-010)."""
    page = parse("kod_ru")
    reactions = [reaction for post in page.posts for reaction in post.reactions]
    rounded = [reaction for reaction in reactions if reaction.is_rounded]

    assert len(reactions) == 68
    assert [reaction.count for reaction in rounded] == [1_240, 1_240, 1_290]
    assert all(reaction.count < 1000 for reaction in reactions if not reaction.is_rounded)


def test_paid_and_custom_reactions_get_stable_keys() -> None:
    page = parse("black_triangle_tg")
    keys = {reaction.emoji for post in page.posts for reaction in post.reactions}

    assert "stars" in keys  # paid reaction: a star icon with no emoji glyph
    assert all(key for key in keys)
    assert "unknown" not in keys


# --------------------------------------------------------------------- media and links


def test_media_kinds_are_counted_per_attachment() -> None:
    page = parse("technomotel")
    album = next(post for post in page.posts if post.msg_id == 23601)
    mixed = next(post for post in page.posts if post.msg_id == 23595)

    assert album.has_media is True
    assert album.media_kinds == {"photo": 10}
    assert mixed.media_kinds == {"photo": 4, "video": 1}


def test_body_links_are_collected_in_order_without_duplicates() -> None:
    page = parse("neuraldvig")
    post = next(post for post in page.posts if post.msg_id == 11645)

    assert "https://github.com/samyost1/3dicon" in post.links
    assert len(post.links) == len(set(post.links))


def test_no_parsed_link_keeps_an_html_entity() -> None:
    """``t.me/s`` writes query separators as ``&amp;amp;``, which the HTML parser
    decodes only once. Stored as-is, the link sends a parameter literally named
    ``amp;utm_medium`` (ADR-051)."""
    links = [link for name in TME_FIXTURES for post in parse(name).posts for link in post.links]

    assert len(links) == 352
    assert [link for link in links if "&amp;" in link] == []


def test_a_tracking_link_survives_with_standard_parameter_names() -> None:
    post = next(post for post in parse("concertzaal").posts if post.msg_id == 18839)

    assert post.links[0] == (
        "https://yace.yandex.ru/?utm_source=telegram&utm_medium=social"
        "&utm_campaign=yace2026&utm_content=concertzaal"
        "&erid=awjbXmhZfK1Ks9BJAQJKBAU8DD1W1x18iSPyXkSCyfa"
    )


def test_percent_encoding_inside_a_link_is_left_alone() -> None:
    """Unescaping HTML entities is not URL-decoding: ``%3D`` and ``%26`` are part
    of the address and must survive untouched."""
    post = next(post for post in parse("yandex").posts if post.msg_id == 5805)
    archive = next(link for link in post.links if "web.archive.org" in link)

    assert archive.endswith("return=category/show_one.php?category_id%3D3%26theme_id%3D")


# ------------------------------------------------------------------ transport signals


def test_a_page_that_parses_to_zero_posts_is_a_soft_block() -> None:
    """HTTP 200 with no posts is the throttle signal that is easy to miss (ADR-029)."""
    html = '<html><body><section class="tgme_channel_history"></section></body></html>'
    page = parse("exploitex", html, status_code=200)

    assert page.posts == ()
    assert page.next_before is None
    assert page.outcome.throttle_signal == "empty_page"
    assert page.canonical_username == "exploitex"  # falls back to the requested name


def test_outcome_records_what_the_transport_measured() -> None:
    page = parse("provod", status_code=200, duration_ms=1128, size_bytes=91091)

    assert page.outcome.url == "https://t.me/s/provod"
    assert page.outcome.status_code == 200
    assert page.outcome.duration_ms == 1128
    assert page.outcome.bytes == 91091
    assert page.outcome.posts_parsed == 9
    assert page.outcome.error is None


def test_a_document_that_is_not_a_channel_page_raises() -> None:
    with pytest.raises(ParseError):
        parse("exploitex", "<html><body><h1>Nothing here</h1></body></html>")
