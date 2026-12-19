# Changelog

## 2026-12-19 — The README opens with a Status section

No model was called and no code changed.

- `README.md` gains `## Status` before `## Reading order`: what works today and what is
  next, with numbers from `PLAN.md`, `TODO.md` and the story study of 2026-10-23.
- 1,310 tests.

## 2026-10-23 — Step 6a: the paid story study with three judges

ADR-223 to ADR-225. The run cost $0.0389 billed, under the ceiling of $2.00.

- `STORY_CANDIDATES` holds `story_judge_jev114` (`typesafe/jev-1.14`),
  `story_judge_deepseek41_1017` (`deepseek/deepseek-v4.1-flash-1017`) and
  `story_judge_qwen38`. Five stages left the study and `configs/models.yaml`: Jev 1.13,
  DeepSeek of 2026-09-10, Qwen3.7 Flash, Qwen3.8 Flash with thinking and Gemini 3.8 Flash.
  Gemini left on the owner's instruction during the run. New price rows for the two new
  models. No other stage changed its model.
- `cluster study --schema canon_v7 --stories --arbiters` ran with three judges: 339 pairs
  each, 0 failed. Output and where each number stands:
  `eval/clusters/canon_v7_story_study_2026-10-23.md`. The answering versions:
  `jev-1.14-20261014`, the `-1017` DeepSeek snapshot, and `qwen3.8-flash` with no date.
- `story_stage`, `story_floor` and `merge_stage` stay null; step 6b waits on the owner.
- Tests: 2 changed to the new stage names. 1,310 tests.

## 2026-10-20 — One document lists the commands the owner runs

ADR-221. No model was called and no code changed.

- `docs/epics/commands.md`: all 15 commands of `cli.py` and the three checks
  (`alembic upgrade head`, the key check, the four checks), per group. Each entry says
  what it does, when to run it, one example line, whether it calls a model, and its epic.
- `README.md` links to the file. `CLAUDE.md` gains the rule: a task that adds or changes
  a command updates it.
- 1,310 tests.

## 2026-10-20 — Every command replaces a character its output cannot show

ADR-220. No model was called.

- `main` in `cli.py` sets `errors="replace"` on standard output once, before any command
  runs, when it is a `TextIOWrapper`. A background run whose output goes to a cp1252 file
  prints `?` for a Cyrillic letter instead of ending on it. The same lines left
  `cmd_cluster_label`.
- Tests: 1 new in `tests/test_clusterer.py`; it fails on the old code with the
  `UnicodeEncodeError`. 1,310 tests.

## 2026-10-20 — The dry runs price only what they would pay for

ADR-217. No model was called.

- `canon run --dry-run` looks up each post's first prompt in the cache. A post with an
  answer on disk costs nothing; the line now reads "N post(s): C cached, K would be
  called, estimated $X". Before, it priced every post with text and read no cache.
- `cluster build --dry-run`: a stage with no paid `llm_calls` row and $0 a call from the
  price table prints "not priced" and the reason in place of `$0.0000`. The line of the
  estimated cost names such stages ("without ..."). The second model when the share is
  not known counts among them.
- The run itself, `--max-usd` and the schema are not changed.
- Tests: 3 new in `tests/test_canon.py` and `tests/test_stories.py`. 1,309 tests.

## 2026-10-19 — The story question, the monthly check and the story study, built switched off

Step 5 of `docs/epics/stories-and-events.md`; ADR-194, ADR-195, ADR-197, ADR-205,
ADR-206, ADR-209, ADR-212 to ADR-215. Section "How step 5 was built". No model was called.

- `clusterer.py`: the story prompt in its chat and decision forms, word for word; its
  input of three blocks, with no quote. Step 4 asks each story of the search at
  `story_floor` or more, closest first, and the first "yes" opens a new event in that
  story; calls of kind `story`, asked ahead after the event questions. The monthly check
  runs at each month boundary, asks the story question against at most 5 older stories,
  closed or open, shows the older story only by earlier items, merges on the first "yes"
  and reopens within `story_close_days`; calls of kind `merge`. `cluster recheck --month`
  runs it by hand. `STORY_GUIDE` states the rule of ADR-215 with no real name.
- Settings: `story_stage`, `story_floor` and `merge_stage` stay null. A set story stage
  needs its floor; a set merge stage must equal it.
- `cluster study --stories`: the labels of rounds 3 and 4 per round, the Yandex list, and
  per floor the `s` labels lost and the story questions of a replay; with `--arbiters`, the
  six candidates `story_judge_*` (new in `configs/models.yaml`) per round and band, with
  95% intervals, found rates also without the list, cost and time a month at full scale.
- The dry run prices the story and merge questions when the stages are set.
- `canon_v7`, dry replay with the stages null: the same 2,391 events and 2,391 stories as
  the stored build, item for item. Story study without models: at a floor of 0.40 up to
  2.73 story questions an item, at 0.60 up to 0.33; the floors lose 0 to 16 of the 50 `s`
  labels of round 4.
- Tests: 27 new in `tests/test_story_question.py`; the refusals and the guide tests
  changed. 1,306 tests.

## 2026-10-19 — The labels audited against ADR-215: 45 corrected lines

ADR-216. No model was called and no code changed.

- `eval/gold/audit_2026-10-19.md`: all 520 labelled pairs read by hand, two sentences
  each; 30 disagreed with the rule, 20 were doubtful. The five `same` labels of ADR-198
  were among the disagreements.
- `eval/gold/pairs.jsonl`: 45 new lines with the round of their pair, the owner's answer
  to each: 12 in round 1, 9 in round 2, 2 in round 3, 22 in round 4. The six guide pairs
  take one reading, `different`, so only one of them changed.
- Last answers per round, `same` / `story` / `different`: round 1 80 / 21 / 7, round 2
  59 / 11 / 3, round 3 0 / 4 / 135, round 4 7 / 50 / 143. No `unsure` is left.
- 1,278 tests.

## 2026-10-18 — The reading of round 4: three corrections, the guide, the Yandex list

ADR-205 to ADR-208. Section "The reading of round 4" of `docs/epics/second-snapshot.md`.
No model was called. This closes round 4 of labels.

- `eval/gold/pairs.jsonl`: the 201 owner lines of round 4 (200 pairs, one step back) and
  three corrected lines, `round: 4`, `label: story`: `yandex/5900` 1 against `kod_ru/28046`
  0 and `technomotel/24133` 0 against `remedia/23698` 0 (were `different`, ADR-205);
  `remedia/23379` 0 against `provod/23534` 1 (was `same`, ADR-206).
- `clusterer.py`: `STORY_GUIDE` holds the exception on a chain of attacks, the Yandex
  example and "Judge the two sentences only", word for word as in the epic. `cluster
  sample` writes `a_others` and `b_others`, the sentences of the other items of each side's
  post in item order, from the items with a vector; `cluster label` shows them under their
  side as `not compared`, and nothing more for a line without them.
- `eval/gold/story_yandex_attacks.jsonl`: 24 pairs, as expected (`story_list`, the words
  `Яндекс|дата-центр|Рунет`).
- Tests: 5 new in `tests/test_clusterer.py`, and the round 4 sampler test checks the new
  fields. 1,278 tests.
- Round 4 after the corrections, last answer per pair, with 95% intervals (`wilson`):

  | Band | `y` | `s` | `n` | `u` |
  |---|---|---|---|---|
  | 0.40 (10) | 0 (0–28%) | 1 (2–40%) | 9 (60–98%) | 0 (0–28%) |
  | 0.45 (10) | 0 (0–28%) | 0 (0–28%) | 10 (72–100%) | 0 (0–28%) |
  | 0.50 (45) | 0 (0–8%) | 5 (5–24%) | 40 (77–95%) | 0 (0–8%) |
  | 0.55 (45) | 1 (0–12%) | 5 (5–24%) | 39 (74–94%) | 0 (0–8%) |
  | 0.60 (45) | 1 (0–12%) | 9 (11–34%) | 35 (64–88%) | 0 (0–8%) |
  | 0.65 (45) | 9 (11–34%) | 17 (25–52%) | 17 (25–52%) | 2 (1–15%) |

  37 `s`, of which 24 in the Yandex list; 11 `y`, 150 `n`, 2 `u`.

## 2026-10-18 — `cluster label` counts and steps back inside one open round

ADR-204. Section "The command `cluster label`" of `docs/epics/clustering.md`.

- `clusterer.py`: `label_pairs` reads only the open rounds, earliest first, and the next
  open round follows in the same session. The first line of a pair is
  `round N · pair K of M`, with K the place among all pairs of round N and M their count.
  `b` steps back inside the round only, also onto an answer of an earlier session; on the
  first pair of a round it shows "this is the first pair". The guide starts "This round
  asks about stories."
- `cli.py`: the end line is one per open round, `round N: X of M pairs have a label, L
  left`; with no open round, one line says every round is labelled, and nothing is asked.
- Tests: 4 new in `tests/test_clusterer.py`, and the old test of two rounds mixed in one
  count is gone; the label tests read the new first line. 1,273 tests.
- On a copy of the real gold file the first pair is `round 4 · pair 1 of 200`, no pair of
  rounds 1 to 3 is shown, and the end line is `round 4: 0 of 200 pairs have a label, 200
  left`. `eval/gold/` is not changed.

## 2026-10-18 — Round 4 of labels: the sampler, the labeller, and the sample

ADR-202, ADR-203. Section 4 of "What is built and run" of `docs/epics/second-snapshot.md`.
It waits for the owner's labels now.

- `clusterer.py`: `cluster sample --round 4` draws pairs of two channels from 0.40 up to
  0.70 (0.70 out), inside `max_gap_days`, with no label of any round, whose two items are
  in two different events of the schema. Six bands, 10, 10, 45, 45, 45 and 45 pairs, each
  in the sha256 order of round 4; a short band gives what it has and the output says
  "short of". The file is `eval/gold/pairs_round4.sample.jsonl`, never overwritten.
- `cluster label` shows the guide of round 3 once before the first pair of round 4, with
  the keys of a story; each answer is a line with `round: 4`. The gold reader counts rounds
  3 and 4 as story rounds; the event study reads rounds 1 and 2 only.
- Tests: 5 new in `tests/test_clusterer.py`, the sampler and labeller bullets of "Testing"
  and the gold reader; the parser test now takes `--round 4` and refuses 5. 1,270 tests.
- `cluster sample --round 4 --schema canon_v7`: 200 pairs, no band short. Pairs per band,
  taken of those that exist: 0.40 10 of 47,094; 0.45 10 of 18,211; 0.50 45 of 7,237; 0.55
  45 of 3,091; 0.60 45 of 1,328; 0.65 45 of 687. Checked with a throwaway script: no pair
  has a label in `eval/gold/pairs.jsonl`, none is of one channel, none is inside one event.

## 2026-10-18 — The second snapshot and the schema `canon_v7`

ADR-201, ADR-203. Sections 1 to 3 of "What is built and run" of
`docs/epics/second-snapshot.md`. 1,265 tests: one new in `tests/test_corpus.py`, two
snapshots loaded into one schema, each post once, a second load of either and a second
`facets seed` changing no row.

- `corpus capture --from 2026-09-28 --to 2026-10-16`: 14 channels, 204 pages, 204 requests,
  2,514 posts, 25.3 MB raw, 17 minutes, no resume needed. Every channel stopped at
  `window_edge`. `corpus verify 2026-09-28_2026-10-16` passes; `finished_at` is set.
  `posts.jsonl` and `manifest.json` are committed, `raw/` is not.
- The key check printed `8c8`. Both loads into `canon_v7`: 1,839 and 2,514 posts, all new;
  `facets seed`: 11 and 5 values.
- `canon run --dry-run` priced all 4,340 posts with text at $0.4268: it reads no cache.
  The rule of step 3 was checked another way, by a throwaway script that looks up the
  cache key of each post's first prompt: all 1,836 posts of the first window are in the
  cache, and 2,391 of the 2,504 of the second are not. `canon run --max-usd 0.50`: 4,353
  posts, 2,596 calls, 2,138 cached, 3,719 items, 99.8% of quotes verified; $0.1883 billed,
  22 minutes.
- The item check: all 1,566 items of `canon_v6`, by `content_sha256`, are in `canon_v7`.
- `embed run`: 3,719 vectors, 14 minutes on the CPU. All 359 lines of
  `eval/gold/pairs.jsonl` find both items with a vector: 0 labels left out.
- `cluster build`: the dry run estimated $0.0710, pricing the second model at $0.0000 from
  the price table. Under `--max-usd 0.14` the build stopped after 2,016 items, $0.1430
  billed. A second dry run, which priced from those calls, estimated $0.5206; the build
  under `--max-usd 1.04` settled all 3,719 items in 2,391 events: 19 bridge merges, 16
  joins stopped by the guard; 2,100 calls for $0.3941 billed, 1 h 52 min, of which the
  second model 1 h 39 min. Both with `PYTHONUTF8=1`.
- Cost of `canon_v7` from `llm_calls`: $0.7254 in all, $0.1883 for `canon run` and $0.5371
  for the two builds. The design guessed about $0.45.
- `eval/clusters/canon_v7_2026-10-18.md`, written by a throwaway script that is not
  committed. Part 1: the printed report of the second build, and the cost per stage summed
  from `llm_calls` of `canon_v7` since the start of `canon run`. Part 2: each event of
  `canon_v6` against the events of `canon_v7`, first-window items only, matched by
  `content_sha256`: all 1,027 are the same, none split or joined. Part 3: the 20 largest of
  the 29 events that hold items of both windows, ordered by items and then by their first
  item.
- `TODO.md`, `## Discovered`: the two dry runs miss the real cost (phase 5).

## 2026-10-17 — The owner's labels of round 3

Step 3 of "The order of the work" of `docs/epics/stories-and-events.md` is closed. No code
changed; 1,264 tests, as in the entry below.

- `eval/gold/pairs.jsonl`: 139 lines with `round: 3`, one per pair of
  `eval/gold/pairs_round3.sample.jsonl`. The lines of rounds 1 and 2 are unchanged.
- 4 of the 139 are `s`, the same story and another event, and none is `y`. Of the 100 fresh
  pairs, 2 are `s` (at 0.42 and 0.55). Of the 39 `different` pairs shown again, 2 are `s`:
  iPhone 18 on sale in Russia against its missing functions there (0.60 and 0.55).
- `TODO.md`, `## Discovered`: what 4 `s` labels can measure in the story study (phase 5).

## 2026-10-17 — The owner's reading of the bridge replay

Step 2a of "The order of the work" of `docs/epics/stories-and-events.md` is closed. No
code changed; 1,264 tests, as in the entry below.

- Part 7 of `eval/clusters/canon_v6_bridge_2026-10-17.md`: 8 of the 9 merges are right.
  Merge 4 keeps one wrong item from before the bridge: an item that holds two news had
  joined a release date to the critics of Resident Evil in the trial. No merge is a new
  error. Google stays split; Baltika stays two events, as the owner kept ADR-198. The
  one-post rule and the chain guard kept two events of one story apart, rightly, for
  OpenAI's agents and Meta's glasses. Read with throwaway scripts over the stored events,
  the posts and the vectors; no model was called.
- `TODO.md`, `## Discovered`: two entries for the owner's brainstorming, tuning the event
  stage against these cases (phase 5), and the users of the bot as one more check of
  unclear events (phase 8).

## 2026-10-17 — The bridge merge, and its replay of `canon_v6`

ADR-199, ADR-200. Step 2a of "The order of the work" of `docs/epics/stories-and-events.md`.
It waits for the owner's reading of the file now.

- `clusterer.py`: after an item joins an event by a forward, a free join or the arbiter, the
  other candidate events of its search are bridged by the five steps of "The rule": seeds
  at most `bridge_hours` apart, a closest item at `t_low` or more, the one-post rule, the
  event question with the same pair and cache key, highest similarity first, and the guard
  on the two seeds under `t_low`. The later event, by seed post time and then id, moves
  into the earlier one with its story; the centroid is computed again; the later rows are
  deleted. The questions are asked before the join is written, so no answer stops the run
  at the item and leaves no row of it. What the design left to the build is in the epic,
  "How the bridge merge was built".
- `configs/clustering.yaml`: `bridge_hours: 24`, read at load; a file without it fails.
- The report: the line `bridges:` (questions, events merged, stopped by the guard), and
  `bridge` among the calls by kind. The dry run counts the bridge questions after the
  joins it finds, and its note says so.
- Tests: 20 new in `tests/test_stories.py` (the bridge bullet of "Testing", asking ahead,
  a second replay, the dry run) and the config tests. Three older tests of the steps had
  their two events start 1 hour apart, so the new rule bridged them; their seeds are now 30
  hours apart, and each still tests its own rule. 1,264 tests pass.
- The key check printed `8c8`. `cluster build --schema canon_v6 --dry-run` estimated
  $0.0004, with 926 first answers in the cache and 2 to ask. The replay ran with
  `--max-usd 0.0006`, with `PYTHONUTF8=1`: 1,566 items settled in 1,027 events, 58 bridge
  questions, 9 events merged, 0 stopped by the guard; 3 calls for $0.0004 (billed
  $0.0004), 1,165 answers from the cache; 4 min 36 s. Exit code 0.
- `eval/clusters/canon_v6_bridge_2026-10-17.md`, written by a throwaway script that is not
  committed. Part 1 is the printed report. Part 2 lists each merge with both events as
  they were at that moment: the script replays the cache once more as a dry run, which
  asks no model and writes nothing, and records each merge; the stored replay has the same
  9 merges, counted as events with two or more seeds. Part 3 takes each split cluster of
  part 3 of the trial file, finds its items by channel and sentence, and calls it repaired
  when they are all in one event now. Part 4 counts the labelled pairs this replay gets
  wrong by the rule of part 5 of the trial file, and compares them by sentences with the
  lists of that part. Part 5 sums `llm_calls` of `canon_v6` from the start of the run.
  Part 6 reads the three merges part 8 of the trial expected and this replay did not make,
  with a dry run that prints the bridge candidates of chosen items, and the cache.
- Result: 9 merges, each one of the 12 of part 8; 4 of the 6 splits of the trial repaired
  (Baltika and Google stay split); wrong on 21 labelled pairs against 23 in the trial (2
  `same` pairs repaired, none made wrong). Not made: Google (its partner is at 0.598, under
  `t_low`), OpenAI's agents on US government sites (two items of one post), Meta's two
  glasses (the chain guard kept the item out of the Ray-Ban event, and no later item took
  both events).

## 2026-10-15 — The event trial on `canon_v6`, and the sample of round 3

ADR-193, ADR-194, ADR-197. Steps 2 and 3 of "The order of the work" of
`docs/epics/stories-and-events.md`. Both wait for the owner now: the file, and the labels.

- `canon_v6`: the clusters of ADR-191 were saved first (entry below). The permission
  guard refused the delete to Claude, so the owner ran the two deletes and the DDL of the
  epic, "The data", by hand, in one statement: 1,566 `cluster_news` rows and 1,052 clusters
  deleted, `stories`, the three columns, the two indexes and `cluster_failures` added.
- The key check printed `8c8`. `cluster build --schema canon_v6 --dry-run` estimated
  $0.0008 from the price table, with 881 first answers in the cache and 28 to ask. The
  price table has no thinking tokens, so the estimate was taken again from the mean paid
  cost of the same two models in `llm_calls` of the trial build (Jev $0.000039, Qwen3.8
  thinking $0.00038 a call): about $0.004. The replay ran with `--max-usd 0.006`.
- The replay, with `PYTHONUTF8=1`: 1,566 items settled in 1,036 events, 31 calls for
  $0.0027 (billed $0.0027), 1,122 answers from the cache, 262 asked ahead and not needed,
  5 min 50 s. Exit code 0.
- `eval/clusters/canon_v6_events_2026-10-15.md`, written by a throwaway script that is not
  committed. Part 1 is the printed report. Part 2 compares the item sets: a cluster of
  ADR-191 is kept when one event holds exactly its items, split when its items are in two
  or more events, and an event joins when it holds items of two or more clusters. Part 3
  lists each split cluster with the channels of each part, counted as the ranker counts
  them: channels of posts that are not forwards, one owner group once. Part 4 lists each
  joining event. Part 5 takes the last label of rounds 1 and 2 of each pair, leaves out
  `unsure`, and counts a pair wrong when it is labelled `same` and in two events, or
  `story` or `different` and in one event, for the replay and for the clusters of
  ADR-191. Part 6 is the calls, the cost and the time.
- Result: 1,005 clusters kept, 6 split, 21 joining events; wrong on the labels: the replay
  23 (`same` 11, `story` 12), the build of 2026-10-14 20 (`same` 10, `story` 10).
- `cluster sample --schema canon_v6 --round 3`: `story_band` 100 of 22,554, and
  `different_again` 39 of 39; 139 pairs in `eval/gold/pairs_round3.sample.jsonl`.

The tests did not change: 1,243 pass, and 2 are deselected.

## 2026-10-15 — Round 3 of labels: the sample and the guide of a story (not drawn yet)

ADR-194. Step 3 of "The order of the work" of `docs/epics/stories-and-events.md`, code only.

- `cluster sample --round 3` (`sample_round3`): the stratum `story_band`, up to 100 pairs
  of two channels from 0.40 up to 0.70 with no label of any round, in the sha256 order of
  `round3`; and the stratum `different_again`, every pair whose last label of rounds 1
  and 2 is `different`. File `eval/gold/pairs_round3.sample.jsonl`, never overwritten.
- `cluster label`: a pair is open per round, so a pair of an earlier round shown again in
  round 3 gets a new line with `round: 3`, and its earlier line stays. Round 3 shows its
  own keys, and the rule of a story with the owner's five examples once, before its first
  pair. `last_answers` reads rounds 1 and 2 for the event study, and round 3 with
  `story=True`.
- Tests: the sample over stored pairs, the guide for round 3 only, the second line of a
  pair of an earlier round; the parser takes `--round 3`.
- Not drawn: `canon_v6` has no tables of `0014` yet, so the sample command refuses it
  (ADR-148). See `TODO.md`.
- `eval/clusters/canon_v6_adr191.jsonl`: the clusters of ADR-191, saved for the event trial
  of step 2 before a replay deletes them. One line per item: its content hash, its cluster
  number, its `join_reason` and its similarity. Read from `canon_v6`; nothing was changed
  there.

1,243 tests pass, and 2 are deselected.

## 2026-10-15 — Clusters grow: `cluster add`, and `cluster build` as a replay

ADR-192, ADR-193, ADR-195, ADR-197. Step 1 of "The order of the work" of
`docs/epics/stories-and-events.md`. No model was called and nothing ran on `canon_v6`.

- Migration `0014`: the table `stories`; `clusters.story_id`, `clusters.centroid
  vector(1024)` and `clusters.open`, an index on `story_id`, and the HNSW index on
  `centroid` with `WHERE open`; the table `cluster_failures`. The upgrade raises with one
  line when `clusters` has a row, as `0013` does; the downgrade drops all of it.
  `db/models.py` follows. `public` is at `0014`; `uv run alembic check` exits 0.
- `pipeline/clusterer.py`: `ClusterRun` settles items one by one in the order of post time,
  then content hash: a forward, the search of the nearest open events until they cover
  `search_width` stories plus the events reached by a link, free joins first, then the
  arbiter closest first with the chain guard, else a new event in a new story. The story
  question is off while `story_stage` is empty; `story_stage` or `merge_stage` set is
  refused. An item with no answer stops the run and the next run starts there; after
  `failed_runs_limit` failed runs it becomes its own story with a mark. The ceiling stops a
  run and counts as no failure. Stories close by post time. Asking ahead takes 32 items at
  a time. A late item more than `late_hours` older turns `cluster add` into a replay.
- The pairwise build is gone: `ClusterBuild`, `join_pairs`, `cluster_rows` and its report,
  and the value flags of `cluster build`. `find_pairs`, `cosine_matrix`, `Space` and
  `plan_pairs` stay for `cluster sample` and `cluster study`. `resolve_values` reads the
  file only.
- `cli.py`: `cluster add` and `cluster build` with `--schema`, `--max-usd` and
  `--dry-run`, and `cluster recheck --month`, which refuses with one line. A scratch schema
  with posts and no table `stories` is refused with one line that points to the DDL, now
  in the epic, "The data".
- `configs/clustering.yaml`: the seven keys of "Settings". `TODO.md` said six; the design
  lists seven, with `failed_runs_limit`.
- How the build filled what the design left open is in the epic, "How step 1 was built".

Tests: `tests/test_stories.py` is new, with 60 tests over vectors made by hand and fake
arbiters: each step, the order, asking ahead, no answer, the ceiling, late items, closing,
a live run against a replay, the search, the partial index, the dry run, the commands.
`tests/test_schema.py` has two tests of `0014`, and `test_migrations_match_models` passes
against it. 106 tests of the pairwise build were removed; the config tests cover the seven
keys. The study test that compared a `t_low` line with a dry run of the old build now
compares it with `plan_pairs`. In the tests index scans are off: the HNSW index missed an
event in one full run of three over vectors at exactly 0 to each other (`## Discovered`).

1,240 tests pass, and 2 are deselected.

## 2026-10-14 — The owner's values are the settings, and `canon_v6` is built from them

ADR-172, ADR-186, ADR-191. The owner decided on the file of the two-model trial build:
`t_high` 0.85 and `t_low` 0.60, yes to the clusters, and 8 calls in flight as before. The
values, the models and the zone are those of the trial build, so no new trial build was
needed.

- `configs/clustering.yaml`: `t_high: 0.85`, `t_low: 0.60`, `measured_on:
  Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`, `arbiter_stage: dedup_arbiter`, `middle_stage:
  dedup_arbiter_middle`, the zone 0.2 to 0.8. `arbiter_cut` stays `null`.
- `configs/models.yaml`: `dedup_arbiter` has the settings of `arbiter_probe_jev113`, and the
  new stage `dedup_arbiter_middle` those of `arbiter_probe_qwen38_thinking`, key for key. A
  check showed both give the cache key of their probe stage. The probe and story stages
  stay. The comment on the placeholder model now names only `editor` and
  `channel_profiler`.
- Tests: the tests of one chat arbiter used `dedup_arbiter`, which is now Jev, so they use
  `arbiter_probe_deepseek41`. Its price row makes a call $0.000224 instead of $0.000266, so
  one line of the printed report changed from $0.0011 to $0.0009. The tests of the command
  take their settings from the test instead of the committed file, as one chat model
  cannot run with the file's middle stage (ADR-190). New: a test pins the two stages to
  the probe stages, and a test runs the command with the committed settings and no flag.

**The build**, `cluster build --schema canon_v6` with no flag, twice, with
`$env:PYTHONUTF8 = '1'`; the key check printed `8c8`. Both runs gave this report, except
for the time (20.5s and 19.8s), and exit code 0:

```
items: 1566 with a vector; pairs within 10 days: 2020 at 0.60 or more
merges: 9 forward, 334 vector, 558 of 1567 by the arbiter (zone 0.20 to 0.80; second model: 478 in the middle, 0 after a failed first call), 108 of 118 by a link
no answer: 0 failed, 0 not asked at the first model; 0 failed, 0 not asked at the second
joins stopped: 1 for one post, 79 for a "no", 3 for the weakest pair, 0 for no answer
clusters: 1052, 276 with 2 or more items, largest 9, 267 with 2 or more channels
model calls: 0 for $0.0000, 2185 from the cache
  dedup_arbiter: 0 for $0.0000, 1707 from the cache
  dedup_arbiter_middle: 0 for $0.0000, 478 from the cache
billed $0.0000
time: 20.5s; asking the first model 10.8s, the second 3.2s
```

A throwaway script read `canon_v6.cluster_news` after each build: 1,566 rows, one per item,
in 1,052 clusters. The clusters of the two builds, as sets of items with their
`join_reason` and similarity, are the same. The cluster numbers differ, as at every build.

1,277 tests pass (1 new), and 2 are deselected.

## 2026-10-14 — The trial build in the two-model mode, and its file

ADR-172, ADR-186 to ADR-190, `two-model-arbiter.md`, "After it is built" and "The owner's
file". No code changed. `configs/clustering.yaml` values and `dedup_arbiter` are not
changed. **The owner has not decided yet.**

1. The dry run with `--t-high 0.85 --t-low 0.60 --arbiter-stage arbiter_probe_jev113
   --middle-stage arbiter_probe_qwen38_thinking --middle-low 0.2 --middle-high 0.8`:
   1,685 pairs, estimated at $0.1922. Jev $0.0668, at the mean of 440 paid calls.
   Qwen3.8 thinking $0.1255, for a middle share of 19.6%, from the 92 pairs of the build
   from 0.60 to 0.85 with a cached Jev answer. It is under $6.
2. The build with the same flags and `--max-usd 0.29`, the estimate plus one half, and
   `$env:PYTHONUTF8 = '1'`. The key check printed `8c8`. One run, exit code 0:

```
items: 1566 with a vector; pairs within 10 days: 2020 at 0.60 or more
merges: 9 forward, 334 vector, 558 of 1567 by the arbiter (zone 0.20 to 0.80; second model: 478 in the middle, 0 after a failed first call), 108 of 118 by a link
no answer: 0 failed, 0 not asked at the first model; 0 failed, 0 not asked at the second
joins stopped: 1 for one post, 79 for a "no", 3 for the weakest pair, 0 for no answer
clusters: 1052, 276 with 2 or more items, largest 9, 267 with 2 or more channels
model calls: 1610 for $0.0633, 575 from the cache
  arbiter_probe_jev113: 1609 for $0.0630, 98 from the cache
  arbiter_probe_qwen38_thinking: 1 for $0.0002, 477 from the cache
billed $0.0633
time: 1m 41s; asking the first model 1m 18s, the second 16.0s
```

**Cost per stage**, from `canon_v6.llm_calls`, the rows from 2026-10-14 22:42 UTC on:
`arbiter_probe_jev113` 1,609 paid calls and 98 from the cache, $0.0630 by the price table
and as billed; `arbiter_probe_qwen38_thinking` 1 paid call and 477 from the cache, $0.0002.
No call failed. The build asked 1,707 pairs: the 1,685 of the table and 22 weakest pairs.

**Time per step.** Jev: 1m 18s for 1,707 answers, 1,609 of them paid. Qwen3.8: 16 seconds,
**which does not measure the thinking model**: 477 of its 478 answers came from the cache,
as the trial build of the entry below asked it about every pair. That build measured about
10 calls a minute with 8 in flight.

**The middle is larger than estimated.** 478 of the 1,707 pairs Jev answered are in the
middle: 28%, against 18% of the labelled pairs and the 19.6% of the dry run. At the billed
costs of the study ($0.000040 a Jev call, $0.000381 a Qwen3.8 thinking call), that is about
$147 per million pairs, against the $114 of the design. At 10 calls a minute, a million
pairs with this share need about 470 hours of the thinking model.

Against the build of the entry below (Qwen3.8 thinking alone): 1,052 clusters instead of
1,054; 79 joins stopped by a "no" instead of 81; "yes" to 558 of 1,567 pairs (556) and to
108 of 118 link pairs (107). The labelled pairs give the same counts: 10 of 143 `same` in
two clusters, 10 of 38 `story` and 0 of 39 `different` in one cluster.

### The file

`eval/clusters/canon_v6_2026-10-14.md`, 1,537 lines. The date of the new file is the date
of the old one, so it replaces it under the same name, and git keeps the old content. A
throwaway script wrote it, adapted from the script of the entry below; it is not in the
repository. It read `canon_v6`, the gold file and the cache, called no model and wrote no
table.

The script made the build again from the functions of `clusterer.py`, through both models
over the cache: `arbiter_request` and `read_probability` for Jev, `Middle.answer` for the
zone, `read_arbiter` for Qwen3.8, then `join_pairs`, `merged_pairs` and `cluster_rows`.
All 1,707 Jev answers and all 478 Qwen3.8 answers came from the cache. **It checked its
rows against the rows the build wrote**: the same 1,052 clusters, and for each of the 1,566
items the same cluster, the same `join_reason` and the same similarity.

Parts 1 to 9 are computed as in the entry below. New:

- The head names both models and the zone, and has a table of the calls per stage.
- Every answer of the arbiter in parts 3 to 7 names the model whose answer counted:
  `"yes", by Jev at 0.93`; `"no", by Qwen3.8 in the middle (Jev 0.41)`; or `by Qwen3.8
  after a failed Jev call`. Part 4 adds this line under each cluster of two the arbiter
  joined. Part 5 counts the "no" answers by model: 763 by Jev, 256 by Qwen3.8. Part 6
  gives the answer of the pair that would have joined, and of the pair after "because".
- Part 3: 26 clusters, 21 with a pair under 0.60, 5 with a "no". Part 4: 83 clusters of two
  joined by the arbiter, 15 by the vector under 0.90. Part 5: 1,019 "no" answers of 1,685.
  Part 6: 83 stopped joins.
- **What you decide**: `t_high` and `t_low`; yes or no to these clusters, which holds for
  Jev, Qwen3.8 thinking, the zone 0.2 to 0.8 and the two values only; and how many calls
  run in flight, with the times above.

1,276 tests pass, as before, and 2 are deselected.

## 2026-10-14 — The two-model arbiter is built

ADR-186 to ADR-190, `two-model-arbiter.md`, from "How a pair gets its answer" to
"Testing". No model was called. The joining rules, ADR-173 and the study do not change.

- **`cluster build` can ask two models.** With a middle stage, the arbiter stage must be a
  decision model. Its probability at the high number or over it is a "yes", at the low
  number or under it a "no". In between, and after a failed first call, the middle stage
  answers. A failed or cut-off second answer is no answer. All first calls come first,
  then the second calls, in the same order. A weakest pair asks the first model, then the
  second; the ceiling is checked before each call.
- **Settings.** `configs/clustering.yaml` has `middle_stage: null`, `middle_low: 0.2`,
  `middle_high: 0.8`, and `arbiter_cut: null` instead of 0.5. The zone is checked at every
  load. `cluster build` has `--middle-stage`, `--middle-low` and `--middle-high`. Refused
  at the start with one line: a chat arbiter or a decision middle stage; a cut from the
  flag or the file with a middle stage; one decision model with no cut anywhere; a zone
  flag with no middle stage; a zone outside `0 < low < high < 1`.
- **The report.** The line of merges names the zone and the pairs the second model was
  asked about, "in the middle" and "after a failed first call". These two counts hold the
  link pairs and the weakest pairs too. The line of no answers counts by step. In this
  mode "failed at the first model" is always 0, as a failed first call goes to the second
  model. One cost line per stage. A new last line gives the time of the build, and in this
  mode the time of each step. A build with one model also prints its time now.
- **The dry run** prices a first call per pair, plus a second call for the share in the
  middle. The share comes from the cached first answers of the pairs from `t_low` up to
  `t_high`. With none, it comes from the labelled pairs of that range, whose probabilities
  are also read from the cache: this differs only for a labelled pair the build never
  asks, such as a forward pair. With neither, the second model is not priced, and the line
  says so. The line names the source and how many pairs the share rests on.
- `BuildOutcome` keeps each first probability and why the second model answered a pair,
  for the owner's file of the next item.
- The existing tests of ADR-182 now give the cut in the settings or the flag.

**The dry run on `canon_v6`**, with the flags of the trial build: 1,685 pairs to the arbiter.
First model $0.0668 (the mean of 440 paid Jev calls). Middle share 19.6%, from the 92 pairs
of the build from 0.60 to 0.85 with a cached Jev answer. Second model $0.1255 (the mean of
1,824 paid Qwen3.8 thinking calls). Estimate $0.1922.

1,276 tests pass (53 new), and 2 are deselected.

## 2026-10-14 — The trial build with the new proposal, and the file for the owner

ADR-172, ADR-180 to ADR-182, `arbiter-candidates.md`, "After the study". No code changed.
`configs/clustering.yaml` values and `dedup_arbiter` are not changed. **The owner has not
decided yet.**

1. The dry run with `--t-high 0.85 --t-low 0.60 --arbiter-stage
   arbiter_probe_qwen38_thinking --dry-run`: 1,685 pairs to the arbiter, estimated at
   $0.5202, at $0.000309 a call (the 220 paid calls of the study). It is under $6. No
   `--arbiter-cut`: the proposal is a chat model.
2. The build with the same flags, three runs. All three had `$env:PYTHONUTF8 = '1'` and the
   key check printed `8c8`.
   - Run 1 had `--max-usd 0.78`, the estimate plus one half. Its first calls cost about
     $0.00045 each, so the owner asked to raise the limit to $1.00. It was stopped by hand
     after 42 paid calls ($0.0187).
   - Run 2 had `--max-usd 1.00`. Claude Code stopped it after 1,549 paid calls ($0.6019),
     because the computer ran low on memory. It was near its end.
   - Run 3, the same command, read 1,692 answers from the cache and paid 14 calls
     ($0.0142). Exit code 0.

   Neither stopped run wrote a row. The report of run 3:

```
items: 1566 with a vector; pairs within 10 days: 2020 at 0.60 or more
merges: 9 forward, 334 vector, 556 of 1567 by the arbiter, 107 of 118 by a link
no answer: 0 failed, 0 not asked
joins stopped: 1 for one post, 81 for a "no", 3 for the weakest pair, 0 for no answer
clusters: 1054, 276 with 2 or more items, largest 9, 267 with 2 or more channels
model calls: 14 for $0.0142, 1692 from the cache
billed $0.0142
```

**Cost per stage**, from `canon_v6.llm_calls`, the rows of `arbiter_probe_qwen38_thinking`
from 2026-10-14 13:50 UTC on: 1,605 paid calls, $0.6348 by the price table and $0.6348 as
billed. One call failed ("no message content in response" three times); run 3 asked its
pair again. A paid call cost $0.000396 on average, against $0.000309 in the study.

Against the build of 2026-10-11 (Gemini 3.8 Flash): 1,054 clusters instead of 1,036, and 81
joins stopped by a "no" instead of 33. The arbiter said "yes" to 556 of 1,567 pairs
(Gemini: 564) and to 107 of 118 link pairs (Gemini: 112).

### The file

`eval/clusters/canon_v6_2026-10-14.md`, 1,486 lines. The file of 2026-10-11 is deleted in
the same commit. A throwaway script wrote it; the script is not in the repository. It read
`canon_v6`, the gold file and the cache. It called no model and wrote no table: its
provider was the cache around a provider that answers "not in the cache" and sends nothing.

The script made the build again from the functions of `clusterer.py`: `read_corpus`,
`Space.of`, `plan_pairs`, `arbiter_request` and `read_arbiter` over the cache,
`join_pairs`, `merged_pairs` and `cluster_rows`. All 1,706 answers came from the cache.
**It then checked its rows against the rows the build wrote**: the same 1,054 clusters,
and for each of the 1,566 items the same cluster, the same `join_reason` and the same
similarity. A cluster number in the file is the `id` of `clusters`.

How each part was computed. Parts 2 to 8 are computed as on 2026-10-11 (the entry
"The trial build of `canon_v6`" below says how); only the new parts are described here.

1. **One page.** `Study.run()` with `--arbiters`, over the same cache-only provider, with
   `record_calls` of the module replaced by a function that writes nothing. Every answer
   of the seven candidates, of the second pass and of the story question came from the
   cache, so no candidate has a paid call in this run: the billed cost of one call is the
   mean bill of the paid rows of its stage in `llm_calls`, as the study does it (ADR-180).
   For `arbiter_probe_qwen38_thinking` that mean holds the calls of this trial build, so
   it is $0.000381 here and $0.000309 in the report of the study. The file prints the
   report fields of the module as tables and counts nothing itself: the proposals, the
   table for `t_low`, the bands, the totals of the sets, the candidates, the line of
   stability, the table of cuts, the table of the two-model mode and the stop rules. The
   two-model mode's rough cost moves with that mean as well.
3. 25 clusters: 20 with a pair under 0.60, 5 with a "no".
4. 85 clusters of two joined by the arbiter, 20 shown; 15 joined by the vector under 0.90,
   10 shown.
5. The arbiter said "no" to 1,022 of the 1,685 pairs of the table.
6. All 85 stopped joins.
7. Of 143 pairs labelled `same`, 10 are in two clusters. Of 38 labelled `story`, 10 are in
   one cluster. Of 39 labelled `different`, none is.
9. **For phase 6**, new: the story table of the study, from `StudyReport.stories`.

The file ends with **What you decide**: `t_high` and `t_low`; the model of
`dedup_arbiter` and the cut of a decision model; yes or no to these clusters; and whether
the two-model mode gets a design. Each point names the parts that speak to it.

1,223 tests pass, as before, and 2 are deselected.

## 2026-10-14 — The build can take a decision model as its arbiter

ADR-182. The study of the entry below showed a usable decision candidate (Jev 1.13 and
Microsoft-Decision-1 both found at least half of the 49 `same` pairs at 0.5), so this part
is built. 1,223 tests pass (11 new).

- `configs/clustering.yaml` has `arbiter_cut: 0.5`. A value that is not above 0 and under
  1 fails at load.
- `cluster build --arbiter-cut X` replaces it for one run. With a chat arbiter the build
  stops at its start with one line: `--arbiter-cut is read only for a decision model, and
  <stage> calls a chat model`. A flag outside 0 to 1 is refused the same way.
- The cut is read only for a decision stage. With such a stage the line of merges names it:
  `2 of 3 by the arbiter at the cut 0.60`. `clusters` gets no column.
- The joining rules and the rule for a pair with no answer did not change. There is no
  two-model mode.

The cache holds the probability, so a build at another cut asks no model: a test builds
at 0.5, then at 0.8 on the same cache, with 0 calls.

## 2026-10-14 — Decision models can be called, and the study ran with seven candidates

ADR-178 to ADR-181, ADR-183. 1,212 tests pass (45 new).

**The model layer.** A stage of `configs/models.yaml` can say `api: decisions`. Such a
stage posts to `/api/v1/systemone` with `state`, one question `q` of type `noul` and the
provider pin. The probability comes back as the content `{"noul": 0.89}`, so the cache,
`llm_calls`, the dollar ceiling and the billed-cost check needed no change. An answer with
no probability from 0 to 1 fails after one attempt. `LLMRequest` has `repeat`. The cache
key gains `api` only for a decision stage and `repeat` only above 0: a test pins the key of
a chat request as it was before. A decision stage that names `temperature`,
`structured_outputs`, `reasoning` or `max_output_tokens`, and an unknown `api`, raise at
load.

**The settings.** Six new stages: `arbiter_probe_jev113`, `arbiter_probe_msdecision1`,
`arbiter_probe_qwen38`, `arbiter_probe_qwen38_thinking`, `story_probe_jev113` and
`story_probe_msdecision1`. Two price rows: `typesafe/jev-1.13` and
`microsoft/microsoft-decision-1`, both $0.042 in and $0 out. The router's stage
`arbiter_probe_jev` and its price row are gone. Its rows stay in `llm_calls`.

**The study.** `cluster study --arbiters` asks seven candidates in the order of the epic.
Then each measured decision candidate answers once more (`repeat` 1) and answers the story
question. A ceiling cuts from the end. The report now prints the totals of the sets, the
line of stability, the table of cuts, the table of the two-model mode and the story table.
A candidate with no paid call in the run takes its billed cost from `llm_calls`. Jev can be
the proposal; Microsoft-Decision-1 cannot. The stop rules lose "other than Jev".

### The run on `canon_v6`

`uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`, exit code 0.
The key ended with `8c8`. No stop rule fired. The proposals are `t_high` 0.85 (57 of 60
`high` labels are `same`) and `t_low` 0.60, as on 2026-10-11.

The sets, by label:

```
all labelled pairs: 220 pair(s): 143 same, 38 story, 39 different
under the proposed t_high: 119 pair(s): 49 same, 31 story, 39 different
stratum link: 10 pair(s): 9 same, 0 story, 1 different
```

The comparison table, under the proposed `t_high`. A decision candidate is counted at 0.5.
No call failed.

| Candidate | Billed a call | Yes | Wrong: story | Wrong: different | Found of 49 `same` |
|---|---|---|---|---|---|
| `arbiter_probe_qwen37` | $0.000015, from `llm_calls` | 53 | 6 | 0 | 47 |
| `arbiter_probe_deepseek41` | $0.000066, from `llm_calls` | 51 | 5 | 0 | 46 |
| `arbiter_probe_gemini38` | $0.001100, from `llm_calls` | 43 | 3 | 0 | 40 |
| `arbiter_probe_jev113` | $0.000040 | 48 | 5 | 0 | 43 |
| `arbiter_probe_msdecision1` | $0.000020 | 57 | 11 | 1 | 45 |
| `arbiter_probe_qwen38` | $0.000068 | 50 | 4 | 0 | 46 |
| `arbiter_probe_qwen38_thinking` | $0.000309 | 42 | 2 | 0 | 40 |

On all 220 pairs the same order holds: Qwen3.8 with thinking has 3 wrong merges and found
132 of 143, Gemini 4 and 133, Jev 6 and 135, Microsoft-Decision-1 18 and 139. Every
answer of a decision model named the dated release: `typesafe/jev-1.13-20260917` (220) and
`microsoft/microsoft-decision-1-20261009` (220).

**The proposal is `arbiter_probe_qwen38_thinking`**: the fewest wrong merges under the
proposed `t_high`, 2, and it found 40 of 49, so more than half. The proposal rule picks on
a difference of one wrong merge against Gemini, which the epic calls noise (Risks, 2).

**Whether each decision candidate is usable.** Both are measured and found at least half
of the 49 at 0.5, so both are usable by the definition of the epic: Jev found 43,
Microsoft-Decision-1 45. Microsoft-Decision-1 is never the proposal (ADR-179). So the item
"The build takes one decision model as its arbiter" is to be built.

**Stability.** Jev: 220 pairs with two answers, 1 changes side at 0.5, largest difference
0.08, mean 0.0071. Microsoft-Decision-1: 220 pairs, 2 change side, largest 0.2135, mean
0.0080.

**The table of cuts**, under the proposed `t_high` (all pairs in the epic's report):

| Cut | Jev: yes, wrong, found | Microsoft-Decision-1: yes, wrong, found |
|---|---|---|
| 0.5 | 48, 5, 43 | 57, 12, 45 |
| 0.6 | 45, 3, 42 | 55, 10, 45 |
| 0.7 | 41, 2, 39 | 52, 9, 43 |
| 0.8 | 36, 1, 35 | 47, 6, 41 |
| 0.9 | 19, 1, 18 | 44, 3, 41 |

**The two-model mode.** The second model is `arbiter_probe_qwen38_thinking`, the proposal
among the chat candidates. No pair was left out. Under the proposed `t_high`, with the
rough cost of a build of 1,685 pairs:

| Decision model, middle zone | In the middle | Yes, wrong, found | Rough cost |
|---|---|---|---|
| Jev, 0.3 to 0.7 | 21 | 43, 2, 41 | $0.1459 |
| Jev, 0.2 to 0.8 | 39 | 42, 2, 40 | $0.1685 |
| Jev, 0.1 to 0.9 | 96 | 42, 2, 40 | $0.3551 |
| Microsoft-Decision-1, 0.3 to 0.7 | 11 | 52, 9, 43 | $0.0735 |
| Microsoft-Decision-1, 0.2 to 0.8 | 20 | 47, 6, 41 | $0.1187 |
| Microsoft-Decision-1, 0.1 to 0.9 | 31 | 44, 3, 41 | $0.1639 |

The labelled pairs are not a random sample of the pairs of a build, so the rough cost is
rough.

**The story question**, on all pairs, for phase 6. A "yes" is right on `same` and `story`:

| Cut | Jev: yes; wrong of 39 different; found of 38 story; found of 143 same | Microsoft-Decision-1 |
|---|---|---|
| 0.5 | 177; 9; 25; 143 | 187; 11; 33; 143 |
| 0.7 | 171; 4; 24; 143 | 183; 9; 31; 143 |
| 0.9 | 90; 0; 12; 78 | 167; 3; 24; 140 |

The full report also has the lines for 0.6 and 0.8.

**Cost per stage**, from `canon_v6.llm_calls`, rows from 2026-10-14 13:13 UTC on. Every
billed sum equals the table sum.

| Stage | Paid calls | From the cache | Billed |
|---|---|---|---|
| `arbiter_probe_qwen37` | 0 | 220 | $0 |
| `arbiter_probe_deepseek41` | 0 | 220 | $0 |
| `arbiter_probe_gemini38` | 0 | 220 | $0 |
| `arbiter_probe_jev113`, both passes | 440 | 0 | $0.0174 |
| `arbiter_probe_msdecision1`, both passes | 440 | 0 | $0.0088 |
| `arbiter_probe_qwen38` | 220 | 0 | $0.0150 |
| `arbiter_probe_qwen38_thinking` | 220 | 0 | $0.0679 |
| `story_probe_jev113` | 220 | 0 | $0.0085 |
| `story_probe_msdecision1` | 220 | 0 | $0.0042 |
| all | 1,760 | 660 | $0.1219 |

Seventeen calls were retried and all answered: ten HTTP 429 "server overloaded" from
Azure for Microsoft-Decision-1, and seven dropped connections for Qwen3.8 with thinking.
Qwen3.8 with thinking used 111,825 output tokens for 220 answers. The run took 26 minutes.

## 2026-10-14 — The first two calls to a decision model

ADR-183. No code changed. A throwaway script, not committed, took the key from
`get_settings()` (it ends with `8c8`). It sent the first labelled pair of
`eval/gold/pairs.jsonl` with the decision instruction.

- **Jev 1.13** answered on `POST /api/v1/systemone` with HTTP 200: probability 0.89,
  639 input tokens, model `typesafe/jev-1.13-20260917`, provider `TypeSafe`. Billed
  $0.000026838. The alpha path was not called.
- **Microsoft-Decision-1** answered on the same path with HTTP 200: probability 0.99867,
  309 input tokens, model `microsoft/microsoft-decision-1-20261009`, provider `Azure`.
  Billed $0.000012978. It stays on the list, so the study has seven candidates.

Both answers are good by the rule of the epic. The code of the next item is built for
`/api/v1/systemone`. The calls went through no stage, so they are not in `llm_calls`.
Total billed: $0.000039816.

The two bodies differ only in `model` and `provider.order`. The full `state` and
instruction are in `docs/epics/arbiter-candidates.md`, "The first two calls":

```
{"model": "typesafe/jev-1.13", "state": "Item 1: …\nItem 2: …",
 "questions": {"q": {"type": "noul", "instructions": "<the decision instruction>"}},
 "provider": {"order": ["TypeSafe"], "allow_fallbacks": false}}
{"model": "microsoft/microsoft-decision-1", "state": "Item 1: …\nItem 2: …",
 "questions": {"q": {"type": "noul", "instructions": "<the decision instruction>"}},
 "provider": {"order": ["Azure"], "allow_fallbacks": false}}
```

The two raw answers:

```
{"model":"typesafe/jev-1.13-20260917","answers":{"q":{"type":"noul","noul":0.89}},"usage":{"input_tokens":639,"output_tokens":20,"cost":0.000026838},"id":"gen-dec-1791981754-02XrN0xpPrUKjszUzunK","provider":"TypeSafe"}
{"model":"microsoft/microsoft-decision-1-20261009","answers":{"q":{"type":"noul","noul":0.9986749764288143}},"usage":{"input_tokens":309,"output_tokens":1,"cost":0.000012978},"id":"gen-dec-1791981754-DUr9c502iw198yF1C9bk","provider":"Azure"}
```

## 2026-10-11 — The trial build of `canon_v6`, and the file for the owner's decision

ADR-172, step 4, points 2 to 5. No code changed. `configs/clustering.yaml` and
`dedup_arbiter` are not changed: the three values were flags. **The owner has not decided
yet**, so nothing here is a setting.

The owner ran the three commands that change `canon_v6` by hand, in this order.

1. `SELECT count(*) FROM canon_v6.clusters` gave 0. Then
   `ALTER TABLE canon_v6.clusters DROP COLUMN window_start, DROP COLUMN window_end;`
   (ADR-174). No other schema was touched.
2. The dry run, with `--t-high 0.85 --t-low 0.60 --arbiter-stage arbiter_probe_gemini38
   --dry-run`: 1,685 pairs to the arbiter, 1,567 by similarity and 118 by a link. The
   estimate is $1.7149, at $0.001018 a call: the mean of the 220 paid calls of the stage in
   `llm_calls`. It is under $6.
3. The build with the same flags and `--max-usd 2.57`, the estimate plus one half.

**The first run of the build wrote nothing.** It asked every pair, and then ended with
`UnicodeEncodeError` at the log line of the first stopped join. The command ran in the
background, and its output was a cp1252 file that cannot hold a Cyrillic letter.
`canon_v6.clusters` kept 0 rows, and every answer was in the cache. The second run had
`python -X utf8` in front and no other change. `## Discovered` holds the fault.

The report of the second run, exit code 0:

```
items: 1566 with a vector; pairs within 10 days: 2020 at 0.60 or more
merges: 9 forward, 334 vector, 564 of 1567 by the arbiter, 112 of 118 by a link
no answer: 0 failed, 0 not asked
joins stopped: 3 for one post, 33 for a "no", 3 for the weakest pair, 0 for no answer
clusters: 1036, 279 with 2 or more items, largest 9, 270 with 2 or more channels
model calls: 0 for $0.0000, 1710 from the cache
billed $0.0000
```

`canon_v6.cluster_news` has 1,566 rows, one per item. 757 clusters hold one item, 153
hold two, 70 hold three, and 56 hold four to nine.

**Cost per stage**, from `canon_v6.llm_calls`. The study is the entry under this one. The
build is every row of `arbiter_probe_gemini38` with `created_at >= 2026-10-12T01:00Z`:

| Stage, and the run | Paid calls | From the cache | By the price table | Billed |
|---|---|---|---|---|
| `arbiter_probe_qwen37`, the study | 220 | 0 | $0.0033 | $0.0033 |
| `arbiter_probe_deepseek41`, the study | 220 | 0 | $0.0145 | $0.0145 |
| `arbiter_probe_gemini38`, the study | 220 | 0 | $0.2239 | $0.2239 |
| `arbiter_probe_jev`, the study | 220 | 0 | $1.2344 | $0.1771 |
| `arbiter_probe_gemini38`, the build, first run | 1,612 | 98 | $1.7916 | $1.7916 |
| `arbiter_probe_gemini38`, the build, second run | 0 | 1,710 | $0.0000 | $0.0000 |
| all | 2,492 | 1,808 | $3.2677 | $2.2105 |

The build asked 1,710 pairs: the 1,685 of the table and 25 weakest pairs. 98 of them were
labelled pairs the study had paid for. No call of the build failed. A paid call of the
build cost $0.001111, and the estimate counted $0.001018.

### The file

`eval/clusters/canon_v6_2026-10-11.md`, 1,169 lines. A throwaway script wrote it, and the
script is not in the repository. It read `canon_v6`, the gold file and the cache. It
called no model and wrote no table: its provider was the cache around a provider that
answers "not in the cache" and never sends a request.

The script made the build again from the functions of `clusterer.py`: `read_corpus`,
`Space.of`, `plan_pairs`, `arbiter_request` and `read_arbiter` over the cache,
`join_pairs`, `merged_pairs` and `cluster_rows`. All 1,710 answers came from the cache.
**It then checked its rows against the rows the build wrote**: the same 1,036 clusters,
and for each of the 1,566 items the same cluster, the same `join_reason` and the same
similarity. A cluster number in the file is the `id` of `clusters`.

How each part was computed:

1. **One page.** `Study.run()` with no arbiters gave the bands, the two proposals, the
   lines for `t_low` and the first two stop rules. Each candidate's answers were read
   from the cache and counted with `score_answers`; a pair that is not in the cache is a
   failed call, which gives the 202 of Jev. The paid calls and the billed dollars of a
   candidate are the sums of its rows in `llm_calls` from the study. `propose_candidate`
   and the two last stop rules are computed as `Study` does it. Printed through the
   printer of the command, this report is the report of the study line by line. Only
   the two kinds of `billed` lines differ, as a cache hit bills nothing.
2. **The 20 largest clusters.** The rows of `cluster_rows`, largest first, then by the
   first post. An item shows the reason and the similarity of its `cluster_news` row.
3. **Clusters with a pair under `t_low`, or with a "no".** Every two items of a cluster
   whose posts are at most 10 days apart, through `Space.pair`. A pair is listed when its
   similarity is under 0.60, or when the arbiter answered "no" for it, in the table or as
   a weakest pair. 28 clusters: 24 with a pair under 0.60, 4 with a "no". No cluster
   holds two items more than 10 days apart.
4. **Clusters of two items.** Reason `arbiter` on the item that is not the seed: 84
   clusters, 20 shown. Reason `vector` under 0.90: 14 clusters, 10 shown. The order is
   the sha256 of the seed's content hash. A cluster of two that a link joined is in
   neither list.
5. **Refused pairs.** The pairs of the table with the answer "no": 1,009 of 1,685. The
   20 with the highest similarity, in the order of `strongest_first`. Each says whether
   its two items are in one cluster all the same.
6. **Stopped joins.** All 39 of `Joined.stopped`, in the order the build met them, each
   with its reason and with the pair that stopped it.
7. **Labelled pairs the build got wrong.** The labels through `judged_pairs`, and the
   cluster of each of the two items. Of 143 pairs labelled `same`, 10 are in two
   clusters. Of 38 labelled `story`, 11 are in one cluster. Of 39 labelled `different`,
   none is. Each wrong pair says what the table did with it, through `fate`, and the
   answer of the arbiter. This is not a test: the thresholds were fitted on these labels.
8. **Counts.** `size` and `independent_channels` of the rows, and the 20 rows with the
   most channels, then the most items.

1,167 tests pass, as before, and 2 are deselected.

## 2026-10-11 — The study of both rounds: proposals for `t_high`, `t_low` and the arbiter

ADR-171 and ADR-172, step 4, point 1. The owner labelled the 100 pairs of round 2 (commit
`b167ca9`): 61 `same`, 12 `story`, 27 `different` and no `unsure`. Both rounds together:
220 labels, 143 `same`, 38 `story`, 39 `different`. Every pair of both sample files has a
label. No code changed and no table was written.

`uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`, exit code 0,
8 minutes. **No stop rule fired.** Pairs of two channels; a band under 0.70 counts pairs
with no link signal only:

| Band | Pairs that exist | Labelled | same | story | different | Same rate, with its 95% interval |
|---|---|---|---|---|---|---|
| `band_0.45` | 5,174 | 0 | | | | no label |
| `band_0.50` | 2,055 | 0 | | | | no label |
| `band_0.55` | 936 | 24 | 0 | 6 | 18 | 0 of 24, 0.00 (0.00 to 0.14) |
| `band_0.60` | 435 | 26 | 4 | 8 | 14 | 4 of 26, 0.15 (0.06 to 0.34) |
| `band_0.65` | 304 | 10 | 4 | 3 | 3 | 4 of 10, 0.40 (0.17 to 0.69) |
| `band_0.70` | 263 | 12 | 6 | 4 | 2 | 6 of 12, 0.50 (0.25 to 0.75) |
| `band_0.75` | 236 | 14 | 9 | 4 | 1 | 9 of 14, 0.64 (0.39 to 0.84) |
| `band_0.80` | 194 | 16 | 14 | 2 | 0 | 14 of 16, 0.88 (0.64 to 0.97) |
| `band_0.85` | 169 | 54 | 50 | 4 | 0 | 50 of 54, 0.93 (0.82 to 0.97) |
| `band_0.90` | 115 | 34 | 33 | 1 | 0 | 33 of 34, 0.97 (0.85 to 0.99) |
| `band_0.95` | 61 | 10 | 10 | 0 | 0 | 10 of 10, 1.00 (0.72 to 1.00) |

| Gap, and the two other strata | Pairs that exist | Labelled | same | story | different | Same rate |
|---|---|---|---|---|---|---|
| up to 24 hours | 2,535 | 136 | 114 | 12 | 10 | 114 of 136, 0.84 (0.77 to 0.89) |
| 24 to 72 hours | 2,514 | 32 | 12 | 9 | 11 | 12 of 32, 0.38 (0.23 to 0.55) |
| over 72 hours | 4,893 | 32 | 4 | 11 | 17 | 4 of 32, 0.12 (0.05 to 0.28) |
| `link` | 36 | 10 | 9 | 0 | 1 | 9 of 10, 0.90 (0.60 to 0.98) |
| `same_channel` | 80 | 10 | 4 | 6 | 0 | 4 of 10, 0.40 (0.17 to 0.69) |

**The proposal for `t_high` is 0.85**, by the first rule. The 60 labels of the stratum
`high` behind it: 57 `same` and 3 not, 0.95 (0.86 to 0.98). For information, the close
pairs of both rounds in the same range: 83 of 88, 0.94 (0.87 to 0.98). The report says
that no band above the proposal is shown to be cleaner than a band under it.

**The proposal for `t_low` is 0.60.** `band_0.55` has 0 `same` of 24, and `band_0.60` has
4 of 26, which is over 0.10. Pairs that go to the arbiter with `t_high` at 0.85, and the
cost at the billed price of one call. The calls of the weakest-pair check are not in these
numbers:

| `t_low` | To the arbiter | Qwen3.7 Flash | DeepSeek V4.1 Flash | Gemini 3.8 Flash | The band just under it |
|---|---|---|---|---|---|
| 0.50 | 5,300 | $0.0798 | $0.3500 | $5.3941 | `band_0.45`: no label |
| 0.55 | 2,830 | $0.0426 | $0.1869 | $2.8803 | `band_0.50`: no label |
| 0.60 | 1,685 | $0.0254 | $0.1113 | $1.7149 | `band_0.55`: 0 of 24 |
| 0.65 | 1,161 | $0.0175 | $0.0767 | $1.1816 | `band_0.60`: 4 of 26 |
| 0.70 | 813 | $0.0122 | $0.0537 | $0.8274 | `band_0.65`: 4 of 10 |
| 0.75 | 532 | $0.0080 | $0.0351 | $0.5414 | `band_0.70`: 6 of 12 |

**The candidates**, on the same 220 labelled pairs. These are counts, not the precision of
a build. A wrong merge is a "yes" on a pair labelled `story`; no candidate said "yes" to a
pair labelled `different`:

| Candidate | Failed | All pairs: yes, wrong, found | Under 0.85: yes, wrong, found | `link`: yes, wrong, found | Billed, one call |
|---|---|---|---|---|---|
| `arbiter_probe_qwen37` | 0 | 150, 11, 139 of 143 | 53, 6, 47 of 49 | 8, 0, 8 of 9 | $0.000015 |
| `arbiter_probe_deepseek41` | 0 | 147, 9, 138 of 143 | 51, 5, 46 of 49 | 9, 0, 9 of 9 | $0.000066 |
| `arbiter_probe_gemini38` | 0 | 137, 4, 133 of 143 | 43, 3, 40 of 49 | 8, 0, 8 of 9 | $0.001018 |
| `arbiter_probe_jev` | 202 | not measured | not measured | not measured | $0.000805 |

**The proposal among the candidates is `arbiter_probe_gemini38`**: the fewest wrong merges
under the proposed `t_high`, 3, and it found 40 of the 49 pairs labelled `same` there.

**Jev is not measured.** 202 of its 220 calls failed: 176 with `response hit the 100-token
cap`, all at Crusoe, and 26 with `response is not JSON`, all at Google AI Studio. Its 18
answers came from `google/gemini-3.8-flash` (9), `deepseek/deepseek-v4.1-flash` (6) and
`openai/gpt-6-luna` (3), and each answer names its model. So the `model` field of an
answer of Jev names the model that answered, not the router (ADR-177).

The four stop rules are `ok`: no label is `unsure`; there is a proposal for `t_high`; a
candidate other than Jev is measured; a candidate other than Jev found half of the pairs
labelled `same`.

**Cost per stage**, from `canon_v6.llm_calls` with `created_at >= 2026-10-11T23:25Z`. No
call came from the cache:

| Stage | Calls | By the price table | Billed |
|---|---|---|---|
| `arbiter_probe_qwen37` | 220 | $0.0033 | $0.0033 |
| `arbiter_probe_deepseek41` | 220 | $0.0145 | $0.0145 |
| `arbiter_probe_gemini38` | 220 | $0.2239 | $0.2239 |
| `arbiter_probe_jev` | 220 | $1.2344 | $0.1771 |
| all | 880 | $1.4761 | $0.4189 |

The price row of Jev is a ceiling and not a price (ADR-171), so the report prints three
`price row differs` lines for it. The ceiling of the run, $2.00, counts the table price.

**Not done yet: points 2 to 5 of step 4.** `canon_v6.clusters` has 0 rows and still has
`window_start` and `window_end`. No dry run and no build ran, and
`eval/clusters/canon_v6_<date>.md` is not written.

1,167 tests pass, as before, and 2 are deselected.

## 2026-10-11 — The band table of round 1, and the sample of round 2

ADR-165 and ADR-171. The owner labelled the 120 pairs of round 1 (commit `4d2508d`): 82
`same`, 26 `story`, 12 `different` and no `unsure`. No code changed, no model was called
and no table was written.

`uv run python -m meshbowl.cli cluster study --schema canon_v6`, exit code 0. Pairs of two
channels; a band under 0.70 counts pairs with no link signal only:

| Band | Pairs that exist | Labelled | same | story | different | Same rate, with its 95% interval |
|---|---|---|---|---|---|---|
| `band_0.45` | 5,174 | 0 | | | | no label |
| `band_0.50` | 2,055 | 0 | | | | no label |
| `band_0.55` | 936 | 4 | 0 | 2 | 2 | 0 of 4, 0.00 (0.00 to 0.49) |
| `band_0.60` | 435 | 6 | 0 | 3 | 3 | 0 of 6, 0.00 (0.00 to 0.39) |
| `band_0.65` | 304 | 10 | 4 | 3 | 3 | 4 of 10, 0.40 (0.17 to 0.69) |
| `band_0.70` | 263 | 12 | 6 | 4 | 2 | 6 of 12, 0.50 (0.25 to 0.75) |
| `band_0.75` | 236 | 14 | 9 | 4 | 1 | 9 of 14, 0.64 (0.39 to 0.84) |
| `band_0.80` | 194 | 16 | 14 | 2 | 0 | 14 of 16, 0.88 (0.64 to 0.97) |
| `band_0.85` | 169 | 16 | 15 | 1 | 0 | 15 of 16, 0.94 (0.72 to 0.99) |
| `band_0.90` | 115 | 12 | 11 | 1 | 0 | 11 of 12, 0.92 (0.65 to 0.99) |
| `band_0.95` | 61 | 10 | 10 | 0 | 0 | 10 of 10, 1.00 (0.72 to 1.00) |

| Gap, and the two other strata | Pairs that exist | Labelled | same | story | different | Same rate |
|---|---|---|---|---|---|---|
| up to 24 hours | 2,535 | 73 | 61 | 7 | 5 | 61 of 73, 0.84 (0.73 to 0.90) |
| 24 to 72 hours | 2,514 | 16 | 6 | 7 | 3 | 6 of 16, 0.38 (0.18 to 0.61) |
| over 72 hours | 4,893 | 11 | 2 | 6 | 3 | 2 of 11, 0.18 (0.05 to 0.48) |
| `link` | 36 | 10 | 9 | 0 | 1 | 9 of 10, 0.90 (0.60 to 0.98) |
| `same_channel` | 80 | 10 | 4 | 6 | 0 | 4 of 10, 0.40 (0.17 to 0.69) |

**`c_high` is 0.85 and `c_low` is 0.65.** `band_0.80` has two labels that are not `same`,
and each band from 0.85 up has at most one. `band_0.65` has four `same`, and the two bands
under it have none. `c_high` is not at its limit. The one stop rule that applies after
round 1, at most 20% `unsure`, is `ok`. These two values are rough: they say where round 2
is drawn, and they are no thresholds.

`uv run python -m meshbowl.cli cluster sample --schema canon_v6 --round 2`, exit code 0,
wrote `eval/gold/pairs_round2.sample.jsonl` with 100 lines. No stratum was short:

| Stratum | What is in it | Pairs that exist with no label | Taken |
|---|---|---|---|
| `high` | close pairs, 0.85 to 0.95 | 255 | 60 |
| `low_upper` | two channels, no link, 0.60 to 0.65 | 429 | 20 |
| `low_lower` | two channels, no link, 0.55 to 0.60 | 932 | 20 |

No pair of the file carries a label, and no pair is of one channel. A second run printed
`... exists, and a sample file is never overwritten` and exited with 1. `cluster label`
now counts 220 pairs, and 100 of them have no label.

1,167 tests pass, as before, and 2 are deselected.

## 2026-10-11 — A result keeps the model that answered, and the study names it for Jev

ADR-177, the owner's choice of 2026-10-11. Design in `docs/epics/llm-layer.md`, "The
shapes", and `docs/epics/clustering.md`, "Jev". No model was called.

- `LLMResult.answered_model` is new and optional: the `model` field of the answer, or
  nothing. `model` stays the model of the stage, so no price, no cost and no row of
  `llm_calls` changes. There is no new column and no migration.
- `OpenRouterProvider` reads the field from each answer, as it reads `provider`. An
  attempt that names no model does not erase the name an earlier one gave. An empty name
  counts as none.
- The cache file stores `answered_model`, and a hit gives it back. A file without the key
  is still a hit and gives nothing. `CACHE_VERSION` and the cache key did not change. Two
  tests that hold the keys of a cache file now name the new key.
- `FakeAnswer.answered_model` in `tests/conftest.py`, so a test can set the name.
- A candidate of the study counts the models of its answers, and the answers that name
  none. A failed call is in neither count. Under Jev the report prints one line:
  `models that answered: x/alpha (21), y/beta (10); 10 answers name none`. The largest
  count comes first, then the name. No other candidate has such a line.
- **Not seen yet: a real answer of Jev.** If its `model` field names the router and not the
  model that answered, the line will say so on the first run with `--arbiters`.

This closes the open part of the study. Its two runs on `canon_v6` still wait for the
owner's labels of round 1.

1,167 tests pass, 8 more than before, and 2 are deselected.

## 2026-10-11 — `cluster study`, the four candidate stages and round 2 of `cluster sample`

ADR-165 and ADR-171. Design in `docs/epics/clustering.md`, "Round 2: 100 pairs" and "Step 3 —
the study". No model was called. **The item stays open:** its two runs on `canon_v6` wait
for the owner's labels of round 1, and one part of the report is not built (last point).

- The skills `llm-evaluation` and `advanced-evaluation` were run before the work (ADR-176).
  They changed nothing in the design. What they ask for is in it already: counts on the
  same pairs for every candidate, wrong answers split by label, and every rate with its
  labels and its interval. One fact went to `## Discovered`: a pair is read in one order
  only.
- **A rate** is printed as `57 of 60, 0.95 (0.86 to 0.98)`: the labels, the rate and the
  95% Wilson interval. `unsure` is left out of a rate. No line says "confirmed".
- **`c_high` and `c_low`** are computed from the labels of round 1 by the stratum each
  label was drawn in. One label that is not `same` is allowed above `c_high`, and one
  `same` under `c_low`. A band with `unsure` only fails both rules. `c_high` is at most
  0.90, and the command says when that is the limit. `c_low` is at most `c_high` − 0.10.
- **`cluster sample --round 2`** draws 60 close pairs from `c_high` to `c_high` + 0.10 and
  two strata of 20 under `c_low`, from pairs with no label. It is refused with one line,
  and writes nothing, while a pair of round 1 has no label, and when over 20% of the
  labels of round 1 are `unsure`.
- **`cluster study`** prints the band table from 0.45, the same counts by gap, the strata
  `link` and `same_channel`, and the two rough values. After round 1 alone it ends there.
  With labels of round 2 it adds the proposal for `t_high` from the `high` labels only,
  the table for `t_low` with the pairs a build would send to the arbiter at each value,
  and the proposal for `t_low`.
- **Beside the proposal for `t_high`** the report counts the close pairs of both rounds in
  the same range. The design says "all labels of both rounds in the same range". Close
  pairs were taken because they are the pairs that merge with no check.
- **`--arbiters`** asks the four candidates in the order of the design, Jev last. Each
  answers every labelled pair that is not `unsure`, once, with the prompt of the build,
  in chunks of 8. One dollar ceiling covers all four. No candidate is asked when a stop
  rule has fired before: there is then no `t_high` to compare them under.
- **Every call of a candidate has its `llm_calls` row**, with `ref_table='news'` and the id
  of item 1, as every model call has (ADR-065). The design says the study "writes no
  table". It writes no cluster and changes no setting. The dry run of `cluster build`
  reads these rows for the cost of one call.
- **The comparison** is counts on three sets: all labelled pairs, those under the proposed
  `t_high`, and the stratum `link`. The proposal is the candidate with the fewest wrong
  merges under `t_high` among those that found half of the `same` pairs there. Ties go to
  the one that found more, then to the lower billed cost of a call. A candidate with over
  10% failed calls, or one the ceiling stopped, is "not measured". Jev is never proposed.
- **The four stop rules** are printed as `ok` or `FAILED`, and the exit code is 1 when one
  fired.
- `configs/models.yaml` has the four `arbiter_probe_*` stages and the price row of
  `typesafe/jev-router`, with its comment: a ceiling and not a price. `dedup_arbiter` keeps
  its placeholder, and the comment that names Jev above it stays.
- The test that held "`--round 2` is refused until it is built" was replaced: round 2 is
  built, and with no sample of round 1 it is refused with another line.
- **Not built: the models that answered for Jev.** The design takes them from the `model`
  field of the answers. `LLMResult.model` holds the model of the stage, and the provider
  does not keep that field of the answer. So this needs a change of the LLM layer, which
  the item does not list. It waits for the owner.

Run on `canon_v6`, with no model and no write:

- `cluster sample --schema canon_v6 --round 2` printed `120 pair(s) of round 1 have no
  label yet: run `cluster label` first` and exited with 1.
- `cluster study --schema canon_v6` ran once with no label, as a check of the command. It
  printed the pairs that exist per band, the same numbers as the sample of round 1, and
  5,174 and 2,055 pairs in the two bands under 0.55. With no label `c_high` is 0.90, at its
  limit, and `c_low` is 0.55. These two values mean nothing before the labels.

1,159 tests pass, 72 more than before, and 2 are deselected.

## 2026-10-11 — `cluster build`, and the two window columns leave `clusters`

ADR-167 to ADR-170, ADR-173 and ADR-174. Design in `docs/epics/clustering.md`, "Step 2 — the
build". No model was called. The build was not run on `canon_v6`, and no statement was run
in a scratch schema. `configs/models.yaml` is unchanged, and `dedup_arbiter` keeps its
placeholder.

- `cluster build` takes `--schema`, `--t-high`, `--t-low`, `--arbiter-stage`, `--dry-run`
  and `--max-usd`. The three value flags replace the values of `configs/clustering.yaml`
  for one run.
- **The refusals.** The five lines of the design, in their order, each with exit code 1 and
  before any call or write. Two more lines stop a build that cannot make sense: a stage
  that `configs/models.yaml` does not have, and a `t_low` above `t_high`. The line about
  the window column names `window_end` when only that one is left.
- **The table.** `fate` gives the first line of "What happens to a pair" that fits. A
  forward merges. A close pair at `t_high` or more merges. A link sends the pair to the
  arbiter, also under `t_low`. A far pair and a pair of one channel go to the arbiter.
- **The arbiter.** The instruction is the text of the design, and a test holds the two
  together. Item 1 is the item of the earlier post. A quote is put on one line. Each call
  has an `llm_calls` row with `ref_table='news'` and the id of item 1.
- **Asking.** The pairs of the table are asked first, in the fixed order, in chunks of 8.
  At the dollar ceiling no further chunk starts, so two runs leave the same pairs unasked.
  The calls of the weakest-pair check come during the joining, one at a time.
- **Joining.** Forward pairs, then vector pairs, then the pairs with a "yes"; inside each
  by similarity, highest first, then by the two hashes. The three checks run in their
  order, and checks 2 and 3 only for a pair the arbiter decided.
- **A pair is asked once in a build.** A weakest pair that was asked before and has no
  answer stops the join without a second call. The design does not name this case.
- **The rows.** One transaction replaces `clusters` and `cluster_news`. With more than 2%
  of the sent pairs without an answer nothing is written and the old rows stay. The exit
  code is 1 when a pair has no answer, also when the rows were written.
- **The report** has the six lines of the design, then the billed sum (ADR-146). "With 2 or
  more channels" counts clusters whose `independent_channels` is 2 or more. Each stopped
  join goes to the log as `cluster_join_stopped`, with its reason and the two sentences.
- **The dry run** asks nothing, writes nothing and builds no provider. It prints the pairs
  of the table by line and an estimated cost. The cost of one call is the mean table cost
  of the paid calls of that stage in `llm_calls`, when there are any. So a stage that
  thinks is priced with its thinking tokens once the study has asked it. With no such call
  the price table gives the estimate, at 10 output tokens a call, and one more line says
  so for a stage that thinks. The design says "an estimated cost" and no more.
- `ClusterBuild.outcome` keeps the plan, the answers, the clusters, the stopped joins and
  the rows of the last build, for the script that writes the owner's file.
- Migration `0013` drops `window_start` and `window_end`. Its upgrade first counts the rows
  of `clusters` and raises a `CommandError` when the count is above 0. Its downgrade adds
  both back, nullable. `Cluster` in `db/models.py` has no such fields any more.
- `public` is at `0013`, by `alembic upgrade head`. Before, its `clusters` had 0 rows.
  `alembic check` exits 0. The 16 other schemas keep the two columns, `canon_v6` among
  them.

Read on `canon_v6`, with no call and no write:

- `cluster build --schema canon_v6 --t-high 0.85 --t-low 0.70 --arbiter-stage dedup_arbiter
  --dry-run` printed `"canon_v6".clusters still has the column window_start: ...` and
  exited with 1. With no flag the line is `the thresholds are not set: ...`.
- The table at trial values, counted by a script that is not committed. At 0.85 and 0.70:
  1,118 pairs at 0.70 or more, 9 forward, 334 vector, 118 by a link and 695 by similarity
  to the arbiter, so 813 calls before the weakest-pair check. At 0.85 and 0.55 the arbiter
  gets 2,712 pairs by similarity. These values are examples, not a proposal.
- 1,562 of the 1,566 items have a quote, and 1,544 have a name.

1,087 tests pass, 84 more than before, and 2 are deselected. `test_migrations_match_models`
ran live.

## 2026-10-11 — Signals, the sample of round 1 and `cluster label`

ADR-164 to ADR-167. Design in `docs/epics/clustering.md`, "Signals" and "Step 1 — labels".
No model was called and no table was written. Round 2, the study, the build and migration
`0013` are not built.

- `src/meshbowl/pipeline/clusterer.py` is new. Its functions take rows and return rows:
  the cleaning of a link and its kind, the links that count for a post, the signals of a
  pair of posts, the pairs of a schema, the strata of round 1 and the order inside a
  stratum, the lines of a sample file, the gold file, and the label session. The database
  is read in `read_corpus` only.
- **Signals.** `forward` and the three link kinds, as the design says. A signal holds only
  when both posts have exactly one item and are at most 10 days apart. A footer is counted
  over every post of the channel, the post itself among them, also a post with no item.
- **A relative link counts as a link to Telegram.** The parser stores a hashtag as
  `?q=%23tag`: 54 of the 2,785 links of `canon_v6`, 28 different ones. Such a link is
  relative to the page `t.me/s/<channel>`, so it does not count. The design does not name
  this case. On `canon_v6` it changes 4 pairs of posts, all inside one channel, and no
  pair of two channels: no hashtag is on two channels.
- `configs/clustering.yaml` is new, with every key of "Settings". `t_high`, `t_low`,
  `measured_on` and `arbiter_stage` are empty.
- `cluster sample --schema NAME --round 1` writes `eval/gold/pairs_round1.sample.jsonl`
  and prints, per stratum, the pairs taken and the pairs that exist. It refuses with one
  line when the file exists. A schema with no pair writes no file. `--round 2` is refused
  with one line.
- `cluster label` shows each pair with no label in the order of the sha256 of its two
  hashes, and writes each answer to `eval/gold/pairs.jsonl` at once. It reads no database.
  `b` goes one pair back in that order, also to a pair of an earlier start.
- Read on `canon_v6` before the sample: 185 pairs of posts carry a signal. 176 have a link
  only: 167 an exact link and 9 a GitHub repository. 9 are forwards, and each of them
  shares a link too. No pair shares an arXiv paper. Of the 54 forwards with an origin id,
  27 have no item and 4 have two, so they carry no signal.

The sample, from `uv run python -m meshbowl.cli cluster sample --schema canon_v6 --round 1`.
1,566 items have a vector, 0 have none. The file has 120 lines and no stratum was short:

| Stratum | Pairs that exist | Taken |
|---|---|---|
| `link` | 36 | 10 |
| `same_channel` | 80 | 10 |
| `band_0.55` | 936 | 4 |
| `band_0.60` | 435 | 6 |
| `band_0.65` | 304 | 10 |
| `band_0.70` | 263 | 12 |
| `band_0.75` | 236 | 14 |
| `band_0.80` | 194 | 16 |
| `band_0.85` | 169 | 16 |
| `band_0.90` | 115 | 12 |
| `band_0.95` | 61 | 10 |

- The pairs that exist are pairs within 10 days. The bands under 0.70 hold no linked pair.
  The 10 pairs of `link` are between 0.44 and 0.70.
- A second run printed `... exists, and a sample file is never overwritten`, exit code 1,
  and the file kept its bytes. A second draw into another directory gave the same bytes.
- `cluster label` was started once with a closed input: it showed pair 1 of 120 and wrote
  no line. `eval/gold/pairs.jsonl` does not exist yet: the owner writes it.

1,003 tests pass, 148 more than before, and 2 are deselected.

## 2026-10-09 — `er_median_30d` and `er_mad_30d` leave `channel_stats`

ADR-162 and ADR-163. Design in `docs/epics/er-baseline.md`, part 2. No request was made and
no model was called. No ranker code and no baseline function is built.

- Migration `0012` drops the two columns. Its upgrade first counts the rows of
  `channel_stats` with a value in one of the two. When the count is above 0, it raises a
  `CommandError`, so alembic prints one `FAILED:` line with the count and no traceback,
  drops nothing, and the database stays at `0011`. The downgrade adds both back as
  nullable `Float`. `0001` is not edited.
- `ChannelStat` in `db/models.py` has no such fields any more. Its docstring names two
  readers, the channel classifier and ops monitoring, and says that the ranker computes
  the ER baseline from `post_metrics` inside the sample cut-off.
- `tests/test_schema.py` has two new tests, each on a database of its own. On
  `<db>_migration_0012` the table has neither column after `0012` and both, nullable,
  after a downgrade to `0011`. On `<db>_migration_0012_guard` one row holds a value in
  `er_median_30d`: the upgrade exits with an error, and the two columns, the row and
  revision `0011` are still there. `_run_alembic` is new and hands back the finished
  process; `_alembic` calls it and fails the test on an error, as before.
- `public` is at `0012`, by `alembic upgrade head`. Before, its `channel_stats` had 0 rows.
  `alembic check` exits 0.
- The 16 other schemas were not touched. Each still has the two columns, and nothing reads
  them. The two names are in no file of `src/` but the migrations `0001` and `0012`.

855 tests pass, 2 more than before, and 2 are deselected.

## 2026-10-07 — `canon_v6` has the samples of the frozen snapshot

ADR-155. Design in `docs/epics/post-metrics.md`, "One run on existing data". No code
changed, no request was made and no model was called.

- The guard ran first, read-only, with a script that is not committed. It compared what
  `_post_values` gives for each of the 1,839 lines of
  `eval/corpus/2026-09-14_2026-09-27/posts.jsonl` with the stored row of `canon_v6.posts`,
  every key but `first_seen_at`: 0 differences in 19 columns of 1,839 rows. Before the
  load, 1,836 posts had `canonicalized_at`, `news` had 1,566 rows and `post_metrics` had 0.
- `corpus load 2026-09-14_2026-09-27 --schema canon_v6` printed `14 channels, 1839 posts
  (+0 new, ~1839 updated), samples: +1839, aliases: 2 (0 created)`. It named no post
  without a capture time.
- `canon_v6.post_metrics` has 1,839 rows, one per post: 157 in `24h` with `age_seconds`
  from 93,564 to 239,729, and 1,682 in `72h` with `age_seconds` from 259,208 to 1,278,142.
  No row is in `1h` or `6h`. `captured_at` goes from 2026-09-28 23:35 to 23:55 UTC, the
  page times of the manifest.
- 1 row has `views` NULL, and every row holds a JSON array in `reactions`. The sum of
  `reactions_total` is 712,784, the reaction count of `posts.jsonl`. The sum of
  `reactions_weighted` is 310,683.3 with the valence table of this commit.
- After the load the comparison gives 0 differences again, 1,836 posts have
  `canonicalized_at`, and `news` has 1,566 rows. So no post was queued again.
- A second load printed `samples: +0`.
- No other schema was loaded, and nothing was deleted. `public.post_metrics` has 0 rows.
  The undo is `DELETE FROM canon_v6.post_metrics`.

853 tests pass, as before, and 2 are deselected.

## 2026-10-07 — Every stored page writes its samples to `post_metrics`

ADR-155, ADR-156 and ADR-157. ADR-158 says what is not built: the worker of ADR-030.
Design in `docs/epics/post-metrics.md`. No request was made and no model was called.

- `pipeline/metrics.py` is new. `write_samples` writes one `post_metrics` row per post:
  the views, the list of reactions with the rounding flag of each count, their total and
  their weighted sum. Before, the parser read these for every post and `upsert_posts`
  dropped them, so the table had 0 rows in every schema.
- `bucket_for` gives the bucket of an age: the highest of 1h, 6h, 24h and 72h that the
  post has passed. A post under 1 hour gets no row. `age_seconds` holds the real age.
- The first sample of a bucket stays. The insert is `ON CONFLICT (post_id, age_bucket) DO
  NOTHING ... RETURNING id`, so no stored row is changed, and the function returns the
  rows that were really inserted.
- `load_reaction_valence` reads `reaction_valence` of `configs/ranking.yaml`. Nothing read
  that file before. It raises `ValenceTableInvalid`, in one line that names the file, when
  the file cannot be read, the key is missing or is not a mapping, a key is not text, or
  a weight is not a finite number. An emoji that is not in the table weighs 0.
- `Collector._store` calls the writer after `upsert_posts`, with the fetch time of the
  page, in both passes of a sweep. `Collector` takes an optional `valence` and reads the
  table when it is built without one. `ChannelResult.samples` and `SweepReport.samples`
  hold the inserted rows.
- `load_snapshot` writes the samples of each channel after its posts. `capture_time` gives
  a post the `fetched_at` of the manifest page record of its channel whose time range holds
  it, both ends counted, and the latest one when several match. A post that no record
  holds gets no row. `LoadReport.samples` and `LoadReport.no_capture_time` hold the two
  counts. The capture time never depends on when the load runs, so a second load writes 0
  rows.
- `sweep` prints `+N samples` at the end of the counts of each channel line, and the sum in
  the total line. `corpus load` prints `samples: +N` after the post counts, and `no capture
  time: M` when M is above 0. Both commands read the valence table before the adapter and
  the session. On a table that does not pass they print one line and exit 1, with nothing
  fetched and nothing written.
- `PostMetric.reactions` is typed `list[dict[str, Any]] | None`, and its comment names
  ADR-157. The column is JSONB as before. No migration, and no statement on a scratch
  schema.
- `docs/epics/frozen-corpus.md` says the load writes one sample per post and names
  `post-metrics.md`. The three example lines of `docs/epics/sweep-gap.md` show `+N samples`.
  `post-metrics.md` says "Built 2026-10-07".
- 59 new tests: 41 in `tests/test_metrics.py`, new, 8 in `tests/test_collector.py` and 10 in
  `tests/test_corpus.py`. The fixture load writes 18 rows for its 19 posts: 3 in `1h`, 5 in
  `6h`, 8 in `24h` and 2 in `72h`. One post is 31 minutes old and gets none. Four existing
  tests assert the sweep line with `+N samples`.
- Read from the files, with no database: `capture_time` and `bucket_for` over
  `2026-09-14_2026-09-27` give 1,839 posts with a capture time, 157 in `24h` and 1,682 in
  `72h`, with ages from 93,564 to 1,278,142 seconds. No schema was loaded by this change.

853 tests pass, up from 794, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — The provider of a retried call is the last one that named itself

ADR-154, which amends one clause of ADR-150. Design in `docs/epics/llm-layer.md`, "The
provider of a retried call". No model was called.

- `OpenRouterProvider.complete` gives the result the provider of the last attempt that
  named one. It is null only when no attempt of the call named a provider. Before, the
  result took the provider of the last attempt. An attempt with no answer names none: an
  HTTP error status, a transport error, a deadline, an envelope that is not JSON. So a paid
  answer followed by such an attempt was stored with its tokens, its bill and a null
  provider, and `BilledCheck` put its money in the pair of "an unnamed provider".
- `content`, `status` and `error` stay those of the last attempt. The counted attempts and
  the three sums did not change (ADR-150).
- A call whose last attempt named a provider gives the same result as before.
- No column, no migration, no statement on a scratch schema. No stored row was rewritten.
  `llm/base.py`, `llm/cache.py`, `llm/log.py`, `db/models.py`, the three pipelines and
  `cli.py` did not change.
- The module docstring of `llm/openrouter.py` and two sentences of the epic say the rule.
  The section of the epic says "Built 2026-10-07".
- Four new tests in `tests/test_llm.py`, and two existing tests assert more. A paid answer
  of `Alibaba` and then two HTTP 503: the provider is `Alibaba`, with the tokens and the
  bill of the one answer. That result in a `BilledCheck`: one pair, at `Alibaba`. A good
  answer with no `provider` field after one of `Alibaba`: `Alibaba`. A good answer of
  `DeepInfra` with no tokens after a counted one of `Alibaba`: `DeepInfra`. Three transport
  errors: null. Two answers of two providers: the second. Before the fix three of these
  failed, each with a null provider.

794 tests pass, up from 790, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — `canon probe` charges every call of the chunk that crosses the ceiling

ADR-153. No model was called.

- `Probe._charge` in `pipeline/probe.py` adds every result of a chunk to the billed check
  and to the budget, also the results after the one that crosses the dollar ceiling.
  Before, it stopped at the call that crossed. The calls after it were in the file, and
  were paid for, but were in neither `cost $` nor the billed check.
- The log line `probe_budget_exceeded` is written once for the chunk, with the sum after
  the whole chunk.
- The file, the counts of the arms and the place where the run stops did not change. The
  run still stops after that chunk, and a post is still whole in the file or absent.
- One new test in `tests/test_probe.py`. A run with a ceiling of $0.000001 crosses it at
  the first call of its first chunk, four posts of three calls. `report.cost_usd` equals
  the sum of `cost_usd` of the three arms and the sum of `cost_usd` of the 12 lines of the
  file, the billed check holds the same sum, and the log line carries it once. Before the
  fix the test failed: the report held $0.000244, the cost of one call, against $0.002096.

790 tests pass, up from 789, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — The `qwen/qwen3.7-flash` price row says where it stops being valid

ADR-152. Facts in `docs/epics/llm-layer.md`, "The price row". No model was called.

- `configs/models.yaml` has a comment above the row `qwen/qwen3.7-flash`. The row is valid
  below 32,000 prompt tokens. From 32,000 prompt tokens Alibaba bills 0.1 / 0.4 with cache
  read 0.02, and from 256,000 it bills 0.2 / 0.8 with cache read 0.04. The table holds no
  such price (ADR-152).
- The values were read again on the day of the build, from the field `overrides` of the
  `pricing` of the Alibaba row of
  `https://openrouter.ai/api/v1/models/qwen/qwen3.7-flash/endpoints`. That request calls
  no model and sends no key. Every value was the one the epic already holds, so the epic
  gained one sentence that says so and no number changed.
- No number of a row, no code and no test changed.

789 tests pass, as before, and 2 are deselected. `mypy src/meshbowl` exits 0 and both ruff
checks pass.

## 2026-10-07 — A retried call stores the sum of its attempts, in one row

ADR-150, which amends ADR-065 and one assumption of ADR-146. Design in
`docs/epics/llm-layer.md`, "A retried call counts every attempt". No model was called.

### What changed

- `OpenRouterProvider.complete` sums the tokens and the bills of every counted attempt of
  a call. A counted attempt is one whose answer reported tokens. Before, the result held
  the last attempt only, so an answer that was billed and then retried reached neither
  `llm_calls`, nor `cost_usd`, nor the dollar ceiling.
- `cost_usd` is the table price of the summed tokens. `billed_usd` is the sum of the
  bills. It is null when one counted attempt carried no bill, and when there is no counted
  attempt.
- `LLMResult` has `paid_attempts`, the number of counted attempts, with a default of 1. A
  hit in `eval/llm_cache/` reports 0. The cache file and `CACHE_VERSION` did not change.
- `content`, `provider`, `status` and `error` stay those of the last attempt.
- `llm_calls` has the column `paid_attempts`, `Integer`, nullable, by migration `0011`.
  `record_calls` writes it. No stored row was rewritten: an old row holds null.
- `pipeline/canon.py`, `pipeline/keywords.py`, `pipeline/probe.py`, `cli.py` and
  `BilledCheck` did not change, and no report has a new line. Each run already charges
  `cost_usd` of the result, so its ceiling and its cost line get the sum.

### The databases

- `public` is at `0011` by `alembic upgrade head`, and `alembic check` exits 0.
- `canon_v6.llm_calls` has the column by the one hand statement of "Scratch schemas". Its
  2,250 rows hold null. No other scratch schema was changed.

### Text and tests

- The epic section lost "Designed, not built". "The shapes", "`llm_calls`", the fourth
  bullet of "The billed cost", one row of its testing table and the table of "Errors and
  retries" say what the section says.
- `tests/test_llm.py`, the table of "Testing of this change": a retried answer is summed,
  which replaces the test of the bill of the last attempt; three failed answers are
  summed; an error status adds nothing; a call with no answer has no tokens and a null
  bill; a missing bill of one attempt gives a null bill, for the first and for the last
  attempt; a bad answer and then one cut at the cap are both in the sum; a hit reports 0;
  the row holds the count. The tests of one good answer and of one answer cut at the cap
  now also assert `paid_attempts == 1`.
- `tests/test_canon.py`: the ceiling sees the sum. The real `OpenRouterProvider` over a
  mock transport answers three times at $0.43 each. A `canon run` with a ceiling of $1.00
  stops after that one call, with a cost of $1.29 and one row with `paid_attempts = 3`.
- `FakeAnswer` in `tests/conftest.py` has `paid_attempts`, with a default of 1.

789 tests pass, up from 780, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — The project reads its OpenRouter key from its own variable name

ADR-149, which keeps the rule of ADR-138 and replaces its mechanism. Design in
`docs/epics/llm-layer.md`, "The key". No model was called.

### What changed

- `Settings` takes the key from `MESHBOWL_OPENROUTER_API_KEY` and from no other name. The
  field is `meshbowl_openrouter_api_key`, with no alias. `OPENROUTER_API_KEY` is now a name
  the code does not know: it is read neither from the shell nor from `.env`. The other
  settings keep their names.
- `build_llm_provider` in `cli.py` stops a command when the key is empty, before it
  composes, reads or writes anything:

  ```
  no OpenRouter key: set MESHBOWL_OPENROUTER_API_KEY in .env
  ```

  This covers `canon run`, `canon probe` and `keywords build`, a `--dry-run` and a free
  cache replay included. A `.env` that still holds the old name gets this line, not a
  `401` on every post.
- `.env.example` and `.env` hold the new name. In `.env` only the name of the line changed.
  The value was not changed and was never printed: the check was a listing of the names.
- `CLAUDE.md`, "The OpenRouter key", is the text of "The rule in `CLAUDE.md`" of the epic,
  word for word. It no longer has the step that clears the shell variable.
- `docker-compose.yml` did not change. The shell variable `OPENROUTER_API_KEY` was not
  cleared or changed.

### The live check

One PowerShell call that called no model. `OPENROUTER_API_KEY` was set to
`not-the-project-key` in that call only, and `MESHBOWL_OPENROUTER_API_KEY` was not set in
the shell. The command of the new `CLAUDE.md` section printed `8c8`.

### Text and tests

- The epic section lost "Designed, not built".
- Four new tests in `tests/test_llm.py`, the table of "Testing of this change": the shell
  variable of another project is ignored, the old name in the file is ignored, the new
  name in the shell wins, and an empty key stops `build_llm_provider`. Each builds
  `Settings` from a temp file and sets or clears the two variables itself.
- The one test helper that builds `Settings` with a key follows the new field name.

780 tests pass, up from 776, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — A command refuses a scratch schema that is out of date

ADR-148. Design in `docs/epics/frozen-corpus.md`, "An out-of-date scratch schema". No model
was called, and no schema was changed or deleted.

### What changed

- `prepare_schema` in `cli.py` checks a schema that already has `posts`. It compares the
  schema with the models: every table by name, and every column of each table by name. The
  names are read from `information_schema` for that schema alone.
- A missing table or column stops the command with one line and exit code 1:

  ```
  canon_v5 is out of date: no table keyword_group_members, keyword_groups, keyword_parents, keywords, news_keywords; no column llm_calls.billed_usd. Nothing was run.
  ```

- The stop comes before the command reads, writes or calls a model. Before, a table name
  the schema lacked resolved to the table of `public`, with no error.
- A schema with no `posts` is new and gets its tables, as before. A table or a column the
  models do not know passes. Types, constraints and indexes are not compared.
- No flag, no migration, and no call site changed. Every command with `--schema` gets the
  check: `corpus load`, `facets seed`, `canon run`, `canon export`, `canon probe`,
  `embed run` and `keywords build`.

### The live check

Both runs called no model.

| Command | Result |
|---|---|
| `canon export --schema canon_v5 --out <a temp file>` | exit 1, the line above, no file written |
| `canon export --schema canon_v6 --out <a temp file>` | exit 0, 1,566 items; the file was deleted after |

Read with the new rule, with no command run: 15 of the 16 scratch schemas are refused.
14 lack the keyword tables. `adr143_check` lacks only `llm_calls.billed_usd`, the column
of migration `0010`, as ADR-148 expected. `canon_v6` is the one scratch schema a command
accepts.

### Text and tests

- The epic section lost "Designed, not built" and has the reading above.
  `docs/epics/keywords-and-groups.md`, `docs/epics/llm-layer.md` and
  `docs/epics/canonicalizer.md` say that a command against an old schema is refused at its
  start.
- Five new tests in `tests/test_corpus.py`, the table of the section: a new schema used
  twice, a missing table, a missing column, both together, and a schema with one more
  table and one more column.

776 tests pass, up from 771, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — Nine real calls prove that the table cost equals the bill

ADR-146, ADR-147. Design in `docs/epics/llm-layer.md`, "The billed cost and the cached
price"; the same numbers are under "Measured" there. No code changed and no stop rule
fired.

The key was checked in the same shell call as the script: it ends with `8c8` (ADR-138). A
throwaway script, not committed, called `OpenRouterProvider.complete` with no
`CachedProvider` around it. For each of three stages it sent one request three times in a
row: a system text of about 2,500 tokens that starts with a fresh random word, a user text
that asks for one word, an empty schema and `max_output_tokens=300`. Nothing was written to
a database. The nine results went into one `BilledCheck`.

| Stage | Model, provider | Call | In | Cached | Out | `cost_usd` | `billed_usd` |
|---|---|---|---|---|---|---|---|
| `group_namer` | `qwen/qwen3.7-flash`, Alibaba | 1 | 2,699 | 0 | 1 | 0.0000811 | 0.0000811 |
| | | 2 | 2,699 | 2,560 | 1 | 0.00001966 | 0.00001966 |
| | | 3 | 2,699 | 2,560 | 1 | 0.00001966 | 0.00001966 |
| `canonicalizer_retry` | `deepseek/deepseek-v4.1-flash`, DeepInfra | 1 | 2,414 | 0 | 2 | 0.0003388 | 0.0003388 |
| | | 2 | 2,414 | 2,304 | 2 | 0.0000259168 | 0.0000259168 |
| | | 3 | 2,414 | 2,304 | 2 | 0.0000259168 | 0.0000259168 |
| `group_judge` | `google/gemini-3.8-flash`, Google AI Studio | 1 | 2,685 | 0 | 34 | 0.00214125 | 0.00214125 |
| | | 2 | 2,685 | 0 | 54 | 0.00221625 | 0.00221625 |
| | | 3 | 2,685 | 0 | 34 | 0.00214125 | 0.00214125 |

The lines the check prints:

```
billed $0.0070
```

- Each of the nine table costs equals its bill to the last digit. Every call carried a
  bill, and every call ended with status `ok`.
- No pair differs. The sums by table and by bill: 0.00012042 at Alibaba, 0.0003906336 at
  DeepInfra and 0.00649875 at Google AI Studio. Together $0.0070, under the $0.02 of the
  plan.
- The second and third call of `group_namer` and of `canonicalizer_retry` reported cached
  tokens: 2,560 and 2,304.
- `group_judge` reported no cached tokens on any of its three calls. This is recorded and
  stops nothing. Its calls paid the middle row, 0.75 / 3.75.

771 tests pass, as before, and 2 are deselected. `mypy src/meshbowl` exits 0 and both ruff
checks pass.

## 2026-10-07 — A price row holds the cached price, and every call stores the billed cost

ADR-146, ADR-147. Design in `docs/epics/llm-layer.md`, "The billed cost and the cached
price". No model was called.

### What changed

- **The table cost follows the rule of the bill.** A row of `prices:` may hold `cached`, the
  price of input the provider served from its own prompt cache. The cost is fresh input at
  `in`, cached input at `cached`, and output at `out`. A row without `cached` prices that
  input at `in`, as before. Cached input is capped at the input tokens. A `cached` that is
  not a number, or is below zero, stops the load and names the model.
- **Every call stores what OpenRouter billed.** `LLMResult.billed_usd` is read from
  `usage.cost` of the answer, from the same attempt as the tokens. An answer with no usable
  bill gives null, never 0. A hit in `eval/llm_cache/` reports 0. The cache file and
  `CACHE_VERSION` did not change.
- **`llm_calls.billed_usd`**, `Numeric(12, 8)`, nullable, by migration `0010`. No stored row
  was rewritten: a row from before holds null.
- **A run compares the two costs.** `BilledCheck` in `llm/base.py` is fed in the place that
  charges the dollar ceiling. `canon run` and `canon probe` print its lines after `cost $...`,
  and `keywords build` after `model calls: ...`:

  ```
  billed $0.1312
  price row differs: deepseek/deepseek-v4.1-flash at DeepInfra, table $0.0358, billed $0.0471 (+31.6%)
  3 paid call(s) carried no billed cost
  ```

  The first line is always printed. The second names a model and provider whose billed sum
  is more than 5% from its table sum. The third counts calls with tokens and no bill. No
  line changes an exit code. A pair with a bill and a table sum of zero is named with the
  two sums and no percent.
- The dollar ceiling, `--dry-run` and the committed probe file did not change. The ceiling
  still counts the table cost.

### The prices

Each value was read again on 2026-10-07 from
`https://openrouter.ai/api/v1/models/<model id>/endpoints`, from the row of the pinned
provider. Every `cached` was the value of the epic's table. The `in` and `out` of each of
these rows were the live ones, so no `in` and no `out` changed.

| Model | Provider | `cached` |
|---|---|---|
| `qwen/qwen3.7-flash` | Alibaba | 0.006 |
| `deepseek/deepseek-v4.1-flash` | DeepInfra | 0.0042 |
| `google/gemini-3.8-flash` | Google AI Studio, the 0.75 / 3.75 row | 0.075 |
| `anthropic/claude-sonnet-5` | Anthropic | 0.2 |
| `openai/gpt-5-nano` | OpenAI, the 0.05 / 0.40 row | 0.005 |
| `qwen/qwen3.8-flash` | Alibaba | 0.016, new in the epic's table |
| `deepseek/deepseek-v4-flash-0731` | two providers at two prices | none (ADR-115) |

### The databases

- `uv run alembic upgrade head` moved `public` from `0009` to `0010`. `uv run alembic check`
  exits 0.
- `canon_v6` got the column by the one hand statement of "Scratch schemas". Its 2,250 rows
  of `llm_calls` hold null in it. No other scratch schema was changed: of the 17 schemas
  with `llm_calls`, two have the column.

### Text and tests

- The epic section lost "Designed, not built". "The shapes", "Prices move to their own
  block", "What a hit reports", "`llm_calls`" and the row "Cost arithmetic" follow. Risk 7
  of "Risks of this step" in `docs/epics/keywords-and-groups.md` has the new sentence.
- 30 new tests, the table of "Testing of this change": 26 in `tests/test_llm.py`, two in
  `tests/test_canon.py`, one in `tests/test_keywords.py` and one in `tests/test_probe.py`.
  The six measured calls of the epic are fixtures: each table cost equals its bill.
- One older test is gone. It said that cached tokens are not discounted, which ADR-147
  reverses. Six older tests of `keywords build` gained the `billed` line.
- `FakeProvider` bills the table cost unless a test says otherwise.

771 tests pass, up from 742, and 2 are deselected. `mypy src/meshbowl` exits 0 and both
ruff checks pass.

## 2026-10-07 — The replay proves the fix for mixed words: `adr143_check`

ADR-143, ADR-144. Design in `docs/epics/keywords-and-groups.md`, "Mixed words", "The
corpus". The cached answers of `canon_v6` were read again by the new code, into the new
scratch schema **`adr143_check`**. No call was paid for. No stop rule fired. `canon_v6` was
not written to, and the schema `adr143_check` stays.

### The runs

The key was checked in the same shell call as each command: it ends with `8c8` (ADR-138).

| Command | Result |
|---|---|
| `corpus load 2026-09-14_2026-09-27 --schema adr143_check` | 14 channels, 1,839 posts, 2 aliases |
| `facets seed --schema adr143_check` | 16 values in 2 axes, 6 aliases |
| `canon run --schema adr143_check --max-usd 0.05` | 1,566 items, 0 called, 2,000 cached, $0.0000, 84 s |

The pass output of the one `canon run`:

```
1839 post(s): 0 called, 2000 cached, 1566 items (0.85 per post)
keywords: 6.21 per item, 0 items with none; fragment mismatches: 4 (99.7% verified); dropped entities: 0
keyword drops: 0 empty, 0 too long, 3 mixed, 153 repeated, 504 names, 451 over the cap; 24 repaired
second try: 164 posts (0 for language, 48 for keywords), 158 accepted; 0 sentences still not Russian, 2 items left with Latin keywords only
schema total: 1566 items, 99.7% verified, 6.21 keywords per item
skipped: 3 no_text
```

`adr143_check.llm_calls` holds 1,836 rows of `canonicalizer` and 164 of
`canonicalizer_retry`. All 2,000 are from the cache, with status `ok` and cost 0.

### The numbers

| | Expected | Measured | |
|---|---|---|---|
| Stored keywords with a mixed word | 0 | 0 | ok |
| Items of «связь» | 30 | 30 | ok |
| Items of «суд» | 14 | 14 | ok |
| Distinct keywords in use | 2,878 | **2,877** | one under |
| Uses | 9,722 | **9,721** | one under |
| Calls paid for | 0 | 0 | ok |

### The comparison with `canon_v6`

A throwaway script, not committed, compared the two schemas item by item, by channel,
`msg_id` and `idx`. It read the 16 keywords from the table of the epic.

- The same 1,566 items. No sentence, quote, `event_type`, `geo`, content hash or name
  differs on any item.
- The keywords differ on 24 items. Each difference is one of the 16 keywords of the table,
  and each keyword of the table was seen on the number of items the table gives.
- 23 of the 24 items came out as the simulation said: 20 with a repaired keyword, 3 with a
  dropped one.
- **One came out another way.** `kod_ru/27650`, item 0, held `drаm` with a Russian «а».
  Before: «память», `drаm`, «цены», «поставки», «чипы», «электроника». After: «память»,
  «цены», «поставки», «чипы», «электроника». The repair gave `dram`. The item has the
  product «DRAM», so the keyword was then dropped as a name. This is the rule of ADR-143:
  the repair also holds for the name comparison. The simulation of the epic looked at
  repeats and not at names. This is why the two totals are one under.
- "24 repaired" is 20 stored, 1 dropped as a name, and 3 that were changed and stayed
  mixed. "504 names" is one more than the 503 recorded for `canon_v6`.

The epic has these numbers as a "Measured" paragraph under "Mixed words". No code changed.
742 tests pass, as before, and 2 are deselected.

## 2026-10-07 — A word of a keyword in two scripts is repaired or dropped

ADR-143. Design in `docs/epics/keywords-and-groups.md`, "Mixed words". The model sometimes
writes one word in two scripts, like «sвязь» with a Latin `s`. Code now repairs such a
word when it reads the answer, and drops the keyword when the word stays mixed. The prompt
did not change, so the cached answers stay valid.

- **The repair** is the last part of the normal form of a keyword. In a word with a Latin
  and a Russian letter, the script with fewer letters gives way. Look-alike letters are
  swapped in both directions; `s` and `l` become «с» and «л» only. A letter outside the
  table stays. With equal counts nothing is swapped.
- **The drop** is a new step between "empty or long" and "repeats": a keyword that still
  holds a mixed word is dropped and counted.
- **The report.** `CanonCounters` holds two more counts, and the line of `canon run` is now
  `keyword drops: 1 empty, 2 too long, 3 mixed, 30 repeated, 4 names, 5 over the cap; 21 repaired`.
  The numbers show the format only. A keyword is counted as repaired when the repair
  changed its text, whatever a later step does with it. So a keyword that is changed and
  still mixed is in both counts.
- A mixed keyword starts no second call, and the keyword check did not change.
- 23 new tests: 22 in `tests/test_canonicalizer.py`, the list of "Mixed words (ADR-143)" in
  the epic, and one run through the command in `tests/test_canon.py`. Three older tests
  follow the new line and the two new counters.
- The epic: the six numbered steps hold the repair and the drop, and the section no longer
  says "Designed, not built".

No stored keyword changed: `canon_v6` and `public` are as they were. The replay that proves
the fix on the corpus is the next item (ADR-144).

742 tests pass, and 2 are deselected.

## 2026-10-07 — The parents of `canon_v6`: 13 parents, 97 groups, and the file for the owner

ADR-134, ADR-135, ADR-136. Design in `docs/epics/keywords-and-groups.md`, "The run on
`canon_v6` and the file". The build ran once, and **no stop rule fired**. The file
`eval/groups/canon_v6_2026-10-07_parents.md` is written for the owner. There is no
yes-or-no gate: nothing was deleted.

### One step by hand

`canon_v6` was made before migration `0009`, and alembic migrates `public` only. A
throwaway script, not committed, ran the three statements of that migration in `canon_v6`,
with the search path on the schema: the table `keyword_parents`, the column
`keyword_groups.parent_id` and its foreign key. They are the statements that `alembic
upgrade 0008:0009 --sql` prints, without the line that moves `alembic_version`. Checked
after: the foreign key of `canon_v6.keyword_groups` points at `canon_v6.keyword_parents`.

### The build

The key was checked in the same shell call: it ends with `8c8` (ADR-138).
`keywords build --schema canon_v6 --max-usd 0.50`, exit code 0, 190 s:

```
keywords: 2888 in use, 0 deleted, 0 embedded
groups: 100 at cut 0.65, 468 of 702 head keywords inside, 1054 more joined
parents: 25 proposed at cut 0.815, 13 kept with 33 groups, 2 with two different answers; 3 groups merged away, 97 left; 0 names shared by 0 parents, 0 names shared by 0 groups
items: 1566 with keywords; with a group 99.5% ok; largest main group 14.0% ok; 97 groups ok
model calls: 50 for $0.1061, 100 names from the cache
```

No keyword needed a vector, so no local model was loaded. All 100 names came from the
cache, so the groups are those of 2026-10-06.

### The stop rules

| Stop rule | Bar | Measured | |
|---|---|---|---|
| Judge calls that failed | at most 10% | 0 of 50 | ok |
| Proposals with two different answers | at most 10% | 2 of 25, 8.0% | ok |
| Parents of the design table found again with the same groups, before the merge | at least 12 of 14 | 14 of 14 | ok |
| The group of «налоги» and the group of «финансы» share a parent | yes | yes, «Экономика и финансы» | ok |
| Groups named «Игровая индустрия» | at most 1 | 1 | ok |
| Groups named «Кибербезопасность» | at most 1 | 1 | ok |
| The three checks of the build | all pass | 99.5%, 14.0%, 97 groups | ok |

- The three «Игровая индустрия» are one group of 64 keywords and 210 items. The two
  «Кибербезопасность» are one group of 35 keywords and 196 items; their parent was left
  with one group and was deleted. These are the numbers the design expected.
- The trials had 0 of 25 proposals with two different answers. This run has 2: «Компьютерная
  графика» with «Фотография и обработка», and «Криптовалюты» with «Цифровые технологии».
  In both, answer 1 put both groups outside and answer 2 kept both. Neither gives a parent,
  as in the trials, where both orders put both groups outside.

### Recorded with no bar

- **The judge:** 50 calls made, none from the cache, none failed. 15,434 input tokens and
  25,212 output tokens, thinking included. $0.1061 by the price table; the design expected
  about $0.13. Which of the three price tiers answered was not read, so the real spend can
  be up to 1.8 times that.
- **Seconds:** 165 s from the first judge row to the last. The 50 calls took 313 s of
  latency in all, and the longest took 24 s. The most output tokens in one call were 2,392,
  under the cap of 6,000.
- **The endpoint:** `llm_calls.provider` holds `Google AI Studio` on all 50 rows. The
  setting `provider_order: [google-ai-studio]` worked as written.
- **Parents that came out differently from the table:** none by its groups. Three by name,
  with the same groups: «Экономика» is now «Экономика и финансы», «Электроника и гаджеты»
  is «Гаджеты и электроника», and «Отдых и развлечения» is «Развлечения и досуг».
- **The largest main group** went from 14.4% to 14.0% with the merge: an item with keywords
  in two game groups now has more keywords in the one merged group.

### How each part of the file was computed

A throwaway script, not committed, computed everything again through the functions of
`pipeline/keywords.py`: the groups, the proposals, the two orders, the keep rule and the
merge. It read the names and the judge's answers from the LLM cache. It called no model: a
request that was not in the cache would have stopped it.

1. **One page.** The report lines are the output of the build. Failed calls are counted in
   `canon_v6.llm_calls`. The other stop rules come from the computation: the table of the
   design is compared by the names of the groups of each parent, before the merge.
2. **Every parent.** After the merge, largest first. Both names are the labels of the two
   answers. Each group has its counts after the merge and its 10 most used keywords.
   Groups that the judge left outside are named.
3. **Every merge.** The groups before the merge with their own counts, and the merged group.
4. **Every proposal that gave no parent.** 11 proposals, each with both answers.
5. **The names that are still shared.** None among groups and none among parents. Three
   parents are named like one of their own groups; the file lists them.

Two checks of the script against the database: the groups and the parents that the build
wrote are those the script computed. And plain SQL counted the keywords and items of all
97 groups, and the items of all 13 parents, from `news_keywords`: every stored count is
right. `public` was not touched: it holds no parent and its 3 groups.

No code changed. 719 tests pass, as before, and 2 are deselected.

## 2026-10-07 — `keywords build` gains parents and the merge of groups with one name

ADR-134, ADR-135, ADR-136. Design in `docs/epics/keywords-and-groups.md`, "Step 4". The
code is built and tested. **No model was called:** the judge is first asked in the run on
`canon_v6`, which is the next piece of work. No `keywords build` ran on `public`.

### What a build now does after the names

1. **Propose.** The head is clustered once more at `parents.cut`. Groups that fall into
   one wider cluster are a proposal. Only the keywords that formed a group place it.
2. **Judge.** Each proposal is asked twice, with the groups in opposite order. The two
   calls start together, and the proposals go one at a time. The judge reads the 10 most
   used keywords of each group and no name.
3. **Keep.** A group stays when neither answer puts it outside. Two groups that stay are a
   parent, with the name of answer 1, or of answer 2 when the first is blank.
4. **Merge.** Inside one parent, groups with one name become one group. No model is asked.
   A parent left with one group is deleted.
5. **Write, then check.** The three checks are counted after the merge.

A failed judge call, and a proposal the dollar ceiling left unasked, give no parent and no
merge. The build counts them and exits with 1. Two blank labels give no parent and are not
a failure.

### What changed

- `pipeline/keywords.py`: `propose`, `judge_orders`, `judge_request`, `read_judgement`,
  `keep` and `merge_same_names` take arrays and need no database. The write of the groups
  also deletes every row of `keyword_parents`.
- `db/models.py` and migration `0009`: the table `keyword_parents`, and
  `keyword_groups.parent_id`, nullable, set to null when the parent is deleted.
- `configs/keywords.yaml`: the block `parents:` with `cut: 0.815` and `judge_keywords: 10`.
  The settings fail to load when `parents.cut` is not above `groups.cut`.
- `configs/models.yaml`: the price row of `google/gemini-3.8-flash`, 0.75 in and 3.75 out,
  and the stage `group_judge`.
- Judge calls go through the cached provider. Each gets an `llm_calls` row with
  `ref_table='keyword_parents'` and no `ref_id`, and counts against `--max-usd`.
- `cli.py`: the `groups:` line lost "names used twice". A `parents:` line follows it:

  ```
  parents: 25 proposed at cut 0.815, 13 kept with 33 groups, 0 with two different answers; 3 groups merged away, 97 left; 0 names shared by 0 parents, 0 names shared by 0 groups
  ```

  Two more lines, each only when it applies: `… not judged: a call failed` and `… not
  judged: the dollar ceiling`. The numbers above are those expected on `canon_v6`, not
  measured.
- No filter function and no `item_parents`: phase 6 builds them (ADR-137).

### Checks

- `alembic upgrade head` on `public`: `0008` to `0009`. `alembic check` exits 0. `public`
  holds its 3 groups of `kod_ru`, none with a parent, and no row in `keyword_parents`.
- Migration `0009` also went down to `0008` and up again on the test database.
- 49 new tests in `tests/test_keywords.py`, the list of "Testing of this step". Seven older
  tests follow the new settings and the new report lines.
- The points that the design did not say are in the epic, under "As built, 2026-10-07".

719 tests pass, and 2 are deselected.

## 2026-10-07 — `canon probe` lines carry the keywords of each item

ADR-142. Each item of a probe line now has the key `keywords`, in the arm's answer and in
the baseline. So a new probe file has the shape of the export.

- The keywords keep the order the model wrote them in. Facets and entities stay sorted.
- An item with no keyword carries `[]`.
- `eval/probes/2026-09-14_2026-09-27_2026-10-04.jsonl` was not rewritten. No `canon probe`
  ran, and no model was called.
- Two new tests: an arm line and a baseline line, each with one item in an order that is
  not the alphabet's and one item with no keyword.
- `docs/epics/canonicalizer.md`, "The probe", names the key.

670 tests pass, and 2 are deselected.

## 2026-10-07 — The tests of `keywords build` run without the `embed` extra

ADR-141. `scikit-learn>=1.4` is now also in the `dev` dependency group of `pyproject.toml`,
and `uv.lock` follows. The `embed` extra keeps its line. `tests/test_keywords.py` no longer
skips itself when `sklearn` is missing, so the test gate cannot pass with its 63 tests not
run.

- `uv run pytest -rs` reports no skipped test. `tests/test_keywords.py` alone: 63 passed,
  1 deselected (the test with the marker `model`).
- Not measured: a run on a machine with no `embed` extra. This machine has the extra, and
  a plain `uv sync` would remove about 4 GB to prove it.
- `docs/epics/keywords-and-groups.md` says that the `dev` group brings `scikit-learn`.

668 tests pass, and 2 are deselected.

## 2026-10-07 — `canon run` prints the drop counts of the keywords

ADR-139. A run that is not a dry run prints one more line, directly after the `keywords:`
line:

```
keyword drops: 1 empty, 2 too long, 30 repeated, 4 names, 5 over the cap
```

The five numbers are the counters the run already held, one per drop rule of ADR-128. The
line is printed when all five are 0 too. Nothing is stored, and a dry run prints no such
line. The numbers above show the format only.

- Three new tests: the line with five numbers set by hand, the line with all five at 0,
  and no line in a dry run.
- Five older tests checked the place of a later line by its number. Each moved down by
  one line; what they check did not change.
- `docs/epics/keywords-and-groups.md` names the line under "Storage, export, report".

668 tests pass, and 2 are deselected.

## 2026-10-07 — The old axes are deleted, and `kod_ru` has keywords and groups

ADR-131. Design in `docs/epics/keywords-and-groups.md`, "Step 3 — after the yes". The
owner said yes to the groups on 2026-10-06, so the axes `domain` and `industry` are gone
from `public`, and the one live channel is on the prompt with keywords.

### The migration

`0008` deletes the two `facets` rows, and everything below them goes by the cascades of
`0001`. It narrows `ck_facets_key` to `event_type` and `geo`, and `FACET_KEYS` in
`db/models.py` follows. The downgrade creates the two rows again, empty. Only `public` is
migrated: a scratch schema keeps its rows.

Counted in `public` before `alembic upgrade head`, and again after it:

| Table | Rows of `domain` | Rows of `industry` | All rows before | All rows after |
|---|---|---|---|---|
| `facets` | 1 | 1 | 4 | 2 |
| `facet_values` | 13 | 10 | 39 | 16 |
| `tag_aliases` | 9 | 0 | 15 | 6 |
| `news_facets` | 221 | 6 | 545 | 318 |
| `tag_candidates` | 6 | 0 | 12 | 6 |
| `tag_candidate_items` | 11 | 0 | 20 | 9 |

Each difference is exactly the rows of the two axes. No proposal of another axis pointed
at a deleted value. No `topics` row has a `facet_filter`. `news` kept its 159 items.

### The runs in `public`

The key was checked before each command that can call a model: it ends with `8c8`.

| Command | Result |
|---|---|
| `alembic upgrade head` | `0007` to `0008`; `alembic check` exits 0 |
| `canon run --channel kod_ru --refresh --max-usd 0.25` | 123 posts, 151 items, no failed call, $0.0125, 64 s |
| `embed run` | 151 embedded on `cpu`, 59 s, 2.5 items a second |
| `keywords build` | 3 groups, two checks failed, exit code 1, $0.0000 |

The pass output of the one `canon run`:

```
123 post(s): 126 called, 8 cached, 151 items (1.23 per post)
keywords: 5.55 per item, 0 items with none; fragment mismatches: 0 (100.0% verified); dropped entities: 0
second try: 11 posts (0 for language, 10 for keywords), 11 accepted; 0 sentences still not Russian, 0 items left with Latin keywords only
schema total: 151 items, 100.0% verified, 5.55 keywords per item
4 stale pending tag candidate(s) removed
```

- **Items:** 159 before, **151** after, from 114 posts (111 before). Every item carries
  `event_type` and `geo`, and no other axis.
- **Keywords:** 5.55 per item, 838 assignments of 482 different keywords. No item has none.
- **Second tries:** 11 posts, all 11 accepted. 10 were for keywords and 0 for language.
  The line does not print the quote reason; one post can have several reasons.
- **No failed call.** The provider answered one first call with HTTP 429; it was retried
  once and succeeded. So there was no second `canon run`.
- **Cost:** $0.0125 in `llm_calls`: 115 first calls for $0.0092, 8 from the cache for
  nothing, 11 second calls on DeepSeek for $0.0033.
- **Vectors:** `schema total: 151 items, 151 with a vector, 0 on another model`.

The report of the build:

```
keywords: 482 in use, 0 deleted, 482 embedded on cpu, 91s
groups: 3 at cut 0.65, 10 of 51 head keywords inside, 20 more joined, 0 names used twice
items: 151 with keywords; with a group 39.7% FAILED; largest main group 17.9% ok; 3 groups FAILED
model calls: 3 for $0.0000, 0 names from the cache
```

Two checks failed, as the design expected for 151 items of one channel: 39.7% of items
have a group (the bar is 85%), and there are 3 groups (the bar is 8). That is recorded and
is not a stop. The three groups are «Мобильная связь и телеком» (30 items),
«Кибербезопасность» (21) and «Рынок и цены» (17). The three naming calls cost $0.000017.

### Text and tests

- `docs/epics/canonicalizer.md`, `docs/epics/embedder.md`, `configs/facets.yaml` and the
  comments in `db/models.py`, `pipeline/canon.py` and `pipeline/canonicalizer.py` no longer
  describe the old axes as live. The comment on `Topic.facet_filter` gives an example with
  the two axes that are left.
- Two tests are gone, because they stored a `domain` row and the database now refuses it:
  the old axes reaching no prompt, and seeding leaving an old axis alone.
- New: the database refuses a `facets` row with the key `domain` or `industry`. Migration
  `0008` on a database filled at `0007`: no row of the two axes is left in any table, the
  rows of `event_type` and the item stay, a proposal that pointed at a deleted value keeps
  its row, and the downgrade brings the two axes back, empty.

665 tests pass, and 2 are deselected.

## 2026-10-06 — The owner accepted the groups of `canon_v6`

ADR-130. The owner read `eval/groups/canon_v6_2026-10-06.md` and said **yes**. So step 3
of `docs/epics/keywords-and-groups.md` may run: the old axes are deleted and `kod_ru` gets
keywords and groups. It has not run yet.

The yes came with three notes, and the owner wants them designed next. They are one entry
of `TODO.md ## Discovered`, in the owner's words:

- «Налоги и пошлины» is a subgroup of «Финансы и экономика». A digest on the wider group
  must bring the items of its subgroups too.
- Groups that get one name, like the three named «Игровая индустрия», should be merged, by
  a workflow that can be run again when it happens again.
- The 1,366 keywords with no group are fine. They are to work as extra filters inside a
  main group, built from the keywords that the items of that group carry.

No code changed. 664 tests pass, as before, and 2 are deselected.

## 2026-10-06 — The groups of `canon_v6`: 100 groups, and the file for the owner

ADR-129, ADR-130. Design in `docs/epics/keywords-and-groups.md`, "The owner's look". The
sweep chose the cut, the build ran at that cut, and no stop rule fired. The file
`eval/groups/canon_v6_2026-10-06.md` now waits for the owner's yes or no. Nothing was
deleted.

### The sweep

`keywords build --schema canon_v6 --sweep`. It embedded the 2,888 keywords in memory in
438 s and stored nothing. The whole command took 461 s.

| Cut | Groups | Head keywords inside, of 702 | More joined | Items with a group | Largest main group |
|---|---|---|---|---|---|
| 0.50 | 70 | 267 | 835 | 98.3% | 16.9% |
| 0.55 | 84 | 321 | 949 | 99.2% | 16.6% |
| 0.60 | 94 | 394 | 1,004 | 99.3% | 16.0% |
| **0.65** | **100** | 468 | 1,054 | 99.5% | 14.4% |
| 0.70 | 99 | 520 | 1,067 | 99.7% | 15.8% |
| 0.75 | 99 | 586 | 1,054 | 99.8% | 15.6% |
| 0.80 | 89 | 641 | 1,042 | 99.9% | 15.4% |
| 0.85 | 73 | 679 | 921 | 99.9% | 15.3% |
| 0.90 | 50 | 697 | 687 | 99.9% | 21.0% |
| 0.95 | 22 | 702 | 382 | 99.9% | 38.6% |

The cut with the most groups is **0.65**. `configs/keywords.yaml` now holds `cut: 0.65` with
the date. `min_items`, `min_keywords` and `attach` were not changed. Every cut of the sweep
passes the three checks.

### One step by hand

`canon_v6` was created before migration `0007`, so it had no `keyword_groups` and no
`keyword_group_members`. `prepare_schema` creates tables only for a schema with no `posts`
table. A throwaway script, not committed, created exactly those two tables in `canon_v6`
from the models, with the search path on `canon_v6`. It touched no other table and no
other schema. `## Discovered` holds the general fact.

### The build

`keywords build --schema canon_v6`, exit code 0:

```
keywords: 2888 in use, 0 deleted, 2888 embedded on cpu, 353s
groups: 100 at cut 0.65, 468 of 702 head keywords inside, 1054 more joined, 2 names used twice
items: 1566 with keywords; with a group 99.5% ok; largest main group 14.4% ok; 100 groups ok
model calls: 100 for $0.0006, 0 names from the cache
```

1,366 of the 2,888 keywords are in no group. The numbers are those of the sweep line at
0.65.

### The stop rules

| Stop when | Measured | |
|---|---|---|
| a check fails: under 85% of items with a group | 99.5%, 1,558 of 1,566 | ok |
| a check fails: the largest main group over 40% | 14.4%, 226 of 1,566 | ok |
| a check fails: under 8 groups | 100 | ok |
| under 70% of the posts that were `other` only have a group | 99.2%, 375 of 378 | ok |
| more than 20% of the names failed | 0 of 100 | ok |

`canon_v5` has 382 posts whose items carry `domain` `other` and no other `domain` value.
378 of them have an item in `canon_v6`.

### Recorded, with no bar

**The old areas.** By post, over the 1,377 posts that have an item in both schemas. The
best F1 against the posts of each old area:

| Old area | Posts | One keyword | One group, through any keyword | One group, as main group |
|---|---|---|---|---|
| `ai` | 449 | 0.84 «искусственный интеллект» | 0.86 Искусственный интеллект | 0.64 Искусственный интеллект |
| `software` | 484 | 0.40 «искусственный интеллект» | 0.47 Программное обеспечение | 0.26 Искусственный интеллект |
| `hardware` | 198 | 0.40 «технологии» | 0.56 Мобильные устройства | 0.36 Мобильные устройства |
| `telecom` | 91 | 0.40 «интернет» | 0.43 Международные связи | 0.25 Интернет и сети |
| `media`, proposed | 161 | 0.53 «кино» | 0.72 Кинематограф | 0.63 Кинематограф |
| `gaming`, proposed | 117 | 0.53 «видеоигры» | 0.64 Игровая индустрия | 0.61 Игровая индустрия |
| `finance`, proposed | 38 | 0.32 «банки» | 0.46 Банковский сектор | 0.29 Банковский сектор |
| `retail`, proposed | 30 | 0.31 «розничная торговля» | 0.30 Ресторанный бизнес | 0.28 Торговля и продажи |
| Mean | | 0.47 | 0.56 | 0.41 |

**Movement.** The 742 items of the posts of the first seven days, 2026-09-14 to 2026-09-20,
carry 1,731 keywords, 376 of them in the head. Grouped alone at the same settings they give
57 groups. **50 of the 57 are found again** in the groups of all fourteen days: more than
half of the keywords of the group sit together in one of the 100 groups. Their own checks:
98.9% of items with a group, largest main group 14.3%.

**The minutes of each part.**

| Part | Time |
|---|---|
| The sweep, whole command | 461 s, 438 s of it embedding |
| The build, whole command | 554 s |
| of it: embedding 2,888 keywords on `cpu` | 353 s |
| of it: 100 naming calls, one at a time | 185 s by the call log |
| The centring, the clustering and the joining, measured again in memory | 1.3 s |

One naming call ran over its 60 seconds and one got HTTP 429. Each was retried once and
then succeeded. The 100 calls cost $0.000593.

**The names used more than once.** «Игровая индустрия» names three groups (186, 43 and 35
items) and «Кибербезопасность» names two (193 and 36 items). The build reports that as
`2 names used twice`, because it counts the names and not the groups, and it changes nothing.
Corrected 2026-10-06: this paragraph first said that each name was on two groups.

**The twelve topics.** Each topic found a head keyword with a group. Nine found their own
word at a similarity of 1.00. The other three: «кино и сериалы» found «кино» (0.70), «налоги
и финансы» found «налоги» (0.87), and «еда и рестораны» found «рестораны» (0.84).

| Topic | Nearest head keyword | Its group | Items of the group |
|---|---|---|---|
| видеоигры | видеоигры | Игровая индустрия | 186 |
| кино и сериалы | кино | Кинематограф | 130 |
| искусственный интеллект | искусственный интеллект | Искусственный интеллект | 434 |
| налоги и финансы | налоги | Налоги и пошлины | 31 |
| смартфоны | смартфоны | Мобильные устройства | 158 |
| кибербезопасность | кибербезопасность | Кибербезопасность | 193 |
| космос | космос | Наука и космос | 38 |
| медицина | медицина | Здоровье и медицина | 39 |
| автомобили | автомобили | Автопром | 42 |
| музыка | музыка | Музыка и звук | 47 |
| еда и рестораны | рестораны | Ресторанный бизнес | 44 |
| образование | образование | Образование | 63 |

Whether the ten items under each topic are the right items is for the owner to read. No
number here judges that.

### The file, and how each part was computed

`eval/groups/canon_v6_2026-10-06.md`, 1,414 lines. A throwaway script, not committed, wrote
it once. It read the groups the build stored, through `item_groups`, `measure`, `centred`,
`group_points` and `groups_of_item` of `meshbowl.pipeline.keywords`. It wrote no row and
called no paid model. Grouped again in memory, the keywords gave the stored groups exactly.

1. **One page.** The three checks from `measure` over `item_groups`. The `other` posts as
   under "The stop rules". A failed name is a group with no `label_ru`.
2. **The topic test.** The local model embedded each topic text with the instruction of the
   config. The mean of the 2,888 keyword vectors was subtracted, and the vector scaled to
   length 1, as `centred` does for a keyword. The nearest of the 702 head keywords by
   cosine gives the group. The ten items are those with the highest share of their keywords
   in that group; on a tie, more keywords in the group first, then channel and message id.
3. **The `other` posts.** A post of `canon_v5` with an item, and no item that carries a
   `domain` value other than `other`, matched by channel and message id. The main group of
   each of their `canon_v6` items is counted. The twenty posts are the first twenty in the
   order of the sha256 of `channel/msg_id`.
4. **Every group,** by item count, largest first. Channels are the channels of the items
   with a keyword in the group. The ten keywords are the most used in items. The three
   sentences are the three items of part 2's order for that group.
5. **Forty joined keywords:** the members with `from_head` false, the first forty in the
   order of the sha256 of the keyword.
6. **What is left out:** the thirty keywords with no group that most items carry. Only 8
   items have no group, so the file shows all 8 and not twenty.

For the old areas, the posts of `ai`, `software`, `hardware` and `telecom` are the posts
with an item that carries that `domain` value in `canon_v5`. The posts of a proposed value
are the posts with an item in `tag_candidate_items` for that `domain` candidate. F1 is
`2·|both| / (|area| + |found|)`.

664 tests pass, as before, and 2 are deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-06 — `keywords build` computes the groups of keywords

ADR-129. Design in `docs/epics/keywords-and-groups.md`, "Step 2 — groups". This is the
command and its tests. It has not run on `canon_v6` or on `public` yet: that is the next
item.

```
meshbowl keywords build [--schema NAME] [--max-usd X] [--sweep]
```

### What changed

- **`src/meshbowl/pipeline/keywords.py`, new.** The nine steps of a build: clean, embed,
  centre, head, cluster, join, write, name, check. The parts that compute take arrays and
  need no database: `centred`, `cluster`, `group_points`, `groups_of_item`, `measure`,
  `sweep_cuts`, `best_cut`.
- **An item's groups.** `item_groups(session)` returns, for each item with a keyword, its
  groups with the two counts, and the main group with the tie rule. It is a join; nothing
  is stored per item.
- **The three checks.** At least 85% of the items with a keyword have a group, the largest
  main group holds at most 40% of them, and there are at least 8 groups. The report prints
  each as `ok` or `FAILED`.
- **`--sweep`.** One line per cut from 0.50 to 0.95, and a mark on the cut with the most
  groups, the larger cut on a tie. It writes no row and builds no provider. Before the
  first build it embeds the keywords in memory and stores no vector.
- **The exit code** is 1 when a check fails, a naming call failed, the dollar ceiling
  stopped the build, a vector was unusable or the `embed` extra is missing. The work done
  is committed in every case.
- **The tables.** `keyword_groups` and `keyword_group_members` in `db/models.py`, and
  migration `0007`. Every build replaces every row of both.
- **`configs/keywords.yaml`, new,** as in "Settings" of the epic. The cut is 0.80 from the
  trial; the sweep on `canon_v6` replaces it.
- **`configs/models.yaml`:** the stage `group_namer`. It has the canonicalizer's model and
  endpoint, temperature 0, reasoning off, structured outputs, 100 output tokens and 60
  seconds.
- **`Embedder.embed` takes an optional instruction.** `embed run` passes none, so its
  vectors do not change. `keywords build` passes the text of the config, and the real
  embedder puts it in front of each keyword as it is.
- **The label of a keyword vector** is the embedder's label, then `|kw:`, then the first 12
  hex characters of the sha256 of the instruction.
- **The naming call** goes through the cached provider, gets an `llm_calls` row with
  `ref_table='keyword_groups'`, and counts against `--max-usd`. A failed call leaves the
  name empty, and the next build asks again.
- **`pyproject.toml`:** `scikit-learn` is named in the `embed` extra and `numpy` in the
  dependencies. Both were installed already; the code now imports them. `uv.lock` follows.
- **`cli.py`:** `cmd_keywords_build`, wired like `embed run`, and the two printers.

The report of a build, with numbers that show the format only:

```
keywords: 3412 in use, 12 deleted, 97 embedded on cpu, 41s
groups: 31 at cut 0.80, 402 of 517 head keywords inside, 688 more joined, 1 name used twice
items: 1560 with keywords; with a group 96.0% ok; largest main group 17.2% ok; 31 groups ok
model calls: 4 for $0.0001, 27 names from the cache
```

### Three points the design left open, and how they are built

- **The cut is read as a cosine distance.** The design says "average linkage, cosine
  distance, cut at `cut`". So `cut: 0.80` joins keywords whose average similarity is over
  0.20. The real model agrees with this reading: two keywords of one area have a median
  similarity of 0.19 after the centring, so a cut read as a similarity of 0.80 would join
  nothing.
- **The sweep embeds in memory.** It "writes nothing", and it runs before the first build,
  when no keyword has a vector.
- **`max_per_item` is in two places.** The file names 15, and the canon run reads 15 from
  `MAX_KEYWORDS_PER_ITEM` in code. A test holds them together. `## Discovered` has it.

### The live database

`alembic upgrade head` ran on `public`, which is now at `0007`. `uv run alembic check` exits
0. The two new tables are empty: no `keywords build` was made on `public`. The downgrade to
`0006` and the upgrade back were run on the test copy `meshbowl_migrations`.

### The tests

`tests/test_keywords.py`, new: the list under "Testing", "Step 2" of the epic. Every vector
is set by hand through `FakeEmbedder`, which now takes a table of vectors and records the
instruction it was given.

- A keyword with no item is deleted.
- Only keywords with no vector under the label are embedded, with the instruction passed
  on. The stored vector is the model's own and has length 1; it is not centred.
- Head keywords with near vectors form a group, and a cluster of two forms none.
- A rare keyword near a centre joins it, a far one stays out, and five shuffles of the
  keywords give the same groups. The centre is weighted by item count.
- A second build of the same data gives the same groups, asks the model nothing, loads no
  embedding model, and writes new group ids.
- A changed instruction embeds every keyword again.
- A name is asked with the 15 most used keywords, ties in code-point order, and once per
  list.
- A failed naming call leaves the name empty and the report not ok. The next build asks
  only for that name.
- Each check fails where it should, alone and through a build, and the groups are written
  all the same.
- `item_groups` returns the two counts and the main group, with the tie rule.
- `--sweep` writes no row, asks nothing, and loads no model after a build.
- The dollar ceiling, an unusable vector, one head keyword alone, a missing extra.
- The command: the four report lines word for word, the `FAILED` marks, the exit codes, the
  sweep lines and the parser. Importing the command imports neither `scikit-learn` nor
  `torch`.

Two tests join `tests/test_embedder.py`: the real embedder puts an instruction in front of
each text, and `embed run` passes none.

The real-model test, `uv run pytest -m model`: on 20 keywords of four areas, with the
instruction and the centring, the median similarity inside one area is at least 0.15 above
the median between two areas. Measured: 0.19 against −0.13. Without the centring the two
medians are 0.53 and 0.34.

664 tests pass, up from 599, and 2 are deselected. `uv run pytest -m model` gives 2 passed.
`test_migrations_match_models` ran and passed. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-06 — The corpus has keywords: `canon_v6`, and no stop rule fired

ADR-127, ADR-128. Design in `docs/epics/keywords-and-groups.md`, section "The corpus run,
`canon_v6`". The frozen corpus was canonicalized again from nothing, on the prompt with rule
10 and two axes, into scratch schema **`canon_v6`**, and embedded. The model wrote a median
of 7 keywords per item. None of the seven stop rules fired.

### The runs

| Command | Result |
|---|---|
| `corpus load 2026-09-14_2026-09-27 --schema canon_v6` | 14 channels, 1,839 posts, 2 aliases |
| `facets seed --schema canon_v6` | 16 values in 2 axes, 6 aliases |
| `canon run --schema canon_v6 --dry-run` | 1,836 posts, estimated $0.1802 |
| `canon run --schema canon_v6 --max-usd 0.60` | 1,566 items, no failed call, $0.1831, 900 s |
| `embed run --schema canon_v6` | 1,566 embedded on `cpu`, 492 s, 3.2 items a second |

The pass output of the one `canon run`:

```
1839 post(s): 1986 called, 14 cached, 1566 items (0.85 per post)
keywords: 6.21 per item, 0 items with none; fragment mismatches: 4 (99.7% verified); dropped entities: 0
second try: 164 posts (0 for language, 48 for keywords), 158 accepted; 0 sentences still not Russian, 2 items left with Latin keywords only
schema total: 1566 items, 99.7% verified, 6.21 keywords per item
skipped: 3 no_text
```

- **One pass was enough.** No first call failed, so there was nothing for a second plain
  pass to repair. Failed calls per pass: 0.
- **No `--refresh` pass.** `canon_v6.llm_calls` holds no `error` row of stage
  `canonicalizer_retry`.
- The provider answered 3 calls with HTTP 429. Each was retried once and then succeeded.
- The estimate was $0.21 and 343 output tokens a first call. The run cost $0.1831 and a
  first call gave 269.9 output tokens.

### The seven stop rules

| Stop when | Measured | |
|---|---|---|
| the median of keywords per item, as the model wrote them, is under 5 | 7 | ok |
| there are fewer than 2.0 names per item | 2.73 | ok |
| more than 10% of the keywords the model wrote were dropped as names | 4.6%, 503 of 10,832 | ok |
| more than 3% of items are left with Latin keywords only | 0.1%, 2 of 1,566 | ok |
| more than 10% of the second calls failed | 0 of 162 | ok |
| the verified share of quotes is under 97% | 99.7%, 1,562 of 1,566 | ok |
| a post still has a failed first call | 0 posts | ok |

### The numbers

| | `canon_v5` | `canon_v6` |
|---|---|---|
| News items | 1,571 | **1,566** |
| Posts with items | not recorded | **1,422** |
| Verified fragments | 1,571 of 1,571, 100.0% | **1,562 of 1,566, 99.7%** |
| Posts with text and an empty answer | 425 | **414** |
| Names per item | 2.46 | **2.73**, 4,273 names |
| Posts tried again | 102 | **164** |
| of them for a bad quote | 102 | **119** |
| of them for language | 0 | **0** |
| of them for keywords | not built | **48** |
| Second answers accepted | 102 | **158** |
| Second calls that failed | 0 | **0** |
| Failed first calls in pass 1 | 8 | **0** |
| Mean output tokens of a first call | 261 | **269.9** |
| Cost, as `canon run` reports it | $0.1741 | **$0.1831** |

A post with two reasons is counted under both, so 119 and 48 give 167 for 164 posts. The 4
items with an unverified quote are `neuroset_vidit/13977`, `provod/23387`, `provod/23622`
and `whackdoor/31518`.

Calls and cost per stage, from `canon_v6.llm_calls`:

| Stage | Rows | From the cache | Real calls | Errors | Cost | Mean output tokens |
|---|---|---|---|---|---|---|
| `canonicalizer` | 1,836 | 12 | 1,824 | 0 | $0.1328 | 269.9 |
| `canonicalizer_retry` | 164 | 2 | 162 | 0 | $0.0503 | 289.6 |

The 12 and 2 cached rows of a cold run are posts whose prompt is byte for byte the prompt of
an earlier post, as in `canon_v5`. The mean input of a real first call is 1,258 tokens.

### The keywords

| | Per item: 10th percentile | Median | 90th percentile | Mean | Largest | Total |
|---|---|---|---|---|---|---|
| As the model wrote them | 5 | **7** | 8 | 6.92 | 621 | 10,832 |
| As stored | 5 | **6** | 8 | 6.21 | 15 | 9,725 |

| Dropped by code | Count |
|---|---|
| Empty | 0 |
| Over 64 characters | 0 |
| Repeat inside one item | 153 |
| Equal to a `company`, `product` or `person` of the same item | 503 |
| Past the first 15 | 451 |

- 10,832 written, less 1,107 dropped, is the 9,725 stored.
- **Items with no keyword: 0.**
- **Distinct keywords: 2,888.** 1,771 of them, 61.3%, are on one item only. 702 are on at
  least three items, which is the head a build will cluster.
- **With no Cyrillic letter: 191 of the 2,888, 6.6%.** They are 373 of the 9,725 uses,
  3.8%. The most used are `apple` 32, `iphone` 23, `ios` 18, `android` 13, `steam` 9.
- **Equal to any name of kind `company`, `product` or `person` in the schema: 132 of the
  2,888, 4.6%.** They are 1,011 of the 9,725 uses, 10.4%, because «искусственный
  интеллект» (404 uses) and «нейросети» (151) are also stored as a name somewhere.
- One item got 621 keywords from the model, `whackdoor/31768`. The cap kept 15, and all 15
  are Latin, so it is one of the two items left with Latin keywords only. The other is
  `whackdoor/31720`, with transliterated words like `lichnye_dannye`. Both posts had a
  second call, and neither second answer won.

The 40 most used keywords, with the number of items:

искусственный интеллект 404, технологии 346, нейросети 151, программное обеспечение 100,
безопасность 99, развлечения 81, разработка 81, видеоигры 78, интернет 78, игры 72, кино
72, россия 68, фильм 58, автоматизация 56, смартфоны 54, кибербезопасность 49, обновление
45, образование 43, мошенничество 41, смартфон 40, финансы 40, электроника 40, маркетинг
36, бизнес 34, релиз 34, киноиндустрия 33, тестирование 33, apple 32, музыка 32, аниме 30,
москва 29, дизайн 28, китай 28, премьера 28, анимация 27, гаджеты 27, инновации 27,
программирование 27, сериал 27, взлом 26.

### The soundness measurement

The measurement of ADR-104, on the `canon_v6` vectors. All 1,566 items have a vector on
`Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`.

| Pairs | Schema | Count | 10th percentile | Median | 90th percentile |
|---|---|---|---|---|---|
| Linked | `canon_v5` | 175 | 0.6561 | 0.8260 | 0.9303 |
| Linked | `canon_v6` | 182 | 0.6546 | **0.8108** | 0.9294 |
| All pairs of items from different channels | `canon_v5` | 1,104,099 | 0.1291 | 0.2151 | 0.3222 |
| All pairs of items from different channels | `canon_v6` | 1,097,840 | 0.1283 | **0.2142** | 0.3205 |

The two medians are 0.81 and 0.21, against 0.83 and 0.22 in `canon_v5`. The stop rule of
ADR-104 did not fire: the median of the linked pairs is far above the median of all pairs.

### `ESTIMATED_OUTPUT_TOKENS_PER_POST`

The mean `output_tokens` of the 1,824 non-replayed, successful canonicalizer calls in
`canon_v6.llm_calls` is 269.9, so the constant is 270 (ADR-079). That is the number it had:
`canon_v3` gave 267.7. Its comment and `docs/epics/canonicalizer.md` now name `canon_v6`
and 2026-10-06 as the source.

### How each number was computed

- The table rows, the calls per stage, the names and the keyword usage are SQL on
  `canon_v6`, with `SET search_path TO canon_v6, public`. The calls per stage and the empty
  answers are the queries of the entry "Rule 3 names Russian" below, unchanged.
- The numbers "as the model wrote them", the five drop counts and the second tries by reason
  are not in any table, and `canon run` does not print the drop counts. A throwaway script,
  not committed, read them back: for each post it built the prompt, read the first answer
  from the LLM cache, and the second answer where the first one owed a second try. It chose
  between the two with the run's own `parse_items` and `_owed_second_try`. It called no
  model and wrote no row. Its items are the stored items for all 1,836 posts with text.
- The percentiles are over all 1,566 items, with linear interpolation.
- The two soundness queries are those of the entry "The frozen corpus is embedded, and the
  vectors are sound" below, unchanged. Run on `canon_v5` they gave its recorded numbers
  again.
- Names per item is the rows of `news_entities` over the rows of `news`.
- A keyword "equal to a name of the schema" is a keyword text that equals the keyword
  normal form of an `entities.name` of kind `company`, `product` or `person`.

599 tests pass, as before, and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-06 — Keywords in the canon run, and the old axes leave the prompt

ADR-125 to ADR-128. Design in `docs/epics/keywords-and-groups.md`, "Step 1 — keywords in
the canon run". This is the code. The corpus run `canon_v6` is the next item, and no model
was called for this one.

Before this, the main model picked an item's subjects from two fixed lists, `domain` and
`industry`. Now it writes free keywords, and code limits them.

### What changed

- **The prompt.** `_INSTRUCTIONS` gains rule 10 in the wording of the epic, word for word.
  Rules 1 to 9 are not changed. The vocabulary block shows `event_type` and `geo` only.
- **The schema.** `NEWS_SCHEMA` loses `domain` and `industry`, also as axes of a proposal.
  It gains `keywords`, an array of strings with no limit. `entities` and `keywords` are in
  `required`.
- **The axes in code.** `AXIS_KEYS` is `event_type` and `geo`. `DOMAIN`, `INDUSTRY`,
  `MULTI_AXES`, `SINGLE_AXES`, `NewsItem.domains` and the two old entries of
  `AXIS_FALLBACK` are gone. An axis now holds one object, so `_claims_for` reads no array.
- **Keywords of one item.** `parse_items` runs the five steps of the epic in order: the
  normal form (`normalize_keyword`), empty or over 64 characters, repeats, names of kind
  `company`, `product` or `person`, the first 15. Each drop has its own counter in
  `CanonCounters`: `keywords_empty`, `keywords_too_long`, `keywords_repeated`,
  `keywords_named`, `keywords_over_cap`. An item with no keyword left is kept and counted
  in `items_without_keywords`.
- **The keyword check.** An item with at least one keyword, none of them with a Cyrillic
  letter, on a post that has one, is counted in `items_latin_keywords`. `_owed_second_try`
  reads that counter. So such a first answer starts the one second call of the post, and
  such a second answer does not win. `CanonReport` gains `second_tries_for_keywords`.
- **The tables.** `keywords` and `news_keywords` in `db/models.py`, and migration `0006`.
  `replace_news` writes them with one insert and one select per post. A keyword that is
  already stored keeps its row, so a vector of a later `keywords build` survives a run.
- **The export.** `canon export` gains `keywords` on each item line, in the stored order.
- **The pass output.** The line that held `domain=other` now starts with the keywords. The
  `second try` line and the `schema total` line each gain keyword numbers:

  ```
  keywords: 6.11 per item, 3 items with none; fragment mismatches: 2 (99.9% verified); dropped entities: 0
  second try: 107 posts (3 for language, 5 for keywords), 104 accepted; 1 sentence still not Russian, 2 items left with Latin keywords only
  schema total: 1571 items, 100.0% verified, 6.08 keywords per item
  ```

  The numbers show the format only. `domain_other_share` is gone from `CanonReport` and
  `SchemaTotals`.
- **The config.** `configs/facets.yaml` loses `domain`, `industry` and the `domain`
  aliases. It now seeds 16 values, not 39.
- **Not changed.** `FACET_KEYS` and the check `ck_facets_key` still allow the four keys.
  The rows of the two old axes stay in every database, and nothing reads them:
  `load_vocabulary` reads only the axes of `AXIS_KEYS`. `canon probe` is not changed.
  `ESTIMATED_OUTPUT_TOKENS_PER_POST` is still 270; the `canon_v6` run sets it.
- **The docs.** `docs/epics/canonicalizer.md`: the sections "The prompt", "The output
  schema", "Facets: the gate and the fallbacks", "Errors and edge cases" and "Testing" say
  what is built now and point to the new epic. The pass line in "The check (ADR-110)" has
  the new form. `docs/epics/keywords-and-groups.md`: the status line, and a "Built" note
  with the pass output.

### The live database

`alembic upgrade head` ran on `public`, which is now at `0006`. `uv run alembic check`
exits 0. The two new tables are empty: no `canon run` was made on `public`. Its `facets`
table still holds four axes, and the prompt built from it shows two, with no Cyrillic
letter and no `domain` or `industry` in its 4,527 characters. The downgrade to `0005` and
the upgrade back were run on the test copy `meshbowl_migrations`.

### The tests

The list under "Testing", "Step 1" of the epic, with `FakeProvider`:

- the normal form, with `c++`, `c#` and `#ии`, ten cases;
- each drop rule with its counter, a name of kind `other` that survives, the cap of 15,
  and the cap counted after the other drops;
- an item with no keyword is kept and counted, in three cases;
- the keyword check in the stage: Latin only is counted, one Cyrillic keyword passes, a
  post with no Russian is not checked;
- the schema requires `entities` and `keywords`, sets no limit, and rejects an answer or a
  proposal that names `domain` or `industry`;
- rule 10 word for word after rule 9, no Cyrillic letter, no old axis in the prompt;
- the write, the cascade, a re-run that replaces the links, a stored vector that survives;
- keywords in the export in the stored order, and the replay is free and byte-identical
  with keywords in the bytes;
- the second try: Latin-only keywords start exactly one call, a post with no Russian
  starts none, a second answer with Latin-only keywords does not win, three reasons on one
  post start one call, and the ceiling case;
- the three printed lines, alone and through the command;
- a database that still holds a `domain` row: two axes in the prompt, no item with a value
  of it, and `facets seed` leaves the row alone.

The tests and fixtures that named the old axes are rewritten for `event_type` and `geo`.
Four tests are gone with the behaviour they tested: an unknown `industry` value that is
dropped, four domains trimmed to three, two unknown domains on one `other`, and a second
test of an unknown `event_type` that repeated the first.

599 tests pass, up from 544, and 1 is deselected. `test_migrations_match_models` ran and
passed. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-05 — The comment above `dedup_arbiter` names Jev as a candidate

ADR-122. One more line in the comment block above `dedup_arbiter` in `configs/models.yaml`.
It says that Jev is a candidate to measure for `dedup_arbiter` when the arbiter is built.

The change is 1 comment line. No value in the file changes, and no test changes.

544 tests pass, as before, and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-05 — `canon run` counts the second calls that failed

ADR-124. Design in `docs/epics/canonicalizer.md`, section "The second try (ADR-094)".
Before this, a failed second call was only a `canon_second_call_failed` log line. The pass
output did not show it.

### What changed

- `Canonicalize`: when the second call of a post fails, the call is counted in the new
  `second_calls_failed` of `CanonReport`. The post is written with its first answer and
  `canon_second_call_failed` is logged, both as before.
- A second call that succeeded and whose answer was rejected or lost is not counted.
- `_print_canon`: when the number is above 0, one more line directly after the `second try`
  line: `17 second calls failed`, or `1 second call failed`. The line of ADR-120 comes
  after it.
- The scope does not change: a plain run does not try such a post again, `--refresh` does.
  `--dry-run` is not changed. `old_items_kept` keeps its meaning.
- `docs/epics/canonicalizer.md`, section "The second try (ADR-094)": the count and the line.

### The tests

Six new tests with `FakeProvider`. All six fail without the change.

- A failed second call counts 1, writes the first answer, logs the event once and prints
  the line.
- A second answer that is empty, has a quote mismatch or is rejected counts 0 and prints no
  such line. These are three cases of one test.
- A run with no second call prints no such line.
- The line is in the plural for 17 calls and stands before the line of ADR-120.

544 tests pass, up from 538, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — The sweep line names no alias for a channel that no page named

ADR-121. Before this, a channel that stopped before its first page printed
`provod (as provod): 0 page(s)`. That reads as an alias, and there is none.

- `_print_sweep`: ` (as <requested>)` is added only when a page named the channel and that
  name differs from the requested one. With no canonical name the line starts with the
  requested name alone.

Two new tests in `tests/test_collector.py`. The first fails without the change: a result
with no canonical name and an error prints a line that starts with `provod: 0 page(s)` and
holds no `(as`. The second keeps the alias for a result whose canonical name differs.

538 tests pass, up from 536, and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-05 — The `deepseek/deepseek-v4-flash-0731` price row says that it matches no pinned endpoint

ADR-115. A comment on that row in the `prices:` block of `configs/models.yaml`. It says
that 0.01 / 1.28 matches neither endpoint its stages pin: DeepInfra is 0.06 / 0.18 and
OpenInference is 0.0198 / 1.664, read live on 2026-10-04. The row must be verified again
before a stage uses it.

The change is 3 comment lines. The numbers of the row stay, and no test changes.

536 tests pass, as before, and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-05 — The three unbuilt stages are marked as placeholders in `configs/models.yaml`

ADR-113. One comment above `dedup_arbiter` covers `dedup_arbiter`, `editor` and
`channel_profiler`. It says that their model `deepseek/deepseek-v4-flash-0731` is a
placeholder from before ADR-069, and that each stage picks its model by measurement when it
is built.

The change is 4 comment lines. No value in the file changes, and no test changes.

536 tests pass, as before, and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff
commands exit 0.

## 2026-10-05 — `canon run` counts the posts that keep items of an earlier run

ADR-120. Design in `docs/epics/canonicalizer.md`, section "Re-running". Before this, a
`--refresh` run whose call failed for a post left that post's old items in place and said
nothing about it.

### What changed

- `Canonicalize`: when the first call of a post fails, or its answer is rejected, and the
  post already has `news` rows, the post is counted in the new `old_items_kept` of
  `CanonReport`. The run logs `canon_old_items_kept` at warning with the post id. The old
  items stay, as before.
- `_print_canon`: when the number is above 0, one more line after the `second try` line:
  `3 posts keep items of an earlier run`, or `1 post keeps items of an earlier run`.
- The number can only be above 0 with `--refresh`. `--dry-run` is not changed.
- A failed second call is not counted: that post is written with its first answer.
- `docs/epics/canonicalizer.md`, section "Re-running": the count and the line.

### The tests

Four new tests with `FakeProvider`. All four fail without the change.

- `--refresh` on a post with items whose call fails counts 1, logs the post id, leaves the
  items as they were and prints the line. The same with a rejected answer.
- A failed call on a post with no items counts 0 and prints no such line.
- The line is in the plural for 3 posts.

536 tests pass, up from 532, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — An HTTP error status is a failed fetch for the collector

ADR-119. Design in `docs/epics/sweep-gap.md`, parts "Pass 1" and "Pass 2". Before this, a
page with a status like 404 or 500 was stored as a page with no posts. The channel's result
had no error, so the sweep exited 0. In pass 2 it counted as no progress, so three such
answers in a row abandoned a gap.

### What changed

- `Collector._fetch`: a page whose status is not 200 and that carries no throttle signal is
  handled like `FetchFailed`. Its `fetch_log` row is written once, `result.error` is its
  `HTTP <status>` text, and `None` is returned. It is not stored as a page, and
  `result.pages` does not count it.
- So pass 1 ends as stopped by the source and pass 2 does not run after it. In pass 2 the
  gap's cursor and `stalled` stay as they were. The sweep exits 1.
- 429 and 403 are not changed: they carry a throttle signal. The adapter, the breaker and
  `corpus capture` are not changed.
- The comment in `_collect_new_posts` on a page without a cursor is corrected.
- `docs/epics/sweep-gap.md`: "Stopped by the source" in pass 1, and the sentence of pass 2
  on what ends the pass with nothing changed, both name an HTTP error status.

### The tests

Four new tests with the fake adapter. All four fail without the change.

- A 500 on the first page of pass 1 gives the error `HTTP 500`, one `fetch_log` row and no
  gap. Pass 2 makes no request after it.
- A 500 on the second page of pass 1 opens the gap from the last good cursor.
- A 500 on the page of pass 2, three sweeps in a row, leaves the gap in place with
  `stalled` at 0.
- The `sweep` command exits 1 for such a channel and reports it as failed.

532 tests pass, up from 528, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — A sweep commits after each channel

ADR-118. Design in `docs/epics/sweep-gap.md`, section "Transaction". Before this, a sweep
committed once at its end, so an exception in one channel lost the posts of every channel
of that sweep.

### What changed

- `Collector.sweep` commits the session after each `collect_channel` returns, before the
  next channel starts. `collect_channel` itself does not commit, so the posts, the
  `fetch_log` rows and the gap rows of one channel still commit together.
- An exception is not caught. It still stops the sweep and reaches the caller, and
  `session_scope` then rolls back only the channel it happened in.
- The Redis daily budget is not changed: the requests of the lost channel stay counted.
- `docs/epics/sweep-gap.md`: "Transaction" describes the commit per channel and what an
  exception now loses. "Out of scope" loses "No change to the one commit per sweep".

### The test

One new test with the fake adapter: three channels, and the second raises a `RuntimeError`
on its second page. After it the 10 posts and the 2 `fetch_log` rows of the first channel
are stored, nothing of the second is, the third was never requested, and the exception
reached the caller. Without the commit the test fails: the first channel is lost too.

528 tests pass, up from 527, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — The unused column `channels.backfilled_to_msg_id` is gone

ADR-117. Nothing read or wrote the column since `0001`, and ADR-107 refused to reuse it.

### What changed

- `db/models.py`: `Channel` loses the column.
- Migration `0005` drops it. Its downgrade adds it back as a nullable `BigInteger`. `0001`
  is not edited.
- `docs/epics/sweep-gap.md`: the two sentences that name the column say that ADR-117
  removed it.

### On `public`

- Before the upgrade, 0 of the 14 rows of `public.channels` held a value in the column.
- `alembic upgrade head` ran `0004 -> 0005`. `public` is at `0005`.
- `uv run alembic check` exits 0.
- A schema made by `corpus load --schema` is built from the models and is not migrated. The
  old ones keep the column, and nothing reads it.

527 tests pass, as before, and 1 is deselected. `test_migrations_match_models` ran live.
`mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-05 — The live `kod_ru` items of `public` are on the new prompt

ADR-112. Design in `docs/epics/canonicalizer.md`, part "The live channel". The cold run
into `canon_v5` passed its stop rules, so `kod_ru` in `public` was canonicalized again and
embedded. No code changed.

### The steps

| Step | Result |
|---|---|
| `canon run --channel kod_ru --refresh --dry-run` | 123 posts, estimated $0.0125 |
| `canon run --channel kod_ru --refresh` | 123 posts, 115 called, 9 cached, 159 items, cost $0.0092, 51 s |
| `embed run` | 159 items embedded on `cpu`, 57 s, 2.8 items a second |

The pass line: `second try: 1 posts (0 for language), 1 accepted; 0 sentences still not
Russian`.

### The numbers

| | Before | After |
|---|---|---|
| Items | 164 | **159** |
| Posts that gave an item | 115 of 123 | **111 of 123** |
| Sentences with no Cyrillic letter | 3 | **0** |
| Posts tried again | 2 | **1** |
| Posts tried again for language | not built | **0** |
| Second answers accepted | 2 | **1** |
| Verified fragments | 100.0% | **100.0%** |
| `domain=other` | 18.3% | **12.6%** |
| Items with a vector | 164 of 164 | **159 of 159** |

- **Cost:** $0.0092, all of it 115 real first calls, by `public.llm_calls`.
- **From the cache:** 8 first calls and the one second call. The frozen corpus holds the
  same posts with the same prompt, so the run into `canon_v5` had paid for them.
- **Failed calls:** none. The run reported no failed call, and `public.llm_calls` got no
  `error` row of any stage. So the command ran once.
- The run removed 5 pending tag candidates that no item proposes any more.
- The other 13 channels of `public` were not touched. They hold no items, as before.

The totals line of `embed run`: `schema total: 159 items, 159 with a vector, 0 on another
model`.

## 2026-10-05 — Rule 3 names Russian, and `canon_v5` has no English sentence

ADR-111, ADR-112. Design in `docs/epics/canonicalizer.md`, section "The language check".
Rule 3 of the prompt now says "Never translate: a Russian post gets a Russian sentence."
The frozen corpus was canonicalized again from nothing into scratch schema **`canon_v5`**
and embedded. No stop rule fired.

### What changed

- `_INSTRUCTIONS` in `pipeline/canonicalizer.py`: rule 3 gains the sentence above. The rest
  of the rule and every other rule are as they were.
- One new test: the system part holds the new rule 3 and still contains no Cyrillic. The
  rules are wrapped, so the test reads them with the line breaks folded.

527 tests pass, up from 526, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

### The runs

| Command | Result |
|---|---|
| `corpus load 2026-09-14_2026-09-27 --schema canon_v5` | 14 channels, 1,839 posts, 2 aliases |
| `facets seed --schema canon_v5` | 39 values in 4 axes, 15 aliases |
| `canon run --schema canon_v5 --dry-run` | 1,836 posts, estimated $0.1864 |
| `canon run --schema canon_v5 --max-usd 0.50`, pass 1 | 1,563 items, 8 failed calls, $0.1734, 793 s |
| the same command, pass 2 | 8 called, 425 cached, 8 items, no failed call, $0.0007, 25 s |
| `embed run --schema canon_v5` | 1,571 embedded on `cpu`, 435 s, 3.6 items a second |

The pass line of pass 1: `second try: 102 posts (0 for language), 102 accepted; 0 sentences
still not Russian`. The last totals line: `schema total: 1571 items, 100.0% verified,
domain=other 36.9%`.

- All 8 failed calls are first calls with the error `response hit the 4000-token cap`.
  Pass 2 called them again and all 8 succeeded.
- `canon_v5.llm_calls` holds no `error` row of stage `canonicalizer_retry`. So no pass with
  `--refresh` ran.

### The numbers

| | `canon_v4` | `canon_v5` |
|---|---|---|
| News items | 1,593 | **1,571** |
| Verified fragments | 1,592 of 1,593, 99.9% | **1,571 of 1,571, 100.0%** |
| `domain=other` | 37.5% | **36.9%** |
| Posts with text and an empty answer | 421 | **425** |
| Posts tried again | 107 | **102** |
| Posts tried again for language | not built | **0** |
| Second answers accepted | 106 | **102** |
| Sentences with no Cyrillic letter | 25 | **0** |
| Sentences still not Russian, as the run reports | not built | **0** |
| Sentences with Cyrillic and at least as many Latin letters | 8 | **11** |
| Failed calls in pass 1 | 0 | **8** |
| Posts still failing after pass 2 | 0 | **0** |
| Cost, as `canon run` reports it | $0.0359, first calls from the cache | **$0.1741**, a cold run |

The three stop rules, and what was measured:

- More than 12 posts tried again for language: there were **0**.
- More than 5 sentences still not Russian: there are **0**.
- A verified share under 97%: it is **100.0%**.

Items, empty answers and `domain=other` have no bound. They moved by 22 items, 4 posts and
0.6 points.

Calls and cost per stage, from `canon_v5.llm_calls`, both passes:

| Stage | Rows | From the cache | Real calls | Errors | Cost |
|---|---|---|---|---|---|
| `canonicalizer` | 2,269 | 437 | 1,832 | 8 | $0.1397 |
| `canonicalizer_retry` | 102 | 3 | 99 | 0 | $0.0344 |

- The 8 failed calls were charged $0.0045. They are in the $0.1397.
- Pass 1 was cold and still had 12 cache hits of stage `canonicalizer`. 12 posts have a
  prompt that is byte for byte the prompt of an earlier post: the 1,836 posts with text
  give 1,824 different prompts.
- Of the 437 cached rows, 425 are the empty answers that pass 2 read again.

### The sentences with Cyrillic and at least as many Latin letters

All 11 were read. Each is correct Russian around product names.

| Post | Sentence |
|---|---|
| `concertzaal/18829` | На конференции Yandex Scale 2026 представлены продукты Yandex Cloud для бизнеса: Алиса AI Про, SourceCraft, DataLens Platform и Yandex Security. |
| `exploitex/36868` | Rockstar анонсировала коллекционное издание GTA VI: The Goodtime State Vice City Collection стоимостью $399,99. |
| `kod_ru/27707` | Softline перевела компанию РЕХАУ на Jira и Confluence от EvaTeam. |
| `kod_ru/27760` | Motorola представила флагманский смартфон Signature 27 с процессором Snapdragon 8 Elite Extreme Gen 6 и камерами от Bang & Olufsen. |
| `kod_ru/27780` | Microsoft представила планшет Surface Pro и ноутбук Surface Laptop на процессоре Snapdragon X2 Plus. |
| `provod/23449` | Вышла игра Discipline Simulator, доступная в Steam. |
| `provod/23534` | Игра Control Resonant получила 84 балла на Metacritic. |
| `provod/23575` | Игра SLAM TANK вышла в Steam. |
| `provod/23618` | Игра Woman Simulator вышла в Steam. |
| `technomotel/23257` | Игра Half Grip выйдет в Steam. |
| `whackdoor/31684` | Игра SLAM TANK вышла в Steam. |

### The soundness measurement

The measurement of ADR-104, on the `canon_v5` vectors. All 1,571 items have a vector on
`Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`.

| Pairs | Schema | Count | 10th percentile | Median | 90th percentile |
|---|---|---|---|---|---|
| Linked | `canon_v4` | 177 | 0.6707 | 0.8296 | 0.9273 |
| Linked | `canon_v5` | 175 | 0.6561 | **0.8260** | 0.9303 |
| All pairs of items from different channels | `canon_v4` | 1,132,263 | 0.1300 | 0.2168 | 0.3250 |
| All pairs of items from different channels | `canon_v5` | 1,104,099 | 0.1291 | **0.2151** | 0.3222 |

The two medians are 0.83 and 0.22, as in `canon_v4`. The 10th percentile of the linked
pairs is still above the 90th percentile of all pairs.

### The queries

The two soundness queries are the "linked pairs" and "all pairs" queries of the entry "The
frozen corpus is embedded, and the vectors are sound" below. They ran unchanged, with
`SET search_path TO canon_v5, public`. The same search path holds for the queries here.

The sentences with no Cyrillic letter, and those with Cyrillic and at least as many Latin
letters. On `canon_v4` the query gives 25 and 8:

```sql
SELECT count(*) AS items,
       count(fragment) AS verified,
       count(*) FILTER (WHERE canonical_sentence !~ '[А-Яа-яЁё]') AS no_cyrillic,
       count(*) FILTER (WHERE canonical_sentence ~ '[А-Яа-яЁё]'
           AND length(regexp_replace(canonical_sentence, '[^A-Za-z]', '', 'g'))
            >= length(regexp_replace(canonical_sentence, '[^А-Яа-яЁё]', '', 'g'))) AS mixed
FROM news;
```

Posts with text and an empty answer. It ran after pass 2, when no post was failing:

```sql
SELECT count(*) FROM posts p
WHERE btrim(coalesce(p.text, '')) <> ''
  AND NOT EXISTS (SELECT 1 FROM news n WHERE n.post_id = p.id);
```

Calls and cost per stage:

```sql
SELECT stage, count(*) AS calls, count(*) FILTER (WHERE from_cache) AS cached,
       count(*) FILTER (WHERE NOT from_cache) AS real_calls,
       count(*) FILTER (WHERE status <> 'ok') AS errors,
       round(sum(cost_usd)::numeric, 4) AS cost
FROM llm_calls GROUP BY 1 ORDER BY 1;
```

## 2026-10-05 — A translated sentence starts the second try

ADR-110. Design in `docs/epics/canonicalizer.md`, section "The language check". A Russian
post whose first answer holds an English sentence now gets the second call of ADR-094. No
model was called; the prompt and the corpus change in the next item.

### What was built

- `parse_items` counts a sentence that **fails**: it has no letter of `[А-Яа-яЁё]` and its
  post text has at least one. The counter `sentences_not_russian` sits beside
  `fragment_mismatches`. The item is not changed: the sentence is stored as written.
- The second call starts when the first answer has a fragment mismatch **or** a failed
  sentence. Still one second call per post and never a third.
- The second answer wins only when it also has no failed sentence. Otherwise the first
  answer is written as before.
- `CanonReport` gains the posts tried again for language. The failed sentences in what was
  written come from the counter. A post with a bad quote and a failed sentence is one post
  in the total and one among the language ones.
- The pass line of `canon run` now reads
  `second try: 107 posts (3 for language), 104 accepted; 1 sentence still not Russian`.
- Not changed: `--dry-run`, the file of `canon probe`, the prompt, the database schema,
  `news.lang`, the window, the logging, the charging and the two ceiling cases.

### The proof

19 new tests, all on `FakeProvider`. 8 are on the stage in `tests/test_canonicalizer.py`
and 11 are on the run in `tests/test_canon.py`. They cover the rows of the epic's "Testing"
table from "A translated sentence starts one second call" to "A bad quote, then a
translated answer". One more test holds the ceiling case: a translated first answer at the
ceiling starts no second call and is counted.

- Two existing tests assert the old pass line; they now assert the new one.
- Two deliberate faults were tried. A second try that ignores the language failed 6 tests.
  A check that treats every post as Russian failed 2 tests.

526 tests pass, up from 507, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — The gap repair closed a real gap on `yandex` in `public`

ADR-106. The live check of `docs/epics/sweep-gap.md` passed. Real pages behave like the
fake ones. No code changed.

### The steps

| Step | Result |
|---|---|
| `alembic upgrade head` | `public` went from `0003` to `0004` |
| `sweep --channel yandex`, run 1 | 2 pages, 13 posts seen, 13 new, `[ok, 1 gap open since 2026-10-05]` |
| `sweep --channel yandex`, run 2 | 2 pages, 17 posts seen, 5 new, 12 updated, `[ok, gap closed]` |
| `corpus capture --channel yandex --from 2026-09-28 --to 2026-10-04` | 5 pages, 39 posts seen, 21 in the window |
| compare by message id | 21 ids compared, none missing from `public.posts` |
| delete the snapshot directory | done; it was never committed |

### The numbers

- **Sweep runs:** 2. The design expected at most three, and the stop rule was five.
- **Pages:** 4, two in each run. One page of new posts and one page of the gap.
- **New posts:** 18. `yandex` went from 8 stored posts to 26.
- **The gap:** opened at cursor 5869 over floor 5834. The first gap page held only 4 posts
  and moved the cursor to 5846. The second went below the floor and closed it.
- **Ids compared:** 21, from 5818 to 5878. Every one is in `public.posts`.
- **First and last post now stored:** 2026-09-25 11:29 UTC and 2026-10-05 11:08 UTC.
- **`channel_gaps`:** no row for `yandex`.

Both sweep runs exited 0. The whole check made 9 requests: 4 for the sweeps and 5 for the
capture. No throttle signal came back.

## 2026-10-05 — A sweep records the gap it leaves, and later sweeps close it

ADR-106 to ADR-109. Design in `docs/epics/sweep-gap.md`. A sweep that stops before it
meets its stored posts now writes the gap down, and the next sweeps page back through it.
No live request was made; the live check on `yandex` is the next item.

### What was built

- Migration `0004` and the model `ChannelGap` add the table `channel_gaps`: the channel, the
  cursor, the floor, the stalled count and the time it opened. The check
  `before_msg_id > floor_msg_id` and the index on `channel_id` are in both.
- `collect_channel` runs two passes. Pass 1 reads new posts as before and opens a gap when
  it stops early above the stored posts. Pass 2 pages back from the newest gap. It does not
  run when the source stopped pass 1.
- `--pages` bounds each pass. The default of 1 is now up to two requests for a channel that
  has a gap. The help text says "in each pass".
- A pass 2 page with no posts, or with posts not below the cursor, is no progress. The
  third such sweep in a row deletes the gap and gives the channel the error `gap_abandoned`.
- The sweep line ends with `1 gap open since 2026-10-05` or `gap closed`. The last line
  counts the channels with an open gap. An open gap keeps exit code 0; an abandoned one
  gives 1.
- Three log events carry the channel, the cursor and the floor: `sweep_gap_opened`,
  `sweep_gap_closed`, and `sweep_gap_abandoned` at warning.

### One answer the design does not name

An HTTP error status other than 429 and 403 gives a page with no posts and no throttle
signal. In pass 1 the code treats it as a stop by the source. In pass 2 it counts as no
progress, because the page has no posts. `TODO.md` records it.

### The proof

37 new tests in `tests/test_collector.py`, all on the fake adapter. They follow tests 1 to
22 of the design, in its order. Test 23 is the existing `test_migrations_match_models`,
which now builds `0004`.

- A fake channel holds plain message ids and serves five to a page, so each cursor in a
  test can be worked out by hand.
- The breaker, the daily budget and the slow-response signal are the real ones. A test
  opens the breaker or spends the budget through the shared store, as a second process
  would.
- Each of 12 deliberate faults in the collector failed at least one test. Four did not at
  first; two tests were added and three were tightened.

507 tests pass, up from 470, and 1 is deselected. `mypy src/meshbowl` exits 0 and both
ruff commands exit 0.

## 2026-10-05 — One live channel went sweep, canonicalize, embed in `public`

ADR-099. `kod_ru` now has 8 days of posts in the working database, and every item of them
has a vector. This closes phase 4. No code changed.

### The steps

| Step | Result |
|---|---|
| `alembic upgrade head` | `public` went from `0002` to `0003` |
| `facets seed` | 39 values in 4 axes, 15 aliases |
| `sweep --channel kod_ru --pages 60 --backfill` | 6 pages, 116 posts seen, 103 new, 13 updated, 26 s |
| `canon run --channel kod_ru --dry-run` | 123 posts, estimated $0.0124 |
| `canon run --channel kod_ru --max-usd 0.25` | 123 posts, 164 items, cost $0.0098, 67 s |
| `embed run --channel kod_ru` | 164 items embedded on `cpu`, 37 s, 4.5 items a second |

### The numbers

- **Pages:** 6, so the page budget of 60 did not cut the sweep. The stop rule did not fire.
- **Posts stored:** 123 for `kod_ru`: the 20 from before and 103 new ones.
- **First and last post:** 2026-09-27 09:44 UTC and 2026-10-05 13:09 UTC, a span of 8 days.
- **Items:** 164, from 115 posts. 8 posts gave no item. 1.33 items per post.
- **Items with a vector:** 164 of 164, all on `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`.
- **Cost of the `canon run`:** $0.0098. That is 123 first calls for $0.0096 and 2 second
  calls for $0.0003, by `llm_calls`. The dry run had estimated $0.0124.

Also from the `canon run`: every quote verified (100.0%), 2 posts got a second try and both
answers were accepted, `domain=other` is 18.3% of the items, and no call failed. Three
calls met an HTTP 429 from the provider and succeeded on a retry.

`public` holds no items of the other channels, so its totals line is the same as the
channel's: `schema total: 164 items, 164 with a vector, 0 on another model`.

## 2026-10-05 — The frozen corpus is embedded, and the vectors are sound

ADR-099, ADR-104. Every item of `canon_v4` has a vector: 1,593 of 1,593, all on
`Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`. Items that share a link are far closer than items
that do not, so the stop rule did not fire.

### The first trial found a fault, and the check caught it

The first `embed run --schema canon_v4 --limit 10` stopped with exit code 1 and wrote
nothing: `stopped: a vector has length 1.0016, not 1`.

- The repository stores the weights as bfloat16. The locked libraries
  (`sentence-transformers` 6.1.0, `transformers` 5.17.0) load them as stored.
- In that precision, "normalized" vectors had lengths of 0.9984, 0.9992 and 0.9998 on three
  test sentences. The limit is 1 ± 0.001.
- It was also slow: 12 sentences took 5.43 s in bfloat16 and 1.18 s in float32, 4.6 times.
- `SentenceTransformerEmbedder.load` now calls `model.float()`. The lengths are 1.0000.
- The limit of the check was not changed. No vector from the bfloat16 model was stored.
- The padding side makes no difference in this library version: a sentence alone and in a
  mixed batch gave a similarity of 1.000000 with padding on either side. Left padding stays.

### The runs

All on `cpu`: the locked `torch` is 2.14.0+cpu.

| Command | Report line |
|---|---|
| `embed run --schema canon_v4 --limit 10` | `10 item(s): 10 embedded, … on cpu, 2s (4.5 items/s)` |
| `embed run --schema canon_v4` | `1583 item(s): 1583 embedded, … on cpu, 363s (4.4 items/s)` |
| `embed run --schema canon_v4`, again | `0 item(s): nothing to embed` |

The totals line after each of the last two: `schema total: 1593 items, 1593 with a vector,
0 on another model`. The full run took 6 minutes, under the 10 minutes of the design.

`uv run pytest -m model`: 1 passed, 470 deselected. With the extra installed, `uv run
pytest` gives 470 passed and 1 deselected, `mypy src/meshbowl` exits 0 and both ruff
commands exit 0. The model download needed six attempts on an unstable network.

### The soundness measurement

Cosine similarity, computed exactly over a join, with no `ORDER BY … LIMIT`.

| Pairs | Count | 10th percentile | Median | 90th percentile |
|---|---|---|---|---|
| Linked: different channels, each the only item of its post, the posts share a link that is not a `t.me` link | 177 | 0.6707 | 0.8296 | 0.9273 |
| All pairs of items from different channels | 1,132,263 | 0.1300 | 0.2168 | 0.3250 |

The median of the linked pairs, 0.83, is far above the median of all pairs, 0.22. Even the
10th percentile of the linked pairs is above the 90th percentile of all pairs.

The design counted 192 linked pairs. That count took a pair once for each link it shares.
There are 177 different pairs over 108 links, and the table uses them. Counted the other
way, the 192 rows give 0.6753, 0.8371 and 0.9403.

The ten closest pairs of items from different channels whose sentences differ. 18 more
pairs have the same sentence in both channels and are left out, as the design says.

| Cosine | First item | Second item |
|---|---|---|
| 0.9974 | `provod`: Инсайдер Kepler_L2 сообщил о выходе PlayStation 6 и нового Xbox в ноябре 2027 года и привел характеристики их графических чипов. | `whackdoor`: Инсайдер Kepler_L2 сообщил о выходе PlayStation 6 и нового Xbox в ноябре 2027 года и привел предполагаемые характеристики их графических чипов. |
| 0.9959 | `exploitex`: Игра Silent Hill: Townfall была слита на торренты за два дня до официального релиза. | `whackdoor`: Игра Silent Hill: Townfall была слита на торренты за два дня до релиза. |
| 0.9951 | `concertzaal`: The New York Times compiled a list of the top 100 best TV series of the 21st century based on surveys of hundreds of industry professionals. | `exploitex`: The New York Times compiled a list of the top 100 best TV series of the 21st century based on surveys of film industry professionals. |
| 0.9914 | `provod`: С 1 января утилизационный сбор на автомобили в России будет повышен еще на 10-20%, что подтвердили в Минпромторге. | `technomotel`: С 1 января утилизационный сбор на автомобили в России будет повышен еще на 10-20%, сообщил Минпромторг. |
| 0.9913 | `exploitex`: Пользователь Reddit создал бесплатный фоторедактор Photon, повторяющий функции Photoshop, с помощью GPT-6, потратив на это $2000. | `neuraldvig`: Пользователь Reddit с помощью GPT-6 создал бесплатный фоторедактор Photon, повторяющий функции Photoshop, потратив на это $2000. |
| 0.9844 | `provod`: Вышел первый тизер аниме «Альтушки против скуфов» с премьерой в 2027 году. | `remedia`: Вышел первый тизер аниме «Альтушки против скуфов», премьера которого запланирована на 2027 год. |
| 0.9805 | `concertzaal`: МегаФон и YADRO провели первый в России стрим на российском оборудовании через публичную сеть 5G между Москвой и Екатеринбургом. | `whackdoor`: МегаФон и YADRO провели первый в России стрим через публичную сеть 5G на отечественном оборудовании между Москвой и Екатеринбургом. |
| 0.9802 | `concertzaal`: Расширенная версия фильма «Мстители: Финал» с новыми сценами выйдет в прокат в российских кинотеатрах 28 сентября. | `provod`: Расширенная версия фильма «Мстители: Финал» с новыми сценами и улучшенной цветокоррекцией выйдет в прокат российских кинотеатров 28 сентября. |
| 0.9766 | `provod`: В России цена консоли PS5 Pro достигла 150 000 рублей, что вдвое превышает рекомендованную цену. | `remedia`: Цена консоли PS5 Pro в России достигла почти 150 тысяч рублей, что вдвое превышает рекомендованную стоимость. |
| 0.9745 | `provod`: Burger King launched a collaboration with the anime Attack on Titan, introducing a special menu and collectible figures in its restaurants. | `technomotel`: Burger King launched a collaboration menu with the anime Attack on Titan, featuring themed food items and collectibles. |

### The queries

Run with `SET search_path TO canon_v4, public`. The linked pairs:

```sql
WITH single AS (              -- items that are the only item of their post
    SELECT n.id, p.channel_id, p.links
    FROM news n
    JOIN posts p ON p.id = n.post_id
    WHERE (SELECT count(*) FROM news m WHERE m.post_id = n.post_id) = 1
),
item_link AS (                -- one row per item and distinct link that is not a t.me link
    SELECT DISTINCT s.id, s.channel_id, link
    FROM single s, jsonb_array_elements_text(s.links) AS link
    WHERE link !~* '^(https?://)?(www\.)?t\.me(/|$)'
),
linked AS (                   -- each pair of items from different channels, once
    SELECT DISTINCT a.id AS a_id, b.id AS b_id
    FROM item_link a
    JOIN item_link b ON b.link = a.link AND a.id < b.id AND a.channel_id <> b.channel_id
)
SELECT count(*) AS pairs,
       percentile_cont(ARRAY[0.1, 0.5, 0.9])
           WITHIN GROUP (ORDER BY 1 - (a.embedding <=> b.embedding))
FROM linked l
JOIN news a ON a.id = l.a_id
JOIN news b ON b.id = l.b_id;
```

Without the `DISTINCT` in `linked`, the same query gives the 192 rows. All pairs:

```sql
SELECT count(*) AS pairs,
       percentile_cont(ARRAY[0.1, 0.5, 0.9])
           WITHIN GROUP (ORDER BY 1 - (a.embedding <=> b.embedding))
FROM news a
JOIN posts pa ON pa.id = a.post_id
JOIN news b ON a.id < b.id
JOIN posts pb ON pb.id = b.post_id
WHERE pa.channel_id <> pb.channel_id;
```

The ten closest pairs:

```sql
SELECT round((1 - (a.embedding <=> b.embedding))::numeric, 4) AS cosine,
       ca.username, a.canonical_sentence, cb.username, b.canonical_sentence
FROM news a
JOIN posts pa ON pa.id = a.post_id
JOIN channels ca ON ca.id = pa.channel_id
JOIN news b ON a.id < b.id
JOIN posts pb ON pb.id = b.post_id
JOIN channels cb ON cb.id = pb.channel_id
WHERE pa.channel_id <> pb.channel_id
  AND a.canonical_sentence <> b.canonical_sentence
ORDER BY a.embedding <=> b.embedding, a.id, b.id
LIMIT 10;
```

## 2026-10-04 — `embed run`: a news item gets its vector

ADR-100 to ADR-104. The command is built and tested with a fake embedder. No real run was
made here: no item has a vector yet, and the real model was not downloaded. The two runs of
phase 4 are the next two items of `TODO.md`.

### What changed

- New `src/meshbowl/pipeline/embedder.py`: `EmbedderConfig`, the protocol `Embedder`,
  `SentenceTransformerEmbedder`, `EmbedderUnavailable`, `EmbedderLoadFailed`, the stage
  `Embed`, `EmbedReport` and `embed_totals`.
- `cli.py` has `cmd_embed_run` and the parser of
  `embed run [--schema NAME] [--channel USERNAME]... [--limit N] [--refresh]`.
- `configs/models.yaml`, block `embedder:`: `revision`, `batch_size: 32` and
  `max_tokens: 512` are new, and `normalize` is gone. The label is built from the config:
  `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`. A `dim` other than 1,024 fails at config load.
- An item is in scope when it has no vector, or when its label is not the configured one.
  `--refresh` takes every item. The ids are read once, in `news.id` order.
- With nothing in scope the command prints `0 item(s): nothing to embed` and the totals
  line, exits 0 and loads no model.
- A batch is written by one `UPDATE` that joins a `VALUES` list of ids and vectors, and
  then committed. The count is the rows that statement returned, so a deleted row is
  skipped and not counted.
- A batch with a wrong vector is not written. The run stops with exit code 1, and the line
  `stopped: …` names the reason and the `news.id` values of that batch. A batch with fewer
  vectors than sentences counts as wrong too.
- `torch` and `sentence_transformers` are imported only inside
  `SentenceTransformerEmbedder.load`. The loaded model is annotated `Any`.
- Two choices inside `load`, both to be proven by the real-model test: the tokenizer pads
  on the left, as the model card advises for this last-token model, and
  `default_prompt_name` is set to `None`, so no instruction text is added (ADR-102). Both
  are set on the loaded model, not passed to the constructor.
- `pyproject.toml` registers the marker `model` and deselects it by default.
- `tests/conftest.py` has `FakeEmbedder` and `fake_vector`, for this stage and later ones.
- `README.md` and `docs/epics/embedder.md` say the command is built.
- No migration was added. The newest one is still `0003`.

### The proof

41 new tests in `tests/test_embedder.py`. 40 use the fake embedder and run in the normal
suite. One loads the real model, has the marker `model`, and is deselected by default.

- Scope: an item with no vector; a vector on another label; a vector with no label;
  `--refresh`; `--channel`; `--limit`.
- A second run embeds nothing, writes no row and never asks for the embedder.
- An embedder that fails on its third batch leaves two batches stored. The next run embeds
  only the rest.
- A vector of 1,023 numbers, with a NaN, with an infinity, of length 1.01 or of length 0
  stops the run. Nothing of its batch is stored, and the report names the ids.
- A row deleted between the read and the write is skipped and not counted.
- A loader that raises `EmbedderUnavailable` gives the one line and exit code 1. So does a
  model that does not load.
- A `dim` of 768 fails at config load, before a session is opened.
- Embedding a schema leaves its `canon export` bytes unchanged.
- The two report lines print as the design shows them. The clock starts after the load.
- A fresh interpreter that imports `meshbowl.cli` has imported neither `torch` nor
  `sentence_transformers`.

One real call without the extra, read-only: `embed run --schema canon_v4 --limit 1` printed
the `loading …` line, then ``the embedder needs the `embed` extra: uv sync --extra embed``,
and exited 1.

The four checks were run in both states of the environment:

- After a plain `uv sync`: 470 tests pass, up from 430, and 1 is deselected.
  `mypy src/meshbowl` exits 0 and both ruff commands exit 0.
- After `uv sync --extra embed` (`torch` 2.14.0+cpu, `sentence-transformers` 6.1.0): 470
  tests pass and 1 is deselected. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

The second state found one fault. `load` first passed `tokenizer_kwargs` to the
constructor. The locked library 6.1.0 names that option `processor_kwargs`, so `mypy` failed
with the extra and passed without it. `load` now sets `padding_side` on the loaded
tokenizer, which has the same name in every version.

The install of the extra needed four attempts on 2026-10-04 and 2026-10-05: a network
timeout, a DNS error, and one stop by the system for low memory.

## 2026-10-04 — Cheaper endpoints for the second try, measured

ADR-096. A measurement only: no code changed, and `configs/models.yaml` is unchanged. The
choice of provider is the owner's and is not made here.

**The owner's choice, 2026-10-04: stay on DeepInfra.** `provider_order` of
`canonicalizer_retry` stays `[DeepInfra]`.

### The endpoint list

Read live from the OpenRouter endpoints API of `deepseek/deepseek-v4.1-flash` on 2026-10-04:
30 endpoints. One typical second call is 1,430 input and 320 output tokens. Five endpoints
with structured outputs are cheaper than DeepInfra for that call. The three cheapest were
measured.

| Provider | Quantization | In / out, USD per Mtok | Typical call | Measured |
|---|---|---|---|---|
| InferenceNet | unknown | 0.025 / 0.30 | $0.000132 | yes |
| Decart | fp4 | 0.09 / 0.18 | $0.000186 | yes |
| Sail Research | fp4 | 0.08 / 0.40 | $0.000242 | yes |
| Morph | fp8 | 0.058 / 0.50 | $0.000243 | no |
| Wafer | unknown | 0.05 / 0.60 | $0.000264 | no |
| DeepInfra, the baseline | fp8 | 0.14 / 0.42 | $0.000335 | `canon_v4` |

### The runs

For each provider: `provider_order` of `canonicalizer_retry` set to it alone in the working
copy, the frozen corpus loaded into a fresh scratch schema, `canon run --max-usd 0.20`.
Schemas: `inferencenet`, `decart`, `sail_research`. First calls came from the cache in every
run. Each run tried the same 107 posts again; 2 of the 107 second calls came from the cache
in every run.

| Provider | Quantization | In / out | Posts tried again | Second answers accepted | Verified share of the schema | Failed second calls | Median latency | Cost of the second calls |
|---|---|---|---|---|---|---|---|---|
| DeepInfra (`canon_v4`) | fp8 | 0.14 / 0.42 | 107 | 106 | 99.9% (1,592 of 1,593) | 0 | 2.7 s | $0.0358 |
| InferenceNet | unknown | 0.025 / 0.30 | 107 | 97 | 99.4% (1,592 of 1,602) | 9 | 2.9 s | $0.0238 |
| Decart | fp4 | 0.09 / 0.18 | 107 | 106 | 99.9% (1,592 of 1,593) | 0 | 4.5 s | $0.0262 |
| Sail Research | fp4 | 0.08 / 0.40 | 107 | 94 | 99.2% (1,573 of 1,586) | 12 | 4.5 s | $0.0427 |

**How the cost is computed.** The price table is keyed by model id and holds DeepInfra's
row, so the cost in `llm_calls` is wrong for the other three. Each cost above is the tokens
of the real second calls in that schema's `llm_calls`, failed calls included, times that
endpoint's live price. The latency is the median of the real, successful second calls.

**What the numbers hide.**

- A failed second call is billed. All 9 failures of InferenceNet and 8 of the 12 of Sail
  Research hit the 4,000-token cap. They are $0.0111 of InferenceNet's $0.0238 and $0.0187
  of Sail Research's $0.0427. Sail Research costs more than DeepInfra because of them.
- The endpoints count tokens differently for the same prompts. For 105 real calls DeepInfra
  billed 152,053 input tokens and Decart 218,518, 44% more. So Decart saves 27% against
  DeepInfra, not the 44% its typical-call price suggests.
- Decart had 2 rate-limit retries (HTTP 429). Both calls succeeded on a later attempt.
- The Sail Research row is from two passes. In the first pass 17 second calls failed with
  `getaddrinfo failed`, a DNS error on this machine, and never reached the provider. A
  `--refresh` pass re-attempted the 29 failed calls: 17 succeeded and 12 failed again (8 at
  the cap, 3 with truncated JSON, 1 read error). The first pass had 12 provider failures
  too. The row counts one pass of failures; both passes together cost $0.0632.
- Each provider was measured once, on 107 posts. A difference of a few posts is not proof.

## 2026-10-04 — A post with an unverified quote gets a second try on DeepSeek V4.1 Flash

ADR-094, ADR-095. Qwen3.7 Flash still answers every post. When its answer holds a quote the
post does not contain, the same prompt goes once to `deepseek/deepseek-v4.1-flash`. The
second answer is stored only when it has an item and every quote verifies. The frozen corpus
was run into scratch schema **`canon_v4`**: 99.9% of quotes verified, against 93.2% in
`canon_v3`, for $0.0358 of second calls.

### What changed

- `configs/models.yaml` has the stage `canonicalizer_retry`, with the settings of
  `probe_deepseek41`. The probe arms stay. The name is `RETRY_STAGE` in
  `pipeline/canonicalizer.py`, beside `STAGE`.
- `Canonicalize` in `pipeline/canon.py` starts one second call when the first call is `ok`,
  its answer parses and `parse_items` counts a fragment mismatch. The second call takes the
  slot its first call left, so `--concurrency` still bounds the calls in flight.
- The post is written once, after the second call is absorbed. The second answer wins only
  when its call is `ok`, it parses, it has at least one item and no mismatch. Otherwise the
  first answer is written as before. There is never a third call.
- Both calls get an `llm_calls` row against the post, under their own stage, and both are
  charged, a rejected or failed second call included. `called` and `cache_hits` count both.
- A lost second call does not count as a skipped post or as a failure of the run: the post
  is canonicalized by its first answer. The log has a warning line for it.
- At the ceiling: a first call that crosses it starts no second call and its answer is
  written. A post whose second call is open gets its first answer written; that second
  answer is dropped unlogged and uncharged.
- `CanonReport` gains `second_tries` and `second_accepted`. `canon run` prints one more pass
  line, e.g. `second try: 107 posts, 106 accepted`.
- `--dry-run`, `canon probe`, the prompt and the database schema are unchanged.
- `docs/epics/canonicalizer.md` and `PLAN.md` no longer say "not built yet".

### The proof

14 new tests in `tests/test_canon.py`, all with `FakeProvider`. No real model call was made
by a test.

- A mismatch starts exactly one call of stage `canonicalizer_retry` with the same prompt,
  and its fully verified answer is the one in `news`.
- A second answer that is empty, has a mismatch, is rejected, or whose call failed leaves
  the first answer in `news`. The second call is still logged and charged.
- A verified first answer, an empty one, a rejected one and a failed first call start no
  second call.
- With a second call for every post, the open calls never exceed `concurrency`.
- The two ceiling cases above.
- A second run from the cache reaches no provider and writes the same export bytes.
- The command prints the `second try:` line.

The canned answer of the older tests now quotes a letter that every fixture post contains.
Before, its quote was in no post, so every older test would have started second calls. The
probe tests keep the unverified answer, as `TWO_UNVERIFIED`.

### The corpus run

`2026-09-14_2026-09-27`, fresh schema `canon_v4`, `--max-usd 0.50`, two passes. Pass 1 took
119 s. Pass 2 re-read the 421 empty posts from the cache for $0.

| | `canon_v3` | `canon_v4` |
|---|---|---|
| News items | 1,575 | **1,593** |
| Verified fragments | 1,468 of 1,575, 93.2% | **1,592 of 1,593, 99.9%** |
| `domain=other` | 37.0% | **37.5%** |
| Posts with text and an empty answer | 421 | **421** |
| Posts tried again | not built | **107** |
| Second answers accepted | not built | **106** |
| Failed calls, either stage | 13 in pass 1 | **0** |
| Posts still failing after pass 2 | 1 (`exploitex/36933`) | **0** |
| Cost, as `canon run` reports it | $0.1347 | **$0.0359**, first calls came from the cache |

Calls and cost per stage, from `canon_v4.llm_calls`, pass 1:

| Stage | Calls | From the cache | Real calls | Cost |
|---|---|---|---|---|
| `canonicalizer` | 1,836 | 1,835 | 1 | $0.0001 |
| `canonicalizer_retry` | 107 | 2 | 105 | $0.0358 |

- A real second call cost $0.00034 on average: 1,448 input and 329 output tokens. Its median
  latency was 2.7 s.
- The 2 cached second calls were answered inside the same run. Their rows were written 13 s
  apart, for `remedia/23296` and `technomotel/23397`. Why the cache already held them was
  not checked.
- The one real first call is most likely `exploitex/36933`, the post that still failed in
  `canon_v3`: a failed call is never cached. It was not checked by post id.
- The 106 accepted posts held 128 items in `canon_v3`, 22 of them verified. They hold 145
  items in `canon_v4`, all verified. That is 17 of the 18 new items of the schema.
- One post kept its first answer: `kod_ru/27787`, the only null `fragment` left.
- With the first calls at the `canon_v3` price, a cold corpus run is about $0.17:
  $0.1347 plus $0.0358, 27% more.

Neither stop rule fired: the verified share is over 97%, and the `canonicalizer_retry` calls
cost less than $0.07.

430 tests pass, up from 416. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-04 — `canon run` also prints the totals of the whole schema

ADR-090. A pass over 13 retried posts printed "12 items, 91.7% verified" while the schema
held 1,575 items at 93.2%. The real figures were found only by SQL. Now `canon run` prints
them itself.

### What changed

- `schema_totals` in `pipeline/canon.py` counts all `news` rows of the schema: the items,
  the items with a stored `fragment`, and the items with `domain=other`.
- `cmd_canon_run` reads the totals after the run, inside the same session. `_print_canon`
  prints them after the two pass lines, e.g.
  `schema total: 1575 items, 93.2% verified, domain=other 37.0%`.
- The totals cover the whole schema under `--channel` and `--limit` too.
- The pass lines, `CanonReport` and the per-pass cost are unchanged.
- `--dry-run` prints no totals. An empty schema prints zeros.

### The proof

5 new tests in `tests/test_canon.py`, all with `FakeProvider`. No real model call was made.

- A second pass that only replays from the cache prints the same totals as the first, and
  they equal a plain `SELECT` over `news` and `news_facets`.
- A `--channel` run over one of two canonicalized channels prints the totals of both.
- A dry run prints no totals line. A schema with no items prints zeros.
- An item with a stored `fragment` counts as verified.

Read-only check on `canon_v3`, 2026-10-04: `schema_totals` gives 1575 items, 93.2% verified,
`domain=other` 37.0%. `SELECT count(*), count(fragment)` gives 1575 and 1468.

416 tests pass, up from 411. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-04 — `corpus load` writes the aliases of its channels

ADR-093. A load into a fresh schema left `channel_aliases` empty, so 4 `kod_ru` posts kept
their `t.me/d_code` link in the prompt and got other cache keys. `canon_v3` needed a
throwaway script. Now a plain load files the aliases itself, from `configs/channels.yaml`.

### What changed

- `load_snapshot` in `pipeline/corpus.py` takes `seeds`, read with `load_seed_channels()`
  when `None`. It works in two passes: all channels and posts first, aliases second.
- Only aliases come from the seeds. No title, no subscriber count, no channel the snapshot
  lacks.
- `file_alias` in `pipeline/collector.py` files one alias or raises `AliasClash`. A clash is
  an alias that is another channel's username, or that is filed under a different channel.
  `seed_channels` and `_add_alias` are unchanged.
- A missing or unparsable seed file raises `SeedFileUnreadable`.
- `cmd_corpus_load` prints the message on either error, exits 1 and commits nothing, posts
  included.
- `LoadReport` gains `aliases` and `aliases_created`. The output line ends with e.g.
  `aliases: 2 (0 created)`.
- `docs/epics/frozen-corpus.md` and `docs/epics/canonicalizer.md` say the load is built.

### The proof

13 new tests in `tests/test_corpus.py`. No real model call was made.

- Injected seeds file the aliases, and a second load creates none.
- Each of the two clash kinds raises and leaves no post and no new alias behind.
- A seed for a channel the snapshot lacks creates no channel.
- A load of `2026-09-14_2026-09-27` with the committed seed file leaves `d_code` under
  `kod_ru` and `zadrot` under `remedia`.
- After that load, the prompts of all 1,839 posts are equal before and after a full
  `seed_channels`, and none holds `t.me/d_code`.
- The command prints the alias counts with and without `--schema`, and exits non-zero on a
  clash and on a missing or unparsable seed file.

The existing load tests pass unchanged. Run for real on 2026-10-04:
`corpus load 2026-09-14_2026-09-27 --schema adr093_check` printed `aliases: 2 (2 created)`,
and a second run printed `aliases: 2 (0 created)`.

411 tests pass, up from 398. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — `canon run` charges every paid call

ADR-087, amending ADR-066. `canon run` charged only the calls whose answer was accepted. A
failed call and a rejected answer were paid for and not counted, so the reported cost read
low: $0.1308 against $0.1393 in `llm_calls` for `canon_v2`. Now every absorbed call is charged.

### What changed

- `Canonicalize._absorb` in `pipeline/canon.py` charges the budget right after
  `record_calls`, ahead of the `result.ok` and `answer.ok` checks.
- `report.cost_usd` and `--max-usd` now include failed calls and rejected answers. Failed
  calls alone can cross the ceiling and stop the run with `budget_exceeded`.
- The post of the call that crosses the ceiling is still finished and written, as before.
  The charge moved; the stop still happens after that post.
- A cache hit still costs zero. The calls dropped by `_discard` stay uncharged (ADR-076).
- `docs/epics/canonicalizer.md`: step 3 of the window and the "dollar ceiling" paragraph
  state the new order.

### The proof

Three new tests in `tests/test_canon.py`. No real model call was made. Against the old code
all three fail.

- A failed call with a non-zero price adds its price to `report.cost_usd`.
- A rejected answer adds its price to `report.cost_usd`.
- With every call failing at more than $1.00, `--max-usd 1.00` stops the run after one call.

The two existing ceiling tests and the cached-replay test pass unchanged.

398 tests pass, up from 395. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — The dry-run output estimate is the measured mean

ADR-079. `canon run --dry-run` assumed 350 output tokens per post, a figure derived from the
epic's cost estimate. It now assumes 270, measured on the latest full run.

### The measurement

`canon_v3.llm_calls`, stage `canonicalizer`, measured 2026-10-03.

| Calls | Count | Mean `output_tokens` |
|---|---|---|
| Not replayed, successful | 1,805 | **267.7** (483,178 tokens) |
| Not replayed, failed | 14 | 4,000.0, the cap |
| Replayed from the cache | 451 | 25.2 |

Only the first row feeds the constant. 267.7 rounds to 270.

### What changed

- `ESTIMATED_OUTPUT_TOKENS_PER_POST` in `pipeline/canon.py` is 270, down from 350. Its
  comment names the schema, the 1,805 calls and the date.
- The `--dry-run` paragraph of `docs/epics/canonicalizer.md` states the same figure and source.
- No test pinned 350, so no test changed.

395 tests pass, unchanged. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — `llm_call_failed` logs the attempts actually made

ADR-080. The `llm_call_failed` line reported `attempts=3` for every failed call. It now
reports the attempts the call made.

### What changed

- `OpenRouterProvider.complete` in `llm/openrouter.py` counts the attempts in its retry loop
  and logs that count. `MAX_ATTEMPTS` still bounds the loop.
- A response truncated at the cap is not retried (ADR-070), so it logs `attempts=1`. A call
  that fails after every retry logs `attempts=3`.
- The result, the retries and the `llm_calls` rows are unchanged. Only the log line moved.

### The proof

Two tests in `tests/test_llm.py` read the log line: a truncated response gives `attempts=1`,
and a 503 on every attempt gives `attempts=3`. No real model call was made.

395 tests pass, up from 393. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — The prompt drops the channel's own promotion links, and rule 9 covers the signature

ADR-078. The model no longer sees a link to the post's own channel, an invite link or a
boost link. A ninth rule tells it that a footer or a signature is not news and that the
publishing channel is not the actor. The frozen corpus was run cold again, in scratch schema
**`canon_v3`**: 1,575 items for $0.1347, against 1,566 for $0.1308 in `canon_v2`.

### What changed

- `CanonPost` has `own_usernames`: the canonical username, then the aliases, sorted. It is
  never sent; it only filters `links`.
- `is_promotion_link` in `pipeline/canonicalizer.py`, used by `build_user_prompt`. It drops
  a `t.me` / `telegram.me` link whose first path segment, after an optional `s/`, is one of
  the own usernames (any letter case, root or post), is `joinchat` or `boost`, or starts
  with `+`. `http` and `https`, with or without `www.`. The other links keep their order.
  With no link left the `Links:` block is omitted.
- `own_usernames_by_channel` in `pipeline/canon.py` reads `channels` and `channel_aliases`
  once per call. `posts_in_scope` and the probe's `gate_posts` fill the field from it.
  `canonicalizer.py` still imports nothing from `meshbowl.db`.
- Rule 9 follows rule 8 in the English rules. Rules 1 to 8 are unchanged.
- `posts.links`, the post text and `content_sha256` are untouched.

### The fixture run

`fixture_2026-09-21_2026-09-24`, schema `canon_fx_adr078`, real calls.

| | 2026-10-03, `canon_fx_en_schema` | 2026-10-03, `canon_fx_adr078` |
|---|---|---|
| Items | 15 | 15 |
| Verified fragments | 14 of 15, 93.3% | 14 of 15, 93.3% |
| Empty `domain` arrays | 0 | 0 |
| `domain=other` | 20.0% | 20.0% |
| Prompts with an own-channel, invite or boost link | not counted | 0 of 19 |
| Cost | $0.0014 | $0.0014 |

It passes the stop rule: verified share over 50%, items inside 12 to 20, no empty `domain`.

### The corpus run

`2026-09-14_2026-09-27`, schema `canon_v3`, `--max-usd 0.50`, two passes.

| | `canon_v2` | `canon_v3` |
|---|---|---|
| Cost, as `canon run` reports it | $0.1308 | **$0.1347** ($0.1337 + $0.0010) |
| Cost in `llm_calls`, failed calls included | $0.1393 | **$0.1426** ($0.1347 + $0.0079) |
| Duration, pass 1 | 25.2 min | **13.0 min** (778s); pass 2 took 31s |
| News items | 1,566 | **1,575** (1,563 + 12) |
| Posts with text and an empty answer | 403 | **421** |
| Verified fragments | 1,452 of 1,566, 92.7% | **1,468 of 1,575, 93.2%** |
| `domain=other` | 35.2% (551 items) | **37.0%** (583 items) |
| Empty `domain` arrays in the raw answers | 0 | **0** |
| Cached input share, successful calls | 56% | **67%** (1,615,232 of 2,396,200 tokens) |
| Failed calls, pass 1 | 14 | **13**, all the 4,000-token cap |
| Posts still failing after pass 2 | 1 | **1** (`exploitex/36933`) |
| Prompts with an own-channel, invite or boost link | not counted | **0** of 1,836 |

805 of the 1,836 prompts have no `Links:` block at all.

The stop rule passes: 1,575 items is over 1,490, the verified share is over 90%, and no
sentence presents `exploitex` or `whackdoor` as the actor.

The duration is the first cold run on the sliding window of ADR-076. The replay predicted
11.4 minutes; the run took 13.0, with 13 failed calls against 14 under groups.

The item total hides movement in both directions. 48 posts that produced items in
`canon_v2` produce none in `canon_v3`, and 30 posts do the reverse. `whackdoor/31577`, one
of the two known wrong posts, is among the 48: its answer is now an empty array.

`canon_v3` holds `channel_aliases` because `seed_channels` was run against the schema by
hand before `corpus load`. `corpus load` alone leaves the table empty, and 4 `kod_ru` posts
link to `t.me/d_code`. See `## Discovered`.

### Sentences that name their own channel

Counted from a `canon export` of each schema. A sentence counts when it contains a username
or alias of its own channel (any case), or the channel's title as written. The same rule
finds the 24 sentences ADR-078 reports for `canon_v1`.

| Channel | `canon_v1` | `canon_v2` | `canon_v3` |
|---|---|---|---|
| `yandex` | 17 | 14 | 14 |
| `kod_ru` | 3 | 3 | 1 |
| `cyberpolice_rus` | 2 | 2 | 2 |
| `exploitex` | 1 | 0 | 0 |
| `whackdoor` | 1 | 0 | 0 |
| Total | 24 | 19 | 17 |

The two known wrong sentences were already gone in `canon_v2`, before this change.

- `yandex`, `canon_v2`: posts 5726, 5733, 5748, 5754, 5757, 5773, 5780, 5786 (two items),
  5799, 5805, 5806, 5808, 5810. `canon_v3`: the same without 5799, and 5754 has two items.
  All are Яндекс reporting on itself.
- `cyberpolice_rus`, both runs: posts 5687 and 5721, «Киберполиция России предупредила…».
- `kod_ru`, `canon_v2`: 27625 («…включая «Код.ру», столкнулись с массовой накруткой…»),
  27720 («Журналисты Kod.ru провели тесты отечественного 5G…»), 27832 («На сайте kod.ru
  опубликован обзор…»). `canon_v3`: 27625 only.
- `exploitex/36637`, `canon_v3`: two items about macOS and Windows activity logs; neither
  names the channel.
- `exploitex/36934`, `canon_v2`: «Редакция сайта Exploit опубликовала обзор игры Control:
  Resonant…». The counting rule misses «Exploit». `canon_v3` has no item for this post.

393 tests pass, up from 367. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — A tag candidate's label and justification ignore write order

ADR-077, amending ADR-076. A `pending` candidate keeps the label and the justification that
sort first in code-point order, not the first ones written. `canon run` writes posts in
finish order, so "first seen" was not a stable rule.

### What changed

- `_write_proposals` in `pipeline/canon.py`: the two `coalesce` expressions left the upsert.
  While `status` is `pending`, each field is `LEAST(stored, excluded)` with `COLLATE "C"` on
  both sides. For any other status the stored value stays. `last_seen_at` and `updated_at`
  move as before. No migration.
- The two fields are picked separately, so they can come from two different posts.
- `LEAST` skips nulls: a proposal with no text never erases text.
- The function's docstring no longer says a recorded label is never overwritten.

### The proof

Four design rows, seven test cases. No real model call was made. Against the old upsert
three cases fail: the larger label written first stays, in both "separately" orders too. The
"empty text" and "decided candidate" cases pass on both versions; they pin behaviour the new
expression must keep. "Counts do not drift", "A decided candidate survives" and "Finish
order does not reach the export" pass unchanged.

367 tests pass, up from 360. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — `canon run` keeps a sliding window, and an entity's name ignores write order

ADR-076. `canon run` no longer sends calls in groups and waits for the slowest one. It keeps
up to `concurrency` calls open and replaces each finished call at once. Posts are written in
the order their calls finish.

### What changed

- `Canonicalize.run` in `pipeline/canon.py` runs the four-step loop of the design. A prompt
  is built when its call starts. Calls that finish together are absorbed in start order.
- `_absorb` works on one post. Logging, writing, committing and charging are unchanged.
- At the dollar ceiling no new call starts. The run logs
  `canon_budget_awaiting_open_calls` with the number of open calls, awaits them, and discards
  every answer not yet absorbed: no `llm_calls` row, no `news`, no charge.
- When the loop raises, the open calls are cancelled in a `finally` and awaited with their
  exceptions swallowed. The original exception goes up.
- `_chunks`, `_complete` and the `gather_completions` import left `canon.py`.
- `_write_entities` keeps `min()` of the spellings inside a post. Against a stored row the
  upsert sets only `name`, to `LEAST(entities.name, excluded.name)` with `COLLATE "C"` on
  both sides. No migration.
- `FakeProvider` gained `result_for`, so a test fake can hold a call open and still price
  its answer through the real routing.

### The proof

Seven design rows, nine test cases, all driven by events and counters in the fake provider.
No real model call was made. Against the old `canon.py`, "a slow call blocks nothing" hits
its timeout and three of the entity cases fail; against the new one all pass.

The real duration of a cold corpus run is not measured here. The design leaves it to the
next cold run, with the failed-call count beside it.

360 tests pass, up from 351. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — The test database is dropped and recreated every session

ADR-075. `test_database_url` in `tests/conftest.py` no longer asks whether `<db>_test`
exists. It runs `DROP DATABASE IF EXISTS … WITH (FORCE)` and `CREATE DATABASE` at the start
of every pytest session, then builds the schema from the models as before. A test database
that outlived a schema change can no longer be stale. Nothing under `src/` changed, and no
test was added.

### The proof

Run once on the existing `meshbowl_test`:

1. `ALTER TABLE facet_values DROP COLUMN label_en` — the column was there before, gone after.
2. `uv run pytest`, with no manual step: 351 passed.
3. The column is back in `meshbowl_test` afterwards.

### The cost

| | Before | After |
|---|---|---|
| Fixture setup, median of 5 | 0.051s | 0.161s |
| Whole suite, single runs | 50.2s, 49.8s | 52.4s, 51.7s, 63.1s |

The fixture costs 0.11s more per session, which matches ADR-075's 0.1s estimate and its
measured 0.164s for drop and recreate. The whole-suite times differ by more than that from
run to run, so they show only that nothing got visibly slower. The suite takes about 50s
on this machine, not the "about 13s" ADR-075 quotes.

351 tests pass, unchanged. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-04 — `canon probe`: three other configurations answer the gate posts

ADR-072. A new command finds the posts the canonicalizer handled badly, asks three other
configurations the same prompt, and writes every answer to one file. It writes no database
row and it decides nothing.

### What changed

- `meshbowl canon probe [--schema NAME] [--limit N] [--max-usd X] [--out PATH]`, in the
  new `pipeline/probe.py`.
- Gate 1 is a post with an item where `news.fragment IS NULL`. Gate 2 is a post of at
  least 600 characters with no `news` rows (`PROBE_MIN_TEXT_CHARS`).
- Three stage entries in `configs/models.yaml`: `probe_qwen38`, `probe_deepseek41`,
  `probe_qwen37_thinking`. Two price rows were added for them.
- One line per post and arm: channel, message id, permalink, gate, model, provider,
  reasoning flag, raw response, parsed items with facets, entities and fragment
  verification, usage, cost, latency, and the stage's own stored answer for that post.
- The probe logs nothing to `llm_calls` and charges every call to the dollar ceiling,
  failed ones included.
- `eval/probes/` is committed; `.gitignore` says why beside the `eval/exports/` rule.

### What the live check found before any call

Read from the OpenRouter model and endpoint lists on 2026-10-04.

- `qwen/qwen3.8-flash`: one endpoint, Alibaba, 0.15 in / 0.47 out, structured outputs.
- `deepseek/deepseek-v4.1-flash`: **no dated release is listed**, so the arm uses the
  floating id. 31 endpoints, 0.003 to 0.45 in and 0.18 to 3.12 out; eight of them have no
  structured outputs. The arm is pinned to DeepInfra: fp8, structured outputs, 0.14 / 0.42.
  ADR-033 names DeepInfra and OpenInference; OpenInference serves this model at fp4.
- Of the four existing price rows, three match the live list. The
  `deepseek/deepseek-v4-flash-0731` row does not; it was left as it is and is in
  `## Discovered`.
- `reasoning` is in `cache_key` (`llm/cache.py`), confirmed before the first arm-3 call.

### The run

Schema `canon_v2`, the corpus run of 2026-10-03. Output:
`eval/probes/2026-09-14_2026-09-27_2026-10-04.jsonl`, 468 lines, 1.5 MB.

| Gate | Posts |
|---|---|
| 1, an unverified quote | 113 |
| 2, a long post with no items | 43 |
| Total | 156 |

| Arm | Model | Reasoning | Calls | Failed | Cost |
|---|---|---|---|---|---|
| `probe_qwen38` | `qwen/qwen3.8-flash` | off | 147, 9 cached | 0 | $0.0492 |
| `probe_deepseek41` | `deepseek/deepseek-v4.1-flash` | off | 147, 9 cached | 0 | $0.0458 |
| `probe_qwen37_thinking` | `qwen/qwen3.7-flash` | on | 147, 9 cached | 3 | $0.0706 |

Total $0.1656, plus $0.0020 for a two-post check that ran first; those two posts are among
the nine cached per arm. The three failures all hit the 8,000-token cap. A cached line has
`from_cache: true`, and its latency is a file read, not a model call.

351 tests pass, up from 340. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-03 — The instructions are English, and the corpus is canonicalized again

ADR-073 and ADR-074. Every instruction the model reads is English; the post keeps its
language. The whole frozen corpus was re-run cold with the final prompt, in scratch schema
**`canon_v2`**: 1,566 items for $0.1308, against 1,482 for $0.1276.

### What changed

- Migration `0003` adds nullable `facet_values.label_en`. `configs/facets.yaml` carries a
  `label_en` beside every `label_ru`, all 39 values. `facets seed` writes it and owns it
  like `label_ru`; a second seed writes no row.
- `build_system_prompt`: the eight rules in English, then the vocabulary as
  `- slug: label_en` under a header built from the axis key and flags, then
  `Response schema:` and `canonical_json(NEWS_SCHEMA)` on one line. `NEWS_SCHEMA` is
  unchanged and still goes out as `response_format`.
- Rule 3 asks for the sentence in the language of the post. Rule 4 asks for one contiguous
  span, never parts joined with `...` or `…`. Rule 6 keeps `label_ru` and
  `justification_ru` in Russian.
- `build_user_prompt` has the headers `Published:`, `Links:`, `Post text:`. Text and links
  go out as stored.
- `reasoning` is in `cache_key`, unconditionally (ADR-072).

### The schema text had to come back

The first English prompt dropped the schema text, as ADR-073 designed. On the 19-post
fixture (schema `canon_fx_en`) the model then returned `"domain": []` on 11 of 15 items, and
code wrote the fallback `other` for each. A one-shot diagnostic showed the empty axis follows
the missing schema text in either language. ADR-074 puts the text back.

### The fixture run

`fixture_2026-09-21_2026-09-24`, schema `canon_fx_en_schema`, real calls.

| | 2026-10-01, Russian | 2026-10-03, English with schema text |
|---|---|---|
| Items | 16 | 15 |
| Verified fragments | 14 of 16, 87.5% | 14 of 15, 93.3% |
| Empty `domain` arrays | 0 | 0 |
| `domain=other` | 31.2% | 20.0% |
| Shortest call, billed input tokens | 1,277 | 1,140 |
| Cost | $0.0013 | $0.0014 |

It passes the stop rule: verified share over 50%, items inside 12 to 20, no empty `domain`.

### The corpus run

`2026-09-14_2026-09-27`, schema `canon_v2`, `--max-usd 0.50`, two passes.

| | 2026-09-30, `canon_v1` | 2026-10-03, `canon_v2` |
|---|---|---|
| Cost, as `canon run` reports it | $0.1276 | **$0.1308** ($0.1298 + $0.0010) |
| Duration, pass 1 | 30.3 min | **25.2 min** (1,509s); pass 2 took 79s |
| News items | 1,482 | **1,566** (1,554 + 12) |
| Posts with text and an empty answer | 470 | **403** |
| Verified fragments | not checked, the guard was inert | **1,452 of 1,566, 92.7%** |
| `domain=other` | 41.2% | **35.2%** (551 items) |
| Empty `domain` arrays in the raw answers | — | **0** of 1,557 |
| Billed input tokens per call: shortest, median, mean | 1,271 / 1,405 / 1,440 | **1,127 / 1,256 / 1,284** |
| Failed calls, pass 1 | 16 | **14**, all the 4,000-token cap |
| Posts still failing after pass 2 | 1 | **1** |

`llm_calls` in `canon_v2` holds $0.1309 for the 1,802 successful calls and a further
$0.0084 for the 15 failed ones, so the provider-side total is $0.1393. The provider's
prompt cache served 56% of the input tokens of the successful calls (1,300,480 of
2,313,078), against 4% in `canon_v1`.

The 33 cache hits in pass 1 are the 19 fixture posts plus the byte-identical duplicates.

340 tests pass, up from 332. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-10-01 — The fragment is mandatory, and 87.5% of quotes verify

ADR-071. The hallucination guard shipped inert: `fragment` was optional, the model omitted
it on every item, and the check never ran. Now it runs, and on the 19-post fixture it
accepts 14 quotes of 16 and rejects 2.

### What changed

- `NEWS_SCHEMA` requires `fragment` as a non-empty string. No `maxLength`: a verbatim quote
  past 200 characters is kept whole. An answer without the key fails the schema, so the
  post is skipped as `bad_answer` and nothing is stored for it.
- Prompt rule 4 lost its null escape. The prompt is still in Russian; the English rewrite
  is a separate item.
- `normalize_for_match` runs on both sides before the substring test: NFKC, zero-width and
  emoji-modifier characters stripped, the dash family folded to `-`, the quote family to
  `"`, whitespace collapsed. The model's own text is stored, not the normalized form.
- A missing or blank quote now counts as a mismatch too. That keeps `fragment IS NULL`
  meaning one thing, and verified = items minus mismatches. Only an answer cached under the
  old schema could reach the parser without a quote.
- `canon run` prints the verified share next to the mismatch count.

### The fixture run

Real calls on `qwen/qwen3.7-flash` against `fixture_2026-09-21_2026-09-24`, in a scratch
schema.

| | |
|---|---|
| Posts | 19, all called |
| Items | 16 (0.84 per post); 3 posts returned an empty array |
| Verified fragments | **14 of 16, 87.5%** |
| Mismatches | 2 |
| Longest verified quote | 258 characters, kept whole |
| Cost | $0.0013 ($0.0012 first pass, $0.0001 retry) |

One post (`exploitex/36862`, 683 characters) hit the 4,000-token cap on the first pass and
succeeded on the retry, with a verified quote. That is the same non-deterministic cap
failure the corpus run recorded, not a new one. A third pass with `--refresh` replayed all
19 from the cache for $0.0000 and printed the numbers above.

Both mismatches are real copy errors, not typography:

- `neuroset_vidit/14043`: the quote stitches two separate sentences together with `...`.
  Each half is verbatim; the whole is not in the post.
- `neuroset_vidit/14040`: the quote reads «нюанол» where the post says «нюанс».

The full frozen corpus was deliberately not re-run. The prompt changes again when it moves
to English, and the cold run is paid once, after that.

332 tests pass, up from 326. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.

## 2026-09-30 — The frozen corpus is canonicalized, for 13 cents

1,839 posts in, 1,482 news items out, `$0.1276` and 30 minutes. The phase 3 exit criterion
was one dollar, so it clears with a factor of eight to spare. Getting there took two
abandoned runs and two decisions, and the numbers that came back disagree with the
estimates in both directions.

### What it cost, against what was estimated

| | estimated | measured |
|---|---|---|
| Posts calling the model | 1,836 of 1,839 | 1,836 of 1,839 |
| Cost | $0.15 cached to $0.28 uncached; ADR-040 said $0.14 | **$0.1276** |
| Duration at 8 in flight | ~12 min | **30.3 min** (1,819s) |
| News items | ~3,000, so ~1.6 per post | **1,482, so 0.81 per post** |
| `domain=other` share | ~40% from a 16-post sample | **41.2%** |
| Replay | zero cost, seconds | $0.0000 and 216s, once converged |

Cost landed where ADR-040 guessed, by a route nobody predicted. Duration is 2.5x the
estimate. The item count is half, and that is the number worth arguing about.

### Two runs were thrown away first

The first run went out on `deepseek/deepseek-v4-flash-0731` and was stopped after 16 posts.
It billed **4,503 output tokens per call** and returned about 9% of them as content: one
post of 1,265 characters produced 13,442 output tokens and two items totalling 197
characters. The rest was reasoning — generated, billed, never returned. Projected: $10.62
and 10.3 hours. ADR-069 repinned the stage to `qwen/qwen3.7-flash` on Alibaba with thinking
off, measured on one post at 5.1x the output tokens and 3.9x the money for content of the
same size.

That run also uncovered a worse problem than its own cost. The price table was stale: the
`deepseek-v4-flash-0731` output rate was recorded as $0.18/Mtok and is really **$1.28**,
7.1x low, with the input rate wrong the other way. ADR-065 computes cost from that table
and never from what the provider reports, which keeps history stable and makes a stale row
into fiction — the stopped run reported $0.0150 having spent about $0.0925. All four rows
were re-verified on 2026-09-30. Sonnet 5 and gpt-5-nano were already right.

The second run, on the new pin, reached 64 posts at $0.000097 each and then stalled on a
post of 43 characters that produced **237,288 characters** of truncated JSON. Nothing
bounded it: `max_output_tokens` was `None`, and httpx's timeout is applied per read, so a
response that keeps trickling bytes never trips it however long it runs. ADR-070 added both
bounds — a 4,000-token cap and a 120-second deadline for the whole attempt — and stopped
retrying a body truncated at the cap, since the cap is deterministic and retrying paid three
times for one useless answer. The effective cap is in the cache key, because a truncated
answer is a different answer.

### What the corpus actually holds

1,368 posts produced at least one item; **471 produced none**. Only one of those is a cap
failure. The other 470 — 26% of the posts with text — are the model returning an empty array
under the prompt's own rule: no news here, an ad or a stream announcement or a meme or an
opinion without an event. Among posts that produced anything, the yield is 1.08 items each.
Per-channel it ranges from 0.53 (`neuraldvig`) to 1.63 (`cyberpolice_rus`), so it is not a
uniform effect. Whether those 470 really are not news is unchecked, and no counter separates
"correctly empty" from "wrongly empty"; that is in `## Discovered`.

`domain=other` came out at **41.2%**, against the ~40% a 16-post sample suggested. That is
the one estimate in this whole exercise that held, and it is the number ADR-064 said would
decide two later questions: whether clustering excludes `other`, and whether the vocabulary
needs an entertainment axis or the channel list needs pruning.

1,880 distinct entities with 3,539 links. 124 tag candidates, of which **18 already clear
ADR-020's bar of five items from three channels**, the largest at 127 items across 9
channels. The admin queue that decides them is phase 8, so the evidence accumulates as
ADR-063 intended — but 18 pending decisions on day one says the seed vocabulary is missing
values this corpus needs.

Every `fragment` is null, on all 1,482 items. The epic makes that field load-bearing: it
exists so a hallucinated sentence cannot hide behind a hallucinated quote. Both models took
the prompt's "if there is no suitable quote, put null" every time, so the substring check has
never rejected anything and `fragment_mismatches` reads 0, which looks like success and is
not.

### Replay is free, from the third run

Pass 1 to pass 2: no line changed, 23 added, $0.0015. Pass 2 to pass 3: byte-identical,
$0.0000. The gap is that ADR-037 stores only schema-valid responses, so a failed call is
re-attempted every run — and a cap failure turns out not to be deterministic. Of the 16
posts that hit the cap in pass 1, 15 succeeded in pass 2 and contributed those 23 items. So
"the second run costs nothing with a byte-identical export" holds from the third run and
cannot hold from the second while any post fails. The retry is earning its place; the
criterion is what was written too tightly.

One thing had to be cleaned by hand. A post whose call fails keeps the `news` rows an earlier
run wrote — deliberately, because a transport failure is not evidence the old answer was
wrong — so after the first bounded run one item on post 43 was still output from the earlier
uncapped run. The export held 1,460 items from two configurations where a fresh run would
have produced 1,459. Nothing flags that; it was found by comparing a row's `created_at`
against the run's start.

326 tests pass, up from 318. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.


## 2026-09-30 — `canon run` and `canon export`: the stage gets a database and a ledger

`src/meshbowl/pipeline/canon.py` is the half of the canonicalizer that talks to Postgres.
The stage beside it still imports nothing from `meshbowl.db`, which is what keeps the gate
and the fallbacks testable without one.

**One transaction per post, and it commits.** Not per run. A `--channel` run must not wipe
the thirteen channels it was not asked about, and a run killed at minute eleven of twelve
has to leave what it finished. The delete cascades to `news_facets`, `news_entities` and
`tag_candidate_items`, so no orphan survives. Row ids are renumbered, which ADR-038 planned
for by keying gold labels to `content_sha256`. Committing per post needed a second test
fixture: `committing_session` joins the outer transaction with `create_savepoint`, so code
under test takes the production path and the rollback still leaves the next test a clean
database. The existing `session` fixture is untouched, and so are the 294 tests using it.

**Counts are recomputed from evidence, never incremented.** After a run,
`tag_candidates.item_count` and `channel_count` are recalculated from `tag_candidate_items`.
A test runs twice and asserts the numbers do not move, because ADR-020 promotes at five
items from three channels and a replay that inflated them would break that threshold. A
`pending` candidate left with no items is deleted, so fixing a prompt also clears what the
old prompt proposed; an `accepted`, `merged` or `rejected` row is never deleted and never
has its status touched. Both have a test.

**One bad post costs one post.** A call that fails after its retries writes its `llm_calls`
error row, leaves that post's existing `news` rows alone — a transport failure is not
evidence that the old answer was wrong — and the run continues. An answer that fails the
schema is rejected the same way rather than written as zero items. A post with no text is
skipped without a call at all.

Scope is "posts with no `news` rows", not `posts.canonicalized_at`. A post the model
legitimately returned nothing for therefore comes back into scope next run: with an
unchanged prompt the cache answers it for free, and with a changed prompt it *should* be
re-examined. `--refresh` takes everything in scope regardless.

The run goes out in chunks of `--concurrency` (default 8) and writes between chunks. A
chunk bounds both the requests in flight and the answers held in memory, and it keeps the
processing order fixed so a failing run is reproducible; the export sorts its own output, so
nothing about determinism rests on that order. A running total is charged against
`--max-usd`, defaulting to `budget.max_usd_per_run`; crossing it stops the run cleanly with
a non-zero exit and keeps what was already written. Cache hits cost zero, so a replay of an
expensive run cannot trip it — there is a test for exactly that. `--dry-run` builds the real
prompts, which is free, and prices them from their character counts without calling
anything.

`canon export` writes JSONL sorted by canonical username, then message id, then item index,
with sorted keys, `separators=(",", ":")` and `ensure_ascii=False` — the rules `posts.jsonl`
already follows, because without them "identical twice" is untestable. Facets and entities
inside an item are sorted too: Postgres promises nothing about row order. Row ids and
timestamps are omitted and the post permalink goes in instead. `eval/exports/` is
git-ignored (ADR-063): not for its size, but because the size scales with a channel count
headed from 14 toward 40.

The phase 3 exit criterion is tested end to end against the committed 19-post fixture
snapshot, through the real `CachedProvider` over a fake transport: a run, then a
`--refresh`, gives byte-identical export output, zero provider calls and zero cost on the
second pass.

One measurement worth recording. The `system` prompt came out at ~3,047 tokens against the
epic's "roughly 1,200". Serializing the schema compactly rather than with `indent=2` removed
2,828 characters — about 1,178 tokens, 39% of the prompt — for no loss of information, and
`canonical_json` had already settled those separators as this project's one serialization.
What remains is ~1,869 tokens of instructions plus 38 vocabulary values with Russian labels,
which is what the design asks the prompt to carry. `canon run --dry-run` prices the whole
corpus at about $0.37 uncached against the epic's $0.28, so the one-dollar exit criterion
still holds with room. The gap is in `## Discovered` under phase 3.

318 tests pass, up from 294. `mypy src/meshbowl` exits 0 and both ruff commands exit 0.


## 2026-09-30 — A post becomes news items, and Cyrillic stops failing the linter

`src/meshbowl/pipeline/canonicalizer.py` is the stage: a prompt out, checked items back.
It imports nothing from `meshbowl.db`, which is the point — the facet gate, the axis
fallbacks, the fragment check and the entity rules are where the bugs live, and none of
them need Postgres to show up. A test reads the module's own import statements and asserts
that, rather than trusting a comment to hold.

`build_prompt` splits the call the way the provider's cache needs it. `system` is the
instructions, the live vocabulary with its Russian labels, and the schema, byte-identical
for every post in a run; a test builds two prompts from two different posts and compares
the two `system` strings. `user` is the post text, its publish date and its links. The
channel name is in neither, on purpose: it invites the model to write channel branding into
a sentence that is supposed to be neutral.

`parse_items` runs the gate in one fixed order — alias, then lookup, then fallback. An
unknown `domain` becomes `other` and keeps the model's own confidence, because `other` at
0.7 is honest where `other` at 1.0 claims a certainty nobody has. An unknown `industry` is
dropped, since that axis is allowed to be empty. `event_type` falls back to `other`, `geo`
to `global`. A required axis the model left empty falls back too. Two unknown domains
collapse onto one `other` row, keeping the higher confidence, because `news_facets` is keyed
on `(news, facet_value)` and cannot hold it twice. Four domains are trimmed to three by
confidence, which is the rule and not an error.

A proposal is deduplicated on `(axis, slug)` across the whole post, so an axis miss and the
`proposed_tags` entry that names the same thing produce one candidate with two pieces of
evidence, not two candidates. A proposal naming a value the vocabulary already has is
dropped: asking an admin to promote a live value is noise. A slug with no ascii left in it
cannot be a `tag_candidates` key, so it is dropped and counted — the item it came from is
still kept with its fallback, which is the part ADR-064 is actually about.

The fragment is checked against the post text after whitespace normalization on both sides,
so a model reflowing a newline into a space is not counted as a hallucination and a quote
the post does not contain is. Entity names normalize NFKC, casefold, collapse whitespace
and strip trailing punctuation, then deduplicate on `(kind, name_normalized)` with the first
spelling kept. No entity resolution: Сбер and Сбербанк stay two entities.

ADR-068 amends ADR-067, because this is the first module whose *strings* are Russian and it
arrived with 81 RUF001/RUF002 errors and no true positives. Ruff turns out to be narrower
than it looks — it flags a confusable letter only when the whole surrounding word is built
from lookalikes — so 81 errors came from 8 words, and 64 of those were the example company
name alone. `[tool.ruff.lint]` now lists the 23 Cyrillic letters in ruff's table under
`allowed-confusables`, a set fixed by ruff and not by our prose, so it is written once. The
cost was measured rather than argued: setting the `domain` fallback to a Cyrillic-contaminated
`other` now passes `ruff check`, and failed four canonicalizer tests by name either way.
`_TRAILING_PUNCTUATION` spells its ellipsis, guillemets and long dashes as code points, which
is easier to trust than the glyphs and unrelated to the Russian-word question.

294 tests pass, up from 268. `mypy src/meshbowl` exits 0, and both ruff commands exit 0.


## 2026-09-29 — The corpus estimate table says 323 posts per day

One number in `docs/epics/frozen-corpus.md` disagreed with every other place that states
it. The "Measured expectations, and what actually happened" table gave the estimated posts
per day across 14 channels as 324; ADR-062 and the changelog entry beside it both say 323.
The pre-ADR-062 `posts_per_day` column in `configs/channels.yaml` at commit `297ecf8` is
the source, and its fourteen values sum to 323 — 39, 6, 4, 38, 44, 34, 9, 5, 41, 3, 54, 8,
35, 3. The table was a transcription slip, so the table is what moved.

The observed value, 131, is correct and did not move. The other four estimates were each
checked against their source and agree: 485 pages, 20 to 40 minutes, 5 to 10.5 MB, roughly
4,500 posts. Nothing derives from the wrong figure either — 323 x 14 is 4,522, still
"roughly 4,500 lines". `configs/channels.yaml` is untouched: its current column correctly
sums to 131, the observed rate.

No ADR and no `PLAN.md` line. ADR-062 already owns this number, and a second entry would be
a second authoritative location for one fact. No test either: pinning a frozen historical
estimate is the floor ADR-059 rejected.


## 2026-09-29 — Ruff is in the gate, and the formatter leaves Markdown alone

Ruff has been a dev dependency since phase 0, with a deliberate lint selection — `E`, `F`,
`I`, `UP`, `B`, `SIM`, `RUF` — and nothing ever ran it. It failed. `## Checks` in
`CLAUDE.md` now names four commands instead of two: `uv run ruff check .` and `uv run ruff
format --check .` join pytest and mypy, and all four must exit 0 for a task to be done
(ADR-067). A configured tool nobody runs rots silently, and whoever runs it first meets a
pile instead of one error.

The pile was small: three lint errors, all in `tests/`, and seven unformatted files. The
errors were an unused unpacked `snapshot` in `test_corpus.py` (RUF059 — twice in the same
test; fixing the second binding revealed the first), a nested `with capture_logs()` inside
`with pytest.raises()` in `test_tme_adapter.py` (SIM117), and a Yoda comparison two lines
below it (SIM300). None of them changed what a test asserts.

`line-length = 100` and the `select` list did not move, because ADR-067 measured them: the
formatter touches 7 files at 100, 17 at 96, 23 at 90, 24 at 88 and 26 at 79. The hand style
in this repository already *is* ruff-at-100. Every one of the seven diffs is a rejoined line
or blank-line spacing — `cli.py`, `pipeline/corpus.py`, `sources/throttle.py`,
`sources/tme_web.py`, `test_collector.py`, `test_corpus.py`, `test_tme_adapter.py`. No token
changed.

`[tool.ruff.format]` excludes `*.md`. Ruff formats Python code blocks inside Markdown, and
applied here it squashed the aligned trailing comments in the `docs/epics/llm-layer.md`
code sketches into a single space. That alignment is how the design reads. The exclusion
sits under `[tool.ruff.format]` and not `[tool.ruff] extend-exclude`, so `ruff check` keeps
its full reach. No lint rule was added, no `# noqa`, no per-file ignore, no hook and no CI
workflow — ADR-067 rules out each one.

268 tests pass, unchanged. `mypy src/meshbowl` exits 0, `ruff check .` exits 0, `ruff
format --check .` reports 33 files already formatted.

## 2026-09-29 — One way in and out of every model this project calls

Five stages will call a language model. Each one needs the same four things: the right
model pinned to the right provider, a cached response so a re-run is free, a logged cost,
and a failure that does not take the run down with it. They are written once now, in
`src/meshbowl/llm/`, before the first caller exists — retrofitting `llm_calls` after three
stages exist means three stages of missing cost history.

`base.py` is the contract: `LLMRequest`, `LLMUsage` and `LLMResult` as frozen slotted
dataclasses, and the `LLMProvider` Protocol, the way `sources/base.py` describes a source.
`LLMResult` carries every `llm_calls` column except `ref_table`, `ref_id` and `created_at`
— the same split `FetchOutcome` uses with `fetch_log`. Two rules hold for every
implementation: a failure never raises out of the layer, it comes back as
`status="error"` so the caller can skip one post out of 1,800; and the provider never
touches the database, so it is testable without Postgres. `complete_many` keeps the
interface batch-capable under ADR-034 and is bounded concurrency in v1, not a batch
endpoint.

Prices left the stage entries in `configs/models.yaml` for a `prices:` map keyed by model
id (ADR-065). Three of the six stages had no price at all and all three run the
canonicalizer's model, so the pair was one fact spread over four stanzas. `Routing.load`
now refuses a stage whose model the map has no price for, and says which stage: costing
zero silently is worse than not starting. Cost is computed from that table and never read
from the number the provider reports, so a renamed field on their side cannot turn the
cost history into zeros. `budget.max_usd_per_run` is 2.0, and `CostBudget.charge` records
the spend *before* it raises, so a stopped run reports where it stopped.

`openrouter.py` sends the dated model id, `provider.order`, `provider.allow_fallbacks:
false`, the stage temperature, and `response_format` as a JSON schema where the stage
declares `structured_outputs`. Deleting the `allow_fallbacks` line from the body fails
three tests by name. Two retries with exponential backoff and jitter on a transport error,
a 429, a 5xx, an unparseable body or one that fails the schema; a 401 is not retried,
because it will not change.

`cache.py` is the decorator of ADR-065, not a feature of the provider: `CachedProvider`
satisfies the same Protocol and wraps any other one, so every stage built later gets free
replay without knowing a cache exists. The key is sha256 over canonical JSON of the model
id, provider order, `system`, `user`, the schema, the temperature and `max_output_tokens`
— every input that can change the answer and nothing that cannot. The stage *name* is
deliberately out: two stages with identical routing share an answer. Files land at
`eval/llm_cache/<key[:2]>/<key>.json` through a temp file and an atomic rename. Only a
schema-valid response is stored, never an error or a 429, or one bad afternoon would
freeze into every later replay. A hit returns the stored content and token counts with
`from_cache=True`, `cost_usd=0`, and a latency measured on the file read, so "what did
this run cost" and "what would it have cost cold" both stay answerable. A corrupt file is
a miss, logs at warning, and is overwritten.

`log.py` writes the rows, in batches, as a run proceeds — cache hits included, with
`from_cache=true` and zero cost. Without those rows the phase 3 exit criterion, "the
second run costs nothing", is a claim nobody can check.

`FakeProvider` lives in `tests/conftest.py` beside the fixtures, because the arbiter, the
editor, the renderer and the query parser will all want it. It prices through the real
`Routing`, so a test asserting a cost asserts the production arithmetic.

`jsonschema` is a new dependency: a model answer is checked against the request schema
before it is trusted or cached. A request with no schema — the renderer, which writes
Russian prose — has nothing to check and is stored as it came.

268 tests pass, up from 236. `mypy src/meshbowl` exits 0. Re-run under a socket guard that
blocks every off-machine connection, all 32 new tests still pass: nothing here reaches a
real model.

## 2026-09-29 — The facet vocabulary lives in the database, and `domain` has an escape hatch

`domain` was required and had twelve tech values, none of which fit an Emmy sweep or a
music festival. `event_type` had an `other` from the start; `domain` did not. It has one
now — `{slug: other, label_ru: "Другое"}`, its thirteenth value (ADR-064). Slugs are plain
text with a per-axis unique constraint and no CHECK, so this was a config line and a
re-seed, not a migration.

The vocabulary the canonicalizer will read is the database, not the file, so the file
needs a way in. New `src/meshbowl/pipeline/facets.py` reads `configs/facets.yaml` into
`FacetSpec`, `FacetValueSpec` and `Vocabulary`, the way `ScrapeLimits.load` reads
`configs/scraping.yaml`, and `seed_facets` upserts it into `facets`, `facet_values` and
`tag_aliases`. `meshbowl facets seed [--schema NAME]` runs it and prints one line per
axis: 13 domain values with 9 aliases, 10 industry, 11 event_type with 6 aliases, 5 geo.

Two rules decide what a re-seed may touch, and both protect an admin's work. It never
deletes: a value in the database the file does not mention is a promotion the file has
not caught up with (ADR-020), not a stale row. And it writes only what the file owns —
labels, the axis flags, the alias target. `is_active` is left alone, because turning a
value off is an admin decision, and `centroid` is left alone, because embeddings compute
it (ADR-021).

Idempotent in the strict sense, not just in row counts: every upsert carries a `WHERE`
guard on the row actually differing, so a second run over an unchanged file executes no
write. Seeded twice into a scratch schema, all three tables hashed byte-identical,
`created_at` and `updated_at` included. A relabelled value still updates, and
`updated_at` is set explicitly in the `SET` clause because `ON CONFLICT` does not
exercise `Column.onupdate`.

A dangling alias fails at load rather than at write, and the message names the alias.
This is the one failure worth a hard error: the canonicalizer normalizes through
`tag_aliases` *before* it looks the slug up, so an alias pointing at an undefined slug
would map a perfectly good model answer onto nothing, silently. Aliases listed under an
axis the file has no facet for fail the same way.

236 tests pass, up from 225. `mypy src/meshbowl` exits 0.

## 2026-09-29 — The corpus volume numbers are the measured ones

`posts_per_day` in `configs/channels.yaml` summed to 323. The 14-day corpus says 131.
Every volume estimate in phase 2 was built on that column, and every one of them came
out high by roughly the same factor (ADR-062).

The probe extrapolated a daily rate from the time span of one page. Channels post in
daytime bursts, so a page covering four busy hours reads as a rate that would hold all
day. That overstates the busiest channels most — 3.7x for `exploitex`, 1.2x for the
quietest. The column now holds the measured values and the header comment says where
they come from.

Documentation only. Nothing parses `posts_per_day` — `collector.py` reads `username`,
`title` and `aliases` — so no behaviour changes, and no test asserts these rates. One
that did would fail on ordinary channel drift, which is the mistake ADR-059 rejected in
the test-count floor.

## 2026-09-29 — A finished snapshot is read-only again

Re-running `corpus capture` on the finished `2026-09-14_2026-09-27` snapshot printed
"snapshot complete; nothing left to capture", made zero requests, and wrote 329
insertions and 165 deletions into a committed file. A frozen corpus that a no-op
command modifies is not frozen, and every phase after this one is measured against it
(ADR-061).

The worse half was not the diff. `run` cleared `finished_at` and wrote the manifest
*before* the walk, so throughout a 164-page replay the committed file said
`finished_at: null`. A crash in that window left a committed snapshot claiming a run
that never finished — from a command that had nothing to do.

`Capture.run` now decides that before it writes anything. A manifest whose every
channel carries a stop of `window_edge` or `history_end`, and whose channels cover
everything this run asked for, is finished: the run builds its report from the
journal, releases the lock and returns. It replays no file under `raw/`, rebuilds no
`posts.jsonl`, and does not write `manifest.json` at all. The report still names every
channel with its pages, posts seen and posts in window, so the command tells you what
is there rather than going quiet.

`manifest.finished_at` now means the corpus is complete, which is what its name always
claimed. It used to be stamped by any run that returned, including one that broke out
on an open breaker with channels still uncaptured — false on exactly the path a reader
would check. `CaptureReport.finished_at` is still stamped unconditionally, because it
is the run's own end time and the CLI prints the elapsed line from it.

The gate reads `stops`, not `finished_at`, so the manifest has one authority on
completeness instead of two that can disagree. An old manifest carrying a stale
`finished_at` beside complete stops is recognised as complete and left untouched.

Two mechanisms, because the gate alone is not enough. It covers a wholly complete
snapshot. A resume where one channel has work and thirteen do not still calls
`write_manifest` once per channel, so `write_manifest` also compares the payload with
the file and skips an identical write. It returns whether the file changed, which is
what a test can assert without mtime games. `write_lock` is deliberately not changed:
a heartbeat that skipped an identical write would stop proving liveness.

Adding a channel to `configs/channels.yaml` and re-running is not the terminal case —
the new name is absent from `manifest.channels`, so there is work, and the run
proceeds normally.

One capability went with it, on purpose: `capture` no longer re-fetches a raw file
missing from a finished snapshot, because it never reads `raw/` on that path.
`corpus verify` is what reports a missing or orphaned page.

Confirmed end to end, not only in tests: `corpus capture --from 2026-09-14 --to
2026-09-27` printed all fourteen channels and "snapshot complete", made zero requests,
left `manifest.json` and `posts.jsonl` byte-identical, and left `git status` clean.
`corpus verify` exits 0 on both committed snapshots.

225 tests pass, up from 217. `mypy src/meshbowl` exits 0.

## 2026-09-29 — A tolerated silent fetch says so, at warning

`record_no_response` counted the first two failures of a silent spell and said
nothing. Under ADR-050 those two produce no throttle signal and no backoff, so a
spell that ended at two looked exactly like two unrelated timeouts. Inside one sweep
they are not unrelated: all 14 channels share the host `t.me`, so three channels
failing in a row is three consecutive failures on one host. It now logs
`silent_fetch_tolerated` with the host, the consecutive count, the threshold and the
error text the adapter saw (ADR-060).

The level is **warning**, one step above the `slow_fetch_tolerated` line of ADR-057,
and the asymmetry is the point. A tolerated slow page is returned and the walk
continues — nothing is lost. A silent fetch always raises `FetchFailed`, and both
callers end that channel's walk on it, so by the time the line is logged a channel is
already short. Logging both at info would claim they cost the same. Warning also
keeps the silent line visible under `LOG_LEVEL=WARNING`, where the slow one correctly
disappears.

The adapter builds the error string once and hands the same one to both the log line
and `FetchOutcome.error`, so the two cannot disagree about what the host did.

Nothing else moved. The fetch that trips still logs `circuit_breaker_open` and only
that, and still sets `ThrottleSignal.NO_RESPONSE` — a signal in `fetch_log` continues
to mean the breaker opened (ADR-050).

The tolerated slow line of ADR-057 was never covered by a test, which is how the
silent one stayed missing for a whole phase. Both are asserted now, including their
levels and fields. Deleting either one fails a test that names the event.

217 tests pass, up from 212. `mypy src/meshbowl` exits 0.

## 2026-09-29 — The check list names the commands, not a test count

The `## Checks` block in the project `CLAUDE.md` carried `# 142 tests as of
2026-09-28` beside `uv run pytest`. It was there to tell a missing test from a normal
run, and it never could. Nothing updated it, so it drifted from 142 to 212 — 70 tests
across five phases — while every task in between passed its own check list. The
comment is gone, and one line under the block says the count lives here, one entry
per change (ADR-059).

No machine-checked floor was added. pytest already exits non-zero on a collection
error and prints skips in its summary, and a deleted test is a deliberate line in a
diff. Both check commands are unchanged.

## 2026-09-29 — A snapshot has one writer, and it says so

Two `corpus capture` processes on one snapshot id used to corrupt it quietly. Each
read the manifest once, held it in memory, and rewrote the whole file at every
channel boundary, so the last writer won and the other's journal entries were gone
while both had already archived their pages (ADR-058).

The mild symptom was the one you saw: three `remedia` pages whose stored hash did
not match the file beside them. The severe one is that `read_archive` walks
`manifest.pages` and never the directory, so pages whose records were overwritten
away are invisible. If each process covered some channels, `posts.jsonl` gets built
from whatever survived, `finished_at` is stamped, and `corpus verify` **passes** on
a corpus that is quietly a fraction of its intended size.

A capture now writes `capture.lock` into the snapshot: host, process id,
`started_at` and `heartbeat_at`, through the same temp-file-and-rename the manifest
uses. The heartbeat moves once per page, replayed or fetched. A capture that finds a
marker younger than 120 seconds prints who holds the snapshot and exits 1 without
touching anything. An older one it takes over and continues as a normal resume.

The marker is checked for **ownership**, not just presence: a running capture whose
next heartbeat finds a marker that is not its own stops at once. A sleeping laptop
can make a live owner look stale, and this is what keeps that costing one page
instead of the snapshot.

**Why a heartbeat and not a `--force` flag.** The incident was not a crash. It was a
process believed stopped whose child was still fetching. A flag hands that judgement
back to the person who already got it wrong; a heartbeat gives it to something
observable. The cost is that an interrupted capture must go quiet for two minutes
before it can be resumed. 120 seconds is about four times the longest honest gap —
one bucket wait plus one HTTP timeout, roughly 25 seconds at the backfill rate.

`corpus verify` also reports stored pages the manifest does not name. That is what an
orphaned page from a race looks like, and nothing used to see it. Both committed
snapshots are clean: 164 of 164, and 2 of 2.

Confirmed end to end, not only in tests: a capture against a snapshot holding a fresh
marker printed `other-machine pid 4242 holds it, heartbeat 2s ago` and exited 1,
making no request. The same command against an eight-minute-old marker took it over
and replayed all 164 pages with zero requests.

212 tests pass, up from 204. `mypy src/meshbowl` exits 0.

## 2026-09-28 — A slow page no longer stops the crawl on its own

`slow_response` needed one crossing to open the circuit breaker. It now needs three
in a row, the rule silence has followed since ADR-050 (ADR-057). Every other signal
is unchanged: a 429, a 403, an empty page and a stuck cursor still trip on the first
one.

The split is between statements and symptoms. A 429 is the source using its words,
and an empty page or a repeated cursor has no innocent reading. A slow page has one.
The sixteen probes of 2026-09-24 ran 940-1433 ms with a median of 1117 ms, and the
slowest was only 1.28x the median — so the 3x line sits near 3,350 ms, far outside
anything normal traffic does. A single crossing is therefore much more likely to be
our own bad minute than the source pushing back. The first real corpus capture lost
two minutes to exactly that, on a run with no 429 and no 403 anywhere in it.

Two rules keep this from rotting:

- a slow fetch stays out of the response-time baseline whether it trips or not.
  Tolerating two per trip makes a self-raising median *easier* to reach, not harder
- a stored `throttle_signal` still means the breaker opened. The tolerated fetches
  are recorded in full, and `duration_ms` is what names them

**Backfills now record their response times.** `PageRecord` in the capture manifest
gained `duration_ms`. A sweep has always logged durations to `fetch_log`; a capture
writes no database row by design (ADR-053), so its times went nowhere — which is why
the run that caused this decision could not be analysed at all. The field is
optional, and the committed `2026-09-14_2026-09-27` snapshot still verifies without
it: 164 pages, 1,839 posts, exit 0.

One test harness changed with it. `tests/test_corpus.py` used the real
`perf_counter`, so genuine microseconds reached `manifest.json` and two captures of
the same pages produced different journals — which is the one thing the resume test
of ADR-054 exists to rule out. It now uses a stopwatch that ticks a fixed step per
reading.

204 tests pass, up from 193. `mypy src/meshbowl` exits 0.

## 2026-09-28 — The models and the migrations can no longer drift apart

`news.embedding`'s HNSW index lived in the database and nowhere in `db/models.py`,
from phase 0 until now. `alembic check` reported it as a pending *drop*, so the next
autogenerated revision would have deleted the index the clustering and query paths of
phase 5 depend on (ADR-056). Nobody ran `alembic check`, so nothing said so.

The model declares it now, beside the two indexes it already had. Migration `0001` is
untouched: its raw `CREATE INDEX` is applied, and `op.create_index` would emit the same
DDL. Every `create_all` schema — the test database and `corpus load --schema` — gets the
index as well, which is what those schemas are for.

`tests/test_schema.py` turns the next drift into a test failure. It builds
`<db>_migrations` with `alembic upgrade head` in a subprocess, then asks
`alembic.autogenerate.compare_metadata` what it would still write against
`Base.metadata`. Any operation at all fails the test, and the message names them, so the
reader sees which object drifted. The database is dropped `WITH (FORCE)` and rebuilt at
the start of every session, so an edited migration cannot pass against a leftover already
stamped at head; it is left behind afterwards, so a failure can be inspected. The
existing `<db>_test` could not do this job — `create_all` builds it from the models, so
it would compare the models to themselves.

Cost: **+2.2s**, from 14.2-14.7s for 192 tests to 16.1-16.8s for 193, measured back to
back on one machine. That is inside the 2-4s ADR-056 estimated. The 12.6s baseline quoted
there was measured earlier the same day and no longer reproduces, so the paired numbers
above are the ones that mean anything.

Checked by reverting the declaration: the new test then fails with `remove_index` on
`ix_news_embedding_hnsw` named in its output. With it in place `uv run alembic check`
reports no operations.

## 2026-09-28 — The frozen corpus exists

`eval/corpus/2026-09-14_2026-09-27/` holds 14 days of all 14 channels. It replays
to identical normalized posts twice, so phases 3 to 6 now have something to be
measured against. `posts.jsonl` and `manifest.json` are committed; `raw/` is not
(ADR-052).

| | estimate | actual |
|---|---|---|
| pages | 230-485 | **164** |
| posts | 2,800-4,500 | **1,839** |
| crawl time | 20-40 min | **~14 min** (164 requests at 1 req/5s) |
| raw HTML, gzipped | 5-10.5 MB | **3.8 MB** (20.2 MB plain) |
| `posts.jsonl` | ~4,500 lines | **1,839 lines, 2.75 MB** |

Every channel stopped at `window_edge`, so the window is covered on all 14. Wall
clock was 20 minutes including two circuit-breaker waits. `corpus verify` exits 0
twice in a row; `corpus load` into a scratch schema stores all 1,839 posts across
14 channels, with 85 paid posts and 60 forwards, no null `content_sha256` — and
zero `fetch_log` rows, which is ADR-053 holding in practice.

**The corpus is about half the size every estimate assumed**, because
`posts_per_day` in `configs/channels.yaml` is high for all 14 channels, by 1.2x to
3.7x. Channels post in daytime bursts, so a rate extrapolated from one page's time
span overstates the daily total. Recorded in `## Discovered`: it touches ADR-040's
labeling volume and cost estimate, ADR-052's size argument, and ADR-013.

Two problems the live run exposed, both now closed:

- the circuit breaker tripped twice on `slow_response`, not on a 429 or a 403.
  Resume handled both — the finished channels replayed from disk with no requests
- a page's stored throttle signal used to stop the replay at that page, so a
  throttled channel could never be finished. Fixed and covered by tests before the
  capture was restarted

## 2026-09-28 — A snapshot can be checked and reloaded

The two commands that make a frozen corpus usable rather than merely stored.

`meshbowl corpus verify <id>` re-parses every file under `raw/` and compares the
result to the committed `posts.jsonl`, byte for byte. It also hashes each raw file
against the manifest. Non-zero exit on any mismatch. The two checks are separate
because they fail differently: the hash catches a damaged archive, the byte
comparison catches an edited corpus or a parser that no longer produces what it
produced.

`meshbowl corpus load <id> [--schema NAME]` reads `posts.jsonl` into the database
through the live sweep's own `upsert_posts`, so `content_sha256`, `is_ad` and
`erid` come from one writer, not two (ADR-053). No network. Channels the snapshot
names are created through `resolve_channel`, so the identity rules are the same
ones a sweep applies. `--schema` targets the scratch schema ADR-039 needs for
phase 7, creating it and its tables on first use.

**Capture and verify now share their derivation.** `posts.jsonl` is built from the
manifest and `raw/`, by the same function in both commands, so what capture writes
is by construction what verify expects. That also fixed a defect found while
building the fixture: a capture of only some channels used to overwrite
`posts.jsonl` with just those channels' posts.

`eval/corpus/fixture_2026-09-21_2026-09-24/` is committed, `raw/` included — the
one exception to the ADR-052 ignore rule. It is a real capture over two of the 16
parser fixtures, `exploitex` and `neuroset_vidit`, with the daily budget set to
one request per channel. 2 pages, 19 posts. The window drops four
`neuroset_vidit` posts that precede it, so the filter is exercised rather than
assumed, and `exploitex` carries one paid post, so `is_ad` and `erid` are too.

12 new tests: verify passes on the fixture twice in a row and fails on a flipped
byte, an edited `posts.jsonl` and a deleted archive file; a fresh capture passes
its own verify; load fills the derived columns from the same code a sweep uses,
creates the channels it names, and is idempotent — a second load updates 19 rows,
inserts none, and leaves `first_seen_at` alone; and a scratch-schema load leaves
the default schema empty.

## 2026-09-28 — An interrupted capture picks up where it stopped

Re-running `meshbowl corpus capture` on an existing snapshot id finishes it
instead of starting over (ADR-054). A breaker trip at minute 35 now costs the
three minutes left, not the whole 40.

Resume is a replay, not a bookmark. Each channel is walked from its newest page
exactly as on a first run, except that a `(channel, cursor)` pair the manifest
already records is answered from `raw/` instead of from the network. So the walk
follows the same chain of cursors, stops in the same place, and rebuilds
`posts.jsonl` whole — a resumed snapshot is not a second-class one.

Storing "where each channel got to" was the obvious alternative and is worse: the
manifest would then carry a cursor the source produced but nothing verified, and
`posts.jsonl` would have to be stitched from two runs.

- only a page that came back 200 is replayed. A recorded 403, 429 or 500 is a
  cursor that was never successfully read, so it is asked for again — otherwise
  one bad response would freeze that channel for good
- a replayed page never stops the walk on the throttle signal stored beside it.
  That signal describes the fetch, not the page: honouring it on replay pinned a
  channel to the page where the breaker once tripped, so no later run could get
  past it. The first real capture hit exactly this on `whackdoor`. The structural
  stops still hold — a page with no cursor to follow, or one that repeats, ends
  the channel whether or not a signal was recorded
- a re-fetched cursor replaces its journal entry in place instead of appending a
  second one, so the journal stays one entry per cursor and in walk order. That
  order decides which copy of a twice-seen post wins
- a run in progress clears `finished_at`, so a crash leaves a manifest that says
  it is unfinished rather than one that looks complete
- a journal entry whose `raw/` file is gone is dropped and the page fetched again.
  The archive is git-ignored, so it can be absent or partial, and failing the
  whole run over it would be the wrong answer
- resuming a snapshot directory that holds a different window is refused before
  any request goes out
- the per-channel summary now separates pages fetched from pages replayed

Eight new tests: an interrupted capture and its resume request no URL twice and
produce the same manifest and the same `posts.jsonl` as an uninterrupted run; a
finished snapshot re-run issues zero requests; a deleted archive file is fetched
again; a run killed between pages leaves a readable journal whose hashes still
match the files; and a rename that fails mid-write leaves the previous manifest
whole rather than a truncated one. A channel throttled mid-walk finishes on the
next run, and a channel whose pages repeat still stops.

## 2026-09-28 — A window can be captured to disk

`meshbowl corpus capture` crawls a date window into `eval/corpus/<id>/` and writes
files only — no `posts` row, no `fetch_log`, not even a session (ADR-053). This is
the first half of the frozen corpus; `load` and `verify` follow.

- `pipeline/corpus.py` — the window, the snapshot paths, the manifest model, and
  `posts.jsonl` serialization. Capture walks one channel at a time through the
  existing adapter, so the one global token bucket, the circuit breaker and the
  daily budget apply unchanged
- `sources/tme_web.py` — `fetch()` returns the parsed page *and* the response body.
  `fetch_page()` still returns just the page, so the `SourceAdapter` contract is
  untouched; the archive needs the bytes because ADR-036 stores what was fetched
- `cli.py` — `corpus capture [--from DATE] [--to DATE] [--channel USERNAME]...`,
  defaulting to the 14 complete UTC days before today, at the backfill rate
- `.gitignore` — `eval/corpus/*/raw/**` (ADR-052), with `fixture_*` snapshots
  excluded from the ignore for the `load` and `verify` tests to come

The manifest is the journal, not a summary: every page is appended and flushed
through a temp file plus an atomic rename before the next request goes out, so a
run killed halfway leaves the previous valid manifest (ADR-054).

Aliases are collapsed *before* fetching, from `configs/channels.yaml` rather than
from the database, so `zadrot` and `d_code` are never captured beside `remedia`
and `kod_ru`. The live sweep can resolve identity from the page it fetched; a
capture doing the same would already have spent the requests.

**One rule the fixtures forced.** `posts.jsonl` keeps one line per
`(canonical_username, msg_id)`, the later reading winning. The same post arrives
twice for ordinary reasons — consecutive pages overlap, and the `zadrot` and
`remedia` fixtures are the same 20 messages fetched seconds apart. The copies are
not identical, because views move between fetches, so writing both would have made
the byte comparison depend on the order they arrived in.

The window is filtered in the derivation, never in the archive (ADR-055): `raw/`
keeps the straddling page whole, `posts.jsonl` keeps only the posts inside the
window.

30 new tests over a synthetic five-page channel and the 16 fixtures: the walk stops
at the window edge and not on the page that straddles it, only in-window posts
reach `posts.jsonl`, the same posts serialize to the same bytes, the manifest's
sha256 values match the files on disk, an alias is never fetched beside its
canonical name, a repeated page and a stuck cursor each stop that channel, and a
spent budget stops the run with a resumable journal.

## 2026-09-28 — Stored links are the links Telegram published

`t.me/s` writes query separators as `&amp;amp;`. The HTML parser decodes that
once, correctly, which left `&amp;` inside the stored URL. Following one sent a
parameter literally named `amp;utm_medium` (ADR-051).

- `sources/tme_web.py` `_links` unescapes the href one further level, before the
  `#` check and the dedup. Nothing else about the URL changes — no
  percent-decoding, no parameter stripping
- `_forward` is deliberately untouched: forward origins are plain
  `t.me/<channel>/<id>` paths with no query string, so no entity can appear there

Measured on the 16 fixtures: 6 of 352 links carried `&amp;`, in `concertzaal`,
`cyberpolice_rus`, `neuraldvig` (3) and `yandex`. Every href with a `&` was
double-escaped — 6 of 6, no single-escaped counter-example. The link total is
unchanged at 352. Ad detection gives the same answer as before, because the token
still reads as `erid=` inside `amp;erid=`.

## 2026-09-28 — A silent host now backs off

A host that answered nothing was retried at the full sweep rate every 30 minutes,
forever. All five existing throttle signals are properties of a *response*, and
`fetch_page` raised before the code that classifies a fetch ever ran, so nothing
could trip the breaker (ADR-050).

- `throttle.py` — a sixth signal, `no_response`, and a per-host `fails:<host>`
  counter beside the existing trip counter. The third consecutive failure resets
  the counter and trips the breaker at the base backoff. A healthy fetch clears
  both keys, so the three have to be consecutive
- `tme_web.py` — the transport error handler counts the failure before raising.
  The signal is written to `fetch_log` only on the fetch that actually trips, so a
  row carrying a signal still means the breaker opened. The two tolerated failures
  are recorded in full, as `status_code = NULL` with the exception in `error`
- `configs/scraping.yaml` — `breaker.fail_threshold: 3`

Three rather than one because all 14 channels share the host `t.me`: tripping on a
single transient timeout would skip the rest of the sweep. That skip loses no
posts, but it spends a breaker trip on noise. No transport failure has been
observed yet, so the threshold is a judgement, not a fitted number.

## 2026-09-28 — Paid posts are marked

`posts.is_ad` and `posts.erid` stop being columns nothing writes (ADR-049). Both
columns already existed, so there is no migration.

- the collector scans `text` first, then each link, for an `erid` token. Text wins,
  because a post carrying both states its own token in the body and passes a
  different one to the advertiser's landing page — `whackdoor/31679` is that case
- both values are in the upsert write set, so a re-crawled post recomputes them and
  a later pattern change needs no backfill for anything still on the page

Measured over the 214 posts in the 16 fixtures: 7 distinct posts carry a token,
4 of them only inside a link query string. Scanning `text` alone would miss more
than half the ads.

## 2026-09-28 — An edited post is canonicalized again

The trap is closed before phase 3 lays it: until now a re-crawled post got fresh
text and kept its old `canonicalized_at`, so the canonicalizer would never revisit
it and news items built from the old text would sit there looking current (ADR-048).

- migration `0002` adds `posts.content_sha256`, nullable, no index
- `pipeline/collector.py` — `content_sha256()` hashes the six parsed fields the
  canonicalizer reads. Views and reactions are excluded: they belong to
  `post_metrics` and move on every sweep
- the stored hash now rides along with the known-ids query, so detecting a change
  costs no extra round trip. A differing hash clears `canonicalized_at`; a NULL
  stored hash is filled and the timestamp left alone, so a backfill does not
  re-canonicalize the corpus
- `sources/tme_web.py` — `raw_html_sha256` strips the `data-view` attribute, which
  carried a per-request timestamp and token. The value is still not stable, and is
  not meant to be: view counts live in the same fragment

Measured on the 35 posts the two alias pairs fetched twice: `raw_html_sha256`
matched 0 of 35 before the strip and 34 of 35 after, the exception being a post
whose views moved between the two fetches. The content hash matched 35 of 35.

132 tests. `alembic upgrade head` and `downgrade -1` both run clean, and the
migration matches the model with no drift.

## 2026-09-28 — The probe measurements are honest

`_probe_meta.json` shipped with two silently wrong fields, both in the nine no test
asserted. Every field is now either asserted or declared unassertable (ADR-047).

- `fwd` corrected from 16 recorded to the 8 real forwards: `cyberpolice_rus` 4,
  `yandex` 2, `whackdoor` 1, `neuraldvig` 1, zero elsewhere. The probe had counted
  `forwarded_from` substrings, which occur twice per block
- `reactions_blk` corrected from 0 everywhere to the 5-20 blocks each page really
  carries
- `replies`, `is_preview_disabled` and `before_link` removed. The parser models
  none of the first two; the third is superseded by the cursor test, which checks
  the value against Telegram's own `<link rel="prev">`
- `test_fixture_parses_against_probe_measurements` gained the two assertions that
  keep `fwd` and `reactions_blk` honest. Put back, the old values fail 2 of 66
- The `probe_meta` docstring no longer claims blanket independence: `fwd` keys on
  the same forward container class the parser does, so it is a consistency check

## 2026-09-28 — The mypy gate passes

`uv run mypy src/meshbowl` exits 0 for the first time. Both project checks now run
and both are green.

- `db/models.py` — the 7 JSONB columns carry real type arguments (ADR-045).
  `posts.media_kinds`, `posts.links`, `topics.facet_filter` and `entities.aliases`
  take the shape their producer already declares; `post_metrics.reactions`,
  `digests.skeleton` and `digests.validator_report` are `dict[str, Any]` with a
  comment naming the phase that will tighten them. Annotations only — no migration,
  no schema change, no behavior change
- `pyproject.toml` — `pythonpath = ["."]` under the pytest config. The three test
  modules import helpers as `tests.conftest`, which the documented `uv run pytest`
  could not resolve, so collection failed before any test ran

127 tests still pass.

## 2026-09-28 — Phase 1: posts land in the database

The first real data. A sweep of all 14 channels now reads `t.me/s`, resolves who
each page actually belongs to, and stores the posts.

- `sources/tme_web.py` — the `t.me/s` parser and the `SourceAdapter`
  implementation. Parsing is a pure function of the page bytes, so the 16 saved
  fixtures are its regression suite and no test touches the network
- `sources/throttle.py` — one global token bucket at 0.3 req/s, the four throttle
  signals of ADR-029, and a per-host circuit breaker whose state lives in Redis
- `pipeline/collector.py` — channel identity resolution, post upsert, `fetch_log`
- `cli.py` — `seed-channels` and `sweep`, the invocation the compose file documents
- `configs/scraping.yaml` — rates, the daily request budget, backoff, detection
  thresholds
- 127 tests. Database tests run against a `meshbowl_test` database created on
  demand, each inside a transaction that is rolled back

Measured on the live sweep of 2026-09-28:

- 14 channels, 14 pages, 215 posts, 44s — ADR-029 predicted ~45s
- No throttle signal and no error in 30 logged fetches; median response 414 ms
- `zadrot` and `d_code` resolve to `remedia` and `kod_ru`, so 16 supplied usernames
  are 14 channel rows and 2 alias rows, and no post is stored twice
- 11 forwards, 10 carrying the origin message id. The eleventh is forwarded from a
  private channel, which Telegram renders without a link — so the origin is
  genuinely unavailable, not missed
- 171 of 215 posts carry at least one link, 6 of them to GitHub or arXiv: the hard
  dedup signal of ADR-015 is present in real data

Two things the fixtures could not have caught, both found by running it:

- SQLAlchemy writes a Python `None` into a JSONB column as the JSON scalar `null`,
  not SQL NULL. `links IS NULL` then matches nothing and `jsonb_array_length` fails
  on those rows. The collector now writes empty containers, which is also the truer
  statement: the parser always knows what it found
- A live page is not the fixture. `exploitex` served 7 posts on 2026-09-24 and 14
  on 2026-09-28, which is why pagination is driven by observed message ids

## 2026-09-28 — First local environment

The database exists for the first time; the pipeline still does not.

- Docker Desktop with the WSL2 backend; pgvector 0.8.6 and Redis 7 running as containers
- `restart: unless-stopped` on both data services (ADR-044), so a reboot no longer
  needs a manual `compose up`
- `alembic upgrade head` applied `0001` against the live database — 25 tables plus
  `alembic_version`, matching the models
- The dev laptop's native PostgreSQL 17 set to Manual start so the container owns
  port 5432 (ADR-044)

`pytest` collects nothing yet: Phase 1 has fixtures but no tests.

## 2026-09-24 — Phase 0: foundations

Design session settled the architecture; nothing runs end to end yet.

- Decision log with 43 entries (`docs/decisions.md`)
- Full schema: 25 tables, pgvector, hand-written initial migration verified to
  match the models table-for-table and column-for-column
- Repo skeleton, docker-compose (postgres+pgvector, redis, app), uv project
- `SourceAdapter` contract
- 16 `t.me/s` pages captured as parser fixtures
- Seed configs: facet vocabulary, ranking weights, model pinning, 14 channels

Measured during the session, and it changed the plan:

- The 16 supplied usernames are 14 channels — `zadrot` and `d_code` are aliases
- Forward markup carries the origin message id, making attribution and hard dedup
  exact rather than heuristic
- Reaction counts are exact below 1000; view counts are always rounded
- Corpus volume is 200-320 posts/day, roughly 2-3x the original estimate
