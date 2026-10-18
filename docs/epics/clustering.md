# Clustering

Phase 5. Where news items that report one happening become one cluster.

**Status, 2026-10-10:** designed with the owner, reviewed, and confirmed by the owner
after the review. The decisions are ADR-164 to ADR-175 in `decision-log.md`; ADR-175
holds the objections of the review and their outcome.

**Built, 2026-10-11:** steps 1 and 2 of the work. Step 1: the signals, the settings file,
`cluster sample --round 1` and `cluster label`; the sample of round 1 is in
`eval/gold/pairs_round1.sample.jsonl`. Step 2: `cluster build` and migration `0013`; the
build was not run on the corpus. Step 3: `cluster study`, `cluster sample --round 2` and
the four candidate stages, with the line that names the models that answered for Jev
(ADR-177). The owner labelled round 1 on the same day: `c_high` is 0.85 and `c_low` is
0.65, and the sample of round 2 is in `eval/gold/pairs_round2.sample.jsonl`. The owner
labelled round 2 on the same day, and the study ran with the four candidates: it proposes
`t_high` 0.85, `t_low` 0.60 and `arbiter_probe_gemini38`, and no stop rule fired. Jev is
not measured. The trial build of `canon_v6` ran with these three values as flags: 1,036
clusters, 279 of them with two or more items. The file for the owner is
`eval/clusters/canon_v6_2026-10-11.md`. The owner has not decided yet, and the settings
are still empty.

**More candidates, 2026-10-12:** before deciding, the owner asked for more candidates.
`arbiter-candidates.md` holds that design (ADR-178 to ADR-185): seven candidates, two of
them decision models, and Jev is `typesafe/jev-1.13`, not the router. The study, the trial
build and the file run again. Where that file and the parts "The arbiter candidates" and
"Jev" below disagree, that file is right.

**Run again, 2026-10-14:** the study with the seven candidates proposes `t_high` 0.85,
`t_low` 0.60 and `arbiter_probe_qwen38_thinking`, and no stop rule fired. The trial build
of `canon_v6` ran with these three values as flags: 1,054 clusters, 276 of them with two
or more items. The file for the owner is `eval/clusters/canon_v6_2026-10-14.md`; the file
of 2026-10-11 is gone. The owner has not decided yet, and the settings are still empty.
`CHANGELOG.md` says what the code does where this file names no rule.

**Two models, 2026-10-14:** the owner chose the two-model arbiter
(`two-model-arbiter.md`, ADR-186 to ADR-190), and it is built. Its trial build of
`canon_v6`, with Jev 1.13, Qwen3.8 Flash with thinking and the zone 0.2 to 0.8 as flags:
1,052 clusters, 276 of them with two or more items. Its file replaces the file of the same
name, `eval/clusters/canon_v6_2026-10-14.md`.

**Decided and built, 2026-10-14:** the owner took `t_high` 0.85 and `t_low` 0.60, said yes
to these clusters and kept 8 calls in flight (ADR-191). The settings hold the values and
the two models, and `canon_v6` is built from them with no flag: 1,052 clusters. See
"Measured, 2026-10-14".

**Replaced in part, 2026-10-15:** clusters grow and have two levels, story and event
(`stories-and-events.md`, ADR-192 to ADR-197). Where that file and the parts "Which
items", "Joining", "Running it again" and "Size and time" below disagree, that file is
right. A cluster of this file is an event there.

The items this design reads are written by the canonicalizer (`canonicalizer.md`). Their
vectors come from the local embedding model (`embedder.md`). The ranker of phase 5 is not
in this file: it reads the clusters, and its own design is not written yet
(`ranker-samples.md`, `er-baseline.md`).

---

## Words used here

| Word | Meaning |
|---|---|
| post | One Telegram message, as crawled |
| item | One news event taken from a post. A post gives zero or more items |
| happening | One thing that happened once. A release, a statement, a court ruling |
| story | Several happenings that follow each other: a leak, then the release, then a reaction |
| cluster | The items that report one happening. Every item is in exactly one cluster |
| pair | Two items of two different posts that are at most `max_gap_days` apart |
| close pair | A pair of two channels whose posts are at most `auto_gap_hours` apart |
| similarity | The cosine similarity of the vectors of a pair, from −1 to 1 |
| band | A range of similarity 0.05 wide. `band_0.80` is 0.80 to 0.85 |
| `t_high` | The similarity from which a close pair merges with no check |
| `t_low` | The similarity under which a pair is not looked at |
| arbiter | A model that reads one pair and answers: the same happening, yes or no |
| signal | A fact outside the vectors that ties two posts: a forward, a shared link |
| label | The owner's answer for one pair |
| same rate | Of a set of labelled pairs: those labelled `same`, over those with a label other than `unsure` |
| gold file | `eval/gold/pairs.jsonl`, where the labels are kept |
| frozen corpus | 1,839 posts from 14 channels over 14 days. `canon_v6` holds its 1,566 items |

A band holds its lower edge and not its upper one: 0.85 exactly is in `band_0.85`. The
top band, `band_0.95`, holds 1.00.

---

## Why this exists

The ranker counts how many independent channels reported an event (ADR-012, ADR-013), and
the digest shows one entry per event. Both need to know which items are one event. Today
`clusters` and `cluster_news` are empty in all 17 schemas.

Four earlier decisions frame the work:

- ADR-003: the unit is the item, not the post.
- ADR-015: hard signals first, then vectors in pgvector over 7 to 10 days; `join_reason`
  records the signal.
- ADR-016: the vector is made from the canonical sentence.
- ADR-017: two thresholds. `t_high` merges at about 0.95 precision, `t_low` rejects, and
  an LLM arbiter takes the band between. A wrong merge costs more than a wrong split. The
  labels do not come from random pairs.

This file says what one event is, how the thresholds get their values, and how a build
makes the clusters.

---

## Measured, 2026-10-10

On `canon_v6`: 1,566 items, all with a vector, from 1,422 posts. 1,365 posts have one
item. 57 posts have 2 to 13 items, 201 items together. All 14 channels have the role
`mixed` and no `owner_group`. Every number below is read with SQL and the `<=>` operator,
with no index and no model call.

### Pairs by similarity

All pairs of items at 0.55 or more, any time gap: 3,337.

| Band | Two channels | Of them, 72 hours apart or less | Of them, over 7 days apart | One channel, two posts | One post |
|---|---|---|---|---|---|
| 0.55 to 0.60 | 1,006 | 454 | 246 | 220 | 19 |
| 0.60 to 0.65 | 470 | 282 | 80 | 96 | 15 |
| 0.65 to 0.70 | 334 | 210 | 50 | 45 | 4 |
| 0.70 to 0.75 | 268 | 194 | 24 | 40 | 2 |
| 0.75 to 0.80 | 236 | 203 | 10 | 19 | 1 |
| 0.80 to 0.85 | 194 | 178 | 4 | 14 | 0 |
| 0.85 to 0.90 | 169 | 169 | 0 | 5 | 0 |
| 0.90 to 0.95 | 115 | 114 | 0 | 3 | 0 |
| 0.95 and more | 61 | 60 | 1 | 1 | 0 |

- 345 pairs of two channels are at 0.85 or more. 298 of them are at most 6 hours apart,
  328 at most 24 hours, 343 at most 72 hours. The widest gap is 175 hours.
- 82 pairs of one channel and two posts are at 0.70 or more, 48 of them at most 72 hours
  apart. 9 are at 0.85 or more.
- 42 pairs of one post are at 0.55 or more. 3 are at 0.70 or more and none at 0.80.
- The best partner in another channel is at 0.95 or more for 95 items, at 0.85 or more for
  380, at 0.70 or more for 778, and at 0.55 or more for 1,057.

### What the pairs look like

| Pair | Similarity | Gap |
|---|---|---|
| Xiaomi starts the sales of REDMI Note 17, told by two channels | 0.90 | 1 h |
| The GPT-6 Sol release: one item on benchmarks, one on API prices | 0.78 | 0 h |
| "Minecraft Live will show Sift" and "Minecraft showed Sift" | 0.76 to 0.83 | 80 h |
| "GPT-6 Sol was seen in Azure" and "OpenAI released GPT-6 Sol" | 0.72 | 18 h |
| The Kanye West concert: confirmed, then gone from the site, then cancelled | 0.62 to 0.69 | 6 to 8 days |
| "Resident Evil comes out on 3 October" and "…on 26 September", one channel | 0.94 | 84 h |
| A mini app for POIZON in Telegram, told by two channels | 0.97 | 175 h |

Similarity alone does not say whether two items are one happening or two steps of one
story. A changed date scores 0.94.

### Signals

- **Forwards.** 60 posts are forwards, and 54 carry the id of the origin message. For 5
  of them the origin post is stored. 20 pairs of posts in two channels forward the same
  origin message.
- **Links.** 2,785 links on 1,560 posts. 1,247 point to `t.me`. 2 point to arXiv and 46 to
  GitHub. 126 other URLs sit on posts of two or more channels, 298 posts together. The
  most repeated URLs are footers: three `max.ru` links on 30 posts of one channel each.
- **Linked pairs.** Two items of two channels, each the only item of its post, whose posts
  share a link that is not a `t.me` link: 182 pairs. 67 are at 0.85 or more, 79 between
  0.70 and 0.85, 35 between 0.55 and 0.70, and 1 under 0.55.
- **A shared link is not proof.** Two Cloud.ru posts share a link at 0.44: one is a new
  service, the other a conference. Two Lofi Girl posts share a link at 0.55: a new stream
  and a new character.
- **Vectors miss real pairs.** Two posts on the recycling fee for cars share a link at
  0.58 and report the same statement. So do two posts on OpenAI contractors, at 0.58.
- 46 posts with several items carry such a link. A link belongs to the post, and nothing
  says which item of the post it is about.
- 85 posts are ads, with 42 items. 8 items have no keyword group.

### Plain linking makes chains

A simulation: every pair of two posts at or over a cut is joined, and the joined items form
a cluster. No arbiter, no signal.

| Cut | Gap allowed | Clusters of 2 or more | Items in them | Largest | Clusters that hold a pair under 0.70 |
|---|---|---|---|---|---|
| 0.90 | 10 days | 101 | 247 | 8 | 0 |
| 0.85 | 10 days | 137 | 385 | 9 | 1 |
| 0.80 | 10 days | 183 | 538 | 14 | 11 |
| 0.75 | 10 days | 228 | 704 | 26 | 27 |
| 0.70 | 10 days | 231 | 794 | 32 | 54 |
| 0.80 | 72 hours | 182 | 524 | 10 | 9 |
| 0.70 | 72 hours | 239 | 769 | 29 | 56 |

At 0.85 and above there are almost no chains. Below it a cluster starts to hold items that
are far from each other. This was measured with no arbiter, so it says where chains could
come from, not how many a build makes.

---

## What one cluster is (ADR-164)

**A cluster is one happening: one thing that happened once.** The owner's choice.

- Two items that give different details of that one thing are one happening. The two
  GPT-6 Sol items of the table are one cluster.
- A late report of the same thing is still the same happening.
- Another step of the story is another happening. A leak and the release are two
  clusters. So are the date of an event and the event, a plan and its cancellation, a
  release and a reaction to it, a fact and its correction.
- Joining the steps of a story into one digest entry is the work of the phase 6 editor.
  Phase 5 does not build it.

Not chosen: a cluster as a whole story. Nobody can say where a story ends, clusters grow
into chains, the first post of a story is often a rumour and would get the credit, and a
long story would collect channels and rank higher for that reason alone.

---

## The plan of the work

```
round 1: 120 pairs ──▶ rough values ──▶ round 2: 100 pairs ──▶ the study
                                                                  │
                                the owner's decision ◀── clusters of canon_v6 at the
                                                         proposed values, and a file
```

The owner is needed three times: for the labels of round 1, for the labels of round 2,
and for the decision.

The order of the work:

1. Pairs, signals, the settings file, `cluster sample` and `cluster label`. The sample of
   round 1 needs the link signal, so the signals are built here. Then the owner labels
   round 1.
2. `cluster build` and migration `0013`. The build does not depend on the values, so it is
   built while the labels are waited for. It is not run on the corpus yet.
3. `cluster study`, the four candidate stages, and the sample of round 2. Then the owner
   labels round 2.
4. The study, the trial build and the owner's file. Then the owner decides.
5. The values go into the settings, and the build runs once more.

Four commands, all under `meshbowl cluster`:

```
meshbowl cluster sample --schema NAME --round 1|2
meshbowl cluster label
meshbowl cluster study  --schema NAME [--arbiters] [--max-usd X]
meshbowl cluster build  --schema NAME [--t-high X] [--t-low X] [--arbiter-stage NAME]
                                      [--dry-run] [--max-usd X]
```

`--schema` behaves as it does in `canon run`.

---

## Signals

Built in step 1 of the work, because the first sample needs them. The build uses the same
functions.

- **`forward`.** Post A is a forward and post B is its stored origin. Or A and B are
  forwards of the same origin channel and message. The origin channel is found through
  `channels` and `channel_aliases`. The signal holds only when both posts have exactly one
  item. Two posts further apart than `max_gap_days` are not a pair, so they have no signal.
- **Links.** Both posts have exactly one item and share a link. Three kinds, and the first
  that fits names the signal:
  - `arxiv`: both link to the same arXiv paper. `arxiv.org/abs/<id>` and
    `arxiv.org/pdf/<id>` are one paper, and a version like `v2` is dropped.
  - `github`: both link to the same `github.com/<owner>/<repo>`, in lower case. A GitHub
    link with no repository part is not this kind; it is cleaned as any other link.
  - `exact_link`: the same link after this cleaning: scheme and host in lower case, `http`
    as `https`, a leading `www.` dropped, the fragment dropped, query parameters that
    start with `utm_` dropped, a slash at the end dropped.
- **A link does not count for a post** when one of these holds:
  - it points to `t.me` or `telegram.me`. A link with no scheme and no host is such a
    link: the parser stores a hashtag as `?q=%23tag`, relative to the page of the channel
    (found while building, 2026-10-11; `CHANGELOG.md` has the counts);
  - `is_promotion_link` marks it as the channel's own (ADR-078);
  - it sits on more than `link_max_posts_per_channel` posts of the same channel that were
    published at most `max_gap_days` before or after this post. This removes footers. The
    link still counts for the posts of another channel.

**A post with several items carries no signal.** A link or a forward belongs to the post,
and nothing says which of its items it is about. This is 57 posts with 201 items on the
corpus, 13% of the items. Their items are clustered by their vectors only.

---

## Step 1 — labels (ADR-165, ADR-166)

About 220 pairs, labelled by the owner in two rounds. The owner's choice.

Not chosen: 120 labels in one round (about 12 per band); 120 labels and a model for 500
more (the thresholds would rest on a model that is likely the arbiter too).

**What 220 labels can show.** With 60 labels and 3 errors the measured rate is 0.95, and
the true rate is probably between 0.86 and 0.98. So the study gives a range for `t_high`,
not a proof of 0.95. Every rate in a report is printed with its number of labels and with
its 95% interval (the Wilson interval).

### The pairs a sample is drawn from

Pairs as the table of words defines them, both items with a vector under the configured
embedder label. Two items with the same sentence are a pair like any other.

### Round 1: 120 pairs

A pair is in one stratum. The first stratum of this list that fits takes it.

| Stratum | Pairs | What is in it |
|---|---|---|
| `link` | 10 | Two channels, a link signal, similarity under 0.70, also under 0.55 |
| `same_channel` | 10 | One channel, similarity 0.70 or more |
| `band_0.55` | 4 | Two channels, 0.55 to 0.60 |
| `band_0.60` | 6 | Two channels, 0.60 to 0.65 |
| `band_0.65` | 10 | Two channels, 0.65 to 0.70 |
| `band_0.70` | 12 | Two channels, 0.70 to 0.75 |
| `band_0.75` | 14 | Two channels, 0.75 to 0.80 |
| `band_0.80` | 16 | Two channels, 0.80 to 0.85 |
| `band_0.85` | 16 | Two channels, 0.85 to 0.90 |
| `band_0.90` | 12 | Two channels, 0.90 to 0.95 |
| `band_0.95` | 10 | Two channels, 0.95 to 1.00 |

- So a band under 0.70 holds only pairs with no link signal. That is the right set for
  `t_low`: a linked pair goes to the arbiter at any similarity, so `t_low` cannot lose it.
- A band at 0.70 or more holds linked pairs too. That is the right set for `t_high`: a
  close pair merges there with or without a link.
- Inside a stratum the pairs are put in the order of the sha256 of the round name and the
  two content hashes, and the first ones are taken. So the same schema gives the same
  sample.
- A stratum with fewer pairs than its number gives all it has. The command prints, per
  stratum, how many pairs exist and how many were taken.

`cluster sample --round 1` writes `eval/gold/pairs_round1.sample.jsonl`. It never
overwrites a sample file that exists.

### Round 2: 100 pairs

`cluster sample --round 2` first reads the labels of round 1. It stops with one line, and
writes nothing, when a pair of round 1 has no label yet, or when more than 20% of the
labels of round 1 are `unsure`.

Then it computes two rough values from the band strata of round 1. A label `unsure` is
left out of both. A band with no other label fails both rules.

- `c_high`: the lower edge of the lowest band such that this band and every band above it
  has at most one label that is not `same`. It is never above 0.90: when `band_0.90` or
  `band_0.95` fails, `c_high` is 0.90 and the command says so.
- `c_low`: the upper edge of the highest band such that this band and every band under it
  has at most one label `same`. With no such band it is 0.55. It is never above `c_high`
  − 0.10.

| Stratum | Pairs | What is in it |
|---|---|---|
| `high` | 60 | Close pairs, similarity from `c_high` to `c_high` + 0.10 |
| `low_upper` | 20 | Two channels, no link signal, from `c_low` − 0.05 to `c_low` |
| `low_lower` | 20 | Two channels, no link signal, from `c_low` − 0.10 to `c_low` − 0.05 |

- `high` holds close pairs only: they are the pairs that merge with no check.
- With `c_high` at 0.90 the stratum `high` ends at 1.00.
- Pairs that carry a label already are left out. The two `low` strata may reach under 0.55.
- The order inside a stratum, and a short stratum, are as in round 1.

The file is `eval/gold/pairs_round2.sample.jsonl`.

### The command `cluster label`

It reads the sample files and the gold file, and shows each pair that has no label yet,
one at a time, in the order of the sha256 of its two content hashes. So the strata are
mixed, and the order says nothing.

```
round 1 · pair 37 of 120

  1  kod_ru · 2026-09-22 14:05 UTC · https://t.me/kod_ru/27650
     <canonical sentence>

  2  exploitex · 2026-09-22 15:10 UTC · https://t.me/exploitex/36810
     <canonical sentence>

[y] same happening   [s] same story, another happening   [n] different
[u] cannot tell      [b] back one pair                   [q] stop
>
```

- A session reads only the open rounds: the rounds whose sample still holds a pair with
  no label. The earliest open round comes first, and the next open round follows in the
  same session. With no open round it says so in one line and asks nothing (ADR-204).
- "of 120" counts the pairs of the round's sample file. The number in front is the place
  of the pair among them, in the order above, so a labelled pair keeps its number.
- The similarity and the stratum are never shown. The owner must not learn the answer
  from the number.
- The answer is one letter and Enter. Any other input asks again.
- Each answer is written to the gold file at once. `q` or a closed window loses nothing,
  and the next start goes on with the first pair that has no label.
- `b` shows the pair before again, inside the same round only; on the first pair of a
  round it shows "this is the first pair". Its new answer is a new line, and the last line
  of a pair wins.
- The end line counts per open round: `round 4: 120 of 200 pairs have a label, 80 left`.
- The command reads no database. A sample line holds all it shows.

**The guide for the owner.** Ask one question: do both items report the same thing that
happened? Different details of it: `y`. A late report of it: `y`. An earlier or a later
step, a correction, a reaction: `s`. The same company or product and another event: `n`.
Open the posts when the sentences are not enough. `u` is for a pair that stays unclear
after that.

`s` and `n` both count as "not the same" for a threshold. They are kept apart because the
study shows a model's wrong merges by label: a model that says "yes" to a step of the
story fails at the very thing this design asks of it.

### The gold file

`eval/gold/pairs.jsonl`, committed, one line per answer (ADR-038):

```
{"a": "<content_sha256>", "b": "<content_sha256>", "label": "same", "round": 1,
 "stratum": "band_0.80", "similarity": 0.8312,
 "embedding_model": "Qwen/Qwen3-Embedding-0.6B@97b0c614be4d",
 "a_channel": "kod_ru", "a_published_at": "2026-09-22T14:05:00Z",
 "a_url": "https://t.me/kod_ru/27650", "a_idx": 0, "a_sentence": "…",
 "b_channel": "…", "b_published_at": "…", "b_url": "…", "b_idx": 0, "b_sentence": "…",
 "labelled_at": "2026-10-11T09:14:02Z"}
```

- `a` is the smaller of the two hashes. `label` is `same`, `story`, `different` or
  `unsure`.
- The key is the pair of content hashes. The hash of an item is made from its sentence and
  the permalink of its post, so a label follows an item through a re-import that renumbers
  ids.
- A sample line holds the same fields without `label` and `labelled_at`. The sample files
  are committed too.
- `similarity` is what the sampler saw. The study does not trust it: it computes the
  similarity of a labelled pair again from the schema it reads.

---

## Step 2 — the build (ADR-167 to ADR-170, ADR-173, ADR-174)

`cluster build` makes the clusters of one schema from nothing, like `keywords build`
makes the groups. It changes no item.

### Which items (ADR-168)

Every item of the schema. Ads too: they are marked and penalized later (ADR-014). The 8
items with no keyword group too. This closes the point ADR-125 left open.

The build stops at its start, with one line and exit code 1, when:

```
12 item(s) have no vector under Qwen/Qwen3-Embedding-0.6B@97b0c614be4d: run `embed run` first
the thresholds are not set: put t_high and t_low into configs/clustering.yaml, or pass --t-high and --t-low
no arbiter is set: put arbiter_stage into configs/clustering.yaml, or pass --arbiter-stage
the thresholds of configs/clustering.yaml were measured on <label>, and the embedder is <label>
"<schema>".clusters still has the column window_start: see docs/epics/clustering.md, "The two window columns"
```

- The fourth line is checked only when both thresholds come from the file. A threshold is
  a number about one kind of vector, and a new embedder revision makes it void (the label
  rule of `embedder.md`).
- The values and the stage are read as one set: the flags replace the file for one run.

### What happens to a pair

The first line that fits:

| The pair | What happens | `join_reason` |
|---|---|---|
| has the signal `forward` | merges | `forward` |
| is a close pair at `t_high` or more | merges | `vector` |
| has a link signal | the arbiter decides | `arxiv`, `github` or `exact_link` |
| is at `t_low` or more | the arbiter decides | `arbiter` |
| anything else | nothing | |

- **A shared link never merges alone (ADR-167).** It sends the pair to the arbiter, also
  under `t_low`. The Cloud.ru pair is the reason. This narrows ADR-015: a link is a reason
  to look, and a forward is a reason to merge.
- **Only a close pair merges by similarity alone (ADR-169).** A pair at `t_high` or more
  goes to the arbiter when its posts are over `auto_gap_hours` apart, or when both posts
  are of one channel.
  - *Far pairs.* 343 of the 345 pairs of two channels at 0.85 or more are within 72
    hours. The far ones are where a story repeats itself.
  - *One channel.* A channel that writes about a thing again usually has a new step: the
    changed date of Resident Evil scores 0.94 in one channel. On the corpus these are 82
    pairs at 0.70 or more, so the arbiter calls are few. Two posts of one channel count as
    one channel for the ranker, so a missed merge here costs little.
- `auto_gap_hours` is 72 and is fixed. The labels cannot measure it: almost no pair at a
  high similarity is further apart.

### The arbiter

Stage `dedup_arbiter`, or the stage `--arbiter-stage` names. Temperature 0, structured
output `{"same": true}` or `{"same": false}`.

The instruction, written once and not fitted to the labels:

```
The input is two news items from Telegram channels. Each has a one-sentence summary, a
quote from its post, the names it mentions, and the time its post was published. Decide
whether both items report the same happening: one thing that happened once. Two items
that give different details of that one thing are the same happening. A late report of
that thing is the same happening. Two items are not the same happening when one of them
reports an earlier or a later step of the story: a leak and the release, the date of an
event and the event itself, a plan and its cancellation, a release and a reaction to it,
a fact and its correction. Two items about the same company, product or person are not
the same happening for that reason alone. When the items do not give enough to decide,
answer false. Answer in "same" with true or false.
```

The input:

```
Item 1, published 2026-09-22 14:05 UTC:
<canonical sentence>
Quote: <fragment>
Names: <name>, <name>

Item 2, published 2026-09-22 15:10 UTC:
<canonical sentence>
Quote: <fragment>
Names: <name>, <name>
```

- Item 1 is the item of the earlier post. On a tie it is the item with the smaller content
  hash. So a pair has one prompt, and the cache holds one answer for it.
- The names are those of `news_entities`, in the order of their normalized name. An item
  with no name has the line `Names: none`. An item with no quote has no `Quote:` line.
- Each call gets an `llm_calls` row with `ref_table='news'` and the id of item 1.

**A pair has one of three answers (ADR-173):** "yes", "no", or none. It has none when its
call failed, or when the dollar ceiling was reached before it was asked.

- A pair with no answer does not merge, and it stops no join.
- A failed call is not cached, so the next build asks again.
- The pairs of the table above are asked in a fixed order: by similarity, highest first,
  then by the two content hashes. So under a ceiling the same pairs get an answer.

### Joining (ADR-170)

1. Every item starts as its own cluster.
2. The pairs that merge are taken in this order: the `forward` pairs, then the `vector`
   pairs, then the pairs the arbiter said "yes" to. Inside each of the three: by
   similarity, highest first, then by the two content hashes.
3. For a pair whose items are in two clusters, the checks below run in this order. The
   first one that holds stops the join and names the reason. With none, the two clusters
   join.
   1. **One post.** The joined cluster would hold two items of one post. This check runs
      for every pair.
   2. **A "no".** The arbiter answered "no" for some pair across the two clusters.
   3. **The weakest pair.** Take the pair across the two clusters with the lowest
      similarity; on a tie the one with the smaller content hashes. Two items of the two
      clusters that are further apart than `max_gap_days` are not a pair and are not
      looked at. When the weakest pair is under `t_low` and has no answer, the arbiter is
      asked now. A "no" stops the join. No answer stops the join too, and is counted
      apart.
4. **Checks 2 and 3 run only for a pair the arbiter decided.** A `forward` pair and a
   `vector` pair always join, unless check 1 holds.
5. A join that was stopped is counted by its reason and written to the log with the
   sentences of the pair.

Why the checks are shaped this way:

- **One post.** The canonicalizer made two items of the post, and this design trusts that
  split. On the corpus 3 pairs of one post are at 0.70 or more, and none at 0.80. The
  owner's file lists every join this check stopped.
- **Checks 2 and 3 guard against chains.** One wrong "yes" of the arbiter would tie two
  clusters for good. The checks ask a second question before that happens.
- **They do not touch a strong join.** What the labels measure is the close pair at
  `t_high` or more. The arbiter under `t_low` is measured on few labels. So an answer of
  the arbiter can stop only a join that the arbiter made. Without this rule one "no" on
  two far details of a large event would split it, and a large event is what the ranker
  needs most.
- A cluster can so hold a pair with a "no". The owner's file lists every such cluster.

An answer the weakest-pair check asked for is an answer like any other. It is not a pair
that merges, and it gives no `join_reason`.

The calls of check 3 depend on earlier answers. So `--dry-run` prints the number of pairs
the table sends to the arbiter, with an estimated cost, and says in one line that the
calls of the weakest-pair check come on top.

### What is written

**Nothing is written when too many pairs have no answer.** When more than
`max_unanswered_share`, 2%, of the pairs that were sent to the arbiter have no answer, the
build writes no row, prints the report and ends with exit code 1. The clusters of the
build before stay. The answers it got are in the cache, so the next run goes on from
there.

Otherwise one transaction replaces every row of `clusters` and `cluster_news`. Cluster
numbers are new at every build, as with groups (ADR-129).

Per cluster:

| Column | Value |
|---|---|
| `first_published_at` | The earliest `published_at` of its posts |
| `size` | Its items |
| `independent_channels` | Its channels, counted on posts that are not forwards. Channels with one `owner_group` count once (ADR-013). 0 when every post is a forward |
| `attributed_post_id` | The earliest post that is not a forward. On a tie the lowest `channel_id` (ADR-011). When every post is a forward: the earliest post, with the same tie rule |
| `attribution_policy` | `first_published` |
| `score`, `score_config_sha256`, `scored_at` | Empty. The ranker writes them |

The role weights of `configs/ranking.yaml` are not applied here. They belong to the
ranker.

Per item, in `cluster_news`:

- The item of the attributed post is the seed: `join_reason='seed'`, no similarity. A
  cluster of one item has its item as the seed.
- Every other item looks at the pairs it is part of that merged, with another item of its
  cluster: `forward` pairs, `vector` pairs and pairs with a "yes". It takes the kind that
  comes first in this list: `forward`, `arxiv`, `github`, `exact_link`, `vector`,
  `arbiter`. Inside that kind it takes the pair with the highest similarity. The item
  stores the reason and the similarity of that pair. So a signal is recorded when there is
  one (ADR-015).

### The two window columns (ADR-174)

`clusters.window_start` and `clusters.window_end` are required, and nothing can fill them:
a build has no window.

- Migration `0013` drops both. Its upgrade first counts the rows of `clusters` and raises
  without dropping anything when the count is above 0. Its downgrade adds both back,
  nullable. `db/models.py` follows. Read on 2026-10-10: `clusters` has 0 rows in all 17
  schemas.
- Alembic migrates `public` only. A scratch schema keeps the two columns, and a column
  the code does not know passes the check of ADR-148. An insert would then fail on a
  missing value. So the build checks for the column itself and refuses with the line
  above.
- In `canon_v6` the two columns are dropped by hand, once, before the trial build:
  `ALTER TABLE canon_v6.clusters DROP COLUMN window_start, DROP COLUMN window_end;`. The
  table is empty. No other schema is touched.

### The report

The numbers show the format only.

```
items: 1566 with a vector; pairs within 10 days: 3120 at 0.50 or more
merges: 20 forward, 338 vector, 212 of 770 by the arbiter, 31 of 98 by a link
no answer: 2 failed, 0 not asked
joins stopped: 3 for one post, 5 for a "no", 4 for the weakest pair, 0 for no answer
clusters: 1104, 231 with 2 or more items, largest 9, 180 with 2 or more channels
model calls: 880 for $0.0421, 0 from the cache
```

- "By the arbiter" counts the pairs of the fourth line of the table, and "by a link"
  those of the third. The calls of the weakest-pair check are in `model calls` only.
- With nothing written, one more line: `nothing was written: 31 of 880 pairs have no
  answer (3.5%), and the limit is 2%`.
- The exit code is 1 when a pair has no answer.

### Settings

`configs/clustering.yaml`:

```yaml
version: 1

max_gap_days: 10              # ADR-015: two posts further apart are never compared
auto_gap_hours: 72            # only a pair inside it merges by similarity alone (ADR-169)
link_max_posts_per_channel: 2
max_unanswered_share: 0.02    # over it a build writes nothing (ADR-173)

# Set by the owner after the study (ADR-172). Empty until then.
t_high: null
t_low: null
measured_on: null             # the embedder label the two values were measured with
arbiter_stage: null           # `dedup_arbiter` after the decision

sample:
  floor: 0.55
```

`dedup_arbiter` in `configs/models.yaml` keeps its placeholder model until the decision.
Nothing reads it before: with `arbiter_stage` empty, a build needs `--arbiter-stage`.
Since 2026-10-14 the file holds the owner's values and the two-model arbiter: see
"Measured, 2026-10-14" below, and `two-model-arbiter.md`, "The settings".

### Running it again

- Every build starts from nothing. The same items, the same settings and the same model
  answers give the same clusters.
- The arbiter answers are in the cache under their prompt. A second build pays for
  nothing. A build after new posts pays for the new pairs only.
- A cluster number means nothing after the next build. `digest_items.cluster_id` is set
  to null when its cluster is deleted, so a stored digest keeps its text and its links and
  loses the link to the cluster. Phase 6 decides whether it needs more.
- **A build deletes the scores of the ranker.** They are columns of `clusters`. The ranker
  design has to score again after every build.

### Size and time

The join compares every item with the items of the 10 days around it. On the corpus that
is 1.2 million comparisons and takes about a second. A year at 40 channels is about
117,000 items, and each has about 3,200 partners inside 10 days. The design is looked at
again when a database holds ten times the corpus: a window per build and the HNSW index
are the two known answers.

---

## Step 3 — the study (ADR-171)

`cluster study` reads the gold file and the schema, and prints a report. It writes no
table. With `--arbiters` it also asks the candidate models.

A label whose item is not in the schema is counted and left out. The similarity of a
labelled pair is computed from the schema.

### The band table

One line per band from 0.45 to 1.00, for pairs of two channels: the pairs that exist, the
labelled pairs, the counts of `same`, `story`, `different` and `unsure`, and the same rate
with its interval. A band under 0.70 counts pairs with no link signal only, as the sample
does. Then the same counts by gap: up to 24 hours, 24 to 72 hours, over 72 hours. Then the
strata `link` and `same_channel` on their own lines.

After round 1 alone the report ends here, with `c_high` and `c_low`.

### The proposal for `t_high`

Computed on the labels of the stratum `high` only. They are fresh: round 1 chose where
they were drawn, and no label of round 1 is counted in.

1. When the same rate of all `high` labels is 0.95 or more, the proposal is `c_high`.
2. If not: take the `high` labels at `c_high` + 0.05 or more. When their same rate is 0.95
   or more, the proposal is `c_high` + 0.05.
3. If not, there is no proposal, and a stop rule fires.

The report prints the labels behind the proposal, the errors among them, the rate and its
interval. It never says "confirmed". Beside it, for information: the rate of all labels
of both rounds in the same range, and the bands above the proposal with their labels.

Nothing here proves that a higher band is cleaner than a lower one. A changed date scores
0.94. The bands above the proposal are printed so that the owner sees them.

### The table for `t_low`

One line per value from 0.50 to 0.75 in steps of 0.05:

- the band just under the value: its labels, its `same` labels, the same rate with its
  interval, or "no label";
- the pairs of the schema that the table "What happens to a pair" sends to the arbiter,
  with this value and the proposed `t_high`. The calls of the weakest-pair check are not
  in this number, and one line says so;
- that number times the measured cost of one call, per candidate.

The proposal is the upper edge of the highest band such that this band, and every
labelled band under it, has a same rate of 0.10 or less. With no such band it is the
lower edge of the lowest labelled band, and the report says that real pairs exist at the
bottom of what was labelled.

The study does not say how many real pairs a value loses. One label in `band_0.55` stands
for about 250 pairs, so such a number would be noise. The owner reads the bands and the
cost, and decides.

### The arbiter candidates

Seven candidates since 2026-10-12: `arbiter-candidates.md`, "The candidates" (ADR-179).
The table below is the run of 2026-10-11.

Four stages in `configs/models.yaml`, wired like the `probe_*` stages, asked in this
order:

| Stage | Model | Notes |
|---|---|---|
| `arbiter_probe_qwen37` | `qwen/qwen3.7-flash`, Alibaba, thinking off | The main model |
| `arbiter_probe_deepseek41` | `deepseek/deepseek-v4.1-flash`, DeepInfra, thinking off | The second model |
| `arbiter_probe_gemini38` | `google/gemini-3.8-flash`, `google-ai-studio`, thinking on | The judge of `keywords build` |
| `arbiter_probe_jev` | `typesafe/jev-router` | ADR-122. See "Jev" below |

The two Flash stages take the settings of `group_namer`: temperature 0, structured
outputs, thinking off, 100 output tokens, 60 seconds. The Gemini stage takes those of
`group_judge`. The Jev stage takes those of the Flash stages, without `provider_order`
and without the `reasoning` key.

Each candidate answers every labelled pair that is not `unsure`, once, in the order of the
items the build uses. About 220 calls per candidate. The calls go through the cached
provider and count against `--max-usd`.

Per candidate the report prints, on three sets of labelled pairs — all of them, those
under the proposed `t_high`, and the stratum `link`:

- its "yes" answers, and the **wrong merges** among them: the pairs labelled `story`, and
  the pairs labelled `different`, as two numbers;
- the pairs labelled `same`, and how many of them it **found**;
- its failed calls, which are left out of every count above;
- the cost of one call as billed, and for Jev the models that answered.

These are counts on the same pairs for every candidate. They compare the candidates. They
are not the precision of a build: a label of a low band stands for many more pairs than a
label of a high one.

**The proposal.** Among the candidates that found at least half of the pairs labelled
`same` under the proposed `t_high`: the one with the fewest wrong merges there, as a
count. On a tie the one that found more, then the one with the lower billed cost of a
call. There is no fixed bar of 95%: about 35 "yes" answers cannot prove it. The owner
picks.

A candidate is **not measured**, and is never proposed, when more than 10% of its calls
failed, or when the ceiling stopped it before its last pair.

### Jev

**Replaced on 2026-10-12 (ADR-178).** The text below describes the router, which the run
of 2026-10-11 asked. Jev is the decision model `typesafe/jev-1.13`, and the router leaves
the study: see `arbiter-candidates.md`.

`typesafe/jev-router` is a router: it picks a model and a reasoning effort for each
request. Read on 2026-10-10 from
`https://openrouter.ai/api/v1/models/typesafe/jev-router/endpoints`: the list of endpoints
is empty, so there is no provider to pin and no price to read.

So Jev does not fit three rules as they stand: the pinned model and provider of ADR-033,
the price row every stage must have (ADR-065), and the cache that holds one answer per
model id while the model that answers can change. The study measures Jev as ADR-122 says,
inside these limits:

- **It is asked last, and it is never the proposal.** A Jev that fails, or that the
  ceiling stops, is "not measured" and stops nothing.
- Its stage has no `provider_order`. Its price row is the dearest row of the table,
  `{in: 2.0, out: 10.0}`, with a comment that it is a ceiling and not a price. The cost
  in the report is the billed one (ADR-146).
- The report names every model that answered for Jev, from the `model` field of the
  answers. A result of a call keeps that field as `answered_model` (ADR-177,
  `llm-layer.md`). Under Jev the report prints one line: each model with the number of its
  answers, and how many answers name none.
- Its calls pay with the project key, like every call (ADR-138).

Whether a router may be the arbiter of the build is the owner's decision after the study.
It would change ADR-033.

### Stop and report, do not tune

- more than 20% of the labels of a round are `unsure`;
- there is no proposal for `t_high`;
- no candidate other than Jev found half of the pairs labelled `same`;
- every candidate other than Jev is "not measured".

---

## Step 4 — the owner's decision (ADR-172)

After round 2, in this order:

1. `cluster study --schema canon_v6 --arbiters`. If a stop rule fires, stop here.
2. The two window columns of `canon_v6.clusters` are dropped by hand, as written above.
3. `cluster build --schema canon_v6 --dry-run`, with the proposed `t_high`, the proposed
   `t_low` and the proposed candidate as flags. An estimate over $6 is reported to the
   owner and not run.
4. The same build without `--dry-run`, with `--max-usd` at the estimate plus one half.
5. A throwaway script writes `eval/clusters/canon_v6_<date>.md` through the functions of
   the module. The file is committed; the script is not. `CHANGELOG.md` says how each
   part was computed.

### The file

1. **One page.** The proposed values, the labels and errors behind `t_high` with the
   interval, the table for `t_low`, the table of the candidates, and each stop rule as
   `ok` or `FAILED`.
2. **The 20 largest clusters**: every item with its channel, time, reason and similarity.
3. **Every cluster that holds a pair under `t_low`, or a pair with a "no".**
4. **Twenty clusters of two items that the arbiter joined**, and ten that the vector
   joined at less than `t_high` + 0.05. Taken in the order of the sha256 of the seed's
   content hash.
5. **Twenty pairs the arbiter refused**, highest similarity first.
6. **Every join that was stopped**, with its reason.
7. **The labelled pairs the build got wrong**: labelled `same` and in two clusters;
   labelled `story` or `different` and in one cluster.
8. **Counts**: clusters by size, clusters by number of channels, and the twenty clusters
   with the most channels.

Part 7 is not a test of the thresholds: they were fitted on those labels. It shows what
the joining rules did with them.

### What the owner decides

- `t_high` and `t_low`;
- the model of `dedup_arbiter`, and whether a router may be it;
- yes or no to the clusters.

Then `configs/clustering.yaml` gets the two values, the embedder label and
`arbiter_stage: dedup_arbiter`; `dedup_arbiter` in `configs/models.yaml` gets its model;
and the build runs once more without flags. A changed value is a new build. The arbiter
answers are cached, so it costs only the pairs that are new to the band.

## Measured, 2026-10-14 — the owner's values (ADR-191)

The owner decided on the file of the two-model trial build,
`eval/clusters/canon_v6_2026-10-14.md`.

| Setting | Value |
|---|---|
| `t_high` | 0.85 |
| `t_low` | 0.60 |
| `measured_on` | `Qwen/Qwen3-Embedding-0.6B@97b0c614be4d` |
| `arbiter_stage` | `dedup_arbiter`: Jev 1.13, a decision model |
| `middle_stage` | `dedup_arbiter_middle`: Qwen3.8 Flash with thinking |
| The zone | 0.2 to 0.8 |
| Calls in flight | 8, as before |

The labels behind them, from the study of 2026-10-14 (220 pairs of both rounds):

- `t_high` 0.85: 57 of the 60 labels of the stratum `high` are `same`, 0.95 (0.86 to 0.98).
- `t_low` 0.60: the band just under it, `band_0.55`, has 0 `same` of 24, 0.00 (0.00 to
  0.14). `band_0.60` has 4 of 26.
- The two models, on the labelled pairs: under 0.85, 42 "yes", 2 of them wrong (both
  `story`), 40 of 49 `same` found; on all pairs, 135 "yes", 3 wrong, 132 of 143 found.

The build of `canon_v6` with these settings and no flag, twice:

- 1,566 items, 2,020 pairs at 0.60 or more, 1,685 sent to the arbiter and 22 weakest pairs.
- Merges: 9 forward, 334 vector, 558 of 1,567 by the arbiter, 108 of 118 by a link. 478
  pairs went to the middle stage, none after a failed first call. No pair has no answer.
- Joins stopped: 1 for one post, 79 for a "no", 3 for the weakest pair.
- 1,052 clusters, 276 of them with two or more items, the largest of 9, 267 with two or
  more channels. `cluster_news` has one row per item.
- Both builds read all 2,185 answers from the cache, paid nothing, and wrote the same
  clusters. Each took about 20 seconds.

---

## Code

`src/meshbowl/pipeline/clusterer.py`, wired into `cli.py` like `keywords build`. The
README already names a `clusterer` in `pipeline/`. The functions that find signals, draw a
sample, read the gold file, compute the study and join the pairs are pure: they take rows
and return rows, and the database and the model stay at the edge.

---

## Testing

Every test uses vectors made by hand and a fake provider. No test loads a model.

- signals: each kind of link; the cleaning of a link; a GitHub link with no repository; a
  footer link does not count for its own channel and counts for another; a promotion link
  does not count; a post with two items gives no signal; a forward with its stored
  origin, and two forwards of one message; two posts over `max_gap_days` apart
- sampling: a pair is in the first stratum that fits; a band under 0.70 holds no linked
  pair; the edges of a band, and 1.00; the same input gives the same sample; a short
  stratum gives all it has; a labelled pair is not drawn again; an existing sample file
  is not overwritten; round 2 refuses with an open pair of round 1, and with too many
  `unsure`
- `c_high` and `c_low` on hand-made labels: one error is allowed and two are not; a band
  with `unsure` only fails; the limit of 0.90; the fallback of 0.55; `c_low` under `c_high`
- the label command, with its input and output replaced: each of the four labels is
  written at once; a wrong letter asks again; `b` writes a second line and the last one
  wins; a second start skips labelled pairs; the similarity and the stratum are not in
  the output; the count of pairs over two sample files
- the gold file: `a` is the smaller hash; a label whose item is gone is counted and left
  out; the similarity comes from the schema
- the study: the proposal for `t_high` in its three cases, from `high` labels only; the
  interval of a rate; the proposal for `t_low` with its fallback and with a band that has
  no label; the arbiter count of a `t_low` line equals the count of a dry run with the
  same values; the proposal among candidates with each tie rule; a candidate that found
  less than half; a candidate that is not measured; Jev is never proposed; each stop rule
- each line of the table "What happens to a pair", and its order; a far pair and a pair
  of one channel at `t_high` or more go to the arbiter
- joining: the order of the pairs does not depend on the order of the rows; two items of
  one post never share a cluster, also through a third item, also by a forward; a "no"
  stops a join the arbiter made and does not stop a `vector` join; the weakest pair is
  asked once, a "no" stops the join and no answer stops it; a pair over `max_gap_days` is
  not the weakest pair
- answers: a failed call merges nothing and stops no join; the ceiling leaves the same
  pairs unasked on two runs; over 2% without an answer nothing is written and the old
  rows stay; at 2% or under the rows are written and the exit code is 1
- the build: every item is in exactly one cluster; a second build with the same answers
  writes the same clusters and asks no model; each refusal line, the window column too
- the written rows: the seed; the reason by the order of kinds; `independent_channels`
  with a forward and with an owner group; the attributed post with a tie and with
  forwards only
- migration `0013` up and down, its refusal on a table with a row, and the test that the
  models and the migrations agree (ADR-056)
- the arbiter prompt holds no Cyrillic letter, and item 1 is the earlier post

---

## Cost

Estimates from the price table, not measured.

- The candidates: about 880 calls. Qwen3.7 Flash and DeepSeek V4.1 Flash cost cents.
  Gemini 3.8 Flash with thinking cost $0.0026 a call in the trials of `keywords build`, so
  about $0.60. Jev is not known.
- The trial build: about 770 pairs sit between 0.70 and 0.85 on `canon_v6`. With a Flash
  model that is cents. With Gemini it is about $2 at a `t_low` of 0.70, and about $7.60
  at 0.55. That is why step 4 runs a dry run first and stops over $6.

`cluster study` has the ceiling of `budget.max_usd_per_run`, $2.00, unless `--max-usd`
says otherwise.

---

## Risks

1. **Chains.** One wrong "yes" joins two clusters. Plain linking at 0.80 gave 11 clusters
   of 183 with a pair under 0.70, and one of 14 items. Checks 2 and 3 are the guard.
   Parts 2, 3 and 6 of the owner's file show whether it holds.
2. **A large event split, or a wrong merge kept.** A strong join is never stopped, so a
   cluster can hold a pair the arbiter refused. Part 3 of the file lists them.
3. **Missed pairs.** Real pairs exist at 0.58, found only through a link. Under `t_low` a
   pair with no link stays split, and nothing counts how many there are.
4. **The range is wide.** 220 labels give `t_high` a range of about ten points. Nothing
   is held out: the same labels give the values and compare the models. The owner's
   reading of the clusters is the only check from outside.
5. **One corpus, one labeller.** The values come from 14 days and 14 channels, and from
   one person's line between `same` and `story`. At 40 channels the share of real pairs in
   a band can move.
6. **The labels die with a new canon run.** A label is tied to a sentence. A new prompt
   of the canonicalizer changes the sentences: the labels then have no items, the study
   cannot be run again without new labels, and the build cannot see that its values were
   measured on other sentences. `measured_on` holds the embedder label only.
7. **The examples of the prompt came from this corpus.** The steps the instruction names
   were seen in its pairs. Some of those pairs may be labelled.
8. **A sentence is not the post.** The arbiter and the vector read what the canonicalizer
   wrote. A detail the sentence left out can make two happenings look like one.
9. **Posts with several items carry no signal**, and two items of one post never join.
10. **Cluster numbers and scores do not survive a build.**

Checked against: all 3,337 pairs at 0.55 or more of `canon_v6`; the 1,125 pairs of two
posts at 0.70 or more, in the simulation; `Cluster` and `ClusterNews` in `db/models.py`;
`StageRouting` in `llm/routing.py`, which allows a stage with no provider;
`dedup_arbiter` in `configs/models.yaml`; `keywords-and-groups.md` for the shape of a
build and of the owner's look.

---

## Out of scope

No ranker and no score. No joining of the steps of a story. No schedule and no build per
window: phase 9. No entity signal: names are not resolved (`canonicalizer.md`). No
`manual` join: the admin tools are phase 8. No change to the canonicalizer or the
embedder. No second corpus, and no held-out labels. The second snapshot of ADR-201 came
later, for the story labels (`second-snapshot.md`).
