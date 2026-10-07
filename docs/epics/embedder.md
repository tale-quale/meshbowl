# Embedder

Phase 4. Where a news item gets its vector.

Decisions and their reasoning live in `decision-log.md` (ADR-016, ADR-099 to ADR-104). This
file is the design. The items it reads are written by the canonicalizer
(`canonicalizer.md`).

**Built, 2026-10-04:** the command `embed run`, in `src/meshbowl/pipeline/embedder.py` and
`cli.py`, with its tests in `tests/test_embedder.py`. **Made, 2026-10-05:** the frozen-corpus
run; every item of `canon_v4` has a vector, and the real-model test passes. The live
channel too: `kod_ru` has 123 posts over 8 days in `public`, and its 164 items all have a
vector. Phase 4 is done. The numbers of both runs are in `CHANGELOG.md`.

---

## Why this exists

Phase 5 groups news items that describe the same event. Its second stage compares vectors
in pgvector (ADR-015). Before this phase no item had a vector: `news.embedding` was null
in every schema.

Everything else phase 4 once had to prove already exists. `sweep` crawls. `canon run`
canonicalizes, and it has done the whole frozen corpus: 1,593 items in `canon_v4`. The
`news` table has had `embedding`, `embedding_model`, `embedded_at` and the HNSW index since
migration 0001. So the phase is one new command, and two runs of it.

---

## What phase 4 proves (ADR-099)

1. **The frozen corpus is embedded.** Every item in `canon_v4` has a vector. This is the
   input of the phase 5 threshold study.
2. **The live path works on the working database.** One channel's last week goes
   `sweep` → `canon run` → `embed run` in `public`, the schema the bot will read.

The plan's old limit, "one channel", came from a time when canonicalizing was unproven.

---

## What is embedded

The canonical sentence, and nothing else (ADR-016). Not the raw post, not the fragment.

- **Every item gets a vector**, whatever its subject (ADR-102). When this was decided,
  that meant the items with `domain=other`; the axis is gone since ADR-131, and it now
  means the items with no group. Whether clustering uses those items is a phase 5
  question, and leaving them out here would decide it early.
- **No instruction text.** The model accepts an optional task hint in front of the text.
  It is not used (ADR-102). Phase 5 may measure a hint; the label rule below keeps that
  safe. Since ADR-129 `Embedder.embed` takes an optional instruction, and `embed run`
  passes none, so its vectors did not change. Only `keywords build` passes one, for
  keyword vectors, and it keeps a hash of the text in their label
  (`keywords-and-groups.md`).
- The vector is always L2-normalized, 1,024 numbers, float32.

Measured on `canon_v4`: 1,593 sentences, 123 characters on average, 390 at most, none
empty.

---

## The model

`Qwen/Qwen3-Embedding-0.6B`, run locally through `sentence-transformers` (ADR-101). No
network call per item and no cost per item.

```yaml
embedder:
  model: Qwen/Qwen3-Embedding-0.6B
  revision: 97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3   # pinned, like every LLM (ADR-033)
  dim: 1024
  device: auto          # cuda when torch can see one, else cpu
  batch_size: 32
  max_tokens: 512
```

The revision is the head of the Hugging Face repository on 2026-10-04, last changed
2026-04-20. The `normalize` key is removed: the code always normalizes, so the key had one
legal value. `max_tokens` is a guard against a runaway sentence; no corpus sentence comes
near it, so truncation is silent.

**The label.** `news.embedding_model` holds
`Qwen/Qwen3-Embedding-0.6B@97b0c614be4d` — the model and the first 12 characters of the
revision.

**The label rule: anything that changes a vector changes the label.** A new revision can
change every vector, and two kinds of vector in one schema would be a mixed corpus that no
query shows. Today the model and the revision are the only two such things. If a later
phase adds an instruction hint, the hint becomes part of the label in the same change.
The run compares labels, so it then sees the old rows and re-embeds them.

`dim` must equal `EMBEDDING_DIM` in `config.py`. A different value fails when `embed run`
loads its config, before any model is loaded.

**CPU for now.** The locked `torch` wheel for Windows comes from PyPI and has no CUDA
support, so `device: auto` resolves to `cpu` on the development machine. The code takes a
GPU when `torch` can see one; installing a CUDA build is not part of this phase. The
report line prints the device that was used.

**The model runs in float32.** The repository stores the weights as bfloat16, and the
locked libraries (`sentence-transformers` 6.1.0, `transformers` 5.17.0) load them as
stored. Measured 2026-10-05 on the first trial: in that precision a "normalized" vector had
a length of 0.9984 to 1.0016, so the check before a write stopped the run, and the CPU ran
4.6 times slower. `SentenceTransformerEmbedder.load` converts the model to float32. No
vector was ever stored from the bfloat16 model. Precision changes a vector, so if it ever
becomes a setting, it joins the label.

**The libraries stay optional.** `sentence-transformers` and `torch` live in the `embed`
extra, about 4 GB on disk with the model. They are imported inside the one function that
loads the model, never at module level.

**The same types with and without the extra.** mypy sees real types when the libraries are
installed and `Any` when they are not, and `strict` can then pass in one state and fail in
the other. So the loaded model is annotated `Any` on purpose, and the function that calls
it builds the `list[list[float]]` itself. The four checks must pass in both states.

---

## The command

```
meshbowl embed run [--schema NAME] [--channel USERNAME]... [--limit N] [--refresh]
```

`embed run` is its own command (ADR-100). There is no command that chains crawl,
canonicalize and embed: the schedule that will chain them is phase 9 work. `--schema`,
`--channel` and `--limit` behave as they do in `canon run`.

**Scope.** An item is in scope when `embedding IS NULL`, or when `embedding_model IS
DISTINCT FROM` the configured label — so a vector with no label is in scope too.
`--refresh` puts every item in scope. `--channel` narrows to the items of those channels
and leaves the rest alone. `--limit` gives a short trial before a full run.

The list of item ids is read **once, at the start**, in `news.id` order. The run works
through that list and ends. So `--refresh` terminates.

**Nothing in scope.** The command prints the two report lines and exits 0. It does not
load the model and does not need the extra.

**Work.** Before loading, the command prints one line, because the first load downloads
about 1.2 GB and is otherwise silent:

```
loading Qwen/Qwen3-Embedding-0.6B@97b0c614be4d (the first run downloads about 1.2 GB)
```

Items go to the model in batches of `batch_size`. The call is synchronous and blocks the
event loop; nothing else runs on it, so there is no worker thread. Each batch is written
with an `UPDATE` by id and committed on its own: `embedding`, `embedding_model`,
`embedded_at`. The embedded count is the number of rows actually updated. A row that a
`canon run` deleted meanwhile is skipped and not counted.

**Interruption.** A plain run that was interrupted keeps its committed batches, and the
next plain run does the rest. An interrupted `--refresh` is run again with `--refresh`.

**Checks before a write.** Each vector must have exactly 1,024 numbers, all finite, and a
length within 0.001 of 1. If one fails, nothing from that batch is written, earlier batches
stay, and the run stops with exit code 1 and a message that names the batch's `news.id`
values. The run stops and does not skip: a wrong vector in the database is worse than a
stopped run, and a model that returns one is not to be trusted with the next batch.

**Report.** The numbers below show the format only. The measured run is in the section
"Frozen corpus".

```
1593 item(s): 1593 embedded, Qwen/Qwen3-Embedding-0.6B@97b0c614be4d on cpu, 84s (19.0 items/s)
schema total: 1593 items, 1593 with a vector, 0 on another model
```

The first line is this pass. Its clock starts after the model is loaded, so the download
and the load are not in it. The second line is everything in the schema, so `--channel`
and `--limit` do not narrow it (the reading ADR-090 gave `canon run`). "On another model"
counts vectors whose label is not the configured one, a missing label included. With
nothing in scope the first line is `0 item(s): nothing to embed`.

**Failures that are answers, not faults.** One line and exit code 1, no traceback:

```
the embedder needs the `embed` extra: uv sync --extra embed
could not load Qwen/Qwen3-Embedding-0.6B@97b0c614be4d: <reason>
```

---

## How it meets the rest of the pipeline

- **Re-canonicalizing a post** deletes its items and writes new ones (`replace_news`). The
  new rows have no vector, so the next `embed run` picks them up. A sentence that did not
  change is embedded again, which is simpler than carrying vectors across.
- **`canon export` does not carry vectors** (ADR-103). It writes a fixed list of fields,
  and `embedding`, `embedding_model` and `embedded_at` are not among them, so embedding a
  schema does not change its export.
- **Replay is not byte-identical** (ADR-103). Float results can differ in the last digits
  between devices and library versions. The criterion is: a second run embeds nothing.
- **Facet centroids are not built here.** `facet_values.centroid` and the nearest-value
  columns of `tag_candidates` stay null. They belong with tag promotion (ADR-021, phase 8).

---

## Code

`src/meshbowl/pipeline/embedder.py`:

| Name | What it is |
|---|---|
| `EmbedderConfig` | The `embedder:` block of `configs/models.yaml`, with `label` |
| `Embedder` | A protocol: `label`, `device`, `embed(texts) -> list[list[float]]` |
| `SentenceTransformerEmbedder` | The real one. Loads the pinned revision |
| `EmbedderUnavailable` | Raised when the `embed` extra is not installed |
| `EmbedderLoadFailed` | Raised when the libraries are there and the model does not load |
| `Embed` | The stage: `run(channels, limit=, refresh=) -> EmbedReport` |
| `EmbedReport`, `embed_totals` | The two report lines |

`Embed` is given a function that returns an `Embedder`, and calls it only when the scope
is not empty. `cli.py` gets `cmd_embed_run` and the `embed run` parser, wired like
`canon run`.

No migration. The columns and the index exist.

---

## Testing

The stage takes any `Embedder`, so every test of the stage uses a fake one: a
deterministic unit vector derived from the text. Those tests need no `torch` and run in
the normal suite.

- scope: null vector; another label; a vector with no label; `--refresh`; `--channel`;
  `--limit`
- a second run embeds nothing, writes no row and never asks for the embedder
- an embedder that fails on its third batch leaves two batches committed, and the next run
  embeds only the rest
- a vector with the wrong size, a non-finite number or a wrong length stops the run, writes
  nothing of that batch, and names its ids
- a row deleted between the read and the write is skipped and not counted
- a loader that raises `EmbedderUnavailable` gives the one-line message and exit code 1.
  The test replaces the loader; it does not hide installed packages
- a `dim` that differs from `EMBEDDING_DIM` fails at config load
- embedding a schema leaves its `canon export` bytes unchanged

### The real-model test runs on request (ADR-104)

One test loads the real model. It carries the marker `model`, and `pyproject.toml`
deselects that marker by default, so a plain `uv run pytest` never imports `torch` and
costs the same on every machine. It is run with:

```
uv run pytest -m model
```

It loads the pinned revision with `local_files_only=True`, so it never downloads. Without
the extra or without the cached model it **fails**; it does not skip. The imports happen
inside the test, and the test carries `filterwarnings("ignore::DeprecationWarning")`,
because the suite turns that warning into an error and `torch` is not ours to fix.

It checks two things a fake cannot.

**The vectors mean something.** With

- A: `OpenAI выпустила модель GPT-5 для всех пользователей ChatGPT.`
- B: `Компания OpenAI открыла доступ к GPT-5 всем пользователям ChatGPT.`
- C: `Центробанк России повысил ключевую ставку до 18 процентов.`

the similarity of A and B must exceed the similarity of A and C by at least 0.15.

**A sentence gets the same vector alone and in a batch.** A embedded alone, and A embedded
in the batch `[A, D]`, where D is B and C joined together five times, must have a
similarity of at least 0.999. This model reads the vector from the last token, so a wrong
padding setting shifts every short sentence in a mixed batch and nothing crashes.

---

## The two runs

### Frozen corpus

`embed run --schema canon_v4 --limit 10` as a trial, then `embed run --schema canon_v4`.
Done when the totals line reads 1,593 items, 1,593 with a vector, 0 on another model.

If the full run takes more than 10 minutes by its own report line, it still counts. The
duration and the rate go into `TODO.md ## Discovered` as a fact, and the owner decides
about a CUDA build.

**The soundness measurement (ADR-104).** A check that can fail, on pairs known in advance.

- *Linked pairs.* Two items from different channels, each the only item of its post,
  whose posts share a link that is not a `t.me` link. Sharing a link is a hard signal of
  the same event (ADR-015). Counted on 2026-10-04, before any vector existed: 192 pairs
  over 108 links.
- *All pairs.* Every pair of items from different channels.

For each group: the 10th percentile, the median and the 90th percentile of cosine
similarity. Computed exactly, as a join with the `<=>` operator and no `ORDER BY … LIMIT`,
so the HNSW index is not involved.

**Stop rule:** if the median of the linked pairs is not above the median of all pairs, the
vectors are not sound. Stop and report; do not tune.

Also recorded, for a human to read: the ten closest pairs of items from different channels
whose sentences differ, each pair once, with both sentences.

All of it goes into `CHANGELOG.md` with the duration and the rate of the run. The query
text goes there too, so the measurement can be repeated.

**Measured, 2026-10-05.** The full run embedded on `cpu` at 4.4 items a second, 363 seconds
for 1,583 items; the trial had done the first 10. The totals line reads 1593 items, 1593
with a vector, 0 on another model. The stop rule did not fire:

| Pairs | Count | 10th percentile | Median | 90th percentile |
|---|---|---|---|---|
| Linked | 177 | 0.6707 | 0.8296 | 0.9273 |
| All, from different channels | 1,132,263 | 0.1300 | 0.2168 | 0.3250 |

The linked pairs are 177, not 192. The count of 192 above took a pair once for each link
it shares, and 15 of those rows repeat a pair. Counted that way the median is 0.8371.

### Live channel

In `public`, on `kod_ru` — the channel with the most items per post in the corpus (291
items from 213 posts). On 2026-10-04 `public` holds 215 posts and no items; 20 of the
posts are `kod_ru`, from 2026-09-27 and 2026-09-28.

1. `alembic upgrade head`. `public` is at `0002`. The one missing migration, `0003`, adds
   the nullable column `facet_values.label_en` and nothing else.
2. `facets seed`.
3. `sweep --channel kod_ru --pages 60 --backfill`. A sweep pages back from the newest post
   until it meets a stored message, so this fetches the gap since 2026-09-28 and nothing
   older. `--backfill` only selects the slower rate of ADR-029, one request in five
   seconds.
4. `canon run --channel kod_ru --dry-run`, then `canon run --channel kod_ru --max-usd 0.25`.
   The scope is the 20 stored posts and the newly fetched ones. Expected: about 2 cents.
5. `embed run --channel kod_ru`.

**Stop rule:** if the sweep reports 60 pages, it was cut by the budget and not by a stored
message. Stop and report. A second sweep cannot close that gap: it would stop at once on
the newest posts, which are now stored.

Done when the sweep used fewer than 60 pages, the stored `kod_ru` posts span at least
seven days, the channel has items, and none of its items is without a vector. The post,
item and vector counts and the cost go into `CHANGELOG.md`.

---

## Out of scope

No clustering, no thresholds, no arbiter. No facet centroids. No scheduler and no chained
command. No change to the Docker image. No CUDA setup. No engagement snapshots: a live
sweep still discards views and reactions, which `TODO.md` already records for phase 5.
