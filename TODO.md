# TODO

## Now

- [ ] **[phase 3]** A post with an unverified quote gets a second try on DeepSeek V4.1
  Flash (ADR-094, ADR-095). Design: `docs/epics/canonicalizer.md`, section "The second try".
  - `configs/models.yaml`: a new stage `canonicalizer_retry` with the settings of
    `probe_deepseek41` (`deepseek/deepseek-v4.1-flash`, `provider_order: [DeepInfra]`, no
    fallbacks, structured outputs, temperature 0, reasoning off, 4,000 tokens, 120 s) and a
    comment naming ADR-094. The probe arms stay. The stage name is a constant beside
    `STAGE` in `pipeline/canonicalizer.py`
  - `Canonicalize` in `pipeline/canon.py`: when a first call is `ok`, its answer parses and
    `parse_items` counts at least one fragment mismatch, start one second call — the same
    `build_prompt` request with the stage replaced — in the same sliding window, so it
    takes a slot and `--concurrency` still bounds the calls in flight. The post is not
    written until that call is absorbed
  - the second answer is written in place of the first only when its call is `ok`, it
    parses, it has at least one item and no fragment mismatch. Otherwise the first answer
    is written exactly as today. One `replace_news` per post, never two; never a third call
  - both calls are logged to `llm_calls` (`ref_table='posts'`, the post's id, their own
    stage) and charged, a rejected or failed second call included (ADR-087). `called` and
    `cache_hits` count both calls
  - the ceiling: a first call whose charge crosses it starts no second call and its first
    answer is written; a post whose second call is open when the ceiling is hit gets its
    first answer written, and that second answer is dropped unlogged and uncharged (ADR-076)
  - `CanonReport` gains the posts tried again and the second answers accepted; the pass line
    of `canon run` prints them, e.g. `second try: 107 posts, 104 accepted`. Items,
    `domain=other` and the counters come from the answer that was written
  - `--dry-run`, `canon probe`, the prompt and the database schema are not changed
  - tests with `FakeProvider`: a mismatch starts exactly one second call with stage
    `canonicalizer_retry`; a fully verified second answer is the one in `news`; a second
    answer that is empty, has a mismatch, is rejected or whose call failed leaves the first
    answer in `news`; a post with no mismatch, an empty first answer and a failed first
    call start no second call; both calls have an `llm_calls` row and both are charged; the
    open calls never exceed `concurrency` with second calls in flight; the two ceiling cases
    above; a second run from the cache writes the same export bytes
  - docs: drop "designed, not built yet" from the heading of "The second try" and from the
    line in `PLAN.md`; the "Errors and edge cases" row loses "Once ADR-094 is built"
  - **one run of the whole frozen corpus** into a fresh scratch schema `canon_v4`,
    `--max-usd 0.50`, then a second pass for failed calls. First calls are expected from the
    cache. Record in `CHANGELOG.md` against `canon_v3` (1,575 items, 93.2% verified, 37.0%
    `domain=other`, $0.1347): items, verified share, `domain=other`, posts tried again,
    second answers accepted, cost and calls per stage from `canon_v4.llm_calls`, failures,
    and the item count of the accepted posts before and after
  - **stop and report, do not tune,** if `canon_v4` has a verified share under 97%, or the
    `canonicalizer_retry` calls cost more than $0.07
  **Done when:** the four checks of `CLAUDE.md` pass, the `canon_v4` numbers are in
  `CHANGELOG.md` with the test count, and neither stop rule fired.

- [ ] **[phase 3]** Measure cheaper endpoints for the second try (ADR-096). Only after the
  item above is closed. A measurement: no code change, and no config change is committed.
  - read the live OpenRouter endpoint list of `deepseek/deepseek-v4.1-flash`. Price one
    typical second call, 1,430 input and 320 output tokens, at each endpoint that supports
    structured outputs; DeepInfra is the baseline (0.14 in / 0.42 out on 2026-10-04). Take
    up to three endpoints cheaper than DeepInfra, cheapest first. If none is cheaper,
    record the list in `CHANGELOG.md` and close the item
  - for each one: set `provider_order` of `canonicalizer_retry` to that provider alone in
    the working copy, `corpus load` the frozen corpus into a fresh scratch schema named
    after the provider, and `canon run` it with `--max-usd 0.20`. The provider order is in
    the cache key, so first calls replay from the cache and second calls are new
  - record one table in `CHANGELOG.md`, DeepInfra's `canon_v4` row first: provider, its
    quantization as listed, live price in and out, posts tried again, second answers
    accepted, verified share of the schema, failed second calls, median latency of the
    second calls, and the cost of the second calls. The price table is keyed by model id
    (ADR-065) and holds DeepInfra's row, so compute each cost from the tokens in
    `llm_calls` and that endpoint's live price, and say so beside the table
  - restore `provider_order: [DeepInfra]`; `git status` shows `configs/models.yaml` unchanged
  **Done when:** the table is in `CHANGELOG.md`. Then stop: the choice of provider is the
  owner's, and this item stays unticked until they answer.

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
