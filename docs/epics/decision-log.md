# Decision log

One entry per decision: what we decided and why. The point is not to re-litigate
these in a month. If a decision is overturned, keep the entry and append the
reversal rather than editing history.

Status values: **accepted** (decided, may not be built yet), **superseded**.

---

## Product

### ADR-001 — Editorial desk without an editor · accepted

**Short:** One curated channel corpus, cross-channel ranking, one digest for everyone; zero user setup. Rejected: a personal filter over channels the user adds (no value before the user works).

### ADR-002 — Public web preview as source, behind an adapter · accepted

**Short:** Scrape `t.me/s/<channel>` behind a `SourceAdapter`; no Telethon/MTProto in v1 (account-ban risk). Forward and comment counts are not available.

### ADR-003 — The unit is a news item, not a post · accepted

**Short:** The unit is a news item, not a post: the canonicalizer returns an array of items per post. Rejected: post-level units (a multi-news post pollutes every cluster).

### ADR-004 — A pipeline, not a multi-agent system · accepted

**Short:** A deterministic pipeline with LLMs at four stages. Rejected: agentic loops, an orchestrator that decides.

### ADR-005 — Editor and Renderer are separate stages · accepted

**Short:** Editor builds a neutral JSON skeleton; Renderer turns it into text. The split stays for later "voices".

### ADR-006 — The renderer never writes URLs · accepted

**Short:** The renderer writes markers `[1]`, `[2]`; code substitutes URLs from the whitelist. Rejected: the model writes URLs (losses).

### ADR-007 — Digests are precomputed per topic and period · accepted

**Short:** Digests are precomputed per topic and period; a user request is intent parsing plus a cache lookup.

## Metrics and ranking

### ADR-008 — Metrics captured at fixed post ages · accepted

**Short:** Metrics are captured at post ages +1h, +6h, +24h, +72h; `post_metrics.age_seconds` holds the real age.

Snapshots at +1h, +6h, +24h, +72h. `post_metrics.age_seconds` records the actual
age at capture.

**Why:** otherwise a Monday post and a Sunday post are not comparable inside one
weekly digest. Cron jitter means a "+24h" sample is never exactly 24h old, and the
ranker needs to know how far off it was.

### ADR-009 — The ranking snapshot age is per-period, not global · accepted

**Short:** The ranking snapshot age is per period: week ranks on +24h, day on +6h; the ER z-score is per (channel, snapshot age), with the baseline stored as of each day. Rejected: one global +24h rule (the daily digest ranks nothing recent).

### ADR-010 — Rounding: reactions are exact, views and subscribers are not · accepted

**Short:** Reactions are exact; views and subscribers are rounded and carry `is_rounded`.

### ADR-011 — Attribution: first published, forwarders excluded · accepted

**Short:** Attribution goes to the channel that published first, by the post's own timestamp; forwarders never win; tie-break lowest `channel_id`; a topic's priority channel overrides. Rejected: crawl order (arbitrary); "smallest channel" as default.

Link to the channel that published the item first, by the post's own publication
timestamp. A forwarding channel can never win first-publication. Tie-break for
identical timestamps: lowest `channel_id`. Priority channel for a topic group
overrides. "Smallest channel" stays available as a mode but is not the default.
`first_seen_at`, `published_at` and the full cluster channel list are stored
regardless of which channel we link.

**Why:** crawl order depends on our polling schedule and would be arbitrary.
Forwards carry the forwarding channel's own timestamp, so without the exclusion a
relay channel can be credited as the origin. The tie-break is deterministic and
boring on purpose — it has to be replayable.

*(Raised as D4; accepted 2026-09-24.)*

### ADR-012 — Ranking formula · accepted

**Short:** Ranking score: 0.45·log1p(independent channels) + 0.25·z_er + 0.15·z_velocity + 0.05·authority + 0.10·recency − penalties; weights in config. Validation by graded NDCG@10, at most two fitted parameters. Rejected: fitting all five weights (overfitting); a full manual ordering.

### ADR-013 — Cross-channel coverage is smoothed and independence-aware · accepted

**Short:** Coverage enters as `log1p(count)`; channels with one `owner_group` count once; the signal needs ~40 channels. Rejected: a raw count (measures copy-paste speed).

Coverage enters as `log1p(count)`, not a raw count. Channels sharing an
`owner_group` count once. Target corpus size for this signal to be meaningful is
~40 channels; 14 is enough for the vertical slice, not for trusting it.

**Why:** with 14 sources most events score 1 or 2, and Russian tech channels
rewrite each other within the hour, so a raw count partly measures copy-paste
velocity rather than significance.

**Supported by ADR-062:** the corpus runs at 131 posts/day, not the 200-320 assumed, so
the sparse coverage counts this decision was written about are even more common.

*(Raised as D2; accepted 2026-09-24.)*

### ADR-014 — Ads are detected by `erid` · accepted

**Short:** Ads are detected by the `erid` token, flagged and penalized in ranking, never dropped from storage.

## Deduplication and clustering

### ADR-015 — Two-stage dedup with hard signals first · accepted

**Short:** Two-stage dedup: hard signals first (forward origin, shared links, arxiv IDs, repos, entities), then embeddings in pgvector over 7–10 days; `join_reason` records the signal.

Stage 1, exact: a shared forward origin, shared external links, arxiv IDs, github
repos, domain+slug, named entities. Stage 2: embeddings and incremental clustering
in pgvector over a 7–10 day sliding window. `cluster_news.join_reason` records
which signal caused each merge.

**Why forwards are a hard signal:** the markup gives the origin channel *and* the
origin message id (`Forwarded from <a href="t.me/lapshamedia/8762">`), so two
channels forwarding the same post are provably the same event — no embedding
needed. Recording the join reason is what lets the eval harness attribute a bad
merge to the signal that caused it.

### ADR-016 — Embed the canonical sentence, never the raw post · accepted

**Short:** Embed the canonical sentence with Qwen3-Embedding-0.6B; the model name is stored per row. Rejected: embedding the raw post (footers and emoji poison the vector).

### ADR-017 — Two clustering thresholds, chosen by asymmetric cost · accepted

**Short:** Two clustering thresholds: `t_high` auto-merges at ~0.95 precision, `t_low` auto-rejects, an LLM arbiter takes the band between. Rejected: max-F1 (a false merge costs more than a false split); random pair sampling for labels.

`t_high` auto-merges, `t_low` auto-rejects, and the band between goes to a cheap
LLM arbiter. `t_high` is set at ~0.95 precision rather than at max F1.

**Why:** a false merge attaches a wrong claim to a wrong link; a false split only
produces a redundant digest entry. The costs are not symmetric, so max-F1 is the
wrong operating point. The arbiter recovers the recall this loses.

**How the thresholds are found:** candidate pairs are generated by kNN and kept
only where cosine falls in [0.55, 0.95] — the contested band — then sampled across
deciles within it. Pairs sharing a hard signal are auto-labelled positive; pairs
with zero shared entities and different event types are auto-labelled negative.
Only the contested middle (~120 pairs) is hand-labelled. Random pair sampling is
not used: 99.9% of random pairs are trivial negatives and teach nothing about the
boundary.

*(Raised as Q3; accepted 2026-09-24.)*

---

## Classification

### ADR-018 — Four facet axes · accepted

**Short:** Four facet axes: `domain` (max 3), `industry`, `event_type` (single), `geo` (single); English slugs; the LLM assigns them inside the canonicalizer call. Rejected: a flat tag list; entity-level values such as "LLM" as facets.

- `domain` — multi-valued, max 3: ai, software, hardware, chips, telecom, crypto,
  robotics, biotech, space, energy, transport, science
- `industry` — multi-valued, usually empty: medicine, finance, education, defense,
  manufacturing, retail, media, gaming, government, agriculture
- `event_type` — single, mandatory, with `other` as escape hatch: release, update,
  funding, m_and_a, regulation, research, incident, benchmark, personnel, market
- `geo` — single: ru, us, cn, eu, global

Slugs are English (stable DB keys); the model is shown `label_ru` — *superseded by
ADR-073: the model is shown `label_en`, and `label_ru` stays for people*. Vocabulary fits
in ~600 tokens of cacheable prompt prefix. Facets are assigned by the LLM inside
the canonicalizer call. The embedder assigns nothing — it only knows similar or not.

**Why a flat tag list fails:** "AI in robotics for medicine" is an intersection of
three axes, not a tag.

**Why `geo` was added:** "what happened in Russian tech this week" is one of the
most natural digests for this audience and is not derivable from the other axes.

**Deliberately excluded:** "нейросети", "LLM", "агенты". These are entity-level,
not facet-level; they belong to the entities table and the vector path.
Over-faceting is how this schema dies.

**`domain` gains an `other` value in ADR-064**, which also sets the fallback for each
axis when the model names a value the vocabulary does not have.

*(Raised as Q1; `geo` proposed by Claude and accepted 2026-09-24.)*

### ADR-019 — Per-assignment confidence · accepted

**Short:** Each facet assignment has a confidence; `topics.min_confidence` sets the bar per topic.

`news_facets.confidence`. Narrow digests demand high confidence; broad ones stay
generous. `topics.min_confidence` sets the bar per topic.

### ADR-020 — Vocabulary grows only through an admin decision · accepted

**Short:** The vocabulary grows only by an admin decision, after ≥5 items from ≥3 channels in 14 days; the model only proposes, into `tag_candidates`.

The model must choose from the live vocabulary. Anything else goes to
`proposed_tags` with a justification and accumulates in `tag_candidates`.
Promotion requires ≥5 items from ≥3 distinct channels within 14 days, **and** an
admin decision. Model output is normalized through `tag_aliases` before writing.

Phase 3 starts collecting the evidence (ADR-064, ADR-066): the canonicalizer writes
`tag_candidates` and `tag_candidate_items`, and recomputes the two counts on every run so a
replay cannot inflate the threshold. The queue, the decision and the backfill stay phase 8.

### ADR-021 — Near-duplicate check before promotion · accepted

**Short:** Before promotion a candidate is compared with existing facet values; a near-duplicate becomes an alias; an accepted value gets a mandatory backfill.

### ADR-064 — An unknown domain becomes `other`, never a dropped post · accepted

**Short:** An unknown domain becomes `other`, with the model's proposal in `tag_candidates`; fallbacks: `event_type` → `other`, `geo` → `global`, `industry` → dropped. Rejected: dropping or filtering off-topic posts (loses information, hides filter mistakes); forcing a wrong domain.

`domain` gains a twelfth-plus-one value, `{slug: other, label_ru: "Другое"}`. When the
canonicalizer wants a domain the live vocabulary does not have, the item is assigned
`other` and the model's own proposal goes to `tag_candidates` alongside it. The post is
never dropped and never forced into a wrong domain. Each axis gets a defined fallback:
`domain` → `other`, `event_type` → `other` (already present), `geo` → `global`,
`industry` → the value is dropped, since that axis is allowed to be empty.

**Why this was not already true:** `event_type` had an `other` escape hatch from the
start and `domain` did not, although `domain` is equally required. Nothing in ADR-018
said what to do when none of the twelve tech domains fit.

**The measurement that forced the question.** On the frozen corpus, the three largest
channels — `whackdoor`, `provod`, `technomotel` — are 41% of all 1,839 posts, and much
of what they publish is not tech news: an Emmy sweep for an Apple series, a Viking metal
festival in Norway, a Genshin stress-ball figurine, a Smeshariki K-pop single. In a
random sample of 16 posts with text, about 6 were tech or AI news. None of ai, software,
hardware, chips, telecom, crypto, robotics, biotech, space, energy, transport or science
describes a music festival. `industry` has `media` and `gaming`, but it is optional and
cannot stand alone.

**Why keep them rather than filter them out.** A filter at canonicalization time throws
away information that cannot be recovered without paying the LLM again, and it hides its
own mistakes: an event missing from a digest looks like a clustering failure rather than
a filter that was too eager. Marking them keeps the corpus whole, makes the share
countable, and turns the model's repeated proposals into evidence about what the
vocabulary is missing. This is the shape ADR-014 already uses for ads — flagged and
penalized downstream, never dropped from storage.

**No migration.** `facet_values.slug` is a plain text column with a uniqueness
constraint per axis and no CHECK, so a new value is a `configs/facets.yaml` edit plus a
re-seed.

**The cost, recorded rather than resolved.** Roughly 900 items will carry `domain=other`.
They share the vector space phase 5 clusters over and they sit in every phase 7
denominator, so phase 5 will most likely need a `domain != other` filter on its
clustering input. That is a phase 5 decision and this entry does not make it.

**ADR-020 is unchanged.** The model proposes; it never writes a new value. Promotion
still needs ≥5 items from ≥3 channels within 14 days *and* an admin decision. A future
sub-system that populates the vocabulary more automatically would have to amend ADR-020
first; the evidence phase 3 collects is the same either way.

*(Accepted 2026-09-29, from the phase 3 brainstorming session. Extends ADR-018; leaves
ADR-020 and ADR-021 intact.)*

### ADR-022 — Channel identity is the canonical username · accepted

**Short:** Channel identity is the canonical username from `data-post`, lowercased; alternates go to `channel_aliases`.

### ADR-023 — Channel role is derived, reviewed, and never gates ingestion · accepted

**Short:** Channel role is derived from 30-day counters plus one LLM profile pass per month, reviewed by the admin, and never gates ingestion. Rejected: a hand-set label (goes stale); gating ingestion by role (stops the data that would overturn it).

## Query and output

### ADR-024 — Query resolution runs two paths · accepted

**Short:** Query resolution runs two paths: a facet filter where the query maps cleanly, vector search always, then merge and re-rank.

### ADR-025 — Cache-miss policy · accepted

**Short:** Cache miss: ~10 catalogue topics; above a confidence threshold serve the cached digest, below it build an ad-hoc digest from the vector path, rate-limited; every query is logged to `topic_demand`.

v1 publishes a catalogue of ~10 topics. The query parser maps a query to the
nearest with a confidence. Above threshold, serve the cached digest. Below, build
an ad-hoc digest from the vector path — one Editor and one Renderer call,
rate-limited, cached by normalized query. Every query and its match quality is
logged to `topic_demand`.

**Why:** users type open vocabulary while we precompute a fixed matrix. The
catalogue then grows from measured demand rather than from guesses.

*(Raised as D5; accepted 2026-09-24.)*

### ADR-026 — Digest format · accepted

**Short:** Digest format: week 7±2 items of 90–130 words, day 4±1 items of 60–80 words; at most three extra links; rendered output capped at 3,800 characters.

### ADR-027 — Periods: day and week only; week is rolling · accepted

**Short:** Periods are day and week; the week is a rolling 7 days rebuilt daily, plus a Monday edition. Rejected: monthly digests in v1 (deferred).

### ADR-028 — Validator normalizes before matching · accepted

**Short:** The validator matches names and numbers against the skeleton over normalized forms: lemmas, numerals, transliteration. Rejected: plain substring matching (false alarms).

## Infrastructure

### ADR-029 — Polite scraping · accepted

**Short:** Polite scraping: one global token bucket at ~0.3 req/s, a per-host circuit breaker on throttle signals, a daily request budget. Rejected: per-channel parallelism; UA rotation (evasion).

One **global** token bucket at ~0.3 req/s, not per-channel parallelism — a full
sweep of 14 channels takes ~45s. HTTP/2, one connection pool, a plain realistic
user agent, `Accept-Language: ru`. No UA rotation.

Throttle detection reads `fetch_log`: HTTP 429 or 403; **a 200 that parses to zero
posts** (soft block); response time above 3× the rolling median; a `?before=`
cursor returning an identical page. Any of those trips a per-host circuit breaker
held in Redis — exponential backoff with jitter from 60s, capped at 30 min, plus an
alert to the admin. A hard daily request budget in config prevents a bug from
hammering the source. Corpus backfill runs once, overnight, at 1 req/5s.

**Why no UA rotation:** that is evasion posture, and it is the wrong relationship to
have with the source.

A fifth signal, for a fetch that gets no response at all, is added by ADR-050.
The response-time signal no longer trips on its own: ADR-057 requires three slow
fetches in a row, for the same reason ADR-050 requires three silent ones.

*(Raised as Q7; accepted 2026-09-24.)*

### ADR-030 — Crawl and snapshot cadence · accepted

**Short:** New-post sweep every 30 min per channel; a 10-min worker batches due metric snapshots by channel.

New-post sweep every 30 min per channel. A worker every 10 min finds posts whose
+1h/+6h/+24h/+72h mark has come due and batches them by channel — one page fetch
covers up to 20 posts, so many due snapshots collapse into one request. Subscriber
count is taken from the page header on the day's first fetch, at no extra cost.

**Measured basis:** the busiest channel in the corpus posts ~54 times a day, and a
page holds 5–20 posts, so a 30-minute sweep cannot miss posts.

### ADR-031 — Page size is never assumed · accepted

**Short:** Pagination follows observed message ids; page size is never assumed.

### ADR-032 — Post text excludes nested text nodes · accepted

**Short:** Post text is extracted inside each message container and excludes nested link-preview and reply-quote text.

### ADR-033 — LLM provider and model pinning · accepted

**Short:** OpenRouter; models pinned to dated versions; provider pinned with `allow_fallbacks: false`; every call logged to `llm_calls`; an `LLMProvider` interface. Rejected: floating aliases; unpinned providers (8× price spread, some without structured outputs). Amended by ADR-069 for the canonicalizer.

OpenRouter, separate key, `.env` gitignored from the first commit. Models pinned to
dated versions, never floating aliases. Provider pinned via `provider.order` with
`allow_fallbacks: false`. Prompt caching with static content first. Every call
logged to `llm_calls` with model, stage, tokens, cost and latency. The provider sits
behind an `LLMProvider` interface so a local model can be compared on our own data.

Verified on openrouter.ai, 2026-09-24:
| Role | Model | $/Mtok in / out |
|---|---|---|
| Canonicalizer, arbiter, editor, classifier | `deepseek/deepseek-v4-flash-0731` | 0.065 / 0.18 |
| Renderer | `anthropic/claude-sonnet-5` | 2.00 / 10.00 |
| Query parser | `openai/gpt-5-nano` | 0.05 / 0.40 |

**Why provider pinning matters, with numbers:** DeepSeek V4 Flash is served by 29
providers at quantizations from fp4 to bf16 and prices from $0.05 to $0.44 in — an
8× spread on the same model id — and six of them do not support structured outputs.
Pin DeepInfra or OpenInference (both fp8, both support structured outputs, both
cheapest tier).

**Amended by ADR-069 for the canonicalizer.** That stage runs `qwen/qwen3.7-flash` on
Alibaba with thinking off, because DeepSeek V4 Flash billed 4,503 output tokens a call to
return about 9% of them as content. The table above is also out of date: the
`deepseek-v4-flash-0731` rates were re-verified on 2026-09-30 as 0.01 / 1.28, not
0.065 / 0.18. Everything else in this entry stands, including the pinning rule itself —
ADR-069 records where it could not be kept.

### ADR-034 — No batch endpoints in v1 · accepted

**Short:** No batch endpoints in v1; the interface stays batch-capable. Rejected: batch now (dearer on the cheap tier, 24h SLA).

### ADR-035 — Stack · accepted

**Short:** Stack: Python 3.12+, aiogram 3, Postgres + pgvector, Redis, arq, Docker Compose, httpx + selectolax, FastAPI + SQLAdmin; enum-like columns are text with CHECK; SQLAlchemy `<2.1`; no `.python-version`. Rejected: APScheduler; Go for the scraper; native PG enums.

### ADR-044 — Local service lifecycle and the port variable · accepted

**Short:** `postgres` and `redis` restart `unless-stopped`; `app` does not. `POSTGRES_PORT` is read twice, so free the host port rather than change the variable.

### ADR-045 — `mypy --strict` is a gate on `src/meshbowl`, and JSONB types follow their producer · accepted

**Short:** `mypy --strict` on `src/meshbowl` is a gate; a JSONB column takes its producer's type, else `dict[str, Any]` with the phase that will tighten it. Rejected: per-module `strict = false`; guessed shapes for unbuilt phases; `tests/` in the gate.

### ADR-046 — The decision log lives in `docs/epics/` · accepted

**Short:** The decision log lives at `docs/epics/decision-log.md`. Rejected: `docs/decisions.md` (the workflow skills read `docs/epics/`).

### ADR-048 — A content hash decides when a stored post changed · accepted

**Short:** `posts.content_sha256` over the parsed content fields decides when a stored post changed; a new hash resets `canonicalized_at`; a NULL stored hash is only filled in. Rejected: `raw_html_sha256` for this (moves with view counts); capturing the `edited` label (no timestamp).

### ADR-049 — The collector writes `is_ad` and `erid` · accepted

**Short:** The collector fills `is_ad` and `erid` by scanning text and links for an `erid` token. Rejected: a legal-disclosure text rule (adds nothing); text only (misses half the ads); detection in an adapter.

### ADR-050 — Silence is a throttle signal, after three in a row · accepted

**Short:** A fetch with no response counts per host; the third in a row trips the breaker as `no_response`; `throttle_signal` is written only on the tripping fetch. Rejected: trip on the first failure (noise skips the sweep).

### ADR-051 — The parser repairs Telegram's double-escaped hrefs · accepted

**Short:** The parser unescapes each `href` one further level, because `t.me/s` double-escapes `&`. Nothing else about a link changes. Rejected: touching the forward href (no query string there).

### ADR-056 — `db/models.py` declares every index, and a test proves the migrations agree · accepted

**Short:** `db/models.py` declares every index, also raw-SQL ones; a test compares `alembic upgrade head` with the models. Rejected: excluding the index in `env.py` (models stay wrong); `alembic check` as a manual step.

### ADR-057 — A slow page is a throttle signal, after three in a row · accepted

**Short:** A slow page trips the breaker only after three in a row (`detection.slow_consecutive`); slow fetches stay out of the baseline; the capture manifest records `duration_ms`. Rejected: an absolute millisecond floor; one shared threshold with silence; a signal on a non-tripping fetch.

### ADR-059 — The check list names the commands, not a test count · accepted

**Short:** The check list names the commands, not a test count; the count lives in `CHANGELOG.md`. Rejected: a count in `CLAUDE.md` (drifted); a machine-checked floor (guards nothing new).

### ADR-060 — A tolerated silent fetch logs at warning, a tolerated slow one at info · accepted

**Short:** A tolerated silent fetch logs at warning, a tolerated slow one at info, because only the silent one loses the rest of a channel. Rejected: one helper for both; both at one level; a signal on the tolerated fetch.

### ADR-065 — The LLM cache is a provider decorator, and every call is logged · accepted

**Short:** The LLM cache is a `CachedProvider` decorator; every call writes one `llm_calls` row, cache hits too; only validated answers are cached; prices live in one map keyed by model id. Rejected: a cache inside the provider or inside each stage; the provider's reported cost.

`CachedProvider` wraps any `LLMProvider` and satisfies the same Protocol, so the cache is
composed in at the call site — `CachedProvider(OpenRouterProvider(...))` — rather than
built into the provider or into each stage. Every call writes one `llm_calls` row,
**cache hits included**, with `from_cache=true` and `cost_usd=0`. The provider never
writes that row: it returns an `LLMResult` and the caller inserts it, adding `ref_table`
and `ref_id`.

**Why a decorator.** Five stages will call a model. A cache inside `OpenRouterProvider`
could not be tested without stubbing HTTP, and a cache inside each stage would be written
five times with five subtly different keys. As a decorator, the arbiter, editor, renderer
and query parser all get free replay without knowing a cache exists, and a test either
swaps the inner provider for a fake or keeps the cache and asserts the inner provider was
never reached.

**Why cache hits are logged too.** "The second run costs nothing" is the phase 3 exit
criterion. Unlogged hits make it unverifiable, and the cache-hit rate is the first number
to look at when a replay unexpectedly costs money. A hit reports the stored token counts
with zero cost and a latency measured on the file read, so both "what did this run cost"
and "what would it have cost cold" stay answerable.

**Only a validated answer is cached.** A response is written after it parses as JSON and
passes the request schema. Transport errors, 429s, 5xx and schema-invalid bodies are
never stored, or the first bad afternoon would be frozen into every later replay.

**Prices move out of the stage entries.** `configs/models.yaml` declares `price_in` and
`price_out` on three of six stages, and the three without them run the same model as the
canonicalizer. Prices become a `prices:` map keyed by model id; stages keep routing only.
Cost is always computed from that table and never read from the provider's reported
figure, so a renamed provider field cannot turn the cost history into silent zeros. A
stage naming a model with no price raises at load time.

*(Accepted 2026-09-29, from the phase 3 brainstorming session. Implements ADR-037;
follows ADR-033.)*

### ADR-066 — A canonicalization run is concurrent, capped in dollars, and replaces per post · accepted

**Short:** `canon run` sends 8 requests in flight, stops at `--max-usd`, replaces news per post in a transaction, and recomputes tag-candidate counts. Rejected: sequential calls (90 minutes); replace per snapshot (wipes other channels); incremented counts. Amended by ADR-076: the 8 are a sliding window, not groups.

### ADR-067 — Ruff is in the gate, and the formatter leaves Markdown alone · accepted

**Short:** `ruff check .` and `ruff format --check .` are in the gate; `line-length = 100`; the formatter skips `*.md`. Rejected: lint only; dropping ruff; formatting Markdown; a hook or CI. Amended by ADR-068.

### ADR-068 — Cyrillic is allowed to look like Latin · accepted

**Short:** `allowed-confusables` lists the 23 Cyrillic lookalike letters; RUF001–RUF003 stay on. Rejected: rewording the words; ignoring the rules outright; escaping each letter.

### ADR-069 — The canonicalizer runs Qwen3.7 Flash with thinking off · accepted

**Short:** The canonicalizer runs `qwen/qwen3.7-flash` on Alibaba with reasoning off; the pin is provisional and has no dated version; the price table was re-verified. Rejected: DeepSeek V4 Flash (reasoning tokens, $10.62 per corpus); a `max_output_tokens` cap alone; raising the cost criterion.

The canonicalizer stage moves from `deepseek/deepseek-v4-flash-0731` to
`qwen/qwen3.7-flash`, pinned to the only endpoint that serves it, Alibaba, with
`reasoning: {enabled: false}` on every request. `StageRouting` gains a `reasoning`
tri-state: `None` sends nothing and leaves the model's default, `false` turns thinking
off. Amends ADR-033 for this stage only; the arbiter, editor and channel profiler still
name the DeepSeek model and have not been measured. The four price rows were re-verified
against the live OpenRouter model list on 2026-09-30.

**What the first corpus run measured.** The run was started against the frozen corpus and
stopped after 16 posts. DeepSeek V4 Flash billed 1,922 input and **4,503 output tokens per
call** at 161s mean latency. Across 23 real answers the returned JSON was 5% to 18% of the
billed output, median about 9%: one post of 1,265 characters produced 13,442 output tokens
and two news items totalling 197 characters. The missing 90% is reasoning — tokens the
model generates, bills for, and never returns as content. That put the corpus at **$10.62
and 10.3 hours at 8 in flight**, against ADR-040's $0.14, the epic's $0.28 and its ~12
minutes. The one-dollar exit criterion was not close.

**Thinking off was measured, not assumed.** One call per mode on the same post, same
model: thinking off returned 1,030 output tokens in 10.4s for $0.000187; thinking on
returned 5,244 output tokens in 49.0s for $0.000735. **5.1x the output tokens and 3.9x the
money, for content of the same size** — 3,446 characters against 3,366. Whatever the
thinking bought on that post, it was not more answer. At those rates the corpus lands near
$0.34 and 40 minutes, which clears the criterion with room.

**The price table was stale, and that is the more dangerous half of this.** The
`deepseek-v4-flash-0731` output rate was recorded as $0.18/Mtok and is really $1.28 — 7.1x
low. ADR-065 computes cost from that table and never from the figure the provider reports,
which keeps the history stable but means a stale row makes it fiction. The stopped run
reported $0.0150 and had actually spent about $0.0925, and the projection it produced was
$1.72 against a real $10.62. The input rate was wrong the other way, $0.065 recorded
against $0.01 live. Sonnet 5 and gpt-5-nano were checked against the same response and
were already right. No test can catch this: pinning the live price would need a network
call, and no test in this repository makes one. The mitigation is the date in the comment
and re-verifying when a cost surprises.

**A pin without a dated version, knowingly.** ADR-033 says models are pinned to dated
releases and never floating aliases. OpenRouter lists no dated variant of
`qwen/qwen3.7-flash` — the catalogue has `qwen3.7-flash`, `qwen3.7-max` and
`qwen3.7-plus`, and the only `-latest` style ids are prefixed `~`, which this one is not.
So the rule is broken here because it cannot be kept, not because it stopped mattering. The
exposure is that Alibaba can change what that id serves underneath us. It is accepted for
now because the A/B below has to run anyway, and it re-measures exactly what would drift.

**Why the single provider is not the ADR-033 risk it looks like.** That decision pins
providers because DeepSeek V4 Flash is served by 29 of them at an 8x price spread and six
without structured outputs. `qwen/qwen3.7-flash` has exactly one endpoint, Alibaba, with
structured outputs and a toggleable `reasoning` parameter. There is no spread to pick from,
so `provider_order: [Alibaba]` with fallbacks off states the only choice rather than
selecting among many. The flip side is that one provider is one point of failure, with no
second endpoint to fall back to even if fallbacks were allowed.

**Alternatives considered.** *Cap `max_output_tokens`*: bounds the bill, but clips a
genuinely long answer into a schema failure and silently trades posts for budget — it
treats the symptom, since the reasoning tokens are generated either way. *Turn reasoning
off on DeepSeek and keep it*: plausible and untested, and it leaves the 7.1x output rate,
which is 10x Qwen's. *Raise the criterion to $2*: no code change, but $10.62 is not $2, and
the 10-hour duration kills the fast iteration loop this phase exists to create.

**This pin is provisional and the comparison is owed.** Three entries sit in `## Discovered`
under phase 3: Qwen3.7 Flash against Qwen3.8 Flash and DeepSeek V4.1 Flash on the same
corpus, and Qwen3.7 Flash with thinking against without. The second one has a measurement
on a single post and nothing on output quality, which is the part that actually decides it.
Until those run, "Qwen3.7 Flash, thinking off" is the cheapest thing that clears the
criterion, not the best thing available.

**How that comparison will be judged, agreed 2026-10-01 — superseded the same day by
ADR-072.** The comparison is no longer global: ADR-072 runs three challenger configurations
only on the posts where this pin fails a gate, and records the answers instead of judging
them. So there is no corpus-wide disagreement share to clear and no hand-judged sample to
draw, which is what both rules below rest on. The paragraph stays because the reasoning in
it is why ADR-072 records rather than decides. What it said:

> Two rules were settled ahead of
> the run, because a comparison with no rule gets argued backwards from whatever it produces.
> *The judge*: both arms run, a mechanical diff locates every post where they disagree, and a
> bounded sample drawn only from those disagreements is hand-judged — roughly 40 to 60 posts.
> Mechanical numbers alone can show that thinking changes the answer, never that the change is
> better, and an LLM judge would add a third model's bias to the question. *The bar*: thinking
> on wins only if the arms disagree on at least 10% of posts **and** it is judged better on at
> least two thirds of the sampled disagreements. The binding constraint is time, not money —
> 2.3 hours against 30 minutes per corpus run is the iteration loop phase 3 exists to build,
> while the money is $0.35 against $0.13. Two things have to land before either comparison can
> run: `reasoning` is missing from `cache_key`, so flipping the flag serves the other arm's
> cached answers, and ADR-071's verified fragment share is the one mechanical quality signal
> this stage has.

*(Accepted 2026-09-30, from the phase 3 corpus run.)*

### ADR-070 — A response is bounded in tokens and in time · accepted

**Short:** A response is bounded: 4,000 output tokens and 120 s for the canonicalizer; truncation is not retried; the cap is in the cache key. Rejected: the cap alone; the deadline alone; a lower read timeout; fewer attempts.

`StageRouting` gains `max_output_tokens` and `total_timeout_s`. The canonicalizer sets
them to 4,000 tokens and 120 seconds. A response truncated at the cap is **not** retried.
The effective cap goes into the cache key. Extends ADR-033 and ADR-037.

**What happened.** The first Qwen3.7 Flash run over the frozen corpus reached 64 posts at
$0.000097 each and 4.8s mean latency — $0.18 and about 20 minutes projected, comfortably
inside the phase 3 criterion — and then stopped dead. One post produced a **237,288
character truncated JSON response**. The post was not large: the stalled chunk of 8 held
posts of 43 to 663 characters, so this was the model looping, not a hard input. Seven
minutes went into generating it, the body failed to parse, and the provider retried and
began generating it again.

**Nothing bounded it, for two separate reasons.** `max_output_tokens` was `None` for this
stage, so no `max_tokens` was ever sent. And httpx's `timeout` — 90s here — is applied to
connect, read, write and pool individually, which makes it a gap-between-bytes timeout and
not a deadline. A response that keeps trickling bytes never trips it, however long it runs.
Those are different failures and each one needed its own answer, which is why both bounds
land together rather than one standing in for the other.

**Why the cap is 4,000 and the deadline 120s.** Measured output on this stage is 367 tokens
per call; a ten-item digest post would be perhaps 2,000. 4,000 is roughly ten times the
mean and still stops a 100,000-token loop at once. Generating the full cap takes about 73s
at the observed rate, so 120s sits past any legitimate call while still bounding the
pathological one. A normal call meets neither bound.

**Truncation is not retried, and that is the part worth keeping.** A body cut off by our own
cap will be cut off at the same place on the next attempt, because the cap is deterministic
and the temperature is 0. Retrying it pays three times for one useless answer, and turns a
73-second failure into a 3.6-minute one. `finish_reason: length` is the signal, and it comes
back as a non-retryable error. Every other schema failure stays retryable, because those do
sometimes come back clean.

**The cap is in the cache key.** A truncated answer is a different answer. `output_cap` is
one function in `routing.py` that both `build_body` and `cache_key` call, so the body and
the key cannot disagree about what bound applied — the failure that would otherwise be
possible is a capped run serving an uncapped cached answer, or the reverse, with no way to
tell from the file. Changing the cap therefore invalidates the cache, exactly as changing
the prompt does (ADR-037).

**What this costs.** A post that genuinely needs more than 4,000 output tokens now fails its
schema check and is skipped, and the run reports it. That is the trade ADR-066 already
describes for a failed post, and the alternative — an unbounded response — was measured at
seven minutes and $0.013 per attempt for nothing. The cap treats an over-long answer as an
error rather than truncating it into the database, which is right: half a JSON document is
not a partial answer, it is no answer.

**Alternatives considered.** *The cap alone*: fixes the observed failure, but leaves a
response that hangs below the cap unbounded in time. *The deadline alone*: bounds the wall
clock but not the bill, since the tokens are generated either way, and it cannot tell a
loop from a slow provider. *Lower the read timeout*: does nothing, because the mechanism is
a steady stream and not a silence. *Raise `MAX_ATTEMPTS` down to 1 for this stage*: would
mask both problems by giving up sooner on failures that really are transient.

*(Accepted 2026-09-30, from the phase 3 corpus run.)*

### ADR-071 — The fragment is mandatory, and the match tolerates typography · accepted

**Short:** `fragment` is required and non-empty; a null now means the quote failed verification; the match normalizes typography and stays an exact substring; the model's text is stored. Rejected: null as a legal answer; a fragment derived in code; whitespace-only matching; a fuzzy match; `maxLength`.

### ADR-072 — Where Qwen3.7 Flash fails, three other configurations are recorded, not used · accepted

**Short:** `canon probe` re-asks three other configurations on posts that fail two SQL gates and writes the answers to a committed file under `eval/probes/`; nothing goes to `news`; `reasoning` joins the cache key. Rejected: thinking as a production fallback; a full-corpus A/B; probe answers in the database.

A new `canon probe` command finds the posts the canonicalizer handled badly, asks three
other configurations the same question, and writes every answer to
`eval/probes/<snapshot>_<date>.jsonl`. It writes nothing to `news`. Qwen3.7 Flash stays the
canonical answer. `reasoning` joins `cache_key`. Extends ADR-069 and ADR-071; decides no
model.

**Two gates define "failed", and both are plain SQL.** Gate 1 is `news.fragment IS NULL` —
after ADR-071 that means one thing only, that the model asserted a quote the post does not
contain. Gate 2 is a post with at least 600 characters of text and no `news` rows at all.
The threshold is measured, not picked: the median producing post is 371 characters and the
median empty post is 209, so a post past 600 that yields nothing is unusual. 51 such posts
exist in the frozen corpus. Neither gate needs a new column, a new counter or a new table —
the state they read is already stored, which is why this is a query and not a pipeline
change.

**Three arms, one pass, the same posts.**

| Arm | Reasoning | Estimated at ~150 posts |
|---|---|---|
| `qwen/qwen3.8-flash` | off | $0.05 |
| `deepseek/deepseek-v4.1-flash` | off | $0.02 |
| `qwen/qwen3.7-flash` | **on** | $0.03 |

The first two answer whether a stronger model without reasoning does better. The third
answers whether reasoning is worth testing at all, directly rather than by inference. Two
arms would have left that second question to an argument: if both stronger models failed the
same posts, those posts are probably genuinely not news or genuinely unquotable, and
reasoning would likely not help either. That is sound and it is still an inference. The
third arm costs $0.03 and replaces it with a measurement, and the gate set is derived once,
so collecting it later would mean re-deriving the set and paying twice.

**Recorded, not applied — this is the whole point.** An earlier draft of this decision made
thinking a production fallback: a failing post would be re-asked with reasoning on, and the
new answer accepted if it cleared the gate that fired. It was dropped before it was built,
because it answers the cheapest question first. Whether reasoning helps is one hypothesis
among three, and the expensive thing is not the call — it is wiring a second configuration
into the write path before anyone has seen evidence that any of the three is better. The
probe gathers that evidence for a dime and leaves the pipeline alone.

**The file is self-sufficient and committed.** Per post and arm it carries the gate that
fired, the model, the provider, the reasoning flag, the raw response, the parsed items with
their facets and entities, whether each fragment verified, usage, cost and latency — plus
Qwen3.7 Flash's own baseline answer for the same post. A later session should need this one
file and nothing else. It is committed, unlike `eval/exports/`, which ADR-063 git-ignores
because it scales with the channel count: 150 posts times three arms does not, and it is the
evidence behind a model decision.

**`reasoning` joins `cache_key`, and it had to.** `cache.py` hashed model, provider order,
temperature, system, user, schema and the effective output cap — not the reasoning tri-state
ADR-069 added. Arm 3 is the same model with the same prompt and differs only in that flag,
so without the fix it would have been served the baseline's cached answer and reported no
difference. ADR-037's premise is that the key covers everything that can change the answer,
and reasoning demonstrably changes it: 5,244 output tokens against 1,030 on the one post
measured. Including the field changes every existing key. That is why this lands bundled
with the cold corpus run already scheduled after the prompt moves to English — one cold run
pays for the prompt change, ADR-071 and this together.

**Arm 3 needs looser bounds than ADR-070 set.** That decision chose 4,000 tokens and 120
seconds from a measured mean of 220 output tokens and a generation rate that fills the cap in
about 73 seconds. A reasoning answer runs about 5.1x longer, so the same ten-times-the-mean
logic gives roughly 8,000, and the 49 seconds measured against 10.4 makes 120 too tight.
Arm 3 therefore carries 8,000 and 240s; arms 1 and 2 keep ADR-070's values. The cap is in the
cache key, so the three arms cannot collide through it either.

**Two things get verified live before the run, because one of them has already burned us.**
The price table is re-checked against the live OpenRouter model list: ADR-069 found the
`deepseek-v4-flash-0731` output rate recorded 7.1x low, which made every cost this project
had logged fiction. And `deepseek/deepseek-v4.1-flash` needs the ADR-033 provider pass that
Qwen does not — it is served by 34 endpoints spanning $0.0198 to $0.60 on input, three of
which drop structured outputs. Qwen3.8 Flash is Alibaba-only, like Qwen3.7.

**Nothing here decides a model.** The output is data and the judging method is deliberately
left open. Fixing it now would mean choosing a rule before anyone has seen what the arms
disagree about, which is the mistake ADR-069 made when it pinned a model on one post's
evidence.

**Alternatives considered.** *Thinking as a production fallback*: described above — cheap to
run, but it commits the write path to a hypothesis nobody has tested. *A full-corpus A/B
across three models*: the straightforward comparison, and about 30 times the calls to answer
a question that only concerns the posts where the current pin fails. *Probe the whole corpus
with one challenger instead of the failures with three*: more data per arm, less coverage of
the question — the failures are where the information is. *Store the probe in the database*:
queryable, but it would put non-canonical answers in the same tables every later stage reads,
and ADR-063 keeps the news layer as the one authority.

*(Accepted 2026-10-01, from the phase 3 fragment brainstorming session, continued.)*

### ADR-073 — Instructions are English, the post keeps its language · accepted

**Short:** Canonicalizer instructions are English; the post and `canonical_sentence` keep the post's language; the vocabulary shows slug plus `label_en`; the quote is one contiguous span. Rejected: sentences always Russian or always English; bare slugs; Russian labels; a per-language vocabulary; Jev for facets. Its "no schema text" part is superseded by ADR-074.

### ADR-074 — The schema text stays in the prompt · accepted

**Short:** The JSON schema text stays at the end of the system prompt, compact, about 420 tokens a call. Rejected: no schema text (empty `domain` on most items); `minItems: 1` (not measured); a rule line naming `domain`; accepting the empty axis.

### ADR-075 — The test database is dropped and recreated every session · accepted

**Short:** The test database is dropped with `WITH (FORCE)` and recreated every pytest session. Rejected: rebuilding the `public` schema; rebuilding only on detected drift; building it with `alembic upgrade head`.

### ADR-076 — `canon run` keeps a sliding window of calls, and an entity's name ignores order · accepted

**Short:** `canon run` replaces each finished call at once, up to `concurrency` open, and writes posts in finish order; an entity's display name is the spelling that sorts first in code-point order; at the dollar ceiling open calls are awaited and discarded. Rejected: groups of 128 (ceiling overshoot up to 127 calls); a window with writes buffered into list order (unbounded buffer, most code); accepting display names that differ between cold runs (noise in run diffs); cancelling open calls at the ceiling (pays for an answer and loses it).

Amends ADR-066. Design: `docs/epics/canonicalizer.md`, "The window slides" under `canon run`,
and "Entities".

**Understanding.**

- `canon run` sent calls in groups of `concurrency` and waited for the whole group, so every
  group was paced by its slowest call.
- It exists to keep the phase 3 loop fast: every prompt or model change re-runs the corpus.
- Constraints: same cost, same answers, same export; one database session, one post written
  at a time.
- Success: a cold corpus run near 12 minutes instead of 25; replay still free and
  byte-identical.
- Non-goals: `canon probe` keeps its groups; no shared runner for later stages; the default
  stays 8.

**Measured**, by replaying the 1,836 stored latencies of the `canon_v2` run (mean 3.0 s,
p90 4.2 s, p99 19.7 s, maximum 31.4 s; the real run took 25.2 minutes):

| Pacing | Corpus run | Ceiling overshoot |
|---|---|---|
| Groups of 8, as built | 23.8 min | up to 7 calls |
| Sliding window of 8 | 11.4 min | up to 7 calls |
| Groups of 32 / 64 / 128 / 256, 8 open inside | 16.8 / 14.2 / 12.7 / 12.1 min | up to group size - 1 |
| Floor, sum of latencies / 8 | 11.4 min | — |

A replay, not a run: it ignores write time and assumes latency does not depend on load.

**Assumptions.**

1. Posts are written, and `llm_calls` rows inserted, in finish order.
2. At the ceiling no new call starts; answers not yet absorbed are discarded, as the rest of
   a group is today. The overshoot stays at most `concurrency - 1` calls.
3. A failed call does not stop the run.
4. At most `concurrency` answers are in memory.
5. The default stays 8. `--concurrency 16` replays at 5.8 minutes and was not tested against
   the provider.
6. The property "a fixed order makes a failing run reproducible" is given up; the cache
   repeats every answer.
7. The acceptance tests use a fake provider, never the network. The real duration is
   recorded by the next cold corpus run.

**Decisions.**

- *Scope is `canon run` only.* Alternatives: `canon run` and `canon probe`; one shared runner
  for every LLM stage. The probe ran once and needs whole posts in its file; the later
  stages are unbuilt, so a shared runner would guess their needs.
  Re-confirmed 2026-10-03 on the `## Discovered` entry about the probe's groups, with a
  replay of the 468 latencies in `eval/probes/2026-09-14_2026-09-27_2026-10-04.jsonl`:
  groups of 8 posts 16.8 minutes, a sliding window of 8 calls 11.3, floor 10.9. The thinking
  arm sets the pace (mean 26.5 s a call against 4.4 and 2.6). The 5.5 minutes a run were
  judged not worth new code in a tool that has run once. Also not taken: `--concurrency 16`,
  which replays at 8.7 minutes with groups and was not tested against the provider. Revisit
  if the probe starts to run after every prompt or model change.
- *Sliding window.* Alternatives and their costs are in the table and the Short paragraph.
  The window is the only option that takes the whole gain and leaves `--max-usd` as tight as
  ADR-066 made it.
- *An entity's display name is the smaller string in code-point order*, `min()` inside a post
  and `LEAST(... COLLATE "C")` against a stored row. Found by the review: "first spelling
  seen" depended on write order, the export carries the name, so two cold runs could differ.
  Alternatives: accept the difference; ordered writes. How many entities have two spellings
  was not measured. Existing rows may change their name on the next run.
- *Open calls are awaited at the ceiling, not cancelled.* The cache keeps the paid answer.
  Normal wait about 3 s; worst case about six minutes, because `total_timeout_s` bounds one
  attempt of three. The saving is about $0.0005 for seven answers. The run logs one line
  when the wait starts.

**Risks acknowledged.** The window sends about 160 calls a minute against 77. A provider
that rate-limits shows up as more failed calls, not a slower run; the next cold run compares
its failures with the 14 of `canon_v2`. A tag candidate's kept `proposed_label_ru` and
`justification_ru` are still first-seen and now depend on finish order; they are not in the
export and this decision leaves them alone.

**Design review**, one Skeptic pass over the epic, verdict REVISE, all revisions made:

| Objection | Outcome |
|---|---|
| Entity display name depends on finish order and is in the export | Accepted; the sorts-first rule above |
| The "slow call" test cannot observe writes, and hangs on wrong code | Accepted; release on the sixth call starting, with a timeout guard |
| Calls finishing in the same instant as the crossing charge are undefined | Accepted; discarded like the open ones |
| The opposite-order test is defeated by the cache | Accepted; two empty schemas, no cache decorator |
| Cancelled calls are not awaited when the loop breaks | Accepted |
| The replay assumes latency is independent of load | Accepted; failed-call count named as the check |
| The ceiling bound ignores failed calls; nothing proves open calls finish | Accepted; both reworded |
| The 120 s wait bound is per attempt, not per call | Accepted; about six minutes, awaiting kept |
| The "full window" test also passes under groups | Accepted; it asserts the bound only |
| Posts expire on commit under lazy prompt building | Rejected; `expire_on_commit=False` |
| A cache write error kills the run | Rejected; it did under groups too |

*(Accepted 2026-10-03, from the brainstorming session on the `## Discovered` entry about
chunk pacing.)*

### ADR-077 — A tag candidate's text ignores write order · accepted

**Short:** A pending tag candidate keeps the `proposed_label_ru` and the `justification_ru` that sort first in code-point order, each field picked separately; a decided candidate's text is frozen. Rejected: the text of the earliest post (the upsert must compare post dates); storing every proposal's wording (a migration for a screen that does not exist); leaving first-seen (text differs between cold runs); keeping the two fields as a pair from one proposal (a pair can have an empty half, more logic).

### ADR-078 — The prompt drops the channel's own promotion links, and a rule covers the signature · accepted

**Short:** `build_user_prompt` drops links to the post's own channel, every invite link and every boost link; rule 9 says a footer or signature is not news and the publishing channel is not the actor, except an organisation speaking about itself; stored text and `posts.links` are unchanged. Rejected: links only (both wrong sentences come from the text signature); cutting repeated signature lines in code (depends on the channel's other posts, so cache keys drift and replay is no longer free); a hand-kept signature list per channel (maintenance for ~40 channels); leaving it and amending the epic.

**Understanding.** The epic keeps the channel name out of the prompt so sentences stay
neutral for the digest reader. The name still reached the model through the channel's
self-link and through the signature in the post text. The fix must not edit stored text or
stored links, and must keep replay free and byte-identical. Success: no prompt holds a
link to the post's own channel, and the two wrong sentences no longer name the channel.
Not a goal: hiding a name that sits inside a sentence, or cutting signatures.

**Measured, frozen corpus `2026-09-14_2026-09-27`, 1,836 posts with text.** 671 posts link
to their own channel; 1,005 carry an own-channel, invite or boost link; 501 have only such
links. 1,026 posts end in a repeated signature line. In the 1,482 sentences of the
`canon_v1` export, 24 name their own channel: 17 `yandex`, 3 `kod_ru`, 2 `cyberpolice_rus`,
and 2 wrong ones (`exploitex`, `whackdoor`), both taken from the text signature. The
`canon_v2` sentences were not checked.

**Why the rule and not the cut.** The simulated cut (a trailing line repeated in ≥10% of a
channel's posts, at least 5 times) removed 2.4% of the text from 1,026 posts, emptied none
and matched nothing mid-text, but missed 32 posts with the name inside a sentence. Its rule
is a function of the channel's whole post set, so it is not stable per post. The rule costs
about 30 tokens in the cached prefix, roughly $0.002 per corpus run uncached. Whether the
model obeys it is not measured before the build; the corpus re-run measures it.

**Assumptions.** Links to other Telegram channels stay. All invite links go, not only the
channel's own. Aliases count as the own channel. The exact English wording of rule 9 is a
build detail. One cold corpus re-run (~$0.13) is accepted. If items or verified quotes
drop clearly against `canon_v2`, the work stops and reports rather than tuning the wording.

**Risk.** The model may ignore rule 9, and for 2 sentences in 1,482 the re-run gives a weak
signal either way. The declined cut stays available.

*(Accepted 2026-10-03, from a `## Discovered` entry. Amends the "passed exactly as stored"
line of the canonicalizer epic; ADR-073's user-part headers are unchanged.)*

## Evaluation

### ADR-036 — Frozen corpus stores raw HTML, not just normalized rows · accepted

**Short:** The frozen corpus keeps raw HTML, a manifest and `posts.jsonl`, so a parser change can be replayed. Rejected: normalized rows only. Partly superseded by ADR-052: raw HTML is not committed.

### ADR-037 — Deterministic replay via a content-addressed LLM cache · accepted

**Short:** Replay through a content-addressed LLM cache under `eval/llm_cache/`, keyed by a hash of model, prompt, schema and params; misses are counted.

Key = `sha256(model_id + prompt + schema + params)`, value = response JSON, stored
under `eval/llm_cache/`. First run costs money; every replay is free and
byte-identical. Cache misses are counted and reported.

**Why it is load-bearing:** without it, "cheap to re-run" is false and the harness
dies of neglect. With it, a prompt change shows its cost before it runs.

ADR-065 says how it is built: a decorator over any `LLMProvider`, logging cache hits to
`llm_calls` as well, and storing only a response that passed schema validation.

### ADR-038 — Gold labels are JSONL keyed by content hash · accepted

**Short:** Gold labels are JSONL keyed by content hash or permalink. Rejected: database row ids (change on re-import).

### ADR-039 — Metrics and the runner · accepted

**Short:** `eval.run` replays the pipeline into a scratch schema and writes metrics with `n=`; `eval.diff` prints metric deltas and a text diff of the digests.

### ADR-040 — Labeling is scoped to four hours · accepted

**Short:** Labeling is scoped to four hours and ~120 labels over a 14-day corpus, two independent weeks; event recall is labeled from a candidate list. Rejected: recall from memory (3× slower).

### ADR-041 — First four test digests · accepted

**Short:** The first four test digests: AI releases, Russian tech sector, AI in medicine, hardware and chips; chosen to break the schema.

### ADR-047 — Every field of `_probe_meta.json` is asserted, or declared unassertable · accepted

**Short:** Every field of `_probe_meta.json` is asserted by a test or marked as capture provenance; `fwd` counts the forward container class. Rejected: unasserted expectation fields (two were silently wrong).

### ADR-052 — Raw corpus HTML is kept on disk, not in git · accepted

**Short:** Raw corpus HTML is git-ignored; `posts.jsonl` and `manifest.json` with a sha256 per raw file are committed. Rejected: committing everything (permanent size in every clone); database-only freezing (no parser replay).

### ADR-053 — Capture writes files; a separate command loads the database · accepted

**Short:** `corpus capture` writes only files; `corpus load` inserts posts through `upsert_posts`. Rejected: writing posts during the crawl (a second writer to the same table).

### ADR-054 — The manifest is the resume journal · accepted

**Short:** The manifest is the resume journal: each page is appended and flushed atomically; a re-run skips recorded pages. Rejected: a separate journal file.

### ADR-055 — The window is filtered in the normalized file, not in the stored bytes · accepted

**Short:** The window filter applies to `posts.jsonl`, not to stored raw pages; `posts.jsonl` holds full `RawPost` with views and reactions, in a deterministic serialization. Rejected: trimming pages before storing.

### ADR-058 — One capture owns a snapshot, and says so in a heartbeat · accepted

**Short:** One capture owns a snapshot through `capture.lock` with a heartbeat; a marker younger than 120 s blocks a second capture; `verify` reports orphan raw files. Rejected: a `--force` flag; merging manifests; a process-id check; several workers.

### ADR-061 — A complete snapshot is read-only, and `finished_at` says the corpus is complete · accepted

**Short:** A complete snapshot is read-only: `run` checks completeness from `stops` before writing, identical manifest writes are skipped, `finished_at` is stamped only when complete. Rejected: refusing to run on a finished manifest (needs a flag); a second `completed_at` field.

### ADR-062 — The corpus is half the size every estimate assumed · accepted

**Short:** Measured corpus: 164 pages, 1,839 posts, 131 posts/day, 3.78 MB raw, about $0.14 to canonicalize; half of every estimate. ADR-013, ADR-040 and ADR-052 stand. Rejected: a 28-day window or more channels to restore volume; a test on the documented rates.

### ADR-063 — The news layer lives in the database; its export is not committed · accepted

**Short:** The canonicalizer writes the news layer to the database; `canon export` dumps sorted JSONL for byte comparison; `eval/exports/` is git-ignored. Rejected: a file as the primary store (a second loader); committing the export (grows with the channel count).

The canonicalizer reads `posts` rows and writes `news`, `news_facets`, `entities`,
`news_entities` and `tag_candidates`. `meshbowl canon export` dumps those rows as sorted
JSONL, and that dump is what the "byte-identical twice" criterion compares.
`eval/exports/` is git-ignored, beside `eval/llm_cache/` and `eval/runs/*.json`.

**Why the database and not a file, unlike phase 2.** ADR-039 already specifies that the
eval runner replays the pipeline into a scratch schema. `corpus load --schema` exists for
that. Writing the news layer to a file first would mean a second loader for the same rows
and two formats to keep in step, and phase 4's "store" step would still be waiting. Phase
2 wrote files because `raw/` is git-ignored and `posts.jsonl` is the only durable record of
a capture; nothing in phase 3 has that problem.

**Why the export exists anyway.** Comparing two database states byte for byte needs a
canonical serialization. The export is that, and it follows `posts.jsonl`'s rules — sorted
by channel, message id and item index, sorted keys, tight separators, `ensure_ascii=False`
— because without them "identical twice" is untestable. It omits row ids and timestamps,
which are not reproducible, and carries the post permalink instead.

**Why it is not committed, with numbers.** Measured on a realistic export generated from
the frozen corpus: 2.6 MB on disk for ~3,000 items, 443 KB on first commit, and about
+215 KB per later commit that rewrites every sentence — git delta-compresses JSONL well,
so the fear of "+2.6 MB every time" is unfounded. Twenty prompt iterations would cost about
4.5 MB against a repository that is 2.2 MB today. That is affordable; the reason to decline
it is that the file scales with the channel count, not with the iteration count. At the ~40
channels of ADR-013 the same window is roughly 7 MB per snapshot and at 100 channels closer
to 18 MB, with one file per frozen week and no way to prune git history afterwards.

**What is given up, and what already covers it.** A committed export would make a prompt
change a reviewable diff. ADR-039 already owns run-to-run text diffing, in `eval/runs/`
with an `eval.diff` command, and a local `diff` of two exports covers the rest. The other
loss is that a fresh clone cannot rebuild the layer for free, since the cache is
git-ignored too. That costs one cold run — $0.15 to $0.28.

*(Accepted 2026-09-29, from the phase 3 brainstorming session. Follows ADR-039; the
git-size reasoning parallels ADR-052.)*

---

## Scope and legal

### ADR-042 — Out of scope for v1 · accepted

**Short:** Out of scope for v1: voice stylization, audio, multi-language, mini app, payments, personalization, Telethon, Go.

### ADR-043 — We do not republish posts · accepted

**Short:** We do not republish posts; a digest is original text plus a link to the source.
