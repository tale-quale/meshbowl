"""`embed run` against the committed fixture snapshot.

Every test of the stage uses `FakeEmbedder`: a deterministic unit vector derived from the
text. Those tests need no `torch` and run in the normal suite. The one test that loads the
real model is at the bottom, carries the marker `model`, and runs only with
`uv run pytest -m model` (ADR-104).

These tests use `committing_session`, not `session`, because the run commits once per
batch on purpose. That is the behaviour under test, not an accident of it.

The snapshot holds 19 posts across two channels, and each post gets one news item here.
With a batch size of 4 that is five batches, the last one short.
"""

from __future__ import annotations

import hashlib
import math
import re
import subprocess
import sys
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
import yaml
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

import meshbowl.pipeline.embedder as embedder_module
from meshbowl.cli import _print_embed, build_parser, cmd_embed_run
from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import Channel, News, Post
from meshbowl.llm.routing import CONFIG_PATH
from meshbowl.pipeline.canon import export_news
from meshbowl.pipeline.corpus import CORPUS_ROOT, Snapshot, load_snapshot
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
    items_in_scope,
    unusable_reason,
)
from tests.conftest import FAKE_EMBEDDER_LABEL, FakeEmbedder, fake_vector

FIXTURE_SNAPSHOT = "fixture_2026-09-21_2026-09-24"
FIXTURE_ITEMS = 19
EXPLOITEX_ITEMS = 7

#: Four items a batch, so 19 items are five batches and a failure can sit in the third.
BATCH = 4
CONFIG = EmbedderConfig(model="fake/embedder", revision="0123456789abcdef0123", batch_size=BATCH)

#: What `configs/models.yaml` pins. `cmd_embed_run` reads the real file.
REAL_LABEL = "Qwen/Qwen3-Embedding-0.6B@97b0c614be4d"
LOADING_LINE = f"loading {REAL_LABEL} (the first run downloads about 1.2 GB)"

FIRST = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 10, 4, 13, 0, tzinfo=UTC)


# ----------------------------------------------------------------------------- fixtures


def sentence_of(number: int) -> str:
    return f"Событие номер {number} произошло."


@pytest_asyncio.fixture
async def items(committing_session: AsyncSession) -> AsyncSession:
    """The fixture snapshot with one news item per post, none of them embedded."""
    await load_snapshot(committing_session, Snapshot(CORPUS_ROOT / FIXTURE_SNAPSHOT))
    post_ids = (await committing_session.execute(select(Post.id).order_by(Post.id))).scalars().all()
    committing_session.add_all(
        [
            News(
                post_id=post_id,
                idx=0,
                canonical_sentence=sentence_of(number),
                content_sha256=hashlib.sha256(sentence_of(number).encode("utf-8")).hexdigest(),
                created_at=FIRST,
            )
            for number, post_id in enumerate(post_ids)
        ]
    )
    await committing_session.commit()
    return committing_session


class Loader:
    """The function `Embed` is given. Counts how often the stage asked for the model."""

    def __init__(self, embedder: Embedder | None = None) -> None:
        self.embedder = embedder or FakeEmbedder()
        self.calls = 0

    def __call__(self) -> Embedder:
        self.calls += 1
        return self.embedder


def stage(
    session: AsyncSession,
    load: Callable[[], Embedder] | None = None,
    *,
    config: EmbedderConfig = CONFIG,
    now: datetime = FIRST,
) -> Embed:
    return Embed(session, config, load or Loader(), now=now)


async def stored(session: AsyncSession) -> list[Any]:
    """Every item in `news.id` order: id, sentence, vector, label, moment."""
    rows = await session.execute(
        select(
            News.id,
            News.canonical_sentence,
            News.embedding,
            News.embedding_model,
            News.embedded_at,
        ).order_by(News.id)
    )
    return list(rows.all())


async def embedded_ids(session: AsyncSession) -> list[int]:
    return [row.id for row in await stored(session) if row.embedding is not None]


async def all_ids(session: AsyncSession) -> list[int]:
    return list((await session.execute(select(News.id).order_by(News.id))).scalars().all())


async def ids_of_channel(session: AsyncSession, username: str) -> list[int]:
    rows = await session.execute(
        select(News.id)
        .join(Post, Post.id == News.post_id)
        .join(Channel, Channel.id == Post.channel_id)
        .where(Channel.username == username)
        .order_by(News.id)
    )
    return list(rows.scalars().all())


async def give_vectors(
    session: AsyncSession, label: str | None, ids: Sequence[int] | None = None
) -> None:
    """Store a vector under `label` directly, as an earlier run on that model would have."""
    statement = update(News).values(
        embedding=fake_vector("an earlier model"), embedding_model=label, embedded_at=FIRST
    )
    if ids is not None:
        statement = statement.where(News.id.in_(list(ids)))
    await session.execute(statement)
    await session.commit()


# -------------------------------------------------------------------------------- config


def test_the_committed_config_pins_the_revision_and_builds_the_label() -> None:
    config = EmbedderConfig.load()

    assert config.model == "Qwen/Qwen3-Embedding-0.6B"
    assert config.revision == "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
    assert config.label == REAL_LABEL
    assert (config.dim, config.batch_size, config.max_tokens) == (EMBEDDING_DIM, 32, 512)
    assert config.device == "auto"


def test_the_committed_config_has_no_normalize_key() -> None:
    """The code always normalizes, so the key had one legal value (ADR-101)."""
    block = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))["embedder"]

    assert "normalize" not in block


def write_config(tmp_path: Path, block: dict[str, Any]) -> Path:
    path = tmp_path / "models.yaml"
    path.write_text(yaml.safe_dump({"embedder": block}), encoding="utf-8")
    return path


def test_a_dim_that_differs_from_the_column_fails_at_config_load(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"model": "m", "revision": "r" * 40, "dim": 768})

    with pytest.raises(ValueError, match="768"):
        EmbedderConfig.load(path)


def test_a_config_without_a_revision_fails_at_config_load(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"model": "m", "dim": EMBEDDING_DIM})

    with pytest.raises(ValueError, match="revision"):
        EmbedderConfig.load(path)


def test_a_batch_size_below_one_fails_at_config_load(tmp_path: Path) -> None:
    path = write_config(tmp_path, {"model": "m", "revision": "r" * 40, "batch_size": 0})

    with pytest.raises(ValueError, match="batch_size"):
        EmbedderConfig.load(path)


async def test_embed_run_with_a_wrong_dim_fails_before_it_opens_a_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_config(tmp_path, {"model": "m", "revision": "r" * 40, "dim": 768})
    monkeypatch.setattr(embedder_module, "CONFIG_PATH", path)

    def never() -> None:
        raise AssertionError("the config must fail before anything else is touched")

    monkeypatch.setattr("meshbowl.cli.session_scope", never)
    monkeypatch.setattr("meshbowl.cli.load_embedder", lambda config: never())

    with pytest.raises(ValueError, match="768"):
        await cmd_embed_run(None, None, None, False)


# --------------------------------------------------------------------------------- scope


async def test_an_item_with_no_vector_is_embedded_with_the_label_and_the_moment(
    items: AsyncSession,
) -> None:
    fake = FakeEmbedder()
    report = await stage(items, Loader(fake)).run()

    assert (report.items, report.embedded, report.ok) == (FIXTURE_ITEMS, FIXTURE_ITEMS, True)
    assert (report.label, report.device) == (FAKE_EMBEDDER_LABEL, "cpu")
    rows = await stored(items)
    assert len(rows) == FIXTURE_ITEMS
    for row in rows:
        # float32 in the column, so the stored numbers are close, not equal.
        assert list(row.embedding) == pytest.approx(fake_vector(row.canonical_sentence), abs=1e-6)
        assert row.embedding_model == FAKE_EMBEDDER_LABEL
        assert row.embedded_at == FIRST


async def test_the_model_gets_the_sentences_in_id_order_and_in_batches(
    items: AsyncSession,
) -> None:
    fake = FakeEmbedder()
    await stage(items, Loader(fake)).run()

    sentences = [row.canonical_sentence for row in await stored(items)]
    assert [len(batch) for batch in fake.batches] == [4, 4, 4, 4, 3]
    assert [text for batch in fake.batches for text in batch] == sentences


async def test_a_vector_on_another_label_is_in_scope(items: AsyncSession) -> None:
    await give_vectors(items, "another/model@000000000000")

    report = await stage(items, now=LATER).run()

    assert (report.items, report.embedded) == (FIXTURE_ITEMS, FIXTURE_ITEMS)
    assert {row.embedding_model for row in await stored(items)} == {FAKE_EMBEDDER_LABEL}
    assert {row.embedded_at for row in await stored(items)} == {LATER}


async def test_a_vector_with_no_label_is_in_scope(items: AsyncSession) -> None:
    """`IS DISTINCT FROM`, not `!=`: a null label would slip past an inequality."""
    ids = await all_ids(items)
    await give_vectors(items, FAKE_EMBEDDER_LABEL)
    await give_vectors(items, None, ids[:3])

    scope = await items_in_scope(items, FAKE_EMBEDDER_LABEL)
    report = await stage(items, now=LATER).run()

    assert [item.id for item in scope] == ids[:3]
    assert (report.items, report.embedded) == (3, 3)
    assert {row.embedding_model for row in await stored(items)} == {FAKE_EMBEDDER_LABEL}


async def test_a_refresh_takes_every_item_and_ends(items: AsyncSession) -> None:
    await stage(items).run()
    fake = FakeEmbedder()

    report = await stage(items, Loader(fake), now=LATER).run(refresh=True)

    assert (report.items, report.embedded) == (FIXTURE_ITEMS, FIXTURE_ITEMS)
    # Five batches and no more: the list was read once, so the rows the run has just
    # written do not come back into it.
    assert len(fake.batches) == 5
    assert {row.embedded_at for row in await stored(items)} == {LATER}


async def test_a_channel_run_leaves_the_other_channel_alone(items: AsyncSession) -> None:
    exploitex = await ids_of_channel(items, "exploitex")
    assert len(exploitex) == EXPLOITEX_ITEMS

    report = await stage(items).run(["exploitex"])

    assert (report.items, report.embedded) == (EXPLOITEX_ITEMS, EXPLOITEX_ITEMS)
    assert await embedded_ids(items) == exploitex


async def test_a_limit_takes_the_first_items_in_id_order(items: AsyncSession) -> None:
    report = await stage(items).run(limit=5)

    assert (report.items, report.embedded) == (5, 5)
    assert await embedded_ids(items) == (await all_ids(items))[:5]


# ------------------------------------------------------------------------------- re-runs


async def test_a_second_run_embeds_nothing_and_never_asks_for_the_embedder(
    items: AsyncSession,
) -> None:
    await stage(items).run()
    loader = Loader()

    report = await stage(items, loader, now=LATER).run()

    assert (report.items, report.embedded, report.device, report.ok) == (0, 0, None, True)
    assert loader.calls == 0
    # No row was written: every moment is still the first run's.
    assert {row.embedded_at for row in await stored(items)} == {FIRST}


class FailingEmbedder(FakeEmbedder):
    """Works for `good` batches, then raises, as a model that ran out of memory would."""

    def __init__(self, good: int) -> None:
        super().__init__()
        self._good = good

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if len(self.batches) == self._good:
            raise RuntimeError("out of memory")
        return super().embed(texts)


async def test_a_failure_on_the_third_batch_keeps_two_batches_and_the_next_run_does_the_rest(
    items: AsyncSession,
) -> None:
    ids = await all_ids(items)

    with pytest.raises(RuntimeError, match="out of memory"):
        await stage(items, Loader(FailingEmbedder(good=2))).run()
    # What `session_scope` does when the command dies: the committed batches survive it.
    await items.rollback()

    assert await embedded_ids(items) == ids[: 2 * BATCH]

    fake = FakeEmbedder()
    report = await stage(items, Loader(fake), now=LATER).run()

    assert (report.items, report.embedded) == (FIXTURE_ITEMS - 2 * BATCH, FIXTURE_ITEMS - 2 * BATCH)
    assert await embedded_ids(items) == ids
    rows = await stored(items)
    assert {row.embedded_at for row in rows[: 2 * BATCH]} == {FIRST}
    assert {row.embedded_at for row in rows[2 * BATCH :]} == {LATER}


async def test_a_row_deleted_between_the_read_and_the_write_is_skipped_and_not_counted(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = await all_ids(items)
    doomed = ids[5]

    async def scope_then_delete(session: AsyncSession, *args: Any, **kwargs: Any) -> list[Any]:
        """The real scope, and then a `canon run` deletes one of its rows."""
        scope = await items_in_scope(session, *args, **kwargs)
        await session.execute(delete(News).where(News.id == doomed))
        await session.commit()
        return scope

    monkeypatch.setattr(embedder_module, "items_in_scope", scope_then_delete)

    report = await stage(items).run()

    assert (report.items, report.embedded, report.ok) == (FIXTURE_ITEMS, FIXTURE_ITEMS - 1, True)
    assert await embedded_ids(items) == [news_id for news_id in ids if news_id != doomed]


# --------------------------------------------------------------------------- bad vectors


def shorter(vector: list[float]) -> list[float]:
    return vector[:-1]


def with_nan(vector: list[float]) -> list[float]:
    return [math.nan, *vector[1:]]


def with_infinity(vector: list[float]) -> list[float]:
    return [math.inf, *vector[1:]]


def too_long(vector: list[float]) -> list[float]:
    return [number * 1.01 for number in vector]


def all_zero(vector: list[float]) -> list[float]:
    return [0.0 for _ in vector]


class SpoilingEmbedder(FakeEmbedder):
    """A good embedder whose second batch holds one vector that went wrong."""

    def __init__(self, spoil: Callable[[list[float]], list[float]], label: str) -> None:
        super().__init__(label)
        self._spoil = spoil

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = super().embed(texts)
        if len(self.batches) == 2:
            # Not the first of its batch: the good vectors before it must not be written.
            vectors[2] = self._spoil(vectors[2])
        return vectors


@pytest.mark.parametrize(
    ("spoil", "reason"),
    [
        (shorter, "a vector has 1023 numbers, not 1024"),
        (with_nan, "a vector holds a number that is not finite"),
        (with_infinity, "a vector holds a number that is not finite"),
        (too_long, "a vector has length 1.0100, not 1"),
        (all_zero, "a vector has length 0.0000, not 1"),
    ],
    ids=["wrong size", "nan", "infinity", "too long", "all zero"],
)
async def test_a_bad_vector_stops_the_run_and_writes_nothing_of_its_batch(
    items: AsyncSession, spoil: Callable[[list[float]], list[float]], reason: str
) -> None:
    ids = await all_ids(items)
    fake = SpoilingEmbedder(spoil, FAKE_EMBEDDER_LABEL)

    report = await stage(items, Loader(fake)).run()

    assert not report.ok
    assert report.bad_batch == tuple(ids[BATCH : 2 * BATCH])
    assert report.bad_reason == reason
    assert (report.items, report.embedded) == (FIXTURE_ITEMS, BATCH)
    # The first batch stays, the bad one wrote nothing, and no third batch was asked for.
    assert await embedded_ids(items) == ids[:BATCH]
    assert len(fake.batches) == 2


def test_a_batch_with_a_missing_vector_is_unusable() -> None:
    vectors = [fake_vector("a"), fake_vector("b")]

    assert unusable_reason(vectors, expected=3) == "2 vectors for 3 sentences"
    assert unusable_reason(vectors, expected=2) is None


@pytest.mark.parametrize(("scale", "usable"), [(1.0005, True), (0.9995, True), (1.002, False)])
def test_a_length_within_a_thousandth_of_one_is_usable(scale: float, usable: bool) -> None:
    vector = [number * scale for number in fake_vector("a")]

    assert (unusable_reason([vector], expected=1) is None) is usable


# --------------------------------------------------------------------------------- clock


async def test_the_clock_starts_after_the_model_is_loaded(items: AsyncSession) -> None:
    moment = [0.0]

    class TimedEmbedder(FakeEmbedder):
        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            moment[0] += 2.0
            return super().embed(texts)

    def slow_load() -> Embedder:
        moment[0] += 600.0
        return TimedEmbedder()

    report = await Embed(items, CONFIG, slow_load, clock=lambda: moment[0]).run()

    # Five batches of two seconds. The ten minutes of loading are not in it.
    assert report.duration_s == pytest.approx(10.0)
    assert report.items_per_s == pytest.approx(FIXTURE_ITEMS / 10.0)


async def test_an_embedder_on_another_label_is_refused(items: AsyncSession) -> None:
    """Rows written under another label would stay in scope for ever."""
    with pytest.raises(ValueError, match="another/model"):
        await stage(items, Loader(FakeEmbedder("another/model@000000000000"))).run()

    assert await embedded_ids(items) == []


# -------------------------------------------------------------------------------- totals


async def test_the_totals_count_vectors_on_another_model_a_missing_label_included(
    items: AsyncSession,
) -> None:
    ids = await all_ids(items)
    await give_vectors(items, FAKE_EMBEDDER_LABEL, ids[:6])
    await give_vectors(items, "another/model@000000000000", ids[6:10])
    await give_vectors(items, None, ids[10:11])

    totals = await embed_totals(items, FAKE_EMBEDDER_LABEL)

    assert totals == EmbedTotals(items=FIXTURE_ITEMS, with_vector=11, other_model=5)


async def test_embedding_a_schema_leaves_its_export_bytes_unchanged(items: AsyncSession) -> None:
    """`canon export` writes a fixed list of fields, and no vector is among them (ADR-103)."""
    before = await export_news(items)

    await stage(items).run()

    assert before.count(b"\n") == FIXTURE_ITEMS
    assert await export_news(items) == before


# --------------------------------------------------------------------------- the command


def run_command_over(
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    load: Callable[[EmbedderConfig], Embedder] | None = None,
) -> None:
    """Point `cmd_embed_run` at the test session and a fake embedder."""

    @asynccontextmanager
    async def scope() -> AsyncIterator[AsyncSession]:
        yield session

    monkeypatch.setattr("meshbowl.cli.session_scope", scope)
    monkeypatch.setattr(
        "meshbowl.cli.load_embedder", load or (lambda config: FakeEmbedder(config.label))
    )


async def embed_run(
    capsys: pytest.CaptureFixture[str],
    *,
    channels: list[str] | None = None,
    limit: int | None = None,
    refresh: bool = False,
    exit_code: int = 0,
) -> list[str]:
    """Run the command and return the lines it printed."""
    assert await cmd_embed_run(None, channels, limit, refresh) == exit_code
    return capsys.readouterr().out.splitlines()


async def test_the_command_prints_the_loading_line_and_the_two_report_lines(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_command_over(items, monkeypatch)

    lines = await embed_run(capsys)

    assert len(lines) == 3
    assert lines[0] == LOADING_LINE
    assert re.fullmatch(
        rf"19 item\(s\): 19 embedded, {re.escape(REAL_LABEL)} on cpu, \d+s \(\d+\.\d items/s\)",
        lines[1],
    )
    assert lines[2] == "schema total: 19 items, 19 with a vector, 0 on another model"
    assert {row.embedding_model for row in await stored(items)} == {REAL_LABEL}


async def test_with_nothing_in_scope_the_command_loads_no_model_and_exits_zero(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_command_over(items, monkeypatch)
    await embed_run(capsys)

    def never(config: EmbedderConfig) -> Embedder:
        raise AssertionError("nothing is in scope, so no model may be loaded")

    monkeypatch.setattr("meshbowl.cli.load_embedder", never)
    lines = await embed_run(capsys)

    assert lines == [
        "0 item(s): nothing to embed",
        "schema total: 19 items, 19 with a vector, 0 on another model",
    ]


async def test_a_channel_run_prints_the_totals_of_every_channel(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_command_over(items, monkeypatch)

    lines = await embed_run(capsys, channels=["exploitex"])

    assert lines[1].startswith("7 item(s): 7 embedded, ")
    assert lines[2] == "schema total: 19 items, 7 with a vector, 0 on another model"


async def test_a_limited_run_prints_what_is_left_on_another_model(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    await give_vectors(items, "another/model@000000000000")
    run_command_over(items, monkeypatch)

    lines = await embed_run(capsys, limit=4)

    assert lines[1].startswith("4 item(s): 4 embedded, ")
    assert lines[2] == "schema total: 19 items, 19 with a vector, 15 on another model"


async def test_a_missing_extra_is_one_line_and_exit_code_one(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The loader is replaced. Nothing here hides an installed package (ADR-104)."""

    def unavailable(config: EmbedderConfig) -> Embedder:
        raise EmbedderUnavailable

    run_command_over(items, monkeypatch, unavailable)

    lines = await embed_run(capsys, exit_code=1)

    assert lines == [LOADING_LINE, "the embedder needs the `embed` extra: uv sync --extra embed"]
    assert await embedded_ids(items) == []


async def test_a_model_that_does_not_load_is_one_line_and_exit_code_one(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(config: EmbedderConfig) -> Embedder:
        raise EmbedderLoadFailed(config.label, "no such revision")

    run_command_over(items, monkeypatch, broken)

    lines = await embed_run(capsys, exit_code=1)

    assert lines == [LOADING_LINE, f"could not load {REAL_LABEL}: no such revision"]


async def test_a_bad_vector_is_exit_code_one_and_the_message_names_the_batch(
    items: AsyncSession, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ids = await all_ids(items)

    class FirstVectorBad(FakeEmbedder):
        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            vectors = super().embed(texts)
            vectors[0] = with_nan(vectors[0])
            return vectors

    run_command_over(items, monkeypatch, lambda config: FirstVectorBad(config.label))

    lines = await embed_run(capsys, exit_code=1)

    assert lines[1].startswith("19 item(s): 0 embedded, ")
    assert lines[2] == "schema total: 19 items, 0 with a vector, 0 on another model"
    named = ", ".join(str(news_id) for news_id in ids)
    assert lines[3] == (
        "stopped: a vector holds a number that is not finite; "
        f"nothing of that batch was written. Its news.id values: {named}"
    )


def test_the_report_lines_read_as_the_design_shows_them(
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = EmbedReport(label=REAL_LABEL, items=1593, embedded=1593, device="cpu", duration_s=84.0)

    _print_embed(report, EmbedTotals(items=1593, with_vector=1593, other_model=0))

    assert capsys.readouterr().out.splitlines() == [
        f"1593 item(s): 1593 embedded, {REAL_LABEL} on cpu, 84s (19.0 items/s)",
        "schema total: 1593 items, 1593 with a vector, 0 on another model",
    ]


def test_the_parser_takes_the_four_options_of_embed_run() -> None:
    args = build_parser().parse_args(
        ["embed", "run", "--schema", "canon_v4", "--channel", "kod_ru", "--limit", "10"]
    )

    assert (args.command, args.embed_command) == ("embed", "run")
    assert (args.schema, args.channels, args.limit, args.refresh) == (
        "canon_v4",
        ["kod_ru"],
        10,
        False,
    )
    assert build_parser().parse_args(["embed", "run", "--refresh"]).refresh is True


# ------------------------------------------------------------------- the real embedder


class StubModel:
    """What `SentenceTransformerEmbedder` holds, without the library behind it."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def encode(self, sentences: list[str], **options: Any) -> list[list[float]]:
        self.calls.append((sentences, options))
        return [[1, 0], [0, 1]]


def test_the_real_embedder_always_normalizes_and_returns_plain_floats() -> None:
    model = StubModel()
    embedder = SentenceTransformerEmbedder(EmbedderConfig.load(), model, "cpu")

    vectors = embedder.embed(("a", "b"))

    assert vectors == [[1.0, 0.0], [0.0, 1.0]]
    assert all(type(number) is float for vector in vectors for number in vector)
    assert (embedder.label, embedder.device) == (REAL_LABEL, "cpu")
    ((sentences, options),) = model.calls
    assert sentences == ["a", "b"]
    assert options["normalize_embeddings"] is True
    assert options["batch_size"] == 32
    assert "prompt" not in options and "prompt_name" not in options


def test_the_real_embedder_puts_an_instruction_in_front_of_each_text() -> None:
    """`keywords build` passes one: the model reads it, then the keyword (ADR-129)."""
    model = StubModel()
    embedder = SentenceTransformerEmbedder(EmbedderConfig.load(), model, "cpu")

    embedder.embed(("a", "b"), instruction="Instruct: name the area\nQuery: ")

    ((sentences, options),) = model.calls
    assert sentences == ["Instruct: name the area\nQuery: a", "Instruct: name the area\nQuery: b"]
    assert "prompt" not in options and "prompt_name" not in options


async def test_embed_run_passes_no_instruction(items: AsyncSession) -> None:
    """A sentence goes to the model alone, so the vectors of `embed run` do not change."""
    fake = FakeEmbedder(CONFIG.label)

    await stage(items, Loader(fake)).run()

    assert len(fake.batches) == 5
    assert fake.instructions == [None] * 5


def test_importing_the_command_imports_neither_torch_nor_sentence_transformers() -> None:
    """In a fresh interpreter, so no other test's imports can hide a module-level one."""
    probe = (
        "import sys, meshbowl.cli, meshbowl.pipeline.embedder; "
        "sys.exit(int('torch' in sys.modules or 'sentence_transformers' in sys.modules))"
    )

    assert subprocess.run([sys.executable, "-c", probe], check=False).returncode == 0


# ------------------------------------------------------------------------ the real model

SENTENCE_A = "OpenAI выпустила модель GPT-5 для всех пользователей ChatGPT."
SENTENCE_B = "Компания OpenAI открыла доступ к GPT-5 всем пользователям ChatGPT."
SENTENCE_C = "Центробанк России повысил ключевую ставку до 18 процентов."
#: Far longer than A, so A is padded when the two share a batch.
SENTENCE_D = " ".join([SENTENCE_B, SENTENCE_C] * 5)

PARAPHRASE_MARGIN = 0.15
SAME_VECTOR = 0.999


def cosine(left: Sequence[float], right: Sequence[float]) -> float:
    """The dot product: both vectors are already of length 1."""
    return sum(a * b for a, b in zip(left, right, strict=True))


@pytest.mark.model
@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_the_real_model_tells_a_paraphrase_from_another_event_and_ignores_its_batch() -> None:
    """The two things a fake cannot check (ADR-104). Runs with `uv run pytest -m model`.

    It loads the pinned revision from the local cache and never downloads. Without the
    `embed` extra or without the cached model it fails; it does not skip.
    """
    embedder = SentenceTransformerEmbedder.load(EmbedderConfig.load(), local_files_only=True)

    a, b, c = embedder.embed([SENTENCE_A, SENTENCE_B, SENTENCE_C])
    for vector in (a, b, c):
        assert unusable_reason([vector], expected=1) is None

    # The vectors mean something.
    assert cosine(a, b) - cosine(a, c) >= PARAPHRASE_MARGIN

    # A sentence gets the same vector alone and in a batch. This model reads the vector
    # from the last token, so a wrong padding setting shifts every short sentence of a
    # mixed batch, and nothing crashes.
    (alone,) = embedder.embed([SENTENCE_A])
    in_batch, _long = embedder.embed([SENTENCE_A, SENTENCE_D])
    assert cosine(alone, in_batch) >= SAME_VECTOR
