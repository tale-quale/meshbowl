# TODO

## Now

- [ ] **[phase 3]** Canonicalize the frozen corpus and record what it actually cost.
  - `corpus load 2026-09-14_2026-09-27 --schema canon_v1`, then
    `facets seed --schema canon_v1`, then `canon run --schema canon_v1`
  - re-run with `--refresh` and assert zero cost and a byte-identical export
  - record in `CHANGELOG.md` against the estimates of ~3,000 items, $0.15 with prompt
    caching to $0.28 without it, and ~12 minutes at 8 in flight: posts, calls, cache
    hits, items, items per post, the `domain=other` share, fragment mismatches, dropped
    entities, failures, cost and duration
  - the phase 3 exit criterion is one dollar. If the real cost exceeds it, stop and
    report the numbers rather than tuning the prompt to fit
  - append to `## Discovered` any measurement that contradicts a decision — in
    particular items per post above 2.5, which would mean the model is splitting one
    event into several, or a `domain=other` share far from the ~40% the 16-post sample
    suggested
  **Done when:** the whole corpus is canonicalized for under a dollar, the second run
  reports zero cost with a byte-identical export, and `CHANGELOG.md` holds the measured
  numbers beside the estimates.
  **Waiting on:** `OPENROUTER_API_KEY` is empty in `.env`, so no call can be made, and
  this is the first item that spends real money — about $0.37 by `canon run --dry-run`
  over the loaded corpus. Everything up to the call is verified: `corpus load` puts
  1,839 posts in, `facets seed` fills the vocabulary, and `--dry-run` counts 1,836
  callable posts and 3 with no text, which matches the epic exactly. Needs the key set
  and a go-ahead to spend.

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
