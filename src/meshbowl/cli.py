"""Command entry point: ``python -m meshbowl.cli <command>``.

The same invocation the compose file documents for the ``app`` service. Workers
are started explicitly rather than by a default command, so this is the one place
that knows how to wire an adapter, a session and a collector together.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

import structlog

from meshbowl.config import get_settings
from meshbowl.db.session import dispose_engine, session_scope
from meshbowl.pipeline.collector import Collector, SweepReport, seed_channels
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
    limits = ScrapeLimits.load()
    adapter = build_adapter(limits, backfill=backfill)
    try:
        async with session_scope() as session:
            collector = Collector(adapter, session, max_pages=pages)
            report = await collector.sweep(channels or None)
    finally:
        await adapter.aclose()
    _print_sweep(report)
    return 1 if report.failed else 0


def _print_sweep(report: SweepReport) -> None:
    for result in report.channels:
        status = result.skipped or result.error or ",".join(result.throttle_signals) or "ok"
        name = result.canonical or result.requested
        alias = f" (as {result.requested})" if result.canonical != result.requested else ""
        print(
            f"{name}{alias}: {result.pages} page(s), {result.posts_seen} posts, "
            f"+{result.inserted} new, ~{result.updated} updated  [{status}]"
        )
    elapsed = (report.finished_at or report.started_at) - report.started_at
    print(
        f"\n{len(report.channels)} channels, {report.pages} pages, "
        f"+{report.inserted} new posts, ~{report.updated} updated, "
        f"{len(report.failed)} failed, {elapsed.total_seconds():.0f}s"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="meshbowl")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("seed-channels", help="load configs/channels.yaml into the database")

    sweep = commands.add_parser("sweep", help="fetch the newest page of every active channel")
    sweep.add_argument("--channel", action="append", dest="channels", metavar="USERNAME")
    sweep.add_argument("--pages", type=int, default=1, help="max pages per channel (default 1)")
    sweep.add_argument(
        "--backfill", action="store_true", help="use the slower overnight rate (ADR-029)"
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)

    async def run() -> int:
        try:
            if args.command == "seed-channels":
                return await cmd_seed_channels()
            return await cmd_sweep(args.channels, args.pages, args.backfill)
        finally:
            await dispose_engine()

    return asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
