# TODO_DONE

Closed items, moved here from TODO.md word for word, newest last. Headings name
the TODO.md section an item came from. This is history, not the current truth:
when it disagrees with the code, docs/epics/ or the decision log, those win.
Search it by keyword and read only the matching item. Never read it whole.

## Now
- [x] **[phase 3]** The LLM layer: provider, pinning, cache, cost and `llm_calls`
  (ADR-033, ADR-034, ADR-037, ADR-065). Design: `docs/epics/llm-layer.md`.
  - new `src/meshbowl/llm/base.py`: `LLMRequest`, `LLMUsage`, `LLMResult` as frozen
    slotted dataclasses, and the `LLMProvider` Protocol with `complete` and
    `complete_many`. `complete_many` is what keeps the interface batch-capable under
    ADR-034; v1 implements it as bounded concurrency, not a batch endpoint
  - `LLMResult` carries every `llm_calls` column except `ref_table`, `ref_id` and
    `created_at`, the same split `FetchOutcome` uses with `fetch_log`
  - `configs/models.yaml`: move `price_in` / `price_out` out of the stage entries into a
    top-level `prices:` map keyed by model id, and add `budget.max_usd_per_run: 2.0`. The
    header comment says why: three of six stages had no prices and run the canonicalizer's
    model, so the pair belonged in one place
  - new `src/meshbowl/llm/routing.py`: `StageRouting` and `Routing.load(path)`. A stage
    whose model has no entry in `prices:` raises at load time, naming the stage
  - `price(model, usage) -> Decimal` computes cost from that table only. Never read a
    cost the provider reports
  - new `src/meshbowl/llm/openrouter.py`: `OpenRouterProvider` over httpx. Sends the
    dated model id, `provider.order`, `provider.allow_fallbacks: false`, the stage
    temperature, and `response_format` as a JSON schema where `structured_outputs` is
    true. Retries twice with exponential backoff and jitter on a transport error, 429,
    5xx, an unparseable body, or a body that fails the request schema
  - new `src/meshbowl/llm/cache.py`: `CachedProvider(inner, root)`, itself an
    `LLMProvider`. Key is sha256 over canonical JSON of model id, provider order,
    `system`, `user`, schema, temperature and `max_output_tokens` — every input that can
    change the answer and nothing that cannot. Path
    `eval/llm_cache/<key[:2]>/<key>.json`
  - **only a schema-valid response is written to the cache.** Never an error, a 429 or an
    unparseable body, or one bad afternoon freezes into every later replay
  - a hit returns the stored content and token counts with `from_cache=True`,
    `cost_usd=0`, and `latency_ms` measured on the file read. A corrupt or unreadable
    cache file counts as a miss, logs at warning, and is overwritten
  - new `src/meshbowl/llm/log.py`: `record_calls(session, results, ref_table, ref_id)`
    inserting `llm_calls` in batches. The provider never writes the row — it returns a
    result and the caller writes it, so the provider needs no database session
  - `FakeProvider` in `tests/conftest.py`, beside the fake clock: a call counter and a
    queue of canned responses. Every later stage will want it
  - tests in new `tests/test_llm.py`, one per row of the epic's testing table: a repeat
    is served from cache with the inner call count still 1; a one-character prompt change
    misses; the key moves with temperature, schema and model and not otherwise; a failure
    leaves no cache file; the request body carries `provider.order` and
    `allow_fallbacks: false`; cost matches a hand-computed figure; a cache hit still
    writes an `llm_calls` row with `from_cache` true; the dollar ceiling stops a run
    non-zero; a response missing a required field is retried and then recorded as an error
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, no test
  performs network IO, and deleting the `allow_fallbacks` line from the request body makes
  a test fail naming it.

- [x] **[phase 0]** The check list names the commands, not a test count (ADR-059).
  - `CLAUDE.md`, `## Checks`: strip the test-count comment from the `uv run pytest`
    line. The `uv run mypy src/meshbowl` comment stays exactly as it is
  - add one line under the code block: the current test count lives in `CHANGELOG.md`,
    one entry per change, and is deliberately not repeated here
  - no test, no `conftest.py` hook, no pytest or mypy config change. ADR-059 rejects
    the machine-checked floor, so adding one is out of scope
  **Done when:** no line in `CLAUDE.md` states a test count, both check commands are
  unchanged, and `uv run pytest` and `uv run mypy src/meshbowl` both still pass.

- [x] **[phase 1]** A tolerated silent fetch says so, at warning (ADR-060).
  Design: `docs/epics/throttle-detection.md`, section "What a tolerated fetch says".
  - `sources/throttle.py`, `record_no_response`: new keyword-only `error: str | None
    = None`, mirroring how `record_slow_response` takes `duration_ms` and `median_ms`
  - below the threshold, log `silent_fetch_tolerated` at **warning** with `host`,
    `consecutive_fails`, `threshold` and `error`, then return `None`. Field names
    mirror the slow path's `consecutive_slow` / `threshold`
  - a comment in each of the two methods names the other and the level split, so the
    asymmetry reads as deliberate at the call site, not only in the ADR
  - no shared `_tolerated` helper: it would take a level argument plus both field
    sets, which hides the difference ADR-060 is about
  - the tripping fetch still logs `circuit_breaker_open` only, and still sets
    `ThrottleSignal.NO_RESPONSE`. The ADR-050 invariant does not move: a signal in
    `fetch_log` means the breaker opened
  - `sources/tme_web.py:518`: pass `error=f"{type(exc).__name__}: {exc}"` — the same
    string already built for `FetchOutcome.error`, so the two cannot disagree
  - no new config key, no change to `breaker.fail_threshold`
  - tests in `tests/test_throttle.py`, using `structlog.testing.capture_logs` — the
    first log assertions in this repo:
    - the first two silent fetches each log `silent_fetch_tolerated` at warning, and
      the count rises 1 then 2 with the threshold alongside
    - the error text reaches the line
    - the third silent fetch logs `circuit_breaker_open` and no tolerated line
    - **backfill for ADR-057**: a tolerated slow fetch logs `slow_fetch_tolerated` at
      info, with its count, `duration_ms` and `median_ms`. Nothing proved this line
      existed, which is how the silent one stayed missing
  - test in `tests/test_tme_adapter.py`: a silent fetch's tolerated line carries the
    exception text the adapter saw
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, and deleting either tolerated log line makes a test fail
  naming the event.

- [x] **[phase 2]** A complete snapshot is read-only, and `finished_at` means complete
  (ADR-061). Design: `docs/epics/frozen-corpus.md`, section "Nothing left to do".
  - `Manifest.complete` property: non-empty `channels`, and every name in `channels`
    has a stop in `StopReason.COMPLETE`. Judged over `manifest.channels`, never over
    this run's `--channel` list — otherwise `capture --channel alpha` would call a
    14-channel snapshot complete after one channel
  - `Capture.run`: a gate after `_claim` and `_existing_manifest`, **before** the
    channel list is extended and before `finished_at` is cleared. It fires when a
    manifest exists, every requested name is already in `manifest.channels`, and
    `manifest.complete` holds. It builds the report, calls `clear_lock`, and returns
    without writing `manifest.json` at all
  - the gate reads `stops`, not `finished_at`: one authority, and an old-code manifest
    can carry a stale `finished_at` beside complete stops
  - report on the gate path comes from the journal — `pages` and `posts_seen` from
    `PageRecord.posts_parsed`, `bytes` from the records, `stop` from `stops`,
    `fetched` = 0. `posts_in_window` and `posts_written` are counted by reading the
    committed `posts.jsonl`, so `CaptureReport` means "what the snapshot holds after
    this run" on both paths. The gate path replays no file under `raw/` and rewrites
    no `posts.jsonl`
  - `Snapshot.write_manifest`: serialize, compare with the file's bytes, skip an
    identical write. Return `bool` so a test can assert it without mtime games.
    `write_lock` is unchanged — a heartbeat that skipped an identical write would stop
    proving liveness, and the marker is git-ignored
  - `manifest.finished_at` is stamped at the end of the run only when
    `Manifest.complete` holds. `report.finished_at` stays unconditional: it is the
    run's own end time, which `cli.py:109` needs for the elapsed line. A comment at
    both sites says the two fields differ on purpose
  - the existing clear at `corpus.py:692` stays. Under the new rule it is already null
    on an incomplete snapshot, so it only normalizes manifests written by the old code,
    and a run reaching it has work to do
  - `duration_ms: null` on a replayed page record is left alone. Those pages have no
    measured duration, so the key is correct and a partial resume writing it is a real
    write
  - tests in `tests/test_corpus.py`:
    - a complete snapshot re-run leaves `manifest.json` byte-identical and issues zero
      requests
    - its report still names every channel with page and post counts from the journal
    - a run breaking out on `circuit_open` leaves `manifest.finished_at` null
    - a resume finishing the last channel stamps `finished_at`
    - `write_manifest` returns False and changes nothing when the payload matches,
      True when it differs
    - a complete 14-channel snapshot asked for a 15th channel proceeds and does work
    - an old-code manifest — complete stops, stale `finished_at` — is recognised as
      complete and not rewritten
    - the existing mid-run assertion "a run in progress has no end" still passes
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, and `corpus capture` against the committed
  `eval/corpus/2026-09-14_2026-09-27` leaves `git status` clean while still printing
  the per-channel counts and "snapshot complete". `corpus verify` on it still exits 0.

- [x] **[phase 2]** Correct the corpus volume and size numbers (ADR-062).
  Design: `docs/epics/frozen-corpus.md`, section "Measured expectations, and what
  actually happened". Documentation only — no code behaviour changes.
  - `configs/channels.yaml`: replace every `posts_per_day` with the measured value, so
    the column sums to 131 instead of 323 — exploitex 39→13, black_triangle_tg 6→5,
    yandex 4→2, whackdoor 38→20, provod 44→19, remedia 34→11, neuraldvig 9→4,
    bugfeature 5→4, concertzaal 41→11, neuroset_vidit 3→3, technomotel 54→15,
    ipumpbrain 8→6, kod_ru 35→15, cyberpolice_rus 3→3
  - the field stays an integer and keeps its name. Neither it nor `subscribers` is
    parsed into `SeedChannel` (`collector.py:60`), so renaming something no code reads
    would be churn
  - rewrite the header comment: the rates come from the 14-day corpus of 2026-09-28,
    not the one-page probe, and the probe was high because it extrapolated a daily rate
    from one page's time span while channels post in daytime bursts
  - `CHANGELOG.md`: an entry recording the correction and pointing at ADR-062
  - **no test.** A test asserting these rates still match the corpus would fail on
    ordinary channel drift — the mistake ADR-059 rejected in the test-count floor
  Already written by the brainstorming session, do not redo: ADR-062 in
  `decision-log.md`, the pointers added to ADR-040, ADR-052 and ADR-013, the epic's
  measured-expectations table, and the phase 2 figures in `PLAN.md`.
  **Done when:** `configs/channels.yaml` sums to 131 posts/day, `uv run pytest` is
  green and `uv run mypy src/meshbowl` exits 0 — both unaffected, which is the point —
  and no file outside `configs/` and `CHANGELOG.md` needs touching.

- [x] **[phase 3]** The facet vocabulary lives in the database, and `domain` has an
  escape hatch (ADR-064). Design: `docs/epics/canonicalizer.md`, sections "Facets: the
  gate and the fallbacks" and "Commands".
  - `configs/facets.yaml`: add `{slug: other, label_ru: "Другое"}` as the last `domain`
    value, with a comment saying `domain` is required and needs the same escape hatch
    `event_type` already has. No migration: `facet_values.slug` is plain text with a
    per-axis uniqueness constraint and no CHECK
  - new `src/meshbowl/pipeline/facets.py`: `FacetSpec`, `FacetValueSpec` and
    `Vocabulary.load(path)` reading the YAML, mirroring how `ScrapeLimits.load` reads
    `configs/scraping.yaml`
  - `load` raises `ValueError` naming the alias when an alias points at a slug the file
    does not define. A dangling alias would silently swallow a facet assignment
  - `seed_facets(session, vocabulary)`: upsert `facets` on `key`, `facet_values` on
    `(facet_id, slug)`, `tag_aliases` on `(facet_id, alias)`. It inserts and updates and
    **never deletes** — an admin may have added a value the file does not know about
  - `cli.py`: `meshbowl facets seed [--schema NAME]`, reusing `prepare_schema`. Prints
    one line per axis with its value count
  - tests in new `tests/test_facets.py`:
    - the loaded config gives 4 axes, and `domain` has 13 values including `other`
    - `is_multi`, `is_required` and `max_values` reach the rows
    - seeding twice leaves the row counts of all three tables unchanged
    - a `facet_values` row inserted directly into the database survives a re-seed
    - an alias naming an undefined slug raises at load, and the message names the alias
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, and
  `meshbowl facets seed` run twice leaves `facets`, `facet_values` and `tag_aliases`
  identical.

- [x] **[phase 2]** One capture owns a snapshot, and says so in a heartbeat (ADR-058).
  Design: `docs/epics/frozen-corpus.md`, section "One writer at a time".
  - `pipeline/corpus.py`: a `CaptureLock` dataclass — `host`, `pid`, `started_at`,
    `heartbeat_at` — with `to_json` / `from_json` like `PageRecord`
  - `Snapshot`: `lock_path` (`capture.lock` in the root), `read_lock`, `write_lock`
    and `clear_lock`. `write_lock` goes through a temp file and `os.replace`, reusing
    the pattern `write_manifest` already uses
  - `STALE_LOCK_S = 120.0`, with the arithmetic in a comment: one bucket wait plus one
    HTTP timeout is ~25s at the backfill rate, so this is a fourfold margin
  - `Capture.run` claims the snapshot before anything else, including before the first
    `write_manifest`. A marker with a heartbeat younger than `STALE_LOCK_S` raises a
    new `CaptureInProgress` carrying host, pid and the age of the heartbeat. An older
    one is overwritten and the run proceeds
  - the heartbeat is refreshed once per page in `_walk`, replayed or fetched, not only
    at channel boundaries
  - **ownership check**: refreshing the heartbeat re-reads the marker first. A marker
    whose `host`/`pid` is no longer ours raises `CaptureInProgress` and stops the run,
    so a wrongful takeover costs one page rather than the snapshot
  - `clear_lock` on every controlled exit: a finished run, and a run that breaks out on
    `circuit_open` or `budget_exhausted`. A crash leaves the marker on purpose
  - `cli.py`: `CaptureInProgress` prints one line naming the host, the pid and how long
    ago the heartbeat moved, and exits non-zero. It is not a traceback
  - `.gitignore`: `eval/corpus/*/capture.lock`. Everything in a snapshot except `raw/`
    is committed today, so without this the marker would be
  - `read_archive` gains an orphan pass: raw files under `raw/` that no manifest record
    names become `ArchiveProblem(name, "not in the manifest")`. `verify` already turns
    any problem into a non-zero exit. Measured 2026-09-28: both committed snapshots are
    clean, 164 of 164 and 2 of 2, so nothing existing starts failing
  - tests in `tests/test_corpus.py`, with the existing fake clock and no real second
    process:
    - a capture writes the marker at the start and removes it at the end
    - a second capture against a fresh marker raises `CaptureInProgress` and issues
      zero requests
    - a marker older than `STALE_LOCK_S` is taken over, and the run resumes normally
    - a capture whose marker is replaced mid-run stops with `CaptureInProgress`
    - a run stopping on `circuit_open` still clears the marker
    - `verify` fails on a raw file absent from the manifest, and the message names it
    - a crash leaves the marker behind — assert it survives an exception from `_walk`
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, `corpus verify` still exits 0 on both committed snapshots, and
  `git status` stays clean after a capture run — the marker never shows up as an
  untracked file.

- [x] **[phase 1]** A slow page trips the breaker only after three in a row (ADR-057).
  Design: `docs/epics/throttle-detection.md`.
  - `configs/scraping.yaml`: new `detection.slow_consecutive: 3`, with a comment
    saying why it is not `breaker.fail_threshold`. `slow_factor` stays 3.0
  - `ScrapeLimits`: `slow_consecutive: int = 3`, read from `detection` in `load`
  - `CircuitBreaker`: `_slow_key(host)` and `record_slow_response(host) -> float | None`,
    mirroring `record_no_response` — increment with a 24h TTL, return `None` below the
    threshold, and on reaching it delete the key and `trip(host, SLOW_RESPONSE)`
  - `record_success` deletes the slow key as well as the trips and fails keys, so the
    three must be consecutive
  - `tme_web._guard`: when the signal is `SLOW_RESPONSE`, go through
    `record_slow_response` instead of `trip`. A tolerated slow fetch returns the page
    with `throttle_signal` left as `None`, and does **not** call `record_success` —
    that would clear the counter it just incremented. Every other signal keeps
    tripping on the first one
  - a tolerated slow fetch logs `slow_fetch_tolerated` at info with `host`,
    `duration_ms`, `median_ms` and the consecutive count, so two silent stalls are not
    invisible. The `circuit_breaker_open` warning is unchanged: it already carries the
    signal and `consecutive_trips`
  - `ThrottleDetector.classify` is unchanged and must stay that way: it already keeps
    every signalled fetch out of the baseline, which is what stops tolerated slowness
    from raising the median
  - `PageRecord` in `pipeline/corpus.py`: add `duration_ms: int | None = None`, in
    `to_json` and read through `raw.get` in `from_json`. Capture fills it from
    `page.outcome.duration_ms`. `MANIFEST_VERSION` does not change
  - tests in `tests/test_throttle.py`: two slow fetches leave the breaker closed and
    the third opens it; a healthy fetch between them resets the count; a 429 still
    trips on the first; a tolerated slow fetch is absent from the baseline, so three
    slow fetches in a row cannot raise the median out from under the detector
  - tests in `tests/test_tme_adapter.py`: a tolerated slow page comes back with
    `throttle_signal is None` and a real `duration_ms`; the tripping one carries
    `slow_response`
  - test in `tests/test_corpus.py`: a captured page records its `duration_ms`, and a
    manifest written before this field still loads
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, and the committed `eval/corpus/2026-09-14_2026-09-27`
  snapshot still passes `corpus verify` with no `duration_ms` in its manifest.

- [x] **[phase 0]** Close the schema drift and guard against the next one (ADR-056).
  - `src/meshbowl/db/models.py`: add to `News.__table_args__`
    `Index("ix_news_embedding_hnsw", "embedding", postgresql_using="hnsw",
    postgresql_ops={"embedding": "vector_cosine_ops"})`. Migration `0001` is not
    touched
  - new `tests/test_schema.py` with a session-scoped fixture that builds a database
    from the migrations:
    - name `f"{settings.postgres_db}_migrations"`, dropped `WITH (FORCE)` and
      recreated at the start of the session, so an edited migration cannot pass
      against a leftover already stamped at head
    - `alembic upgrade head` runs as a subprocess with `POSTGRES_DB` set to that
      name. `migrations/env.py` is not changed
    - the database is left behind after the run, so a failure can be inspected
    - skip, not fail, when Postgres is unreachable — same message as
      `test_database_url` in `tests/conftest.py`
  - the test itself connects to that database, configures a `MigrationContext` with
    `compare_type=True` to match `env.py`, calls
    `alembic.autogenerate.compare_metadata(context, Base.metadata)` and asserts the
    result is empty. On failure the message lists the operations, so the reader sees
    which object drifted
  - record the added suite time in `CHANGELOG.md` against the 12.6s baseline and the
    2-4s estimate of ADR-056
  **Done when:** `uv run pytest` is green with that test live, `uv run mypy
  src/meshbowl` exits 0, `uv run alembic check` exits 0, and reverting the one-line
  `Index` declaration makes the new test fail with `remove_index` named in its output.

- [x] **[phase 2]** Snapshot files and the `corpus capture` command (ADR-036,
  ADR-052, ADR-054, ADR-055). Design: `docs/epics/frozen-corpus.md`.
  - new `src/meshbowl/pipeline/corpus.py`: snapshot paths, the manifest model, and
    `write_posts_jsonl` / `read_posts_jsonl`
  - `posts.jsonl` serialization is `RawPost` in full, **including `views` and
    `reactions`**: one line per post, sorted by `canonical_username` then `msg_id`,
    JSON with `sort_keys=True`, `separators=(",", ":")`, `ensure_ascii=False`,
    timestamps as ISO-8601 UTC
  - `manifest.json` records per page: `url`, `cursor`, `fetched_at`, `status_code`,
    `bytes`, `sha256` of the stored `.gz`, `parser_version`; and per run: `window`
    (`from`/`to` as UTC dates), `channels`, `started_at`, `finished_at`, `adapter`,
    `rate_per_s`
  - `cli.py`: `corpus capture [--from DATE] [--to DATE] [--channel USERNAME]...`,
    defaulting to the 14 complete UTC days before today, at the backfill rate
  - capture walks one channel at a time: fetch, gzip the exact bytes to
    `raw/<channel>/<cursor>.html.gz`, append the page to the manifest, flush it
    through a temp file plus atomic rename, then follow `next_before`
  - stop a channel when the page's newest post is older than the window start, when
    the cursor stops moving, or on any throttle signal
  - capture writes **no** database row, not even `fetch_log`
  - alias usernames resolve to canonical before fetching: `zadrot` and `d_code` are
    never captured separately
  - `.gitignore`: `eval/corpus/*/raw/`, with the test snapshot below excluded from
    that ignore
  - tests over the 16 fixtures with a mocked transport and a fake clock: the walk
    stops at the window edge; a page straddling the boundary contributes only its
    in-window posts to `posts.jsonl`; serializing the same posts twice gives
    identical bytes; a repeated cursor stops that channel
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, and `corpus capture` against the mocked transport produces a
  snapshot directory whose `manifest.json` sha256 values match the files on disk.

- [x] **[phase 2]** Resume an interrupted capture (ADR-054).
  - re-running `corpus capture` on an existing snapshot id reads `manifest.json`,
    skips every `(channel, cursor)` pair already recorded, and continues each channel
    from the lowest cursor it reached
  - a capture with nothing left to do makes no request and says the snapshot is
    complete
  - tests: interrupt after N pages, re-run, assert no URL is requested twice and the
    final manifest equals the uninterrupted one; a finished snapshot re-run issues
    zero requests; a manifest truncated mid-write is never produced — assert the temp
    file plus rename path by killing between pages
  **Done when:** `uv run pytest` is green with those tests live and `uv run mypy
  src/meshbowl` exits 0.

- [x] **[phase 2]** `corpus load` and `corpus verify` (ADR-039, ADR-053).
  - `corpus load <id> [--schema NAME]` reads `posts.jsonl` and inserts its posts
    through the existing `upsert_posts`, so `content_sha256`, `is_ad` and `erid` are
    computed by the same code a live sweep uses. No network. `--schema` targets a
    scratch schema; the default is the configured database
  - channels missing from the database are created from the snapshot, reusing
    `resolve_channel`'s identity rules
  - `corpus verify <id>` re-parses every file under `raw/`, applies the same window
    filter, and compares the result to the committed `posts.jsonl` byte for byte.
    It also checks each raw file against its manifest sha256. Non-zero exit on any
    mismatch
  - commit a tiny snapshot as a test fixture — two channels, a handful of posts, with
    its `raw/` committed as the one exception to the ignore rule
  - tests: `load` fills the derived columns identically to a sweep of the same posts;
    `load` twice is idempotent; `verify` passes on the fixture snapshot; `verify`
    fails when a byte in a stored `.gz` is flipped; `verify` fails when `posts.jsonl`
    is edited
  **Done when:** `uv run pytest` is green with those tests live, `uv run mypy
  src/meshbowl` exits 0, and `corpus verify` on the fixture snapshot exits 0 twice in
  a row.

- [x] **[phase 2]** Capture the real 14-day snapshot and commit it.
  - run `corpus capture` against the live source at 1 req/5s, resuming if it stops
  - commit `posts.jsonl` and `manifest.json` only
  - record in `CHANGELOG.md` the actual pages, posts, duration and raw size against
    the estimates of 230-485 pages, ~4,500 posts, 20-40 min and 5-10.5 MB
  - append any measurement that contradicts a decision to `## Discovered`
  **Done when:** `corpus verify <id>` exits 0 on the real snapshot, run twice, and
  `corpus load <id>` into a scratch schema stores every post in `posts.jsonl`.

- [x] **[phase 0]** Ruff joins the gate, and the formatter leaves Markdown alone
  (ADR-067). Tooling and formatting only — no behaviour changes.
  - `pyproject.toml`: add a `[tool.ruff.format]` table with `exclude = ["*.md"]`, plus a
    comment saying why — ruff formats Python code blocks inside `.md`, and would squash
    the aligned trailing comments in the epic code sketches. It must be
    `[tool.ruff.format]` and not `[tool.ruff] extend-exclude`, so `ruff check` keeps its
    reach. `line-length = 100` and the `select` list stay exactly as they are; ADR-067
    measured the width against 79, 88, 90, 96 and 100
  - fix the three `ruff check` errors, all of them in `tests/`:
    - `tests/test_corpus.py:887` RUF059 — in `capture, snapshot, adapter =
      capture_over(again, tmp_path)` the middle name is never used; rename it `_snapshot`
    - `tests/test_tme_adapter.py:349` SIM117 — combine `with capture_logs() as logs:` and
      the nested `with pytest.raises(FetchFailed) as raised:` into one `with` statement
    - `tests/test_tme_adapter.py:359` SIM300 — flip it to `assert tolerated[0]["error"]
      == "ConnectTimeout: no route"`. The assertion above compares the same field to
      `raised.value.outcome.error`; both lines stay
  - run `uv run ruff format .` and keep what it changes: 4 files in `src/` (`cli.py`,
    `pipeline/corpus.py`, `sources/throttle.py`, `sources/tme_web.py`) and 3 in `tests/`
    (`test_collector.py`, `test_corpus.py`, `test_tme_adapter.py`). Every diff should be
    a rejoined line or blank-line spacing. If a diff changes a token, stop and report it
    instead of committing it
  - `CLAUDE.md`, `## Checks`: "until both pass" becomes "until all four pass", and the
    code block gains `uv run ruff check .` and `uv run ruff format --check .` below the
    mypy line. Add one sentence: the formatter skips `*.md`, so the epic docs keep their
    hand alignment (ADR-067)
  - `CHANGELOG.md`: an entry recording the gate change and pointing at ADR-067
  - no new lint rules, no per-file ignores, no `# noqa`, no pre-commit hook and no CI
    workflow. ADR-067 rules every one of these out
  Already written by the brainstorming session, do not redo: ADR-067 in
  `decision-log.md`.
  **Done when:** all four gate commands exit 0 — `uv run pytest`, `uv run mypy
  src/meshbowl`, `uv run ruff check .`, `uv run ruff format --check .` — the pytest count
  is unchanged, no `.md` file under `docs/` appears in `git diff`, and `## Checks` in
  `CLAUDE.md` lists all four commands.

- [x] **[phase 2]** The estimate column in the corpus table says 323, not 324.
  Documentation only — one number, no code and no behaviour changes.
  - `docs/epics/frozen-corpus.md`, section "Measured expectations, and what actually
    happened": in the `| Posts per day across 14 channels |` row, the estimated value
    becomes `323`. The observed value `131` is correct and does not move
  - the value is verified, not guessed: the pre-ADR-062 `posts_per_day` column in
    `configs/channels.yaml` at commit `297ecf8` sums to 323 (39, 6, 4, 38, 44, 34, 9, 5,
    41, 3, 54, 8, 35, 3). ADR-062 and `CHANGELOG.md` already say 323; only the table
    disagreed
  - nothing else in that table moves. The other four estimates were each checked against
    their source and agree: 485 pages, 20 to 40 minutes, 5 to 10.5 MB, ~4,500 posts. No
    figure derives from the wrong one either — 323 x 14 is 4,522, which is still "roughly
    4,500 lines"
  - do not touch `configs/channels.yaml`, which correctly sums to 131, and do not touch
    ADR-062, which is right as written
  - `CHANGELOG.md`: an entry recording the correction and pointing at ADR-062
  - **no ADR and no `PLAN.md` line.** This is a transcription slip, not a decision.
    ADR-062 already owns the number; a second entry would be a second authoritative
    location for one fact
  - **no test.** A test pinning a frozen historical estimate is the floor ADR-059
    rejected
  **Done when:** no file in the repository states 324 posts per day, `uv run pytest` and
  `uv run mypy src/meshbowl` are both unaffected and still green, and the only files in
  `git diff` are `docs/epics/frozen-corpus.md` and `CHANGELOG.md`.

- [x] **[phase 3]** The canonicalizer stage, with no database in it (ADR-003, ADR-018,
  ADR-019, ADR-064). Design: `docs/epics/canonicalizer.md`, sections "The prompt", "The
  output schema", "Facets: the gate and the fallbacks", "Entities".
  - new `src/meshbowl/pipeline/canonicalizer.py`. This module imports nothing from
    `meshbowl.db`: it is pure functions over a vocabulary snapshot and a post
  - `NEWS_SCHEMA`: the JSON schema from the epic. Confidence sits on each facet value,
    not on each axis, because `news_facets.confidence` is per `(news, facet_value)`
  - `build_prompt(vocabulary, post) -> LLMRequest`: `system` is instructions, the live
    vocabulary with `label_ru`, and the schema — byte-identical for every post in a run so
    the provider can cache it. `user` is the post text, its publish date and its outbound
    links
  - the channel name is **not** in the prompt. It invites the model to write channel
    branding into a sentence that is supposed to be neutral
  - `parse_items(raw, vocabulary, post)` returns items, proposals and counters, applying
    in this order: normalize each slug through `tag_aliases`; look it up in active values;
    on a miss apply the axis fallback — `domain` → `other` keeping the confidence,
    `event_type` → `other`, `geo` → `global`, `industry` → drop the value
  - more than 3 domains: keep the 3 highest confidences, not an error
  - `fragment` is verified as a substring of the post text after whitespace
    normalization. A quote that does not match leaves `fragment` null and increments a
    counter. Offsets were rejected: models are unreliable at exact character indices, and
    an unchecked quote hides a hallucination better than no quote at all
  - entity names normalized NFKC, casefold, collapse whitespace, strip trailing
    punctuation; deduplicated on `(kind, name_normalized)`, first spelling kept for
    display. **No LLM entity resolution** — `Сбер` and `Сбербанк` stay separate, and
    `entities.aliases` waits for its own decision
  - a proposal carries the model's own slug and `label_ru`. The slug is lowercased and
    stripped to ascii before it becomes a key
  - `content_sha256` is sha256 of the canonical sentence plus the post permalink
  - tests in new `tests/test_canonicalizer.py`, no database needed:
    - a two-item answer parses to two items with the right facets and entities
    - an answer naming `entertainment` becomes `domain=other` plus one proposal
    - an answer naming `нейросети` becomes `ai` and proposes nothing
    - one test per axis fallback: unknown `geo` becomes `global`, unknown `industry` is
      dropped, unknown `event_type` becomes `other`
    - four domains are trimmed to the three highest confidences
    - a quote absent from the post text leaves `fragment` null and counts it
    - an entity name that normalizes to empty is dropped and counted
    - an empty `items` array is accepted
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, and
  `canonicalizer.py` imports nothing from `meshbowl.db`.

- [x] **[phase 3]** `canon run` and `canon export` (ADR-063, ADR-066). Design:
  `docs/epics/canonicalizer.md`, sections "Commands", "Re-running", "Errors and edge
  cases".
  - persistence beside the stage: one transaction **per post** that deletes that post's
    `news` rows and inserts the new items, `news_facets`, `entities` (insert-or-get on
    `(kind, name_normalized)`), `news_entities`, `tag_candidates` and
    `tag_candidate_items`
  - per post, not per snapshot: a `--channel` run must not wipe the other thirteen
    channels, and a run that dies halfway must leave a coherent database. The delete
    cascades, so no orphan survives. Renumbered ids are expected — ADR-038 keyed gold
    labels to `content_sha256` for this reason
  - after the run, **recompute** `tag_candidates.item_count` and `channel_count` from
    `tag_candidate_items`, never increment. A replay that inflated them would break
    ADR-020's five-items-from-three-channels threshold
  - delete `pending` candidates left with zero items, so fixing a prompt also clears what
    the old one proposed. Never delete an `accepted`, `merged` or `rejected` row: that is
    history
  - `Canonicalize.run`: posts in scope are those with no `news` rows, unless `--refresh`.
    Honours `--channel` and `--limit`. Concurrency default 8 via an `asyncio.Semaphore`
  - a running cost total is checked against `--max-usd`, defaulting to
    `budget.max_usd_per_run`. Crossing it stops the run cleanly with a non-zero exit, the
    way `corpus capture` stops on a spent request budget. Cache hits cost zero so a replay
    cannot trip it
  - `--dry-run` counts the posts it would call and prices them from their character
    counts, calling nothing
  - refuse to start when `facet_values` is empty, naming `facets seed`. A run against an
    empty vocabulary would propose all 38 values
  - `CanonReport`: posts, called, cache hits, items, items per post, skipped with
    reasons, the `domain=other` share, fragment mismatches, dropped entities, failures,
    and cost. Printed the way `_print_capture` prints a capture
  - a call that fails after its retries writes one `llm_calls` error row, skips that post
    and lets the run continue. 1,800 posts must not be lost to one of them
  - `export_news(session)`: sorted by canonical username, then `msg_id`, then `idx`;
    sorted keys, `separators=(",", ":")`, `ensure_ascii=False` — the same rules
    `posts.jsonl` follows, because without them "identical twice" is untestable. Carries
    the post permalink; omits row ids and timestamps, which no run can reproduce
  - `cli.py`: `meshbowl canon run` and `meshbowl canon export` with the flags above
  - `.gitignore`: `eval/exports/`, beside the existing `eval/llm_cache/` and
    `eval/runs/*.json` rules, with a comment naming ADR-063 and the reason — the file
    scales with the channel count, and git history cannot be pruned later
  - tests against the committed fixture snapshot, with `FakeProvider`:
    - `canon run` then `canon run --refresh` gives identical export bytes, and the second
      makes zero provider calls
    - exporting twice gives identical bytes, and the sort holds across channel, msg id
      and idx
    - running twice leaves `item_count` and `channel_count` unchanged
    - a proposal that disappears from the answer removes its `pending` candidate
    - a candidate marked `rejected` survives a re-run
    - re-running one channel leaves the other channel's `news` ids untouched
    - an empty `facet_values` gives a non-zero exit naming the seed command
    - a fake provider returning expensive usage trips `--max-usd` and exits non-zero
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, and against
  `eval/corpus/fixture_2026-09-21_2026-09-24` a `canon run` followed by
  `canon run --refresh` produces byte-identical `canon export` output with zero provider
  calls on the second pass.

- [x] **[phase 3]** Canonicalize the frozen corpus and record what it actually cost.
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

- [x] **[phase 3]** The fragment becomes mandatory and the match tolerates typography
  (ADR-071). Design: `docs/epics/canonicalizer.md`, section "The fragment is mandatory, and
  it is checked, not trusted".
  - `NEWS_SCHEMA` in `canonicalizer.py`: add `"fragment"` to the item's `required` list and
    narrow its type to `{"type": "string", "minLength": 1}`. No `maxLength` — a verbatim
    quote past 200 characters is a valid answer, not a failed call
  - prompt rule 4: drop «Если подходящей цитаты нет, поставь null.» and instead require a
    verbatim span of the post text showing where the news came from. Keep «Не придумывай
    цитату» and the 200-character request. **Leave the prompt in Russian** — moving the
    instructions to English is a separate queued item and must not land in the same change
  - new `normalize_for_match(text)` beside `normalize_whitespace`: NFKC, strip zero-width
    and emoji-modifier characters (U+200B, U+200C, U+200D, U+FEFF, U+FE0E, U+FE0F), fold
    the dash family (`—`, `–`, `‒`, `−`) to `-` and the quote family (`«`, `»`, `“`, `”`,
    `„`, `‟`) to `"`, then collapse whitespace
  - `_verify_fragment` runs both the quote and the post text through it before the substring
    test. Store the **model's original text**, not the normalized form and not the post's
    span. Failure behaviour unchanged: null, `fragment_mismatches` += 1, item kept
  - `_print_canon` in `cli.py`: the line that prints `fragment mismatches` also prints the
    verified share, the way `domain=other` is printed as a percentage
  - no migration and no new counter. `news.fragment` already exists and is nullable;
    verified = items − mismatches
  - tests in `tests/test_canonicalizer.py`, both directions:
    - a fabricated quote that is not in the post is rejected, `fragment` is null, the
      counter is 1, and the item itself survives with its sentence and facets intact
    - a real quote with an em dash swapped for a hyphen, `«»` swapped for `"` and a dropped
      U+FE0F **is accepted**, and the stored value is the model's text, not the post's
    - a quote longer than 200 characters that is genuinely present is accepted
    - an answer with no `fragment` key fails schema validation, so the post is skipped and
      counted rather than stored with a null
  - a real 19-post run against `eval/corpus/fixture_2026-09-21_2026-09-24`, recording posts,
    items, verified fragments, mismatches and cost in `CHANGELOG.md`
  - **do not re-run the full frozen corpus.** The prompt changes again when it moves to
    English; the cold run is paid once, after that lands
  - do not tune the prompt to raise the verified share. Record what it is. A verified share
    under 50% on the fixture is a stop-and-report, not a prompt to adjust
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, both ruff
  checks pass, and the 19-post fixture run reports a verified fragment share with the
  numbers written to `CHANGELOG.md`.

- [x] **[phase 3]** The instructions move to English and the post keeps its language
  (ADR-073, ADR-074). Design: `docs/epics/canonicalizer.md`, section "The prompt".
  - migration `0003`: nullable `facet_values.label_en` (`Text`), mirrored in `db/models.py`;
    ADR-056's index test must still pass
  - `configs/facets.yaml`: a `label_en` beside every `label_ru`, all 39 values, exactly
    these: ai "AI", software "Software and
    development", hardware "Hardware and devices", chips "Chips and semiconductors", telecom
    "Telecom and internet", crypto "Crypto and blockchain", robotics "Robotics", biotech
    "Biotech", space "Space", energy "Energy", transport "Transport", science "Science",
    other "Other"; medicine "Medicine", finance "Finance", education "Education", defense
    "Defense", manufacturing "Manufacturing", retail "Retail and e-commerce", media "Media
    and entertainment", gaming "Gaming", government "Public sector", agriculture
    "Agriculture"; release "Release or launch", update "Update", funding "Funding round",
    m_and_a "Deal or acquisition", regulation "Regulation and law", research "Research",
    incident "Incident, leak, outage", benchmark "Benchmark or comparison", personnel
    "Personnel changes", market "Market and financial results", other "Other"; ru "Russia",
    us "USA", cn "China", eu "Europe", global "No specific country". Update the file's header
    comment: `label_en` is what the model sees, `label_ru` is what people see
  - `facets seed` writes `label_en` and owns it like `label_ru`: re-seed overwrites it, the
    idempotence guard includes it, a second seed still writes no row
  - `VocabularyValue` gains `label_en: str | None`; `load_vocabulary` reads it
  - `build_system_prompt`: English rules, then the vocabulary, **then the schema text**
    (ADR-074): a blank line, `Response schema:`, and `canonical_json(NEWS_SCHEMA)` on one
    line. Axis header from key and flags, e.g. `event_type: required, exactly one value:`;
    value lines `- slug: label_en`, or `- slug` when `label_en` is null. `NEWS_SCHEMA` is
    unchanged and still goes out as `response_format`
  - the rules, in English, keep today's eight-rule content with three changes: rule 3 —
    `canonical_sentence` in the language of the post; rule 4 — one contiguous span copied
    character for character, never parts joined with `...` or `…`, keep the 200-character
    request and "never invent a quote"; rule 6 — `label_ru` and `justification_ru` written
    in Russian. Rule 2 is translated, not changed
  - `build_user_prompt`: headers `Published:`, `Links:`, `Post text:`; text and links
    unchanged. The links are **not** filtered — the channel self-link is a separate entry
  - `reasoning` joins `cache_key` in `cache.py`, unconditionally (ADR-072). It lands here
    so one cold corpus run pays for both invalidations
  - tests: the system prompt contains no Cyrillic; it ends with `Response schema:` and
    the compact schema JSON, and the request still carries `NEWS_SCHEMA`; a value renders `slug: label_en` and a null one
    renders as the slug; the user part has the English headers and the post text byte for
    byte; two requests differing only in `reasoning` get different cache keys; seeding twice
    writes no row and leaves `label_en` set
  - record the system prompt's size: billed input tokens of the shortest call before
    (~1,330 prefix) and after, from `llm_calls`
  - **fixture run** against `fixture_2026-09-21_2026-09-24` in a fresh scratch schema.
    Baseline from 2026-10-01: 16 items, 14 verified (87.5%), `domain=other` 31.2%, $0.0013.
    **Stop and report, do not tune,** if the verified share is under 50%, items fall
    outside 12 to 20, or any item comes back with an empty `domain` array. Use a new
    schema name; `canon_fx_en` holds the run without the schema text
  - only when the fixture run passes: **one cold run of the whole frozen corpus** into a
    fresh scratch schema, `--max-usd 0.50`. Then a second pass to retry failed calls, as
    the 2026-09-30 run needed. Record in `CHANGELOG.md` against the 2026-09-30 numbers
    (1,482 items, 41.2% `domain=other`, $0.1276, 30 min): cost, duration, items, empty
    posts, verified fragment share, `domain=other`, billed input tokens per call, failures
  - do not tune the prompt to move any of these numbers. Record what they are
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, both ruff
  checks pass, the fixture run passes its stop rule, and the full corpus run's numbers are
  in `CHANGELOG.md` with the schema name it ran in.
  **Status 2026-10-03 — decided (ADR-074): the schema text goes back. Ready for `/goal`.**
  Left to do: the `build_system_prompt` bullet and its test as rewritten above, a new
  fixture run, then the full corpus run. Everything else in the list is in the working
  tree: 340 tests pass, mypy and both ruff checks exit 0.
  The first fixture run (schema `canon_fx_en`, no schema text) passed the old stop rule: 19 posts, 15 items, 13 of 15
  verified (86.7%), $0.0010, 10s. Shortest call: 718 billed input tokens, against 1,277
  before. But **`domain=other` is 86.7%, against 31.2%**, and it is not a judgement: the
  model returned `"domain": []` on 11 of 15 items and code wrote the fallback `other` at
  confidence 1.0. `NEWS_SCHEMA` has no `minItems`, so an empty array is a valid answer. A
  one-shot diagnostic on the same 19 posts, direct calls, nothing written:

  | Prompt | Items | Empty `domain` | `domain=other` | Shortest input |
  |---|---|---|---|---|
  | English, no schema text (as built) | 15 | 12 | 13 | 718 |
  | English, schema text appended | 15 | 0 | 3 | 1,140 |
  | Russian, with schema text (the old prompt) | 15 | 0 | 5 | 1,277 |
  | Russian, schema text removed | 16 | 5 | 7 | 854 |

  So the empty axis follows the missing schema text, in either language, and not the move
  to English.

- [x] **[phase 3]** `canon probe`: record three other configurations where Qwen3.7 Flash
  failed (ADR-072). Design: `docs/epics/canonicalizer.md`, sections "`canon probe`" and
  "The probe".
  - **Precondition, do not start before it holds:** the frozen corpus has been
    canonicalized with the final prompt — that is, the ADR-073 item above has landed with
    its full corpus run. Run the probe's gates against that run's schema
  - `reasoning` in `cache_key` lands with the ADR-073 item above; confirm it is there
    before making any arm-3 call
  - re-verify against the live OpenRouter model list before any call: the four existing
    price rows, plus `qwen/qwen3.8-flash` and `deepseek/deepseek-v4.1-flash` in and out
    rates, whether a dated `deepseek-v4.1-flash` release exists (ADR-033 wants one), and
    which DeepSeek endpoints keep structured outputs. ADR-069 found an output rate recorded
    7.1x low; a stale row makes every number this item produces fiction
  - three stage entries in `configs/models.yaml`, all `structured_outputs: true`,
    `allow_fallbacks: false`, `temperature: 0.0`:
    - `probe_qwen38` — `qwen/qwen3.8-flash`, `provider_order: [Alibaba]`,
      `reasoning: false`, cap 4000, timeout 120
    - `probe_deepseek41` — `deepseek/deepseek-v4.1-flash`, pinned to an endpoint that has
      structured outputs, `reasoning: false`, cap 4000, timeout 120
    - `probe_qwen37_thinking` — `qwen/qwen3.7-flash`, `provider_order: [Alibaba]`,
      `reasoning: true`, cap 8000, timeout 240
  - gate queries, against the schema named by `--schema`:
    - gate 1: items where `news.fragment IS NULL`
    - gate 2: posts with `length(text) >= 600` and no `news` rows
    - `PROBE_MIN_TEXT_CHARS = 600` as a module constant, with the measurement in its
      comment: median producing post 371 characters, median empty post 209
  - for each gate post, call all three arms with the prompt `build_prompt` already builds.
    Reuse `Canonicalize`'s concurrency and `CostBudget`; honour `--max-usd`
  - write `eval/probes/<snapshot>_<date>.jsonl`, one line per (post, arm), with sorted keys,
    `separators=(",", ":")` and `ensure_ascii=False` — the rules `posts.jsonl` and
    `news.jsonl` already follow. Each line carries: channel, msg_id, permalink, the gate
    that fired, model, provider, reasoning flag, raw response text, parsed items with
    facets, entities and per-item fragment verification, usage, cost, latency — plus the
    stage's own baseline answer for that post, so the file stands alone
  - **the probe writes no database rows at all** — no `news`, no facets, no entities, no tag
    candidates. A test asserts the row counts are unchanged across a probe run
  - `eval/probes/` is **committed**, not git-ignored. Add nothing to `.gitignore` for it, and
    say why in the `.gitignore` comment that covers `eval/exports/`: this file does not grow
    with the channel count and it is the evidence behind a model decision (ADR-063, ADR-072)
  - `cli.py`: `meshbowl canon probe` with `--schema`, `--limit`, `--max-usd`, `--out`. The
    report prints gate counts, calls and cost per arm
  - tests with `FakeProvider`: both gates select the right posts and nothing else; three arms
    produce three lines per post; a probe run leaves every table count unchanged; the file is
    byte-identical when written twice from the same rows
  - **decide nothing.** Do not pick a model, do not change the `canonicalizer` stage, do not
    propose a winner in `CHANGELOG.md`. Record the gate counts, the per-arm cost and the
    output path. Which configuration is better is a later brainstorming session
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, both ruff
  checks pass, `eval/probes/<snapshot>_<date>.jsonl` is committed with three lines per gate
  post, and `CHANGELOG.md` holds the gate counts and the per-arm cost.

- [x] **[phase 0]** The test database is dropped and recreated every session (ADR-075).
  - `tests/conftest.py`, fixture `test_database_url`: replace the `SELECT 1 FROM
    pg_database` check and the conditional `CREATE DATABASE` with two unconditional
    statements on the same AUTOCOMMIT maintenance connection:
    `DROP DATABASE IF EXISTS "<name>" WITH (FORCE)`, then `CREATE DATABASE "<name>"` —
    the same pair `migrated_database_url` in `tests/test_schema.py` uses
  - nothing else in the fixture changes: the name stays `f"{settings.postgres_db}_test"`,
    the skip when Postgres is unreachable keeps its message, and the schema is still
    built with `CREATE EXTENSION IF NOT EXISTS vector` and `Base.metadata.create_all`.
    No teardown: the database is left behind after the run
  - bring the fixture's docstring and the module docstring of `tests/conftest.py` in
    line: the database is recreated every session, not "created on demand", and say why
    in one sentence (`create_all` never alters an existing table)
  - no new test, and nothing under `src/` changes. `tests/test_schema.py` is not touched
  - `CHANGELOG.md`: one entry with the test count and the suite time before and after,
    against ADR-075's 0.1s estimate
  **Done when:** all four checks of `CLAUDE.md` pass, and this proof is run once and
  recorded in the `CHANGELOG.md` entry: `ALTER TABLE facet_values DROP COLUMN label_en`
  on the existing `meshbowl_test`, then `uv run pytest` is green with no manual step and
  the column is back afterwards.

- [x] **[phase 3]** `canon run` keeps a sliding window of calls, and an entity's display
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

- [x] **[phase 3]** A tag candidate's label and justification ignore write order (ADR-077,
  amends ADR-076). Design: `docs/epics/canonicalizer.md`, "Tag proposals", and the four
  ADR-077 rows of "Testing". No real model call is made for this item.
  - `_write_proposals` in `pipeline/canon.py`: in the upsert, replace the two `coalesce`
    expressions. While `tag_candidates.status` is `pending`, set `proposed_label_ru` to
    `LEAST(tag_candidates.proposed_label_ru, excluded.proposed_label_ru)`, both sides
    `COLLATE "C"`, and `justification_ru` the same way. For any other status keep the
    stored value. `last_seen_at` and `updated_at` move as they do today
  - fix the function's docstring: it says a recorded label is never overwritten
  - `_Proposals.add` in `pipeline/canonicalizer.py` is not touched. `pipeline/probe.py`
    and `canon export` are not touched. No migration
  - tests: the four rows the design adds to "Testing"
  - `CHANGELOG.md`: one entry with the new test count
  - **Done when:** the four tests pass; the existing "Counts do not drift", "A decided
    candidate survives" and "Finish order does not reach the export" tests pass unchanged;
    `uv run pytest`, `uv run mypy src/meshbowl`, `uv run ruff check .` and
    `uv run ruff format --check .` all pass

- [x] **[phase 3]** The prompt drops the channel's own promotion links, and rule 9 covers
  the signature (ADR-078). Design: `docs/epics/canonicalizer.md`, section "Channel identity".
  - `CanonPost` in `pipeline/canonicalizer.py` gains `own_usernames: tuple[str, ...] = ()`:
    the canonical username and every alias from `channel_aliases`. `pipeline/canon.py` and
    `pipeline/probe.py` fill it where they build `CanonPost`. `canonicalizer.py` still
    imports nothing from `meshbowl.db`
  - `build_user_prompt` drops, before the `Links:` block: a `t.me` / `telegram.me` link
    whose first path segment (after an optional `s/`) is one of `own_usernames`,
    case-insensitive, root or post; any link to `t.me/+…` or `t.me/joinchat/…`; any link to
    `t.me/boost/…`. `http` and `https`, with or without `www.`. The order of the remaining
    links is kept. No links left: the `Links:` block is omitted
  - `posts.links`, the post text and `content_sha256` are not touched
  - rule 9 in the English rules, after rule 8, with this meaning: a subscribe footer or a
    channel signature is not part of the news; do not name the publishing channel as the
    actor because it published the post; when the post speaks in the first person about its
    own organisation, name that organisation. Rules 1 to 8 are not changed
  - tests in `tests/test_canonicalizer.py`: each dropped kind is absent from the user part
    (own root, own post, `/s/` form, an alias, different letter case, `+` invite,
    `joinchat`, boost); a link to another channel and an external link stay, in order; a
    post whose links are all dropped has no `Links:` header; the post text is still there
    byte for byte; the system prompt contains rule 9 and still no Cyrillic
  - **fixture run** against `fixture_2026-09-21_2026-09-24` in a fresh scratch schema with
    a new name. Compare with the last fixture run recorded in `CHANGELOG.md`. **Stop and
    report, do not tune,** if the verified share is under 50%, items fall outside 12 to
    20, or any item has an empty `domain` array
  - only when the fixture run passes: **one cold run of the whole frozen corpus** into a
    fresh scratch schema `canon_v3`, `--max-usd 0.50`, then a second pass for failed calls.
    Record in `CHANGELOG.md` against `canon_v2` (1,566 items, 92.7% verified, 35.2%
    `domain=other`, $0.1308): cost, items, empty posts, verified share, `domain=other`,
    cached input share, failures, and the number of prompts that still hold an own-channel,
    invite or boost link (must be 0)
  - from a `canon export` of `canon_v2` and of `canon_v3`, count the sentences that name
    their own channel, per channel, and list them in `CHANGELOG.md`. The two known wrong
    ones are `exploitex` («канал @exploitex опубликовал…») and `whackdoor` («канал «Бэкдор»
    опубликовал…»), seen in `canon_v1`
  - **stop and report, do not tune the wording,** if `canon_v3` has fewer than 1,490 items
    (5% under `canon_v2`) or a verified share under 90%, or if a sentence still presents
    `exploitex` or `whackdoor` as the actor
  **Done when:** `uv run pytest` is green, `uv run mypy src/meshbowl` exits 0, both ruff
  checks pass, the fixture run passes its stop rule, and the `canon_v3` numbers and the
  own-channel sentence counts are in `CHANGELOG.md`.

- [x] [phase 3] `llm_call_failed` logs the attempts actually made (ADR-080). In
  `OpenRouterProvider.complete` (`src/meshbowl/llm/openrouter.py`) the `llm_call_failed`
  line passes `attempts=MAX_ATTEMPTS`; pass the number of attempts the loop really made.
  Done when:
  - a call that fails on a non-retryable error (a truncated response, ADR-070) logs
    `attempts=1`, and a test asserts it;
  - a call that fails after every retry logs `attempts=3`, and a test asserts it;
  - the four checks in `CLAUDE.md` pass, and `CHANGELOG.md` has the entry.

- [x] [phase 3] The dry-run output estimate is the measured mean (ADR-079). Measure the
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

- [x] [phase 3] `canon run` charges every paid call (ADR-087, amends ADR-066). In
  `Canonicalize._absorb` (`src/meshbowl/pipeline/canon.py`) move the
  `self._budget.charge(result.cost_usd)` block, with its `BudgetExceeded` handling, to
  right after `record_calls`, ahead of the `result.ok` and `answer.ok` checks. The calls
  dropped by `_discard` stay uncharged (ADR-076). Done when:
  - a failed call with a non-zero `cost_usd` adds to `report.cost_usd`, and a test
    asserts it;
  - a call whose answer is rejected adds to `report.cost_usd`, and a test asserts it;
  - failed calls alone can cross `--max-usd` and stop the run with `budget_exceeded`,
    and a test asserts it;
  - a cache hit still costs zero;
  - the four checks in `CLAUDE.md` pass, and `CHANGELOG.md` has the entry.

- [x] **[phase 2]** `corpus load` writes the aliases of its channels from the seed file
  (ADR-093). Design: `docs/epics/frozen-corpus.md`, section `load`, "Aliases".
  - `load_snapshot` in `pipeline/corpus.py` gains `seeds: Sequence[SeedChannel] | None =
    None`, read with `load_seed_channels()` when `None`, as `Capture` does
  - two passes: every channel found in `posts.jsonl` is resolved and its posts upserted as
    today; then, for each of those channels, every alias the seeds list under that
    canonical username is filed through the collector's alias writer. Nothing else is
    taken from the seeds: no title, no subscriber count, no channel the snapshot lacks
  - an alias already filed under the same channel is left alone
  - a clash raises an error: the alias is the username of another channel row, or is
    filed under a different channel. `corpus load` prints a message naming the alias, the
    channel the seed file gives it to and the channel that holds it, exits non-zero and
    commits nothing, posts included. A missing or unparsable seed file fails the same way
  - `LoadReport` gains the aliases the snapshot's channels hold and the aliases this load
    created; the output line of `cmd_corpus_load` ends with e.g. `aliases: 2 (0 created)`
  - the same with and without `--schema`; `seed-channels` is not changed
  - tests: injected seeds file an alias, and a second load creates none; each of the two
    clash kinds raises and leaves no post and no alias behind; a seed for a channel the
    snapshot lacks creates no channel; a load of `2026-09-14_2026-09-27` with the committed
    seed file leaves `d_code` under `kod_ru` and `zadrot` under `remedia`; after that load,
    the prompts built for all posts are equal before and after a full `seed_channels` on
    the same database; the existing load tests pass unchanged
  - docs: drop "designed, not built yet" from the "Aliases" heading in
    `docs/epics/frozen-corpus.md`; in `docs/epics/canonicalizer.md`, the sentence that
    says a load into a scratch schema writes no aliases gains "until ADR-093"
  **Done when:** the four checks of `CLAUDE.md` pass, and `corpus load
  2026-09-14_2026-09-27 --schema <fresh name>` prints `aliases: 2 (2 created)` with no
  other step run before it. `CHANGELOG.md` carries the entry and the test count.

- [x] **[phase 3]** `canon run` also prints the totals of the whole schema (ADR-090).
  - after the pass line, `_print_canon` in `cli.py` prints one more line, read from the
    schema the run wrote to: all items in `news`, the verified share and the
    `domain=other` share, e.g. `schema total: 1575 items, 93.2% verified, domain=other 37.0%`
  - verified = items whose `fragment` is not null, over all items — the same meaning
    `fragment_verified_share` has (ADR-071); `domain=other` is counted the way
    `domain_other_items` counts it for one pass
  - the totals cover the whole schema even under `--channel` or `--limit`, and the label
    says so
  - the pass line, `CanonReport.posts` and the per-pass cost stay as they are; a cache hit
    is still a post of this pass
  - not printed on `--dry-run`; an empty schema prints zeros, never divides by zero
  - tests with `FakeProvider`: a second pass that only replays from the cache prints the
    same totals as the first; a `--channel` run over one of two canonicalized channels
    prints the totals of both
  **Done when:** the four checks of `CLAUDE.md` pass, and a second `canon run` on the
  fixture snapshot prints schema totals equal to a `SELECT` over `news`. `CHANGELOG.md`
  carries the entry and the test count.

- [x] **[phase 3]** A post with an unverified quote gets a second try on DeepSeek V4.1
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

- [x] **[phase 3]** Measure cheaper endpoints for the second try (ADR-096). Only after the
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
  **Status 2026-10-04:** measured, the table is in `CHANGELOG.md`. The owner chose to stay
  on DeepInfra.

- [x] **[phase 4]** Copy two library skills into the project (ADR-105). Copy each folder
  whole: `~/.claude/skills-archive/python-testing-patterns/` to
  `.claude/skills/python-testing-patterns/`, and
  `~/.claude/skills-archive/similarity-search-patterns/` to
  `.claude/skills/similarity-search-patterns/`. No line in `CLAUDE.md`: both descriptions
  say when to use them.
  **Done when:** both folders are in `.claude/skills/` with their `SKILL.md` and are
  committed; a new session in the project then lists them.

- [x] **[phase 4]** Build `embed run` (ADR-100, ADR-101, ADR-102, ADR-103, ADR-104). Design:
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

- [x] **[phase 4]** Embed the frozen corpus and measure soundness (ADR-099, ADR-104). Only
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

- [x] **[phase 4]** Run one live channel end to end in `public` (ADR-099). Only after the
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

- [x] **[phase 1]** A sweep records the gap it leaves, and later sweeps close it (ADR-106,
  ADR-107, ADR-108, ADR-109). Design: `docs/epics/sweep-gap.md`. No live request in this
  item.
  - migration `0004` and the model for `channel_gaps`, as in the design, section "What is
    stored": the six columns, the check `before_msg_id > floor_msg_id`, the index on
    `channel_id`, both declared in `db/models.py` (ADR-056)
  - `collect_channel`, pass 1: the three endings and the three conditions that open a gap,
    section "Pass 1". Existing rows are never changed by a new cut (ADR-107)
  - `collect_channel`, pass 2: runs unless the source stopped pass 1; newest gap first; the
    table of section "Pass 2" decides each page; `--pages` bounds each pass (ADR-108)
  - the stalled count and the abandon at 3, section "A gap that cannot close" (ADR-109)
  - `ChannelResult`, the sweep line, the last line, the three log events and the exit
    code, section "What the operator sees"; the `--pages` help text says "each pass"
  - the docstring of `collect_channel` describes the two passes
  - tests 1 to 23 of the design, section "Testing", with the fake adapter of
    `tests/test_collector.py`
  - `CHANGELOG.md`: the entry with the new test count
  **Done when:** tests 1 to 23 exist and pass, and the four checks of `CLAUDE.md` pass.

- [x] **[phase 1]** Live check of the gap repair on `yandex` in `public` (ADR-106). Only
  after the item above is closed. Steps: the design, section "Live check".
  - `alembic upgrade head`
  - plain `sweep --channel yandex`, repeated until its line says `gap closed`
  - **stop and report** if the gap is not closed after five runs. Do not raise `--pages`
  - `corpus capture --channel yandex --from 2026-09-28 --to <the last complete UTC day>`
  - compare: every message id of the snapshot's `posts.jsonl` is in `public.posts` for
    `yandex`. **Stop and report** any missing id, with the ids
  - delete the snapshot directory; it is not committed
  - record in `CHANGELOG.md`: the number of sweep runs, pages and new posts, the number of
    ids compared, and the first and last post date now stored for `yandex`
  **Done when:** the line said `gap closed` within five runs, `channel_gaps` has no row for
  `yandex`, no snapshot id is missing from `public.posts`, and the numbers are in
  `CHANGELOG.md`.

- [x] **[phase 3]** A translated sentence starts the second try (ADR-110). Design:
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

- [x] **[phase 3]** Rule 3 names Russian, and the corpus is canonicalized again into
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

- [x] **[phase 3]** The live `kod_ru` items of `public` move to the new prompt (ADR-112).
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

- [x] **[phase 0]** The unused column `channels.backfilled_to_msg_id` is removed (ADR-117).
  - `db/models.py`: delete the column from `Channel`
  - migration `0005` drops the column; its downgrade adds it back as a nullable
    `BigInteger`. `0001` is not edited
  - before the upgrade, count the rows of `public.channels` where the column is not null.
    **Stop and report** if the count is not 0
  - `alembic upgrade head` on `public`. A schema made by `corpus load --schema` is built
    from the models and is not migrated: the old ones keep the column, and nothing reads it
  - `docs/epics/sweep-gap.md`: the two sentences that name the column, in "What is stored"
    and in "Out of scope", say that ADR-117 removed it. The decision log is not rewritten
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0005`, and `CHANGELOG.md` has the
  entry.

- [x] **[phase 1]** A sweep commits after each channel (ADR-118).
  - `Collector.sweep`: commit the session after each `collect_channel` returns, before the
    next channel starts. `collect_channel` itself does not commit, so the posts, the
    `fetch_log` rows and the gap rows of one channel still commit together
  - an exception is not caught. It still stops the sweep and reaches the caller, and
    `session_scope` then rolls back only the channel it happened in
  - the Redis daily budget is not changed: the requests of the lost channel stay counted
  - test with the fake adapter: three channels, and the second raises an exception that is
    not `FetchFailed`, `CircuitOpen` or `BudgetExhausted`. After it the posts and the
    `fetch_log` rows of the first channel are stored, nothing of the second is, the third
    was never requested, and the exception reached the caller
  - `docs/epics/sweep-gap.md`: the section "Transaction" says that a sweep commits once per
    channel and what an exception now loses; "Out of scope" loses "No change to the one
    commit per sweep"
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 1]** An HTTP status other than 200, 429 and 403 is a failed fetch for the
  collector (ADR-119).
  - `Collector._fetch`: a page whose status is not 200 and that carries no throttle signal
    is handled like `FetchFailed`. Its `fetch_log` row is written once, `result.error` is
    its `HTTP <status>` text, and `None` is returned. It is not stored as a page, and
    `result.pages` does not count it
  - so pass 1 ends as stopped by the source and pass 2 does not run after it; in pass 2 the
    gap's cursor and `stalled` stay as they were; the sweep exits 1
  - 429 and 403 are not changed: they carry a throttle signal. The adapter, the breaker and
    `corpus capture` are not changed
  - the comment in `_collect_new_posts` that says an HTTP error status stops the pass
    through the missing cursor is corrected
  - tests with the fake adapter: a 500 on the first page of pass 1 gives the error
    `HTTP 500`, one `fetch_log` row and no gap; a 500 on the second page of pass 1 opens
    the gap from the last good cursor; a 500 on the page of pass 2, three sweeps in a row,
    leaves the gap in place with `stalled` at 0; a sweep with such a channel reports it as
    failed
  - `docs/epics/sweep-gap.md`: "Stopped by the source" in pass 1, and the sentence of pass 2
    on what ends the pass with nothing changed, both name an HTTP error status next to the
    failed fetch
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 3]** `canon run` counts the posts that keep items of an earlier run
  (ADR-120).
  - `Canonicalize`: when the first call of a post fails, or its answer is rejected, and the
    post already has `news` rows, count the post in a new number of `CanonReport` and log
    `canon_old_items_kept` at warning with the post id. The old items stay, as today
  - `_print_canon`: when the number is above 0, one more line after the `second try` line:
    `3 posts keep items of an earlier run`, or `1 post keeps items of an earlier run`
  - the number can only be above 0 with `--refresh`: a plain run has no post with `news`
    rows in scope. `--dry-run` is not changed
  - a failed second call is not counted: that post is written with its first answer
  - tests with `FakeProvider`: `--refresh` on a post with items whose call fails counts 1,
    leaves the items as they were and prints the line; the same with a rejected answer; a
    failed call on a post with no items counts 0 and prints no such line
  - `docs/epics/canonicalizer.md`, section "Re-running": one or two sentences on the count
    and the line
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 3]** The three unbuilt stages are marked as placeholders in
  `configs/models.yaml` (ADR-113).
  - one comment above `dedup_arbiter` that covers `dedup_arbiter`, `editor` and
    `channel_profiler`: their model `deepseek/deepseek-v4-flash-0731` is a placeholder from
    before ADR-069, and each stage picks its model by measurement when it is built
  - no value in the file changes, and no test changes
  **Done when:** the four checks of `CLAUDE.md` pass, the change to the file is comment
  lines only, and `CHANGELOG.md` has the entry.

- [x] **[phase 3]** The `deepseek/deepseek-v4-flash-0731` price row says that it matches no
  pinned endpoint (ADR-115).
  - a comment on that row in the `prices:` block of `configs/models.yaml`: 0.01 / 1.28
    matches neither endpoint its stages pin — DeepInfra 0.06 / 0.18, OpenInference
    0.0198 / 1.664, read live on 2026-10-04 — and the row must be verified again before a
    stage uses it
  - the numbers of the row stay, and no test changes
  **Done when:** the four checks of `CLAUDE.md` pass, the change to the file is comment
  lines only, and `CHANGELOG.md` has the entry.

- [x] **[phase 1]** The sweep line names no alias for a channel that no page named
  (ADR-121).
  - `_print_sweep` in `cli.py`: add ` (as <requested>)` only when `canonical` is set and
    differs from `requested`. With `canonical` `None` the line starts with the requested
    name alone
  - tests in `tests/test_collector.py`, next to the existing `_print_sweep` test: a
    `ChannelResult` with `requested="provod"`, no `canonical` and an error prints a line
    that starts with `provod: 0 page(s)` and holds no `(as`; a result whose `canonical`
    differs from `requested` still prints ` (as <requested>)`
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 3]** `canon run` counts the second calls that failed (ADR-124).
  - `Canonicalize` in `pipeline/canon.py`: when the second call of a post fails, count it in
    a new number of `CanonReport`. The post is written with its first answer and
    `canon_second_call_failed` is logged, both as today
  - a second call that succeeded and whose answer was rejected or lost is not counted
  - `_print_canon`: when the number is above 0, one more line after the `second try` line:
    `17 second calls failed`, or `1 second call failed`
  - the scope does not change: a plain run does not try such a post again, `--refresh`
    does. `--dry-run` is not changed. The number of ADR-120 keeps its meaning
  - tests with `FakeProvider`: a failed second call counts 1, writes the first answer and
    prints the line; a second answer that is rejected counts 0; a run with no second call
    prints no such line
  - `docs/epics/canonicalizer.md`, section "The second try (ADR-094)": one or two sentences
    on the count and the line
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 5]** The comment above `dedup_arbiter` names Jev as a candidate (ADR-122).
  - `configs/models.yaml`: the comment block above `dedup_arbiter` gains one line. It says
    Jev is a candidate to measure for `dedup_arbiter` when the arbiter is built (ADR-122)
  - no model, provider or other value of the file changes
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 3]** Keywords in the canon run, and the old axes leave the prompt (ADR-125,
  ADR-126, ADR-127, ADR-128). Design: `docs/epics/keywords-and-groups.md`, "Step 1 —
  keywords in the canon run", without its part "The corpus run, `canon_v6`".
  - `_INSTRUCTIONS` in `pipeline/canonicalizer.py` gains rule 10 in the wording of the
    epic, word for word; rules 1 to 9 stay as they are
  - `NEWS_SCHEMA`: `domain` and `industry` leave the properties, the `required` list and
    the axis list of `proposed_tags`; `keywords`, an array of strings with no limit, joins;
    `entities` and `keywords` join `required`
  - `AXIS_KEYS` is `event_type` and `geo`. The constants, fields and report lines that
    serve only the two old axes go: `NewsItem.domains`, `domain_other_share` in
    `CanonReport` and `SchemaTotals`, their text in `_print_canon`
  - `parse_items`: the five steps of "What code does with the keywords of one item", each
    drop with its own counter in `CanonCounters`
  - the keyword check and its place in the second try, in `_owed_second_try` and
    `_accepted` of `pipeline/canon.py`, as in "The keyword check and the second try"
  - tables `keywords` and `news_keywords` in `db/models.py` and a new migration `0006`, as
    in "Tables"; `replace_news` writes them with one insert and one select per post
  - `canon export` gains `keywords` per item, in stored order
  - the pass output of `canon run`, as in "Storage, export, report"
  - `configs/facets.yaml` loses `domain`, `industry` and the `domain` aliases. `FACET_KEYS`
    and the check `ck_facets_key` do not change in this item
  - `alembic upgrade head` on `public`. No `canon run` on `public` in this item
  - tests: the list under "Testing", "Step 1". The tests and fixtures that name the old
    axes are rewritten for `event_type` and `geo`
  - `docs/epics/canonicalizer.md`: the sections "The prompt", "The output schema", "Facets:
    the gate and the fallbacks", "Errors and edge cases" and "Testing" say what is built
    now, and point to the new epic for keywords
  - no line in `PLAN.md`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0006`, and `CHANGELOG.md` has the
  entry with the test count.

- [x] **[phase 3]** The corpus is canonicalized into `canon_v6` (ADR-127, ADR-128). Only
  after the item above. Design: `docs/epics/keywords-and-groups.md`, "The corpus run,
  `canon_v6`".
  - the five numbered steps of that section, in order
  - record in `CHANGELOG.md`, and as a "Measured" paragraph under that section of the epic,
    against `canon_v5` (1,571 items, 100.0% verified, 425 empty answers, 102 posts tried
    again, no failed second call, 2.46 names per item, 261 output tokens a first call,
    medians 0.83 and 0.22): every number the section lists
  - set `ESTIMATED_OUTPUT_TOKENS_PER_POST` to the new mean, rounded to 10, with the source
    and the date in its comment (ADR-079)
  - **stop and report, do not tune,** when one of the seven stop rules of the section is
    true. Nothing else has a bound
  **Done when:** the four checks of `CLAUDE.md` pass, the `canon_v6` numbers are in
  `CHANGELOG.md` and in the epic, and no stop rule fired.

- [x] **[phase 3]** Build `keywords build` (ADR-129). Only after the first item. Design:
  `docs/epics/keywords-and-groups.md`, "Step 2 — groups", "Tables", "Settings" and "Errors
  and edge cases".
  - `src/meshbowl/pipeline/keywords.py`: the nine steps of "What a build does", the three
    checks, the function of "An item's groups", and `--sweep`. The parts that compute take
    arrays and need no database
  - `cli.py`: `keywords build [--schema NAME] [--max-usd X] [--sweep]`, wired like
    `embed run`, with the report of "The report" and the exit codes of "The checks"
  - tables `keyword_groups` and `keyword_group_members` in `db/models.py` and a new
    migration `0007`
  - `configs/keywords.yaml` as in "Settings"; the stage `group_namer` in
    `configs/models.yaml`; `scikit-learn` named in the `embed` extra of `pyproject.toml`
  - `Embedder.embed` gains an optional instruction. `embed run` passes none, and its
    vectors do not change
  - the naming call goes through the cached provider, gets an `llm_calls` row and counts
    against `--max-usd`
  - tests: the list under "Testing", "Step 2", and the one real-model test behind the
    marker `model`
  - `alembic upgrade head` on `public`. No `keywords build` on `public` in this item
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run pytest -m model` passes,
  `public` is at `0007`, and `CHANGELOG.md` has the entry with the test count.

- [x] **[phase 3]** The groups of `canon_v6` are measured and shown to the owner (ADR-129,
  ADR-130). Only after the two items above are closed with no stop rule fired. Design:
  `docs/epics/keywords-and-groups.md`, "The owner's look".
  - `keywords build --schema canon_v6 --sweep`; put the cut with the most groups into
    `configs/keywords.yaml` with the date; then `keywords build --schema canon_v6`
  - **stop and report, do not tune,** when one of the three stop rules of "Stop and report,
    do not tune" is true
  - record in `CHANGELOG.md`: the sweep table, the report of the build, the measures of
    "Recorded, with no bar", and how each part of the file was computed
  - write `eval/groups/canon_v6_<date>.md` with the six parts of "The file", by a throwaway
    script that is not committed
  - **then this item waits for the owner.** It stays unticked until the owner has read the
    file and said yes or no. The next item does not start before a yes
  **Done when:** the file is committed, the numbers are in `CHANGELOG.md`, no stop rule
  fired, and the owner has answered.
  **Status, 2026-10-06:** the file is `eval/groups/canon_v6_2026-10-06.md`, the numbers are
  in `CHANGELOG.md`, and no stop rule fired. The owner said yes on 2026-10-06.

- [x] **[phase 3]** After the owner's yes: the old axes are deleted, and `kod_ru` gets
  keywords and groups (ADR-131). Only after a yes on the item above. Design:
  `docs/epics/keywords-and-groups.md`, "Step 3 — after the yes".
  - migration `0008` deletes the `facets` rows `domain` and `industry`; their values,
    aliases, item assignments and proposals go by cascade. It narrows `ck_facets_key`, and
    `FACET_KEYS` in `db/models.py` follows. The downgrade creates the two rows again, empty
  - before the upgrade, count in `public` the rows that will go, per table, and record them
  - `alembic upgrade head` on `public`, then `canon run --channel kod_ru --refresh
    --max-usd 0.25`, `embed run` and `keywords build`, all in `public`. Never without
    `--channel kod_ru`: the other 13 channels of `public` are not canonicalized and stay so
    (ADR-099). If the run reports a failed call, the same `canon run` again
  - a failed check of `keywords build` on `public` is recorded and is not a stop: 164 items
    of one channel are too few for groups
  - `docs/epics/canonicalizer.md`, the comment on `Topic.facet_filter` and any other text
    that still names the old axes as live are brought up to date. The decision log is not
    rewritten
  - record in `CHANGELOG.md`: the deleted rows, items before and after, keywords per item,
    second tries by reason, cost, and the report of the build
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0008`, the last `canon run` reports
  no failed call, every item of `public` has a vector, and the numbers are in
  `CHANGELOG.md`.

- [x] **[phase 3]** `canon run` prints the drop counts of the keywords (ADR-139). It
  waits on no other item.
  - `_print_canon` in `cli.py`: one more line directly after the `keywords:` line, always
    in a run that is not a dry run:
    `keyword drops: <n> empty, <n> too long, <n> repeated, <n> names, <n> over the cap`,
    read from `keywords_empty`, `keywords_too_long`, `keywords_repeated`, `keywords_named`
    and `keywords_over_cap` of `report.counters`
  - nothing is stored, and a dry run prints no such line
  - tests in `tests/test_canon.py`: the line with five numbers set by hand, the line with
    all five at 0, and no line in a dry run
  - `docs/epics/keywords-and-groups.md` names the line where it lists what the canon run
    reports
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [x] **[phase 3]** The tests of `keywords build` run without the `embed` extra (ADR-141).
  It waits on no other item.
  - `pyproject.toml`: `scikit-learn>=1.4` also in the `dev` dependency group, with a
    comment that says why; the line in the `embed` extra stays. `uv lock` brings `uv.lock`
    up to date
  - `tests/test_keywords.py`: the `pytest.importorskip` of `sklearn` is removed, and the
    last paragraph of the module docstring follows
  - `docs/epics/keywords-and-groups.md`: the line "The tests of the build need
    `scikit-learn`" says that the `dev` group brings it
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run pytest` reports no skipped
  test of `tests/test_keywords.py`, and `CHANGELOG.md` has the entry with the test count.

- [x] **[phase 3]** `canon probe` lines carry the keywords of each item (ADR-142). It
  waits on no other item.
  - `pipeline/probe.py`: `_item` adds `"keywords"`, the keywords of the parsed item in the
    order the model wrote them; `baseline_answers` adds `"keywords"` from
    `keywords_by_news`, and an item with no keyword gets an empty list
  - the docstring of `_item` says that keywords keep the written order, where facets and
    entities are sorted
  - `eval/probes/2026-09-14_2026-09-27_2026-10-04.jsonl` is not rewritten, and this item
    runs no `canon probe` and calls no model
  - tests in `tests/test_probe.py`: an arm line and a baseline line carry the keywords in
    the written order, and an item with none carries `[]`
  - `docs/epics/canonicalizer.md` names `keywords` where it describes a probe line, if it
    lists the keys of an item
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [x] **[phase 3]** `keywords build` gains parents and the merge of groups with one name
  (ADR-134, ADR-135, ADR-136). Only after the item above, because its migration follows
  `0008`. Design: `docs/epics/keywords-and-groups.md`, "Step 4": "What a build does after
  the names", "The judge", "Tables and settings", "The report", "Errors and edge cases of
  this step".
  - `src/meshbowl/pipeline/keywords.py`: the write of step 7 also deletes every row of
    `keyword_parents`; then steps 9 to 14. The parts that compute take arrays and need no
    database: the proposals, the keep rule of step 11, the merge of step 12
  - `db/models.py`: the table `keyword_parents` and `keyword_groups.parent_id`, nullable,
    set to null when the parent is deleted; a new migration `0009`
  - `configs/keywords.yaml`: the block `parents:` with `cut: 0.815` and
    `judge_keywords: 10`. The settings fail to load when `parents.cut` is not above
    `groups.cut`
  - `configs/models.yaml`: the price row of `google/gemini-3.8-flash`, 0.75 in and 3.75
    out, and the stage `group_judge` with the settings of "The judge". The instruction and
    the input are word for word those of the epic
  - the judge calls go through the cached provider, get an `llm_calls` row with
    `ref_table='keyword_parents'` and no `ref_id`, and count against `--max-usd`. At the
    ceiling no judge call starts
  - `cli.py`: the two lines of "The report", the two lines for proposals that were not
    judged, and exit code 1 for a failed judge call or a proposal the ceiling left unasked
  - no filter function and no `item_parents`: phase 6 builds them (ADR-137)
  - tests: the list under "Testing of this step". No test calls a real model, and this
    item makes no model call at all
  - `alembic upgrade head` on `public`. No `keywords build` on `public` in this item
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run alembic check` exits 0,
  `public` is at `0009`, and `CHANGELOG.md` has the entry with the test count.

- [x] **[phase 3]** The parents of `canon_v6` are built and written down for the owner
  (ADR-134, ADR-135, ADR-136). Only after the item above. Design:
  `docs/epics/keywords-and-groups.md`, "The run on `canon_v6` and the file".
  - before any command that can call a model: clear `OPENROUTER_API_KEY` in the same
    shell call and check that the key ends with `8c8`, as `CLAUDE.md` says (ADR-138)
  - `canon_v6` was made before migration `0009`: a throwaway script runs the statements
    of that migration in it, with the search path of the schema
  - `keywords build --schema canon_v6 --max-usd 0.50`, once
  - **stop and report, do not tune,** when one of the six stop rules of "Stop and report,
    do not tune" in that section is true. The item then stays unticked and says which rule
  - record in `CHANGELOG.md`: the report of the build, the numbers of "Recorded with no
    bar", and how each part of the file was computed
  - write `eval/groups/canon_v6_<date>_parents.md` with the five parts of that section, by
    a throwaway script that is not committed
  - there is no yes-or-no gate: the owner reads the file later, and notes go to
    `## Discovered`
  **Done when:** the file is committed, the numbers are in `CHANGELOG.md`, and no stop
  rule fired.

- [x] **[phase 3]** A word of a keyword in two scripts is repaired or dropped (ADR-143).
  It waits on no other item. Design: `docs/epics/keywords-and-groups.md`, "Mixed words".
  - `normalize_keyword` in `pipeline/canonicalizer.py`: the repair is the last part of the
    normal form. The word, the mixed word, the rule of the smaller script, the tie and the
    two parts of the letter table are those of the section, letter for letter
  - `_parse_keywords`: a keyword that still holds a mixed word is dropped, after "empty or
    long" and before "repeats"
  - `CanonCounters` gains two counts, summed like the others: keywords dropped as mixed,
    and keywords the repair changed. A keyword is counted as repaired when the repair
    changed its text, whatever a later step does with it
  - `_print_canon` in `cli.py`: the line becomes
    `keyword drops: <n> empty, <n> too long, <n> mixed, <n> repeated, <n> names, <n> over the cap; <n> repaired`
  - a mixed keyword starts no second call, and `_check_keywords` is not changed
  - tests: those of "Testing", "Mixed words (ADR-143)" in the epic, and the tests of the
    `keyword drops:` line of ADR-139 follow the new line
  - the epic: the section loses "Designed, not built", the numbered steps of "What code
    does with the keywords of one item" hold the repair and the new drop, and the row of
    "Errors and edge cases" loses "Designed"
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [x] **[phase 3]** The replay that proves the fix for mixed words (ADR-143, ADR-144). Only
  after the item above. Design: `docs/epics/keywords-and-groups.md`, "Mixed words", "The
  corpus".
  - the key is checked in the same shell call as each command: it ends with `8c8` (ADR-138)
  - the three commands of that section, in order, into the new scratch schema
    `adr143_check`. No `embed run`, no `keywords build`, and `canon_v6` is not written to
  - **stop and report, do not tune,** when `canon run` stops at the ceiling of $0.05, or
    when `adr143_check.llm_calls` holds a call that was paid for. Never run it again with
    a higher ceiling
  - compare `adr143_check` with `canon_v6`, item by item, by channel, `msg_id` and `idx`,
    with a throwaway script that is not committed: the same items, and every difference
    in the keywords of an item is one of the 16 keywords of the table in the section.
    **Stop and report** any other difference, with the post and the two keyword lists
  - record in `CHANGELOG.md`, and as a "Measured" paragraph under the section of the epic:
    the `keyword drops:` line of the run, the distinct keywords and the uses against the
    expected 2,878 and 9,722, and the items of «связь» and «суд» against 30 and 14
  - the schema `adr143_check` stays
  **Done when:** no stored keyword of `adr143_check` holds a mixed word, «связь» is on 30
  items, the comparison found no other difference, the run paid for no call, the numbers
  are in `CHANGELOG.md` and in the epic, and the four checks of `CLAUDE.md` pass.

- [x] **[phase 3]** A price row holds the price of cached input, and every call stores the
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

- [x] **[phase 3]** The proof on real calls that the table cost equals the bill (ADR-146,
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

- [x] **[phase 3]** A command refuses a scratch schema that is out of date (ADR-148). It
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

- [x] **[phase 3]** The project reads its OpenRouter key from its own variable name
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

- [x] **[phase 3]** A retried call stores the sum of its attempts, in one row (ADR-150). It
  waits on no other item. Design: `docs/epics/llm-layer.md`, "A retried call counts every
  attempt".
  - `llm/openrouter.py`: `complete` sums the tokens and the bills of every counted
    attempt, by "The rule". `cost_usd` is the price of the summed tokens, `billed_usd` is
    null when a counted attempt carried no bill or when there is none, and the result
    carries `paid_attempts`. `content`, `provider`, `status` and `error` stay those of
    the last attempt. The module docstring and the comment on `billed_usd` follow
  - `llm/base.py`: `LLMResult.paid_attempts: int = 1`. The docstrings of `LLMResult` say
    that the tokens and the two costs are sums over the counted attempts
  - `llm/cache.py`: a hit reports `paid_attempts = 0`. The cache file and `CACHE_VERSION`
    do not change
  - `db/models.py`: `LLMCall.paid_attempts`, `Integer`, nullable, with a comment like the
    one on `billed_usd`; a new migration `0011`; `record_calls` in `llm/log.py` writes it
  - `pipeline/canon.py`, `pipeline/keywords.py`, `pipeline/probe.py`, `cli.py` and
    `BilledCheck` are not changed. No report gains a line, and no stored row is rewritten
  - tests: the table of "Testing of this change". The test of the bill of the last
    attempt is replaced by its first row. No test calls a real model, and this item makes
    no model call at all
  - `alembic upgrade head` on `public`, and the one statement of "Scratch schemas" on
    `canon_v6`. No other scratch schema is changed
  - the epic: the section loses "Designed, not built"; "The shapes" gains
    `paid_attempts`; "`llm_calls`", the fourth bullet of "The billed cost", the row "The
    bill of the last attempt" of its testing table, and the table of "Errors and retries"
    say what the section says
  **Done when:** the four checks of `CLAUDE.md` pass, `uv run alembic check` exits 0,
  `public` is at `0011`, `canon_v6.llm_calls` has the column `paid_attempts`, and
  `CHANGELOG.md` has the entry with the test count.

- [x] **[phase 3]** The `qwen/qwen3.7-flash` price row says where it stops being valid
  (ADR-152). It waits on no other item. Facts: `docs/epics/llm-layer.md`, "The price row".
  - `configs/models.yaml`: a comment above the row `qwen/qwen3.7-flash`. It says that the
    row is valid below 32,000 prompt tokens, that Alibaba bills 0.1 / 0.4 with cache read
    0.02 from 32,000 prompt tokens and 0.2 / 0.8 with cache read 0.04 from 256,000, that
    the table holds no such price (ADR-152), and the date of the reading
  - read the three values again on the day of the build from
    `https://openrouter.ai/api/v1/models/qwen/qwen3.7-flash/endpoints`, which calls no
    model: the field `overrides` of the `pricing` of the Alibaba row. A live value that
    differs is the one written, and the paragraph of the epic follows
  - no number of a row, no code and no test changes, and this item makes no model call
  **Done when:** the comment is in the file, the four checks of `CLAUDE.md` pass, and
  `CHANGELOG.md` has the entry.

- [x] **[phase 3]** `canon probe` charges every call of the chunk that crosses the ceiling
  (ADR-153). It waits on no other item.
  - `pipeline/probe.py`: `Probe._charge` adds every result of the chunk to
    `report.billed` and to the budget, also the results after the one that raises
    `BudgetExceeded`. It sets `report.budget_exceeded`, logs `probe_budget_exceeded` once
    for the chunk with the sum after the whole chunk, and returns False, so the run stops
    after that chunk as before. The docstring stays true and needs no new claim
  - the file, the counts of the arms and the place where the run stops are not changed
  - tests, in `tests/test_probe.py`: a run that crosses the ceiling at the first call of
    a chunk has `report.cost_usd` equal to the sum of `cost_usd` of its three arms, and
    its billed check holds every call of the file. No test calls a real model, and this
    item makes no model call at all
  **Done when:** the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry
  with the test count.

- [x] **[phase 3]** The provider of a retried call is the last one that named itself
  (ADR-154). It waits on no other item. Design: `docs/epics/llm-layer.md`, "The provider of
  a retried call".
  - `llm/openrouter.py`: in `complete`, a local `provider`, null at the start, takes
    `attempt.provider` after each attempt that named one, and the result gets it in place
    of `attempt.provider`. `content`, `status` and `error` stay those of the last attempt.
    The module docstring says the rule
  - `llm/base.py`, `llm/cache.py`, `llm/log.py`, `db/models.py`, the three pipelines and
    `cli.py` are not changed. No column, no migration, no statement on a scratch schema,
    and no stored row is rewritten
  - tests: the six rows of "Testing of this change", in `tests/test_llm.py`. No test calls
    a real model, and this item makes no model call at all
  - the epic: the section loses "Designed, not built"; the two sentences named in "The
    text that follows" say the rule
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry with
  the test count.

- [x] **[phase 5]** Every stored page writes its samples to `post_metrics` (ADR-155,
  ADR-156, ADR-157; ADR-158 says what is not built). It waits on no other item. Design:
  `docs/epics/post-metrics.md`; the section names below are its sections.
  - `pipeline/metrics.py`, new: `bucket_for`, `load_reaction_valence` and `write_samples`,
    with the signatures of "The interface". The bucket rule is "Which bucket a sample goes
    to"; the columns are "What a row holds". The insert is
    `ON CONFLICT (post_id, age_bucket) DO NOTHING ... RETURNING id`, and the function
    returns the number of returned rows
  - `load_reaction_valence` reads `reaction_valence` of `configs/ranking.yaml`. It raises
    one error type that names the file when the key is missing, is not a mapping, or holds
    a weight that is not a number
  - `pipeline/collector.py`: `Collector` takes an optional `valence` and loads the table
    when it is built without one. `_store` calls `write_samples` after `upsert_posts`,
    with `captured_at=page.fetched_at`. `ChannelResult.samples` and `SweepReport.samples`
    hold the inserted rows. The docstrings that say views and reactions belong to
    `post_metrics` stay true and now name the writer
  - `pipeline/corpus.py`: `load_snapshot` takes an optional `valence`, loads the table at
    its start without one, and writes the samples of each channel after `upsert_posts`.
    The capture time is "The capture time of a corpus post": the page record of the
    channel whose range holds `published_at`, both ends counted, the latest `fetched_at`
    when several match, and no row when none matches. `LoadReport.samples` and
    `LoadReport.no_capture_time` hold the two counts
  - `db/models.py`: `PostMetric.reactions` is `Mapped[list[dict[str, Any]] | None]`, and
    the comment "Shape is phase 5's call" is replaced by one that names ADR-157. No
    migration, and no statement on a scratch schema
  - `cli.py`: the channel line and the total line of `sweep` get `+N samples`; the line of
    `corpus load` gets `samples: +N`, and `no capture time: M` when M is above 0.
    `cmd_sweep` and `cmd_corpus_load` read the valence table before the adapter and the
    session, and on its error print one line and return 1
  - `docs/epics/frozen-corpus.md`: the `load` section says the load also writes one sample
    per post, and "Not to be confused with" names `post-metrics.md`
  - tests: every row of "Testing" in the epic, in `tests/test_metrics.py` (new),
    `tests/test_collector.py`, `tests/test_corpus.py`, and the CLI test where the other
    command tests are. No test uses the network or calls a model, and this item makes no
    model call at all
  - not in this item: the worker of ADR-030 (ADR-158), any change to `posts`, any limit on
    how late a sample may be
  **Done when:** the four checks of `CLAUDE.md` pass, `CHANGELOG.md` has the entry with
  the test count, and the fixture load test finds 18 rows: 3 in `1h`, 5 in `6h`, 8 in
  `24h`, 2 in `72h`.

- [x] **[phase 5]** `canon_v6` gets the samples of the frozen snapshot (ADR-155). It waits
  on the item above. Design: `docs/epics/post-metrics.md`, "One run on existing data".
  - first, read-only, with a script that is not committed: for every line of
    `eval/corpus/2026-09-14_2026-09-27/posts.jsonl`, compare what `_post_values` gives
    with the stored row of `canon_v6.posts`, every key but `first_seen_at`. Note the
    counts of `canon_v6.posts` with `canonicalized_at`, of `canon_v6.news` and of
    `canon_v6.post_metrics`. Measured 2026-10-07: 0 differences in 19 columns of 1,839
    rows; 1,836; 1,566; 0
  - when one value differs, or `post_metrics` is not empty: do not load. Write the fact to
    `## Discovered`, leave this item unticked, and say in it that it waits for the owner
  - then, once:
    `uv run python -m meshbowl.cli corpus load 2026-09-14_2026-09-27 --schema canon_v6`
  - no other schema is loaded, nothing is deleted, no model is called
  **Done when:** `canon_v6.post_metrics` has 1,839 rows, 157 in `24h` and 1,682 in `72h`,
  with `age_seconds` from 86,400 up; the load line says `samples: +1839` and names no post
  without a capture time; the two noted counts of `posts` and `news` are unchanged; a
  second load says `samples: +0`; and `CHANGELOG.md` has the numbers.

- [x] **[phase 5]** `er_median_30d` and `er_mad_30d` leave `channel_stats` (ADR-162,
  ADR-163). Design in `docs/epics/er-baseline.md`, part 2.
  - migration `0012`: the upgrade counts the rows of `channel_stats` where one of the two
    columns is not null, raises with one line when the count is above 0, and only then
    drops both columns; the downgrade adds both back as nullable `Float`. `0001` is not
    edited
  - `db/models.py`: delete the two fields from `ChannelStat`. Its docstring names two
    readers, the channel classifier and ops monitoring, and says that the ranker computes
    the ER baseline from `post_metrics` inside the sample cut-off (ADR-162)
  - `tests/test_schema.py`, two new tests, each on a fresh database: after `0012` the table
    has neither column, and after a downgrade to `0011` it has both, nullable; with one
    row that has a value in `er_median_30d`, the upgrade to `0012` raises, and the two
    columns and the row are still there
  - `alembic upgrade head` on `public`. A schema made by `corpus load --schema` is built
    from the models and is not migrated: the 16 old ones keep the two columns, and nothing
    reads them. No statement is run in them
  - not built here: ranker code, a baseline function, any other column of
    `channel_stats`, any change of `configs/ranking.yaml`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0012`, the two column names are in
  no file of `src/` but the migrations `0001` and `0012`, and `CHANGELOG.md` has the entry.

- [x] **[phase 5]** Copy two library skills into the project (ADR-176). Copy each folder
  whole: `~/.claude/skills-archive/advanced-evaluation/` to
  `.claude/skills/advanced-evaluation/`, and `~/.claude/skills-archive/llm-evaluation/` to
  `.claude/skills/llm-evaluation/`. The line for `llm-evaluation` is in `CLAUDE.md`
  already. `agent-evals` is not copied: it waits for phase 7.
  **Done when:** both folders are in `.claude/skills/` with their `SKILL.md` and are
  committed; a new session in the project then lists them.

- [x] **[phase 5]** Signals, the sample of round 1 and `cluster label` (ADR-164, ADR-165,
  ADR-166, ADR-167). Sections "Signals" and "Step 1 — labels", without round 2.
  - `src/meshbowl/pipeline/clusterer.py`: pairs as "Words used here" defines them; the
    `forward` signal and the three link signals, with the three cases where a link does not
    count; the strata of round 1 and the order inside a stratum; reading and appending the
    gold file. Pure functions; the database stays at the edge
  - `configs/clustering.yaml` with every key of "Settings". `t_high`, `t_low`,
    `measured_on` and `arbiter_stage` are empty
  - `cli.py`: `cluster sample --schema NAME --round 1` and `cluster label`, wired like
    `keywords build`. `--round 2` is refused with one line until its item is built
  - tests: the bullets "signals", "sampling" without its round 2 part, "the label command"
    and "the gold file" of "Testing"
  - then, once: `uv run python -m meshbowl.cli cluster sample --schema canon_v6 --round 1`,
    and commit `eval/gold/pairs_round1.sample.jsonl`
  - no model is called and no table is written
  - not built here: round 2, the study, the build, the migration
  **Done when:** the four checks of `CLAUDE.md` pass; the sample file has 120 lines, or the
  printed counts per stratum say which stratum was short; a second run refuses to overwrite
  it; and `CHANGELOG.md` has the entry with the pairs that exist and were taken per stratum.

- [x] **[phase 5]** `cluster build`, and the two window columns leave `clusters` (ADR-167
  to ADR-170, ADR-173, ADR-174). Section "Step 2 — the build". It does not wait for the
  labels.
  - `clusterer.py`: the five refusals at the start; the table "What happens to a pair";
    the arbiter call with the instruction and the input of "The arbiter", as written; the
    three answers of a pair and the fixed order of asking; joining with its three checks
    and their order; the 2% rule; the rows of `clusters` and `cluster_news`; the report
  - `cli.py`: `cluster build` with `--schema`, `--t-high`, `--t-low`, `--arbiter-stage`,
    `--dry-run` and `--max-usd`
  - migration `0013`: the upgrade counts the rows of `clusters`, raises with one line when
    the count is above 0, and only then drops `window_start` and `window_end`; the
    downgrade adds both back, nullable. `db/models.py`: the two fields leave `Cluster`.
    `alembic upgrade head` on `public`. No statement is run in a scratch schema here
  - tests: the bullets from "each line of the table" to "the arbiter prompt" of "Testing",
    with vectors made by hand and a fake provider
  - `configs/models.yaml` does not change, and `dedup_arbiter` keeps its placeholder
  - the build is not run on `canon_v6`, and no model is called
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0013`, and `CHANGELOG.md` has the
  entry.

- [x] **[phase 5]** A result of a model call keeps the model that answered, and the study
  names it for Jev (ADR-177). `docs/epics/llm-layer.md`, "The shapes", and
  `docs/epics/clustering.md`, "Jev". It does not wait for the labels.
  - `llm/base.py`: `LLMResult.answered_model: str | None = None`
  - `llm/openrouter.py`: each attempt reads the `model` field of the answer as it reads
    `provider`. An attempt that names no model does not erase the name an earlier one gave.
    The result carries the name
  - `llm/cache.py`: the file stores `answered_model`, and a hit gives it back. A file
    without the key is still a hit and gives nothing. `CACHE_VERSION` and the cache key do
    not change
  - `tests/conftest.py`: `FakeAnswer.answered_model`, passed into the result
  - `clusterer.py` and `cli.py`: a candidate counts the answered models of its answers.
    Under Jev the study prints `models that answered: <name> (<count>), ...`, the largest
    count first, then by name, and `; <n> answers name none` when n is above 0. No such
    line for another candidate
  - no column in `llm_calls`, no migration, and no change to `model`, to a price or to a
    cost
  - tests: the provider keeps the name, also across a retry; a cache hit gives it back, and
    a file from before gives nothing; the line of the study for Jev with two models and
    with an answer that names none; no line for the other candidates
  - no model is called
  **Done when:** the four checks of `CLAUDE.md` pass; `CHANGELOG.md` has the entry;
  `llm-layer.md` no longer says "not built yet"; and the status note of the item
  "`cluster study`, the four candidate stages, and the sample of round 2" names the labels
  only.

- [x] **[phase 5]** The owner labels round 1 (ADR-165, ADR-166). **Waits for the owner.**
  - the owner runs `uv run python -m meshbowl.cli cluster label` and answers the 120 pairs
  - `/goal` does not label a pair and writes no line of `eval/gold/pairs.jsonl`
  **Done when:** `eval/gold/pairs.jsonl` holds a label for every pair of
  `pairs_round1.sample.jsonl`, and the file is committed.

- [x] **[phase 5]** `cluster study`, the four candidate stages, and the sample of round 2
  (ADR-165, ADR-171). Sections "Round 2: 100 pairs" and "Step 3 — the study".
  - `clusterer.py`: `c_high` and `c_low`; the strata of round 2 and its two refusals; the
    band table; the proposal for `t_high`; the table for `t_low`; the comparison of the
    candidates, "not measured", the proposal among them; the four stop rules. Rates are
    printed with their labels and their Wilson interval
  - `cli.py`: `cluster sample --round 2`, and `cluster study` with `--schema`,
    `--arbiters` and `--max-usd`
  - `configs/models.yaml`: the stages `arbiter_probe_qwen37`, `arbiter_probe_deepseek41`,
    `arbiter_probe_gemini38` and `arbiter_probe_jev`, with the settings the epic names, and
    the price row `typesafe/jev-router: {in: 2.0, out: 10.0}` with a comment that it is a
    ceiling and not a price. The comment that names Jev above `dedup_arbiter` stays
  - tests: the round 2 part of "sampling", and the bullets "`c_high` and `c_low`" and "the
    study" of "Testing"
  - then, once the item "The owner labels round 1" is done:
    `uv run python -m meshbowl.cli cluster study --schema canon_v6`, then
    `uv run python -m meshbowl.cli cluster sample --schema canon_v6 --round 2`, and commit
    `eval/gold/pairs_round2.sample.jsonl`. If the sample is refused for too many `unsure`,
    stop and report
  - no model is called in this item
  - **status, 2026-10-11:** the code, the four stages, the price row and the tests are
    built. The owner labelled round 1 the same day, and the two runs were made after it.
  **Done when:** the four checks of `CLAUDE.md` pass; the sample file of round 2 exists
  with 100 lines, or the printed counts say which stratum was short; and `CHANGELOG.md`
  has the band table of round 1 with `c_high` and `c_low`.

- [x] **[phase 5]** The owner labels round 2 (ADR-165, ADR-166). **Waits for the owner.**
  - the owner runs `uv run python -m meshbowl.cli cluster label` and answers the pairs of
    round 2
  - `/goal` does not label a pair
  **Done when:** `eval/gold/pairs.jsonl` holds a label for every pair of both sample
  files, and the file is committed.

- [x] **[phase 5]** The first two calls to a decision model (ADR-183).
  `docs/epics/arbiter-candidates.md`, "The first two calls". No file under `src/`, `tests/`
  or `configs/` changes in this item.
  - a throwaway script, not committed. It takes the key from `get_settings()`
  - the pair, the body, the two paths in their order and the rule for a good answer are
    those of the section. Nothing else is tried
  - Jev 1.13 with no good answer on either path: stop and report. No name of a field is
    guessed from the answer
  - Microsoft-Decision-1 with no good answer: it leaves the list. The epic is corrected in
    "The candidates" and wherever it says seven, and the items below read "six"
  - the two bodies and the two raw answers go into the epic, under "The first two calls",
    with the path that answered. A real answer that differs from "Read on 2026-10-12"
    inside the rules of the section corrects the epic
  **Done when:** the epic holds the bodies, the raw answers and the path; `CHANGELOG.md`
  has the entry with the billed cost of each call; and Jev 1.13 gave a good answer, or the
  stop is reported.

- [x] **[phase 5]** The decision path, the new stages, and the study with seven candidates
  (ADR-178 to ADR-181, ADR-183). Sections "The candidates", "Calling a decision model",
  "The arbiter with a decision model" and "The study". It waits for the item above. Run
  `llm-evaluation` first (ADR-176).
  - `llm/`: the key `api` of a stage and its refusals at load, the body and the path of a
    `decisions` stage, the answer as content, `repeat` on `LLMRequest`, and the two new
    fields of the cache key
  - `configs/models.yaml`: the six stages of the epic and the two price rows. The stage
    `arbiter_probe_jev` and the price row `typesafe/jev-router` are removed, with their
    comments
  - `pipeline/clusterer.py`: the decision instruction and the story instruction, word for
    word; the request and the reading of an answer by the `api` of the stage;
    `CANDIDATE_STAGES` in the order of the epic; Jev can be the proposal and
    Microsoft-Decision-1 cannot; the billed cost of a cached candidate from `llm_calls`;
    the second pass; the totals of the sets, the line of stability, the table of cuts, the
    table of the two-model mode and the story table; the order of asking; the three stop
    rules
  - the tests of "Testing", all but its last point
  - `uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`. When a stop
    rule fires, stop and report; do not tune a rule, an instruction, a cut or a setting
  - `docs/epics/llm-layer.md`, "A second kind of call": the status says built
  **Done when:** the four checks of `CLAUDE.md` pass; the study ran with every candidate
  the first two calls left; and `CHANGELOG.md` has its report: the comparison table, the
  line of stability, the tables of cuts and of the two-model mode, the story table, the
  cost per stage from `llm_calls`, the proposal, and for each decision candidate whether
  it is usable.

- [x] **[phase 5]** The build takes one decision model as its arbiter (ADR-182). Section
  "The build with a decision model". It waits for the study of the item above, and is built
  only when that study shows a usable decision candidate.
  - `configs/clustering.yaml`: `arbiter_cut: 0.5`. `cluster build`: `--arbiter-cut`, its
    refusal with a chat stage, and the cut in the report line of merges
  - the last point of "Testing"
  - no two-model mode, and no change to the joining rules
  - with no usable decision candidate nothing is built, and `CHANGELOG.md` says so
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry; or
  `CHANGELOG.md` says that no decision candidate is usable and that the part is not built.

- [x] **[phase 5]** The trial build and the file, with the new proposal (ADR-180 to
  ADR-182, ADR-172). Section "After the study". It waits for the two items above.
  - the dry run with the proposed `t_high`, `t_low` and candidate as flags, and
    `--arbiter-cut 0.5` when the candidate is a decision model. An estimate over $6 is
    reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half, in the
    foreground, with `$env:PYTHONUTF8 = '1'` in the same PowerShell command
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md`: the eight parts of
    `clustering.md`, "The file", with the changes of the epic's "The file". It prints the
    tables of the study through the functions of the module and counts nothing itself. The
    file is committed, the script is not, and `eval/clusters/canon_v6_2026-10-11.md` is
    deleted in the same commit
  - `configs/clustering.yaml` values and `dedup_arbiter` are not changed here
  - `docs/epics/clustering.md` and `docs/epics/arbiter-candidates.md`: the status lines
  **Done when:** the new file is committed and the old one is gone; and `CHANGELOG.md` has
  the report of the build, the cost per stage from `llm_calls` and how each new part of
  the file was computed. The owner then decides: see the first item.

- [x] **[phase 5]** The two-model arbiter (ADR-186 to ADR-190).
  `docs/epics/two-model-arbiter.md`, from "How a pair gets its answer" to "Testing".
  - `pipeline/clusterer.py`: the answer of a pair through both models; the order of asking,
    with the weakest pair one at a time and the ceiling before each call; the refusals at
    the start; the report: the zone, middle and fallback counts, no-answer counts by step,
    and the time of the build; the dry run's middle share, from cached first answers or
    the labels, and which
  - `configs/clustering.yaml`: `middle_stage: null`, `middle_low: 0.2`, `middle_high: 0.8`,
    and `arbiter_cut: null` (ADR-190, objection 6); the zone checked at every load
  - `cluster build`: `--middle-stage`, `--middle-low`, `--middle-high`, and their refusals
  - the tests of "Testing", and the existing tests of ADR-182 changed for `arbiter_cut:
    null`. No test calls a model
  - the joining rules, ADR-173 and the study do not change
  **Done when:** the four checks of `CLAUDE.md` pass and `CHANGELOG.md` has the entry.

- [x] **[phase 5]** The trial build in the two-model mode, and its file (ADR-186 to ADR-190,
  ADR-172). `docs/epics/two-model-arbiter.md`, "After it is built" and "The owner's file".
  It waits for the item above.
  - the dry run with `--t-high 0.85 --t-low 0.60 --arbiter-stage arbiter_probe_jev113
    --middle-stage arbiter_probe_qwen38_thinking --middle-low 0.2 --middle-high 0.8`. An
    estimate over $6 is reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half, with
    `$env:PYTHONUTF8 = '1'` in the same PowerShell command. A run that stops before it
    writes is run again with the same command: the cache keeps every paid answer
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md` as the file of 2026-10-14,
    with the model that answered each arbiter pair in parts 3 to 7. It checks its rebuild
    against the stored rows. The file is committed, the script is not, and
    `eval/clusters/canon_v6_2026-10-14.md` is deleted in the same commit
  - `configs/clustering.yaml` values and `dedup_arbiter` are not changed here
  - `docs/epics/two-model-arbiter.md` and `docs/epics/clustering.md`: the status lines
  **Done when:** the new file is committed and the old one is gone; and `CHANGELOG.md` has
  the report of the build, its time per step, the cost per stage from `llm_calls` and how
  each new part of the file was computed. The owner then decides: see the first item.

- [x] **[phase 5]** The study, the trial build of `canon_v6` and the owner's file (ADR-171,
  ADR-172). Section "Step 4 — the owner's decision", its five points in order.
  - `uv run python -m meshbowl.cli cluster study --schema canon_v6 --arbiters`. When a stop
    rule fires, stop and report; do not tune a rule, a prompt or a setting
  - `ALTER TABLE canon_v6.clusters DROP COLUMN window_start, DROP COLUMN window_end;` after
    a count shows the table has 0 rows. No other schema is touched
  - the dry run with the proposed `t_high`, `t_low` and candidate as flags. An estimate
    over $6 is reported to the owner and the build is not run
  - the build with the same flags and `--max-usd` at the estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_<date>.md` with the eight parts of
    "The file", through the functions of the module. The file is committed, the script is
    not
  - `configs/clustering.yaml` and `dedup_arbiter` are not changed here
  **Done when:** the file is committed; `CHANGELOG.md` has the report of the study, the
  report of the build, the cost per stage from `llm_calls` and how each part of the file
  was computed; and the owner has decided `t_high`, `t_low`, the model of `dedup_arbiter`
  and yes or no. **Waits for the owner**, who asked for more candidates before deciding
  (ADR-178 to ADR-185). The decision is made on the file of the item "The trial build and
  the file, with the new proposal" below. It also covers the cut of a decision model, and
  whether the two-model mode gets a design (ADR-180).
  **2026-10-14:** the owner read the file of 2026-10-14 and chose the two-model mode, and
  only that: it gets a design of its own (ADR-186 to ADR-190). `t_high`, `t_low`, yes or
  no, and how many calls run in flight wait for the file of the item "The trial build in
  the two-model mode" below.
  **2026-10-14:** that file is committed: `eval/clusters/canon_v6_2026-10-14.md`, the
  two-model build (`CHANGELOG.md`). **2026-10-14:** the owner decided on it: `t_high`
  0.85, `t_low` 0.60, yes to the clusters, 8 calls in flight (ADR-191).

- [x] **[phase 5]** The owner's values go into the settings, and `canon_v6` is built with
  them (ADR-172, ADR-186). It waits for the decision of the first item.
  - `configs/clustering.yaml`: `t_high` and `t_low` as the owner gave them, `measured_on`
    with the embedder label of `canon_v6`, `arbiter_stage: dedup_arbiter`,
    `middle_stage: dedup_arbiter_middle`, and the zone 0.2 to 0.8 (ADR-187)
  - `configs/models.yaml`: `dedup_arbiter` takes the settings of `arbiter_probe_jev113`,
    and a new stage `dedup_arbiter_middle` those of `arbiter_probe_qwen38_thinking`, key
    for key, so the cache answers them. The `arbiter_probe_*` and `story_probe_*` stages
    stay, like the `probe_*` stages
  - if the owner asked for another number of calls in flight: stop and report. No setting
    holds it yet, so it needs a design (ADR-190)
  - if the owner picked another model, zone or value than the trial build used: a new
    trial build and a new file come first, and the owner says yes or no again (ADR-182)
  - `uv run python -m meshbowl.cli cluster build --schema canon_v6` with no flag, and once
    more: the second build must ask no model and write the same clusters
  - `docs/epics/clustering.md`: the status line, and a part "Measured" with the values, the
    labels behind them and the counts of the build. `PLAN.md`, phase 5: one line with the
    values and the number of clusters
  - if the owner said no to the clusters, nothing of this item is done: stop and report
  **Done when:** the four checks of `CLAUDE.md` pass; `canon_v6.cluster_news` has one row
  per item; the second build reports 0 paid calls; and `CHANGELOG.md` has the entry.

- [x] **[phase 5]** Growing clusters with stories, the story question switched off
  (ADR-192, ADR-193, ADR-195, ADR-197). Step 1 of "The order of the work".
  - migration `0014`: the table `stories`; `clusters.story_id`, `clusters.centroid
    vector(1024)`, `clusters.open` and the HNSW index on `centroid` with `WHERE open`; the
    table `cluster_failures`; the upgrade raises with one line when `clusters` has a row, as
    `0013` does; the downgrade drops all of it. `db/models.py` follows. `alembic upgrade
    head` on `public`
  - `clusterer.py`: "What a new item goes through" steps 1 to 3 and 5, with step 4 asked
    only when `story_stage` is set (it is empty here, so each event is its own story);
    "An item with no answer"; "Asking in parallel"; "Late items"; closing by post time; the
    monthly check is not built in this item, and `merge_stage` is read and must be empty
  - `cli.py`: `cluster add`, `cluster build` as a replay, `--dry-run` and `--max-usd` on
    both, and `cluster recheck`, which refuses with one line while `merge_stage` is empty;
    the old refusals of `clustering.md` stay; a schema with no `stories` table is refused
    with one line naming the statement to run, as for `window_start` (ADR-174)
  - `configs/clustering.yaml`: the six keys of "Settings", with `story_floor`,
    `story_stage` and `merge_stage` null
  - the report of "The report", with the questions asked ahead and not needed, the items
    with a mark, and a line when a run turned into a replay
  - tests: every bullet of "Testing" except the story question, the monthly check and the
    two prompts, with vectors made by hand and fake providers
  - `find_pairs` and `cosine_matrix` stay for `cluster sample` and `cluster study`
  - no model is called and nothing runs on `canon_v6`
  **Done when:** the four checks of `CLAUDE.md` pass with `test_migrations_match_models`
  live, `uv run alembic check` exits 0, `public` is at `0014`, and `CHANGELOG.md` has the
  entry with the test count.

- [x] **[phase 5]** The event trial on `canon_v6` (ADR-193, ADR-197). Step 2 of "The order
  of the work".
  - the DDL of `0014` run by hand in `canon_v6` once, as ADR-174 did; the clusters of
    ADR-191 are read first and saved to `eval/clusters/canon_v6_adr191.jsonl` (item content
    hash → cluster), because the replay deletes them
  - the key check prints `8c8`; `cluster build --schema canon_v6 --dry-run`; an estimate
    over $2 is reported to the owner and not run; then the replay with `--max-usd` at the
    estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_events_<date>.md`: the counts of the
    report; the ADR-191 clusters kept the same, split, and joined, with the sentences of
    each split and each join; the happenings split into two or more events; the labelled
    pairs the replay got wrong, against those the build of 2026-10-14 got wrong; the calls,
    the cost and the time. The file is committed; the script is not
  - stop and report to the owner when the events differ in a way the design did not
    expect; do not tune
  **Done when:** the file exists, `CHANGELOG.md` says how each part was computed, and the
  owner has the file. This item waits for the owner's reading of the file.
  **Waits for the owner's reading, 2026-10-15:** the file is
  `eval/clusters/canon_v6_events_2026-10-15.md`. The owner ran the delete and the DDL by
  hand; the replay paid $0.0027. 1,005 of 1,052 clusters kept, 6 split, 21 events join two
  or more clusters; on the labels the replay is wrong on 23 pairs, the build of 2026-10-14
  on 20. Most joins are a rumour or a leak and its release in one event, made by a free
  join against the closest item (Risk 4). Not tuned.
  **Closed 2026-10-16:** the owner read the file; part 8 holds the reading (ADR-198 to
  ADR-200).
- [x] **[phase 5]** The bridge merge (ADR-199, ADR-200). Step 2a of "The order of the
  work"; section "Two young events that one item bridges become one".
  - `clusterer.py`: after every join of an item, by a forward, a free join or the arbiter,
    the five steps of "The rule": the other candidate events of the item's search, seeds
    at most `bridge_hours` apart, a partner at `t_low` or more, the one-post rule; the
    event question with the same pair and cache key, highest similarity first; the guard
    on the two seeds when they are under `t_low`; the later event, by seed post time and
    then id, moves into the earlier one with its story; the centroid computed again; no
    answer stops the run at the item
  - `configs/clustering.yaml`: `bridge_hours: 24`, read and checked at load as the other
    keys of "Settings"
  - the report: the line `bridges:` (questions, events merged, stopped by the guard), and
    `bridge` among the calls by kind; the dry run counts the bridge questions in its
    estimate, as it counts the guard
  - tests: the bridge bullet of "Testing"; settling with asking ahead still equals settling
    one at a time; a second replay writes the same events and asks no model
  - then the key check prints `8c8`; `cluster build --schema canon_v6 --dry-run`; an
    estimate over $2 is reported to the owner and not run; else the replay with
    `--max-usd` at the estimate plus one half
  - a throwaway script writes `eval/clusters/canon_v6_bridge_<date>.md`: the report; every
    merge with the sentences of both events; which of the six splits of part 3 of
    `canon_v6_events_2026-10-15.md` are repaired; the labelled pairs this replay gets wrong
    against the replay of 2026-10-15 (its part 5); the calls, the cost and the time. The
    file is committed; the script is not
  - stop and report to the owner when the merges differ from part 8 of the trial file in a
    way the design did not expect; do not tune
  **Done when:** the four checks of `CLAUDE.md` pass, the file exists, `CHANGELOG.md` has
  the entry with the test count and says how each part of the file was computed, and the
  owner has the file. The item then waits for the owner's reading.
  **Built 2026-10-17:** built and replayed; the four checks pass;
  `eval/clusters/canon_v6_bridge_2026-10-17.md` is committed. 9 merges, each one of the 12
  of part 8; three of part 8 did not happen, and part 6 of the file says why.
  **Read by the owner, 2026-10-17:** 8 of 9 merges right; merge 4 keeps a wrong join from
  before the bridge; Baltika stays two events (ADR-198 kept); the one-post rule and the
  guard rightly kept OpenAI's and Meta's two events apart. Part 7 of the file. The tuning
  the owner asked for is in `## Discovered`.

- [x] **[phase 5]** Round 3 of labels for the story question (ADR-194). Step 3 of "The
  order of the work"; section "The labels of round 3".
  - `cluster sample --round 3`: about 100 pairs of two channels from 0.40 to 0.70 with no
    labelled pair among them, ordered and short as rounds 1 and 2; then the 39 pairs
    labelled `different`, again; file `eval/gold/pairs_round3.sample.jsonl`
  - `cluster label`: for a pair of round 3, the new guide (`y` the same happening, `s` the
    same story and another event, `n` another story), with the rule and the five examples
    of ADR-194; a new answer to a pair of an earlier round is a new line with `round: 3`,
    and the line of the earlier round stays for the event study
  - tests: the sample, the guide shown for round 3 only, the second line for a pair of an
    earlier round
  **Done when:** the four checks pass, the sample file is committed, and `CHANGELOG.md`
  has the entry. The owner then labels; this item waits for that.
  **Waits for the owner's labels, 2026-10-15:** built, and the sample is drawn and
  committed: 100 of 22,554 fresh pairs and the 39 `different` pairs, 139 in all
  (`## Discovered` has how the 100 spread).
  **Labelled 2026-10-17:** 139 lines with `round: 3`, one per pair of the sample.

- [x] **[phase 5]** The second snapshot and the schema `canon_v7` (ADR-201, ADR-203).
  Sections 1 to 3 of "What is built and run".
  - test: `corpus load` of two snapshots into one schema, as "Testing" says
  - `corpus capture --from 2026-09-28 --to 2026-10-16`; resume on a stop; `corpus verify
    2026-09-28_2026-10-16` passes; report a channel whose stop is not `window_edge` or
    `history_end` after a resume
  - the key check prints `8c8`; then the seven steps of "The schema `canon_v7`" in order,
    with the ceilings named there: both loads, `facets seed`, the `canon run` dry run,
    `canon run`, the item check against `canon_v6`, `embed run`, the `cluster build` dry
    run and the build with `PYTHONUTF8=1`
  - stop and report, paying nothing more: a dry run that prices posts of the first window;
    an item of `canon_v6` missing from `canon_v7`; a label of `eval/gold/pairs.jsonl` that
    does not find its two items after the embedding
  - a throwaway script writes `eval/clusters/canon_v7_<date>.md`, parts 1 to 3 of "The
    file for the owner". The file is committed; the script is not
  - do not tune the event stage, and do not run `keywords build`
  **Done when:** the four checks pass; `eval/corpus/2026-09-28_2026-10-16/posts.jsonl` and
  `manifest.json` are committed, with `finished_at` set; `canon_v7` holds every item of
  `canon_v6`, and 0 labels are left out; the file exists; `CHANGELOG.md` has the entry
  with the test count, the posts, items and events, the cost of each paid step, and how
  each part of the file was computed.
- [x] **[phase 5]** `cluster label` counts and steps back inside one open round (ADR-204).
  Section "The command `cluster label`" of `clustering.md`. Do it before the owner labels
  round 4.
  - `label_pairs` reads only the open rounds: a round whose sample holds a pair with no
    line of that round in the gold file. Earliest open round first; the next open round
    follows in the same session. Order inside a round: `label_order`, as now
  - the first line of a pair is `round N · pair K of M`: K the place among all pairs of
    round N, labelled ones too, M the pairs of round N
  - `b` goes back inside the same round only, also onto a pair answered in an earlier
    session; on the first pair of a round: "this is the first pair"
  - the end line of `cmd_cluster_label`, one per open round:
    `round N: X of M pairs have a label, L left`; with no open round, one line that says
    every round is labelled, and no question
  - `STORY_GUIDE` starts "This round asks about stories." in place of "Round 3 asks about
    stories."; the rest of the text stays
  - tests: a gold file with rounds 1 and 2 fully labelled and round 3 open shows only
    round 3, numbered 1 to M of round 3; `b` on the first pair of round 3 does not show a
    pair of round 2; two open rounds come in order with their own counters; no open round
    asks nothing; the existing label tests pass with the new first line
  - a run on a copy of the real gold file shows `round 4 · pair 1 of 200` first and no
    pair of rounds 1 to 3
  **Done when:** the four checks pass and `CHANGELOG.md` has the entry with the test count.
  `eval/gold/` is not changed.

- [x] **[phase 5]** Round 4 of labels (ADR-202, ADR-203). Section 4 of "What is built and
  run". Needs the item above.
  - `cluster sample --round 4`: pairs of two channels from 0.40 up to 0.70 (0.70 out),
    inside `max_gap_days`, no label of any round, the two items in two different events of
    the schema; six bands, 10, 10, 45, 45, 45 and 45 pairs, each in the sha256 order of
    round 4; a short band fills no other and the output names it; file
    `eval/gold/pairs_round4.sample.jsonl`, never overwritten
  - `cluster label`: the guide of round 3, shown once before the first pair of round 4;
    answers are lines with `round: 4`
  - the gold reader counts rounds 3 and 4 as story rounds; the event study still reads
    rounds 1 and 2 only
  - tests: the sampler and labeller bullets of "Testing"
  - then `cluster sample --round 4 --schema canon_v7`, and commit the sample file
  **Done when:** the four checks pass, the sample file is committed, and `CHANGELOG.md`
  has the entry with the pairs per band. The owner then labels; this item waits for that.
  Status 2026-10-18: built, tested, and the sample of 200 pairs is committed. Waits for the
  owner's labels: `uv run python -m meshbowl.cli cluster label`.
  After the labels, the `CHANGELOG.md` entry gives `y`, `s` and `n` per band, each with
  its 95% interval (`wilson`), and the item waits for the owner's decision: go on to step
  4, or label more.
  Status 2026-10-18: labelled, 200 pairs; the owner read the count and chose step 4
  (ADR-207). The `CHANGELOG.md` entry gives the counts after the three corrections of the
  item below, and this item closes with it.

- [x] **[phase 5]** The reading of round 4 (ADR-205 to ADR-208). Section "The reading of
  round 4" of `docs/epics/second-snapshot.md`, "What is built and run".
  - append three lines to `eval/gold/pairs.jsonl`, `round: 4`, `label: story`, the fields
    of their line in `eval/gold/pairs_round4.sample.jsonl`, `labelled_at` the time of
    writing: `yandex/5900` item 1 against `kod_ru/28046` item 0; `technomotel/24133` item
    0 against `remedia/23698` item 0; `remedia/23379` item 0 against `provod/23534` item 1.
    The 200 owner lines already in the working tree are committed with them
  - `STORY_GUIDE`: the exception on a chain of attacks, the Yandex example and the line
    on judging two sentences, word for word as in the epic
  - `cluster sample` writes the sentences of each side's other items of its post, in item
    order; `cluster label` shows them under that side marked `not compared`, and nothing
    more for a sample line without them
  - `eval/gold/story_yandex_attacks.jsonl`, one line `{"a", "b"}` per round-4 pair whose
    last answer is `story` and whose two sentences each match `Яндекс|дата-центр|Рунет`,
    in the order of the gold file; expected 24 after the three corrections. A different
    count: stop and report the pairs
  - tests: the "Testing" bullets of the section, the corrected pair counted once included
  - `CHANGELOG.md`: `y`, `s` and `n` per band of round 4 with 95% intervals (`wilson`),
    after the corrections, as the table of the epic (37 `s`, 24 of them in the list)
  **Done when:** the four checks pass, the gold lines and the list are committed, the
  counts in `CHANGELOG.md` match the epic's table, and the round 4 item above is closed
  with it. No model is called.
  Status 2026-10-18: built; the 3 corrections and the list of 24 pairs are committed, the
  counts in `CHANGELOG.md` match the epic, and 1,278 tests pass.

- [x] **[phase 5]** An audit of every labelled pair against the rule of ADR-215 (ADR-206,
  ADR-213 to ADR-215). The owner asked for it on 2026-10-19, in a new session: the labels
  were given under earlier guides, and the owner thinks more of them may be wrong.
  - read all 520 pairs of `eval/gold/pairs.jsonl` by their last answer, the 4 rounds; for
    each, the two sentences only (ADR-206), against "The rule, in general words" of
    `stories-and-events.md` and, for `same`, the arbiter rule of ADR-164 and ADR-198 (a
    date, a plan, a rumour or a leak is another happening than the event)
  - a throwaway script prints the pairs; the reading is by hand, no model call
  - write `eval/gold/audit_2026-10-<day>.md` for the owner: per round, the pairs whose
    label disagrees with the rule, each with its two sentences in Russian, its label, the
    label the rule gives and one line why; the doubtful ones apart; the counts per round
    and per change (`n`→`s`, `s`→`n`, `y`→`s`, `s`→`y`, and others); the five `same` labels
    of ADR-198 among them
  - change no label: the owner decides each, and an accepted change is a new appended
    line, as the corrections of ADR-205 and ADR-206 were
  **Done when:** the file is committed and the owner has it. This item waits for the
  owner's reading.
  Status 2026-10-19: `eval/gold/audit_2026-10-19.md` written; 30 pairs disagree with the
  rule and 20 are doubtful, of 520. The owner accepted every change; 44 are appended to
  `pairs.jsonl`. The six guide pairs take one reading, `n` (ADR-216): 1.74 appended, 45
  lines in all.

- [x] **[phase 5]** The story question, the story study and the monthly check, built
  switched off (ADR-194, ADR-195, ADR-197, ADR-205, ADR-206, ADR-209, ADR-212 to ADR-215). Step 5
  of "The order of the work" in `stories-and-events.md`.
  - run the skill `llm-evaluation` before building `cluster study --stories` (ADR-176)
  - starts after the owner has read the audit above and any corrected lines are appended
  - `clusterer.py`: the story prompt of "The story prompt", word for word, as a new
    constant in its chat form and its decision form; the question of ADR-181 stays as it
    is. The input of three blocks: sentence, names and publication time, no quote; the
    second block left out for a story of one event
  - step 4 of "What a new item goes through": asked only when `story_stage` is set; each
    story of the search whose closest item is at `story_floor` or more, in the order of
    that similarity; the first "yes" makes the item the seed of a new event in that story;
    calls of kind `story`; a missing answer stops the run at the item, as every question
    does; asking ahead follows "Asking in parallel"
  - the monthly check of "Stories over time" and "The question of the monthly check":
    after each whole calendar month by post time, every story that started in it against
    older closed and older open stories; candidates by item against item at `story_floor`
    or more, at most `search_width` of them, closest first; the question is the story
    question, with the new story's item closest to the older story, and the older story
    shown only by items published before that item; the first "yes" moves the new story's
    events into the older story, which takes the later last post time and reopens only
    within `story_close_days`; `rechecked` set; calls of kind `merge`; `cluster recheck
    --month`
  - `STORY_GUIDE` of `cluster label` states the rule of ADR-215 in the words of "The rule,
    in general words": the subject decides, the series rule in place of the attack
    exception and its days, the two sentences only; its examples name no real entity
  - `configs/clustering.yaml`: `story_stage`, `story_floor` and `merge_stage` stay null.
    The refusal of a set `story_stage` goes; a set `merge_stage` is refused with one line
    unless it equals `story_stage`; a set `story_stage` with `story_floor` null is refused
    with one line
  - `cluster study --stories` as "The story study" says, with every rate per band and per
    round and its 95% interval, found rates also without the Yandex list, and the count of
    listed pairs no longer `story` (ADR-207, ADR-208); the candidates and their stages in
    `configs/models.yaml`, one stage per candidate for the story question
  - the dry run prices the story and merge questions from the measured cost per call when
    the stages are set
  - tests: the story and monthly-check bullets of "Testing", with vectors made by hand and
    fake providers; the prompt holds no Cyrillic letter and no real name (none of GPT,
    iPhone, Apple, Kanye, Sift, Minecraft, Anthropic, OpenAI, Yandex); the older story shown in
    time order; at most 5 candidates; a pair asked before costs nothing
  - no model is called: the study's paid run belongs to step 6
  **Done when:** the four checks of `CLAUDE.md` pass, `cluster add` and `cluster build` on
  `canon_v7` with the story stage null give the same events and stories as before (a
  dry run is enough), and `CHANGELOG.md` has the entry with the test count.

- [x] [phase 5] The dry runs price only what they would pay for (ADR-217). `canon.py`,
  `_estimate`; `cli.py`, `_priced` and `_print_cluster_dry_run`.
  - `canon run --dry-run` prices only the posts whose answer is not in the cache, and
    prints how many posts are cached and how many it would call
  - `cluster build --dry-run`: a stage with no paid `llm_calls` row and a per-call price of
    0 prints "not priced" with the reason, never `$0.0000`
  - no model is called; the run itself, `--max-usd` and the database schema are not changed
  **Done when:** tests cover both cases, the four checks of `CLAUDE.md` pass, and
  `CHANGELOG.md` has the entry with the test count.

- [x] [phase 5] Every command replaces a character its output cannot show (ADR-220).
  `cli.py`, `main` and `cmd_cluster_label`.
  - `main` sets `errors="replace"` on standard output once, before any command runs, when
    it is a `TextIOWrapper`; the same lines leave `cmd_cluster_label`
  **Done when:** a test runs a command whose output is a cp1252 stream and prints a
  Cyrillic letter without an error, the four checks of `CLAUDE.md` pass, and
  `CHANGELOG.md` has the entry with the test count.

- [x] [phase 5] One document lists the commands the owner runs (ADR-221).
  - `docs/epics/commands.md` lists every command of `cli.py` and every check the owner
    runs (`alembic upgrade head`, the key check of `CLAUDE.md`, the four checks), per group
  - each entry: what it does, when to run it, one example line, whether it calls a model
    (and so needs the key check first), and a link to the epic of its stage
  - `README.md` links to the file; `CLAUDE.md` gains one line: a task that adds or changes
    a command updates `docs/epics/commands.md`
  **Done when:** every command of `meshbowl --help` and of each group's `--help` has an
  entry, the four checks of `CLAUDE.md` pass, and `CHANGELOG.md` has the entry.

