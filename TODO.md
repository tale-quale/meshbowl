# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

Design for the three items on stories and events: `docs/epics/stories-and-events.md`
(ADR-192 to ADR-197). Steps 4 to 6 of its "The order of the work" wait for the
brainstorming of the story prompt (`## Discovered`).

- [ ] **[phase 5]** Growing clusters with stories, the story question switched off
  (ADR-192, ADR-193, ADR-195, ADR-197). Step 1 of "The order of the work".
  - migration `0014`: the table `stories`; `clusters.story_id`, `clusters.centroid
    vector(1024)`, `clusters.open` and the HNSW index on `centroid` with `WHERE open`; the
    table `cluster_failures`; the upgrade raises with one line when `clusters` has a row, as
    `0013` does; the downgrade drops all of it. `db/models.py` follows. `alembic upgrade
    head` on `public`
  - `clusterer.py`: "What a new item goes through" steps 1 to 3 and 5, with step 4 asked
    only when `story_stage` is set (it is empty here, so each event is its own story);
    "An item with no answer"; "Asking in parallel"; "Late items"; closing by post time; the
    monthly check is not built in this item, and `merge_stage` is read and must be empty
  - `cli.py`: `cluster add`, `cluster build` as a replay, `--dry-run` and `--max-usd` on
    both, and `cluster recheck`, which refuses with one line while `merge_stage` is empty;
    the old refusals of `clustering.md` stay; a schema with no `stories` table is refused
    with one line naming the statement to run, as for `window_start` (ADR-174)
  - `configs/clustering.yaml`: the six keys of "Settings", with `story_floor`,
    `story_stage` and `merge_stage` null
  - the report of "The report", with the questions asked ahead and not needed, the items
    with a mark, and a line when a run turned into a replay
  - tests: every bullet of "Testing" except the story question, the monthly check and the
    two prompts, with vectors made by hand and fake providers
  - `find_pairs` and `cosine_matrix` stay for `cluster sample` and `cluster study`
  - no model is called and nothing runs on `canon_v6`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0014`, and `CHANGELOG.md` has the
  entry with the test count.

- [ ] **[phase 5]** The event trial on `canon_v6` (ADR-193, ADR-197). Step 2 of "The order
  of the work".
  - the DDL of `0014` run by hand in `canon_v6` once, as ADR-174 did; the clusters of
    ADR-191 are read first and saved to `eval/clusters/canon_v6_adr191.jsonl` (item content
    hash → cluster), because the replay deletes them
  - the key check prints `8c8`; `cluster build --schema canon_v6 --dry-run`; an estimate
    over $2 is reported to the owner and not run; then the replay with `--max-usd` at the
    estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_events_<date>.md`: the counts of the
    report; the ADR-191 clusters kept the same, split, and joined, with the sentences of
    each split and each join; the happenings split into two or more events; the labelled
    pairs the replay got wrong, against those the build of 2026-10-14 got wrong; the calls,
    the cost and the time. The file is committed; the script is not
  - stop and report to the owner when the events differ in a way the design did not
    expect; do not tune
  **Done when:** the file exists, `CHANGELOG.md` says how each part was computed, and the
  owner has the file. This item waits for the owner's reading of the file.

- [ ] **[phase 5]** Round 3 of labels for the story question (ADR-194). Step 3 of "The
  order of the work"; section "The labels of round 3".
  - `cluster sample --round 3`: about 100 pairs of two channels from 0.40 to 0.70 with no
    labelled pair among them, ordered and short as rounds 1 and 2; then the 39 pairs
    labelled `different`, again; file `eval/gold/pairs_round3.sample.jsonl`
  - `cluster label`: for a pair of round 3, the new guide (`y` the same happening, `s` the
    same story and another event, `n` another story), with the rule and the five examples
    of ADR-194; a new answer to a pair of an earlier round is a new line with `round: 3`,
    and the line of the earlier round stays for the event study
  - tests: the sample, the guide shown for round 3 only, the second line for a pair of an
    earlier round
  **Done when:** the four checks pass, the sample file is committed, and `CHANGELOG.md`
  has the entry. The owner then labels; this item waits for that.

## Discovered

- [phase 5] [design] The story prompt and the merge prompt of `stories-and-events.md`
  ("The story question") were drafted on 2026-10-15 from 14 channels and their topics. The
  merge question compares two whole stories and has no way to be measured: the labels are
  pairs of items. The owner marked the prompts for their own brainstorming on 2026-10-15.
  Steps 4 to 6 of "The order of the work" wait for it.

- [phase 5] [design] Topics that never go quiet: two channels post a daily "Bitcoin price"
  item from a template, each day's item is at 0.85 or more against yesterday's within 72
  hours, so it joins its event free; the event grows for years, its story never reaches the
  90 quiet days of ADR-195, and the search keeps its old events. Review objection 3 of
  ADR-197. The owner asked on 2026-10-15 for a quarterly forced close and a guard against
  merging such stories in `cluster recheck`, in their own brainstorming, and kept the rule
  "an event stays open while its story is open".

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

- [phase 5] The arbiter reads a pair in one order only: item 1 is the item of the earlier
  post — `clusterer.py`, `arbiter_items`. The study and the build ask each pair once.
  Nothing measures whether a candidate gives another answer with the two items in the
  other order. The skill `advanced-evaluation` (ADR-176) names position bias as a known
  fault of a model that reads two texts. Read 2026-10-11 while building `cluster study`.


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

- [phase 5] `cluster build` ends with `UnicodeEncodeError` when its output cannot hold a
  Cyrillic letter — `clusterer.py:1726`. The log line `cluster_join_stopped` prints the
  two sentences of the pair. The trial build of `canon_v6` ran as a background command
  with its output in a cp1252 file. It paid 1,612 calls for $1.79, crashed at the first
  stopped join and wrote no row. `cluster label` sets `errors="replace"` on its output
  (`cli.py:1057`); the build does not. Observed 2026-10-12 UTC.

- [phase 9] `eval/llm_cache/` is not in git — `.gitignore:16`. The clusters of a build
  depend on the arbiter answers it holds, and a machine with an empty cache asks every
  pair again. The documentation of Jev says its probabilities "differ slightly from run to
  run" (`docs/epics/arbiter-candidates.md`, "The cache"), so a pair near the cut can get
  another answer there than in the build the owner accepted. Read 2026-10-12, in the
  design review of ADR-185.
