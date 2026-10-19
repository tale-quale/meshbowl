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
in that file. Do the two items below in this order.

- [ ] **[phase 5]** An audit of every labelled pair against the rule of ADR-215 (ADR-206,
  ADR-213 to ADR-215). The owner asked for it on 2026-10-19, in a new session: the labels
  were given under earlier guides, and the owner thinks more of them may be wrong.
  - read all 520 pairs of `eval/gold/pairs.jsonl` by their last answer, the 4 rounds; for
    each, the two sentences only (ADR-206), against "The rule, in general words" of
    `stories-and-events.md` and, for `same`, the arbiter rule of ADR-164 and ADR-198 (a
    date, a plan, a rumour or a leak is another happening than the event)
  - a throwaway script prints the pairs; the reading is by hand, no model call
  - write `eval/gold/audit_2026-10-<day>.md` for the owner: per round, the pairs whose
    label disagrees with the rule, each with its two sentences in Russian, its label, the
    label the rule gives and one line why; the doubtful ones apart; the counts per round
    and per change (`n`→`s`, `s`→`n`, `y`→`s`, `s`→`y`, and others); the five `same` labels
    of ADR-198 among them
  - change no label: the owner decides each, and an accepted change is a new appended
    line, as the corrections of ADR-205 and ADR-206 were
  **Done when:** the file is committed and the owner has it. This item waits for the
  owner's reading.
  Status 2026-10-19: `eval/gold/audit_2026-10-19.md` written; 30 pairs disagree with the
  rule and 20 are doubtful, of 520. The owner accepted every change; 44 are appended to
  `pairs.jsonl`. Six wait for one answer: the guide pairs 1.74, 3.1, 3.3, 4.38, 4.39 and
  4.57 were proposed in two directions, `n` for 1.74 and `s` for the five.

- [ ] **[phase 5]** The story question, the story study and the monthly check, built
  switched off (ADR-194, ADR-195, ADR-197, ADR-205, ADR-206, ADR-209, ADR-212 to ADR-215). Step 5
  of "The order of the work" in `stories-and-events.md`.
  - run the skill `llm-evaluation` before building `cluster study --stories` (ADR-176)
  - starts after the owner has read the audit above and any corrected lines are appended
  - `clusterer.py`: the story prompt of "The story prompt", word for word, as a new
    constant in its chat form and its decision form; the question of ADR-181 stays as it
    is. The input of three blocks: sentence, names and publication time, no quote; the
    second block left out for a story of one event
  - step 4 of "What a new item goes through": asked only when `story_stage` is set; each
    story of the search whose closest item is at `story_floor` or more, in the order of
    that similarity; the first "yes" makes the item the seed of a new event in that story;
    calls of kind `story`; a missing answer stops the run at the item, as every question
    does; asking ahead follows "Asking in parallel"
  - the monthly check of "Stories over time" and "The question of the monthly check":
    after each whole calendar month by post time, every story that started in it against
    older closed and older open stories; candidates by item against item at `story_floor`
    or more, at most `search_width` of them, closest first; the question is the story
    question, with the new story's item closest to the older story, and the older story
    shown only by items published before that item; the first "yes" moves the new story's
    events into the older story, which takes the later last post time and reopens only
    within `story_close_days`; `rechecked` set; calls of kind `merge`; `cluster recheck
    --month`
  - `STORY_GUIDE` of `cluster label` states the rule of ADR-215 in the words of "The rule,
    in general words": the subject decides, the series rule in place of the attack
    exception and its days, the two sentences only; its examples name no real entity
  - `configs/clustering.yaml`: `story_stage`, `story_floor` and `merge_stage` stay null.
    The refusal of a set `story_stage` goes; a set `merge_stage` is refused with one line
    unless it equals `story_stage`; a set `story_stage` with `story_floor` null is refused
    with one line
  - `cluster study --stories` as "The story study" says, with every rate per band and per
    round and its 95% interval, found rates also without the Yandex list, and the count of
    listed pairs no longer `story` (ADR-207, ADR-208); the candidates and their stages in
    `configs/models.yaml`, one stage per candidate for the story question
  - the dry run prices the story and merge questions from the measured cost per call when
    the stages are set
  - tests: the story and monthly-check bullets of "Testing", with vectors made by hand and
    fake providers; the prompt holds no Cyrillic letter and no real name (none of GPT,
    iPhone, Apple, Kanye, Sift, Minecraft, Anthropic, OpenAI, Yandex); the older story shown in
    time order; at most 5 candidates; a pair asked before costs nothing
  - no model is called: the study's paid run belongs to step 6
  **Done when:** the four checks of `CLAUDE.md` pass, `cluster add` and `cluster build` on
  `canon_v7` with the story stage null give the same events and stories as before (a
  dry run is enough), and `CHANGELOG.md` has the entry with the test count.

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

- [phase 5] [design] A level of ongoing situations above stories, nested like a matryoshka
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
