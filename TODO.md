# TODO

## Now

- [ ] **[phase 3]** `canon run` keeps a sliding window of calls, and an entity's display
  name ignores write order (ADR-076, amends ADR-066). Design:
  `docs/epics/canonicalizer.md`, "The window slides" under `canon run`, "Entities", and the
  last seven rows of "Testing". No real model call is made for this item.
  - `Canonicalize.run` in `pipeline/canon.py`: replace the loop over `_chunks` with the
    four-step loop of the design. At most `concurrency` open tasks, each paired with its
    post; a prompt is built when its call starts; `asyncio.wait` with `FIRST_COMPLETED`;
    calls that finish together are absorbed in the order they were started
  - `_absorb` becomes per post. Its logging, writing, committing and charging stay as they
    are, including which calls are charged — that is a separate `## Discovered` entry
  - at the ceiling: start no new call, log one line with the number of open calls, await
    them, discard every answer not yet absorbed (no `llm_calls` row, no `news`, no charge)
  - when the loop raises: cancel the open tasks in a `finally`, await them with exceptions
    swallowed, re-raise the original
  - remove `_chunks`, `_complete` and the `gather_completions` import from `canon.py`.
    `gather_completions` stays in `llm/base.py`. `pipeline/probe.py` is not touched
  - rewrite the `Canonicalize` class docstring: it defends groups and a fixed order
  - `_write_entities`: inside a post keep `min()` of the spellings per
    `(kind, name_normalized)`; replace `on_conflict_do_nothing` with an update that sets
    only `name` to `LEAST(entities.name, excluded.name)`, both sides `COLLATE "C"`. Fix the
    comment above it. No migration
  - tests: the seven rows the design adds to "Testing", driven by events and counters in
    the fake provider, no `sleep`; the one timeout guards the first test against a hang
  - `CHANGELOG.md`: one entry with the new test count
  - **Done when:** the seven tests pass; the existing "Replay is free and identical" and
    "Export determinism" tests pass unchanged; `uv run pytest`, `uv run mypy src/meshbowl`,
    `uv run ruff check .` and `uv run ruff format --check .` all pass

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

- [phase 3] A tag candidate keeps the first non-null `proposed_label_ru` and
  `justification_ru` it is given (`coalesce` in the upsert in `canon.py`). Under ADR-076
  posts are written in finish order, so which proposer's text is kept can differ between
  two cold runs. Neither field is in the export. Seen while checking the ADR-076 review,
  2026-10-03.

- [phase 3] `canon probe` still sends posts in groups of `concurrency` and waits for the
  slowest call of each group (`pipeline/probe.py`). ADR-076 changed `canon run` only. The
  probe's thinking arm has the widest latency spread of the three.

- [phase 3] The channel identity leaks into the prompt through the links.
  `build_user_prompt` passes `post.links`, and the first link is almost always
  `https://t.me/<channel>` — the channel's own self-link. The epic states the channel name
  is "deliberately **not** there: it invites the model to write channel branding into a
  sentence that is supposed to be neutral". Observed doing exactly the inferring that
  exclusion was meant to prevent: `cyberpolice_rus/5688` produced «Киберполиция России
  предупредила…» for a post whose text never names who warns. It also weakens the 15
  byte-identical cache hits recorded below, since two channels posting the same text only
  collide when neither self-link differs.

- [phase 3] A/B the canonicalizer model on the frozen corpus: `qwen/qwen3.7-flash`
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

- [phase 3] The arbiter, editor and channel profiler still name
  `deepseek/deepseek-v4-flash-0731`, whose real output rate is $1.28/Mtok — 10x Qwen3.7
  Flash — and which billed 4,503 output tokens a call as a reasoning model. ADR-069
  changed only the canonicalizer, because the other three stages are unbuilt and their
  prompts and volumes are nothing like it. Each will need the same measurement when it is
  built, and none of them should inherit that model by default.

- [phase 3] `--dry-run` now over-prices rather than under-prices, and the constant behind it
  is still a guess. `ESTIMATED_OUTPUT_TOKENS_PER_POST` is a flat 350; measured output over
  the 1,891 cached Qwen3.7 Flash answers is 220 mean, 241 median, 348 at p90, 732 at p99 and
  2,698 at the maximum. So the dry run prices the corpus about 1.6x high, which is the safe
  direction but makes the estimate useless for deciding anything. The distribution is also
  nothing like flat: the top 1% of calls carry 10x the median. The same constant will be
  wrong again in the other direction once the fragment is mandatory, which adds roughly 14%
  to output.

- [phase 9] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.

- [phase 3] `llm_call_failed` reports `attempts=MAX_ATTEMPTS` — the constant, not the
  number of attempts the call actually made — in `openrouter.py`'s `complete`. Since
  ADR-070 a truncated response is not retried, so a one-attempt failure and a
  three-attempt one are indistinguishable in the logs, and the corpus run's lines read
  `attempts=3 error='response hit the 4000-token cap'` for calls that were made once.
  It reads as a regression in the non-retry path and is not one: the test asserts the
  transport was hit exactly once. One line to fix, but it makes every retry statistic
  in the logs unreadable until it is.

- [phase 3] The corpus yielded 1,482 news items, not the ~3,000 the epic estimated —
  0.81 per post against ~1.6, and half the expected volume. The cause is not the cap:
  470 of 1,836 posts with text (26%) produced an empty `items` array, which is the model
  taking prompt rule 2 ("no news here — ad, stream announcement, poll, meme, opinion
  without an event — return an empty array"). Among posts that produced anything at all
  it is 1.08 items per post. Nobody has checked whether those 470 really are not news;
  if the model is over-applying rule 2, a quarter of the corpus is being discarded
  before clustering ever sees it, and no counter distinguishes "correctly empty" from
  "wrongly empty". Per-channel yield ranges from 0.53 (neuraldvig) to 1.63
  (cyberpolice_rus), so whatever it is, it is not uniform. Measured again from the export:
  1,325 of the 1,368 producing posts gave **exactly one** item, so the "model splits one
  event into several" worry the epic raised never happened — the whole gap is the empty
  posts. Empty posts are shorter (median 209 characters against 371) which fits "ad,
  announcement, meme", but 51 of them run past 600 characters and the per-channel empty
  share ranges from 2% (`black_triangle_tg`) to 50% (`neuraldvig`).

- [phase 3] Replay is free and byte-identical only after the corpus converges, which
  took one extra pass. ADR-037 stores only schema-valid responses, so a failed call is
  re-attempted on every run — and a cap failure turns out not to be deterministic: of
  the 16 posts that hit the 4,000-token cap in pass 1, 15 succeeded in pass 2 and added
  23 items. Pass 1 to pass 2: 0 lines changed, 23 added, $0.0015. Pass 2 to pass 3:
  byte-identical, $0.0000, 1 post still failing. So the phase 3 criterion "the second
  run reports zero cost with a byte-identical export" holds from the *third* run, and
  cannot hold from the second while any post fails. The retry is doing something useful
  — it recovered 15 posts — so the criterion is what is wrong, not the behaviour.

- [phase 3] A post whose call fails keeps the `news` rows an earlier run wrote, and
  nothing marks the corpus as mixed. `replace_news` only deletes inside the successful
  path, deliberately: "a transport failure is not evidence that the old answer was
  wrong". The consequence showed up here — after the first bounded run, one item on post
  43 was still output from the earlier *uncapped* run, so the export held 1,460 items
  from two configurations and a fresh run from empty would have produced 1,459. It was
  deleted by hand to make the measurement uniform. There is no flag, no counter and no
  query that would have surfaced it; it was found by comparing a row's `created_at`
  against the run's start. It matters more now: ADR-072's gates are queries over whatever is
  in the schema, so a silently mixed corpus selects the wrong posts to probe.

- [phase 3] 15 of 1,836 posts (0.8%) are byte-identical in text to another post in the
  corpus, measured for free: they came back as cache hits inside the cold run, because
  the channel name is deliberately excluded from the prompt, so the same text from two
  channels produces the same cache key. They still become separate items, since
  `content_sha256` carries the permalink. This is a direct measurement of the crudest
  hard-dedup signal ADR-015 lists, taken before any clustering code exists.

- [phase 8] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.

- [phase 3] The provider's prompt cache almost never engages. In `canon_v1.llm_calls`, 115
  of 1,884 non-replayed Qwen3.7 Flash calls report any `cached_tokens`, and 112,512 of
  2,712,472 input tokens were cached — 4%. The system part is byte-identical across a run
  and was designed to be cached ("Two parts, split so the provider can cache the first"),
  so the prefix is paid at the full rate on nearly every call. The cause is not known: the
  request body sends no explicit cache marker, and how Alibaba's endpoint decides to cache
  through OpenRouter has not been checked. Measured 2026-10-02.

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
  in `canon_v1` (the entry above). Nothing in the request body changed except the prompt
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

- [phase 8] Jev fits the query parser of ADR-025 — mapping a user query to one of ~10
  catalogue topics is a `choice` question, and its confidence is the threshold ADR-025
  serves a cached digest against.
