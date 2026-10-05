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

### ADR-012 — Ranking formula · accepted

**Short:** Ranking score: 0.45·log1p(independent channels) + 0.25·z_er + 0.15·z_velocity + 0.05·authority + 0.10·recency − penalties; weights in config. Validation by graded NDCG@10, at most two fitted parameters. Rejected: fitting all five weights (overfitting); a full manual ordering.

### ADR-013 — Cross-channel coverage is smoothed and independence-aware · accepted

**Short:** Coverage enters as `log1p(count)`; channels with one `owner_group` count once; the signal needs ~40 channels. Rejected: a raw count (measures copy-paste speed).

### ADR-014 — Ads are detected by `erid` · accepted

**Short:** Ads are detected by the `erid` token, flagged and penalized in ranking, never dropped from storage.

## Deduplication and clustering

### ADR-015 — Two-stage dedup with hard signals first · accepted

**Short:** Two-stage dedup: hard signals first (forward origin, shared links, arxiv IDs, repos, entities), then embeddings in pgvector over 7–10 days; `join_reason` records the signal.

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

### ADR-019 — Per-assignment confidence · accepted

**Short:** Each facet assignment has a confidence; `topics.min_confidence` sets the bar per topic.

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

That holds for an unbroken cadence only. A sweep that stops early, or the first one after
a pause, is covered by ADR-106.

### ADR-031 — Page size is never assumed · accepted

**Short:** Pagination follows observed message ids; page size is never assumed.

### ADR-032 — Post text excludes nested text nodes · accepted

**Short:** Post text is extracted inside each message container and excludes nested link-preview and reply-quote text.

### ADR-033 — LLM provider and model pinning · accepted

**Short:** OpenRouter; models pinned to dated versions; provider pinned with `allow_fallbacks: false`; every call logged to `llm_calls`; an `LLMProvider` interface. Rejected: floating aliases; unpinned providers (8× price spread, some without structured outputs). Amended by ADR-069 for the canonicalizer.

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

**Short:** The canonicalizer runs `qwen/qwen3.7-flash` on Alibaba with reasoning off; the pin is provisional and has no dated version; the price table was re-verified. Rejected: DeepSeek V4 Flash (reasoning tokens, $10.62 per corpus); a `max_output_tokens` cap alone; raising the cost criterion. The provisional status ends with ADR-095, and ADR-094 adds a second model for posts with an unverified quote.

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

**Short:** Canonicalizer instructions are English; the post and `canonical_sentence` keep the post's language; the vocabulary shows slug plus `label_en`; the quote is one contiguous span. Rejected: sentences always Russian or always English; bare slugs; Russian labels; a per-language vocabulary; Jev for facets. Its "no schema text" part is superseded by ADR-074. Its "rule 3 names no language" part is superseded by ADR-111: the model translated about 1.6% of sentences into English.

### ADR-074 — The schema text stays in the prompt · accepted

**Short:** The JSON schema text stays at the end of the system prompt, compact, about 420 tokens a call. Rejected: no schema text (empty `domain` on most items); `minItems: 1` (not measured); a rule line naming `domain`; accepting the empty axis.

### ADR-075 — The test database is dropped and recreated every session · accepted

**Short:** The test database is dropped with `WITH (FORCE)` and recreated every pytest session. Rejected: rebuilding the `public` schema; rebuilding only on detected drift; building it with `alembic upgrade head`.

### ADR-076 — `canon run` keeps a sliding window of calls, and an entity's name ignores order · accepted

**Short:** `canon run` replaces each finished call at once, up to `concurrency` open, and writes posts in finish order; an entity's display name is the spelling that sorts first in code-point order; at the dollar ceiling open calls are awaited and discarded. Rejected: groups of 128 (ceiling overshoot up to 127 calls); a window with writes buffered into list order (unbounded buffer, most code); accepting display names that differ between cold runs (noise in run diffs); cancelling open calls at the ceiling (pays for an answer and loses it).

### ADR-077 — A tag candidate's text ignores write order · accepted

**Short:** A pending tag candidate keeps the `proposed_label_ru` and the `justification_ru` that sort first in code-point order, each field picked separately; a decided candidate's text is frozen. Rejected: the text of the earliest post (the upsert must compare post dates); storing every proposal's wording (a migration for a screen that does not exist); leaving first-seen (text differs between cold runs); keeping the two fields as a pair from one proposal (a pair can have an empty half, more logic).

### ADR-078 — The prompt drops the channel's own promotion links, and a rule covers the signature · accepted

**Short:** `build_user_prompt` drops links to the post's own channel, every invite link and every boost link; rule 9 says a footer or signature is not news and the publishing channel is not the actor, except an organisation speaking about itself; stored text and `posts.links` are unchanged. Rejected: links only (both wrong sentences come from the text signature); cutting repeated signature lines in code (depends on the channel's other posts, so cache keys drift and replay is no longer free); a hand-kept signature list per channel (maintenance for ~40 channels); leaving it and amending the epic.

### ADR-079 — The dry-run output estimate is the measured mean · accepted

**Short:** `ESTIMATED_OUTPUT_TOKENS_PER_POST` becomes the mean output tokens of the non-replayed successful canonicalizer calls of the latest full run (`canon_v3`), with the source and date in its comment. Rejected: keeping the flat 350 (prices the corpus about 1.6x high against the 220 measured in `canon_v1`); a per-post model of the distribution (not needed for an estimate).

### ADR-080 — `llm_call_failed` logs the attempts actually made · accepted

**Short:** `llm_call_failed` reports the number of attempts the call made, not `MAX_ATTEMPTS`. Rejected: leaving the constant (a truncated response is not retried since ADR-070, so a one-attempt failure read as three).

### ADR-081 — The empty-answer share is the corpus, not rule 2 · dropped

**Short:** No work on the 26% of posts that return an empty array: a sample of 40 of the 468 held memes, jokes, ads and channel promotion with at most three arguable news posts, as the canonicalizer epic records, and rule 2 stays. Rejected: a counter for "wrongly empty" (nothing mechanical can tell it apart); changing rule 2.

### ADR-082 — Replay converges on the third run, and the note in `PLAN.md` is enough · dropped

**Short:** The phase 3 criterion is not reworded: `PLAN.md` already records that replay is free and byte-identical from the third run, because a failed call is never cached and a cap failure is not deterministic (15 of 16 recovered in pass 2). Rejected: caching failures (loses the recovery); rewriting the criterion of a closed phase.

### ADR-083 — Byte-identical posts are a recorded measurement, not work · dropped

**Short:** 15 of 1,836 posts (0.8%) share their exact text with another post in the frozen corpus and still become separate items, since `content_sha256` carries the permalink; this is evidence for the hard-dedup stage of ADR-015 and needs no work now. Rejected: a queue entry for it (a measurement, not a defect).

### ADR-084 — The 4% prompt-cache share of `canon_v1` is no longer true · dropped

**Short:** The provider's prompt cache served 4% of input tokens under the Russian prompt of `canon_v1` and 56% under the English prompt of `canon_v2`, so the "cache almost never engages" finding is closed; the unexplained cause stays with the `canon_v2` entry in `## Discovered`. Rejected: an explicit cache marker in the request body (nothing to fix at 56%).

### ADR-085 — The unused `industry` axis is one fact with the `domain` leak · dropped

**Short:** The "0 `industry` rows in `canon_v1`" entry is closed as a duplicate: the `canon_v2` entry on `industry` values written into `domain` (298 claims, one `industry` row) carries the same fact with its cause, and stays in `## Discovered` as `[design]`. Rejected: keeping both entries (one fact in two places).

### ADR-086 — Jev for facets stays rejected · dropped

**Short:** No work on moving facet assignment to Jev: ADR-073 already rejected it, and ADR-018 keeps the facets inside the canonicalizer call. Rejected: reopening it on a three-post measurement (Jev writes no text, so `proposed_tags` of ADR-020 would still need the call).

### ADR-087 — `canon run` charges every paid call · accepted

**Short:** `Canonicalize` charges the budget for every call it absorbs, before the failure checks, so the reported cost and `--max-usd` include failed and rejected calls. Rejected: charging only accepted answers (read 6% low in `canon_v2`: $0.1308 reported against $0.1393 in `llm_calls`); charging the calls discarded at the ceiling (ADR-076 leaves them unlogged and uncharged).

### ADR-088 — The cause of the 56% prompt-cache share is not pursued · dropped

**Short:** The provider's prompt cache serves 56% of input tokens on the English prompt and nothing is broken, so the unknown cause is not investigated; ADR-084 holds the numbers. Rejected: a study of the provider's cache (no decision depends on it).

### ADR-089 — Dates written by a run are UTC dates · dropped

**Short:** The entries dated 2026-10-04 while the local clock read 2026-10-03 18:51 are correct: the machine is on Pacific time, the code stamps with `datetime.now(UTC)`, and 18:51 PDT is 01:51 UTC the next day. Rejected: rewriting the dates to local time (the probe file name carries the same UTC date).

### ADR-090 — `canon run` also prints the totals of the whole schema · accepted

**Short:** After the pass line, `canon run` prints one line read from the schema: all items, the verified share and the `domain=other` share; the pass line and `CanonReport` keep their per-pass meaning. Rejected: leaving it (pass 2 of `canon_v3` printed "12 items, 91.7% verified" for 13 retried posts while the schema held 1,575 items at 93.2%, found only by SQL); making the pass line cumulative (a cache hit is still a post of this pass, and the per-pass cost and call counts are what a retry is judged on).

### ADR-091 — The forward share of `cyberpolice_rus` waits for the role queue · dropped

**Short:** No work on `cyberpolice_rus` being 40% forwards: the figure is 4 of 10 posts on one sampled page, and the channel-role queue of phase 8 measures every channel on real counters. Rejected: a queue entry until then (nothing can be decided from ten posts).

### ADR-092 — Forward origins as a discovery list is already in `PLAN.md` · dropped

**Short:** The entry on forward origins pointing outside the corpus (e.g. `lapshamedia`) is closed as a duplicate: phase 9 of `PLAN.md` already grows the corpus toward the ~40 channels of ADR-013 "seeded from observed forward origins". Rejected: keeping both (one fact in two places).

### ADR-093 — `corpus load` writes the aliases of its channels from the seed file · accepted

**Short:** `corpus load` files, for every channel found in `posts.jsonl`, the aliases `configs/channels.yaml` lists under that canonical username, after all channels are resolved, with and without `--schema`; a name clash or an unreadable seed file fails the load and writes nothing; the output line prints the aliases held and the aliases created. Rejected: aliases recorded in the manifest (a new manifest version and a hand edit of two read-only snapshots, ADR-061, for 2 aliases and 4 posts); `seed-channels --schema` as a separate step (a forgotten step fails silently, which is the defect); skipping a clashing alias with a warning (the same silent defect, raised in review).

### ADR-094 — A post with an unverified quote gets a second try on DeepSeek V4.1 Flash · accepted

**Short:** In `canon run`, a post whose first answer holds an item with an unverified quote is asked again, same prompt, on `deepseek/deepseek-v4.1-flash` (stage `canonicalizer_retry`, DeepInfra, reasoning off); the second answer replaces the first only when it has at least one item and every quote verifies, otherwise the first is stored as today. Rejected: a second try also for long empty posts (DeepSeek's items there are mostly brand promotion, about 5 real news posts of 43); DeepSeek for the whole corpus (4 to 5 times the price on every post, which does not hold at 200+ channels); accepting a second answer that is merely better (no rule for "better" without hand labels).

### ADR-095 — The model comparison is closed: Qwen3.7 Flash with thinking off stays · accepted

**Short:** The canonicalizer's first model stays `qwen/qwen3.7-flash` with reasoning off, and the pin of ADR-069 is no longer provisional; the probe file of ADR-072 was the evidence and no full-corpus A/B is run. Rejected: reasoning on (40 of 113 gate 1 posts fixed, 11 times the output tokens, three calls at the 8,000-token cap); Qwen3.8 Flash (98 of 113, weaker than DeepSeek V4.1 Flash at a similar price); a full-corpus run of DeepSeek V4.1 Flash (about $0.66, declined by the owner: the price does not hold at 200+ channels); a run of both challengers (about $1.30).

### ADR-096 — Cheaper endpoints for the second try are measured before any switch · accepted

**Short:** The second try of ADR-094 ships on DeepInfra, the endpoint the probe measured; up to three cheaper OpenRouter endpoints of `deepseek/deepseek-v4.1-flash` with structured outputs are then run on the same posts and recorded, and the owner picks the provider from that table. Rejected: starting on the cheapest endpoint (quantization differs per host and is undisclosed, ADR-033, and no cheaper endpoint has answered a single post); skipping the test (requested by the owner, and the endpoints span 0.003 to 0.45 in and 0.18 to 3.12 out).

### ADR-097 — A second call at the 4,000-token cap is not handled · dropped

**Short:** No work on second calls that hit the 4,000-token cap, are billed in full and give nothing: on `deepseek/deepseek-v4.1-flash` it happened 0 times of 107 at DeepInfra, the endpoint the second try stays on (ADR-096), against 9 at InferenceNet ($0.0111 of $0.0238) and 8 at Sail Research, measured 2026-10-04; ADR-070 already says truncation is not retried. Rejected: a lower cap or a retry for the second call (nothing to fix on the endpoint in use).

### ADR-098 — Endpoints are compared by cost per call, not by price per token · dropped

**Short:** No work on endpoints of one model counting tokens differently: for the same 105 second calls DeepInfra billed 152,053 input tokens and Decart 218,518, measured 2026-10-04, so a price per token alone does not compare two endpoints and any later comparison uses the billed cost of the same calls; the endpoint choice of ADR-096 is made and no open decision depends on it. Rejected: a queue entry until the next comparison (the fact and its numbers are held here).

### ADR-099 — Phase 4 embeds the whole frozen corpus and runs one channel live · accepted

**Short:** Phase 4 is done when every item of `canon_v4` has a vector and one channel's week has gone `sweep` → `canon run` → `embed run` in `public`; the owner's choice. Rejected: the frozen corpus only (the live path on the working database stays unproven until phase 9); one live channel only, as `PLAN.md` said (phase 5 would have to embed the corpus before it could start).

### ADR-100 — `embed run` is its own command, with a fixed list and a commit per batch · accepted

**Short:** `embed run [--schema] [--channel] [--limit] [--refresh]` embeds items whose vector is null or whose label `IS DISTINCT FROM` the configured one; the id list is read once at the start; each batch is an `UPDATE` by id and its own commit; nothing in scope loads no model and exits 0; a vector of the wrong size, with a non-finite number or not of length 1 stops the run and writes nothing of its batch. Rejected: a command that chains crawl, canonicalize and embed (the schedule is phase 9); re-reading the scope per batch (`--refresh` would not end); skipping a bad vector (a wrong vector stored is worse than a stopped run); a worker thread for the model call (nothing else runs on the loop).

### ADR-101 — The embedder is local, its revision is pinned, and the label carries all that changes a vector · accepted

**Short:** Qwen3-Embedding-0.6B runs through `sentence-transformers` from the optional `embed` extra, on CPU until a CUDA `torch` is installed; the Hugging Face revision `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3` is pinned in `configs/models.yaml`; `news.embedding_model` holds `model@<12 characters of the revision>`, and anything that later changes a vector joins that label; the loaded model is annotated `Any` so `mypy --strict` reads the same with and without the extra. Rejected: an embeddings API (a cost and a network call per item for a model that runs locally); the model name alone as the label (two revisions in one schema would be a mixed corpus no query shows); a CUDA build now (the corpus is 1,593 short sentences); the libraries as hard dependencies (about 4 GB for every checkout).

### ADR-102 — Every item is embedded, with no instruction text · accepted

**Short:** `embed run` embeds every item, `domain=other` included, and puts no task hint in front of the sentence. Rejected: leaving `other` out (it would decide a phase 5 question early, ADR-064); a hint now (no labelled pairs exist to measure it against; phase 5 may test one, and the label rule of ADR-101 keeps the change visible).

### ADR-103 — Vectors live only in the database, and replay is not byte-identical · accepted

**Short:** `canon export` does not carry vectors and is unchanged by embedding; the replay criterion for this stage is that a second run embeds nothing. Rejected: vectors in the export (about 1,024 floats per item in a file kept byte-stable, for data a run rebuilds); byte-identical vectors as a criterion (float results differ in the last digits between devices and library versions).

### ADR-104 — Soundness is measured on linked pairs, and the real-model test runs on request · accepted

**Short:** After the corpus run, the median cosine of the cross-channel item pairs whose posts share a non-`t.me` link (192 pairs on 2026-10-04) must be above the median of all cross-channel pairs, else stop and report; the one test that loads the real model has the marker `model`, is deselected by default, never downloads, and checks a fixed paraphrase margin of 0.15 and that a sentence gets the same vector alone and in a batch. Rejected: the ten closest pairs as the check (they are near-copies under any embedder, so it cannot fail; kept only as a reading aid); a real-model test in the normal suite, skipped when the model is not cached (every `pytest` would load the model on one machine and skip on another).

### ADR-105 — Two library skills join the project at phase 4 · accepted

**Short:** `python-testing-patterns` (the fake embedder, the opt-in test marker) and `similarity-search-patterns` (the exact similarity query now, neighbour search in phase 5) are copied into `.claude/skills/`; the owner's choice, 2026-10-04. Rejected: `vector-index-tuning` (nothing to tune at 1,593 vectors); `async-python-patterns`, `postgres-best-practices`, `python-pro` (three phases were built consistently without them); `hugging-face-cli` (one download); `embedding-strategies` (the model is chosen, ADR-016).

### ADR-106 — A sweep that stops early records its gap, and later sweeps close it · accepted

**Short:** A sweep that stops before it meets its stored posts writes the gap down, and later sweeps close it with no person involved; any early stop counts — the page limit, a throttle signal, an open breaker, a spent daily budget, a failed fetch; no age limit on a gap; an open gap is not an error; the owner's choice, 2026-10-05. Rejected: all or nothing per channel (a cut sweep wastes its requests, and a gap larger than the page limit fails every time); report only and repair by hand (nobody watches a scheduled sweep).

Design in `docs/epics/sweep-gap.md`. Built with ADR-107, ADR-108 and ADR-109.

**The fact that forced it.** `collect_channel` stops paging when a page goes at or below
the highest stored id. After a sweep that stopped early the newest posts are stored, so
the next sweep stops on its first page and the posts in between are never requested. Read
from the code on 2026-10-04. On 2026-10-05, 13 of the 14 channels in `public` end on
2026-09-28, a page holds 8 to 20 posts, and `--pages` defaults to 1: a plain `sweep` that
day would have stored one page per channel and lost about six days under it.

**Understanding.**

- What: a sweep that stops early writes down the gap it left, and later sweeps close it.
- Why: such a gap stays forever today, and ADR-030 promises that a sweep cannot miss posts.
- Who for: the owner running sweeps by hand now, and the phase 9 schedule later.
- Constraint: polite scraping is unchanged — rate, breaker, daily budget (ADR-029).
- Success: after any early stop, repeated plain sweeps end with every post stored and no
  gap recorded.
- Not a goal: how deep a first contact with a new channel reads; `corpus capture`.

**Assumptions.**

- No age limit: a gap is closed however old it is. A month of pause on the busiest channel
  is 30 to 75 pages.
- New posts come before old ones: pass 1 always runs first.
- A first contact never opens a gap, because nothing is stored under it.
- Gap rows are written in the transaction of the sweep, which commits once at its end.
- No gap exists in `public` on 2026-10-05, by its fetch history, so nothing is repaired
  from before the change. The 13 channels that are behind get a gap from their next sweep.
- The sweep line shows open gaps with the day the oldest was opened; the last line counts
  channels with a gap. Message ids go to the log events, not to the line.
- `channels.backfilled_to_msg_id`, unused since `0001`, is not reused.
- Tests use the fake adapter. One live check on `yandex`, verified against a
  `corpus capture` of the same days.

**Risks.**

- A post found days later has no early engagement sample. Phase 5 ranking has to accept it.
- A channel that posts more than two pages between sweeps piles up gaps until `--pages`
  is raised. They are recorded and dated, not silent.
- An abandoned gap is a real loss (ADR-109).

**Review, 2026-10-05.** One Skeptic helper read the epic; the designer played the
Constraint Guardian and the User Advocate. Verdict: REVISE, accepted by the owner.

| # | objection | outcome |
|---|---|---|
| S1 | one gap with a merge loses all repair progress on a second cut, and a cut pass 1 blocks repair for good | accepted: ADR-107, ADR-108 |
| S2 | a gap whose floor can no longer be reached never closes and opens the breaker every sweep (also the Guardian's finding) | accepted: ADR-109 |
| S3 | a stored page could give no cursor | rejected: `next_before` is the lowest id on the page, so a page with posts always has one; the epic now says so |
| S4 | one exception rolls back every channel of the sweep | rejected for this design: true before it; recorded in `TODO.md` |
| S5 | the output cannot tell a working gap from a stuck one | accepted: the count, the date, the abandoned state, the last line |
| S6 | stated rules without a test | accepted: the test list went from 12 to 23; no test of the commit itself |
| S7 | holes may already exist | rejected: the fetch history of `public` shows no cut sweep |
| S8 | cost figures were averages | accepted: per-channel figures, called estimates |
| S9 | the live check was "by eye" and had no failure rule | accepted: compared by id against `corpus capture`, stop after five runs; a live test of the throttle paths rejected, a throttle cannot be caused politely |
| S10 | three sentences an implementer could read two ways | accepted: reworded |
| A1 | the `--pages` help text no longer says what the flag does | accepted |

*(Accepted 2026-10-05, from the brainstorming of the `[phase 1]` queue entry. Qualifies the
"cannot miss posts" of ADR-030.)*

### ADR-107 — Gaps live in their own table, one row per cut, and never merge · accepted

**Short:** `channel_gaps` holds one row per gap — channel, cursor, floor, a stalled count, the time it opened — added by migration `0004`; a second cut while a gap is open makes a second row and leaves the first alone. Rejected: two columns on `channels` with a merge of the new cut into the old gap (the cursor jumps back to the top, so every cut throws away the repair done so far and a gap that keeps being cut never closes; review objection S1); reusing `channels.backfilled_to_msg_id` (one number cannot hold a cursor and a floor).

### ADR-108 — The page limit bounds each pass, and only the source stops the repair pass · accepted

**Short:** `--pages` allows that many pages of new posts and that many again of saved gaps; pass 2 runs after pass 1 finished or was cut by the page limit, not after a throttle signal, an open breaker, a spent budget or a failed fetch; it takes the newest gap first and the next one when pages are left. Rejected: one limit shared by both passes (pass 1 always spends a page, so the default of 1 could never close a gap); no repair after any cut (a channel that is always behind is never repaired; review objection S1); the oldest gap first (the newest gap joins the posts a weekly digest needs).

### ADR-109 — A gap with no progress three sweeps in a row is abandoned · accepted

**Short:** A pass 2 page with no posts, or with posts not below the cursor asked for, is no progress: the cursor stays and the gap's stalled count goes up; progress sets it to 0; at 3 the row is deleted, `sweep_gap_abandoned` is logged at warning, and the sweep exits with 1; a failed fetch, an open breaker and a spent budget do not count. Rejected: keeping the gap forever (each sweep would send one request that reads as `empty_page`, open the breaker and skip the channels after it; review objection S2); closing on the first empty page (one answer cannot tell a deleted history from a soft block).

### ADR-110 — A translated sentence starts the second try · accepted

**Short:** A sentence with no Cyrillic letter, on a post whose text has at least one, fails a language check in code; a failed sentence starts the one second call of ADR-094, and the second answer wins only when it also has no failed sentence; the sentence is stored as written and the report counts what is left; the owner's choice, 2026-10-05. Rejected: accepting the English sentences and setting `lang` from the sentence (phase 5 would cluster two languages, and English would reach the digest editor); the prompt rule alone (one post of 25 stayed English in the trial, and nothing would count the rest); "more Cyrillic than Latin letters" as the test of a Russian post (9 Russian posts of the corpus fail it and would go unchecked; review objection S5); a win rule that weighs a bad quote against a translated sentence (under one post a run; review objection S7).

Design in `docs/epics/canonicalizer.md`, section "The language check". Built with ADR-111
and ADR-112.

**The fact that forced it.** 25 of the 1,593 sentences of `canon_v4` hold no Cyrillic
letter, and each of their posts is Russian. The cause is the English instructions of
ADR-073: `canon_v1`, on the Russian prompt, has 0 of 1,482, and `canon_v2`, the first run
on the English prompt, has 20 of 1,566. On the `canon_v4` vectors an English sentence
scores 0.05 to 0.15 lower against the Russian sentences of its own event (Claude Opus 5.5
release: 0.88 against 0.92 to 0.95), and two unrelated English sentences score a median of
0.35 where all pairs score 0.22. Measured 2026-10-05.

**Understanding.**

- What: the canonicalizer stops writing English sentences for Russian posts.
- Why: phase 5 clusters by cosine similarity, and the language moves an item across a
  threshold for a reason that is not the news.
- Who for: phase 5 clustering first, then the digest editor of phase 6.
- Constraint: after one cold run, a replay is free and byte-identical, as before.
- Success: `canon_v5` passes its three stop rules, and its other numbers are recorded next
  to those of `canon_v4`.
- Not a goal: `news.lang`, a channel in another language, any change to the second model.

**Assumptions.**

- A post with at least one Cyrillic letter is a Russian post. All 1,836 posts with text
  are.
- `news.lang` stays `ru` for every item. Nothing reads it yet.
- A sentence that is half English is not caught. 8 sentences of `canon_v4` hold at least
  as many Latin letters as Cyrillic, and all 8 are correct Russian around product names.
- One second call per post whatever the reason. A post with a bad quote and a failed
  sentence counts once in the total and once among the language ones.
- No `PLAN.md` line: the file is at 149 of its 150 lines and this is a fix inside a
  finished phase. The numbers go to `CHANGELOG.md` and to the epic.
- `canon_v4` and the older schemas are not touched.

**Risks.**

- The new prompt may shift other posts. The trial ran 50 healthy posts: none turned
  English and 49 kept their item count. That is a small sample, so the cold run is the
  measurement and it has stop rules.
- The second model rewrites the whole answer. In the trial it changed the item count of 3
  posts of 25. With the rule in the prompt few posts should reach it for language, and the
  stop rule at 12 says when that is not so.
- The prompt is tied to Russian. A channel in another language needs rule 3 and the check
  rewritten.

**Review, 2026-10-05.** One Skeptic helper read the epic; the designer played the
Constraint Guardian and the User Advocate. Verdict: REVISE, accepted by the owner.

| # | objection | outcome |
|---|---|---|
| S1 | the stop rule counts what is left after the second try, so a prompt rule that does nothing still passes | accepted: a stop rule on posts tried again for language, more than 12 (ADR-112) |
| S2 | "expected: 0 to 2" rests on 75 posts, 25 of them the posts the rule was chosen on | accepted in part: the prediction is gone and the epic says what the trial cannot show; a larger trial rejected, the cold run is that measurement |
| S3 | the second model was tried with the old prompt | accepted in part: the 97% stop rule of the `canon_v4` run is back; the two misses of the trial are two different posts |
| S4 | the check sees only a sentence that is English from end to end | rejected with a count: 8 sentences with at least as many Latin letters as Cyrillic, all correct Russian; counted again in `canon_v5` |
| S5 | the "Russian post" test guards nothing today and exempts real posts | accepted: no post lacks Cyrillic and 9 Russian posts are Latin-majority; the test is now "at least one Cyrillic letter" |
| S6 | the rule that tells which model wrote an item becomes wrong | accepted: a third condition, no failed sentence |
| S7 | the win rule is all or nothing across two unrelated defects | rejected: under one post a run with the rule in the prompt; what is left is counted |
| S8 | the refresh of `public` has no gate and no criterion of its own | accepted: its own step, only after the stop rules, done at no failed call |
| S9 | `lang` stays `ru` on a sentence known to be English | rejected: nothing reads the column, and the counting query finds the rows |
| S10 | counts by reason are ambiguous, and the tests cover one item with one defect | accepted: the total stays and "for language" joins it; three more tests |
| G1 | a plain `--refresh` in `public` canonicalizes 13 channels nobody asked for | accepted: `--channel kod_ru` |
| G2 | the cold run had no ceiling and no pass for failed calls | accepted: `--max-usd 0.50`, a second pass, a `--refresh` pass after a failed second call |
| A1 | the report line must read in plain words | accepted: "N sentence(s) still not Russian" |

*(Accepted 2026-10-05, from the brainstorming of the `[phase 3]` queue entry on English
sentences.)*

### ADR-111 — Rule 3 names Russian · accepted

**Short:** Rule 3 of the canonicalizer prompt gains "Never translate: a Russian post gets a Russian sentence."; nothing else in the prompt changes; the owner's choice, 2026-10-05; supersedes the part of ADR-073 that kept the rule free of any language. Rejected: a wording that names no language ("in the same language as the post text, even though these instructions are in English. Do not translate it." left 10 of 25 trial posts in English); the second try alone (the second model rewrites the whole answer and changed the item count of 3 of 25 trial posts, and the cause would stay in the prompt).

The trial, 2026-10-05, on the 25 posts, raw provider, no cache, $0.0206 with the two
control runs: the rule above gave 24 posts in Russian and 1 in English; the wording without
a language gave 14 and 10, with 1 empty answer; the second model on the old prompt gave 24
in Russian and 1 empty answer. The price of the rule is the third risk of ADR-110.

### ADR-112 — The corpus is canonicalized again now, into `canon_v5`, behind three stop rules · accepted

**Short:** The rule change runs cold into `canon_v5` and is embedded before phase 5 starts, because the hand labels of phase 5 are keyed to a hash that holds the sentence (ADR-038); the run stops and reports at more than 12 posts tried again for language, at more than 5 sentences still not Russian, or at a verified share under 97%; the `kod_ru` items of `public` are refreshed only after it passes. Rejected: shipping the rule with a later prompt change (every label made meanwhile would break); a larger trial before the run (the run costs about $0.17 and answers the same question; review objection S2); one stop rule on the count that is left (it cannot fail for the prompt rule while the second try repairs; review objection S1); refreshing all of `public` (13 channels there were never canonicalized, ADR-099).

## Evaluation

### ADR-036 — Frozen corpus stores raw HTML, not just normalized rows · accepted

**Short:** The frozen corpus keeps raw HTML, a manifest and `posts.jsonl`, so a parser change can be replayed. Rejected: normalized rows only. Partly superseded by ADR-052: raw HTML is not committed.

### ADR-037 — Deterministic replay via a content-addressed LLM cache · accepted

**Short:** Replay through a content-addressed LLM cache under `eval/llm_cache/`, keyed by a hash of model, prompt, schema and params; misses are counted.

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
