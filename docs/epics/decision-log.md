# Decision log

One entry per decision: what we decided and why. The point is not to re-litigate
these in a month. If a decision is overturned, keep the entry and append the
reversal rather than editing history.

Status values: **accepted** (decided, may not be built yet), **superseded**.

---

## Product

### ADR-001 — Editorial desk without an editor · accepted

**Short:** One curated channel corpus, cross-channel ranking, one digest for everyone; zero user setup. Rejected: a personal filter over channels the user adds (no value before the user works).

One curated channel corpus, cross-channel ranking, one digest for everyone. The
user does zero setup before first value.

**Why:** existing summarizers (Briefka, Дайджест Ньюс) build a personal filter over
channels the user adds themselves, which means the product is worthless until the
user does work. Ours answers the first message with finished text.

### ADR-002 — Public web preview as source, behind an adapter · accepted

**Short:** Scrape `t.me/s/<channel>` behind a `SourceAdapter`; no Telethon/MTProto in v1 (account-ban risk). Forward and comment counts are not available.

Scrape `https://t.me/s/<channel>`. No Telethon/MTProto in v1. The scraper sits
behind a `SourceAdapter` contract: channel + range → normalized posts.

**Why:** MTProto puts account-ban risk on the critical path. The adapter boundary
means Telethon can be added later as implementation #2 without the pipeline
noticing. Confirmed available in the markup: post text, permalink, publication
timestamp, views, per-emoji reactions, subscriber count, `?before=` pagination.
Not available: forward counts, comment counts.

### ADR-003 — The unit is a news item, not a post · accepted

**Short:** The unit is a news item, not a post: the canonicalizer returns an array of items per post. Rejected: post-level units (a multi-news post pollutes every cluster).

The canonicalizer returns an array of news items per post — usually one, sometimes
five. Each has its own canonical sentence, facets and entities. The link still
points at the whole post.

**Why:** broad channels publish "5 news of the day" as one post mixing AI, crypto
and robotics. A post-level unit inherits every tag and pollutes every cluster.

### ADR-004 — A pipeline, not a multi-agent system · accepted

**Short:** A deterministic pipeline with LLMs at four stages. Rejected: agentic loops, an orchestrator that decides.

Deterministic ETL with LLMs at four stages. No agentic loops, no orchestrator
making its own decisions.

### ADR-005 — Editor and Renderer are separate stages · accepted

**Short:** Editor builds a neutral JSON skeleton; Renderer turns it into text. The split stays for later "voices".

Editor produces a neutral JSON skeleton (what happened, why it matters, importance
order, link whitelist). Renderer turns the skeleton into text.

**Why:** v1 has no stylization, but the split stays: when "voices" arrive, the
skeleton is computed once and renders are cheap and numerous.

### ADR-006 — The renderer never writes URLs · accepted

**Short:** The renderer writes markers `[1]`, `[2]`; code substitutes URLs from the whitelist. Rejected: the model writes URLs (losses).

It emits markers `[1]`, `[2]`; code substitutes real URLs from the whitelist stored
in `digest_item_sources`.

**Why:** asking a generative model to emit URLs guarantees losses.

### ADR-007 — Digests are precomputed per topic and period · accepted

**Short:** Digests are precomputed per topic and period; a user request is intent parsing plus a cache lookup.

Cost is O(topics × periods), not O(users). A user request is intent parsing plus a
cache lookup.

---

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

Week ranks on the +24h snapshot. Day ranks on +6h. The ER z-score is computed per
(channel, snapshot age) — a +6h z-score and a +24h z-score are not one scale.
`channel_stats.er_median_30d` / `er_mad_30d` are stored *as of each day*.

**Why:** a digest built at 08:00 has no post from the last 24 hours with a +24h
snapshot, so a global +24h rule leaves the daily digest ranking nothing recent.
Storing the baseline as-of-day means re-ranking a past window uses the baseline
that was true then, not today's.

*(Raised as D1; accepted 2026-09-24.)*

### ADR-010 — Rounding: reactions are exact, views and subscribers are not · accepted

**Short:** Reactions are exact; views and subscribers are rounded and carry `is_rounded`.

Measured across 957 reaction counts on the seed corpus: 6 were rounded, and only
above 1000. Views were rounded in every sample (`8.9K`, `65.3K`). Rounded values
carry an `is_rounded` flag.

**Why:** ER's quantization lives entirely in the denominator (~1%). Tie-breaks
matter for subscriber counts and views, not reactions.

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

```
score = 0.45·log1p(independent_channels)
      + 0.25·clamp(z_er, -2, 3)
      + 0.15·z_velocity
      + 0.05·authority
      + 0.10·recency
      - penalties
```
`z_er` uses the channel's own 30-day median and MAD. `z_velocity` is the reaction
delta between +1h and +6h. `authority` is scaled `log10(subscribers)`. Reaction
valences live in a config table, not code. Weights live in config and re-ranking is
replayable against stored data without re-crawling.

**Why the velocity term:** forward counts are unavailable; how fast reactions
accumulate in the first hours carries roughly the same information.

**Validation:** graded relevance 0–3 on 40 clusters, optimizing NDCG@10 — not a
full manual ordering, which takes four times as long and is unstable. At most two
free parameters are fitted (coverage-vs-ER balance, velocity weight); fitting five
weights against fifteen labels is overfitting. Sensitivity is reported, not a
single tuned number.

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

Russian law requires an `erid` token on paid posts. Detection is a regex; ad posts
are flagged and penalized in ranking, never dropped from storage.

**Why:** a paid post can have excellent engagement and is not news.

How the pipeline implements this: ADR-049.

---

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

Embedder: Qwen3-Embedding-0.6B, 1024 dimensions. `news.embedding_model` stores the
model name per row; changing the model means re-indexing the whole base.

**Why:** emojis, hashtags, "subscribe to @channel" footers and ad inserts poison
the vector — two posts can collapse together because they share a footer.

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

Embed the candidate name plus its example items, compare against existing facet
value centroids. Above threshold the candidate becomes an alias, not a new value.
The admin queue shows: "5 items proposed X. Nearest existing: Y (0.71).
[Accept / Merge / Reject]". On acceptance, backfill of the last N days by vector
proximity is mandatory.

**Why:** without it we get "ИИ", "AI", "искусственный интеллект" and "нейросети" as
four separate values within a week. Without backfill a new value has no history and
its first digest is empty.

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

`t.me/s/zadrot` serves posts whose `data-post` attributes read `remedia/…`:
`zadrot` and `remedia` are two usernames for one channel, as are `d_code` and
`kod_ru`. Canonical identity is resolved from `data-post` on first contact;
alternates are stored in `channel_aliases`. Usernames are stored lowercased
(`iPumpBrain` → `ipumpbrain`).

**Why:** ingesting both names duplicates every post of that channel exactly,
doubles its weight in cross-channel coverage, and creates perfect-duplicate
clusters. Telegram tells us the canonical name for free, so this needs no heuristic.

*(Raised as N1; confirmed 2026-09-24. 16 supplied URLs resolve to 14 channels.)*

### ADR-023 — Channel role is derived, reviewed, and never gates ingestion · accepted

**Short:** Channel role is derived from 30-day counters plus one LLM profile pass per month, reviewed by the admin, and never gates ingestion. Rejected: a hand-set label (goes stale); gating ingestion by role (stops the data that would overturn it).

`channels.role` ∈ {news, corporate, forwarder, community, mixed}, with
`role_source` recording whether a human overrode it.

Most of it is arithmetic over `channel_stats`, not AI:
- **forwarder** — share of posts carrying a forwarded-from header
- **community / entertainment** — share of posts the canonicalizer returns zero
  news items for, which falls out of the pipeline at no extra cost
- **corporate** — share of items whose subject entity is the channel's own
  organization (`channels.self_entity_id`)

The LLM does only the part counters cannot: a profile pass over ~30 sampled posts
producing a short Russian description and likely domains. One call per channel per
month. The result is a proposal; the admin accepts or overrides.

**Why derived rather than hand-set:** channels drift, and a hand label or one-shot
LLM label goes stale. Rolling 30-day counters do not, and they replay deterministically
in the eval harness.

**Why it never gates ingestion:** if we stop canonicalizing a channel we judged
low-value, we stop collecting the data that would overturn that judgment. At ~$0.35
per 4,500 posts, gating on cost is a premature optimization that poisons the corpus.

**Why role matters to ranking:** a corporate channel announcing its own product is
not a *vote* that the event matters — it *is* the event. Counting it as
cross-channel coverage double-counts the subject as a witness.

*(Raised as N2; designed by Claude and accepted 2026-09-24.)*

---

## Query and output

### ADR-024 — Query resolution runs two paths · accepted

**Short:** Query resolution runs two paths: a facet filter where the query maps cleanly, vector search always, then merge and re-rank.

Where the query maps cleanly onto facets, filter; always, vector search over news
items; then merge and re-rank.

**Why:** people do not speak in our tags.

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

- **Week:** 7±2 items, 90–130 Russian words each. **Day:** 4±1 items, 60–80 words.
- Per item: bold headline ≤70 chars, then what happened / why it matters / one
  number if one exists.
- A cluster with five sources links the attributed source in the headline and
  renders the rest as `Ещё: [2] [3] [4]`, capped at three extras.
- **Rendered output is capped at 3,800 characters**, enforced by the validator, and
  the length budget is a config field.

**Why the cap:** Telegram's message limit is 4,096 characters. Seven items at 130
Russian words is roughly 5,500 characters — it would overflow.

*(Raised as Q4; accepted 2026-09-24.)*

### ADR-027 — Periods: day and week only; week is rolling · accepted

**Short:** Periods are day and week; the week is a rolling 7 days rebuilt daily, plus a Monday edition. Rejected: monthly digests in v1 (deferred).

The weekly digest is recomputed daily at 08:00 over a rolling 7 days, with a
calendar-week edition on Monday at 09:00. Monthly digests are deferred.

**Why rolling:** someone asking on Thursday wants the last seven days, not
Monday-to-now. **Why month is deferred:** it needs a month of corpus before it
means anything and doubles the digest matrix for no early value.

*(Raised as Q5; accepted 2026-09-24.)*

### ADR-028 — Validator normalizes before matching · accepted

**Short:** The validator matches names and numbers against the skeleton over normalized forms: lemmas, numerals, transliteration. Rejected: plain substring matching (false alarms).

Every proper noun and number in the rendered text must appear in the skeleton, and
every link must be in the whitelist — but matching runs over normalized forms. The
skeleton carries explicit `allowed_entities` and `allowed_numbers`; the validator
lemmatizes (pymorphy3), normalizes numerals and млн/млрд/K, and matches Cyrillic
against Latin transliterations of entity names.

**Why:** naive substring matching fires on "у Гугла" vs "Google", "три миллиарда"
vs "$3 млрд", "Сэм Альтман" vs "Sam Altman". A validator that cries wolf gets
switched off within a week.

*(Raised as D3; accepted 2026-09-24.)*

---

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

Pagination is driven by observed message ids. Pages carrying media albums return as
few as 5 posts where text-only pages return 20.

### ADR-032 — Post text excludes nested text nodes · accepted

**Short:** Post text is extracted inside each message container and excludes nested link-preview and reply-quote text.

Extraction is scoped inside each `tgme_widget_message` container, excluding
link-preview and reply-quote text, which nest their own `tgme_widget_message_text`
nodes. One channel in the seed corpus shows 7 posts against 11 text blocks.

**Why it is an ADR and not a detail:** "one text block per post" is the obvious
wrong assumption, and the parser is the most fragile component in the system.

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

Keep the `LLMProvider` interface batch-capable; ship v1 synchronous.

**Why:** the cheap tier's batch endpoint is *more expensive* than its sync endpoint
($0.11/$0.33 vs $0.065/$0.18 — OpenRouter batch pricing is per-provider and
DeepSeek's is worse). The only real saving is Sonnet 5 at 50% off, and batch SLA
runs to 24h, which a daily 08:00 digest cannot absorb.

*(Raised as D6; accepted 2026-09-24.)*

### ADR-035 — Stack · accepted

**Short:** Stack: Python 3.12+, aiogram 3, Postgres + pgvector, Redis, arq, Docker Compose, httpx + selectolax, FastAPI + SQLAdmin; enum-like columns are text with CHECK; SQLAlchemy `<2.1`; no `.python-version`. Rejected: APScheduler; Go for the scraper; native PG enums.

Python 3.12+, aiogram 3, Postgres + pgvector, Redis, arq, Docker Compose. Scraping:
httpx + selectolax. Admin: FastAPI + SQLAdmin, plus mirrored bot commands for edits
from a phone. Target deployment: home Debian server; development on a laptop.

`arq` over APScheduler because Redis is already in the stack and arq gives durable
queues. Go for the scraper was considered and deferred: the bottleneck is Telegram's
per-IP rate limit, not CPU. Revisit at thousands of channels with a proxy pool.

Enum-like columns are `text` with a CHECK constraint rather than native PG enums, so
adding a value is an ordinary migration rather than a type rewrite.

SQLAlchemy is pinned `<2.1`: the 2.1.0 sdist ships a `pyproject.toml` with a
duplicate extra name that uv refuses to parse.

`.python-version` is deliberately absent — pyenv-win intercepts it and breaks
`python` in the project directory. The version floor lives in `requires-python`.

### ADR-044 — Local service lifecycle and the port variable · accepted

**Short:** `postgres` and `redis` restart `unless-stopped`; `app` does not. `POSTGRES_PORT` is read twice, so free the host port rather than change the variable.

`postgres` and `redis` carry `restart: unless-stopped`, so the data services come back
after a host reboot or a Docker restart without anyone running `compose up` again. The
`app` service deliberately does not: its command is `sleep infinity` and workers are
started explicitly, so a restart policy there would keep a placeholder alive and
nothing else.

`POSTGRES_PORT` is read **twice** — by compose for the published host port, and by
`config.py` for the connection string. Moving it to dodge a host port collision
therefore also requires pinning `POSTGRES_PORT: 5432` on the `app` service, or the
in-container app dials `postgres:5433` and fails. Prefer freeing the port on the host
over changing the variable: that keeps the compose file identical to the server's.

*(Accepted 2026-09-28, while standing up the first local environment.)*

### ADR-045 — `mypy --strict` is a gate on `src/meshbowl`, and JSONB types follow their producer · accepted

**Short:** `mypy --strict` on `src/meshbowl` is a gate; a JSONB column takes its producer's type, else `dict[str, Any]` with the phase that will tighten it. Rejected: per-module `strict = false`; guessed shapes for unbuilt phases; `tests/` in the gate.

`mypy src/meshbowl` must exit 0 before a task is complete. `strict` has been configured
in `pyproject.toml` since phase 0, but `db/models.py` never passed it — 7 `type-arg`
errors on bare `dict` / `list` in JSONB columns — so the check reported noise and gated
nothing. `tests/` stays outside the gate: adding it costs 11 further errors, nine of them
missing annotations on test functions, and buys least where code is written fastest.
`strict` is never loosened per-module to make a file pass.

A JSONB column is annotated with the type its producer already declares:
`posts.media_kinds` → `dict[str, int]` and `posts.links` → `list[str]` from `RawPost`
(`sources/base.py`), `topics.facet_filter` → `dict[str, list[str]]`, `entities.aliases`
-> `list[str]`. Where no producer exists the column is `dict[str, Any]` with a comment
naming the phase that will tighten it: `post_metrics.reactions` (phase 5 — whether the
rounding flag of ADR-010 belongs inside the payload is that phase's call),
`digests.skeleton` and `digests.validator_report` (phase 6).

**Why:** a gate nobody can pass is not a gate, and the alternative — a per-module
`strict = false` — turns one visible failure into a permanent silent exemption. Guessing
shapes for unbuilt phases would be worse than `Any`: it reads as a contract, binds the
phase that has to honour it, and was never designed.

*(Accepted 2026-09-28, from the phase 0 entry in `## Discovered`.)*

### ADR-046 — The decision log lives in `docs/epics/` · accepted

**Short:** The decision log lives at `docs/epics/decision-log.md`. Rejected: `docs/decisions.md` (the workflow skills read `docs/epics/`).

`docs/decisions.md` is now `docs/epics/decision-log.md`. `PLAN.md`, `README.md` and
`readme.txt` point at the new path. The `CHANGELOG.md` line recording what the phase 0
commit shipped is left as written, because it describes that commit correctly.

**Why:** the phase 0 design session created `docs/epics/` and then wrote the log beside
it rather than in it, leaving an empty directory and no record of the choice. Both
workflow skills address `docs/epics/` — `autonomous-development` reads it for context and
for the verification tooling a project documents — so a log outside it is a log those
sessions have no reason to open.

*(Accepted 2026-09-28.)*

### ADR-048 — A content hash decides when a stored post changed · accepted

**Short:** `posts.content_sha256` over the parsed content fields decides when a stored post changed; a new hash resets `canonicalized_at`; a NULL stored hash is only filled in. Rejected: `raw_html_sha256` for this (moves with view counts); capturing the `edited` label (no timestamp).

`posts.content_sha256` holds a sha256 over the parsed fields the canonicalizer reads:
`text`, `links`, `media_kinds`, `is_forward`, `fwd_from_username`, `fwd_from_msg_id`.
The collector computes it from `RawPost`, so every adapter gets it without being able
to get it wrong. Views and reactions are excluded by design — they change constantly
and belong to `post_metrics` (ADR-008).

On upsert the stored hash is read in the query that already counts known `msg_id`s. If
it differs from the incoming hash, the upsert sets `canonicalized_at` back to NULL and
the post re-enters the queue that `ix_posts_pending_canonicalization` serves. If the
stored hash is NULL — a row written before this decision — the hash is filled in and
`canonicalized_at` is left alone, so a backfill does not re-canonicalize the corpus.

The `edited` label that `t.me/s` prints is not captured. It carries no timestamp, so
`RawPost.edited_at` and `posts.edited_at` stay unfillable from this adapter and remain
for a Telethon adapter to fill. Nothing is lost by waiting: ADR-036 freezes the raw
HTML, so the label can be read out of stored bytes in any later phase.

`raw_html_sha256` keeps its ADR-036 provenance role and is not repurposed. It now
strips the `data-view` attribute before hashing, because that attribute carries a
per-request timestamp and token rather than anything about the post. **This does not
make the value stable**, and is not meant to: view counts also live inside the widget
fragment, so the hash still moves whenever views move.

**Why:** the collector overwrites every column of a re-crawled post except
`channel_id`, `msg_id` and `first_seen_at`. `canonicalized_at` is not in the write set
at all, so it survives untouched. An edited post therefore keeps fresh text and a stale
`canonicalized_at`, the canonicalizer never revisits it, and the news items derived
from the old text stay in the database looking current. Phase 3 builds that
canonicalizer, so the trap is laid before the phase that springs it.

**Measured on the two alias pairs**, which are the only case where the same posts were
fetched twice — 35 shared posts across `remedia`/`zadrot` and `kod_ru`/`d_code`:
today's `raw_html_sha256` matched for 0 of 35; with the `data-view` token stripped it
matched for 34 of 35, the exception being a post whose view count moved between the two
fetches seconds apart; a hash over the parsed content fields matched for 35 of 35.

*(Accepted 2026-09-28, from the two phase 1 entries in `## Discovered`, designed
together because they are one question.)*

### ADR-049 — The collector writes `is_ad` and `erid` · accepted

**Short:** The collector fills `is_ad` and `erid` by scanning text and links for an `erid` token. Rejected: a legal-disclosure text rule (adds nothing); text only (misses half the ads); detection in an adapter.

`upsert_posts` fills `posts.is_ad` and `posts.erid` from the parsed post. It scans
`RawPost.text` first, then each entry of `RawPost.links`, for `erid` followed by `:`
or `=` and a token of 6-64 characters from `[A-Za-z0-9_-]`, case-insensitive.
`is_ad` is true when any token is found. `erid` keeps the first one, because that
column is evidence while `is_ad` is the signal ADR-012 penalizes.

Detection lives in the collector rather than in an adapter, for the reason given in
ADR-048: one implementation, and no adapter able to get it wrong. Both values are
derived from fields the collector already has, so every sweep recomputes them for any
post still on the page it re-reads. Changing the pattern later needs a backfill over
older rows; that script is written when the pattern first changes, not before.

**Why `erid` alone, with no second signal:** measured over the 214 posts in the 16
fixtures. 8 carry an `erid` token, which is 7 distinct posts — `remedia` and `zadrot`
are one channel. 4 posts also carry the Russian legal disclosure ("Реклама.
Рекламодатель… ИНН…"), and every one of those already has `erid`. No post carries the
disclosure without a token. A disclosure-text rule would therefore add nothing and
only widen the false-positive surface. ADR-014 stands as written.

**Why links are scanned as well as text:** 4 of the 8 tokens appear only inside a link
query string, in `concertzaal`, `neuraldvig` (twice) and `whackdoor`. Reading `text`
alone would miss half the ads.

**Known false-positive shape:** a channel whose standing footer link carries an `erid`
would mark every one of its posts as paid. Not observed here — `whackdoor` comes
closest and flags 2 of its 13 posts — but it is the failure to watch for when the
corpus grows toward the ~40 channels of ADR-013.

*(Accepted 2026-09-28, from the phase 1 entry in `## Discovered`.)*

### ADR-050 — Silence is a throttle signal, after three in a row · accepted

**Short:** A fetch with no response counts per host; the third in a row trips the breaker as `no_response`; `throttle_signal` is written only on the tripping fetch. Rejected: trip on the first failure (noise skips the sweep).

A fetch that produces no response at all — connect or read timeout, connection
reset, DNS failure — counts toward a per-host failure counter in Redis. On the third
consecutive failure the counter resets and the circuit breaker trips with a new
`no_response` signal, joining the existing ladder of 60s doubling to a 30-minute cap.
A healthy fetch clears the failure counter as well as the trip counter, so the three
must be consecutive. The threshold lives in `configs/scraping.yaml` as
`breaker.fail_threshold`.

`throttle_signal` is written to `fetch_log` only on the fetch that actually trips.
That keeps the invariant the rest of the system already relies on: a row carrying a
signal is a row where the breaker opened. The two tolerated failures are still fully
recorded, as `status_code = NULL` with the exception in `error`.

**Why this was broken:** all four signals of ADR-029 are properties of a response, and
`fetch_page` raises `FetchFailed` from the transport error handler *before* `_guard`
runs. `_guard` is the only place that classifies a fetch and trips the breaker. So a
host that answered nothing was retried at the full sweep rate every 30 minutes,
forever, with no backoff. Only the daily request budget bounded it, at roughly 672
wasted requests a day against a 5000 limit.

**Why three rather than one:** a single transient timeout should cost nothing. Tripping
on the first one would skip the rest of that sweep, because all 14 channels share the
host `t.me`. That skip loses no posts — ADR-030 measured the busiest channel at ~54
posts a day against a page holding 5-20, so even a two-hour gap is safe — but it
spends a breaker trip and an admin alert on noise. Three consecutive failures cost a
genuinely silent host two extra requests and nothing else.

**Not measured:** no transport failure has been observed yet. The live sweep of
2026-09-28 had zero errors in 30 fetches. The threshold is a judgement, not a fitted
number, and `fetch_log` now carries what is needed to revisit it.

*(Accepted 2026-09-28, from the phase 1 entry in `## Discovered`. Extends ADR-029.)*

### ADR-051 — The parser repairs Telegram's double-escaped hrefs · accepted

**Short:** The parser unescapes each `href` one further level, because `t.me/s` double-escapes `&`. Nothing else about a link changes. Rejected: touching the forward href (no query string there).

`_links` unescapes the `href` one further level after reading it. `t.me/s` writes
query separators as `&amp;amp;`. The HTML parser decodes that once, correctly, leaving
`&amp;` in the value. Without a second decode the stored URL is not the published URL:
following it sends a parameter literally named `amp;utm_medium`.

This does not widen the "kept verbatim" rule in that function. Verbatim governs *which*
links survive — no filtering, no judgement about the `t.me` self-mention — not how the
attribute is decoded. Nothing else about the href changes: no percent-decoding, no
parameter stripping, no canonicalisation.

**Measured on the 16 fixtures:** 6 of 352 parsed links carried `&amp;`, in
`concertzaal`, `cyberpolice_rus`, `neuraldvig` (two links in one post, plus a second
post) and `yandex`. Every href in the fixtures containing a `&` is double-escaped —
6 of 6, with no single-escaped counter-example. Decoding one more level yields
standard parameter names throughout: `utm_source`, `utm_medium`, `utm_campaign`,
`utm_content`, `utm_term`, `utm_referrer`, `erid`, `category_id`, `theme_id`. The
1469 hrefs with no query string hold no entities and are unchanged. Percent-encoding
such as `%3D` and `%26` inside the `yandex` archive link is untouched, as intended.

**Interaction with ADR-049:** none. The ad token still reads as `erid=` inside
`amp;erid=`, so `is_ad` detection gives the same answer before and after this change.

**Left alone:** `_forward` reads its own href through `_TME_PATH_RE`. Forward origins
are plain `t.me/<channel>/<id>` paths with no query string, so no entity can appear
there. The change is confined to where the evidence is.

*(Accepted 2026-09-28, from a phase 1 entry recorded in `## Discovered` during this
session, while measuring ADR-049.)*

### ADR-056 — `db/models.py` declares every index, and a test proves the migrations agree · accepted

**Short:** `db/models.py` declares every index, also raw-SQL ones; a test compares `alembic upgrade head` with the models. Rejected: excluding the index in `env.py` (models stay wrong); `alembic check` as a manual step.

`db/models.py` is the authoritative description of the schema. Every index the
migrations create is declared there too, including ones a migration has to write as raw
SQL because SQLAlchemy has no construct for them. `news.embedding`'s HNSW index is the
first such case: migration `0001` creates it with `op.execute`, and the model declares it
as `Index("ix_news_embedding_hnsw", "embedding", postgresql_using="hnsw",
postgresql_ops={"embedding": "vector_cosine_ops"})`.

A test in `tests/test_schema.py` builds a database from `alembic upgrade head` and
compares it to `Base.metadata` with `alembic.autogenerate.compare_metadata`. Any
difference fails the test. It uses its own database, `<db>_migrations`, dropped and
recreated at the start of each session; the existing `<db>_test` is built by
`create_all` and would compare the models to themselves.

**Why:** the HNSW index existed in the database and nowhere in the models from phase 0
until the end of phase 2. `alembic check` reported it as a pending *drop*, so the next
`--autogenerate` revision would have deleted the index the clustering and query paths of
phase 5 depend on. Nobody ran `alembic check`, so nothing said so. Declaring the index
also makes the scratch schemas built by `create_all` — the test database and `corpus load
--schema` — match the migrated one, which is what those schemas are for.

**Alternatives rejected:** excluding the index from autogenerate through `include_object`
in `env.py` silences the report and leaves the models wrong, and leaves every
`create_all` schema without the index. Adding `alembic check` to the `CLAUDE.md` check
list makes a third command someone has to remember; the suite already needs Postgres, so
the guard belongs inside `pytest`. Migration `0001` keeps its raw SQL: it is applied, and
`op.create_index` with the same arguments is the same DDL.

**Measured while deciding:** with the index declared, `alembic check` reports no
operations, 192 tests pass and `mypy src/meshbowl` exits 0. Suite time 12.81s against a
12.60s baseline — the HNSW index on the empty test tables costs nothing observable.

*(Accepted 2026-09-28, from the phase 0 entry in `## Discovered`.)*

### ADR-057 — A slow page is a throttle signal, after three in a row · accepted

**Short:** A slow page trips the breaker only after three in a row (`detection.slow_consecutive`); slow fetches stay out of the baseline; the capture manifest records `duration_ms`. Rejected: an absolute millisecond floor; one shared threshold with silence; a signal on a non-tripping fetch.

`slow_response` stops tripping the circuit breaker on its own. A fetch slower than
`detection.slow_factor` times the rolling median counts toward a per-host consecutive
counter held in the breaker store; on the third in a row the counter resets and the
breaker trips, joining the same 60s ladder every other signal uses. Any healthy fetch
clears the counter, so the three must be consecutive. The threshold is a new key,
`detection.slow_consecutive`, beside `slow_factor` rather than shared with
`breaker.fail_threshold`.

A slow fetch is kept out of the response-time baseline whether it trips or not.
Feeding throttled responses back into the median is how a slow-response detector
quietly stops detecting anything, and tolerating two of them per trip makes that
failure easier to reach, not harder.

`throttle_signal` is still written only on the fetch that actually trips, in
`fetch_log` and in the capture manifest alike. The invariant of ADR-050 holds
unchanged: a row carrying a signal is a row where the breaker opened. The two
tolerated fetches are recorded in full, and `duration_ms` is what names them.

`PageRecord` in the capture manifest gains `duration_ms`, so a backfill leaves the
same response-time evidence a sweep already leaves in `fetch_log`. The field is
optional and empty in the existing `2026-09-14_2026-09-27` snapshot; `MANIFEST_VERSION`
does not move, because no reader breaks on a missing key.

**Why:** the first real corpus capture stopped after 35 requests, about three minutes
in, on `slow_response` with `consecutive_trips=1` — not on a 429, a 403 or an empty
page. It happened twice in that run. Silence already needed three fetches to trip
(ADR-050) while a single slow page needed one, and nothing justified the asymmetry.

**Measured:** the 16 capture probes of 2026-09-24 ran 940-1433 ms, median 1117 ms, with
the slowest page only 1.28x the median. At `slow_factor` 3.0 the trip line therefore
sits near 3,350 ms — far outside the observed spread, which is what makes a single
crossing much more likely to be local noise than the source pushing back. Page size
does not explain the spread either: the largest page of the 16 was not the slowest.

**Not measured:** the response times of the capture that caused this were not recorded
anywhere, which is the second half of the decision. The manifest had no duration field
and capture writes no `fetch_log` by design (ADR-053). So `slow_consecutive` is a
judgement carried over from ADR-050, not a fitted number, and the manifest now carries
what is needed to revisit it.

**Alternatives rejected:** an absolute millisecond floor alongside the ratio fires just
as readily on one unlucky page, and adds a second number to justify with no data to
justify it from. Leaving the rule as it was keeps a minute-long stall for every network
hiccup on a run that resumes anyway. Reusing `breaker.fail_threshold` for both signals
ties silence and slowness to one number, so tuning either moves the other. Recording a
signal on a fetch that tripped nothing would break the ADR-050 invariant and force a
second column to say whether the breaker actually opened; the duration is enough to
recompute the verdict. Relying on the sweep's `fetch_log` alone leaves the backfill
blind, and backfill is the mode where this has actually bitten — it runs at 1 req/5s
against the sweep's 0.3 req/s, so sweep data does not answer questions about it.

*(Accepted 2026-09-28, from the phase 1 entry in `## Discovered`. Refines ADR-029 and
follows ADR-050.)*

### ADR-059 — The check list names the commands, not a test count · accepted

**Short:** The check list names the commands, not a test count; the count lives in `CHANGELOG.md`. Rejected: a count in `CLAUDE.md` (drifted); a machine-checked floor (guards nothing new).

The `## Checks` block in the project `CLAUDE.md` lists `uv run pytest` with no number
beside it. The per-change count lives in `CHANGELOG.md`, one line per entry, and
nowhere else.

**Why:** the comment `# 142 tests as of 2026-09-28` was there to tell a missing test
from a normal run. It never could. Nothing updated it, so it drifted from 142 to 212 —
70 tests, across five phases — while every task in between passed its own check list. A
number only a human remembers to bump reads as authoritative and is wrong.

**Alternatives rejected:** a machine-checked floor — a `conftest.py` hook failing the
run when the collected count drops below a stored number — makes the number honest, but
guards a failure nothing here has produced. pytest already exits non-zero on a
collection error and prints skips in its summary, and a deleted test is a deliberate
line in a diff. The floor buys a bump-on-purpose chore against a risk two existing
mechanisms already cover. Keeping the number and adding "update it" to the finishing
step is the design that just failed.

*(Accepted 2026-09-28, from the phase 0 entry in `## Discovered`.)*

### ADR-060 — A tolerated silent fetch logs at warning, a tolerated slow one at info · accepted

**Short:** A tolerated silent fetch logs at warning, a tolerated slow one at info, because only the silent one loses the rest of a channel. Rejected: one helper for both; both at one level; a signal on the tolerated fetch.

`record_no_response` emits `silent_fetch_tolerated` — host, consecutive count, threshold
and the error text — every time it counts a failure without opening the breaker. The
level is **warning**, one step above the `slow_fetch_tolerated` line of ADR-057.

**Why a line at all:** the breaker's decision was invisible. The failure itself was not.
A sweep writes a `fetch_log` row carrying the error text, and both CLI commands print it.
But nothing said how close the host had come to opening. Under ADR-050 the first two
failures of a silent spell produce no signal and no backoff, so a spell that ends at two
reads exactly like two unrelated timeouts. Inside one sweep they are not unrelated: all
14 channels share the host `t.me`, so three channels failing in a row is three
consecutive failures.

**Why warning, against the symmetry the entry asked for:** the two tolerated paths do not
cost the same. A tolerated slow page is returned and the walk continues — nothing is
lost. A silent fetch always raises `FetchFailed`, and both callers end that channel's
walk on it, so a tolerated silent fetch has already cost the rest of a channel by the
time it is logged. Logging both at info claims they cost the same, which is the one thing
a reader must not believe while a run comes back short. Warning also keeps the line
visible under `LOG_LEVEL=WARNING`, where the slow line correctly disappears.

**Alternatives rejected:** routing both through one `_tolerated` helper would take a
level argument and both field sets, hiding the exact difference this decision is about.
Raising the slow line to warning restores symmetry by making a free event loud, and a
warning that fires on a healthy crawl is a warning nobody reads. Writing
`ThrottleSignal.NO_RESPONSE` on the tolerated fetch would break ADR-050's invariant —
that a signal in `fetch_log` means the breaker opened.

**What the tests now hold:** the first tests in this repo that assert log output, through
`structlog.testing.capture_logs`. They cover ADR-057's `slow_fetch_tolerated` as well,
which nothing proved existed. The drift this entry found was one line missing from one of
two neighbouring methods, and only a test on both prevents the next one.

*(Accepted 2026-09-28, from the phase 1 entry in `## Discovered`. Refines ADR-050,
follows ADR-057.)*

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

**Short:** `canon run` sends 8 requests in flight, stops at `--max-usd`, replaces news per post in a transaction, and recomputes tag-candidate counts. Rejected: sequential calls (90 minutes); replace per snapshot (wipes other channels); incremented counts.

`canon run` sends 8 requests in flight by default, stops when a running cost total
crosses `--max-usd`, and replaces news one post at a time inside a transaction per post.

**Why concurrent.** 1,836 sequential calls at roughly three seconds each is about 90
minutes, and every prompt change pays it again. Phase 3 exists to make prompt iteration
cheap, and a 90-minute loop is not cheap however little it costs in money. At 8 in flight
it is about 12 minutes. Determinism is untouched: the cache is content-addressed per post,
and export order comes from a sort over channel, message id and item index, never from
completion order.

**Why a dollar ceiling.** The expected bill for the whole corpus is $0.15 to $0.28, so the
cap is not there to save money on a normal run. It is there for the abnormal one — a prompt
edit that makes the model verbose, a schema change that triggers retries on every post. It
stops cleanly the way `corpus capture` stops on a spent request budget: what is written
stays, the report says where it stopped, the exit is non-zero. Cache hits cost zero, so a
replay can never trip it.

**Why replace per post, not per snapshot.** A `--channel` run must not wipe the thirteen
channels it was not asked about, and a run that dies halfway should leave a coherent
database rather than an empty one. The delete cascades to `news_facets`, `news_entities`
and `tag_candidate_items`, so no orphan survives. Row ids are renumbered, which is
expected — ADR-038 keyed gold labels to `content_sha256` for exactly this reason.

**Counts are recomputed, not incremented.** `tag_candidates.item_count` and
`channel_count` are recalculated from `tag_candidate_items` after each run. ADR-020's
promotion threshold is worthless if a replay inflates the numbers it is measured against.

*(Accepted 2026-09-29, from the phase 3 brainstorming session.)*

### ADR-067 — Ruff is in the gate, and the formatter leaves Markdown alone · accepted

**Short:** `ruff check .` and `ruff format --check .` are in the gate; `line-length = 100`; the formatter skips `*.md`. Rejected: lint only; dropping ruff; formatting Markdown; a hook or CI. Amended by ADR-068.

`## Checks` in `CLAUDE.md` gains two commands, `uv run ruff check .` and
`uv run ruff format --check .`, and both must exit 0 for a task to be done.
`[tool.ruff.format]` excludes `*.md`.

**Why this was broken.** Ruff has been a dev dependency since phase 0 with a deliberate
lint selection — `E`, `F`, `I`, `UP`, `B`, `SIM`, `RUF` — and nothing ever ran it. It
failed: three lint errors in `tests/` and seven unformatted files across `src/` and
`tests/`. A configured tool nobody runs is worse than no tool. It rots silently, and
whoever runs it first meets a pile instead of one error.

**`line-length = 100` stays, because it was measured.** The formatter would move 7 files
at 100, 17 at 96, 23 at 90, 24 at 88 and 26 at 79. The hand style in this repository
already *is* ruff-at-100, with a few call sites split narrower than they needed to be.
Any other width would rewrite most of the codebase so it matches the tool, instead of
picking the tool setting that matches the codebase.

**Why the formatter skips Markdown.** Ruff formats Python code blocks inside `.md`.
Applied here it rewrites the code sketches in `docs/epics/llm-layer.md`, squashing the
aligned trailing comments into a single space. That alignment is how the design reads;
the epic docs are prose for a person, and the formatter earns its keep on code that
runs. The exclusion sits under `[tool.ruff.format]` and not `[tool.ruff] extend-exclude`,
so `ruff check` keeps its full reach — it ignores Markdown anyway. The cost is accepted
knowingly: a code sketch in a doc is never format-checked, so it can drift from the style
of the code it describes.

**Why both commands, and why over `.`.** Linting and formatting catch different things,
and neither implies the other. Pointing both at `.` means a new file is covered the day
it is written, with no list to keep in sync. `tests/` stays outside the mypy gate
(ADR-045) and inside the ruff gate, because ruff needs no annotations to be useful there.

**No hook, no CI.** The project has neither, and building one to enforce a four-command
gate is scope this decision does not need. The gate is run by hand and by `/goal`.

**`E501` stays selected.** It fires on nothing today. It can only ever fire on a line the
formatter could not break — a long string or a URL — and that is a line worth seeing, not
a rule worth dropping.

**Alternatives considered.** *Lint only, no formatter*: keeps wrapping a matter of
judgement, but leaves seven unformatted files as a permanent open argument about style.
*Drop ruff entirely*: honest about what is enforced, but discards import sorting and the
`B`, `SIM` and `UP` families for nothing in return. *Format Markdown too*: one style
everywhere, paid for with the readability of the epic docs.

**Amended by ADR-068:** the lint selection stands, and `[tool.ruff.lint]` gains an
`allowed-confusables` list so the Cyrillic in this project's prompts stops failing
RUF001 and RUF002. Everything else in this entry is unchanged.

*(Accepted 2026-09-29, from the phase 0 `## Discovered` brainstorming session.)*

### ADR-068 — Cyrillic is allowed to look like Latin · accepted

**Short:** `allowed-confusables` lists the 23 Cyrillic lookalike letters; RUF001–RUF003 stay on. Rejected: rewording the words; ignoring the rules outright; escaping each letter.

`[tool.ruff.lint]` lists the 23 Cyrillic letters ruff treats as Latin lookalikes under
`allowed-confusables`. RUF001, RUF002 and RUF003 stay selected, and keep their reach over
every other script. Amends ADR-067.

**Why this came up.** The canonicalizer is the first module whose *strings* are Russian:
the prompt, the facet labels it renders, and the post fixtures its tests parse. Writing it
produced 81 RUF001/RUF002 errors and not one true positive.

**Ruff is narrower than it first looks, which is what makes the list bounded.** It does not
flag every confusable character. It flags one only when the whole word around it is built
from lookalikes, so ordinary Russian passes — `Сбер` fails and `представил` does not.
Measured on the first version of the stage: 81 errors came from 8 distinct words, and 64 of
those were `Сбер` on its own, the example company the epic's own schema sketch uses. The
confusable set is fixed by ruff's table and not by our text: 23 Cyrillic letters, found by
probing one letter per word. A list of 23 is written once and does not grow when a prompt
is reworded.

**What it costs, measured rather than asserted.** A Cyrillic letter inside a literal that
is meant to be ASCII is a real bug, and a quiet one: `"оther"` with a Cyrillic `о` is not
equal to `"other"`, and the two read identically in the source. The exposure here is the
small set of internal keys — facet slugs, the `AXIS_FALLBACK` targets, entity kinds and
roles — where a value typed or pasted out of a Russian document would miss its lookup
instead of raising. So the swap was actually made: `AXIS_FALLBACK[domain]` was set to
`"оther"`. Before this ADR ruff flagged that line; after it, `ruff check .` exits 0. Four
canonicalizer tests failed either way, by name, because they assert the Latin spelling of
the slug they expect. Ruff was the second line of defence against that class of bug, not
the only one, and the tests covering those keys are the first.

**Alternatives considered.** *Reword the 8 words*: keeps ADR-067's configuration exactly as
written, and `Яндекс` in place of `Сбер` was verified clean — but it makes every later
prompt edit a trap, since `Тест` and `сорт` would both fail, and it walks the code away
from the example the epic uses. *Ignore RUF001 and RUF002 outright*: never comes back, and
gives up the rules for Greek, full-width and every other script in return for nothing.
*Escape each letter as a code point*: thirty lines of unreadable Russian prose.

**The punctuation table is escaped, and that is a separate thing.**
`_TRAILING_PUNCTUATION` in `canonicalizer.py` spells its ellipsis, guillemets and long
dashes as `…`, `«`, `»`, `–` and `—`. A table of punctuation is
easier to trust as code points than as glyphs, and the en dash was the one RUF001 hit in
that file that had nothing to do with a Russian word.

*(Accepted 2026-09-30, from the phase 3 implementation handover.)*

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

`fragment` joins the schema's `required` list with a non-empty string type, so the model
can no longer omit it. Prompt rule 4 loses its null escape. The verification normalizes
typography on both sides before the substring test. Implements the guard
ADR-063 and the canonicalizer epic already specified; changes no other field.

**The guard had never run.** All 1,482 items the frozen corpus produced carry
`fragment` null, so `_verify_fragment` has never rejected anything and
`fragment_mismatches` reads 0. A zero that means "never tested" is worse than a number,
because it reads as success. The epic is explicit about what the field is for: "the whole
point of the field is to make a hallucinated sentence visible, and a hallucinated sentence
with a hallucinated source quote hides better than one without".

**The cause was the schema, not the model.** Measured across the 1,891 cached Qwen3.7
Flash answers: the model does not send null — it **omits the key entirely, on 1,552 of
1,552 items**. `fragment` was absent from `required`, and structured outputs let a model
skip what is optional. The control case is `proposed_tags`, equally optional, which the
model does emit: 124 candidates came back. So the omission is specific to this field, and
rule 4 supplied the reason — it ended with «Если подходящей цитаты нет, поставь null. Не
придумывай цитату.», two sentences in a row that make producing nothing the safe answer.

**Why null is not a legitimate answer here.** The first draft of this decision kept null
as a positive declaration for items whose news comes only from a link, measured at 12
items — 0.8%. That measurement was wrong, because it tested whether the *entity name*
appears in the post text. The fragment does not have to contain the entity name; it has to
show **where the item came from**. `bugfeature/8942` is the case: the repo author
`plugin87` exists only in the GitHub URL, while the text carries a perfectly good origin
line, «нашли репозиторий со скиллами для Claude Code, которые прокачивают его в UX/UI» —
76 verbatim characters. A post with no text gets no call at all, the shortest post that
produced an item is **42 characters**, and only 3 producing posts are under 50. There is no
post in this corpus without a quotable span, so there is no case for null.

**What null now means.** Exactly one thing: the model's quote failed verification.
`fragment IS NULL` becomes a queryable fabrication flag. That is the property the field was
supposed to have and could not have while absence and rejection looked the same.

**Why the match tolerates typography.** Telegram text is full of characters a model
re-types differently. Measured on the 1,368 producing posts: **84% contain an em or en
dash, 32% contain `«` or `»`, 50% contain a zero-width or emoji-modifier character.** The
old check collapsed whitespace and then tested for an exact substring. A non-breaking space
survives that, because Python's `str.split()` treats it as whitespace, but U+200B, U+200D
and U+FE0F do not. So a model that copied a span faithfully and swapped one dash would have
been recorded as fabricating. The mismatch rate would have measured our own check.

Normalization is NFKC, strip zero-width and emoji-modifier characters, fold the dash family
and the quote family each to one character, collapse whitespace — applied to both sides,
for comparison only. The test stays an exact substring and stays deterministic: there is no
threshold to calibrate. The **model's original text is stored**, not the normalized form and
not the post's own span.

**No `maxLength` in the schema.** The prompt still asks for 200 characters or fewer. A
verbatim quote that runs longer is a valid answer, not a failed call, and enforcing the
limit in the schema would turn one over-long quote into a lost post. `news.fragment` is
`Text`, so nothing downstream needs the bound.

**Failure behaviour is unchanged.** A quote that does not verify leaves `fragment` null,
increments the counter, and the item is kept. One bad quote must not cost the other items
in the same answer — the rule `canon.py` already follows for a failed post.

**The corpus re-run is deliberately not part of this.** The prompt and the schema both
change, so every cache key changes and the frozen corpus has to be canonicalized again for
about $0.14 and 30 minutes. A second prompt change is already queued: the instructions move
to English, and the prompt itself is up for review. Paying for two cold runs to land two
prompt changes is waste, so this decision is verified against the 19-post fixture snapshot
and the full corpus run happens once, after the prompt rewrite. Output grows by one quote
per item, about 14% more output tokens, which moves a full run from $0.128 to roughly
$0.14.

**Alternatives considered.** *Keep null legal as a declaration*: gives three clean buckets
— verified, declared-null, mismatched — but it is answering a case that does not exist in
this corpus, and it leaves the model an escape it has already proven it will always take.
*Derive the fragment in code* by picking the post sentence with the highest word overlap:
free, retroactive over the 1,482 stored items, and needs no re-run — but a derived quote
cannot contradict the sentence, so the guard stops being evidence about the model and
becomes a locator for a reader. *Keep the whitespace-only exact match*: no new code, and
the strictest reading of "copy character for character" — rejected on the 84% and 50%
measurements above. *A fuzzy fallback at 90% word overlap*: forgiving of real models, but
it adds an uncalibrated threshold and can accept a quote the model partly rewrote, which is
the thing being guarded against.

*(Accepted 2026-10-01, from the phase 3 fragment brainstorming session.)*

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

Every instruction to the canonicalizer is in English; the post text and links are passed in
their own language. `canonical_sentence` is written in the language of the post. The JSON
schema leaves the instruction text and travels only as `response_format`. The vocabulary is
shown as slug plus English label, from a new `facet_values.label_en` column. Rule 4 asks
for one contiguous span. Extends ADR-018, ADR-071; amends ADR-018's "the model is shown
`label_ru`". Design: `canonicalizer.md`, "The prompt".

**Understanding.** The system part is paid on nearly every call, and it is most of the
input bill: 1,344 tokens of a ~1,440-token median call, measured with the Qwen3 tokenizer
and matching the ~1,330 billed. Russian instructions cost more tokens than the same text in
English, and nothing requires them to follow the post's language. The owner's rule: the
instructions are always English, the post is always in its original language.

**Measured split of the 1,344 tokens:** rules 476, vocabulary 434, JSON schema 417. An
English draft of the rules is 321. The vocabulary is 276 with English labels, 158 as bare
slugs, 400 with English headers and Russian labels. The new prefix is about 600 tokens.

**Decisions and their alternatives.**

- *Sentence language: the post's own.* Alternatives were always Russian (identical output
  today, since every channel is Russian) and always English (cross-lingual retrieval for
  Russian queries, translated entity names that break ADR-028's validator, a renderer that
  translates back). The owner chose the post's language; v1 sees no difference, and the rule
  no longer ties output to the instruction language.
- *Schema not repeated in the text.* `strict` structured outputs already constrain the
  answer; the copy was 31% of the prefix. Alternative: keep it, the safest and 417 tokens a
  call forever. The fixture run is the check. — *superseded by ADR-074: the fixture run
  failed this check, and the schema text is back.*
- *English labels, from a new column.* The labels are definitions the model reasons with,
  not keywords: 157 of the 183 `incident` items contain none of «Инцидент, утечка, сбой».
  Alternatives: bare slugs (cheapest, no migration, but `media`, `incident`, `market`,
  `global`, `hardware`, `telecom`, `benchmark` lose their meaning); Russian labels with
  English headers (no migration, saves 34 tokens). A per-language vocabulary — labels in the
  channel's language — was raised and dropped: the prompt labels never reach a user, since the
  admin panel and the digest read `label_ru` from the database, and one prompt per language
  would split the provider's prefix cache.
- *One contiguous quote.* The ADR-071 fixture run lost one of two mismatches to a quote
  stitched from two sentences with `...`. Folded in here because it is the same rule and the
  same cold run.
- *Rule 2 unchanged.* 40 of the 468 empty posts, sampled at random, held memes, jokes, ads
  and channel promotion, with at most three arguable news posts.
- *Jev is recorded, not adopted.* TypeSafe's Jev answers typed questions with
  probabilities for $0.042/Mtok input and free output. Tested on three Russian posts it
  judged news, event type and language correctly. It could take the facets out of this prompt
  entirely, but that reverses ADR-018's "facets are assigned inside the canonicalizer call",
  needs a source for tag proposals, and has been measured on three posts. Recorded in
  `## Discovered` with the other places it fits.

**Assumptions.** Tag proposals keep `label_ru` and `justification_ru` in Russian; an admin
writes `label_en` at promotion (phase 8). `news.lang` stays the constant `ru`, since
multi-language is out of v1. A value with a null `label_en` renders as its slug. `reasoning`
joins `cache_key` in the same change, as ADR-072 requires, so one cold corpus run pays for
both.

**Risks.** Without the schema text the model learns field names only through the
constraint. English labels could shift facet choices. Both show up in the fixture run, and
the full corpus run records `domain=other` against the 41.2% baseline.

**Out of scope, kept separate:** the channel self-link in the post's links (its own
`## Discovered` entry), the 4% prefix cache hit rate, the unused `industry` axis.

*(Accepted 2026-10-03, from the phase 3 prompt brainstorming session.)*

### ADR-074 — The schema text stays in the prompt · accepted

**Short:** The JSON schema text stays at the end of the system prompt, compact, about 420 tokens a call. Rejected: no schema text (empty `domain` on most items); `minItems: 1` (not measured); a rule line naming `domain`; accepting the empty axis.

The system part ends with the JSON schema again, as compact text under an English header.
Supersedes ADR-073's "schema not repeated in the text". Everything else in ADR-073 stands:
English instructions, `label_en`, the post's own language, one contiguous quote.

**Understanding.** ADR-073 removed the schema copy because `strict` structured outputs
already constrain the answer, and named the fixture run as the check. The check failed.
With no schema text, Qwen3.7 Flash returned `"domain": []` on 11 of 15 fixture items. That
answer is schema-valid, because `NEWS_SCHEMA` declares no `minItems`. Code then wrote the
axis fallback `other` at confidence 1.0, so `domain=other` read 86.7% against a 31.2%
baseline, and none of it was the model's judgement.

**Measured, 2026-10-03, 19 fixture posts, one run per row, direct calls, nothing stored:**

| Prompt | Items | Empty `domain` | `domain=other` | Shortest input, tokens |
|---|---|---|---|---|
| English, no schema text | 15 | 12 | 13 | 718 |
| English, schema text appended | 15 | 0 | 3 | 1,140 |
| Russian, with schema text (the old prompt) | 15 | 0 | 5 | 1,277 |
| Russian, schema text removed | 16 | 5 | 7 | 854 |

The empty axis follows the missing schema text in either language, not the move to English.

**Decision.** The owner chose to put the schema text back. The form is the one measured:
the system part as ADR-073 built it, then a blank line, `Response schema:`, and
`canonical_json(NEWS_SCHEMA)` on one line. The rules and the vocabulary do not change.

**Cost.** About 420 tokens a call. The prefix saving against the Russian prompt shrinks
from about 44% to about 11% (1,277 to 1,140 on the shortest call).

**Alternatives considered.** *`minItems: 1` on `domain` in the schema*: costs no tokens,
not measured, and the provider may ignore or reject it. *A rule line naming `domain` as
required*: about 15 tokens, not measured, and it is prompt tuning against one number.
*Accept the empty axis*: three quarters of the corpus would carry a fallback instead of a
domain. The owner picked the only option with a measurement behind it.

**Assumptions.** Compact JSON, not pretty-printed, as before ADR-073. The schema stays the
last part of `system`, after the vocabulary. `NEWS_SCHEMA` itself is unchanged and still
goes out as `response_format`.

**Risks.** Each row above is one run of 19 posts. The full corpus run records
`domain=other` against the 41.2% baseline and would show it if the effect does not hold.

*(Accepted 2026-10-03, from the fixture run of the ADR-073 item.)*

### ADR-075 — The test database is dropped and recreated every session · accepted

**Short:** The test database is dropped with `WITH (FORCE)` and recreated every pytest session. Rejected: rebuilding the `public` schema; rebuilding only on detected drift; building it with `alembic upgrade head`.

`test_database_url` in `tests/conftest.py` drops `<db>_test` with `DROP DATABASE IF EXISTS
… WITH (FORCE)` and creates it again at the start of every pytest session, then builds the
schema as before: `CREATE EXTENSION IF NOT EXISTS vector` and `Base.metadata.create_all`.
The "does it exist?" check goes away. Nothing else in the fixture changes: the same sync
driver, the same AUTOCOMMIT maintenance connection, the same skip when Postgres is
unreachable. The database is left behind after the run, so a failure can be inspected.

**Why:** `create_all` creates missing tables and never alters an existing one, so a
`<db>_test` that outlived a schema change was silently stale. After migration `0003` added
`facet_values.label_en`, 8 tests failed and 23 errored with `column "label_en" of relation
"facet_values" does not exist` until the column was added to `meshbowl_test` by hand. A
fresh clone was never affected, which is why the suite's own history did not show it.
Nothing in the database is worth keeping: every test runs inside a transaction that is
rolled back, so the tables are empty between sessions.

**Understanding.** The test database must match the current models after any schema
change, with no manual step. It is for whoever runs `uv run pytest` on a machine where
`<db>_test` already exists. The dev database with the crawled corpus stays untouched.
ADR-056 stays as it is: `<db>_test` is built from the models, and `<db>_migrations` is the
only database built from the migrations. Not in scope: the `corpus load --schema` scratch
schemas, the migrations, anything under `src/`.

**Assumptions.** Nobody keeps data in `<db>_test` or reads it between runs. One pytest
session runs at a time. The name is always the configured database name plus `_test`, so
the drop cannot reach the dev database.

**Alternatives rejected:** dropping and rebuilding the `public` schema inside the existing
database gives the same guarantee, is slower, has to restore the `vector` extension the
drop takes with it, and waits on a lock held by any open session instead of closing it.
Rebuilding only when `compare_metadata` reports a difference costs as much as rebuilding
always, needs both code paths, and brings the stale database back for any drift the
comparison does not see. Building `<db>_test` with `alembic upgrade head` would turn one
wrong migration into a failure of every database test instead of the single clear one
ADR-056 provides.

**Measured while deciding**, median of 5 on a scratch database, 2026-10-03: today's no-op
`create_all` 0.064s; drop and recreate the database 0.164s; drop and rebuild the schema
0.211s; comparison alone, no drift, 0.161s. The comparison did report the missing
`label_en` column. Against a suite of about 13s the chosen option adds 0.1s.

**Correction, 2026-10-03.** The suite takes about 50s, not 13s: five runs gave 50.2s, 49.8s,
52.4s, 51.7s and 63.1s over 351 tests. "About 13s" was the 12.6s baseline, measured before
the canonicalizer and probe tests existed. `tests/test_canon.py` and `tests/test_probe.py`
take about 35 of the 50 seconds. The 0.1s cost of this decision was measured and is
unchanged. The correction is a paragraph here rather than a rewrite of the sentence above
or a new ADR: a rewrite would hide that the number was ever wrong, and a fact is not a
decision. Speeding the suite up was considered and not pursued. From the phase 0 entry in
`## Discovered`.

**Risks.** `WITH (FORCE)` closes every other connection to `<db>_test`, so an open `psql`
window on it is disconnected, and a second pytest session started while one is running
breaks the first. Neither happens today.

*(Accepted 2026-10-03, from the phase 0 entry in `## Discovered`. Follows ADR-056.)*

---

## Evaluation

### ADR-036 — Frozen corpus stores raw HTML, not just normalized rows · accepted

**Short:** The frozen corpus keeps raw HTML, a manifest and `posts.jsonl`, so a parser change can be replayed. Rejected: normalized rows only. Partly superseded by ADR-052: raw HTML is not committed.

`eval/corpus/<snapshot_id>/` holds `raw/<channel>/<cursor>.html.gz` (exact bytes as
fetched), `manifest.json` (URLs, timestamps, parser version) and `posts.jsonl`
(normalized). Roughly 4 MB gzipped for 14 days; committed to the repo.

**Why keep the HTML:** the parser is the most fragile component in the system. If
only normalized JSON is frozen, a parser change can never be replayed.

The `raw_html_sha256` this hash names is refined by ADR-048.

**Partly superseded by ADR-052:** the "committed to the repo" clause and the ~4 MB
estimate no longer hold. Raw HTML is git-ignored; only `posts.jsonl` and
`manifest.json` are committed. Everything else in this entry stands.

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

`eval/gold/*.jsonl`, one file per metric, each line `{id, label, labeled_at,
labeler}`, keyed to `news.content_sha256` or a post permalink — never to database
row ids, which change on re-import.

### ADR-039 — Metrics and the runner · accepted

**Short:** `eval.run` replays the pipeline into a scratch schema and writes metrics with `n=`; `eval.diff` prints metric deltas and a text diff of the digests.

`python -m eval.run --snapshot <id> --config <path>` replays the pipeline into a
scratch schema, computes the metrics with `n=` beside each, and writes
`eval/runs/<ts>.json`. `python -m eval.diff <a> <b>` prints metric deltas **and a
text diff of the digests themselves**.

Metrics: event recall, intra-digest duplicate rate, cluster purity, link
correctness, hallucination rate, facet precision, ranking quality (NDCG@10).

**Why the text diff:** numbers say something moved; the diff says whether you like
it. That is the part people actually read.

### ADR-040 — Labeling is scoped to four hours · accepted

**Short:** Labeling is scoped to four hours and ~120 labels over a 14-day corpus, two independent weeks; event recall is labeled from a candidate list. Rejected: recall from memory (3× slower).

Freeze 14 days across all 14 channels — measured at 200–320 posts/day, so roughly
2,800–4,500 posts and ~$0.35 to canonicalize in full. Two independent weeks: tune
on one, check on the other.

Budget: 40 min dedup pairs · 60 min event recall · 45 min ranking relevance ·
45 min facet precision · 30 min link correctness · 20 min slack.

Tooling: one local FastAPI page, four modes, keyboard shortcuts, appending JSONL.

**The trick that makes event recall fast:** do not ask for events from memory.
Generate a candidate list from the clusters and mark each `must / nice / no`, adding
anything missing free-text. Recognition is roughly 3× faster than recall and
produces the same gold set.

**Volume corrected by ADR-062:** the real corpus is 1,839 posts, not 2,800-4,500, and
canonicalizing it costs about $0.14 rather than ~$0.35. The four hours and the ~120
labels are unchanged.

**Refined by the phase 3 design:** costed from measured character counts, the full corpus
is $0.15 with prompt caching and $0.28 without it, over ~3,000 news items. `$0.14` was the
optimistic end. `canonicalizer.md` holds the breakdown.

*(Raised as Q8; accepted 2026-09-24.)*

### ADR-041 — First four test digests · accepted

**Short:** The first four test digests: AI releases, Russian tech sector, AI in medicine, hardware and chips; chosen to break the schema.

1. **ИИ: релизы моделей за неделю** — `domain=ai` + `event_type=release`. High
   volume, heavy duplication: the clustering stress case.
2. **Российский техсектор** — `geo=ru`, all domains. Exercises the geo axis and
   forces multi-item post splitting to work.
3. **ИИ в медицине** — `domain=ai` × `industry=medicine`. A facet intersection with
   low volume; it will likely come out thin or empty.
4. **Железо и чипы** — `domain ∈ {hardware, chips}`. Tests multi-valued domain and
   an adjacent-value boundary: where does an Nvidia GPU launch go?

**Why these four:** they are chosen to break the schema, not to flatter it. #3's
thin-digest failure mode should surface in week one rather than month three, and if
#4 shows the model cannot consistently separate two adjacent values, they should be
one value.

*(Raised as Q6; accepted 2026-09-24.)*

### ADR-047 — Every field of `_probe_meta.json` is asserted, or declared unassertable · accepted

**Short:** Every field of `_probe_meta.json` is asserted by a test or marked as capture provenance; `fwd` counts the forward container class. Rejected: unasserted expectation fields (two were silently wrong).

The probe measurements captured with the 16 `t.me/s` fixtures are the parser's
expectation, so each field is either checked by
`test_fixture_parses_against_probe_measurements` or explicitly marked as capture
provenance that no test may rely on. There is no third category.

Asserted: `posts`, `title`, `views_n`, `reaction_items`, `first_dt`, `last_dt`, `subs`,
`fwd` (as `sum(is_forward)`) and `reactions_blk` (as the number of posts carrying a
reactions block). Provenance, never asserted: `status`, `ms`, `bytes`. Removed:
`replies` and `is_preview_disabled`, which the parser does not model and therefore
cannot be held to, and `before_link`, superseded by
`test_next_before_matches_the_cursor_telegram_emits` — that test checks the cursor
*value* against Telegram's own `<link rel="prev">`, which is strictly stronger than a
boolean saying the link exists.

`fwd` counts the forward *container* class rather than the `_name` anchor: a forward
from a private channel renders the container without an anchor, so anchor-counting
undercounts. One such post appeared in the live sweep of 2026-09-28, none in the 16
fixtures.

**Why:** the file shipped with two silently wrong fields — `fwd` at exactly twice the
truth (16 recorded against 8 real, the probe having counted `forwarded_from`
substrings, which occur twice per block) and `reactions_blk` at zero everywhere
against 5-20 real blocks per page. Both were in the nine fields no test asserted. A
wrong value in a file `conftest.py` advertises as an independent expectation is worse
than no value, and only an assertion keeps one honest.

**Limit of the independence claim:** `fwd` keys on the same class the parser keys on,
so that assertion is a consistency check rather than an independent oracle. It catches
a parser change; it would not catch Telegram renaming the class.

*(Accepted 2026-09-28, from the phase 1 entry in `## Discovered`.)*

### ADR-052 — Raw corpus HTML is kept on disk, not in git · accepted

**Short:** Raw corpus HTML is git-ignored; `posts.jsonl` and `manifest.json` with a sha256 per raw file are committed. Rejected: committing everything (permanent size in every clone); database-only freezing (no parser replay).

`eval/corpus/<id>/raw/` is git-ignored. `posts.jsonl` and `manifest.json` are
committed. `manifest.json` carries a sha256 per raw file, so a local `raw/` can be
checked against the `posts.jsonl` committed beside it.

**Why:** git history is permanent, and gzipped HTML does not delta-compress between
versions, so a snapshot costs its full size forever even after it is deleted from the
working tree. Measured from the 16 fixtures, one 14-day snapshot of 14 channels is
5-10.5 MB, not the ~4 MB ADR-036 assumed. Phase 9 grows the corpus toward ~40
channels (ADR-013), where a snapshot is 15-30 MB. Two to four snapshots over the
project's life is 20-60 MB of permanent history.

**What it costs:** a fresh clone can no longer replay a parser change. That capability
is kept where it is actually used — on the machine that ran the capture, and on the
server. `corpus verify` therefore runs only where `raw/` exists.

**Rejected:** committing everything (pays for insurance in every clone, forever);
database-only freezing (the raw bytes are not in the database at all, only a hash in
`posts.raw_html_sha256`, so a parser change could never be replayed — the thing that
made the `&amp;` link fix, the forward count fix and the `data-view` fix provable).

**Sizes corrected by ADR-062:** a snapshot is 3.78 MB, not 5-10.5 MB, and ~10.8 MB at 40
channels rather than 15-30 MB. The decision stands on the ratio instead: 3.78 MB is about
twice this repository's entire history.

*(Accepted 2026-09-28. Partly supersedes ADR-036.)*

### ADR-053 — Capture writes files; a separate command loads the database · accepted

**Short:** `corpus capture` writes only files; `corpus load` inserts posts through `upsert_posts`. Rejected: writing posts during the crawl (a second writer to the same table).

`meshbowl corpus capture` writes only to `eval/corpus/<id>/` and touches no database
table, not even `fetch_log`. `meshbowl corpus load <id>` reads `posts.jsonl` and
inserts posts, with an optional target schema. Load reuses `upsert_posts`, so
`content_sha256`, `is_ad` and `erid` come from the same code as a live sweep.

**Why:** ADR-039 already requires loading a snapshot into a scratch schema for the
eval runner, so the loader is not optional. Writing posts during the crawl would not
replace it — it would add a second writer to the same table, and two writers must
then agree forever.

**What it buys in practice:** the database is emptied often during phases 3-6 —
schema changes, bad migrations, a canonicalizer run that wrote nonsense. Reloading a
snapshot takes seconds and no network. Re-crawling takes 40 minutes and returns
*different* data, because posts were edited and deleted in the meantime, which
silently changes the measuring stick.

It also decouples the fragile part. Capture makes ~485 network requests and can stop
half way; a failure then leaves a resumable folder and an untouched database.

*(Accepted 2026-09-28, with ADR-039's scratch schema reconfirmed.)*

### ADR-054 — The manifest is the resume journal · accepted

**Short:** The manifest is the resume journal: each page is appended and flushed atomically; a re-run skips recorded pages. Rejected: a separate journal file.

Every fetched page is appended to `manifest.json` and flushed before the next request
is sent, written through a temp file and an atomic rename. Re-running `capture` on an
existing snapshot id skips the `(channel, cursor)` pairs already recorded and
continues from the lowest cursor each channel reached.

**Why:** 485 requests over ~40 minutes will sometimes not finish — the breaker trips
(ADR-029, ADR-050), the laptop sleeps, the network drops. Without resume a failure at
minute 35 costs the whole run, and the retry captures *different* pages because the
source moved while you waited. A separate journal file was rejected: the manifest
already records exactly the fields resume needs.

*(Accepted 2026-09-28.)*

### ADR-055 — The window is filtered in the normalized file, not in the stored bytes · accepted

**Short:** The window filter applies to `posts.jsonl`, not to stored raw pages; `posts.jsonl` holds full `RawPost` with views and reactions, in a deterministic serialization. Rejected: trimming pages before storing.

A channel's last page straddles the window boundary. `raw/` keeps the whole page as
fetched; `posts.jsonl` keeps only the posts inside the window. `corpus verify`
re-parses whole pages and applies the same filter before comparing.

`posts.jsonl` holds `RawPost` in full, **including `views` and `reactions`**, which
the `posts` table has no column for. They are present in the captured HTML and phase
5 needs them, so dropping them here would lose them permanently.

Serialization is sorted by canonical channel then message id, with sorted JSON keys,
`separators=(",", ":")`, `ensure_ascii=False` and ISO-8601 UTC timestamps. Each of
those is required for the phase-2 acceptance test — without them Python dict order
and float formatting make "identical twice" untestable.

**Why filter the derivation rather than the capture:** ADR-036's point is that stored
bytes are the bytes that were fetched. Trimming a page before storing it would make
the archive a rendering of our intent rather than a record of the source. A corpus
with ragged edges, meanwhile, is not a fixed measuring stick — so the filter belongs
between the two.

*(Accepted 2026-09-28.)*

### ADR-058 — One capture owns a snapshot, and says so in a heartbeat · accepted

**Short:** One capture owns a snapshot through `capture.lock` with a heartbeat; a marker younger than 120 s blocks a second capture; `verify` reports orphan raw files. Rejected: a `--force` flag; merging manifests; a process-id check; several workers.

`corpus capture` writes `capture.lock` into the snapshot root: JSON holding the host,
the process id, `started_at` and `heartbeat_at`, flushed through a temp file and an
atomic rename like the manifest beside it. The heartbeat is refreshed once per page,
fetched or replayed. A capture that finds a marker whose heartbeat is younger than 120
seconds prints who holds the snapshot and how long ago they moved, and exits non-zero
having touched nothing. A capture that finds an older one takes ownership and continues
as an ordinary resume. The marker is git-ignored and removed on any controlled exit,
including a stop on an open breaker or a spent budget.

Ownership is re-checked, not merely presence: a running capture whose next heartbeat
finds a marker that is no longer its own aborts immediately. A wrongful takeover — a
suspended laptop makes a live owner look stale — therefore costs the old process its
next page instead of costing the snapshot.

`corpus verify` additionally reports raw files that no manifest record names, as an
`ArchiveProblem` like any other, so an orphaned page is a non-zero exit rather than
dead weight nobody sees.

**Why:** two `corpus capture` processes on one snapshot id corrupt it silently. Each
reads the manifest once, holds it in memory, and rewrites the whole file at every
channel boundary, so the last writer wins and the other's journal entries are gone
while both have already written their raw files. Observed on 2026-09-28: a stopped
capture's child process was still running when a second was started, and three
`remedia` pages ended with a stored sha256 that did not match the file beside them.

The mild symptom is that mismatch, which `verify` catches. The severe one is that
`read_archive` walks `manifest.pages` and not `raw/`, so pages whose records were
overwritten away are invisible: if each process covered some channels, the surviving
manifest holds one set, `posts.jsonl` is derived from that set alone, `finished_at` is
stamped, and **`verify` passes on a corpus that is quietly a fraction of its intended
size**. Nothing in the snapshot directory marked a capture as in progress.

**Why a heartbeat rather than a flag:** the failure was not a crash. It was a human
believing a process had stopped when it had not. A `--force` flag hands that same
judgement back to the person who already made it wrong once; a heartbeat gives it to an
observable fact instead. 120 seconds is roughly a fourfold margin over the longest
legitimate gap — one token-bucket wait plus one HTTP timeout, about 25 seconds at the
backfill rate. A breaker trip needs no allowance: capture stops the run and exits
rather than waiting in process.

**Alternatives rejected:** merging the manifest on every write preserves journal
entries but leaves two processes fetching the same page, writing different bytes to one
path, and doubling the request rate at a source ADR-029 exists to be polite to.
Reporting orphans without preventing the collision leaves the vanished-channel case
verifying clean, which is the dangerous half. A process-id liveness check is awkward on
Windows without a new dependency, and a process id can be reused. A work queue with
several fetching workers was considered and does not apply: the global bucket fixes the
schedule at 1 req/5s, so more workers buy no speed, and — since the bucket is
per-process where the breaker and budget are not — they would multiply the rate at the
source instead.

*(Accepted 2026-09-28, from the phase 2 entry in `## Discovered`. Refines ADR-054.)*

### ADR-061 — A complete snapshot is read-only, and `finished_at` says the corpus is complete · accepted

**Short:** A complete snapshot is read-only: `run` checks completeness from `stops` before writing, identical manifest writes are skipped, `finished_at` is stamped only when complete. Rejected: refusing to run on a finished manifest (needs a flag); a second `completed_at` field.

Two changes to `Capture.run`, one to `Snapshot.write_manifest`.

`run` decides completeness before it writes anything. A manifest whose `channels` are
all present in this run's request, and whose every channel carries a stop in
`StopReason.COMPLETE`, is finished: the run builds its report from the journal, releases
the lock and returns without touching `manifest.json`. `write_manifest` byte-compares the
payload against the file and skips an identical write, so every other path stops
rewriting too. And `manifest.finished_at` is stamped only when that same predicate holds,
which makes the field's name true.

**Why:** re-running `capture` on the finished `2026-09-14_2026-09-27` snapshot printed
"snapshot complete; nothing left to capture", made zero requests, and wrote 329
insertions and 165 deletions into a committed file. Measured 2026-09-29. Two causes: a
fresh `finished_at`, and `duration_ms: null` added to all 164 page records by ADR-057's
new field. A frozen corpus that a no-op command modifies is not frozen, and every phase
after this one is measured against it.

**The severe half is not the diff.** `run` cleared `finished_at` and wrote the manifest
*before* the walk, so throughout a 164-page replay the committed file said
`finished_at: null`. A crash in that window leaves a committed snapshot claiming a run
that never finished — from a command that had nothing to do.

**Why the gate reads `stops` and not `finished_at`:** because `finished_at` was stamped
unconditionally after the channel loop, including when the run broke out on
`circuit_open` or `budget_exhausted` with channels still uncaptured. So the field already
meant "the last `run` call returned without crashing" while its name claimed something
stronger, and it was false on exactly the path a reader would check — the interrupted
capture they came back to. Making it derived from the predicate gives the manifest one
authority on completeness instead of two that can disagree.

**What the lost fact cost:** nothing readable. No code read `manifest.finished_at` for a
decision; `_existing_manifest` ignores it. "When did the last run end" survives in the
`corpus_channel_captured` log line and the CLI's elapsed line, which reads
`CaptureReport.finished_at` — still stamped unconditionally, because it is the run's own
end time rather than a claim about the corpus.

**Why both mechanisms and not just the gate:** the gate covers a fully complete snapshot.
It does not cover a resume where one channel has work and the rest do not — the
per-channel `write_manifest` inside the loop fires once per channel, and every call for
an already-finished channel writes identical bytes. The byte-compare is three lines and
closes the class rather than the instance.

**Alternatives rejected:** refusing to run at all against a finished manifest is the
strongest statement, but adding a channel later would then need a flag, and ADR-058
already argued that a flag hands judgement back to the person who got it wrong. It also
turns a harmless command into an error. Keeping the write and accepting the diff was
rejected because the mid-run `finished_at: null` window is a correctness problem, not
cosmetics. A second `completed_at` field beside `finished_at` records both facts and
lies about neither, but `stops` already answers completeness, and the new field would
rewrite all 164 records the first time anything wrote.

**What is deliberately left alone:** `duration_ms: null` on a replayed page record. Those
pages have no measured duration, so the key is correct, and a partial resume writing it
is a real write. `write_lock` keeps writing unconditionally: a heartbeat that skips an
identical write would stop proving liveness, and the marker is git-ignored (ADR-058).

**Measured while deciding this, read-only on the committed snapshot:** `posts.jsonl`
re-derives byte-identical from `raw/` — 2,751,049 bytes, same sha256 — with zero archive
problems, and all 14 channels carry `window_edge`. So the drift was confined to
`manifest.json`, and the replay this gate now skips was provably producing nothing new.

*(Accepted 2026-09-28, from the phase 2 entry in `## Discovered`. Refines ADR-054 and
ADR-058, and corrects a field ADR-057 made visible.)*

### ADR-062 — The corpus is half the size every estimate assumed · accepted

**Short:** Measured corpus: 164 pages, 1,839 posts, 131 posts/day, 3.78 MB raw, about $0.14 to canonicalize; half of every estimate. ADR-013, ADR-040 and ADR-052 stand. Rejected: a 28-day window or more channels to restore volume; a test on the documented rates.

The real 14-day capture of all 14 channels is **164 pages and 1,839 posts** — 131
posts/day, 3.78 MB of gzipped raw HTML (20.2 MB plain), a 2.75 MB `posts.jsonl`, and
about 14 minutes of crawling at 1 req/5s inside a 20-minute wall clock that held two
breaker waits. Every project estimate assumed roughly twice that. This entry holds the
measurement; ADR-040, ADR-052 and ADR-013 point here rather than repeating it.

**The cause is `posts_per_day` in `configs/channels.yaml`.** Every one of the 14 values
was high, none low, by 1.2x to 3.7x with a median of 2.1x. The error scales with volume:
the four busiest channels are 2.9x to 3.7x high, the five quietest 1.2x to 1.3x. Those
numbers came from the 2026-09-24 one-page probe, which extrapolated a daily rate from the
time span of a single page. Channels post in daytime bursts, so that extrapolation
overstates most for the channels that burst hardest. The values are corrected to the
measured ones and now sum to 131 rather than 323. Neither `posts_per_day` nor
`subscribers` is parsed into `SeedChannel`, so both are documentation only — correcting
them changes no behaviour.

**ADR-040 stands.** The four-hour labeling budget was a time box, not a function of post
count, so it does not move, and neither do the ~120 hand labels or the two-independent-
weeks structure. What moves is the cost: canonicalizing the whole corpus is about
**$0.14**, not ~$0.35, over 1,839 posts rather than the 2,800-4,500 it assumed. Two weeks
of ~920 posts each is ample for the dedup pairs and the week of event recall the four
hours actually buys.

**ADR-052 stands, with one argument it did not have.** Its size case was 5-10.5 MB per
snapshot; the truth is 3.78 MB, so the estimate was 1.3x to 2.8x high. The conclusion
survives on a ratio rather than an absolute: this project's entire git history is about
2 MB, so one snapshot's raw HTML is roughly **twice everything ever committed**, and
gzipped HTML does not delta-compress, so it costs that forever even after deletion from
the working tree. Corrected projections: 3.78 MB per snapshot at 14 channels, ~10.8 MB at
the ~40 of ADR-013, and 7.6-43 MB over the project's life against the 20-60 MB claimed.
The capability it gave up is also smaller than it looks: a fresh clone still carries 16
parser fixtures at 392 KB plus the 2-page fixture snapshot at 80 KB, and those are what
proved the `&amp;` link fix, the forward-count fix and the `data-view` fix.

**ADR-013 stands, strengthened.** Its ~40-channel target is about the number of
independent sources, not post volume, so the number does not move. But at 131 posts/day
the event stream is sparser than assumed, so the coverage counts of 1 or 2 that ADR-013
was written about are even more common than it predicted. Evidence for the decision, not
against it.

**Why the corpus was not re-captured to restore the volume:** widening the window to 28
days would reach ~3,700 posts and land back inside ADR-040's range, but it buys volume
with a freshness asymmetry — a 28-day-old post has had four weeks to collect views and
reactions, a one-day-old post has had a day, and those are exactly the ranking inputs of
phase 5. Adding channels instead would invalidate a snapshot frozen three commits earlier
and pull phase 9 work in front of phase 3. The corpus is a measuring stick, not a
training set, and 1,839 posts over 14 channels and 14 days measures what phase 3 needs
measured.

**Not guarded by a test.** A test asserting the documented rates still match the corpus
would fail on ordinary channel drift, which is the mistake ADR-059 rejected in the
test-count floor. The rates are a sanity reference for a reader; the live values come
from crawling.

*(Accepted 2026-09-28, from the phase 2 entry in `## Discovered`. Amends the arithmetic of
ADR-040, ADR-052 and ADR-013; overturns none of them.)*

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

Voice stylization, audio, multi-language, mini app, payments, per-user
personalization, Telethon, Go.

### ADR-043 — We do not republish posts · accepted

**Short:** We do not republish posts; a digest is original text plus a link to the source.

A digest is original text plus a link to the source.

**Why:** cleaner legally, and better as a product.
