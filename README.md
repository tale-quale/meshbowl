# MeshBowl

A Telegram bot that answers "топ новостей про ИИ за неделю" with a finished digest:
a short review of what happened, with links to the original posts in source
channels. One curated channel corpus, cross-channel ranking, one digest for
everyone — an editorial desk without an editor.

Russian-language technology and AI channels. The schema and prompts are
language-aware, but v1 is one language and one vertical.

## Status

Updated 2026-10-23. Phases 0 to 4 of [`PLAN.md`](PLAN.md) are done. Phase 5, clustering
and ranking, is in progress.

What works today:

- **Crawler:** 14 Russian tech and AI channels, polite rate limits, and two frozen corpus
  snapshots (1,839 posts over 14 days, then 33 days). Every stage is measured against them.
- **LLM canonicalizer:** each post becomes structured news items with a quote from the
  post. 99.9% of quotes verify against the source. A full run of the first snapshot costs
  under $0.20, and a replay from the content-addressed cache costs nothing.
- **Local embeddings:** every item has a Qwen3-Embedding-0.6B vector.
- **Event clustering:** two similarity thresholds and a two-model LLM arbiter, tuned on
  about 220 hand labels. The 33-day snapshot holds 3,719 items in 2,391 events.
- **Evals:** hand-labelled gold sets and an LLM-as-judge study of three models, 339 pairs
  each, for $0.04 (`eval/clusters/canon_v7_story_study_2026-10-23.md`).
- **Quality gates:** 1,310 tests, mypy strict, ruff.

Next:

- **Story judge:** the best paid judge finds 74% of the labelled stories, which is too low.
  Free local thinking models are next to test.
- **Then:** the ranker (rest of phase 5), the digest writer and validator (phase 6), the
  eval harness (phase 7), the Telegram bot (phase 8) and deployment (phase 9).

## Reading order

- `PLAN.md` — the roadmap
- `TODO.md` — what is ready to execute now
- `docs/epics/decision-log.md` — every decision and why, so we do not re-litigate them
- `docs/epics/commands.md` — every command and check, when to run it, and whether it calls a model

## Development

```bash
uv sync                     # dependencies
cp .env.example .env        # then fill in; .env is gitignored and stays that way
docker compose up -d postgres redis
uv run alembic upgrade head # create the schema
uv run pytest
uv run mypy src/meshbowl    # strict; both green before a task is done
```

Then crawl:

```bash
uv run python -m meshbowl.cli seed-channels   # 14 channels + 2 aliases from configs
uv run python -m meshbowl.cli sweep           # newest page of every channel, ~45s
```

`sweep` takes `--channel <username>` to limit it, `--pages N` to walk further back,
and `--backfill` for the slower overnight rate. Database tests create and use a
separate `meshbowl_test` database, so they never touch the crawled corpus.

Then embed. `embed run` gives every news item a vector of its canonical sentence. The
model runs on this machine, so the two libraries it needs are an optional extra:

```bash
uv sync --extra embed                          # torch and sentence-transformers; ~4 GB with the model
uv run python -m meshbowl.cli embed run        # the first run downloads the model, ~1.2 GB
uv run pytest -m model                         # the one test that loads the real model
```

`embed run` takes `--schema`, `--channel` and `--limit` as `canon run` does, and
`--refresh` to embed items that already have a vector. With nothing to embed it loads no
model and needs no extra. A plain `uv run pytest` never loads the model. A plain `uv sync`
removes the extra again.

Requires Docker (Desktop with the WSL2 backend on Windows). The compose file is the
same one the Debian server runs, so dev and prod stay on one path.

If `docker compose up` cannot bind 5432, something else on the host owns it — often a
native Postgres install. Free the port rather than changing `POSTGRES_PORT`: that
variable is read by both compose and `config.py`, so moving it needs a matching
override on the `app` service (ADR-044).

## Layout

```
src/meshbowl/
  config.py        settings from environment
  db/              models and migrations  (25 tables)
  sources/         SourceAdapter contract; t.me/s scraper
  pipeline/        collector, canonicalizer, embedder, clusterer, ranker, editor
  llm/             provider interface, OpenRouter, the replay cache
configs/           facet vocabulary, ranking weights, model pinning, channels,
                   scraping rates and budget
eval/              frozen corpus, gold labels, runs
tests/fixtures/    saved t.me/s pages -- the parser's regression suite
```

## The parts that are easy to get wrong

- **Channel identity.** `t.me/s/zadrot` serves posts belonging to `remedia`. The
  canonical name comes from `data-post`, never from the URL you requested.
- **Post text.** Link previews and reply quotes nest their own text nodes inside a
  message container. "One text block per post" is wrong.
- **Page size.** Pages carrying media albums return 5 posts where text pages return
  20. Paginate on observed message ids.
- **Rounding.** Reaction counts are exact below 1000; view counts are always
  rounded. Do not compare them as if they were the same kind of number.
