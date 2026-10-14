"""The LLM layer: routing, pinning, the cache, cost and ``llm_calls``.

One test per row of the testing table in ``docs/epics/llm-layer.md``. No test here
touches the network: the provider is driven through an ``httpx.MockTransport`` and
everything above it through ``FakeProvider``.

Four things are being tested and they fail differently. Routing fails at load, loudly,
or not at all. Pinning fails on the wire, invisibly, which is why the assertions are on
the request body rather than on the answer. The cache fails by serving something it
should not have stored. Cost fails silently at zero, which is why the arithmetic is
checked against a figure computed by hand.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from meshbowl.cli import build_llm_provider
from meshbowl.config import Settings
from meshbowl.db.models import LLMCall
from meshbowl.llm.base import (
    BILLED_TOLERANCE,
    DECISION_SCHEMA,
    BilledCheck,
    LLMRequest,
    LLMResult,
    LLMUsage,
    parse_answer,
    prompt_sha256,
)
from meshbowl.llm.cache import CachedProvider, cache_key, cache_path
from meshbowl.llm.log import record_calls
from meshbowl.llm.openrouter import MAX_ATTEMPTS, OpenRouterProvider, build_body
from meshbowl.llm.routing import BudgetExceeded, CostBudget, Routing
from tests.conftest import FakeAnswer, FakeProvider

CANONICALIZER = "canonicalizer"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {"type": "string"}}},
    "required": ["items"],
    "additionalProperties": False,
}

ANSWER = json.dumps({"items": ["one"]}, ensure_ascii=False)


def make_request(user: str = "пост про ИИ", **overrides: Any) -> LLMRequest:
    request = LLMRequest(
        stage=CANONICALIZER,
        system="instructions + vocabulary + schema",
        user=user,
        schema=SCHEMA,
    )
    return replace(request, **overrides) if overrides else request


@pytest.fixture
def routing() -> Routing:
    return Routing.load()


@pytest.fixture
def cache_root(tmp_path: Path) -> Path:
    return tmp_path / "llm_cache"


# ---------------------------------------------------------------------------- routing


def test_every_stage_routes_to_a_model_with_a_price(routing: Routing) -> None:
    assert set(routing.stages) >= {
        "canonicalizer",
        "dedup_arbiter",
        "editor",
        "channel_profiler",
        "renderer",
        "query_parser",
    }
    for stage in routing.stages.values():
        assert stage.model in routing.prices, stage.stage


def test_a_stage_without_a_price_raises_at_load_naming_the_stage(tmp_path: Path) -> None:
    """Costing zero silently is worse than not starting (ADR-065)."""
    path = tmp_path / "models.yaml"
    path.write_text(
        "version: 1\n"
        "prices:\n"
        "  known/model: {in: 1.0, out: 2.0}\n"
        "stages:\n"
        "  canonicalizer: {model: known/model}\n"
        "  editor: {model: unpriced/model}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="editor"):
        Routing.load(path)


def test_the_stage_entries_carry_routing_only(routing: Routing) -> None:
    """Prices moved to their own block, so a stage cannot disagree with itself."""
    raw = (Path("configs") / "models.yaml").read_text(encoding="utf-8")
    assert "price_in" not in raw
    assert "price_out" not in raw
    assert routing.max_usd_per_run == Decimal("2.0")


def test_routing_keeps_the_pins_the_config_declares(routing: Routing) -> None:
    stage = routing.stage(CANONICALIZER)
    assert stage.model == "qwen/qwen3.7-flash"
    assert stage.provider_order == ("Alibaba",)
    assert stage.allow_fallbacks is False
    assert stage.structured_outputs is True
    assert stage.temperature == 0.0
    # Thinking off, measured rather than assumed: on the same post it cost 5.1x the
    # output tokens and 3.9x the money for the same content (ADR-069).
    assert stage.reasoning is False


# ------------------------------------------------------------------------------- cost


def test_cost_matches_a_hand_computed_figure(routing: Routing) -> None:
    """Qwen3.7 Flash at $0.03 / $0.13 per million tokens.

    1,000,000 in and 1,000,000 out is exactly one of each rate, so the expected
    number can be read straight off ``configs/models.yaml``.
    """
    million = routing.price(
        "qwen/qwen3.7-flash",
        LLMUsage(input_tokens=1_000_000, output_tokens=1_000_000),
    )
    assert million == Decimal("0.16")

    # 1,200 in + 300 out, the canonicalizer's expected shape per post:
    # 1200 * 0.03/1e6 + 300 * 0.13/1e6 = 0.000036 + 0.000039
    per_post = routing.price(
        "qwen/qwen3.7-flash",
        LLMUsage(input_tokens=1_200, output_tokens=300),
    )
    assert per_post == Decimal("0.000075")

    # The corrected DeepSeek rate, pinned because getting it wrong is what hid the
    # real cost of the first corpus run: 0.18 recorded against 1.28 live (ADR-069).
    assert routing.price(
        "deepseek/deepseek-v4-flash-0731",
        LLMUsage(input_tokens=1_000_000, output_tokens=1_000_000),
    ) == Decimal("1.29")


#: The six calls of 2026-10-07, from "Measured" in the epic: the model, the input, cached
#: and output tokens, and what OpenRouter billed. Qwen3.7 Flash answered at Alibaba and
#: DeepSeek V4.1 Flash at DeepInfra, the providers their stages pin.
MEASURED_CALLS = [
    ("qwen/qwen3.7-flash", 2_575, 0, 1, "0.00007738"),
    ("qwen/qwen3.7-flash", 2_575, 2_560, 1, "0.00001594"),
    ("qwen/qwen3.7-flash", 2_575, 2_560, 1, "0.00001594"),
    ("deepseek/deepseek-v4.1-flash", 2_553, 0, 2, "0.00035826"),
    ("deepseek/deepseek-v4.1-flash", 2_553, 2_432, 2, "0.0000279944"),
    ("deepseek/deepseek-v4.1-flash", 2_553, 2_432, 2, "0.0000279944"),
]


@pytest.mark.parametrize(("model", "sent", "cached", "written", "billed"), MEASURED_CALLS)
def test_the_table_cost_of_a_measured_call_equals_its_bill(
    routing: Routing, model: str, sent: int, cached: int, written: int, billed: str
) -> None:
    """Fresh input at `in`, cached input at `cached`, output at `out` (ADR-147)."""
    usage = LLMUsage(input_tokens=sent, output_tokens=written, cached_tokens=cached)

    assert routing.price(model, usage) == Decimal(billed)


def test_a_row_without_a_cached_price_prices_cached_input_at_the_input_rate(
    routing: Routing,
) -> None:
    """This model has two providers at two prices, so its row has no `cached` (ADR-115)."""
    model = "deepseek/deepseek-v4-flash-0731"
    assert routing.prices[model].cached_per_mtok is None

    plain = routing.price(model, LLMUsage(input_tokens=1_000))
    with_cache = routing.price(model, LLMUsage(input_tokens=1_000, cached_tokens=900))

    assert plain == with_cache == Decimal("0.00001")


@pytest.mark.parametrize("cached", ["cheap", "-0.001", "true"])
def test_a_bad_cached_price_raises_at_load_naming_the_model(tmp_path: Path, cached: str) -> None:
    """Not a number, below zero, and a boolean, which YAML reads from `true`."""
    path = tmp_path / "models.yaml"
    path.write_text(
        "version: 1\n"
        "prices:\n"
        f"  known/model: {{in: 1.0, out: 2.0, cached: {cached}}}\n"
        "stages:\n"
        "  canonicalizer: {model: known/model}\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="known/model"):
        Routing.load(path)


def test_cached_tokens_above_the_input_are_capped_at_the_input(routing: Routing) -> None:
    model = "qwen/qwen3.7-flash"
    over = LLMUsage(input_tokens=1_000, output_tokens=10, cached_tokens=5_000)
    all_cached = LLMUsage(input_tokens=1_000, output_tokens=10, cached_tokens=1_000)

    # 1000 * 0.006/1e6 + 10 * 0.13/1e6 = 0.000006 + 0.0000013
    assert routing.price(model, over) == routing.price(model, all_cached) == Decimal("0.0000073")


def test_an_unpriced_model_raises_rather_than_costing_nothing(routing: Routing) -> None:
    with pytest.raises(KeyError, match="no price"):
        routing.price("someone/else", LLMUsage(input_tokens=10))


def test_the_dollar_ceiling_stops_the_run_and_says_where(routing: Routing) -> None:
    budget = CostBudget.from_routing(routing, Decimal("0.10"))
    budget.charge(Decimal("0.06"))

    with pytest.raises(BudgetExceeded) as caught:
        budget.charge(Decimal("0.06"))

    # Charged first, then raised: the report says what was actually spent.
    assert caught.value.spent == Decimal("0.12")
    assert caught.value.budget == Decimal("0.10")
    assert budget.spent == Decimal("0.12")


async def test_a_replay_cannot_trip_the_ceiling(routing: Routing, cache_root: Path) -> None:
    """Cache hits cost zero, however many of them a run serves (ADR-066)."""
    inner = FakeProvider(FakeAnswer(content=ANSWER), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)
    budget = CostBudget.from_routing(routing, Decimal("0.001"))

    first = await provider.complete(make_request())
    budget.charge(first.cost_usd)

    replayed = CachedProvider(
        FakeProvider(FakeAnswer(content=ANSWER), routing=routing),
        routing=routing,
        root=cache_root,
    )
    replay_budget = CostBudget.from_routing(routing, Decimal("0.000001"))
    for _ in range(50):
        result = await replayed.complete(make_request())
        replay_budget.charge(result.cost_usd)

    assert replay_budget.spent == Decimal(0)


# ----------------------------------------------------------------------------- pinning


def test_the_request_body_carries_the_provider_order_and_allow_fallbacks(
    routing: Routing,
) -> None:
    """The two pins that fail invisibly when they are missing (ADR-033)."""
    body = build_body(routing.stage(CANONICALIZER), make_request())

    assert body["provider"]["order"] == ["Alibaba"]
    assert body["provider"]["allow_fallbacks"] is False
    assert body["model"] == "qwen/qwen3.7-flash"
    assert body["temperature"] == 0.0
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA


def test_a_stage_without_structured_outputs_sends_no_response_format(
    routing: Routing,
) -> None:
    body = build_body(routing.stage("renderer"), make_request())

    assert "response_format" not in body
    assert body["provider"]["allow_fallbacks"] is False


def test_the_body_pins_thinking_off_for_the_canonicalizer(routing: Routing) -> None:
    """A reasoning model bills what it thinks with, and never returns it (ADR-069)."""
    body = build_body(routing.stage(CANONICALIZER), make_request())

    assert body["reasoning"] == {"enabled": False}


def test_a_stage_that_declares_no_thinking_mode_sends_no_reasoning_field(
    routing: Routing,
) -> None:
    """``None`` means leave the model's own default alone, not turn it off."""
    assert routing.stage("renderer").reasoning is None
    assert "reasoning" not in build_body(routing.stage("renderer"), make_request())


# ------------------------------------------------------------------------ the two bounds


def test_the_stage_cap_reaches_the_body_as_max_tokens(routing: Routing) -> None:
    """Nothing else bounds a response: one 43-character post produced 237,288
    characters of truncated JSON, three times over (ADR-070)."""
    stage = routing.stage(CANONICALIZER)
    assert stage.max_output_tokens == 4_000
    assert stage.total_timeout_s == 120.0
    assert build_body(stage, make_request())["max_tokens"] == 4_000


def test_a_request_overrides_the_stage_cap(routing: Routing) -> None:
    body = build_body(routing.stage(CANONICALIZER), make_request(max_output_tokens=50))

    assert body["max_tokens"] == 50


def test_a_stage_with_no_cap_sends_no_max_tokens(routing: Routing) -> None:
    assert routing.stage("renderer").max_output_tokens is None
    assert "max_tokens" not in build_body(routing.stage("renderer"), make_request())


def test_the_cap_is_in_the_cache_key_because_it_changes_the_answer(
    routing: Routing,
) -> None:
    """A truncated answer is a different answer, so it cannot share a key."""
    assert cache_key(routing, make_request()) != cache_key(
        routing, make_request(max_output_tokens=50)
    )


async def test_a_response_truncated_at_the_cap_is_not_retried(routing: Routing) -> None:
    """Our own cap cuts at the same place every time; retrying pays for it three times."""
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        envelope = _envelope('{"items": [{"canonical_sen')
        envelope["choices"][0]["finish_reason"] = "length"
        return httpx.Response(200, json=envelope)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert calls == 1
    assert not result.ok
    assert "4000-token cap" in (result.error or "")


async def test_a_failure_that_is_not_retried_logs_one_attempt(routing: Routing) -> None:
    """The line reports the attempts made, so a truncation does not read as three (ADR-080)."""

    async def handler(request: httpx.Request) -> httpx.Response:
        envelope = _envelope('{"items": [{"canonical_sen')
        envelope["choices"][0]["finish_reason"] = "length"
        return httpx.Response(200, json=envelope)

    with capture_logs() as logs:
        async with _provider(routing, handler) as provider:
            result = await provider.complete(make_request())

    assert not result.ok
    assert [line["attempts"] for line in logs if line["event"] == "llm_call_failed"] == [1]


async def test_a_failure_after_every_retry_logs_all_the_attempts(routing: Routing) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="upstream down")

    with capture_logs() as logs:
        async with _provider(routing, handler) as provider:
            result = await provider.complete(make_request())

    assert not result.ok
    assert MAX_ATTEMPTS == 3
    assert [line["attempts"] for line in logs if line["event"] == "llm_call_failed"] == [3]


async def test_an_attempt_past_the_deadline_is_an_error_and_is_retried(
    routing: Routing,
) -> None:
    """httpx's timeout is per read, so a response that keeps trickling runs forever."""
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        await asyncio.sleep(0.5)  # longer than the deadline this test pins
        return httpx.Response(200, json=_envelope(ANSWER))

    impatient = replace(
        routing,
        stages={
            **routing.stages,
            CANONICALIZER: replace(routing.stage(CANONICALIZER), total_timeout_s=0.05),
        },
    )
    async with _provider(impatient, handler) as provider:
        result = await provider.complete(make_request())

    assert attempts == MAX_ATTEMPTS
    assert not result.ok
    assert "exceeded 0.05s" in (result.error or "")


async def test_the_pins_reach_the_wire(routing: Routing) -> None:
    """Same two pins, asserted on what the transport was actually handed."""
    seen: list[dict[str, Any]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=_envelope(ANSWER))

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert seen[0]["provider"] == {"order": ["Alibaba"], "allow_fallbacks": False}
    assert seen[0]["reasoning"] == {"enabled": False}


# ------------------------------------------------------------------------- the provider


async def test_a_good_answer_comes_back_priced_and_attributed(routing: Routing) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_envelope(ANSWER, prompt=1_200, completion=300))

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert (result.status, result.content) == ("ok", ANSWER)
    assert result.usage == LLMUsage(input_tokens=1_200, output_tokens=300, cached_tokens=0)
    assert result.provider == "DeepInfra"
    assert result.cost_usd == Decimal("0.000075")
    assert result.from_cache is False
    assert result.stage == CANONICALIZER
    assert result.paid_attempts == 1


async def test_the_bill_of_an_answer_reaches_the_result(routing: Routing) -> None:
    """`usage.cost` of the answer, as a `Decimal` and not through a float (ADR-146)."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_envelope(ANSWER, cost=0.00001594))

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert result.billed_usd == Decimal("0.00001594")


@pytest.mark.parametrize(
    "usage",
    [
        pytest.param({}, id="no field"),
        pytest.param({"cost": "0.5"}, id="a string"),
        pytest.param({"cost": True}, id="a boolean"),
        pytest.param({"cost": -0.5}, id="a negative number"),
    ],
)
async def test_an_answer_with_no_usable_bill_gives_none(
    routing: Routing, usage: dict[str, Any]
) -> None:
    """The bill is never guessed: a zero would hide a missing one."""

    async def handler(request: httpx.Request) -> httpx.Response:
        envelope = _envelope(ANSWER)
        envelope["usage"].update(usage)
        return httpx.Response(200, json=envelope)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert result.billed_usd is None


async def test_a_retried_answer_is_summed(routing: Routing) -> None:
    """OpenRouter bills each answer, so the result holds both, not the last one (ADR-150).

    The provider is the last one that named itself (ADR-154).
    """
    first = _envelope("not json", prompt=1_200, completion=300, cost=0.5, provider="Alibaba")
    replies = [
        httpx.Response(200, json=first),
        httpx.Response(200, json=_envelope(ANSWER, prompt=1_000, completion=200, cost=0.25)),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    assert (result.status, result.content) == ("ok", ANSWER)
    assert result.usage == LLMUsage(input_tokens=2_200, output_tokens=500, cached_tokens=0)
    # 2200 * 0.03/1e6 + 500 * 0.13/1e6 = 0.000066 + 0.000065
    assert result.cost_usd == routing.price(result.model, result.usage) == Decimal("0.000131")
    assert result.billed_usd == Decimal("0.75")
    assert result.paid_attempts == 2
    assert result.provider == "DeepInfra"


async def test_a_call_that_fails_three_times_is_summed(routing: Routing) -> None:
    """The run the ceiling was built for: every attempt is paid and none is kept."""

    async def handler(request: httpx.Request) -> httpx.Response:
        envelope = _envelope(json.dumps({"other": 1}), prompt=1_000, completion=200, cost=0.25)
        envelope["usage"]["prompt_tokens_details"] = {"cached_tokens": 400}
        return httpx.Response(200, json=envelope)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.status == "error"
    assert result.error is not None and "schema" in result.error
    assert result.usage == LLMUsage(input_tokens=3_000, output_tokens=600, cached_tokens=1_200)
    assert result.cost_usd == routing.price(result.model, result.usage)
    assert result.billed_usd == Decimal("0.75")
    assert result.paid_attempts == MAX_ATTEMPTS == 3


async def test_an_error_status_adds_nothing_to_the_sum(routing: Routing) -> None:
    """A 5xx reported no tokens, so it is not a counted attempt."""
    replies = [
        httpx.Response(503, text="upstream down"),
        httpx.Response(200, json=_envelope(ANSWER, prompt=1_200, completion=300, cost=0.25)),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert replies == []
    assert result.usage == LLMUsage(input_tokens=1_200, output_tokens=300, cached_tokens=0)
    assert result.billed_usd == Decimal("0.25")
    assert result.paid_attempts == 1


async def test_a_call_with_no_answer_at_all_has_no_tokens_and_no_bill(routing: Routing) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("no route to host")

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert calls == MAX_ATTEMPTS
    assert result.status == "error"
    assert result.usage == LLMUsage()
    assert result.cost_usd == Decimal(0)
    assert result.billed_usd is None
    assert result.paid_attempts == 0
    assert result.provider is None


@pytest.mark.parametrize("unbilled", [0, 1], ids=["the first attempt", "the last attempt"])
async def test_a_missing_bill_of_one_attempt_is_not_guessed(
    routing: Routing, unbilled: int
) -> None:
    """A sum of the bills that did arrive would read as the whole, so the bill is null."""
    bodies = ["not json", ANSWER]
    replies = [
        httpx.Response(200, json=_envelope(body, cost=None if number == unbilled else 0.25))
        for number, body in enumerate(bodies)
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert result.paid_attempts == 2
    assert result.usage == LLMUsage(input_tokens=2_000, output_tokens=400, cached_tokens=0)
    assert result.billed_usd is None


async def test_a_response_cut_at_the_cap_keeps_its_bill(routing: Routing) -> None:
    """A failed call that was answered was paid for: its tokens and its bill are kept."""

    async def handler(request: httpx.Request) -> httpx.Response:
        envelope = _envelope('{"items": [{"canonical_sen', prompt=1_200, completion=4_000, cost=0.5)
        envelope["choices"][0]["finish_reason"] = "length"
        return httpx.Response(200, json=envelope)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert not result.ok
    assert result.usage == LLMUsage(input_tokens=1_200, output_tokens=4_000, cached_tokens=0)
    assert result.billed_usd == Decimal("0.5")
    assert result.paid_attempts == 1


async def test_a_bad_answer_and_then_one_cut_at_the_cap_are_both_in_the_sum(
    routing: Routing,
) -> None:
    """The cap still ends the call at once (ADR-070); the answer before it was paid too."""
    cut = _envelope('{"items": [{"canonical_sen', prompt=1_200, completion=4_000, cost=0.5)
    cut["choices"][0]["finish_reason"] = "length"
    replies = [
        httpx.Response(200, json=_envelope("not json", prompt=1_000, completion=200, cost=0.25)),
        httpx.Response(200, json=cut),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    assert not result.ok
    assert "4000-token cap" in (result.error or "")
    assert result.usage == LLMUsage(input_tokens=2_200, output_tokens=4_200, cached_tokens=0)
    assert result.billed_usd == Decimal("0.75")
    assert result.paid_attempts == 2


async def _a_paid_answer_and_then_no_answer(routing: Routing) -> LLMResult:
    """An answer of Alibaba that is not JSON, paid for, and then two HTTP 503."""
    paid_answer = _envelope("not json", prompt=1_000, completion=200, cost=0.25, provider="Alibaba")
    replies = [
        httpx.Response(200, json=paid_answer),
        httpx.Response(503, text="upstream down"),
        httpx.Response(503, text="upstream down"),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    return result


async def test_a_paid_answer_names_the_call_when_later_attempts_got_no_answer(
    routing: Routing,
) -> None:
    """An attempt with no answer does not erase the name an earlier one gave (ADR-154)."""
    result = await _a_paid_answer_and_then_no_answer(routing)

    assert result.provider == "Alibaba"
    assert result.usage == LLMUsage(input_tokens=1_000, output_tokens=200, cached_tokens=0)
    assert result.billed_usd == Decimal("0.25")
    assert result.paid_attempts == 1
    assert result.status == "error"
    assert result.error is not None and result.error.startswith("HTTP 503")


async def test_the_check_puts_that_call_in_the_pair_of_its_provider(routing: Routing) -> None:
    """The money is in the pair of Alibaba, and no pair has a null provider (ADR-154)."""
    result = await _a_paid_answer_and_then_no_answer(routing)

    check = check_of(result)

    assert [(pair.model, pair.provider) for pair in check.pairs] == [(result.model, "Alibaba")]
    assert check.pairs[0].billed_usd == Decimal("0.25")


async def test_an_answer_that_names_no_provider_keeps_the_earlier_name(routing: Routing) -> None:
    first = _envelope("not json", provider="Alibaba")
    replies = [
        httpx.Response(200, json=first),
        httpx.Response(200, json=_envelope(ANSWER, provider=None)),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    assert result.provider == "Alibaba"
    assert result.status == "ok"
    assert result.paid_attempts == 2


async def _answered_after(routing: Routing, *envelopes: dict[str, Any]) -> LLMResult:
    """The result of one call whose attempts got these answers, in this order."""
    replies = [httpx.Response(200, json=envelope) for envelope in envelopes]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    return result


async def test_a_result_keeps_the_model_that_answered_beside_the_model_of_the_stage(
    routing: Routing,
) -> None:
    """A router picks a model for each request, and the answer names it (ADR-177)."""
    result = await _answered_after(routing, _envelope(ANSWER, model="vendor/picked-model"))

    assert result.answered_model == "vendor/picked-model"
    # The model of the stage stays the key of the price table and of `llm_calls`.
    assert result.model == routing.stage(CANONICALIZER).model
    assert result.cost_usd == routing.price(result.model, result.usage)


async def test_an_answer_that_names_no_model_gives_none(routing: Routing) -> None:
    named_nothing = await _answered_after(routing, _envelope(ANSWER))
    named_blank = await _answered_after(routing, _envelope(ANSWER, model=""))

    assert named_nothing.answered_model is None
    assert named_blank.answered_model is None
    assert named_nothing.status == "ok"


async def test_the_model_that_answered_is_kept_across_a_retry(routing: Routing) -> None:
    """An attempt that names no model does not erase the name an earlier one gave."""
    kept = await _answered_after(
        routing, _envelope("not json", model="vendor/first"), _envelope(ANSWER)
    )
    replaced = await _answered_after(
        routing,
        _envelope("not json", model="vendor/first"),
        _envelope(ANSWER, model="vendor/second"),
    )

    assert (kept.answered_model, kept.status, kept.paid_attempts) == ("vendor/first", "ok", 2)
    assert replaced.answered_model == "vendor/second"


async def test_a_hit_gives_the_model_that_answered_back(routing: Routing, cache_root: Path) -> None:
    inner = FakeProvider(
        FakeAnswer(content=ANSWER, answered_model="vendor/picked-model"), routing=routing
    )
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    first = await provider.complete(make_request())
    hit = await provider.complete(make_request())

    assert first.answered_model == "vendor/picked-model"
    assert (hit.from_cache, hit.answered_model) == (True, "vendor/picked-model")
    assert hit.model == first.model
    assert inner.calls == 1


async def test_a_cache_file_from_before_is_still_a_hit_and_names_no_model(
    routing: Routing, cache_root: Path
) -> None:
    """The cache version did not change: an old file is still a right answer (ADR-177)."""
    inner = FakeProvider(
        FakeAnswer(content=ANSWER, answered_model="vendor/picked"), routing=routing
    )
    provider = CachedProvider(inner, routing=routing, root=cache_root)
    await provider.complete(make_request())
    path = provider.path(make_request())
    stored = json.loads(path.read_text(encoding="utf-8"))
    del stored["answered_model"]
    path.write_text(json.dumps(stored, ensure_ascii=False), encoding="utf-8")

    hit = await provider.complete(make_request())

    assert (hit.from_cache, hit.answered_model, hit.content) == (True, None, ANSWER)
    assert inner.calls == 1


async def test_an_answer_with_no_tokens_names_the_call(routing: Routing) -> None:
    """The provider is the one of the content, not the one of the tokens (ADR-154)."""
    unpaid = _envelope(ANSWER)
    del unpaid["usage"]
    first = _envelope("not json", prompt=1_000, completion=200, provider="Alibaba")
    replies = [httpx.Response(200, json=first), httpx.Response(200, json=unpaid)]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert replies == []
    assert result.provider == "DeepInfra"
    assert (result.status, result.content) == ("ok", ANSWER)
    assert result.usage == LLMUsage(input_tokens=1_000, output_tokens=200, cached_tokens=0)
    assert result.paid_attempts == 1


async def test_a_5xx_is_retried_and_then_succeeds(routing: Routing) -> None:
    replies = [
        httpx.Response(503, text="upstream down"),
        httpx.Response(200, json=_envelope(ANSWER)),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.ok
    assert replies == []


async def test_a_response_missing_a_required_field_is_retried_then_recorded_as_an_error(
    routing: Routing,
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_envelope(json.dumps({"other": 1})))

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert calls == MAX_ATTEMPTS
    assert result.status == "error"
    assert result.error is not None and "schema" in result.error


async def test_a_transport_failure_comes_back_as_a_result_not_an_exception(
    routing: Routing,
) -> None:
    """A failed call never raises out of the layer: the caller skips that post."""

    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert result.status == "error"
    assert result.error is not None and "ConnectError" in result.error


async def test_a_4xx_that_will_not_change_is_not_retried(routing: Routing) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, text="no key")

    async with _provider(routing, handler) as provider:
        result = await provider.complete(make_request())

    assert calls == 1
    assert result.status == "error"


async def test_complete_many_keeps_request_order(routing: Routing) -> None:
    provider = FakeProvider(
        [FakeAnswer(content=json.dumps({"items": [str(n)]})) for n in range(4)],
        routing=routing,
    )

    results = await provider.complete_many([make_request(f"post {n}") for n in range(4)])

    assert [json.loads(result.content)["items"][0] for result in results] == ["0", "1", "2", "3"]


# ------------------------------------------------------------------------------- cache


async def test_a_repeat_is_served_from_cache(routing: Routing, cache_root: Path) -> None:
    inner = FakeProvider(FakeAnswer(content=ANSWER), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    first = await provider.complete(make_request())
    second = await provider.complete(make_request())

    assert inner.calls == 1
    assert first.from_cache is False
    assert second.from_cache is True
    assert second.content == first.content
    assert second.usage == first.usage
    assert second.cost_usd == Decimal(0)


async def test_a_one_character_change_misses(routing: Routing, cache_root: Path) -> None:
    inner = FakeProvider(FakeAnswer(content=ANSWER), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    await provider.complete(make_request("пост про ИИ"))
    await provider.complete(make_request("пост про ИИ."))

    assert inner.calls == 2


def test_the_key_moves_with_model_temperature_and_schema(routing: Routing) -> None:
    request = make_request()
    base = cache_key(routing, request)

    assert cache_key(routing, make_request()) == base
    assert cache_key(routing, replace(request, stage="renderer")) != base
    assert cache_key(routing, replace(request, schema={"type": "object"})) != base
    assert cache_key(routing, replace(request, max_output_tokens=512)) != base

    warmer = replace(routing.stage(CANONICALIZER), temperature=0.7)
    hotter = Routing(
        version=routing.version,
        stages={**routing.stages, CANONICALIZER: warmer},
        prices=routing.prices,
    )
    assert cache_key(hotter, request) != base


def test_two_requests_differing_only_in_reasoning_get_different_keys(routing: Routing) -> None:
    """A thinking arm must not be served the non-thinking answer (ADR-072)."""
    request = make_request()
    stage = routing.stage(CANONICALIZER)
    keys = set()
    for reasoning in (False, True, None):
        flipped = Routing(
            version=routing.version,
            stages={**routing.stages, CANONICALIZER: replace(stage, reasoning=reasoning)},
            prices=routing.prices,
        )
        keys.add(cache_key(flipped, request))

    assert len(keys) == 3
    assert cache_key(routing, request) in keys


def test_the_key_does_not_move_with_what_cannot_change_the_answer(routing: Routing) -> None:
    """The stage name is not in the key; the routing it resolves to is."""
    request = make_request()
    twin = replace(routing.stage(CANONICALIZER), stage="dedup_arbiter")
    same_routing = Routing(
        version=routing.version,
        stages={**routing.stages, "dedup_arbiter": twin},
        prices=routing.prices,
    )

    assert cache_key(same_routing, replace(request, stage="dedup_arbiter")) == cache_key(
        routing, request
    )


async def test_a_failure_leaves_no_cache_file(routing: Routing, cache_root: Path) -> None:
    """One bad afternoon must not freeze into every later replay (ADR-065)."""
    inner = FakeProvider(
        [
            FakeAnswer(content="", status="error", error="HTTP 429"),
            FakeAnswer(content=ANSWER),
        ],
        routing=routing,
    )
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    failed = await provider.complete(make_request())
    assert failed.status == "error"
    assert list(cache_root.rglob("*.json")) == []

    recovered = await provider.complete(make_request())
    assert recovered.ok
    assert len(list(cache_root.rglob("*.json"))) == 1


async def test_a_schema_invalid_answer_is_not_cached(routing: Routing, cache_root: Path) -> None:
    """The provider is the usual gate, but the decorator does not trust it to be."""
    inner = FakeProvider(FakeAnswer(content=json.dumps({"other": 1})), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    await provider.complete(make_request())

    assert list(cache_root.rglob("*.json")) == []


async def test_a_corrupt_cache_file_is_a_miss_and_is_overwritten(
    routing: Routing, cache_root: Path
) -> None:
    inner = FakeProvider(FakeAnswer(content=ANSWER), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)
    await provider.complete(make_request())

    path = cache_path(cache_root, cache_key(routing, make_request()))
    path.write_text("{ truncated", encoding="utf-8")

    result = await provider.complete(make_request())

    assert inner.calls == 2
    assert result.from_cache is False
    assert json.loads(path.read_text(encoding="utf-8"))["content"] == ANSWER


async def test_a_hit_reports_the_stored_tokens_so_the_cold_cost_stays_answerable(
    routing: Routing, cache_root: Path
) -> None:
    inner = FakeProvider(
        FakeAnswer(content=ANSWER, usage=LLMUsage(input_tokens=1_200, output_tokens=300)),
        routing=routing,
    )
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    first = await provider.complete(make_request())
    hit = await provider.complete(make_request())

    assert hit.cost_usd == Decimal(0)
    assert provider.cold_cost([first, hit]) == Decimal("0.000150")


async def test_a_hit_bills_nothing(routing: Routing, cache_root: Path) -> None:
    """The file does not hold the bill, so a replay stays byte-identical (ADR-146)."""
    inner = FakeProvider(FakeAnswer(content=ANSWER, billed_usd=Decimal("0.5")), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    first = await provider.complete(make_request())
    hit = await provider.complete(make_request())

    assert first.billed_usd == Decimal("0.5")
    assert hit.from_cache is True
    assert hit.billed_usd == Decimal(0)
    stored = json.loads(provider.path(make_request()).read_text(encoding="utf-8"))
    assert set(stored) == {"v", "content", "model", "provider", "answered_model", "usage"}


async def test_a_hit_made_no_request(routing: Routing, cache_root: Path) -> None:
    """The file of a retried call stores the summed tokens, and no count (ADR-150)."""
    summed = LLMUsage(input_tokens=2_200, output_tokens=500)
    inner = FakeProvider(FakeAnswer(content=ANSWER, usage=summed, paid_attempts=2), routing=routing)
    provider = CachedProvider(inner, routing=routing, root=cache_root)

    first = await provider.complete(make_request())
    hit = await provider.complete(make_request())

    assert first.paid_attempts == 2
    assert hit.from_cache is True
    assert hit.paid_attempts == 0
    assert hit.usage == summed
    assert provider.cold_cost([hit]) == first.cost_usd
    stored = json.loads(provider.path(make_request()).read_text(encoding="utf-8"))
    assert set(stored) == {"v", "content", "model", "provider", "answered_model", "usage"}


async def test_the_cache_file_is_sharded_by_the_first_two_characters(
    routing: Routing, cache_root: Path
) -> None:
    provider = CachedProvider(
        FakeProvider(FakeAnswer(content=ANSWER), routing=routing),
        routing=routing,
        root=cache_root,
    )
    await provider.complete(make_request())

    key = cache_key(routing, make_request())
    assert (cache_root / key[:2] / f"{key}.json").is_file()
    assert list(cache_root.rglob("*.tmp")) == []


# -------------------------------------------------------------------------- validation


def test_parse_answer_separates_bad_json_from_a_bad_shape() -> None:
    assert parse_answer(ANSWER, SCHEMA).ok
    assert "not JSON" in (parse_answer("{oops", SCHEMA).error or "")
    assert "schema" in (parse_answer('{"items": [1]}', SCHEMA).error or "")


def test_the_prompt_digest_ignores_routing_and_follows_the_prompt() -> None:
    request = make_request()

    assert prompt_sha256(request) == prompt_sha256(replace(request, stage="renderer"))
    assert prompt_sha256(request) != prompt_sha256(make_request("другой пост"))


# ---------------------------------------------------------------------------- llm_calls


async def test_every_call_writes_a_row_and_a_hit_writes_one_too(
    session: AsyncSession, routing: Routing, cache_root: Path
) -> None:
    """Unlogged hits would make "the second run costs nothing" uncheckable."""
    provider = CachedProvider(
        FakeProvider(FakeAnswer(content=ANSWER), routing=routing),
        routing=routing,
        root=cache_root,
    )
    results = [await provider.complete(make_request()) for _ in range(2)]

    await record_calls(session, results, "posts", 42)

    rows = (await session.execute(select(LLMCall).order_by(LLMCall.id))).scalars().all()
    assert [row.from_cache for row in rows] == [False, True]
    assert {row.ref_table for row in rows} == {"posts"}
    assert {row.ref_id for row in rows} == {42}
    assert [row.stage for row in rows] == [CANONICALIZER, CANONICALIZER]
    assert rows[1].cost_usd == Decimal(0)
    assert rows[0].cost_usd > 0


async def test_an_error_is_logged_with_its_message(session: AsyncSession, routing: Routing) -> None:
    provider = FakeProvider(
        FakeAnswer(content="", status="error", error="HTTP 429: slow down"),
        routing=routing,
    )

    await record_calls(session, [await provider.complete(make_request())], "posts", 7)

    row = (await session.execute(select(LLMCall))).scalar_one()
    assert row.status == "error"
    assert row.error == "HTTP 429: slow down"


async def test_the_row_holds_the_bill_and_null_stays_null(
    session: AsyncSession, routing: Routing
) -> None:
    provider = FakeProvider(
        [
            FakeAnswer(content=ANSWER, billed_usd=Decimal("0.00001594")),
            FakeAnswer(content=ANSWER, unbilled=True),
        ],
        routing=routing,
    )
    results = [await provider.complete(make_request(f"post {n}")) for n in range(2)]

    await record_calls(session, results, "posts", 42)

    rows = (await session.execute(select(LLMCall).order_by(LLMCall.id))).scalars().all()
    assert [row.billed_usd for row in rows] == [Decimal("0.00001594"), None]
    assert all(row.cost_usd > 0 for row in rows)


async def test_the_row_holds_the_paid_attempts(
    session: AsyncSession, routing: Routing, cache_root: Path
) -> None:
    """One answer, a call summed over three, a call with no answer, and a hit (ADR-150)."""
    provider = CachedProvider(
        FakeProvider(
            [
                FakeAnswer(content=ANSWER),
                FakeAnswer(content="", status="error", error="schema", paid_attempts=3),
                FakeAnswer(
                    content="",
                    usage=LLMUsage(),
                    status="error",
                    error="ConnectError",
                    unbilled=True,
                    paid_attempts=0,
                ),
            ],
            routing=routing,
        ),
        routing=routing,
        root=cache_root,
    )
    results = [await provider.complete(make_request(f"post {n}")) for n in (0, 1, 2, 0)]

    await record_calls(session, results, "posts", 42)

    rows = (await session.execute(select(LLMCall).order_by(LLMCall.id))).scalars().all()
    assert [row.paid_attempts for row in rows] == [1, 3, 0, 0]
    assert [row.from_cache for row in rows] == [False, False, False, True]


async def test_logging_nothing_writes_nothing(session: AsyncSession) -> None:
    await record_calls(session, [], "posts", 1)

    assert (await session.execute(select(func.count()).select_from(LLMCall))).scalar_one() == 0


# ---------------------------------------------------------------------- the billed check

QWEN = "qwen/qwen3.7-flash"
DEEPSEEK = "deepseek/deepseek-v4.1-flash"


def paid(
    table: str,
    billed: str | None,
    *,
    model: str = QWEN,
    provider: str | None = "Alibaba",
    from_cache: bool = False,
    usage: LLMUsage | None = None,
) -> LLMResult:
    """One result with the two costs set by hand, which is all the check reads."""
    return LLMResult(
        stage=CANONICALIZER,
        content=ANSWER,
        usage=LLMUsage(input_tokens=1_000, output_tokens=200) if usage is None else usage,
        model=model,
        provider=provider,
        latency_ms=1,
        from_cache=from_cache,
        prompt_sha256="0" * 64,
        cost_usd=Decimal(table),
        billed_usd=None if billed is None else Decimal(billed),
    )


def check_of(*results: LLMResult) -> BilledCheck:
    check = BilledCheck()
    for result in results:
        check.add(result)
    return check


def test_the_check_is_quiet_when_the_sums_are_equal() -> None:
    """A pair is compared by its sums: one call above and one below is no difference."""
    check = check_of(paid("0.10", "0.13"), paid("0.10", "0.07"))

    assert check.billed_usd == Decimal("0.20")
    assert check.lines() == ["billed $0.2000"]


def test_the_check_is_quiet_when_the_sums_are_5_percent_apart() -> None:
    """More than 5% names a pair. Exactly 5%, in either direction, does not."""
    assert Decimal("0.05") == BILLED_TOLERANCE
    check = check_of(
        paid("1.00", "1.05", provider="Alibaba"),
        paid("1.00", "0.95", provider="DeepInfra"),
    )

    assert not any(pair.differs for pair in check.pairs)
    assert check.lines() == ["billed $2.0000"]


def test_the_check_names_a_pair_above_5_percent_in_each_direction_with_both_sums() -> None:
    """In the order of model and provider. One model at two providers is two pairs."""
    check = check_of(
        paid("0.0500", "0.0400"),
        paid("0.0500", "0.0400"),
        paid("0.0358", "0.0471", model=DEEPSEEK, provider="DeepInfra"),
        paid("0.0100", "0.0100", model=DEEPSEEK, provider="Sail Research"),
    )

    assert check.lines() == [
        "billed $0.1371",
        # The line of the epic, word for word.
        "price row differs: deepseek/deepseek-v4.1-flash at DeepInfra, "
        "table $0.0358, billed $0.0471 (+31.6%)",
        "price row differs: qwen/qwen3.7-flash at Alibaba, table $0.1000, billed $0.0800 (-20.0%)",
    ]


def test_the_check_names_a_bill_against_a_table_sum_of_zero() -> None:
    """No share can be given of zero, so the line carries the two sums only."""
    check = check_of(paid("0", "0.0123"), paid("0", "0", model=DEEPSEEK))

    assert check.lines() == [
        "billed $0.0123",
        "price row differs: qwen/qwen3.7-flash at Alibaba, table $0.0000, billed $0.0123",
    ]


def test_the_check_ignores_cache_hits() -> None:
    """A run with hits only prints the one line. A hit adds to no pair, whatever it holds."""
    check = check_of(
        paid("0", "0", from_cache=True),
        paid("0", None, from_cache=True),
        paid("0", "9", from_cache=True),
    )

    assert check.pairs == []
    assert check.lines() == ["billed $0.0000"]


def test_the_check_counts_a_call_with_tokens_and_no_bill() -> None:
    """A failed call with no answer has no tokens and no bill, and is not counted."""
    check = check_of(
        paid("0.0001", None),
        paid("0", None, provider=None, usage=LLMUsage()),
    )

    assert check.unbilled == 1
    assert check.pairs == []
    assert check.lines() == ["billed $0.0000", "1 paid call(s) carried no billed cost"]


# ------------------------------------------------------------------- the key (ADR-149)

NEW_NAME = "MESHBOWL_OPENROUTER_API_KEY"
OLD_NAME = "OPENROUTER_API_KEY"


def settings_of(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    file: dict[str, str],
    shell: dict[str, str],
) -> Settings:
    """`Settings` from a temp env file, with the two variables set as given and no other.

    Never the real `.env`, and never the key the shell of the day happens to hold.
    """
    for name in (NEW_NAME, OLD_NAME):
        monkeypatch.delenv(name, raising=False)
    for name, value in shell.items():
        monkeypatch.setenv(name, value)
    path = tmp_path / "test.env"
    path.write_text("".join(f"{name}={value}\n" for name, value in file.items()), encoding="utf-8")
    return Settings(_env_file=path)


def test_the_shell_variable_of_another_project_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`OPENROUTER_API_KEY` is a name the code does not know, so it cannot pay here."""
    settings = settings_of(
        tmp_path, monkeypatch, file={NEW_NAME: "project-key"}, shell={OLD_NAME: "another-key"}
    )

    assert settings.meshbowl_openrouter_api_key == "project-key"


def test_the_old_name_in_the_file_is_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither from the file nor from the shell. An alias would bring it back."""
    settings = settings_of(
        tmp_path, monkeypatch, file={OLD_NAME: "old-key"}, shell={OLD_NAME: "another-key"}
    )

    assert settings.meshbowl_openrouter_api_key == ""


def test_the_new_name_in_the_shell_wins_over_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """How the key is swapped for one run. No other work uses that name."""
    settings = settings_of(
        tmp_path, monkeypatch, file={NEW_NAME: "file-key"}, shell={NEW_NAME: "shell-key"}
    )

    assert settings.meshbowl_openrouter_api_key == "shell-key"


async def test_an_empty_key_stops_a_command_and_a_key_gives_the_two_providers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, routing: Routing
) -> None:
    empty = settings_of(tmp_path, monkeypatch, file={}, shell={})
    monkeypatch.setattr("meshbowl.cli.get_settings", lambda: empty)

    with pytest.raises(SystemExit) as caught:
        build_llm_provider(routing, 4)

    assert str(caught.value) == "no OpenRouter key: set MESHBOWL_OPENROUTER_API_KEY in .env"

    keyed = settings_of(tmp_path, monkeypatch, file={NEW_NAME: "project-key"}, shell={})
    monkeypatch.setattr("meshbowl.cli.get_settings", lambda: keyed)

    provider, transport = build_llm_provider(routing, 4)
    try:
        assert isinstance(provider, CachedProvider)
        assert isinstance(transport, OpenRouterProvider)
        assert provider.inner is transport
    finally:
        await transport.aclose()


# ---------------------------------------------------------------------- decision models

DECISION = "arbiter_probe_jev113"

#: The key of ``make_request()`` before ``api`` and ``repeat`` existed, read on 2026-10-14.
CHAT_KEY_BEFORE = "60dde436565123d428b21c24a342493a0d56ce6d295162d27e1cecb2357d7fd8"


def decision_request(**overrides: Any) -> LLMRequest:
    request = LLMRequest(
        stage=DECISION,
        system="Do both items report the same happening?",
        user="Item 1: Вышла модель.\nItem 2: Модель вышла.",
        schema=DECISION_SCHEMA,
    )
    return replace(request, **overrides) if overrides else request


def _decision_envelope(
    answers: dict[str, Any] | None = None,
    *,
    input_tokens: int = 639,
    output_tokens: int = 20,
    cost: float = 0.000026838,
) -> dict[str, Any]:
    """An answer of a decision model, in the shape of the first real call of 2026-10-14."""
    return {
        "model": "typesafe/jev-1.13-20260917",
        "answers": {"q": {"type": "noul", "noul": 0.89}} if answers is None else answers,
        "usage": {"input_tokens": input_tokens, "output_tokens": output_tokens, "cost": cost},
        "id": "gen-dec-1",
        "provider": "TypeSafe",
    }


def _models_file(tmp_path: Path, stage: str) -> Path:
    path = tmp_path / "models.yaml"
    path.write_text(
        f"version: 1\nprices:\n  known/model: {{in: 1.0, out: 0}}\nstages:\n  judge: {stage}\n",
        encoding="utf-8",
    )
    return path


def test_a_stage_calls_a_chat_model_unless_it_says_otherwise(routing: Routing) -> None:
    assert routing.stage(CANONICALIZER).api == "chat"
    assert routing.stage(DECISION).api == "decisions"


def test_an_api_that_is_neither_chat_nor_decisions_raises_at_load(tmp_path: Path) -> None:
    path = _models_file(tmp_path, "{model: known/model, api: completions}")

    with pytest.raises(ValueError, match="judge"):
        Routing.load(path)


@pytest.mark.parametrize(
    "key",
    ["temperature: 0.0", "structured_outputs: true", "reasoning: false", "max_output_tokens: 100"],
)
def test_a_decision_stage_that_names_a_key_it_cannot_use_raises_at_load(
    tmp_path: Path, key: str
) -> None:
    path = _models_file(tmp_path, f"{{model: known/model, api: decisions, {key}}}")

    with pytest.raises(ValueError, match=key.split(":")[0]):
        Routing.load(path)


def test_a_decision_stage_that_names_none_of_them_loads(tmp_path: Path) -> None:
    path = _models_file(
        tmp_path, "{model: known/model, api: decisions, provider_order: [P], total_timeout_s: 60}"
    )

    stage = Routing.load(path).stage("judge")

    # The defaults of the loader are not keys written in the file.
    assert (stage.api, stage.provider_order, stage.total_timeout_s) == ("decisions", ("P",), 60)
    assert (stage.temperature, stage.reasoning, stage.max_output_tokens) == (0.0, None, None)


def test_the_body_of_a_decision_request_holds_one_question_and_the_pin(routing: Routing) -> None:
    request = decision_request(repeat=1)

    body = build_body(routing.stage(DECISION), request)

    # No messages, temperature, output limit, response format or repeat.
    assert body == {
        "model": "typesafe/jev-1.13",
        "state": request.user,
        "questions": {"q": {"type": "noul", "instructions": request.system}},
        "provider": {"order": ["TypeSafe"], "allow_fallbacks": False},
    }


async def test_a_decision_stage_posts_to_its_path_and_a_chat_stage_to_chat_completions(
    routing: Routing,
) -> None:
    paths: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/systemone"):
            return httpx.Response(200, json=_decision_envelope())
        return httpx.Response(200, json=_envelope(ANSWER))

    async with _provider(routing, handler) as provider:
        decided = await provider.complete(decision_request())
        chatted = await provider.complete(make_request())

    assert (decided.ok, chatted.ok) == (True, True)
    assert paths == ["/api/v1/systemone", "/api/v1/chat/completions"]


async def test_the_probability_becomes_the_content_with_its_tokens_bill_and_names(
    routing: Routing,
) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_decision_envelope())

    async with _provider(routing, handler) as provider:
        result = await provider.complete(decision_request())

    assert (result.status, result.content) == ("ok", '{"noul": 0.89}')
    assert parse_answer(result.content, DECISION_SCHEMA).payload == {"noul": 0.89}
    assert result.usage == LLMUsage(input_tokens=639, output_tokens=20)
    # The price row gives the bill of the real call to the last digit.
    assert result.billed_usd == Decimal("0.000026838")
    assert result.cost_usd == Decimal("0.000026838")
    assert (result.provider, result.answered_model) == ("TypeSafe", "typesafe/jev-1.13-20260917")
    assert (result.model, result.paid_attempts) == ("typesafe/jev-1.13", 1)


@pytest.mark.parametrize(
    "answers",
    [
        pytest.param({}, id="no answer"),
        pytest.param({"q": {"type": "noul"}}, id="no number"),
        pytest.param({"q": {"noul": 1.5}}, id="over 1"),
        pytest.param({"q": {"noul": -0.1}}, id="under 0"),
        pytest.param({"q": {"noul": "0.5"}}, id="a string"),
        pytest.param({"q": {"noul": True}}, id="a boolean"),
    ],
)
async def test_an_answer_with_no_probability_from_0_to_1_fails_after_one_attempt(
    routing: Routing, answers: dict[str, Any]
) -> None:
    attempts = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(200, json=_decision_envelope(answers))

    async with _provider(routing, handler) as provider:
        result = await provider.complete(decision_request())

    # The same body would be billed for the same answer, so it is not sent again.
    assert attempts == 1
    assert not result.ok
    assert "answers.q.noul" in (result.error or "")
    assert (result.paid_attempts, result.billed_usd) == (1, Decimal("0.000026838"))


async def test_an_http_error_of_a_decision_call_is_retried(routing: Routing) -> None:
    replies = [
        httpx.Response(502, text="bad gateway"),
        httpx.Response(200, json=_decision_envelope()),
    ]

    async def handler(request: httpx.Request) -> httpx.Response:
        return replies.pop(0)

    async with _provider(routing, handler) as provider:
        result = await provider.complete(decision_request())

    assert result.ok
    assert replies == []


def test_the_key_of_a_chat_request_is_the_key_it_had_before(routing: Routing) -> None:
    assert cache_key(routing, make_request()) == CHAT_KEY_BEFORE
    assert cache_key(routing, make_request(repeat=0)) == CHAT_KEY_BEFORE


def test_a_decision_request_and_a_chat_request_with_the_same_text_have_two_keys(
    tmp_path: Path,
) -> None:
    path = tmp_path / "models.yaml"
    path.write_text(
        "version: 1\nprices:\n  known/model: {in: 1.0, out: 0}\nstages:\n"
        "  chat: {model: known/model, provider_order: [P]}\n"
        "  judge: {model: known/model, provider_order: [P], api: decisions}\n",
        encoding="utf-8",
    )
    twins = Routing.load(path)
    request = decision_request(stage="chat")

    assert cache_key(twins, request) != cache_key(twins, replace(request, stage="judge"))


def test_a_repeat_has_a_key_of_its_own(routing: Routing) -> None:
    assert cache_key(routing, decision_request(repeat=1)) != cache_key(routing, decision_request())
    assert cache_key(routing, make_request(repeat=1)) != CHAT_KEY_BEFORE


async def test_a_decision_answer_is_cached_and_its_repeat_is_asked(
    routing: Routing, cache_root: Path
) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=_decision_envelope())

    async with _provider(routing, handler) as inner:
        provider = CachedProvider(inner, routing=routing, root=cache_root)
        first = await provider.complete(decision_request())
        again = await provider.complete(decision_request())
        repeated = await provider.complete(decision_request(repeat=1))

    assert calls == 2
    assert (again.from_cache, again.content) == (True, first.content)
    assert repeated.from_cache is False


# ------------------------------------------------------------------------------ helpers


def _envelope(
    content: str,
    *,
    prompt: int = 1_000,
    completion: int = 200,
    cost: float | None = None,
    provider: str | None = "DeepInfra",
    model: str | None = None,
) -> dict[str, Any]:
    """An OpenRouter chat-completions response, trimmed to what we read.

    ``cost`` is what OpenRouter billed. Left out, the answer carries no bill. With
    ``provider=None`` the answer names no provider. ``model`` is the model that
    answered; left out, the answer names none.
    """
    usage: dict[str, Any] = {"prompt_tokens": prompt, "completion_tokens": completion}
    if cost is not None:
        usage["cost"] = cost
    envelope: dict[str, Any] = {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": usage,
    }
    if provider is not None:
        envelope["provider"] = provider
    if model is not None:
        envelope["model"] = model
    return envelope


class _provider:
    """An ``OpenRouterProvider`` over a mock transport, with backoff turned off."""

    def __init__(self, routing: Routing, handler: Any) -> None:
        self._routing = routing
        self._handler = handler
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> OpenRouterProvider:
        self._client = httpx.AsyncClient(
            transport=httpx.MockTransport(self._handler),
            base_url="https://openrouter.test/api/v1",
        )
        return OpenRouterProvider(
            Settings(meshbowl_openrouter_api_key="test"),
            self._routing,
            client=self._client,
            sleep=_no_sleep,
        )

    async def __aexit__(self, *exc: object) -> None:
        assert self._client is not None
        await self._client.aclose()


async def _no_sleep(seconds: float) -> None:
    """Retries are asserted by count, never by wall clock."""
    return None
