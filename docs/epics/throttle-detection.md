# Throttle detection

Phase 1. How we notice that the source is pushing back, and what we do about it.

Decisions and their reasoning live in `decision-log.md` (ADR-029, ADR-050, ADR-057, ADR-060).
This file is the design.

---

## Why this exists

We read `t.me/s` as a guest. Nobody sells us this access and nobody owes it to us.
The relationship is cooperative on purpose: one realistic user agent, one connection
pool, no rotation, no proxies. Evasion posture would be the wrong thing to build
(ADR-029).

That leaves one obligation. When the source signals that it has had enough, we must
notice and back off — quickly, and without being told twice. And it leaves one
failure mode to avoid: backing off when nothing was wrong, which wastes the crawl
window and teaches nobody anything.

---

## The three jobs, kept apart

They live in `sources/throttle.py` and fail differently, which is why they are three
objects rather than one.

1. **`TokenBucket`** paces every request in the process through one bucket.
   Politeness is a property of our *total* rate. Fourteen channels at "0.3 req/s
   each" is 4.2 req/s at the source, which is not what anyone meant.
2. **`ThrottleDetector`** turns one fetch outcome into a signal or into nothing. It
   is stateful only in the rolling window of healthy response times.
3. **`CircuitBreaker`** holds the backoff and the hard daily budget. Its state lives
   in Redis, so a restarted worker cannot forget an open breaker and resume
   hammering.

The adapter calls them in a fixed order: ask the breaker whether the host may be
touched, charge the budget, take a token, then send. Pacing a request we are not
allowed to send would waste a token and hide the open breaker behind a delay.

---

## The six signals

| signal | what it is | trips on |
|---|---|---|
| `http_429` | the source said so | the first one |
| `http_403` | the source said so, harder | the first one |
| `empty_page` | a 200 that parses to zero posts | the first one |
| `repeated_page` | a `?before=` cursor returning the same page | the first one |
| `slow_response` | slower than 3x the rolling median | the **third in a row** |
| `no_response` | timeout, reset, DNS failure | the **third in a row** |

The split down the right-hand column is the whole design.

The first four are **statements**. A 429 is the source using its words. An empty page
or a stuck cursor is the source lying to us in a way that has no innocent reading.
One is enough, because one is already unambiguous.

The last two are **symptoms**. A slow page or a dead connection is what throttling
looks like, but it is also what a bad minute on our own network looks like. Neither
carries its own proof, so neither trips alone.

Three in a row is where both thresholds sit, because a genuinely throttling host
produces them back to back, while noise does not.

### Why slowness had to move

`slow_response` used to trip on the first crossing. The first real corpus capture
stopped twice because of it — once after 35 requests, about three minutes in, on a
run with no 429, no 403 and no empty page anywhere in it (ADR-057).

The measurement explains why. Sixteen probe pages of 2026-09-24 ran 940-1433 ms, a
median of 1117 ms, and the slowest was only 1.28x the median. At a factor of 3.0 the
trip line sits near 3,350 ms — nowhere near the observed spread. Page size does not
account for it either: the largest of the sixteen was not the slowest.

So a page crossing that line is a real outlier, and a single real outlier is exactly
what one unlucky TLS handshake produces. Three of them in a row is not.

---

## Two rules that keep the detector honest

**A slow fetch never joins the baseline.** Throttled responses that raise the median
are how a slow-response detector quietly stops detecting anything. That mattered
before; it matters more now that two slow fetches are tolerated per trip.

**A recorded signal always means the breaker opened.** The tolerated fetches — the
first two slow pages, the first two silences — are stored in full, but their
`throttle_signal` stays empty. Anything else would make the field mean two things,
and every reader of `fetch_log` would have to ask which one (ADR-050, ADR-057).

What names the tolerated fetches instead is `duration_ms`, stored beside every fetch.

---

## What a tolerated fetch says

Both symptom signals tolerate their first two occurrences, so both have a path where
the breaker counts and nothing else happens. Each logs that path, and they log it at
different levels on purpose (ADR-060).

| method | event | level |
|---|---|---|
| `record_slow_response` | `slow_fetch_tolerated` | info |
| `record_no_response` | `silent_fetch_tolerated` | warning |

Both lines carry the host, the consecutive count and the threshold, so the line says
how close the breaker is. The slow one adds `duration_ms` and the median it was
measured against. The silent one adds the error text.

The levels differ because the costs differ. A tolerated slow page is returned and the
walk continues; nothing is lost. A silent fetch always raises `FetchFailed`, and both
callers end that channel's walk on it, so a tolerated silent fetch has already cost
the rest of a channel. It is the line worth keeping under `LOG_LEVEL=WARNING`.

Neither line sets a `throttle_signal`. Under ADR-050 that field means the breaker
opened, and on these fetches it did not. The fetch that does open it logs
`circuit_breaker_open` instead, never a tolerated line.

---

## Where the evidence lives

A live sweep writes `fetch_log`, which carries `duration_ms` already. A capture
writes no database row at all, by design (ADR-053) — its journal is
`manifest.json`, and its `PageRecord` mirrors most of `fetch_log`.

It did not mirror `duration_ms`, which is why the run that caused ADR-057 left no
response times behind and no threshold could be argued from data. It does now.

The field is optional. The committed `2026-09-14_2026-09-27` snapshot has it empty
and stays readable, so `MANIFEST_VERSION` does not move.

---

## After a trip

Unchanged by ADR-057, and worth stating because it bounds the cost of a false
positive. Backoff starts at 60s, doubles per consecutive trip, is capped at 30
minutes, and carries jitter so parallel workers do not return in lockstep. A clean
fetch clears the consecutive-trip count. It does not shorten a backoff in progress,
because nothing was fetched during one.

A capture waits the breaker out and resumes. A sweep skips and comes back on the
next 30-minute cadence, which loses no posts: the busiest channel posts ~54 times a
day against a page holding 5-20, so even a two-hour gap is safe (ADR-030). A longer
pause, or a sweep stopped after its first page, is the case `sweep-gap.md` covers (ADR-106).

The daily request budget sits underneath all of it as a hard stop, not a warning.
Its job is to bound the damage from a loop that should not exist, and a warning does
not bound anything.

---

## Configuration

`configs/scraping.yaml`, under `detection`:

- `slow_factor` — the multiple of the rolling median. Unchanged at 3.0.
- `median_window`, `median_min_samples` — the rolling window, and the cold-start
  guard that stops the first slow fetch of a run from having an opinion.
- `slow_consecutive` — how many slow fetches in a row before the breaker opens.

`slow_consecutive` is deliberately *not* `breaker.fail_threshold`, though both are
three today. Silence and slowness are different symptoms; tying them to one number
means tuning either one moves the other, and whoever does that tuning will be
reading this file, not this sentence's author.

---

## Testing

All of it is unit-testable with an injected clock and store, and none of it needs a
live crawl. The cases that matter:

- two slow fetches do not open the breaker; the third does
- a healthy fetch between them resets the count to zero
- a slow fetch is absent from the baseline, so repeated slowness cannot raise the
  median out from under the detector
- the tolerated fetches carry no `throttle_signal` and a real `duration_ms`
- a 429 still trips on the first one, so the split above is real
- both tolerated paths log, and the level is part of the assertion: the silent one at
  warning, the slow one at info, each carrying its consecutive count and threshold.
  Asserted with `structlog.testing.capture_logs`
- the fetch that trips logs `circuit_breaker_open` and no tolerated line
