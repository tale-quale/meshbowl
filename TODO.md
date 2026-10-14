# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Before any command that calls a
model, the key check of `CLAUDE.md` must print `8c8`.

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

- [ ] **[phase 5]** The first two calls to a decision model (ADR-183).
  `docs/epics/arbiter-candidates.md`, "The first two calls". No file under `src/`, `tests/`
  or `configs/` changes in this item.
  - a throwaway script, not committed. It takes the key from `get_settings()`
  - the pair, the body, the two paths in their order and the rule for a good answer are
    those of the section. Nothing else is tried
  - Jev 1.13 with no good answer on either path: stop and report. No name of a field is
    guessed from the answer
  - Microsoft-Decision-1 with no good answer: it leaves the list. The epic is corrected in
    "The candidates" and wherever it says seven, and the items below read "six"
  - the two bodies and the two raw answers go into the epic, under "The first two calls",
    with the path that answered. A real answer that differs from "Read on 2026-10-12"
    inside the rules of the section corrects the epic
  **Done when:** the epic holds the bodies, the raw answers and the path; `CHANGELOG.md`
  has the entry with the billed cost of each call; and Jev 1.13 gave a good answer, or the
  stop is reported.

- [ ] **[phase 5]** The decision path, the new stages, and the study with seven candidates
  (ADR-178 to ADR-181, ADR-183). Sections "The candidates", "Calling a decision model",
  "The arbiter with a decision model" and "The study". It waits for the item above. Run
  `llm-evaluation` first (ADR-176).
  - `llm/`: the key `api` of a stage and its refusals at load, the body and the path of a
    `decisions` stage, the answer as content, `repeat` on `LLMRequest`, and the two new
    fields of the cache key
  - `configs/models.yaml`: the six stages of the epic and the two price rows. The stage
    `arbiter_probe_jev` and the price row `typesafe/jev-router` are removed, with their
    comments
  - `pipeline/clusterer.py`: the decision instruction and the story instruction, word for
    word; the request and the reading of an answer by the `api` of the stage;
    `CANDIDATE_STAGES` in the order of the epic; Jev can be the proposal and
    Microsoft-Decision-1 cannot; the billed cost of a cached candidate from `llm_calls`;
    the second pass; the totals of the sets, the line of stability, the table of cuts, the
    table of the two-model mode and the story table; the order of asking; the three stop
    rules
  - the tests of "Testing", all but its last point
  - `uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`. When a stop
    rule fires, stop and report; do not tune a rule, an instruction, a cut or a setting
  - `docs/epics/llm-layer.md`, "A second kind of call": the status says built
  **Done when:** the four checks of `CLAUDE.md` pass; the study ran with every candidate
  the first two calls left; and `CHANGELOG.md` has its report: the comparison table, the
  line of stability, the tables of cuts and of the two-model mode, the story table, the
  cost per stage from `llm_calls`, the proposal, and for each decision candidate whether
  it is usable.

- [ ] **[phase 5]** The build takes one decision model as its arbiter (ADR-182). Section
  "The build with a decision model". It waits for the study of the item above, and is built
  only when that study shows a usable decision candidate.
  - `configs/clustering.yaml`: `arbiter_cut: 0.5`. `cluster build`: `--arbiter-cut`, its
    refusal with a chat stage, and the cut in the report line of merges
  - the last point of "Testing"
  - no two-model mode, and no change to the joining rules
  - with no usable decision candidate nothing is built, and `CHANGELOG.md` says so
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry; or
  `CHANGELOG.md` says that no decision candidate is usable and that the part is not built.

- [ ] **[phase 5]** The trial build and the file, with the new proposal (ADR-180 to
  ADR-182, ADR-172). Section "After the study". It waits for the two items above.
  - the dry run with the proposed `t_high`, `t_low` and candidate as flags, and
    `--arbiter-cut 0.5` when the candidate is a decision model. An estimate over $6 is
    reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half, in the
    foreground, with `$env:PYTHONUTF8 = '1'` in the same PowerShell command
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md`: the eight parts of
    `clustering.md`, "The file", with the changes of the epic's "The file". It prints the
    tables of the study through the functions of the module and counts nothing itself. The
    file is committed, the script is not, and `eval/clusters/canon_v6_2026-10-11.md` is
    deleted in the same commit
  - `configs/clustering.yaml` values and `dedup_arbiter` are not changed here
  - `docs/epics/clustering.md` and `docs/epics/arbiter-candidates.md`: the status lines
  **Done when:** the new file is committed and the old one is gone; and `CHANGELOG.md` has
  the report of the build, the cost per stage from `llm_calls` and how each new part of
  the file was computed. The owner then decides: see the first item.

- [ ] **[phase 5]** The owner's values go into the settings, and `canon_v6` is built with
  them (ADR-172). It waits for the decision of the first item.
  - `configs/clustering.yaml`: `t_high` and `t_low` as the owner gave them, `measured_on`
    with the embedder label of `canon_v6`, `arbiter_stage: dedup_arbiter`, and
    `arbiter_cut` as the owner gave it when the model is a decision model (ADR-182)
  - `configs/models.yaml`: `dedup_arbiter` takes the model and the settings of the
    candidate the owner picked. The `arbiter_probe_*` and `story_probe_*` stages stay,
    like the `probe_*` stages
  - if the owner picked a model or a cut the trial build did not use: a new trial build
    and a new file come first, and the owner says yes or no again (ADR-182)
  - if the owner asked for the two-model mode: stop and report. It needs a design
    (ADR-180)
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
