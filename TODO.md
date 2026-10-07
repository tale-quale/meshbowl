# TODO

## Now

- [ ] **[phase 3]** A price row holds the price of cached input, and every call stores the
  cost OpenRouter billed (ADR-146, ADR-147). It waits on no other item. Design:
  `docs/epics/llm-layer.md`, "The billed cost and the cached price".
  - `llm/routing.py`: `Price` gains the optional cached price, and `Price.of` follows the
    rule of "The price row", with cached input capped at the input tokens. `_price` reads
    `cached` and raises, naming the model, for a value that is not a number or is below zero
  - `configs/models.yaml`: `cached` on the rows that the table of "The price row" gives a
    value, and none on `deepseek/deepseek-v4-flash-0731`. Read each value again on the day
    of the build from `https://openrouter.ai/api/v1/models/<model id>/endpoints`, which
    calls no model, from the row of the pinned provider with the `in` and `out` of the
    price row. A live value that differs from the epic's table is the one written, and
    the epic's table follows. No `in` and no `out` is changed here: a row whose live `in`
    or `out` differs goes to `## Discovered`. The header of the block says what `cached`
    is. The comment of `google/gemini-3.8-flash` says that a small call of 2026-10-07 paid
    the middle row, and that the check of ADR-146 names a call billed at another
  - `llm/base.py`: `LLMResult.billed_usd: Decimal | None = None`; `BilledCheck` and
    `BILLED_TOLERANCE` beside `CallCounts`, as "The check" says. The docstrings of
    `LLMUsage` and `LLMResult` follow the two decisions
  - `llm/openrouter.py`: the bill is read from `usage.cost` by the rules of "The billed
    cost", carried by `_Attempt`, and the result holds the bill of the last attempt
  - `llm/cache.py`: a hit reports `billed_usd = 0`. The cache file and `CACHE_VERSION` do
    not change
  - `db/models.py`: `LLMCall.billed_usd`, `Numeric(12, 8)`, nullable; a new migration
    `0010`; `record_calls` in `llm/log.py` writes it, as a string like `cost_usd`
  - `pipeline/canon.py`, `pipeline/keywords.py`, `pipeline/probe.py`: each report gains a
    `BilledCheck`, fed in the place that charges the dollar ceiling. `cli.py` prints the
    lines of "The check" after `cost $...` of `canon run` and of `canon probe`, and after
    `model calls: ...` of `keywords build`. No exit code changes
  - the dollar ceiling, `--dry-run` and the committed probe file are not changed, and no
    stored row is rewritten
  - tests: the table of "Testing of this change". No test calls a real model, and this
    item makes no model call at all
  - `alembic upgrade head` on `public`, and the one statement of "Scratch schemas" on
    `canon_v6`. No other scratch schema is changed
  - the epic: the section loses "Designed, not built"; "The shapes" gains `billed_usd`;
    "Prices move to their own block", "What a hit reports", "`llm_calls`" and the row
    "Cost arithmetic" of "Testing" say what the section says. Risk 7 of "Risks of this
    step" in `docs/epics/keywords-and-groups.md` gains one sentence: a small call of
    2026-10-07 paid the middle row, and a run now names a call billed at another
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run alembic check` exits 0,
  `public` is at `0010`, `canon_v6.llm_calls` has the column `billed_usd`, and
  `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** The proof on real calls that the table cost equals the bill (ADR-146,
  ADR-147). Only after the item above. Design: `docs/epics/llm-layer.md`, "The billed cost
  and the cached price".
  - the key is checked in the same shell call as the script: it ends with `8c8` (ADR-138)
  - a throwaway script that is not committed calls `OpenRouterProvider.complete` with no
    `CachedProvider` around it. For each of the stages `group_namer`,
    `canonicalizer_retry` and `group_judge` it sends one request three times in a row:
    a system text of about 2,500 tokens that starts with a fresh random word, a user
    text that asks for one word, an empty schema, and `max_output_tokens=300`. Nine
    calls, under $0.02 by the table. Nothing is written to a database
  - the nine results go into one `BilledCheck`
  - **stop and report, do not tune,** when a pair differs, when a call carries no bill,
    or when the second and third call of `group_namer` or of `canonicalizer_retry` report
    no cached tokens. The item then stays unticked and says which. Whether `group_judge`
    reports cached tokens is recorded and stops nothing
  - record in `CHANGELOG.md`, and as a paragraph under "Measured" of that section: for
    each of the nine calls the provider, the input, cached and output tokens, `cost_usd`
    and `billed_usd`, and the lines the check prints
  **Done when:** no pair differs, each of the nine calls carries a bill, the numbers are
  in `CHANGELOG.md` and in the epic, and the four checks of `CLAUDE.md` pass.

- [ ] **[phase 3]** A command refuses a scratch schema that is out of date (ADR-148). It
  waits on no other item. Design: `docs/epics/frozen-corpus.md`, "An out-of-date scratch
  schema".
  - `cli.py`: `prepare_schema` checks a schema that already has `posts`, by the rule of
    that section, and stops with the line of that section. A schema with no `posts` is
    created as before. The docstring says what the check is for. No call site changes
  - no flag, no migration, and no schema is changed or deleted
  - tests: the table of that section, in `tests/test_corpus.py`
  - a live check that calls no model:
    `uv run python -m meshbowl.cli canon export --schema canon_v5 --out <a temp file>`
    exits 1, prints the line and writes no file; the same command on `canon_v6` exits 0,
    and its file is deleted after
  - the epics: the section loses "Designed, not built". In
    `docs/epics/keywords-and-groups.md` the bullet "A scratch schema with no
    `keyword_parents` does not fail at step 7" and the row "A scratch schema has no
    `keyword_parents`" say that the build is refused at its start. In
    `docs/epics/llm-layer.md`, "Scratch schemas" and risk 2 of "Risks of this change" say
    that a command against an old schema is refused at its start, not at its first
    `llm_calls` row. In `docs/epics/canonicalizer.md` the bullet "A scratch schema is not
    migrated" gains one sentence: a command refuses such a schema
  **Done when:** the four checks of `CLAUDE.md` pass, the live check gave both results, and
  `CHANGELOG.md` has the entry with the test count.

- [ ] **[phase 3]** The project reads its OpenRouter key from its own variable name
  (ADR-149, which replaces the mechanism of ADR-138). It waits on no other item. Design:
  `docs/epics/llm-layer.md`, "The key".
  - `config.py`: the field `openrouter_api_key` becomes `meshbowl_openrouter_api_key`, with
    no alias and no `populate_by_name`. The other settings keep their names
  - `llm/openrouter.py` and every test that builds `Settings` with a key follow the new
    field name
  - `cli.py`: `build_llm_provider` stops with `SystemExit` and the line of "An empty key"
    when the key is empty, before it composes anything. The docstring says why
  - `.env.example`: the line gets the new name. `.env`: the same rename of the name, by
    hand; the value is not changed and is never printed. Checked by a listing of the names
    of `.env` only
  - `CLAUDE.md`: the section "The OpenRouter key" becomes the text of "The rule in
    `CLAUDE.md`", word for word
  - no change of `docker-compose.yml`, and the shell variable `OPENROUTER_API_KEY` is not
    cleared, changed or read
  - tests: the table of "Testing of this change", in `tests/test_llm.py`. No test reads
    the real `.env`, and no test calls a real model
  - a live check that calls no model, in one PowerShell call: `OPENROUTER_API_KEY` is set
    to `not-the-project-key` in that call, and the command of the new `CLAUDE.md` section
    then prints `8c8`. If it prints anything else, stop and ask
  - the epic: the section loses "Designed, not built"
  **Done when:** the four checks of `CLAUDE.md` pass, the live check printed `8c8`, and
  `CHANGELOG.md` has the entry with the test count.

## Discovered

- [phase 9] [owner] The token bucket is per process; the breaker and the daily budget
  are not. `build_adapter` in `cli.py` wires `RedisBreakerStore`, so an open
  breaker and the request budget are shared across processes, but
  `TokenBucket(rate, burst)` is plain in-memory state. One crawler at a time
  makes that correct today. ADR-030 schedules a 30-minute sweep and a 10-minute
  metrics worker, and two such processes would be two requests per interval at
  the source — the per-channel-parallelism mistake ADR-029 was written to
  prevent, arrived at from the process side instead.


- [phase 5] [owner] Every sweep parses views and per-emoji reactions and then discards
  them: the snapshot worker of ADR-008/ADR-030 that would write `post_metrics` does
  not exist, and `posts` has nowhere to put them. Ranking needs `z_er` and
  `z_velocity` from that table, so the first `+1h` samples are being lost for
  every post crawled until it is built. 215 posts swept on 2026-09-28 carry views
  and 1049 reaction counts in the fixtures alone. A post stored by the gap repair of
  ADR-106 is first seen days after it was published, so it has no early sample at all.


- [phase 9] [owner] `llm_calls` has no run identifier, so "what did this run cost" can only be
  asked as a timestamp range. Measuring the corpus run needed
  `WHERE created_at >= <start>` to exclude 16 rows from an abandoned DeepSeek run and 8
  from a pre-flight check in the same schema, and the first reading taken without that
  filter reported a rate and an ETA that were pure noise. ADR-030 puts a cost dashboard
  over this table in phase 9, and per-run attribution by clock alone breaks as soon as
  two runs overlap — which ADR-030's own 30-minute sweep and 10-minute metrics worker
  will do. `ref_table`/`ref_id` identify the object a call was about, not the run.


- [phase 8] [owner] 18 tag candidates already clear ADR-020's promotion bar of five items from
  three channels, out of 124 proposed, and the largest has 127 items from 9 channels.
  The admin queue that would decide them is phase 8 work, so the evidence is piling up
  as ADR-063 intended — but 18 pending decisions on day one suggests the seed vocabulary
  is missing values the corpus actually needs, which is the question ADR-064 left open.


- [phase 3] `OpenRouterProvider.complete` keeps the usage of the last attempt only —
  `llm/openrouter.py:119-157`. An attempt whose answer was not JSON or failed the schema
  is retried, and its tokens reach neither `llm_calls`, nor `cost_usd`, nor the dollar
  ceiling. Read in the code on 2026-10-07. How many such attempts the stored runs had is
  not known: only the log line `llm_retry` names them. ADR-146 stores the bill of the
  last attempt, so `billed_usd` leaves them out in the same way.
