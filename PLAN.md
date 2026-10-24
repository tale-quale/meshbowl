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

## Phase 3 — Canonicalizer and the LLM layer · done; keywords rework open

Designs in `docs/epics/llm-layer.md` and `docs/epics/canonicalizer.md`.

- `LLMProvider` interface, OpenRouter implementation, pinned model and provider
- Content-addressed LLM cache as a provider decorator — replay is free for every
  stage built later, not just this one (ADR-065)
- `llm_calls` logging from the first call, not retrofitted, cache hits included
- Facet vocabulary seeded from `configs/facets.yaml` into the database, and read from
  there — so a promoted value needs no code change
- Canonicalizer: post → array of news items with facets, entities, `proposed_tags`,
  written to `news` and friends (ADR-063)
- An unknown domain becomes `other` plus a queued proposal. No post is dropped for
  lack of a facet (ADR-064)

**Done when:** the whole frozen corpus is canonicalized for under a dollar, and a
second run costs nothing and produces byte-identical output.

Measured: 1,482 items for $0.1276 in 30 minutes, on `qwen/qwen3.7-flash` with thinking
off (ADR-069) and a bounded response (ADR-070). Replay is free and byte-identical from
the third run, not the second: a failed call is never cached, so it is re-attempted, and
a cap failure is not deterministic. `## Discovered` holds that and the item-count gap.

The hallucination guard shipped inert: `fragment` was optional in the schema, so the model
omitted it on every item and the check never ran. ADR-071 makes the quote mandatory —
shipped 2026-10-01, 87.5% verified on the 19-post fixture. The
corpus is re-canonicalized once after the prompt also moves to English, not twice.
ADR-073 designs that move: English instructions and labels. ADR-074 keeps the schema copy,
because without it the model left `domain` empty; the prefix is ~1,020 tokens, not ~600.
Shipped 2026-10-03, corpus re-run in `canon_v2`: 1,566 items for $0.1308, 92.7% of quotes
verified, `domain=other` 35.2%.
ADR-078 drops the channel's own promotion links from the prompt and adds rule 9. Shipped
2026-10-03, corpus re-run in `canon_v3`: 1,575 items for $0.1347, 93.2% verified,
`domain=other` 37.0%.
ADR-094 gives a post with an unverified quote a second try on DeepSeek V4.1 Flash; Qwen3.7
Flash stays the model for every post (ADR-095). Shipped 2026-10-04, corpus re-run in
`canon_v4`: 1,593 items, 99.9% verified, `domain=other` 37.5%, second calls $0.0358.
ADR-125 to ADR-133 replace `domain` and `industry` by free keywords and computed groups
(`docs/epics/keywords-and-groups.md`); `canon_v6` has 1,566 items and 100 groups, accepted
2026-10-06. 2026-10-07: old axes deleted; step 4 built and run, 13 parents and 97 groups.

## Phase 4 — Vertical slice · done

Crawl and canonicalize exist, so the phase is one command, `embed run`: Qwen3-Embedding-0.6B
over canonical sentences, local, stored with model and revision. Design in
`docs/epics/embedder.md` (ADR-099 to ADR-104).

**Done when:** every item of `canon_v4` has a vector, and one channel's week has gone
sweep → canonicalize → embed in the working database.

Measured 2026-10-05: 1,593 vectors in `canon_v4`; median cosine 0.83 for linked pairs, 0.22
for all pairs. Live: `kod_ru`, 123 posts over 8 days, 164 items, all with a vector, $0.0098.

## Phase 5 — Clustering and ranking · next

- Clusters of one happening, built from nothing by `cluster build`: `docs/epics/clustering.md` (ADR-164 to ADR-175)
- Signals: a forward merges; a shared link, arxiv or github only sends the pair to the arbiter
- Threshold study: about 220 hand labels in two rounds; the owner then sets `t_high`, `t_low` and the arbiter
- Vectors up to 10 days apart; the LLM arbiter takes the band, far pairs and pairs of one channel
- Two-model arbiter: Jev 1.13 answers every pair, Qwen3.8 thinking the unsure ones, zone 0.2 to 0.8 (`docs/epics/two-model-arbiter.md`, ADR-186 to ADR-190)
- Every model stage is sized for tens of thousands of posts at the lowest cost that keeps accuracy (ADR-189)
- Set 2026-10-14 (ADR-191): `t_high` 0.85, `t_low` 0.60, Jev 1.13 with Qwen3.8 thinking in 0.2 to 0.8; `canon_v6` has 1,052 clusters
- Clusters grow and have two levels, story → event → item; a new item searches the nearest open events, no item-by-item table (`docs/epics/stories-and-events.md`, ADR-192 to ADR-197); step 1 built 2026-10-15
- Event trial read 2026-10-16: a date and its event stay two events (ADR-198); an item that two young events both take merges them (ADR-199); that bridge merge built, replayed and read 2026-10-17; round 3 of labels done 2026-10-17
- A second snapshot (2026-09-28 to 2026-10-16) makes `canon_v7`, 33 days, for 200 story pairs of round 4 (`docs/epics/second-snapshot.md`, ADR-201 to ADR-203); built 2026-10-18, 3,719 items in 2,391 events
- Round 4 labelled 2026-10-18: 37 `s` of 200, 24 of them one story; a chain of attacks on one company is one story, and a label judges two sentences (ADR-205 to ADR-208)
- Step 4 designed 2026-10-19: a universal story prompt, the subject decides and a series against one target is one story, no time rule; the monthly check asks the story question, at most 5 candidates (ADR-209, ADR-212 to ADR-215); the labels audited 2026-10-19, 45 lines corrected (ADR-216); step 5 built switched off 2026-10-19; step 6a, the paid story study with three judges, run 2026-10-23 (ADR-225); next, the owner's choice for step 6b
- Ranker with config-driven weights, replayable without re-crawling; a missing sample: ADR-160; baseline: ADR-162

**Done when:** re-ranking a past week from stored data changes no input, only order.

## Phase 6 — Digest

- Editor: clusters → JSON skeleton with `allowed_entities`, `allowed_numbers`, links
- Renderer: skeleton → Russian text with `[n]` markers
- Validator: normalized entity and number matching, link whitelist, 3,800-char cap
- The four test digests from ADR-041

**Done when:** a weekly digest for `ИИ: релизы моделей` renders and validates clean.

## Phase 7 — Eval harness

Runner over the frozen corpus printing the seven metrics with sample sizes, plus a
text diff between runs. The labeling session (four hours) happens here. Skill `agent-evals` joins here (ADR-176).

**Done when:** `eval.run` finishes in under two minutes on a warm cache.

## Phase 8 — Bot and admin

- aiogram: query → intent parse → cached digest, with the miss path
- `topic_demand` logging
- FastAPI + SQLAdmin: channels, topics, priority channels, tag-candidate queue,
  channel-role queue
- Mirrored bot commands for edits from a phone

## Phase 9 — Operations

Deploy to the home Debian server. Schedules from ADR-030 (worker: ADR-158). Cost dashboard
over `llm_calls`. Corpus growth toward ~40 channels, seeded from observed forward origins.

---

## Deliberately not in v1

Voice stylization, audio, multi-language, mini app, payments, per-user
personalization, Telethon, Go.

## Known to revisit

- Cross-channel coverage is coarse at 14 channels and only becomes a trustworthy
  signal near 40 (ADR-013).
- Monthly digests are deferred until a month of corpus exists (ADR-027).
- Batch endpoints are skipped in v1 but the interface stays batch-capable (ADR-034).
- Cluster numbers change at every replay, and a replay deletes the ranker's scores (ADR-168, ADR-193).
- Group and parent numbers change at every build, so a phase 6 topic is tied to keywords
  (ADR-129). Phase 6 builds the filters (ADR-137); phase 9 schedules the paid judge (ADR-135).
