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
| `fragment` | A verbatim quote from the post, up to 200 characters, showing where the item came from. Required of the model; null only when its quote failed verification (ADR-071) |
| `lang` | `ru` for this corpus; the column exists because the source will not stay Russian forever |
| `event_type`, `geo` | The two single-valued facets, denormalized onto `news` for cheap filtering |
| `content_sha256` | sha256 of the canonical sentence plus the post permalink |

`content_sha256` is a stable key, not a change detector. ADR-038 keys gold labels to it
precisely because row ids change on re-import, and this layer gets re-imported every time
a prompt changes.

### The fragment is mandatory, and it is checked, not trusted

The quote is **required** (ADR-071). It is in the schema's `required` list with a non-empty
string type, and prompt rule 4 offers no way out. There is no case for null: a post with no
text gets no call at all, the shortest post that produced an item is 42 characters, and the
fragment only has to show **where the item came from** — it does not have to contain the
entity name. A post whose news sits in a URL still has a line of text introducing it.

Before the substring test, both sides go through the same normalization: NFKC, zero-width
and emoji-modifier characters stripped, the dash family and the quote family each folded to
one character, whitespace collapsed. Measured on the frozen corpus, 84% of producing posts
carry an em or en dash, 32% carry `«` or `»`, and 50% carry a zero-width or emoji-modifier
character. Without that fold, a model that copied a span faithfully and swapped one dash
would be recorded as fabricating, and the mismatch rate would measure the check instead of
the model. The test itself stays an exact substring, so there is no threshold to calibrate.

The **model's own text is stored**, not the normalized form and not the post's span.

A quote that does not verify leaves `fragment` null, increments the counter, and the item is
kept — one bad quote must not cost the other items in the same answer. So `fragment IS NULL`
means exactly one thing: the model claimed a quote the post does not contain. It is a
queryable fabrication flag, which it could not be while an omitted field and a rejected
quote looked identical.

Asking for character offsets instead would be cheaper, but models are unreliable at exact
indices. Accepting the quote unchecked would be worse than having no fragment at all: the
whole point of the field is to make a hallucinated sentence visible, and a hallucinated
sentence with a hallucinated source quote hides better than one without.

What the guard does **not** catch: a wrong sentence paired with a real quote. The quote
passes, the claim is still false. It catches fabricated evidence, not a false claim.

---

## The prompt

Two parts, split so the provider can cache the first. **Every instruction is in English;
only the post is in its own language** (ADR-073).

**`system`** — the rules, the live facet vocabulary and the response schema, in English.
Byte-identical for every post in a run. The vocabulary is read **from the database**, not from `configs/facets.yaml`.
That is what lets a value an admin promotes take effect without a code change, which is the
whole point of ADR-020.

Since ADR-127 the prompt holds ten rules and two axes. Rule 10 asks for **keywords**, the
subjects of an item, and the axes `domain` and `industry` have left the prompt. Keywords are
designed in `keywords-and-groups.md`; this file says only where they touch the stage.

**`user`** — the post: its text, its publish date, and its outbound links. The three
section headers are English (`Published:`, `Links:`, `Post text:`); the text is passed
exactly as stored, and the links are stored links minus the channel's own promotion
(ADR-078, "Channel identity" below).

### What the system part carries

Measured with the Qwen3 tokenizer on 2026-10-02, against the 1,344 tokens the Russian
prompt sent (billed: ~1,330):

| Part | Russian prompt | English prompt |
|---|---|---|
| Rules | 476 | ~321 |
| Vocabulary | 434, slug plus `label_ru` | ~276, slug plus `label_en` |
| JSON schema | 417 | 417, kept (ADR-074) |
| Total | 1,344 | ~1,020 |

The table is the prompt of 2026-10-02. Since ADR-127 the rules hold rule 10, the vocabulary
holds two axes and not four, and the schema lost two properties and gained one. The parts
were not counted again; the `canon_v6` run records the input tokens that are billed.

**The schema is repeated in the text, and it has to be** (ADR-074). It also travels as
`response_format` with `strict: true`, and ADR-073 dropped the text copy on that ground.
The fixture run showed what the constraint does not enforce: without the text, the model
returned `"domain": []` on 11 of 15 items — a valid answer, since the schema had no
`minItems` — and every one became the fallback `other`. With the text back, none did. That
axis has left the prompt, and the text copy stays: the schema still sets no `minItems`, on
`keywords` least of all. The system part therefore ends with:

```
Response schema:
{"additionalProperties":false,"properties":{"items":…
```

Compact, one line, `canonical_json(NEWS_SCHEMA)`.

**The vocabulary is slug plus English label**, one line per value. The block shows the two
axes `event_type` and `geo`, in that order, and nothing else (ADR-127):

```
event_type: required, exactly one value:
- incident: Incident, leak, outage
- market: Market and financial results
```

Axis headers are built from the axis key and its flags, so they need no label of their own.
The labels are definitions the model reasons with, not keywords it matches: of the 183
`incident` items in the first corpus run, 157 contain none of the label's words. That is why
a slug alone is not enough — `incident`, `market`, `global` and `benchmark` each carry more
than their slug says. `facet_values.label_en` is nullable;
a value without one is shown as its slug alone rather than failing the run. `label_ru` stays
for everything a person sees — the admin panel and the digest never read the prompt.

**The rules**, in English, keep their eight-rule shape and content, with three changes:

- rule 3: `canonical_sentence` is written **in the language of the post**. Today every
  channel is Russian, so the output does not change; the rule stops tying the sentence to
  the instruction language. That expectation was wrong for about 1.6% of items, and the
  rule now names Russian — see "The language check" (ADR-111)
- rule 4: the fragment is **one contiguous span** of the post, never parts joined with
  `...` or `…`. The ADR-071 fixture run lost one of its two mismatches to exactly that
- rule 6: `label_ru` and `justification_ru` in a proposal stay **in Russian**, because an
  admin reads them. The English label of a promoted value is written at promotion (phase 8)

Rule 2, the empty-array licence, is unchanged on purpose. A sample of 40 of the 468 empty
posts held memes, jokes, ads and channel promotion, with at most three arguable news posts;
the low yield is the corpus, not the rule.

Two rules joined the eight later. Rule 9 is in "Channel identity" below (ADR-078). **Rule 10
asks for keywords** (ADR-126): Russian words in Cyrillic letters, in dictionary form, one to
three words each, the wide area first, "usually five or more", a subject and never what
happened, and never a name. Its wording was fixed by trial and is in the code word for word;
the text and the trials are in `keywords-and-groups.md`, "Rule 10". The rule names Russian
in English words, so the system part still holds no Cyrillic letter.

Rules 5 and 6 did not change. They now cover `event_type` and `geo` only, because those are
the only axes the vocabulary block and the schema show.

The publish date is there so "вчера" and "на следующей неделе" resolve to something. The
links are there because a product name often appears only in a URL. The channel name is
deliberately **not** there: it invites the model to write channel branding into a sentence
that is supposed to be neutral.

### Channel identity (ADR-078)

Leaving the channel name out of the prompt was not enough: it came back through two doors.
Measured on the frozen corpus (1,836 posts with text): 671 posts link to their own channel,
1,005 carry some promotion link (own channel, invite, boost), and 501 have nothing else in
`Links:`. The text leaks too — 1,026 posts end in a signature line the channel repeats
(`@concertzaal`, `👍 Бэкдор`, `⚡Провод`).

The model rarely uses it. Of the 1,482 sentences of the first corpus run, 24 name their own
channel; 20 are `yandex` and `kod_ru` reporting on themselves, 2 are `cyberpolice_rus`
warnings, and 2 are plainly wrong («канал @exploitex опубликовал…», «канал «Бэкдор»
опубликовал…»). Both wrong ones come from the signature in the text, not from a link.

So the fix is small and has two parts.

**The link filter, in the prompt only.** `build_user_prompt` drops, before it writes the
`Links:` block:

- any `t.me` or `telegram.me` link to the post's own channel — the root or a post, with or
  without the `/s/` prefix, under the canonical username or any alias, case-insensitive;
- every invite link (`t.me/+…`, `t.me/joinchat/…`), whoever it belongs to: it carries no
  readable name, so it never tells the model a product;
- every boost link (`t.me/boost/…`).

Links to other Telegram channels stay — they can be the source of the news. If nothing is
left, the `Links:` block is omitted, as it is for a post that has no links. `posts.links`
is not touched: the hard dedup signals of ADR-015 read the stored list.

**Rule 9, in the system part.** A subscribe footer or a channel signature is not part of
the news, and the publishing channel is not the actor merely because it published the
post. When a post speaks in the first person about its own organisation, that organisation
is named — «Яндекс запустил…» and «Киберполиция России предупредила…» stay correct.

**What this does not do.** The signature stays in the text the model reads; the rule asks
the model to ignore it. Cutting it in code was measured and declined: a "line repeated in
10% of the channel's posts" rule cuts 1,026 posts cleanly, but it depends on the channel's
other posts, so an old post's prompt — and its cache key — can change as the channel
grows, and replay stops being free. A hand-kept signature list avoids that and has to be
maintained for every channel. Either is still open if rule 9 turns out not to hold.

**Measured, `canon_v3`, 2026-10-03.** No prompt of the 1,836 holds an own-channel, invite or
boost link, and 805 have no `Links:` block. 1,575 items against 1,566 in `canon_v2`, 93.2%
of quotes verified against 92.7%. 17 sentences name their own channel against 19: `yandex`
14, `cyberpolice_rus` 2, `kod_ru` 1, and none presents `exploitex` or `whackdoor` as the
actor. That last point is a weak signal, as the ADR warned: both wrong sentences were
already gone in `canon_v2`. Posts with an empty answer rose from 403 to 421 and
`domain=other` from 35.2% to 37.0%. The filter needs `channel_aliases` rows, and
`corpus load` into a scratch schema writes none until ADR-093; `canon_v3` got them from `seed_channels`
run by hand. Full numbers are in `CHANGELOG.md`.

**Measured, six runs, 2026-10-07.** 48 posts with items in `canon_v2` have none in
`canon_v3`, and 30 do the reverse. That is the usual size of a prompt change, not an effect
of rule 9 (ADR-145). Posts with text that lost and gained items, run to run:

| From → to | Lost | Gained | Prompt changed |
|---|---|---|---|
| `canon_v1` → `canon_v2` | 28 | 92 | yes |
| `canon_v2` → `canon_v3` | 48 | 30 | yes |
| `canon_v3` → `canon_v4` | 0 | 1 | no |
| `canon_v4` → `canon_v5` | 33 | 29 | yes |
| `canon_v5` → `canon_v6` | 34 | 45 | yes |

A changed prompt has a new cache key, so the model decides every post again; an unchanged
prompt replays the stored answer. Of the 1,836 posts with text, 1,288 give items in all six
runs, 337 in none, and 211 in some. Of the 211, 118 are posts of `whackdoor` (52), `provod`
(41) and `exploitex` (25). 28 of the 211 were read: most are jokes, curiosities and
promotion, and about a quarter touch AI or tech. 32 posts have no item in `canon_v6` and had
items in three or more earlier runs; `neuroset_vidit/14001` is one of them. Of the 48, 25
have no item in `canon_v6`, and 19 have none in any run after `canon_v2`; `whackdoor/31577`
has an item again in `canon_v6`. What moved a single post — the rule, the links or chance —
was not measured.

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
      "event_type": {"slug": "release", "confidence": 0.9},
      "geo": {"slug": "ru", "confidence": 0.95},
      "entities": [
        {"name": "Сбер", "kind": "company", "role": "subject"},
        {"name": "ГигаАгент", "kind": "product", "role": "subject"}
      ],
      "keywords": ["технологии", "искусственный интеллект", "автономные агенты"],
      "proposed_tags": []
    }
  ]
}
```

Each of the two axes holds one object, a slug with its confidence. `news_facets.confidence`
is per `(news, facet_value)` pair (ADR-019). For subjects the confidence is gone with the
axes: the share of an item's keywords in a group takes its place (ADR-125).

`items` may be empty. A post with no text gets no call at all.

`fragment` is in `required` and may not be null (ADR-071). No `maxLength` is declared: a
verbatim quote that runs past 200 characters is a valid answer, not a failed call, and
enforcing the limit in the schema would turn one long quote into a lost post.

`entities` and `keywords` are in `required` too (ADR-127). An item with no name writes
`"entities": []`. They are required together: with `keywords` required and `entities`
optional, 0 of 425 trial items carried a name. `keywords` is an array of strings with no
`maxItems`, no `minItems` and no `minLength`, for the reason `fragment` has no `maxLength`:
one keyword too many would lose the whole post. The limits live in code; see
`keywords-and-groups.md`, "What code does with the keywords of one item".

The schema has no `domain` and no `industry`, and `additionalProperties` is false, so an
answer that names one of them is rejected. A proposal may name `event_type` or `geo` only.

---

## Facets: the gate and the fallbacks

The model chooses from the live vocabulary. Then code checks the answer, in this order:

1. Normalize the slug through `tag_aliases` (ADR-020). `запуск` becomes `release` before
   anything else looks at it.
2. Look the slug up in active `facet_values` for that axis.
3. If it is not there, apply the axis fallback and record a proposal.

| Axis | Required | Fallback when the value is unknown |
|---|---|---|
| `event_type` | yes, one | `other`, keeping the model's confidence |
| `geo` | yes, one | `global`, keeping the model's confidence |

An axis the model left empty gets the same fallback, at confidence 1.0. Both axes hold one
value, so nothing is trimmed any more.

### `domain` and `industry` are gone

Until ADR-127 there were four axes. `domain` was required, took up to three values and had
an `other` value for an item that fitted none of the twelve tech areas (ADR-064).
`industry` was optional, and an unknown value there was dropped. Measured on `canon_v5`,
36.9% of items carried `other` in `domain`, and on 370 items the model wrote an `industry`
value into `domain`. So subjects are now free keywords with computed groups above them
(ADR-125), and the whole design is in `keywords-and-groups.md`.

What is built now:

- The prompt, the schema and the gate know two axes. `AXIS_KEYS` is `event_type` and `geo`.
- `configs/facets.yaml` holds those two axes and no `domain` alias.
- Migration `0008` deleted the rows of the two old axes, after the owner accepted the
  groups (ADR-131): the two `facets` rows, and by cascade their `facet_values`,
  `tag_aliases`, `news_facets` rows and proposals. `ck_facets_key` allows `event_type` and
  `geo` only, so a database cannot hold an old axis.
- A scratch schema is not migrated. One made before `0008` keeps its old rows, and
  `load_vocabulary` reads only the axes of `AXIS_KEYS`, so they reach no prompt and no new
  item. A command refuses a scratch schema that lacks a table or a column of the models
  (ADR-148).
- The downgrade creates the two axes again, empty. The old code then fills them from the
  cached answers; `keywords-and-groups.md`, "Step 3", has the price of going back.

No post is dropped for lack of a subject, as before. An item with no fitting keyword is
kept with no keyword, and the run counts it.

---

## Entities

The model returns a name, a kind (`company`, `product`, `person`, `other`) and a role
(`subject` or `mentioned`).

Code normalizes the name deterministically: NFKC, casefold, collapse whitespace, strip
trailing punctuation. `entities` is deduplicated on `(kind, name_normalized)`.

**The display `name` is the spelling that sorts first, not the first one seen (ADR-076).**
When two spellings of one entity meet, the row keeps the smaller string in code-point
order: `OpenAI` wins over `Openai` whichever post is written first. Inside one post that is
`min()` over the spellings; against a stored row it is
`LEAST(entities.name, excluded.name)` with `COLLATE "C"` on both sides, so the answer does
not depend on the database's locale. The upsert sets `name` and nothing else — `aliases`
and `created_at` stay as they are. The rule is arbitrary on purpose. "First seen" depended
on the order posts are written in, and since `canon run` writes in finish order that would
put a different display name into the export from one cold run to the next.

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

**The kept label and justification are the ones that sort first, not the first ones seen
(ADR-077).** Many posts propose the same slug, each with its own `label_ru` and
`justification_ru`, and the row holds one of each. The upsert keeps the smaller string in
code-point order, the rule entity names follow: `LEAST(tag_candidates.proposed_label_ru,
excluded.proposed_label_ru)` with `COLLATE "C"` on both sides, and the same for
`justification_ru`. Three things follow from that expression:

- The two fields are picked **separately**, so the label and the justification of one row
  can come from two different posts. Both describe the same slug, and the admin decides
  from the evidence items, so a pair that is not from one proposal costs little.
- `LEAST` skips nulls. A proposal with no text never erases text, and a row with no label
  takes the first one offered.
- The text of a **decided** candidate — `accepted`, `merged` or `rejected` — is frozen. The
  upsert applies `LEAST` only while `status` is `pending`. What the admin read when they
  decided is history, like the row itself.

Inside one post nothing changes: the first non-empty label and justification among its
items win, which is fixed by the answer and so by the cache.

The rule is arbitrary on purpose, as it is for entities. "First seen" depended on the order
posts are written in, and `canon run` writes in finish order. The text is not in the
export, so no byte comparison saw the difference; the phase 8 admin queue would have.

The guarantee is for runs from an empty schema. A stored text only ever moves to a smaller
string, so a row that outlives a prompt change can keep a wording no current post proposes.
That was true of "first seen" too, and the row is deleted when its last item goes.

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

Each value carries `label_en` beside `label_ru` (ADR-073). The file owns both, so a re-seed
overwrites both; a value an admin added without an English label keeps `label_en` null and
is shown to the model as its slug alone.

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
without calling anything. The input side is counted from the real prompts. The output side
is a flat 270 tokens per post: the mean `output_tokens` of the 1,824 non-replayed,
successful canonicalizer calls in `canon_v6.llm_calls` is 269.9, rounded to the nearest 10
(ADR-079, measured 2026-10-06, on the prompt with keywords). `canon_v3` gave 267.7 on
2026-10-03, so the number did not move.

**It runs concurrent, default 8 in flight.** Sequentially, 1,836 calls at roughly three
seconds each is about 90 minutes, and every prompt change pays that again — which would
quietly kill the fast iteration loop this whole phase exists to create. At 8 in flight it
is about 12 minutes. Determinism is unaffected: the cache is content-addressed per post,
and export order comes from a sort, never from completion order.

#### The window slides: a finished call is replaced at once (ADR-076)

The first implementation sent calls in groups of `concurrency` and waited for the whole
group before starting the next one. A group is paced by its slowest call, so "8 in flight"
was true only at the start of each group. Replaying the 1,836 stored latencies of the
`canon_v2` run (mean 3.0 s, p90 4.2 s, p99 19.7 s, maximum 31.4 s):

| Pacing | Corpus run |
|---|---|
| Groups of 8, as built | 23.8 min (the real run took 25.2) |
| Sliding window of 8 | 11.4 min |
| The floor, sum of latencies / 8 | 11.4 min |

These are replays of stored latencies, not runs, and they assume two things a real run may
not grant. The replay ignores the time step 3 spends writing, during which a finished slot
is not refilled. And it assumes latency does not depend on load: the window sends about 160
calls a minute where the groups sent about 77. A rate-limited call is retried and, after
its third attempt, skipped like any failed call — so a provider that pushes back shows up
as **more failed calls, not as a slower run**. The first cold corpus run after this ships
records its duration here and compares its failed-call count with the 14 of `canon_v2`.

Recorded 2026-10-03, `canon_v3`: pass 1 took 13.0 minutes (778 s) for 1,806 calls, with 13
failed calls, all the 4,000-token cap. No call failed on a rate limit.

**The loop.** `Canonicalize.run` holds a set of at most `concurrency` open calls, each one a
task paired with its post.

1. Fill the set: take the next post, build its prompt, start `provider.complete`. A prompt
   is built when its call starts, not for the whole corpus up front.
2. Wait until at least one call finishes (`asyncio.wait`, `FIRST_COMPLETED`).
3. Absorb every finished call, one post at a time: log to `llm_calls`, charge, write `news`,
   commit. The charge comes before the failure checks, so a failed call and a rejected answer
   are charged too (ADR-087). When several calls finish in the same instant, they are
   absorbed in the order they were started.
4. Go to 1 until no post is left and the set is empty.

There is one database session, and only step 3 touches it, so writes never overlap. Step 1
reads a post between commits and that is safe: the session factory sets
`expire_on_commit=False`, so a commit does not expire what was loaded. At most
`concurrency` answers exist in memory at any moment, in flight or waiting to be written.

**What changes.** Posts are written, and `llm_calls` rows are inserted, in the order their
calls finish, not in list order. One thing did read that order — an entity's display name
was the first spelling seen — and it now follows a rule that ignores order; see "Entities".
With that, the export does not depend on finish order: it sorts its own output, and the
cache is keyed per post. A run that fails is no longer replayed in the same order, and does
not need to be — the cache gives every post the same answer again.

Still first-seen, and not in the export: a tag candidate keeps the first non-null
`proposed_label_ru` and `justification_ru` it was given. Which proposer that is now depends
on finish order. This design leaves it alone.

**What does not change.** The default stays 8. Cost, answers, the per-post transaction, the
handling of a failed call and the report are the same. `canon probe` keeps its groups: it
needs "a post is complete in the file or absent", and it is out of scope.

**The dollar ceiling.** Every absorbed call is charged: a successful one, a failed one and
one whose answer is rejected (ADR-087). A cache hit costs zero. When a charge crosses the
ceiling, the post of that call is still finished, and the loop starts no new call.
Every other answer is discarded — not logged, not written, not charged — whether its call
is still open or finished in the same instant and has not been absorbed yet. That is what
happens today to the rest of a group, which has already finished when the ceiling is hit.
The overshoot is at most `concurrency - 1` calls, as today.

The open calls are awaited, not cancelled, so the cache keeps each paid answer and the next
run gets it free. The wait is normally one call, about 3 s. Its worst case is long:
`total_timeout_s` (120 s, ADR-070) bounds one attempt, a call has three, so about six
minutes with backoff. The saving is small — seven answers are about $0.0005 at today's
price — and this is a choice for not paying twice over a fast exit. So that the run does
not look frozen, it logs one line when the wait starts, with the number of open calls.

**When the loop itself breaks.** `provider.complete` never raises for a model or transport
failure, so an exception here is a bug, a cache write error or an interrupt; the first two
killed a run under groups too. The open calls are cancelled in a `finally` and then awaited
with their exceptions swallowed, so nothing is torn down under a task that is still
unwinding. The original exception goes up. Every post absorbed before that is already
committed.

**Removed.** `_chunks`, `_complete` and the import of `gather_completions` leave
`canon.py`. `gather_completions` itself stays in `llm/base.py`; the providers and the probe
use it.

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

### `canon probe`

Finds the posts that failed a gate, asks three other configurations about them, writes
`eval/probes/<snapshot>_<date>.jsonl`, and touches no table. See "The probe" below for the
gates, the arms and the file (ADR-072).

```
meshbowl canon probe [--schema NAME] [--limit N] [--max-usd N] [--out PATH]
```

The database does not store which snapshot a schema was loaded from, so the default file
name takes `<snapshot>` from the first and last day of the stored posts. For a frozen
corpus that is the snapshot id. The date is the UTC day of the run. The probe charges
every call to the dollar ceiling, failed ones included, and logs nothing to `llm_calls`.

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

A `--refresh` run can leave old items behind (ADR-120). When the first call of a post
fails, or its answer is rejected, the post keeps the items of the earlier run. The run
counts such posts and logs `canon_old_items_kept` at warning with the post id. When the
count is above 0, the pass output gets one more line after the `second try` line:

```
3 posts keep items of an earlier run
```

A plain run has no post with `news` rows in scope, so its count is always 0. A failed
second call is not counted: that post is written with its first answer.

---

## Errors and edge cases

| Situation | Behaviour |
|---|---|
| Post has no text | No call, no items. 3 posts in the frozen corpus |
| Post is an ad (`erid`) | Canonicalized like any other. ADR-014 penalizes in ranking, it does not drop |
| Model returns an empty array | Accepted. Some posts really are not news |
| Model names a dead facet value | Axis fallback, plus a `tag_candidates` row |
| Model names `domain` or `industry` | The schema rejects the answer, and the post is skipped like any rejected answer (ADR-127) |
| Model returns no keyword for an item | The item is kept and counted. See `keywords-and-groups.md`, "Errors and edge cases", for every keyword case |
| A keyword is empty, over 64 characters, a repeat, a name of the same item, or past the first 15 | Dropped, each rule with its own counter (ADR-128) |
| All keywords of an item are Latin and the post is Russian | The post gets a second try. If that answer does not win, the keywords stay as written and the run counts the item |
| Fragment is not in the post text | `fragment` stays null, the run counts it. The post gets a second try first, see "The second try" |
| Sentence has no Cyrillic letter and the post is Russian | The post gets a second try. If that answer does not win, the sentence stays as written and the run counts it, see "The language check" |
| Entity name is empty after normalizing | Entity dropped, the run counts it |
| Call fails after its retries | Post skipped with an `llm_calls` error row; the run continues and names the count |
| Dollar ceiling reached | Run stops cleanly, non-zero exit, the report says how far it got |
| Vocabulary is not seeded | Refuse to start, naming `facets seed`. A run against an empty vocabulary would propose all 16 values |

---

## Testing

No test calls a real model. The fake provider from `llm-layer.md` serves fixture
responses.

| What | How |
|---|---|
| Post to items | Fake provider returns a two-item answer; assert two `news` rows with the right facets and entities |
| The vocabulary gate | An answer naming the event type `rumour` becomes `event_type=other`, with the model's confidence, plus one `tag_candidates` row |
| Aliases run first | An answer naming `запуск` becomes `release` and proposes nothing |
| Axis fallbacks | One test per axis: unknown `geo` becomes `global`, unknown `event_type` becomes `other`. An axis left empty falls back at confidence 1.0 |
| The old axes are gone | The database refuses a `facets` row with the key `domain` or `industry`. Migration `0008`, on a database filled at `0007`: no row of the two axes is left in any table, the rows of `event_type` and the item stay, and the downgrade brings the two axes back, empty |
| Counts do not drift | Run twice; assert `item_count` and `channel_count` are unchanged |
| A stale candidate is cleaned | Change the fake answer so a proposal disappears; assert the pending row goes |
| A decided candidate survives | Mark one `rejected`, re-run, assert it is still there |
| Fragment verification | An answer quoting text that is not in the post leaves `fragment` null |
| Per-post replace | Re-run one channel; assert the other channel's news rows kept their ids |
| Replay is free and identical | Run, export, `--refresh`, export; assert zero provider calls and identical bytes |
| Export determinism | Export twice, compare bytes; and assert sort order across channel, msg id and idx |
| Seeding is idempotent | `facets seed` twice; assert row counts are unchanged and an admin-added value survives |
| Refuses without a vocabulary | Empty `facet_values`; assert a non-zero exit naming the seed command |
| Instructions are English | The system part contains no Cyrillic at all; the user part's headers are English and the post text is passed unchanged |
| The schema is in the text | The system part ends with `Response schema:` and the compact schema JSON; the request still carries `NEWS_SCHEMA` (ADR-074) |
| English labels | A value renders as `slug: label_en`; one with a null `label_en` renders as its slug alone |
| A slow call blocks nothing | `concurrency=2`, 6 posts. The fake provider holds the first call open and releases it only when the sixth call starts. The run finishes and all 6 posts are written. Under groups the sixth call never starts, so the run is wrapped in a short timeout and a hang fails the test (ADR-076) |
| The window is bounded | The fake provider holds every call until released and counts the open ones; the count never exceeds `concurrency` |
| Finish order does not reach the export | Two empty schemas, the fake provider used without the cache decorator, the same posts released in opposite orders; the two exports are byte-identical. The fixture has two posts that spell one entity differently |
| The display name ignores order | Two posts spell one entity `OpenAI` and `Openai`; written in either order the row's `name` is `OpenAI`. One post carrying both spellings gives the same |
| An entity update touches only the name | A row with `aliases` set meets a smaller spelling; `name` changes, `aliases` and `created_at` do not |
| A candidate's text ignores order | Two posts propose one slug with labels `Суд` and `Иск` and two different justifications; written in either order the row keeps `Иск` and the justification that sorts first (ADR-077) |
| The two fields are picked separately | Post A has the smaller label and the larger justification, post B the reverse; the row keeps A's label and B's justification |
| An empty text never wins | One post proposes a slug with no label, another with one; in either order the row keeps the label |
| A decided candidate keeps its text | A `rejected` row meets a smaller label; `proposed_label_ru` and `justification_ru` do not change, `last_seen_at` does |
| The ceiling stops new calls | After the charge that crosses the ceiling no new call starts: calls started are at most calls absorbed plus `concurrency - 1`, where a failed call counts as absorbed. The calls open at that moment run to completion — the fake records each one finishing, none cancelled — and write no `news` and no `llm_calls` row |
| A failed call does not stop the window | One call fails among 6; the other 5 are written and the report counts one failure |
| A mismatch starts one second call | The first answer quotes text no post has; exactly one call of stage `canonicalizer_retry` follows, with the same prompt, and its fully verified answer is the one in `news`. Both calls have an `llm_calls` row and both are charged (ADR-094) |
| A second answer that does not win | Empty, with a mismatch, rejected, or a failed call: the first answer stays in `news` with its null fragment, the second call is still logged and charged, and no third call starts |
| Only a mismatch starts a second call | A verified first answer, an empty one, a rejected one and a failed first call start none |
| Second calls stay in the window | Every post gets a second call; the open calls never exceed `concurrency` |
| The ceiling and the second try | A first call that crosses the ceiling starts no second call and its answer is written. A second call open at the ceiling runs to its end and is dropped unlogged and uncharged; its post gets the first answer |
| A replay with second calls is free | Run, export, `--refresh`, export; zero provider calls and identical bytes, with both calls of every post served by the cache |
| Rule 3 names Russian | The system part holds "Never translate: a Russian post gets a Russian sentence." and still contains no Cyrillic at all (ADR-111) |
| A translated sentence starts one second call | A Russian post, a first answer whose sentence has no Cyrillic letter and whose quote verifies; exactly one call of stage `canonicalizer_retry` follows, and its clean Russian answer is the one in `news` (ADR-110) |
| A second answer in English does not win | Both answers hold a sentence with no Cyrillic letter; the first answer is in `news` with its sentence as written, and the report counts one sentence still not Russian |
| A post with no Russian starts none | A post whose text has no Cyrillic letter and an English sentence: no second call, and the report counts nothing |
| A Russian post full of Latin is checked | A post with more Latin than Cyrillic letters and an English sentence starts one second call |
| One failed sentence among several | A first answer of three items, one sentence with no Cyrillic letter: one second call, and the report counts that post once among the language ones |
| The winner may have another item count | The first answer has one item, the clean second answer has two; both are in `news` and none of the first answer's rows is left |
| Two reasons, one call | A first answer with a bad quote and a translated sentence starts exactly one second call; the report counts one post tried again, and one for language |
| The pass line | `second try: N posts (M for language, J for keywords), K accepted; L sentence(s) still not Russian, I item(s) left with Latin keywords only`, with the numbers of the run |
| A bad quote, then a translated answer | The first answer has a bad quote, the second verifies and holds a sentence with no Cyrillic letter; the first answer stays |
| Rule 10 | The system part holds rule 10 word for word after rule 9, holds no Cyrillic letter and names no old axis |
| The schema and the keywords | `entities` and `keywords` are required; neither has a limit, so 40 keywords and an empty one pass; an answer or a proposal that names `domain` or `industry` is rejected |
| Keywords of one item | The normal form with `c++`, `c#` and `#ии`; each drop rule with its counter; a keyword equal to a name of kind `other` survives; the first 15 stay; an item with no keyword is kept and counted |
| Keywords in the tables | Each text is one `keywords` row; `news_keywords` keeps the place of each keyword; a re-run replaces the links and keeps the keyword rows; a stored vector survives a run |
| Keywords in the export | `keywords` on each item line in the stored order, `[]` for an item with none; replay is free and byte-identical |
| The keyword check | Latin-only keywords on a Russian post start exactly one second call; a post with no Russian starts none; a second answer with Latin-only keywords does not win; three reasons on one post still start one call |
| The keyword lines | `keywords: X per item, N item(s) with none; …` in place of `domain=other`, and `X keywords per item` at the end of the `schema total` line |

The keyword rows are the list under "Testing", "Step 1" of `keywords-and-groups.md`.

The window tests drive the fake provider with events and counters, never with `sleep`. The
one clock is the timeout around the first test, and it runs out only when the code is wrong.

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

### What the first corpus run actually measured

Qwen3.7 Flash with thinking off (ADR-069), bounded per ADR-070:

| | measured |
|---|---|
| Posts calling the model | 1,836 of 1,839 |
| Static prefix | ~1,330 tokens; billed input is 1,440 per call including the post |
| News items out | 1,482, so 0.81 per post — half the estimate |
| Posts producing exactly one item | 1,325 of 1,368, so splitting never happened |
| Posts with text and an empty array | 468, 25.5% |
| `domain=other` | 41.2% of items |
| Output tokens | 220 mean, 732 at p99, 2,698 max |
| Cost | $0.1276 |
| Duration at 8 in flight | 30 minutes |

So the estimate was wrong in the opposite direction from the worry. Items per post never
approached 2.5; the open question is the 468 empty posts, and nothing yet distinguishes
"correctly empty" from "wrongly empty". `## Discovered` holds that.

A third number joins the two above once ADR-071 lands: the **verified fragment share**. It
is the only mechanical signal in this stage that says whether the model is fabricating,
which is what makes a model or thinking comparison decidable without hand labels.

---

## The probe

`canon probe` asks three other configurations about the posts this stage handled badly, and
records what they said. It writes nothing to `news`: Qwen3.7 Flash stays the canonical
answer, and the probe exists to produce evidence, not to pick a model (ADR-072).

**Two gates define "badly", and both are queries against a canonicalized schema.**

| Gate | Query | Meaning |
|---|---|---|
| 1 | `news.fragment IS NULL` | The model asserted a quote the post does not contain |
| 2 | post text ≥ 600 characters, no `news` rows | The model saw no news in a long post |

Gate 1 only means that once ADR-071 has landed, because before it a null fragment meant the
field was never filled. Gate 2's threshold is measured, not chosen: the median producing post
is 371 characters, the median empty post is 209, and 51 posts in the frozen corpus run past
600 and still yield nothing.

**Three arms, one pass, the same posts.** `qwen/qwen3.8-flash` and
`deepseek/deepseek-v4.1-flash` with reasoning off answer whether a stronger model does
better. `qwen/qwen3.7-flash` with reasoning **on** answers whether reasoning is worth testing
— directly, rather than by inferring it from whether the stronger models failed the same
posts. About $0.10 for all three at ~150 gate posts.

DeepSeek needs the ADR-033 provider pass that Qwen does not: 34 endpoints from $0.0198 to
$0.60 on input, three of them without structured outputs. The reasoning arm carries looser
bounds than ADR-070 set for this stage — 8,000 tokens and 240s against 4,000 and 120s —
because a reasoning answer runs about 5.1x longer.

**The output file is the deliverable.** `eval/probes/<snapshot>_<date>.jsonl` carries, per
post and arm: the gate that fired, the model, the provider, the reasoning flag, the raw
response, the parsed items with facets, entities and keywords, whether each fragment
verified, usage, cost and latency — plus this stage's own baseline answer for the same post.
An item's `keywords` keep the order the model wrote them in, in the arm's answer and in the
baseline, and an item with none carries `[]` (ADR-142). The file of 2026-10-04 was written
before that and has no such key. A later session
should need that one file and nothing else. It is committed, unlike `eval/exports/`: 150 posts
times three arms does not grow with the channel count, and it is the evidence behind a model
decision.

---

## The second try (ADR-094)

Qwen3.7 Flash answers every post. When its answer holds an item whose quote the post does
not contain, the same prompt goes once to `deepseek/deepseek-v4.1-flash`, and the better
answer is stored. It fixes what the probe measured: 113 posts of `canon_v2` had such a
quote, and this model returned a fully verified answer for 111 of them.

**The trigger.** The first call succeeded, its answer parsed, and `parse_items` counted at
least one fragment mismatch. Nothing else starts a second call: not an empty answer, not a
failed call, not a rejected answer, not a long post with no items.

**The second call.** `build_prompt` output unchanged, with the stage set to
`canonicalizer_retry`: `deepseek/deepseek-v4.1-flash`, `provider_order: [DeepInfra]`, no
fallbacks, structured outputs, temperature 0, reasoning off, 4,000 tokens, 120 s — the
settings of the `probe_deepseek41` arm. One second call per post, never a third.

**The rule.** The second answer replaces the first only when its call succeeded, it parsed,
it has at least one item and no item has a fragment mismatch. In every other case the first
answer is written exactly as today, null fragment included. The post is written once, with
the answer that won; the report's items, keyword numbers and counters come from that answer.

**In the window.** A second call takes a slot of the sliding window like any call, so
`--concurrency` still bounds the requests in flight. The post is not written until its
second call is absorbed. The first answer is held in memory meanwhile.

**Logging and money.** Both calls get an `llm_calls` row with `ref_table='posts'` and the
post's id; the stage column tells them apart. Both are charged (ADR-087) and both are
cached, so a replay is still free and byte-identical. `--dry-run` prices first calls only.

**The ceiling.** When the charge of a first call crosses the ceiling, no second call is
started and the first answer is written. A post whose second call is still open when the
ceiling is hit gets its first answer written too; the second answer is dropped unlogged and
uncharged, like every other call discarded at the ceiling (ADR-076).

**The report.** Two new numbers: posts tried again, and second answers accepted. The pass
line of `canon run` prints them. No column records which model wrote an item: a post with an
`ok` row of stage `canonicalizer_retry` and no null `fragment` is one the second answer won.
Since ADR-110 that needs a third condition; see "The language check".

**Failed second calls (ADR-124).** The report counts the second calls that failed. A second
answer that was rejected or lost is not counted. When the count is above 0, the pass output
gets one more line directly after the `second try` line: `17 second calls failed`, or
`1 second call failed`. The post is still written with its first answer, and only
`--refresh` tries it again.

**Expected.** About 6% of posts get a second call, at about $0.00031 each: about $0.035 on
a corpus run of $0.13. The verified share should move from 93.2% to about 99%.

**Not built.** A second try for long empty posts: DeepSeek's items there were mostly brand
promotion. DeepSeek for every post: 4 to 5 times the price. A cheaper endpoint: measured
after this ships, chosen by the owner (ADR-096).

The trigger and the rule above each gain one condition in "The language check" (ADR-110).

---

## The language check (ADR-110 to ADR-112)

A Russian post gets a Russian sentence. The English instructions of ADR-073 broke that for
a small share of posts. Two things now hold it: the prompt says so, and code checks it.

### What was measured, 2026-10-05

25 of the 1,593 sentences of `canon_v4` hold no Cyrillic letter, and every one of their
posts is Russian: the model translated them. All 25 are first answers; none came from the
second try. The cause is the instruction language:

| Schema | Prompt | Sentences with no Cyrillic letter |
|---|---|---|
| `canon_v1` | Russian | 0 of 1,482 |
| `canon_v2` | English, first run | 20 of 1,566 |
| `canon_v4` | English | 25 of 1,593 |
| `public`, live `kod_ru` | English | 3 of 164 |

It matters because phase 5 clusters by cosine similarity. On the `canon_v4` vectors, pairs
of items from different channels:

| Pair | Count | Median cosine |
|---|---|---|
| Both Russian | 1,096,750 | 0.217 |
| One English, one Russian | 35,246 | 0.222 |
| Both English | 267 | 0.346 |

And inside one event:

| Event | Russian with Russian | English with Russian | English with English |
|---|---|---|---|
| Claude Opus 5.5 release | 0.92 to 0.95 | 0.88 | one English item |
| AliceAI model release | 0.97 | 0.84 | the same sentence twice |
| NYT list of 100 series | 0.84 | 0.69 to 0.74 | 0.995 |
| Discord outage | 0.75 to 0.79 | 0.71 to 0.73 | one English item |
| Burger King collaboration | one Russian item | 0.74 to 0.76 | 0.94 to 0.97 |

So an English sentence loses 0.05 to 0.15 against its Russian twins, and two unrelated
English sentences gain about 0.13 on each other. Either one moves an item across a
clustering threshold for a reason that is not the news.

### Rule 3 names Russian (ADR-111)

```
3. canonical_sentence: one sentence in the language of the post. Never translate: a
   Russian post gets a Russian sentence. Facts only: who did what, what changed. …
```

Nothing else in the prompt changes. Two wordings and the second model were tried on the 25
posts, with the raw provider, no cache and no `llm_calls` row, for $0.0206:

| Arm | All sentences Russian | Some English | Empty answer |
|---|---|---|---|
| Second try, the prompt unchanged (`canonicalizer_retry`) | 24 | 0 | 1 |
| Rule A, the wording above, on Qwen3.7 Flash | 24 | 1 | 0 |
| Rule B: "in the same language as the post text, even though these instructions are in English. Do not translate it." | 14 | 10 | 1 |

Rule A kept the item count of all 25 posts. The second model changed it on 3: it split two
posts into more items and returned nothing for one. The post rule A left in English
(`concertzaal/18854`) and the post the second model emptied (`exploitex/36699`) are two
different posts, and each arm repaired the other's miss. Both rules were also run on 50
posts that were fine in `canon_v4`: none turned English, and under rule A 49 of 50 kept
their item count.

**What the trial does not show.** It is 75 posts of 1,836, and the 25 are the posts the
rule was chosen on. No arm asked Qwen again with the prompt unchanged, so the trial cannot
say how much of the 24 is the wording. The second model was asked with the old prompt; in
a real run its call carries rule A, like the first. So the trial predicts nothing for the
corpus: the cold run below is the measurement, and its stop rules are what can fail.

Rule B is the wording that names no language, which is what ADR-073 wanted. The model
ignores it on 10 posts of 25, so rule A is the one built. The price is that the prompt is
tied to Russian again: a channel in another language needs rule 3 and the check below
rewritten.

### The check (ADR-110)

A sentence **fails** when both hold:

- it has no Cyrillic letter (`[А-Яа-яЁё]`);
- its post text has at least one Cyrillic letter.

The second condition is true of all 1,836 posts with text in the frozen corpus. It is
there for a post with no Russian in it at all, where an English sentence is the right
answer. It is deliberately not "more Cyrillic than Latin letters": 9 Russian posts of the
corpus have at least as many Latin letters as Cyrillic ones — links, product names — and 7
of them produce items, 12 in all. That test would have left them unchecked, with nothing
counted.

The check sees a sentence that is English from end to end, not one that is half English.
Measured on `canon_v4`: 8 sentences hold Cyrillic and at least as many Latin letters, and
all 8 are correct Russian around product names («Игра SLAM TANK вышла в Steam.»). That was
under the old rule 3, so the cold run counts them again and they are read by eye.

The check runs where the fragment is verified, on the parsed answer, and has its own
counter beside the fragment mismatches. It changes nothing in the item: the sentence is
stored as the model wrote it.

**The second try gains one trigger.** It starts when the first answer holds at least one
fragment mismatch **or** at least one failed sentence. One second call per post whatever
the reason, never a third.

**The rule gains one condition.** The second answer replaces the first only when its call
succeeded, it parsed, it has at least one item, no item has a fragment mismatch **and no
sentence fails the check**. In every other case the first answer is written as it is, with
its English sentence.

**The report.** The count of posts tried again stays the total it is today. Two numbers
join it: how many of those posts had a failed sentence in their first answer, and how many
sentences still fail in what was written. A post with a bad quote and a failed sentence is
one post in the total and is also counted among the language ones. The pass line says it in
plain words:

```
second try: 107 posts (3 for language, 5 for keywords), 104 accepted; 1 sentence still not Russian, 1 item left with Latin keywords only
```

The two keyword numbers joined the line with ADR-128: the keyword check is the twin of this
one and starts the same second call. See `keywords-and-groups.md`, "The keyword check and
the second try".

**Which model wrote an item.** Still no column. A post is one the second answer won when it
has an `ok` row of stage `canonicalizer_retry`, no null `fragment` and no sentence that
fails the check. The rule is exact: a first answer that stayed still has the defect that
started its second call.

### The cold run (ADR-112)

Rule 3 is in the system part, so every cache key changes and the corpus is canonicalized
again from nothing. It runs now and not with some later prompt change: phase 5 adds about
120 hand labels, a label is keyed to `content_sha256` (ADR-038), and that hash holds the
sentence. Today a new sentence breaks no label.

1. `corpus load 2026-09-14_2026-09-27 --schema canon_v5`, `facets seed --schema canon_v5`,
   `canon run --schema canon_v5 --max-usd 0.50`, then a second pass for failed calls, as
   for `canon_v4`. A plain run does not reach a post whose second call failed, so an
   `error` row of stage `canonicalizer_retry` in `canon_v5.llm_calls` means one more pass
   with `--refresh`; the cache makes every other post free.
2. `embed run --schema canon_v5`, then the soundness measurement of ADR-104 again.

Recorded in `CHANGELOG.md` next to the `canon_v4` numbers: items (1,593), verified quotes
(99.9%), `domain=other` (37.5%), posts with an empty answer, posts tried again in total
and for language, second answers accepted, cost and calls per stage, sentences still not
Russian, sentences with Cyrillic and at least as many Latin letters (8), and the two
medians of the soundness measurement (0.83 and 0.22).

**Stop and report, do not tune,** when any of these is true of `canon_v5`:

- more than 12 posts were tried again for language. Rule A then removed less than half of
  the 25 of `canon_v4`, and the second try is hiding that;
- more than 5 sentences are still not Russian in what was written. Any count from 0 to 5
  passes and is recorded;
- the verified share of quotes is under 97%, the bound the `canon_v4` run had.

Items, empty answers and `domain=other` have no bound. The last prompt change moved empty
answers from 403 to 421, so a shift is expected and is recorded, not judged.

**Measured, 2026-10-05.** No stop rule fired. `canon_v5` holds 1,571 items (1,593 in
`canon_v4`). All 1,571 quotes verify, 100.0% (99.9%). `domain=other` is 36.9% (37.5%), and
425 posts with text gave an empty answer (421). 102 posts were tried again (107), none of
them for language, and all 102 second answers were accepted (106). No sentence is without
a Cyrillic letter (25), so 0 sentences are still not Russian. 11 sentences hold Cyrillic
and at least as many Latin letters (8); each was read, and all 11 are correct Russian
around product names. The first pass took 793 s and cost $0.1734. 8 first calls failed on
the 4,000-token cap, and the second pass repaired all 8 for $0.0007. No call of stage
`canonicalizer_retry` failed, so no `--refresh` pass ran. By `canon_v5.llm_calls`:
`canonicalizer` has 1,832 real calls for $0.1397 and `canonicalizer_retry` has 99 for
$0.0344, $0.1741 in all. All 1,571 items have a vector. The medians of the soundness
measurement are 0.83 for 175 linked pairs and 0.22 for all pairs, as in `canon_v4`. The
tables are in `CHANGELOG.md`.

### The live channel

Only when no stop rule fired. In `public`, 14 channels have posts and only `kod_ru` is
canonicalized (123 posts, 3 sentences with no Cyrillic letter on 2026-10-05), so the run
names its channel:

```
meshbowl canon run --channel kod_ru --refresh
meshbowl embed run
```

Done when the run reports no failed call and every item of `public` has a vector. A failed
call leaves that post's old rows, so the same command runs again; the cache makes every
other post free. The count of sentences with no Cyrillic letter in `public` afterwards goes
into `CHANGELOG.md`. Nothing reads the vectors of `public` yet, so the minutes between the
two commands harm nothing.

### What this does not do

- `news.lang` stays `ru` for every item. Nothing reads it yet, and the query that counts
  the sentences finds the rows.
- A sentence that is half English passes the check.
- A sentence that stays English after both calls is kept, counted and not marked.
- The win rule stays all or nothing, as in ADR-094. A Russian second answer with one bad
  quote loses to an English first answer with good quotes. With rule A in place that is
  expected for less than one post in a corpus run.
- `canon_v4` and the older schemas are not touched.

---

## Out of scope

No embeddings — `news.embedding` stays null until phase 4. No clustering, no ranking, no
digest. No entity resolution. No promotion of a tag candidate, no admin queue, no
backfill. No live crawling: this command reads posts that are already stored.
