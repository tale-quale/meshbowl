# TODO

## Now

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

- [phase 3] The `system` prompt measures ~1,869 tokens, against the "roughly 1,200
  tokens" the canonicalizer epic states for the static prefix — 4,486 characters, of
  which the JSON schema is 1,787 and the instructions 1,439. Serializing the schema
  compactly instead of with `indent=2` already removed 2,828 characters (~1,178 tokens,
  39% of the prompt); what is left is the instructions plus 38 vocabulary values with
  their Russian labels, which is exactly what the design asks the prompt to carry.
  `canon run --dry-run` over the 19-post fixture prices the whole corpus at about $0.37
  uncached, against the epic's $0.28, so the one-dollar exit criterion still holds.

- [phase 3] A live call takes far longer than the epic assumed. Over 5 real calls to
  `deepseek/deepseek-v4-flash-0731`: latency 2.2s min, ~20.6s median, 44.3s max. The
  epic's "~12 minutes at 8 in flight" implies roughly 3s per call, so 1,836 posts is
  more like 1 to 2.5 hours. Chunked concurrency makes it worse than the arithmetic:
  `Canonicalize.run` waits for the slowest call in each chunk of 8 before starting the
  next, and with this spread the slowest call dominates. A streaming pool that keeps 8
  permanently in flight would not.

- [phase 3] Output length varies far more than `--dry-run` assumes. Over the same 5
  calls output tokens ran 134 to 2,619, against the flat 350 per post
  `ESTIMATED_OUTPUT_TOKENS_PER_POST` uses. Measured cost was ~$0.0003 per call, so the
  corpus lands near $0.55 rather than the $0.3663 the dry run predicts, and both are
  under the one-dollar exit criterion. Both providers in the pinned order were used
  (DeepInfra and OpenInference), so the ADR-033 pinning works with fallbacks off.

- [phase 3] `deepseek/deepseek-v4-flash-0731` bills reasoning tokens that never come
  back as content, and no estimate in the project accounts for them. Over 23 real calls
  the returned JSON is 5% to 18% of the billed output, median ~9%: one post of 1,265
  characters produced 13,442 output tokens and two news items totalling 197 characters.
  Measured over 16 posts of the frozen corpus: 1,922 input and 4,503 output tokens per
  call, $0.000935 per post, 161s mean latency. That projects to $1.72 and 10.3 hours at
  8 in flight, against ADR-040's $0.14, the epic's $0.28 and its ~12 minutes. Two things
  in the code leave it unbounded: `LLMRequest.max_output_tokens` is None for this stage,
  and nothing in the OpenRouter request body turns reasoning off or caps it. The model
  also returns pretty-printed JSON, which is a smaller waste on the same bill.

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
  and what decides it. Cost is the easy half and the only half measured so far.

- [phase 3] A/B `qwen/qwen3.7-flash` with thinking against without, which ADR-069 pinned
  off on one post's evidence. Measured on that post: off gave 1,030 output tokens in
  10.4s for $0.000187, on gave 5,244 in 49.0s for $0.000735 — 5.1x the tokens and 3.9x
  the money for content of the same size, 3,446 characters against 3,366. What is
  missing is the thing that actually decides it: whether thinking changes the facets, the
  entities or the sentence on a hard post, which one post cannot show. `reasoning: false`
  in `configs/models.yaml` is a one-line flip, so the experiment is cheap to run once
  somebody says what "better" means here.

- [phase 3] The arbiter, editor and channel profiler still name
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

- [phase 3] `news.fragment` is null for every item the canonicalizer has produced — 0 of
  75 on Qwen3.7 Flash, and null on the DeepSeek items inspected before it. The epic
  makes this field load-bearing: "the whole point of the field is to make a hallucinated
  sentence visible, and a hallucinated sentence with a hallucinated source quote hides
  better than one without". Both models take rule 4's "if there is no suitable quote,
  put null" every time instead. So the substring verification in `_verify_fragment` has
  never rejected anything in production, and the hallucination guard the design wanted
  is not in place. `fragment_mismatches` reads 0, which looks like success and is not.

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
  (cyberpolice_rus), so whatever it is, it is not uniform.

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
  against the run's start.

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

