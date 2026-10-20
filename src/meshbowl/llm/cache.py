"""The content-addressed LLM cache, as a decorator over any provider (ADR-037, ADR-065).

Design in ``docs/epics/llm-layer.md``, section "The cache".

``CachedProvider`` satisfies :class:`LLMProvider` and wraps another one, so it is
composed in at the call site::

    provider = CachedProvider(OpenRouterProvider(settings, routing), routing=routing)

Three things follow from it being a decorator rather than a feature of the provider.
Every stage built later gets free replay without knowing a cache exists. The
canonicalizer stays a module about canonicalizing. And a test either swaps the inner
provider for a fake, or keeps the cache and asserts the inner provider was never
reached.

**The key is every input that can change the answer, and nothing that cannot.** Model
id, provider order, ``system``, ``user``, the schema, the temperature,
``max_output_tokens`` and the reasoning flag. Not the stage name, not the time, not
which machine ran it. A vocabulary change moves every key in the run, which is correct:
ADR-037 wants a prompt change to show its price before it runs.

**Only a schema-valid answer is stored.** Never an error, a 429 or an unparseable
body. Otherwise the first bad afternoon would freeze into every later replay.

**A hit reports the stored tokens with zero cost, and a bill of zero.** The file does
not hold the bill of the first call (ADR-146). So "what did this run cost" is the
sum of ``cost_usd``, and "what would it have cost cold" is those tokens priced again.
A hit that reported no tokens would lose the second question; one that replayed the
original latency would make a free run look slow.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import structlog

from meshbowl.llm.base import (
    DEFAULT_CONCURRENCY,
    OK,
    LLMProvider,
    LLMRequest,
    LLMResult,
    LLMUsage,
    canonical_json,
    gather_completions,
    parse_answer,
    prompt_sha256,
)
from meshbowl.llm.routing import DECISIONS, Routing, output_cap

log = structlog.get_logger(__name__)

CACHE_ROOT = Path(__file__).resolve().parents[3] / "eval" / "llm_cache"
"""Git-ignored, so a fresh clone starts cold and pays once."""

CACHE_VERSION = 1
"""Part of the key. Bumping it retires every stored answer at once, which is what a
change to what we *store* needs — a change to what we *ask* moves the keys by itself."""

SHARD_LEN = 2
"""``<key[:2]>/<key>.json``. Keeps any one directory under a few hundred entries at
corpus scale, where a flat directory of 1,800 files starts to hurt on Windows."""


class CachedProvider:
    """An :class:`LLMProvider` that answers from disk when it has seen the request."""

    name = "cached"

    def __init__(
        self,
        inner: LLMProvider,
        *,
        routing: Routing,
        root: Path | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
    ) -> None:
        self._inner = inner
        self._routing = routing
        self._root = CACHE_ROOT if root is None else root
        self._concurrency = concurrency

    @property
    def inner(self) -> LLMProvider:
        return self._inner

    def key(self, request: LLMRequest) -> str:
        return cache_key(self._routing, request)

    def path(self, request: LLMRequest) -> Path:
        return cache_path(self._root, self.key(request))

    def holds(self, request: LLMRequest) -> bool:
        """True when the disk holds an intact answer for ``request``. Calls no model.

        For a dry run that prices only the calls it would pay for (ADR-217).
        """
        return _read(self.path(request), request) is not None

    async def complete(self, request: LLMRequest) -> LLMResult:
        path = self.path(request)
        started = time.monotonic()
        stored = _read(path, request)
        if stored is not None:
            return LLMResult(
                stage=request.stage,
                content=stored.content,
                usage=stored.usage,
                model=stored.model,
                provider=stored.provider,
                answered_model=stored.answered_model,
                # Measured on the file read, not replayed from the original call.
                latency_ms=int((time.monotonic() - started) * 1000),
                from_cache=True,
                prompt_sha256=prompt_sha256(request),
                cost_usd=Decimal(0),
                billed_usd=Decimal(0),
                # A hit made no request (ADR-150).
                paid_attempts=0,
            )

        result = await self._inner.complete(request)
        if result.status == OK and parse_answer(result.content, request.schema).ok:
            _write(path, result)
        return result

    async def complete_many(self, requests: Sequence[LLMRequest]) -> list[LLMResult]:
        return await gather_completions(self.complete, requests, self._concurrency)

    def cold_cost(self, results: Sequence[LLMResult]) -> Decimal:
        """What these calls would have cost with an empty cache.

        The other half of ADR-065's reason for logging hits: ``sum(cost_usd)`` says
        what the run spent, and this says what the cache saved.
        """
        return sum(
            (self._routing.price(result.model, result.usage) for result in results),
            Decimal(0),
        )


# -------------------------------------------------------------------------------- keys


def cache_key(routing: Routing, request: LLMRequest) -> str:
    """sha256 over canonical JSON of everything that can change the answer.

    ``api`` enters only for a decision model, and ``repeat`` only above 0 (ADR-183). So
    the key of every chat request is the key it had before either existed, and
    ``CACHE_VERSION`` stays.
    """
    stage = routing.stage(request.stage)
    fields: dict[str, Any] = {
        "v": CACHE_VERSION,
        "model": stage.model,
        "provider_order": list(stage.provider_order),
        "temperature": stage.temperature,
        "system": request.system,
        "user": request.user,
        "schema": request.schema,
        "max_output_tokens": output_cap(stage, request),
        # Unconditional, ``None`` included: the same model with the same prompt
        # answers differently with thinking on, so two stages that differ only
        # here must not share an answer (ADR-072).
        "reasoning": stage.reasoning,
    }
    if stage.api == DECISIONS:
        fields["api"] = stage.api
    if request.repeat > 0:
        fields["repeat"] = request.repeat
    return hashlib.sha256(canonical_json(fields).encode("utf-8")).hexdigest()


def cache_path(root: Path, key: str) -> Path:
    return root / key[:SHARD_LEN] / f"{key}.json"


def stored_answer(routing: Routing, request: LLMRequest, root: Path | None = None) -> str | None:
    """The stored content for ``request``, or nothing. Reads the disk and calls no model.

    For a step that wants an answer the cache already holds and has no provider: the dry
    run of the two-model arbiter (ADR-190, objection 7).
    """
    path = cache_path(CACHE_ROOT if root is None else root, cache_key(routing, request))
    stored = _read(path, request)
    return None if stored is None else stored.content


# ------------------------------------------------------------------------------ on disk


class _Stored:
    """One cache file, after it has been read back and found intact."""

    __slots__ = ("answered_model", "content", "model", "provider", "usage")

    def __init__(
        self,
        content: str,
        usage: LLMUsage,
        model: str,
        provider: str | None,
        answered_model: str | None = None,
    ) -> None:
        self.content = content
        self.usage = usage
        self.model = model
        self.provider = provider
        self.answered_model = answered_model


def _read(path: Path, request: LLMRequest) -> _Stored | None:
    """Return the stored answer, or ``None`` for anything that is not one.

    A corrupt or unreadable file counts as a miss and is overwritten by the fresh
    answer, so one truncated write cannot wedge a post forever. It logs at warning
    because a cache that keeps missing on files it wrote is worth noticing.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        log.warning("llm_cache_unreadable", path=str(path), error=str(exc))
        return None

    try:
        content = raw["content"]
        usage = raw["usage"]
        answered = raw.get("answered_model")
        stored = _Stored(
            content=str(content),
            usage=LLMUsage(
                input_tokens=int(usage["input_tokens"]),
                output_tokens=int(usage["output_tokens"]),
                cached_tokens=int(usage["cached_tokens"]),
            ),
            model=str(raw["model"]),
            provider=raw["provider"] if raw["provider"] is None else str(raw["provider"]),
            # A file from before ADR-177 has no such key: it is still a hit, and it
            # names no model that answered.
            answered_model=None if answered is None else str(answered),
        )
    except (KeyError, TypeError, ValueError) as exc:
        log.warning("llm_cache_malformed", path=str(path), error=str(exc))
        return None

    # A file that no longer satisfies the schema is not an answer to this request.
    # The schema is part of the key, so this only fires on a hand-edited or
    # half-written file -- the same class of accident as unparseable JSON.
    if not parse_answer(stored.content, request.schema).ok:
        log.warning("llm_cache_invalid", path=str(path))
        return None
    return stored


def _write(path: Path, result: LLMResult) -> None:
    """Store the answer through a temp file and an atomic rename.

    The rename is why a reader never sees half a file: a process killed mid-write
    leaves the temp file, not a truncated cache entry.
    """
    payload: dict[str, Any] = {
        "v": CACHE_VERSION,
        "content": result.content,
        "model": result.model,
        "provider": result.provider,
        "answered_model": result.answered_model,
        "usage": {
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
            "cached_tokens": result.usage.cached_tokens,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(canonical_json(payload), encoding="utf-8")
    temp.replace(path)
