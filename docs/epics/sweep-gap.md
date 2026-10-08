# Sweep gap

Phase 1. What a sweep does when it stops before it has met the posts it already holds.

Decisions and their reasoning live in `decision-log.md` (ADR-106 to ADR-109). This file is
the design. It was reviewed on 2026-10-05; the objections and their outcome are in ADR-106.

---

## Why this exists

A sweep reads a channel from its newest page backwards. It stops when a page goes at or
below the highest message id that is already stored (`collect_channel`, ADR-030).

That stop rule is only right when the previous sweep finished. When a sweep stops early,
the newest posts are stored and the posts under them are not. The next sweep meets the
newest posts on its first page and stops there. The posts in between are never requested.

Four things stop a sweep early, and all four leave the same gap:

| cause | where it stops | who stopped it |
|---|---|---|
| the page limit (`--pages`, default 1) | after the last allowed page | we did |
| a throttle signal on a page | after that page is stored | the source |
| an open breaker or a spent daily request budget | before the next page | the source |
| a failed fetch | before the next page | the source |

The last column matters below: after a stop by the source, no further request is made for
that channel in that sweep.

Measured 2026-10-05 in `public`: 13 of the 14 channels end on 2026-09-28, and a page holds
8 to 20 posts. The busiest channel of the frozen corpus posts about 20 times a day, so one
page is about one day. A plain `sweep` on that day would store the newest page of each
channel and leave about six days missing under it. `whackdoor` would need about 9 pages.

Message ids cannot show a gap afterwards. An album takes several ids and a deleted post
leaves a hole, so ids are never consecutive (ADR-031). A gap has to be written down when
it is made.

**No gap exists yet.** The fetch history of `public` shows it: every channel was fetched
twice on 2026-09-28, four minutes apart, and the second fetch returned the same page. The
one later sweep, `kod_ru` on 2026-10-05, used 6 of its 60 pages and paged down into its
stored posts. So there is nothing to repair from before this change.

---

## The rule

A sweep that stops early records the gap. Later sweeps close it. No person has to notice
(ADR-106).

---

## What is stored

A new table, `channel_gaps`, added by migration `0004` (ADR-107). One row is one gap. A
channel can hold several.

| column | meaning |
|---|---|
| `id` | primary key |
| `channel_id` | the channel; the row goes when the channel goes |
| `before_msg_id` | the cursor: the next request for this gap is `?before=<this>` |
| `floor_msg_id` | the highest message id that was stored under the gap when it opened |
| `stalled` | how many sweeps in a row asked for this gap and got no progress; starts at 0 |
| `opened_at` | when the gap was recorded |

A check constraint holds `before_msg_id > floor_msg_id`. One index, on `channel_id`.

The unused column `channels.backfilled_to_msg_id` was not reused. ADR-117 removed it with
migration `0005`.

---

## The cursor

`next_before` of a page is the lowest message id on it (`tme_web.py`). So a page with
posts always has one, and a page without posts never has one. There is no third case.

The **last good cursor** of a pass is the `next_before` of its last page that held posts.
When the first page of a pass held none, it is the `before` that pass started from, which
for pass 1 is nothing at all.

---

## The two passes

`collect_channel` runs two passes for one channel. `H` is the highest message id stored
for the channel before this sweep.

### Pass 1 — new posts

Unchanged in what it fetches: from the newest page back. It ends in one of three ways.

- **Finished.** A stored page has `next_before <= H`. "At or below", not "contains": the
  post with id `H` may have been deleted from the channel. A page that finishes the pass is
  finished even when it is also the last allowed page.
- **Cut by the page limit.** The allowed pages are used and the cursor is still above `H`.
- **Stopped by the source.** A throttle signal on a page, an open breaker, a spent budget,
  a failed fetch or an HTTP error status. An HTTP status other than 200, 429 and 403
  carries no throttle signal, and the collector handles it as a failed fetch (ADR-119):
  the page is not stored, and the channel's result carries the error `HTTP <status>`.

A gap opens when all three hold:

1. the channel had stored posts before this sweep, so `H` exists,
2. the pass did not finish,
3. the last good cursor exists and is above `H`.

The new row has `before_msg_id` = the last good cursor and `floor_msg_id` = `H`. Rows that
already exist are not changed: gaps never merge (ADR-107).

So a stop before the first page opens nothing, and neither does a throttled first page that
already goes at or below `H`.

A first contact, with nothing stored, never opens a gap: there is nothing under it to
join. How deep a first contact reads stays what `--pages` allows.

### Pass 2 — the saved gaps

Runs when the channel has at least one gap and pass 1 was **not stopped by the source**
(ADR-108). So it also runs after a cut by the page limit, and then it starts on the gap
that cut just opened.

It takes the gap with the highest `before_msg_id`, the newest one, and pages back from
there. When that gap closes and pages are left, it takes the next one.

Each page is stored and logged like any other. Then, with `c` the cursor that was asked
for and `f` the floor of the gap:

| the page | what happens |
|---|---|
| has posts, `next_before < c`, `next_before <= f` | the gap is closed: the row is deleted |
| has posts, `next_before < c`, still above `f` | `before_msg_id` moves to `next_before`, `stalled` becomes 0 |
| has no posts, or `next_before >= c` | **no progress**: the cursor stays, `stalled` goes up by one, the pass ends |

A throttle signal on a page ends the pass after the row above was applied. An open
breaker, a spent budget, a failed fetch or an HTTP error status ends the pass with nothing
changed: none of the four says anything about the gap, so `stalled` stays as it was
(ADR-119).

### The page limit

`--pages` bounds each pass separately (ADR-108). `--pages 1`, the default, means at most
one page of new posts and at most one page of gaps, so two requests for a channel. Without
this the default could never close a gap, because pass 1 always spends at least one page.

The help text of `--pages` says so.

### A gap that cannot close

A gap needs a page that goes at or below its floor. If the channel deleted everything
under the gap, no such page exists. The request then comes back empty, which is the
`empty_page` throttle signal: the breaker opens, and the channels later in that sweep are
skipped.

Pass 2 only runs after pass 1 got a healthy answer in the same sweep. So an empty answer
to the gap request alone points at the gap, not at the source. One such answer is not
proof. Three sweeps in a row are taken as proof (ADR-109), the count ADR-050 and ADR-057
already use:

- when `stalled` reaches 3, the row is deleted,
- the event `sweep_gap_abandoned` is logged at warning,
- the channel's result carries the error `gap_abandoned`, so that sweep exits with 1.

The cost of being sure is three disturbed sweeps. The posts of an abandoned gap are lost,
and the log says which ids.

---

## Transaction

A sweep commits once per channel (ADR-118). `Collector.sweep` commits after each
`collect_channel` returns, before the next channel starts. `collect_channel` itself does
not commit. So the posts, the `fetch_log` rows and the gap rows of one channel are one
transaction. A crash stores none of them, so a gap cannot exist without its record.

An exception is not caught. It stops the sweep and reaches the caller, and `session_scope`
rolls back only the channel it happened in. The channels before it stay stored. The
channels after it are not requested. The requests of the lost channel stay counted in the
daily budget.

---

## What the operator sees

`ChannelResult` carries what this sweep did to the channel's gaps — opened, closed,
abandoned, as counts — and what is left: the number of open gaps and the day the oldest
one was opened.

```
whackdoor: 2 page(s), 31 posts, +31 new, ~0 updated, +29 samples  [ok, 1 gap open since 2026-10-05]
yandex: 2 page(s), 16 posts, +8 new, ~8 updated, +3 samples  [ok, gap closed]
provod: 2 page(s), 12 posts, +12 new, ~0 updated, +12 samples  [gap_abandoned]
```

`+N samples` counts the `post_metrics` rows the sweep inserted (ADR-155,
`post-metrics.md`).

The last line of the sweep adds the number of channels that still have an open gap.

A gap that is being worked on shows a date that stays and a line that changes to
`gap closed`. A date that grows old over many sweeps is the sign of a channel that posts
faster than `--pages` allows.

Three log events, each with the channel, the cursor and the floor: `sweep_gap_opened`,
`sweep_gap_closed`, and `sweep_gap_abandoned` at warning.

An open gap is a normal state, not a failure. The exit code is 1 when a channel was
skipped, had an error, or abandoned a gap.

---

## Cost

These are estimates from the frozen corpus, not guarantees.

One sweep makes at most twice the requests it makes today, and only for channels that have
a gap: 14 channels, 28 requests, about 95 seconds at 0.3 requests a second. The daily
request budget of 5,000 is not close: 48 sweeps a day at that worst case are 1,344 requests.

There is no age limit on a gap. How long one takes to close depends on the channel. The
busiest, `whackdoor`, posts about 20 times a day, so a month of pause is about 600 posts,
or 30 to 75 pages. At one gap page per 30-minute sweep that is 15 to 37 hours. A quiet
channel closes in one or two sweeps. A larger `--pages` shortens all of it.

A channel that posts more than `--pages` pages between two sweeps gets one new gap per
sweep and one gap page per sweep. It keeps up as long as it posts no more than two pages
between sweeps. Past that its gaps pile up, recorded and dated, until `--pages` is raised.

Rate, breaker and daily budget are not changed (ADR-029).

---

## Edge cases

- **A page lands exactly above the floor.** Its `next_before` is still above the floor, so
  one more request is made. That page goes below the floor and the gap closes.
- **Only the floor post was deleted.** The next page spans its id and closes the gap.
- **A page answers with posts that are not below the cursor.** No progress, like an empty
  page. The cursor never moves up.
- **A schema filled by `corpus load`.** The loader writes no gap rows. A snapshot holds a
  whole window, so its posts have no hole. A later sweep on that schema takes its highest
  stored id as `H`.
- **A post found by pass 2 is days old.** Its `first_seen_at` is the day it was found.
  It has no early engagement sample. Ranking in phase 5 has to accept that; `TODO.md`
  records it with the metrics entry.

---

## Testing

All with the fake adapter of `tests/test_collector.py`. No live request in the suite.

**Opening a gap**

1. A sweep cut by the page limit opens a gap with cursor and floor `H`.
2. A throttle signal on the second page opens a gap. So does one on a first page whose
   posts are all above `H`.
3. An open breaker, a spent budget and a failed fetch before the second page each open a
   gap whose cursor is the `before` that was asked for.
4. The same three before the first page open nothing and change no existing gap.
5. A throttled first page that goes at or below `H` opens nothing.
6. A first contact cut by the page limit opens nothing.
7. A page that goes at or below `H` on the last allowed page counts as finished.
8. Pass 1 finishes on a page below `H` when the post with id `H` is no longer served.

**Closing a gap**

9. After a finished pass 1, pass 2 moves the cursor by one page and `stalled` is 0.
10. A page that goes at or below the floor deletes the row. A page that lands exactly above
    the floor needs one more.
11. Pass 2 runs after a cut by the page limit and starts on the gap just opened. It does
    not run after a stop by the source.
12. `--pages 2` allows two pages in each pass.
13. With two gaps the newest is taken first, and the next one when it closes with pages
    left.
14. A second cut while a gap is open makes a second row. The first keeps its cursor.
15. An open breaker, a spent budget and a failed fetch in pass 2 leave the cursor and
    `stalled` unchanged.
16. A throttled page with posts in pass 2 keeps its progress and ends the pass.

**A gap that cannot close**

17. An empty page in pass 2 leaves the cursor and raises `stalled`. Progress in between
    sets it back to 0.
18. A page whose posts are not below the cursor counts as no progress.
19. The third stalled sweep in a row deletes the row, logs `sweep_gap_abandoned` and gives
    the channel the error `gap_abandoned`.

**End to end**

20. Repeated `--pages 1` sweeps over a fake channel several pages deep end with every
    post stored and no gap.
21. The same over a channel that gains more than one page between sweeps for a while and
    then stops: every post is stored and no gap is left.

**Output**

22. The sweep line for an open gap, a closed gap and an abandoned one; the count in the
    last line; the three log events; exit code 0 with an open gap and 1 after an abandon.
23. The model and migration `0004` agree (the existing test of ADR-056).

### Live check

On `public`, channel `yandex`, the quietest of the 13 that end on 2026-09-28.

1. `alembic upgrade head`, then plain `sweep --channel yandex` until its line says
   `gap closed`. Expected: the first run opens the gap and it closes within three runs.
   **Stop and report** if it is not closed after five runs.
2. `corpus capture --channel yandex --from 2026-09-28 --to <the last complete UTC day>`.
   It writes files only and reads the same days through its own paging.
3. Every message id of that snapshot's `posts.jsonl` must be in `public.posts` for the
   channel. **Stop and report** any id that is missing.
4. Delete the snapshot directory. It is a check, not a corpus, and it is not committed.

About 10 requests in all. The live check proves that real pages behave like the fake ones.
It cannot reach the throttle paths: a throttle cannot be caused politely, so the suite
covers those.

---

## Out of scope

No change to `corpus capture`, which has its own journal (ADR-054). No scheduler. No
engagement snapshots. No use of `backfilled_to_msg_id`, which ADR-117 removed afterwards.
No change to how deep a first contact reads.
