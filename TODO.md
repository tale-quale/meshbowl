# TODO

## Now

- [ ] **[phase 5]** `er_median_30d` and `er_mad_30d` leave `channel_stats` (ADR-162,
  ADR-163). Design in `docs/epics/er-baseline.md`, part 2.
  - migration `0012`: the upgrade counts the rows of `channel_stats` where one of the two
    columns is not null, raises with one line when the count is above 0, and only then
    drops both columns; the downgrade adds both back as nullable `Float`. `0001` is not
    edited
  - `db/models.py`: delete the two fields from `ChannelStat`. Its docstring names two
    readers, the channel classifier and ops monitoring, and says that the ranker computes
    the ER baseline from `post_metrics` inside the sample cut-off (ADR-162)
  - `tests/test_schema.py`, two new tests, each on a fresh database: after `0012` the table
    has neither column, and after a downgrade to `0011` it has both, nullable; with one
    row that has a value in `er_median_30d`, the upgrade to `0012` raises, and the two
    columns and the row are still there
  - `alembic upgrade head` on `public`. A schema made by `corpus load --schema` is built
    from the models and is not migrated: the 16 old ones keep the two columns, and nothing
    reads them. No statement is run in them
  - not built here: ranker code, a baseline function, any other column of
    `channel_stats`, any change of `configs/ranking.yaml`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0012`, the two column names are in
  no file of `src/` but the migrations `0001` and `0012`, and `CHANGELOG.md` has the entry.

## Discovered

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] `channel_stats.median_views` is one number per channel and day, with no age
  bucket — `db/models.py`, `ChannelStat`. The views of a post grow with its age, and
  `post_metrics` holds them per bucket. No decision and no epic says what reads the
  column, and no code writes or reads it. Read 2026-10-09.

- [phase 5] [owner] `reaction_valence` in `configs/ranking.yaml` covers 67.8% of the reaction
  volume of the frozen snapshot: 483,479 of 712,784 reactions. 116 emoji keys are not in
  the table and weigh 0. The largest are 🗿 with 3.8%, 😭 with 3.6%, three custom emoji
  with 3.0%, 2.3% and 2.0%, and 👀 with 2.1%. Measured 2026-10-07 on `posts.jsonl`.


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
