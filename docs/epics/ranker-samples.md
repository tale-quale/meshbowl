# Ranker samples

Status: decided by the model, 2026-10-09.

Phase 5. Which engagement sample the ranker reads for a post, and what it does when that
sample does not exist. The frozen snapshot is the case that forces the question.

Decisions and their reasoning live in `decision-log.md` (ADR-159 to ADR-161). This file is
the design. It was reviewed on 2026-10-09; the objections and their outcome are in ADR-159.
Nothing is built from this file alone. It gives rules to the ranker design of phase 5,
which is not written yet.

---

## Why this exists

`post_metrics` holds one row per post and age bucket (`post-metrics.md`, ADR-155 to
ADR-157). "Bucket" is the `age_bucket` column: `1h`, `6h`, `24h` or `72h`. A bucket holds
an age from its mark up to the next mark, and `72h` has no upper limit.

Three earlier decisions say what the ranker reads.

- ADR-009: a week ranks on the +24h sample, a day on the +6h sample. The ER z-score is per
  channel and per sample age. "ER" is reactions per view. A z-score says how far a post is
  from what is usual for its channel. Its centre is the median of the channel
  (`configs/ranking.yaml`: "median/MAD"), so the median post has a z-score of 0.
- ADR-012: the score has a velocity term with weight 0.15. Velocity is the change of the
  reactions between the +1h and the +6h sample.
- ADR-012 also says: the weights are checked by NDCG@10 on hand labels, and at most two
  parameters are fitted.

The frozen snapshot `2026-09-14_2026-09-27` is what phase 5 is measured against. It was
captured in one pass, 20 minutes long, one day after its window ended. So each post has one
sample, and that sample is old.

---

## Measured, 2026-10-07 and again 2026-10-09

From `posts.jsonl` and the page times of `manifest.json`. `canon_v6.post_metrics` holds the
same rows. All dates and times are UTC.

| fact | number |
|---|---|
| posts | 1,839 |
| capture time of every sample | 2026-09-28, 23:35 to 23:55 |
| posts with a `1h` or a `6h` row | 0 |
| posts with a `24h` row (26 to 67 hours old) | 157 |
| posts with a `72h` row (72 to 355 hours old) | 1,682 |
| posts with two rows | 0 |
| posts with no views, so with no ER | 1, in the `72h` bucket |

By week:

| week | posts | `24h` rows | `72h` rows | age at capture |
|---|---|---|---|---|
| 2026-09-14 to 2026-09-20 | 884 | 0 | 884 | 193 to 355 hours |
| 2026-09-21 to 2026-09-27 | 955 | 157 | 798 | 26 to 187 hours |

The 157 posts of the `24h` bucket are the posts of 2026-09-26 and 2026-09-27, a Saturday
and a Sunday. The last post of the window is from 21:37 on Sunday. Per channel the bucket
holds from 1 post (`yandex`) to 23 (`kod_ru`). Three of 14 channels have fewer than 5: 1,
4 and 4. So the `24h` rows are one weekend of one week.

**Does the age at capture move the numbers?** Each post was compared with the median of
its own channel over posts older than 120 hours. The post with no views is left out, so
the table has 1,838 posts.

| age at capture | posts | views | ER |
|---|---|---|---|
| under 72 hours | 157 | 0.96 | 1.11 |
| 72 to 120 hours | 329 | 0.89 | 0.96 |
| 120 to 192 hours | 468 | 0.95 | 1.00 |
| 192 hours and more | 884 | 1.02 | 1.00 |

The numbers are medians of "post divided by channel median". So 1.11 means: the young
posts show 11% more reactions per view than is usual for their channel.

What the table can and cannot say:

- It compares different posts of different days. No post was read twice. So it is not a
  measure of how one post grows.
- The last two rows are part of the median they are compared with. Their 1.00 proves
  nothing.
- Views cannot fall with age, and the row of 72 to 120 hours has 0.89. So a difference of
  a tenth also comes from the days themselves. The 168 Saturday and Sunday posts of the
  first week give 1.04 for views and 1.01 for ER.
- Inside one channel the upper quartile of ER is 2.1 times the lower quartile (median of
  14 channels; from 1.7 to 2.7). For views it is 1.2.

So the snapshot shows no age effect above about a tenth for a sample of 26 hours or more.
Differences of that size also exist between days. Posts of one channel differ by a factor
of two. It is a sign, not a proof.

This says nothing about a sample of 1 or 6 hours. The snapshot has none.

---

## What is decided

### 1. The snapshot stays as it is (ADR-159)

- `2026-09-14_2026-09-27` is not captured again. A new capture today would read the same
  posts at 11 to 25 days of age.
- No second snapshot is built in phase 5. Superseded in part by ADR-201: a second
  snapshot is built for the story labels (`second-snapshot.md`). It adds no early sample.
- No early sample is computed from a growth curve. Every row of `post_metrics` is what one
  page showed at one moment (`post-metrics.md`, rule 4).
- The sample cut-off of every ranking of the snapshot is the `finished_at` of its
  manifest: 2026-09-28T23:55:23.899248Z. "Sample cut-off" is explained in the next part.

### 2. A period reads its own bucket, then the next later one (ADR-160)

ADR-009 named one sample age per period. It gave no rule for a post that has no such
sample. This is the rule.

| period | reads, in this order |
|---|---|
| week | `24h`, then `72h` |
| day | `6h`, then `24h`, then `72h` |

- The rule in general: the period's own bucket first, then each later bucket in order.
  `rank_snapshot_age` in `configs/ranking.yaml` keeps its two values. They name the own
  bucket of each period, and no second key is needed.
- The ranker takes the first bucket of the list where the post has a usable row. A row is
  usable when its `views` is above 0 and it is inside the sample cut-off.
- **The sample cut-off** of a ranking is one moment. The ranker reads no row with a
  `captured_at` after it. A live ranking takes the moment it is built. A ranking is
  re-made with the cut-off it had. Without this, a sample that arrives later would change
  a ranking of the past, and phase 5 is done when a re-ranking changes no input. The
  cut-off limits which rows of `post_metrics` are read. It is not the clock of the recency
  term.
- When a post has both rows, the period's own bucket is read. This is the difference to
  "the latest sample a post has", which is not built.
- So one ranking can hold samples of two ages. That is true wherever a sample was missed,
  and until phase 9 a missed sample is common. ADR-009 has the answer already: each sample
  is compared with the baseline of its own bucket and channel. This file does not change
  that, and does not decide what a baseline is made from.
- A post with no usable row in the list gets an ER term of 0. A z-score of 0 is the median
  post of its channel. A missing sample never reads as low engagement.
- This file adds no earlier bucket to a list. ADR-009 stands there: a week does not read a
  `6h` row. The snapshot has no early sample, so it cannot say whether an early reading
  would help. That question stays with the ranker design.

On the snapshot this gives: a week reads 157 `24h` rows and 1,681 `72h` rows, and one post
has no ER. A day reads the same rows, because no post has a `6h` row. These counts hold as
long as the ranker sets no upper age for a `72h` row.

A live day never reaches the `24h` and `72h` entries of its list: its posts are under 24
hours old at its cut-off. The two entries exist for a day that is ranked after the fact,
as on the snapshot. Without them every post of a snapshot day would have an ER term of 0.

With every scheduled sample in place, a week reads `24h` for each post that is a day old,
as ADR-009 says.

### 3. No pair of early samples: the velocity term is 0 (ADR-161)

- A post without a `1h` row and a `6h` row inside the sample cut-off gets a velocity term
  of 0.
- This says when the term is surely 0, and nothing more. A post with both rows may still
  get 0 by a rule of the ranker design, for example when the two ages are too close.
- The weight 0.15 stays in `configs/ranking.yaml`. The formula of ADR-012 does not change.
- On the snapshot the term is 0 for every post. So the weight cannot change the order
  there, and no label can test it. It is not one of the two fitted parameters on this
  snapshot.
- A report of a fit on this snapshot says in one line that the velocity weight was not
  tested.
- The other four weights are not scaled up for a post without velocity. On the snapshot
  that would change no order. On live data the same difference in coverage would then
  count more for a post without velocity than for a post with it.

---

## What the ranker design still decides

This file does not design the ranker. These points are open, and they stay with that
design.

1. What a baseline is made from, and what happens when it has too few samples. On the
   snapshot the `24h` baseline of three channels has 1, 4 and 4 posts, and every sample
   was captured after the window. ADR-009 says "per bucket and channel"; a change of that
   is a change of ADR-009.
2. Where a baseline per bucket is stored. Answered on 2026-10-09 by `er-baseline.md`
   (ADR-162): no table holds it, and the ranker computes it inside the sample cut-off. The
   two ER columns of `channel_stats` are dropped (ADR-163).
3. How late a sample may be for its bucket. `age_seconds` holds the real age
   (`post-metrics.md`, rule 2). On the snapshot each limit costs posts: 884 `72h` rows are
   older than 192 hours, and they are all the posts of the first week.
4. How velocity is computed from two samples that are not exactly 1 and 6 hours old.
5. Whether a period may read an earlier bucket for a post that is younger than its mark.
6. Where the sample cut-off of a ranking is kept, and which clock the recency term uses.

---

## What is lost, and stays lost

- **The velocity weight is not checked.** The value 0.15 is a guess until posts with two
  early samples exist.
- **A day ranking on +6h is not checked.** On the snapshot a day reads samples that are
  26 to 355 hours old. A live day ranking never has such a sample. So the snapshot can say
  whether the order of a day looks right with final numbers. It cannot say how good a
  ranking on +6h is.
- **The ER term is checked on late samples only.** A week of the snapshot reads 91% of its
  posts at 72 hours or more, and the first week reads all of them at 193 hours or more. A
  live week reads +24h. That an ER weight fitted here also fits +24h is an assumption. The
  table above is the only support for it.
- **The `24h` samples of the snapshot are thin.** 157 posts of one weekend, and three
  channels with fewer than 5.
- **The snapshot cannot show a ranking as it looked on its day.** As of any moment inside
  the window, no sample existed yet. Every ranking of it is made with later knowledge.

When the early samples come: a sweep on a schedule writes `1h` and `6h` rows by itself
(ADR-155). The schedule is phase 9. A frozen corpus that keeps several samples per post is
a further step: `corpus capture` stores one reading of each post. Nobody has designed that
step.

---

## What is not built

**A second snapshot from sweeps on a schedule, now.** It needs a schedule, which is phase
9, and the request limit shared by two processes, which is an open phase 9 entry. It also
needs two weeks of waiting before phase 5 can measure anything.

**Early samples from a growth curve.** The snapshot has no early reading of any post, so a
curve would come from nothing measured. The rows would look like data and be guesses.

**The ranker after phase 9.** Four of the five terms can be built now. Coverage, authority
and recency need no sample at all, and coverage alone has weight 0.45. The ER term can be
measured on late samples.

**A week that reads the `24h` bucket only.** 1,682 of 1,839 posts would get an ER term of
0. The snapshot could then not test the ER term either.

**A week that reads the latest sample a post has.** With every sample in place, a post of
six days would be read at 72 hours and a post of two days at 24, though both have a `24h`
row. ADR-009 chose one age to avoid that. On the snapshot the two rules read the same
rows, because no post has two.

**A formula without the velocity term.** The term works as soon as early samples exist.
The formula is the owner's (ADR-012).

---

## Edge cases

| case | what happens |
|---|---|
| a week, a post with a `24h` and a `72h` row | the `24h` row is read |
| a week, a post with a `72h` row only | the `72h` row, against the `72h` baseline |
| a week, a `24h` row with `views` NULL and a `72h` row with views | the `72h` row |
| a week, a post with a `1h` and a `6h` row only | ER term 0 |
| a week with a cut-off on Monday, a `72h` row captured on Tuesday, no `24h` row | ER term 0 |
| a day, a post with a `1h` row only | ER term 0 |
| a day, a post with a `24h` row only | the `24h` row, against the `24h` baseline |
| a post with a `1h` row and no `6h` row | velocity term 0 |
| a post with a `6h` row and no `1h` row | velocity term 0 |
| a post whose only row has `views` NULL or 0 | no ER, so ER term 0 |
| a post with no row at all | ER term 0 and velocity term 0 |

---

## Risks

1. **A term of 0 is not neutral for a strong post.** A post that would have a high
   z-score loses it when its sample is missing. On the snapshot this cannot happen for ER:
   every post has a row a week can read, and all but one have views. In live use it
   happens to every post that is younger than its period's mark when the digest is built.
   For a week that is rebuilt daily (ADR-027), these are the posts of the last 24 hours.
   Point 5 of the list above is where the ranker design can change that.
2. **Thin baselines make noisy z-scores.** The `24h` rows of the snapshot come from one
   weekend, and a baseline of one post gives no z-score at all. The ranker design sets the
   smallest baseline it trusts (point 1 above).
3. **A fit on the snapshot looks complete and is not.** Two parameters are fitted and the
   velocity weight is not among them. The line in the report is the guard.

Checked against: `eval/corpus/2026-09-14_2026-09-27/posts.jsonl` and `manifest.json`, all
1,839 posts; `configs/ranking.yaml`; `channel_stats` and `post_metrics` in `db/models.py`.
No code reads `weights` or `rank_snapshot_age` of `configs/ranking.yaml` today.

---

## Testing

No code is built from this file. The tests of the ranker must hold the rows of the edge
case table, and these three:

- a ranking of the fixture snapshot with the velocity weight at 0.15 and at 0 gives the
  same order, when no post has both early rows
- a post with a missing sample gets the same ER term as the same post with a sample at the
  channel median
- a ranking that is made again with its cut-off reads the same rows, also after a later
  sample was written
