"""Shared test helpers.

The ``t.me/s`` fixtures are the parser's regression suite: 16 pages captured on
2026-09-24, one per supplied username, stored gzipped as the exact bytes fetched
so a parser change can be replayed against them (ADR-036).

Database tests run against a *separate* database, ``<db>_test``, created on
demand. The dev database holds the real crawled corpus, and a suite that asserts
"14 channels" must not be reading it — nor be able to damage it.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from meshbowl.config import get_settings
from meshbowl.db.base import Base
from meshbowl.db.models import Channel  # noqa: F401  (import registers all tables)

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "tme"

#: Usernames as supplied, in the casing Telegram was asked for.
TME_FIXTURES = tuple(
    sorted(p.name.removesuffix("_page1.html.gz") for p in FIXTURE_DIR.glob("*.html.gz"))
)


def load_fixture(username: str) -> str:
    path = FIXTURE_DIR / f"{username}_page1.html.gz"
    return gzip.decompress(path.read_bytes()).decode("utf-8")


@pytest.fixture(scope="session")
def probe_meta() -> dict[str, dict]:
    """The measurements taken while capturing the fixtures, keyed by username.

    Every field is either asserted by ``test_fixture_parses_against_probe_measurements``
    or capture provenance no test may rely on -- ``status``, ``ms`` and ``bytes``
    (ADR-047). There is no third category: a value nothing checks goes silently wrong.

    Most counts came from the capture probe rather than from our parser, so they are
    an independent expectation. ``fwd`` is the exception: it keys on the same forward
    container class the parser keys on, which makes it a consistency check. It catches
    a parser change; it would not catch Telegram renaming the class.
    """
    raw = json.loads((FIXTURE_DIR / "_probe_meta.json").read_text(encoding="utf-8"))
    return {entry["channel"]: entry for entry in raw}


# ----------------------------------------------------------------------------- database


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    """Create ``<db>_test`` and its schema once, and hand back its async URL.

    Set up with the sync driver on purpose: creating a database needs AUTOCOMMIT on
    a maintenance connection, and doing it synchronously keeps this out of every
    event-loop-scoping question the async fixtures would otherwise raise.
    """
    settings = get_settings()
    name = f"{settings.postgres_db}_test"
    admin_url = settings.sync_database_url.rsplit("/", 1)[0] + "/postgres"

    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{name}"'))
    except Exception as exc:  # pragma: no cover - environment, not behaviour
        pytest.skip(f"postgres unavailable ({type(exc).__name__}); run `docker compose up -d`")
    finally:
        admin.dispose()

    sync_url = settings.sync_database_url.rsplit("/", 1)[0] + f"/{name}"
    engine = create_engine(sync_url)
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            Base.metadata.create_all(connection)
    finally:
        engine.dispose()

    yield settings.database_url.rsplit("/", 1)[0] + f"/{name}"


@pytest_asyncio.fixture
async def session(test_database_url: str) -> AsyncIterator[AsyncSession]:
    """A session inside a transaction that is always rolled back.

    Nothing a test writes survives it, so order does not matter and a failing test
    cannot poison the next one.
    """
    engine = create_async_engine(test_database_url)
    connection = await engine.connect()
    transaction = await connection.begin()
    try:
        async with AsyncSession(bind=connection, expire_on_commit=False) as bound:
            yield bound
    finally:
        await transaction.rollback()
        await connection.close()
        await engine.dispose()
