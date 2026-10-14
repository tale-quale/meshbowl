"""The LLM provider contract: a request in, a priced and logged result out.

Design in ``docs/epics/llm-layer.md``; the decisions are ADR-033, ADR-034, ADR-037,
ADR-065, ADR-146 and ADR-147. This module mirrors ``sources/base.py``: a few frozen
dataclasses and a Protocol, and nothing that talks to the network or to a database.

Five stages will call a model, and each one needs the same four things — the right
model pinned to the right provider, a cached response so a re-run is free, a logged
cost, and a failure that does not take the run down with it. They are described once,
here, so the stages only say what they want.

Two rules the contract enforces on every implementation:

1. **A failure never raises out of the layer.** It comes back as an
   :class:`LLMResult` with ``status="error"``, so the caller decides. The
   canonicalizer skips that post and keeps going: 1,800 posts must not be lost to
   one of them.
2. **The provider does not write to the database.** :class:`LLMResult` carries every
   ``llm_calls`` column except ``ref_table``, ``ref_id`` and ``created_at``, which
   only the caller knows. That is the same split ``FetchOutcome`` uses with
   ``fetch_log``: the transport measures, the caller writes the row.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

import jsonschema

DEFAULT_CONCURRENCY = 8
"""Requests in flight when a caller hands over a whole batch (ADR-066)."""

OK = "ok"
ERROR = "error"


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """What a stage wants answered.

    ``system`` is the static part — instructions, vocabulary, schema — and is
    byte-identical for every request in a run, so the provider can cache it. ``user``
    is the variable part.
    """

    stage: str
    system: str
    user: str
    schema: dict[str, Any]
    max_output_tokens: int | None = None
    #: 0, or the number of a further answer to the same request (ADR-183). It is never
    #: sent; it only gives that answer its own place in the cache.
    repeat: int = 0


DECISION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["noul"],
    "properties": {"noul": {"type": "number", "minimum": 0, "maximum": 1}},
}
"""The content of a decision answer: the probability of "yes", ``{"noul": 0.93}``."""


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """Tokens as the provider counted them.

    ``cached_tokens`` is the share of ``input_tokens`` the provider served from its
    own prompt cache. It is priced at the ``cached`` rate of the model's price row, and
    at the input rate where the row has none (ADR-147). That is the rule the bill
    follows: measured on six calls, to the last digit.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMResult:
    """One call, priced and ready to be logged.

    ``cost_usd`` is always computed from ``usage`` and the local price table, never
    read from whatever number the provider reported. A provider that renames its cost
    field would otherwise turn the whole cost history into silent zeros.

    ``billed_usd`` is what OpenRouter billed for the same attempts the tokens come from,
    so the two costs describe the same answers (ADR-146). It is a check on the price
    row, never the source of a cost. ``None`` means an answer carried no bill; a cache
    hit reports 0, like its ``cost_usd``.

    One call makes up to three attempts, and each answer is billed. ``usage``,
    ``cost_usd`` and ``billed_usd`` are sums over the counted attempts: those whose
    answer reported tokens (ADR-150). ``paid_attempts`` is how many are in the sum. A
    result built without it describes one answer, and a cache hit reports 0: it made
    no request. ``content``, ``provider``, ``status`` and ``error`` are those of the
    last attempt.

    ``model`` is the model of the stage: the key of the price table and the
    ``llm_calls`` column. ``answered_model`` is the ``model`` field of the answer, or
    nothing (ADR-177). The two differ for a router, which picks a model for each request.
    """

    stage: str
    content: str
    usage: LLMUsage
    model: str
    provider: str | None
    latency_ms: int
    from_cache: bool
    prompt_sha256: str
    cost_usd: Decimal
    status: str = OK
    error: str | None = None
    billed_usd: Decimal | None = None
    paid_attempts: int = 1
    answered_model: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == OK


@runtime_checkable
class LLMProvider(Protocol):
    """Contract every provider implementation satisfies.

    ``complete_many`` is what keeps the interface batch-capable under ADR-034. In v1
    every implementation of it is bounded concurrency over ``complete``, not a
    provider batch endpoint: the cheap tier's batch pricing is worse than its
    synchronous pricing, and a 24h SLA cannot serve an 08:00 digest.
    """

    name: str

    async def complete(self, request: LLMRequest) -> LLMResult:
        """Answer one request. Never raises for a model or transport failure."""
        ...

    async def complete_many(self, requests: Sequence[LLMRequest]) -> list[LLMResult]:
        """Answer many, in the order given, whatever order they finished in."""
        ...


async def gather_completions(
    complete: Callable[[LLMRequest], Awaitable[LLMResult]],
    requests: Sequence[LLMRequest],
    concurrency: int = DEFAULT_CONCURRENCY,
) -> list[LLMResult]:
    """Run ``complete`` over ``requests`` with a bounded number in flight.

    Results come back in request order, not completion order, so a caller can zip
    them against whatever it built the requests from.
    """
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def one(request: LLMRequest) -> LLMResult:
        async with semaphore:
            return await complete(request)

    return list(await asyncio.gather(*(one(request) for request in requests)))


# ----------------------------------------------------------------------------- hashing


def canonical_json(payload: Any) -> str:
    """The one serialization every hash and every export in this project uses.

    Sorted keys, no separator whitespace, ``ensure_ascii=False`` — the same rules
    ``posts.jsonl`` follows. Without them a dict that is equal produces two different
    digests and the cache misses on nothing at all.
    """
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def prompt_sha256(request: LLMRequest) -> str:
    """Identify the prompt, independent of which model is asked.

    Routing — model id, provider order, temperature — is deliberately *not* in here.
    That belongs to the cache key, which has to distinguish two answers; this digest
    answers "was the same thing asked", which is the question ``llm_calls`` is read
    with.
    """
    return hashlib.sha256(
        canonical_json(
            {
                "system": request.system,
                "user": request.user,
                "schema": request.schema,
                "max_output_tokens": request.max_output_tokens,
            }
        ).encode("utf-8")
    ).hexdigest()


# -------------------------------------------------------------------------- validation


@dataclass(frozen=True, slots=True)
class ParsedAnswer:
    """A response body after it has been parsed and checked against the schema."""

    payload: Any = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def parse_answer(content: str, schema: dict[str, Any]) -> ParsedAnswer:
    """Parse ``content`` as JSON and validate it against ``schema``.

    Used in two places for the same reason. The provider retries on a failure, and the
    cache refuses to store one — otherwise one bad afternoon would freeze into every
    later replay.

    An empty schema means the stage asked for no structure, so there is nothing to
    check and the body is returned untouched. That is the renderer's case: it writes
    Russian prose, and parsing it as JSON would fail every time by design.
    """
    if not schema:
        return ParsedAnswer(payload=content)
    try:
        payload = json.loads(content)
    except ValueError as exc:
        return ParsedAnswer(error=f"response is not JSON: {exc}")
    try:
        jsonschema.validate(payload, schema)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(part) for part in exc.absolute_path) or "<root>"
        return ParsedAnswer(error=f"response fails the schema at {where}: {exc.message}")
    except jsonschema.SchemaError as exc:  # the request's own schema is broken
        return ParsedAnswer(error=f"request schema is invalid: {exc.message}")
    return ParsedAnswer(payload=payload)


# ------------------------------------------------------------------------------ errors


@dataclass(slots=True)
class CallCounts:
    """A tally a caller can carry through a run and print in a report."""

    called: int = 0
    cache_hits: int = 0
    failures: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))

    def add(self, result: LLMResult) -> None:
        if result.from_cache:
            self.cache_hits += 1
        else:
            self.called += 1
        if not result.ok:
            self.failures += 1
        self.cost_usd += result.cost_usd


BILLED_TOLERANCE = Decimal("0.05")
"""How far the billed sum of a pair may be from its table sum before the pair is named."""


@dataclass(frozen=True, slots=True)
class BilledPair:
    """One model at the provider that answered, with both sums of its billed calls."""

    model: str
    provider: str | None
    table_usd: Decimal
    billed_usd: Decimal

    @property
    def differs(self) -> bool:
        """More than the tolerance apart, in either direction, or billed with a table
        sum of zero."""
        if not self.table_usd:
            return bool(self.billed_usd)
        return abs(self.billed_usd - self.table_usd) > self.table_usd * BILLED_TOLERANCE

    def line(self) -> str:
        where = f"{self.model} at {self.provider or 'an unnamed provider'}"
        sums = f"table ${self.table_usd:.4f}, billed ${self.billed_usd:.4f}"
        if not self.table_usd:
            # No share can be given of a table sum of zero.
            return f"price row differs: {where}, {sums}"
        share = (self.billed_usd - self.table_usd) / self.table_usd
        return f"price row differs: {where}, {sums} ({share:+.1%})"


@dataclass(slots=True)
class BilledCheck:
    """The table cost of a run against what OpenRouter billed for it (ADR-146).

    A run feeds it every result it charges to the dollar ceiling. One model is served
    through many providers at many prices, and a price moves, so a wrong price row was
    silent. Here it is named on the first run. The check prints and nothing more: the
    table stays the one source of ``cost_usd`` and of the ceiling.

    Cache hits are ignored: they were paid for in another run. A pair is compared over
    the results that carry a bill, so a call with no bill cannot make its pair differ;
    it is counted instead, when it has tokens.
    """

    billed_usd: Decimal = field(default_factory=lambda: Decimal(0))
    #: Results with tokens and no bill.
    unbilled: int = 0
    _table: dict[tuple[str, str], Decimal] = field(default_factory=dict)
    _billed: dict[tuple[str, str], Decimal] = field(default_factory=dict)

    def add(self, result: LLMResult) -> None:
        if result.from_cache:
            return
        if result.billed_usd is None:
            if result.usage.input_tokens or result.usage.output_tokens:
                self.unbilled += 1
            return
        pair = (result.model, result.provider or "")
        self._table[pair] = self._table.get(pair, Decimal(0)) + result.cost_usd
        self._billed[pair] = self._billed.get(pair, Decimal(0)) + result.billed_usd
        self.billed_usd += result.billed_usd

    @property
    def pairs(self) -> list[BilledPair]:
        """Every pair that carried a bill, in the order of model and provider."""
        return [
            BilledPair(
                model=model,
                provider=provider or None,
                table_usd=self._table[model, provider],
                billed_usd=self._billed[model, provider],
            )
            for model, provider in sorted(self._table)
        ]

    def lines(self) -> list[str]:
        """What a command prints after its cost line.

        The billed sum always, then one line per pair that differs, then the count of
        paid calls with no bill when there is one.
        """
        lines = [f"billed ${self.billed_usd:.4f}"]
        lines.extend(pair.line() for pair in self.pairs if pair.differs)
        if self.unbilled:
            lines.append(f"{self.unbilled} paid call(s) carried no billed cost")
        return lines
