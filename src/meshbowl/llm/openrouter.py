"""OpenRouter over httpx — implementation #1 of :class:`LLMProvider`.

Design in ``docs/epics/llm-layer.md``, sections "Pinning", "The billed cost", "A retried
call counts every attempt", "The provider of a retried call" and "Errors and retries"; the
decisions are ADR-033, ADR-065, ADR-146, ADR-150 and ADR-154.

Everything this module sends is pinned, and each pin exists because the unpinned
version is quietly wrong:

* **The dated model id**, never a floating alias. An alias that moves under a frozen
  corpus makes every measurement taken against it unrepeatable.
* **``provider.order``**, because per-host quantization is undisclosed. DeepSeek V4
  Flash is served at fp4 through bf16 across 29 providers at an 8x price spread.
* **``provider.allow_fallbacks: false``**, because a silent fallback is the same
  failure as a floating alias, arrived at from the routing side. A call that cannot
  reach the pinned host must fail, not succeed differently.
* **``response_format`` as a JSON schema** where the stage sets
  ``structured_outputs``. Six of those 29 providers drop structured outputs entirely,
  which is the other half of why the order is pinned.

A failure never raises out of here. After the retries it comes back as an
:class:`LLMResult` with ``status="error"``, and the caller decides what to do with the
post it was about.

One call makes up to three attempts, and OpenRouter bills every answer. So the result
holds the tokens, the table cost and the bill summed over every attempt whose answer
reported tokens, and ``paid_attempts`` says how many those are (ADR-150). The answer
text, the status and the error are those of the last attempt. The provider is that of
the last attempt that named one, and null only when no attempt did (ADR-154).
"""

from __future__ import annotations

import asyncio
import json
import math
import random
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import httpx
import structlog

from meshbowl.config import Settings
from meshbowl.llm.base import (
    DEFAULT_CONCURRENCY,
    ERROR,
    OK,
    LLMRequest,
    LLMResult,
    LLMUsage,
    gather_completions,
    parse_answer,
    prompt_sha256,
)
from meshbowl.llm.routing import DECISIONS, Routing, StageRouting, output_cap

log = structlog.get_logger(__name__)

PROVIDER_NAME = "openrouter"

MAX_ATTEMPTS = 3
"""One call plus the two retries of the epic's error table."""

BACKOFF_BASE_S = 1.0
BACKOFF_JITTER = 0.25
DEFAULT_TIMEOUT_S = 90.0

RETRYABLE_STATUS = frozenset({408, 409, 429})

SCHEMA_NAME = "meshbowl_response"

CHAT_PATH = "/chat/completions"
#: The path of a decision model, under the same base URL. The first two calls of
#: 2026-10-14 were answered here (``arbiter-candidates.md``, "The first two calls").
DECISIONS_PATH = "/systemone"
#: The name of the one question of a decision request.
QUESTION = "q"


@dataclass(frozen=True, slots=True)
class _Attempt:
    """What one HTTP round trip produced, before it is known to be the last."""

    content: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)
    #: What OpenRouter billed for this round trip: the bill of the tokens above.
    billed_usd: Decimal | None = None
    provider: str | None = None
    #: The ``model`` field of the answer: the model that answered (ADR-177).
    answered_model: str | None = None
    error: str | None = None
    retryable: bool = True

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def counted(self) -> bool:
        """The answer reported tokens, so it was paid for (ADR-150).

        An HTTP error status, a transport error, a deadline and an envelope that is not
        JSON report none.
        """
        return self.usage.input_tokens > 0 or self.usage.output_tokens > 0


class OpenRouterProvider:
    """Calls OpenRouter for one stage at a time: chat completions, or a decision model
    for a stage with ``api: decisions`` (ADR-183). The key, the headers, the retries and
    the bill are the same for both.

    ``client``, ``sleep`` and ``rng`` are injected so the tests can drive this without
    a socket or a real backoff: no test in this repository calls a real model.
    """

    name = PROVIDER_NAME

    def __init__(
        self,
        settings: Settings,
        routing: Routing,
        *,
        client: httpx.AsyncClient | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._settings = settings
        self._routing = routing
        self._client = client or make_client(settings)
        self._owns_client = client is None
        self._concurrency = concurrency
        self._sleep = sleep or asyncio.sleep
        self._rng = rng or random.Random()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def complete(self, request: LLMRequest) -> LLMResult:
        stage = self._routing.stage(request.stage)
        body = build_body(stage, request)
        digest = prompt_sha256(request)
        started = time.monotonic()

        attempt = _Attempt(error="no attempt was made")
        attempts = 0
        counted: list[_Attempt] = []
        provider: str | None = None
        answered_model: str | None = None
        for number in range(1, MAX_ATTEMPTS + 1):
            attempt = await self._attempt(stage, request, body)
            attempts = number
            if attempt.counted:
                counted.append(attempt)
            if attempt.provider:
                # An attempt with no answer names none, and must not erase the name an
                # earlier one gave (ADR-154).
                provider = attempt.provider
            if attempt.answered_model:
                # The same rule for the model that answered (ADR-177).
                answered_model = attempt.answered_model
            if attempt.ok or not attempt.retryable:
                break
            if number < MAX_ATTEMPTS:
                delay = BACKOFF_BASE_S * (2 ** (number - 1))
                await self._sleep(delay + self._rng.uniform(0, delay * BACKOFF_JITTER))
                log.warning(
                    "llm_retry",
                    stage=request.stage,
                    model=stage.model,
                    attempt=number,
                    error=attempt.error,
                )

        latency_ms = int((time.monotonic() - started) * 1000)
        if not attempt.ok:
            log.warning(
                "llm_call_failed",
                stage=request.stage,
                model=stage.model,
                # The attempts made, not the maximum: a truncated response is never
                # retried, so it fails after one (ADR-080).
                attempts=attempts,
                error=attempt.error,
            )
        usage = _summed_usage(counted)
        return LLMResult(
            stage=request.stage,
            content=attempt.content,
            usage=usage,
            model=stage.model,
            provider=provider,
            latency_ms=latency_ms,
            from_cache=False,
            prompt_sha256=digest,
            # The price is linear in tokens, so this is the sum of the prices of the
            # attempts.
            cost_usd=self._routing.price(stage.model, usage),
            status=OK if attempt.ok else ERROR,
            error=attempt.error,
            # The bills of the same attempts the tokens are summed over: the two costs
            # of a row describe the same answers (ADR-146, ADR-150).
            billed_usd=_summed_bill(counted),
            paid_attempts=len(counted),
            answered_model=answered_model,
        )

    async def complete_many(self, requests: Sequence[LLMRequest]) -> list[LLMResult]:
        return await gather_completions(self.complete, requests, self._concurrency)

    async def _attempt(
        self, stage: StageRouting, request: LLMRequest, body: dict[str, Any]
    ) -> _Attempt:
        post = self._client.post(
            DECISIONS_PATH if stage.api == DECISIONS else CHAT_PATH,
            json=body,
            timeout=stage.timeout_s or DEFAULT_TIMEOUT_S,
        )
        try:
            if stage.total_timeout_s is None:
                response = await post
            else:
                # httpx's timeout is per read, so a response that keeps trickling bytes
                # runs forever. This is the deadline for the whole attempt (ADR-070).
                response = await asyncio.wait_for(post, stage.total_timeout_s)
        except TimeoutError:
            # Retryable: the next attempt may well land inside the deadline.
            return _Attempt(error=f"attempt exceeded {stage.total_timeout_s}s")
        except httpx.HTTPError as exc:
            return _Attempt(error=f"{type(exc).__name__}: {exc}")

        if response.status_code >= 400:
            retryable = response.status_code >= 500 or response.status_code in RETRYABLE_STATUS
            return _Attempt(
                error=f"HTTP {response.status_code}: {response.text[:200]}",
                retryable=retryable,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            return _Attempt(error=f"envelope is not JSON: {exc}")

        if stage.api == DECISIONS:
            return _decision_attempt(payload, request)

        content = _content_of(payload)
        usage = _usage_of(payload)
        billed = _billed_of(payload)
        provider = _text_or_none(payload.get("provider"))
        answered = _text_or_none(payload.get("model"))
        if content is None:
            return _Attempt(
                usage=usage,
                billed_usd=billed,
                provider=provider,
                answered_model=answered,
                error="no message content in response",
            )

        if _finish_reason_of(payload) == "length":
            # Our own cap cut this off, so it will be cut off again at the same place.
            # Retrying a deterministic truncation just pays for it three times.
            return _Attempt(
                content=content,
                usage=usage,
                billed_usd=billed,
                provider=provider,
                answered_model=answered,
                error=f"response hit the {output_cap(stage, request)}-token cap",
                retryable=False,
            )

        parsed = parse_answer(content, request.schema)
        if not parsed.ok:
            return _Attempt(
                content=content,
                usage=usage,
                billed_usd=billed,
                provider=provider,
                answered_model=answered,
                error=parsed.error,
            )
        return _Attempt(
            content=content,
            usage=usage,
            billed_usd=billed,
            provider=provider,
            answered_model=answered,
        )


def make_client(settings: Settings) -> httpx.AsyncClient:
    """The shared client, with the headers OpenRouter attributes calls by."""
    headers = {
        "Authorization": f"Bearer {settings.meshbowl_openrouter_api_key}",
        "Content-Type": "application/json",
        "X-Title": settings.openrouter_app_name,
    }
    if settings.openrouter_app_url:
        headers["HTTP-Referer"] = settings.openrouter_app_url
    return httpx.AsyncClient(
        base_url=settings.openrouter_base_url,
        headers=headers,
        timeout=DEFAULT_TIMEOUT_S,
    )


def build_body(stage: StageRouting, request: LLMRequest) -> dict[str, Any]:
    """The request body, with every pin of ADR-033 on it.

    Kept a plain function so a test can assert what goes on the wire without standing
    up a provider or a transport.
    """
    if stage.api == DECISIONS:
        return build_decision_body(stage, request)
    body: dict[str, Any] = {
        "model": stage.model,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.user},
        ],
        "temperature": stage.temperature,
        "provider": {
            "order": list(stage.provider_order),
            "allow_fallbacks": stage.allow_fallbacks,
        },
    }
    if stage.structured_outputs and request.schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": SCHEMA_NAME, "strict": True, "schema": request.schema},
        }
    if stage.reasoning is not None:
        # Off is not cosmetic: a reasoning model bills what it thinks with, and the
        # canonicalizer measured 4,503 output tokens a call to return ~9% of them as
        # content (ADR-069).
        body["reasoning"] = {"enabled": stage.reasoning}
    cap = output_cap(stage, request)
    if cap is not None:
        body["max_tokens"] = cap
    return body


def build_decision_body(stage: StageRouting, request: LLMRequest) -> dict[str, Any]:
    """The body of a decision model (ADR-183): one yes/no question about one text.

    ``user`` is the ``state`` and ``system`` the instruction of the question. The API
    takes no messages, temperature, output limit or response format, and the schema and
    ``repeat`` of the request stay on this side.
    """
    return {
        "model": stage.model,
        "state": request.user,
        "questions": {QUESTION: {"type": "noul", "instructions": request.system}},
        "provider": {
            "order": list(stage.provider_order),
            "allow_fallbacks": stage.allow_fallbacks,
        },
    }


def _decision_attempt(payload: Any, request: LLMRequest) -> _Attempt:
    """One HTTP 200 answer of a decision model, as an attempt.

    The probability becomes the content, ``{"noul": 0.93}``, so the cache and
    ``llm_calls`` hold it like any answer. An answer with no number from 0 to 1 is not
    tried again: the same body would be billed for the same answer.
    """
    usage = _decision_usage_of(payload)
    billed = _billed_of(payload)
    provider = _text_or_none(payload.get("provider")) if isinstance(payload, dict) else None
    answered = _text_or_none(payload.get("model")) if isinstance(payload, dict) else None
    probability = _probability_of(payload)
    if probability is None:
        return _Attempt(
            usage=usage,
            billed_usd=billed,
            provider=provider,
            answered_model=answered,
            error=f"no probability from 0 to 1 at answers.{QUESTION}.noul",
            retryable=False,
        )
    content = json.dumps({"noul": probability})
    parsed = parse_answer(content, request.schema)
    return _Attempt(
        content=content,
        usage=usage,
        billed_usd=billed,
        provider=provider,
        answered_model=answered,
        error=parsed.error,
        retryable=False,
    )


def _probability_of(payload: Any) -> float | None:
    answers = payload.get("answers") if isinstance(payload, dict) else None
    answer = answers.get(QUESTION) if isinstance(answers, dict) else None
    value = answer.get("noul") if isinstance(answer, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or not 0 <= value <= 1:
        return None
    return float(value)


def _decision_usage_of(payload: Any) -> LLMUsage:
    """Tokens of a decision answer: ``usage.input_tokens`` and ``usage.output_tokens``."""
    raw = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return LLMUsage()
    return LLMUsage(
        input_tokens=_int_or_zero(raw.get("input_tokens")),
        output_tokens=_int_or_zero(raw.get("output_tokens")),
    )


def _content_of(payload: Any) -> str | None:
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    return content if isinstance(content, str) else None


def _finish_reason_of(payload: Any) -> str | None:
    """Why the model stopped. ``"length"`` means it ran into ``max_tokens``."""
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return None
    reason = choices[0].get("native_finish_reason") or choices[0].get("finish_reason")
    return reason if isinstance(reason, str) else None


def _usage_of(payload: Any) -> LLMUsage:
    """Tokens as reported. Missing counts are zero, never guessed from the text."""
    raw = payload.get("usage") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        return LLMUsage()
    details = raw.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    return LLMUsage(
        input_tokens=_int_or_zero(raw.get("prompt_tokens")),
        output_tokens=_int_or_zero(raw.get("completion_tokens")),
        cached_tokens=_int_or_zero(cached),
    )


def _billed_of(payload: Any) -> Decimal | None:
    """What OpenRouter billed for this answer, in US dollars: ``usage.cost``.

    ``None`` for anything that is not a number at or above zero. The bill is never
    guessed: the run counts a missing one, and a zero would hide it (ADR-146).
    """
    raw = payload.get("usage") if isinstance(payload, dict) else None
    cost = raw.get("cost") if isinstance(raw, dict) else None
    if isinstance(cost, bool) or not isinstance(cost, (int, float)):
        return None
    if not math.isfinite(cost) or cost < 0:
        return None
    return Decimal(str(cost))


def _summed_usage(counted: Sequence[_Attempt]) -> LLMUsage:
    """The tokens of every counted attempt of one call, each count summed (ADR-150)."""
    return LLMUsage(
        input_tokens=sum(attempt.usage.input_tokens for attempt in counted),
        output_tokens=sum(attempt.usage.output_tokens for attempt in counted),
        cached_tokens=sum(attempt.usage.cached_tokens for attempt in counted),
    )


def _summed_bill(counted: Sequence[_Attempt]) -> Decimal | None:
    """The bills of the counted attempts of one call, summed.

    ``None`` when a counted attempt carried no bill, and when there is no counted
    attempt. The bill is never partly guessed: a sum of the bills that did arrive would
    read as the whole (ADR-150).
    """
    bills = [attempt.billed_usd for attempt in counted]
    if not bills:
        return None
    total = Decimal(0)
    for bill in bills:
        if bill is None:
            return None
        total += bill
    return total


def _int_or_zero(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
