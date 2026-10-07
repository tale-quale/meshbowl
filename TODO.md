# TODO

## Now

- [ ] **[phase 3]** The provider of a retried call is the last one that named itself
  (ADR-154). It waits on no other item. Design: `docs/epics/llm-layer.md`, "The provider of
  a retried call".
  - `llm/openrouter.py`: in `complete`, a local `provider`, null at the start, takes
    `attempt.provider` after each attempt that named one, and the result gets it in place
    of `attempt.provider`. `content`, `status` and `error` stay those of the last attempt.
    The module docstring says the rule
  - `llm/base.py`, `llm/cache.py`, `llm/log.py`, `db/models.py`, the three pipelines and
    `cli.py` are not changed. No column, no migration, no statement on a scratch schema,
    and no stored row is rewritten
  - tests: the six rows of "Testing of this change", in `tests/test_llm.py`. No test calls
    a real model, and this item makes no model call at all
  - the epic: the section loses "Designed, not built"; the two sentences named in "The
    text that follows" say the rule
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry with
  the test count.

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
