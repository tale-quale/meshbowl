# Stories and events

Phase 5. Clusters that grow: a new item joins an event that exists, or starts one, and
every event belongs to a story.

**Status, 2026-10-15:** designed with the owner, confirmed, and reviewed. The decisions are
ADR-192 to ADR-196 in `decision-log.md`; ADR-197 holds the objections of the review and
their outcome. Step 1 of "The order of the work" is built: migration `0014`, `cluster add`,
`cluster build` as a replay, closing, and the report, with the story question and the
monthly check off (see "How step 1 was built"). Two parts wait for their own brainstorming
(`TODO.md`, `## Discovered`): the story and merge prompts, and topics that never go quiet.

**2026-10-16:** step 2, the event trial, is read (ADR-198 to ADR-200). It adds one step, the
bridge merge (ADR-199), which is step 2a of "The order of the work".

**2026-10-17:** step 2a is built and replayed on `canon_v6` (see "How the bridge merge was
built"). The owner read the file `eval/clusters/canon_v6_bridge_2026-10-17.md` the same
day (its part 7); the bridge merge is not changed. The owner labelled round 3 the same day,
so step 3 is done. Round 3 gave 4 `s` labels, so the owner chose a second snapshot and a
round 4 the same day: step 3a, designed in `second-snapshot.md` (ADR-201 to ADR-203).

**2026-10-18:** round 4 is read (ADR-205 to ADR-208), and step 4 is designed with the owner
(ADR-209 to ADR-212): the story prompt, and the monthly check asking the story question.
On 2026-10-19 the owner rejected that prompt as made for this corpus; it is written again
from scratch in general words (ADR-213 to ADR-215).

This file replaces three parts of `clustering.md`: "Which items" and "Running it again"
(a build from nothing, ADR-168), "Joining" (ADR-170), and the rule that the steps of a
story stay apart (ADR-164). The rest of `clustering.md` stays true: what one happening is,
the signals, the labels, the study, the thresholds and the arbiter prompt. The two-model
arbiter of `two-model-arbiter.md` answers the event question unchanged.

---

## Words used here

| Word | Meaning |
|---|---|
| item | One news event taken from a post, with one vector (`clustering.md`) |
| event | The items that report one happening. It is the cluster of `clustering.md`, and a row of `clusters` |
| story | One subject and everything that develops from it, whoever acts: one or more events. Happenings of one kind aimed at one target are one story (ADR-215). A row of `stories` |
| open story | A story that takes new items. Only the events of open stories are searched by a new item |
| closed story | A story with no new item for `story_close_days` of post time |
| the event question | "Same happening?" Asked of the new item and one item of an event, by the arbiter of `two-model-arbiter.md` |
| the story question | "Same story?" Asked of the new item and a story, by a new stage |
| the merge question | "Same story?" Asked by the monthly check. It is the story question, asked of the new story's closest item against an older story (ADR-209) |
| seed | The first item of an event, by post time |
| centroid | The mean of the vectors of an event's items, normalized to length 1 |
| replay | All items of a schema added again from nothing, in the fixed order |

An item is always in exactly one event, and an event in exactly one story. An item never
sits in a story directly.

---

## Why this exists

`cluster build` compares every item with every item of the schema, in memory
(`TODO.md`, `## Discovered`, phase 5, read 2026-10-14). On `canon_v6`, 1,566 items give
about 2.5 million cells. At 100,000 items the table alone is about 80 GB, and the build
cannot run. The paid checks grow faster than the posts: one happening told by k channels
gives k(k−1)/2 pairs. The owner expects tens of thousands of posts in 10 days and up to a
million a month (ADR-189).

The owner rejected a limit on pairs per item and a limit by days as the fix: they are
crude tools, not a design. The owner's design instead: a new post is compared with the
groups that exist, not with every post. And a group has two levels, so the steps of one
story stay together while each happening keeps its own count of channels.

---

## Measured, 2026-10-15

On `canon_v6`, with the 1,052 clusters the owner accepted on 2026-10-14 (ADR-191) as the
answer. Read with a throwaway script, no model call.

**A new item finds its cluster among the nearest ones.** The items were fed in by post
time. Each item looked only at the clusters made of earlier items.

- 514 items belong to a cluster that already had an earlier item.
- By centroid, the right cluster was the nearest for 96.9% of them, and among the 3
  nearest for 100%.
- By the closest member, 97.9% and 100%.
- 1,051 items start a cluster. For 228 of them the nearest cluster is at 0.60 or more,
  and for 3 at 0.85 or more.
- 744 of the 1,566 items have a cluster at 0.60 or more: they need a merge or a check.
  The build of 2026-10-14 sent 1,685 pairs to the arbiter.

**Partners per item** at 0.60 or more, another post, within 10 days: median 1, 90th
percentile 7, 99th percentile 17, largest 29.

**The labels by similarity**, as the sampler saw it:

| Label | Pairs | Lowest | 10th percentile | Median | Under 0.60 |
|---|---|---|---|---|---|
| `same` | 143 | 0.56 | 0.69 | 0.87 | 2 |
| `story` | 38 | 0.56 | 0.59 | 0.70 | 6 |
| `different` | 39 | 0.44 | 0.55 | 0.60 | 19 |

No sample went under 0.55 for `story`, so where story pairs end is not known.

**A first number for the story question exists** (ADR-181, part 9 of
`eval/clusters/canon_v6_2026-10-14.md`): Jev 1.13 answered "the same story?" on the 220
labels. At 0.7: 4 of 39 `different` wrongly "yes", 24 of 38 `story` found. Its question
defined a story as "one chain of happenings", not by the rule of ADR-194, and the
`different` labels used the old guide (see "The labels of round 3").

pgvector in the container is 0.8.6. It has iterative index scans, so an HNSW search with
a filter keeps its recall.

---

## The shape (ADR-192)

```
story ── event ── item ── post ── channel
  1   ─<   1   ─<   1   >─  1   >─   1
```

- **An event** is one happening, as `clustering.md` defines it (ADR-164, unchanged in
  meaning). The ranker counts its independent channels (ADR-012, ADR-013).
- **A story** is one subject and its direct steps (ADR-194). A leak, the release and a
  later record of one product are one story with three events.
- Two items of one post never share an event. They may share a story: a post can report
  two steps of one subject.

---

## What a new item goes through (ADR-193)

Items are taken in a fixed order: the `published_at` of their post, then the content
hash. An item with no vector under the configured label is skipped and counted, as the
build does today.

1. **Forward.** The item's post forwards a stored post, or forwards the same message as a
   stored post (the `forward` signal of `clustering.md`). When the other post's one item is
   already in an event, the new item joins that event, `join_reason='forward'`. The
   one-post rule still holds.
2. **Search.** The nearest events among the open stories, by the cosine of the item's
   vector and each event's centroid, until they cover `search_width`, 5, different stories.
   So one large event, or one story with many events, cannot fill every place. Events
   that hold the item of a post that shares a link signal with this item's post are
   added, at any similarity (ADR-167).
3. **The event question.** For each candidate event, the item is compared with every item
   of the event, and the closest one is that event's partner.
   - An event that holds an item of the same post is skipped.
   - **Free join.** The partner is of another channel, at most `auto_gap_hours`, 72, apart,
     and at `t_high`, 0.85, or more: the item joins, `join_reason='vector'`. Free joins are
     looked at first, over all candidates, and the closest partner wins. Only when no
     candidate allows a free join does the arbiter step run.
   - **Arbiter.** Otherwise a partner at `t_low`, 0.60, or more, or a partner whose post
     shares a link with the item's post, goes to the arbiter (`two-model-arbiter.md`).
     This includes a very close partner that is over 72 hours apart or of the same
     channel (ADR-169). The candidates are asked in the order of the partner's similarity,
     highest first, and the first "yes" that passes the guard wins. `join_reason` is the
     link kind or `arbiter`, as today.
   - **Chain guard.** When the item is under `t_low` against the event's seed, and the
     seed is not the partner, the arbiter also answers the item against the seed. A "no",
     or no answer, and the item does not join this event. The guard checks arbiter joins
     only, not free joins or forwards, as ADR-170 does today.
   - The pair the arbiter reads is the same pair it was tested on: item 1 is the earlier
     post, the prompt is the one of `clustering.md`, and the cache key does not change.
4. **The story question.** No event took the item. Each story of the search, whose
   closest item is at `story_floor` or more, is asked in the order of that similarity
   (ADR-194). The first "yes" makes the item the seed of a new event in
   that story.
5. **Nothing.** The item is the seed of a new event in a new story. No call.

A story with an event among the candidates is a story of the search even when the event
question said "no" to that event: a "no" means another happening, not another story.

An event stays open as long as its story is open. There is no limit by days inside an
event: the arbiter sees the dates (ADR-195).

After a join, the event's centroid and the story's last post time are updated. Then the
bridge merge can join the item's event with another young event the item also belongs to
(ADR-199, "Two young events that one item bridges become one").

### An item with no answer

A check the item needs has no answer: its call failed, or the dollar ceiling stopped it.
Then the run stops at that item. What came before is written, and the next run starts
from that item. So the order never breaks, and an outage stops the work instead of making
wrong stories. This replaces ADR-173 for this command: there is no share of pairs without
an answer, because no item is settled without its answers.

- **An item that keeps failing.** An item whose needed call failed in 3 runs, one after
  another, becomes the seed of a new event in a new story, and the run goes on. Its row in
  `cluster_failures` (news id, failed runs, last error) stays as its mark, and every report
  lists such items. A replay asks them again. So a text the model always refuses cannot
  stop the pipeline for good.
- **The dollar ceiling** always stops the run. It counts as no failure.
- **A question asked ahead** that no item needed never stops a run, whatever its answer.

### Asking in parallel

Items depend on the items before them, so the order matters. To keep 8 calls in flight
(ADR-191), a run takes the items in chunks. For a chunk it first works out the questions
each item could need, against the events that exist and against the earlier items of the
same chunk, and asks them together. Then it settles the items one by one, in the order,
from those answers, and asks what is still missing at that moment.

- At most `search_width`, 5, questions are asked ahead per item, the closest first. So a
  burst of 200 posts on one happening asks at most 1,000 questions ahead, not k(k−1)/2.
  Most of such a burst joins free anyway.
- The report counts the questions asked ahead and not needed, and the dry run's estimate
  includes them at that rate.

**The result must equal settling the items one at a time.** Asking ahead changes the speed
and may ask a question no item needed, which costs money and changes nothing. A test holds
this.

### Late items

A run sorts its new items, so lateness inside one run does not matter. An item can still
be older than items an earlier run settled: a post crawled late, or the months of old
posts a newly added channel brings.

- **Up to `late_hours`, 24, older** than the newest settled item: settled when it arrives.
  A live run can so differ a little from a replay (Risk 3).
- **More than 24 hours older:** the run replays the schema from the post time of the oldest
  such item, so old items meet the stories of their own time and the monthly checks of
  their months run again. The first version replays the whole schema: the result is the
  same, the answers come from the cache, and only the time differs. Replaying from a date
  is an optimisation for when that time is measured and too long.
- The report says when a run turned into a replay, and why.

---

## Stories over time (ADR-195)

- **Closing.** A story closes when the run reaches an item whose post time is more than
  `story_close_days`, 90, after the story's last post time. Post time, not the clock: so a
  replay closes the same stories at the same points. A closed story leaves the search of
  new items.
- **The monthly check.** After the items of a calendar month (UTC, by post time) are in,
  every story that started in that month is compared with the older stories: closed ones,
  and open ones that started before it. Candidates are the older stories with an item at
  `story_floor` or more against an item of the new story, at most `search_width`, 5, of
  them (ADR-212). The merge question is the story question: the new story's item closest
  to the older story against that story's seed and nearest event (ADR-209, "The question
  of the monthly check"). A "yes" moves the new story's events into the older story. The
  merged story's last post time is the later of the two, and it is open when that time is
  within `story_close_days` of the run's point, so its events return to the search. The
  candidates are asked by similarity, highest first, and the first "yes" wins.
- **It is built switched off.** `merge_stage` is empty until the owner sets it after the
  story study and the replay of step 6 (ADR-209). A wrong merge is the most costly
  mistake of this design and the hardest to undo: a replay asks the same question and gets
  the same saved "yes".
- **What it repairs, and what not.** Comparing with older open stories repairs the case
  where an item close to two stories joined only one of them, when the second story is the
  newer one. Two older stories are never compared with each other again. A story is
  checked once, in the month it starts: a story that starts on the 31st is judged on one
  day of events.
- A replay runs the monthly check at each month boundary, so a live run and a replay agree
  when the items arrived in order.
- **A future test.** When the corpus has 100 or more channels and enough months, measure
  whether a weekly check finds returning stories sooner, and at what cost. The owner asked
  for this note on 2026-10-15. Measure `search_width` again at the same time.
- **Topics that never go quiet.** Two channels post a daily "Bitcoin price" item from a
  template. Each day's item is close to yesterday's, joins free, and the event and its
  story never reach 90 quiet days. So the event grows for years, and the search keeps its
  old events. The owner wants a quarterly forced close and a guard against merging such
  stories in the monthly check, designed in their own brainstorming (`TODO.md`,
  `## Discovered`). Until then the rule holds: an event stays open while its story is
  open.

---

## What the reader sees (ADR-196)

- **The ranker scores events**, each from its own channels (ADR-012, ADR-013). A long story
  does not rank higher for its length.
- **The digest** (phase 6) holds the most hyped events. When two or more of its events
  belong to one story, they become one entry: the strongest event leads, and each other
  event of that story in the digest is one line under it. The places this frees go to the
  next events.
- **The story view** (phase 8, a button of the bot) shows every event of the story, for all
  known time, in time order. The event with the most independent channels is marked.
- Phase 5 stores which story each event belongs to. It builds no digest and no button.

---

## The story question (ADR-194)

**The rule:** a story is one subject and everything that develops from it (ADR-215). The
owner's answers of 2026-10-15 are its examples:

| Chain | Stories |
|---|---|
| "GPT-6 Sol seen in Azure" → "OpenAI released GPT-6 Sol" → "GPT-6 Sol API prices" | One |
| "OpenAI released GPT-6 Sol" → "Anthropic cut its prices in reply" | Two: Anthropic's own prices are another subject (ADR-215) |
| "Apple announced iPhone 18" → "iPhone 18 has battery problems" → "Apple announced iPhone 19" | Two: iPhone 18 (two events), iPhone 19 |
| "Kanye West concert confirmed" → "gone from the site" → "cancelled" | One, three events. Another concert is another story |
| "Sift released in Minecraft" → "Sift set an online record" | One, two events |
| "Drone attack on a Yandex data centre in Kaluga" → "another in Vladimir" → "Yandex Pay is down" | One, an event per attack (ADR-205) |

These examples are cases to check the rule against. The prompt names none of them.

**The rule, in general words** (2026-10-19, ADR-213 to ADR-215; supersedes the "Who acts"
reading of ADR-194):

- **The subject decides, not the actor.** The subject of a story is one specific thing:
  one object, one occurrence, one decision or one situation. The story holds that subject
  and everything that develops from it, whoever acts: plans, rumours and announcements of
  it, what happens to it, what changes in it, what follows from it, and how others judge
  it or decide about it. A critics' score of a game is in the game's story.
- **Another subject is another story:** another instance of the same kind (another
  version, edition, or occurrence planned on its own); a new action of an acting entity on
  its own subject, even as a reply ("Anthropic cut its prices in reply" is a story of
  Anthropic's prices); a subject that only shares an entity, a place or a field.
- **A series is one story.** Happenings of the same kind aimed at the same target, with
  their effects, are one story, an event per happening (ADR-215, the general form of
  ADR-205). The prompt holds no time rule: a story closes after 90 quiet days (ADR-195),
  and that is the only limit (ADR-214).
- **The two sentences only** (ADR-206): the story question and a label judge the
  sentences shown, never the rest of their posts.
- A later time alone never makes another story. The level above stories, "everything
  about Apple", is the keywords and groups of phase 3, not a cluster. A level of ongoing
  situations above stories is a later brainstorming (`TODO.md`, `## Discovered`).

### The story prompt (step 4, ADR-209, ADR-213 to ADR-215)

Written from scratch on 2026-10-19 by the owner's wish: a universal prompt, in general
words, for any set of channels. The first version of 2026-10-18 (ADR-211) listed the kinds
of things this corpus talks about (products, leaks, prices, concerts) and had an exception
for attacks only; the owner rejected it as made for this corpus. This one names no domain,
no real entity and no labelled pair. Its one example uses abstract roles.

The instruction of a chat model, written once and not fitted to the labels:

```
The input is a story and a new news item. A story is a set of news items about one
subject, in time order. Decide whether the new item belongs to this story.

The subject of a story is one specific thing: one object, one occurrence, one decision
or one situation. The story holds that subject and everything that develops from it:
plans, rumours and announcements of it, what happens to it, what changes in it, what
follows from it, and how others judge it or decide about it. It does not matter who
acts, and it does not matter how much time has passed.

The new item belongs to the story when its subject is the same.

The new item is another story when its subject is another one:
- another instance of the same kind: another version, another edition, another
  occurrence that is planned on its own;
- a new action of an acting entity on its own subject, even when it replies to this
  story: when entity B answers entity A by changing something of its own, that change
  is a story of B's subject;
- a subject that only shares an acting entity, a place or a field with this story.
  Sharing them is not enough.

Happenings of the same kind aimed at the same target, such as repeated attacks,
failures or actions against it, are not separate instances: they are one story,
together with their effects, and each happening is its own event in it.

Judge only the sentences given. The other news of their posts do not count. When the
input does not give enough to decide, answer false. Answer in "same_story" with true
or false.
```

A decision model gets the same text with its last two sentences replaced by "When the
input does not give enough to decide, the answer is no. Does the new item belong to this
story?", as the arbiter's instruction is made (`arbiter-candidates.md`).

The input, with no quote: the owner labelled from the sentences, ADR-206 says the
sentences decide, and a quote can carry another news of the post (ADR-211, kept):

```
Story, first event, published 2026-10-01 18:00 UTC:
<canonical sentence of the seed>
Names: <name>, <name>

Story, nearest event, published 2026-10-03 09:10 UTC:
<canonical sentence of the closest item>
Names: <name>

New item, published 2026-10-20 12:00 UTC:
<canonical sentence>
Names: <name>
```

- With one event in the story, the second block is left out.
- "When unsure, answer false": a wrong split costs less than a wrong merge (ADR-017). The
  monthly check does not repair this: it is off, and it asks the same question with the
  same rule (ADR-212).
- The prompt is a new constant. The question of ADR-181 stays as it is, for the probe
  stages of `cluster study`.
- **The guide of `cluster label`** (`STORY_GUIDE`) moves to the same rule for any later
  round: the subject decides, the series rule in place of the attack exception, no days.
- **Abstract words may confuse a cheap judge.** A small model can do better with concrete
  examples. The story study shows it; a poor found rate goes back to the owner with its
  numbers, and examples are not added without the owner.
- **The series rule can grow wide.** A fine, a lawsuit and a protest against one company
  could join if the judge reads them as one kind. "Same kind" is the guard, and the 90-day
  close the time limit. Not measured: Yandex is the only series in the labels.
- **The labels were given under the earlier guide.** An audit of all labelled pairs
  against this rule was read on 2026-10-19 and 45 lines corrected (ADR-216,
  `eval/gold/audit_2026-10-19.md`).

### The question of the monthly check (ADR-209)

The monthly check asks **the story question**, not a question of its own. For a new story
and an older candidate story:

- the new item is the new story's item closest to the older story;
- the story is the older story's seed and its event nearest to that item, shown by its
  item closest to it, as in step 4.

- the older story shows only items published before the new item, so the story stays in
  time order. Its seed is always earlier, so it always has one (ADR-212);
- the floor means the same everywhere: the closest item of the new story against the
  closest item of the older story, never event against event;
- at most `search_width`, 5, candidate stories per new story, the closest first, so the
  check costs at most 5 questions per new story and never grows with the history (ADR-212).

So it is the same prompt and the same input shape, and the story study measures it. A pair
the story question has asked before gets its saved answer and costs nothing. The check
therefore adds something only where the story question never looked: closed stories,
stories outside the search of the seed, and items of the new story other than its seed.

`merge_stage` stays its own switch, off, and can only be set to the stage of the story
question. The file of step 6 lists every merge of the monthly check for the owner. The 33
days of `canon_v7` hold one whole month, September, so the merges are few and all are read.

It sees one item of the new story. A story that returns with a weak first item may stay
unmerged: the check misses merges, the safe side of ADR-017.

**What is not measured** (ADR-212):

- **Closed stories.** A story closes after 90 quiet days, and `canon_v7` has 33 days. So
  neither the labels nor the replay of step 6 hold a story that returns after months, the
  main case of the check. "A later time alone never makes another story" is not tested on
  a gap of months.
- **The rate of wrong "yes" at scale.** 0 wrong of about 300 `n` labels still has a 95%
  interval up to about 1%. At a million posts a month, with about half the items starting
  a story and up to 5 questions each, 1% is thousands of wrong merges a month, and a wrong
  merge has no exit (Risk 7). The study prints the interval; the owner decides.
- **Long stories.** In the study the story is one event of the trial, its seed close in
  time. In a real run the story's seed can be weeks back. Only the replay of step 6 shows
  such inputs, and the owner's reading of its file is the check.

**A whole-story merge prompt is for later.** It would show up to 5 events of each story,
and needs labels on pairs of stories, which need many months of stories. Rejected now,
kept as a future step (ADR-209).

**The review (ADR-212).** Reviewed 2026-10-18, after the owner confirmed, verdict REVISE;
the owner accepted every outcome on 2026-10-19. Changes of the design: at most 5
candidate stories (3); the older story shown in time order (4); the floor item against
item (5); the 7 days counted from the latest item shown (6, made moot by ADR-214). Fixes of this file: closed
stories not measured (1); the wrong "yes" at scale (2); the study shows short stories (9);
the check does not repair "when unsure, false" (11). Rejected: the exception is too wide
(7: a fine is not an attack, and ADR-205 is about the target, whoever attacks); the
made-up examples copy the shapes of labelled pairs (8: the shapes are the owner's rules of
ADR-194, older than the labels, and the study prints its found rates without the Yandex
list); a later "yes" after an earlier "no" (10: at the month's end the story holds more
events, which is why the check runs then).

**Its stage and floor.** `story_judge` in `configs/models.yaml`, and `story_floor` in
`configs/clustering.yaml`. Both are set by the owner after a study, as `t_high`, `t_low`
and the arbiter were (ADR-172). Until then they are empty, and a run with an empty
`story_judge` asks no story question: each new event is its own story. That mode is the
first trial (see "The order of the work").

### The labels of round 3

The 220 labels cannot measure the story question. They stop at 0.55, and the old guide
said "the same company or product and another event: `n`". Under ADR-194, iPhone 18 and its
battery problems are that kind of `n`, and one story.

- **Round 3**: about 100 pairs of two channels from 0.40 to 0.70, with no labelled pair
  among them, drawn as rounds 1 and 2 are (`clustering.md`).
- **The 39 `different` pairs** are shown again under the new guide. The new answer is a new
  line with `round: 3`; the label of an earlier round stays for the event study, and the
  story study reads the round-3 line.
- **The new guide**: `y` the same happening; `s` the same story, another event; `n` another
  story. With the rule and the five examples above.
- About an hour of the owner's time.
- **Built 2026-10-15** (`sample_round3`, `label_pairs`): one stratum, `story_band`, of up
  to 100 pairs by the sha256 order of `round3`, and the stratum `different_again`, every
  pair whose last label of rounds 1 and 2 is `different`. A pair is open per round in
  `cluster label`, and the guide is shown once, before the first pair of round 3. The
  event study reads the lines of rounds 1 and 2 only, so it reads none of round 3; the
  story study will read the round-3 lines.
- **Labelled 2026-10-17** by the owner: 139 lines with `round: 3` in `eval/gold/pairs.jsonl`,
  one per pair of the sample. 4 are `s` and none is `y`: 2 of the 100 fresh pairs and 2 of
  the 39 `different` pairs (both iPhone 18 on sale in Russia against its missing functions
  there).

### The story study

`cluster study --stories` reads the labels of rounds 3 and 4 (ADR-202). A "yes" is right
on `y` and `s`, and wrong on `n`. Per candidate model: the wrong "yes" answers, the found ones, the failed
calls, the cost per call, and **the time** a month of story questions at a million posts
would take with 8 in flight; and per value of `story_floor` from 0.40 to 0.60 in steps of
0.05, the `s` labels it would lose and the story questions a replay of `canon_v7` would
ask. Every rate is printed with its number of labels and its 95% interval (ADR-165): about
100 labels cannot tell two floors 0.05 apart. Rates are printed per band and per round,
never as one rate over rounds 3 and 4: the two were drawn in different shapes, from
`canon_v6` and `canon_v7` (ADR-203). It proposes nothing the owner must take. The
candidates are Jev 1.14, DeepSeek V4.1 Flash of 2026-10-17 and Qwen3.8 Flash without
thinking: three of the four with the most OpenRouter traffic (ADR-223), in their newest
versions (ADR-224). Qwen3.7 Flash, Qwen3.8 Flash with thinking and Gemini 3.8 Flash were
candidates until 2026-10-23 (ADR-225). Run the skill `llm-evaluation`
before building it (ADR-176).

The labels are pairs of items, but the judge reads an item against a story's seed and its
nearest event. So the study asks each candidate with the real input shape: the second item
of a pair stands for the story, with its event's seed when the event trial put it in an
event with an earlier item. The owner's file of step 6 is the check from outside.

---

## The data

Migration `0014`:

- **`stories`**: `id`, `first_published_at`, `last_published_at`, `closed_at` (null while
  open), `rechecked` (false until the monthly check has looked at it).
- **`clusters`** stays the table of events. It gets `story_id` (not null, a foreign key to
  `stories`), `centroid vector(1024)`, and `open boolean`, which follows its story. An HNSW
  index on `centroid` with `WHERE open` is the search of step 2: it holds only open events,
  so it stays the size of about 90 days, except for topics that never go quiet (Risk 10). The monthly check searches closed events with an
  exact scan; it runs once a month.
- **`cluster_failures`**: `news_id`, `failed_runs`, `last_error`, `updated_at`. A row is
  deleted when its item is settled with its answers.
- `cluster_news` does not change.
- The scores stay on `clusters`: one per event.
- `digest_items.cluster_id` points to an event, as today. A replay deletes events, and the
  column is set to null, as `clustering.md` already says: a stored digest keeps its text
  and its links.

**Write load.** Each join rewrites its event's centroid, which in Postgres is a new row
version and a new entry in the HNSW index. At a million posts a month that is about 1.1
million updates, about 0.4 a second on average. That is small for Postgres, but the index
collects dead entries, which lower its recall until a vacuum removes them. Autovacuum must
run on `clusters`. Phase 9 sets its schedule and watches the size of the index.

An event number now survives a run: `cluster add` adds and never renumbers. Only a replay
makes new numbers, and a bridge merge deletes the number of its later event (ADR-199). The point of `PLAN.md`, "Cluster numbers change at every build", is so
narrowed to replays.

**A scratch schema.** Alembic migrates `public` only. `cluster add` and `cluster build`
refuse a scratch schema that has posts and no table `stories`, with one line that points
here. The DDL of `0014` for such a schema, run by hand once, with the schema's name for
`<schema>`. As in the migration, `clusters` must be empty, since the three new columns are
required:

```sql
CREATE TABLE <schema>.stories (
    id bigserial PRIMARY KEY,
    first_published_at timestamptz NOT NULL,
    last_published_at timestamptz NOT NULL,
    closed_at timestamptz,
    rechecked boolean NOT NULL
);
ALTER TABLE <schema>.clusters
    ADD COLUMN story_id bigint NOT NULL REFERENCES <schema>.stories (id),
    ADD COLUMN centroid vector(1024) NOT NULL,
    ADD COLUMN open boolean NOT NULL;
CREATE INDEX ix_clusters_story ON <schema>.clusters (story_id);
CREATE INDEX ix_clusters_centroid_open ON <schema>.clusters
    USING hnsw (centroid vector_cosine_ops) WHERE open;
CREATE TABLE <schema>.cluster_failures (
    news_id bigint PRIMARY KEY REFERENCES <schema>.news (id) ON DELETE CASCADE,
    failed_runs integer NOT NULL,
    last_error text,
    updated_at timestamptz NOT NULL
);
```

---

## The commands

```
meshbowl cluster add     --schema NAME [--max-usd X] [--dry-run]
meshbowl cluster build   --schema NAME [--max-usd X] [--dry-run]
meshbowl cluster recheck --schema NAME --month YYYY-MM [--max-usd X]
```

- **`cluster add`** settles the items that are in no event, in the fixed order, closes the
  stories it passes, and runs the monthly check for each month boundary it passes. Phase 9
  schedules it after `embed run`.
- **`cluster build`** is the replay: it deletes every story, event and `cluster_news` row of
  the schema, in one transaction with the work, and runs `cluster add` over every item. The
  answers come from the cache, so a replay pays only for questions that are new. Run it
  after a change of a threshold, a model, the zone or a floor, and to repair. The old refusals
  of `clustering.md` stay: no vector, no thresholds, no arbiter, values measured on another
  embedder.
- **`cluster recheck`** runs the monthly check of one month by hand. With `merge_stage`
  empty it refuses with one line, and `cluster add` and `cluster build` skip the check.
- **`--dry-run`** asks no model. It prints how many items it would settle, how many have a
  candidate in the arbiter range, and an estimate from the measured cost per call; the guard,
  bridge, story and merge questions come on top, and the line says so.

### The report

```
items: 214 settled, 0 without a vector; stopped at none
events: 31 joined free (vector), 2 by forward, 58 by the arbiter (zone 0.20 to 0.80; second model: 16 in the middle, 0 after a failed first call), 3 stopped by the guard
bridges: 9 questions, 2 events merged, 1 stopped by the guard
stories: 12 new events in an existing story, 109 new stories; 4 stories closed
monthly check 2026-10: 140 stories looked at, 6 merges, 2 reopened
model calls: 151 for $0.0193 (event 96, guard 3, bridge 10, story 47, merge 5), 12 asked ahead and not needed
time: 2 min 10 s
```

### Settings

`configs/clustering.yaml` gets:

```yaml
search_width: 5          # nearest open events a new item looks at (ADR-193)
story_close_days: 90     # a story with no new item for this long, by post time, closes (ADR-195)
story_floor: null        # set by the owner after the story study (ADR-194)
story_stage: null        # `story_judge` after the decision; empty = each event is its own story
merge_stage: null        # the monthly check stays off until its question is measured (ADR-195)
late_hours: 24           # an item older than the newest settled one by more turns the run into a replay
failed_runs_limit: 3     # after so many failed runs an item becomes its own story, with a mark
bridge_hours: 24         # two events whose seeds are at most this far apart can be bridged (ADR-199)
```

`max_gap_days` and `max_unanswered_share` no longer apply to the build; they stay for
`cluster sample` and `cluster study`, which still read pairs.

---

## How step 1 was built

2026-10-15. `ClusterRun` in `pipeline/clusterer.py`; tests in `tests/test_stories.py`.
What the design left to the build:

- **The pairwise build is gone**, with its value flags: `cluster build` is the replay and
  takes `--schema`, `--max-usd` and `--dry-run` only. `find_pairs`, `cosine_matrix`, `Space`
  and the table of `fate` stay for `cluster sample` and `cluster study`.
- **One transaction per run.** The work and the `llm_calls` rows are committed at the end,
  also when the run stops at an item. A replay deletes in the same transaction.
- **The search** (`nearest_events`) reads 4 × `search_width` events by the HNSW index and
  reads four times more while it covers fewer stories and the index has more.
  `hnsw.iterative_scan` is `strict_order` for the run. The HNSW index is approximate: the
  tests turn index scans off, because vectors made by hand at exactly 0 to each other made
  it miss an event in one run of three (`TODO.md`, `## Discovered`).
- **A link at any similarity.** When the closest item of an event is under `t_low` and its
  post shares no link with the item's post, the arbiter reads the closest item whose post
  does. `join_reason` is then the link kind.
- **The guard with no answer** stops the run at the item, by the rule of "An item with no
  answer", which came after step 3 in the review (ADR-197).
- **The seed** of the guard is the first item by post time. `join_reason='seed'` stays with
  the item that started the event, also when a late item is earlier.
- **A forward** joins the event of the earliest post it is tied to.
- **Asking ahead** takes 32 items at a time. It reads the events at the start of the chunk
  and the earlier items of the chunk. An item that would join by a forward or free asks
  nothing ahead.
- **The dry run** settles every item in a savepoint that it rolls back. It takes the answers
  the cache holds, and "no" for every other answer, and prices the calls the cache lacks.
  With two models, the first answers it lacks reach the second model at the share of the
  middle among the first answers it holds.
- `configs/clustering.yaml` has seven keys of "Settings", with `failed_runs_limit`.
  `story_stage` and `merge_stage` set were refused with one line until step 5 built them.

## The event trial and its reading (ADR-198 to ADR-200)

Step 2 of "The order of the work". The replay of 2026-10-15 is in
`eval/clusters/canon_v6_events_2026-10-15.md`, and part 8 of that file holds this reading.
The owner read it on 2026-10-15 and 2026-10-16. The event question, its prompt and its
values do not change. One step is added: the bridge merge (ADR-199).

**What the replay did.** 1,005 of the 1,052 clusters of ADR-191 were kept the same, 6 were
split, and 21 events join two or more of them. "Kept the same" means the same as ADR-191,
not right: both builds make some of the same errors, and only the labels count them. On
the labels of rounds 1 and 2 the replay is wrong on 23 pairs, the build of 2026-10-14 on
20. Of the 4 pairs only the replay gets wrong, 2 are splits (Resident Evil's premiere,
Google) and 2 are step joins (Yandex, Kanye West). The replay paid $0.0027 and took
5 min 50 s.

**The causes of the six splits**, read from the cache with no model call:

- Four: the first two reports of the happening are just under `t_low`, so they are never
  compared, and each starts an event. The Chinese ship (0.54), the Resident Evil reviews
  (0.59), the Resident Evil premiere moved to 26 September (0.59), the Opus 5.5 animation
  (0.595). Later reports join one event or the other.
- Baltika: the arbiter said "no" to "will release on 18 September" against "released".
- Google: the arbiter said "yes" to the partner, and the chain guard asked against the
  event's seed, at 0.575: Jev 0.47, Qwen3.8 "no".

**The 21 joins.** About 15 repair a happening the build of 2026-10-14 had split: iOS 27,
Valve Steam Frame, Discord, Oracle, the Gollum photos and others. About 5 put two steps of
one story into one event: the Opus 5.5 rumour and its release, GPT-6 Sol "seen at some
users" and its release, Kanye West's "no application" and "gone from the site", Yandex's
weights and a later benchmark, the Steel Ball Run date and its new opening. One is unclear
(OpenAI's six reports). The step joins come from a free join or an arbiter "yes" against the
closest member (Risk 4). The build of 2026-10-14 made most of the same errors.

### A date and its event stay two happenings (ADR-198)

The arbiter prompt and ADR-164 stay as they are: an announced date, a plan, a rumour or a
leak is another happening than the event itself, so they are two events. Joining them for
the reader is the work of the story question, built switched off in step 5.

- **The labels, counted.** A rumour against its release: 6 `story`, 0 `same`. A date
  against its event: 4 `story`, 3 `same`, and 2 borderline `same` (a teaser hint against an
  announcement). So the labels are clear for rumours and split for dates. The owner kept the
  rule for both: it keeps the arbiter as measured, and dates are a few pairs either way.
- **Works as it should.** "Resident Evil comes out in Russia on 3 October", "moved to 26
  September" and "came out in Russia" are three events, and each counts its own channels.
  Once the story question puts them into one story, the digest shows one entry: the
  strongest of the three leads, which may be the date and not the release (ADR-196).
- **Mistakes it keeps.**
  - Until the story question is built, every event is its own story. Baltika's
    announcement and its release are two digest entries.
  - The story question runs only for an item that no event took (step 4). Its only number
    so far is weak: Jev found 24 of 38 `story` pairs, with a question that defined a story
    otherwise (ADR-181). With "when unsure, false", about 1 in 3 such pairs may stay two
    entries. The story study measures it again.
  - The rule holds only where the arbiter decides. A free join reads vectors, and in the
    labels 6 of the 38 `story` pairs are at 0.85 or more. That shows steps at such
    similarity exist; how often they come in real news is not measured. So `technomotel`'s
    Baltika item, "announced ... released in collaboration", sits in the announcement
    event. And once one Opus 5.5 release joined the rumour's event, the later releases
    found it as their closest member and joined too: that event's seed is the rumour.
- **Labels that disagree with the rule.** Five `same` labels of rounds 1 and 2 pair a date,
  a plan or a teaser with the event: Resident Evil "starts in Russia" against "premiere
  moved to 26 September"; Steel Ball Run "new episode out" against "comes out 25
  September"; the two Burger King give-away items; and the two Minecraft pairs of a teaser
  hint against the Sift announcement. All five are wrong in both builds, so they do not
  change the gap between them. How they are shown to the owner again is settled with the
  round 3 sample (`TODO.md`, `## Discovered`).

### Two young events that one item bridges become one (ADR-199)

A happening whose first two reports are just under `t_low` starts two events, and each
counts only its own channels. A later report often belongs to both. The bridge merge uses
that report.

**The rule.** After an item joins an event, by a forward, a free join or the arbiter:

1. Take the other candidate events of the item's search (step 2). Keep those whose seed was
   published at most `bridge_hours`, 24, before or after the seed of the item's event, and
   whose closest item to the new item is at `t_low` or more. Skip an event when the merge
   would put two items of one post into one event.
2. Ask the arbiter about the new item and that closest item: the same pair, prompt and
   cache key as the event question. The events are taken by that similarity, highest
   first.
3. On a "yes", the guard: when the two seeds are under `t_low` to each other, the arbiter
   also answers seed against seed. A "no" there, and no merge.
4. A merge moves the later event, by its seed's post time and then its id, into the
   earlier one. Its items keep their `join_reason`; the centroid is computed again; the
   later event's row is deleted. When the two events are in two stories, the later story's
   events move into the earlier story, which takes the later last post time, and the later
   story's row is deleted.
5. Several events can pass; each is checked against the event as it is after the merges
   before.

A missing answer stops the run at the item, as every question does ("An item with no
answer"). A replay asks the same questions and gets the same saved answers. Questions may
be asked ahead under the same rule: the result must equal settling one at a time.

**Measured on `canon_v6`**, from the cache, with no model call, in one pass over the
replay's events. It is an estimate: in a real run a merge changes what later items see.

| Form | More questions | Merges |
|---|---|---|
| Within 24 hours | 158, about 0.1 per item | 12 |
| No time limit | 577, about 0.37 per item | 14, with long chains such as 14 Kanye West items |

Of the 12 merges within 24 hours, 5 join the parts of the splits above; Google's would not
happen, because its seeds fail the guard. Of the 7 others, read by hand: 4 look right (GPT-6
Astra, which the owner labelled `same`; Redmi Note 17; OpenAI's agents in US government
sites; the fly brain in a robot), and 3 are doubtful (Windows KB5124008 problems against
Microsoft's confirmation; Roskomnadzor's order against the MikroTik hacking; Meta's two
glasses of one Connect show). The 4 good ones are splits the build of 2026-10-14 made too.
So early splits are about 8 of 1,050 happenings, not 4, and the bridge repairs most of them.

**Cost at full scale.** About 0.1 more event question per item: about 110,000 Jev calls a
month, about $4, and about 31,000 more for Qwen3.8 thinking, about $12. About **$12 to $20
a month**, and about **1.5 to 2 hours a day** more of the thinking model, on top of the 5
to 9 hours of "Cost and time at scale". The guard questions come on top; they are few.

- **Works as it should.** The Opus 5.5 animation, two events of 2 channels, becomes one of
  4 channels. The Kanye West chain does not grow, because its events started days apart.
- **Mistakes it makes.** Up to 3 doubtful merges per 1,050 happenings on `canon_v6`, each
  behind an arbiter "yes" on a pair. A split whose events started more than 24 hours apart,
  or whose seeds fail the guard (Google), stays split. A merge deletes the later event's
  number, so "an event number survives a run" holds except there.
- **Measure again** when the corpus has 100 or more channels, with `search_width`: more
  channels post more first reports in the first minutes.

**How the bridge merge was built**, 2026-10-17. `ClusterRun._bridges` and `_merge` in
`pipeline/clusterer.py`; tests in `tests/test_stories.py`. What the design left to the build:

- **Worked out before the join is written.** The bridge questions of an item are asked
  before its row is written, so an item with no answer leaves no row and the next run
  starts from it.
- **After a forward** the item's search runs too, for its candidates; before, a forward
  needed no search.
- **The event after the merges before** is its items and its posts, and its seed is the
  first of them by post time: each candidate is checked against that seed.
- **The later story** is the story of the later event; it moves along with that event.
- **Not asked ahead.** A bridge question is asked when an item needs it. An answer asked
  ahead as an event question is read, since it is the same pair and cache key.
- **The calls** of the bridge question and of its guard count as kind `bridge`.
- **Measured** in the replay of 2026-10-17: 58 bridge questions, about 0.04 per item, not
  the 0.1 of the estimate above; 9 merges; 4 of the 6 splits of the trial repaired;
  wrong on 21 labelled pairs, against 23 in the trial. $0.0004 and 4 min 36 s, with the
  cache of the trial. Part 6 of `eval/clusters/canon_v6_bridge_2026-10-17.md` reads the
  three merges of the estimate that did not happen.
- **Read by the owner** the same day, part 7 of that file: 8 of the 9 merges are right;
  merge 4 is right for the critics of Resident Evil but keeps a release date that the
  arbiter had joined before the bridge, through an item that holds two news. No merge is a
  new error. Of the six splits, Google stays split, and Baltika stays two events, as
  ADR-198 keeps it. The one-post rule (OpenAI's agents) and the chain guard (Meta's
  glasses) kept two events of one story apart, rightly.

## How step 5 was built

2026-10-19. The story question, the monthly check and `cluster study --stories`, built
switched off: `story_stage`, `story_floor` and `merge_stage` stay null in
`configs/clustering.yaml`. Code in `pipeline/clusterer.py`; tests in
`tests/test_story_question.py`. What the design left to the build:

- **The prompt** is `STORY_PROMPT`, word for word: a test compares it with this file. The
  decision form is `STORY_DECISION_PROMPT`. A chat model answers in `same_story`.
- **The second block.** A story of one event shows its seed only. A story of more events
  shows its item closest to the new item as its nearest event. When that item is the seed
  itself, the second block is left out too, so no sentence is shown twice.
- **A decision stage as `story_stage`** reads "yes" at a probability of 0.5, the cut of
  the studies. No setting holds another cut (`TODO.md`, `## Discovered`).
- **The settings.** A set `story_stage` needs a `story_floor`; a set `merge_stage` must
  equal `story_stage`. Each is refused with one line otherwise.
- **Asking ahead.** The event questions of a chunk go first. An item whose event questions
  asked ahead all said "no" then has its story questions asked ahead, against the stories
  at the start of the chunk, at most `search_width` of them.
- **The monthly check** runs before the first item of a later month, for each whole month
  passed, also an empty one. It looks at the stories of the month that no check has marked
  `rechecked`. A missing answer stops the run before that item and counts no failed run
  for it; the next run asks the rest. The point of the run, for reopening, is that item's
  post time.
- **Older stories** are found by an exact scan of the items of every older story, closed
  or open, published before the new story's item (`older_statement`): per older story its
  closest item, at most `search_width` stories. The older story is shown by those items
  only.
- **`cluster recheck --month`** looks at every story of the month, also one marked
  `rechecked`, at the newest settled post time. It refuses a month that is not whole yet.
- **`cluster study --stories`** prints the labels and the floors and asks no model. With
  `--arbiters` it also asks the six candidates `story_judge_*` of `configs/models.yaml`,
  Jev 1.13 first and the two stages that think last, once per label that is not `unsure`.
  A decision candidate says "yes" at 0.5. The real input shape: the later item of the pair
  is the new item, and the earlier stands for the story, after its event's seed when the
  stored build put it in an event with an earlier item.
- **The story questions of a replay**, per floor, are an upper estimate from the stored
  build: for each item that started a story, the 5 events with an item published before
  it that are closest by that item, counted at the floor or more. A "yes" would leave
  fewer new stories, and the real search reads centroids.

**Measured on `canon_v7`, 2026-10-19,** with the labels after the audit (ADR-216), no
model called. The Yandex list has 24 pairs, all still `story`.

| `story_floor` | `s` lost, round 3 | `s` lost, round 4 | questions, at most | an item | a month at full scale |
|---|---|---|---|---|---|
| 0.40 | 0 of 4 | 0 of 50 | 10,147 | 2.73 | 3.0 million |
| 0.45 | 0 of 4 | 1 of 50 | 7,535 | 2.03 | 2.2 million |
| 0.50 | 0 of 4 | 2 of 50 | 4,584 | 1.23 | 1.4 million |
| 0.55 | 1 of 4 | 8 of 50 | 2,507 | 0.67 | 0.74 million |
| 0.60 | 2 of 4 | 16 of 50 | 1,236 | 0.33 | 0.37 million |

"Cost and time at scale" guessed 0.2 to 0.4 story questions an item. This is an upper
bound, but at a floor of 0.40 it is about 7 times that guess. The study with `--arbiters`
prices each candidate, and its share of a month, at the floors 0.60 and 0.40.

## The order of the work

1. Migration `0014`, the tables, `cluster add`, `cluster build` as a replay, closing, and
   the report, with `story_stage` empty. Tests with fakes.
2. **The event trial.** A replay of `canon_v6` with the owner's values and no story stage.
   Compare its events with the 1,052 clusters of ADR-191: the same, split, joined. Count
   the happenings split into two or more events, because each part counts only its own
   channels for the ranker. Stop and report to the owner when the events differ in a way
   the design did not expect. **Done 2026-10-16:** see "The event trial and its reading".
2a. **The bridge merge** (ADR-199), with tests, then a replay of `canon_v6` and a file for
   the owner: the merges it made, the splits of the trial it repaired, and the labelled
   pairs it got wrong against the trial. **Built and read 2026-10-17:** see "How the
   bridge merge was built".
3. `cluster sample --round 3`, the new guide in `cluster label`. The owner labels.
   **Labelled 2026-10-17:** see "The labels of round 3".
3a. **The second snapshot and round 4** (ADR-201 to ADR-203): the capture of 2026-09-28 to
   2026-10-16, the schema `canon_v7` of both snapshots and its build, a file for the owner,
   and 200 pairs of round 4. The owner labels, reads the count of `s` labels, and decides
   to go on or label more. Design in `second-snapshot.md`. **Labelled and read 2026-10-18:**
   the owner chose step 4 (ADR-207); see "The reading of round 4" there.
4. The brainstorming of the story prompt, the merge prompt and how the merge question is
   measured (`## Discovered`). **Designed 2026-10-18 and 2026-10-19** (ADR-209, ADR-212 to
   ADR-215): see "The story
   prompt" and "The question of the monthly check".
5. The story question, `cluster study --stories`, and the monthly check, built switched
   off. **Built 2026-10-19:** see "How step 5 was built".
6. The study, a replay of `canon_v7` with the proposed story stage and floor, and a file for
   the owner: the 20 largest stories with their events, every story the story question
   joined, and the labelled pairs the replay got wrong. The owner decides the
   story stage, the floor, and yes or no.
   **Split in two (ADR-223, 2026-10-23).** 6a: the paid study, with four candidates, not
   six: the four models with the most tokens on OpenRouter over the 30 days to
   2026-10-22 — DeepSeek V4.1 Flash, Jev, Gemini 3.8 Flash and Qwen3.8 Flash without
   thinking. Jev is Jev 1.14 and DeepSeek is its snapshot of 2026-10-17 (ADR-224). Qwen3.7 Flash and Qwen3.8 Flash with thinking leave the study. Gemini 3.8 Flash leaves it too, so three judges answer (ADR-225). A ceiling of
   $2.00, and the output in a file for the owner. The owner then sets the stage and the
   floor, or stops. 6b: the replay and its file, after that choice.

---

## Cost and time at scale

A million posts a month is about 1.1 million items. Rough, from `canon_v6`:

- **Event checks.** About 744 of 1,566 items have a candidate at 0.60 or more, and about
  300 of those join free. So about 0.3 to 0.5 checks per item: 330,000 to 550,000 Jev calls
  a month, about $13 to $21, plus 28% of them for Qwen3.8 thinking, about $35 to $59. About
  **$50 to $80 a month**.
- **Bridge merge.** About 0.1 more event question per item: about **$12 to $20 a month**,
  and 1.5 to 2 hours a day more of the thinking model (ADR-199).
- **Story checks.** Not measured. At 0.2 to 0.4 per item: about $9 to $18 a month with Jev,
  or about $84 to $170 with Qwen3.8 thinking. The study decides.
- **Monthly check.** One merge question per new story near an older one; small next to the
  rest.
- **Today's way** has no fixed number: the pairs grow with the square of an event's size.
- **Time.** The thinking model answers about 10 calls a minute with 8 in flight, so at most
  about 432,000 calls a month if it never stops. The event checks need 90,000 to 150,000 of
  them: about 5 to 9 hours a day. **A thinking story judge would not fit:** 220,000 to
  440,000 more calls would take 72% to 137% of the whole month together with the event
  checks, and settling in order cannot catch up. So the story study shows time beside cost,
  and a slow story judge is only possible with more calls in flight, which is the owner's
  decision (ADR-191). The guard and asked-ahead questions come on top.
- **Memory.** 90 days of open events at that scale is about 2.2 million centroids: about
  9 GB in float32, with the HNSW graph on top. At tens of thousands of posts in 10 days it is
  well under 1 GB.
- **On `canon_v6`**, a replay with an empty cache would ask about 450 to 750 event
  questions, against the 1,707 of the build of 2026-10-14.

---

## Testing

Every test uses vectors made by hand and fake providers.

- each step of "What a new item goes through": forward; a link at any similarity; the free
  join and its 72 hours and two channels; a close pair of one channel or over 72 hours goes
  to the arbiter; the first "yes" wins; the chain guard with "no" and with no answer; the
  one-post rule; the story question and its floor; a new story
- the order: the same items in another row order give the same result; settling with asking
  ahead equals settling one at a time
- no answer: the run stops at that item, writes what came before, and the next run starts
  there; after 3 failed runs the item becomes its own story, keeps its mark and is listed;
  the ceiling stops the run and counts as no failure; a failed question asked ahead and not
  needed stops nothing
- asking ahead: at most `search_width` questions per item; a burst of items on one
  happening stays linear
- late items: up to `late_hours` older settled in place; more turns the run into a replay,
  and the report says so; an old channel's backfill meets the stories of its own time
- the search covers `search_width` different stories, not events
- free joins come before arbiter joins over all candidates; the guard checks arbiter joins
  only
- the bridge merge: after a forward, a free join and an arbiter join; only events whose
  seeds are at most `bridge_hours` apart and with a partner at `t_low` or more; a "no", and a
  "yes" whose seeds fail the guard, merge nothing; the later event moves into the earlier
  one, with its story; the one-post rule holds; several events can merge; no answer stops
  the run at the item
- the monthly check: off with `merge_stage` empty, `cluster recheck` refuses; a merged
  story takes the later last post time and reopens only within `story_close_days`
- stories over time: closing by post time; a closed story is not searched; the monthly check
  with a closed and an older open story, the reopening, the first "yes" wins; a replay and a
  live run in order agree
- the data: every item in exactly one event, every event in one story; centroids follow the
  items; the partial index is used; migration `0014` up and down, and the models agree with
  the migrations (ADR-056)
- replay: a second replay with the same answers writes the same stories and events and asks
  no model
- the story prompt holds no Cyrillic letter, and no subject of a labelled pair
- the monthly check asks the story question with the new story's closest item, and a pair
  asked before costs nothing

---

## Risks

1. **Story chains.** "GPT-6 Sol released" → "OpenAI cut old prices" → "Anthropic cut
   prices". Guards: the seed of the story in every story question, the rule "an action on its own subject is another story" of the
   prompt, and "when unsure, false". Only the labels of rounds 3 and 4 can measure them.
   Checked against the owner's five examples.
2. **The prompt and the rule come from 14 channels.** Step 4 replaced the examples with
   a universal prompt in general words, with no domain and no real name (ADR-213). It is
   not measured yet on channels of other subjects, and the series rule is measured on one
   case only.
3. **Order and late posts.** An item crawled late is settled when it arrives, so a live run
   can differ from a replay. Two events of one happening that split early are not merged
   again until a replay. Checked: in time order on `canon_v6`, the right cluster was always
   among the 3 nearest.
4. **Old labels and a new meaning.** The event thresholds and the arbiter were measured on
   pairs of items, and the event question still asks pairs of items. But a free join now
   reads the closest member only, not every pair; the event trial (step 2) shows what that
   changes. It showed about 5 of 21 new joins putting two steps of one story into one event,
   mostly errors the build of 2026-10-14 also made (ADR-198).
5. **Memory and time at full scale**, above.
6. **A happening split early stays split.** Two events of one happening each count only
   their own channels, so it can rank lower than a smaller happening that did not split.
   One digest entry per story hides the double line, not the weaker score. The event trial
   found about 8 of 1,050 happenings on `canon_v6` split this way. The bridge merge
   (ADR-199) repairs most of them; a split whose events started more than 24 hours apart, or
   whose seeds fail the guard, stays split.
7. **A wrong merge has no exit.** A replay asks the same question and gets the same saved
   answer. Only a new model or prompt, or a later admin tool (phase 8), undoes it. That is
   why the monthly check is built switched off.
8. **The search width is measured small.** 14 channels and exact search, against 2.2
   million open events and an approximate index at full scale. It is a setting, and is
   measured again at 100 or more channels.
9. **The story labels are pairs.** The judge reads a story; the labels pair two items. The
   study uses the real input shape where it can, and prints every rate with its interval.
10. **Topics that never go quiet** keep their event growing and their story open. Their own
    brainstorming is waiting.

Checked against: `find_pairs`, `Space`, `cosine_matrix` and `read_corpus` in
`pipeline/clusterer.py`; the HNSW index of migration `0001`; pgvector 0.8.6; the gold file;
the clusters of `canon_v6`; parts 1 and 9 of `eval/clusters/canon_v6_2026-10-14.md`;
`clustering.md`; `two-model-arbiter.md`; ADR-164 to ADR-191.

---

## Out of scope

The ranker formula. The digest (phase 6) and the story button (phase 8). Schedules
(phase 9). Merging two events of one story; the bridge merge joins two events of one
happening only (ADR-199). Resolving names. A whole-story merge prompt and labels on
pairs of stories (ADR-209). A forced close of topics that never go
quiet. A manual split of a wrong merge (phase 8). A change of the embedder or of the event
arbiter. `cluster sample` and `cluster study` still compare every pair in memory: they read
the frozen corpora only, where that takes a second.
