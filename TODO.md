# TODO

## Now

- [ ] [phase 3] `llm_call_failed` logs the attempts actually made (ADR-080). In
  `OpenRouterProvider.complete` (`src/meshbowl/llm/openrouter.py`) the `llm_call_failed`
  line passes `attempts=MAX_ATTEMPTS`; pass the number of attempts the loop really made.
  Done when:
  - a call that fails on a non-retryable error (a truncated response, ADR-070) logs
    `attempts=1`, and a test asserts it;
  - a call that fails after every retry logs `attempts=3`, and a test asserts it;
  - the four checks in `CLAUDE.md` pass, and `CHANGELOG.md` has the entry.

- [ ] [phase 3] The dry-run output estimate is the measured mean (ADR-079). Measure the
  mean `output_tokens` of the non-replayed, successful canonicalizer calls in
  `canon_v3.llm_calls`, and set `ESTIMATED_OUTPUT_TOKENS_PER_POST` in
  `src/meshbowl/pipeline/canon.py` to it, rounded to the nearest 10. Done when:
  - the constant holds that value, and its comment names the schema, the number of calls
    and the date of the measurement in place of the old derivation from the epic;
  - the `--dry-run` paragraph of `docs/epics/canonicalizer.md` states the same figure
    and source;
  - any test that pins the old 350 is updated to the new value;
  - the four checks in `CLAUDE.md` pass, and `CHANGELOG.md` has the entry.
  If `canon_v3` is not in the database, stop and report; do not use another run.

## Discovered

- [phase 9] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.

- [phase 8] `cyberpolice_rus` is 40% forwards (4 of 10 posts on the sampled page).
  Under ADR-011 a forwarder can never be credited as origin, so as a source it may
  contribute almost nothing but coverage noise. Worth a look once role
  classification runs on real counters.

- [phase 9] Forward origins observed in the seed probe point at channels outside
  the corpus (e.g. `lapshamedia`). These are a free discovery list for growing
  toward the ~40 channels ADR-013 needs.

- [phase 5] Every sweep parses views and per-emoji reactions and then discards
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

- [phase 9] `llm_calls` has no run identifier, so "what did this run cost" can only be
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

- [phase 8] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.

- [phase 3] The `industry` axis is never used. Across the 1,482 items of the first corpus
  run, `news_facets` holds 0 rows on any of its 10 values, while `domain` has 2,117 rows,
  `event_type` 1,482 and `geo` 1,482. The axis is optional (0 to 2 values), and the
  prompt says so. Measured 2026-10-02 in `canon_v1`.

- [phase 3] Jev (TypeSafe's System One model, on OpenRouter as `typesafe/jev-1.13`, served
  through `POST /api/v1/systemone`) could assign the facets instead of the canonicalizer
  call. It answers typed questions about a text — `noul` (yes/no probability), `choice` (up
  to 255 options, a probability for each), `score` — in 70-500 ms, for $0.042/Mtok input
  and free output; measured cost $0.000024 for a ~580-token call. On three Russian corpus
  posts it gave `incident` 1.00 for the Discord outage, `other` 0.99 for a meme, and an
  unsure `other` 0.43 (confidence 0.33) for an ad. Its per-option probabilities are the
  shape ADR-019's per-value confidence needs. It writes no text, so it cannot produce
  `proposed_tags` (ADR-020), and moving facets out of the prompt reverses ADR-018's
  "facets are assigned by the LLM inside the canonicalizer call". Measured on 3 posts only.

- [phase 3] Jev could answer "is this post news?" before the canonicalizer is called. 468
  of 1,836 posts with text (25.5%) return an empty array today, each at the price of a full
  Qwen call (~$0.00007). On the three test posts Jev's `noul` gave 0.91 for the news post,
  0.02 for the meme and 0.05 for the ad, at ~$0.000024 a call.

- [phase 5] Jev fits the clustering arbiter of ADR-017 — "are these two items the same
  event?" is a single `noul` question with a calibrated probability. The arbiter currently
  names `deepseek/deepseek-v4-flash-0731` (see the entry above on its 10x output rate).

- [phase 3] `canon run` reports, and budgets, only the cost of calls whose answer was
  accepted. In `Canonicalize.run` a failed or rejected call hits `continue` before
  `self._budget.charge(result.cost_usd)` — `canon.py`, around line 618. In `canon_v2` the
  15 failed calls are logged in `llm_calls` at $0.0084, and the two passes reported $0.1308
  against $0.1393 in the table, 6% low. `--max-usd` counts the same way. Observed 2026-10-03.

- [phase 3] The model writes `industry` values into `domain`. In the raw answers of the
  `canon_v2` run, `domain` carries 298 claims on slugs that are not domain values: media
  146, gaming 79, finance 30, retail 12, defense 8, security 7, education 6, government 6,
  and four singles. Each becomes the fallback `other` plus a tag candidate, so they are
  part of the 551 `domain=other` items (35.2%), where the model itself said `other` 337
  times. `news_facets` holds one `industry` row in the whole run, and the top tag
  candidates are `media` (165 items, 8 channels), `gaming` (82) and `finance` (42) — all
  existing `industry` values. Measured 2026-10-03.

- [phase 3] The provider's prompt cache engages on the English prompt. In `canon_v2`,
  1,300,480 of 2,313,078 input tokens of the successful calls were cached, 56%, against 4%
  in `canon_v1`. Nothing in the request body changed except the prompt
  text; the cause is not known. Measured 2026-10-03.

- [phase 3] The `deepseek/deepseek-v4-flash-0731` price row matches no endpoint its stages
  are pinned to. `configs/models.yaml` holds 0.01 in / 1.28 out. Live on 2026-10-04 the
  model list's headline is 0.0152 / 1.28, which is Relace's endpoint, one without
  structured outputs. The arbiter, editor and profiler pin `[DeepInfra, OpenInference]`:
  DeepInfra is 0.06 / 0.18 and OpenInference is 0.0198 / 1.664. The other three rows
  (`qwen/qwen3.7-flash`, `anthropic/claude-sonnet-5`, `openai/gpt-5-nano`) match the live
  list. No stage that uses the row is built yet, so no logged cost is affected.

- [phase 3] The price table is keyed by model id (ADR-065), and one model id is served at
  many prices. `deepseek/deepseek-v4.1-flash` has 31 endpoints from 0.003 to 0.45 in and
  0.18 to 3.12 out, and the model list's headline (0.30 / 1.20) is not the price of the
  pinned endpoint. A stage with two providers in `provider_order` at different prices has
  no single correct row. Observed 2026-10-04 while pricing the probe arms.

- [phase 3] Alibaba's `qwen/qwen3.7-flash` endpoint lists `response_format` among its
  supported parameters and not `structured_outputs`. The canonicalizer stage sets
  `structured_outputs: true` and sends a `json_schema` response format with `strict`. The
  `qwen/qwen3.8-flash` endpoint lists both. Read from the OpenRouter endpoints API on
  2026-10-04; what the 3.7 endpoint does with `strict` was not tested.

- [phase 3] The top `CHANGELOG.md` entry (`canon probe`) and five `## Discovered` entries
  are dated 2026-10-04, and the system clock read 2026-10-03 18:51 after they were written.

- [phase 2] [design] `corpus load --schema` leaves `channel_aliases` empty. `load_snapshot` creates
  channels through `resolve_channel` only, and `seed-channels` has no `--schema`. The link
  filter of ADR-078 reads aliases from that table, and 4 `kod_ru` posts in the frozen corpus
  link to `http://t.me/d_code`. For `canon_v3` and `canon_fx_adr078`, `seed_channels` was
  called on the schema from a throwaway script before the load; with a plain load those 4
  prompts keep the link and get a different cache key. Observed 2026-10-03.

- [phase 3] Between `canon_v2` and `canon_v3`, 48 posts stopped producing items and 30
  started: empty answers rose from 403 to 421 and `domain=other` from 35.2% to 37.0%, while
  the item total moved from 1,566 to 1,575. Lost posts by channel: `provod` 11, `whackdoor`
  10, `exploitex` 7. `whackdoor/31577` (the Free Upscaler service) had one item in
  `canon_v2` and has an empty answer in `canon_v3`. Whether rule 9, the missing links or
  run-to-run variation moved them was not measured. Observed 2026-10-03.

- [phase 3] `canon run` prints the numbers of one pass only. Pass 2 of `canon_v3` printed
  "437 post(s) … 12 items … 91.7% verified", which describes the 13 retried posts; the
  schema-wide figures (1,575 items, 93.2%) came from SQL. The report's `posts` also counts
  the 421 posts with an empty answer again, as cache hits, on every later pass.

- [phase 8] Jev fits the query parser of ADR-025 — mapping a user query to one of ~10
  catalogue topics is a `choice` question, and its confidence is the threshold ADR-025
  serves a cached digest against.
