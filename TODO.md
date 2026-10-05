# TODO

## Now

- [ ] **[phase 3]** A translated sentence starts the second try (ADR-110). Design:
  `docs/epics/canonicalizer.md`, section "The language check", parts "The check" and
  "The report".
  - `pipeline/canonicalizer.py`: where `parse_items` verifies the fragment, a sentence
    **fails** when it has no letter of `[А-Яа-яЁё]` and the post text has at least one.
    `CanonCounters` gains a counter for it beside `fragment_mismatches`. The item is not
    changed: the sentence is stored as the model wrote it
  - `Canonicalize` in `pipeline/canon.py`: the second call of ADR-094 starts when the first
    answer has at least one fragment mismatch **or** at least one failed sentence. The
    second answer is written only when its call is `ok`, it parses, it has at least one
    item, no fragment mismatch **and no failed sentence**; otherwise the first answer is
    written as today. Still one second call per post and never a third. The window, the
    logging, the charging and the two ceiling cases are not changed
  - `CanonReport`: the posts tried again stay the total. Two numbers join it: the posts
    tried again whose first answer had a failed sentence, and the failed sentences in what
    was written. A post with a bad quote and a failed sentence is one in the total and one
    among the language ones. The pass line of `canon run` reads
    `second try: 107 posts (3 for language), 104 accepted; 1 sentence still not Russian`
  - `--dry-run`, the file of `canon probe`, the prompt, the database schema and `news.lang`
    are not changed
  - tests with `FakeProvider`, the rows of the epic's "Testing" table from "A translated
    sentence starts one second call" to "The pass line": a failed sentence with a verified
    quote starts exactly one call of stage `canonicalizer_retry`, and its clean Russian
    answer is the one in `news`; a second answer in English leaves the first in `news` and
    the report counts one sentence still not Russian; a post with no Cyrillic letter starts
    none and counts nothing; a post with more Latin than Cyrillic letters is checked; one
    failed sentence among three items counts its post once; a clean second answer with two
    items replaces a first answer with one; a bad quote plus a failed sentence start one
    call and count one post in the total and one for language; a first answer with a bad
    quote stays when the second verifies and is in English; the pass line
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry with
  the test count.

- [ ] **[phase 3]** Rule 3 names Russian, and the corpus is canonicalized again into
  `canon_v5` (ADR-111, ADR-112). Only after the item above. Design:
  `docs/epics/canonicalizer.md`, section "The language check", parts "Rule 3 names Russian"
  and "The cold run".
  - `_INSTRUCTIONS` in `pipeline/canonicalizer.py`, rule 3 begins: `canonical_sentence: one
    sentence in the language of the post. Never translate: a Russian post gets a Russian
    sentence. Facts only: who did what, what changed.` The rest of the rule and every other
    rule stay as they are
  - test: the system part holds "Never translate: a Russian post gets a Russian sentence."
    and still contains no Cyrillic at all
  - **one cold run of the whole frozen corpus:**
    `corpus load 2026-09-14_2026-09-27 --schema canon_v5`, `facets seed --schema canon_v5`,
    `canon run --schema canon_v5 --max-usd 0.50`, then a second pass for failed calls. If
    `canon_v5.llm_calls` holds an `error` row of stage `canonicalizer_retry`, one more pass
    with `--refresh`
  - `embed run --schema canon_v5`, then the soundness measurement of ADR-104 with the query
    text kept in `CHANGELOG.md`
  - record in `CHANGELOG.md`, and as a "Measured" paragraph under "The cold run" in the
    epic, against `canon_v4` (1,593 items, 99.9% verified, 37.5% `domain=other`, 25
    sentences with no Cyrillic letter, 8 with Cyrillic and at least as many Latin letters,
    medians 0.83 and 0.22): items, verified share, `domain=other`, posts with an empty
    answer, posts tried again in total and for language, second answers accepted, cost and
    calls per stage from `canon_v5.llm_calls`, failures, sentences still not Russian, the
    sentences with Cyrillic and at least as many Latin letters (read each one), the two
    medians
  - **stop and report, do not tune,** if in `canon_v5` more than 12 posts were tried again
    for language, or more than 5 sentences are still not Russian, or the verified share is
    under 97%. Items, empty answers and `domain=other` have no bound; they are recorded
  - no line in `PLAN.md`
  **Done when:** the four checks of `CLAUDE.md` pass, the `canon_v5` numbers are in
  `CHANGELOG.md` and in the epic, and no stop rule fired.

- [ ] **[phase 3]** The live `kod_ru` items of `public` move to the new prompt (ADR-112).
  Only after the item above is closed with no stop rule fired. Design:
  `docs/epics/canonicalizer.md`, section "The language check", part "The live channel".
  - count the sentences with no Cyrillic letter in `public.news` before (3 on 2026-10-05)
  - `canon run --channel kod_ru --refresh`, then `embed run`, both in `public`. Never
    without `--channel kod_ru`: the other 13 channels of `public` are not canonicalized and
    stay so (ADR-099)
  - if the run reports a failed call, or `public.llm_calls` gets an `error` row of stage
    `canonicalizer_retry`, run the same `canon run` again; the cache makes every other post
    free
  - record in `CHANGELOG.md`: items before and after, posts tried again in total and for
    language, cost, and the count of sentences with no Cyrillic letter after
  **Done when:** the last `canon run` reports no failed call, every item of `public` has a
  vector, and the numbers are in `CHANGELOG.md`.

## Discovered

- [phase 0] `channels.backfilled_to_msg_id` is in the model and in migration `0001`, and
  nothing reads or writes it. Searched on 2026-10-05: `db/models.py:88` and
  `0001_initial.py:65` are its only two places.

- [phase 1] A sweep commits once, after its last channel: `cmd_sweep` holds one
  `session_scope` around the whole sweep. An exception in one channel rolls back the posts
  and the `fetch_log` rows of every channel of that sweep, while the requests stay counted
  in the Redis daily budget. Read from the code on 2026-10-05; not observed in a run.

- [phase 1] An HTTP status other than 200, 429 and 403 gives a page with no posts and no
  throttle signal (`_error_page` in `tme_web.py`; `ThrottleDetector._signal` names only 429
  and 403). `docs/epics/sweep-gap.md` names no ending for it: it says a page without posts
  is always `empty_page`. As built on 2026-10-05, pass 1 ends on it like a stop by the
  source, and pass 2 counts it as no progress, so three in a row on one gap abandon that
  gap. The channel's result stays `ok` and the sweep exits 0, as before the change. Read
  from the code; not observed in a run.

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
  and 1049 reaction counts in the fixtures alone. A post stored by the gap repair of
  ADR-106 is first seen days after it was published, so it has no early sample at all.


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
