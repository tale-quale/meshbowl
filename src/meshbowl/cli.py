"""Command entry point: ``python -m meshbowl.cli <command>``.

The same invocation the compose file documents for the ``app`` service. Workers
are started explicitly rather than by a default command, so this is the one place
that knows how to wire an adapter, a session and a collector together.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import logging
import re
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import get_settings
from meshbowl.db.base import Base
from meshbowl.db.models import Channel  # noqa: F401  (import registers all tables)
from meshbowl.db.session import dispose_engine, session_scope
from meshbowl.llm.base import DEFAULT_CONCURRENCY, BilledCheck
from meshbowl.llm.cache import CachedProvider
from meshbowl.llm.openrouter import OpenRouterProvider
from meshbowl.llm.routing import DECISIONS, Routing
from meshbowl.pipeline.canon import (
    Canonicalize,
    CanonReport,
    SchemaTotals,
    VocabularyNotSeeded,
    export_news,
    schema_totals,
    write_export,
)
from meshbowl.pipeline.clusterer import (
    QUESTION_KINDS,
    SET_ALL,
    SET_UNDER,
    T_HIGH_RATE,
    BuildRefused,
    CandidateScore,
    ClusteringConfig,
    ClusterReport,
    ClusterRun,
    GoldFileInvalid,
    RoughValues,
    SampleExists,
    SampleRefused,
    SampleReport,
    SetScore,
    StageCalls,
    StoryScore,
    StoryStudy,
    StoryStudyReport,
    Study,
    StudyLine,
    StudyReport,
    Tally,
    band_name,
    gold_path,
    label_pairs,
    month_of_questions,
    read_samples,
    sample_round1,
    sample_round2,
    sample_round3,
    sample_round4,
    stories_refusal,
)
from meshbowl.pipeline.collector import (
    AliasClash,
    ChannelResult,
    Collector,
    SweepReport,
    seed_channels,
)
from meshbowl.pipeline.corpus import (
    CORPUS_ROOT,
    Capture,
    CaptureInProgress,
    CaptureReport,
    SeedFileUnreadable,
    Snapshot,
    Window,
    load_snapshot,
    verify_snapshot,
)
from meshbowl.pipeline.embedder import (
    Embed,
    Embedder,
    EmbedderConfig,
    EmbedderLoadFailed,
    EmbedderUnavailable,
    EmbedReport,
    EmbedTotals,
    SentenceTransformerEmbedder,
    embed_totals,
)
from meshbowl.pipeline.facets import Vocabulary, seed_facets
from meshbowl.pipeline.keywords import (
    Build,
    BuildReport,
    CutSweep,
    CutSweepReport,
    KeywordsConfig,
)
from meshbowl.pipeline.metrics import ValenceTableInvalid, load_reaction_valence
from meshbowl.pipeline.probe import Probe, ProbeReport, probe_path, snapshot_window, write_probe
from meshbowl.sources.throttle import (
    CircuitBreaker,
    RedisBreakerStore,
    ScrapeLimits,
    TokenBucket,
)
from meshbowl.sources.tme_web import TmeWebAdapter, make_client


def configure_logging(level: str) -> None:
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
        ),
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="%H:%M:%S"),
            structlog.dev.ConsoleRenderer(),
        ],
    )


def build_adapter(limits: ScrapeLimits, *, backfill: bool = False) -> TmeWebAdapter:
    """One adapter per process: one bucket, one pool, one breaker (ADR-029).

    The breaker is Redis-backed here even for a one-shot command, so a command run
    while a breaker is open respects it instead of starting its own clean slate.
    """
    from redis.asyncio import Redis

    rate = limits.backfill_per_s if backfill else limits.sweep_per_s
    store = RedisBreakerStore(Redis.from_url(get_settings().redis_url, decode_responses=True))
    return TmeWebAdapter(
        make_client(limits),
        limits=limits,
        bucket=TokenBucket(rate, limits.burst),
        breaker=CircuitBreaker(store, limits),
    )


async def cmd_seed_channels() -> int:
    async with session_scope() as session:
        report = await seed_channels(session)
    print(
        f"channels: {report.channels} "
        f"({report.channels_created} created, {report.channels_existing} already present); "
        f"aliases created: {report.aliases_created}"
    )
    return 0


async def cmd_sweep(channels: list[str] | None, pages: int, backfill: bool) -> int:
    try:
        # Read before the adapter and the session, so a bad table stops the command
        # with nothing fetched and nothing written (ADR-155).
        valence = load_reaction_valence()
    except ValenceTableInvalid as exc:
        print(exc)
        return 1
    limits = ScrapeLimits.load()
    adapter = build_adapter(limits, backfill=backfill)
    try:
        async with session_scope() as session:
            collector = Collector(adapter, session, max_pages=pages, valence=valence)
            report = await collector.sweep(channels or None)
    finally:
        await adapter.aclose()
    _print_sweep(report)
    return 1 if report.failed else 0


def _gap_notes(result: ChannelResult) -> list[str]:
    """What the sweep did to the channel's gaps and what is left (ADR-106).

    Message ids go to the log events, not to the line. A date that stays while the
    line changes to ``gap closed`` is a gap being worked on; a date that grows old
    is a channel that posts faster than ``--pages`` allows.
    """
    notes = []
    if result.gaps_closed:
        notes.append(
            "gap closed" if result.gaps_closed == 1 else f"{result.gaps_closed} gaps closed"
        )
    if result.gaps_open:
        noun = "gap" if result.gaps_open == 1 else "gaps"
        note = f"{result.gaps_open} {noun} open"
        if result.oldest_gap_opened_at is not None:
            note += f" since {result.oldest_gap_opened_at.astimezone(UTC).date().isoformat()}"
        notes.append(note)
    return notes


def _print_sweep(report: SweepReport) -> None:
    for result in report.channels:
        status = result.skipped or result.error or ",".join(result.throttle_signals) or "ok"
        status = ", ".join([status, *_gap_notes(result)])
        name = result.canonical or result.requested
        named_otherwise = result.canonical is not None and result.canonical != result.requested
        alias = f" (as {result.requested})" if named_otherwise else ""
        print(
            f"{name}{alias}: {result.pages} page(s), {result.posts_seen} posts, "
            f"+{result.inserted} new, ~{result.updated} updated, "
            f"+{result.samples} samples  [{status}]"
        )
    elapsed = (report.finished_at or report.started_at) - report.started_at
    print(
        f"\n{len(report.channels)} channels, {report.pages} pages, "
        f"+{report.inserted} new posts, ~{report.updated} updated, "
        f"+{report.samples} samples, "
        f"{len(report.failed)} failed, {len(report.with_open_gap)} with an open gap, "
        f"{elapsed.total_seconds():.0f}s"
    )


# ----------------------------------------------------------------------------- corpus


def capture_window(window_from: date | None, window_to: date | None) -> Window:
    """The window to capture, defaulting to the 14 complete UTC days before today.

    A half-given range is filled from the default length rather than rejected:
    ``--from`` alone means "14 days starting there", ``--to`` alone means "the 14
    days ending there".
    """
    default = Window.trailing(datetime.now(UTC).date())
    length = default.end - default.start
    if window_from is not None and window_to is not None:
        return Window(window_from, window_to)
    if window_from is not None:
        return Window(window_from, window_from + length)
    if window_to is not None:
        return Window(window_to - length, window_to)
    return default


async def cmd_corpus_capture(
    window_from: date | None, window_to: date | None, channels: list[str] | None
) -> int:
    """Crawl the window into ``eval/corpus/<id>/``. Writes no database row (ADR-053)."""
    limits = ScrapeLimits.load()
    window = capture_window(window_from, window_to)
    snapshot = Snapshot.for_window(window)
    adapter = build_adapter(limits, backfill=True)
    try:
        capture = Capture(adapter, snapshot, window, rate_per_s=limits.backfill_per_s)
        report = await capture.run(channels or None)
    except CaptureInProgress as exc:
        # One line, not a traceback: this is an expected answer, not a fault.
        print(exc)
        print("wait for it to finish, or for its heartbeat to go quiet, then re-run")
        return 1
    finally:
        await adapter.aclose()
    _print_capture(report, snapshot)
    return 1 if report.incomplete else 0


def _print_capture(report: CaptureReport, snapshot: Snapshot) -> None:
    for result in report.channels:
        name = result.canonical or result.username
        source = f"{result.pages} page(s)"
        replayed = result.pages - result.fetched
        if replayed:
            source += f" ({result.fetched} fetched, {replayed} replayed)"
        print(
            f"{name}: {source}, {result.posts_seen} posts seen, "
            f"{result.posts_in_window} in window  [{result.stop}]"
        )
    print(
        f"\n{snapshot.id}: {len(report.channels)} channels, {report.pages} pages, "
        f"{report.fetched} requests, {report.posts_written} posts, "
        f"{report.bytes / 1_000_000:.1f} MB raw"
    )
    if report.complete and report.fetched == 0:
        print("snapshot complete; nothing left to capture")
    elif report.incomplete:
        names = ", ".join(result.username for result in report.incomplete)
        print(f"incomplete: {names} — re-run to resume")
    print(f"written to {snapshot.root}")


def open_snapshot(snapshot_id: str) -> Snapshot:
    snapshot = Snapshot(CORPUS_ROOT / snapshot_id)
    if not snapshot.manifest_path.exists():
        raise SystemExit(f"no snapshot at {snapshot.root}")
    return snapshot


SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


async def prepare_schema(session: AsyncSession, name: str) -> None:
    """Point this session at a scratch schema, creating it and its tables.

    ADR-039 replays the pipeline into a throwaway schema so a run cannot disturb
    the working database. The name is interpolated into DDL, which no parameter
    binding can do, so it is constrained to a plain identifier first.

    A schema that already has ``posts`` is checked against the models, by table and
    column names, and a schema that lacks one stops the command here (ADR-148).
    Alembic migrates ``public`` only, so a scratch schema keeps the shape of the day
    it was made. With ``public`` on the search path, a table the schema lacks would
    resolve to the table of that name in ``public``: the command would read ``news``
    from the scratch schema and read, write or delete rows of ``public``, with no
    error. The stop comes before anything is read, written or sent to a model.
    """
    if not SCHEMA_NAME.match(name):
        raise SystemExit(f"not a schema name: {name!r}")
    await session.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{name}"'))

    # ``create_all``'s own "does it exist?" check reads the whole search path, so
    # it would find the tables in ``public`` and create nothing here. The names
    # are read for this schema alone, never through the search path.
    rows = await session.execute(
        text(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = :schema"
        ),
        {"schema": name},
    )
    present: dict[str, set[str]] = {}
    for table, column in rows:
        present.setdefault(table, set()).add(column)
    is_new = "posts" not in present
    if not is_new:
        lacking = _schema_lacks(present)
        if lacking:
            raise SystemExit(f"{name} is out of date: {lacking}. Nothing was run.")

    # ``public`` stays on the path for the ``vector`` type; the scratch schema
    # comes first, so every unqualified name resolves there.
    await session.execute(text(f'SET search_path TO "{name}", public'))
    if is_new:
        connection = await session.connection()
        await connection.run_sync(lambda sync: Base.metadata.create_all(sync, checkfirst=False))


def _schema_lacks(present: dict[str, set[str]]) -> str:
    """What a schema lacks of the models: tables first, each list sorted.

    Names only. A type, a constraint and an index are not compared, and a table or a
    column the models do not know passes. Empty when nothing is missing.
    """
    tables: list[str] = []
    columns: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in present:
            tables.append(table.name)
            continue
        columns.extend(
            f"{table.name}.{column.name}"
            for column in table.columns
            if column.name not in present[table.name]
        )
    parts = []
    if tables:
        parts.append(f"no table {', '.join(sorted(tables))}")
    if columns:
        parts.append(f"no column {', '.join(sorted(columns))}")
    return "; ".join(parts)


async def cmd_corpus_load(snapshot_id: str, schema: str | None) -> int:
    """Read ``posts.jsonl`` into the database through ``upsert_posts``. No network."""
    try:
        # Read before the session, so a bad table stops the command with nothing
        # written (ADR-155).
        valence = load_reaction_valence()
    except ValenceTableInvalid as exc:
        print(exc)
        return 1
    snapshot = open_snapshot(snapshot_id)
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            report = await load_snapshot(session, snapshot, valence=valence)
    except (AliasClash, SeedFileUnreadable) as exc:
        # The load is one transaction, so the posts are rolled back with the aliases
        # (ADR-093). One line, not a traceback: the message names what to fix.
        print(exc)
        print("nothing was loaded")
        return 1
    target = schema or get_settings().postgres_db
    # The rows really inserted, and the posts no page record of the manifest holds.
    samples = f"samples: +{report.samples}"
    if report.no_capture_time:
        samples += f", no capture time: {report.no_capture_time}"
    print(
        f"{report.snapshot_id} -> {target}: {report.channels} channels, "
        f"{report.posts} posts (+{report.inserted} new, ~{report.updated} updated), "
        f"{samples}, "
        f"aliases: {report.aliases} ({report.aliases_created} created)"
    )
    return 0


async def cmd_corpus_verify(snapshot_id: str) -> int:
    """Re-derive the snapshot from its stored bytes and compare (ADR-036)."""
    report = verify_snapshot(open_snapshot(snapshot_id))
    for problem in report.problems:
        print(f"  {problem}")
    if not report.posts_jsonl_matches:
        print("  posts.jsonl does not match what raw/ re-parses to")
    status = "ok" if report.ok else "FAILED"
    print(f"{report.snapshot_id}: {report.pages} pages, {report.posts} posts  [{status}]")
    return 0 if report.ok else 1


# ----------------------------------------------------------------------------- facets


async def cmd_facets_seed(schema: str | None) -> int:
    """Load ``configs/facets.yaml`` into the vocabulary tables (ADR-018, ADR-064).

    The file is read before the session opens, so a malformed vocabulary fails
    without having touched the database.
    """
    vocabulary = Vocabulary.load()
    async with session_scope() as session:
        if schema:
            await prepare_schema(session, schema)
        report = await seed_facets(session, vocabulary)
    for axis in report.axes:
        print(f"{axis.key}: {axis.values} values, {axis.aliases} aliases")
    return 0


# ------------------------------------------------------------------------------- canon


def build_llm_provider(
    routing: Routing, concurrency: int
) -> tuple[CachedProvider, OpenRouterProvider]:
    """The cache wrapped around OpenRouter, which is how every stage gets free replay.

    The cache is a decorator and not a feature of the provider (ADR-065), so this is the
    one place that composes them. Both halves come back: the wrapper is what a stage
    calls, and the inner one is what owns the HTTP client and has to be closed.

    An empty key stops the command here, before anything is composed, read, written or
    sent to a model (ADR-149). The key is read from ``MESHBOWL_OPENROUTER_API_KEY`` only,
    so a ``.env`` that still holds the old name gives an empty key. Without this stop
    such a run would get a ``401`` on every post, and a dry run or a free cache replay
    would not show the missing key at all.
    """
    settings = get_settings()
    if not settings.meshbowl_openrouter_api_key:
        raise SystemExit("no OpenRouter key: set MESHBOWL_OPENROUTER_API_KEY in .env")
    inner = OpenRouterProvider(settings, routing, concurrency=concurrency)
    return CachedProvider(inner, routing=routing, concurrency=concurrency), inner


async def cmd_canon_run(
    schema: str | None,
    channels: list[str] | None,
    limit: int | None,
    concurrency: int,
    max_usd: Decimal | None,
    refresh: bool,
    dry_run: bool,
) -> int:
    """Canonicalize posts already in the database. No network for posts (ADR-063)."""
    routing = Routing.load()
    provider, transport = build_llm_provider(routing, concurrency)
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            canonicalize = Canonicalize(
                provider,
                session,
                routing=routing,
                concurrency=concurrency,
                max_usd=max_usd,
            )
            try:
                report = await canonicalize.run(
                    channels or None, limit=limit, refresh=refresh, dry_run=dry_run
                )
            except VocabularyNotSeeded as exc:
                # An expected answer, not a fault: one line, no traceback.
                print(exc)
                return 1
            # Read from the schema the run wrote to, so `--channel` and `--limit` do
            # not narrow it (ADR-090). A dry run wrote nothing and prints no totals.
            totals = None if dry_run else await schema_totals(session)
    finally:
        await transport.aclose()
    _print_canon(report, dry_run=dry_run, totals=totals)
    return 0 if report.ok else 1


def _print_canon(report: CanonReport, *, dry_run: bool, totals: SchemaTotals | None = None) -> None:
    if dry_run:
        # Only the posts the cache cannot answer are priced (ADR-217).
        print(
            f"{report.canonicalized} post(s): {report.cache_hits} cached, "
            f"{report.called} would be called, estimated ${report.estimated_cost_usd:.4f}"
        )
        _print_skipped(report)
        return
    print(
        f"{report.posts} post(s): {report.called} called, {report.cache_hits} cached, "
        f"{report.items} items ({report.items_per_post:.2f} per post)"
    )
    bare = report.counters.items_without_keywords
    print(
        f"keywords: {report.keywords_per_item:.2f} per item, "
        f"{bare} item{'' if bare == 1 else 's'} with none; "
        f"fragment mismatches: {report.counters.fragment_mismatches} "
        f"({report.fragment_verified_share:.1%} verified); "
        f"dropped entities: {report.counters.dropped_entities}"
    )
    # What code took out of the keywords the model wrote, one count per rule (ADR-139),
    # then the keywords the repair of mixed words changed (ADR-143).
    print(
        f"keyword drops: {report.counters.keywords_empty} empty, "
        f"{report.counters.keywords_too_long} too long, "
        f"{report.counters.keywords_mixed} mixed, "
        f"{report.counters.keywords_repeated} repeated, "
        f"{report.counters.keywords_named} names, "
        f"{report.counters.keywords_over_cap} over the cap; "
        f"{report.counters.keywords_repaired} repaired"
    )
    not_russian = report.counters.sentences_not_russian
    latin = report.counters.items_latin_keywords
    print(
        f"second try: {report.second_tries} posts "
        f"({report.second_tries_for_language} for language, "
        f"{report.second_tries_for_keywords} for keywords), "
        f"{report.second_accepted} accepted; "
        f"{not_russian} sentence{'' if not_russian == 1 else 's'} still not Russian, "
        f"{latin} item{'' if latin == 1 else 's'} left with Latin keywords only"
    )
    failed = report.second_calls_failed
    if failed:
        # Each such post was written with its first answer (ADR-124).
        print(f"{failed} second call{'' if failed == 1 else 's'} failed")
    kept = report.old_items_kept
    if kept:
        # Their call failed or their answer was rejected, so the items are old (ADR-120).
        print(f"{kept} post{' keeps' if kept == 1 else 's keep'} items of an earlier run")
    if totals is not None:
        # The lines above describe this pass. This one describes everything stored.
        print(
            f"schema total: {totals.items} items, {totals.verified_share:.1%} verified, "
            f"{totals.keywords_per_item:.2f} keywords per item"
        )
    _print_skipped(report)
    if report.candidates_removed:
        print(f"{report.candidates_removed} stale pending tag candidate(s) removed")
    print(f"\ncost ${report.cost_usd:.4f}, {report.duration_s:.0f}s")
    _print_billed(report.billed)
    if report.budget_exceeded:
        print("stopped: the dollar ceiling for this run is spent — raise --max-usd to finish")


def _print_billed(check: BilledCheck) -> None:
    """What OpenRouter billed, under the cost line of a command that calls a model.

    The cost line above it is the table cost. A model and provider whose billed sum is
    more than 5% away from its table sum is named here, so a wrong price row shows on
    the first run. No line changes an exit code (ADR-146).
    """
    for line in check.lines():
        print(line)


def _print_skipped(report: CanonReport) -> None:
    if report.skipped:
        reasons = ", ".join(f"{count} {reason}" for reason, count in sorted(report.skipped.items()))
        print(f"skipped: {reasons}")


async def cmd_canon_export(schema: str | None, out: Path | None) -> int:
    """Write the news layer as JSONL. Same rows in, same bytes out (ADR-063)."""
    async with session_scope() as session:
        if schema:
            await prepare_schema(session, schema)
        payload = await export_news(session)
    target = write_export(payload, out)
    items = payload.count(b"\n")
    print(f"{items} item(s) -> {target}")
    return 0


async def cmd_canon_probe(
    schema: str | None, limit: int | None, max_usd: Decimal | None, out: Path | None
) -> int:
    """Ask three other configurations about the gate posts. Writes a file, no rows (ADR-072)."""
    routing = Routing.load()
    provider, transport = build_llm_provider(routing, DEFAULT_CONCURRENCY)
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            probe = Probe(provider, session, routing=routing, max_usd=max_usd)
            try:
                report, payload = await probe.run(limit=limit)
            except VocabularyNotSeeded as exc:
                print(exc)
                return 1
            target = out or probe_path(await snapshot_window(session), datetime.now(UTC).date())
    finally:
        await transport.aclose()
    write_probe(payload, target)
    _print_probe(report, target)
    return 0 if report.ok else 1


def _print_probe(report: ProbeReport, target: Path) -> None:
    gates = ", ".join(f"gate {gate}: {count}" for gate, count in sorted(report.gates.items()))
    print(f"{sum(report.gates.values())} gate post(s) ({gates}), {report.posts} probed")
    for arm, counts in report.arms.items():
        print(
            f"{arm}: {counts.called} called, {counts.cache_hits} cached, "
            f"{counts.failures} failed, ${counts.cost_usd:.4f}"
        )
    print(f"\n{report.lines} line(s) -> {target}")
    print(f"cost ${report.cost_usd:.4f}")
    _print_billed(report.billed)
    if report.budget_exceeded:
        print("stopped: the dollar ceiling for this run is spent — raise --max-usd to finish")


# ------------------------------------------------------------------------------- embed


def load_embedder(config: EmbedderConfig) -> Embedder:
    """The real model. Its own function so a test can put a fake in its place."""
    return SentenceTransformerEmbedder.load(config)


async def cmd_embed_run(
    schema: str | None, channels: list[str] | None, limit: int | None, refresh: bool
) -> int:
    """Give news items their vectors. Local model, no network per item (ADR-100)."""
    config = EmbedderConfig.load()

    def load() -> Embedder:
        # Called only when something is in scope. The first load is a long, silent
        # download, so the line goes out before it starts.
        print(f"loading {config.label} (the first run downloads about 1.2 GB)", flush=True)
        return load_embedder(config)

    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            report = await Embed(session, config, load).run(
                channels or None, limit=limit, refresh=refresh
            )
            # Read from the schema the run wrote to, so `--channel` and `--limit` do
            # not narrow it (ADR-090).
            totals = await embed_totals(session, config.label)
    except (EmbedderUnavailable, EmbedderLoadFailed) as exc:
        # An expected answer, not a fault: one line, no traceback.
        print(exc)
        return 1
    _print_embed(report, totals)
    return 0 if report.ok else 1


def _print_embed(report: EmbedReport, totals: EmbedTotals) -> None:
    if report.device is None:
        print(f"{report.items} item(s): nothing to embed")
    else:
        print(
            f"{report.items} item(s): {report.embedded} embedded, "
            f"{report.label} on {report.device}, "
            f"{report.duration_s:.0f}s ({report.items_per_s:.1f} items/s)"
        )
    # The line above describes this pass. This one describes everything stored.
    print(
        f"schema total: {totals.items} items, {totals.with_vector} with a vector, "
        f"{totals.other_model} on another model"
    )
    if report.bad_batch:
        ids = ", ".join(str(news_id) for news_id in report.bad_batch)
        print(
            f"stopped: {report.bad_reason}; nothing of that batch was written. "
            f"Its news.id values: {ids}"
        )


# ---------------------------------------------------------------------------- keywords


async def cmd_keywords_build(schema: str | None, max_usd: Decimal | None, sweep: bool) -> int:
    """Build the groups of keywords and their parents, or show what each cut would give
    (ADR-129, ADR-134).

    A build reads no post and changes no item. The local model is loaded only when a
    keyword needs a vector. With ``--sweep`` nothing is written and no model is asked for
    a name or for a parent, so no provider is built at all.
    """
    config = KeywordsConfig.load()
    embedder_config = EmbedderConfig.load()

    def load() -> Embedder:
        # Called only when a keyword needs a vector. The first load is a long, silent
        # download, so the line goes out before it starts.
        print(f"loading {embedder_config.label} (the first run downloads about 1.2 GB)", flush=True)
        return load_embedder(embedder_config)

    if sweep:
        try:
            async with session_scope() as session:
                if schema:
                    await prepare_schema(session, schema)
                swept = await CutSweep(session, config, embedder_config, load).run()
        except (EmbedderUnavailable, EmbedderLoadFailed) as exc:
            print(exc)
            return 1
        _print_sweep_cuts(swept)
        return 0 if swept.ok else 1

    routing = Routing.load()
    provider, transport = build_llm_provider(routing, DEFAULT_CONCURRENCY)
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            report = await Build(
                session, provider, config, embedder_config, load, routing=routing, max_usd=max_usd
            ).run()
    except (EmbedderUnavailable, EmbedderLoadFailed) as exc:
        # An expected answer, not a fault: one line, no traceback. What the build had
        # committed before it needed the model stays committed.
        print(exc)
        return 1
    finally:
        await transport.aclose()
    _print_keywords(report)
    return 0 if report.ok else 1


def _embedded_note(count: int, device: str | None, duration_s: float, note: str = "") -> str:
    """``97 embedded on cpu, 41s``, or ``0 embedded`` when no model was loaded."""
    if device is None:
        return f"{count} embedded"
    return f"{count} embedded on {device}{note}, {duration_s:.0f}s"


def _print_keywords(report: BuildReport) -> None:
    embedded = _embedded_note(report.embedded, report.device, report.embed_duration_s)
    print(f"keywords: {report.in_use} in use, {report.deleted} deleted, {embedded}")
    if report.bad_reason is not None:
        print(
            f"stopped: {report.bad_reason}; nothing of that batch was written, "
            "and no group was built"
        )
        return
    print(
        f"groups: {report.groups} at cut {report.cut:.2f}, "
        f"{report.head_inside} of {report.head} head keywords inside, "
        f"{report.joined} more joined"
    )

    def names(count: int) -> str:
        return f"{count} name{'' if count == 1 else 's'}"

    # "Kept" and its groups are counted after the merge, like the groups that are left.
    merged = report.merged_away
    print(
        f"parents: {report.proposals} proposed at cut {report.parents_cut:.3f}, "
        f"{report.parents} kept with {report.parent_groups} groups, "
        f"{report.answers_differ} with two different answers; "
        f"{merged} group{'' if merged == 1 else 's'} merged away, {report.groups_left} left; "
        f"{names(report.parent_names_shared)} shared by {report.parents_sharing} parents, "
        f"{names(report.group_names_shared)} shared by {report.groups_sharing} groups"
    )
    measures, checks = report.measures, report.checks

    def mark(passed: bool) -> str:
        return "ok" if passed else "FAILED"

    print(
        f"items: {measures.items} with keywords; "
        f"with a group {measures.with_group_share:.1%} {mark(measures.enough_with_group(checks))}; "
        f"largest main group {measures.main_group_share:.1%} "
        f"{mark(measures.no_group_too_large(checks))}; "
        f"{measures.groups} groups {mark(measures.enough_groups(checks))}"
    )
    print(
        f"model calls: {report.calls} for ${report.cost_usd:.4f}, "
        f"{report.names_from_cache} names from the cache"
    )
    _print_billed(report.billed)
    failed = report.names_failed
    if failed:
        # The group is written with no name, and the next build asks again.
        print(
            "1 group has no name: its naming call failed"
            if failed == 1
            else f"{failed} groups have no name: their naming calls failed"
        )

    def not_judged(count: int, reason: str) -> str:
        return f"{count} proposal{' was' if count == 1 else 's were'} not judged: {reason}"

    if report.proposals_failed:
        # Such a proposal gives no parent and no merge, and the next build asks again.
        print(not_judged(report.proposals_failed, "a call failed"))
    if report.budget_exceeded:
        left = report.names_not_asked
        print(
            "stopped: the dollar ceiling for this run is spent — raise --max-usd to finish. "
            f"{left} group{' was' if left == 1 else 's were'} not asked for a name"
        )
    if report.proposals_not_asked:
        print(not_judged(report.proposals_not_asked, "the dollar ceiling"))


def _print_sweep_cuts(report: CutSweepReport) -> None:
    embedded = _embedded_note(
        report.embedded,
        report.device,
        report.embed_duration_s,
        note=" for this sweep and not stored",
    )
    print(f"keywords: {report.in_use} in use, {embedded}")
    if report.bad_reason is not None:
        print(f"stopped: {report.bad_reason}")
        return
    best = report.best
    for line in report.lines:
        grouping, measures = line.grouping, line.measures
        marker = "  <- most groups" if line.cut == best else ""
        print(
            f"cut {line.cut:.2f}: {grouping.groups} groups, "
            f"{grouping.head_inside} of {grouping.head} head keywords inside, "
            f"{grouping.joined} more joined, "
            f"items with a group {measures.with_group_share:.1%}, "
            f"largest main group {measures.main_group_share:.1%}{marker}"
        )


# ----------------------------------------------------------------------------- cluster


async def cmd_cluster_sample(schema: str | None, round_number: int) -> int:
    """Draw the pairs the owner labels, and write the sample file (ADR-165).

    It reads the schema and writes one file. No model is called and no table is written.
    A sample file that exists is never overwritten.
    """
    config = ClusteringConfig.load()
    label = EmbedderConfig.load().label
    draw = {1: sample_round1, 2: sample_round2, 3: sample_round3, 4: sample_round4}[round_number]
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            report = await draw(session, config, label)
    except (SampleExists, SampleRefused) as exc:
        # An expected answer, not a fault: one line, no traceback. Round 2 is refused
        # while a pair of round 1 has no label, and with too many `unsure`.
        print(exc)
        return 1
    _print_sample(report)
    return 0 if report.written else 1


def _print_sample(report: SampleReport) -> None:
    print(
        f"{report.items} item(s) with a vector under {report.label}, "
        f"{report.without_vector} without"
    )
    if report.rough is not None:
        # Round 2: the two rough values of round 1 say where its pairs are drawn.
        _print_rough(report.rough)
    if report.gone:
        print(f"{report.gone} label(s) left out: their item is not in the schema")
    # Per stratum: the pairs that were taken, of the pairs that exist.
    for stratum in report.drawn:
        line = f"{stratum.stratum}: {len(stratum.taken)} of {stratum.exist}"
        if len(stratum.taken) < stratum.quota:
            line += f", short of {stratum.quota}"
        print(line)
    if report.written:
        print(f"\n{report.pairs} pair(s) -> {report.path}")
    else:
        print("\nno pair was found, and no file was written")


def _print_rough(rough: RoughValues) -> None:
    print(f"c_high {rough.c_high:.2f}, c_low {rough.c_low:.2f}")
    if rough.high_at_limit:
        print(
            "c_high is at its limit of 0.90: band_0.90 or band_0.95 has more than one label "
            "that is not same, or no label"
        )


async def cmd_cluster_study(
    schema: str | None, arbiters: bool, max_usd: Decimal | None, stories: bool = False
) -> int:
    """Print what the labels say about the thresholds and the arbiter (ADR-171).

    It reads the gold file and the schema. Without ``--arbiters`` no model is asked and no
    provider is built. With it each candidate answers every labelled pair once, and each
    call has its ``llm_calls`` row. No cluster is written and no setting is changed.
    """
    config = ClusteringConfig.load()
    label = EmbedderConfig.load().label
    routing = Routing.load()
    provider, transport = (
        build_llm_provider(routing, DEFAULT_CONCURRENCY) if arbiters else (None, None)
    )
    try:
        async with session_scope() as session:
            if schema:
                await prepare_schema(session, schema)
            if stories:
                story_report = await StoryStudy(
                    session,
                    provider,
                    config,
                    label,
                    routing=routing,
                    arbiters=arbiters,
                    max_usd=max_usd,
                ).run()
                _print_story_study(story_report)
                return 0
            report = await Study(
                session,
                provider,
                config,
                label,
                routing=routing,
                arbiters=arbiters,
                max_usd=max_usd,
            ).run()
    except GoldFileInvalid as exc:
        print(exc)
        return 1
    finally:
        if transport is not None:
            await transport.aclose()
    _print_study(report)
    return 0 if report.ok else 1


def _story_score_line(score: StoryScore) -> str:
    return (
        f"wrong yes {score.wrong.shown()}; found story {score.found_story.shown()}, "
        f"without the Yandex list {score.found_story_unlisted.shown()}; "
        f"found same {score.found_same.shown()}"
    )


def _print_story_study(report: StoryStudyReport) -> None:
    """The story study (``stories-and-events.md``, "The story study"): every rate with its
    count and its 95% interval, per round and per band, never over both rounds."""
    rounds = "; ".join(
        f"round {number}: {tally.same} same, {tally.story} story, {tally.different} "
        f"different, {tally.unsure} unsure"
        for number, tally in sorted(report.rounds.items())
    )
    print(f"labels in {report.label}: {rounds}; {report.gone} whose items are not in the schema")
    print(f"Yandex list: {report.listed} pairs, {report.listed_not_story} of them no longer story")
    print(
        "story_floor: the story labels under it, which step 4 never asks; the story questions "
        "a replay of the schema would ask, at most"
    )
    for line in report.floors:
        lost = ", ".join(
            f"round {number} {line.lost[number]} of {line.story[number]}"
            for number in sorted(line.lost)
        )
        print(
            f"  {line.floor:.2f}: lost {lost}; {line.questions} questions, "
            f"{line.per_item:.2f} an item, {line.month_calls:,} a month at full scale"
        )
    if not report.candidates:
        print("no candidate was asked: add --arbiters")
        return
    print('candidates: a "yes" is right on same and story, and wrong on different')
    for candidate in report.candidates:
        per_call = candidate.per_call_usd
        seconds = candidate.seconds_per_call
        priced = "no paid call" if per_call is None else f"${per_call:.6f} a call"
        timed = "" if seconds is None else f", {seconds:.1f} s a call"
        print(
            f"{candidate.stage} ({candidate.model}): {candidate.asked} asked, "
            f"{candidate.from_cache} from the cache, {candidate.failed} failed, "
            f"{candidate.not_asked} not asked; {priced}{timed}"
        )
        for number, score in sorted(candidate.rounds.items()):
            print(f"  round {number}: {_story_score_line(score)}")
            for (round_number, band), found in sorted(candidate.bands.items()):
                if round_number == number:
                    print(f"    {band_name(band)}: {_story_score_line(found)}")
        months = [
            month_of_questions(candidate, line, report.concurrency)
            for line in (report.floors[-1], report.floors[0])
        ]
        costs = [cost for cost, _share in months]
        shares = [share for _cost, share in months]
        if costs[0] is not None and costs[1] is not None:
            print(
                f"  a month at full scale, floor {report.floors[-1].floor:.2f} to "
                f"{report.floors[0].floor:.2f}: ${costs[0]:,.0f} to ${costs[1]:,.0f}"
                + (
                    ""
                    if shares[0] is None or shares[1] is None
                    else f", {shares[0]:.0%} to {shares[1]:.0%} of the month with "
                    f"{report.concurrency} in flight"
                )
            )
    print(f"model calls: ${report.cost_usd:.4f}")
    _print_billed(report.billed)
    if report.budget_exceeded:
        print("stopped asking: the dollar ceiling for this run is spent — raise --max-usd")


def _study_row(line: StudyLine) -> str:
    labels = line.labels
    return (
        f"{line.name:<15}{line.exist:>6}{labels.labelled:>9}{labels.same:>6}{labels.story:>7}"
        f"{labels.different:>11}{labels.unsure:>8}  {labels.shown()}"
    )


def _print_study(report: StudyReport) -> None:
    rounds = ", ".join(
        f"round {number}: {found.labelled} with {found.unsure} unsure"
        for number, found in sorted(report.rounds.items())
    )
    print(
        f"labels: {report.labels} pair(s) under {report.label}" + (f"; {rounds}" if rounds else "")
    )
    if report.gone:
        print(f"{report.gone} label(s) left out: their item is not in the schema")
    # Every rate is printed with its labels and its 95% interval (the Wilson interval).
    print(
        f"\n{'two channels':<15}{'exist':>6}{'labelled':>9}{'same':>6}{'story':>7}"
        f"{'different':>11}{'unsure':>8}  same rate"
    )
    for line in (*report.bands, *report.gaps):
        print(_study_row(line))
    print("a band under 0.70 counts pairs with no link signal only")
    for line in report.strata:
        print(_study_row(line))
    if report.rough is not None:
        print()
        _print_rough(report.rough)
    if report.high is not None:
        _print_proposals(report)
    if report.candidates:
        _print_candidates(report)
    print("\nstop rules:")
    for rule, fired in report.rules:
        print(f"  {'FAILED' if fired else 'ok':<7}{rule}")
    if not report.ok:
        print("a stop rule fired: stop and report, do not tune")


def _print_proposals(report: StudyReport) -> None:
    high = report.high
    assert high is not None
    errors = high.behind.judged - high.behind.same
    if high.value is None:
        print(
            f"\nt_high: no proposal. All high labels: {high.every.shown()}; "
            f"those 0.05 higher: {high.upper.shown()}; the rate asked for is {T_HIGH_RATE:.2f}"
        )
        return
    print(
        f"\nt_high: the proposal is {high.value:.2f}. High labels behind it: "
        f"{high.behind.shown()}, {errors} not same"
    )
    print(
        "for information, close pairs of both rounds in the same range: "
        f"{report.high_both_rounds.shown()}"
    )
    for line in report.high_bands:
        print(f"  {line.name}, close pairs of both rounds: {line.labels.shown()}")
    print("no band above the proposal is shown to be cleaner than a band under it")

    print(f"\n{'t_low':<7}{'to the arbiter':>15}  the band just under it")
    for low in report.low:
        band = "no band" if low.band is None else f"{low.band.name}: {low.band.labels.shown()}"
        print(f"{low.value:<7.2f}{low.to_arbiter:>15}  {band}")
        for candidate in report.candidates:
            per_call = candidate.billed_per_call
            if per_call is not None:
                print(f"{'':<24}{candidate.stage}: ${per_call * low.to_arbiter:.4f}")
    print("the calls of the weakest-pair check are not in these numbers")
    if report.t_low is None:
        print("t_low: no proposal, as no band has a label")
    elif report.t_low_is_fallback:
        print(
            f"t_low: the proposal is {report.t_low:.2f}, the lower edge of the lowest labelled "
            "band: real pairs exist at the bottom of what was labelled"
        )
    else:
        print(f"t_low: the proposal is {report.t_low:.2f}")


def _score_text(score: SetScore) -> str:
    return (
        f"{score.yes} yes, wrong merges {score.wrong_story} story and "
        f"{score.wrong_different} different; found {score.found} of {score.same} same"
    )


def _totals_text(found: Tally) -> str:
    return (
        f"{found.judged} pair(s): {found.same} same, {found.story} story, "
        f"{found.different} different"
    )


def _billed_text(candidate: CandidateScore) -> str:
    per_call = candidate.billed_per_call
    if per_call is None:
        return "billed cost of a call not known"
    where = "" if candidate.calls else ", from llm_calls"
    return f"${per_call:.6f} a call as billed{where}"


def _print_candidates(report: StudyReport) -> None:
    print("\nthe sets, labelled pairs by label; a pair labelled unsure is asked of no candidate")
    for name, found in report.totals.items():
        print(f"  {name}: {_totals_text(found)}")
    print("\nthe candidates, on the same labelled pairs; counts, not the precision of a build")
    print("a decision candidate is counted at the cut 0.5 here, so the proposal is not the best")
    print("line of all tables")
    for candidate in report.candidates:
        state = "" if candidate.measured else "  NOT MEASURED"
        print(
            f"{candidate.stage} ({candidate.model}): {candidate.pairs} pair(s), "
            f"{candidate.failed} failed, {candidate.not_asked} not asked, "
            f"{_billed_text(candidate)}{state}"
        )
        for name, score in candidate.sets.items():
            print(f"  {name}: {_score_text(score)}")
        if candidate.api == DECISIONS:
            # The dated release that answered, so a change during the run shows (ADR-177).
            print(f"  models that answered: {candidate.models_shown}")
        if candidate.never_proposed is not None:
            print(f"  never the proposal: {candidate.never_proposed}")
    if report.candidate is None:
        print("proposal among the candidates: none")
    else:
        print(f"proposal among the candidates: {report.candidate}")
    _print_decision_tables(report)
    print(f"\nmodel calls for ${report.cost_usd:.4f}")
    _print_billed(report.billed)
    if report.budget_exceeded:
        print("stopped asking: the dollar ceiling for this run is spent — raise --max-usd")


def _print_decision_tables(report: StudyReport) -> None:
    """The line of stability, the table of cuts, the two-model mode and the story table.

    Printed for the decision candidates that are measured, and for information only
    (ADR-180, ADR-181).
    """
    if not report.cuts:
        return
    by_stage = {candidate.stage: candidate for candidate in report.candidates}
    print("\nstability: the same question a second time; every other table uses the first answer")
    for stage, found in report.stability.items():
        candidate = by_stage[stage]
        print(
            f"  {stage}: {found.pairs} pair(s) with two answers, {found.changed} change side "
            f"at 0.5, largest difference {found.largest:.4f}, mean {found.mean:.4f}; "
            f"{candidate.second_failed} failed, {candidate.second_not_asked} not asked"
        )

    print("\nthe table of cuts, for information; it names no best cut")
    for stage, lines in report.cuts.items():
        print(f"  {stage}:")
        for line in lines:
            print(f"    {line.cut:.2f}  {SET_UNDER}: {_score_text(line.under)}")
            print(f"          {SET_ALL}: {_score_text(line.every)}")

    print("\nthe two-model mode, for information; the mix is never the proposal")
    if report.second_model is None:
        print("no chat candidate can be the second model, so the table is not printed")
    else:
        print(f"second model: {report.second_model}, which answers the pairs in the middle")
        for stage, mixes in report.mixes.items():
            print(f"  {stage}:")
            for mix in mixes:
                rough = "not known" if mix.rough_usd is None else f"${mix.rough_usd:.4f}"
                print(
                    f"    middle {mix.low:.2f} to {mix.high:.2f}: {mix.middle} labelled pair(s) "
                    f"in the middle, {mix.left_out} left out, rough cost of a build {rough}"
                )
                print(f"      {SET_UNDER}: {_score_text(mix.under)}")
                print(f"      {SET_ALL}: {_score_text(mix.every)}")
        print(
            "the share in the middle is counted on labelled pairs from the proposed t_low to "
            "the proposed t_high,"
        )
        print("and the labelled pairs are not a random sample of the pairs of a build")

    print('\nthe question "the same story?", for phase 6; nothing in phase 5 reads it')
    print("a yes is right on same and story, and wrong on different")
    for stage, stories in report.stories.items():
        candidate = by_stage[stage]
        print(f"  {stage}: {candidate.story_failed} failed, {candidate.story_not_asked} not asked")
        for story in stories:
            print(
                f"    {story.cut:.2f}: {story.yes} yes; wrong {story.wrong} of {story.different} "
                f"different; found {story.found_story} of {story.story} story and "
                f"{story.found_same} of {story.same} same"
            )


def cmd_cluster_label() -> int:
    """Ask the owner about each pair that has no label yet (ADR-166).

    It reads the sample files and the gold file, and no database. Each answer is written
    to the gold file at once.
    """
    try:
        samples = read_samples()
        if not samples:
            print("no sample file holds a pair: run `cluster sample --round 1` first")
            return 1
        report = label_pairs(samples, gold_path(), ask=input, show=print)
    except GoldFileInvalid as exc:
        print(exc)
        return 1
    if not report.rounds:
        print("every round is labelled: there is no pair to ask about")
        return 0
    print()
    for count in report.rounds:
        print(
            f"round {count.round}: {count.labelled} of {count.total} pairs have a label, "
            f"{count.left} left"
        )
    return 0


def month(value: str) -> str:
    """A calendar month as ``YYYY-MM``, for ``--month``."""
    try:
        datetime.strptime(value, "%Y-%m")
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a month as YYYY-MM: {value!r}") from None
    return value


async def cmd_cluster_run(
    schema: str | None, *, replay: bool, dry_run: bool, max_usd: Decimal | None
) -> int:
    """``cluster add``, and ``cluster build`` as a replay (ADR-193).

    A run changes no item. With ``--dry-run`` nothing is written and no model is asked, so
    no provider is built at all. A scratch schema with posts and no table ``stories`` is
    refused before anything is read (ADR-174, ADR-192).
    """
    config = ClusteringConfig.load()
    label = EmbedderConfig.load().label
    routing = Routing.load()
    provider, transport = (
        (None, None) if dry_run else build_llm_provider(routing, DEFAULT_CONCURRENCY)
    )
    try:
        async with session_scope() as session:
            if schema:
                refused = await stories_refusal(session, schema)
                if refused is not None:
                    print(refused)
                    return 1
                await prepare_schema(session, schema)
            run = ClusterRun(session, provider, config, label, routing=routing, max_usd=max_usd)
            report = await (run.replay if replay else run.add)(dry_run=dry_run)
    except BuildRefused as exc:
        # An expected answer, not a fault: one line, no traceback. Nothing was asked and
        # nothing was written.
        print(exc)
        return 1
    finally:
        if transport is not None:
            await transport.aclose()
    _print_cluster_run(report)
    return 0 if report.ok else 1


async def cmd_cluster_recheck(schema: str | None, month: str, max_usd: Decimal | None) -> int:
    """The monthly check of one month by hand (ADR-195). With ``merge_stage`` empty it is
    off, and the command refuses with one line before a provider is built."""
    config = ClusteringConfig.load()
    if config.merge_stage is None:
        print("the monthly check is off: merge_stage of configs/clustering.yaml is empty (ADR-195)")
        return 1
    label = EmbedderConfig.load().label
    routing = Routing.load()
    provider, transport = build_llm_provider(routing, DEFAULT_CONCURRENCY)
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    try:
        async with session_scope() as session:
            if schema:
                refused = await stories_refusal(session, schema)
                if refused is not None:
                    print(refused)
                    return 1
                await prepare_schema(session, schema)
            run = ClusterRun(session, provider, config, label, routing=routing, max_usd=max_usd)
            report = await run.recheck(start)
    except BuildRefused as exc:
        print(exc)
        return 1
    finally:
        await transport.aclose()
    _print_checks(report)
    kinds = ", ".join(f"{kind} {report.kind_calls.get(kind, 0)}" for kind in QUESTION_KINDS)
    print(
        f"model calls: {report.calls} for ${report.cost_usd:.4f}, {report.from_cache} from "
        f"the cache ({kinds})"
    )
    print(f"no answer: {report.failed} failed, {report.not_asked} not asked")
    if report.check_stopped is not None:
        print(f"stopped: {report.check_stopped}; run it again to ask the rest")
    _print_billed(report.billed)
    return 0 if report.ok else 1


def _duration(seconds: float) -> str:
    """``4.2s``, ``3m 05s`` or ``2h 14m 09s``."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    hours, rest = divmod(round(seconds), 3600)
    minutes, whole = divmod(rest, 60)
    return f"{hours}h {minutes:02d}m {whole:02d}s" if hours else f"{minutes}m {whole:02d}s"


def _arbiter_text(report: ClusterReport) -> str:
    """The arbiter in brackets: the links among its joins, and its cut or its zone."""
    text = f"{report.link} through a link"
    if report.cut is not None:
        text += f"; cut {report.cut:.2f}"
    if report.middle_stage is not None:
        text += (
            f"; zone {report.middle_low:.2f} to {report.middle_high:.2f}; second model: "
            f"{report.middle} in the middle, {report.fallback} after a failed first call"
        )
    return text


def _story_text(report: ClusterReport) -> str:
    """The story question in brackets, while it is on."""
    if report.story_stage is None or report.story_floor is None:
        return ""
    return f" (story question: {report.story_stage}, floor {report.story_floor:.2f})"


def _print_checks(report: ClusterReport) -> None:
    """One line per monthly check of the run, or why there is none (ADR-195)."""
    if not report.checking:
        print("monthly check: off, merge_stage is empty")
        return
    if not report.checks:
        print("monthly check: no whole month passed")
    for check in report.checks:
        print(
            f"monthly check {check.month}: {check.looked_at} stories looked at, "
            f"{check.merged} merges, {check.reopened} reopened"
        )


def _print_cluster_run(report: ClusterReport) -> None:
    if report.dry_run:
        _print_cluster_dry_run(report)
        return
    stop = report.stopped_at
    if stop is None:
        stopped = "none"
    else:
        error = "" if stop.error is None else f" ({stop.error})"
        stopped = (
            f"news {stop.news_id} of {stop.published_at.astimezone(UTC):%Y-%m-%d %H:%M} UTC, "
            f"{stop.reason}{error}; {report.left} item(s) left for the next run"
        )
    print(
        f"items: {report.settled} settled, {report.without_vector} without a vector; "
        f"stopped at {stopped}"
    )
    if report.replay_reason is not None:
        print(f"the run turned into a replay: {report.replay_reason}")
    print(
        f"events: {report.free} joined free (vector), {report.forward} by forward, "
        f"{report.arbiter} by the arbiter ({_arbiter_text(report)}), "
        f"{report.guard_stopped} stopped by the guard"
    )
    print(
        f"bridges: {report.bridge_questions} questions, {report.bridge_merged} events merged, "
        f"{report.bridge_guard_stopped} stopped by the guard"
    )
    print(
        f"stories: {report.new_events_in_story} new events in an existing story, "
        f"{report.new_stories} new stories; {report.closed} stories closed{_story_text(report)}"
    )
    _print_checks(report)
    kinds = ", ".join(f"{kind} {report.kind_calls.get(kind, 0)}" for kind in QUESTION_KINDS)
    print(
        f"model calls: {report.calls} for ${report.cost_usd:.4f}, {report.from_cache} from "
        f"the cache ({kinds}); {report.ahead_unused} asked ahead and not needed"
    )
    two = report.middle_stage is not None
    if two:
        for stage in (report.stage, report.middle_stage):
            calls = report.stages.get(str(stage), StageCalls())
            print(
                f"  {stage}: {calls.calls} for ${calls.cost_usd:.4f}, "
                f"{calls.from_cache} from the cache"
            )
        print(
            f"no answer: {report.failed} failed, {report.not_asked} not asked at the first "
            f"model; {report.second_failed} failed, {report.second_not_asked} not asked "
            "at the second"
        )
    else:
        print(f"no answer: {report.failed} failed, {report.not_asked} not asked")
    _print_billed(report.billed)
    if two:
        print(
            f"time: {_duration(report.seconds)}; asking the first model "
            f"{_duration(report.first_seconds)}, the second {_duration(report.second_seconds)}"
        )
    else:
        print(f"time: {_duration(report.seconds)}")
    if report.marked:
        print(f"items with a mark: {len(report.marked)}, each its own story")
        for marked in report.marked:
            print(
                f"  news {marked.news_id}: failed in {marked.failed_runs} runs, "
                f"last: {marked.last_error or 'no error'}"
            )
    else:
        print("items with a mark: none")
    if report.budget_exceeded:
        print("stopped asking: the dollar ceiling for this run is spent — raise --max-usd")


def _priced(per_call: Decimal, measured: int, stage: str) -> str:
    """Where the cost of one call of a dry run comes from."""
    if measured:
        return (
            f"at ${per_call:.6f} a call: the mean of {measured} paid calls of {stage} in llm_calls"
        )
    return f"from the price table: no paid call of {stage} is in llm_calls"


def _not_priced(per_call: Decimal, measured: int) -> bool:
    """No paid call to measure and nothing from the price table: $0 would be a guess."""
    return not measured and not per_call


def _cost(amount: Decimal, per_call: Decimal, measured: int, stage: str) -> str:
    """The price part of a line of a dry run: an amount, or "not priced" and why
    (ADR-217)."""
    if _not_priced(per_call, measured):
        return (
            f", not priced: no paid call of {stage} is in llm_calls, "
            "and the price table gives $0 a call"
        )
    return f" for ${amount:.4f}, {_priced(per_call, measured, stage)}"


def _print_cluster_dry_run(report: ClusterReport) -> None:
    print(
        f"items: {report.items} to settle, {report.with_candidate} with a candidate in the "
        "arbiter range; nothing was asked or written"
    )
    if report.replay_reason is not None:
        print(f"the run would turn into a replay: {report.replay_reason}")
    kinds = ", ".join(f"{kind} {report.questions.get(kind, 0)}" for kind in QUESTION_KINDS)
    print(
        f"questions: {kinds}; {report.ahead} asked ahead, {report.ahead_unused} of them not needed"
    )
    unpriced: list[str] = []
    first = report.per_call_usd * report.new_first
    if _not_priced(report.per_call_usd, report.measured_calls):
        unpriced.append(report.stage)
    print(
        f"first model: {report.cached_first} answers in the cache, {report.new_first} calls "
        f"to make{_cost(first, report.per_call_usd, report.measured_calls, report.stage)}"
    )
    if report.thinks and not report.measured_calls:
        print(f"{report.stage} thinks, and its thinking tokens are not in this estimate")
    if report.middle_stage is not None:
        zone = f"the zone {report.middle_low:.2f} to {report.middle_high:.2f}"
        second_priced = _priced(
            report.second_per_call_usd, report.second_measured_calls, str(report.middle_stage)
        )
        if report.share is None or report.second_estimate_usd is None:
            unpriced.append(str(report.middle_stage))
            print("middle share: not known: no first answer is in the cache")
            print(f"second model: not priced, as the share is not known; {second_priced}")
        else:
            print(
                f"middle share: {report.share:.1%} in {zone}, of the {report.share_answers} "
                "first answers in the cache"
            )
            if _not_priced(report.second_per_call_usd, report.second_measured_calls):
                unpriced.append(str(report.middle_stage))
            second_cost = _cost(
                report.second_estimate_usd,
                report.second_per_call_usd,
                report.second_measured_calls,
                str(report.middle_stage),
            )
            print(
                f"second model: {report.new_second} calls to make after a cached first answer, "
                f"and {report.share:.1%} of the {report.new_first} new first calls"
                f"{second_cost}"
            )
        if report.second_thinks and not report.second_measured_calls:
            print(f"{report.middle_stage} thinks, and its thinking tokens are not in this estimate")
    if report.story_stage is not None:
        if _not_priced(report.story_per_call_usd, report.story_measured_calls):
            unpriced.append(report.story_stage)
        story_cost = _cost(
            report.story_estimate_usd,
            report.story_per_call_usd,
            report.story_measured_calls,
            report.story_stage,
        )
        print(
            f"story and merge questions: {report.story_cached} answers in the cache, "
            f"{report.story_new} calls to make{story_cost}"
        )
        if report.story_thinks and not report.story_measured_calls:
            print(f"{report.story_stage} thinks, and its thinking tokens are not in this estimate")
    if unpriced:
        print(f"estimated cost: ${report.estimate_usd:.4f}, without {', '.join(unpriced)}")
    else:
        print(f"estimated cost: ${report.estimate_usd:.4f}")
    story = (
        "the story and merge questions are off"
        if report.story_stage is None
        else 'the story questions after a "no" it took are counted, and those of a story '
        'a "yes" would bring come on top'
    )
    print(
        'an answer the cache does not hold was taken as "no": the bridge questions after the '
        'joins it found are counted; the guard questions a "yes" would bring, and the bridge '
        f"questions of a join it would bring, come on top; {story}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meshbowl")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("seed-channels", help="load configs/channels.yaml into the database")

    sweep = commands.add_parser("sweep", help="fetch the newest page of every active channel")
    sweep.add_argument("--channel", action="append", dest="channels", metavar="USERNAME")
    sweep.add_argument(
        "--pages",
        type=int,
        default=1,
        help="max pages per channel in each pass: new posts, then saved gaps (default 1)",
    )
    sweep.add_argument(
        "--backfill", action="store_true", help="use the slower overnight rate (ADR-029)"
    )

    corpus = commands.add_parser("corpus", help="frozen corpus snapshots (phase 2)")
    corpus_commands = corpus.add_subparsers(dest="corpus_command", required=True)
    capture = corpus_commands.add_parser(
        "capture", help="crawl a window into eval/corpus/<id>/, writing files only"
    )
    capture.add_argument(
        "--from",
        dest="window_from",
        type=date.fromisoformat,
        metavar="DATE",
        help="first UTC day of the window (default: 14 complete days before today)",
    )
    capture.add_argument(
        "--to",
        dest="window_to",
        type=date.fromisoformat,
        metavar="DATE",
        help="last UTC day of the window, inclusive",
    )
    capture.add_argument(
        "--channel",
        action="append",
        dest="channels",
        metavar="USERNAME",
        help="capture only this channel; repeatable. Aliases resolve to the canonical name",
    )

    load = corpus_commands.add_parser(
        "load", help="insert a snapshot's posts.jsonl into a database; no network"
    )
    load.add_argument("snapshot_id", metavar="ID", help="snapshot directory under eval/corpus/")
    load.add_argument(
        "--schema",
        metavar="NAME",
        help="load into this scratch schema instead of the configured database (ADR-039)",
    )

    verify = corpus_commands.add_parser(
        "verify", help="re-parse raw/ and compare it to the committed posts.jsonl"
    )
    verify.add_argument("snapshot_id", metavar="ID", help="snapshot directory under eval/corpus/")

    facets = commands.add_parser("facets", help="the facet vocabulary (phase 3)")
    facets_commands = facets.add_subparsers(dest="facets_command", required=True)
    facets_seed = facets_commands.add_parser(
        "seed", help="load configs/facets.yaml into facets, facet_values and tag_aliases"
    )
    facets_seed.add_argument(
        "--schema",
        metavar="NAME",
        help="seed into this scratch schema instead of the configured database (ADR-039)",
    )

    canon = commands.add_parser("canon", help="the canonicalizer (phase 3)")
    canon_commands = canon.add_subparsers(dest="canon_command", required=True)

    canon_run = canon_commands.add_parser(
        "run", help="turn stored posts into news items; no network for posts"
    )
    canon_run.add_argument(
        "--schema",
        metavar="NAME",
        help="run against this scratch schema instead of the configured database (ADR-039)",
    )
    canon_run.add_argument(
        "--channel",
        action="append",
        dest="channels",
        metavar="USERNAME",
        help="canonicalize only this channel; repeatable. Leaves every other channel alone",
    )
    canon_run.add_argument("--limit", type=int, metavar="N", help="stop after N posts")
    canon_run.add_argument(
        "--concurrency",
        type=int,
        default=DEFAULT_CONCURRENCY,
        metavar="N",
        help=f"model calls in flight (default {DEFAULT_CONCURRENCY})",
    )
    canon_run.add_argument(
        "--max-usd",
        type=Decimal,
        metavar="X",
        help="stop once this much has been spent (default: budget.max_usd_per_run)",
    )
    canon_run.add_argument(
        "--refresh",
        action="store_true",
        help="re-canonicalize posts that already have news rows",
    )
    canon_run.add_argument(
        "--dry-run",
        action="store_true",
        help="count and price the posts it would call, calling nothing",
    )

    canon_export = canon_commands.add_parser(
        "export", help="write the news layer as JSONL, sorted and byte-stable"
    )
    canon_export.add_argument(
        "--schema",
        metavar="NAME",
        help="export from this scratch schema instead of the configured database (ADR-039)",
    )
    canon_export.add_argument(
        "--out", type=Path, metavar="PATH", help="write here instead of eval/exports/news.jsonl"
    )

    canon_probe = canon_commands.add_parser(
        "probe", help="ask three other configurations about the posts that failed a gate"
    )
    canon_probe.add_argument(
        "--schema",
        metavar="NAME",
        help="read the gates from this scratch schema instead of the configured database",
    )
    canon_probe.add_argument("--limit", type=int, metavar="N", help="stop after N gate posts")
    canon_probe.add_argument(
        "--max-usd",
        type=Decimal,
        metavar="X",
        help="stop once this much has been spent (default: budget.max_usd_per_run)",
    )
    canon_probe.add_argument(
        "--out",
        type=Path,
        metavar="PATH",
        help="write here instead of eval/probes/<snapshot>_<date>.jsonl",
    )

    embed = commands.add_parser("embed", help="the embedder (phase 4)")
    embed_commands = embed.add_subparsers(dest="embed_command", required=True)
    embed_run = embed_commands.add_parser(
        "run", help="give news items their vectors; local model, no network per item"
    )
    embed_run.add_argument(
        "--schema",
        metavar="NAME",
        help="run against this scratch schema instead of the configured database (ADR-039)",
    )
    embed_run.add_argument(
        "--channel",
        action="append",
        dest="channels",
        metavar="USERNAME",
        help="embed only this channel's items; repeatable. Leaves every other channel alone",
    )
    embed_run.add_argument("--limit", type=int, metavar="N", help="stop after N items")
    embed_run.add_argument(
        "--refresh",
        action="store_true",
        help="embed items that already have a vector on the configured model",
    )

    keywords = commands.add_parser("keywords", help="keywords and their groups (phase 3)")
    keywords_commands = keywords.add_subparsers(dest="keywords_command", required=True)
    keywords_build = keywords_commands.add_parser(
        "build", help="compute the groups of keywords from nothing; reads no post"
    )
    keywords_build.add_argument(
        "--schema",
        metavar="NAME",
        help="run against this scratch schema instead of the configured database (ADR-039)",
    )
    keywords_build.add_argument(
        "--max-usd",
        type=Decimal,
        metavar="X",
        help="start no model call once this much is spent (default: budget.max_usd_per_run)",
    )
    keywords_build.add_argument(
        "--sweep",
        action="store_true",
        help="print what each cut from 0.50 to 0.95 would give; writes nothing, asks nothing",
    )

    cluster = commands.add_parser("cluster", help="clusters of one happening (phase 5)")
    cluster_commands = cluster.add_subparsers(dest="cluster_command", required=True)
    cluster_sample = cluster_commands.add_parser(
        "sample", help="draw the pairs to label into eval/gold/; calls no model, writes no table"
    )
    cluster_sample.add_argument(
        "--schema",
        metavar="NAME",
        help="read this scratch schema instead of the configured database (ADR-039)",
    )
    cluster_sample.add_argument(
        "--round",
        dest="round_number",
        type=int,
        choices=(1, 2, 3, 4),
        required=True,
        help="the round of labels the sample is for; rounds 3 and 4 are about stories "
        "(ADR-194, ADR-202)",
    )
    cluster_commands.add_parser(
        "label", help="answer the pairs that have no label yet; reads no database"
    )
    cluster_study = cluster_commands.add_parser(
        "study", help="print what the labels say about the thresholds; writes no cluster"
    )
    cluster_study.add_argument(
        "--schema",
        metavar="NAME",
        help="read this scratch schema instead of the configured database (ADR-039)",
    )
    cluster_study.add_argument(
        "--arbiters",
        action="store_true",
        help="also ask the seven candidate models about every labelled pair",
    )
    cluster_study.add_argument(
        "--stories",
        action="store_true",
        help="read the labels of rounds 3 and 4 against the story question; with --arbiters "
        "also ask its three candidates",
    )
    cluster_study.add_argument(
        "--max-usd",
        type=Decimal,
        metavar="X",
        help="start no model call once this much is spent (default: budget.max_usd_per_run)",
    )
    for name, help_text in (
        ("add", "settle the items that are in no event into events and stories"),
        ("build", "replay: delete every story and event of the schema and settle every item"),
    ):
        command = cluster_commands.add_parser(name, help=help_text)
        command.add_argument(
            "--schema",
            metavar="NAME",
            help="run against this scratch schema instead of the configured database (ADR-039)",
        )
        command.add_argument(
            "--dry-run",
            action="store_true",
            help="settle with the answers of the cache and price the rest; asks and writes nothing",
        )
        command.add_argument(
            "--max-usd",
            type=Decimal,
            metavar="X",
            help="start no model call once this much is spent (default: budget.max_usd_per_run)",
        )
    cluster_recheck = cluster_commands.add_parser(
        "recheck",
        help="run the monthly check of one month by hand (off while merge_stage is empty)",
    )
    cluster_recheck.add_argument(
        "--schema",
        metavar="NAME",
        help="run against this scratch schema instead of the configured database (ADR-039)",
    )
    cluster_recheck.add_argument(
        "--month", required=True, type=month, metavar="YYYY-MM", help="the calendar month, UTC"
    )
    cluster_recheck.add_argument(
        "--max-usd",
        type=Decimal,
        metavar="X",
        help="start no model call once this much is spent (default: budget.max_usd_per_run)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    stdout = sys.stdout
    if isinstance(stdout, io.TextIOWrapper):
        # A sentence can hold a character the output cannot show, such as Cyrillic in a
        # cp1252 file of a background run. It must not end the command (ADR-220).
        stdout.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)

    async def run() -> int:
        try:
            if args.command == "seed-channels":
                return await cmd_seed_channels()
            if args.command == "corpus":
                if args.corpus_command == "capture":
                    return await cmd_corpus_capture(args.window_from, args.window_to, args.channels)
                if args.corpus_command == "load":
                    return await cmd_corpus_load(args.snapshot_id, args.schema)
                return await cmd_corpus_verify(args.snapshot_id)
            if args.command == "facets":
                return await cmd_facets_seed(args.schema)
            if args.command == "canon":
                if args.canon_command == "run":
                    return await cmd_canon_run(
                        args.schema,
                        args.channels,
                        args.limit,
                        args.concurrency,
                        args.max_usd,
                        args.refresh,
                        args.dry_run,
                    )
                if args.canon_command == "probe":
                    return await cmd_canon_probe(args.schema, args.limit, args.max_usd, args.out)
                return await cmd_canon_export(args.schema, args.out)
            if args.command == "embed":
                return await cmd_embed_run(args.schema, args.channels, args.limit, args.refresh)
            if args.command == "keywords":
                return await cmd_keywords_build(args.schema, args.max_usd, args.sweep)
            if args.command == "cluster":
                if args.cluster_command == "sample":
                    return await cmd_cluster_sample(args.schema, args.round_number)
                if args.cluster_command == "study":
                    return await cmd_cluster_study(
                        args.schema, args.arbiters, args.max_usd, args.stories
                    )
                if args.cluster_command in ("add", "build"):
                    return await cmd_cluster_run(
                        args.schema,
                        replay=args.cluster_command == "build",
                        dry_run=args.dry_run,
                        max_usd=args.max_usd,
                    )
                if args.cluster_command == "recheck":
                    return await cmd_cluster_recheck(args.schema, args.month, args.max_usd)
                return cmd_cluster_label()
            return await cmd_sweep(args.channels, args.pages, args.backfill)
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
