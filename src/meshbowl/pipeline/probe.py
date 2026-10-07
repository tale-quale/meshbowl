"""``canon probe``: ask three other configurations about the posts the stage handled badly.

Design in ``docs/epics/canonicalizer.md``, sections "``canon probe``" and "The probe";
the decision is ADR-072. The stage is :mod:`meshbowl.pipeline.canonicalizer` and the
writes it does are :mod:`meshbowl.pipeline.canon`. This module does neither.

Three rules, and each one is the point of the command.

**It writes no database row at all.** No ``news``, no facets, no entities, no tag
candidates, no ``llm_calls``. Qwen3.7 Flash stays the canonical answer, and an answer
from another configuration in the tables every later stage reads would stop that being
true (ADR-063).

**It decides nothing.** The output is one JSONL file. Which configuration is better is a
later session's question, and fixing a rule here would mean choosing it before anyone
has seen what the arms disagree about.

**The file stands alone.** Every line carries the post's identity, the gate that fired,
what the arm answered and what the stage itself had answered, so a reader needs this
file and nothing else.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from meshbowl.db.models import Channel, News, Post
from meshbowl.llm.base import (
    DEFAULT_CONCURRENCY,
    BilledCheck,
    CallCounts,
    LLMProvider,
    LLMResult,
    canonical_json,
    gather_completions,
    parse_answer,
)
from meshbowl.llm.routing import BudgetExceeded, CostBudget, Routing
from meshbowl.pipeline.canon import (
    VocabularyNotSeeded,
    entities_by_news,
    facets_by_news,
    keywords_by_news,
    load_vocabulary,
    own_usernames_by_channel,
)
from meshbowl.pipeline.canonicalizer import (
    NEWS_SCHEMA,
    STAGE,
    CanonPost,
    NewsItem,
    VocabularySnapshot,
    build_prompt,
    parse_items,
)

log = structlog.get_logger(__name__)

PROBE_ROOT = Path(__file__).resolve().parents[3] / "eval" / "probes"
"""Committed, unlike ``eval/exports/``: gate posts times three arms does not grow with
the channel count, and the file is the evidence behind a model decision (ADR-072)."""

#: The stage entries in ``configs/models.yaml`` the probe asks, in file order.
PROBE_ARMS = ("probe_qwen38", "probe_deepseek41", "probe_qwen37_thinking")

#: Gate 2's threshold. Measured, not chosen: the median producing post is 371 characters
#: and the median empty post is 209, so a post past 600 that yields nothing is unusual.
PROBE_MIN_TEXT_CHARS = 600

GATE_FRAGMENT = 1
"""An item whose quote the post does not contain: ``news.fragment IS NULL`` (ADR-071)."""

GATE_EMPTY = 2
"""A post of at least :data:`PROBE_MIN_TEXT_CHARS` characters with no ``news`` rows."""


@dataclass(frozen=True, slots=True)
class ProbePost:
    """One post a gate selected, with what the file needs to name it."""

    gate: int
    channel: str
    msg_id: int
    post: CanonPost


@dataclass(slots=True)
class ProbeReport:
    """What one probe did: how many posts each gate found, and what each arm cost."""

    gates: dict[int, int] = field(default_factory=dict)
    arms: dict[str, CallCounts] = field(default_factory=dict)
    posts: int = 0
    lines: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: The table cost of the charged calls against what OpenRouter billed (ADR-146).
    billed: BilledCheck = field(default_factory=BilledCheck)
    budget_exceeded: bool = False

    @property
    def ok(self) -> bool:
        return not self.budget_exceeded


# ------------------------------------------------------------------------------- gates


async def gate_posts(session: AsyncSession, *, limit: int | None = None) -> list[ProbePost]:
    """The posts either gate selects, by channel then message id.

    The gates cannot both fire on one post: gate 1 needs a ``news`` row and gate 2 needs
    there to be none.
    """
    has_news = select(News.id).where(News.post_id == Post.id)
    gates = (
        (GATE_FRAGMENT, has_news.where(News.fragment.is_(None)).exists()),
        (GATE_EMPTY, (func.length(Post.text) >= PROBE_MIN_TEXT_CHARS) & ~has_news.exists()),
    )
    own = await own_usernames_by_channel(session)
    found: list[ProbePost] = []
    for gate, condition in gates:
        rows = (
            await session.execute(
                select(Post, Channel.username)
                .join(Channel, Channel.id == Post.channel_id)
                .where(condition)
            )
        ).all()
        found.extend(
            ProbePost(
                gate=gate,
                channel=username,
                msg_id=post.msg_id,
                post=CanonPost(
                    id=post.id,
                    permalink=post.url,
                    published_at=post.published_at,
                    text=post.text or "",
                    links=tuple(post.links or ()),
                    own_usernames=own.get(post.channel_id, ()),
                ),
            )
            for post, username in rows
        )
    found.sort(key=lambda entry: (entry.channel, entry.msg_id))
    return found if limit is None else found[:limit]


async def baseline_answers(
    session: AsyncSession, posts: Sequence[ProbePost]
) -> dict[int, list[dict[str, object]]]:
    """What the stage itself stored for each post, in the shape of the export."""
    rows = (
        (
            await session.execute(
                select(News)
                .where(News.post_id.in_([entry.post.id for entry in posts]))
                .order_by(News.post_id, News.idx)
            )
        )
        .scalars()
        .all()
    )
    news_ids = [news.id for news in rows]
    facets = await facets_by_news(session, news_ids) if news_ids else {}
    entities = await entities_by_news(session, news_ids) if news_ids else {}
    keywords = await keywords_by_news(session, news_ids) if news_ids else {}
    out: dict[int, list[dict[str, object]]] = {}
    for news in rows:
        out.setdefault(news.post_id, []).append(
            {
                "idx": news.idx,
                "canonical_sentence": news.canonical_sentence,
                "fragment": news.fragment,
                "fragment_verified": news.fragment is not None,
                "event_type": news.event_type,
                "geo": news.geo,
                "facets": facets.get(news.id, []),
                "entities": entities.get(news.id, []),
                "keywords": keywords.get(news.id, []),
            }
        )
    return out


async def snapshot_window(session: AsyncSession) -> str:
    """``<first day>_<last day>`` of the stored posts, which is how a snapshot is named."""
    first, last = (
        await session.execute(select(func.min(Post.published_at), func.max(Post.published_at)))
    ).one()
    if first is None or last is None:
        return "empty"
    return f"{first.date().isoformat()}_{last.date().isoformat()}"


# --------------------------------------------------------------------------------- run


class Probe:
    """Runs the three arms over the gate posts and returns the file's bytes.

    Posts go out in chunks of ``concurrency``, three calls each, so a post is either
    complete in the file or absent from it — also when the dollar ceiling stops the run.
    """

    def __init__(
        self,
        provider: LLMProvider,
        session: AsyncSession,
        *,
        routing: Routing | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        max_usd: Decimal | None = None,
    ) -> None:
        self._provider = provider
        self._session = session
        self._routing = routing or Routing.load()
        self._concurrency = max(1, concurrency)
        self._budget = CostBudget.from_routing(self._routing, max_usd)

    async def run(self, *, limit: int | None = None) -> tuple[ProbeReport, bytes]:
        vocabulary = await load_vocabulary(self._session)
        if vocabulary.is_empty:
            raise VocabularyNotSeeded

        posts = await gate_posts(self._session, limit=limit)
        baseline = await baseline_answers(self._session, posts)
        report = ProbeReport(
            gates={
                gate: sum(1 for entry in posts if entry.gate == gate)
                for gate in (GATE_FRAGMENT, GATE_EMPTY)
            },
            arms={arm: CallCounts() for arm in PROBE_ARMS},
        )

        lines: list[str] = []
        for start in range(0, len(posts), self._concurrency):
            chunk = posts[start : start + self._concurrency]
            requests = [
                replace(build_prompt(vocabulary, entry.post), stage=arm)
                for entry in chunk
                for arm in PROBE_ARMS
            ]
            results = await gather_completions(self._provider.complete, requests, self._concurrency)
            for index, result in enumerate(results):
                entry = chunk[index // len(PROBE_ARMS)]
                report.arms[result.stage].add(result)
                lines.append(
                    canonical_json(
                        self._line(entry, result, vocabulary, baseline.get(entry.post.id, []))
                    )
                )
            report.posts += len(chunk)
            if not self._charge(results, report):
                break

        report.lines = len(lines)
        report.cost_usd = self._budget.spent
        return report, "".join(f"{line}\n" for line in lines).encode("utf-8")

    def _charge(self, results: Sequence[LLMResult], report: ProbeReport) -> bool:
        """Charge a whole chunk, failed calls included. False when the budget says stop."""
        exceeded = False
        for result in results:
            report.billed.add(result)
            try:
                self._budget.charge(result.cost_usd)
            except BudgetExceeded:
                # The calls after this one are in the file too, and were paid for: they
                # are charged like it (ADR-153).
                exceeded = True
        if not exceeded:
            return True
        report.budget_exceeded = True
        log.warning(
            "probe_budget_exceeded",
            spent=str(self._budget.spent),
            budget=str(self._budget.limit),
        )
        return False

    def _line(
        self,
        entry: ProbePost,
        result: LLMResult,
        vocabulary: VocabularySnapshot,
        baseline: Sequence[Mapping[str, object]],
    ) -> dict[str, Any]:
        arm = self._routing.stage(result.stage)
        stage = self._routing.stage(STAGE)
        return {
            "channel": entry.channel,
            "msg_id": entry.msg_id,
            "permalink": entry.post.permalink,
            "gate": entry.gate,
            "arm": result.stage,
            "model": result.model,
            "provider": result.provider,
            "reasoning": arm.reasoning,
            "status": result.status,
            "error": result.error,
            "raw": result.content,
            "items": _parsed_items(result, vocabulary, entry.post),
            "usage": {
                "input_tokens": result.usage.input_tokens,
                "output_tokens": result.usage.output_tokens,
                "cached_tokens": result.usage.cached_tokens,
            },
            # Priced from the tokens, so a line replayed from the cache says what the
            # call cost when it was made. ``from_cache`` marks a latency that is a file read.
            "cost_usd": float(self._routing.price(result.model, result.usage)),
            "latency_ms": result.latency_ms,
            "from_cache": result.from_cache,
            "baseline": {
                "model": stage.model,
                "reasoning": stage.reasoning,
                "items": list(baseline),
            },
        }


def _parsed_items(
    result: LLMResult, vocabulary: VocabularySnapshot, post: CanonPost
) -> list[dict[str, object]]:
    """The arm's answer through the stage's own gate. Empty for a call that failed."""
    if not result.ok:
        return []
    answer = parse_answer(result.content, NEWS_SCHEMA)
    if not answer.ok:
        return []
    return [_item(item) for item in parse_items(answer.payload, vocabulary, post).items]


def _item(item: NewsItem) -> dict[str, object]:
    """One parsed item, with facets and entities sorted the way the export sorts them.

    Keywords are not sorted: they keep the order the model wrote them in, as the export
    keeps the stored order (ADR-142).
    """
    return {
        "idx": item.idx,
        "canonical_sentence": item.canonical_sentence,
        "fragment": item.fragment,
        "fragment_verified": item.fragment is not None,
        "event_type": item.event_type,
        "geo": item.geo,
        "facets": [
            {"axis": facet.axis, "slug": facet.slug, "confidence": facet.confidence}
            for facet in sorted(item.facets, key=lambda facet: (facet.axis, facet.slug))
        ],
        "entities": [
            {
                "kind": entity.kind,
                "name": entity.name,
                "name_normalized": entity.name_normalized,
                "role": entity.role,
            }
            for entity in sorted(
                item.entities, key=lambda entity: (entity.kind, entity.name_normalized)
            )
        ],
        "keywords": list(item.keywords),
    }


# -------------------------------------------------------------------------------- file


def probe_path(snapshot: str, day: date) -> Path:
    """``eval/probes/<snapshot>_<date>.jsonl``."""
    return PROBE_ROOT / f"{snapshot}_{day.isoformat()}.jsonl"


def write_probe(payload: bytes, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path
