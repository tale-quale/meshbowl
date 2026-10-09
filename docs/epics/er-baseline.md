# ER baseline

Status: decided by the model, 2026-10-09.

Phase 5. Where the ER baseline of a channel lives.

Decisions and their reasoning live in `decision-log.md` (ADR-162 and ADR-163). This file is
the design. It was reviewed on 2026-10-09; the objections and their outcome are in ADR-162.
It answers point 2 of "What the ranker design still decides" in `ranker-samples.md`. It
does not design the ranker.

---

## Why this exists

The words this file needs:

- **ER** is reactions per view of one post.
- **Baseline** is what is usual for a channel: a median and a MAD of the ER of its posts.
  "MAD" is the median distance of a post from that median. The z-score of a post is its
  distance from the median, counted in MADs.
- **Bucket** is the `age_bucket` of a `post_metrics` row: `1h`, `6h`, `24h` or `72h`.
- **Sample cut-off** is one moment per ranking. The ranker reads no `post_metrics` row with
  a `captured_at` after it (ADR-160).

Two decisions say what a baseline is for.

- ADR-009: the ER z-score is per channel and per sample age, and the baseline is stored as
  of each day. The docstring of `ChannelStat` gives the reason: "re-ranking a past window
  uses the baseline that was true then rather than today's".
- ADR-160: a sample is compared with the baseline of its own bucket and channel. So one
  ranking can need two or three baselines per channel.

The table does not fit that. `channel_stats` has one row per channel and day, with two
columns: `er_median_30d` and `er_mad_30d`. There is no bucket. One row can hold one
baseline, and the ranker needs one per bucket. So the two columns are wrong by ADR-009
itself, whatever the ranker design says later.

---

## Measured, 2026-10-09

| fact | number |
|---|---|
| schemas that have a `channel_stats` table | 17 |
| rows of `channel_stats`, all 17 schemas together | 0 |
| code that reads or writes the table | none |
| code that deletes a post, a channel or a `post_metrics` row | none |
| baselines of the frozen snapshot in `canon_v6`, per channel and bucket | 28 |
| of these, made of fewer than 5 posts | 3, all `24h`: 4, 4 and 1 post |
| of these, with a MAD of 0 | 1, the baseline of one post |

- The 17 schemas are in the one database of this machine. The project is not deployed
  anywhere else; a deploy is phase 9.
- The table is named in `db/models.py` and in migration `0001`, and nowhere else in
  `src/` or `tests/`.
- The 28 baselines are 14 channels times the two buckets the snapshot has: 157 posts in
  `24h` and 1,681 in `72h`. That is 1,838 of the 1,839 rows. One post has no views, so it
  has no ER.

**How long a baseline query takes.** One read-only query computes a median and a MAD for
every channel and bucket. It reads rows inside the cut-off of the snapshot, with `views`
above 0, of posts published in the 30 days before the cut-off. It was timed in two forms
and at two sizes. The large size repeats every row 25 times.

| ER of a row | 1,838 rows | 45,950 rows |
|---|---|---|
| `reactions_total / views` | 5 ms | 48 ms |
| a weighted sum made again from the `reactions` list, over views | 11 ms | 208 ms |

- Each number is the mean of 10 runs. The second form is the most expensive of the three
  the ranker design can pick.
- Why 45,950 rows: the snapshot has 9.4 posts per channel and day. So 30 days of the
  planned 40 channels are about 11,300 posts, and at most 45,000 rows in four buckets.
- What the timing does not show: the snapshot is 14 days long, so the 30-day filter cut
  nothing. The large size is the same rows repeated, not real data of 40 channels.
- The two forms are for the timing only. Neither is a decision.

---

## What is decided

### 1. No table holds the baseline: the ranker computes it for each ranking (ADR-162)

- The ranker computes each ER baseline it needs when it builds a ranking: one median and
  one MAD per channel and bucket.
- It reads only `post_metrics` rows whose `captured_at` is not after the sample cut-off of
  that ranking. This is the limit ADR-160 already sets for the sample itself.
- The ranker computes a baseline once per ranking, for a channel and a bucket. It does not
  compute one per post.
- In code, one function computes a baseline. The ranker calls it, and so does every later
  code that needs a baseline. The ranker design names it.
- This changes one part of ADR-009: "stored as of each day" becomes "computed inside the
  sample cut-off". The rest of ADR-009 stands.

**How this file reads ADR-009.** "The baseline that was true then" means: made of the
samples that existed then, and not of the samples of today. The cut-off gives that. It
does not mean: made by the rule and the weights of then. `configs/ranking.yaml` says that
a change of the file changes the ordering, and that a re-rank replays against the stored
metrics. So a ranking that is made again after a config change is a new ranking. Its
samples and its baseline must then follow the same config. This reading is an assumption
of the model.

**When a ranking that is made again gets the same baseline.** Three things must hold.

1. The same cut-off.
2. The same config and the same baseline rule.
3. No row with a `captured_at` up to the cut-off was added or deleted since.

Point 3 can break in three ways.

- A person deletes a wrong row by hand (`post-metrics.md`). The next page writes it again
  with a later `captured_at`, and an older ranking does not read it any more.
- A post or a channel is deleted. Its rows go by cascade. No code does that today, and a
  channel has an `is_active` flag for leaving the list.
- A row is written late with an early `captured_at`. A `corpus load` does that: it takes
  the time from the manifest, not from the clock. A sweep does it for a short time: a
  page is fetched, and its rows are committed with the channel, some seconds later.

These three hold for the sample of each post too (ADR-160). So a stored baseline would
not make a ranking repeatable. The ranking would still read a changed sample. Only a
record of what a ranking used can do that, and that record is a question of the ranker
design.

**What "no table" rules out.** One thing: a table that something writes by day, apart
from a ranking, and that the ranker reads as the source of a baseline. It does not rule
out that a ranking writes down the numbers it used.

Not decided here, and still with the ranker design (`ranker-samples.md`, points 1 and 3):

- which rows inside the cut-off make a baseline. The 30 days are the owner's number: the
  column names and the comment in `configs/ranking.yaml` say so, and this file does not
  change it. Open is the clock the 30 days are counted by.
- the smallest baseline the ranker trusts, and what the ER term is below it or with a MAD
  of 0
- how late a sample may be for its bucket
- which reactions number the ER uses: `reactions_total`, the stored `reactions_weighted`,
  or a sum made again from the list (`post-metrics.md`)
- whether a ranking keeps a record of the baselines it used
- the baseline of the velocity term of ADR-012. It is a z-score too, and no column was
  ever made for it.

### 2. The two columns leave `channel_stats` (ADR-163)

- A new migration `0012` drops `er_median_30d` and `er_mad_30d` from `channel_stats`. Its
  downgrade adds them back, nullable and empty.
- `ChannelStat` in `db/models.py` loses the two fields. Its docstring names two readers,
  the channel classifier and ops monitoring, and says where the baseline comes from.
- This deletes two columns and no data. Every `channel_stats` table is empty.
- **The guard is inside the migration.** The upgrade first counts the rows of
  `channel_stats` that have a value in one of the two columns. When the count is above 0,
  it raises with one line and drops nothing. So the guard holds for every database the
  migration ever runs on. A database that stops there stays at `0011` with two columns the
  model does not name. The code runs with that, and `alembic check` reports it.
- Alembic migrates `public` only. The 16 other schemas keep the two columns, empty and
  nullable. The model does not name them any more, so nothing reads or writes them. The
  check for an out-of-date schema (`_schema_lacks` in `cli.py`) looks for missing columns
  only, so these schemas still pass. A schema made after the change has no such columns.
- This state is not new. Migration `0005` dropped `channels.backfilled_to_msg_id` from
  `public` (ADR-117), and 14 schemas still have that column today.
- The undo is not the same for every schema. If the two columns come back one day, a
  schema made in between lacks them, and `_schema_lacks` stops a command on it with one
  line. The repair is then by hand, as it was for `canon_v6` and migration `0009`: the
  statements of the migration, run in that schema.
- The other nine columns of `channel_stats` stay: the seven counters, `subscribers` and
  `median_views`. Nothing writes them yet, and no decision is against their shape. They
  are not part of this entry. `median_views` is in `TODO.md` as a finding of its own.
- The comment `against the channel's own 30d median/MAD` in `configs/ranking.yaml` stays.

---

## What is not built

**A table with one row per channel, day and bucket.** It is the shape ADR-009 describes.
It is not built for four reasons.

1. Something must write a row every day. That is a schedule, and schedules are phase 9.
   The frozen snapshot would need a second command that fills the table by hand.
2. A day is not a moment. A ranking has a cut-off to the microsecond. A row "for
   2026-09-28" does not say which samples of that day it counted.
3. The row goes stale when the rule changes, and the rule is open: the clock of the
   window, the smallest size, the age limit, the reactions number. If the ranker design
   picks a weighted sum made from the list, a change of the valence table also makes the
   row stale. That table covers 67.8% of the reaction volume of the snapshot (`TODO.md`,
   measured 2026-10-07). Correcting stale rows means overwriting data.
4. It is a copy of what `post_metrics` already says.

Reasons 1 and 2 are against a table written by day. They are not against a record that a
ranking writes for itself.

**The bucket in the key of `channel_stats`.** The seven counters of that table have no
bucket. Four rows per day would repeat them.

**Eight columns, two per bucket.** Every new bucket would be a migration.

**The two columns left as they are until the ranker design.** They cannot hold what
ADR-009 asks for, so no ranker design can use them. A table that says "one baseline per
day" would stay next to two decisions that say the opposite.

**A cache of computed baselines.** The slowest form of the query took 208 ms at the
planned size.

---

## What is lost

- **No table shows a baseline.** A person who wants the ER trend of a channel runs a query
  over `post_metrics`.
- **An old baseline needs the old rows.** A ranking of a past week reads the samples of
  that week and of the window before it. When such rows change, the old baseline changes,
  see the three ways above.
- **The day of ADR-009 is gone.** A baseline belongs to a cut-off, not to a calendar day.
- **Sixteen schemas keep two dead columns.** A person who looks at such a table in `psql`
  sees columns that the model does not have.

---

## Edge cases

| case | what happens |
|---|---|
| a ranking is made again, same config, after later samples were written | the same baseline: rows after the cut-off are not read |
| a ranking is made again after a change of `configs/ranking.yaml` | a new ranking; sample and baseline both follow the new config |
| a channel with no usable row in a bucket inside the cut-off | no baseline for that pair; the ranker design says what the ER term is then |
| a baseline of one post, or a MAD of 0 | no z-score can be made from it; the ranker design says what the ER term is then |
| a `post_metrics` row is deleted by hand and written again later | the new row has a later `captured_at`; an older ranking does not read it any more |
| a `corpus load` into a schema that already has a ranking | it can add rows inside an old cut-off; that ranking, made again, reads them |
| the frozen snapshot | cut-off of ADR-159; all rows are inside it; 28 baselines, 3 of them of fewer than 5 posts |
| a corpus schema made before migration `0012` | keeps two empty columns that nothing reads |
| `0012` on a database with a value in one of the two columns | the upgrade raises, and nothing is dropped |
| `alembic downgrade` to `0011` | the two columns come back, empty |

---

## Risks

1. **A changed row changes the past.** A deleted or a late row changes the baseline of an
   old ranking. It changes the samples of that ranking too, so a stored baseline is no
   cure. Today no code deletes a row. A design that adds a delete on a schedule, or a
   record per ranking, must weigh this.
2. **Two code paths compute two baselines.** The ranker and a later report could each
   write their own query, with a small difference. One function in code is the guard. It
   does not guard against two calls with different arguments.
3. **The ranker design picks a baseline that is slow to compute.** A median per channel
   and bucket took at most 208 ms at the planned size, on repeated rows. A rule that needs
   a baseline per post, or an eval run over many cut-offs, would cost more. Phase 7 has a
   limit of two minutes for a run.

Checked against: `channel_stats` in all 17 schemas; `canon_v6.post_metrics`, 1,839 rows;
`db/models.py`, migrations `0001` and `0005`, and `_schema_lacks` in `cli.py`;
`configs/ranking.yaml`; `ranker-samples.md` and `post-metrics.md`.

---

## Testing

For the migration, in `tests/test_schema.py`:

- the test that compares the migrations with the models must pass with `0012` and the
  changed model
- after `0012` the table has no such columns, and after a downgrade to `0011` it has
  both, nullable
- with one row that has a value in `er_median_30d`, the upgrade to `0012` raises, and the
  two columns and the row are still there

For the ranker, when it is built:

- a ranking that is made again with its cut-off and its config has the same baseline, also
  after a later sample was written. This is the third test of `ranker-samples.md`, for
  the baseline.
