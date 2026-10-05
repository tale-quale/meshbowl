# TODO

## Now

- [ ] **[phase 1]** The sweep line names no alias for a channel that no page named
  (ADR-121).
  - `_print_sweep` in `cli.py`: add ` (as <requested>)` only when `canonical` is set and
    differs from `requested`. With `canonical` `None` the line starts with the requested
    name alone
  - tests in `tests/test_collector.py`, next to the existing `_print_sweep` test: a
    `ChannelResult` with `requested="provod"`, no `canonical` and an error prints a line
    that starts with `provod: 0 page(s)` and holds no `(as`; a result whose `canonical`
    differs from `requested` still prints ` (as <requested>)`
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 3]** `canon run` counts the second calls that failed (ADR-124).
  - `Canonicalize` in `pipeline/canon.py`: when the second call of a post fails, count it in
    a new number of `CanonReport`. The post is written with its first answer and
    `canon_second_call_failed` is logged, both as today
  - a second call that succeeded and whose answer was rejected or lost is not counted
  - `_print_canon`: when the number is above 0, one more line after the `second try` line:
    `17 second calls failed`, or `1 second call failed`
  - the scope does not change: a plain run does not try such a post again, `--refresh`
    does. `--dry-run` is not changed. The number of ADR-120 keeps its meaning
  - tests with `FakeProvider`: a failed second call counts 1, writes the first answer and
    prints the line; a second answer that is rejected counts 0; a run with no second call
    prints no such line
  - `docs/epics/canonicalizer.md`, section "The second try (ADR-094)": one or two sentences
    on the count and the line
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 5]** The comment above `dedup_arbiter` names Jev as a candidate (ADR-122).
  - `configs/models.yaml`: the comment block above `dedup_arbiter` gains one line. It says
    Jev is a candidate to measure for `dedup_arbiter` when the arbiter is built (ADR-122)
  - no model, provider or other value of the file changes
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

## Discovered

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] [owner] Every sweep parses views and per-emoji reactions and then discards
  them: the snapshot worker of ADR-008/ADR-030 that would write `post_metrics` does
  not exist, and `posts` has nowhere to put them. Ranking needs `z_er` and
  `z_velocity` from that table, so the first `+1h` samples are being lost for
  every post crawled until it is built. 215 posts swept on 2026-09-28 carry views
  and 1049 reaction counts in the fixtures alone. A post stored by the gap repair of
  ADR-106 is first seen days after it was published, so it has no early sample at all.


- [phase 9] [owner] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.


- [phase 8] [owner] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.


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


- [phase 3] [owner] Between `canon_v2` and `canon_v3`, 48 posts stopped producing items and 30
  started: empty answers rose from 403 to 421 and `domain=other` from 35.2% to 37.0%, while
  the item total moved from 1,566 to 1,575. Lost posts by channel: `provod` 11, `whackdoor`
  10, `exploitex` 7. `whackdoor/31577` (the Free Upscaler service) had one item in
  `canon_v2` and has an empty answer in `canon_v3`. Whether rule 9, the missing links or
  run-to-run variation moved them was not measured. Observed 2026-10-03.
  Measured 2026-10-05: 29 of the 48 still have no item in `canon_v5`, `whackdoor/31577`
  among them; between `canon_v3` and `canon_v5` 33 posts stopped producing items and 30
  started.
