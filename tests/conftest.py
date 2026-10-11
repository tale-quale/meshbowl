"""Shared test helpers.

The ``t.me/s`` fixtures are the parser's regression suite: 16 pages captured on
2026-09-24, one per supplied username, stored gzipped as the exact bytes fetched
so a parser change can be replayed against them (ADR-036).

Database tests run against a *separate* database, ``<db>_test``, dropped and
recreated every session: ``create_all`` never alters an existing table, so a
database kept between runs goes stale after a schema change (ADR-075). The dev
database holds the real crawled corpus, and a suite that asserts "14 channels"
must not be reading it — nor be able to damage it.

``FakeProvider`` lives here for the same reason the fixtures do: it is the LLM
layer's regression harness, and every stage from the canonicalizer onward needs
one. No test in this repository calls a real model.

``FakeEmbedder`` is the same idea for vectors: every stage from clustering onward reads
them, and none of its tests should need ``torch``. The one test that loads the real
embedding model carries the marker ``model`` and runs on request only (ADR-104).
"""

from __future__ import annotations

import gzip
import json
import math
import random
from collections.abc import AsyncIterator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from meshbowl.config import EMBEDDING_DIM, get_settings
from meshbowl.db.base import Base
from meshbowl.db.models import Channel  # noqa: F401  (import registers all tables)
from meshbowl.llm.base import (
    LLMRequest,
    LLMResult,
    LLMUsage,
    gather_completions,
    prompt_sha256,
)
from meshbowl.llm.routing import Routing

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
    """Drop and recreate ``<db>_test`` with its schema, and hand back its async URL.

    Recreated every session, because ``create_all`` never alters an existing table: a
    database that outlived a schema change would be silently stale (ADR-075). It is left
    behind after the run, so a failure can be inspected.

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
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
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


@pytest_asyncio.fixture
async def committing_session(test_database_url: str) -> AsyncIterator[AsyncSession]:
    """Like ``session``, but the code under test may call ``commit`` itself.

    ``canon run`` commits once per post on purpose (ADR-063), so a test of it cannot use
    a session whose whole point is that nothing is ever committed. ``create_savepoint``
    turns each of those commits into a savepoint release inside the outer transaction, so
    the code takes the path it takes in production and the rollback still leaves the next
    test a clean database.
    """
    engine = create_async_engine(test_database_url)
    connection = await engine.connect()
    transaction = await connection.begin()
    try:
        async with AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as bound:
            yield bound
    finally:
        await transaction.rollback()
        await connection.close()
        await engine.dispose()


# ---------------------------------------------------------------------------------- llm

#: Tokens a canned answer reports when the test does not care about the numbers.
FAKE_USAGE = LLMUsage(input_tokens=1_000, output_tokens=200, cached_tokens=0)


@dataclass(slots=True)
class FakeAnswer:
    """One canned reply, in the shape the provider would have produced it.

    ``content`` is the body as a model would return it -- a string, so a test can hand
    over something that fails the schema on purpose. ``raises`` stands for a transport
    that never answered.

    ``billed_usd`` is what OpenRouter billed. Left out, the bill equals the table cost,
    which is what a right price row gives. ``unbilled`` stands for an answer that carried
    no bill at all.

    ``paid_attempts`` is how many attempts ``usage`` and the bill are summed over. Left
    out, the reply is one answer.

    ``answered_model`` is the ``model`` field of the answer (ADR-177). Left out, the
    answer names none.
    """

    content: str = "{}"
    usage: LLMUsage = FAKE_USAGE
    provider: str | None = "DeepInfra"
    status: str = "ok"
    error: str | None = None
    raises: Exception | None = None
    billed_usd: Decimal | None = None
    unbilled: bool = False
    paid_attempts: int = 1
    answered_model: str | None = None


class FakeProvider:
    """An ``LLMProvider`` that counts calls and serves answers from a queue.

    Lives here rather than in one test module because every later stage will want it:
    the arbiter, the editor, the renderer and the query parser all call the same
    interface. It prices through the real :class:`Routing`, so a test that asserts a
    cost is asserting the arithmetic the production path uses.

    The queue is consumed in order and the last answer repeats once it runs out, which
    is what a test wanting "always the same reply" needs without writing a loop.
    """

    name = "fake"

    def __init__(
        self,
        answers: Sequence[FakeAnswer] | FakeAnswer | None = None,
        *,
        routing: Routing | None = None,
        concurrency: int = 8,
    ) -> None:
        if answers is None:
            answers = FakeAnswer()
        self.answers: list[FakeAnswer] = (
            [answers] if isinstance(answers, FakeAnswer) else list(answers)
        )
        self.routing = routing or Routing.load()
        self.requests: list[LLMRequest] = []
        self._concurrency = concurrency

    @property
    def calls(self) -> int:
        """How many requests actually reached this provider."""
        return len(self.requests)

    def _next(self) -> FakeAnswer:
        index = min(len(self.requests) - 1, len(self.answers) - 1)
        return self.answers[index]

    async def complete(self, request: LLMRequest) -> LLMResult:
        self.requests.append(request)
        answer = self._next()
        return self.result_for(request, answer)

    def result_for(self, request: LLMRequest, answer: FakeAnswer) -> LLMResult:
        """``answer`` as the result of ``request``, priced through the real routing."""
        if answer.raises is not None:
            raise answer.raises
        stage = self.routing.stage(request.stage)
        cost = self.routing.price(stage.model, answer.usage)
        billed = cost if answer.billed_usd is None else answer.billed_usd
        return LLMResult(
            stage=request.stage,
            content=answer.content,
            usage=answer.usage,
            model=stage.model,
            provider=answer.provider,
            latency_ms=1,
            from_cache=False,
            prompt_sha256=prompt_sha256(request),
            cost_usd=cost,
            status=answer.status,
            error=answer.error,
            billed_usd=None if answer.unbilled else billed,
            paid_attempts=answer.paid_attempts,
            answered_model=answer.answered_model,
        )

    async def complete_many(self, requests: Sequence[LLMRequest]) -> list[LLMResult]:
        return await gather_completions(self.complete, requests, self._concurrency)


# ----------------------------------------------------------------------------- embedder

FAKE_EMBEDDER_LABEL = "fake/embedder@0123456789ab"


def fake_vector(text: str) -> list[float]:
    """A unit vector of ``EMBEDDING_DIM`` numbers derived from the text and nothing else.

    The same text always gives the same vector, in any process: a string seed is hashed
    by ``random`` itself, not by the per-process ``hash``.
    """
    rng = random.Random(text)
    numbers = [rng.gauss(0.0, 1.0) for _ in range(EMBEDDING_DIM)]
    norm = math.sqrt(sum(number * number for number in numbers))
    return [number / norm for number in numbers]


class FakeEmbedder:
    """An ``Embedder`` that needs no model: one deterministic unit vector per text.

    It records every batch it was asked for, and the instruction that came with it, so a
    test can assert what reached the model and in which order.

    ``vectors`` sets the vector of a text by hand, so a test of the keyword groups can
    choose its similarities. A text that is not in it gets its derived vector. The
    instruction does not change a vector here: only the real model reads it.
    """

    def __init__(
        self,
        label: str = FAKE_EMBEDDER_LABEL,
        *,
        device: str = "cpu",
        vectors: Mapping[str, Sequence[float]] | None = None,
    ) -> None:
        self.label = label
        self.device = device
        self.vectors = dict(vectors or {})
        self.batches: list[list[str]] = []
        self.instructions: list[str | None] = []

    def embed(self, texts: Sequence[str], instruction: str | None = None) -> list[list[float]]:
        self.batches.append(list(texts))
        self.instructions.append(instruction)
        return [
            list(self.vectors[text]) if text in self.vectors else fake_vector(text)
            for text in texts
        ]
