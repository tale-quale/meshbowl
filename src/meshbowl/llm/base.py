"""The LLM provider contract: a request in, a priced and logged result out.

Design in ``docs/epics/llm-layer.md``; the decisions are ADR-033, ADR-034, ADR-037
and ADR-065. This module mirrors ``sources/base.py``: a few frozen dataclasses and a
Protocol, and nothing that talks to the network or to a database.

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


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """Tokens as the provider counted them.

    ``cached_tokens`` is the share of ``input_tokens`` the provider served from its
    own prompt cache. It is recorded, not priced: the price table has one input rate,
    and inventing a discount we cannot verify would make the cost history fiction.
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
