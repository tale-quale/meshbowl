# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Before any command that calls a
model, the key check of `CLAUDE.md` must print `8c8`.

- [ ] **[phase 5]** A result of a model call keeps the model that answered, and the study
  names it for Jev (ADR-177). `docs/epics/llm-layer.md`, "The shapes", and
  `docs/epics/clustering.md`, "Jev". It does not wait for the labels.
  - `llm/base.py`: `LLMResult.answered_model: str | None = None`
  - `llm/openrouter.py`: each attempt reads the `model` field of the answer as it reads
    `provider`. An attempt that names no model does not erase the name an earlier one gave.
    The result carries the name
  - `llm/cache.py`: the file stores `answered_model`, and a hit gives it back. A file
    without the key is still a hit and gives nothing. `CACHE_VERSION` and the cache key do
    not change
  - `tests/conftest.py`: `FakeAnswer.answered_model`, passed into the result
  - `clusterer.py` and `cli.py`: a candidate counts the answered models of its answers.
    Under Jev the study prints `models that answered: <name> (<count>), ...`, the largest
    count first, then by name, and `; <n> answers name none` when n is above 0. No such
    line for another candidate
  - no column in `llm_calls`, no migration, and no change to `model`, to a price or to a
    cost
  - tests: the provider keeps the name, also across a retry; a cache hit gives it back, and
    a file from before gives nothing; the line of the study for Jev with two models and
    with an answer that names none; no line for the other candidates
  - no model is called
  **Done when:** the four checks of `CLAUDE.md` pass; `CHANGELOG.md` has the entry;
  `llm-layer.md` no longer says "not built yet"; and the status note of the item
  "`cluster study`, the four candidate stages, and the sample of round 2" names the labels
  only.

- [ ] **[phase 5]** The owner labels round 1 (ADR-165, ADR-166). **Waits for the owner.**
  - the owner runs `uv run python -m meshbowl.cli cluster label` and answers the 120 pairs
  - `/goal` does not label a pair and writes no line of `eval/gold/pairs.jsonl`
  **Done when:** `eval/gold/pairs.jsonl` holds a label for every pair of
  `pairs_round1.sample.jsonl`, and the file is committed.

- [ ] **[phase 5]** `cluster study`, the four candidate stages, and the sample of round 2
  (ADR-165, ADR-171). Sections "Round 2: 100 pairs" and "Step 3 — the study".
  - `clusterer.py`: `c_high` and `c_low`; the strata of round 2 and its two refusals; the
    band table; the proposal for `t_high`; the table for `t_low`; the comparison of the
    candidates, "not measured", the proposal among them; the four stop rules. Rates are
    printed with their labels and their Wilson interval
  - `cli.py`: `cluster sample --round 2`, and `cluster study` with `--schema`,
    `--arbiters` and `--max-usd`
  - `configs/models.yaml`: the stages `arbiter_probe_qwen37`, `arbiter_probe_deepseek41`,
    `arbiter_probe_gemini38` and `arbiter_probe_jev`, with the settings the epic names, and
    the price row `typesafe/jev-router: {in: 2.0, out: 10.0}` with a comment that it is a
    ceiling and not a price. The comment that names Jev above `dedup_arbiter` stays
  - tests: the round 2 part of "sampling", and the bullets "`c_high` and `c_low`" and "the
    study" of "Testing"
  - then, once the item "The owner labels round 1" is done:
    `uv run python -m meshbowl.cli cluster study --schema canon_v6`, then
    `uv run python -m meshbowl.cli cluster sample --schema canon_v6 --round 2`, and commit
    `eval/gold/pairs_round2.sample.jsonl`. If the sample is refused for too many `unsure`,
    stop and report
  - no model is called in this item
  - **status, 2026-10-11:** the code, the four stages, the price row and the tests are
    built. The two runs wait for the labels of round 1: **waits for the owner**. The line
    that names the models that answered for Jev is its own item now (ADR-177).
  **Done when:** the four checks of `CLAUDE.md` pass; the sample file of round 2 exists
  with 100 lines, or the printed counts say which stratum was short; and `CHANGELOG.md`
  has the band table of round 1 with `c_high` and `c_low`.

- [ ] **[phase 5]** The owner labels round 2 (ADR-165, ADR-166). **Waits for the owner.**
  - the owner runs `uv run python -m meshbowl.cli cluster label` and answers the pairs of
    round 2
  - `/goal` does not label a pair
  **Done when:** `eval/gold/pairs.jsonl` holds a label for every pair of both sample
  files, and the file is committed.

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
  and yes or no. **Waits for the owner** after the file is written: the item stays open
  until that decision.

- [ ] **[phase 5]** The owner's values go into the settings, and `canon_v6` is built with
  them (ADR-172). It waits for the decision of the item above.
  - `configs/clustering.yaml`: `t_high` and `t_low` as the owner gave them, `measured_on`
    with the embedder label of `canon_v6`, `arbiter_stage: dedup_arbiter`
  - `configs/models.yaml`: `dedup_arbiter` takes the model and the settings of the
    candidate the owner picked. The four `arbiter_probe_*` stages stay, like the `probe_*`
    stages
  - `uv run python -m meshbowl.cli cluster build --schema canon_v6` with no flag, and once
    more: the second build must ask no model and write the same clusters
  - `docs/epics/clustering.md`: the status line, and a part "Measured" with the values, the
    labels behind them and the counts of the build. `PLAN.md`, phase 5: one line with the
    values and the number of clusters
  - if the owner said no to the clusters, nothing of this item is done: stop and report
  **Done when:** the four checks of `CLAUDE.md` pass; `canon_v6.cluster_news` has one row
  per item; the second build reports 0 paid calls; and `CHANGELOG.md` has the entry.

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
