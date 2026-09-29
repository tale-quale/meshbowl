"""Transport behaviour of the ``t.me/s`` adapter (ADR-029).

The fixtures are served through an ``httpx.MockTransport``, so these tests
exercise the real client, the real pacing and the real breaker without a network.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest

from meshbowl.sources.base import SourceAdapter
from meshbowl.sources.throttle import (
    BudgetExhausted,
    CircuitBreaker,
    CircuitOpen,
    MemoryBreakerStore,
    ScrapeLimits,
    ThrottleDetector,
    ThrottleSignal,
    TokenBucket,
)
from meshbowl.sources.tme_web import (
    FetchFailed,
    TmeWebAdapter,
    make_client,
)
from tests.conftest import load_fixture

NOW = datetime(2026, 9, 24, 20, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


class Recorder:
    """Serves fixtures and remembers what was asked for."""

    def __init__(self, *, status: int = 200, body: str | None = None) -> None:
        self.status = status
        self.body = body
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status, text="blocked")
        username = request.url.path.removeprefix("/s/")
        text = self.body if self.body is not None else load_fixture(username)
        return httpx.Response(200, text=text, headers={"content-type": "text/html"})

    @property
    def urls(self) -> list[str]:
        return [str(request.url) for request in self.requests]


def build(recorder: Recorder, clock: FakeClock | None = None, **kwargs) -> TmeWebAdapter:
    clock = clock or FakeClock()
    limits = kwargs.pop("limits", ScrapeLimits())
    store = MemoryBreakerStore(clock=clock)
    kwargs.setdefault("bucket", TokenBucket(limits.sweep_per_s, clock=clock, sleep=clock.sleep))
    kwargs.setdefault(
        "breaker",
        CircuitBreaker(store, limits, clock=clock, jitter=lambda: 0.5, now=lambda: NOW),
    )
    kwargs.setdefault("detector", ThrottleDetector(limits))
    return TmeWebAdapter(
        make_client(limits, transport=httpx.MockTransport(recorder)),
        limits=limits,
        now=lambda: NOW,
        monotonic=clock,
        **kwargs,
    )


# ------------------------------------------------------------------------- the contract


def test_the_adapter_satisfies_the_source_contract() -> None:
    assert isinstance(build(Recorder()), SourceAdapter)


async def test_fetching_a_page_returns_the_parsed_channel_page() -> None:
    recorder = Recorder()
    async with build(recorder) as adapter:
        page = await adapter.fetch_page("exploitex")

    assert recorder.urls == ["https://t.me/s/exploitex"]
    assert len(page.posts) == 7
    assert page.canonical_username == "exploitex"
    assert page.fetched_at == NOW
    assert page.outcome.status_code == 200
    assert page.outcome.posts_parsed == 7
    assert page.outcome.throttle_signal is None
    assert page.outcome.bytes > 0


async def test_the_requested_name_reaches_the_url_and_the_canonical_one_the_posts() -> None:
    recorder = Recorder()
    async with build(recorder) as adapter:
        page = await adapter.fetch_page("zadrot")

    assert recorder.urls == ["https://t.me/s/zadrot"]
    assert page.requested_username == "zadrot"
    assert page.canonical_username == "remedia"
    assert page.is_alias is True


async def test_pagination_passes_the_cursor_through() -> None:
    recorder = Recorder()
    async with build(recorder) as adapter:
        await adapter.fetch_page("exploitex", before=36858)

    assert recorder.urls == ["https://t.me/s/exploitex?before=36858"]


async def test_headers_are_one_plain_identity() -> None:
    recorder = Recorder()
    limits = ScrapeLimits.load()
    async with build(recorder, limits=limits) as adapter:
        await adapter.fetch_page("provod")
        await adapter.fetch_page("yandex")

    agents = {request.headers["user-agent"] for request in recorder.requests}
    assert len(agents) == 1  # no rotation
    assert agents == {limits.user_agent}
    assert {request.headers["accept-language"] for request in recorder.requests} == {
        limits.accept_language
    }


# ------------------------------------------------------------------------------ pacing


async def test_every_channel_in_a_sweep_goes_through_one_bucket() -> None:
    """Politeness is a property of the total rate, so the bucket is not per host."""
    recorder = Recorder()
    clock = FakeClock()
    async with build(recorder, clock) as adapter:
        for username in ("exploitex", "provod", "yandex", "whackdoor"):
            await adapter.fetch_page(username)

    assert len(recorder.requests) == 4
    assert clock.now == pytest.approx(3 / 0.3, abs=0.01)


# -------------------------------------------------------------------- throttle signals


async def test_an_http_error_comes_back_as_a_post_less_page_not_an_exception() -> None:
    """The caller still has to write a ``fetch_log`` row for it."""
    recorder = Recorder(status=429)
    async with build(recorder) as adapter:
        page = await adapter.fetch_page("exploitex")

    assert page.posts == ()
    assert page.outcome.status_code == 429
    assert page.outcome.error == "HTTP 429"
    assert page.outcome.throttle_signal == ThrottleSignal.RATE_LIMITED


async def test_an_http_error_trips_the_breaker() -> None:
    recorder = Recorder(status=403)
    clock = FakeClock()
    adapter = build(recorder, clock)
    async with adapter:
        page = await adapter.fetch_page("exploitex")
        assert page.outcome.throttle_signal == ThrottleSignal.FORBIDDEN

        with pytest.raises(CircuitOpen):
            await adapter.fetch_page("provod")

    assert len(recorder.requests) == 1  # the second channel was never contacted


async def test_a_two_hundred_with_no_posts_trips_the_breaker_too() -> None:
    recorder = Recorder(body='<section class="tgme_channel_history"></section>')
    adapter = build(recorder)
    async with adapter:
        page = await adapter.fetch_page("exploitex")

        assert page.outcome.status_code == 200
        assert page.outcome.throttle_signal == ThrottleSignal.EMPTY_PAGE
        with pytest.raises(CircuitOpen):
            await adapter.fetch_page("exploitex")


async def test_a_cursor_that_returns_the_same_page_is_caught() -> None:
    recorder = Recorder()
    adapter = build(recorder)
    async with adapter:
        first = await adapter.fetch_page("exploitex")
        assert first.outcome.throttle_signal is None

        # Same channel, a cursor we have not seen, and the identical page back.
        repeated = await adapter.fetch_page("exploitex", before=first.next_before)

    assert repeated.outcome.throttle_signal == ThrottleSignal.REPEATED_PAGE


async def test_the_same_page_on_the_newest_cursor_is_not_a_signal() -> None:
    """Two sweeps of a quiet channel legitimately see the same posts."""
    recorder = Recorder()
    async with build(recorder) as adapter:
        await adapter.fetch_page("exploitex")
        second = await adapter.fetch_page("exploitex")

    assert second.outcome.throttle_signal is None


async def test_a_healthy_fetch_clears_an_earlier_escalation() -> None:
    recorder = Recorder(status=429)
    clock = FakeClock()
    store = MemoryBreakerStore(clock=clock)
    breaker = CircuitBreaker(
        store, ScrapeLimits(), clock=clock, jitter=lambda: 0.5, now=lambda: NOW
    )

    async with build(recorder, clock, breaker=breaker) as adapter:
        await adapter.fetch_page("exploitex")
    assert await breaker.retry_after("t.me") == pytest.approx(60.0)

    clock.now += 61.0
    async with build(Recorder(), clock, breaker=breaker) as adapter:
        await adapter.fetch_page("exploitex")

    assert await breaker.is_open("t.me") is False
    assert breaker.backoff_for(1) == pytest.approx(60.0)


# -------------------------------------------------------------- failures and the budget


async def test_a_request_that_never_answers_raises_with_its_outcome() -> None:
    def explode(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("no route", request=request)

    adapter = build(Recorder())
    adapter._client = make_client(transport=httpx.MockTransport(explode))
    async with adapter:
        with pytest.raises(FetchFailed) as raised:
            await adapter.fetch_page("exploitex")

    outcome = raised.value.outcome
    assert outcome.status_code is None
    assert outcome.posts_parsed == 0
    assert outcome.url == "https://t.me/s/exploitex"
    assert outcome.error is not None and "ConnectTimeout" in outcome.error


async def test_the_daily_budget_stops_a_runaway_loop() -> None:
    recorder = Recorder()
    clock = FakeClock()
    limits = ScrapeLimits(daily_requests=2)
    breaker = CircuitBreaker(MemoryBreakerStore(clock=clock), limits, clock=clock, now=lambda: NOW)
    async with build(recorder, clock, limits=limits, breaker=breaker) as adapter:
        await adapter.fetch_page("exploitex")
        await adapter.fetch_page("provod")
        with pytest.raises(BudgetExhausted):
            await adapter.fetch_page("yandex")

    assert len(recorder.requests) == 2


async def test_nothing_is_sent_while_the_breaker_is_open() -> None:
    recorder = Recorder()
    clock = FakeClock()
    store = MemoryBreakerStore(clock=clock)
    breaker = CircuitBreaker(
        store, ScrapeLimits(), clock=clock, jitter=lambda: 0.5, now=lambda: NOW
    )
    await breaker.trip("t.me", ThrottleSignal.RATE_LIMITED)

    async with build(recorder, clock, breaker=breaker) as adapter:
        with pytest.raises(CircuitOpen) as raised:
            await adapter.fetch_page("exploitex")

        clock.now += 61.0
        page = await adapter.fetch_page("exploitex")

    assert raised.value.retry_after_s == pytest.approx(60.0)
    assert len(page.posts) == 7
    assert len(recorder.requests) == 1
