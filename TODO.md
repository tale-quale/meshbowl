# TODO

## Now

- [ ] **[phase 0]** The unused column `channels.backfilled_to_msg_id` is removed (ADR-117).
  - `db/models.py`: delete the column from `Channel`
  - migration `0005` drops the column; its downgrade adds it back as a nullable
    `BigInteger`. `0001` is not edited
  - before the upgrade, count the rows of `public.channels` where the column is not null.
    **Stop and report** if the count is not 0
  - `alembic upgrade head` on `public`. A schema made by `corpus load --schema` is built
    from the models and is not migrated: the old ones keep the column, and nothing reads it
  - `docs/epics/sweep-gap.md`: the two sentences that name the column, in "What is stored"
    and in "Out of scope", say that ADR-117 removed it. The decision log is not rewritten
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0005`, and `CHANGELOG.md` has the
  entry.

- [ ] **[phase 1]** A sweep commits after each channel (ADR-118).
  - `Collector.sweep`: commit the session after each `collect_channel` returns, before the
    next channel starts. `collect_channel` itself does not commit, so the posts, the
    `fetch_log` rows and the gap rows of one channel still commit together
  - an exception is not caught. It still stops the sweep and reaches the caller, and
    `session_scope` then rolls back only the channel it happened in
  - the Redis daily budget is not changed: the requests of the lost channel stay counted
  - test with the fake adapter: three channels, and the second raises an exception that is
    not `FetchFailed`, `CircuitOpen` or `BudgetExhausted`. After it the posts and the
    `fetch_log` rows of the first channel are stored, nothing of the second is, the third
    was never requested, and the exception reached the caller
  - `docs/epics/sweep-gap.md`: the section "Transaction" says that a sweep commits once per
    channel and what an exception now loses; "Out of scope" loses "No change to the one
    commit per sweep"
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 1]** An HTTP status other than 200, 429 and 403 is a failed fetch for the
  collector (ADR-119).
  - `Collector._fetch`: a page whose status is not 200 and that carries no throttle signal
    is handled like `FetchFailed`. Its `fetch_log` row is written once, `result.error` is
    its `HTTP <status>` text, and `None` is returned. It is not stored as a page, and
    `result.pages` does not count it
  - so pass 1 ends as stopped by the source and pass 2 does not run after it; in pass 2 the
    gap's cursor and `stalled` stay as they were; the sweep exits 1
  - 429 and 403 are not changed: they carry a throttle signal. The adapter, the breaker and
    `corpus capture` are not changed
  - the comment in `_collect_new_posts` that says an HTTP error status stops the pass
    through the missing cursor is corrected
  - tests with the fake adapter: a 500 on the first page of pass 1 gives the error
    `HTTP 500`, one `fetch_log` row and no gap; a 500 on the second page of pass 1 opens
    the gap from the last good cursor; a 500 on the page of pass 2, three sweeps in a row,
    leaves the gap in place with `stalled` at 0; a sweep with such a channel reports it as
    failed
  - `docs/epics/sweep-gap.md`: "Stopped by the source" in pass 1, and the sentence of pass 2
    on what ends the pass with nothing changed, both name an HTTP error status next to the
    failed fetch
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 3]** `canon run` counts the posts that keep items of an earlier run
  (ADR-120).
  - `Canonicalize`: when the first call of a post fails, or its answer is rejected, and the
    post already has `news` rows, count the post in a new number of `CanonReport` and log
    `canon_old_items_kept` at warning with the post id. The old items stay, as today
  - `_print_canon`: when the number is above 0, one more line after the `second try` line:
    `3 posts keep items of an earlier run`, or `1 post keeps items of an earlier run`
  - the number can only be above 0 with `--refresh`: a plain run has no post with `news`
    rows in scope. `--dry-run` is not changed
  - a failed second call is not counted: that post is written with its first answer
  - tests with `FakeProvider`: `--refresh` on a post with items whose call fails counts 1,
    leaves the items as they were and prints the line; the same with a rejected answer; a
    failed call on a post with no items counts 0 and prints no such line
  - `docs/epics/canonicalizer.md`, section "Re-running": one or two sentences on the count
    and the line
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 3]** The three unbuilt stages are marked as placeholders in
  `configs/models.yaml` (ADR-113).
  - one comment above `dedup_arbiter` that covers `dedup_arbiter`, `editor` and
    `channel_profiler`: their model `deepseek/deepseek-v4-flash-0731` is a placeholder from
    before ADR-069, and each stage picks its model by measurement when it is built
  - no value in the file changes, and no test changes
  **Done when:** the four checks of `CLAUDE.md` pass, the change to the file is comment
  lines only, and `CHANGELOG.md` has the entry.

- [ ] **[phase 3]** The `deepseek/deepseek-v4-flash-0731` price row says that it matches no
  pinned endpoint (ADR-115).
  - a comment on that row in the `prices:` block of `configs/models.yaml`: 0.01 / 1.28
    matches neither endpoint its stages pin — DeepInfra 0.06 / 0.18, OpenInference
    0.0198 / 1.664, read live on 2026-10-04 — and the row must be verified again before a
    stage uses it
  - the numbers of the row stay, and no test changes
  **Done when:** the four checks of `CLAUDE.md` pass, the change to the file is comment
  lines only, and `CHANGELOG.md` has the entry.

## Discovered

- [phase 9] [design] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] [design] Every sweep parses views and per-emoji reactions and then discards
  them: the snapshot worker of ADR-008/ADR-030 that would write `post_metrics` does
  not exist, and `posts` has nowhere to put them. Ranking needs `z_er` and
  `z_velocity` from that table, so the first `+1h` samples are being lost for
  every post crawled until it is built. 215 posts swept on 2026-09-28 carry views
  and 1049 reaction counts in the fixtures alone. A post stored by the gap repair of
  ADR-106 is first seen days after it was published, so it has no early sample at all.


- [phase 9] [design] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.


- [phase 8] [design] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.


- [phase 5] [design] Jev fits the clustering arbiter of ADR-017 — "are these two items the same
  event?" is a single `noul` question with a calibrated probability. The arbiter currently
  names `deepseek/deepseek-v4-flash-0731` (see the entry above on its 10x output rate).


- [phase 3] [owner] The model writes `industry` values into `domain`. In the raw answers of the
  `canon_v2` run, `domain` carries 298 claims on slugs that are not domain values: media
  146, gaming 79, finance 30, retail 12, defense 8, security 7, education 6, government 6,
  and four singles. Each becomes the fallback `other` plus a tag candidate, so they are
  part of the 551 `domain=other` items (35.2%), where the model itself said `other` 337
  times. `news_facets` holds one `industry` row in the whole run, and the top tag
  candidates are `media` (165 items, 8 channels), `gaming` (82) and `finance` (42) — all
  existing `industry` values. Measured 2026-10-03.


- [phase 3] [owner] The price table is keyed by model id (ADR-065), and one model id is served at
  many prices. `deepseek/deepseek-v4.1-flash` has 31 endpoints from 0.003 to 0.45 in and
  0.18 to 3.12 out, and the model list's headline (0.30 / 1.20) is not the price of the
  pinned endpoint. A stage with two providers in `provider_order` at different prices has
  no single correct row. Observed 2026-10-04 while pricing the probe arms.


- [phase 3] [design] Between `canon_v2` and `canon_v3`, 48 posts stopped producing items and 30
  started: empty answers rose from 403 to 421 and `domain=other` from 35.2% to 37.0%, while
  the item total moved from 1,566 to 1,575. Lost posts by channel: `provod` 11, `whackdoor`
  10, `exploitex` 7. `whackdoor/31577` (the Free Upscaler service) had one item in
  `canon_v2` and has an empty answer in `canon_v3`. Whether rule 9, the missing links or
  run-to-run variation moved them was not measured. Observed 2026-10-03.


- [phase 8] [design] Jev fits the query parser of ADR-025 — mapping a user query to one of ~10
  catalogue topics is a `choice` question, and its confidence is the threshold ADR-025
  serves a cached digest against.

- [phase 3] [design] A failed second call is never tried again by a plain `canon run`. The post
  is written with its first answer, so it has `news` rows and is out of scope; only
  `--refresh` reaches it. In the `sail_research` run of 2026-10-04, 17 second calls failed
  on a local DNS error (`getaddrinfo failed`) and their posts kept a null `fragment` until
  a `--refresh` pass. Such a failure is also not in `skipped` or `failures` of the report;
  it is only a `canon_second_call_failed` log line and an `llm_calls` error row.
