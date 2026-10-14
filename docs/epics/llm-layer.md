# The LLM layer

Phase 3. One way in and out of every language model this project calls.

Decisions and their reasoning live in `decision-log.md` (ADR-004, ADR-033, ADR-034,
ADR-037, ADR-065, ADR-067, ADR-146, ADR-147, ADR-149, ADR-150). This file is the design. The canonicalizer that is the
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
    cost_usd: Decimal             # from the tokens and the price table
    status: str = "ok"
    error: str | None = None
    billed_usd: Decimal | None = None   # what OpenRouter billed; a check (ADR-146)
    paid_attempts: int = 1              # the attempts in the sums (ADR-150)
    answered_model: str | None = None   # the `model` field of the answer (ADR-177)
```

`usage`, `cost_usd` and `billed_usd` are sums over the attempts of the call whose answer
reported tokens, and `paid_attempts` is how many those are. See "A retried call counts
every attempt".

`model` is the model of the stage: the key of the price table and the `llm_calls` column.
`answered_model` is the `model` field of the answer, or nothing (ADR-177). The two differ
for a router, which picks a model for each request. The provider fills it as it fills
`provider`: an attempt that names no model does not erase the name an earlier one gave.
The cache file keeps it, and a file from before it is still a hit and gives nothing. It is
no column of `llm_calls`: only `cluster study` reads it, for Jev. Built 2026-10-11.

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

## A second kind of call: decision models

Designed 2026-10-12, built 2026-10-14 (ADR-183). The path is `/api/v1/systemone`, which
answered the first two calls. A decision model writes no text: it gets a text
and a yes/no question, and returns the probability of "yes". Jev 1.13 and
Microsoft-Decision-1 are such models.

A stage with `api: decisions` in `configs/models.yaml` is called on another path, with
another body. The probability comes back as the `content` of an `LLMResult`,
`{"noul": 0.93}`, so the cache, `llm_calls`, the dollar ceiling and the billed-cost check
work with no change. `LLMRequest` gets one field, `repeat`, for a second answer of the
same request.

The design is in `arbiter-candidates.md`: "Calling a decision model" for the stage, the
body, the answer and the cache key, and "Where a decision model fits in this project" for
the stages it could serve (ADR-184).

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

A row may also hold `cached`, the price of input the provider served from its own prompt
cache (ADR-147). The cost OpenRouter billed is stored beside the table cost and compared
with it (ADR-146). It is a check, never the source. See "The billed cost and the cached
price".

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
`from_cache=True`, `cost_usd=0`, `billed_usd=0`, and `latency_ms` measured on the file
read rather than replayed from the original call. The file does not hold the bill of the
first call (ADR-146).

Both questions stay answerable: what this run cost is the sum of `cost_usd`, and what
it would have cost cold is the tokens priced again, by the rule of ADR-147. A hit that reported the original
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

A row holds two costs (ADR-146). `cost_usd` is the table cost. `billed_usd` is what
OpenRouter billed for the same answers. It is null when an answer carried no bill, and on
every row from before migration `0010`. A hit holds 0 in both.

One call makes up to three attempts and still writes one row (ADR-150). The tokens and
the two costs of the row are sums over the attempts whose answer reported tokens.
`paid_attempts` is how many those are: 1 for one answer, 0 for a hit and for a call that
got no answer, and null on every row from before migration `0011`. The status and the
error are those of the last attempt. The provider is that of the last attempt that named
one, and null only when no attempt did (ADR-154).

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

## The billed cost and the cached price

ADR-146 and ADR-147.

### Why

The price table has one row per model. OpenRouter serves one model through many
providers, each at its own price. A row can be wrong in three ways, and each was silent:

- a stage lists two providers at two prices, as the three unbuilt stages do (ADR-115);
- one provider serves the model at several prices, as `google-ai-studio` does for
  `google/gemini-3.8-flash`;
- a price changes after the row was written, as in ADR-069.

A fourth cause was found on 2026-10-07. A provider remembers the start of a prompt it saw
a moment ago, and bills that part at its "cache read" price. This is the provider's own
prompt cache, not `eval/llm_cache/`. The table had one input price, so the table cost was
too high for most calls. See "Measured" below.

Two changes answer this. The table cost follows the rule of the bill (ADR-147). The cost
OpenRouter billed is stored beside it, and a run compares the two (ADR-146). The table
stays the one source of `cost_usd`, of the dollar ceiling and of `--dry-run`, as ADR-065
says. The bill is a check, never the source.

### The price row

A row may hold a third number, `cached`: the price of input the provider served from its
prompt cache, in USD per million tokens.

```yaml
prices:                                    # USD per million tokens
  qwen/qwen3.7-flash:              {in: 0.03,  out: 0.13, cached: 0.006}
```

```
cached = min(usage.cached_tokens, usage.input_tokens)
cost   = ((input_tokens - cached) * in + cached * cached_price + output_tokens * out) / 1,000,000
```

`cached` is optional. A row without it prices cached input at `in`, as before. A `cached`
that is not a number, or is below zero, fails at load time.

The values are read from the live OpenRouter endpoint list, from the row of the provider
the stage pins. Read on 2026-10-07, and read again at the build on the same day: every
value was the same, and the `in` and `out` of every row with a `cached` were the live
ones.

| Model | Provider | `cached` |
|---|---|---|
| `qwen/qwen3.7-flash` | Alibaba | 0.006 |
| `deepseek/deepseek-v4.1-flash` | DeepInfra | 0.0042 |
| `google/gemini-3.8-flash` | Google AI Studio, the 0.75 / 3.75 row | 0.075 |
| `anthropic/claude-sonnet-5` | Anthropic | 0.2 |
| `openai/gpt-5-nano` | OpenAI, the 0.05 / 0.40 row | 0.005 |
| `qwen/qwen3.8-flash` | Alibaba | 0.016 |
| `deepseek/deepseek-v4-flash-0731` | DeepInfra and OpenInference | none: two prices (ADR-115) |

The table holds no "cache write" price. No measured call was charged one.

The live list holds three kinds of price the table has no place for, read on 2026-10-07.
None of them is added (ADR-152). The check of ADR-146 names a pair the first time one of
them moves a bill.

- **A cache write price**, a fee for the call that makes a provider store the start of a
  prompt. Alibaba lists 0.038 for `qwen/qwen3.7-flash`, above its `in` of 0.03, and 0.2
  for `qwen/qwen3.8-flash`. Anthropic lists 2.5, and the middle row of Google AI Studio
  0.041667. The 15 calls of "Measured" were billed the table price to the last digit,
  first calls at Alibaba included.
- **A price by prompt size.** Alibaba bills `qwen/qwen3.7-flash` at 0.1 / 0.4 with cache
  read 0.02 from 32,000 prompt tokens, and at 0.2 / 0.8 with cache read 0.04 from 256,000.
  That is 3.3 and 6.7 times the row. No other model of the table has such prices at its
  pinned provider. The largest prompt of the paid calls stored is 3,036 tokens: 2,587 for
  `canonicalizer`, 3,036 for `canonicalizer_retry`, 163 for `group_namer` and 432 for
  `group_judge`. More channels give more calls of the same size, so only a stage that
  puts many items into one prompt can reach the limit. The row is valid below 32,000
  prompt tokens, and a comment on it in `configs/models.yaml` says so. The three values
  of each limit were read again when the comment was written, on the same day, and were
  the same.
- **A field `discount`**: 0.3 on the DeepInfra row of `deepseek/deepseek-v4.1-flash` and
  0.5 on the rows of Google AI Studio. Calls to both were billed the listed price to the
  last digit, so the field does not change the bill of this project.

### The billed cost

Every answer of OpenRouter carries `usage.cost`, in US dollars, with no extra request
field. `OpenRouterProvider` reads it beside the token counts.

- `LLMResult` gains `billed_usd: Decimal | None = None`.
- The value is `Decimal(str(cost))` when `cost` is a number that is not below zero and not
  a boolean. Anything else gives `None`. It is never guessed.
- It is the sum of the bills of the same attempts the token counts are summed over, so
  the two costs of a row describe the same answers (ADR-150). It is null when one of
  those attempts carried no bill.
- A hit in `eval/llm_cache/` reports `billed_usd = 0`, like its `cost_usd`.
- `llm_calls` gains the column `billed_usd`, `Numeric(12, 8)`, nullable, by migration
  `0010`. `record_calls` writes it. A row from before the migration holds null.
- The cache file does not hold the bill, and `CACHE_VERSION` stays. A replay is still
  free and byte-identical.

### The check

`BilledCheck` lives in `llm/base.py`, beside `CallCounts`. A run feeds it every result it
charges to the dollar ceiling. It ignores cache hits.

- A **pair** is a model and the provider that answered.
- For each pair it sums `cost_usd` and `billed_usd` over the results that carry a bill.
- A pair **differs** when the billed sum is more than 5% away from the table sum, in
  either direction, or when the table sum is zero and the billed sum is not. The 5% is the
  constant `BILLED_TOLERANCE`.
- A result with tokens and no bill is counted as **unbilled**.

`canon run`, `keywords build` and `canon probe` print, after their cost line:

```
billed $0.1312
price row differs: deepseek/deepseek-v4.1-flash at DeepInfra, table $0.0358, billed $0.0471 (+31.6%)
3 paid call(s) carried no billed cost
```

The first line is always printed: the sum of `billed_usd` of the run. The second is
printed once per pair that differs, in the order of model and provider. The third is
printed when the count is above zero. No line changes the exit code.

### What does not change

- The dollar ceiling counts `cost_usd`, from the table. It is now close to the real spend
  where it was 20% to 80% above it.
- `--dry-run` prices from character counts with no cached input. It cannot know what a
  provider will remember, so its estimate is an upper bound.
- `cold_cost` prices the stored tokens again, by the new rule.
- Rows written before this change keep their `cost_usd`. A sum over old and new rows mixes
  two rules. The figures already in `PLAN.md` and `CHANGELOG.md` stay as written.
- The committed probe file is not rewritten.
- One row per model stays. A stage with two providers at two prices still has no single
  right row; the check names the pair that differs.

### Scratch schemas

Alembic migrates `public` only. `canon_v6` gets the column by one hand statement, as it
got the tables of `0009`:

```sql
ALTER TABLE canon_v6.llm_calls ADD COLUMN billed_usd NUMERIC(12, 8);
```

No other scratch schema is changed. A command against one of them is refused at its
start, with one line that names what the schema lacks (ADR-148). It does not get as far
as its first `llm_calls` row.

### Errors and edge cases

| Situation | Behaviour |
|---|---|
| The answer has no `usage.cost`, or it is not a number | `billed_usd` is null; the run counts the call as unbilled |
| A failed call with no answer | No tokens and no bill; not in the check |
| A failed call that was answered, such as one at the token cap | Its tokens and its bill are stored and compared like any other |
| `cached_tokens` above `input_tokens` | Cached input is capped at the input tokens |
| Two providers answered for one model | Two pairs, each compared with the same row |
| A run with cache hits only | `billed $0.0000`, and no other line |
| A pair with a bill and a table sum of zero | Its line gives the two sums and no percent |

### Testing of this change

No test calls a real model.

| What | How |
|---|---|
| The cached price | The six measured calls below as fixtures: each table cost equals its bill |
| A row without `cached` | Cached input is priced at `in` |
| A bad `cached` | Loading the file raises, and names the model |
| Cached above input | The cost equals the cost with all input cached |
| The bill reaches the result | A response with `usage.cost` gives that `Decimal`; no field, a string, a boolean and a negative number give `None` |
| The bill of a retried call | A failed attempt and then a good one: the result holds the sum of both bills (ADR-150, "A retried answer is summed") |
| A hit bills nothing | The second `complete` returns `billed_usd == 0` |
| The row | `record_calls` writes `billed_usd`, and null stays null |
| The check is quiet | Equal sums, and sums 5% apart, give no pair |
| The check is loud | A pair above 5%, in each direction, is named with both sums; a zero table sum with a bill is named |
| Hits are ignored | A hit adds to no pair |
| Unbilled calls | A result with tokens and no bill is counted; one with no tokens is not |
| The three reports | Each command prints the `billed` line, the line of a pair that differs, and the unbilled line |

### Measured

2026-10-07, with the project's key, about $0.0015 in total.

Two small calls, one per stage model, with nothing cached:

| Model, provider | In | Out | Billed | Table |
|---|---|---|---|---|
| `qwen/qwen3.7-flash`, Alibaba | 22 | 1 | 0.00000079 | 0.00000079 |
| `google/gemini-3.8-flash`, Google AI Studio | 11 | 110 | 0.00042075 | 0.00042075 |

The Gemini call paid 0.75 in and 3.75 out: the middle row of the three, the one in the
table.

One prompt of about 2,560 tokens, sent three times to each provider:

| Model, provider | Call | In | Cached | Out | Billed | Table before ADR-147 |
|---|---|---|---|---|---|---|
| `qwen/qwen3.7-flash`, Alibaba | 1 | 2,575 | 0 | 1 | 0.00007738 | 0.00007738 |
| | 2 | 2,575 | 2,560 | 1 | 0.00001594 | 0.00007738 |
| | 3 | 2,575 | 2,560 | 1 | 0.00001594 | 0.00007738 |
| `deepseek/deepseek-v4.1-flash`, DeepInfra | 1 | 2,553 | 0 | 2 | 0.00035826 | 0.00035826 |
| | 2 | 2,553 | 2,432 | 2 | 0.0000279944 | 0.00035826 |
| | 3 | 2,553 | 2,432 | 2 | 0.0000279944 | 0.00035826 |

The rule of "The price row" gives every billed figure above to the last digit. No call
reported cache-write tokens.

The paid calls stored in the 17 schemas that hold `llm_calls`, by the table before ADR-147:

| Model, provider | Paid calls | Input tokens | Cached | Table cost |
|---|---|---|---|---|
| `qwen/qwen3.7-flash`, Alibaba | 9,720 | 12,794,195 | 5,627,648 (44%) | $0.7342 |
| `deepseek/deepseek-v4.1-flash`, DeepInfra | 378 | 530,408 | 404,352 (76%) | $0.1241 |
| `deepseek/deepseek-v4.1-flash`, Sail Research, InferenceNet, Decart | 326 | 607,046 | 471,808 | $0.1746 |
| `google/gemini-3.8-flash`, Google AI Studio | 50 | 15,434 | 0 | $0.1061 |
| `deepseek/deepseek-v4-flash-0731`, OpenInference and DeepInfra | 16 | 30,757 | 23,378 | $0.0150 |

By the new rule the first row is about $0.60 and the second about $0.07. The bill of
these calls was not stored, so these two figures are computed, not read.

The proof after the build, 2026-10-07, with the project's key, $0.0070 in total. A
throwaway script called `OpenRouterProvider.complete` with no cache around it. For each of
three stages it sent one request three times in a row: a system text of about 2,500
tokens that starts with a fresh random word, a user text that asks for one word, an empty
schema and `max_output_tokens=300`. The nine results went into one `BilledCheck`:

| Stage | Model, provider | Call | In | Cached | Out | `cost_usd` | `billed_usd` |
|---|---|---|---|---|---|---|---|
| `group_namer` | `qwen/qwen3.7-flash`, Alibaba | 1 | 2,699 | 0 | 1 | 0.0000811 | 0.0000811 |
| | | 2 | 2,699 | 2,560 | 1 | 0.00001966 | 0.00001966 |
| | | 3 | 2,699 | 2,560 | 1 | 0.00001966 | 0.00001966 |
| `canonicalizer_retry` | `deepseek/deepseek-v4.1-flash`, DeepInfra | 1 | 2,414 | 0 | 2 | 0.0003388 | 0.0003388 |
| | | 2 | 2,414 | 2,304 | 2 | 0.0000259168 | 0.0000259168 |
| | | 3 | 2,414 | 2,304 | 2 | 0.0000259168 | 0.0000259168 |
| `group_judge` | `google/gemini-3.8-flash`, Google AI Studio | 1 | 2,685 | 0 | 34 | 0.00214125 | 0.00214125 |
| | | 2 | 2,685 | 0 | 54 | 0.00221625 | 0.00221625 |
| | | 3 | 2,685 | 0 | 34 | 0.00214125 | 0.00214125 |

Each of the nine table costs equals its bill to the last digit, and every call carried a
bill. No pair differs, so the check printed one line: `billed $0.0070`. The sums of the
three pairs are 0.00012042, 0.0003906336 and 0.00649875. `group_judge` reported no cached
tokens on any call, and its three calls paid the middle row of Google AI Studio.

### Risks of this change

1. **A price rule the table does not know.** A provider can add a write fee or a tier.
   The check then names its pair on every run, until the row is corrected.
2. **Old scratch schemas.** A command against one is refused at its start, not at its
   first `llm_calls` row (ADR-148). Only `canon_v6` is given the column.
3. **Old and new sums do not compare.** For the same work, a cost from before this change
   is 20% to 80% above one from after it.

---

## A retried call counts every attempt

ADR-150, which amends ADR-065 and one assumption of ADR-146.

### Why

One call makes up to three attempts, and an attempt is one request to OpenRouter. An
answer that is not JSON, that fails the schema or that has no message content is tried
again. OpenRouter bills each of those answers. `OpenRouterProvider.complete` kept the
tokens and the bill of the last attempt only, so the earlier ones reached neither
`llm_calls`, nor `cost_usd`, nor the dollar ceiling.

The ceiling exists for the abnormal run, and "The dollar ceiling" names a schema change
that triggers retries on every post. In that run every call pays three times and the
ceiling saw one third of it.

### The rule

A **counted attempt** is one whose answer reported tokens: input or output above zero.
An attempt that ended in an HTTP error status, a transport error, a deadline or an
envelope that is not JSON reported none, and adds nothing.

The result of a call holds the sum over its counted attempts:

- `usage`: input, output and cached tokens, each summed.
- `cost_usd`: the table price of the summed tokens. The price is linear in tokens, so
  this is the sum of the prices of the attempts.
- `billed_usd`: the sum of the bills. It is null when a counted attempt carried no bill,
  and when there is no counted attempt. The bill is never partly guessed.
- `paid_attempts`: the number of counted attempts.

`content`, `status` and `error` stay those of the last attempt. `provider` is that of the
last attempt that named one (ADR-154, "The provider of a retried call").
`latency_ms` is the whole call, as before.

The two costs of a row still describe the same answers, which is what ADR-146 assumed of
one answer.

### The shapes

- `LLMResult` gains `paid_attempts: int = 1`. A result built without it describes one
  answer.
- `llm_calls` gains the column `paid_attempts`, `Integer`, nullable, by migration `0011`.
  `record_calls` writes it. A row from before the migration holds null: how many attempts
  it had is not known.
- A hit in `eval/llm_cache/` reports `paid_attempts = 0`: it made no request.
- The name is not `attempts`. The log line `llm_call_failed` already uses that word for
  every attempt made, an HTTP 429 included (ADR-080).

### What does not change

- One call writes one `llm_calls` row (ADR-065).
- `canon run`, `keywords build` and `canon probe`. Each charges the ceiling with
  `cost_usd` of the result and feeds the result to its `BilledCheck`, so the ceiling, the
  cost line and the billed check get the sum with no change there. No line is added to a
  report.
- `BilledCheck`. A result with tokens and a null bill is counted as unbilled, as before.
- The cache file and `CACHE_VERSION`. The file stores the tokens of the result, so the
  file of a retried call stores the sum, and a later hit reports that sum with
  `paid_attempts = 0`. `cold_cost` then gives what the call cost cold.
- A response truncated at the cap is still not retried (ADR-070).
- The log lines `llm_retry` and `llm_call_failed`.
- No stored row is rewritten.

### Scratch schemas

Alembic migrates `public` only. `canon_v6` gets the column by one hand statement, as
after `0010`:

```sql
ALTER TABLE canon_v6.llm_calls ADD COLUMN paid_attempts INTEGER;
```

No other scratch schema is changed. The other 15 lack `billed_usd` already, so a command
against one of them is refused at its start (ADR-148).

### Errors and edge cases

| Situation | Behaviour |
|---|---|
| One good answer | Stored as before, with `paid_attempts = 1` |
| A bad answer, then a good one | Tokens, table cost and bill of both; `paid_attempts = 2`; status `ok` |
| Three bad answers | The sum of the three; `paid_attempts = 3`; status `error` with the last message |
| An HTTP 429 or 5xx, then a good answer | Tokens and bill of the one answer; `paid_attempts = 1` |
| No attempt was answered | No tokens, a null bill, `paid_attempts = 0` |
| A bad answer, then one truncated at the cap | The sum of both; `paid_attempts = 2`; the cap error |
| A counted attempt with no bill | `billed_usd` is null, and the run counts the call as unbilled |
| Two attempts answered by two providers | The row names the provider of the last one, and its pair takes both sums |

### Testing of this change

No test calls a real model.

| What | How |
|---|---|
| A retried answer is summed | An answer that is not JSON and then a good one, each with tokens and a bill: the result holds both sums, `cost_usd` is the price of the summed tokens, `paid_attempts` is 2 and the content is the good one |
| A call that fails is summed | Three answers that fail the schema: the sum of the three, `paid_attempts` 3, status `error` |
| An error status adds nothing | A 5xx and then a good answer: the tokens and the bill of one answer, `paid_attempts` 1 |
| No answer at all | Three transport errors: zero tokens, a null bill, `paid_attempts` 0 |
| A missing bill is not guessed | Two counted attempts, one without `usage.cost`: `billed_usd` is null |
| One attempt is unchanged | A good answer, and one truncated at the cap: `paid_attempts` 1, tokens and bill as before |
| A hit made no request | The second `complete` returns `paid_attempts == 0` |
| The row | `record_calls` writes `paid_attempts` |
| The ceiling sees the sum | A run whose provider returns a result summed over three attempts charges all of it |

The test "The bill of the last attempt" of the section above is replaced by the first row
here.

### Measured

2026-10-07, from the 17 schemas that hold `llm_calls`, with no model call.

| Outcome of a paid call | Calls | Table cost |
|---|---|---|
| `ok` | 10,402 | $1.0617 |
| Error: truncated at the cap, one attempt | 81 | $0.0802 |
| Error: not JSON, three attempts | 7 | $0.0121 |
| Error: no answer (17 failed name lookups, 1 read error) | 18 | $0 |

The 7 calls that failed three times are all in `sail_research`, the trial of a provider
that no stage pins. They hide 14 attempts, about $0.02. No call of the pinned providers
failed in this way. How many calls failed once and then passed is not known: only the
log line `llm_retry` named them, and it was not kept.

### Risks of this change

1. **Averages move.** The tokens of a retried row describe several answers, so a mean
   per row is above the mean per answer. `paid_attempts` says which rows.
2. **Some billed attempts stay invisible.** An attempt cut off at its deadline may still
   be billed. No answer arrives, so no tokens are seen. Only the account page of
   OpenRouter shows that money.
3. **Old and new sums differ.** An old row lacks its earlier attempts and cannot be
   repaired. By the count above the difference is small.

---

## The provider of a retried call

Status: decided by the model, 2026-10-07.

ADR-154, which amends one clause of ADR-150: which attempt gives the row its provider.
Built 2026-10-07.

### Why

A row takes its tokens and its bill from the counted attempts, and its provider from the
last attempt (ADR-150). An attempt with no answer names no provider: an HTTP error status,
a transport error, a deadline, an envelope that is not JSON. When such an attempt is the
last one, the row holds money and no name, though an earlier attempt gave one.

Observed 2026-10-07 on a mock transport, with no model call. An answer of Alibaba that was
not JSON, with 1,000 + 200 tokens and a bill of $0.25, and then two HTTP 503:

| Field | Value |
|---|---|
| `provider` | null |
| `input_tokens`, `output_tokens` | 1,000, 200 |
| `billed_usd` | 0.25 |
| `paid_attempts` | 1 |
| `status`, `error` | `error`, `HTTP 503: …` |

`BilledCheck` builds its pairs from the provider of the result. So that call went into the
pair of the model at "an unnamed provider", and the pair of Alibaba was compared without
it. A query of `llm_calls` by provider loses the money of the row in the same way.

### The rule

The provider of a result is the provider of the **last attempt that named one**. It is
null only when no attempt of the call named a provider.

The column has one meaning: the last provider that answered this call. An attempt with no
answer no longer erases the name an earlier attempt gave.

`content`, `status` and `error` stay those of the last attempt. `latency_ms` is the whole
call.

In `complete` this is one local variable beside `counted`, set in the loop after each
attempt and passed to the result in place of `attempt.provider`:

```python
if attempt.provider:
    provider = attempt.provider
```

### What does not change

- A call whose last attempt named a provider. Its row is the same as today.
- `BilledCheck`, `CallCounts`, `record_calls`, the three commands and their reports.
- `llm_calls`: no column and no migration. No scratch schema needs a statement.
- Which attempts are counted, and the three sums (ADR-150).
- The cache file and `CACHE_VERSION`. An error is never cached. A good answer that names no
  provider, after an attempt that named one, is stored with that name and not with null.
- One provider per row. With two providers in one call the row names the last one and its
  pair takes all the sums, as ADR-150 says. The three unbuilt stages list two providers
  (ADR-115), so this can happen there. No built stage lists two.
- No stored row is rewritten. None has the shape, see "Measured".

### Errors and edge cases

| Situation | Behaviour |
|---|---|
| A paid answer, then attempts with no answer | The provider of the paid answer; status `error` with the message of the last attempt |
| A paid answer, then an error status that is not retried, such as an HTTP 400 | The same |
| Two answers of two providers, then an attempt with no answer | The provider of the second answer, and its pair takes both sums, as in ADR-150 |
| An attempt with no answer, then a good answer | The provider of the good answer, as today |
| No attempt was answered | Null, as today; no tokens and no bill, so the call is in no pair |
| An answer that names no provider, after one that named one | The earlier name |
| An answer with no tokens, after a counted one of another provider | The provider of the later answer, the one of the content; its pair takes the sums, as with two providers in ADR-150 |
| An HTTP 200 with no message content that names a provider | It names the row, like any answer |

### The text that follows

The build changed these sentences, which the rule made false. Each now says the rule:

- "`llm_calls`": "The status, the error and the provider are those of the last attempt."
- "A retried call counts every attempt", "The rule": "`content`, `provider`, `status` and
  `error` stay those of the last attempt."
- The docstring of the module `llm/openrouter.py`, which said the same.

The row "Two attempts answered by two providers" of that section stays true.

### Testing of this change

No test calls a real model.

| What | How |
|---|---|
| The paid answer names the row | An answer of `Alibaba` that is not JSON, with tokens and a bill, then two HTTP 503: the provider is `Alibaba`, the tokens and the bill are those of the one answer, `paid_attempts` is 1, the status is `error` and the error starts with `HTTP 503` |
| The check finds the pair | That result fed to a `BilledCheck`: one pair, at `Alibaba`, and no pair with a null provider |
| No answer names nothing | The existing test of three transport errors also asserts that the provider is null |
| The last name wins | The existing test "A retried answer is summed", with two provider names: the result holds the second |
| An earlier name is kept | An answer of `Alibaba` that is not JSON, then a good answer with tokens and no `provider` field: the provider is `Alibaba`, the status is `ok`, `paid_attempts` is 2 |
| An answer with no tokens names the row | An answer of `Alibaba` that is not JSON, with tokens, then a good answer of `DeepInfra` with no `usage`: the provider is `DeepInfra`, the content is the good one, the tokens are those of the first, `paid_attempts` is 1 |

### Measured

2026-10-07, from the 17 schemas that hold `llm_calls`, with no model call. No row has
tokens and a null provider. 18 rows have a null provider and are not cache hits: the 18
calls of `sail_research` that got no answer, with no tokens.

This says that no row needs a repair. It does not say how rare the case is. Before ADR-150
a row took its tokens from the last attempt too, so the shape could not be stored. Only
`public` and `canon_v6` can hold it, since the same day.

### Options not picked

- **The last counted attempt.** The provider would say who was paid for the tokens. But
  the column then means "who was paid" on a row with tokens and "who answered last" on a
  row without. A good answer with no tokens would be stored, and cached, under the name of
  another answer. And a counted answer with no name would still erase an earlier name. The
  review of 2026-10-07 found all three.
- **No code change, one more row in the edge table.** The bill stays at "an unnamed
  provider", and the pair of the real provider is compared without that call.
- **`BilledCheck` fills a null provider from the provider order of the stage.** A guess,
  and a stage may list two providers.

### Risks of this change

1. **The error and the provider can be of two attempts.** A row can read "Alibaba" beside
   "HTTP 503". The 503 is what the last attempt got, and nothing in the row says which
   host failed. So a count of errors by provider is not exact: the same 503 with no
   earlier answer leaves a null. The log line `llm_retry` holds the error of each attempt.
2. **A pair can hold a call that failed.** The pair of a provider now takes the money of a
   call with the status `error`. That is the purpose: that provider billed it. A call
   truncated at the cap is in its pair already.
3. **How often it happens is not known.** It needs a paid bad answer and then an attempt
   with no answer, in one call. The cost of the rule is three lines of code and four
   tests, and no report changes for any other call.

---

## The key

ADR-149, which keeps the rule of ADR-138 and replaces its mechanism.

### Why

The project pays for every model call with its own OpenRouter key, which ends with `8c8`.
The owner's shell holds the variable `OPENROUTER_API_KEY` with another key, the key of Jev.
`Settings` reads the shell before `.env`, so that key paid whenever the variable was set:
1,974 calls of 2026-10-06 did. The only guard was a rule in `CLAUDE.md` that clears the
variable in each shell call. A command the owner starts by hand had no guard at all.

### The name

`Settings` takes the key from `MESHBOWL_OPENROUTER_API_KEY` and from no other name. The
field is `meshbowl_openrouter_api_key`: the field's own name is the variable's name.
`OPENROUTER_API_KEY` is then a name the code does not know. `Settings` ignores it in the
shell and in `.env`, as it ignores every unknown name.

The field is renamed, not given an alias. An alias was measured on 2026-10-07 and has two
traps. With `populate_by_name` the shell variable `OPENROUTER_API_KEY` is still read. Without
it, `Settings(openrouter_api_key=...)` drops the argument with no error.

`OPENROUTER_BASE_URL`, `OPENROUTER_APP_NAME` and `OPENROUTER_APP_URL` keep their names. They
are not secrets, and no other project's value can cost money through them.

The new name set in the shell still wins over `.env`. That is how the key is swapped for
one run, and it cannot happen by accident: no other work uses that name.

### An empty key

`build_llm_provider` in `cli.py` is the one place that composes a real provider. It stops
the command when the key is empty, with `SystemExit`, as `prepare_schema` does:

```
no OpenRouter key: set MESHBOWL_OPENROUTER_API_KEY in .env
```

The stop comes before any read, write or model call. It covers `canon run`, `canon probe`
and `keywords build`, a `--dry-run` and a free cache replay included. A `.env` that still
holds the old name gives an empty key, so it gets this line and not a `401` on every post.

A command that composes no provider is not touched: `corpus`, `facets`, `embed`, `export`.

### The files

- `.env` and `.env.example`: the line `OPENROUTER_API_KEY=` becomes
  `MESHBOWL_OPENROUTER_API_KEY=`. The value stays. `.env` is not in git, so the build
  renames the line there by hand and never prints the value.
- `docker-compose.yml` does not change. `env_file: .env` passes the new name to `app`.
- The server of phase 9 gets a `.env` with the new name.
- The shell variable of Jev is not touched.

### The rule in `CLAUDE.md`

The section "The OpenRouter key" becomes this text:

````markdown
## The OpenRouter key

This project pays for every model call with its own OpenRouter key. That key is in `.env`
under the name `MESHBOWL_OPENROUTER_API_KEY` and ends with `8c8`. Never call a model from
this project with any other key: not in a command, not in a test, not in a throwaway script
of a brainstorming session.

The code reads that name only (ADR-149). The user environment variable `OPENROUTER_API_KEY`
holds another key. It belongs to Jev and to other work, and `Settings` does not read it. A
throwaway script takes the key from `get_settings()`, never from the environment by hand.

To see which key pays:

```powershell
uv run python -c "from meshbowl.config import get_settings; print(get_settings().meshbowl_openrouter_api_key[-3:])"   # 8c8
```

If it prints anything but `8c8`, stop and ask.
````

### Testing of this change

No test reads the real `.env`: each builds `Settings(_env_file=<a temp file>)` and sets or
clears the two variables itself.

| What | How |
|---|---|
| The shell variable of another project is ignored | `OPENROUTER_API_KEY` set in the environment, the new name in the file: the key is the file's |
| The old name in the file is ignored | A file with `OPENROUTER_API_KEY` only, the same name set in the environment: the key is empty |
| The new name in the shell wins | The new name in the environment and in the file: the key is the environment's |
| An empty key stops a command | `build_llm_provider` with an empty key raises `SystemExit` with the line; with a key it returns the two providers |

### Risks of this change

1. **A script that goes around `Settings`.** A throwaway script that reads
   `OPENROUTER_API_KEY` by hand still pays from the key of Jev. Code cannot stop it. The
   rule of `CLAUDE.md` stays for this.
2. **Another copy of `.env`.** A copy with the old name gives an empty key. The commands
   refuse it with the line, so it does not fail in silence.
3. **A later change back to an alias.** It would bring the shell variable back. The first
   two tests fail then.

---

## Errors and retries

| Situation | Behaviour |
|---|---|
| Transport error, 5xx, 429 | Up to 2 retries with exponential backoff and jitter |
| Body is not JSON | Up to 2 retries — a different sample often parses |
| Body fails the schema | Up to 2 retries |
| Still failing after retries | One `llm_calls` row with `status='error'` and the message; the caller decides |
| An attempt that was answered and then retried | Its tokens and its bill stay in the sums of the one row, and `paid_attempts` counts it (ADR-150) |
| An attempt with no answer: transport error, error status, deadline | It adds nothing to the row |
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
| Cost arithmetic | Known token counts against the price table, compared to a hand-computed figure; cached input at the `cached` price, with six measured calls whose table cost equals the bill (ADR-147) |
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
