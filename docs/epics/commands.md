# Commands

Every command of `cli.py` and every check the owner runs, per group (ADR-221). A task that
adds or changes a command updates this file.

Each command runs as `uv run python -m meshbowl.cli <command>`. `--help` after any group or
command prints its flags.

**Calls a model** means a paid call through the project's OpenRouter key. Run the key
check first; it must print `8c8`. An answer the LLM cache holds is free. Every such command
takes `--max-usd`, the dollar ceiling of one run.

`--schema <name>` runs a command against a scratch schema instead of the configured
database (ADR-039). Most commands below take it.

---

## Setup and checks

### `alembic upgrade head`

- **Does:** creates the schema, or brings it to the newest migration.
- **When:** once after a clone, and after every pull that adds a migration.
- **Example:** `uv run alembic upgrade head`
- **Calls a model:** no.
- **Epic:** none; the migrations are in `src/meshbowl/db/`.

### The key check

- **Does:** prints the last three characters of the key that pays for model calls.
- **When:** before every command that calls a model. Anything but `8c8`: stop.
- **Example:**
  `uv run python -c "from meshbowl.config import get_settings; print(get_settings().meshbowl_openrouter_api_key[-3:])"`
- **Calls a model:** no.
- **Epic:** `llm-layer.md`; the rule is in `CLAUDE.md` (ADR-149).

### The four checks

- **Does:** tests, strict types, lint, format. A task is not done until all four pass.
- **When:** before a task is called done.
- **Example:**
  ```bash
  uv run pytest
  uv run mypy src/meshbowl
  uv run ruff check .
  uv run ruff format --check .
  ```
- **Calls a model:** no. `uv run pytest -m model` also loads the local embedding model.
- **Epic:** none; the rules are in `CLAUDE.md`.

---

## Crawl

### `seed-channels`

- **Does:** loads `configs/channels.yaml` into the database: the channels and their aliases.
- **When:** once on a new database, and after a change to `configs/channels.yaml`.
- **Example:** `uv run python -m meshbowl.cli seed-channels`
- **Calls a model:** no.
- **Epic:** `throttle-detection.md`.

### `sweep`

- **Does:** fetches the newest page of every active channel from `t.me/s` and stores the
  posts. `--channel` limits it, `--pages N` walks further back, `--backfill` uses the slower
  overnight rate (ADR-029).
- **When:** to bring the working database up to date with the channels.
- **Example:** `uv run python -m meshbowl.cli sweep --pages 3`
- **Calls a model:** no. It calls Telegram, at the polite rate.
- **Epic:** `sweep-gap.md`, `throttle-detection.md`.

---

## `corpus` — frozen snapshots

### `corpus capture`

- **Does:** crawls a window of days into `eval/corpus/<id>/`. It writes files only, no table.
- **When:** to make a new snapshot, such as the second one of `second-snapshot.md`.
- **Example:** `uv run python -m meshbowl.cli corpus capture --from 2026-09-28 --to 2026-10-16`
- **Calls a model:** no. It calls Telegram, at the polite rate.
- **Epic:** `frozen-corpus.md`, `second-snapshot.md`.

### `corpus load`

- **Does:** puts a snapshot's `posts.jsonl` into a database. No network.
- **When:** to start a scratch schema from a snapshot.
- **Example:** `uv run python -m meshbowl.cli corpus load 2026-09-14_2026-09-27 --schema canon_v6`
- **Calls a model:** no.
- **Epic:** `frozen-corpus.md`.

### `corpus verify`

- **Does:** parses the stored raw pages again and compares them to the committed
  `posts.jsonl`.
- **When:** after a parser change, to see that a snapshot still replays the same.
- **Example:** `uv run python -m meshbowl.cli corpus verify 2026-09-14_2026-09-27`
- **Calls a model:** no.
- **Epic:** `frozen-corpus.md`.

---

## `facets` — the facet vocabulary

### `facets seed`

- **Does:** loads `configs/facets.yaml` into `facets`, `facet_values` and `tag_aliases`.
- **When:** once on a new schema, before `canon run`, and after a change to the file.
- **Example:** `uv run python -m meshbowl.cli facets seed --schema canon_v7`
- **Calls a model:** no.
- **Epic:** `canonicalizer.md`.

---

## `canon` — the canonicalizer

### `canon run`

- **Does:** turns stored posts into news items with keywords. `--refresh` takes posts that
  already have items again. `--dry-run` counts the posts the cache holds, and prices the
  others (ADR-217).
- **When:** after new posts land, and on a new scratch schema.
- **Example:** `uv run python -m meshbowl.cli canon run --schema canon_v7 --max-usd 0.50`
- **Calls a model:** yes. `--dry-run` calls none.
- **Epic:** `canonicalizer.md`, `llm-layer.md`.

### `canon export`

- **Does:** writes the news layer as JSONL, sorted and byte-stable, to
  `eval/exports/news.jsonl` or `--out`.
- **When:** to compare two runs, or to check that a replay gave the same bytes.
- **Example:** `uv run python -m meshbowl.cli canon export --schema canon_v7 --out eval/exports/canon_v7.jsonl`
- **Calls a model:** no.
- **Epic:** `canonicalizer.md`.

### `canon probe`

- **Does:** asks three other model configurations about the posts that failed a gate, and
  writes their answers to `eval/probes/`.
- **When:** to judge a new model for the canonicalizer.
- **Example:** `uv run python -m meshbowl.cli canon probe --schema canon_v4 --max-usd 0.10`
- **Calls a model:** yes.
- **Epic:** `canonicalizer.md`, `llm-layer.md`.

---

## `embed` — the embedder

### `embed run`

- **Does:** gives each news item a vector of its canonical sentence. `--refresh` embeds
  items that already have one. With nothing to embed, it loads no model.
- **When:** after `canon run`.
- **Example:** `uv run python -m meshbowl.cli embed run --schema canon_v7`
- **Calls a model:** no paid call. It runs a local model and needs `uv sync --extra embed`.
- **Epic:** `embedder.md`.

---

## `keywords` — keywords and their groups

### `keywords build`

- **Does:** computes the groups and parents of the keywords from nothing, and names them by
  a model. It reads no post. `--sweep` prints what each cut from 0.50 to 0.95 would give,
  and writes and asks nothing.
- **When:** after `embed run` over new items.
- **Example:** `uv run python -m meshbowl.cli keywords build --schema canon_v7 --max-usd 0.10`
- **Calls a model:** yes, for the names. `--sweep` calls none.
- **Epic:** `keywords-and-groups.md`.

---

## `cluster` — events and stories

### `cluster sample`

- **Does:** draws the pairs to label into `eval/gold/`. It writes no table. A sample file
  is never overwritten.
- **When:** to start a round of labels.
- **Example:** `uv run python -m meshbowl.cli cluster sample --schema canon_v7 --round 4`
- **Calls a model:** no.
- **Epic:** `clustering.md`, `stories-and-events.md`.

### `cluster label`

- **Does:** asks the owner about each sampled pair that has no label yet, and writes each
  answer to `eval/gold/pairs.jsonl` at once. It reads no database.
- **When:** after `cluster sample`.
- **Example:** `uv run python -m meshbowl.cli cluster label`
- **Calls a model:** no.
- **Epic:** `clustering.md`.

### `cluster study`

- **Does:** prints what the labels say about the thresholds. `--arbiters` also asks the
  candidate models about every labelled pair. `--stories` reads rounds 3 and 4 against the
  story question; with `--arbiters` it asks its three candidates.
- **When:** after a round of labels, before the owner sets a threshold or a model.
- **Example:** `uv run python -m meshbowl.cli cluster study --schema canon_v7 --stories`
- **Calls a model:** only with `--arbiters`. Run `llm-evaluation` before you change it
  (ADR-176).
- **Epic:** `clustering.md`, `arbiter-candidates.md`, `stories-and-events.md`.

### `cluster add`

- **Does:** settles the items that are in no event into events and stories. `--dry-run`
  uses the answers of the cache, prices the rest, and asks and writes nothing.
- **When:** after `embed run` over new items.
- **Example:** `uv run python -m meshbowl.cli cluster add --schema canon_v7 --max-usd 0.20`
- **Calls a model:** yes. `--dry-run` calls none.
- **Epic:** `stories-and-events.md`, `two-model-arbiter.md`.

### `cluster build`

- **Does:** a replay: deletes every story and event of the schema and settles every item
  again. `--dry-run` as in `cluster add`.
- **When:** after a change of a threshold, a model or a prompt.
- **Example:** `uv run python -m meshbowl.cli cluster build --schema canon_v7 --dry-run`
- **Calls a model:** yes. `--dry-run` calls none.
- **Epic:** `stories-and-events.md`, `two-model-arbiter.md`.

### `cluster recheck`

- **Does:** runs the monthly check of one calendar month by hand. It is off while
  `merge_stage` is empty.
- **When:** after a whole month has passed, to merge stories the run kept apart.
- **Example:** `uv run python -m meshbowl.cli cluster recheck --schema canon_v7 --month 2026-09`
- **Calls a model:** yes.
- **Epic:** `stories-and-events.md`.
