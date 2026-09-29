"""``t.me/s`` web-preview parser — implementation #1 of :class:`SourceAdapter`.

Parsing is a pure function of the page bytes (:func:`parse_channel_page`), so the
16 saved fixtures are the regression suite and no test touches the network. The
adapter class only adds transport: the global token bucket and the per-host
circuit breaker from ADR-029.

What the markup actually looks like, measured on the 2026-09-24 seed probe of all
16 supplied usernames (214 posts). Every rule below exists because the obvious
alternative is wrong on this corpus:

* **Identity** comes from ``data-post="<canonical>/<msg_id>"``, never from the
  requested username: ``/s/zadrot`` serves ``remedia/...`` posts (ADR-022). The
  page header still shows the *requested* name, so it is useless for identity.
* **Post text** is one specific node, not every text node in the widget. Album
  posts wrap the text div in a second, identical text div; a reply quote nests
  ``tgme_widget_message_text js-message_reply_text`` inside the reply anchor. The
  seed corpus has 227 text nodes for 214 posts — ``exploitex`` alone shows 11 for
  7 posts (ADR-032).
* **``<br>`` is the only paragraph break.** Telegram emits no block elements
  inside the body, so a plain ``.text()`` run concatenates sentences into one line.
* **Pagination** uses the lowest observed ``msg_id``. Verified to equal the
  ``<link rel="prev">`` cursor Telegram itself emits on all 16 fixtures, while
  page size ranges from 5 (ten-photo albums) to 20 posts (ADR-031).
* **Rounding**: views and subscribers always arrive as ``13K`` / ``2.05M``;
  reaction counts are exact below 1000 and rounded above (6 of 1049 in the seed
  probe). Rounded values carry a flag (ADR-010).
* **Album ids are a range.** A widget's ``data-post`` is the album's *first*
  message id and the album occupies the ids after it, so consecutive widget ids
  are not consecutive integers.

Reaction keys: the displayed emoji where Telegram renders one, ``custom:<id>``
for a premium emoji with no unicode fallback, and ``stars`` for a paid reaction.
Anything absent from ``reaction_valence`` scores 0, so unknown keys are inert.
"""

from __future__ import annotations

import hashlib
import html
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from selectolax.parser import HTMLParser, Node

from meshbowl.sources.base import ChannelPage, FetchOutcome, RawPost, Reaction
from meshbowl.sources.throttle import (
    CircuitBreaker,
    MemoryBreakerStore,
    ScrapeLimits,
    ThrottleDetector,
    ThrottleSignal,
    TokenBucket,
    page_fingerprint,
)

PARSER_VERSION = 1
"""Bumped whenever extraction changes. Stored on every post so a frozen-corpus
replay can tell which parser produced a row (ADR-036)."""

ADAPTER_NAME = "tme_web"

_WIDGET = "div.tgme_widget_message"
_WIDGET_CLASS = "tgme_widget_message"
_TEXT = "tgme_widget_message_text"
_REPLY = "tgme_widget_message_reply"
_PREVIEW = "tgme_widget_message_link_preview"

_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_COUNT_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([KMB])?$", re.IGNORECASE)
_TME_PATH_RE = re.compile(r"^https?://t\.me/(?:s/)?([A-Za-z0-9_]+)(?:/(\d+))?")

_SUFFIX = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}

# One selector per media kind, each matching the outer wrapper Telegram emits per
# attachment, so an album of ten photos counts ten. Reply thumbnails carry their
# own class and are therefore not counted as media.
_MEDIA_SELECTORS = {
    "photo": ".tgme_widget_message_photo_wrap",
    "video": ".tgme_widget_message_video_player",
    "roundvideo": ".tgme_widget_message_roundvideo_player",
    "voice": ".tgme_widget_message_voice_player",
    "audio": ".tgme_widget_message_audio_player",
    "document": ".tgme_widget_message_document_wrap",
    "sticker": ".tgme_widget_message_sticker_wrap",
    "poll": ".tgme_widget_message_poll",
    "location": ".tgme_widget_message_location_wrap",
}


class ParseError(ValueError):
    """The document is not a ``t.me/s`` channel page at all."""


class FetchFailed(RuntimeError):
    """The request never produced a response.

    Carries the outcome so the caller can still write the ``fetch_log`` row: a
    fetch that left no trace is a fetch nobody can diagnose later.
    """

    def __init__(self, outcome: FetchOutcome) -> None:
        super().__init__(f"{outcome.url}: {outcome.error}")
        self.outcome = outcome


# --------------------------------------------------------------------------- helpers


def normalize_username(username: str) -> str:
    """Telegram usernames are case-insensitive; we store one casing (ADR-022)."""
    return username.strip().lstrip("@").lower()


def parse_count(raw: str | None) -> tuple[int | None, bool]:
    """``"13K"`` becomes ``(13000, True)``; ``"623"`` becomes ``(623, False)``.

    The boolean is ``is_rounded``: a suffixed number has lost its low digits and
    must never be compared against an exact one as if it were exact (ADR-010).
    """
    if raw is None:
        return None, False
    cleaned = raw.replace("\xa0", "").replace(" ", "").replace(",", ".").strip()
    if not cleaned:
        return None, False
    match = _COUNT_RE.match(cleaned)
    if match is None:
        return None, False
    number, suffix = match.group(1), match.group(2)
    if suffix:
        return round(float(number) * _SUFFIX[suffix.lower()]), True
    if "." in number:  # a bare decimal is not a count Telegram emits
        return None, False
    return int(number), False


def _clean_text(value: str) -> str:
    return value.replace("\xa0", " ").strip()


def _node_text(node: Node) -> str:
    """Text of one node with ``<br>`` turned into a newline.

    Re-parsing the fragment is deliberate: it keeps the ``<br>`` rewrite local to
    the body node instead of mutating the page, and it collapses the album
    double-wrap (an identical text div nested inside itself) to one copy.
    """
    fragment = _BR_RE.sub("\n", node.html or "")
    body = HTMLParser(fragment).body
    if body is None:
        return ""
    return _clean_text(body.text(deep=True, separator="", strip=False))


def _has_ancestor_class(node: Node, class_name: str, stop: Node | None) -> bool:
    parent = node.parent
    while parent is not None and parent is not stop:
        if class_name in (parent.attributes.get("class") or "").split():
            return True
        parent = parent.parent
    return False


def _body_text_nodes(widget: Node) -> list[Node]:
    """The message body's own text nodes — quotes, previews and wrappers removed."""
    nodes = []
    for node in widget.css(f".{_TEXT}"):
        if _has_ancestor_class(node, _REPLY, widget):
            continue
        if _has_ancestor_class(node, _PREVIEW, widget):
            continue
        if _has_ancestor_class(node, _TEXT, widget):
            continue  # album double-wrap: keep the outer, which carries the text
        nodes.append(node)
    return nodes


def _links(nodes: list[Node]) -> list[str]:
    """Hrefs in the body, in document order, deduplicated.

    Kept verbatim, including the ``t.me`` self-mention most channels append: the
    parser stores what the post contains and leaves judgement to the stages that
    use links as a dedup signal (ADR-015).

    Verbatim governs *which* links survive, not how the attribute is decoded.
    ``t.me/s`` writes query separators as ``&amp;amp;``; the HTML parser decodes
    that once, leaving ``&amp;`` in the value. Without a second decode the stored
    URL is not the published URL — following it sends a parameter literally named
    ``amp;utm_medium`` (ADR-051). Nothing else about the href changes: no
    percent-decoding, no parameter stripping, no canonicalisation.
    """
    seen: dict[str, None] = {}
    for node in nodes:
        for anchor in node.css("a[href]"):
            href = html.unescape((anchor.attributes.get("href") or "").strip())
            if href and not href.startswith("#"):
                seen.setdefault(href, None)
    return list(seen)


def _reactions(widget: Node) -> list[Reaction]:
    block = widget.css_first(".tgme_widget_message_reactions")
    if block is None:
        return []
    out: list[Reaction] = []
    for span in block.css(".tgme_reaction"):
        classes = (span.attributes.get("class") or "").split()
        glyph_node = span.css_first("b")
        glyph = glyph_node.text(strip=True) if glyph_node is not None else ""
        if glyph:
            emoji = glyph
        elif "tgme_reaction_paid" in classes:
            emoji = "stars"
        else:
            custom = span.css_first("tg-emoji")
            emoji_id = custom.attributes.get("emoji-id") if custom is not None else None
            emoji = f"custom:{emoji_id}" if emoji_id else "unknown"
        # The count is the span text minus the glyph Telegram renders before it.
        raw_count = span.text(deep=True, separator="", strip=True)
        if glyph:
            raw_count = raw_count.replace(glyph, "", 1)
        count, is_rounded = parse_count(raw_count)
        if count is None:
            continue
        out.append(Reaction(emoji=emoji, count=count, is_rounded=is_rounded))
    return out


def _forward(widget: Node) -> tuple[bool, str | None, int | None]:
    block = widget.css_first(".tgme_widget_message_forwarded_from")
    if block is None:
        return False, None, None
    anchor = block.css_first("a.tgme_widget_message_forwarded_from_name")
    if anchor is None:
        # Origin is a private channel: Telegram renders the name without a link.
        return True, None, None
    match = _TME_PATH_RE.match((anchor.attributes.get("href") or "").strip())
    if match is None:
        return True, None, None
    origin_msg = int(match.group(2)) if match.group(2) else None
    return True, normalize_username(match.group(1)), origin_msg


def _media(widget: Node) -> tuple[bool, dict[str, int]]:
    kinds = {}
    for kind, selector in _MEDIA_SELECTORS.items():
        count = len(widget.css(selector))
        if count:
            kinds[kind] = count
    return bool(kinds), kinds


def _subscribers(tree: HTMLParser) -> tuple[int | None, bool]:
    for counter in tree.css(".tgme_channel_info_counter"):
        kind = counter.css_first(".counter_type")
        if kind is None or kind.text(strip=True) != "subscribers":
            continue
        value = counter.css_first(".counter_value")
        return parse_count(value.text(strip=True) if value is not None else None)
    return None, False


def _title(tree: HTMLParser) -> str | None:
    node = tree.css_first(".tgme_channel_info_header_title")
    if node is None:
        return None
    return _clean_text(node.text(deep=True, separator="", strip=False)) or None


_DATA_VIEW_RE = re.compile(r'\s*data-view="[^"]*"')


def _raw_sha256(widget: Node) -> str:
    """Provenance hash of the widget fragment, minus the ``data-view`` token.

    That attribute carries a per-request timestamp and token, so leaving it in
    made the hash differ on every fetch of an unchanged post. Stripping it does
    **not** make the value stable, and is not meant to: view counts live in the
    same fragment, so the hash still moves whenever views move (ADR-048).
    """
    return hashlib.sha256(
        _DATA_VIEW_RE.sub("", widget.html or "").encode("utf-8")
    ).hexdigest()


def _parse_post(widget: Node) -> RawPost | None:
    data_post = (widget.attributes.get("data-post") or "").strip()
    username, _, raw_id = data_post.rpartition("/")
    if not username or not raw_id.isdigit():
        return None
    canonical = normalize_username(username)
    msg_id = int(raw_id)

    date_node = widget.css_first("a.tgme_widget_message_date time")
    published_raw = date_node.attributes.get("datetime") if date_node is not None else None
    if not published_raw:
        return None
    published_at = datetime.fromisoformat(published_raw)

    text_nodes = _body_text_nodes(widget)
    text = "\n\n".join(filter(None, (_node_text(node) for node in text_nodes))) or None

    views_node = widget.css_first(".tgme_widget_message_views")
    views, views_is_rounded = parse_count(
        views_node.text(strip=True) if views_node is not None else None
    )

    is_forward, fwd_username, fwd_msg_id = _forward(widget)
    has_media, media_kinds = _media(widget)

    return RawPost(
        canonical_username=canonical,
        msg_id=msg_id,
        url=f"https://t.me/{canonical}/{msg_id}",
        published_at=published_at,
        text=text,
        edited_at=None,  # t.me/s prints a bare "edited" label carrying no timestamp
        is_forward=is_forward,
        fwd_from_username=fwd_username,
        fwd_from_msg_id=fwd_msg_id,
        has_media=has_media,
        media_kinds=media_kinds,
        links=_links(text_nodes),
        views=views,
        views_is_rounded=views_is_rounded,
        reactions=_reactions(widget),
        raw_sha256=_raw_sha256(widget),
    )


# --------------------------------------------------------------------------- parse


def parse_channel_page(
    html: str,
    *,
    requested_username: str,
    url: str,
    fetched_at: datetime,
    status_code: int | None = 200,
    duration_ms: int = 0,
    size_bytes: int | None = None,
) -> ChannelPage:
    """Parse one ``t.me/s`` page into a :class:`ChannelPage`.

    Raises :class:`ParseError` only when the document is not a channel page at
    all. A page that *is* one but yields no posts is a soft block, reported as
    ``outcome.throttle_signal`` rather than raised, because the caller still has
    to log it (ADR-029).
    """
    tree = HTMLParser(html)
    if tree.css_first(".tgme_channel_history") is None and tree.css_first(_WIDGET) is None:
        raise ParseError(f"{url}: no channel history in the document")

    requested = normalize_username(requested_username)
    posts = []
    for widget in tree.css(_WIDGET):
        if _has_ancestor_class(widget, _WIDGET_CLASS, None):
            continue  # defensive: a widget nested inside another is not a post
        post = _parse_post(widget)
        if post is not None:
            posts.append(post)
    posts.sort(key=lambda post: post.msg_id)

    names = Counter(post.canonical_username for post in posts)
    canonical = names.most_common(1)[0][0] if names else requested

    subscribers, subscribers_is_rounded = _subscribers(tree)

    outcome = FetchOutcome(
        url=url,
        status_code=status_code,
        bytes=size_bytes if size_bytes is not None else len(html.encode("utf-8")),
        duration_ms=duration_ms,
        posts_parsed=len(posts),
        throttle_signal="empty_page" if status_code == 200 and not posts else None,
    )
    return ChannelPage(
        canonical_username=canonical,
        requested_username=requested,
        fetched_at=fetched_at,
        posts=tuple(posts),
        outcome=outcome,
        title=_title(tree),
        subscribers=subscribers,
        subscribers_is_rounded=subscribers_is_rounded,
        next_before=min((post.msg_id for post in posts), default=None),
    )


# --------------------------------------------------------------------------- adapter


BASE_URL = "https://t.me"


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """A parsed page together with the exact bytes it was parsed from.

    ``fetch_page`` hands back only the parsed page, because that is all the
    collector needs and all the :class:`SourceAdapter` contract promises. The
    frozen corpus needs the bytes as well — ADR-036 stores what was fetched, not
    a re-rendering of it — so the capture walk uses :meth:`TmeWebAdapter.fetch`
    instead and the archive holds the response body verbatim.
    """

    page: ChannelPage
    body: bytes


def make_client(
    limits: ScrapeLimits | None = None,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """One HTTP/2 client, one connection pool, one plain user agent (ADR-029).

    No UA rotation: that is evasion posture, and the wrong relationship to have
    with the source.
    """
    limits = limits or ScrapeLimits()
    return httpx.AsyncClient(
        base_url=BASE_URL,
        http2=True,
        follow_redirects=True,
        timeout=limits.timeout_s,
        transport=transport,
        headers={
            "User-Agent": limits.user_agent,
            "Accept-Language": limits.accept_language,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )


class TmeWebAdapter:
    """``SourceAdapter`` over the public web preview.

    Everything ADR-029 requires happens here, in this order: the breaker is asked
    whether the host may be touched at all, the daily budget is charged, the global
    bucket paces the request, and only then does a request go out. The order
    matters — pacing a request we are not allowed to send wastes a token and hides
    a tripped breaker behind a delay.
    """

    name = ADAPTER_NAME

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        *,
        limits: ScrapeLimits | None = None,
        bucket: TokenBucket | None = None,
        breaker: CircuitBreaker | None = None,
        detector: ThrottleDetector | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.perf_counter,
    ) -> None:
        self.limits = limits or ScrapeLimits()
        self._client = client if client is not None else make_client(self.limits)
        self._bucket = bucket or TokenBucket(self.limits.sweep_per_s, self.limits.burst)
        self._breaker = breaker or CircuitBreaker(MemoryBreakerStore(), self.limits)
        self._detector = detector or ThrottleDetector(self.limits)
        self._now = now
        self._monotonic = monotonic
        self._last_fingerprint: dict[str, str] = {}

    async def __aenter__(self) -> TmeWebAdapter:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def page_url(self, username: str, before: int | None = None) -> str:
        path = f"/s/{normalize_username(username)}"
        return f"{BASE_URL}{path}?before={before}" if before else f"{BASE_URL}{path}"

    async def fetch_page(self, username: str, before: int | None = None) -> ChannelPage:
        """Fetch one page, paced and guarded. See :meth:`fetch`."""
        return (await self.fetch(username, before)).page

    async def fetch(self, username: str, before: int | None = None) -> FetchedPage:
        """Fetch one page, paced and guarded, keeping the response body.

        Raises :class:`~meshbowl.sources.throttle.CircuitOpen` or
        :class:`~meshbowl.sources.throttle.BudgetExhausted` before sending
        anything, and :class:`FetchFailed` when the request produced no response.
        An HTTP error status is not a failure in that sense: it *is* the answer,
        and it comes back as a post-less page whose outcome names the signal, so
        the caller logs it like any other fetch.
        """
        requested = normalize_username(username)
        url = self.page_url(requested, before)
        host = urlsplit(url).hostname or BASE_URL

        await self._breaker.check(host)
        await self._breaker.charge_budget()
        await self._bucket.acquire()

        started = self._monotonic()
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            # A host that answers nothing never reaches ``_guard``, which is the
            # only place that classifies a fetch, so silence had no backoff at all
            # (ADR-050). The signal is set only when the breaker actually trips:
            # a ``fetch_log`` row carrying a signal must still mean it opened.
            error = f"{type(exc).__name__}: {exc}"
            # One string for both the tolerated log line and the outcome, so the
            # two can never disagree about what the host did (ADR-060).
            tripped = await self._breaker.record_no_response(host, error=error)
            outcome = FetchOutcome(
                url=url,
                status_code=None,
                bytes=0,
                duration_ms=self._elapsed_ms(started),
                posts_parsed=0,
                throttle_signal=None if tripped is None else ThrottleSignal.NO_RESPONSE,
                error=error,
            )
            raise FetchFailed(outcome) from exc

        duration_ms = self._elapsed_ms(started)
        fetched_at = self._now()

        if response.status_code != 200:
            page = self._error_page(requested, url, response, duration_ms, fetched_at)
        else:
            page = parse_channel_page(
                response.text,
                requested_username=requested,
                url=url,
                fetched_at=fetched_at,
                status_code=response.status_code,
                duration_ms=duration_ms,
                size_bytes=len(response.content),
            )

        page = await self._guard(host, requested, page, before)
        return FetchedPage(page=page, body=response.content)

    async def _guard(
        self, host: str, requested: str, page: ChannelPage, before: int | None
    ) -> ChannelPage:
        """Classify the fetch, trip the breaker on a signal, and record the page."""
        fingerprint = page_fingerprint(post.msg_id for post in page.posts)
        repeated = bool(
            before is not None
            and page.posts
            and self._last_fingerprint.get(requested) == fingerprint
        )
        self._last_fingerprint[requested] = fingerprint

        signal = self._detector.classify(page.outcome, repeated_page=repeated)
        if signal is None:
            await self._breaker.record_success(host)
            return page

        if signal == ThrottleSignal.SLOW_RESPONSE:
            # Slowness needs three in a row (ADR-057). A tolerated one must not call
            # ``record_success``: that would clear the very counter just incremented.
            # It is still left out of the response-time baseline by ``classify``, so
            # repeated slowness cannot raise the median out from under the detector.
            tripped = await self._breaker.record_slow_response(
                host,
                duration_ms=page.outcome.duration_ms,
                median_ms=self._detector.median_ms,
            )
            if tripped is None:
                return page
        else:
            await self._breaker.trip(host, signal)

        if signal == page.outcome.throttle_signal:
            return page
        return replace(page, outcome=replace(page.outcome, throttle_signal=signal))

    def _elapsed_ms(self, started: float) -> int:
        return round((self._monotonic() - started) * 1000)

    def _error_page(
        self,
        requested: str,
        url: str,
        response: httpx.Response,
        duration_ms: int,
        fetched_at: datetime,
    ) -> ChannelPage:
        outcome = FetchOutcome(
            url=url,
            status_code=response.status_code,
            bytes=len(response.content),
            duration_ms=duration_ms,
            posts_parsed=0,
            error=f"HTTP {response.status_code}",
        )
        return ChannelPage(
            canonical_username=requested,
            requested_username=requested,
            fetched_at=fetched_at,
            posts=(),
            outcome=outcome,
        )
