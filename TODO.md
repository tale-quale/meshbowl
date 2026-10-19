# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

Design for the three items on stories and events: `docs/epics/stories-and-events.md`
(ADR-192 to ADR-197). Step 2, the event trial, is read (ADR-198 to ADR-200); step 2a, the
bridge merge, is built and read (2026-10-17); step 3, round 3 of labels, is labelled
(2026-10-17). Steps 4 to 6 of its "The order of the work" wait for the brainstorming of the
story prompt (`## Discovered`).

Design for the two items of step 3a, the second snapshot and round 4:
`docs/epics/second-snapshot.md` (ADR-201 to ADR-203). Do them in this order.

- [ ] **[phase 5]** Round 4 of labels (ADR-202, ADR-203). Section 4 of "What is built and
  run". Needs the item above.
  - `cluster sample --round 4`: pairs of two channels from 0.40 up to 0.70 (0.70 out),
    inside `max_gap_days`, no label of any round, the two items in two different events of
    the schema; six bands, 10, 10, 45, 45, 45 and 45 pairs, each in the sha256 order of
    round 4; a short band fills no other and the output names it; file
    `eval/gold/pairs_round4.sample.jsonl`, never overwritten
  - `cluster label`: the guide of round 3, shown once before the first pair of round 4;
    answers are lines with `round: 4`
  - the gold reader counts rounds 3 and 4 as story rounds; the event study still reads
    rounds 1 and 2 only
  - tests: the sampler and labeller bullets of "Testing"
  - then `cluster sample --round 4 --schema canon_v7`, and commit the sample file
  **Done when:** the four checks pass, the sample file is committed, and `CHANGELOG.md`
  has the entry with the pairs per band. The owner then labels; this item waits for that.
  Status 2026-10-18: built, tested, and the sample of 200 pairs is committed. Waits for the
  owner's labels: `uv run python -m meshbowl.cli cluster label`.
  After the labels, the `CHANGELOG.md` entry gives `y`, `s` and `n` per band, each with
  its 95% interval (`wilson`), and the item waits for the owner's decision: go on to step
  4, or label more.
  Status 2026-10-18: labelled, 200 pairs; the owner read the count and chose step 4
  (ADR-207). The `CHANGELOG.md` entry gives the counts after the three corrections of the
  item below, and this item closes with it.

- [ ] **[phase 5]** The reading of round 4 (ADR-205 to ADR-208). Section "The reading of
  round 4" of `docs/epics/second-snapshot.md`, "What is built and run".
  - append three lines to `eval/gold/pairs.jsonl`, `round: 4`, `label: story`, the fields
    of their line in `eval/gold/pairs_round4.sample.jsonl`, `labelled_at` the time of
    writing: `yandex/5900` item 1 against `kod_ru/28046` item 0; `technomotel/24133` item
    0 against `remedia/23698` item 0; `remedia/23379` item 0 against `provod/23534` item 1.
    The 200 owner lines already in the working tree are committed with them
  - `STORY_GUIDE`: the exception on a chain of attacks, the Yandex example and the line
    on judging two sentences, word for word as in the epic
  - `cluster sample` writes the sentences of each side's other items of its post, in item
    order; `cluster label` shows them under that side marked `not compared`, and nothing
    more for a sample line without them
  - `eval/gold/story_yandex_attacks.jsonl`, one line `{"a", "b"}` per round-4 pair whose
    last answer is `story` and whose two sentences each match `Яндекс|дата-центр|Рунет`,
    in the order of the gold file; expected 24 after the three corrections. A different
    count: stop and report the pairs
  - tests: the "Testing" bullets of the section, the corrected pair counted once included
  - `CHANGELOG.md`: `y`, `s` and `n` per band of round 4 with 95% intervals (`wilson`),
    after the corrections, as the table of the epic (37 `s`, 24 of them in the list)
  **Done when:** the four checks pass, the gold lines and the list are committed, the
  counts in `CHANGELOG.md` match the epic's table, and the round 4 item above is closed
  with it. No model is called.

## Discovered

- [phase 5] The dry runs of `canon run` and `cluster build` miss the real cost — `canon.py`,
  `_estimate`; `cli.py`, `_print_cluster_dry_run`. On `canon_v7` (2026-10-18): `canon run
  --dry-run` priced all 4,340 posts at $0.4268 and reads no cache; a throwaway check found
  all 1,836 first-window posts cached, and the run billed $0.1883. `cluster build --dry-run`
  estimated $0.0710 and priced the second model at $0.0000 for about 650 calls ("from the
  price table"). The build under `--max-usd 0.14` stopped after 2,016 of 3,719 items:
  `dedup_arbiter_middle` 141 calls for $0.1238, `dedup_arbiter` 477 for $0.0192; 43 min, of
  which the second model 37 min. A second dry run, with those calls in `llm_calls`, priced
  the second model at $0.000878 a call and the build at $0.5206; the build then billed
  $0.3941 (`dedup_arbiter_middle` 471 calls, $0.3306), in 1 h 52 min, of which the second
  model 1 h 39 min.

- [phase 5] Round 3 holds 4 `s` labels of 139 and no `y` — `eval/gold/pairs.jsonl`,
  labelled 2026-10-17. 98 of the 100 fresh pairs and 37 of the 39 `different` pairs are
  `n`. The four `s`: iPhone 18 on sale in Russia against its missing functions there,
  twice (0.60 and 0.55, both of the 39); flies and nicotine against a fly in a brewery
  (0.42); the youth festival in Yekaterinburg (0.55). "The story study" of
  `stories-and-events.md` counts, per candidate, the found ones, and per `story_floor`
  from 0.40 to 0.60 the `s` labels a floor would lose. With 4 `s` labels, 4 found of 4
  has a 95% interval of 51% to 100% (`wilson`). The floors lose 0 (0.40), 1 (0.45 and
  0.50), 2 (0.55) and 3 (0.60) of the 4. The other side has 135 `n` labels: 0 wrong "yes"
  of 135 is 0% to 2.8%.

- [phase 5] [design] No document lists the commands and tools the owner runs from time to
  time. The owner asked on 2026-10-17 to build one and write it in the epics, because they
  will ask about them often: every command or tool that is run time to time should be
  documented. What exists: `cli.py` has 18 commands in seven groups (`seed-channels`,
  `sweep`; `corpus capture|load|verify`; `facets seed`; `canon run|export|probe`;
  `embed run`; `keywords build`; `cluster sample|label|study|add|build|recheck`), each with
  its `--help` text only. `README.md` shows `alembic upgrade head`, `seed-channels`,
  `sweep`, `embed run` and the checks; the key check is in `CLAUDE.md`; the other commands
  are described only inside the epic of their stage (`cluster label` in `clustering.md`
  and `stories-and-events.md`). On 2026-10-17 the question "how to run `cluster label`"
  was answered by reading `cli.py` and `clusterer.py`.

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

- [phase 5] [design] Tuning the event stage against the cases of the owner's reading of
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
  (`cli.py:1057`); the build does not. Observed 2026-10-12 UTC. Read 2026-10-15: the
  pairwise build and that log line are gone with ADR-193; `cluster add` and `cluster build`
  log no sentence, and still set no `errors="replace"` on their output.

- [phase 5] The search of a new item reads the HNSW index whenever the planner picks it —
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
  labels; the corrected Control pair is not counted.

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
