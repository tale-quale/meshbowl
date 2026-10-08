"""The frozen corpus: snapshot files and the capture walk (phase 2).

Design in ``docs/epics/frozen-corpus.md``; the decisions are ADR-036, ADR-052 to
ADR-055. What matters when reading this module:

**Capture writes files and nothing else.** No session, no ``fetch_log``, no
``posts`` row — not because the database is unavailable, but because a second
writer to ``posts`` would be a second set of answers about the same bytes
(ADR-053). ``corpus load`` puts a snapshot into a database later, through the same
``upsert_posts`` a live sweep uses.

**The manifest is the journal, not a summary written at the end.** Every fetched
page is appended and flushed through a temp file plus an atomic rename before the
next request goes out, so a process killed mid-run leaves the previous valid
manifest rather than a truncated one (ADR-054).

**The window is filtered in the derivation, never in the archive.** ``raw/`` keeps
whole pages, including the last one that straddles the window boundary;
``posts.jsonl`` keeps only the posts inside the window (ADR-055). A corpus with
ragged edges is not a fixed measuring stick, and an archive trimmed to our intent
is not a record of the source.

**Serialization is pinned, in every detail.** Sorted by channel then message id,
sorted JSON keys, ``separators=(",", ":")``, ``ensure_ascii=False``, timestamps as
ISO-8601 UTC. Each of those exists so "identical twice" is testable at all: without
them Python dict order and separator whitespace drift between runs.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import socket
import zlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import structlog
import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Channel, ChannelAlias
from meshbowl.pipeline.collector import (
    CHANNELS_CONFIG,
    SeedChannel,
    file_alias,
    load_seed_channels,
    resolve_channel,
    upsert_posts,
)
from meshbowl.pipeline.metrics import load_reaction_valence, write_samples
from meshbowl.sources.base import ChannelPage, FetchOutcome, RawPost, Reaction
from meshbowl.sources.throttle import BudgetExhausted, CircuitOpen
from meshbowl.sources.tme_web import (
    ADAPTER_NAME,
    PARSER_VERSION,
    FetchFailed,
    ParseError,
    TmeWebAdapter,
    normalize_username,
    parse_channel_page,
)

CORPUS_ROOT = Path(__file__).resolve().parents[3] / "eval" / "corpus"

MANIFEST_VERSION = 1

WINDOW_DAYS = 14
"""The corpus window ADR-040 sizes the labeling session against."""

STALE_LOCK_S = 120.0
"""How long a marker may go unrefreshed before another capture takes it over.

The longest legitimate gap between heartbeats is one token-bucket wait plus one HTTP
timeout -- about 25s at the backfill rate of 1 req/5s, so this is a fourfold margin. A
breaker trip needs no allowance: capture stops the run rather than waiting in process
(ADR-058).
"""

log = structlog.get_logger(__name__)


# ------------------------------------------------------------------------------ time


def _as_utc(moment: datetime) -> datetime:
    """A naive timestamp is UTC here; the parser never produces one."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def to_iso(moment: datetime) -> str:
    """ISO-8601 in UTC with a ``Z`` suffix — one spelling, so bytes are stable."""
    return _as_utc(moment).isoformat().replace("+00:00", "Z")


def from_iso(raw: str) -> datetime:
    return _as_utc(datetime.fromisoformat(raw))


@dataclass(frozen=True, slots=True)
class Window:
    """The UTC date range a snapshot covers, both ends inclusive."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError(f"window ends before it starts: {self.start}..{self.end}")

    @classmethod
    def trailing(cls, today: date, days: int = WINDOW_DAYS) -> Window:
        """The ``days`` complete UTC days before ``today``.

        Today is excluded on purpose: a partial day would make the snapshot's
        last day depend on the hour the capture ran.
        """
        end = today - timedelta(days=1)
        return cls(end - timedelta(days=days - 1), end)

    @property
    def id(self) -> str:
        """The snapshot id, so the directory name says what is inside it."""
        return f"{self.start.isoformat()}_{self.end.isoformat()}"

    @property
    def start_at(self) -> datetime:
        return datetime.combine(self.start, time.min, UTC)

    @property
    def end_at(self) -> datetime:
        """Exclusive upper bound: midnight after the last day in the window."""
        return datetime.combine(self.end + timedelta(days=1), time.min, UTC)

    def contains(self, moment: datetime) -> bool:
        return self.start_at <= _as_utc(moment) < self.end_at

    def to_json(self) -> dict[str, str]:
        return {"from": self.start.isoformat(), "to": self.end.isoformat()}

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Window:
        return cls(date.fromisoformat(raw["from"]), date.fromisoformat(raw["to"]))


# ------------------------------------------------------------------------ posts.jsonl


def post_to_json(post: RawPost) -> dict[str, Any]:
    """``RawPost`` in full, including ``views`` and ``reactions`` (ADR-055).

    The ``posts`` table has nowhere to put engagement, so a snapshot that dropped
    it would lose it permanently — the HTML it came from is fetched once.
    """
    return {
        "canonical_username": post.canonical_username,
        "msg_id": post.msg_id,
        "url": post.url,
        "published_at": to_iso(post.published_at),
        "edited_at": None if post.edited_at is None else to_iso(post.edited_at),
        "text": post.text,
        "is_forward": post.is_forward,
        "fwd_from_username": post.fwd_from_username,
        "fwd_from_msg_id": post.fwd_from_msg_id,
        "has_media": post.has_media,
        "media_kinds": post.media_kinds,
        "links": post.links,
        "views": post.views,
        "views_is_rounded": post.views_is_rounded,
        "reactions": [
            {"emoji": reaction.emoji, "count": reaction.count, "is_rounded": reaction.is_rounded}
            for reaction in post.reactions
        ],
        "raw_sha256": post.raw_sha256,
    }


def post_from_json(raw: dict[str, Any]) -> RawPost:
    edited_at = raw.get("edited_at")
    return RawPost(
        canonical_username=raw["canonical_username"],
        msg_id=raw["msg_id"],
        url=raw["url"],
        published_at=from_iso(raw["published_at"]),
        text=raw.get("text"),
        edited_at=None if edited_at is None else from_iso(edited_at),
        is_forward=raw.get("is_forward", False),
        fwd_from_username=raw.get("fwd_from_username"),
        fwd_from_msg_id=raw.get("fwd_from_msg_id"),
        has_media=raw.get("has_media", False),
        media_kinds=dict(raw.get("media_kinds") or {}),
        links=list(raw.get("links") or ()),
        views=raw.get("views"),
        views_is_rounded=raw.get("views_is_rounded", False),
        reactions=[
            Reaction(
                emoji=item["emoji"],
                count=item["count"],
                is_rounded=item.get("is_rounded", False),
            )
            for item in raw.get("reactions") or ()
        ],
        raw_sha256=raw.get("raw_sha256"),
    )


def _json_line(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _json_document(payload: dict[str, Any]) -> str:
    """The exact text of ``manifest.json`` or ``capture.lock``.

    One function, so ``write_manifest`` can compare a payload with the file on disk
    and know that equal text means equal bytes (ADR-061).
    """
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def sort_posts(posts: Iterable[RawPost]) -> list[RawPost]:
    """One line per post, ordered by channel then message id, duplicates collapsed.

    ``(canonical_username, msg_id)`` identifies a post, and the same post is seen
    more than once for ordinary reasons: consecutive pages overlap, and an alias
    fetched beside its canonical name serves the very same messages. The two
    copies are not identical — views and reactions move between fetches — so
    "sort and write" would emit two lines for one post and make the byte
    comparison depend on the order they happened to arrive in.

    The later copy wins, because it is the fresher reading of the same post.
    """
    latest: dict[tuple[str, int], RawPost] = {}
    for post in posts:
        latest[(post.canonical_username, post.msg_id)] = post
    return [latest[key] for key in sorted(latest)]


def dump_posts_jsonl(posts: Iterable[RawPost]) -> bytes:
    """The exact bytes of a ``posts.jsonl``, for the same posts always the same."""
    lines = [_json_line(post_to_json(post)) for post in sort_posts(posts)]
    return "".join(f"{line}\n" for line in lines).encode("utf-8")


def write_posts_jsonl(path: Path, posts: Iterable[RawPost]) -> int:
    """Write ``posts.jsonl``. Returns the number of posts written."""
    payload = dump_posts_jsonl(posts)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return payload.count(b"\n")


def read_posts_jsonl(path: Path) -> tuple[RawPost, ...]:
    with path.open("r", encoding="utf-8") as handle:
        return tuple(post_from_json(json.loads(line)) for line in handle if line.strip())


# ------------------------------------------------------------------------- manifest


@dataclass(frozen=True, slots=True)
class PageRecord:
    """One fetched page, as the journal records it.

    ``oldest_post_at`` is what tells a later reader that a channel served less
    than the whole window without re-parsing 485 files; ``throttle_signal`` is
    what tells it the walk stopped rather than ran out. ``duration_ms`` is the
    response-time evidence a backfill would otherwise leave nowhere, since capture
    writes no ``fetch_log`` (ADR-053, ADR-057).
    """

    channel: str
    url: str
    cursor: int | None
    fetched_at: datetime
    status_code: int | None
    bytes: int
    sha256: str
    parser_version: int
    posts_parsed: int
    oldest_post_at: datetime | None = None
    newest_post_at: datetime | None = None
    throttle_signal: str | None = None
    #: What the slow-response detector measured this page against (ADR-057). Empty in
    #: snapshots captured before the field existed, and in replayed pages.
    duration_ms: int | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "url": self.url,
            "cursor": self.cursor,
            "fetched_at": to_iso(self.fetched_at),
            "status_code": self.status_code,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "parser_version": self.parser_version,
            "posts_parsed": self.posts_parsed,
            "oldest_post_at": None if self.oldest_post_at is None else to_iso(self.oldest_post_at),
            "newest_post_at": None if self.newest_post_at is None else to_iso(self.newest_post_at),
            "throttle_signal": self.throttle_signal,
            "duration_ms": self.duration_ms,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> PageRecord:
        oldest = raw.get("oldest_post_at")
        newest = raw.get("newest_post_at")
        return cls(
            channel=raw["channel"],
            url=raw["url"],
            cursor=raw["cursor"],
            fetched_at=from_iso(raw["fetched_at"]),
            status_code=raw["status_code"],
            bytes=raw["bytes"],
            sha256=raw["sha256"],
            parser_version=raw["parser_version"],
            posts_parsed=raw.get("posts_parsed", 0),
            oldest_post_at=None if oldest is None else from_iso(oldest),
            newest_post_at=None if newest is None else from_iso(newest),
            throttle_signal=raw.get("throttle_signal"),
            duration_ms=raw.get("duration_ms"),
        )


@dataclass(slots=True)
class Manifest:
    """Provenance for the run and the resume journal for its pages (ADR-054)."""

    window: Window
    channels: list[str]
    started_at: datetime
    adapter: str = ADAPTER_NAME
    rate_per_s: float = 0.0
    finished_at: datetime | None = None
    pages: list[PageRecord] = field(default_factory=list)
    stops: dict[str, str] = field(default_factory=dict)
    version: int = MANIFEST_VERSION

    def to_json(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "window": self.window.to_json(),
            "channels": list(self.channels),
            "started_at": to_iso(self.started_at),
            "finished_at": None if self.finished_at is None else to_iso(self.finished_at),
            "adapter": self.adapter,
            "rate_per_s": self.rate_per_s,
            "stops": dict(self.stops),
            "pages": [page.to_json() for page in self.pages],
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Manifest:
        finished_at = raw.get("finished_at")
        return cls(
            window=Window.from_json(raw["window"]),
            channels=list(raw.get("channels") or ()),
            started_at=from_iso(raw["started_at"]),
            adapter=raw.get("adapter", ADAPTER_NAME),
            rate_per_s=float(raw.get("rate_per_s", 0.0)),
            finished_at=None if finished_at is None else from_iso(finished_at),
            pages=[PageRecord.from_json(page) for page in raw.get("pages") or ()],
            stops=dict(raw.get("stops") or {}),
            version=int(raw.get("version", MANIFEST_VERSION)),
        )

    def recorded_cursors(self) -> set[tuple[str, int | None]]:
        """The ``(channel, cursor)`` pairs already fetched — what resume skips."""
        return {(page.channel, page.cursor) for page in self.pages}

    @property
    def complete(self) -> bool:
        """Every channel in this snapshot walked to the end of the window (ADR-061).

        Judged over ``channels``, never over one run's ``--channel`` list. Otherwise
        ``capture --channel exploitex`` would call a 14-channel snapshot complete
        after finishing one of them.

        Read from ``stops``, which is the one authority. ``finished_at`` used to be
        stamped on any run that returned, including one that broke out on an open
        breaker, so an old-code manifest can carry a stale value beside stops that
        say the work is unfinished.
        """
        return bool(self.channels) and all(
            self.stops.get(name, "") in StopReason.COMPLETE for name in self.channels
        )


# ------------------------------------------------------------------------- snapshot


@dataclass(frozen=True, slots=True)
class Snapshot:
    """The directory a snapshot lives in, and the paths inside it."""

    root: Path

    @classmethod
    def for_window(cls, window: Window, root: Path | None = None) -> Snapshot:
        return cls((root or CORPUS_ROOT) / window.id)

    @property
    def id(self) -> str:
        return self.root.name

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw"

    @property
    def posts_path(self) -> Path:
        return self.root / "posts.jsonl"

    @property
    def manifest_path(self) -> Path:
        return self.root / "manifest.json"

    def raw_path(self, channel: str, cursor: int | None) -> Path:
        """``raw/<channel>/<cursor>.html.gz``; the newest page has no cursor."""
        name = "latest" if cursor is None else str(cursor)
        return self.raw_dir / normalize_username(channel) / f"{name}.html.gz"

    def write_raw(self, channel: str, cursor: int | None, body: bytes) -> tuple[Path, str]:
        """Store the exact response body, gzipped. Returns the path and its sha256.

        ``mtime=0`` keeps the gzip header free of a timestamp, so re-compressing
        the same page gives the same file — otherwise every byte-level comparison
        would fail on the header alone.
        """
        path = self.raw_path(channel, cursor)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = gzip.compress(body, compresslevel=9, mtime=0)
        path.write_bytes(payload)
        return path, hashlib.sha256(payload).hexdigest()

    def read_manifest(self) -> Manifest | None:
        if not self.manifest_path.exists():
            return None
        raw: dict[str, Any] = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return Manifest.from_json(raw)

    def write_manifest(self, manifest: Manifest) -> bool:
        """Flush the journal through a temp file and an atomic rename (ADR-054).

        A process killed during this leaves the previous valid manifest. Written
        without one, it would leave a truncated file and the resume would have to
        decide what half a journal means.

        An identical payload is not written at all, and the return value says which
        happened — ``True`` when the file changed (ADR-061). ``manifest.json`` is
        committed, so a resume with one channel left must not rewrite it thirteen
        times to the same bytes. Returning a flag rather than leaving the caller to
        compare mtimes keeps that assertable in a test.
        """
        text = _json_document(manifest.to_json())
        if self.manifest_path.exists() and self.manifest_path.read_bytes() == text.encode("utf-8"):
            return False
        self._write_text_atomic(self.manifest_path, text)
        return True

    @property
    def lock_path(self) -> Path:
        """``capture.lock``: who is writing this snapshot right now (ADR-058)."""
        return self.root / "capture.lock"

    def read_lock(self) -> CaptureLock | None:
        """The current marker, or ``None`` when there is none to be read.

        A marker that cannot be parsed counts as absent. It names no owner, so it
        cannot be the reason to refuse a capture, and whatever left it that way is
        long gone.
        """
        if not self.lock_path.exists():
            return None
        try:
            raw = json.loads(self.lock_path.read_text(encoding="utf-8"))
            return CaptureLock.from_json(raw)
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def write_lock(self, lock: CaptureLock) -> None:
        # Unconditional, unlike ``write_manifest`` (ADR-061): this write *is* the
        # heartbeat, and one that skipped an identical payload would stop proving
        # liveness. The marker is git-ignored, so rewriting it costs no diff.
        self._write_text_atomic(self.lock_path, _json_document(lock.to_json()))

    def clear_lock(self) -> None:
        self.lock_path.unlink(missing_ok=True)

    def _write_text_atomic(self, path: Path, text: str) -> None:
        """Write text through a temp file plus ``os.replace``.

        Shared by the journal and the marker. Both are read by a process that may
        arrive halfway through a write, and neither has a use for half a file.
        """
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.root / f"{path.name}.tmp"
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)


# ----------------------------------------------------------------------- the marker


@dataclass(frozen=True, slots=True)
class CaptureLock:
    """Who is writing this snapshot right now (ADR-058).

    Identity is ``host`` plus ``pid`` plus ``started_at``. The last one matters: a
    process id is reused, and without it a new process could inherit a dead one's
    claim on the same machine.
    """

    host: str
    pid: int
    started_at: datetime
    heartbeat_at: datetime

    @classmethod
    def claim(cls, now: datetime) -> CaptureLock:
        return cls(host=socket.gethostname(), pid=os.getpid(), started_at=now, heartbeat_at=now)

    def beat(self, now: datetime) -> CaptureLock:
        return replace(self, heartbeat_at=now)

    def holds(self, marker: CaptureLock | None) -> bool:
        """Is ``marker`` still the claim this object made?"""
        if marker is None:
            return False
        return (marker.host, marker.pid, marker.started_at) == (
            self.host,
            self.pid,
            self.started_at,
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "pid": self.pid,
            "started_at": to_iso(self.started_at),
            "heartbeat_at": to_iso(self.heartbeat_at),
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> CaptureLock:
        return cls(
            host=str(raw["host"]),
            pid=int(raw["pid"]),
            started_at=from_iso(raw["started_at"]),
            heartbeat_at=from_iso(raw["heartbeat_at"]),
        )


class CaptureInProgress(RuntimeError):
    """Another capture owns this snapshot, or took it while we were working."""

    def __init__(self, snapshot_id: str, owner: CaptureLock | None, age_s: float | None) -> None:
        if owner is None:
            detail = "its capture.lock was removed by something else"
        else:
            seen = "never" if age_s is None else f"{age_s:.0f}s ago"
            detail = f"{owner.host} pid {owner.pid} holds it, heartbeat {seen}"
        super().__init__(f"{snapshot_id}: {detail}")
        self.snapshot_id = snapshot_id
        self.owner = owner
        self.age_s = age_s


# --------------------------------------------------------------------------- aliases


def alias_map(seeds: Sequence[SeedChannel]) -> dict[str, str]:
    """Every known username mapped to the canonical one it belongs to."""
    mapping: dict[str, str] = {}
    for seed in seeds:
        mapping[seed.username] = seed.username
        for alias in seed.aliases:
            mapping[alias] = seed.username
    return mapping


def resolve_usernames(names: Sequence[str] | None, seeds: Sequence[SeedChannel]) -> tuple[str, ...]:
    """Canonical usernames to capture, in order, with no channel listed twice.

    Aliases are collapsed *before* fetching, so ``zadrot`` and ``d_code`` are
    never captured beside ``remedia`` and ``kod_ru`` (ADR-022). The live sweep can
    resolve identity from the page it fetched; a capture that did the same would
    already have spent the requests and stored the duplicate pages.
    """
    if names is None:
        return tuple(seed.username for seed in seeds)
    mapping = alias_map(seeds)
    ordered: list[str] = []
    for name in names:
        normalized = normalize_username(name)
        canonical = mapping.get(normalized, normalized)
        if canonical not in ordered:
            ordered.append(canonical)
    return tuple(ordered)


# --------------------------------------------------------------------------- capture


class StopReason:
    """Why a channel's walk ended. Recorded per channel in the manifest."""

    WINDOW_EDGE = "window_edge"
    HISTORY_END = "history_end"
    REPEATED_CURSOR = "repeated_cursor"

    #: The walk reached the end of the window under its own steam. Anything else
    #: is a channel resume still has work to do on.
    COMPLETE = frozenset({WINDOW_EDGE, HISTORY_END})


@dataclass(slots=True)
class ChannelCapture:
    """What one channel's walk covered, and why it stopped.

    ``pages`` counts the whole chain, including pages an earlier run fetched and
    this one replayed from the archive. ``fetched`` counts the requests this run
    actually sent — on a resumed capture the two differ, and the second number is
    the one that costs anything.
    """

    username: str
    canonical: str | None = None
    pages: int = 0
    fetched: int = 0
    posts_seen: int = 0
    posts_in_window: int = 0
    bytes: int = 0
    stop: str = ""

    @property
    def complete(self) -> bool:
        return self.stop in StopReason.COMPLETE


@dataclass(slots=True)
class CaptureReport:
    snapshot_id: str
    window: Window
    started_at: datetime
    finished_at: datetime | None = None
    channels: list[ChannelCapture] = field(default_factory=list)
    posts_written: int = 0
    resumed: bool = False

    @property
    def pages(self) -> int:
        return sum(result.pages for result in self.channels)

    @property
    def fetched(self) -> int:
        return sum(result.fetched for result in self.channels)

    @property
    def bytes(self) -> int:
        return sum(result.bytes for result in self.channels)

    @property
    def incomplete(self) -> list[ChannelCapture]:
        return [result for result in self.channels if not result.complete]

    @property
    def complete(self) -> bool:
        return bool(self.channels) and not self.incomplete


class Capture:
    """Walks the window into a snapshot directory. Touches no database (ADR-053).

    One channel after another: a single global token bucket paces every request
    anyway, so interleaving them would buy nothing and make the journal harder to
    reason about.

    **Resume is a replay, not a bookmark** (ADR-054). Re-running on an existing
    snapshot id walks each channel from its newest page exactly as a first run
    does, except that a ``(channel, cursor)`` pair the manifest already records is
    answered from ``raw/`` instead of from the network. The walk then follows the
    same chain of cursors, ends in the same place, and rebuilds ``posts.jsonl``
    whole — a resumed snapshot is not a second-class one. Storing "where each
    channel got to" and restarting there would instead make the manifest carry a
    cursor that nothing has verified.
    """

    def __init__(
        self,
        adapter: TmeWebAdapter,
        snapshot: Snapshot,
        window: Window,
        *,
        rate_per_s: float = 0.0,
        seeds: Sequence[SeedChannel] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._adapter = adapter
        self._snapshot = snapshot
        self._window = window
        self._rate_per_s = rate_per_s
        self._seeds = tuple(load_seed_channels() if seeds is None else seeds)
        self._now = now
        self._lock: CaptureLock | None = None

    async def run(self, channels: Sequence[str] | None = None) -> CaptureReport:
        names = resolve_usernames(channels, self._seeds)
        # Claimed before the manifest is read, let alone written: everything below
        # this line assumes one writer (ADR-058).
        self._lock = self._claim()
        existing = self._existing_manifest()
        # Resume has a terminal case, and it writes nothing (ADR-061). The gate sits
        # above the channel-list extension and above the ``finished_at`` clear below,
        # because both of those are writes to a committed file on a run with no work.
        nothing_to_do = (
            existing is not None
            and existing.complete
            and all(name in existing.channels for name in names)
        )
        if existing is not None and nothing_to_do:
            report = self._report_from_journal(existing)
            self._snapshot.clear_lock()
            self._lock = None
            return report
        manifest = existing or Manifest(
            window=self._window,
            channels=[],
            started_at=self._now(),
            adapter=self._adapter.name,
            rate_per_s=self._rate_per_s,
        )
        for name in names:
            if name not in manifest.channels:
                manifest.channels.append(name)
        # A run in progress has no end. Clearing it means a crash leaves a
        # manifest that says so, instead of one that looks finished.
        #
        # Under ADR-061 this line only normalizes manifests written by the old code:
        # the field is already null on an incomplete snapshot, and a run that reaches
        # here has work to do, so it is no longer a write to a finished corpus.
        manifest.finished_at = None
        self._snapshot.write_manifest(manifest)

        recorded = {(page.channel, page.cursor): page for page in manifest.pages}
        report = CaptureReport(
            snapshot_id=self._snapshot.id,
            window=self._window,
            started_at=manifest.started_at,
            resumed=existing is not None,
        )

        for name in names:
            result = await self._walk(name, manifest, recorded)
            manifest.stops[name] = result.stop
            report.channels.append(result)
            self._snapshot.write_manifest(manifest)
            log.info(
                "corpus_channel_captured",
                channel=result.canonical or result.username,
                pages=result.pages,
                fetched=result.fetched,
                posts=result.posts_seen,
                stop=result.stop,
            )
            if result.stop.startswith(("circuit_open", "budget_exhausted")):
                # The breaker is per host and the budget is global, so every
                # remaining channel would fail the same way, one wasted request
                # each. Stopping here leaves a resumable manifest instead.
                break

        # Derived from the archive rather than from the walk, and by the same
        # function ``verify`` uses. Two consequences, both wanted: a run that
        # captured only some channels still writes a whole ``posts.jsonl``, and
        # what capture writes is by construction what verify expects.
        archived, problems = read_archive(self._snapshot, manifest, check_hashes=False)
        for problem in problems:
            log.warning("corpus_archive_problem", path=problem.path, reason=problem.reason)
        in_window = [post for post in archived if self._window.contains(post.published_at)]
        report.posts_written = write_posts_jsonl(self._snapshot.posts_path, in_window)
        per_channel: dict[str, int] = {}
        for post in in_window:
            per_channel[post.canonical_username] = per_channel.get(post.canonical_username, 0) + 1
        for result in report.channels:
            result.posts_in_window = per_channel.get(result.canonical or result.username, 0)

        # The two ``finished_at`` fields differ on purpose (ADR-061).
        # ``report.finished_at`` is this run's own end time, stamped unconditionally
        # because ``cli.py`` needs it for the elapsed line. ``manifest.finished_at``
        # is a claim about the corpus, so it is stamped only when every channel in
        # the journal reached the end of the window.
        report.finished_at = self._now()
        if manifest.complete:
            manifest.finished_at = report.finished_at
        self._snapshot.write_manifest(manifest)
        # Released on any controlled exit, including a stop on an open breaker or a
        # spent budget. A crash leaves the marker behind on purpose: that is the
        # case the heartbeat exists to resolve, and clearing it here in a `finally`
        # would throw away the only evidence a run ever started.
        self._snapshot.clear_lock()
        self._lock = None
        return report

    def _report_from_journal(self, manifest: Manifest) -> CaptureReport:
        """Describe a snapshot that is already finished, without touching it (ADR-061).

        Every number comes from what the snapshot holds rather than from a walk:
        pages, posts seen and bytes from the journal, post counts from the committed
        ``posts.jsonl``. So ``CaptureReport`` means "what the snapshot holds after
        this run" on both paths, and the person who typed the command still gets the
        per-channel lines.

        Nothing under ``raw/`` is replayed, ``posts.jsonl`` is not rebuilt, and
        ``manifest.json`` is not written.
        """
        posts = (
            read_posts_jsonl(self._snapshot.posts_path)
            if self._snapshot.posts_path.exists()
            else ()
        )
        per_channel: dict[str, int] = {}
        for post in posts:
            per_channel[post.canonical_username] = per_channel.get(post.canonical_username, 0) + 1

        report = CaptureReport(
            snapshot_id=self._snapshot.id,
            window=self._window,
            started_at=manifest.started_at,
            resumed=True,
            posts_written=len(posts),
        )
        for name in manifest.channels:
            pages = [page for page in manifest.pages if page.channel == name]
            report.channels.append(
                ChannelCapture(
                    username=name,
                    canonical=name,
                    pages=len(pages),
                    # Nothing was sent. That is the whole point of this path.
                    fetched=0,
                    posts_seen=sum(page.posts_parsed for page in pages),
                    posts_in_window=per_channel.get(name, 0),
                    bytes=sum(page.bytes for page in pages),
                    stop=manifest.stops.get(name, ""),
                )
            )
        report.finished_at = self._now()
        return report

    def _claim(self) -> CaptureLock:
        """Take the snapshot, or refuse to start (ADR-058)."""
        marker = self._snapshot.read_lock()
        now = self._now()
        if marker is not None:
            age_s = (now - marker.heartbeat_at).total_seconds()
            if age_s < STALE_LOCK_S:
                raise CaptureInProgress(self._snapshot.id, marker, age_s)
            log.warning(
                "corpus_lock_taken_over",
                snapshot=self._snapshot.id,
                host=marker.host,
                pid=marker.pid,
                silent_for_s=round(age_s, 1),
            )
        lock = CaptureLock.claim(now)
        self._snapshot.write_lock(lock)
        return lock

    def _heartbeat(self) -> None:
        """Refresh the marker, and stop if it is no longer ours.

        Checking ownership rather than mere presence is what bounds a wrongful
        takeover -- a suspended machine can make a live owner look stale -- to the
        cost of one page instead of the cost of the snapshot.
        """
        lock = self._lock
        if lock is None:  # pragma: no cover - run() claims before anything else
            return
        marker = self._snapshot.read_lock()
        if not lock.holds(marker):
            age_s = None if marker is None else (self._now() - marker.heartbeat_at).total_seconds()
            raise CaptureInProgress(self._snapshot.id, marker, age_s)
        self._lock = lock.beat(self._now())
        self._snapshot.write_lock(self._lock)

    def _existing_manifest(self) -> Manifest | None:
        manifest = self._snapshot.read_manifest()
        if manifest is not None and manifest.window != self._window:
            raise ValueError(
                f"{self._snapshot.id} already holds the window {manifest.window.id}, "
                f"not {self._window.id}"
            )
        return manifest

    async def _walk(
        self,
        username: str,
        manifest: Manifest,
        recorded: dict[tuple[str, int | None], PageRecord],
    ) -> ChannelCapture:
        """Page backwards through one channel, archiving every page as it goes."""
        result = ChannelCapture(username=username)
        cursor: int | None = None
        visited: set[int | None] = set()

        while True:
            if cursor in visited:
                # ADR-029's soft-block shape: the cursor moves, the page does not.
                result.stop = StopReason.REPEATED_CURSOR
                return result
            visited.add(cursor)

            replayed = self._replay(username, cursor, recorded)
            live = replayed is None
            if replayed is not None:
                page, record = replayed
            else:
                try:
                    fetched = await self._adapter.fetch(username, cursor)
                except CircuitOpen as exc:
                    result.stop = f"circuit_open:{exc.retry_after_s:.0f}s"
                    return result
                except BudgetExhausted as exc:
                    result.stop = f"budget_exhausted:{exc.spent}"
                    return result
                except FetchFailed as exc:
                    result.stop = f"fetch_failed:{exc.outcome.error}"
                    return result
                page = fetched.page
                record = self._archive(page, cursor, fetched.body)
                self._journal(manifest, recorded, record)
                # Flushed before the next request goes out, so the journal never
                # claims fewer pages than the archive holds (ADR-054).
                self._snapshot.write_manifest(manifest)
                result.fetched += 1

            # Once per page, replayed or fetched: a replay-only resume does no
            # network work at all, and would otherwise look exactly like a dead
            # process to whoever arrives next.
            self._heartbeat()

            result.canonical = record.channel
            result.pages += 1
            result.bytes += record.bytes
            result.posts_seen += len(page.posts)

            if live and record.throttle_signal:
                # Only a fetch can be throttled. A replayed page carries the
                # signal of the run that fetched it, and stopping on that would
                # pin the channel to the page where the breaker once tripped —
                # it could never be resumed past it. The page itself parsed fine;
                # a page that did not has no cursor to follow and stops below.
                result.stop = f"throttled:{record.throttle_signal}"
                return result
            published = [post.published_at for post in page.posts]
            if published and max(published) < self._window.start_at:
                # The whole page is older than the window. Everything further
                # back is older still.
                result.stop = StopReason.WINDOW_EDGE
                return result
            if page.next_before is None:
                result.stop = StopReason.HISTORY_END
                return result
            cursor = page.next_before

    def _journal(
        self,
        manifest: Manifest,
        recorded: dict[tuple[str, int | None], PageRecord],
        record: PageRecord,
    ) -> None:
        """Record the page, replacing any earlier entry for the same cursor.

        Appending blindly would double-count a page fetched twice — which happens
        when a resume cannot replay it, because its archived file is gone, or
        because ``t.me/s`` served a canonical name the seed list does not map to
        the requested one (ADR-022). Replacing in place also keeps the journal in
        walk order, and that order decides which copy of a twice-seen post wins.
        """
        key = (record.channel, record.cursor)
        previous = recorded.get(key)
        recorded[key] = record
        if previous is not None:
            for index, entry in enumerate(manifest.pages):
                if entry is previous:
                    manifest.pages[index] = record
                    return
        manifest.pages.append(record)

    def _archive(self, page: ChannelPage, cursor: int | None, body: bytes) -> PageRecord:
        """Store the page bytes and describe them for the journal."""
        channel = page.canonical_username
        _, digest = self._snapshot.write_raw(channel, cursor, body)
        published = [post.published_at for post in page.posts]
        return PageRecord(
            channel=channel,
            url=page.outcome.url,
            cursor=cursor,
            fetched_at=page.fetched_at,
            status_code=page.outcome.status_code,
            bytes=len(body),
            sha256=digest,
            parser_version=PARSER_VERSION,
            posts_parsed=len(page.posts),
            oldest_post_at=min(published, default=None),
            newest_post_at=max(published, default=None),
            throttle_signal=page.outcome.throttle_signal,
            duration_ms=page.outcome.duration_ms,
        )

    def _replay(
        self,
        username: str,
        cursor: int | None,
        recorded: dict[tuple[str, int | None], PageRecord],
    ) -> tuple[ChannelPage, PageRecord] | None:
        """Answer this cursor from ``raw/``, or ``None`` if it has to be fetched.

        Only a page that came back 200 is replayable. A recorded 403, 429 or 500
        is a cursor that was never successfully read, so it is asked for again —
        otherwise one bad response would freeze that channel for good.

        A journal entry whose file is gone is likewise re-fetched: the archive is
        git-ignored (ADR-052), so it can be absent or partial, and failing the
        whole run over it would be the wrong answer. The entry stays in the
        journal and in ``recorded``, so the fetch replaces it in place rather
        than appending a second one. If the run stops before that, verify should
        say the file is missing rather than pretend the page was never captured.
        """
        record = recorded.get((username, cursor))
        if record is None or record.status_code != 200:
            return None
        path = self._snapshot.raw_path(record.channel, record.cursor)
        if not path.exists():
            return None
        page = parse_channel_page(
            gzip.decompress(path.read_bytes()).decode("utf-8"),
            requested_username=username,
            url=record.url,
            fetched_at=record.fetched_at,
            status_code=record.status_code,
            size_bytes=record.bytes,
        )
        return page, record


# --------------------------------------------------------------------- the archive


@dataclass(frozen=True, slots=True)
class ArchiveProblem:
    """One stored page that cannot be trusted, and why."""

    path: str
    reason: str

    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


def read_archive(
    snapshot: Snapshot, manifest: Manifest, *, check_hashes: bool = True
) -> tuple[list[RawPost], list[ArchiveProblem]]:
    """Re-parse every page the manifest records, in the order it records them.

    This is the one derivation from ``raw/`` to posts. ``capture`` runs it to write
    ``posts.jsonl`` and ``verify`` runs it to check that file, so the two cannot
    drift apart — which is the whole claim the frozen corpus rests on.

    Order matters: :func:`sort_posts` keeps the last copy of a post seen twice, so
    reading the journal in a different order could pick a different copy.
    """
    posts: list[RawPost] = []
    problems: list[ArchiveProblem] = []
    for record in manifest.pages:
        path = snapshot.raw_path(record.channel, record.cursor)
        name = f"raw/{normalize_username(record.channel)}/{path.name}"
        if not path.exists():
            problems.append(ArchiveProblem(name, "missing"))
            continue
        payload = path.read_bytes()
        if check_hashes and hashlib.sha256(payload).hexdigest() != record.sha256:
            problems.append(ArchiveProblem(name, "sha256 does not match the manifest"))
            continue
        if record.status_code != 200:
            continue  # an error body is not a channel page and holds no posts
        try:
            page = parse_channel_page(
                gzip.decompress(payload).decode("utf-8"),
                requested_username=record.channel,
                url=record.url,
                fetched_at=record.fetched_at,
                status_code=record.status_code,
                size_bytes=record.bytes,
            )
        except (OSError, EOFError, zlib.error, UnicodeDecodeError, ParseError) as exc:
            problems.append(ArchiveProblem(name, f"{type(exc).__name__}: {exc}"))
            continue
        posts.extend(page.posts)
    problems.extend(_orphans(snapshot, manifest))
    return posts, problems


def _orphans(snapshot: Snapshot, manifest: Manifest) -> list[ArchiveProblem]:
    """Stored pages the journal does not name (ADR-058).

    The derivation above walks ``manifest.pages``, never the directory, so a page
    on disk without a record contributes nothing and is invisible to every other
    check. That is the quiet half of two captures racing: the loser's pages are
    still archived, and only their journal entries were overwritten away.
    """
    recorded = {
        (normalize_username(record.channel), snapshot.raw_path(record.channel, record.cursor).name)
        for record in manifest.pages
    }
    return [
        ArchiveProblem(f"raw/{path.parent.name}/{path.name}", "not in the manifest")
        for path in sorted(snapshot.raw_dir.rglob("*.html.gz"))
        if (path.parent.name, path.name) not in recorded
    ]


@dataclass(slots=True)
class VerifyReport:
    snapshot_id: str
    pages: int = 0
    posts: int = 0
    problems: list[ArchiveProblem] = field(default_factory=list)
    posts_jsonl_matches: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems and self.posts_jsonl_matches


def verify_snapshot(snapshot: Snapshot) -> VerifyReport:
    """Re-derive the snapshot from its stored bytes and compare, byte for byte.

    Two independent checks, because they fail differently. Each raw file is
    hashed against the manifest, which catches a damaged or truncated archive.
    Then the whole archive is re-parsed, window-filtered and serialized, and the
    result is compared to the committed ``posts.jsonl`` — which catches an edited
    corpus and a parser that no longer produces what it produced.

    Needs ``raw/``, which is git-ignored (ADR-052), so it runs where the capture
    ran and not from a fresh clone.
    """
    manifest = snapshot.read_manifest()
    if manifest is None:
        raise FileNotFoundError(f"{snapshot.manifest_path} does not exist")

    posts, problems = read_archive(snapshot, manifest, check_hashes=True)
    in_window = [post for post in posts if manifest.window.contains(post.published_at)]
    expected = dump_posts_jsonl(in_window)

    report = VerifyReport(
        snapshot_id=snapshot.id,
        pages=len(manifest.pages),
        posts=expected.count(b"\n"),
        problems=problems,
    )
    if not snapshot.posts_path.exists():
        report.problems.append(ArchiveProblem("posts.jsonl", "missing"))
        return report
    report.posts_jsonl_matches = snapshot.posts_path.read_bytes() == expected
    return report


# ------------------------------------------------------------------------ the loader


@dataclass(slots=True)
class LoadReport:
    snapshot_id: str
    channels: int = 0
    posts: int = 0
    inserted: int = 0
    updated: int = 0
    #: Aliases the snapshot's channels hold after the load, and how many of them this
    #: load created. Both, so a second load and a load that matched nothing differ
    #: (ADR-093).
    aliases: int = 0
    aliases_created: int = 0
    #: The ``post_metrics`` rows this load really inserted, and the posts that got none
    #: because no page record of the manifest holds them (ADR-155).
    samples: int = 0
    no_capture_time: int = 0


class SeedFileUnreadable(RuntimeError):
    """``configs/channels.yaml`` is missing or does not parse, so no alias is known."""


def _seeds_for_load() -> tuple[SeedChannel, ...]:
    """The committed seed list, or one error type for every way it can be unreadable."""
    try:
        return load_seed_channels()
    except (OSError, yaml.YAMLError, KeyError, TypeError, AttributeError, ValueError) as exc:
        raise SeedFileUnreadable(
            f"cannot read {CHANNELS_CONFIG}: {type(exc).__name__}: {exc}"
        ) from exc


def _synthetic_page(channel: str, fetched_at: datetime) -> ChannelPage:
    """The minimum ``resolve_channel`` needs to apply its identity rules.

    A snapshot records posts, not channel metadata, so title and subscriber count
    are left unset — ``resolve_channel`` only overwrites them when a page carries
    them, and the next live sweep does. The username is already canonical here,
    because capture resolved aliases before fetching.
    """
    return ChannelPage(
        canonical_username=channel,
        requested_username=channel,
        fetched_at=fetched_at,
        posts=(),
        outcome=FetchOutcome(
            url=f"snapshot://{channel}",
            status_code=None,
            bytes=0,
            duration_ms=0,
            posts_parsed=0,
        ),
    )


def capture_time(records: Iterable[PageRecord], post: RawPost) -> datetime | None:
    """When the page that showed this post was fetched, by the manifest (ADR-155).

    ``posts.jsonl`` does not say when a post was fetched. The page records do: the post
    takes the ``fetched_at`` of the record of its channel whose time range holds its
    ``published_at``, both ends counted. When several match, the latest wins, as the
    later copy of a post wins in :func:`sort_posts`. ``None`` when none matches: such a
    post gets no sample, because any other time would be an invented one.
    """
    published_at = _as_utc(post.published_at)
    matching = [
        record.fetched_at
        for record in records
        if record.channel == post.canonical_username
        and record.oldest_post_at is not None
        and record.newest_post_at is not None
        and record.oldest_post_at <= published_at <= record.newest_post_at
    ]
    return max(matching, default=None)


async def load_snapshot(
    session: AsyncSession,
    snapshot: Snapshot,
    *,
    now: datetime | None = None,
    seeds: Sequence[SeedChannel] | None = None,
    valence: Mapping[str, float] | None = None,
) -> LoadReport:
    """Insert a snapshot's ``posts.jsonl`` through the live sweep's writer.

    ``upsert_posts`` is reused rather than reimplemented, so ``content_sha256``,
    ``is_ad`` and ``erid`` are computed by the same code a sweep uses (ADR-053). A
    second writer would be a second set of answers about the same bytes, and the
    two would have to agree forever.

    Two passes (ADR-093). Every channel found in ``posts.jsonl`` is resolved and its
    posts upserted; only then are the aliases the seeds list under those canonical
    usernames filed, so the result does not depend on the order channels are walked in.
    Aliases are all the seeds supply: no title, no subscriber count, no channel the
    snapshot lacks. A clash raises ``AliasClash`` and an unreadable seed file raises
    ``SeedFileUnreadable``; the caller owns the transaction and must write nothing then.

    Each channel's posts also get their ``post_metrics`` samples, through the writer a
    sweep uses (ADR-155). The capture time of a post comes from the manifest, see
    :func:`capture_time`, so it never depends on when the load runs and a second load
    writes no new row. The valence table is read here, before the first write, when the
    caller gives none; a bad one raises ``ValenceTableInvalid``.

    No network, so it runs in seconds and as often as the database is emptied.
    """
    table = load_reaction_valence() if valence is None else valence
    seeded = _seeds_for_load() if seeds is None else tuple(seeds)
    posts = read_posts_jsonl(snapshot.posts_path)
    by_channel: dict[str, list[RawPost]] = {}
    for post in posts:
        by_channel.setdefault(post.canonical_username, []).append(post)
    manifest = snapshot.read_manifest()
    records: dict[str, list[PageRecord]] = {}
    for record in () if manifest is None else manifest.pages:
        records.setdefault(record.channel, []).append(record)

    moment = now or datetime.now(UTC)
    report = LoadReport(snapshot_id=snapshot.id, channels=len(by_channel), posts=len(posts))
    resolved: dict[str, Channel] = {}
    for name in sorted(by_channel):
        channel = await resolve_channel(session, _synthetic_page(name, moment))
        resolved[name] = channel
        stored = await upsert_posts(session, channel, by_channel[name], now=moment)
        report.inserted += stored.inserted
        report.updated += stored.updated

        # One call per capture time: the posts of one page share theirs.
        captured: dict[datetime, list[RawPost]] = {}
        for post in by_channel[name]:
            captured_at = capture_time(records.get(name, ()), post)
            if captured_at is None:
                report.no_capture_time += 1
            else:
                captured.setdefault(captured_at, []).append(post)
        for captured_at in sorted(captured):
            report.samples += await write_samples(
                session, channel.id, captured[captured_at], captured_at=captured_at, valence=table
            )

    for seed in seeded:
        owner = resolved.get(seed.username)
        if owner is None:
            continue
        for alias in seed.aliases:
            if await file_alias(session, owner, alias):
                report.aliases_created += 1
    if resolved:
        report.aliases = (
            await session.execute(
                select(func.count())
                .select_from(ChannelAlias)
                .where(ChannelAlias.channel_id.in_({channel.id for channel in resolved.values()}))
            )
        ).scalar_one()
    return report
