"""Post metrics: what a page showed for each post, kept per age bucket (phase 5).

Design in ``docs/epics/post-metrics.md``; the decisions are ADR-155 to ADR-158. What
matters when reading this module:

**One writer, two callers.** ``write_samples`` runs for every page the collector stores
and for every channel of a ``corpus load``, right after ``upsert_posts`` and in the same
transaction. It costs no request: the page is fetched anyway (ADR-155).

**The highest mark the post has passed, and the first sample stays.** A sample goes to
the bucket of its age, and a later one for the same post and bucket is not written. No
stored row is ever changed, and the writer never judges whether a sample is too far
from its mark: ``age_seconds`` holds the real age, and the reader decides (ADR-156).

**The list is the truth.** ``reactions`` holds every emoji with its count and its
rounding flag, in page order. ``reactions_weighted`` is computed with the valence table
as it is at capture, and a later change of the table changes no stored row (ADR-157).

**The valence table cannot fail inside a transaction.** It is read and checked once,
before the first request and the first write. During the run an emoji that is not in
the table weighs 0, so no key can raise.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Post, PostMetric
from meshbowl.sources.base import RawPost, Reaction

RANKING_CONFIG = Path(__file__).resolve().parents[3] / "configs" / "ranking.yaml"

#: The four ages of ADR-008 in seconds, the highest first.
MARKS = ((259_200, "72h"), (86_400, "24h"), (21_600, "6h"), (3_600, "1h"))


def bucket_for(age_seconds: int) -> str | None:
    """The highest mark the age has reached, or ``None`` under 1 hour (ADR-156).

    So ``1h`` holds an age from 1 hour to under 6 hours, and ``72h`` has no upper limit.
    A post whose ``published_at`` is after the capture has a negative age and gets none.
    """
    for mark, bucket in MARKS:
        if age_seconds >= mark:
            return bucket
    return None


# ----------------------------------------------------------------------------- valence


class ValenceTableInvalid(RuntimeError):
    """``reaction_valence`` of ``configs/ranking.yaml`` is not a mapping of text to number."""


def load_reaction_valence(path: Path | None = None) -> dict[str, float]:
    """The weight of each emoji, checked whole before anything uses it.

    One error type for every way the table can fail, and its message names the file. A
    command reads the table before its first request and its first write, so a mistake
    in the ranking config never fails the transaction that stores posts.
    """
    source = path or RANKING_CONFIG
    try:
        raw = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        # A YAML error spans several lines, and a command prints this as one.
        detail = " ".join(str(exc).split())
        raise ValenceTableInvalid(f"cannot read {source}: {type(exc).__name__}: {detail}") from exc
    if not isinstance(raw, Mapping) or "reaction_valence" not in raw:
        raise ValenceTableInvalid(f"{source} has no reaction_valence")
    table = raw["reaction_valence"]
    if not isinstance(table, Mapping):
        raise ValenceTableInvalid(f"{source}: reaction_valence is not a mapping")
    valence: dict[str, float] = {}
    for emoji, weight in table.items():
        if not isinstance(emoji, str):
            raise ValenceTableInvalid(f"{source}: the reaction_valence key {emoji!r} is not text")
        if not _is_weight(weight):
            raise ValenceTableInvalid(
                f"{source}: the reaction_valence weight of {emoji!r} is not a number: {weight!r}"
            )
        valence[emoji] = float(weight)
    return valence


def _is_weight(value: object) -> bool:
    """A finite number. ``True`` is an ``int`` for Python and a mistake in this table."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def weighted_sum(reactions: Iterable[Reaction], valence: Mapping[str, float]) -> float:
    """The sum of count times valence. An emoji that is not in the table weighs 0 (ADR-157)."""
    return sum(reaction.count * valence.get(reaction.emoji, 0.0) for reaction in reactions)


# ------------------------------------------------------------------------------ writer


def _sample_values(
    post_id: int,
    post: RawPost,
    *,
    bucket: str,
    captured_at: datetime,
    age_seconds: int,
    valence: Mapping[str, float],
) -> dict[str, Any]:
    return {
        "post_id": post_id,
        "age_bucket": bucket,
        "captured_at": captured_at,
        "age_seconds": age_seconds,
        "views": post.views,
        "views_is_rounded": post.views_is_rounded,
        # The shape of ``posts.jsonl``, and an empty list for a post without reactions,
        # never ``None``: that would be the JSON scalar ``null`` and not SQL NULL.
        "reactions": [
            {"emoji": reaction.emoji, "count": reaction.count, "is_rounded": reaction.is_rounded}
            for reaction in post.reactions
        ],
        "reactions_total": sum(reaction.count for reaction in post.reactions),
        "reactions_weighted": weighted_sum(post.reactions, valence),
    }


async def write_samples(
    session: AsyncSession,
    channel_id: int,
    posts: Iterable[RawPost],
    *,
    captured_at: datetime,
    valence: Mapping[str, float],
) -> int:
    """Write one ``post_metrics`` row per post that is 1 hour old or more (ADR-155).

    Runs after ``upsert_posts``, so every post has a row to point at. Returns the number
    of rows that were really inserted: with ``DO NOTHING`` only an inserted row comes
    back from ``RETURNING``, so a sample whose bucket is taken counts as 0.
    """
    aged: list[tuple[RawPost, str, int]] = []
    for post in posts:
        # Whole seconds, rounded down.
        age_seconds = (captured_at - post.published_at) // timedelta(seconds=1)
        bucket = bucket_for(age_seconds)
        if bucket is not None:
            aged.append((post, bucket, age_seconds))
    if not aged:
        return 0

    post_ids = {
        msg_id: post_id
        for msg_id, post_id in (
            await session.execute(
                select(Post.msg_id, Post.id).where(
                    Post.channel_id == channel_id,
                    Post.msg_id.in_([post.msg_id for post, _, _ in aged]),
                )
            )
        ).all()
    }
    rows = [
        _sample_values(
            post_ids[post.msg_id],
            post,
            bucket=bucket,
            captured_at=captured_at,
            age_seconds=age_seconds,
            valence=valence,
        )
        for post, bucket, age_seconds in aged
    ]
    inserted = await session.execute(
        insert(PostMetric)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[PostMetric.post_id, PostMetric.age_bucket])
        .returning(PostMetric.id)
    )
    return len(inserted.all())
