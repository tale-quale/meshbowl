# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

- [ ] **[phase 5]** The study, the trial build of `canon_v6` and the owner's file (ADR-171,
  ADR-172). Section "Step 4 — the owner's decision", its five points in order.
  - `uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`. When a stop
    rule fires, stop and report; do not tune a rule, a prompt or a setting
  - `ALTER TABLE canon_v6.clusters DROP COLUMN window_start, DROP COLUMN window_end;` after
    a count shows the table has 0 rows. No other schema is touched
  - the dry run with the proposed `t_high`, `t_low` and candidate as flags. An estimate
    over $6 is reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md` with the eight parts of
    "The file", through the functions of the module. The file is committed, the script is
    not
  - `configs/clustering.yaml` and `dedup_arbiter` are not changed here
  **Done when:** the file is committed; `CHANGELOG.md` has the report of the study, the
  report of the build, the cost per stage from `llm_calls` and how each part of the file
  was computed; and the owner has decided `t_high`, `t_low`, the model of `dedup_arbiter`
  and yes or no. **Waits for the owner**, who asked for more candidates before deciding
  (ADR-178 to ADR-185). The decision is made on the file of the item "The trial build and
  the file, with the new proposal" below. It also covers the cut of a decision model, and
  whether the two-model mode gets a design (ADR-180).
  **2026-10-14:** the owner read the file of 2026-10-14 and chose the two-model mode, and
  only that: it gets a design of its own (ADR-186 to ADR-190). `t_high`, `t_low`, yes or
  no, and how many calls run in flight wait for the file of the item "The trial build in
  the two-model mode" below.

- [ ] **[phase 5]** The two-model arbiter (ADR-186 to ADR-190).
  `docs/epics/two-model-arbiter.md`, from "How a pair gets its answer" to "Testing".
  - `pipeline/clusterer.py`: the answer of a pair through both models; the order of asking,
    with the weakest pair one at a time and the ceiling before each call; the refusals at
    the start; the report: the zone, middle and fallback counts, no-answer counts by step,
    and the time of the build; the dry run's middle share, from cached first answers or
    the labels, and which
  - `configs/clustering.yaml`: `middle_stage: null`, `middle_low: 0.2`, `middle_high: 0.8`,
    and `arbiter_cut: null` (ADR-190, objection 6); the zone checked at every load
  - `cluster build`: `--middle-stage`, `--middle-low`, `--middle-high`, and their refusals
  - the tests of "Testing", and the existing tests of ADR-182 changed for `arbiter_cut:
    null`. No test calls a model
  - the joining rules, ADR-173 and the study do not change
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [ ] **[phase 5]** The trial build in the two-model mode, and its file (ADR-186 to ADR-190,
  ADR-172). `docs/epics/two-model-arbiter.md`, "After it is built" and "The owner's file".
  It waits for the item above.
  - the dry run with `--t-high 0.85 --t-low 0.60 --arbiter-stage arbiter_probe_jev113
    --middle-stage arbiter_probe_qwen38_thinking --middle-low 0.2 --middle-high 0.8`. An
    estimate over $6 is reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half, with
    `$env:PYTHONUTF8 = '1'` in the same PowerShell command. A run that stops before it
    writes is run again with the same command: the cache keeps every paid answer
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md` as the file of 2026-10-14,
    with the model that answered each arbiter pair in parts 3 to 7. It checks its rebuild
    against the stored rows. The file is committed, the script is not, and
    `eval/clusters/canon_v6_2026-10-14.md` is deleted in the same commit
  - `configs/clustering.yaml` values and `dedup_arbiter` are not changed here
  - `docs/epics/two-model-arbiter.md` and `docs/epics/clustering.md`: the status lines
  **Done when:** the new file is committed and the old one is gone; and `CHANGELOG.md` has
  the report of the build, its time per step, the cost per stage from `llm_calls` and how
  each new part of the file was computed. The owner then decides: see the first item.

- [ ] **[phase 5]** The owner's values go into the settings, and `canon_v6` is built with
  them (ADR-172, ADR-186). It waits for the decision of the first item.
  - `configs/clustering.yaml`: `t_high` and `t_low` as the owner gave them, `measured_on`
    with the embedder label of `canon_v6`, `arbiter_stage: dedup_arbiter`,
    `middle_stage: dedup_arbiter_middle`, and the zone 0.2 to 0.8 (ADR-187)
  - `configs/models.yaml`: `dedup_arbiter` takes the settings of `arbiter_probe_jev113`,
    and a new stage `dedup_arbiter_middle` those of `arbiter_probe_qwen38_thinking`, key
    for key, so the cache answers them. The `arbiter_probe_*` and `story_probe_*` stages
    stay, like the `probe_*` stages
  - if the owner asked for another number of calls in flight: stop and report. No setting
    holds it yet, so it needs a design (ADR-190)
  - if the owner picked another model, zone or value than the trial build used: a new
    trial build and a new file come first, and the owner says yes or no again (ADR-182)
  - `uv run python -m meshbowl.cli cluster build --schema canon_v6` with no flag, and once
    more: the second build must ask no model and write the same clusters
  - `docs/epics/clustering.md`: the status line, and a part "Measured" with the values, the
    labels behind them and the counts of the build. `PLAN.md`, phase 5: one line with the
    values and the number of clusters
  - if the owner said no to the clusters, nothing of this item is done: stop and report
  **Done when:** the four checks of `CLAUDE.md` pass; `canon_v6.cluster_news` has one row
  per item; the second build reports 0 paid calls; and `CHANGELOG.md` has the entry.

## Discovered

- [phase 5] [owner] `cluster build`, `cluster study` and `cluster sample` compare every item
  with every item of the whole schema, in memory — `clusterer.py`, `Space.of` and
  `cosine_matrix`, and `find_pairs`, which builds four more N×N tables (`np.triu`, the post
  mask, the time mask, the floor mask). The 10-day window is applied after the full table
  exists. `canon_v6`: 1,566 items, about 2.5 million cells, about 1.2 million pairs within
  10 days, 1,685 of them sent to the arbiter. At 100,000 items the float64 table alone is
  10 billion cells, about 80 GB, and the build cannot run. The owner expects tens of
  thousands of posts in 10 days, and up to a million a month. Model calls grow with the
  pairs at `t_low` or more: one happening reported by k channels gives k(k-1)/2 pairs, so
  they also grow faster than the posts. No design names a limit on either. The owner asked
  on 2026-10-14 that this be solved. Read 2026-10-14.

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
