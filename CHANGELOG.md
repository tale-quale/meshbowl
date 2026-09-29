# Changelog

## 2026-09-28 — Stored links are the links Telegram published

`t.me/s` writes query separators as `&amp;amp;`. The HTML parser decodes that
once, correctly, which left `&amp;` inside the stored URL. Following one sent a
parameter literally named `amp;utm_medium` (ADR-051).

- `sources/tme_web.py` `_links` unescapes the href one further level, before the
  `#` check and the dedup. Nothing else about the URL changes — no
  percent-decoding, no parameter stripping
- `_forward` is deliberately untouched: forward origins are plain
  `t.me/<channel>/<id>` paths with no query string, so no entity can appear there

Measured on the 16 fixtures: 6 of 352 links carried `&amp;`, in `concertzaal`,
`cyberpolice_rus`, `neuraldvig` (3) and `yandex`. Every href with a `&` was
double-escaped — 6 of 6, no single-escaped counter-example. The link total is
unchanged at 352. Ad detection gives the same answer as before, because the token
still reads as `erid=` inside `amp;erid=`.

## 2026-09-28 — A silent host now backs off

A host that answered nothing was retried at the full sweep rate every 30 minutes,
forever. All five existing throttle signals are properties of a *response*, and
`fetch_page` raised before the code that classifies a fetch ever ran, so nothing
could trip the breaker (ADR-050).

- `throttle.py` — a sixth signal, `no_response`, and a per-host `fails:<host>`
  counter beside the existing trip counter. The third consecutive failure resets
  the counter and trips the breaker at the base backoff. A healthy fetch clears
  both keys, so the three have to be consecutive
- `tme_web.py` — the transport error handler counts the failure before raising.
  The signal is written to `fetch_log` only on the fetch that actually trips, so a
  row carrying a signal still means the breaker opened. The two tolerated failures
  are recorded in full, as `status_code = NULL` with the exception in `error`
- `configs/scraping.yaml` — `breaker.fail_threshold: 3`

Three rather than one because all 14 channels share the host `t.me`: tripping on a
single transient timeout would skip the rest of the sweep. That skip loses no
posts, but it spends a breaker trip on noise. No transport failure has been
observed yet, so the threshold is a judgement, not a fitted number.

## 2026-09-28 — Paid posts are marked

`posts.is_ad` and `posts.erid` stop being columns nothing writes (ADR-049). Both
columns already existed, so there is no migration.

- the collector scans `text` first, then each link, for an `erid` token. Text wins,
  because a post carrying both states its own token in the body and passes a
  different one to the advertiser's landing page — `whackdoor/31679` is that case
- both values are in the upsert write set, so a re-crawled post recomputes them and
  a later pattern change needs no backfill for anything still on the page

Measured over the 214 posts in the 16 fixtures: 7 distinct posts carry a token,
4 of them only inside a link query string. Scanning `text` alone would miss more
than half the ads.

## 2026-09-28 — An edited post is canonicalized again

The trap is closed before phase 3 lays it: until now a re-crawled post got fresh
text and kept its old `canonicalized_at`, so the canonicalizer would never revisit
it and news items built from the old text would sit there looking current (ADR-048).

- migration `0002` adds `posts.content_sha256`, nullable, no index
- `pipeline/collector.py` — `content_sha256()` hashes the six parsed fields the
  canonicalizer reads. Views and reactions are excluded: they belong to
  `post_metrics` and move on every sweep
- the stored hash now rides along with the known-ids query, so detecting a change
  costs no extra round trip. A differing hash clears `canonicalized_at`; a NULL
  stored hash is filled and the timestamp left alone, so a backfill does not
  re-canonicalize the corpus
- `sources/tme_web.py` — `raw_html_sha256` strips the `data-view` attribute, which
  carried a per-request timestamp and token. The value is still not stable, and is
  not meant to be: view counts live in the same fragment

Measured on the 35 posts the two alias pairs fetched twice: `raw_html_sha256`
matched 0 of 35 before the strip and 34 of 35 after, the exception being a post
whose views moved between the two fetches. The content hash matched 35 of 35.

132 tests. `alembic upgrade head` and `downgrade -1` both run clean, and the
migration matches the model with no drift.

## 2026-09-28 — The probe measurements are honest

`_probe_meta.json` shipped with two silently wrong fields, both in the nine no test
asserted. Every field is now either asserted or declared unassertable (ADR-047).

- `fwd` corrected from 16 recorded to the 8 real forwards: `cyberpolice_rus` 4,
  `yandex` 2, `whackdoor` 1, `neuraldvig` 1, zero elsewhere. The probe had counted
  `forwarded_from` substrings, which occur twice per block
- `reactions_blk` corrected from 0 everywhere to the 5-20 blocks each page really
  carries
- `replies`, `is_preview_disabled` and `before_link` removed. The parser models
  none of the first two; the third is superseded by the cursor test, which checks
  the value against Telegram's own `<link rel="prev">`
- `test_fixture_parses_against_probe_measurements` gained the two assertions that
  keep `fwd` and `reactions_blk` honest. Put back, the old values fail 2 of 66
- The `probe_meta` docstring no longer claims blanket independence: `fwd` keys on
  the same forward container class the parser does, so it is a consistency check

## 2026-09-28 — The mypy gate passes

`uv run mypy src/meshbowl` exits 0 for the first time. Both project checks now run
and both are green.

- `db/models.py` — the 7 JSONB columns carry real type arguments (ADR-045).
  `posts.media_kinds`, `posts.links`, `topics.facet_filter` and `entities.aliases`
  take the shape their producer already declares; `post_metrics.reactions`,
  `digests.skeleton` and `digests.validator_report` are `dict[str, Any]` with a
  comment naming the phase that will tighten them. Annotations only — no migration,
  no schema change, no behavior change
- `pyproject.toml` — `pythonpath = ["."]` under the pytest config. The three test
  modules import helpers as `tests.conftest`, which the documented `uv run pytest`
  could not resolve, so collection failed before any test ran

127 tests still pass.

## 2026-09-28 — Phase 1: posts land in the database

The first real data. A sweep of all 14 channels now reads `t.me/s`, resolves who
each page actually belongs to, and stores the posts.

- `sources/tme_web.py` — the `t.me/s` parser and the `SourceAdapter`
  implementation. Parsing is a pure function of the page bytes, so the 16 saved
  fixtures are its regression suite and no test touches the network
- `sources/throttle.py` — one global token bucket at 0.3 req/s, the four throttle
  signals of ADR-029, and a per-host circuit breaker whose state lives in Redis
- `pipeline/collector.py` — channel identity resolution, post upsert, `fetch_log`
- `cli.py` — `seed-channels` and `sweep`, the invocation the compose file documents
- `configs/scraping.yaml` — rates, the daily request budget, backoff, detection
  thresholds
- 127 tests. Database tests run against a `meshbowl_test` database created on
  demand, each inside a transaction that is rolled back

Measured on the live sweep of 2026-09-28:

- 14 channels, 14 pages, 215 posts, 44s — ADR-029 predicted ~45s
- No throttle signal and no error in 30 logged fetches; median response 414 ms
- `zadrot` and `d_code` resolve to `remedia` and `kod_ru`, so 16 supplied usernames
  are 14 channel rows and 2 alias rows, and no post is stored twice
- 11 forwards, 10 carrying the origin message id. The eleventh is forwarded from a
  private channel, which Telegram renders without a link — so the origin is
  genuinely unavailable, not missed
- 171 of 215 posts carry at least one link, 6 of them to GitHub or arXiv: the hard
  dedup signal of ADR-015 is present in real data

Two things the fixtures could not have caught, both found by running it:

- SQLAlchemy writes a Python `None` into a JSONB column as the JSON scalar `null`,
  not SQL NULL. `links IS NULL` then matches nothing and `jsonb_array_length` fails
  on those rows. The collector now writes empty containers, which is also the truer
  statement: the parser always knows what it found
- A live page is not the fixture. `exploitex` served 7 posts on 2026-09-24 and 14
  on 2026-09-28, which is why pagination is driven by observed message ids

## 2026-09-28 — First local environment

The database exists for the first time; the pipeline still does not.

- Docker Desktop with the WSL2 backend; pgvector 0.8.6 and Redis 7 running as containers
- `restart: unless-stopped` on both data services (ADR-044), so a reboot no longer
  needs a manual `compose up`
- `alembic upgrade head` applied `0001` against the live database — 25 tables plus
  `alembic_version`, matching the models
- The dev laptop's native PostgreSQL 17 set to Manual start so the container owns
  port 5432 (ADR-044)

`pytest` collects nothing yet: Phase 1 has fixtures but no tests.

## 2026-09-24 — Phase 0: foundations

Design session settled the architecture; nothing runs end to end yet.

- Decision log with 43 entries (`docs/decisions.md`)
- Full schema: 25 tables, pgvector, hand-written initial migration verified to
  match the models table-for-table and column-for-column
- Repo skeleton, docker-compose (postgres+pgvector, redis, app), uv project
- `SourceAdapter` contract
- 16 `t.me/s` pages captured as parser fixtures
- Seed configs: facet vocabulary, ranking weights, model pinning, 14 channels

Measured during the session, and it changed the plan:

- The 16 supplied usernames are 14 channels — `zadrot` and `d_code` are aliases
- Forward markup carries the origin message id, making attribution and hard dedup
  exact rather than heuristic
- Reaction counts are exact below 1000; view counts are always rounded
- Corpus volume is 200-320 posts/day, roughly 2-3x the original estimate
