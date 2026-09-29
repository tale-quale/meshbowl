# TODO

## Now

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

## Discovered

- [phase 0] The project `CLAUDE.md` check list says "142 tests as of
  2026-09-28". The suite held 192 before this task and holds 193 after it. The
  number has been stale since phase 1 and nothing updates it, so it cannot be
  used to tell a missing test from a normal run.

- [phase 2] The corpus is roughly half the size every estimate assumed. The real
  14-day capture of all 14 channels is 164 pages and 1,839 posts, against ADR-040's
  2,800-4,500 and `frozen-corpus.md`'s 230-485 pages. Raw HTML is 3.8 MB gzipped
  (20.2 MB plain), against ADR-052's measured 5-10.5 MB. `posts.jsonl` is 2.75 MB.
  Crawling took 164 requests, about 14 minutes at 1 req/5s, inside a 20-minute wall
  clock that included two breaker waits.
  The cause is `posts_per_day` in `configs/channels.yaml`: every one of the 14 is
  high, by 1.2x to 3.7x, median about 2.2x. Observed 131 posts/day across the
  corpus against the 200-320 ADR-040 assumed. Channels post in daytime bursts, so a
  rate extrapolated from one page's time span overstates the daily total.
  This touches ADR-040 (labeling volume and the ~$0.35 canonicalization estimate),
  ADR-052 (the size argument for keeping raw HTML out of git) and ADR-013 (what 14
  channels can support as a coverage signal).

- [phase 2] Two `corpus capture` processes on one snapshot id corrupt it silently.
  Each holds its own in-memory manifest and writes the whole file atomically, so
  the last writer wins and the other's journal entries are lost, while both have
  already written their raw files. Observed on 2026-09-28: a stopped capture's
  child process kept running while a second was started, and three `remedia` pages
  ended with a stored sha256 that did not match the file beside it. `corpus verify`
  caught all three. Repaired by deleting those files and re-running, which
  re-fetched them. Nothing in the snapshot directory marks a capture as in progress.

- [phase 1] `slow_response` trips the breaker during a backfill crawl at 1
  req/5s. The first real corpus capture stopped after 35 requests, ~3 minutes in,
  on `slow_response` with `consecutive_trips=1` — not on a 429, a 403 or an empty
  page. The detector compares one fetch against 3x the rolling median of the last
  50 healthy fetches (ADR-029, `configs/scraping.yaml` `detection.slow_factor`),
  and at a 5-second spacing a single slow page is enough. Observed on
  `whackdoor` page 7 of the 2026-09-14_2026-09-27 capture. `manifest.json` has no
  `duration_ms` field, and capture writes no `fetch_log` by design (ADR-053), so
  the actual response times of that run were not recorded anywhere.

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
