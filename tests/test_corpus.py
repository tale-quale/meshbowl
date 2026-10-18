"""Snapshot files and the capture walk (phase 2, ADR-052 to ADR-055).

Two kinds of test live here and they need different inputs.

The serialization tests run over the 16 real fixtures: determinism only means
something against posts carrying Cyrillic text, emoji reaction keys, rounded view
counts and nested media — the things that actually make bytes drift.

The walk tests run over a synthetic channel whose post dates are chosen around a
known window, because no fixture can express "five pages, the fourth straddling
the boundary". The transport is a ``MockTransport`` under the *real* adapter, so
the token bucket, the circuit breaker and the repeated-page detector are the real
ones; only the clock and the network are fake.

No test here opens a database session. That is the ADR-053 property under test as
much as it is a convenience: capture writes files and nothing else.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.cli import capture_window, cmd_corpus_load, main, prepare_schema
from meshbowl.db.base import Base
from meshbowl.db.models import Channel, ChannelAlias, Post, PostMetric
from meshbowl.pipeline.canon import load_vocabulary, posts_in_scope
from meshbowl.pipeline.canonicalizer import build_prompt
from meshbowl.pipeline.collector import (
    AliasClash,
    SeedChannel,
    content_sha256,
    find_erid,
    seed_channels,
)
from meshbowl.pipeline.corpus import (
    CORPUS_ROOT,
    STALE_LOCK_S,
    Capture,
    CaptureInProgress,
    CaptureLock,
    Manifest,
    PageRecord,
    SeedFileUnreadable,
    Snapshot,
    StopReason,
    Window,
    dump_posts_jsonl,
    load_snapshot,
    post_from_json,
    post_to_json,
    read_posts_jsonl,
    resolve_usernames,
    sort_posts,
    verify_snapshot,
    write_posts_jsonl,
)
from meshbowl.pipeline.facets import Vocabulary, seed_facets
from meshbowl.pipeline.metrics import ValenceTableInvalid
from meshbowl.sources.base import RawPost
from meshbowl.sources.throttle import (
    CircuitBreaker,
    MemoryBreakerStore,
    ScrapeLimits,
    ThrottleSignal,
    TokenBucket,
)
from meshbowl.sources.tme_web import (
    ADAPTER_NAME,
    PARSER_VERSION,
    TmeWebAdapter,
    make_client,
    parse_channel_page,
)
from tests.conftest import TME_FIXTURES, load_fixture

NOW = datetime(2026, 9, 28, 6, 0, tzinfo=UTC)
WINDOW = Window(date(2026, 9, 14), date(2026, 9, 27))


def fixture_posts(username: str) -> tuple[RawPost, ...]:
    return parse_channel_page(
        load_fixture(username),
        requested_username=username,
        url=f"https://t.me/s/{username}",
        fetched_at=NOW,
    ).posts


def all_fixture_posts() -> list[RawPost]:
    return [post for username in TME_FIXTURES for post in fixture_posts(username)]


# ------------------------------------------------------------------------- the window


def test_trailing_window_is_the_fourteen_complete_days_before_today() -> None:
    """Today is excluded: a partial day would move with the hour of the run."""
    window = Window.trailing(date(2026, 9, 28))
    assert (window.start, window.end) == (date(2026, 9, 14), date(2026, 9, 27))
    assert window.id == "2026-09-14_2026-09-27"


def test_window_bounds_are_inclusive_days_and_an_exclusive_upper_instant() -> None:
    assert WINDOW.start_at == datetime(2026, 9, 14, 0, 0, tzinfo=UTC)
    assert WINDOW.end_at == datetime(2026, 9, 28, 0, 0, tzinfo=UTC)
    assert WINDOW.contains(datetime(2026, 9, 14, 0, 0, tzinfo=UTC))
    assert WINDOW.contains(datetime(2026, 9, 27, 23, 59, 59, tzinfo=UTC))
    assert not WINDOW.contains(datetime(2026, 9, 13, 23, 59, 59, tzinfo=UTC))
    assert not WINDOW.contains(datetime(2026, 9, 28, 0, 0, tzinfo=UTC))


def test_window_rejects_a_range_that_ends_before_it_starts() -> None:
    with pytest.raises(ValueError, match="ends before it starts"):
        Window(date(2026, 9, 27), date(2026, 9, 14))


# --------------------------------------------------------------------- posts.jsonl


def test_serializing_the_same_posts_twice_gives_identical_bytes() -> None:
    """The phase-2 acceptance test in miniature: replay has to be byte-stable."""
    posts = all_fixture_posts()
    assert dump_posts_jsonl(posts) == dump_posts_jsonl(posts)


def test_serialization_does_not_depend_on_the_order_posts_arrive_in() -> None:
    posts = fixture_posts("exploitex")
    assert dump_posts_jsonl(posts) == dump_posts_jsonl(reversed(posts))


def test_the_same_post_seen_twice_is_written_once() -> None:
    """``zadrot`` and ``remedia`` are one channel, so the fixtures hold the same
    posts twice with different view counts (ADR-022). Pages also overlap. Two
    lines for one post would make the corpus disagree with itself."""
    duplicated = [*fixture_posts("remedia"), *fixture_posts("zadrot")]
    keys = {(post.canonical_username, post.msg_id) for post in duplicated}
    assert len(keys) < len(duplicated)

    lines = dump_posts_jsonl(duplicated).decode("utf-8").splitlines()
    assert len(lines) == len(keys)

    # The later reading wins: it is the fresher view of the same post.
    fresh = {(post.canonical_username, post.msg_id): post for post in duplicated}
    for line in lines:
        payload = json.loads(line)
        assert payload == post_to_json(fresh[(payload["canonical_username"], payload["msg_id"])])


def test_posts_are_sorted_by_channel_then_message_id() -> None:
    lines = dump_posts_jsonl(all_fixture_posts()).decode("utf-8").splitlines()
    keys = [(json.loads(line)["canonical_username"], json.loads(line)["msg_id"]) for line in lines]
    assert keys == sorted(keys)


def test_every_line_uses_the_pinned_json_dialect() -> None:
    """Sorted keys, no separator whitespace, and Cyrillic left unescaped."""
    lines = dump_posts_jsonl(fixture_posts("exploitex")).decode("utf-8").splitlines()
    for line in lines:
        payload = json.loads(line)
        assert line == json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
    assert any("\\u" not in line for line in lines)


def test_timestamps_are_iso_8601_utc() -> None:
    line = json.loads(dump_posts_jsonl(fixture_posts("yandex")).decode("utf-8").splitlines()[0])
    assert line["published_at"].endswith("Z")
    assert datetime.fromisoformat(line["published_at"]).tzinfo is not None


def test_round_trip_preserves_every_field_of_every_fixture_post(tmp_path: Path) -> None:
    posts = all_fixture_posts()
    path = tmp_path / "posts.jsonl"
    written = write_posts_jsonl(path, posts)

    expected = sort_posts(posts)
    assert written == len(expected)
    assert list(read_posts_jsonl(path)) == expected


def test_views_and_reactions_survive_the_round_trip() -> None:
    """ADR-055: the ``posts`` table has no column for these, so only the snapshot
    keeps them, and phase 5's ranking needs them."""
    posts = all_fixture_posts()
    with_views = [post for post in posts if post.views is not None]
    with_reactions = [post for post in posts if post.reactions]
    assert with_views and with_reactions

    for post in with_views:
        twin = post_from_json(post_to_json(post))
        assert (twin.views, twin.views_is_rounded) == (post.views, post.views_is_rounded)
    for post in with_reactions:
        assert post_from_json(post_to_json(post)).reactions == post.reactions


# ------------------------------------------------------------------------- manifest


def test_manifest_survives_a_write_and_a_read(tmp_path: Path) -> None:
    snapshot = Snapshot(tmp_path / WINDOW.id)
    manifest = Manifest(
        window=WINDOW, channels=["alpha"], started_at=NOW, rate_per_s=0.2, finished_at=NOW
    )
    snapshot.write_manifest(manifest)
    restored = snapshot.read_manifest()

    assert restored is not None
    assert restored.to_json() == manifest.to_json()


def test_writing_the_manifest_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    snapshot = Snapshot(tmp_path / WINDOW.id)
    snapshot.write_manifest(Manifest(window=WINDOW, channels=[], started_at=NOW))
    assert [p.name for p in snapshot.root.iterdir()] == ["manifest.json"]


# -------------------------------------------------------------------------- aliases


def test_an_alias_resolves_to_its_canonical_username() -> None:
    seeds = (
        SeedChannel(username="remedia", aliases=("zadrot",)),
        SeedChannel(username="kod_ru", aliases=("d_code",)),
    )
    assert resolve_usernames(["zadrot", "d_code"], seeds) == ("remedia", "kod_ru")


def test_a_channel_named_twice_is_captured_once() -> None:
    seeds = (SeedChannel(username="remedia", aliases=("zadrot",)),)
    assert resolve_usernames(["remedia", "ZADROT", "@zadrot"], seeds) == ("remedia",)


def test_no_channel_argument_means_every_seed_channel() -> None:
    seeds = (SeedChannel(username="alpha"), SeedChannel(username="beta"))
    assert resolve_usernames(None, seeds) == ("alpha", "beta")


# ---------------------------------------------------------------------- fake source


def render_page(username: str, posts: list[tuple[int, datetime]]) -> str:
    widgets = "".join(
        f'<div class="tgme_widget_message" data-post="{username}/{msg_id}">'
        f'<div class="tgme_widget_message_text js-message_text">post {msg_id}</div>'
        f'<a class="tgme_widget_message_date" href="https://t.me/{username}/{msg_id}">'
        f'<time datetime="{published.isoformat()}"></time></a>'
        f"</div>"
        for msg_id, published in posts
    )
    return f'<html><body><main class="tgme_channel_history">{widgets}</main></body></html>'


class FakeSource:
    """Serves a synthetic channel history, paging backwards like ``t.me/s``."""

    def __init__(self, page_size: int = 5) -> None:
        self.page_size = page_size
        self.channels: dict[str, list[tuple[int, datetime]]] = {}
        self.requests: list[str] = []
        self.before_request: Callable[[], None] | None = None

    def add(self, username: str, posts: list[tuple[int, datetime]]) -> None:
        self.channels[username] = sorted(posts)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.before_request is not None:
            self.before_request()
        self.requests.append(str(request.url))
        username = request.url.path.removeprefix("/s/")
        raw_before = request.url.params.get("before")
        history = self.channels[username]
        if raw_before is not None:
            history = [post for post in history if post[0] < int(raw_before)]
        page = history[-self.page_size :]
        return httpx.Response(
            200,
            text=render_page(username, page),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    @property
    def cursors(self) -> list[str | None]:
        return [httpx.URL(url).params.get("before") for url in self.requests]


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeMonotonic:
    """A stopwatch that ticks a fixed step per reading.

    Every fetch reads it exactly twice, so each one measures the same duration. Real
    ``perf_counter`` would put genuine microseconds into ``manifest.json``, and two
    captures of the same pages would then produce different journals -- which is the
    one thing the resume test exists to rule out.
    """

    step_s = 0.02

    def __init__(self) -> None:
        self.readings = 0

    def __call__(self) -> float:
        self.readings += 1
        return self.readings * self.step_s


#: What :class:`FakeMonotonic` makes every fetch measure.
FAKE_DURATION_MS = round(FakeMonotonic.step_s * 1000)


def adapter_over(handler: Callable[[httpx.Request], httpx.Response]) -> TmeWebAdapter:
    clock = FakeClock()
    limits = ScrapeLimits()
    return TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(handler)),
        limits=limits,
        bucket=TokenBucket(limits.backfill_per_s, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(
            MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW
        ),
        now=lambda: NOW,
        monotonic=FakeMonotonic(),
    )


def capture_over(source: FakeSource, root: Path) -> tuple[Capture, Snapshot, TmeWebAdapter]:
    snapshot = Snapshot(root / WINDOW.id)
    adapter = adapter_over(source)
    capture = Capture(adapter, snapshot, WINDOW, rate_per_s=0.2, seeds=(), now=lambda: NOW)
    return capture, snapshot, adapter


def page_record(*, cursor: int | None, channel: str = "alpha") -> PageRecord:
    query = "" if cursor is None else f"?before={cursor}"
    return PageRecord(
        channel=channel,
        url=f"https://t.me/s/{channel}{query}",
        cursor=cursor,
        fetched_at=NOW,
        status_code=200,
        bytes=10,
        sha256="0" * 64,
        parser_version=1,
        posts_parsed=5,
    )


#: One post a day from 2026-09-05 to 2026-09-29, message ids rising with time.
#: Ids 109 to 122 fall inside ``WINDOW``; 100-108 precede it and 123-124 follow it.
DAILY = [
    (100 + offset, datetime(2026, 9, 5, 12, 0, tzinfo=UTC) + timedelta(days=offset))
    for offset in range(25)
]
IN_WINDOW_IDS = list(range(109, 123))


# -------------------------------------------------------------------------- capture


async def test_capture_walks_back_to_the_window_edge_and_stops(tmp_path: Path) -> None:
    """Five pages of five: the last one is entirely older than the window start.

    The fourth page straddles the boundary, so the walk may not stop on it — the
    rule is "the page's *newest* post is older than the window start".
    """
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert source.cursors == [None, "120", "115", "110", "105"]
    assert report.channels[0].stop == StopReason.WINDOW_EDGE
    assert report.channels[0].pages == 5
    assert report.incomplete == []


async def test_only_in_window_posts_reach_posts_jsonl(tmp_path: Path) -> None:
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    stored = read_posts_jsonl(snapshot.posts_path)
    assert [post.msg_id for post in stored] == IN_WINDOW_IDS
    assert report.posts_written == len(IN_WINDOW_IDS)
    assert report.channels[0].posts_in_window == len(IN_WINDOW_IDS)
    # 25 posts were seen across the five pages; only 14 are inside the window.
    assert report.channels[0].posts_seen == 25


async def test_the_straddling_page_is_archived_whole(tmp_path: Path) -> None:
    """ADR-055: ``raw/`` records what was fetched, the filter lives downstream."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    straddling = snapshot.raw_path("alpha", 110)  # posts 105-109, only 109 in window
    page = parse_channel_page(
        gzip.decompress(straddling.read_bytes()).decode("utf-8"),
        requested_username="alpha",
        url="https://t.me/s/alpha?before=110",
        fetched_at=NOW,
    )
    assert [post.msg_id for post in page.posts] == [105, 106, 107, 108, 109]


async def test_manifest_sha256_matches_the_files_on_disk(tmp_path: Path) -> None:
    """The phase-2 "done when" for this outcome, and what makes ADR-052 workable:
    ``raw/`` never travels through git, so the manifest is how a local copy is
    checked against the committed ``posts.jsonl``."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    source.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert len(manifest.pages) == 10
    for record in manifest.pages:
        path = snapshot.raw_path(record.channel, record.cursor)
        payload = path.read_bytes()
        assert hashlib.sha256(payload).hexdigest() == record.sha256
        assert len(gzip.decompress(payload)) == record.bytes

    stored = sorted(p for p in snapshot.raw_dir.rglob("*.html.gz"))
    assert len(stored) == len(manifest.pages)


async def test_the_manifest_records_a_page_before_the_next_request_goes_out(
    tmp_path: Path,
) -> None:
    """ADR-054: the manifest is the journal, not a summary written at the end."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)

    seen: list[int] = []

    def check() -> None:
        manifest = snapshot.read_manifest()
        seen.append(0 if manifest is None else len(manifest.pages))

    source.before_request = check
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    # Before request n the journal already holds the n-1 pages fetched so far.
    assert seen == [0, 1, 2, 3, 4]


async def test_capture_records_the_window_and_the_rate_it_used(tmp_path: Path) -> None:
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.window.to_json() == {"from": "2026-09-14", "to": "2026-09-27"}
    assert manifest.channels == ["alpha"]
    assert (manifest.adapter, manifest.rate_per_s) == ("tme_web", 0.2)
    assert manifest.started_at == NOW and manifest.finished_at == NOW
    assert manifest.stops == {"alpha": StopReason.WINDOW_EDGE}


async def test_every_captured_page_records_how_long_it_took(tmp_path: Path) -> None:
    """ADR-057. Capture writes no ``fetch_log``, so without this a backfill leaves
    its response times nowhere -- which is why no threshold could be argued from the
    run that caused the decision."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.pages
    assert [page.duration_ms for page in manifest.pages] == [FAKE_DURATION_MS] * len(manifest.pages)


def test_a_manifest_written_before_durations_existed_still_loads(tmp_path: Path) -> None:
    """The committed 2026-09-14_2026-09-27 snapshot has no ``duration_ms`` anywhere,
    and must keep loading and verifying without one."""
    snapshot = Snapshot(tmp_path / WINDOW.id)
    manifest = Manifest(window=WINDOW, channels=["alpha"], started_at=NOW)
    manifest.pages.append(page_record(cursor=None))
    snapshot.write_manifest(manifest)

    raw = json.loads(snapshot.manifest_path.read_text(encoding="utf-8"))
    del raw["pages"][0]["duration_ms"]
    snapshot.manifest_path.write_text(json.dumps(raw), encoding="utf-8")

    restored = snapshot.read_manifest()
    assert restored is not None
    assert restored.pages[0].duration_ms is None


async def test_capture_writes_only_snapshot_files(tmp_path: Path) -> None:
    """ADR-053: no database row, not even ``fetch_log``. Files are the whole output."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    produced = sorted(str(p.relative_to(tmp_path)).replace("\\", "/") for p in tmp_path.rglob("*"))
    assert produced == [
        WINDOW.id,
        f"{WINDOW.id}/manifest.json",
        f"{WINDOW.id}/posts.jsonl",
        f"{WINDOW.id}/raw",
        f"{WINDOW.id}/raw/alpha",
        f"{WINDOW.id}/raw/alpha/105.html.gz",
        f"{WINDOW.id}/raw/alpha/110.html.gz",
        f"{WINDOW.id}/raw/alpha/115.html.gz",
        f"{WINDOW.id}/raw/alpha/120.html.gz",
        f"{WINDOW.id}/raw/alpha/latest.html.gz",
    ]


async def test_an_alias_is_never_fetched_beside_its_canonical_name(tmp_path: Path) -> None:
    source = FakeSource(page_size=5)
    source.add("remedia", DAILY)
    snapshot = Snapshot(tmp_path / WINDOW.id)
    adapter = adapter_over(source)
    capture = Capture(
        adapter,
        snapshot,
        WINDOW,
        seeds=(SeedChannel(username="remedia", aliases=("zadrot",)),),
        now=lambda: NOW,
    )
    try:
        await capture.run(["zadrot", "remedia"])
    finally:
        await adapter.aclose()

    assert all("/s/remedia" in url for url in source.requests)
    assert not (snapshot.raw_dir / "zadrot").exists()
    assert sorted(p.name for p in (snapshot.raw_dir / "remedia").iterdir()) == [
        "105.html.gz",
        "110.html.gz",
        "115.html.gz",
        "120.html.gz",
        "latest.html.gz",
    ]


async def test_capture_stops_a_channel_when_the_source_repeats_a_page(
    tmp_path: Path,
) -> None:
    """ADR-029's soft-block shape: the cursor moves, the content does not."""

    def stuck(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=render_page("alpha", DAILY[-5:]),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return stuck(request)

    snapshot = Snapshot(tmp_path / WINDOW.id)
    adapter = adapter_over(handler)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert len(calls) == 2
    assert report.channels[0].stop == f"throttled:{ThrottleSignal.REPEATED_PAGE}"
    assert report.incomplete == report.channels


async def test_capture_never_requests_the_same_cursor_twice(tmp_path: Path) -> None:
    """A page whose contents changed but whose lowest id did not is still stuck.

    The repeated-page detector sees two different pages and says nothing, so the
    walk needs its own memory of the cursors it has already asked for.
    """
    pages = {
        None: [DAILY[-3], DAILY[-2], DAILY[-1]],  # ids 122, 123, 124
        "122": [DAILY[-3], DAILY[-2]],  # different page, lowest id still 122
    }
    calls: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        before = request.url.params.get("before")
        calls.append(before)
        return httpx.Response(
            200,
            text=render_page("alpha", sorted(pages[before])),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    snapshot = Snapshot(tmp_path / WINDOW.id)
    adapter = adapter_over(handler)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert calls == [None, "122"]
    assert report.channels[0].stop == StopReason.REPEATED_CURSOR


async def test_capture_stops_the_run_when_the_budget_is_spent(tmp_path: Path) -> None:
    """The budget is global, so every remaining channel would fail the same way."""
    source = FakeSource(page_size=5)
    for name in ("alpha", "beta", "gamma"):
        source.add(name, DAILY)

    clock = FakeClock()
    limits = ScrapeLimits(daily_requests=3)
    adapter = TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(source)),
        limits=limits,
        bucket=TokenBucket(limits.backfill_per_s, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(
            MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW
        ),
        now=lambda: NOW,
    )
    snapshot = Snapshot(tmp_path / WINDOW.id)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        report = await capture.run(["alpha", "beta", "gamma"])
    finally:
        await adapter.aclose()

    assert len(source.requests) == 3
    assert [result.username for result in report.channels] == ["alpha"]
    assert report.channels[0].stop.startswith("budget_exhausted")
    # The journal is complete up to the page that ran out, and resumable.
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert len(manifest.pages) == 3
    assert manifest.recorded_cursors() == {("alpha", None), ("alpha", 120), ("alpha", 115)}


# ------------------------------------------------------------------------------ cli


def test_capture_window_defaults_to_the_fourteen_days_before_today() -> None:
    today = datetime.now(UTC).date()
    window = capture_window(None, None)
    assert window.end == today - timedelta(days=1)
    assert (window.end - window.start).days == 13


def test_capture_window_fills_in_a_half_given_range() -> None:
    assert capture_window(date(2026, 9, 14), None) == WINDOW
    assert capture_window(None, date(2026, 9, 27)) == WINDOW
    assert capture_window(date(2026, 9, 1), date(2026, 9, 3)) == Window(
        date(2026, 9, 1), date(2026, 9, 3)
    )


def test_the_capture_command_writes_a_snapshot_whose_hashes_check_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The phase-2 "done when" for this outcome, driven through the real command."""
    source = FakeSource(page_size=5)
    source.add("remedia", DAILY)
    adapter = adapter_over(source)

    monkeypatch.setattr("meshbowl.pipeline.corpus.CORPUS_ROOT", tmp_path)
    monkeypatch.setattr("meshbowl.cli.build_adapter", lambda limits, backfill=False: adapter)

    exit_code = main(
        ["corpus", "capture", "--from", "2026-09-14", "--to", "2026-09-27", "--channel", "zadrot"]
    )

    assert exit_code == 0
    snapshot = Snapshot(tmp_path / WINDOW.id)
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.pages
    for record in manifest.pages:
        payload = snapshot.raw_path(record.channel, record.cursor).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == record.sha256

    # The alias was resolved from configs/channels.yaml before anything was fetched.
    assert all("/s/remedia" in url for url in source.requests)
    assert [post.msg_id for post in read_posts_jsonl(snapshot.posts_path)] == IN_WINDOW_IDS
    assert WINDOW.id in capsys.readouterr().out


# --------------------------------------------------------------------------- resume


class Interrupted(Exception):
    """Stands in for the laptop sleeping or the process being killed."""


class FlakySource(FakeSource):
    """A source that stops answering after a set number of requests."""

    def __init__(self, fail_after: int, page_size: int = 5) -> None:
        super().__init__(page_size=page_size)
        self.fail_after = fail_after

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if len(self.requests) >= self.fail_after:
            raise Interrupted(str(request.url))
        return super().__call__(request)


async def test_resume_finishes_a_capture_without_requesting_any_url_twice(
    tmp_path: Path,
) -> None:
    """ADR-054: a trip at minute 35 must not cost the whole run, and the retry
    must not capture *different* pages because the source moved meanwhile."""
    whole = FakeSource(page_size=5)
    whole.add("alpha", DAILY)
    whole.add("beta", DAILY)
    capture, reference, adapter = capture_over(whole, tmp_path / "uninterrupted")
    try:
        await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    # The same capture, cut off after seven of its ten pages.
    flaky = FlakySource(fail_after=7, page_size=5)
    flaky.add("alpha", DAILY)
    flaky.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(flaky, tmp_path / "interrupted")
    try:
        with pytest.raises(Interrupted):
            await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    partial = snapshot.read_manifest()
    assert partial is not None
    assert len(partial.pages) == 7
    assert partial.finished_at is None  # a run in progress has no end
    assert snapshot.read_lock() is not None  # a crash keeps its marker (ADR-058)

    # Stands for the operator waiting out the staleness window. The clock here is
    # frozen, so a takeover cannot be expressed by time; what the marker does on its
    # own is covered by the marker tests below, and this one is about resume.
    snapshot.clear_lock()

    rest = FakeSource(page_size=5)
    rest.add("alpha", DAILY)
    rest.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(rest, tmp_path / "interrupted")
    try:
        report = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    assert report.resumed
    assert set(flaky.requests) & set(rest.requests) == set()
    assert len(flaky.requests) + len(rest.requests) == len(whole.requests) == 10
    assert report.pages == 10
    assert report.fetched == 3

    resumed = snapshot.read_manifest()
    expected = reference.read_manifest()
    assert resumed is not None and expected is not None
    assert resumed.to_json() == expected.to_json()
    assert snapshot.posts_path.read_bytes() == reference.posts_path.read_bytes()


async def test_re_running_a_finished_capture_makes_no_request(tmp_path: Path) -> None:
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()
    first_pass = len(source.requests)
    assert first_pass == 5

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert again.requests == []
    assert report.complete and report.fetched == 0
    assert report.pages == 5
    assert [post.msg_id for post in read_posts_jsonl(snapshot.posts_path)] == IN_WINDOW_IDS


# ------------------------------------------------------- nothing left to do (ADR-061)


async def test_re_running_a_finished_capture_leaves_the_manifest_byte_identical(
    tmp_path: Path,
) -> None:
    """``manifest.json`` is committed, so a no-op command must produce no diff.

    Before the gate, a re-run cleared ``finished_at``, wrote the manifest, replayed
    every page and stamped a fresh ``finished_at`` -- 329 insertions for a run that
    fetched nothing.
    """
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()
    before = snapshot.manifest_path.read_bytes()
    posts_before = snapshot.posts_path.read_bytes()

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert again.requests == []
    assert snapshot.manifest_path.read_bytes() == before
    assert snapshot.posts_path.read_bytes() == posts_before


async def test_the_report_for_a_finished_snapshot_comes_from_the_journal(
    tmp_path: Path,
) -> None:
    """The gate writes nothing, and still has to say what the snapshot holds."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    source.add("beta", DAILY)
    capture, _snapshot, adapter = capture_over(source, tmp_path)
    try:
        first = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    again.add("beta", DAILY)
    capture, _snapshot, adapter = capture_over(again, tmp_path)
    try:
        report = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    assert [result.username for result in report.channels] == ["alpha", "beta"]
    assert report.pages == first.pages
    assert report.bytes == first.bytes
    assert report.posts_written == first.posts_written
    for result in report.channels:
        assert result.pages == 5
        assert result.posts_seen == 25
        assert result.posts_in_window == len(IN_WINDOW_IDS)
        assert result.stop == StopReason.WINDOW_EDGE
        # Nothing was sent. That is the whole point of this path.
        assert result.fetched == 0
    assert report.fetched == 0 and report.complete


async def test_a_run_that_breaks_out_on_an_open_breaker_leaves_no_end(
    tmp_path: Path,
) -> None:
    """``finished_at`` used to mean "the last run returned". It now means complete."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    clock = FakeClock()
    limits = ScrapeLimits()
    breaker = CircuitBreaker(
        MemoryBreakerStore(clock=clock),
        limits,
        clock=clock,
        jitter=lambda: 0.5,
        now=lambda: NOW,
    )
    await breaker.trip("t.me", ThrottleSignal.RATE_LIMITED)
    adapter = TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(source)),
        limits=limits,
        bucket=TokenBucket(limits.backfill_per_s, clock=clock, sleep=clock.sleep),
        breaker=breaker,
        now=lambda: NOW,
        monotonic=FakeMonotonic(),
    )
    snapshot = Snapshot(tmp_path / WINDOW.id)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert source.requests == []
    assert report.channels[0].stop.startswith("circuit_open")
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.complete is False
    assert manifest.finished_at is None
    # The run's own end time is still recorded: cli.py prints the elapsed line from it.
    assert report.finished_at == NOW


async def test_a_resume_finishing_the_last_channel_stamps_the_end(tmp_path: Path) -> None:
    flaky = FlakySource(fail_after=7, page_size=5)
    flaky.add("alpha", DAILY)
    flaky.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(flaky, tmp_path)
    try:
        with pytest.raises(Interrupted):
            await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()
    partial = snapshot.read_manifest()
    assert partial is not None and partial.finished_at is None
    snapshot.clear_lock()

    rest = FakeSource(page_size=5)
    rest.add("alpha", DAILY)
    rest.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(rest, tmp_path)
    try:
        await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.complete
    assert manifest.finished_at == NOW


async def test_a_finished_snapshot_asked_for_a_new_channel_does_work(tmp_path: Path) -> None:
    """Adding a name to ``configs/channels.yaml`` is not the terminal case."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    again.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        report = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    assert report.fetched == 5  # beta's five pages; alpha's came from the archive
    assert [result.username for result in report.channels] == ["alpha", "beta"]
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert manifest.channels == ["alpha", "beta"]
    assert manifest.complete and manifest.finished_at == NOW


async def test_an_old_code_manifest_with_a_stale_end_is_left_alone(tmp_path: Path) -> None:
    """``finished_at`` is not the authority; ``stops`` is.

    An unconditional stamp is what the old code wrote, so a manifest on disk can
    carry one beside stops that say the work is done. The gate reads the stops, and
    the stale field survives untouched because nothing is written.
    """
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    manifest = snapshot.read_manifest()
    assert manifest is not None
    manifest.finished_at = datetime(2026, 1, 1, tzinfo=UTC)  # what old code would leave
    assert snapshot.write_manifest(manifest) is True
    before = snapshot.manifest_path.read_bytes()

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert again.requests == []
    assert report.complete
    assert snapshot.manifest_path.read_bytes() == before


async def test_one_finished_channel_does_not_make_a_snapshot_finished(
    tmp_path: Path,
) -> None:
    """The gate judges the whole snapshot, never this run's ``--channel`` list."""
    flaky = FlakySource(fail_after=7, page_size=5)
    flaky.add("alpha", DAILY)
    flaky.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(flaky, tmp_path)
    try:
        with pytest.raises(Interrupted):
            await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()
    snapshot.clear_lock()
    partial = snapshot.read_manifest()
    assert partial is not None
    assert partial.stops.get("alpha") == StopReason.WINDOW_EDGE
    assert partial.complete is False

    # alpha alone is finished, but the snapshot is not, so asking for it does work.
    rest = FakeSource(page_size=5)
    rest.add("alpha", DAILY)
    rest.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(rest, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert report.resumed
    after = snapshot.read_manifest()
    assert after is not None
    assert after.finished_at is None  # beta still has work


def test_write_manifest_skips_a_payload_that_matches_the_file(tmp_path: Path) -> None:
    """The gate covers a finished snapshot. This covers every other identical write.

    A resume where one channel has work still calls ``write_manifest`` once per
    channel, and thirteen of those calls write the bytes already on disk.
    """
    snapshot = Snapshot(tmp_path / WINDOW.id)
    manifest = Manifest(window=WINDOW, channels=["alpha"], started_at=NOW, rate_per_s=0.2)

    assert snapshot.write_manifest(manifest) is True
    first = snapshot.manifest_path.read_bytes()

    assert snapshot.write_manifest(manifest) is False
    assert snapshot.manifest_path.read_bytes() == first
    assert not (snapshot.root / "manifest.json.tmp").exists()

    manifest.pages.append(page_record(cursor=None))
    assert snapshot.write_manifest(manifest) is True
    assert snapshot.manifest_path.read_bytes() != first


# --------------------------------------------------------------------------- resume


async def test_resume_re_fetches_a_page_whose_archived_file_is_gone(tmp_path: Path) -> None:
    """``raw/`` is git-ignored (ADR-052), so it can be absent or partial.

    The re-run asks for a second channel, so the snapshot has work. A finished one
    asked for nothing new is the terminal case of ADR-061 and never reads ``raw/``
    at all, so it cannot notice a file is gone — ``verify`` is what reports that.
    """
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()
    snapshot.raw_path("alpha", 115).unlink()

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    again.add("beta", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        report = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    alpha_cursors = [
        httpx.URL(url).params.get("before")
        for url in again.requests
        if httpx.URL(url).path == "/s/alpha"
    ]
    assert alpha_cursors == ["115"]
    alpha = next(result for result in report.channels if result.username == "alpha")
    assert alpha.fetched == 1 and alpha.pages == 5
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert snapshot.raw_path("alpha", 115).exists()
    # Replaced in place, not appended: the journal keeps one entry per cursor and
    # stays in walk order, which is what decides a twice-seen post's winner.
    assert [page.cursor for page in manifest.pages if page.channel == "alpha"] == [
        None,
        120,
        115,
        110,
        105,
    ]
    assert verify_snapshot(snapshot).ok


async def test_a_capture_killed_between_pages_leaves_a_readable_journal(
    tmp_path: Path,
) -> None:
    flaky = FlakySource(fail_after=3, page_size=5)
    flaky.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(flaky, tmp_path)
    try:
        with pytest.raises(Interrupted):
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    # Valid JSON, and it claims exactly the pages the archive holds.
    manifest = snapshot.read_manifest()
    assert manifest is not None
    assert len(manifest.pages) == 3
    assert len(list(snapshot.raw_dir.rglob("*.html.gz"))) == 3
    for record in manifest.pages:
        payload = snapshot.raw_path(record.channel, record.cursor).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == record.sha256


def test_a_failed_rename_leaves_the_previous_manifest_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The temp-file-plus-rename path of ADR-054, asserted at the rename.

    Writing in place would leave a truncated file here; the point of the rename
    is that ``manifest.json`` is only ever one whole version or the previous one.
    """
    snapshot = Snapshot(tmp_path / WINDOW.id)
    first = Manifest(window=WINDOW, channels=["alpha"], started_at=NOW)
    first.pages.append(page_record(cursor=None))
    snapshot.write_manifest(first)
    before = snapshot.manifest_path.read_bytes()

    second = Manifest(window=WINDOW, channels=["alpha"], started_at=NOW)
    second.pages.extend([page_record(cursor=None), page_record(cursor=120)])

    def boom(source: object, target: object) -> None:
        raise OSError("killed mid-rename")

    monkeypatch.setattr("meshbowl.pipeline.corpus.os.replace", boom)
    with pytest.raises(OSError, match="killed mid-rename"):
        snapshot.write_manifest(second)

    assert snapshot.manifest_path.read_bytes() == before
    restored = snapshot.read_manifest()
    assert restored is not None and len(restored.pages) == 1


async def test_resuming_a_snapshot_with_a_different_window_is_refused(tmp_path: Path) -> None:
    snapshot = Snapshot(tmp_path / WINDOW.id)
    snapshot.write_manifest(
        Manifest(window=Window(date(2026, 8, 1), date(2026, 8, 14)), channels=[], started_at=NOW)
    )
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    adapter = adapter_over(source)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        with pytest.raises(ValueError, match="already holds the window"):
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()
    assert source.requests == []


# ------------------------------------------------------------------ the fixture snapshot

#: The committed two-channel snapshot, `raw/` and all — the one exception to the
#: ADR-052 ignore rule. Built by a real capture over two of the 16 parser
#: fixtures, with the daily budget set to one request per channel.
FIXTURE_SNAPSHOT = Snapshot(CORPUS_ROOT / "fixture_2026-09-21_2026-09-24")
FIXTURE_WINDOW = Window(date(2026, 9, 21), date(2026, 9, 24))


def copy_fixture_snapshot(tmp_path: Path) -> Snapshot:
    target = tmp_path / FIXTURE_SNAPSHOT.id
    shutil.copytree(FIXTURE_SNAPSHOT.root, target)
    return Snapshot(target)


def test_the_fixture_snapshot_is_the_shape_the_load_and_verify_tests_assume() -> None:
    manifest = FIXTURE_SNAPSHOT.read_manifest()
    assert manifest is not None
    assert manifest.window == FIXTURE_WINDOW
    assert sorted(manifest.channels) == ["exploitex", "neuroset_vidit"]
    assert len(manifest.pages) == 2

    posts = read_posts_jsonl(FIXTURE_SNAPSHOT.posts_path)
    assert len(posts) == 19
    # The window filter really removed something: `neuroset_vidit`'s page reaches
    # back to 2026-09-19, four posts before the window starts.
    assert all(FIXTURE_WINDOW.contains(post.published_at) for post in posts)
    assert len([p for p in posts if p.canonical_username == "neuroset_vidit"]) == 12


# --------------------------------------------------------------------------- verify


def test_verify_passes_on_the_fixture_snapshot_twice_in_a_row() -> None:
    """The phase-2 acceptance test: a snapshot replays to identical posts twice."""
    for _ in range(2):
        report = verify_snapshot(FIXTURE_SNAPSHOT)
        assert report.problems == []
        assert report.posts_jsonl_matches
        assert report.ok
        assert (report.pages, report.posts) == (2, 19)


def test_verify_fails_when_a_byte_in_a_stored_page_is_flipped(tmp_path: Path) -> None:
    snapshot = copy_fixture_snapshot(tmp_path)
    path = snapshot.raw_path("exploitex", None)
    payload = bytearray(path.read_bytes())
    payload[len(payload) // 2] ^= 0x01
    path.write_bytes(payload)

    report = verify_snapshot(snapshot)
    assert not report.ok
    assert [problem.reason for problem in report.problems] == ["sha256 does not match the manifest"]
    assert "exploitex" in report.problems[0].path


def test_verify_fails_when_posts_jsonl_is_edited(tmp_path: Path) -> None:
    snapshot = copy_fixture_snapshot(tmp_path)
    lines = snapshot.posts_path.read_bytes().splitlines(keepends=True)
    snapshot.posts_path.write_bytes(b"".join(lines[1:]))

    report = verify_snapshot(snapshot)
    assert report.problems == []  # the archive is fine; the derived file is not
    assert not report.posts_jsonl_matches
    assert not report.ok


def test_verify_fails_when_an_archived_page_is_gone(tmp_path: Path) -> None:
    snapshot = copy_fixture_snapshot(tmp_path)
    snapshot.raw_path("neuroset_vidit", None).unlink()

    report = verify_snapshot(snapshot)
    assert not report.ok
    assert [problem.reason for problem in report.problems] == ["missing"]


def test_verify_fails_on_a_stored_page_the_manifest_does_not_name(tmp_path: Path) -> None:
    """ADR-058: the quiet half of two captures racing leaves exactly this."""
    snapshot = copy_fixture_snapshot(tmp_path)
    orphan = snapshot.raw_path("exploitex", 4242)
    orphan.write_bytes(snapshot.raw_path("exploitex", None).read_bytes())

    report = verify_snapshot(snapshot)
    assert not report.ok
    assert [problem.reason for problem in report.problems] == ["not in the manifest"]
    assert report.problems[0].path.endswith("4242.html.gz")


def test_verify_needs_a_manifest(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        verify_snapshot(Snapshot(tmp_path / "nothing"))


async def test_a_captured_snapshot_verifies_clean(tmp_path: Path) -> None:
    """Capture and verify derive `posts.jsonl` through the same function, so a
    fresh capture has to pass its own check."""
    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert verify_snapshot(snapshot).ok


# ----------------------------------------------------------------------------- load


async def test_load_creates_the_channels_the_snapshot_names(session: AsyncSession) -> None:
    report = await load_snapshot(session, FIXTURE_SNAPSHOT)

    assert (report.channels, report.posts) == (2, 19)
    assert (report.inserted, report.updated) == (19, 0)
    names = (await session.execute(select(Channel.username).order_by(Channel.username))).scalars()
    assert list(names) == ["exploitex", "neuroset_vidit"]


async def test_load_fills_the_derived_columns_the_way_a_sweep_does(
    session: AsyncSession,
) -> None:
    """ADR-053: the loader reuses `upsert_posts`, so `content_sha256`, `is_ad` and
    `erid` come from the same code a live sweep runs — not from a second writer."""
    await load_snapshot(session, FIXTURE_SNAPSHOT)

    expected = {
        post.msg_id: post
        for post in read_posts_jsonl(FIXTURE_SNAPSHOT.posts_path)
        if post.canonical_username == "exploitex"
    }
    rows = (
        await session.execute(
            select(Post).join(Channel).where(Channel.username == "exploitex").order_by(Post.msg_id)
        )
    ).scalars()

    seen = 0
    for row in rows:
        post = expected[row.msg_id]
        assert row.content_sha256 == content_sha256(post)
        assert row.erid == find_erid(post)
        assert row.is_ad is (find_erid(post) is not None)
        assert row.source_adapter == ADAPTER_NAME
        assert row.parser_version == PARSER_VERSION
        assert row.links == post.links
        seen += 1

    assert seen == len(expected) == 7
    # `exploitex` carries exactly one paid post in this page.
    assert sum(1 for post in expected.values() if find_erid(post)) == 1


async def test_loading_the_same_snapshot_twice_changes_nothing(
    session: AsyncSession,
) -> None:
    first = await load_snapshot(session, FIXTURE_SNAPSHOT)
    before = (await session.execute(select(func.count()).select_from(Post))).scalar_one()
    seen_at = (
        await session.execute(select(Post.first_seen_at).order_by(Post.msg_id).limit(1))
    ).scalar_one()

    second = await load_snapshot(session, FIXTURE_SNAPSHOT)
    after = (await session.execute(select(func.count()).select_from(Post))).scalar_one()

    assert (first.inserted, first.updated) == (19, 0)
    assert (second.inserted, second.updated) == (0, 19)
    assert before == after == 19
    # `first_seen_at` records when the crawler first saw the post; a reload is not
    # new evidence about that.
    assert (
        await session.execute(select(Post.first_seen_at).order_by(Post.msg_id).limit(1))
    ).scalar_one() == seen_at


def split_fixture_snapshot(root: Path) -> tuple[Snapshot, Snapshot]:
    """The fixture's posts cut in two at a day, each half with the fixture's manifest.

    The shape of `canon_v7` (ADR-201): two windows that touch, loaded into one schema.
    """
    posts = read_posts_jsonl(FIXTURE_SNAPSHOT.posts_path)
    cut = datetime(2026, 9, 23, tzinfo=UTC)
    halves = (
        [post for post in posts if post.published_at < cut],
        [post for post in posts if post.published_at >= cut],
    )
    snapshots = []
    for name, half in zip(("first", "second"), halves, strict=True):
        snapshot = Snapshot(root / name)
        snapshot.root.mkdir(parents=True)
        write_posts_jsonl(snapshot.posts_path, half)
        shutil.copy(FIXTURE_SNAPSHOT.manifest_path, snapshot.manifest_path)
        snapshots.append(snapshot)
    return snapshots[0], snapshots[1]


async def every_row(session: AsyncSession) -> list[tuple[object, ...]]:
    """Every row of the tables a load or a seed writes, ids and timestamps included."""
    rows: list[tuple[object, ...]] = []
    for table in ("channels", "channel_aliases", "posts", "post_metrics"):
        result = await session.execute(text(f"SELECT * FROM {table} ORDER BY 1"))
        rows.extend((table, *row) for row in result.all())
    for table in ("facets", "facet_values", "tag_aliases"):
        result = await session.execute(text(f"SELECT * FROM {table} ORDER BY 1"))
        rows.extend((table, *row) for row in result.all())
    return rows


async def test_two_snapshots_load_into_one_schema_each_post_once(
    session: AsyncSession, tmp_path: Path
) -> None:
    """ADR-201: `canon_v7` holds both windows. Each post is there once, a second load
    of either window writes nothing new, and `facets seed` after both changes no row."""
    first, second = split_fixture_snapshot(tmp_path)
    sizes = (len(read_posts_jsonl(first.posts_path)), len(read_posts_jsonl(second.posts_path)))
    assert all(sizes) and sum(sizes) == 19

    one = await load_snapshot(session, first, now=NOW)
    two = await load_snapshot(session, second, now=NOW)
    await seed_facets(session)

    assert (one.inserted, one.updated) == (sizes[0], 0)
    assert (two.inserted, two.updated) == (sizes[1], 0)
    keys = (await session.execute(select(Post.channel_id, Post.msg_id))).all()
    assert len(keys) == len(set(keys)) == 19
    rows = await every_row(session)

    again = await load_snapshot(session, first, now=NOW)
    await seed_facets(session)
    assert await every_row(session) == rows
    again_two = await load_snapshot(session, second, now=NOW)
    await seed_facets(session)

    assert (again.inserted, again_two.inserted) == (0, 0)
    assert (again.samples, again_two.samples) == (0, 0)
    assert await every_row(session) == rows


async def test_load_into_a_scratch_schema_leaves_the_default_one_untouched(
    session: AsyncSession,
) -> None:
    """ADR-039 replays into a throwaway schema, so a run cannot disturb the
    working database."""
    await prepare_schema(session, "corpus_scratch_test")
    report = await load_snapshot(session, FIXTURE_SNAPSHOT)
    assert report.inserted == 19

    scratch = await session.execute(text("SELECT count(*) FROM corpus_scratch_test.posts"))
    assert scratch.scalar_one() == 19

    await session.execute(text("SET search_path TO public"))
    default = await session.execute(select(func.count()).select_from(Post))
    assert default.scalar_one() == 0


async def test_a_scratch_schema_name_must_be_a_plain_identifier(
    session: AsyncSession,
) -> None:
    """The name goes into DDL, which no parameter binding can carry."""
    with pytest.raises(SystemExit):
        await prepare_schema(session, 'public"; DROP TABLE posts; --')


# ------------------------------------------- an out-of-date scratch schema (ADR-148)

OLD_SCHEMA = "schema_check_test"


async def test_a_new_schema_is_created_and_passes_the_check_when_it_is_used_again(
    session: AsyncSession,
) -> None:
    """A schema with no `posts` is new and gets its tables. The second call checks it."""
    await prepare_schema(session, OLD_SCHEMA)
    await prepare_schema(session, OLD_SCHEMA)

    tables = await session.execute(
        text("SELECT count(*) FROM information_schema.tables WHERE table_schema = :schema"),
        {"schema": OLD_SCHEMA},
    )
    assert tables.scalar_one() == len(Base.metadata.tables)


async def test_a_schema_with_a_table_missing_is_refused_and_the_line_names_it(
    session: AsyncSession,
) -> None:
    """With `public` on the search path the name would resolve to the table of `public`."""
    await prepare_schema(session, OLD_SCHEMA)
    await session.execute(text(f"DROP TABLE {OLD_SCHEMA}.keyword_parents CASCADE"))

    with pytest.raises(SystemExit) as caught:
        await prepare_schema(session, OLD_SCHEMA)

    assert str(caught.value) == (
        "schema_check_test is out of date: no table keyword_parents. Nothing was run."
    )


async def test_a_schema_with_a_column_missing_is_refused_and_the_line_names_it(
    session: AsyncSession,
) -> None:
    await prepare_schema(session, OLD_SCHEMA)
    await session.execute(text(f"ALTER TABLE {OLD_SCHEMA}.facet_values DROP COLUMN label_en"))

    with pytest.raises(SystemExit) as caught:
        await prepare_schema(session, OLD_SCHEMA)

    assert str(caught.value) == (
        "schema_check_test is out of date: no column facet_values.label_en. Nothing was run."
    )


async def test_a_missing_table_and_a_missing_column_are_both_named_the_table_first(
    session: AsyncSession,
) -> None:
    """Each list is sorted, and a column of a missing table is not named again."""
    await prepare_schema(session, OLD_SCHEMA)
    await session.execute(text(f"DROP TABLE {OLD_SCHEMA}.news_keywords CASCADE"))
    await session.execute(text(f"DROP TABLE {OLD_SCHEMA}.keyword_parents CASCADE"))
    await session.execute(text(f"ALTER TABLE {OLD_SCHEMA}.llm_calls DROP COLUMN billed_usd"))
    await session.execute(text(f"ALTER TABLE {OLD_SCHEMA}.facet_values DROP COLUMN label_en"))

    with pytest.raises(SystemExit) as caught:
        await prepare_schema(session, OLD_SCHEMA)

    assert str(caught.value) == (
        "schema_check_test is out of date: no table keyword_parents, news_keywords; "
        "no column facet_values.label_en, llm_calls.billed_usd. Nothing was run."
    )


async def test_a_schema_with_one_more_table_and_one_more_column_passes(
    session: AsyncSession,
) -> None:
    """Every old schema holds `channels.backfilled_to_msg_id`, which `0005` dropped."""
    await prepare_schema(session, OLD_SCHEMA)
    await session.execute(
        text(f"ALTER TABLE {OLD_SCHEMA}.channels ADD COLUMN backfilled_to_msg_id BIGINT")
    )
    await session.execute(text(f"CREATE TABLE {OLD_SCHEMA}.notes_of_a_session (id BIGINT)"))

    await prepare_schema(session, OLD_SCHEMA)

    path = (await session.execute(text("SHOW search_path"))).scalar_one()
    assert path == f"{OLD_SCHEMA}, public"


# ------------------------------------------------------------ load: aliases (ADR-093)

#: The full 14-channel corpus. Only `posts.jsonl` is read, and that file is committed.
CORPUS_SNAPSHOT = Snapshot(CORPUS_ROOT / "2026-09-14_2026-09-27")


async def aliases_by_channel(session: AsyncSession) -> dict[str, str]:
    """Every filed alias, mapped to the canonical username of the channel that holds it."""
    rows = await session.execute(
        select(ChannelAlias.username, Channel.username).join(
            Channel, Channel.id == ChannelAlias.channel_id
        )
    )
    return {alias: holder for alias, holder in rows.tuples()}


async def count_of(session: AsyncSession, table: type[Base]) -> int:
    return (await session.execute(select(func.count()).select_from(table))).scalar_one()


async def test_load_files_the_aliases_the_seeds_list_and_a_second_load_creates_none(
    session: AsyncSession,
) -> None:
    seeds = [SeedChannel(username="exploitex", aliases=("exploit_old", "Exploit_Older"))]

    first = await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)
    filed = await aliases_by_channel(session)
    second = await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)

    assert (first.aliases, first.aliases_created) == (2, 2)
    assert filed == {"exploit_old": "exploitex", "exploit_older": "exploitex"}
    # Both numbers, so a second load does not look like a load that matched nothing.
    assert (second.aliases, second.aliases_created) == (2, 0)
    assert await aliases_by_channel(session) == filed


async def test_load_without_a_matching_seed_reports_no_aliases(session: AsyncSession) -> None:
    report = await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=[])

    assert (report.aliases, report.aliases_created) == (0, 0)
    assert await count_of(session, ChannelAlias) == 0


async def test_an_alias_that_is_another_channels_username_fails_the_load(
    session: AsyncSession,
) -> None:
    session.add(Channel(username="taken", lang="ru", first_seen_at=NOW))
    await session.flush()
    seeds = [SeedChannel(username="exploitex", aliases=("fine", "taken"))]

    with pytest.raises(AliasClash) as raised:
        # The savepoint stands in for `session_scope`, which rolls the load back whole.
        async with session.begin_nested():
            await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)

    assert (raised.value.alias, raised.value.channel, raised.value.holder) == (
        "taken",
        "exploitex",
        "taken",
    )
    assert await count_of(session, Post) == 0
    assert await count_of(session, ChannelAlias) == 0


async def test_an_alias_filed_under_a_different_channel_fails_the_load(
    session: AsyncSession,
) -> None:
    other = Channel(username="other", lang="ru", first_seen_at=NOW)
    session.add(other)
    await session.flush()
    session.add(ChannelAlias(channel_id=other.id, username="held", created_at=NOW))
    await session.flush()
    seeds = [SeedChannel(username="exploitex", aliases=("fine", "held"))]

    with pytest.raises(AliasClash) as raised:
        async with session.begin_nested():
            await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)

    assert (raised.value.alias, raised.value.channel, raised.value.holder) == (
        "held",
        "exploitex",
        "other",
    )
    for name in ("held", "exploitex", "other"):
        assert name in str(raised.value)
    assert await count_of(session, Post) == 0
    # Only the row that was there before: `fine` went with the rollback.
    assert await aliases_by_channel(session) == {"held": "other"}


async def test_a_seed_for_a_channel_the_snapshot_lacks_creates_no_channel(
    session: AsyncSession,
) -> None:
    seeds = [SeedChannel(username="remedia", title="Рестарт", aliases=("zadrot",))]

    report = await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)

    assert (report.aliases, report.aliases_created) == (0, 0)
    names = (await session.execute(select(Channel.username).order_by(Channel.username))).scalars()
    assert list(names) == ["exploitex", "neuroset_vidit"]
    assert await count_of(session, ChannelAlias) == 0


async def test_load_takes_nothing_but_aliases_from_the_seeds(session: AsyncSession) -> None:
    seeds = [SeedChannel(username="exploitex", title="Эксплойт", aliases=("exploit_old",))]

    await load_snapshot(session, FIXTURE_SNAPSHOT, seeds=seeds)

    title = await session.execute(select(Channel.title).where(Channel.username == "exploitex"))
    assert title.scalar_one() is None


async def test_the_corpus_loads_with_the_two_aliases_of_the_committed_seed_file(
    session: AsyncSession,
) -> None:
    report = await load_snapshot(session, CORPUS_SNAPSHOT)

    assert (report.aliases, report.aliases_created) == (2, 2)
    assert await aliases_by_channel(session) == {"d_code": "kod_ru", "zadrot": "remedia"}


async def test_prompts_after_a_load_equal_prompts_after_a_full_seed_channels(
    session: AsyncSession,
) -> None:
    """The goal of ADR-093, not a proxy for it: a plain load yields the prompts
    `canon_v3` got from a `seed_channels` run by hand."""
    await load_snapshot(session, CORPUS_SNAPSHOT)
    await seed_facets(session, Vocabulary.load())
    vocabulary = await load_vocabulary(session)
    before = [build_prompt(vocabulary, post) for post in await posts_in_scope(session)]

    await seed_channels(session)
    after = [build_prompt(vocabulary, post) for post in await posts_in_scope(session)]

    assert len(before) == 1839
    assert before == after
    # The 4 `kod_ru` posts that link to the alias no longer show that link.
    assert not any("t.me/d_code" in prompt.user for prompt in before)


def scope_over(session: AsyncSession) -> Callable[[], object]:
    """`session_scope` over the test session: a savepoint that rolls back on an error."""

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        async with session.begin_nested():
            yield session

    return scope


async def test_the_load_command_prints_the_aliases_held_and_created(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr(
        "meshbowl.pipeline.corpus.load_seed_channels",
        lambda: (SeedChannel(username="exploitex", aliases=("exploit_old",)),),
    )

    first = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)
    first_line = capsys.readouterr().out.strip()
    second = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, "corpus_alias_test")
    second_line = capsys.readouterr().out.strip()
    third = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, "corpus_alias_test")
    third_line = capsys.readouterr().out.strip()

    assert (first, second, third) == (0, 0, 0)
    assert first_line.endswith("aliases: 1 (1 created)")
    # The same with `--schema`: a fresh scratch schema gets the alias too.
    assert second_line.endswith("aliases: 1 (1 created)")
    assert third_line.endswith("aliases: 1 (0 created)")


async def test_the_load_command_fails_on_a_clash_and_commits_nothing(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    session.add(Channel(username="taken", lang="ru", first_seen_at=NOW))
    await session.flush()
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr(
        "meshbowl.pipeline.corpus.load_seed_channels",
        lambda: (SeedChannel(username="exploitex", aliases=("taken",)),),
    )

    exit_code = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)

    out = capsys.readouterr().out
    assert exit_code != 0
    assert "'taken'" in out and "'exploitex'" in out
    assert await count_of(session, Post) == 0
    assert await count_of(session, ChannelAlias) == 0


@pytest.mark.parametrize("content", [None, "channels: [unclosed", "just a string"])
async def test_the_load_command_fails_on_a_seed_file_it_cannot_read(
    content: str | None,
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Missing or unparsable: the same exit as a clash, and nothing written."""
    seed_file = tmp_path / "channels.yaml"
    if content is not None:
        seed_file.write_text(content, encoding="utf-8")
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr("meshbowl.pipeline.collector.CHANNELS_CONFIG", seed_file)

    exit_code = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)

    assert exit_code != 0
    assert "cannot read" in capsys.readouterr().out
    assert await count_of(session, Post) == 0
    with pytest.raises(SeedFileUnreadable):
        await load_snapshot(session, FIXTURE_SNAPSHOT)


# ------------------------------------------------------ load: post metrics (ADR-155)
#
# The rows of "Testing" in docs/epics/post-metrics.md that belong to the load. Both
# pages of the fixture snapshot were fetched at 2026-09-24 19:30 UTC, and its 19 posts
# are from 31 minutes to 85 hours old at that moment.

FIXTURE_FETCHED_AT = datetime(2026, 9, 24, 19, 30, tzinfo=UTC)


async def samples_by_bucket(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(
        select(PostMetric.age_bucket, func.count()).group_by(PostMetric.age_bucket)
    )
    return {bucket: rows_in_it for bucket, rows_in_it in rows.tuples()}


async def posts_without_a_sample(session: AsyncSession) -> list[int]:
    rows = await session.execute(
        select(Post.msg_id)
        .outerjoin(PostMetric, PostMetric.post_id == Post.id)
        .where(PostMetric.id.is_(None))
        .order_by(Post.msg_id)
    )
    return list(rows.scalars())


def fixture_snapshot_with(tmp_path: Path, change: Callable[[Manifest], None]) -> Snapshot:
    """A copy of the fixture snapshot whose manifest ``change`` has edited."""
    snapshot = copy_fixture_snapshot(tmp_path)
    manifest = snapshot.read_manifest()
    assert manifest is not None
    change(manifest)
    snapshot.write_manifest(manifest)
    return snapshot


async def test_load_writes_a_sample_for_every_fixture_post_an_hour_old_or_more(
    session: AsyncSession,
) -> None:
    report = await load_snapshot(session, FIXTURE_SNAPSHOT)

    assert (report.samples, report.no_capture_time) == (18, 0)
    assert await count_of(session, PostMetric) == 18
    assert await samples_by_bucket(session) == {"1h": 3, "6h": 5, "24h": 8, "72h": 2}
    # `neuroset_vidit/14043` is 30 minutes old at the fetch of its page.
    assert await posts_without_a_sample(session) == [14043]

    manifest = FIXTURE_SNAPSHOT.read_manifest()
    assert manifest is not None
    fetched_at = {record.channel: record.fetched_at for record in manifest.pages}
    assert set(fetched_at.values()) == {FIXTURE_FETCHED_AT}
    rows = await session.execute(
        select(Channel.username, PostMetric.captured_at, PostMetric.age_seconds, Post.published_at)
        .join(Post, Post.channel_id == Channel.id)
        .join(PostMetric, PostMetric.post_id == Post.id)
    )
    for username, captured_at, age_seconds, published_at in rows.tuples():
        assert captured_at == fetched_at[username]
        assert age_seconds == (captured_at - published_at) // timedelta(seconds=1)


async def test_a_loaded_sample_holds_the_views_and_reactions_of_its_line(
    session: AsyncSession,
) -> None:
    await load_snapshot(session, FIXTURE_SNAPSHOT, valence={"🔥": 1.0, "👎": -1.0})

    lines = {
        (post.canonical_username, post.msg_id): post
        for post in read_posts_jsonl(FIXTURE_SNAPSHOT.posts_path)
    }
    rows = await session.execute(
        select(Channel.username, Post.msg_id, PostMetric)
        .join(Post, Post.channel_id == Channel.id)
        .join(PostMetric, PostMetric.post_id == Post.id)
    )
    seen = 0
    for username, msg_id, row in rows.tuples():
        post = lines[(username, msg_id)]
        assert (row.views, row.views_is_rounded) == (post.views, post.views_is_rounded)
        # The shape of `posts.jsonl`, one for one.
        assert row.reactions == post_to_json(post)["reactions"]
        assert row.reactions_total == sum(reaction.count for reaction in post.reactions)
        assert row.reactions_weighted == sum(
            reaction.count * {"🔥": 1.0, "👎": -1.0}.get(reaction.emoji, 0.0)
            for reaction in post.reactions
        )
        seen += 1
    assert seen == 18
    weights = (await session.execute(select(PostMetric.reactions_weighted))).scalars().all()
    assert any(weight != 0 for weight in weights)


async def test_a_second_load_writes_no_sample(session: AsyncSession) -> None:
    """The capture time comes from the manifest, never from the time of the load."""
    first = await load_snapshot(session, FIXTURE_SNAPSHOT, now=NOW)
    before = (await session.execute(select(func.max(PostMetric.id)))).scalar_one()

    second = await load_snapshot(session, FIXTURE_SNAPSHOT, now=NOW + timedelta(days=30))

    assert (first.samples, second.samples) == (18, 0)
    assert (second.inserted, second.updated) == (0, 19)
    assert await count_of(session, PostMetric) == 18
    assert (await session.execute(select(func.max(PostMetric.id)))).scalar_one() == before
    captured = (await session.execute(select(PostMetric.captured_at).distinct())).scalars().all()
    assert captured == [FIXTURE_FETCHED_AT]


async def test_a_post_on_two_page_records_takes_the_later_fetch(
    session: AsyncSession, tmp_path: Path
) -> None:
    later = FIXTURE_FETCHED_AT + timedelta(days=1)
    earlier = FIXTURE_FETCHED_AT - timedelta(hours=2)

    def add_two_records(manifest: Manifest) -> None:
        page = next(record for record in manifest.pages if record.channel == "exploitex")
        # The later one first and the earlier one last, so neither the first match nor
        # the last one is the answer.
        manifest.pages.insert(0, replace(page, cursor=36900, fetched_at=later))
        manifest.pages.append(replace(page, cursor=36901, fetched_at=earlier))

    report = await load_snapshot(session, fixture_snapshot_with(tmp_path, add_two_records))

    rows = await session.execute(
        select(Channel.username, PostMetric.captured_at, PostMetric.age_bucket)
        .join(Post, Post.channel_id == Channel.id)
        .join(PostMetric, PostMetric.post_id == Post.id)
    )
    by_channel: dict[str, set[tuple[datetime, str]]] = {}
    for username, captured_at, bucket in rows.tuples():
        by_channel.setdefault(username, set()).add((captured_at, bucket))
    # A day later every `exploitex` post is between 28 and 33 hours old.
    assert by_channel["exploitex"] == {(later, "24h")}
    assert {captured_at for captured_at, _ in by_channel["neuroset_vidit"]} == {FIXTURE_FETCHED_AT}
    assert (report.samples, report.no_capture_time) == (18, 0)


async def test_a_post_that_no_page_record_holds_gets_no_sample_and_is_counted(
    session: AsyncSession, tmp_path: Path
) -> None:
    second_oldest = datetime(2026, 9, 24, 11, 29, 57, tzinfo=UTC)

    def narrow_the_range(manifest: Manifest) -> None:
        for index, record in enumerate(manifest.pages):
            if record.channel == "exploitex":
                manifest.pages[index] = replace(record, oldest_post_at=second_oldest)

    report = await load_snapshot(session, fixture_snapshot_with(tmp_path, narrow_the_range))

    # `exploitex/36858` is older than the range now. The post at the new end still counts.
    assert (report.samples, report.no_capture_time) == (17, 1)
    assert await posts_without_a_sample(session) == [14043, 36858]
    assert await count_of(session, Post) == 19


async def test_a_channel_without_a_page_record_gets_no_sample(
    session: AsyncSession, tmp_path: Path
) -> None:
    def drop_a_channel(manifest: Manifest) -> None:
        manifest.pages[:] = [record for record in manifest.pages if record.channel != "exploitex"]

    report = await load_snapshot(session, fixture_snapshot_with(tmp_path, drop_a_channel))

    assert (report.samples, report.no_capture_time) == (11, 7)
    assert (report.inserted, await count_of(session, Post)) == (19, 19)


def never_called(*args: object, **kwargs: object) -> object:
    raise AssertionError("the command went on after a valence table that does not pass")


async def test_the_load_command_says_how_many_samples_it_inserted(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr("meshbowl.pipeline.corpus.load_seed_channels", lambda: ())

    first = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)
    first_line = capsys.readouterr().out.strip()
    second = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)
    second_line = capsys.readouterr().out.strip()

    assert (first, second) == (0, 0)
    assert first_line.endswith(
        "2 channels, 19 posts (+19 new, ~0 updated), samples: +18, aliases: 0 (0 created)"
    )
    assert second_line.endswith(
        "2 channels, 19 posts (+0 new, ~19 updated), samples: +0, aliases: 0 (0 created)"
    )
    assert "no capture time" not in first_line + second_line


async def test_the_load_command_counts_the_posts_without_a_capture_time(
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def drop_a_channel(manifest: Manifest) -> None:
        manifest.pages[:] = [record for record in manifest.pages if record.channel != "exploitex"]

    snapshot = fixture_snapshot_with(tmp_path, drop_a_channel)
    monkeypatch.setattr("meshbowl.cli.CORPUS_ROOT", tmp_path)
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr("meshbowl.pipeline.corpus.load_seed_channels", lambda: ())

    exit_code = await cmd_corpus_load(snapshot.id, None)
    line = capsys.readouterr().out.strip()

    assert exit_code == 0
    assert line.endswith("samples: +11, no capture time: 7, aliases: 0 (0 created)")


async def test_the_load_command_stops_on_a_valence_table_that_does_not_pass(
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One line, exit 1 and no write. A load makes no request in any case."""
    ranking = tmp_path / "ranking.yaml"
    ranking.write_text("version: 1\n", encoding="utf-8")
    monkeypatch.setattr("meshbowl.cli.session_scope", scope_over(session))
    monkeypatch.setattr("meshbowl.pipeline.metrics.RANKING_CONFIG", ranking)

    exit_code = await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None)
    lines = capsys.readouterr().out.splitlines()

    assert exit_code == 1
    assert len(lines) == 1
    assert str(ranking) in lines[0] and "reaction_valence" in lines[0]
    assert await count_of(session, Post) == 0
    assert await count_of(session, PostMetric) == 0

    # Not even the session is opened.
    monkeypatch.setattr("meshbowl.cli.session_scope", never_called)
    assert await cmd_corpus_load(FIXTURE_SNAPSHOT.id, None) == 1


async def test_load_snapshot_reads_the_valence_table_before_its_first_write(
    session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a table from its caller, the load reads one at its start."""
    ranking = tmp_path / "ranking.yaml"
    ranking.write_text("reaction_valence: [1, 2]\n", encoding="utf-8")
    monkeypatch.setattr("meshbowl.pipeline.metrics.RANKING_CONFIG", ranking)

    with pytest.raises(ValenceTableInvalid):
        await load_snapshot(session, FIXTURE_SNAPSHOT)

    assert await count_of(session, Channel) == 0
    assert await count_of(session, Post) == 0


# ------------------------------------------------------ one writer at a time (ADR-058)


class WatchesTheMarker(FakeSource):
    """Records whether ``capture.lock`` exists while each page is served."""

    def __init__(self, snapshot: Snapshot, page_size: int = 5) -> None:
        super().__init__(page_size=page_size)
        self._snapshot = snapshot
        self.seen: list[bool] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(self._snapshot.lock_path.exists())
        return super().__call__(request)


class StealsTheMarker(FakeSource):
    """Another capture claims the snapshot after a set number of pages."""

    def __init__(self, snapshot: Snapshot, steal_after: int, page_size: int = 5) -> None:
        super().__init__(page_size=page_size)
        self._snapshot = snapshot
        self._steal_after = steal_after

    def __call__(self, request: httpx.Request) -> httpx.Response:
        response = super().__call__(request)
        if len(self.requests) == self._steal_after:
            self._snapshot.write_lock(
                CaptureLock(host="elsewhere", pid=1, started_at=NOW, heartbeat_at=NOW)
            )
        return response


async def test_a_capture_holds_the_marker_throughout_and_clears_it_at_the_end(
    tmp_path: Path,
) -> None:
    snapshot = Snapshot(tmp_path / WINDOW.id)
    source = WatchesTheMarker(snapshot)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert source.seen and all(source.seen)
    assert not snapshot.lock_path.exists()


async def test_a_second_capture_refuses_while_the_heartbeat_is_fresh(tmp_path: Path) -> None:
    """The failure this exists for: two writers on one manifest, last one wins."""
    snapshot = Snapshot(tmp_path / WINDOW.id)
    snapshot.write_lock(CaptureLock.claim(NOW))

    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        with pytest.raises(CaptureInProgress) as caught:
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert source.requests == []
    assert not snapshot.manifest_path.exists()  # nothing was touched at all
    assert caught.value.owner is not None and caught.value.owner.pid == os.getpid()


async def test_a_marker_gone_quiet_is_taken_over(tmp_path: Path) -> None:
    snapshot = Snapshot(tmp_path / WINDOW.id)
    snapshot.write_lock(CaptureLock.claim(NOW - timedelta(seconds=STALE_LOCK_S + 1)))

    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert report.channels[0].stop == StopReason.WINDOW_EDGE
    assert not snapshot.lock_path.exists()


async def test_a_marker_still_warm_is_not_taken_over(tmp_path: Path) -> None:
    """One second inside the window is still inside it."""
    snapshot = Snapshot(tmp_path / WINDOW.id)
    snapshot.write_lock(CaptureLock.claim(NOW - timedelta(seconds=STALE_LOCK_S - 1)))

    source = FakeSource(page_size=5)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        with pytest.raises(CaptureInProgress):
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert source.requests == []


async def test_a_capture_stops_when_something_else_takes_its_marker(tmp_path: Path) -> None:
    """A wrongful takeover costs the old process one page, not the snapshot."""
    snapshot = Snapshot(tmp_path / WINDOW.id)
    source = StealsTheMarker(snapshot, steal_after=2)
    source.add("alpha", DAILY)
    capture, _, adapter = capture_over(source, tmp_path)
    try:
        with pytest.raises(CaptureInProgress):
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert len(source.requests) == 2
    marker = snapshot.read_lock()
    assert marker is not None and marker.host == "elsewhere"


async def test_a_crash_leaves_the_marker_behind(tmp_path: Path) -> None:
    """On purpose. Clearing it in a ``finally`` would throw away the only evidence
    that a run ever started, which is what the heartbeat is there to judge."""
    source = FlakySource(fail_after=2, page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        with pytest.raises(Interrupted):
            await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    marker = snapshot.read_lock()
    assert marker is not None and marker.pid == os.getpid()


async def test_a_run_that_stops_on_a_spent_budget_still_clears_the_marker(
    tmp_path: Path,
) -> None:
    """A controlled stop is not a crash: the snapshot is released for the resume."""
    source = FakeSource(page_size=5)
    for name in ("alpha", "beta"):
        source.add(name, DAILY)

    clock = FakeClock()
    limits = ScrapeLimits(daily_requests=3)
    adapter = TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(source)),
        limits=limits,
        bucket=TokenBucket(limits.backfill_per_s, clock=clock, sleep=clock.sleep),
        breaker=CircuitBreaker(
            MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW
        ),
        now=lambda: NOW,
        monotonic=FakeMonotonic(),
    )
    snapshot = Snapshot(tmp_path / WINDOW.id)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        report = await capture.run(["alpha", "beta"])
    finally:
        await adapter.aclose()

    assert report.channels[0].stop.startswith("budget_exhausted")
    assert not snapshot.lock_path.exists()


# ---------------------------------------------- what a replay may and may not stop on


class ThrottleOnce(FakeSource):
    """Serves one slow-looking page, then behaves. Trips the breaker exactly once."""

    def __init__(self, slow_on: int, page_size: int = 5) -> None:
        super().__init__(page_size=page_size)
        self.slow_on = slow_on

    def __call__(self, request: httpx.Request) -> httpx.Response:
        response = super().__call__(request)
        if len(self.requests) == self.slow_on:
            return httpx.Response(429, text="slow down")
        return response


async def test_a_channel_throttled_mid_walk_finishes_on_the_next_run(
    tmp_path: Path,
) -> None:
    """The defect the first real capture exposed: a stored throttle signal used to
    stop the replay at the same page every time, so the channel could never be
    resumed past the page where the breaker tripped."""
    source = ThrottleOnce(slow_on=3, page_size=5)
    source.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(source, tmp_path)
    try:
        report = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert report.channels[0].stop == f"throttled:{ThrottleSignal.RATE_LIMITED}"
    assert report.channels[0].pages == 3

    again = FakeSource(page_size=5)
    again.add("alpha", DAILY)
    capture, snapshot, adapter = capture_over(again, tmp_path)
    try:
        resumed = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert resumed.channels[0].stop == StopReason.WINDOW_EDGE
    assert resumed.complete
    # The 429 page carried no cursor, so it is fetched again and replaced; the
    # two pages before it replay untouched.
    assert again.cursors == ["115", "110", "105"]
    assert [post.msg_id for post in read_posts_jsonl(snapshot.posts_path)] == IN_WINDOW_IDS
    assert verify_snapshot(snapshot).ok


async def test_a_replayed_page_that_repeats_still_stops_the_channel(
    tmp_path: Path,
) -> None:
    """Dropping the stored signal on replay must not lose the structural stops:
    a page that repeats has no new cursor to follow, signal or no signal."""

    def stuck(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=render_page("alpha", DAILY[-5:]),
            headers={"content-type": "text/html; charset=utf-8"},
        )

    snapshot = Snapshot(tmp_path / WINDOW.id)
    adapter = adapter_over(stuck)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    calls: list[str] = []

    def counted(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return stuck(request)

    adapter = adapter_over(counted)
    capture = Capture(adapter, snapshot, WINDOW, seeds=(), now=lambda: NOW)
    try:
        resumed = await capture.run(["alpha"])
    finally:
        await adapter.aclose()

    assert calls == []
    assert resumed.channels[0].stop == StopReason.REPEATED_CURSOR
