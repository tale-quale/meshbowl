# The second snapshot and round 4

Phase 5. A second frozen snapshot right after the first one, one schema of 33 days built
from both, and a fourth round of labels drawn from it for the story study.

**Status, 2026-10-18:** round 4 is labelled and read; see "The reading of round 4". Designed 2026-10-17 with the owner, confirmed, and reviewed. The decisions
are ADR-201 and ADR-202 in `decision-log.md`; ADR-203 holds the objections of the review
and their outcome. It is step 3a of "The order of the work" of `stories-and-events.md`,
between round 3 and the brainstorming of the story prompt.

---

## Why this exists

The story study of `stories-and-events.md` needs pairs of the same story and another
event: `s` labels. Round 3 gave 4 of 139, and none of them is under 0.42. With 4 labels a
judge that finds 4 of 4 has a 95% interval of 51% to 100% (`TODO.md`, round 3 entry). The
study cannot tell a good story judge from a bad one, and cannot tell the floors of
`story_floor` apart.

Two causes:

- **The window is short.** 14 days hold few stories with two events. This is a reason,
  not a measurement: labels inside one window cannot show what came after it. What the
  second window surely adds is pairs up to 10 days apart across the boundary, such as a
  post of 2026-09-22 against one of 2026-10-01 (`max_gap_days`, Risk 4).
- **Round 3 drew mostly low pairs.** Measured on `eval/gold/pairs.jsonl`: it was one
  stratum by the sha256 order, and the pairs of a schema are many more at low similarity,
  so 68 of its 100 fresh pairs were at 0.40. Story pairs there are rare.

The labels of all rounds by similarity, `story` and `s` counted together:

| Similarity | story pairs | different pairs | story share |
|---|---|---|---|
| under 0.50 | 1 | 85 | about 1 in 90 |
| 0.50 to 0.60 | 8 | 48 | about 1 in 7 |
| 0.60 or more | 33 | 41 | about 4 in 9 |

The `same` pairs are left out of the table. Round 3 relabelled 39 pairs, so a pair can be
counted twice; the shares are rough.

The last answer of each pair from 0.40 up to 0.70, by band and by whether its two items are
in one event of `canon_v6` (read 2026-10-17 with a throwaway script, no model call):

| Band | Two events: `s` / all | One event: `s` / all |
|---|---|---|
| 0.40 and 0.45 | 1 / 85 | 0 / 0 |
| 0.50 | 1 / 11 | 0 / 0 |
| 0.55 | 6 / 26 | 1 / 3 |
| 0.60 | 8 / 25 | 1 / 4 |
| 0.65 | 3 / 9 | 0 / 7 |

Of the pairs from 0.40 up to 0.70 of two channels with no label, 203 of 22,454 are in one
event; at 0.60 to 0.70, 166 of 723. The labelled pairs inside one event are almost all `y`
(12 of 14). The story question runs only for an item that no event took (ADR-200), so a
pair inside one event says nothing about the story judge.

Age alone is not a reason. The corpus is frozen on purpose (`frozen-corpus.md`), and old
news measures as well as new news.

---

## What is built and run

### 1. The capture

```
meshbowl corpus capture --from 2026-09-28 --to 2026-10-16
```

Snapshot `2026-09-28_2026-10-16`: 19 complete UTC days, the 14 channels of
`configs/channels.yaml`, the backfill rate of 1 request per 5 seconds, the token bucket,
the breaker and the daily budget, as the first capture. Nothing in `corpus capture`
changes.

Expected from the first capture (ADR-062): about 11.7 pages and 131 posts a day, so about
220 pages, about 2,500 posts, about 25 minutes. The daily budget is 5,000 requests.
`corpus verify` must pass on it. `posts.jsonl` and `manifest.json` are committed, `raw/`
is not (ADR-052).

The live database holds nothing newer to reuse. Its sweeps stopped on 2026-09-28, and on
2026-10-05 for `yandex` and `kod_ru`, because no sweep was run after the live checks of
earlier phases (read 2026-10-17).

### 2. The schema `canon_v7`

Both snapshots go into one new scratch schema, built with the commands `canon_v6` was
built with:

1. `corpus load 2026-09-14_2026-09-27 --schema canon_v7`, then
   `corpus load 2026-09-28_2026-10-16 --schema canon_v7`.
2. `facets seed --schema canon_v7`.
3. `canon run --schema canon_v7 --dry-run` first. The posts of the first window must come
   from the cache: the dry run may price only the posts of the second window. **Stop and
   report** if it prices more than those.
4. `canon run --schema canon_v7` under a ceiling of `--max-usd 0.50`.
5. **The items are checked before anything else is paid.** Every `content_sha256` of
   `canon_v6.news` must be in `canon_v7.news`. **Stop and report** any that is missing,
   with its post: only the canonicalization is spent then. A cache hit alone does not prove
   this, because code after the answer can change an item (ADR-143).
6. `embed run --schema canon_v7`.
7. `cluster build --schema canon_v7 --dry-run`, then the build under a ceiling of twice
   the dry run's estimate, with the owner's values of ADR-191 and the bridge merge
   (ADR-199), the story stage empty. With `PYTHONUTF8=1`, as the bridge replay
   (`TODO.md`, the `UnicodeEncodeError` entry).

`canon_v6` and the first snapshot are not changed. `keywords build` is not run on
`canon_v7`: clustering does not read groups, and a build would give a file the owner has
to read.

The key check of `CLAUDE.md` prints `8c8` before any command that calls a model.

**The labels must survive.** A label names its two items by content hash (ADR-038). After
the embedding, every pair of `eval/gold/pairs.jsonl` must find both items in `canon_v7`:
the count of labels "with an item that is not in the schema" is 0. **Stop and report** any
label that is lost. The count is 0 on `canon_v6` today: all 220 labels of rounds 1 and 2
find their items (read 2026-10-17). So a loss in `canon_v7` is one that `canon_v7` made.

The vectors are made again. They can differ very slightly from those of `canon_v6`
(ADR-103), so the similarity of a label can move in its last digits.

### 3. The file for the owner

`eval/clusters/canon_v7_<date>.md`, written by a throwaway script that is not committed,
as the files before it. For information: round 4 does not wait for it.

- Part 1: the printed report of the build, and the cost summed from `llm_calls` of
  `canon_v7` from the start of the run.
- Part 2: the first window against `canon_v6`. The items of the first window are settled
  first, in the same order, so their events should match the bridge replay of 2026-10-17.
  They can differ where an item of the second window bridges two events of the first, and
  where a vector moved. The part counts the events of the first window that are the same,
  split and joined, and lists each one that is not the same.
- Part 3: the 20 largest events that hold items of both windows, with their items by
  channel, date and sentence.

### 4. Round 4 of labels

`cluster sample --round 4 --schema canon_v7`, then `cluster label`.

- Pairs of two channels from 0.40 up to 0.70, as round 3: 0.40 is in, 0.70 is out. Inside
  `max_gap_days` (10), as every round.
- No pair with a label of any round.
- **Only pairs whose two items are in two different events** of `canon_v7` after its
  build. A pair inside one event is the event stage's answer, not a story question (see
  the second table above).
- Six strata by band, each in the sha256 order of the round:

  | Band | Pairs |
  |---|---|
  | 0.40 | 10 |
  | 0.45 | 10 |
  | 0.50 | 45 |
  | 0.55 | 45 |
  | 0.60 | 45 |
  | 0.65 | 45 |

  200 in all. The low bands are small because round 3 already holds 84 fresh pairs at 0.40
  to 0.50. A band with fewer pairs gives all it has, and no other band fills its place: the
  output names the band and its count.
- The guide of round 3: `y` the same happening, `s` the same story and another event, `n`
  another story. `cluster label` shows it once, before the first pair of round 4.
- Each answer is a line with `round: 4`. The sample file is
  `eval/gold/pairs_round4.sample.jsonl`, never overwritten.
- `cluster label` mixes the strata in its own order (`label_order`), so no band comes
  last. `q` stops at any pair, and the next run starts at the first pair with no answer.
- About two hours of the owner's time, in one sitting or several.

**How round 4 was built (2026-10-18).** An item with no event is in no pair of round 4,
as it cannot be shown to be in two events; after a build every item has one. The guide
is shown once before the first open pair of each story round, so once for round 4 when
round 3 is fully labelled. Its text is the guide of round 3, word for word.

The guess for the `s` labels comes from the two-event shares above, not from a
measurement: about 40, almost all at 0.55 to 0.70. The pairs of the earlier rounds were
drawn another way, so the fresh pairs of round 4 can give fewer.

**After the labels.** The `CHANGELOG.md` entry gives the count of `y`, `s` and `n` per band,
each with its 95% interval (`wilson`, ADR-165). There is no fixed bar. The owner reads the
count and decides: go on to step 4, or label more.

### 5. What later steps read

- The story study (step 5 of `stories-and-events.md`) reads the lines of rounds 3 and 4. A
  round-4 pair is never in round 3. A pair can have two lines of round 4, a step back or a
  correction of ADR-205 and ADR-206; the last line wins (`last_answers`). It prints its rates
  per band and per round, never one rate over both rounds: the two rounds were drawn in
  different shapes, from different schemas.
- Step 6 replays `canon_v7`, not `canon_v6`.
- The event study keeps reading rounds 1 and 2 only. The `## Discovered` entry on the `y`
  labels of round 3 stays open, and now covers round 4 too.

---

## Cost and time

On the measured rates of `canon_v6` (ADR-062, the `canon_v4` second calls, the bridge
replay):

| Step | Money | Time |
|---|---|---|
| Capture | 0 | about 25 minutes |
| `canon run`, about 2,500 new posts | about $0.25 | about 40 minutes |
| `embed run`, about 3,700 items | 0 | minutes, local |
| `cluster build`, about 850 to 1,250 new questions | about $0.20 | about 45 minutes |
| `cluster sample`, about 3,700 items in memory | 0 | seconds, about 55 MB |
| Round 4 | 0 | about two hours of the owner |

Under $1 in all, and 2 to 2.5 hours of machine time. The capture uses about 220 of the
5,000 requests of a day. No model stage is added or changed, so the cost of the product at
a million posts a month (ADR-189) does not change.

---

## Errors and edge cases

| Situation | What happens |
|---|---|
| The breaker or the budget stops the capture | The capture resumes from its manifest (ADR-054) |
| A channel stops early (throttle, cursor stuck, zero posts) | Its stop is in the manifest and `finished_at` stays null (ADR-061); resume, and report a channel that still stops |
| The dry run prices old posts | Stop and report; nothing is paid |
| An item of `canon_v6` is missing after `canon run` | Stop and report; nothing more is paid |
| A label loses an item | Stop and report the labels; round 4 is not drawn |
| A ceiling stops `canon run` or the build | Run again; the cache keeps what was paid |
| A band has fewer pairs than its quota | It gives all it has; the output says so |
| A post of the first window was edited or deleted since | Nothing: the first snapshot is frozen, and its posts are read from `posts.jsonl` |

---

## Testing

The code that changes is the sampler and the labeller. Every test uses pairs made by hand.

- `cluster sample --round 4` draws each band in the sha256 order of round 4 and up to its
  quota; a band short of pairs gives what it has and the others give no more; a pair
  labelled in any round is not drawn; a pair of one channel is not drawn; a pair whose two
  items are in one event is not drawn; 0.40 is in and 0.70 is out; the file is not
  overwritten
- `cluster label` shows the guide once before the first pair of round 4, and writes
  `round: 4`
- the gold reader counts rounds 3 and 4 as story rounds
- `corpus load` of two snapshots into one schema: the posts of both are there once each, a
  second load of either changes no row, and `facets seed` after both changes no row

Capture, canonicalize, embed and build are not changed, and their tests stand.

---

## Risks

1. **Round 4 can still come back thin.** The guess of `s` labels is a share of earlier
   rounds by band, not a measurement. Checked against `eval/gold/pairs.jsonl` and the
   events of `canon_v6`. The count is reported after the labels, and the owner decides.
2. **Old items can change.** A post of the first window with another answer gives another
   item, and its labels are lost. The dry run and the check after `canon run` catch it
   before anything more is paid. Checked in the commits since `canon_v6`: the
   canonicalizer changed by code after the answer (ADR-143) and by comments, and
   `configs/facets.yaml` by four lines (ADR-131). Whether a prompt moved is not read from
   them; the dry run and the check are the proof.
3. **The first window can settle a little differently.** Part 2 of the file shows it. It is
   reported, and nothing stops on it.
4. **Story pairs far apart are not labelled.** Every round reads pairs at most 10 days
   apart, and so does round 4. A story with events three weeks apart gives no pair.

---

## Out of scope

New channels. A third snapshot or a schedule (phase 9). `keywords build` on `canon_v7`.
The story stage, its prompt and its study (steps 4 to 6 of `stories-and-events.md`). Any
change to `t_high`, `t_low`, the arbiter or the bridge merge. Labels of pairs inside one
event. Early ranker samples: the new snapshot holds one late sample per post, as the first
(ADR-159).

---

## The reading of round 4 (ADR-205 to ADR-208)

**Status, 2026-10-18:** round 4 is labelled, 200 pairs, and read with the owner. This
section holds what the owner decided from it. Step 4 of `stories-and-events.md` comes next.
Built 2026-10-18: the three corrections, the guide, the other items of a post and the
Yandex list of 24 pairs.

### The labels as the owner gave them

The last answer of each pair (`last_answers`), by band:

| Band | `y` | `s` | `n` | `u` |
|---|---|---|---|---|
| 0.40 | 0 | 1 | 9 | 0 |
| 0.45 | 0 | 0 | 10 | 0 |
| 0.50 | 0 | 5 | 40 | 0 |
| 0.55 | 1 | 5 | 39 | 0 |
| 0.60 | 2 | 7 | 36 | 0 |
| 0.65 | 9 | 16 | 18 | 2 |

34 `s` in all, against the guess of about 40. About 22 of them are one story: the attacks on
the data centres of Yandex in Sasovo (night of 7 to 8 October), Kaluga (9 October) and
Vladimir (11 October), and the outages after them. The other 12 come from about 10
stories: GTA VI, Claude Sonnet 5.5, Resident Evil, Kanye West, Steel Ball Run, Minecraft,
Xbox DNS, Nvidia Spark, T-Bank and Anthropic.

The `y` pairs are two items of one happening that the event stage of `canon_v7` put in two
events. That is a fact about the event stage, and goes to its `## Discovered` entry.

### Two rules of a story (ADR-205, ADR-206)

The owner's notes from the labelling raised two questions of the guide.

**A chain of attacks on one target over a few days, with its effects, is one story; each
attack is an event (ADR-205).** The guide said "another instance of the subject is another
story". Read strictly, each of the three attacks is a story of its own. The owner applied
that reading to two pairs, Kaluga against Vladimir, and labelled them `n`, while similar
pairs got `s`: Kaluga against "complaints about Yandex Go", Kaluga against "Pirogov: the
money is safe", Kaluga against "data moved to Selectel". Many items about the effects
("Pay is down", "services are coming back") do not name the attack that caused them, so
under the strict reading neither the owner nor a model can place them. A topic such as
"war" is not a story: the keyword groups and their parents are the level above stories
(ADR-125 to ADR-133), and no new layer is added.

One target is one company or one organisation: the three sites of Yandex are one target.
"A few days" has no number here; step 4 sets the words of the story prompt, and with them
the limit (ADR-208, objection 3).

The rule has a limit that the labels show (ADR-208, objection 4). In 9 of the 24 pairs of
the Yandex list below, one sentence is an effect that names no cause, such as "users
complained about outages of Yandex Go, then it was fixed". The owner labelled them `s`
from what they knew of those days; a judge that reads the two sentences only can answer
"no" in good faith. The labels stay. The second print of the story study, without the
list, shows what this limit does to a rate.

**A label judges the two sentences shown, never the rest of the post (ADR-206).** The
event and story stages compare items, never posts. The owner's three notes:

- 5G (`concertzaal/18715` against `kod_ru/27720`): the `kod_ru` post holds three items;
  the pair shows the one that matches. `y` stands under both readings.
- Silent Hill (`provod/23476` against `whackdoor/31579`): the `whackdoor` item is one
  sentence with two news, the leak and the score of 81. Both sentences name the score, so
  `y` stands. An item that holds two news is the event-stage entry of `## Discovered`.
- Control Resonant (`remedia/23379` item 0 against `provod/23534` item 1): the leak
  against the score of 84. Two happenings of one game, so `s`; the owner had labelled
  `y`, reading the whole `provod` post, whose item 0 is the leak. That item 0 is in the
  event of `remedia/23379` (event 7641 of `canon_v7`), so the event stage was right.

### What is built and run

1. **Three corrected lines** are appended to `eval/gold/pairs.jsonl`, with `round: 4` and
   `label: story`, the fields of their sample line, and a `labelled_at` of the day they are
   written. The last line of a pair wins (`last_answers`), as with a step back. The pairs,
   by post and item index:
   - `yandex/5900` item 1 against `kod_ru/28046` item 0 (was `different`, ADR-205)
   - `technomotel/24133` item 0 against `remedia/23698` item 0 (was `different`, ADR-205)
   - `remedia/23379` item 0 against `provod/23534` item 1 (was `same`, ADR-206)
2. **The guide** (`STORY_GUIDE`) states the two rules, for any later story round:
   - the line "Another version or another instance of the subject is another story" gets
     the exception: `Another version or another instance of the subject is another story,
     except a chain of attacks on one company or organisation over a few days: the attacks
     and their effects are one story, an event per attack.`
   - one more example: `"Drone attack on a Yandex data centre in Kaluga", "another in
     Vladimir", "Yandex Pay is down": one story, an event per attack`
   - `Judge the two sentences only. The other news of the post do not count.`
3. **The other items of a post.** `cluster sample` writes, for each side of a pair, the
   sentences of the other items of its post, in item order. `cluster label` shows them
   under the sentence of that side, marked `not compared`. A sample line without them (the
   files of rounds 1 to 4) shows nothing more. No round is open, so this serves a later
   round only.
4. **The Yandex list.** `eval/gold/story_yandex_attacks.jsonl`, committed: one line per
   pair, `a` and `b`, for every round-4 pair whose last answer is `story` and whose two
   sentences each match `Яндекс|дата-центр|Рунет`. Measured with the three corrections: 24
   pairs, the 22 of the table and the two Kaluga pairs. No `story` pair of round 4 names
   Yandex on one side only, so the words miss none (ADR-208, objection 1). The owner can
   remove a line. The story study of step 5 prints each rate that counts found `s` labels
   twice: over all labels, and without the pairs of the list. A rate over `n` labels is
   printed once, as the list holds no `n` pair. A listed pair is left out only while its
   last answer is `story`; the study prints the count of listed pairs whose last answer is
   no longer `story` (objection 10).
5. **The round 4 item closes.** `CHANGELOG.md` gives `y`, `s` and `n` per band with their
   95% intervals (`wilson`), after the three corrections:

   | Band | `y` | `s` | `n` | `u` |
   |---|---|---|---|---|
   | 0.40 | 0 | 1 | 9 | 0 |
   | 0.45 | 0 | 0 | 10 | 0 |
   | 0.50 | 0 | 5 | 40 | 0 |
   | 0.55 | 1 | 5 | 39 | 0 |
   | 0.60 | 1 | 9 | 35 | 0 |
   | 0.65 | 9 | 17 | 17 | 2 |

   37 `s` in round 4, of which 24 in the Yandex list; round 3 holds 4 more. The two
   rounds are counted apart (section 5).
6. **`stories-and-events.md`** gets both rules in its words of a story and in "The story
   question", where step 4 starts from them. The story prompt of step 4 uses no labelled
   pair as an example, and does not name the attacks on Yandex: the judge is measured on
   those pairs (ADR-208, objection 8).

**Go on (ADR-207).** The owner read the count and chose step 4, the brainstorming of the
story prompt, the merge prompt and how the merge question is measured, with no round 5
now. A round 5 that limits the pairs one story can give stays possible after step 4. There
is no fixed bar, as for round 4 (ADR-202): the owner reads the found rates with and without
the Yandex list, and decides.

### Testing

- `cluster sample` writes the other sentences of each side's post, in item order, and none
  for an item alone in its post
- `cluster label` shows them marked `not compared`, and shows nothing more for a sample
  line without them
- the guide holds the exception and the two new lines
- a pair of round 4 with a corrected line counts once, with its last answer, in the counts
  of the round
- the Yandex list: a test over hand-made lines that the selection takes `story` pairs
  whose two sentences match, and no other

### Risks

1. **Rule 1 makes stories wider.** A war or an outage with no end could grow into one huge
   story. "One company, a few days" limits it; step 4 sets the exact words of the prompt,
   and the `## Discovered` entry on topics that never go quiet covers the rest. Checked
   against the three attacks of 7 to 11 October.
2. **The Yandex list comes from words, not from the owner.** It can catch a pair of
   another story. Checked by reading the 22 `s` pairs it selects before the corrections;
   the file is committed for the owner to read.
3. **Most of the story measurement is one story.** Without the list, round 4 keeps 13 `s`
   labels and round 3 keeps 4. A judge that finds all 13 of round 4 has a 95% interval of
   about 77% to 100%; all 4 of round 3, about 51% to 100% (ADR-208, objection 6). The two
   prints show how much the one story moves each found rate.

### The review (ADR-208)

Reviewed 2026-10-18, after the owner confirmed, verdict REVISE; the owner accepted every
outcome. Rejected by measurement: the list misses Yandex pairs (1: no `story` pair names
Yandex on one side only), and other labels break the new rules (5: every `n` pair with
Yandex in both sentences was read, and only the two Kaluga pairs are about the attacks;
every `y` and `u` pair was read, and none is like the Control pair). Accepted as fixes of
this file: the guide states the rule and its exception (2); one target is one company or
organisation, and step 4 sets the days (3); the limit of 9 pairs whose effect names no
cause (4); the rounds counted apart (6); found rates printed twice, no fixed bar (7); no
labelled pair in the story prompt (8); two lines of one round-4 pair (9); a listed pair
that is no longer `story` (10).
