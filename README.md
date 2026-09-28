# MeshBowl

A Telegram bot that answers "топ новостей про ИИ за неделю" with a finished digest:
a short review of what happened, with links to the original posts in source
channels. One curated channel corpus, cross-channel ranking, one digest for
everyone — an editorial desk without an editor.

Russian-language technology and AI channels. The schema and prompts are
language-aware, but v1 is one language and one vertical.

## Reading order

- `PLAN.md` — the roadmap
- `TODO.md` — what is ready to execute now
- `docs/decisions.md` — every decision and why, so we do not re-litigate them

## Development

```bash
uv sync                     # dependencies
cp .env.example .env        # then fill in; .env is gitignored and stays that way
docker compose up -d postgres redis
uv run alembic upgrade head # create the schema
uv run pytest
```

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
configs/           facet vocabulary, ranking weights, model pinning, channels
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
