# TODO

## Now

- [ ] **[phase 5]** Every stored page writes its samples to `post_metrics` (ADR-155,
  ADR-156, ADR-157; ADR-158 says what is not built). It waits on no other item. Design:
  `docs/epics/post-metrics.md`; the section names below are its sections.
  - `pipeline/metrics.py`, new: `bucket_for`, `load_reaction_valence` and `write_samples`,
    with the signatures of "The interface". The bucket rule is "Which bucket a sample goes
    to"; the columns are "What a row holds". The insert is
    `ON CONFLICT (post_id, age_bucket) DO NOTHING ... RETURNING id`, and the function
    returns the number of returned rows
  - `load_reaction_valence` reads `reaction_valence` of `configs/ranking.yaml`. It raises
    one error type that names the file when the key is missing, is not a mapping, or holds
    a weight that is not a number
  - `pipeline/collector.py`: `Collector` takes an optional `valence` and loads the table
    when it is built without one. `_store` calls `write_samples` after `upsert_posts`,
    with `captured_at=page.fetched_at`. `ChannelResult.samples` and `SweepReport.samples`
    hold the inserted rows. The docstrings that say views and reactions belong to
    `post_metrics` stay true and now name the writer
  - `pipeline/corpus.py`: `load_snapshot` takes an optional `valence`, loads the table at
    its start without one, and writes the samples of each channel after `upsert_posts`.
    The capture time is "The capture time of a corpus post": the page record of the
    channel whose range holds `published_at`, both ends counted, the latest `fetched_at`
    when several match, and no row when none matches. `LoadReport.samples` and
    `LoadReport.no_capture_time` hold the two counts
  - `db/models.py`: `PostMetric.reactions` is `Mapped[list[dict[str, Any]] | None]`, and
    the comment "Shape is phase 5's call" is replaced by one that names ADR-157. No
    migration, and no statement on a scratch schema
  - `cli.py`: the channel line and the total line of `sweep` get `+N samples`; the line of
    `corpus load` gets `samples: +N`, and `no capture time: M` when M is above 0.
    `cmd_sweep` and `cmd_corpus_load` read the valence table before the adapter and the
    session, and on its error print one line and return 1
  - `docs/epics/frozen-corpus.md`: the `load` section says the load also writes one sample
    per post, and "Not to be confused with" names `post-metrics.md`
  - tests: every row of "Testing" in the epic, in `tests/test_metrics.py` (new),
    `tests/test_collector.py`, `tests/test_corpus.py`, and the CLI test where the other
    command tests are. No test uses the network or calls a model, and this item makes no
    model call at all
  - not in this item: the worker of ADR-030 (ADR-158), any change to `posts`, any limit on
    how late a sample may be
  **Done when:** the four checks of `CLAUDE.md` pass, `CHANGELOG.md` has the entry with
  the test count, and the fixture load test finds 18 rows: 3 in `1h`, 5 in `6h`, 8 in
  `24h`, 2 in `72h`.

- [ ] **[phase 5]** `canon_v6` gets the samples of the frozen snapshot (ADR-155). It waits
  on the item above. Design: `docs/epics/post-metrics.md`, "One run on existing data".
  - first, read-only, with a script that is not committed: for every line of
    `eval/corpus/2026-09-14_2026-09-27/posts.jsonl`, compare what `_post_values` gives
    with the stored row of `canon_v6.posts`, every key but `first_seen_at`. Note the
    counts of `canon_v6.posts` with `canonicalized_at`, of `canon_v6.news` and of
    `canon_v6.post_metrics`. Measured 2026-10-07: 0 differences in 19 columns of 1,839
    rows; 1,836; 1,566; 0
  - when one value differs, or `post_metrics` is not empty: do not load. Write the fact to
    `## Discovered`, leave this item unticked, and say in it that it waits for the owner
  - then, once:
    `uv run python -m meshbowl.cli corpus load 2026-09-14_2026-09-27 --schema canon_v6`
  - no other schema is loaded, nothing is deleted, no model is called
  **Done when:** `canon_v6.post_metrics` has 1,839 rows, 157 in `24h` and 1,682 in `72h`,
  with `age_seconds` from 86,400 up; the load line says `samples: +1839` and names no post
  without a capture time; the two noted counts of `posts` and `news` are unchanged; a
  second load says `samples: +0`; and `CHANGELOG.md` has the numbers.

## Discovered

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] The frozen snapshot `2026-09-14_2026-09-27` has no sample younger than 26
  hours. By the page times of its manifest, 157 posts were 26 to 67 hours old at capture
  and 1,682 were 72 to 355 hours old. ADR-012 takes `z_velocity` from the change between
  +1h and +6h, and ADR-009 ranks a day on +6h and a week on +24h. So on this snapshot no
  post has the two samples of the velocity, none has a +6h sample, and 157 of 1,839 have
  a sample in the +24h window. Measured 2026-10-07.

- [phase 5] `reaction_valence` in `configs/ranking.yaml` covers 67.8% of the reaction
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
