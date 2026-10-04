# TODO

## Now

- [ ] **[phase 2]** `corpus load` writes the aliases of its channels from the seed file
  (ADR-093). Design: `docs/epics/frozen-corpus.md`, section `load`, "Aliases".
  - `load_snapshot` in `pipeline/corpus.py` gains `seeds: Sequence[SeedChannel] | None =
    None`, read with `load_seed_channels()` when `None`, as `Capture` does
  - two passes: every channel found in `posts.jsonl` is resolved and its posts upserted as
    today; then, for each of those channels, every alias the seeds list under that
    canonical username is filed through the collector's alias writer. Nothing else is
    taken from the seeds: no title, no subscriber count, no channel the snapshot lacks
  - an alias already filed under the same channel is left alone
  - a clash raises an error: the alias is the username of another channel row, or is
    filed under a different channel. `corpus load` prints a message naming the alias, the
    channel the seed file gives it to and the channel that holds it, exits non-zero and
    commits nothing, posts included. A missing or unparsable seed file fails the same way
  - `LoadReport` gains the aliases the snapshot's channels hold and the aliases this load
    created; the output line of `cmd_corpus_load` ends with e.g. `aliases: 2 (0 created)`
  - the same with and without `--schema`; `seed-channels` is not changed
  - tests: injected seeds file an alias, and a second load creates none; each of the two
    clash kinds raises and leaves no post and no alias behind; a seed for a channel the
    snapshot lacks creates no channel; a load of `2026-09-14_2026-09-27` with the committed
    seed file leaves `d_code` under `kod_ru` and `zadrot` under `remedia`; after that load,
    the prompts built for all posts are equal before and after a full `seed_channels` on
    the same database; the existing load tests pass unchanged
  - docs: drop "designed, not built yet" from the "Aliases" heading in
    `docs/epics/frozen-corpus.md`; in `docs/epics/canonicalizer.md`, the sentence that
    says a load into a scratch schema writes no aliases gains "until ADR-093"
  **Done when:** the four checks of `CLAUDE.md` pass, and `corpus load
  2026-09-14_2026-09-27 --schema <fresh name>` prints `aliases: 2 (2 created)` with no
  other step run before it. `CHANGELOG.md` carries the entry and the test count.

- [ ] **[phase 3]** `canon run` also prints the totals of the whole schema (ADR-090).
  - after the pass line, `_print_canon` in `cli.py` prints one more line, read from the
    schema the run wrote to: all items in `news`, the verified share and the
    `domain=other` share, e.g. `schema total: 1575 items, 93.2% verified, domain=other 37.0%`
  - verified = items whose `fragment` is not null, over all items — the same meaning
    `fragment_verified_share` has (ADR-071); `domain=other` is counted the way
    `domain_other_items` counts it for one pass
  - the totals cover the whole schema even under `--channel` or `--limit`, and the label
    says so
  - the pass line, `CanonReport.posts` and the per-pass cost stay as they are; a cache hit
    is still a post of this pass
  - not printed on `--dry-run`; an empty schema prints zeros, never divides by zero
  - tests with `FakeProvider`: a second pass that only replays from the cache prints the
    same totals as the first; a `--channel` run over one of two canonicalized channels
    prints the totals of both
  **Done when:** the four checks of `CLAUDE.md` pass, and a second `canon run` on the
  fixture snapshot prints schema totals equal to a `SELECT` over `news`. `CHANGELOG.md`
  carries the entry and the test count.

## Discovered

- [phase 9] [design] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] [design] Every sweep parses views and per-emoji reactions and then discards
  them: the snapshot worker of ADR-008/ADR-030 that would write `post_metrics` does
  not exist, and `posts` has nowhere to put them. Ranking needs `z_er` and
  `z_velocity` from that table, so the first `+1h` samples are being lost for
  every post crawled until it is built. 215 posts swept on 2026-09-28 carry views
  and 1049 reaction counts in the fixtures alone.


- [phase 3] [design] A/B the canonicalizer model on the frozen corpus: `qwen/qwen3.7-flash`
  (pinned today by ADR-069) against `qwen/qwen3.8-flash` and
  `deepseek/deepseek-v4.1-flash`. Live prices per Mtok on 2026-09-30, in/out: qwen3.7
  0.03/0.13, qwen3.8 0.15/0.47, deepseek-v4.1 0.0198/0.396 on OpenInference — 5x and
  3.6x the output rate of the pin. Endpoints differ in a way that matters: qwen3.8 is
  Alibaba only like qwen3.7, while deepseek-v4.1 has 34 endpoints from 0.0198 to 0.60
  in with three that drop structured outputs, so it needs the ADR-033 provider pass that
  qwen does not. All three support `response_format` and a toggleable `reasoning`. Needs
  brainstorming to become a `## Now` item: what is compared (cost, duration, items per
  post, `domain=other` share, and some judgement of sentence quality), on what sample,
  and what decides it. Cost is the easy half and the only half measured so far. ADR-072's
  probe runs both of these models on the posts where the pin fails a gate and records the
  answers, so this entry gets its evidence first and may be settled without a full-corpus
  run at all. What it no longer inherits is a judging method: the rules once written into
  ADR-069 were superseded by ADR-072, which deliberately decides nothing. Reading the probe
  file is itself the next brainstorming session.


- [phase 3] [design] The arbiter, editor and channel profiler still name
  `deepseek/deepseek-v4-flash-0731`, whose real output rate is $1.28/Mtok — 10x Qwen3.7
  Flash — and which billed 4,503 output tokens a call as a reasoning model. ADR-069
  changed only the canonicalizer, because the other three stages are unbuilt and their
  prompts and volumes are nothing like it. Each will need the same measurement when it is
  built, and none of them should inherit that model by default.


- [phase 9] [design] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.


- [phase 3] [design] A post whose call fails keeps the `news` rows an earlier run wrote, and
  nothing marks the corpus as mixed. `replace_news` only deletes inside the successful
  path, deliberately: "a transport failure is not evidence that the old answer was
  wrong". The consequence showed up here — after the first bounded run, one item on post
  43 was still output from the earlier *uncapped* run, so the export held 1,460 items
  from two configurations and a fresh run from empty would have produced 1,459. It was
  deleted by hand to make the measurement uniform. There is no flag, no counter and no
  query that would have surfaced it; it was found by comparing a row's `created_at`
  against the run's start. It matters more now: ADR-072's gates are queries over whatever is
  in the schema, so a silently mixed corpus selects the wrong posts to probe.


- [phase 8] [design] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.


- [phase 3] [design] Jev (TypeSafe's System One model, on OpenRouter as `typesafe/jev-1.13`,
  served through `POST /api/v1/systemone`; it answers typed questions about a text, such
  as `noul`, a yes/no probability, in 70-500 ms for $0.042/Mtok input and free output)
  could answer "is this post news?" before the canonicalizer is called. 468
  of 1,836 posts with text (25.5%) return an empty array today, each at the price of a full
  Qwen call (~$0.00007). On the three test posts Jev's `noul` gave 0.91 for the news post,
  0.02 for the meme and 0.05 for the ad, at ~$0.000024 a call.


- [phase 5] [design] Jev fits the clustering arbiter of ADR-017 — "are these two items the same
  event?" is a single `noul` question with a calibrated probability. The arbiter currently
  names `deepseek/deepseek-v4-flash-0731` (see the entry above on its 10x output rate).


- [phase 3] [design] The model writes `industry` values into `domain`. In the raw answers of the
  `canon_v2` run, `domain` carries 298 claims on slugs that are not domain values: media
  146, gaming 79, finance 30, retail 12, defense 8, security 7, education 6, government 6,
  and four singles. Each becomes the fallback `other` plus a tag candidate, so they are
  part of the 551 `domain=other` items (35.2%), where the model itself said `other` 337
  times. `news_facets` holds one `industry` row in the whole run, and the top tag
  candidates are `media` (165 items, 8 channels), `gaming` (82) and `finance` (42) — all
  existing `industry` values. Measured 2026-10-03.


- [phase 3] [design] The `deepseek/deepseek-v4-flash-0731` price row matches no endpoint its stages
  are pinned to. `configs/models.yaml` holds 0.01 in / 1.28 out. Live on 2026-10-04 the
  model list's headline is 0.0152 / 1.28, which is Relace's endpoint, one without
  structured outputs. The arbiter, editor and profiler pin `[DeepInfra, OpenInference]`:
  DeepInfra is 0.06 / 0.18 and OpenInference is 0.0198 / 1.664. The other three rows
  (`qwen/qwen3.7-flash`, `anthropic/claude-sonnet-5`, `openai/gpt-5-nano`) match the live
  list. No stage that uses the row is built yet, so no logged cost is affected.


- [phase 3] [design] The price table is keyed by model id (ADR-065), and one model id is served at
  many prices. `deepseek/deepseek-v4.1-flash` has 31 endpoints from 0.003 to 0.45 in and
  0.18 to 3.12 out, and the model list's headline (0.30 / 1.20) is not the price of the
  pinned endpoint. A stage with two providers in `provider_order` at different prices has
  no single correct row. Observed 2026-10-04 while pricing the probe arms.


- [phase 3] [design] Alibaba's `qwen/qwen3.7-flash` endpoint lists `response_format` among its
  supported parameters and not `structured_outputs`. The canonicalizer stage sets
  `structured_outputs: true` and sends a `json_schema` response format with `strict`. The
  `qwen/qwen3.8-flash` endpoint lists both. Read from the OpenRouter endpoints API on
  2026-10-04; what the 3.7 endpoint does with `strict` was not tested.


- [phase 3] [design] Between `canon_v2` and `canon_v3`, 48 posts stopped producing items and 30
  started: empty answers rose from 403 to 421 and `domain=other` from 35.2% to 37.0%, while
  the item total moved from 1,566 to 1,575. Lost posts by channel: `provod` 11, `whackdoor`
  10, `exploitex` 7. `whackdoor/31577` (the Free Upscaler service) had one item in
  `canon_v2` and has an empty answer in `canon_v3`. Whether rule 9, the missing links or
  run-to-run variation moved them was not measured. Observed 2026-10-03.


- [phase 8] [design] Jev fits the query parser of ADR-025 — mapping a user query to one of ~10
  catalogue topics is a `choice` question, and its confidence is the threshold ADR-025
  serves a cached digest against.
