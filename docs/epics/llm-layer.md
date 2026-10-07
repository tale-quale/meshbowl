# The LLM layer

Phase 3. One way in and out of every language model this project calls.

Decisions and their reasoning live in `decision-log.md` (ADR-004, ADR-033, ADR-034,
ADR-037, ADR-065, ADR-067). This file is the design. The canonicalizer that is the
layer's first caller lives in `canonicalizer.md`.

---

## Why this exists

Five stages call a model: the canonicalizer, the dedup arbiter, the editor, the
renderer and the query parser. A small sixth joined with ADR-129: `group_namer`, which
names a group of keywords for `keywords build`. A seventh joined with ADR-135:
`group_judge`, which checks a proposed parent of groups in the same command. Each one needs the same four things — the right model
pinned to the right provider, a cached response so a re-run is free, a logged cost,
and a failure that does not take the run down with it.

Writing those four things once per stage is how a project ends up with five different
retry policies and no idea where the money went. So they are written once, here, and
the stages only describe what they want.

The layer is built in phase 3 because the canonicalizer needs it. It is built for all
five stages because retrofitting `llm_calls` after three stages exist means three
stages of missing cost history — the thing PLAN.md calls out as "not retrofitted".

---

## The shapes

Four dataclasses and a Protocol, mirroring how `sources/base.py` describes a source.

```python
@dataclass(frozen=True, slots=True)
class LLMRequest:
    stage: str                    # a key under `stages:` in configs/models.yaml
    system: str                   # the static part, cacheable at the provider
    user: str                     # the variable part
    schema: dict[str, Any]        # JSON schema for structured output
    max_output_tokens: int | None = None


@dataclass(frozen=True, slots=True)
class LLMUsage:
    input_tokens: int
    output_tokens: int
    cached_tokens: int


@dataclass(frozen=True, slots=True)
class LLMResult:
    stage: str                    # the llm_calls column of the same name
    content: str                  # the response body, as returned
    usage: LLMUsage
    model: str
    provider: str | None
    latency_ms: int
    from_cache: bool
    prompt_sha256: str
    cost_usd: Decimal
    status: str = "ok"
    error: str | None = None
```

`LLMResult` carries every column of `llm_calls` except `ref_table`, `ref_id` and
`created_at`, which only the caller knows — `stage` included, because the row has that
column and the provider is the last place that still knows which stage asked. That is the same split `FetchOutcome`
already uses: the adapter measures, the collector writes the row.

```python
@runtime_checkable
class LLMProvider(Protocol):
    name: str

    async def complete(self, request: LLMRequest) -> LLMResult: ...

    async def complete_many(
        self, requests: Sequence[LLMRequest]
    ) -> list[LLMResult]: ...
```

`complete_many` is what keeps the interface batch-capable under ADR-034. In v1 it is
bounded concurrency over `complete`, not a provider batch endpoint — the cheap tier's
batch pricing is worse than its synchronous pricing, and a 24h SLA cannot serve an
08:00 digest.

---

## Pinning

`OpenRouterProvider` reads `configs/models.yaml` and sends, for every call:

- the dated model id, never a floating alias
- `provider.order` from the stage's `provider_order`
- `provider.allow_fallbacks: false`
- `response_format` as a JSON schema where the stage sets `structured_outputs: true`
- the stage's `temperature`

A stage naming a model the config has no price for raises at load time. Silently
costing zero is worse than not starting.

### Prices move to their own block

`configs/models.yaml` declares `price_in` and `price_out` on three of its six stages
today. `dedup_arbiter`, `editor` and `channel_profiler` have none, and all three run
the same model as the canonicalizer. Copying the pair into four stanzas would put one
fact in four places.

So prices move to a `prices:` map keyed by model id, and the stage entries keep
routing only:

```yaml
prices:                                   # USD per million tokens
  deepseek/deepseek-v4-flash-0731: {in: 0.065, out: 0.18}
  anthropic/claude-sonnet-5:       {in: 2.0,   out: 10.0}
  openai/gpt-5-nano:               {in: 0.05,  out: 0.40}
```

Cost is always computed here, from tokens and this table — never read from whatever
number the provider returns. A provider that changes its reported field name would
otherwise turn the cost history into silent zeros.

---

## The cache

ADR-037 sets the key: `sha256(model_id + prompt + schema + params)`. In practice the
key is a sha256 over canonical JSON of the model id, the provider order, `system`,
`user`, the schema, the temperature, `max_output_tokens` and the stage's `reasoning`
flag (ADR-072) — every input that can change the answer, and nothing that cannot.

Files land at `eval/llm_cache/<key[:2]>/<key>.json`. The two-character shard keeps any
one directory under a few hundred entries at corpus scale. `eval/llm_cache/` is already
git-ignored, so a fresh clone starts cold and pays once.

### It is a decorator, not a feature of the provider

```python
provider = CachedProvider(OpenRouterProvider(settings, routing), routing=routing)
```

The decorator takes the routing too, because the key has to be computable *before* the
inner provider is asked, and the model id and temperature are only in the routing.

`CachedProvider` satisfies `LLMProvider` and wraps another one. Three things follow.
Every stage built later gets free replay without knowing a cache exists. The
canonicalizer stays a module about canonicalizing. And a test swaps the inner provider
for a fake with no cache involved, or keeps the cache and asserts the inner provider
was never called.

### What a hit reports

A cache hit returns the stored `content` and the stored token counts, with
`from_cache=True`, `cost_usd=0`, and `latency_ms` measured on the file read rather than
replayed from the original call.

Both questions stay answerable: what this run cost is the sum of `cost_usd`, and what
it would have cost cold is the tokens priced again. A hit that reported the original
latency would make the run look slow for no reason; a hit that reported no tokens would
lose the second question.

### Only a good answer is cached

A response is written to the cache after it has parsed as JSON and validated against
the request schema, with `jsonschema`. A request carrying no schema — the renderer,
which writes Russian prose — has nothing to check, and its body is stored as it came. A transport error, a 429, a 5xx and a schema-invalid body are never
cached. Otherwise the first bad afternoon would be frozen into every later replay.

---

## `llm_calls`

Every call writes one row. **Cache hits too**, with `from_cache=true` and zero cost.
Without those rows the cache-hit rate is invisible, and "the second run costs nothing"
becomes a claim nobody can check.

The provider does not write the row. It returns an `LLMResult` and the caller writes
it, adding `ref_table` and `ref_id` for the object the call was about — `posts` and the
post id, for the canonicalizer. This keeps a database session out of the provider, so
the provider is testable without Postgres, and it is the pattern `fetch_log` already
follows.

Rows are inserted in batches as a run proceeds, not held to the end. A run killed
halfway still accounts for what it spent.

---

## The dollar ceiling

`--max-usd` on any command that calls a model, defaulting to `budget.max_usd_per_run`
in `configs/models.yaml`.

The run keeps a running total from tokens and the price table. When the total crosses
the ceiling the run stops cleanly, exactly as `corpus capture` stops on a spent request
budget: what is written stays written, the report says where it stopped, and the exit
code is non-zero.

Cache hits cost zero, so a replay can never trip the ceiling however many calls it
serves.

The full corpus costs about $0.21 (see `canonicalizer.md`), so the ceiling is not there
to save money on a normal run. It is there for the abnormal one: a prompt edit that
makes the model verbose, a schema change that triggers retries on every post, a loop
that re-asks. Twenty cents is the expected bill and a few dollars is the accident worth
catching.

---

## Errors and retries

| Situation | Behaviour |
|---|---|
| Transport error, 5xx, 429 | Up to 2 retries with exponential backoff and jitter |
| Body is not JSON | Up to 2 retries — a different sample often parses |
| Body fails the schema | Up to 2 retries |
| Still failing after retries | One `llm_calls` row with `status='error'` and the message; the caller decides |
| Any failure | Nothing is written to the cache |
| Ceiling reached | Run stops cleanly, non-zero exit, report says where |
| Cache file corrupt or unreadable | Treated as a miss, logged at warning, overwritten by the fresh answer |

A failed call never raises out of the layer. The canonicalizer skips that post and
keeps going, because 1,800 posts should not be lost to one of them.

---

## Testing

No test in this repository calls a real model.

| What | How |
|---|---|
| The cache serves a repeat | Fake inner provider counting calls; the second `complete` leaves the count at 1 |
| A changed prompt misses | Same request with one character changed hits the inner provider again |
| The key covers what it should | Changing temperature, schema or model changes the key; changing nothing does not |
| Errors are not cached | Inner provider fails, then succeeds; assert the failure left no file |
| Pinning reaches the wire | Assert the request body carries `provider.order` and `allow_fallbacks: false` |
| Cost arithmetic | Known token counts against the price table, compared to a hand-computed figure |
| A hit still logs | One `llm_calls` row per call, `from_cache` true on the second |
| The ceiling stops a run | Fake provider returning expensive usage; assert the run stops and the exit is non-zero |
| Schema validation | A response missing a required field is retried, then recorded as an error |

The fake provider lives in `tests/conftest.py` beside the fake clock, because every
later stage will want it.

---

## Out of scope

No batch endpoints (ADR-034). No streaming — nothing here shows text to a person as it
arrives. No local model, though the interface exists so one can be compared later
(ADR-033). No cache eviction: the corpus is 1,839 posts and a stale entry costs a few
kilobytes of disk that is already git-ignored.
