# Plan

A Telegram bot that answers "top AI news this week" with a finished digest: a short
review of what happened, with links to the original posts. One curated corpus,
cross-channel ranking, one digest for everyone — an editorial desk without an editor.

Decisions and their reasons live in `docs/epics/decision-log.md`. This file is the roadmap only.

---

## Phase 0 — Foundations · done

Repo skeleton, docker-compose (postgres+pgvector, redis, app), full schema as a
migration, the `SourceAdapter` contract, decision log.

## Phase 1 — Source · done

Make one channel's posts land in the database, correctly.

- `t.me/s` parser behind `SourceAdapter`, tested against the 16 saved fixtures
- Channel identity resolution: canonical username from `data-post`, aliases stored
- Collector: sweep, paginate, upsert posts, write `fetch_log`
- Polite-scraping token bucket and the throttle circuit breaker

**Done when:** all 14 channels parse from fixtures with zero exceptions, the two
alias pairs resolve to one channel each, and a live sweep stores posts.

## Phase 2 — Frozen corpus · done

Capture 14 days across all 14 channels at 1 req/5s — 164 pages and 1,839 posts in
~14 minutes, half the estimate (ADR-062). Design in `docs/epics/frozen-corpus.md`.

Three commands: `corpus capture` writes files only, `corpus load` puts a snapshot
into a database, `corpus verify` re-parses the stored bytes. Raw HTML stays out of
git; `posts.jsonl` and `manifest.json` are committed (ADR-052, ADR-053).

Everything after this point is measured against this snapshot rather than against
taste, so it comes before the first LLM stage — not after.

**Done when:** `eval/corpus/<id>/` replays to identical normalized posts twice.

## Phase 3 — Canonicalizer and the LLM layer · next

- `LLMProvider` interface, OpenRouter implementation, pinned model and provider
- Content-addressed LLM cache — the thing that makes replay free
- `llm_calls` logging from the first call, not retrofitted
- Canonicalizer: post → array of news items with facets, entities, `proposed_tags`
- Seed facet vocabulary loaded from `configs/facets.yaml`

**Done when:** the whole frozen corpus is canonicalized for under a dollar, and a
second run costs nothing and produces byte-identical output.

## Phase 4 — Vertical slice

crawl → canonicalize → embed → store, on one channel, end to end.

Qwen3-Embedding-0.6B over canonical sentences, stored with the model name.

**Done when:** one channel's week is in the database as embedded news items.

## Phase 5 — Clustering and ranking

- Hard signals: forward origin, shared links, arxiv, github, domain+slug
- Vector clustering over a 7–10 day window in pgvector
- Threshold study: kNN candidate pairs, stratified sampling, ~120 hand labels
- Two thresholds plus the LLM arbiter in the band between
- Ranker with config-driven weights, replayable without re-crawling

**Done when:** re-ranking a past week from stored data changes no input, only order.

## Phase 6 — Digest

- Editor: clusters → JSON skeleton with `allowed_entities`, `allowed_numbers`, links
- Renderer: skeleton → Russian text with `[n]` markers
- Validator: normalized entity and number matching, link whitelist, 3,800-char cap
- The four test digests from ADR-041

**Done when:** a weekly digest for `ИИ: релизы моделей` renders and validates clean.

## Phase 7 — Eval harness

Runner over the frozen corpus printing the seven metrics with sample sizes, plus a
text diff between runs. The labeling session (four hours) happens here.

**Done when:** `eval.run` finishes in under two minutes on a warm cache.

## Phase 8 — Bot and admin

- aiogram: query → intent parse → cached digest, with the miss path
- `topic_demand` logging
- FastAPI + SQLAdmin: channels, topics, priority channels, tag-candidate queue,
  channel-role queue
- Mirrored bot commands for edits from a phone

## Phase 9 — Operations

Deploy to the home Debian server. Schedules from ADR-030. Cost dashboard over
`llm_calls`. Corpus growth toward ~40 channels, seeded from observed forward origins.

---

## Deliberately not in v1

Voice stylization, audio, multi-language, mini app, payments, per-user
personalization, Telethon, Go.

## Known to revisit

- Cross-channel coverage is coarse at 14 channels and only becomes a trustworthy
  signal near 40 (ADR-013).
- Monthly digests are deferred until a month of corpus exists (ADR-027).
- Batch endpoints are skipped in v1 but the interface stays batch-capable (ADR-034).
