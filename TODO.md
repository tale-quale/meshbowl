# TODO

## Now

- [ ] **[phase 4]** Copy two library skills into the project (ADR-105). Copy each folder
  whole: `~/.claude/skills-archive/python-testing-patterns/` to
  `.claude/skills/python-testing-patterns/`, and
  `~/.claude/skills-archive/similarity-search-patterns/` to
  `.claude/skills/similarity-search-patterns/`. No line in `CLAUDE.md`: both descriptions
  say when to use them.
  **Done when:** both folders are in `.claude/skills/` with their `SKILL.md` and are
  committed; a new session in the project then lists them.

- [ ] **[phase 4]** Build `embed run` (ADR-100, ADR-101, ADR-102, ADR-103, ADR-104). Design:
  `docs/epics/embedder.md`; where this item and the design differ, the design wins.
  - `configs/models.yaml`, block `embedder:`: add `revision:
    97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`, `batch_size: 32`, `max_tokens: 512`; remove
    `normalize`
  - new `src/meshbowl/pipeline/embedder.py` with the names in the design's "Code" table.
    `sentence_transformers` and `torch` are imported only inside the function that loads
    the model; the loaded model is annotated `Any`
  - the label is `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d`, built from the config. `dim`
    other than `EMBEDDING_DIM` fails when `embed run` loads its config
  - scope: `embedding IS NULL` or `embedding_model IS DISTINCT FROM` the label; `--refresh`
    takes every item; `--channel` and `--limit` as in `canon run`; ids read once, in
    `news.id` order
  - nothing in scope: print `0 item(s): nothing to embed` and the totals line, exit 0, and
    do not load the model
  - otherwise print the `loading …` line, load, then embed in batches of `batch_size`:
    one `UPDATE` by id and one commit per batch; count the rows actually updated
  - a vector that is not 1,024 finite numbers of length 1 ± 0.001: write nothing of that
    batch, exit 1, name the batch's `news.id` values
  - the two report lines, the missing-extra line and the could-not-load line, worded as in
    the design; the clock of the first line starts after the model is loaded
  - `cli.py`: `cmd_embed_run` and the `embed run` parser, with `--schema`
  - `pyproject.toml`: register the marker `model` and deselect it by default
    (`addopts = ["-m", "not model"]`)
  - tests: every bullet of the design's "Testing" list with a fake embedder, and the one
    real-model test with the sentences A, B, C and D of the design
  - `README.md` and the design: say the command is built
  **Done when:** the four checks of `CLAUDE.md` pass after a plain `uv sync` **and** after
  `uv sync --extra embed`, both results are named in `CHANGELOG.md` with the test count,
  and no migration was added.

- [ ] **[phase 4]** Embed the frozen corpus and measure soundness (ADR-099, ADR-104). Only
  after the item above is closed. Needs `uv sync --extra embed`, about 4 GB on disk, and
  one download of about 1.2 GB.
  - `embed run --schema canon_v4 --limit 10`, then `embed run --schema canon_v4`
  - `uv run pytest -m model` passes
  - a second `embed run --schema canon_v4` prints `0 item(s): nothing to embed`
  - the soundness measurement of the design, section "Frozen corpus": the 10th percentile,
    median and 90th percentile of cosine similarity for the linked pairs and for all
    cross-channel pairs, and the ten closest cross-channel pairs with different sentences
  - record in `CHANGELOG.md`: the device, the duration and the rate from the report line,
    the two rows of percentiles with their pair counts, the ten pairs with both sentences,
    and the query text
  - **stop and report, do not tune,** if the median of the linked pairs is not above the
    median of all pairs, or if `pytest -m model` fails
  - if the full run took more than 10 minutes by its report line, add the duration and the
    rate to `## Discovered` as a fact; the item still closes
  **Done when:** the totals line reads 1593 items, 1593 with a vector, 0 on another model,
  the numbers are in `CHANGELOG.md`, and no stop rule fired.

- [ ] **[phase 4]** Run one live channel end to end in `public` (ADR-099). Only after the
  item above is closed. Steps and reasons: the design, section "Live channel".
  - `alembic upgrade head` (`public` is at `0002`; `0003` adds one nullable column), then
    `facets seed`
  - `sweep --channel kod_ru --pages 60 --backfill`
  - **stop and report** if the sweep reports 60 pages for `kod_ru`: it was cut by the
    budget, and a second sweep cannot close the gap. Do not sweep again
  - `canon run --channel kod_ru --dry-run`, then `canon run --channel kod_ru --max-usd 0.25`
  - `embed run --channel kod_ru`
  - record in `CHANGELOG.md`: pages, posts stored, the first and last post date, items,
    items with a vector, and the cost of the `canon run`
  - `PLAN.md`: mark phase 4 done, with the measured numbers in one or two lines
  **Done when:** the sweep used fewer than 60 pages, the stored `kod_ru` posts span at
  least seven days, the channel has items, none of its items is without a vector, and the
  numbers are in `CHANGELOG.md`.

## Discovered

- [phase 1] A sweep cut by its page budget leaves a gap that no later sweep closes.
  `collect_channel` stops paging when `next_before <= highest_stored_msg_id`
  (`collector.py:536`). After a cut sweep the newest posts are stored, so the next sweep
  stops on its first page, and the posts between the old highest id and the oldest one
  fetched are never requested. Read from the code on 2026-10-04 while designing the phase 4
  live run; not observed in a run.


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

- [phase 3] [design] A failed second call is never tried again by a plain `canon run`. The post
  is written with its first answer, so it has `news` rows and is out of scope; only
  `--refresh` reaches it. In the `sail_research` run of 2026-10-04, 17 second calls failed
  on a local DNS error (`getaddrinfo failed`) and their posts kept a null `fragment` until
  a `--refresh` pass. Such a failure is also not in `skipped` or `failures` of the report;
  it is only a `canon_second_call_failed` log line and an `llm_calls` error row.
