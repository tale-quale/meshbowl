# Canonicalizer

Phase 3. Where a post becomes news items.

Decisions and their reasoning live in `decision-log.md` (ADR-003, ADR-014, ADR-016,
ADR-018 to ADR-021, ADR-063, ADR-064, ADR-066). This file is the design. The provider,
cache and cost accounting it runs on live in `llm-layer.md`.

---

## Why this exists

Everything after phase 3 works on news items, not posts. Clustering compares canonical
sentences. Ranking scores items. A digest selects them by facet. A post is the wrong
unit for all three: broad channels publish "5 news of the day" as one message mixing AI,
crypto and robotics, and a post-level unit inherits every tag and pollutes every
cluster (ADR-003).

So one post becomes an array of items, usually one, sometimes several. Each item has its
own sentence, its own facets and its own entities. The link still points at the whole
post — we never republish, and there is nothing finer to link to.

---

## What a news item is

One thing that happened, stated once, neutrally.

| Field | What it holds |
|---|---|
| `canonical_sentence` | One Russian sentence. No emoji, no hashtags, no "подпишись", no ad copy. This is the only thing phase 4 embeds (ADR-016) |
| `fragment` | A verbatim quote from the post, up to 200 characters, showing where the item came from |
| `lang` | `ru` for this corpus; the column exists because the source will not stay Russian forever |
| `event_type`, `geo` | The two single-valued facets, denormalized onto `news` for cheap filtering |
| `content_sha256` | sha256 of the canonical sentence plus the post permalink |

`content_sha256` is a stable key, not a change detector. ADR-038 keys gold labels to it
precisely because row ids change on re-import, and this layer gets re-imported every time
a prompt changes.

### The fragment is checked, not trusted

The model returns the quote; code verifies it appears in the post text after whitespace
normalization. A quote that does not match leaves `fragment` null and increments a
counter in the run report.

Asking for character offsets instead would be cheaper, but models are unreliable at exact
indices. Accepting the quote unchecked would be worse than having no fragment at all: the
whole point of the field is to make a hallucinated sentence visible, and a hallucinated
sentence with a hallucinated source quote hides better than one without.

---

## The prompt

Two parts, split so the provider can cache the first.

**`system`** — the instructions, the live facet vocabulary with Russian labels, and the
output schema. Roughly 1,200 tokens, and byte-identical for every post in a run. The
vocabulary is read **from the database**, not from `configs/facets.yaml`. That is what
lets a value an admin promotes take effect without a code change, which is the whole
point of ADR-020.

**`user`** — the post: its text, its publish date, and its outbound links.

The publish date is there so "вчера" and "на следующей неделе" resolve to something. The
links are there because a product name often appears only in a URL. The channel name is
deliberately **not** there: it invites the model to write channel branding into a sentence
that is supposed to be neutral.

A vocabulary change changes every cache key in the run. That is correct behaviour, not a
bug — ADR-037 wants a prompt change to show its price before it runs.

---

## The output schema

```json
{
  "items": [
    {
      "canonical_sentence": "Сбер представил ГигаАгента — автономного ИИ-агента…",
      "fragment": "Сбер показал ГигаАгента — автономного и универсального ИИ-агента",
      "domain": [{"slug": "ai", "confidence": 0.95}],
      "industry": [],
      "event_type": {"slug": "release", "confidence": 0.9},
      "geo": {"slug": "ru", "confidence": 0.95},
      "entities": [
        {"name": "Сбер", "kind": "company", "role": "subject"},
        {"name": "ГигаАгент", "kind": "product", "role": "subject"}
      ],
      "proposed_tags": []
    }
  ]
}
```

Confidence sits on each value, not on each axis, because `news_facets.confidence` is per
`(news, facet_value)` pair (ADR-019). A post tagged `ai` at 0.95 and `robotics` at 0.6 is
exactly the case a narrow topic needs to be able to reject.

`items` may be empty. A post with no text gets no call at all.

---

## Facets: the gate and the fallbacks

The model chooses from the live vocabulary. Then code checks the answer, in this order:

1. Normalize the slug through `tag_aliases` (ADR-020). `нейросети` becomes `ai` before
   anything else looks at it.
2. Look the slug up in active `facet_values` for that axis.
3. If it is not there, apply the axis fallback and record a proposal.

| Axis | Required | Fallback when the value is unknown |
|---|---|---|
| `domain` | yes, 1–3 | `other`, keeping the model's confidence |
| `industry` | no, 0–2 | drop the value; the axis is allowed to be empty |
| `event_type` | yes, one | `other`, which the vocabulary already has |
| `geo` | yes, one | `global` |

### `domain` gains an `other` value

`event_type` had an `other` from the start and `domain` did not, although both are
required. `domain` now carries `{slug: other, label_ru: "Другое"}` as its thirteenth
value. Facet value slugs are a plain text column with no CHECK constraint, so this was a
config change and a re-seed, not a migration.

This is the decision that keeps the corpus whole. Measured on the frozen snapshot, the
three largest channels — `whackdoor`, `provod`, `technomotel` — are 41% of all 1,839
posts, and much of what they publish is entertainment: a TV award, a music festival, a
game figurine. None of the twelve tech domains fit any of them. Without `other` those
posts would either be dropped, losing them permanently, or forced into a wrong domain,
poisoning every topic that selects it.

With `other` they are kept, marked, and countable, and the model's own proposal says what
the missing axis value should have been called. That is the same shape ADR-014 already
uses for ads: flagged and penalized downstream, never dropped from storage.

---

## Entities

The model returns a name, a kind (`company`, `product`, `person`, `other`) and a role
(`subject` or `mentioned`).

Code normalizes the name deterministically: NFKC, casefold, collapse whitespace, strip
trailing punctuation. `entities` is deduplicated on `(kind, name_normalized)` and the
first spelling seen is kept as the display `name`.

**No LLM entity resolution in phase 3.** Deciding that `Сбер` and `Сбербанк` are one
company is real work with real failure modes, and nothing in phases 3 to 6 needs it: the
hard dedup signals of ADR-015 are forwards, links, arxiv ids and repos, and the soft path
is embeddings. When entity resolution earns its place it will be its own decision, with
`entities.aliases` already waiting for it.

---

## Tag proposals

A value the model wanted and was not allowed to use becomes a row in `tag_candidates`,
keyed on `(facet_id, proposed_slug)`, plus one `tag_candidate_items` row per item that
proposed it.

The model supplies both a slug and a Russian label, because the vocabulary's own
convention is English slugs with `label_ru` beside them. The slug is lowercased and
stripped to ascii before it becomes a key.

`item_count` and `channel_count` are **recomputed** from `tag_candidate_items` after each
run, never incremented. A re-run of the same posts must not double a count, and ADR-020's
promotion rule — five items from three channels within fourteen days — is worthless if
the numbers drift upward on every replay.

`nearest_value_id` and `nearest_similarity` stay null. ADR-021 fills them by comparing the
candidate against facet value centroids, which needs embeddings, which arrive in phase 4.

A `pending` candidate that no longer has any items after a run is deleted, so fixing a
prompt also cleans up what the old prompt proposed. A candidate an admin has already
decided — `accepted`, `merged` or `rejected` — is never deleted. That is history.

**Phase 3 collects evidence and stops there.** The admin queue, the promotion decision and
the mandatory backfill are phase 8 work. The evidence has to start accumulating now, or
there is no data on the day the promoter is built.

---

## Commands

### `facets seed`

```
meshbowl facets seed [--schema NAME]
```

Loads `configs/facets.yaml` into `facets`, `facet_values` and `tag_aliases`. Idempotent
and safe to re-run. It inserts and updates; it never deletes a value, because an admin may
have added one that the file does not know about.

Built. Every upsert is guarded on the row actually differing, so a second run over an
unchanged file writes no row at all — the three tables come out byte-identical,
timestamps included. What the file owns, a re-seed overwrites: labels, the axis flags,
the alias target. What it does not own, it leaves: `is_active`, because deactivating a
value is an admin decision, and `centroid`, because that is computed from embeddings
(ADR-021).

A dangling alias — one naming a slug the file does not define — is rejected by
`Vocabulary.load` before the session opens, and the error names the alias. It would
otherwise swallow a facet assignment silently: normalization through `tag_aliases`
happens *before* the slug lookup, so an alias pointing nowhere maps a good answer onto
nothing. The same rejection covers aliases listed under an axis the file has no facet
for.

### `canon run`

```
meshbowl canon run [--schema NAME] [--channel USERNAME]... [--limit N]
                   [--concurrency N] [--max-usd X] [--refresh] [--dry-run]
```

Canonicalizes posts already in the database. `corpus load <id> --schema NAME` is the step
before it. No network for posts, no file reading — which also means `is_ad`, `erid` and
`content_sha256` are already computed by the same code a live sweep uses.

By default it takes only posts with no `news` rows, so an interrupted run resumes cheaply
even with a cold cache. `--refresh` re-canonicalizes everything in scope.

`--dry-run` counts the posts it would call and prices them from their character counts,
without calling anything.

**It runs concurrent, default 8 in flight.** Sequentially, 1,836 calls at roughly three
seconds each is about 90 minutes, and every prompt change pays that again — which would
quietly kill the fast iteration loop this whole phase exists to create. At 8 in flight it
is about 12 minutes. Determinism is unaffected: the cache is content-addressed per post,
and export order comes from a sort, never from completion order.

### `canon export`

```
meshbowl canon export [--schema NAME] [--out PATH]
```

Writes the news layer as JSONL, sorted by canonical channel, then message id, then item
index. Sorted keys, `separators=(",", ":")`, `ensure_ascii=False` — the same rules
`posts.jsonl` follows, for the same reason: without them "identical twice" is untestable.

It omits row ids and timestamps, which are not reproducible, and carries the post
permalink instead. Everything that a prompt can change is in the file; nothing that only
a clock can change is.

The export is **not committed**. `eval/exports/` joins `eval/llm_cache/` and
`eval/runs/*.json` in `.gitignore`. Measured: the file is 2.6 MB for ~3,000 items, 443 KB
on first commit, and about +215 KB for each later commit that rewrites every sentence. The
reason to keep it out is not that size — it is that the size scales with the channel count,
which is headed from 14 toward 40 and beyond, and git history cannot be pruned afterwards.
ADR-039 already owns run-to-run diffing, in `eval/runs/`, and a local `diff` of two exports
covers the rest.

---

## Re-running

A re-run replaces news **per post**, inside one transaction per post: delete that post's
`news` rows, insert the new ones.

The delete cascades to `news_facets`, `news_entities` and `tag_candidate_items`, so no
orphan survives. Row ids are renumbered, which is fine and expected — ADR-038 keyed gold
labels to `content_sha256` for exactly this reason.

Per post rather than per snapshot, because a `--channel` run must not wipe the thirteen
channels it was not asked about, and because a run that dies halfway should leave a
coherent database rather than an empty one.

---

## Errors and edge cases

| Situation | Behaviour |
|---|---|
| Post has no text | No call, no items. 3 posts in the frozen corpus |
| Post is an ad (`erid`) | Canonicalized like any other. ADR-014 penalizes in ranking, it does not drop |
| Model returns an empty array | Accepted. Some posts really are not news |
| Model names a dead facet value | Axis fallback, plus a `tag_candidates` row |
| Model returns more than 3 domains | Keep the 3 with the highest confidence, record nothing as an error |
| Fragment is not in the post text | `fragment` stays null, the run counts it |
| Entity name is empty after normalizing | Entity dropped, the run counts it |
| Call fails after its retries | Post skipped with an `llm_calls` error row; the run continues and names the count |
| Dollar ceiling reached | Run stops cleanly, non-zero exit, the report says how far it got |
| Vocabulary is not seeded | Refuse to start, naming `facets seed`. A run against an empty vocabulary would propose all 38 values |

---

## Testing

No test calls a real model. The fake provider from `llm-layer.md` serves fixture
responses.

| What | How |
|---|---|
| Post to items | Fake provider returns a two-item answer; assert two `news` rows with the right facets and entities |
| The vocabulary gate | An answer naming `entertainment` becomes `domain=other` plus one `tag_candidates` row |
| Aliases run first | An answer naming `нейросети` becomes `ai` and proposes nothing |
| Axis fallbacks | One test per axis: unknown `geo` becomes `global`, unknown `industry` is dropped |
| Counts do not drift | Run twice; assert `item_count` and `channel_count` are unchanged |
| A stale candidate is cleaned | Change the fake answer so a proposal disappears; assert the pending row goes |
| A decided candidate survives | Mark one `rejected`, re-run, assert it is still there |
| Fragment verification | An answer quoting text that is not in the post leaves `fragment` null |
| Per-post replace | Re-run one channel; assert the other channel's news rows kept their ids |
| Replay is free and identical | Run, export, `--refresh`, export; assert zero provider calls and identical bytes |
| Export determinism | Export twice, compare bytes; and assert sort order across channel, msg id and idx |
| Seeding is idempotent | `facets seed` twice; assert row counts are unchanged and an admin-added value survives |
| Refuses without a vocabulary | Empty `facet_values`; assert a non-zero exit naming the seed command |

Tests run against the tiny committed fixture snapshot, not the 1,839-post one.

---

## Measured expectations

Character counts are measured on the frozen corpus. Token counts and latency are
estimates, and the real run replaces them.

| | estimated |
|---|---|
| Posts calling the model | 1,836 of 1,839 |
| Static prefix | ~1,200 tokens, identical for every call |
| Post text | 780,315 characters, ~325,000 tokens |
| News items out | ~3,000, so ~1.6 per post |
| Cost, no prompt caching | ~$0.28 |
| Cost with prompt caching | ~$0.15 |
| Duration at 8 in flight | ~12 minutes |
| Replay | zero cost, seconds |
| Export | 2.6 MB, ~3,000 lines |

The phase 3 exit criterion is one dollar, so the headroom is at least threefold even if
prompt caching never engages. ADR-040 estimated $0.14; that figure assumed caching and is
the lower end of this range.

Two numbers are worth watching on the real run, because they say something the estimates
cannot. **Items per post** above roughly 2.5 means the model is splitting one event into
several. **`domain=other` share** is the honest measure of how much of this corpus is not
tech news at all, and it is the input to whether the vocabulary needs an entertainment
axis value or the channel list needs pruning.

---

## Out of scope

No embeddings — `news.embedding` stays null until phase 4. No clustering, no ranking, no
digest. No entity resolution. No promotion of a tag candidate, no admin queue, no
backfill. No live crawling: this command reads posts that are already stored.
