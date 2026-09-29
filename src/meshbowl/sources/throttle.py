"""Polite scraping: one global token bucket, per-host circuit breaker (ADR-029).

Three separate jobs, kept separate because they fail differently:

:class:`TokenBucket`
    Paces *every* request in the process through one bucket. Politeness is a
    property of our total request rate, so per-channel limiters would not deliver
    it — fourteen channels at "0.3 req/s each" is 4.2 req/s at the source.

:class:`ThrottleDetector`
    Turns one fetch outcome into a throttle signal or nothing. Two of the four
    signals are invisible in the status code: a 200 that parses to zero posts, and
    a cursor that keeps returning the same page.

:class:`CircuitBreaker`
    Holds the backoff. State lives outside the process (Redis in production) so a
    restart cannot forget an open breaker and resume hammering — the failure mode
    an in-process breaker has by construction.

The daily request budget is a hard stop, not a warning: its job is to bound the
damage from a loop that should not exist, and a warning does not bound anything.
"""

from __future__ import annotations

import asyncio
import random
import statistics
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import structlog
import yaml

from meshbowl.sources.base import FetchOutcome

CONFIG_PATH = Path(__file__).resolve().parents[3] / "configs" / "scraping.yaml"

KEY_PREFIX = "meshbowl:scrape"


class ThrottleSignal:
    """The throttle signals stored in ``fetch_log``.

    The first five of ADR-029 are all properties of a response. ``NO_RESPONSE``
    (ADR-050) is the one that is not: it stands for a host that answered nothing
    at all, and it is only written on the fetch where the breaker actually trips.
    """

    RATE_LIMITED = "http_429"
    FORBIDDEN = "http_403"
    EMPTY_PAGE = "empty_page"
    SLOW_RESPONSE = "slow_response"
    REPEATED_PAGE = "repeated_page"
    NO_RESPONSE = "no_response"


class CircuitOpen(RuntimeError):
    """The host is in backoff. Carries the seconds remaining."""

    def __init__(self, host: str, retry_after_s: float) -> None:
        super().__init__(f"circuit open for {host}, retry in {retry_after_s:.0f}s")
        self.host = host
        self.retry_after_s = retry_after_s


class BudgetExhausted(RuntimeError):
    """The hard daily request budget is spent."""

    def __init__(self, spent: int, budget: int) -> None:
        super().__init__(f"daily request budget exhausted: {spent}/{budget}")
        self.spent = spent
        self.budget = budget


# --------------------------------------------------------------------------- config


@dataclass(frozen=True, slots=True)
class ScrapeLimits:
    """Everything in ``configs/scraping.yaml`` that governs request pacing."""

    sweep_per_s: float = 0.3
    backfill_per_s: float = 0.2
    burst: int = 1
    daily_requests: int = 5_000
    breaker_base_s: float = 60.0
    breaker_max_s: float = 1_800.0
    breaker_jitter: float = 0.25
    breaker_fail_threshold: int = 3
    slow_factor: float = 3.0
    slow_consecutive: int = 3
    median_window: int = 50
    median_min_samples: int = 10
    timeout_s: float = 20.0
    user_agent: str = "Mozilla/5.0"
    accept_language: str = "ru"

    @classmethod
    def load(cls, path: Path | None = None) -> ScrapeLimits:
        raw = yaml.safe_load((path or CONFIG_PATH).read_text(encoding="utf-8"))
        rate = raw.get("rate", {})
        budget = raw.get("budget", {})
        breaker = raw.get("breaker", {})
        detection = raw.get("detection", {})
        http = raw.get("http", {})
        return cls(
            sweep_per_s=float(rate.get("sweep_per_s", 0.3)),
            backfill_per_s=float(rate.get("backfill_per_s", 0.2)),
            burst=int(rate.get("burst", 1)),
            daily_requests=int(budget.get("daily_requests", 5_000)),
            breaker_base_s=float(breaker.get("base_seconds", 60)),
            breaker_max_s=float(breaker.get("max_seconds", 1_800)),
            breaker_jitter=float(breaker.get("jitter", 0.25)),
            breaker_fail_threshold=int(breaker.get("fail_threshold", 3)),
            slow_factor=float(detection.get("slow_factor", 3.0)),
            slow_consecutive=int(detection.get("slow_consecutive", 3)),
            median_window=int(detection.get("median_window", 50)),
            median_min_samples=int(detection.get("median_min_samples", 10)),
            timeout_s=float(http.get("timeout_seconds", 20)),
            user_agent=str(http.get("user_agent", "Mozilla/5.0")).strip(),
            accept_language=str(http.get("accept_language", "ru")),
        )


# ----------------------------------------------------------------------- token bucket


class TokenBucket:
    """One global bucket. ``acquire`` returns once a request may be sent.

    The clock and sleep are injectable so the pacing itself can be tested without
    spending the wall-clock time it enforces.
    """

    def __init__(
        self,
        rate_per_s: float,
        burst: int = 1,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate_per_s <= 0:
            raise ValueError("rate_per_s must be positive")
        self.rate_per_s = rate_per_s
        self.capacity = max(1, burst)
        self._clock = clock
        self._sleep = sleep
        self._tokens = float(self.capacity)
        self._updated_at = clock()
        self._lock = asyncio.Lock()

    def _refill(self) -> None:
        now = self._clock()
        elapsed = max(0.0, now - self._updated_at)
        self._updated_at = now
        self._tokens = min(float(self.capacity), self._tokens + elapsed * self.rate_per_s)

    async def acquire(self) -> float:
        """Wait for one token. Returns the seconds spent waiting."""
        async with self._lock:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return 0.0
            wait_s = (1.0 - self._tokens) / self.rate_per_s
            await self._sleep(wait_s)
            self._refill()
            # After sleeping exactly long enough the token is there; spend it
            # without re-checking, or rounding would make the caller wait twice.
            self._tokens = max(0.0, self._tokens - 1.0)
            return wait_s


# ------------------------------------------------------------------ throttle detection


def page_fingerprint(msg_ids: Iterable[int]) -> str:
    """Identity of a page's contents, for spotting a cursor that stopped moving."""
    return ",".join(str(msg_id) for msg_id in sorted(msg_ids))


@dataclass
class ThrottleDetector:
    """Classifies one fetch. Stateful only in the rolling response-time window."""

    limits: ScrapeLimits = field(default_factory=ScrapeLimits)
    _durations: deque[int] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._durations = deque(maxlen=max(1, self.limits.median_window))

    @property
    def median_ms(self) -> float | None:
        if len(self._durations) < self.limits.median_min_samples:
            return None
        return statistics.median(self._durations)

    def classify(self, outcome: FetchOutcome, *, repeated_page: bool = False) -> str | None:
        """The throttle signal for this fetch, or ``None`` if it looked healthy.

        A fetch that produced a signal is left out of the response-time baseline:
        letting throttled responses raise the median is how a slow-response
        detector quietly stops detecting anything.
        """
        signal = self._signal(outcome, repeated_page)
        if signal is None:
            self._durations.append(outcome.duration_ms)
        return signal

    def _signal(self, outcome: FetchOutcome, repeated_page: bool) -> str | None:
        if outcome.status_code == 429:
            return ThrottleSignal.RATE_LIMITED
        if outcome.status_code == 403:
            return ThrottleSignal.FORBIDDEN
        if outcome.throttle_signal:
            return outcome.throttle_signal
        if repeated_page:
            return ThrottleSignal.REPEATED_PAGE
        median = self.median_ms
        if median is not None and outcome.duration_ms > median * self.limits.slow_factor:
            return ThrottleSignal.SLOW_RESPONSE
        return None


# ---------------------------------------------------------------------- breaker store


class BreakerStore(Protocol):
    """The four operations the breaker needs from Redis, and nothing more."""

    async def get_float(self, key: str) -> float | None: ...

    async def set_float(self, key: str, value: float, *, ttl_s: float | None = None) -> None: ...

    async def incr(self, key: str, *, ttl_s: float | None = None) -> int: ...

    async def delete(self, *keys: str) -> None: ...


class MemoryBreakerStore:
    """In-process store. For tests, and for a one-shot script with no Redis."""

    def __init__(self, *, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._values: dict[str, tuple[float, float | None]] = {}

    def _live(self, key: str) -> float | None:
        entry = self._values.get(key)
        if entry is None:
            return None
        value, expires_at = entry
        if expires_at is not None and self._clock() >= expires_at:
            del self._values[key]
            return None
        return value

    async def get_float(self, key: str) -> float | None:
        return self._live(key)

    async def set_float(self, key: str, value: float, *, ttl_s: float | None = None) -> None:
        self._values[key] = (value, None if ttl_s is None else self._clock() + ttl_s)

    async def incr(self, key: str, *, ttl_s: float | None = None) -> int:
        current = self._live(key) or 0.0
        expires_at = self._values.get(key, (0.0, None))[1]
        if expires_at is None and ttl_s is not None:
            expires_at = self._clock() + ttl_s
        self._values[key] = (current + 1, expires_at)
        return int(current + 1)

    async def delete(self, *keys: str) -> None:
        for key in keys:
            self._values.pop(key, None)


class RedisBreakerStore:
    """Redis-backed store, so an open breaker survives a worker restart."""

    def __init__(self, client: Any) -> None:  # redis.asyncio.Redis
        self._client = client

    async def get_float(self, key: str) -> float | None:
        raw = await self._client.get(key)
        return None if raw is None else float(raw)

    async def set_float(self, key: str, value: float, *, ttl_s: float | None = None) -> None:
        if ttl_s is None:
            await self._client.set(key, value)
        else:
            await self._client.set(key, value, ex=max(1, int(ttl_s)))

    async def incr(self, key: str, *, ttl_s: float | None = None) -> int:
        value = int(await self._client.incr(key))
        if value == 1 and ttl_s is not None:
            await self._client.expire(key, max(1, int(ttl_s)))
        return value

    async def delete(self, *keys: str) -> None:
        if keys:
            await self._client.delete(*keys)


# -------------------------------------------------------------------- circuit breaker


class CircuitBreaker:
    """Per-host backoff plus the hard daily request budget.

    Backoff doubles per consecutive trip from ``base_seconds`` and is capped at
    ``max_seconds``, with jitter so several workers do not return in lockstep. A
    clean fetch clears the consecutive-trip count; it does not shorten a backoff
    already in progress, because nothing was fetched during one.
    """

    def __init__(
        self,
        store: BreakerStore,
        limits: ScrapeLimits | None = None,
        *,
        clock: Callable[[], float] = time.time,
        jitter: Callable[[], float] = random.random,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._store = store
        self.limits = limits or ScrapeLimits()
        self._clock = clock
        self._jitter = jitter
        self._now = now

    def _open_key(self, host: str) -> str:
        return f"{KEY_PREFIX}:breaker:{host}:open_until"

    def _trips_key(self, host: str) -> str:
        return f"{KEY_PREFIX}:breaker:{host}:trips"

    def _fails_key(self, host: str) -> str:
        return f"{KEY_PREFIX}:breaker:{host}:fails"

    def _slow_key(self, host: str) -> str:
        return f"{KEY_PREFIX}:breaker:{host}:slow"

    def _budget_key(self) -> str:
        return f"{KEY_PREFIX}:budget:{self._now().date().isoformat()}"

    async def retry_after(self, host: str) -> float:
        """Seconds until the host may be fetched again; 0 when it is closed."""
        open_until = await self._store.get_float(self._open_key(host))
        if open_until is None:
            return 0.0
        return max(0.0, open_until - self._clock())

    async def is_open(self, host: str) -> bool:
        return await self.retry_after(host) > 0.0

    async def check(self, host: str) -> None:
        """Raise if this host must not be fetched right now."""
        remaining = await self.retry_after(host)
        if remaining > 0.0:
            raise CircuitOpen(host, remaining)

    async def charge_budget(self) -> int:
        """Count one request against today's budget. Raises when it is spent."""
        spent = await self._store.incr(self._budget_key(), ttl_s=48 * 3600)
        if spent > self.limits.daily_requests:
            raise BudgetExhausted(spent, self.limits.daily_requests)
        return spent

    def backoff_for(self, trips: int) -> float:
        """Backoff for the n-th consecutive trip, jittered."""
        raw = self.limits.breaker_base_s * (2.0 ** max(0, trips - 1))
        capped = min(raw, self.limits.breaker_max_s)
        spread = self.limits.breaker_jitter
        if spread <= 0:
            return capped
        return capped * (1.0 - spread + 2.0 * spread * self._jitter())

    async def trip(self, host: str, signal: str) -> float:
        """Open the breaker for ``host``. Returns the backoff in seconds."""
        trips = await self._store.incr(self._trips_key(host), ttl_s=24 * 3600)
        delay = self.backoff_for(trips)
        await self._store.set_float(self._open_key(host), self._clock() + delay, ttl_s=delay + 60)
        self._alert(host, signal, trips, delay)
        return delay

    async def record_no_response(self, host: str, *, error: str | None = None) -> float | None:
        """Count a fetch that produced no response. Returns the backoff if it tripped.

        ``None`` means the failure was tolerated and the breaker is still closed.
        The count is consecutive: :meth:`record_success` clears it, so scattered
        transient timeouts never accumulate into a trip (ADR-050).

        ``error`` is carried only so the tolerated fetch logs what the host did.

        The tolerated line is **warning**, one level above the ``info`` of
        :meth:`record_slow_response`, and the asymmetry is deliberate (ADR-060): a
        tolerated slow page is returned and the walk continues, while a silent fetch
        always raises ``FetchFailed`` and has already cost the rest of a channel.
        """
        fails = await self._store.incr(self._fails_key(host), ttl_s=24 * 3600)
        if fails < self.limits.breaker_fail_threshold:
            structlog.get_logger(__name__).warning(
                "silent_fetch_tolerated",
                host=host,
                consecutive_fails=fails,
                threshold=self.limits.breaker_fail_threshold,
                error=error,
            )
            return None
        await self._store.delete(self._fails_key(host))
        return await self.trip(host, ThrottleSignal.NO_RESPONSE)

    async def record_slow_response(
        self, host: str, *, duration_ms: int | None = None, median_ms: float | None = None
    ) -> float | None:
        """Count a fetch slower than the baseline. Returns the backoff if it tripped.

        ``None`` means the slow page was tolerated and the breaker is still closed.
        Slowness is a symptom, not a statement: it is what throttling looks like, and
        equally what one bad minute on our own network looks like. So it trips on the
        third in a row, the way silence does, and :meth:`record_success` clears the
        count (ADR-057).

        ``duration_ms`` and ``median_ms`` are carried only so the tolerated fetch logs
        what it was measured against. Two stalls that open nothing would otherwise
        leave no trace at all.

        The tolerated line is **info**, one level below the ``warning`` of
        :meth:`record_no_response`, and the asymmetry is deliberate (ADR-060): this
        page is returned and the walk continues, so nothing has been lost yet.
        """
        slow = await self._store.incr(self._slow_key(host), ttl_s=24 * 3600)
        if slow < self.limits.slow_consecutive:
            structlog.get_logger(__name__).info(
                "slow_fetch_tolerated",
                host=host,
                consecutive_slow=slow,
                threshold=self.limits.slow_consecutive,
                duration_ms=duration_ms,
                median_ms=None if median_ms is None else round(median_ms, 1),
            )
            return None
        await self._store.delete(self._slow_key(host))
        return await self.trip(host, ThrottleSignal.SLOW_RESPONSE)

    async def record_success(self, host: str) -> None:
        """Forget the consecutive trip, failure *and* slow counts after a healthy fetch."""
        await self._store.delete(
            self._trips_key(host), self._fails_key(host), self._slow_key(host)
        )

    def _alert(self, host: str, signal: str, trips: int, delay: float) -> None:
        # ADR-029 also wants an admin alert; the bot that would deliver it is
        # phase 8, so for now this log line carries every field it will need.
        structlog.get_logger(__name__).warning(
            "circuit_breaker_open",
            host=host,
            signal=signal,
            consecutive_trips=trips,
            backoff_s=round(delay, 1),
        )
