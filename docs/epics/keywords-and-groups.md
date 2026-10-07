# Keywords and groups

Phase 3 rework. Where a news item gets its subjects.

**Status, 2026-10-06:** confirmed by the owner after a design review. Step 1 is built, and
the corpus run `canon_v6` passed its stop rules. Step 2, `keywords build`, is built. It gave
100 groups on `canon_v6`, and no stop rule fired. The owner read
`eval/groups/canon_v6_2026-10-06.md` and said yes on 2026-10-06, with three notes that
`TODO.md ## Discovered` holds. Step 3 is not built yet. The
decisions are ADR-125 to ADR-133 in `decision-log.md`. This file is the design.

**Status, 2026-10-07:** step 4 answers those three notes: parents above groups, a merge of
groups with one name, and the rules for filters. The owner confirmed it after a design
review. It is not built. Its decisions are ADR-134 to ADR-137.

The items this design reads are written by the canonicalizer (`canonicalizer.md`). The
vectors come from the local embedding model (`embedder.md`).

---

## Words used here

| Word | Meaning |
|---|---|
| post | One Telegram message, as crawled |
| item | One news event taken from a post. A post gives zero or more items. It is the unit of the system |
| canon run | The command `canon run`. It sends each post to the main model once and stores the items |
| main model | Qwen3.7 Flash. It reads the whole post |
| second model | DeepSeek V4.1 Flash. It gets the same prompt once more when the first answer has a defect (ADR-094) |
| embedding model | Qwen3-Embedding-0.6B, run locally on the CPU. It turns a text into a vector of 1,024 numbers |
| old axes | `domain` and `industry`: two fixed lists the model had to choose from |
| name | A company, a product or a person the model found in an item. Stored in `entities` |
| keyword | One to three Russian words that say what an item is about. Written by the model, from no list |
| group | A set of keywords near in meaning, with a Russian name. Computed, never written by hand |
| head | The keywords carried by at least three items |
| main group | For one item: the group that holds the most of its keywords |
| frozen corpus | 1,839 posts from 14 channels over 14 days, kept as files. Every change is measured on it |
| scratch schema | A copy of all tables under another name, like `canon_v5`. One per corpus run |
| the cache | Every model answer is stored under the hash of its prompt. The same prompt costs nothing the second time |

---

## Why this exists

Until now the main model picked an item's subjects from two fixed lists. `domain` had
twelve tech areas and `other`. `industry` had ten areas of use. A new value needed an admin
decision.

Measured on `canon_v5`, 1,571 items:

- 579 items (36.9%) carry `other` in `domain`, and 405 of them carry nothing else. A film
  trailer, a tax change and a burger menu had no place to go.
- On 370 items the model wrote an `industry` value into `domain`. Code stored `other` for
  it. Only 12 of the 370 got any `industry` value.
- 43 proposals for new `domain` values waited for an admin queue that is phase 8 work.

The owner's goal:

1. Subjects are not tech-only. They cover the widest possible range of topics.
2. Each item gets many keywords, about five or more, and more when the item is rich.
3. Nobody keeps a vocabulary by hand. Keywords and groups grow by themselves.
4. Old items follow every change of the groups, with no paid call.
5. Later, a user asks for a digest on a topic, and this layer finds the items.

---

## The shape

```
post ──canon run──▶ item ──▶ keywords       written by the model, with the post in view   facts
                                │
                     keywords build (local)
                                ▼
                             groups         clusters of keyword vectors, named by the model   computed
```

- **Keywords are facts.** The model writes them once per item. They are cached, exported
  and replayed like the sentence.
- **Groups are computed.** One local command builds them from the keywords, from nothing,
  every time. It never changes an item. Nothing is stored per item: an item's groups are
  the groups of its keywords, read by a join. So old items follow at once.
- **Names stay apart.** A name is not a keyword.

One limit belongs here, in plain words. The cheap follow-up covers the groups. It does not
cover the keyword rule itself: when that rule changes, old items keep keywords of the old
style until their posts are run again, at about $0.10 per 1,000 posts.

---

## What was measured before the design was fixed

Six small trials, 2026-10-05 and 2026-10-06, on posts of `canon_v5` that had produced an
item, taken in the order of the sha256 of the post id. The raw provider was used: no cache
entry, no `llm_calls` row, no table written. All of it cost $0.14. These are samples of 100
to 400 posts. The corpus run of step 1 is the real measurement.

### The model writes the number the rule names

| Wording of the count | Items | Keywords per item | Spread |
|---|---|---|---|
| "List every topic that fits; there is no fixed number" | 425 | 3.00 | 421 items have exactly 3 |
| "Give at least five keywords, and more when…" | 216 | 5.26 | 86% have exactly 5 |
| **Chosen:** "usually five or more. Never add a keyword only to reach a number…" | 215 | 6.11 | 38% have 5, 62% more, up to 10, none under 5 |
| "however many there are" | 221 | 3.31 | 2 to 6 |
| "A rich item has five to ten; a one-line item may have only two or three" | 216 | 5.16 | mostly 5 |

The second model then labelled every keyword of 100 posts per wording:

| Wording | Not supported by the text | Items with such a keyword |
|---|---|---|
| "at least five" | 7% | 29% |
| **Chosen** | 5% | 24% |
| no number | 3% | 12% |
| the range | 7% | 26% |

The labels are one model's opinion. Most unsupported keywords are near misses, like
«интернет вещей» for a gadget with a 5G modem. So the chosen wording gives the most
keywords of the wordings that name five, and the fewest unsupported ones. It still fills a
one-line item up to five.

### Other facts from the same trials

- **Names vanish when a required field joins.** With `keywords` required and `entities`
  optional, 0 of 425 items carried `entities`. `canon_v5` has 2.46 names per item. With
  `entities` required too: 2.74 per item.
- **The old axes and keywords do not fit in one prompt.** With both, 2 of 100 calls died at
  the 4,000-token cap and 5 answers were broken and asked again. Without the old axes: no
  broken answer in 600 calls.
- **Names still slip in as keywords.** 4.8% of the keywords under the chosen wording equal
  a name of the same item.
- **Some items get Latin keywords only.** 10 of 200 posts under the chosen wording, like
  `sboi, dostupnost, internet`. Over four runs 18 posts were hit at least once and 1 post
  every time, so it is mostly chance. The second model repaired 7 of the 10. Its other 3
  calls died at the cap. It wrote 7 to 19 keywords and put names among them.
- **Keywords change with the prompt.** The same posts with and without the old axes share
  half of their keyword texts (Jaccard 0.52). Two wordings of the rule share a quarter
  (0.25).
- **Most keywords are rare.** 692 distinct keywords for 215 items after the drops; about
  72% sit on one item.
- **Wide words are common.** «технологии» and «искусственный интеллект» each sit on 26% of
  items.

### Keyword vectors

Known pairs, similarity of their vectors:

| Pairs | Plain vectors | With the instruction, mean removed |
|---|---|---|
| 25 with one meaning | 0.52 to 0.98, median 0.86 | 0.08 to 0.97, median 0.81 |
| 20 related, not the same | 0.61 to 0.85, median 0.75 | −0.01 to 0.72, median 0.39 |
| 6 unrelated | 0.49 to 0.59, median 0.56 | −0.06 to 0.04, median −0.04 |

- Two forms of one word are near: 0.94 to 0.98.
- Real synonyms are not. «ии» and «искусственный интеллект» score 0.69 plain and 0.08 with
  the instruction. No threshold finds them without finding everything.
- Plain vectors do not group. Unrelated words already score 0.5, so average-linkage
  clustering jumps from many tiny groups to one group that touches 45% of items between
  two neighbouring cuts.
- With the instruction and the mean removed they group. On the chosen wording, 81 head
  keywords: the cut with the most groups is 0.80, with 13 groups. They read as areas: AI,
  games, security, smartphones, cinema, finance, law and order, biology, software.

### The final shape on the chosen wording, 215 items

| Check | Head only | Rare keywords join at 0.40 |
|---|---|---|
| Items with a group | 84% | 90% |
| Largest main group | 20% | 17% |
| Posts that were `other` only, with a group | 28 of 40 | 32 of 40 |

- **Groups hold better than keywords.** For the same posts under two prompts, 92% to 95%
  keep at least one group in common, and 65% to 74% keep their main group.
- **The old areas are a poor yardstick.** One keyword alone matches the old areas as well
  as a group does: mean F1 0.51 against 0.50, by post. So no bar is built on them.
- **A user's words find the right keyword first.** «налоги и финансы» gives «налоги»,
  «налог», «финансы». The next hits follow shared letters: «кибербезопасность» gives
  «киберспорт» and «киберпанк».
- **Speed.** 692 keywords took 71 seconds to embed on the CPU.

---

## Step 1 — keywords in the canon run

One change of the prompt does three things: keywords come in, names become required, and
the old axes go out (ADR-126, ADR-127).

### Rule 10

It joins the nine rules of the system prompt. The instructions stay English and hold no
Cyrillic letter (ADR-073). This is the wording that was tried; only the line breaks are
free.

```
10. keywords: the subjects this news item is about, as Russian words in Cyrillic
    letters, lowercase, in dictionary form. Each keyword is one to three words long.
    Start with the wide area, the way a news site names its sections, then name the
    narrower subjects. List every subject the item really has: usually five or more.
    Never add a keyword only to reach a number; a short item may have fewer. Never
    leave out a subject because the list is already long. A keyword is a subject, never
    what happened: words like "release", "update", "research" or "announcement" are not
    keywords. Never a name of a company, a product or a person: every name goes to
    entities and not here. Keep Latin letters only for a term that has no Russian form.
```

A keyword does not have to be a word of the post. The wide words are what groups form
around, so they come first, where the cap below cannot cut them.

The model sees no list of known keywords. The prompt must be the same bytes for every post,
and the list has no end.

### The rest of the prompt

- Rules 5 and 6 stay. They now cover `event_type` and `geo` only.
- The vocabulary block shows `event_type` and `geo` only.
- The schema loses `domain` and `industry`. Proposals may name `event_type` or `geo` only.
- The schema gains `"keywords": {"type": "array", "items": {"type": "string"}}`.
- `entities` and `keywords` join `required`. An item with no name writes `[]`.
- No `maxItems`, no `minItems`, no `minLength` on a keyword. An answer that breaks the
  schema is rejected whole and the post is lost. So the limits live in code.

### What code does with the keywords of one item

In `parse_items`, in this order:

1. **Normal form.** NFKC, casefold, `ё` to `е`, one space between words, a `#` in front
   removed, then the punctuation of the entity table stripped from both ends, with the
   curly double quotes added. `+` and `#` at the end stay: `c++`, `c#`. Last, the repair
   of mixed words (ADR-143, "Mixed words" below). A keyword the repair changed is counted.
2. **Empty or long.** An empty keyword is dropped. One over 64 characters is dropped and
   counted.
3. **Mixed.** A keyword that still holds a mixed word is dropped and counted (ADR-143).
4. **Repeats.** The first place wins.
5. **Names.** A keyword equal to a name of the same item of kind `company`, `product` or
   `person` is dropped and counted. Both sides are compared in the normal form of step 1.
   A name of kind `other` drops nothing: the model files words like «ИИ» there.
6. **The cap.** The first 15 are kept and the rest counted. This guards against a broken
   answer. The prompt names no such limit.

An item with no keyword left is kept and counted.

### Mixed words

ADR-143, ADR-144. Confirmed by the owner on 2026-10-07. Built 2026-10-07: the six steps
above hold the repair and the drop, and this section says what they are.

The model sometimes writes one word in two scripts: «sвязь», «aэропорт», «алibaba». Each
is its own keyword beside the right word. Measured on `canon_v6`: 16 keywords on 24 items,
24 of the 9,725 uses. Six have a Latin letter that looks like the Russian one, or the
other way round (`drаm` with a Russian «а»). Seven have a Latin `s` or `l` for «с» or «л».
Three are half translated.

**The terms.** A *word* is a run of letters: a hyphen, a digit or a space ends it. A word
is *mixed* when it holds a Latin letter `a` to `z` and a Russian letter «а» to «я». So
«ai-агенты», «sim-карты» and «3d-печать» hold no mixed word, and nothing below touches
them.

**The repair** is the last part of the normal form of step 1, so it comes after the
casefold and after `ё` to `е`. In each mixed word the letters are counted by script. The
script with fewer letters gives way: each of its letters that the table holds is swapped,
and a letter the table does not hold stays. With equal counts nothing is swapped.

| Part | Direction | Pairs |
|---|---|---|
| Look-alike | both | `a`/«а», `c`/«с», `e`/«е», `o`/«о», `p`/«р», `x`/«х», `y`/«у» |
| Sound-alike | Latin to Russian only | `s` → «с», `l` → «л» |

The repair is in the normal form, so it also holds for the name a keyword is compared
with in step 5, and a repaired keyword equal to an earlier one of the item is a repeat.

**The drop** is step 3, between "empty or long" and "repeats": a keyword that still
holds a mixed word is dropped and counted. A mixed keyword never starts a second call.

**The report.** `CanonCounters` gains two counts, and the `keyword drops:` line prints
them: the keywords dropped as mixed, and the keywords the repair changed. A keyword is
counted as repaired when the repair changed its text, whatever a later step does with it.
So a keyword that is changed and still mixed is in both counts, and a name is in neither.

```
keyword drops: 1 empty, 2 too long, 3 mixed, 30 repeated, 4 names, 5 over the cap; 21 repaired
```

**Simulated on the stored keywords, 2026-10-07.** The rule changed the 16 mixed keywords
of `canon_v6` and no other of the 2,888. 13 are repaired, on 21 items:

| As stored | Repaired | Items | The right word had |
|---|---|---|---|
| «sвязь» | «связь» | 7 | 22 |
| «cвязь» | «связь» | 1 | 22 |
| «америкa» | «америка» | 2 | 1 |
| «aэропорт» | «аэропорт» | 2 | 0 |
| «sуд» | «суд» | 1 | 13 |
| «sудебная практика» | «судебная практика» | 1 | 1 |
| «sудебная система» | «судебная система» | 1 | 1 |
| «россовыe фигуры» | «россовые фигуры» | 1 | 1 |
| `drаm` | `dram` | 1 | 0 |
| «lедяные пещеры» | «ледяные пещеры» | 1 | 0 |
| «sпутниковый интернет» | «спутниковый интернет» | 1 | 0 |
| «aэромобиль» | «аэромобиль» | 1 | 0 |
| «sесть пятое поколение» | «сесть пятое поколение» | 1 | 0 |

The last one stays a wrong word; the owner saw it and took the rule. Three are dropped,
one item each: «алibaba», «колaborация», «криптовalyuta». No repaired keyword repeats a
keyword of its own item. The four items that lose a keyword with a Russian letter keep at
least four Russian keywords each, so none becomes an item with Latin keywords only. So the
stored keywords of a replay are expected to be 2,878 distinct on 9,722 uses, with «связь»
on 30 items and «суд» on 14. The live database has one mixed keyword, «иi-агенты»: one
letter of each script, so it is dropped when `kod_ru` is canonicalized again.

**The corpus (ADR-144).** `canon_v6` is not touched and no `keywords build` runs for this
fix. The proof is a replay of the cached answers into a new scratch schema, `adr143_check`:

1. `corpus load 2026-09-14_2026-09-27 --schema adr143_check`
2. `facets seed --schema adr143_check`
3. `canon run --schema adr143_check --max-usd 0.05`

The answers of the `canon_v6` run are in the cache, so the run is expected to pay for no
call. A run that stops at the ceiling means the prompt is no longer the one of 2026-10-06;
it is reported to the owner and not run again with a higher ceiling. No `embed run` and no
`keywords build` follow. The next full build of the corpus, made for any other reason,
brings the repaired keywords into the groups.

**Measured, 2026-10-07.** The three commands ran once into `adr143_check`, with the key
checked before each: it ends with `8c8`. `canon run` paid for no call: 0 called, 2,000
cached, $0.0000, 84 s. All 2,000 rows of `adr143_check.llm_calls` are from the cache.

```
keyword drops: 0 empty, 0 too long, 3 mixed, 153 repeated, 504 names, 451 over the cap; 24 repaired
```

- No stored keyword of `adr143_check` holds a mixed word. «связь» is on 30 items and «суд»
  on 14, as expected.
- The same 1,566 items as `canon_v6`, by channel, `msg_id` and `idx`. No sentence, quote,
  `event_type`, `geo`, content hash or name differs. The keywords differ on 24 items, and
  each difference is one of the 16 keywords of the table.
- **One keyword went another way than the simulation said.** `drаm` on `kod_ru/27650` is
  repaired to `dram`, and then dropped as a name: the item has the product «DRAM». This is
  step 5 working on the repaired text, as designed. The simulation looked at repeats and
  not at names. The item keeps five Russian keywords.
- So 12 repaired keywords are stored on 20 items, not 13 on 21. The stored keywords are
  **2,877 distinct on 9,721 uses**, one under the expected 2,878 and 9,722.
- "24 repaired" is the 20 stored, the one dropped as a name, and the three that were
  changed and stayed mixed.

### The keyword check and the second try

An item **fails** when all three hold: it has at least one keyword, none of its keywords
has a Cyrillic letter, and the post text has one. This is the twin of the sentence check
of ADR-110.

- A failed item starts the one second call of the post, like a bad quote or a translated
  sentence. There is still one second call per post, never a third.
- The second answer wins only when, besides the old conditions, none of its items fails
  this check.
- When the second answer does not win, the first is stored as written, and the run counts
  the items left with Latin keywords only.

### Storage, export, report

- Two new tables, `keywords` and `news_keywords`; see "Tables". A re-run of a post deletes
  its items, and their `news_keywords` rows go by cascade. A keyword no item uses stays
  until the next `keywords build` deletes it.
- `canon export` gains `"keywords": [...]` on each item line, in the stored order. Replay
  stays free and byte-identical: every step above depends on the cached answer alone.
- The pass output of `canon run` loses `domain=other`. It gains keywords per item, items
  with no keyword, the second tries started for keywords, and items left with Latin
  keywords only. The schema-total line gains keywords per item.
- `configs/facets.yaml` loses the two axes and the `domain` aliases.
- The rows of the old axes stayed in the database until step 3 deleted them. Nothing new
  was written to them in between.

**Built, 2026-10-06.** The pass output of `canon run`, with numbers that show the format
only:

```
1836 post(s): 1836 called, 0 cached, 1571 items (0.86 per post)
keywords: 6.11 per item, 3 items with none; fragment mismatches: 2 (99.9% verified); dropped entities: 0
keyword drops: 1 empty, 2 too long, 3 mixed, 30 repeated, 4 names, 5 over the cap; 21 repaired
second try: 107 posts (3 for language, 5 for keywords), 104 accepted; 1 sentence still not Russian, 2 items left with Latin keywords only
schema total: 1571 items, 100.0% verified, 6.08 keywords per item
```

- "Keywords per item" counts the keywords as stored, after the drops.
- Every drop rule has its own counter in the report of the run: empty, over 64 characters,
  mixed, repeat, name, past the first 15. The line `keyword drops:` prints the six, and
  then the keywords the repair changed (ADR-143), directly after the `keywords:` line, in
  every run that is not a dry run (ADR-139, built 2026-10-07). Nothing is stored. The
  keywords the model wrote are the stored ones plus the six drop counters.
- Migration `0006` creates the two tables in the live database.

### The corpus run, `canon_v6`

Every cache key changes, so the corpus is canonicalized again from nothing.

1. `corpus load 2026-09-14_2026-09-27 --schema canon_v6`, `facets seed --schema canon_v6`.
2. `canon run --schema canon_v6 --dry-run`, then `canon run --schema canon_v6 --max-usd
   0.60`.
3. Plain passes for failed calls, while a pass repairs something, at most three. On
   2026-10-06 the provider answered many calls with HTTP 429; each was retried.
4. One pass with `--refresh` only if `canon_v6.llm_calls` holds an `error` row of stage
   `canonicalizer_retry`.
5. `embed run --schema canon_v6`, then the soundness measurement of ADR-104.

Expected, from the trials: about 343 output tokens a call against 261, so about $0.15 for
first calls. About 160 second calls, $0.06. About $0.21 in all.

Recorded in `CHANGELOG.md` against `canon_v5`: items, verified quotes, empty answers, cost
and calls per stage, failed calls per pass, mean output tokens, keywords per item as
written and as stored (10th percentile, median, 90th), items with no keyword, distinct
keywords, the share on one item only, the share with no Cyrillic letter, each drop count,
the share of keywords equal to any name of kind `company`, `product` or `person` in the
schema, names per item, second tries in total and by reason, second calls that failed, the
40 most used keywords, and the two medians of the soundness measurement.

After the run, `ESTIMATED_OUTPUT_TOKENS_PER_POST` takes the new mean (ADR-079).

**Stop and report, do not tune,** when any of these is true of `canon_v6`:

- the median of keywords per item, as the model wrote them, is under 5;
- there are fewer than 2.0 names per item;
- more than 10% of the keywords the model wrote were dropped as names;
- more than 3% of items are left with Latin keywords only;
- more than 10% of the second calls failed;
- the verified share of quotes is under 97%;
- a post still has a failed first call after the passes of point 3.

**Measured, 2026-10-06.** No stop rule fired. `canon_v6` holds 1,566 items (1,571 in
`canon_v5`). 1,562 quotes verify, 99.7% (100.0%), and 414 posts with text gave an empty
answer (425). One pass was enough: no first call failed (8 in pass 1 of `canon_v5`), so no
second pass and no `--refresh` pass ran. The run took 900 s and cost $0.1831: 1,824 real
first calls for $0.1328 and 162 real second calls for $0.0503. A first call gave 269.9
output tokens on average (261), not the 343 expected, so `ESTIMATED_OUTPUT_TOKENS_PER_POST`
stays 270. The model wrote 10,832 keywords: per item a 10th percentile of 5, a median of 7
and a 90th percentile of 8. Code dropped 153 repeats, 503 names (4.6% of the keywords
written) and 451 past the first 15, and none as empty or too long. 9,725 are stored: 5, 6
and 8 per item, and no item has none. There are 2,888 distinct keywords. 61.3% are on one
item only, 702 are on at least three items, and 6.6% hold no Cyrillic letter. 4.6% of them
equal a name of kind `company`, `product` or `person` somewhere in the schema. There are
2.73 names per item (2.46). 164 posts were tried again (102): 119 for a quote, none for
language and 48 for keywords. 158 second answers were accepted, and no second call failed.
2 items are left with Latin keywords only, 0.1%. One of them got 621 keywords from the
model, and the cap kept 15. All 1,566 items have a vector. The medians of the soundness
measurement are 0.81 for 182 linked pairs and 0.21 for all pairs (0.83 and 0.22). The
tables and the 40 most used keywords are in `CHANGELOG.md`.

---

## Step 2 — groups

```
meshbowl keywords build [--schema NAME] [--max-usd X] [--sweep]
```

One local command (ADR-129). It reads no post and changes no item.

### What a build does

1. **Clean.** Delete each keyword that no item uses.
2. **Embed.** Each keyword with no vector under the current label gets one. The model reads
   the instruction below and then the keyword. The stored vector has length 1 and passes
   the checks `embed run` makes before a write.

   ```
   Instruct: Given a topic keyword of a news item, retrieve keywords that name the same topic area
   Query: <keyword>
   ```

   The label is the embedder's label, then `|kw:`, then the first 12 hex characters of the
   sha256 of the instruction text. Anything that changes a vector changes the label
   (ADR-101), so a new instruction embeds every keyword again.
3. **Centre.** In memory: take the mean of all keyword vectors, subtract it from each, and
   scale each back to length 1. Stored vectors are not changed.
4. **Head.** A keyword carried by at least `min_items` items is in the head.
5. **Cluster.** Agglomerative clustering of the head, average linkage, cosine distance,
   cut at `cut`. A cluster of at least `min_keywords` keywords is a group.
6. **Join.** The centre of a group is the mean of its head vectors, weighted by item
   count, at length 1. Each keyword that is in no group joins the group with the nearest
   centre when its similarity to that centre is at least `attach`. The centres are fixed
   before any keyword joins, so the order does not matter. A keyword is in one group or in
   none.
7. **Write.** Replace all rows of `keyword_groups` and `keyword_group_members` in one
   transaction. Group numbers are new at every build.
8. **Name.** Each group gets its name from the model; see below.
9. **Check and report.**

Every build starts from nothing. There is no "what was built before", so the same
keywords and the same settings give the same groups on one machine. Vectors can differ in
the last digits between machines (ADR-103), so nothing compares groups across machines.

### The name

Stage `group_namer`: the canonicalizer's model and endpoint, temperature 0, structured
output `{"label_ru": "…"}`. The input is the group's 15 most used keywords, one per line,
most used first, ties in code-point order.

```
The input is a list of topic keywords that belong together. Name the topic they share:
a Russian label of one to three words, as a section title of a news site would read. Do
not use a name of a company or a product.
```

The cache keys on that list. A group whose 15 words did not change keeps its name for
free. A failed call leaves the name empty; the build counts it and the next build asks
again. Two groups can get one name. The build reports that and changes nothing. Step 4
changes this for groups under one parent: see "Merge".

### An item's groups

One function returns, for each item, its groups with two counts: how many of the item's
keywords are in the group, and how many keywords the item has. The **main group** has the
most keywords; on a tie, the group of the earlier keyword. The share of an item's keywords
in a group replaces the per-value confidence of ADR-019 for subjects. Phase 6 sets the bar
a topic asks for.

### The checks

Counted over the items that have at least one keyword, and printed by every build as `ok`
or `FAILED`:

| Check | Bar |
|---|---|
| Items with at least one keyword in a group | at least 85% |
| The largest main group | at most 40% of items |
| Groups | at least 8 |

The exit code is 1 when a check fails, a naming call failed or the dollar ceiling stopped
the build. The work done is committed in every case. A small database fails the checks,
and that is the right answer: the live database starts with 164 items of one channel.

### `--sweep`

Prints one line per cut from 0.50 to 0.95 in steps of 0.05: groups, head keywords inside,
items with a group, the largest main group. It marks the cut with the most groups, the
larger cut on a tie. It writes nothing and asks nothing.

### The report

The numbers show the format only. Step 4 changed this report: the `groups:` line lost its
last part, and a `parents:` line follows it. See "The report" of step 4.

```
keywords: 3412 in use, 12 deleted, 97 embedded on cpu, 41s
groups: 31 at cut 0.80, 402 of 517 head keywords inside, 688 more joined, 1 name used twice
items: 1560 with keywords; with a group 96.0% ok; largest main group 17.2% ok; 31 groups ok
model calls: 4 for $0.0001, 27 names from the cache
```

### As built, 2026-10-06

The code is `src/meshbowl/pipeline/keywords.py`. These points are not said above, or are
said more exactly here.

- **The cut is a cosine distance.** Two clusters merge while their average distance is
  under `cut`. So `cut: 0.80` joins keywords whose average similarity is over 0.20, and a
  larger cut gives fewer and larger clusters. `attach` is a similarity.
- **The order of the keywords is fixed.** A build reads the keywords in code-point order
  of their text, and numbers the groups by their first keyword in that order.
- **"Head keywords inside"** counts the head keywords whose own cluster became a group. A
  head keyword of a too-small cluster can still join another group's centre in step 6. It
  is then counted under "more joined", and its `from_head` is false.
- **One area alone does not group.** The mean of the keywords is then that area, and the
  centring removes it. A small database of one subject gets no group for this reason too.
- **The instruction is put in front of the keyword as it is.** The text the model reads is
  the instruction and then the keyword, with nothing between them.
- **`--sweep` before the first build** embeds the keywords in memory, for that run only,
  and stores no vector. Each line of it gives the numbers a build at that cut would give,
  the joined keywords included:

  ```
  cut 0.80: 31 groups, 402 of 517 head keywords inside, 688 more joined, items with a group 96.0%, largest main group 17.2%  <- most groups
  ```
- **Three more lines of the report**, each only when it applies: `1 group has no name: its
  naming call failed`; `stopped: the dollar ceiling for this run is spent — raise --max-usd
  to finish. 1 group was not asked for a name`; and, when a vector was unusable, `stopped:
  …; nothing of that batch was written, and no group was built`. With no keyword to embed
  the first line ends with `0 embedded`, and no model is loaded.
- **An empty name is a failed name.** An answer whose `label_ru` is blank counts like a
  failed call.
- **The naming calls run one at a time.** Each gets an `llm_calls` row with
  `ref_table='keyword_groups'` and the id of the group.
- **`max_per_item`** is in `configs/keywords.yaml`, and the canon run reads its cap from
  `MAX_KEYWORDS_PER_ITEM` in code. A test holds the two numbers together.
- **`numpy`** is named in the dependencies beside `scikit-learn` in the `embed` extra: the
  module imports both. `numpy` was installed already, through `pgvector`.
- **The tests of the build need `scikit-learn`.** The `dev` dependency group brings it, so
  a plain `uv run pytest` always runs them and the module has no skip (ADR-141). The
  `embed` extra keeps its own line, for the build itself.

Measured with the real model on 20 keywords of four areas, 2026-10-06: with the instruction
and the centring, two keywords of one area have a median similarity of 0.19, and two of
different areas −0.13. Without the centring the two medians are 0.53 and 0.34.

### Size and time

Clustering takes memory by the square of the head. The head only grows, because an item
is never removed. The sizes below are estimates, and the design is looked at again when a
database holds ten times the corpus.

- The corpus: a few thousand keywords, some hundred in the head. Embedding them once takes
  about six minutes on the CPU; later builds embed only new keywords.
- A year at 40 channels: about 117,000 items and tens of thousands of keywords.

---

## The owner's look

The groups are accepted on `canon_v6`, once, before anything is deleted (ADR-130).

### The cut

`keywords build --schema canon_v6 --sweep`. The cut with the most groups goes into
`configs/keywords.yaml` with the date. One number is fitted. `min_items`, `min_keywords`
and `attach` are fixed.

### Stop and report, do not tune

After `keywords build --schema canon_v6` at that cut, when any of these is true:

- one of the three checks fails;
- under 70% of the posts that were `other` only have a group. These are the posts of
  `canon_v5` whose items carry `domain` `other` and no other `domain` value, matched by
  channel and message id, and counted where the post has an item in `canon_v6`;
- more than 20% of the names failed.

### Recorded, with no bar

- **The old areas.** By post, for the `canon_v5` values `ai`, `software`, `hardware`,
  `telecom` and the proposed values `media`, `gaming`, `finance`, `retail`: the best F1 of
  one keyword, of one group through any keyword, and of one group as main group.
- **Movement.** Groups from the posts of the first seven days against groups from all
  fourteen: how many groups of the first are found again, where "found" means more than
  half of its keywords sit together in one group of the second.
- The minutes of each part, and the names used twice.

### The file

`eval/groups/canon_v6_<date>.md`, committed like the probe files. A throwaway script
writes it once, through the functions of the module. The script is not committed;
`CHANGELOG.md` says how each part was computed.

1. **One page.** Each check and stop rule in words, with its number and `ok` or `FAILED`.
   The cut and the count of groups.
2. **The topic test.** Twelve topics, asked the way the bot will ask: «видеоигры», «кино и
   сериалы», «искусственный интеллект», «налоги и финансы», «смартфоны»,
   «кибербезопасность», «космос», «медицина», «автомобили», «музыка», «еда и рестораны»,
   «образование». For each: the nearest head keyword by vector, its group, and the ten
   items with the highest share of their keywords in that group, each with its sentence.
3. **The `other` posts.** Their main groups, counted, and twenty of them with their groups.
4. **Every group,** largest first: name, items, channels, its ten most used keywords,
   three sentences.
5. **Forty keywords that joined a group** in step 6 of the build, with the group each
   joined.
6. **What is left out.** The thirty most used keywords with no group, and twenty items
   with no group.

### Measured, 2026-10-06

The sweep on `canon_v6` gave the most groups, 100, at a cut of 0.65, and
`configs/keywords.yaml` holds that cut. The build at 0.65: 468 of the 702 head keywords
formed the 100 groups, 1,054 more keywords joined, and 1,366 of the 2,888 are in no group.
99.5% of the 1,566 items have a group, and the largest main group holds 14.4% of them.
99.2% of the posts that were `other` only have a group, 375 of 378. All 100 names came
back. Two names are used more than once: «Игровая индустрия» by three groups and
«Кибербезопасность» by two. So no stop rule fired.

With no bar: the mean of the best F1 against the eight old areas is 0.47 for one keyword,
0.56 for one group through any keyword and 0.41 for one group as main group. 50 of the 57
groups of the first seven days are found again in the groups of all fourteen. Each of the
twelve topics found a head keyword with a group. The build took 554 s, 353 s of it for
embedding 2,888 keywords and 185 s for the 100 naming calls. The tables are in
`CHANGELOG.md`.

`canon_v6` was created before migration `0007`, so its two group tables were created by
hand, from the models, before the build.

### What the answer means

- **Yes:** step 3 runs. The old axes are deleted and the live database follows.
- **No:** nothing is deleted. The owner then decides what happens to the keyword code.

The owner accepts the method and its settings, not this list. Every database builds its
own groups.

---

## Step 3 — after the yes

ADR-131.

1. A migration deletes the axes `domain` and `industry` with their values, aliases, item
   assignments and proposals, and narrows the check on axis keys to `event_type` and
   `geo`. Its downgrade creates the two axes again, empty.
2. The live database: the migration, then `canon run --channel kod_ru --refresh --max-usd
   0.25`, `embed run`, `keywords build`. Never without `--channel kod_ru`: the other 13
   channels of `public` are not canonicalized (ADR-099). The checks will fail on 164 items
   of one channel. That is recorded and is not a stop.
3. `canonicalizer.md` and the comments that still name the old axes are brought up to date.

**Going back.** A post canonicalized before step 1 has its old answer in the cache, so
the old code fills the old axes again for free. A post first canonicalized after step 1
has no such answer and costs about $0.10 per 1,000 posts. `canon_v5` is never touched.

**Built, 2026-10-07.** Migration `0008`. Only `public` is migrated: a scratch schema keeps
the rows it has, and nothing reads them. The counts of the deleted rows and the numbers of
the `kod_ru` run are in `CHANGELOG.md`.

---

## Step 4 — parents and merged groups, and the rules for filters

Confirmed by the owner on 2026-10-07, after a design review. ADR-134 to ADR-137. Built
on 2026-10-07; see "As built" below. The run on `canon_v6` followed on the same day; see
"Measured" under that run. It answers the owner's three notes on the groups of `canon_v6`:

1. «Налоги и пошлины» belongs under «Финансы и экономика». A digest on the wide topic must
   bring the items of the narrow ones.
2. One name sat on several groups: «Игровая индустрия» on three, «Кибербезопасность» on two.
3. A keyword with no group should narrow a group, like «ИИ» + «россия».

This step builds the parents and the merge. For filters it fixes the rules only; phase 6
builds them, when a topic has its set of items.

### Words used in this step

| Word | Meaning |
|---|---|
| proposal | The groups that fall into one cluster when the tree of step 2 is cut wider |
| judge | Gemini 3.8 Flash, stage `group_judge`. It checks a proposal |
| parent | At least two groups that share one section of a news site, with a Russian name. Computed, never written by hand. One level: a parent has no parent |
| filter | What narrows a group or a parent: a country, an action or a keyword |

### What a build does after the names

Steps 1 to 8 of step 2 stay, with one change: the write of step 7 also deletes every row of
`keyword_parents`. The old step 9, "check and report", moves to the end. The new steps:

9. **Propose.** Cluster the head once more: the same centred vectors, average linkage,
   cosine distance, cut at `parents.cut`. A group is placed by the keywords that formed it,
   those with `from_head` true. They sit in one cluster of step 5, and average-linkage
   clusters nest, so a group falls whole into one wider cluster. A wider cluster that holds
   at least two groups is a proposal.
10. **Judge.** Each proposal is asked twice. In order 1 the groups come by item count,
    largest first, ties by group number. Order 2 is the reverse. The judge reads the
    `parents.judge_keywords` most used keywords of each group, most used first, ties in
    code-point order. It reads no group name. The two calls of one proposal start
    together. The proposals go one at a time, in the order of their first group's number.
    The provider retries a call as it does for every stage.
11. **Keep.** A group stays when neither answer lists it as outside. A proposal with at
    least two groups that stay is a parent. Its name is the label of answer 1, or of answer
    2 when the first is blank. When both are blank, the proposal gives no parent.
12. **Merge.** Inside one parent, groups with the same name become one group. Names are
    compared casefolded, with one space between words. The merged group holds all keywords
    of its groups and keeps the name. It takes the place of the group with the lowest
    group number, in the numbering of step 2. Each keyword keeps its `from_head`. No model
    is asked. A group with no name is never merged. A parent left with one group is
    deleted, and that group has no parent.
13. **Write.** One transaction: the members of merged groups move, the emptied rows go,
    `keyword_count` and `item_count` are counted again, the parents are inserted and each
    group gets its `parent_id`.
14. **Check and report.** The three checks of step 2 are counted on the groups as written,
    after the merge.

Between step 7 and step 13 the database holds the new groups with no parent and no merge.
Nothing reads the tables then. Phase 9 has to keep it so.

The judge calls go through the cached provider and count against `--max-usd`, like the
naming calls. With no flag the ceiling is `budget.max_usd_per_run`, $2.00 today. Once the
ceiling is reached, no judge call starts, and a proposal that was not judged gives no
parent. Each call gets an `llm_calls` row with `ref_table='keyword_parents'` and an empty
`ref_id`, which the column allows: a rejected proposal has no row to point at.

"The same keywords and the same settings give the same groups" of step 2 now needs one
more thing: the same model answers. A failed judge call means no parent, and with no
parent there is no merge.

### The judge

Stage `group_judge` in `configs/models.yaml`: `google/gemini-3.8-flash`, provider
`google-ai-studio`, no fallback, structured outputs, temperature 0, thinking on, 6,000
output tokens, 240 seconds for a read and for the whole attempt. The price row is 0.75 in
and 3.75 out. No dated id of this model is listed, so the id is the floating one, as with
Qwen3.7 Flash (ADR-069). The stage pays with the project's own key, like every stage
(ADR-138).

The instruction, as it was tried:

```
The input is several groups of topic keywords from a news archive, numbered from 1. Each
group is a list of its most used keywords, most used first. A computation put these groups
together as sub-sections of one section of a news site. Check that. The test: a reader who
asks for a digest of the section expects the news of every group in it. A section as wide
as "technology", "society", "business", "culture" or "internet" is too wide: it is not a
common section. In "outside", give the numbers of the groups that do not belong to one such
section with the others. Give an empty list when all of them belong together. When the
groups share no such section, give all the numbers. In "label_ru", name the common section
of the groups that stay: a Russian label of one to three words, or an empty string when
none stay.
```

The answer is `{"outside": [integer, …], "label_ru": "…"}`. A number that names no group
is ignored. The input, with a blank line between groups:

```
Group 1:
<keyword>
<keyword>

Group 2:
<keyword>
```

### What was measured

Trials on `canon_v6`, 2026-10-06 and 2026-10-07. The raw provider was used: no cache
entry, no `llm_calls` row, no table written. "Agree" means: the same groups are outside in
both orders. Every cost here is counted from the price table, not read from a bill.

**Trial 1: Qwen3.7 Flash, thinking off, three kinds of question.** 1,974 calls for $0.0193.
These calls were paid from the wrong key (ADR-138).

| Question | Result |
|---|---|
| One pair: "same, part of, or separate?" 173 near pairs | The order changed the answer on 20% of the pairs, and on 28% when the group names were shown. Finance and taxes: "separate" |
| One pair: "together, yes or no?" The same pairs | The orders agree on 89%. Finance and taxes: "no" |
| A whole proposal: "which groups are outside?" | The orders agree on 14 of 23 proposals at cut 0.80 |
| 60 pairs of far groups, as a control | "Separate" on all 60, in every form of the question |

So a pair question is not usable, and the main model is not a stable judge.

**Trial 2: four models, the whole-proposal question in a loose form.** The 23 proposals of
cut 0.80, twice each, thinking on. The loose form has no test of the reader and no list of
sections that are too wide.

| Model | Agree | Parents kept by step 11 | Cost of 46 calls |
|---|---|---|---|
| `qwen/qwen3.7-flash` | 13 of 23 | 11 with 29 groups | $0.0119 |
| `google/gemini-3.8-flash` | 23 of 23 | 19 with 46 groups | $0.0803 |
| `openai/gpt-6.1-sol` | 21 of 23 | 20 with 48 groups | $0.0600 |
| `meta/muse-spark-1.3` | 22 of 23 | 18 | $0.3905 |

- Every model kept finance with taxes, the four game groups and the two «Кибербезопасность».
- GPT-6.1 Sol kept «Сбои и ошибки» with «Дорожные происшествия». It named up to 7 parents
  «Технологии»; Muse Spark 1.3 up to 8. Gemini's names differ: «Экономика и финансы»,
  «Компьютерное железо», «Электроника и гаджеты».
- Muse Spark needs an age confirmation on the OpenRouter account. Without it every call
  is refused with HTTP 403.

**Trial 3: Gemini 3.8 Flash, the strict instruction above, three cuts.** The three cuts
give 55 different proposals, so 110 calls: $0.2822 for 36,670 input and 67,910 output
tokens, thinking included. No call failed. The largest proposal held 12 groups.

| Cut | Proposals | Agree | Parents kept | Groups in them |
|---|---|---|---|---|
| 0.80 | 23 | 23 | 13 | 33 |
| 0.85 | 29 | 29 | 15 | 42 |
| 0.90 | 22 | 19 | 13 | 39 |

The loose form kept 19 parents at cut 0.80. The strict form drops six of them, like
«Технологии и инновации» with «Робототехника» and «Криптовалюты» with «Цифровые технологии».

**Where the proposals appear.** Read from the tree in steps of 0.005, with no model call:

| Cut | New proposals |
|---|---|
| 0.805 | «Мобильные устройства», «Электроника и техника», «Компьютерное оборудование», «Технологии дисплеев» as one; «Автопром» with «Авиация и дроны»; «Научные исследования» with «Наука и космос» |
| 0.810 | «Фотография и обработка» with «Компьютерная графика» |
| 0.820 | «Кибербезопасность» (both) with «Преступления и мошенничество»; «Обновления и бета-тесты» with «Модификации и адаптация»; «Торговля и продажи» with «Промышленность и производство»; two more |
| 0.845 | «Автопром», «Авиация и дроны», «Логистика и перевозки», «Транспорт и логистика» as one |

At cut 0.85 the judge kept the three proposals of 0.820 that are named here, and the owner
and the designer doubt all three. The second one was named «Видеоигры», a name another
parent already had.

**The cut is 0.815.** It takes the proposals of 0.805 and stops before those of 0.820. It
has 25 proposals. Trial 3 judged 24 of them as the same sets of groups. The last one,
«Автопром» with «Авиация и дроны», was judged on 2026-10-07: kept in both orders, named
«Транспорт». So the two answers agree on all 25, and 14 give a parent:

| Parent | Groups | Left outside by the judge |
|---|---|---|
| «Экономика» | Финансы и экономика, Цены и тарифы, Финансовые операции, Налоги и пошлины, Расходы бюджета | |
| «Видеоигры» | Игровая индустрия (three groups), Игровые консоли | |
| «Электроника и гаджеты» | Мобильные устройства, Электроника и техника, Компьютерное оборудование, Технологии дисплеев | |
| «Кино» | Кинематограф, Аниме и мультфильмы, Кино и билеты | |
| «Закон и право» | Право и закон, Судебная система, Преступность и право | |
| «Искусственный интеллект» | Искусственный интеллект, Языковые модели | Нейронауки |
| «Программное обеспечение» | Программное обеспечение, Операционные системы | Технологии |
| «Кибербезопасность» | Кибербезопасность (two groups) | |
| «Отдых и развлечения» | Отдых и путешествия, Культура и шоу | |
| «Наука» | Научные исследования, Наука и космос | |
| «Транспорт» | Автопром, Авиация и дроны | |
| «Транспорт и логистика» | Логистика и перевозки, Транспорт и логистика | |
| «Здоровье» | Здоровье и медицина, Психическое здоровье | |
| «Животные» | Животные и питомцы, Животные и насекомые | |

The 11 proposals with no parent: «Технологии и инновации» with «Робототехника»;
«Регулирование и контроль» with «Санкции и ограничения»; «Мессенджеры и соцсети» with
«Чат-боты и голосовые помощники»; «Цифровые сервисы» with «Мобильная связь»; «Сбои и
ошибки» with «Дорожные происшествия»; «Открытый исходный код» with «Доступ к контенту»;
«Международные связи» with «Интеграция и совместимость»; «Криптовалюты» with «Цифровые
технологии»; «Пользователи и клиенты» with «Фанаты и аудитория»; «Военные конфликты» with
«Спорт и соревнования»; «Фотография и обработка» with «Компьютерная графика».

After the merge: the three «Игровая индустрия» are one group of 64 keywords and 210 items.
The two «Кибербезопасность» are one group of 35 keywords and 196 items; their parent then
has one group and is deleted. So `canon_v6` has 97 groups and 13 parents, with 33 groups
in them.

Not chosen: cut 0.80 has no «Наука», splits the gadgets in two parents and leaves cars and
aviation alone. Cut 0.85 has one «Транспорт» over four groups, and the three doubted
parents. Cut 0.90 puts «Банковский сектор» under finance, but one proposal of 12 tech
groups gets no parent there, and the answers differ on 3 of 22 proposals. With 0.815
«Банковский сектор» has no parent.

**The cache does not make the judge rare.** Measured 2026-10-07 with no model call: the
groups and the proposals were built for each day of the corpus, from the items up to that
day, at the proposal cut 0.85.

| Items up to | Items | Groups | Proposals | Proposals with both prompts as on the day before | Groups with the name prompt as on the day before |
|---|---|---|---|---|---|
| 2026-09-24 | 1,294 | 92 | 29 | 0 | 15 |
| 2026-09-25 | 1,415 | 95 | 29 | 2 | 31 |
| 2026-09-26 | 1,503 | 99 | 29 | 3 | 37 |
| 2026-09-27 | 1,566 | 100 | 29 | 4 | 39 |

One day of new posts changes almost every judge prompt. A build with new items pays for
nearly all its judge calls: 50 calls at this size, about $0.13. One build a day is about $4
a month. The corpus grew 5% to 10% a day here; a larger database was not measured.

### The parent in phase 6

The parent is a new node. «Финансы и экономика» stays a group beside «Налоги и пошлины»,
and both are under «Экономика». A digest on the parent brings the items of all its groups.
A digest on the group «Финансы и экономика» alone does not bring the tax items.

`keyword_parents.item_count` counts the items that carry a keyword of any group of the
parent, as `keyword_groups.item_count` does for a group. `group_count` counts the groups
after the merge.

For one item, the share in a parent is: its keywords in any group of the parent, over all
its keywords. A keyword is in one group, so the counts of `item_groups` add up. Phase 6
writes that function when it reads it, and sets the bar a topic asks for. A topic on a
parent is tied to keywords, like a topic on a group. When the group of those keywords has
no parent in a build, the topic selects that group alone.

### Filters: the rules, built in phase 6

The owner's choices (ADR-137). Nothing of this is built in step 4.

- **A group or a parent is narrowed only by what its own items carry.**
- **Countries** come from the `geo` values of those items. **Actions** come from their
  `event_type` values.
- **Keywords.** Any keyword that those items carry and that is not the group's own, or of
  any group of the parent. A keyword of another group counts as one word, not as that
  group.
- **Nothing is hidden.** A country can be offered as a field value and as a keyword. Hiding
  the keyword would lose items: «китай» is on 28 items, and only 17 of them carry `geo`
  `cn`.

Phase 6 fixes the rest with its own measurement: which items a topic holds, the least
number of items a filter keyword needs, the length of the list, and its order.

Measured on `canon_v6`, 2026-10-06, before the merge, on the items whose main group it is:

| Main group | Items | Keywords on 3 or more of them | Of those, in no group | Items reached |
|---|---|---|---|---|
| Искусственный интеллект | 226 | 75 | 18 | 208 by any, 92 by a keyword with no group |
| Игровая индустрия (largest) | 109 | 38 | 16 | 98 by any, 44 by a keyword with no group |

Most useful words sit in some group already: «безопасность», «релиз», «обновление». The
most used ones are wide: «технологии» is on 98 of the 226. What a list of the 20 most used
looks like was not measured.

A country or an action is a keyword only by accident, because rule 10 asks for subjects:

| What | As a keyword | In the field | In both |
|---|---|---|---|
| Russia | «россия», 68 items | `geo` `ru`, 589 items | 66 |
| USA | «сша», 18 | `geo` `us`, 114 | 15 |
| China | «китай», 28 | `geo` `cn`, 30 | 17 |
| Release | «релиз», 34 | `event_type` `release`, 776 | 28 |
| Update | «обновление», 45 | `event_type` `update`, 79 | 23 |

The fields have their own limit: `geo` has no Japan, and «япония» is a keyword on 11 items.

### Tables and settings

| Table | Columns | Notes |
|---|---|---|
| `keyword_parents` | `id`, `label_ru`, `group_count`, `item_count`, `created_at` | Replaced whole by every build. Numbers are new at every build |
| `keyword_groups` | gains `parent_id` | Nullable. Set to null when the parent is deleted |

One migration, `0009`, after `0008` of step 3.

`configs/keywords.yaml` gains:

```yaml
parents:
  cut: 0.815           # from the trials of 2026-10-07 on canon_v6; must be above groups.cut
  judge_keywords: 10   # fixed
```

### The report

The `groups:` line loses its last part. A new line follows it. The numbers are those
expected on `canon_v6`.

```
groups: 100 at cut 0.65, 468 of 702 head keywords inside, 1054 more joined
parents: 25 proposed at cut 0.815, 13 kept with 33 groups, 0 with two different answers; 3 groups merged away, 97 left; 0 names shared by 0 parents, 0 names shared by 0 groups
```

- "Kept" and "with … groups" are counted after the merge.
- "Names shared by groups" counts the groups that still share a name. Before, the line
  counted the names: it printed `2 names used twice` for five groups.
- The `model calls:` line counts the calls of both stages.
- Two more lines, each only when it applies: `2 proposals were not judged: a call failed`
  and `3 proposals were not judged: the dollar ceiling`. A log event names the first
  keyword of each group of such a proposal.

The exit code is 1 when a judge call failed or the ceiling left a proposal with no answer,
besides the reasons of step 2.

### As built, 2026-10-07

The code is in `src/meshbowl/pipeline/keywords.py`: `propose`, `judge_orders`,
`judge_request`, `read_judgement`, `keep` and `merge_same_names` take arrays and need no
database. Migration `0009` is in `public`. No judge call was made in this piece of work:
every test uses the fake provider. These points are not said above, or are said more
exactly here.

- **The judge reads all keywords of a group,** the joined ones too, like the naming call.
  Only the placing of a group in step 9 looks at `from_head`.
- **"Item count" in step 10** is `keyword_groups.item_count`: the items that carry any
  keyword of the group.
- **A judge answer that breaks the schema is a failed call.** So is one the provider
  reports as failed. The build counts failed calls and proposals apart: one proposal can
  have two.
- **The call that crosses the ceiling is paid.** Its proposal keeps its verdict, like the
  name of the naming call that crossed it. The exit code is 1 whenever the ceiling was
  crossed, also when no proposal was left unasked, as in step 2.
- **The `parents:` line is printed by every build** that built groups, with zeros when
  there is no proposal. The cut has three decimals. Counts of 1 are in the singular: `1
  group merged away`, `1 name shared by 2 parents`, `1 proposal was not judged: …`.
- **The order of the last lines:** the failed names, the proposals with a failed call, the
  `stopped:` line of the ceiling, the proposals the ceiling left unasked.
- **The log event** `keywords_proposal_not_judged` gives the reason and the most used
  keyword of each group. That is the first keyword the judge would have read.
- **The stage** has `timeout_s: 240` and `total_timeout_s: 240`, and `reasoning: true`.
  The provider name `google-ai-studio` is written as above. The first real calls were
  those of the run on `canon_v6`, and all 50 were answered by `Google AI Studio`.
- **A build against a scratch schema with no `keyword_parents` is refused at its start**
  (ADR-148). Read on 2026-10-07: under the search path `"<schema>", public` the name
  resolves to `public.keyword_parents`, which migration `0009` created, so step 7 would
  not fail. 14 scratch schemas are so. No build was made against one. `prepare_schema`
  now stops the command with one line; see `frozen-corpus.md`, "An out-of-date scratch
  schema".
- **`parents.cut` is checked when the settings are built,** not only when the file is
  read. An equal cut is refused too.
- **`--max-usd`** now says "start no model call once this much is spent".
- **The report of a build** holds the judge's calls, failed calls and seconds, for the
  numbers that the run on `canon_v6` records.

### The run on `canon_v6` and the file

`keywords build --schema canon_v6 --max-usd 0.50`. The schema was made before this step.
So a throwaway script first runs the statements of migration `0009` in it, with the search
path of the schema. The build pays for 50 judge calls, about $0.13.

**Stop and report, do not tune,** when any of these is true:

- more than 10% of the judge calls failed;
- the two answers differ on more than 10% of the proposals. The trials had 0 of 25;
- fewer than 12 of the 14 parents of the table above are found again with the same groups,
  counted before the merge. This is the repeat on another day, which no trial measured;
- the group of «налоги» and the group of «финансы» share no parent;
- more than one group is named «Игровая индустрия», or more than one «Кибербезопасность»;
- a check of the build fails.

Recorded with no bar: calls, tokens, cost and seconds of the judge; each parent that came
out differently from the table.

`eval/groups/canon_v6_<date>_parents.md`, committed, written once by a throwaway script
through the functions of the module:

1. One page: the numbers of the report and each stop rule, `ok` or `FAILED`.
2. Every parent: both names, its groups, its items.
3. Every merge: the groups that became one, with keywords and items.
4. Every proposal that gave no parent, with both answers.
5. The names that are still shared.

There is no yes-or-no gate: this step deletes nothing. The owner reads the file, and notes
go to `TODO.md ## Discovered`.

**Measured, 2026-10-07.** No stop rule fired. The build made 50 judge calls for $0.1061
by the price table, and none failed. 25 proposals gave 14 parents, all 14 of the table
above with the same groups; three of them got another name. After the merge: 97 groups
and 13 parents with 33 groups. The two answers differ on 2 of the 25 proposals, where the
trials had 0; neither of the two gives a parent. The file is
`eval/groups/canon_v6_2026-10-07_parents.md`, and every number is in `CHANGELOG.md`.

### Errors and edge cases of this step

| Situation | Behaviour |
|---|---|
| No group, or one group | No proposal, no judge call, no parent |
| A judge call fails | Its proposal gives no parent, and so no merge. The build counts it and exits with 1. The next build asks again |
| A proposal fails at every build, at the token cap | The same: counted and logged at every build, exit code 1. Not seen in 112 calls |
| The dollar ceiling is reached, in the naming or in the judging | No further model call starts. Proposals not judged give no parent. Exit code 1 |
| The two answers differ | Step 11 decides: only groups that both answers keep stay. The build counts the proposal |
| Both labels are blank | No parent. Not a failure |
| Two parents get one name | Reported. Nothing is merged |
| Two groups with one name are under different parents, or under none | Reported. Nothing is merged |
| A group has no name | It can be in a parent. It is never merged |
| `parents.cut` is not above `groups.cut` | The settings fail to load |
| A scratch schema has no `keyword_parents` | The build is refused at its start, with one line that names the table (ADR-148) |

### Testing of this step

No test calls a real model. The fake provider serves the judge's answers.

Groups that fall together at the wider cut form a proposal; a group alone forms none. A
keyword that joined a group does not place it. Each proposal is asked twice, in the two
orders, with ten keywords per group and no name. A group that one answer puts outside is
not kept. A proposal with one group left gives no parent. The name is that of answer 1,
and of answer 2 when the first is blank; two blank labels give no parent and exit code 0.
Groups with one name under one parent become one: keywords united, counts right,
`from_head` kept, the lowest group number kept, no model call. Names that differ only by
case merge. Groups with one name under different parents stay. A parent left with one
group is deleted. The checks are counted after the merge. A second build of the same data
asks the judge nothing. A failed call gives no parent, no merge and exit code 1. The
ceiling stops further calls, and the report says how many proposals were not judged. A
build deletes the parents of the build before it. The report prints the new line, with
the counts after the merge. The settings refuse a `parents.cut` at or under `groups.cut`.
The migration agrees with the models.

### Rejected in this step

- **Parents from the computation alone.** Cut 0.80 gives 23, with «Военные конфликты»
  beside «Спорт и соревнования».
- **Parents from shared items.** It puts «Мобильные устройства» under «Технологии и
  инновации».
- **The owner decides each parent.** A list kept by hand, which the owner rejected in
  ADR-125.
- **The judge reads one pair.** The order changes the answer, and finance with taxes came
  out "separate".
- **Qwen3.7 Flash as the judge,** with or without thinking: 13 and 14 of 23.
- **GPT-6.1 Sol and Muse Spark 1.3.** Less stable, and they name many parents «Технологии».
  Muse Spark costs five times more.
- **The loose question.** It keeps parents that are only "tech in general".
- **Cuts 0.80, 0.85 and 0.90.** See "The cut is 0.815".
- **Three cuts, from wide to narrow.** It could bring «Банковский сектор» under finance.
  It is three times the calls and a rule that was not measured as a whole.
- **Different names for groups with one name,** and **leaving them.** The owner chose the
  merge. The split is weak: the second «Игровая индустрия» also holds «индустрия» and
  «отрасль».
- **Merging parents with one name.** At cut 0.85 it would put «Обновления и бета-тесты»
  into the games parent.
- **A check on parents at every build.** A small database has none, and that is right.
- **Only keywords with no group as filters.** «релиз» and «обновление» could never
  narrow, and under half of the «ИИ» items could be reached.
- **Countries and actions from keywords alone.** «ИИ» + «россия» would find one Russian
  item in nine.
- **The model always writes the country as a keyword.** It changes rule 10, so the corpus
  runs again, and it repeats `geo`.
- **Hiding a keyword that a field covers.** The field does not cover it: see «китай».
- **The filter function and `item_parents` built now.** Nothing reads them before phase 6,
  and phase 6 has not yet said which items a topic holds.
- **A parent as a row of `keyword_groups`.** A group row with no keyword would break what
  the table means.

### Risks of this step

1. **The judge is paid at nearly every build.** See the cache measurement. Phase 9 chooses
   how often `keywords build` runs with this price in view. A build after every sweep
   would cost about $6 a day at this size.
2. **A parent can come and go.** Nearly every build asks again, and an answer can change.
   Then a digest on that topic gets wider or narrower between builds, and nothing tells
   the reader.
3. **A merge can come and go.** It needs a parent and equal names. A failed judge call, a
   changed answer, or a new name for one of the groups undoes it: on `canon_v6` about 210
   items would then change their main group. Only 39 of 100 groups kept their name prompt
   over one day.
4. **One corpus and one reader.** No label says a parent is right. "Agree" measures the
   order, not the truth. The cut was fitted on the same 25 proposals the run then checks.
5. **The cut is fitted closely.** 0.815 sits between two steps of this one tree. As the
   database grows the tree changes, a proposal can get too wide, and the judge then gives
   no parent at all for it. The judge is the guard, not the cut.
6. **A repeat was not measured.** The trials changed the order, not the day, and the model
   id is floating. The run on `canon_v6` is the first repeat, behind a stop rule.
7. **One endpoint name, three prices.** `google-ai-studio` serves this model at 0.375 /
   1.875, 0.75 / 3.75 and 1.35 / 6.75. The trials did not read which tier answered. The
   price table has the middle row, so the real spend can be up to 1.8 times what
   `llm_calls` and `--max-usd` count. A small call of 2026-10-07 paid the middle row, and
   a run now names a call billed at another (ADR-146).
8. **Thinking is most of the cost.** 67,910 output tokens for 110 small answers. The
   level of thinking is the model's default and is not pinned.
9. **A user's word can land on the group, not on the parent.** «финансы» is a keyword of
   the group «Финансы и экономика». Whether a query means the group or its parent is the
   query parser's question, in phase 8.

---

## What later phases get

- **Step 4 for phase 6.** A topic can select by a parent, by the share of "The parent in
  phase 6". It is tied to keywords, like a topic on a group, because parent numbers change
  at every build. Phase 6 also builds the filters, by the rules of "Filters: the rules,
  built in phase 6".
- **Step 4 for phase 8.** The bot offers the filters of a group or a parent. Whether a
  user's words mean a group or its parent is the query parser's question.
- **Step 4 for phase 9.** The judge is paid at nearly every build, about $0.13 at the size
  of the corpus. The schedule of `keywords build` is chosen with that price in view, and
  nothing may read the group tables while a build runs.
- **Phase 5, clustering of events.** Nothing changes. Whether it leaves out items with no
  group is its own question.
- **Phase 6, digest.** A topic selects items by keywords, by the group that holds given
  keywords, or by name, together with `event_type` and `geo`. It is tied to keywords and
  never to a group number, because numbers change at every build. It sets the share an
  item needs. A topic by name matches the normalized name whatever its kind (ADR-133).
- **Phase 8, bot and admin.** The query parser maps a user's words to keywords by vector,
  with the same instruction and the same centring. The tag-candidate queue shrinks to
  `event_type` and `geo`.
- **Phase 9, operations.** `keywords build` joins the schedule after `embed run`. Its exit
  code is the alarm.

---

## Tables

| Table | Columns | Notes |
|---|---|---|
| `keywords` | `id`, `text` unique, `embedding` vector(1024), `embedding_model`, `created_at` | The vector is kept under its label, as `news` keeps its own |
| `news_keywords` | `news_id`, `keyword_id`, `idx` | Key: item and keyword. `idx` is the place in the item. Deleted with the item. An index on `keyword_id` |
| `keyword_groups` | `id`, `label_ru`, `keyword_count`, `item_count`, `created_at`, `parent_id` | Replaced whole by every build. `parent_id` is null for a group with no parent |
| `keyword_group_members` | `keyword_id`, `group_id`, `from_head` | Key: the keyword, so one group per keyword. `from_head` is false for a keyword that joined |
| `keyword_parents` | `id`, `label_ru`, `group_count`, `item_count`, `created_at` | Replaced whole by every build |

`db/models.py` declares them and migrations create them in the live database (ADR-056).
The first two come with step 1, the next two with step 2. `keyword_parents` and
`parent_id` come with step 4, in migration `0009`.

---

## Settings

`configs/keywords.yaml`:

```yaml
max_per_item: 15
vector_instruction: "Instruct: Given a topic keyword of a news item, retrieve keywords that name the same topic area\nQuery: "
groups:
  min_items: 3        # fixed
  min_keywords: 3     # fixed
  attach: 0.40        # fixed; from the trial of 2026-10-06
  cut: 0.80           # from the trial of 2026-10-06; replaced by the sweep on canon_v6
checks:
  min_items_with_group: 0.85
  max_main_group_share: 0.40
  min_groups: 8
parents:
  cut: 0.815          # step 4; must be above groups.cut
  judge_keywords: 10  # fixed
```

`configs/models.yaml` gains the stage `group_namer`: the canonicalizer's model and
endpoint, temperature 0, reasoning off, structured outputs, 100 output tokens, 60 seconds.
Step 4 adds the stage `group_judge` and the price row of its model; see "The judge".

`scikit-learn` is named in the `embed` extra. It is installed there today as a dependency
of `sentence-transformers`. It is imported inside the one function that clusters, and the
embedder's `embed` gains an optional instruction.

---

## Errors and edge cases

| Situation | Behaviour |
|---|---|
| The model returns no keyword for an item | The item is kept and counted. It has no group |
| The model returns 40 keywords | The first 15 are kept, the rest counted |
| A keyword is a name of the same item | Dropped and counted, for the kinds `company`, `product`, `person` |
| A word of a keyword mixes Latin and Russian letters | ADR-143: repaired by the letter table. Still mixed after that: dropped and counted |
| All keywords of an item are Latin, and the post is Russian | One second call for the post. If that answer does not win, the item stays as written and is counted |
| The second call dies at the token cap | The first answer is stored. The run counts the failed second call (ADR-124) |
| The second model writes 19 keywords with names among them | The same code applies: names are dropped, the first 15 stay |
| An old item has no keywords | It has no group until its post is canonicalized again |
| A keyword loses its last item | It stays until the next build deletes it |
| The head has fewer than two keywords | No groups. The checks fail and the exit code is 1 |
| A naming call fails | The group has no name. The build counts it, exits 1, and the next build asks again |
| The dollar ceiling is reached | The build stops with exit code 1. The groups are written; some have no name |
| The `embed` extra is missing and a keyword needs a vector | One line that names `uv sync --extra embed`, exit code 1 |
| The instruction or the embedding model changes | The label changes, and the next build embeds every keyword again |
| One word with two meanings («игры», «модель») | One keyword, one vector, one group. Not solved here |

---

## Testing

No test calls a real model. The fake provider serves fixture answers. The fake embedder
returns vectors a fixture sets by hand, so each test chooses its similarities.

**Step 1.** The normal form, with `c++`, `c#` and `#ии`; each drop rule with its counter;
a keyword equal to a name of kind `other` survives; the cap keeps the first 15; an item
with no keyword is kept. The write and the cascade. Keywords in the export in stored
order. Replay is free and byte-identical. The system prompt holds rule 10 and no Cyrillic
letter, and names no old axis. The schema requires `entities` and `keywords`, sets no
limit on them, and rejects an answer that names `domain`. Latin-only keywords on a Russian
post start exactly one second call; a post with no Russian starts none; a second answer
with Latin-only keywords does not win; three reasons on one post still start one call. The
pass output prints the new numbers.

**Mixed words (ADR-143).** The repair in both directions, «cвязь» and `drаm`; `s` and `l`
swapped in a word that is mostly Russian, and never the other way; a letter outside the
table stays, and the keyword is dropped and counted; equal counts of the two scripts swap
nothing; «ai-агенты» and «3d-печать» come out unchanged; a repaired keyword equal to an
earlier one is counted as a repeat; a repaired keyword equal to a name of the item is
dropped as a name; the `keyword drops:` line with the two new numbers.

**Step 2.** A keyword with no item is deleted. Only keywords with no vector under the
label are embedded, with the instruction passed on. The stored vector is not centred.
Head keywords with near vectors form a group; a cluster of two forms none. A rare keyword
near a centre joins it, a far one stays out, and the order of the keywords does not change
the result. A second build of the same data gives the same groups and asks the model
nothing. A changed instruction embeds everything again. A name is asked once per list of
15 words. A failed naming call leaves the name empty and gives exit code 1. Each check
fails where it should, and a failed check gives exit code 1 with the groups written. The
function returns the two counts and the main group, with the tie rule. `--sweep` writes no
row and asks nothing.

**The real model,** on request only (`uv run pytest -m model`, ADR-104): with the
instruction and the centring, two words of one area are nearer than two words of different
areas.

**Step 3.** The migrations agree with the models. After the upgrade no row of the two
axes is left, and the downgrade brings the two axes back, empty.

---

## Decisions this changes

| Decision | What changes |
|---|---|
| ADR-018, four facet axes | Two axes remain. Keywords and groups replace `domain` and `industry`. Its rejected "flat tag list" comes back as the keyword layer, with groups above it |
| ADR-019, confidence per assignment | For subjects, the share of an item's keywords in a group replaces it. It stays for `event_type` and `geo` |
| ADR-020, only an admin grows the vocabulary | Ends for subjects. Stays for `event_type` and `geo` |
| ADR-021, near-duplicate check and backfill | Not needed for subjects: nothing is promoted, and the join replaces the backfill |
| ADR-064, unknown `domain` becomes `other` | Ends with the axis. An item with no fitting subject has no group. The fallbacks of `event_type` and `geo` stay |
| ADR-110, the language check | Gains a twin for keywords |
| ADR-004, LLMs at four stages | One small stage joins, `group_namer`. It is still a pipeline. Step 4 adds `group_judge`, on a sixth model and a new vendor |
| ADR-129, groups built from nothing | Step 4: two groups with one name under one parent are merged, where the build only reported them. The written groups now depend on the judge's answers too. The group tables gain parents |

---

## Risks

1. **The trials are small.** Every number above comes from 100 to 400 posts. The corpus
   run and the owner's look are the real test, and each has stop rules.
2. **About 5% of keywords are not supported by the text,** by the second model's opinion,
   and a short item is filled up to five. One stray keyword gives an item a weak link to a
   wrong group. The share of keywords is the only guard, and phase 6 has to set it.
3. **Keywords change with the prompt.** Half or more of the texts change when the prompt
   does. Groups absorb most of it, but a quarter to a third of posts change their main
   group. A change of the keyword rule is therefore never small.
4. **The second model handles the rule badly.** It wrote up to 19 keywords with names
   among them, and 3 of 10 calls died at the token cap. If that holds on the corpus, fewer
   bad quotes are repaired than in `canon_v5`. Two stop rules watch it: failed second
   calls and the verified share.
5. **Groups follow shared letters in places.** «камеры» sat with «кино» in one trial. A
   word with two meanings has one place.
6. **Group numbers change, and names can.** A name is kept only while the group's 15 most
   used words stay the same. Phase 6 must tie a topic to keywords.
7. **The groups are not shown to be better than single keywords on the old areas.** The
   topic test in the owner's file is the only check of the real purpose before the old
   axes are deleted.
8. **Nobody can fix one group by hand.** That is the owner's choice. A bad group stays
   until the settings change or phase 8 gives tools.
9. **The head only grows.** Memory and the meaning of "at least three items" both change
   with size. Nothing measures that before the database is ten times the corpus.

---

## Rejected

- **A fixed wide list kept by hand,** and **groups set once by the owner.** The owner
  rejected hand work on the vocabulary.
- **Keywords written by the embedding model.** Measured: pieces of the sentence.
- **Groups for an item from its sentence vector.** Measured: 48.5% agreement with the main
  model.
- **Merging keywords with one meaning** (ADR-132). Vectors find two forms of one word and
  not real synonyms, and nothing reads a merged keyword: two forms sit in one group.
- **A second group for one keyword.** Nothing reads it, and it swells every group. An item
  still lands in several groups through its several keywords.
- **Groups that keep their number between builds, and builds that add to the last one.**
  A group that only grows can swallow the rest, the result depends on its past, and
  nothing reads a group number before phase 6.
- **The old axes kept in the prompt until the owner's look.** Measured: broken answers,
  and keywords that change again when the axes leave.
- **A bar on F1 against the old areas.** One keyword reaches it alone.
- **"At least five", no number, and a range** as the wording of the count. See the tables
  above.
- **Narrow words first.** The cap would cut the wide words.
- **Limits in the schema.** One keyword too many would lose a whole post.
- **A dictionary-form library in code.** A phrase reduced word by word stops agreeing
  («языковой модель»).
- **A model run over old posts when the groups change.** The join makes it unnecessary.
- **Merging names stored under two kinds** (ADR-133). It can join two different things,
  and a topic by name can match the normalized name with no merge.

---

## Out of scope

No topic catalogue and no change to `topics`. No query parser. No admin tools for groups.
No schedule. No groups inside groups in steps 1 to 3; step 4 adds one level of parents. No
change to the clustering of events (phase 5). No
change to `event_type` and `geo`. No change to the channel list. No keywords for the 13
channels of the live database that are not canonicalized.
