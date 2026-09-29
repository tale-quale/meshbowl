"""Pacing, throttle detection and backoff (ADR-029).

The bucket and breaker are driven by injected clocks, so these tests assert the
real timing arithmetic without spending the wall-clock seconds it enforces.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from structlog.testing import capture_logs

from meshbowl.sources.base import FetchOutcome
from meshbowl.sources.throttle import (
    BudgetExhausted,
    CircuitBreaker,
    CircuitOpen,
    MemoryBreakerStore,
    ScrapeLimits,
    ThrottleDetector,
    ThrottleSignal,
    TokenBucket,
    page_fingerprint,
)


class FakeClock:
    """A monotonic clock that only moves when something sleeps on it."""

    def __init__(self, start: float = 1_000.0) -> None:
        self.now = start
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def advance(self, seconds: float) -> None:
        self.now += seconds


def outcome(
    *, status_code: int | None = 200, duration_ms: int = 1_000, posts: int = 10, signal=None
) -> FetchOutcome:
    return FetchOutcome(
        url="https://t.me/s/exploitex",
        status_code=status_code,
        bytes=80_000,
        duration_ms=duration_ms,
        posts_parsed=posts,
        throttle_signal=signal,
    )


# ------------------------------------------------------------------------ token bucket


async def test_first_request_is_not_delayed() -> None:
    clock = FakeClock()
    bucket = TokenBucket(0.3, burst=1, clock=clock, sleep=clock.sleep)

    assert await bucket.acquire() == 0.0
    assert clock.slept == []


async def test_bucket_paces_a_sweep_at_the_configured_rate() -> None:
    """14 channels at 0.3 req/s is ~45s for a full sweep, as ADR-029 states."""
    clock = FakeClock()
    bucket = TokenBucket(0.3, burst=1, clock=clock, sleep=clock.sleep)

    start = clock.now
    for _ in range(14):
        await bucket.acquire()
    elapsed = clock.now - start

    assert 43.0 <= elapsed <= 44.0
    assert clock.slept == pytest.approx([1 / 0.3] * 13)


async def test_idle_time_refills_the_bucket() -> None:
    clock = FakeClock()
    bucket = TokenBucket(0.3, burst=1, clock=clock, sleep=clock.sleep)

    await bucket.acquire()
    clock.advance(10.0)

    assert await bucket.acquire() == 0.0
    assert clock.slept == []


async def test_burst_is_capped_at_capacity() -> None:
    clock = FakeClock()
    bucket = TokenBucket(0.3, burst=2, clock=clock, sleep=clock.sleep)
    clock.advance(600.0)  # a long idle period cannot bank 180 requests

    assert await bucket.acquire() == 0.0
    assert await bucket.acquire() == 0.0
    assert await bucket.acquire() == pytest.approx(1 / 0.3)


async def test_backfill_rate_is_one_request_every_five_seconds() -> None:
    clock = FakeClock()
    limits = ScrapeLimits.load()
    bucket = TokenBucket(limits.backfill_per_s, clock=clock, sleep=clock.sleep)

    await bucket.acquire()

    assert await bucket.acquire() == pytest.approx(5.0)


def test_rate_must_be_positive() -> None:
    with pytest.raises(ValueError):
        TokenBucket(0.0)


# ------------------------------------------------------------------ throttle detection


def test_a_healthy_fetch_produces_no_signal() -> None:
    detector = ThrottleDetector()

    assert detector.classify(outcome()) is None


@pytest.mark.parametrize(
    ("status", "expected"),
    [(429, ThrottleSignal.RATE_LIMITED), (403, ThrottleSignal.FORBIDDEN)],
)
def test_block_status_codes_are_signals(status: int, expected: str) -> None:
    assert ThrottleDetector().classify(outcome(status_code=status)) == expected


def test_a_two_hundred_that_parses_to_nothing_is_a_soft_block() -> None:
    detector = ThrottleDetector()
    soft = outcome(posts=0, signal=ThrottleSignal.EMPTY_PAGE)

    assert detector.classify(soft) == ThrottleSignal.EMPTY_PAGE


def test_a_cursor_that_stopped_moving_is_a_signal() -> None:
    detector = ThrottleDetector()

    assert detector.classify(outcome(), repeated_page=True) == ThrottleSignal.REPEATED_PAGE


def test_slow_response_needs_a_baseline_first() -> None:
    """A cold start must not trip: with no median there is nothing to be 3x of."""
    detector = ThrottleDetector()

    assert detector.classify(outcome(duration_ms=60_000)) is None
    assert detector.median_ms is None


def test_response_slower_than_three_times_the_median_is_a_signal() -> None:
    detector = ThrottleDetector()
    for _ in range(detector.limits.median_min_samples):
        detector.classify(outcome(duration_ms=1_000))

    assert detector.median_ms == 1_000
    assert detector.classify(outcome(duration_ms=2_900)) is None
    assert detector.classify(outcome(duration_ms=3_100)) == ThrottleSignal.SLOW_RESPONSE


def test_throttled_responses_stay_out_of_the_baseline() -> None:
    """Otherwise slow responses raise the median and the detector goes blind."""
    detector = ThrottleDetector()
    for _ in range(detector.limits.median_min_samples):
        detector.classify(outcome(duration_ms=1_000))

    for _ in range(20):
        assert detector.classify(outcome(duration_ms=9_000)) == ThrottleSignal.SLOW_RESPONSE
    assert detector.median_ms == 1_000


def test_page_fingerprint_ignores_order() -> None:
    assert page_fingerprint([3, 1, 2]) == page_fingerprint([1, 2, 3])
    assert page_fingerprint([1, 2]) != page_fingerprint([1, 2, 3])


# -------------------------------------------------------------------- circuit breaker


def breaker(clock: FakeClock, **kwargs) -> CircuitBreaker:
    return CircuitBreaker(
        MemoryBreakerStore(clock=clock),
        ScrapeLimits(),
        clock=clock,
        jitter=lambda: 0.5,  # midpoint: no jitter, so the arithmetic is assertable
        now=lambda: datetime(2026, 9, 28, tzinfo=UTC),
        **kwargs,
    )


async def test_a_closed_breaker_lets_requests_through() -> None:
    cb = breaker(FakeClock())

    assert await cb.is_open("t.me") is False
    await cb.check("t.me")


async def test_first_trip_backs_off_sixty_seconds() -> None:
    clock = FakeClock()
    cb = breaker(clock)

    assert await cb.trip("t.me", ThrottleSignal.RATE_LIMITED) == pytest.approx(60.0)
    with pytest.raises(CircuitOpen) as raised:
        await cb.check("t.me")
    assert raised.value.retry_after_s == pytest.approx(60.0)
    assert raised.value.host == "t.me"


async def test_consecutive_trips_double_the_backoff_up_to_thirty_minutes() -> None:
    cb = breaker(FakeClock())

    assert [cb.backoff_for(n) for n in (1, 2, 3, 4, 5, 6)] == pytest.approx(
        [60, 120, 240, 480, 960, 1800]
    )
    assert cb.backoff_for(20) == pytest.approx(1800.0)


async def test_jitter_spreads_the_return_without_leaving_the_band() -> None:
    clock = FakeClock()
    low = CircuitBreaker(MemoryBreakerStore(clock=clock), ScrapeLimits(), jitter=lambda: 0.0)
    high = CircuitBreaker(MemoryBreakerStore(clock=clock), ScrapeLimits(), jitter=lambda: 1.0)

    assert low.backoff_for(1) == pytest.approx(45.0)
    assert high.backoff_for(1) == pytest.approx(75.0)


async def test_the_breaker_closes_once_the_backoff_has_elapsed() -> None:
    clock = FakeClock()
    cb = breaker(clock)
    await cb.trip("t.me", ThrottleSignal.FORBIDDEN)

    clock.advance(59.0)
    assert await cb.is_open("t.me") is True

    clock.advance(2.0)
    assert await cb.is_open("t.me") is False
    await cb.check("t.me")


async def test_a_healthy_fetch_resets_the_escalation() -> None:
    clock = FakeClock()
    cb = breaker(clock)

    await cb.trip("t.me", ThrottleSignal.RATE_LIMITED)
    await cb.trip("t.me", ThrottleSignal.RATE_LIMITED)
    clock.advance(200.0)
    await cb.record_success("t.me")

    assert await cb.trip("t.me", ThrottleSignal.RATE_LIMITED) == pytest.approx(60.0)


async def test_breaker_state_outlives_the_object_that_opened_it() -> None:
    """State is external precisely so a restart cannot resume hammering."""
    clock = FakeClock()
    store = MemoryBreakerStore(clock=clock)
    opener = CircuitBreaker(store, ScrapeLimits(), clock=clock, jitter=lambda: 0.5)
    await opener.trip("t.me", ThrottleSignal.EMPTY_PAGE)

    after_restart = CircuitBreaker(store, ScrapeLimits(), clock=clock, jitter=lambda: 0.5)

    assert await after_restart.is_open("t.me") is True


async def test_hosts_back_off_independently() -> None:
    clock = FakeClock()
    cb = breaker(clock)

    await cb.trip("t.me", ThrottleSignal.RATE_LIMITED)

    assert await cb.is_open("t.me") is True
    assert await cb.is_open("telegram.org") is False


# ------------------------------------------------------------------------ daily budget


async def test_budget_counts_requests_and_then_stops_them() -> None:
    clock = FakeClock()
    cb = CircuitBreaker(
        MemoryBreakerStore(clock=clock),
        ScrapeLimits(daily_requests=3),
        clock=clock,
        now=lambda: datetime(2026, 9, 28, tzinfo=UTC),
    )

    assert [await cb.charge_budget() for _ in range(3)] == [1, 2, 3]
    with pytest.raises(BudgetExhausted) as raised:
        await cb.charge_budget()
    assert (raised.value.spent, raised.value.budget) == (4, 3)


async def test_budget_is_per_calendar_day() -> None:
    clock = FakeClock()
    store = MemoryBreakerStore(clock=clock)
    day = datetime(2026, 9, 28, tzinfo=UTC)
    cb = CircuitBreaker(store, ScrapeLimits(daily_requests=1), clock=clock, now=lambda: day)
    await cb.charge_budget()

    tomorrow = CircuitBreaker(
        store,
        ScrapeLimits(daily_requests=1),
        clock=clock,
        now=lambda: datetime(2026, 9, 29, tzinfo=UTC),
    )

    assert await tomorrow.charge_budget() == 1


# ------------------------------------------------------------------- silent host


async def test_two_failures_in_a_row_leave_the_breaker_closed() -> None:
    """A single transient timeout should cost nothing, and so should a second."""
    cb = breaker(FakeClock())

    assert await cb.record_no_response("t.me") is None
    assert await cb.record_no_response("t.me") is None
    assert await cb.is_open("t.me") is False


async def test_the_third_failure_in_a_row_opens_the_breaker() -> None:
    clock = FakeClock()
    cb = breaker(clock)

    await cb.record_no_response("t.me")
    await cb.record_no_response("t.me")

    assert await cb.record_no_response("t.me") == pytest.approx(60.0)
    with pytest.raises(CircuitOpen):
        await cb.check("t.me")


async def test_a_success_in_between_makes_the_failures_non_consecutive() -> None:
    cb = breaker(FakeClock())

    await cb.record_no_response("t.me")
    await cb.record_no_response("t.me")
    await cb.record_success("t.me")
    await cb.record_no_response("t.me")
    await cb.record_no_response("t.me")

    assert await cb.is_open("t.me") is False


async def test_a_success_clears_the_failure_count_as_well_as_the_trips() -> None:
    """Both keys, or the next silent spell would trip early and back off long."""
    clock = FakeClock()
    cb = breaker(clock)

    await cb.record_no_response("t.me")
    await cb.record_no_response("t.me")
    await cb.record_no_response("t.me")
    clock.advance(200.0)
    await cb.record_success("t.me")

    assert await cb.record_no_response("t.me") is None
    assert await cb.record_no_response("t.me") is None
    # Base backoff again, not doubled: the trip count went with it.
    assert await cb.record_no_response("t.me") == pytest.approx(60.0)


# -------------------------------------------------------------------- slow host


async def test_two_slow_pages_in_a_row_leave_the_breaker_closed() -> None:
    """ADR-057: healthy pages run 940-1433 ms, so one crossing of the 3x line is
    far more likely our own network than the source pushing back."""
    cb = breaker(FakeClock())

    assert await cb.record_slow_response("t.me") is None
    assert await cb.record_slow_response("t.me") is None
    assert await cb.is_open("t.me") is False


async def test_the_third_slow_page_in_a_row_opens_the_breaker() -> None:
    cb = breaker(FakeClock())

    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")

    assert await cb.record_slow_response("t.me") == pytest.approx(60.0)
    with pytest.raises(CircuitOpen):
        await cb.check("t.me")


async def test_a_healthy_page_in_between_makes_the_slow_ones_non_consecutive() -> None:
    cb = breaker(FakeClock())

    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")
    await cb.record_success("t.me")
    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")

    assert await cb.is_open("t.me") is False


async def test_slow_and_silent_are_counted_separately() -> None:
    """Two symptoms, two counters. Mixing them would trip on evidence of neither."""
    cb = breaker(FakeClock())

    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")
    assert await cb.record_no_response("t.me") is None
    assert await cb.record_no_response("t.me") is None

    assert await cb.is_open("t.me") is False


async def test_a_success_clears_the_slow_count_as_well_as_the_trips() -> None:
    clock = FakeClock()
    cb = breaker(clock)

    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")
    await cb.record_slow_response("t.me")
    clock.advance(200.0)
    await cb.record_success("t.me")

    assert await cb.record_slow_response("t.me") is None
    assert await cb.record_slow_response("t.me") is None
    # Base backoff again, not doubled: the trip count went with it.
    assert await cb.record_slow_response("t.me") == pytest.approx(60.0)


def test_tolerated_slow_pages_still_stay_out_of_the_baseline() -> None:
    """The detector is unchanged by ADR-057, and this is why that matters.

    Tolerating two slow pages per trip makes a rising median more reachable, not
    less. If slow fetches joined the baseline, three of them in a row would lift it
    until nothing looked slow again -- and the breaker would never open.
    """
    detector = ThrottleDetector()
    for _ in range(detector.limits.median_min_samples):
        detector.classify(outcome(duration_ms=1_000))

    for _ in range(3):
        assert detector.classify(outcome(duration_ms=3_500)) == ThrottleSignal.SLOW_RESPONSE
    assert detector.median_ms == 1_000


# --------------------------------------------------------- what a tolerated fetch says


async def test_the_first_two_silent_fetches_say_how_close_the_breaker_is() -> None:
    """ADR-060: below the threshold there is no signal and no backoff, so without
    this line a spell that ends at two reads like two unrelated timeouts."""
    cb = breaker(FakeClock())

    with capture_logs() as logs:
        await cb.record_no_response("t.me", error="ReadTimeout: timed out")
        await cb.record_no_response("t.me", error="ReadTimeout: timed out")

    tolerated = [line for line in logs if line["event"] == "silent_fetch_tolerated"]
    assert [line["log_level"] for line in tolerated] == ["warning", "warning"]
    assert [line["consecutive_fails"] for line in tolerated] == [1, 2]
    assert [line["threshold"] for line in tolerated] == [3, 3]
    assert [line["host"] for line in tolerated] == ["t.me", "t.me"]


async def test_the_tolerated_silent_line_carries_the_error_text() -> None:
    cb = breaker(FakeClock())

    with capture_logs() as logs:
        await cb.record_no_response("t.me", error="ConnectTimeout: t.me timed out")

    assert logs[0]["event"] == "silent_fetch_tolerated"
    assert logs[0]["error"] == "ConnectTimeout: t.me timed out"


async def test_the_silent_fetch_that_trips_logs_the_breaker_and_not_tolerance() -> None:
    """One event per fetch. A tolerated line beside ``circuit_breaker_open`` would
    say the breaker stayed closed on the fetch that opened it."""
    cb = breaker(FakeClock())
    await cb.record_no_response("t.me", error="ReadTimeout: timed out")
    await cb.record_no_response("t.me", error="ReadTimeout: timed out")

    with capture_logs() as logs:
        await cb.record_no_response("t.me", error="ReadTimeout: timed out")

    events = [line["event"] for line in logs]
    assert events == ["circuit_breaker_open"]
    assert logs[0]["signal"] == ThrottleSignal.NO_RESPONSE


async def test_a_tolerated_slow_fetch_says_what_it_was_measured_against() -> None:
    """Backfill for ADR-057: nothing proved this line existed, which is how the
    silent one stayed missing until ADR-060."""
    cb = breaker(FakeClock())

    with capture_logs() as logs:
        await cb.record_slow_response("t.me", duration_ms=3_500, median_ms=1_117.0)

    assert logs[0]["event"] == "slow_fetch_tolerated"
    assert logs[0]["log_level"] == "info"
    assert logs[0]["consecutive_slow"] == 1
    assert logs[0]["threshold"] == 3
    assert logs[0]["duration_ms"] == 3_500
    assert logs[0]["median_ms"] == pytest.approx(1_117.0)


# ------------------------------------------------------------------------------ config


def test_configured_limits_match_the_adr() -> None:
    limits = ScrapeLimits.load()

    assert limits.sweep_per_s == 0.3
    assert limits.backfill_per_s == 0.2
    assert limits.breaker_base_s == 60
    assert limits.breaker_max_s == 1800
    assert limits.breaker_fail_threshold == 3
    assert limits.slow_factor == 3.0
    assert limits.slow_consecutive == 3
    assert limits.daily_requests > 0
    assert "ru" in limits.accept_language
    assert "\n" not in limits.user_agent
