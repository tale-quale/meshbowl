# Keywords and groups

Phase 3 rework. Where a news item gets its subjects.

**Status, 2026-10-06:** confirmed by the owner after a design review. Step 1 is built, and
the corpus run `canon_v6` passed its stop rules. Step 2, `keywords build`, is built. It gave
100 groups on `canon_v6`, and no stop rule fired. The owner read
`eval/groups/canon_v6_2026-10-06.md` and said yes on 2026-10-06, with three notes that
`TODO.md ## Discovered` holds. Step 3 is not built yet. The
decisions are ADR-125 to ADR-133 in `decision-log.md`. This file is the design.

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
   curly double quotes added. `+` and `#` at the end stay: `c++`, `c#`.
2. **Empty or long.** An empty keyword is dropped. One over 64 characters is dropped and
   counted.
3. **Repeats.** The first place wins.
4. **Names.** A keyword equal to a name of the same item of kind `company`, `product` or
   `person` is dropped and counted. Both sides are compared in the normal form of step 1.
   A name of kind `other` drops nothing: the model files words like «ИИ» there.
5. **The cap.** The first 15 are kept and the rest counted. This guards against a broken
   answer. The prompt names no such limit.

An item with no keyword left is kept and counted.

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
- The rows of the old axes stay in every database for now. Nothing new is written to
  them. Step 3 deletes them.

**Built, 2026-10-06.** The pass output of `canon run`, with numbers that show the format
only:

```
1836 post(s): 1836 called, 0 cached, 1571 items (0.86 per post)
keywords: 6.11 per item, 3 items with none; fragment mismatches: 2 (99.9% verified); dropped entities: 0
second try: 107 posts (3 for language, 5 for keywords), 104 accepted; 1 sentence still not Russian, 2 items left with Latin keywords only
schema total: 1571 items, 100.0% verified, 6.08 keywords per item
```

- "Keywords per item" counts the keywords as stored, after the drops.
- Every drop rule has its own counter in the report of the run: empty, over 64 characters,
  repeat, name, past the first 15. The counters are not printed. The keywords the model
  wrote are the stored ones plus the five counters.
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
again. Two groups can get one name. The build reports that and changes nothing.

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

The numbers show the format only.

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
- **The tests of the build need `scikit-learn`.** Without the `embed` extra the test module
  is skipped, and the skip names the command that installs it.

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

---

## What later phases get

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
| `keyword_groups` | `id`, `label_ru`, `keyword_count`, `item_count`, `created_at` | Replaced whole by every build |
| `keyword_group_members` | `keyword_id`, `group_id`, `from_head` | Key: the keyword, so one group per keyword. `from_head` is false for a keyword that joined |

`db/models.py` declares them and migrations create them in the live database (ADR-056).
The first two come with step 1, the other two with step 2.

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
```

`configs/models.yaml` gains the stage `group_namer`: the canonicalizer's model and
endpoint, temperature 0, reasoning off, structured outputs, 100 output tokens, 60 seconds.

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
| ADR-004, LLMs at four stages | One small stage joins, `group_namer`. It is still a pipeline |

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
No schedule. No groups inside groups. No change to the clustering of events (phase 5). No
change to `event_type` and `geo`. No change to the channel list. No keywords for the 13
channels of the live database that are not canonicalized.
