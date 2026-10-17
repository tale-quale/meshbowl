# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

Design for the three items on stories and events: `docs/epics/stories-and-events.md`
(ADR-192 to ADR-197). Step 2, the event trial, is read (ADR-198 to ADR-200); step 2a, the
bridge merge, is built and waits for the owner's reading. Steps 4 to 6 of its "The order of the work" wait for the
brainstorming of the story prompt (`## Discovered`).

- [ ] **[phase 5]** The bridge merge (ADR-199, ADR-200). Step 2a of "The order of the
  work"; section "Two young events that one item bridges become one".
  - `clusterer.py`: after every join of an item, by a forward, a free join or the arbiter,
    the five steps of "The rule": the other candidate events of the item's search, seeds
    at most `bridge_hours` apart, a partner at `t_low` or more, the one-post rule; the
    event question with the same pair and cache key, highest similarity first; the guard
    on the two seeds when they are under `t_low`; the later event, by seed post time and
    then id, moves into the earlier one with its story; the centroid computed again; no
    answer stops the run at the item
  - `configs/clustering.yaml`: `bridge_hours: 24`, read and checked at load as the other
    keys of "Settings"
  - the report: the line `bridges:` (questions, events merged, stopped by the guard), and
    `bridge` among the calls by kind; the dry run counts the bridge questions in its
    estimate, as it counts the guard
  - tests: the bridge bullet of "Testing"; settling with asking ahead still equals settling
    one at a time; a second replay writes the same events and asks no model
  - then the key check prints `8c8`; `cluster build --schema canon_v6 --dry-run`; an
    estimate over $2 is reported to the owner and not run; else the replay with
    `--max-usd` at the estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_bridge_<date>.md`: the report; every
    merge with the sentences of both events; which of the six splits of part 3 of
    `canon_v6_events_2026-10-15.md` are repaired; the labelled pairs this replay gets wrong
    against the replay of 2026-10-15 (its part 5); the calls, the cost and the time. The
    file is committed; the script is not
  - stop and report to the owner when the merges differ from part 8 of the trial file in a
    way the design did not expect; do not tune
  **Done when:** the four checks of `CLAUDE.md` pass, the file exists, `CHANGELOG.md` has
  the entry with the test count and says how each part of the file was computed, and the
  owner has the file. The item then waits for the owner's reading.
  **Waits for the owner's reading, 2026-10-17:** built and replayed; the four checks pass;
  `eval/clusters/canon_v6_bridge_2026-10-17.md` is committed. 9 merges, each one of the 12
  of part 8; three of part 8 did not happen, and part 6 of the file says why.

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
  **Waits for the owner's labels, 2026-10-15:** built, and the sample is drawn and
  committed: 100 of 22,554 fresh pairs and the 39 `different` pairs, 139 in all
  (`## Discovered` has how the 100 spread).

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
