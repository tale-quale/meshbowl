# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

Design for the three items on stories and events: `docs/epics/stories-and-events.md`
(ADR-192 to ADR-197). Step 2, the event trial, is read (ADR-198 to ADR-200); step 2a, the
bridge merge, is built and read (2026-10-17); step 3, round 3 of labels, is labelled
(2026-10-17). Step 3a, round 4, is labelled and read (ADR-205 to ADR-208). Step 4, the
story prompt and the question of the monthly check, is designed (ADR-209, ADR-212 to
ADR-215): "The story question", "The story prompt" and "The question of the monthly check"
in that file. Step 5 is built, switched off (2026-10-20).

- [ ] [phase 5] Step 6a: the paid story study with three judges (ADR-223 to ADR-225, ADR-194,
  ADR-171, ADR-176). `pipeline/clusterer.py`, `STORY_CANDIDATES`; `configs/models.yaml`.
  - run the skill `llm-evaluation` first: this changes `cluster study` (ADR-176)
  - new stages `story_judge_jev114` (`typesafe/jev-1.14`) and `story_judge_deepseek41_1017`
    (`deepseek/deepseek-v4.1-flash-1017`), each with the settings of `story_judge_jev113`
    and `story_judge_deepseek41` key for key; price rows `typesafe/jev-1.14` {in 0.042,
    out 0} and `deepseek/deepseek-v4.1-flash-1017` {in 0.098, out 0.294, cached 0.00294}
  - `STORY_CANDIDATES` holds `story_judge_jev114`, `story_judge_deepseek41_1017`,
    `story_judge_qwen38`, in that order; `story_judge_jev113`, `story_judge_deepseek41`,
    `story_judge_qwen37`, `story_judge_qwen38_thinking` and `story_judge_gemini38` (the
    owner's instruction of 2026-10-23, ADR-225) leave the tuple and `configs/models.yaml`,
    and the comments that say "six" say "three"; the
    tests follow. No other stage changes its model: the arbiter and the canonicalizer keep
    Jev 1.13 and the DeepSeek snapshot of 2026-09-10
  - before the paid run, one call to each new stage checks that it answers in the
    expected shape and that `llm_calls` records `jev-1.14` and the `-1017` snapshot
  - the key check of `CLAUDE.md` prints `8c8`; then
    `cluster study --schema canon_v7 --stories --arbiters --max-usd 2.00` runs once
  - its whole output goes to `eval/clusters/canon_v7_story_study_<date>.md`, under a short
    header: what the owner decides (the story stage, `story_floor`, or stop), and where in
    the file each number for that stands
  - no other code, prompt or setting changes; `story_stage`, `story_floor` and
    `merge_stage` stay null. A failed run, the ceiling, or a judge with over 10% failed
    calls is reported as it is, not repaired
  **Done when:** the file exists with the three judges measured or named as not measured,
  names the model version each one answered with,
  the four checks of `CLAUDE.md` pass, `CHANGELOG.md` has the entry with the test count
  and the cost of the run, and the item waits on the owner's choice for step 6b.
  **Status 2026-10-23:** run and written to `eval/clusters/canon_v7_story_study_2026-10-23.md`,
  checks green. Waits for the `[phase 5] [design]` entry on free local thinking models in
  `## Discovered`: the owner found 74% too low on 2026-10-23 and chose no stage yet.

## Discovered

- [phase 5] Newer versions of two pinned models exist on OpenRouter; the story study moves to
  both (ADR-224), every other stage stays on the old ones. `typesafe/jev-1.14`
  (permaslug `jev-1.14-20261014`) had about 1.5 trillion tokens over 8 days; the arbiter and
  `story_judge_jev113` use Jev 1.13. `deepseek/deepseek-v4.1-flash` has a second snapshot,
  `deepseek-v4.1-flash-20261017`, about 21.7 trillion tokens over 6 days, beside
  `-20260910`; the stages name `deepseek/deepseek-v4.1-flash` with no date, so which
  snapshot answers is not checked. Read 2026-10-23 from the Data API `datasets/rankings-daily`.

- [phase 5] [owner] A level of ongoing situations above stories, nested like a matryoshka
  (the owner's idea of 2026-10-19): "war" holds "the Russian-Ukrainian war, 2022 to now",
  which holds stories. The owner's picture: topic → keyword → story → event → post, a story
  under many keywords, an event in one story. Five approaches were named, none chosen:
  (1) the keyword groups and parents of phase 3 as built: no idea of one ongoing
  situation, no start, no "continues"; (2) one keyword per item that names the ongoing
  situation, written by the canonicalizer in the call it already makes, spellings joined
  by the groups: almost no cost, risk of many names for one situation; (3) a layer of
  situations built as stories are, by vectors and a judge "is this story part of this
  situation?", nested to any depth, closing after a long quiet time: about one more cheap
  call per new story, about $20 to $25 a month with Jev at a million posts, widest
  mistakes, needs its own labels; (4) a tree of story vectors computed from time to time,
  nodes named by a model: no stable identity between runs; (5) links to Wikidata IDs and
  their "part of": stable, but new situations come late or never, and resolving names is
  out of scope. The story prompt of ADR-213 does not depend on it (ADR-205 rejected a new
  layer for a level nothing reads; the owner asked again on 2026-10-19).

- [phase 5] [owner] Topics that never go quiet: two channels post a daily "Bitcoin price"
  item from a template, each day's item is at 0.85 or more against yesterday's within 72
  hours, so it joins its event free; the event grows for years, its story never reaches the
  90 quiet days of ADR-195, and the search keeps its old events. Review objection 3 of
  ADR-197. The owner asked on 2026-10-15 for a quarterly forced close and a guard against
  merging such stories in `cluster recheck`, in their own brainstorming, and kept the rule
  "an event stays open while its story is open".

- [phase 5] [owner] Tuning the event stage against the cases of the owner's reading of
  the bridge replay. The owner asked on 2026-10-17 to tune the algorithm "to evade such
  situations in the future", in their own brainstorming. The cases, all in part 7 of
  `eval/clusters/canon_v6_bridge_2026-10-17.md`: an item that holds two news joins the
  event of one of them (Resident Evil, `whackdoor` 09-16 16:28, by the arbiter at 0.69,
  into the event of a release date; `kod_ru` 09-26 09:37 names two events of OpenAI's
  agents in one sentence); a free join puts a post of the release day into the event of
  its announcement (Baltika, `technomotel` 09-18 10:45, at 0.89); a happening stays split
  when the guard says "no" against the seed and the later posts are under `t_low` to the
  lone item (Google AX, 0.575 and 0.598). The bridge item said "do not tune", and nothing
  was changed.

- [phase 8] [design] The users of the bot as one more check of unclear events. The owner's
  idea of 2026-10-17: let real users of the Telegram bot "help with wrong merges and
  attributions", as an additional level of double-checking events that are not clear.
  For brainstorming later. Phase 8 of `PLAN.md` and its admin queues hold nothing like it.

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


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

- [phase 5] [owner] The search of a new item reads the HNSW index whenever the planner picks it —
  `clusterer.py`, `nearest_events`. HNSW is approximate, and pgvector builds its graph with
  random levels. So two replays of one schema can find other events at the edge of the
  search, and "a second replay writes the same events" (ADR-193) holds for sure only when
  the planner scans the table. In `tests/test_stories.py`, with vectors made by hand at
  exactly 0 to each other, one full run of three missed an event at a distance of 0.06;
  the tests now turn index scans off. Not measured on real vectors. Observed 2026-10-15.

- [phase 5] `cluster study` prints, per value of `t_low`, the pairs "a build sends to the
  arbiter" — `clusterer.py`, `Study.run`, `LowLine.to_arbiter`. The number counts the
  pairwise table of `plan_pairs`, which was the old build. Since ADR-193 the build asks per
  item, at most the candidates of its search, so the line no longer counts what a build
  asks. Read 2026-10-15.

- [phase 5] Round 4 holds 11 `y` labels, two items of one happening, and every pair of
  round 4 had its two items in two events of `canon_v7` (ADR-202). So the event stage split
  one happening at least 11 times: 9 in the band 0.65, 1 in 0.60, 1 in 0.55. Examples:
  the 5G speed tests (`concertzaal/18715` against `kod_ru/27720` item 0, events 7193 and
  7463); Silent Hill at 81 on Metacritic (`provod/23476` against `whackdoor/31579`, events
  7470 and 7531); the Telegram round-video settings, twice. Read 2026-10-18, after the
  labels; the corrected Control pair is not counted. After the audit corrections of
  2026-10-19, round 4 holds 7 `y` labels: 4.4, 4.46, 4.24 and 4.17 of the audit are `s`.

- [phase 5] [design] The event study reads no label of round 3 — `clusterer.py`,
  `last_answers`. The design keeps the earlier line of a pair "for the event study" and
  has the story study read round 3; it says nothing about the about 100 new pairs. Their
  `y` is a "same happening" label from 0.40 to 0.70, where `t_low` was set, and the event
  study does not see it. Built so on 2026-10-15, as the narrower reading.

- [phase 5] [design] The 100 fresh pairs of round 3 follow the pairs of the schema, which
  are many more at low similarity — `eval/gold/pairs_round3.sample.jsonl`, drawn
  2026-10-15 as one stratum. By band: 0.40 68, 0.45 16, 0.50 11, 0.55 3, 0.60 0, 0.65 2.
  So 5 pairs are at 0.55 or more, where the floors of the story study from 0.55 to 0.60
  are told apart. The file is not labelled yet; a sample file is never overwritten.
  ADR-198 names five `same` labels of rounds 1 and 2 to show the owner again: Resident
  Evil "starts in Russia" against "premiere moved to 26 September"; Steel Ball Run "new
  episode out" against "comes out 25 September"; the Burger King give-away pair; two
  Minecraft pairs of a teaser hint against the Sift announcement.

- [phase 5] `cluster build` over `canon_v6` took 5 min 50 s, of which 1 min 27 s asking
  the models: about 0.17 s per item of database work for the search and the writes, where
  the pairwise build took about 20 s in all. At the 1.1 million items a month of
  `stories-and-events.md`, "Cost and time at scale", that is about 52 hours a month before
  any call. Not profiled. Observed 2026-10-15, on the home machine.

- [phase 9] `eval/llm_cache/` is not in git — `.gitignore:16`. The clusters of a build
  depend on the arbiter answers it holds, and a machine with an empty cache asks every
  pair again. The documentation of Jev says its probabilities "differ slightly from run to
  run" (`docs/epics/arbiter-candidates.md`, "The cache"), so a pair near the cut can get
  another answer there than in the build the owner accepted. Read 2026-10-12, in the
  design review of ADR-185.

- [phase 5] The audit corrections of rounds 1 and 2 reach the event study only —
  `clusterer.py`, `last_answers`, `STORY_ROUNDS`. The story study reads rounds 3 and 4, so
  the 21 accepted changes of rounds 1 and 2 of 2026-10-19 (`eval/gold/audit_2026-10-19.md`)
  change only the labels the event study reads: 8 `same` become `story` (5 of them the
  pairs of ADR-198), 4 `story` become `same` and 9 `story` become `different`. The `t_high`,
  `t_low` and arbiter numbers of ADR-191 were measured on the earlier lines. Read 2026-10-19.

- [phase 5] [design] No setting holds the cut of a decision model set as `story_stage` —
  `clusterer.py`, `read_story`, `STUDY_CUT`. A decision story stage says "yes" at a
  probability of 0.5, in the run and in `cluster study --stories`. The arbiter has its own
  `arbiter_cut` (ADR-182) or the zone of two models (ADR-186); the design of the story
  question names one stage and a floor, and no cut. Jev 1.13 is one of the six story
  candidates. Built so on 2026-10-19.

- [phase 5] The story study prints the model it asked for, never the model that answered —
  `clusterer.py`, `StoryCandidate`, and `_print_story_study` in `cli.py`. The arbiter study
  prints "models that answered" (ADR-177). For step 6a the versions were read from the
  cache files of the study's requests instead. Observed 2026-10-23.

- [phase 9] A run stopped mid-batch leaves paid answers in the cache with no `llm_calls`
  row. Step 6a's first run was stopped while asking Qwen3.8 Flash: 172 of its answers were
  in the cache at the second run, but `llm_calls` holds 168 paid rows from the first run.
  So 4 billed calls are not in the table the cost dashboard of ADR-030 reads. Observed
  2026-10-23.

- [phase 5] [design] Free open-source thinking models, run locally, as the story judge. The
  owner's reading of step 6a on 2026-10-23: the best judge, Jev 1.14, finds 74% of the
  `story` labels of round 4 (37 of 50, interval 0.60 to 0.84), and that "is too low,
  looks terrible". The owner asked for a separate brainstorming on open-source free
  thinking models used locally. Blocking question: which story judge, if any, reaches an
  accuracy the owner accepts. Already chosen: the three paid judges and their numbers are
  in `eval/clusters/canon_v7_story_study_2026-10-23.md`; DeepSeek of 2026-10-17 and
  Qwen3.8 Flash without thinking find 56%; no story stage or floor is set. Facts for the
  session: the embedder already runs locally (Qwen3-Embedding-0.6B, `docs/epics/embedder.md`);
  ADR-223 rejected a thinking story judge for the time of a month at full scale
  (`stories-and-events.md`, "Cost and time at scale"); the scale rule of `CLAUDE.md` names
  cost per build beside accuracy. Step 6a in `## Now` waits for this entry.
