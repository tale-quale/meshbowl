# Frozen corpus

Phase 2. The measuring stick every later phase is judged against.

Decisions and their reasoning live in `decision-log.md` (ADR-036, ADR-039, ADR-040,
ADR-052 to ADR-055, ADR-058, ADR-061). This file is the design.

---

## Why this exists

Phases 3 to 6 each add something whose quality is a judgement call: an LLM prompt, a
clustering threshold, a ranking formula, a digest style. Each change needs an answer
to "is this better than what we had?"

That answer is impossible while the input moves. Telegram changes every minute — new
posts arrive, view counts climb, authors edit, channels delete. Measured against a
live crawl, every number confounds the change you made with the news that happened.

So one 14-day window is captured once and never touched again. Everything after
phase 2 runs against those bytes.

This is the same idea as the 16 parser fixtures, at a different scale and for a
different purpose. The fixtures prove the parser is *correct*. The corpus measures
whether the digests are *good*.

---

## What a snapshot is

A directory, written once, then frozen:

```
eval/corpus/2026-10-01_2026-10-14/
    raw/<channel>/<cursor>.html.gz     exact page bytes, git-ignored
    posts.jsonl                        one parsed post per line, committed
    manifest.json                      provenance and resume state, committed
    capture.lock                       who is writing right now, git-ignored
```

`raw/` is authoritative. `posts.jsonl` is derived from it and can always be rebuilt.
It is committed anyway, because it is small, it diffs readably, and it saves
re-parsing 485 pages on every run.

The snapshot id is the window it covers, so the name says what is inside it.

### Not to be confused with

"Snapshot" also names the engagement sampling of ADR-008 and ADR-030 — reading a
post's views and reactions at +1h, +6h, +24h and +72h into `post_metrics`. That is
phase 5, and its design is `post-metrics.md`. Where both appear, this one is the
*corpus* snapshot. The two meet in one place: `load` writes one such sample per post,
see below.

---

## Commands

Three, all under `meshbowl corpus`.

### `capture`

```
meshbowl corpus capture [--from DATE] [--to DATE] [--channel USERNAME]...
```

Crawls the window and writes files. **Touches no database table, not even
`fetch_log`** — the manifest records the same facts for a run that is file-only by
design.

Defaults to the 14 complete UTC days before today. Uses the backfill rate already in
`configs/scraping.yaml` (1 req/5s), the one global token bucket, the circuit breaker
and the daily budget, exactly as the live sweep does.

### `load`

```
meshbowl corpus load <id> [--schema NAME]
```

Reads `posts.jsonl` and inserts its posts. No network. Runs in seconds, as often as
you like.

It reuses `upsert_posts`, so `content_sha256`, `is_ad` and `erid` are computed by the
same code that computes them for a live sweep. A second writer would be a second set
of answers.

The load also writes one `post_metrics` sample per post (ADR-155): the views and the
reactions of its line in `posts.jsonl`, through `write_samples`, the writer a sweep uses.
The capture time is the `fetched_at` of the manifest page record that holds the post, so
a second load writes no new sample. A post under 1 hour old at that time gets no row, and
a post that no page record holds gets none and is counted. The output line says
`samples: +N`, and `no capture time: M` when M is above 0. The design is
`post-metrics.md`.

`--schema` targets the scratch schema ADR-039 needs for phase 7. The default is the
configured database.

#### An out-of-date scratch schema (ADR-148)

Alembic migrates `public` only, and `prepare_schema` creates tables only in a schema that
has no `posts`. So a scratch schema keeps the shape of the day it was made. Under the
search path `"<schema>", public` a table name the schema lacks resolves to the table of
that name in `public`. A command then reads `news` from the scratch schema and reads,
writes or deletes keyword rows in `public`, with no error.

Read on 2026-10-07: 16 scratch schemas, 14 of them out of date. Each of the 14 lacks
`keywords`, `news_keywords`, `keyword_groups`, `keyword_group_members` and
`keyword_parents`; 13 lack `channel_gaps`; `canon_v1`, `corpus_scratch` and
`fragment_fixture_20261001` also lack the column `facet_values.label_en`. Only `canon_v6`
and `adr143_check` have every table and column. No command was run against an old one.

Read again at the build, after migration `0010`: `adr143_check` lacks the column
`llm_calls.billed_usd`, so it is refused too. `canon_v6` got that column by hand and is
the one scratch schema a command accepts. 15 of the 16 are refused.

The rule lives in `prepare_schema`, which every command with `--schema` calls: `corpus
load`, `facets seed`, `canon run`, `canon export`, `canon probe`, `embed run` and
`keywords build`.

- a schema with no `posts` table is new. It gets its tables as before and is not checked
- any other schema is compared with `Base.metadata`: every table by name, and every column
  of each table by name. The names are read from `information_schema` for that schema
  alone, never through the search path
- a missing table or a missing column stops the command with `SystemExit`, as a bad schema
  name does. One line names the schema and what it lacks, tables first, each list sorted:

  ```
  canon_v1 is out of date: no table channel_gaps, keyword_group_members, keyword_groups, keyword_parents, keywords, news_keywords; no column facet_values.label_en. Nothing was run.
  ```

- the stop comes before any other statement of the command: nothing is read, nothing is
  written, and no model is called
- names only. A type, a constraint and an index are not compared
- a table or a column that the code does not know passes. Each of the 14 old schemas
  holds `channels.backfilled_to_msg_id`, which migration `0005` dropped from `public`
- no flag skips the check, and a command that only reads is refused too: `canon export`
  from an old schema would mix its `news` with the keyword rows of `public`
- no schema is changed or deleted. An old schema stays a record, read by SQL
- a schema is brought up to date by hand statements, as `canon_v6` was after `0007` and
  `0009`. After a migration the line names what such a statement has to add

Rejected: a command that upgrades a schema (the old ones record no version, and `0008`
would delete the rows of `domain` and `industry` that make them a record); `public` taken
off the search path (the `vector` type lives there, and a failure would come at the first
use of a table, which can be after paid model calls).

Tests, in `tests/test_corpus.py` beside the two tests of `prepare_schema`, each inside the
rolled-back `session`:

| Case | Expected |
|---|---|
| A new schema, then `prepare_schema` on it again | No error both times |
| One table dropped from the schema | `SystemExit`; the line names the schema and the table |
| One column dropped from one table | `SystemExit`; the line names `table.column` |
| A table and a column are missing | Both are named, the table first |
| The schema has one more table and one more column | No error |

#### Aliases (ADR-093)

A snapshot records posts under canonical usernames and nothing about aliases, so a load
used to leave `channel_aliases` empty. The canonicalizer's own-link filter (ADR-078) reads
that table: with it empty, 4 `kod_ru` posts of the frozen corpus keep their
`http://t.me/d_code` link, get a different prompt and so a different cache key. `canon_v3`
got its aliases from a throwaway script that called `seed_channels` before the load.

`load` writes the aliases itself, from `configs/channels.yaml`:

- two passes: every channel found in `posts.jsonl` is resolved first, as today; only then
  are aliases written, so the result never depends on the order channels are walked in
- for each of those channels, every alias the seed file lists under that canonical
  username is filed, through the collector's alias writer. That writer inserts one
  `channel_aliases` row and nothing else: it moves no post, merges no channel and touches
  no other table. The lookup is by canonical username only; both sides are already
  lowercased (ADR-022)
- aliases only: titles and subscriber counts are not copied from the seed file, and a
  channel the seed file lists but the snapshot lacks is not created
- the same with and without `--schema`
- an alias already filed under the same channel is left alone, so a second load creates
  none and changes no row
- a name clash **fails the load**: the alias is the username of another channel row, or
  is already filed under a different channel. The message names the alias, the channel the
  seed file gives it to and the channel that holds it; the exit code is non-zero and
  nothing is written, posts included, because a load is one transaction. A seed file that
  is missing or does not parse fails the load the same way. A skipped alias would be the
  silent defect again
- the output line reports the aliases the snapshot's channels hold and how many this load
  created, e.g. `aliases: 2 (0 created)`, so a second load and a load that matched nothing
  do not look alike
- `load_snapshot` takes an optional seed list, as `Capture` does, so tests do not depend on
  the committed file; the fixture snapshot holds no channel with an alias

Accepted cost: the result of a load depends on the seed file at that commit, not on the
snapshot alone. An alias added to the file later changes how an old snapshot loads, and the
affected posts get new prompts and are paid for again — 4 posts today. The alternatives
were aliases recorded in the manifest (a new manifest version and a hand edit of two
read-only snapshots, ADR-061) and `seed-channels --schema` as a separate step (a forgotten
step fails silently, which is the defect itself).

Two stated limits. A load never removes an alias, so the exact alias set is guaranteed
only for a fresh schema: in a schema loaded before, an alias since removed from the seed
file stays. And a channel renamed after the capture gets no aliases, because the seed file
no longer lists the snapshot's name as a canonical username; no channel has been renamed
so far.

Acceptance, as tests. A load of `2026-09-14_2026-09-27` with the committed seed file leaves
`d_code` filed under `kod_ru` and `zadrot` under `remedia`. The prompts built for every
post after that load are equal to the prompts built after `seed_channels` is then run in
full on the same database — the way `canon_v3` got its aliases — which holds because a
prompt reads only a post's text, links, date, permalink and own usernames.

### `verify`

```
meshbowl corpus verify <id>
```

Re-parses every file in `raw/` and compares the result to the committed
`posts.jsonl`, byte for byte. This is the phase-2 acceptance test made runnable.

It also reports raw files that no manifest record names. A page on disk that the
journal does not know about contributes nothing to `posts.jsonl` and is invisible to
every other check, because the derivation walks the manifest rather than the
directory. Both committed snapshots are clean — 164 of 164 and 2 of 2.

It needs `raw/`, which is git-ignored, so it runs where the capture ran — not from a
fresh clone. That is the cost of ADR-052, accepted knowingly.

---

## How capture walks

Per channel, oldest-first is impossible: `t.me/s` only walks backwards. So:

1. Fetch the newest page.
2. Save the exact bytes to `raw/<channel>/<cursor>.html.gz`.
3. Append the page's record to the manifest and fsync it.
4. Take `next_before` — the lowest observed message id (ADR-031), never an assumed
   page size — and fetch again.
5. Stop when the page's newest post is older than the window start, or when the
   cursor stops moving, or when the adapter reports a throttle signal.

Channels are done one after another. There is no benefit to interleaving them: a
single global bucket paces every request anyway.

### The window edge

The last page of a channel straddles the boundary. It holds posts inside the window
and posts before it.

- `raw/` keeps the **whole page**. It is what was fetched, and ADR-036's whole point
  is that the stored bytes are the bytes.
- `posts.jsonl` keeps **only posts inside the window**. It is the normalized corpus,
  and a corpus with ragged edges is not a fixed measuring stick.

So `verify` re-parses whole pages and then applies the same window filter before
comparing. The filter is part of the derivation, not part of the capture.

---

## Resume

485 requests over 40 minutes will sometimes not finish. The breaker trips, the laptop
sleeps, the network drops.

The manifest is the journal. Every fetched page is appended to it and flushed before
the next request goes out. Re-running `capture` on an existing snapshot id reads the
manifest, skips the `(channel, cursor)` pairs already recorded, and continues from
the lowest cursor each channel reached.

Written with a temp file and an atomic rename, so a process killed mid-write leaves
the previous valid manifest rather than a truncated one.

Without this, a trip at minute 35 costs the whole run — and the retry would capture
*different* pages, because the pages moved while you waited.

### Nothing left to do

Resume has a terminal case, and it writes nothing (ADR-061).

A snapshot is **complete** when every channel in its manifest carries a stop of
`window_edge` or `history_end`. Asked to capture one, `capture` reports what the
snapshot holds and returns. It does not replay `raw/`, does not re-derive
`posts.jsonl`, and does not touch `manifest.json`.

This is the difference between a frozen corpus and a corpus. `posts.jsonl` and
`manifest.json` are committed, so a command that rewrites them on a run that fetched
nothing puts a diff in front of you that means nothing — and, before the gate existed,
cleared `finished_at` for the length of the replay, leaving a committed snapshot that
claimed an unfinished run if the process died there.

Two mechanisms, because the gate alone is not enough. The gate covers a wholly
complete snapshot. A resume where one channel has work and thirteen do not still calls
`write_manifest` once per channel, so `write_manifest` also compares the payload with
the file and skips an identical write.

Adding a channel to `configs/channels.yaml` and re-running is *not* the terminal case:
the new name is absent from `manifest.channels`, so there is work, and the run proceeds
normally.

---

## One writer at a time

Resume makes re-running safe. It does not make running *twice at once* safe, and for a
while nothing did (ADR-058).

Two captures on one snapshot id each read the manifest once, hold it in memory, and
rewrite the whole file at every channel boundary. The write is atomic, so the file is
never torn — but the last writer wins, and the other's journal entries are gone while
both have already written their raw pages.

That produces two symptoms, and the quiet one is worse:

- **a hash mismatch**, when both fetch the same `(channel, cursor)` and write different
  bytes to one path while the surviving record names the other write's hash. `verify`
  catches this
- **vanished channels**, when the surviving manifest simply lacks what the other
  process recorded. `posts.jsonl` is then derived from what is left, `finished_at` is
  stamped as usual, and `verify` passes. The corpus is a fraction of its intended size
  and nothing says so

So a capture announces itself. `capture.lock` holds the host, the process id,
`started_at` and `heartbeat_at`, written through a temp file and an atomic rename like
the manifest. The heartbeat moves once per page, fetched or replayed.

A second capture reads it and decides:

| What it finds | What it does |
|---|---|
| No marker | Writes its own and proceeds |
| Heartbeat younger than 120s | Prints who holds the snapshot and how long ago they moved; exits non-zero, touching nothing |
| Heartbeat older than 120s | Takes ownership and continues as an ordinary resume |

120 seconds is about four times the longest legitimate gap: one token-bucket wait plus
one HTTP timeout, roughly 25 seconds at the backfill rate. A breaker trip needs no
allowance, because capture stops the run rather than waiting in process.

**Ownership is re-checked, not just presence.** A running capture whose next heartbeat
finds a marker that is not its own aborts at once. A sleeping laptop can make a live
owner look stale, and this is what makes that cost the old process one page instead of
costing the snapshot.

**Why a heartbeat and not a `--force` flag.** The incident behind this was not a crash.
It was a person believing a process had stopped when its child was still fetching. A
flag hands that judgement back to the human who already got it wrong; a heartbeat gives
it to something observable.

---

## File formats

### `posts.jsonl`

One post per line. Sorted by canonical channel, then message id. JSON with sorted
keys, `separators=(",", ":")`, `ensure_ascii=False`, timestamps as ISO-8601 UTC.

Every one of those is load-bearing: without them "identical twice" is untestable,
because Python dict order and float formatting would drift.

Fields are `RawPost` in full — **including `views` and `reactions`**, which the
`posts` table has nowhere to put. They exist in the captured HTML, phase 5 needs
them, and a snapshot that drops them loses them permanently.

### `manifest.json`

Per page: URL, cursor, fetch time, HTTP status, byte count, sha256 of the stored
`.gz`, parser version.

Per run: the window, the channel list, `started_at`, `finished_at`, the adapter name,
and the rate used.

`finished_at` means **the corpus is complete** — every channel in the list reached the
window edge or the end of its history. It is not "when the last run ended". A capture
that stopped early on an open breaker or a spent budget leaves it null, however
cleanly it exited, so the manifest never claims a finish it did not reach (ADR-061).
The `stops` map is the authority the field is derived from.

The per-file sha256 is what lets you check a local `raw/` still matches the
`posts.jsonl` that was committed beside it — necessary precisely because `raw/` does
not travel through git.

---

## Errors and edge cases

| Situation | Behaviour |
|---|---|
| Circuit breaker opens | Capture stops cleanly, manifest is complete up to that page, resume later |
| Daily budget exhausted | Same |
| A channel serves fewer than 14 days of history | Capture that channel's whole history and record the true first date in the manifest |
| A page repeats (cursor stuck) | Stop that channel, record the signal — this is ADR-029's soft-block shape |
| A page parses to zero posts | Same: soft block, not an empty channel |
| An alias username is passed | Fetched under its canonical name; `zadrot` and `d_code` are never captured twice |
| Re-running a finished capture | No requests, and no write. `manifest.json` stays byte-identical (ADR-061) |
| A capture that stopped early, however cleanly | `finished_at` stays null: the corpus is not complete |
| A second capture while one is running | Refused, non-zero, nothing touched — the marker's heartbeat is fresh |
| A marker left by a crash | Taken over after 120s of silence; the run continues as a resume |
| A raw file the manifest does not name | `verify` reports it and exits non-zero |

---

## Testing

| What | How |
|---|---|
| Capture walks and stops at the window edge | Mocked transport over the 16 existing fixtures, with a fake clock |
| Resume skips completed pages | Interrupt after N pages, re-run, assert no repeated request |
| Window filter | A page straddling the boundary yields only the posts inside it |
| `posts.jsonl` is deterministic | Serialize the same posts twice, compare bytes |
| `verify` catches corruption | Flip a byte in a stored `.gz`, assert verify fails |
| `load` fills the derived columns | Load a tiny snapshot, assert `content_sha256` matches what `upsert_posts` computes |
| A finished snapshot is read-only | Re-run capture, assert `manifest.json` bytes are unchanged and zero requests went out |
| `finished_at` is a completeness claim | A run broken by an open breaker leaves it null; the resume that finishes the last channel stamps it |

A tiny snapshot — two channels, a handful of posts, with its `raw/` committed as an
exception — is checked in as the fixture for `load` and `verify`.

---

## Measured expectations, and what actually happened

The estimates came from the 16 one-page fixtures. The observations come from the real
capture of 2026-09-28. Both columns stay: the estimates are the reasoning ADR-052 was
built on, and dropping them would hide why the gap exists (ADR-062).

| | estimated | observed |
|---|---|---|
| Posts per day across 14 channels | 323 | 131 |
| Pages for 14 days | 230 to 485 | 164 |
| Duration at 1 req/5s | 20 to 40 min | ~14 min crawling, 20 min wall clock |
| Raw HTML, gzipped | 5 to 10.5 MB | 3.78 MB (20.2 MB plain) |
| `posts.jsonl` | roughly 4,500 lines | 1,839 lines, 2.75 MB |

Every estimate was high, and by roughly the same factor, because `posts_per_day` in
`configs/channels.yaml` extrapolated a daily rate from the time span of one page.
Channels post in daytime bursts, so that overstates the busiest ones most — 3.7x at the
top, 1.2x at the bottom. Those values are corrected now.

ADR-036 estimated ~4 MB of raw HTML and the fixtures suggested 5 to 10.5 MB, which is
why ADR-052 exists. The truth, 3.78 MB, is below both, and ADR-052 still stands — on the
ratio rather than the absolute, since it is about twice this repository's whole history.

---

## Out of scope

No LLM, no embeddings, no clustering, no ranking. No engagement snapshots at
+1h/+6h/+24h/+72h — that is phase 5, and the `## Discovered` entry recording the loss
stays open until then.
