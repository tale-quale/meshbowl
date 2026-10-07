# TODO

## Now

- [ ] **[phase 3]** A retried call stores the sum of its attempts, in one row (ADR-150). It
  waits on no other item. Design: `docs/epics/llm-layer.md`, "A retried call counts every
  attempt".
  - `llm/openrouter.py`: `complete` sums the tokens and the bills of every counted
    attempt, by "The rule". `cost_usd` is the price of the summed tokens, `billed_usd` is
    null when a counted attempt carried no bill or when there is none, and the result
    carries `paid_attempts`. `content`, `provider`, `status` and `error` stay those of
    the last attempt. The module docstring and the comment on `billed_usd` follow
  - `llm/base.py`: `LLMResult.paid_attempts: int = 1`. The docstrings of `LLMResult` say
    that the tokens and the two costs are sums over the counted attempts
  - `llm/cache.py`: a hit reports `paid_attempts = 0`. The cache file and `CACHE_VERSION`
    do not change
  - `db/models.py`: `LLMCall.paid_attempts`, `Integer`, nullable, with a comment like the
    one on `billed_usd`; a new migration `0011`; `record_calls` in `llm/log.py` writes it
  - `pipeline/canon.py`, `pipeline/keywords.py`, `pipeline/probe.py`, `cli.py` and
    `BilledCheck` are not changed. No report gains a line, and no stored row is rewritten
  - tests: the table of "Testing of this change". The test of the bill of the last
    attempt is replaced by its first row. No test calls a real model, and this item makes
    no model call at all
  - `alembic upgrade head` on `public`, and the one statement of "Scratch schemas" on
    `canon_v6`. No other scratch schema is changed
  - the epic: the section loses "Designed, not built"; "The shapes" gains
    `paid_attempts`; "`llm_calls`", the fourth bullet of "The billed cost", the row "The
    bill of the last attempt" of its testing table, and the table of "Errors and retries"
    say what the section says
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run alembic check` exits 0,
  `public` is at `0011`, `canon_v6.llm_calls` has the column `paid_attempts`, and
  `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** The `qwen/qwen3.7-flash` price row says where it stops being valid
  (ADR-152). It waits on no other item. Facts: `docs/epics/llm-layer.md`, "The price row".
  - `configs/models.yaml`: a comment above the row `qwen/qwen3.7-flash`. It says that the
    row is valid below 32,000 prompt tokens, that Alibaba bills 0.1 / 0.4 with cache read
    0.02 from 32,000 prompt tokens and 0.2 / 0.8 with cache read 0.04 from 256,000, that
    the table holds no such price (ADR-152), and the date of the reading
  - read the three values again on the day of the build from
    `https://openrouter.ai/api/v1/models/qwen/qwen3.7-flash/endpoints`, which calls no
    model: the field `overrides` of the `pricing` of the Alibaba row. A live value that
    differs is the one written, and the paragraph of the epic follows
  - no number of a row, no code and no test changes, and this item makes no model call
  **Done when:** the comment is in the file, the four checks of `CLAUDE.md` pass, and
  `CHANGELOG.md` has the entry.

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


- [phase 3] `Probe._charge` stops at the first result that crosses the dollar ceiling —
  `pipeline/probe.py`. The later results of that chunk are in the file and in the counts
  of their arms, but not in the `cost $` line, and since ADR-146 not in the billed check.
  Read in the code on 2026-10-07. Its docstring says it charges a whole chunk.
