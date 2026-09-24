"""The source adapter contract: channel + range -> normalized posts.

Everything downstream of this module is written against these dataclasses and
knows nothing about HTML, Telegram's web preview, or MTProto. Implementation #1
is the ``t.me/s`` scraper; a Telethon adapter can be added later without the
pipeline noticing (ADR-002).

Two rules the contract enforces on every implementation:

1. ``canonical_username`` is authoritative, and may differ from the username that
   was requested. ``t.me/s/zadrot`` serves posts belonging to ``remedia``; treating
   the requested name as identity would duplicate every post of that channel and
   double its weight in cross-channel coverage (ADR-022).
2. Numbers that the source rounded are flagged, never silently trusted. View counts
   above 1000 arrive as ``74.1K``; reaction counts are exact below 1000. A ranking
   formula that cannot tell a measured 74100 from a rounded one produces ties it
   cannot break (ADR-010).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class Reaction:
    """One emoji and its count, as displayed."""

    emoji: str
    count: int
    is_rounded: bool = False


@dataclass(frozen=True, slots=True)
class RawPost:
    """A single post, normalized but not yet interpreted.

    No field here is derived by an LLM. ``text`` is the message body only, with
    link-preview and reply-quote text excluded — those nest their own text nodes
    inside the message container and must not be concatenated into the body.
    """

    canonical_username: str
    msg_id: int
    url: str
    published_at: datetime

    text: str | None = None
    edited_at: datetime | None = None

    is_forward: bool = False
    fwd_from_username: str | None = None
    fwd_from_msg_id: int | None = None

    has_media: bool = False
    media_kinds: dict[str, int] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)

    views: int | None = None
    views_is_rounded: bool = False
    reactions: list[Reaction] = field(default_factory=list)

    # sha256 of the exact source fragment this post was parsed from. Ties a row
    # back to the frozen corpus so a parser change can be replayed (ADR-036).
    raw_sha256: str | None = None

    @property
    def text_len(self) -> int:
        return len(self.text or "")


@dataclass(frozen=True, slots=True)
class FetchOutcome:
    """What the transport did. Written to ``fetch_log`` for throttle detection."""

    url: str
    status_code: int | None
    bytes: int
    duration_ms: int
    posts_parsed: int
    throttle_signal: str | None = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ChannelPage:
    """One page of a channel, plus the cursor needed to walk further back.

    ``next_before`` is derived from the oldest message id actually observed, never
    from an assumed page size: pages carrying media albums return as few as 5 posts
    where text-only pages return 20.
    """

    canonical_username: str
    requested_username: str
    fetched_at: datetime
    posts: tuple[RawPost, ...]
    outcome: FetchOutcome

    title: str | None = None
    subscribers: int | None = None
    subscribers_is_rounded: bool = False
    next_before: int | None = None

    @property
    def is_alias(self) -> bool:
        return self.canonical_username != self.requested_username


@runtime_checkable
class SourceAdapter(Protocol):
    """Contract every source implementation satisfies."""

    name: str

    async def fetch_page(self, username: str, before: int | None = None) -> ChannelPage:
        """Fetch one page of a channel.

        ``before`` walks backwards through history; ``None`` means the newest page.
        Raises on transport failure; a soft block (HTTP 200 that parses to zero
        posts) is reported through ``ChannelPage.outcome.throttle_signal`` rather
        than raised, because the caller must still log it.
        """
        ...
