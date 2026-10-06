"""The embedder: every news item gets a vector of its canonical sentence.

Design in ``docs/epics/embedder.md``; the decisions are ADR-016 and ADR-099 to ADR-104.

Five rules govern the stage, and each one is here because the quiet failure is worse
than the loud one.

**The label carries all that changes a vector.** ``news.embedding_model`` holds the model
and the first 12 characters of its pinned revision. Scope compares labels, so a new
revision puts every old row back in scope instead of leaving two kinds of vector in one
schema, which no query would show (ADR-101).

**The list of ids is read once.** The run works through that list and ends, so
``--refresh`` terminates, and a row a ``canon run`` deleted meanwhile is skipped and not
counted (ADR-100).

**One commit per batch.** A run that was interrupted keeps what it finished, and the
next plain run does the rest.

**A wrong vector stops the run.** It does not skip: a wrong vector in the database is
worse than a stopped run, and a model that returns one is not to be trusted with the
next batch. Nothing of that batch is written.

**The libraries stay optional.** ``sentence_transformers`` and ``torch`` are imported
inside :meth:`SentenceTransformerEmbedder.load` and nowhere else, and the loaded model is
annotated ``Any``, so ``mypy --strict`` reads this file the same with and without the
``embed`` extra.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from typing import Any, Protocol

import yaml
from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, Select, cast, column, func, or_, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.config import EMBEDDING_DIM
from meshbowl.db.models import Channel, News, Post
from meshbowl.llm.routing import CONFIG_PATH

EXTRA_COMMAND = "uv sync --extra embed"

#: How far a vector's length may be from 1 and still be stored. The model normalizes
#: in float32, which lands within about 1e-6; anything near this bound is not rounding.
NORM_TOLERANCE = 0.001

#: Characters of the revision that go into the label.
LABEL_REVISION_CHARS = 12


class EmbedderUnavailable(RuntimeError):
    """The ``embed`` extra is not installed, so there is no model to load."""

    def __init__(self) -> None:
        super().__init__(f"the embedder needs the `embed` extra: {EXTRA_COMMAND}")


class EmbedderLoadFailed(RuntimeError):
    """The libraries are there and the model still did not load."""

    def __init__(self, label: str, reason: str) -> None:
        super().__init__(f"could not load {label}: {reason}")


# ------------------------------------------------------------------------------ config


@dataclass(frozen=True, slots=True)
class EmbedderConfig:
    """The ``embedder:`` block of ``configs/models.yaml``."""

    model: str
    revision: str
    dim: int = EMBEDDING_DIM
    #: ``auto`` takes a GPU when ``torch`` can see one, else the CPU.
    device: str = "auto"
    batch_size: int = 32
    #: A guard against a runaway sentence. No corpus sentence comes near it.
    max_tokens: int = 512

    def __post_init__(self) -> None:
        # The column is ``vector(EMBEDDING_DIM)``, so another size could never be
        # stored. Failing here is before any model is loaded.
        if self.dim != EMBEDDING_DIM:
            raise ValueError(
                f"embedder dim is {self.dim}, and news.embedding holds {EMBEDDING_DIM} numbers"
            )
        if self.batch_size < 1:
            raise ValueError(f"embedder batch_size is {self.batch_size}; it must be at least 1")

    @classmethod
    def load(cls, path: Path | None = None) -> EmbedderConfig:
        raw = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8"))
        entry = raw.get("embedder")
        if not isinstance(entry, dict) or "model" not in entry or "revision" not in entry:
            raise ValueError("`embedder:` needs a `model` and a pinned `revision`")
        return cls(
            model=str(entry["model"]),
            revision=str(entry["revision"]),
            dim=int(entry.get("dim", EMBEDDING_DIM)),
            device=str(entry.get("device", "auto")),
            batch_size=int(entry.get("batch_size", 32)),
            max_tokens=int(entry.get("max_tokens", 512)),
        )

    @property
    def label(self) -> str:
        """What ``news.embedding_model`` holds: anything that changes a vector is in it."""
        return f"{self.model}@{self.revision[:LABEL_REVISION_CHARS]}"


# ---------------------------------------------------------------------------- embedder


class Embedder(Protocol):
    """Anything that turns sentences into unit vectors of ``EMBEDDING_DIM`` numbers."""

    @property
    def label(self) -> str: ...

    @property
    def device(self) -> str: ...

    def embed(self, texts: Sequence[str], instruction: str | None = None) -> list[list[float]]:
        """One unit vector per text. With an ``instruction`` the model reads it, then the text."""
        ...


class SentenceTransformerEmbedder:
    """The real one: the pinned revision, run locally through ``sentence-transformers``."""

    def __init__(self, config: EmbedderConfig, model: Any, device: str) -> None:
        self._config = config
        self._model = model
        self._device = device

    @classmethod
    def load(
        cls, config: EmbedderConfig, *, local_files_only: bool = False
    ) -> SentenceTransformerEmbedder:
        """Load the model. The first load downloads about 1.2 GB.

        The one place the two optional libraries are imported. ``local_files_only``
        is for the real-model test, which must never download (ADR-104).
        """
        try:
            import torch
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise EmbedderUnavailable from exc

        device = config.device
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        try:
            # ``Any`` on purpose: mypy sees real types with the extra and ``Any``
            # without it, and ``strict`` has to pass in both states (ADR-101).
            model: Any = SentenceTransformer(
                config.model,
                revision=config.revision,
                device=device,
                local_files_only=local_files_only,
            )
        except Exception as exc:
            raise EmbedderLoadFailed(config.label, _one_line(exc)) from exc
        # The weights are stored as bfloat16, and the library loads them as stored. In
        # that precision a "normalized" vector came back with length 0.9984 to 1.0016,
        # which the check before a write refuses, and the CPU ran 4.6 times slower.
        # Measured 2026-10-05. The vector is float32 by design, so the model is too.
        model.float()
        # This model reads the vector from the last token. Padding on the left keeps
        # that token last for every sentence of a mixed batch. Set on the tokenizer and
        # not through the constructor, whose name for these options changed between
        # library versions.
        model.tokenizer.padding_side = "left"
        model.max_seq_length = config.max_tokens
        # No instruction text in front of the sentence (ADR-102). The model's own
        # files may name a default prompt, so this is set rather than assumed.
        model.default_prompt_name = None
        return cls(config, model, device)

    @property
    def label(self) -> str:
        return self._config.label

    @property
    def device(self) -> str:
        return self._device

    def embed(self, texts: Sequence[str], instruction: str | None = None) -> list[list[float]]:
        """One unit vector per text, in order. Synchronous: it blocks until it is done.

        ``embed run`` passes no instruction, so a sentence goes in alone (ADR-102).
        ``keywords build`` passes one, and it is put in front of each text as it is: the
        model reads the instruction and then the keyword (ADR-129). The caller keeps the
        instruction in the label of the vector, because it changes the vector.
        """
        sentences = list(texts) if instruction is None else [instruction + text for text in texts]
        rows: Any = self._model.encode(
            sentences,
            batch_size=self._config.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [[float(number) for number in row] for row in rows]


def _one_line(exc: Exception) -> str:
    """The first line of an error, so the message stays one line."""
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return lines[0] if lines else type(exc).__name__


# ------------------------------------------------------------------------------- scope


@dataclass(frozen=True, slots=True)
class ScopedItem:
    """One item a run will embed: its row id and the sentence that becomes the vector."""

    id: int
    sentence: str


def _scope_query(
    label: str, channels: Sequence[str] | None, refresh: bool
) -> Select[tuple[int, str]]:
    """Items to embed, in ``news.id`` order so a run is reproducible."""
    query = select(News.id, News.canonical_sentence).order_by(News.id)
    if channels:
        query = (
            query.join(Post, Post.id == News.post_id)
            .join(Channel, Channel.id == Post.channel_id)
            .where(Channel.username.in_(list(channels)))
        )
    if not refresh:
        # ``IS DISTINCT FROM`` and not ``!=``: a vector with no label is in scope too.
        query = query.where(
            or_(News.embedding.is_(None), News.embedding_model.is_distinct_from(label))
        )
    return query


async def items_in_scope(
    session: AsyncSession,
    label: str,
    channels: Sequence[str] | None = None,
    *,
    limit: int | None = None,
    refresh: bool = False,
) -> list[ScopedItem]:
    """The items a run would work on. Read once, at the start of the run (ADR-100)."""
    query = _scope_query(label, channels, refresh)
    if limit is not None:
        query = query.limit(limit)
    rows = (await session.execute(query)).all()
    return [ScopedItem(id=news_id, sentence=sentence) for news_id, sentence in rows]


# ------------------------------------------------------------------------------ report


@dataclass(slots=True)
class EmbedReport:
    """What one pass did."""

    label: str
    #: Items in scope when the run started.
    items: int = 0
    #: Rows actually updated. A row deleted meanwhile is not counted.
    embedded: int = 0
    #: ``None`` when nothing was in scope: no model was loaded, so there is no device.
    device: str | None = None
    #: Seconds from the moment the model was loaded. The download and the load are not in it.
    duration_s: float = 0.0
    #: The ``news.id`` values of the batch that held an unusable vector, if one did.
    bad_batch: tuple[int, ...] = ()
    bad_reason: str | None = None

    @property
    def items_per_s(self) -> float:
        return self.embedded / self.duration_s if self.duration_s > 0 else 0.0

    @property
    def ok(self) -> bool:
        return not self.bad_batch


@dataclass(frozen=True, slots=True)
class EmbedTotals:
    """What the whole schema holds, whatever the last pass touched (ADR-090)."""

    items: int = 0
    with_vector: int = 0
    #: Vectors whose label is not the configured one, a missing label included.
    other_model: int = 0


async def embed_totals(session: AsyncSession, label: str) -> EmbedTotals:
    """Count every ``news`` row of the schema the session points at."""
    items, with_vector, other_model = (
        await session.execute(
            select(
                func.count(News.id),
                func.count(News.embedding),
                func.count(News.id).filter(
                    News.embedding.is_not(None), News.embedding_model.is_distinct_from(label)
                ),
            )
        )
    ).one()
    return EmbedTotals(items=items, with_vector=with_vector, other_model=other_model)


# --------------------------------------------------------------------------------- run


def unusable_reason(vectors: Sequence[Sequence[float]], *, expected: int) -> str | None:
    """Why this batch of vectors may not be stored, or ``None`` when it may.

    Each vector must have exactly ``EMBEDDING_DIM`` numbers, all finite, and a length
    within ``NORM_TOLERANCE`` of 1 (ADR-100).
    """
    if len(vectors) != expected:
        return f"{len(vectors)} vectors for {expected} sentences"
    for vector in vectors:
        if len(vector) != EMBEDDING_DIM:
            return f"a vector has {len(vector)} numbers, not {EMBEDDING_DIM}"
        if not all(math.isfinite(number) for number in vector):
            return "a vector holds a number that is not finite"
        norm = math.sqrt(sum(number * number for number in vector))
        if abs(norm - 1.0) > NORM_TOLERANCE:
            return f"a vector has length {norm:.4f}, not 1"
    return None


class Embed:
    """Runs the embedder over the news items already in a database.

    ``load`` returns the :class:`Embedder` and is called only when something is in
    scope, so a run with nothing to do loads no model and does not need the ``embed``
    extra. The model call is synchronous and blocks the event loop; nothing else runs
    on it, so there is no worker thread (ADR-100).
    """

    def __init__(
        self,
        session: AsyncSession,
        config: EmbedderConfig,
        load: Callable[[], Embedder],
        *,
        now: datetime | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._session = session
        self._config = config
        self._load = load
        self._now = now
        self._clock = clock

    def _moment(self) -> datetime:
        return self._now or datetime.now(UTC)

    async def run(
        self,
        channels: Sequence[str] | None = None,
        *,
        limit: int | None = None,
        refresh: bool = False,
    ) -> EmbedReport:
        label = self._config.label
        items = await items_in_scope(self._session, label, channels, limit=limit, refresh=refresh)
        report = EmbedReport(label=label, items=len(items))
        if not items:
            return report

        embedder = self._load()
        if embedder.label != label:
            # Scope compares against the configured label. Rows written under another
            # one would stay in scope for ever.
            raise ValueError(f"the embedder is {embedder.label!r}, and the config says {label!r}")
        report.device = embedder.device

        started = self._clock()
        try:
            for batch in batched(items, self._config.batch_size):
                vectors = embedder.embed([item.sentence for item in batch])
                reason = unusable_reason(vectors, expected=len(batch))
                if reason is not None:
                    report.bad_batch = tuple(item.id for item in batch)
                    report.bad_reason = reason
                    break
                report.embedded += await self._write(batch, vectors)
        finally:
            report.duration_s = self._clock() - started
        return report

    async def _write(self, batch: Sequence[ScopedItem], vectors: Sequence[Sequence[float]]) -> int:
        """Write one batch with one ``UPDATE`` by id, commit, and count the rows updated.

        The ids and vectors travel as a ``VALUES`` list the ``UPDATE`` joins against,
        so a row that was deleted since the scope was read simply matches nothing. The
        cast is needed because a bound vector reaches Postgres as text.
        """
        data = values(
            column("id", BigInteger), column("embedding", Vector(EMBEDDING_DIM)), name="data"
        ).data([(item.id, list(vector)) for item, vector in zip(batch, vectors, strict=True)])
        updated = await self._session.execute(
            update(News)
            .where(News.id == data.c.id)
            .values(
                embedding=cast(data.c.embedding, Vector(EMBEDDING_DIM)),
                embedding_model=self._config.label,
                embedded_at=self._moment(),
            )
            .returning(News.id)
        )
        count = len(updated.scalars().all())
        await self._session.commit()
        return count
