# Post metrics

Status: decided by the model, 2026-10-07.

Built 2026-10-07.

Phase 5. What happens to the views and the reactions a page shows for each post.

Decisions and their reasoning live in `decision-log.md` (ADR-155 to ADR-158). This file is
the design. It was reviewed on 2026-10-07; the objections and their outcome are in ADR-155.

---

## Why this exists

The parser reads views and per-emoji reactions for every post of every page. `RawPost`
carries them. `upsert_posts` then drops them: `posts` has no column for them, on purpose
(ADR-048). They belong to `post_metrics`. That table exists since the first migration, and
nothing writes it.

ADR-008 and ADR-030 planned one writer: a worker that runs every 10 minutes and fetches a
page for each post whose +1h, +6h, +24h or +72h mark came due. That worker needs a
schedule, and the schedule is phase 9.

The ranker of phase 5 reads this table (ADR-009, ADR-012). Until something writes it, the
ranker has no engagement data at all.

Measured 2026-10-07:

- `post_metrics` has 0 rows in every one of the 17 schemas that hold `posts`.
- `public` holds 336 posts of live sweeps. Their samples were parsed and are gone.
- The frozen snapshot `2026-09-14_2026-09-27` keeps views and reactions in `posts.jsonl`
  (ADR-055): 1,839 posts, 1,836 with reactions, 1 without views.
- Every post of that snapshot was at least 26 hours old at capture: 157 were between 26
  and 67 hours old, and 1,682 were between 72 and 355 hours old.

---

## What is built

### One writer, called for every stored page

A new function `write_samples` in a new module `pipeline/metrics.py` writes one
`post_metrics` row per post. It has two callers.

1. **The collector.** `Collector._store` calls it right after `upsert_posts`. So a page of
   pass 1 (new posts) and a page of pass 2 (gap repair, ADR-106) both write samples. The
   capture time is `page.fetched_at`.
2. **`corpus load`.** `load_snapshot` calls it after `upsert_posts` for each channel. The
   capture time comes from the manifest, see below.

This costs no request to Telegram: the pages are fetched anyway. No model is called.

### Which bucket a sample goes to

"Bucket" is the `age_bucket` column: one of `1h`, `6h`, `24h`, `72h`.

- The age of a post is `captured_at - published_at`, in whole seconds, rounded down.
- A sample goes to the highest mark the post has passed. So `1h` holds an age from 1 hour
  to under 6 hours, `6h` from 6 to under 24 hours, `24h` from 24 to under 72 hours, and
  `72h` holds any age from 72 hours up.
- A post younger than 1 hour gets no row.
- The first sample of a bucket stays. A later sample for the same post and bucket is not
  written. The statement is `INSERT ... ON CONFLICT (post_id, age_bucket) DO NOTHING`, so
  no stored row is ever changed.
- `age_seconds` holds the real age, as ADR-008 says. The writer never judges whether a
  sample is too far from its mark.

Views and reactions mostly grow. So "the first reading at or after the mark" is the reading
closest to the mark that never looks at the post too early. A reaction can be taken back,
so a count can also go down between two buckets. It is stored as it is.

### What a row holds

| column | value |
|---|---|
| `age_bucket` | the bucket, by the rule above |
| `captured_at` | when the page was fetched, by our own clock |
| `age_seconds` | the real age of the post at that moment |
| `views`, `views_is_rounded` | as parsed; `views` is NULL when the page shows none |
| `reactions` | a list of `{"emoji", "count", "is_rounded"}`, in page order |
| `reactions_total` | the sum of every `count` |
| `reactions_weighted` | the sum of `count × valence` |

`reactions` has the same shape as the `reactions` field of `posts.jsonl`. One shape for one
thing, and the rounding flag of ADR-010 stays with each count. A post without reactions
gets an empty list, never a JSON `null` (the rule `_post_values` already follows).

`emoji` is the key the parser already makes: the emoji itself, `custom:<id>` for a premium
emoji with no unicode form, and `stars` for a paid reaction.

Valence is the weight of an emoji in `reaction_valence` of `configs/ranking.yaml`. An emoji
that is not in the table weighs 0. `reactions_weighted` is computed with the table as it is
at capture time. **The list in `reactions` is the truth.** A later change of the table does
not change stored rows, and a row does not say which table made its number. So no reader may
take the stored number as current after the table changed. The ranker design of phase 5 says
which of the two it reads.

In `db/models.py` the column type becomes `list[dict[str, Any]] | None`, and the comment
"Shape is phase 5's call" goes away. The database column is JSONB as before. No migration.

### What a reader may rely on

The ranker is not designed yet. These four rules are what this design gives it.

1. A row of bucket X has `age_seconds` from X up to the next mark. A `72h` row has no upper
   limit.
2. The bucket name says the window only. A reader that needs a sample near a mark must
   limit `age_seconds` itself. How near is the ranker's decision.
3. A missing row means "not sampled". It never means "no engagement".
4. A row is what one page showed at one moment. It is not corrected later.

### When a sample is written, and when the write fails

A sample is written for every post the parser returned. The parser returns a whole post or
raises, so there is no half-parsed sample. A page with a throttle signal and posts is a
whole page: such a signal is a slow answer or a repeated page (ADR-029, ADR-057).

A row with `views` NULL is still written, because its reactions are real. Measured: 1 of
1,839 posts has no views, an empty post with no text, no media and no reactions.

The rows are written in the transaction of their page. A sweep commits after each channel
(ADR-118), so the samples of a channel commit together with its posts. A database error on
a sample fails that transaction, the same as an error on a post would.

The valence table cannot fail inside that transaction. It is read and checked once, before
the first request and the first write: it must be a mapping of text to number. A file that
does not pass stops `sweep` or `corpus load` with one line and exit code 1. Nothing is
fetched and nothing is written. During the run an unknown emoji weighs 0, so no key can
raise.

A wrong row, for example after a parser bug, is corrected by hand: delete the row. The next
stored page that shows the post in that window writes it again. For a corpus schema, the
next `corpus load` writes it again.

### The interface

```python
def bucket_for(age_seconds: int) -> str | None
def load_reaction_valence(path: Path | None = None) -> dict[str, float]

async def write_samples(
    session: AsyncSession,
    channel_id: int,
    posts: Iterable[RawPost],
    *,
    captured_at: datetime,
    valence: Mapping[str, float],
) -> int
```

- `write_samples` reads the ids of the posts with one `SELECT msg_id, id` for that channel
  and those message ids. It runs after `upsert_posts`, so every post has a row.
- It returns the number of rows that were really inserted. The insert has `RETURNING id`,
  and with `DO NOTHING` only an inserted row comes back.
- `Collector` takes an optional `valence`. Without one it calls `load_reaction_valence`
  when it is built, which is before the first request. `load_snapshot` does the same at its
  start, before its first write.
- `load_snapshot` groups the posts of a channel by capture time and calls `write_samples`
  once per group.
- `load_reaction_valence` raises one error type that names the file. `cmd_sweep` and
  `cmd_corpus_load` catch it and print the one line.

### The capture time of a corpus post

`posts.jsonl` does not say when a post was fetched. The manifest does, per page: each page
record has `channel`, `fetched_at`, `oldest_post_at` and `newest_post_at`.

- A post takes the `fetched_at` of the page record of its channel whose time range holds
  the post's `published_at`. Both ends of the range count. When several pages match, the
  latest `fetched_at` wins.
- A post that matches no page record gets no sample. The load line counts such posts.

Measured 2026-10-07 by parsing the stored pages again: in `2026-09-14_2026-09-27` all 1,839
posts match exactly one page, and the post on that page has the same `raw_sha256` as the
line in `posts.jsonl` for all 1,839. That hash covers the counters. So the page the rule
picks is the page the stored counters came from. The fixture snapshot gives 19 of 19.

`captured_at` therefore never depends on when the load runs. A second load of the same
snapshot writes 0 new rows.

### What the operator sees

- The line of each channel in `sweep` ends its counts with `+N samples`. The total line
  has the sum.
- The line of `corpus load` has `samples: +N`, and `no capture time: M` when M is above 0.

N counts the rows that were really inserted, not the rows that were tried.

### One run on existing data

`python -m meshbowl.cli corpus load 2026-09-14_2026-09-27 --schema canon_v6` runs once
after the code ships. `canon_v6` is the accepted schema that phase 5 reads.

Run 2026-10-07, behind the guard below: 1,839 rows, 157 in `24h` and 1,682 in `72h`. The
numbers of the run are in `CHANGELOG.md`.

What the load writes in that schema:

- 1,839 new `post_metrics` rows: 157 in `24h` and 1,682 in `72h`.
- The 1,839 `posts` rows again, through `upsert_posts`. It writes 19 columns of each row
  and never `first_seen_at`. Measured 2026-10-07: all 19 columns of all 1,839 rows already
  equal what the load would write. So the rewrite changes no value.
- No channel row changes: a load carries no title and no subscriber count. The 2 aliases
  exist already.
- `canonicalized_at` is reset only for a post whose content hash changed (ADR-048). None
  changed, so no post is queued again. `news` keeps its 1,566 rows.
- Nothing is deleted.

The guard: right before the run, the same comparison runs again, read-only, over the 19
columns of the 1,839 rows. When one value differs, the load does not run.

The undo: `DELETE FROM canon_v6.post_metrics`. The table is empty today, and its rows can
be built again from the committed files at any time.

No other schema is loaded again. `public` has nothing to load: its samples were never
kept. Nothing that phase 5 measured so far read this table.

---

## What is not built

**The worker of ADR-030.** It would fetch a page for a post whose mark came due and that no
sweep page shows any more. It stays phase 9 work, for three reasons.

1. It is useful only on a schedule, and schedules are phase 9.
2. A worker beside a sweep means two processes. The request limit (the token bucket) is
   per process today. That is an open entry of phase 9 in `TODO.md`.
3. It needs its own rules: what to do with a deleted post that stays due, and how old a
   post may be before nobody asks for it any more.

Phase 9 designs the worker with those facts. It will have less to do than ADR-030 assumed:
it only needs the posts that left the first page before a mark came due.

**A table of every observation.** One row per post and sweep would keep more. ADR-008
chose four fixed ages, the table has that shape, and nothing needs more today.

**Samples under 1 hour.** No ranking reads an age below the `1h` mark.

**A rule for how late a sample may be.** That is the ranker's decision, see "What a reader
may rely on".

---

## What is lost, and stays lost

- The samples of every sweep before this ships. For the 336 posts of `public` they are
  gone.
- A post that is first seen late has no early sample. A post of the gap repair is first
  seen days after it was published, so it gets a `72h` row with its real age and nothing
  earlier. The frozen snapshot is the same case: it has no `1h` and no `6h` row at all.
- Until phase 9 there is no schedule. A `1h` or `6h` row exists only when a person ran a
  sweep at that age. Which rows a post has then depends on when sweeps ran and on how fast
  its channel posts.
- Until the worker exists, a post that left the first page of its channel gets no later
  sample. On a busy channel that is every post older than about a day.
- With a 30-minute sweep and no worker, a `1h` sample is up to 30 minutes late, not 10.
  `age_seconds` says how late.

---

## Edge cases

| case | what happens |
|---|---|
| the same post on two pages of one sweep | the second write does nothing |
| a post whose `published_at` is after `captured_at` | age below 1 hour, so no row |
| our clock is some seconds off | only a post right at a mark changes its bucket; `age_seconds` has the same error |
| a post seen at 5 h 59 min, and next at 25 h | a `1h` row and a `24h` row; `6h` stays empty |
| a post seen at 20 hours with an empty `6h` bucket | a `6h` row with `age_seconds` 72,000 |
| a forward | stored as shown; the page shows the forward's own view counter |
| a page fetched under an alias | the rows go to the posts of the canonical channel |
| a failed fetch, or a page without posts | no posts, so no samples |
| an emoji that is not in the valence table | counted in the total, weighs 0 |
| a negative weighted sum | stored as it is |

The forward case was measured: 5 forwards of the snapshot have their original in the
snapshot too, and none shows the views of its original (93,700 against 252,000, for
example).

---

## Risks

1. **A late sample sits in an early bucket.** With sweeps by hand, a `6h` row can be 20
   hours old. The ranker must read `age_seconds`, not only the bucket name. In the snapshot
   the `72h` rows are from 72 to 355 hours old, which is a wide spread inside one bucket.
2. **`reactions_weighted` can go stale.** A change of the valence table does not touch
   stored rows. The list in `reactions` keeps the truth. Measured: the table of today
   covers 67.8% of the reaction volume of the snapshot, so it will change.
3. **The reload of `canon_v6` touches rows the canonicalizer depends on.** The comparison
   before the run is the guard. Checked today against all 19 columns of all 1,839 posts.

---

## Testing

All tests run without the network and call no model.

`tests/test_metrics.py`, new:

- the bucket of an age: 3,599 s gives none, 3,600 s gives `1h`, 21,599 s `1h`, 21,600 s
  `6h`, 86,400 s `24h`, 259,200 s `72h`, 30 days `72h`, a negative age none
- the weighted sum: a known emoji, an unknown emoji (0), a negative weight
- `load_reaction_valence` reads the table of `configs/ranking.yaml`; a file with no
  `reaction_valence`, and one with a weight that is not a number, raise its error
- `write_samples` writes the columns of the table above for one post
- a second call with a later time in the same bucket inserts nothing and returns 0, and
  the stored row keeps its first values
- a later call in the next bucket adds a second row for the post
- a post under 1 hour gets no row
- a post without views gets a row with `views` NULL
- a post without reactions stores a JSON array, and `reactions IS NULL` is false

`tests/test_collector.py`:

- a sweep of one page writes a row per post that is 1 hour old or more, with
  `captured_at` equal to `page.fetched_at`
- a page of pass 2 writes rows too
- `ChannelResult.samples` equals the number of inserted rows

`tests/test_corpus.py`:

- a load of the fixture snapshot writes 18 rows for its 19 posts: 3 in `1h`, 5 in `6h`, 8
  in `24h`, 2 in `72h`; one post is 30 minutes old and gets none; each `captured_at` is
  the `fetched_at` of the post's page record
- a second load writes 0 rows
- two page records hold one post: the later `fetched_at` is taken
- a post that matches no page record gets no row and is counted

The CLI:

- `sweep` and `corpus load` with a valence file that does not pass print one line, exit 1,
  make no request and write nothing
