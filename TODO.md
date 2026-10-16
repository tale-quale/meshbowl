# TODO

## Now

Design for the seven clustering items: `docs/epics/clustering.md`. Design for the four items
on more arbiter candidates: `docs/epics/arbiter-candidates.md`. Design for the two-model
arbiter: `docs/epics/two-model-arbiter.md`. Before any command that calls a model, the key
check of `CLAUDE.md` must print `8c8`.

Design for the three items on stories and events: `docs/epics/stories-and-events.md`
(ADR-192 to ADR-197). Steps 4 to 6 of its "The order of the work" wait for the
brainstorming of the story prompt (`## Discovered`).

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
  **Waits for the owner's reading, 2026-10-15:** the file is
  `eval/clusters/canon_v6_events_2026-10-15.md`. The owner ran the delete and the DDL by
  hand; the replay paid $0.0027. 1,005 of 1,052 clusters kept, 6 split, 21 events join two
  or more clusters; on the labels the replay is wrong on 23 pairs, the build of 2026-10-14
  on 20. Most joins are a rumour or a leak and its release in one event, made by a free
  join against the closest item (Risk 4). Not tuned.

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

- [phase 5] [design] The owner's reading of the event trial and of the round 3 sample,
  started 2026-10-15, to go on in a brainstorming session. What is left to check by hand:
  1. `eval/clusters/canon_v6_events_2026-10-15.md`, part 3, the splits: read. The owner
     judged five of six as one event each. Part 7 holds their causes from the cache: early
     reports under `t_low` never compared (3), the arbiter's "no" for a date against the
     release (Baltika), most likely the chain guard (Google). Open: the fourth split of 4
     items, not judged and its cause not read; the Google cause, not confirmed.
  2. Part 4, the 21 events that join two or more clusters of ADR-191: not read. Most put a
     rumour or a leak and its release into one event, by a free join against the closest
     item (Risk 4), e.g. "Claude Opus 5.5 may be released today" with the release.
  3. Part 5, the labelled pairs: not read. The replay is wrong on 23, the build of
     2026-10-14 on 20; four are wrong in the replay only, one in that build only.
  4. Part 1 and 6, the report, the cost and the time: not read. See also the entry on 0.17 s
     of database work per item, below.
  5. Whether a date and the event itself, or a plan and its release, are one happening:
     the arbiter prompt and ADR-164 say two, the owner read Baltika and the Resident Evil
     premiere as one.
  6. Whether a split early must stay split (Risk 6, merging events out of scope): three of
     the six splits are two early reports just under 0.60.
  7. The round 3 sample, before any label: keep it, or draw it again with the same number of
     pairs per band of 0.05 (see the entry on how the 100 pairs spread, below). A sample
     file is never overwritten, so a new draw needs the file deleted first.
  8. The other new entries of 2026-10-15 below: the HNSW search that is approximate, the
     study line that counts the old table, the event study that reads no round 3 label.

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
